"""The Spend Ledger writer (E 34.3, 34.5).

Every write reads the stored ledger, verifies it (``fold``), checks the new record
against the state, signs it and appends it only if the head is still the one it
read (conditional append). A head that moved is read again and the record checked
again, at most ``MAX_ATTEMPTS`` times. A write whose outcome is unknown is never
taken as done: the ledger is read again and the record is found by its key, or
written again under the same key. If the ledger cannot be read, the write is
refused (E 34.5: fail closed; no ``ALLOCATE`` without a confirmed record).

A ``DUPLICATE`` answer is used only when its record carries the written key and a
valid P1 signature (G06b). An ``APPENDED`` answer is used only when it names the
record's seq; otherwise the ledger is read again, as for an unknown outcome (G06d).
An error outside the store's contract is a ``SpendStoreError`` (``STORE_ERROR`` on
append, ``UNAVAILABLE`` on read): the Run does not start. After a ``CHARGE``,
``HOLD_NEXT_MONTH`` or ``HOLD_SETTLE`` the writer records the month stops it owes
(``MONTH_STOP``); ``resume_month`` records an owner's ``MONTH_RESUME``. If the
record is stored but a stop it owes cannot be written, the answer is
``SpendStopPendingError`` (G06d), not a ``SpendStoreError``: the record is not
written again, and the owed stop (which already stops its month) is written later.
A hold whose month is stopped is written but answered with
``SpendHoldNotSendableError``: its call is not sent (G06d part 4).

The mark (G06e, Q12 2.1): the ledger keeps the state it has verified and reads on from
its ``head_seq``, the mark's own record again first. That record must be the one it
verified (else ``SpendIntegrityError``: ``SEQ``, ``PREV_HASH`` or ``SIGNATURE`` as
``fold`` names them, ``MARK_MISMATCH`` for another P1-signed record, ``MARK_MISSING``
when the stored ledger is shorter); only the records after it are folded
(``fold_more``), on a copy, so a state given out never changes and a record that
fails moves nothing (Q12 2.2). With a ``SpendCheckpointStore`` the mark is saved
whenever it moves and loaded after a restart (``agent_core.spend.checkpoint``); a
checkpoint that is not of its form is refused (``CHECKPOINT_BROKEN``, G06f), as a
rewritten one is; neither is read from the start. A read that fails part way still
verifies and keeps the records it received (``StoreReadError.partial``) and saves the
mark before it answers ``UNAVAILABLE``, so a ledger of any size loads over enough read
windows. A checkpoint that cannot be loaded or saved is
``SpendStoreError("CHECKPOINT_UNAVAILABLE")``.

``hold_call`` (G12) writes a ``CALL_HOLD``: the hold of one call before it is sent. The
ledger refuses it in a stopped month, above the allocation's rest or above the month's
cap; the call may be sent only when it returns. ``record_usage_floor`` (G12) writes a
restore's ``USAGE_FLOOR`` and then the month stop it may owe.

``settle_unsent_hold`` (G06e) settles, with ``kept=0``, a hold the ledger shows was
not sent (``HoldView.unsent``); any other hold is ``HOLD_MAY_HAVE_BEEN_SENT``.

After a restart (G15): a stored ledger does not show whether it is the one P1 last wrote
or an older copy put back; the witness shows that, and the restore gate decides it. A
handle of a restart (every start of P1 that is not its first) therefore gives no new
spending -- ``ALLOCATE``, ``CALL_HOLD``, ``HOLD_NEXT_MONTH`` are
``SpendRefusedError("RESTORE_NOT_APPLIED")`` and nothing is written -- until
``apply_restore`` has ended through a handle of that start with its last record,
``RESTORE_APPLIED``. Whoever holds the handle and calls it directly, around the send
entrance, is refused the same way. Records of what already happened (``CHARGE``,
``RELEASE``, the stops) and the restore's own records are not held back. The handle
cannot find out by itself that it was built after a restart: P1's start says so.

After a write that failed (G18): once a record was handed to the store and the write
ended in a ``SpendStoreError`` (nothing written, an outcome never confirmed, an answer
not trusted, a store that cannot be read back), the handle stops giving new spending:
``ALLOCATE``, ``CALL_HOLD``, ``HOLD_NEXT_MONTH`` are ``SpendRefusedError("SPENDING_STOPPED")``
and nothing is written, until P1 is started again and reads its ledger back in a new
handle. Whoever finds that another of P1's writes failed (the send entrance: an approval's
use, P1's mark of the witness head) stops the handle with ``stop_spending``. Records of
what already happened (``CHARGE``, ``RELEASE``, the stops) are still tried. A read that
fails before a record was handed over does not stop the handle.

The stop is not one handle's (G19): a store that keeps a stop (``SpendingStopStore``:
P1's folder) keeps it for every handle on it, now and later, until P1 is started again
(a new process opens the folder again); another store leaves it to the handles of one
start (``LedgerStart``), until the next start reads the ledger back.

The start is always told (G16): every handle is opened with a ``LedgerStart``, made by
``LedgerStart.first()`` or ``LedgerStart.restart()``; there is no default, so no handle
exists that was "not told". The handles of one start of P1 are given the same object.

- A restart is held back as above, every time, also when nothing was put back: each
  restart goes through the restore gate and ``apply_restore``.
- A first start is for a ledger without records. When the first read made through a
  handle of that start shows a ledger that already holds records, the start was not a
  first start and its handles give no new spending, ever
  (``SpendRefusedError("NOT_FIRST_START")``); no extra read is made for this.
  ``record_first_start`` writes the record ``FIRST_START`` (the send entrance does so
  when it opens on a first start): the ledger takes it only as its first record and a
  start writes it once, so a ledger is taken by one first start, once.
- ``apply_restore`` ends with ``RESTORE_APPLIED``, which names the start that applied
  it. A restore decided at a witness head is applied once: a second application at that
  head is ``SpendRefusedError("RESTORE_ALREADY_APPLIED")`` and writes nothing (a start
  whose own application failed in the middle runs it again and completes it).

G20: ``allocate_from`` takes the ``Allocate`` body ``binding.allocation_for`` gives (was
GAP-14: the caller unpacked it). ``record_revocation`` writes ``REVOCATION_RECORDED``
(the send entrance does, between the witness's floor and the revocation book); it is
taken while spending is stopped, and only above every generation recorded before.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Literal

from agent_core.spend.chain import entry_hash, entry_message, seal
from agent_core.spend.checkpoint import SpendCheckpointStore, make_checkpoint, read_checkpoint
from agent_core.spend.errors import (
    SpendConflictError,
    SpendHoldNotSendableError,
    SpendIntegrityError,
    SpendRefusedError,
    SpendStopPendingError,
    SpendStoreError,
)
from agent_core.spend.signer import Signer
from agent_core.spend.state import SpendLedgerState, fold, fold_more, valid_ledger_id
from agent_core.spend.store import (
    AppendStatus,
    SpendingStopStore,
    SpendLedgerStore,
    StoreOutcomeUnknownError,
    StoreReadError,
    StoreWriteError,
)
from agent_core.spend.types import (
    Allocate,
    AllocationSeal,
    AppliedRestore,
    Body,
    CallHold,
    Charge,
    EnvelopeClose,
    EnvelopeOpen,
    FirstStartRecord,
    HoldNextMonth,
    HoldSettle,
    MonthResume,
    MonthStop,
    OutcomeUnknown,
    Release,
    RestoreResume,
    RevocationRecorded,
    Signature,
    SignedEntry,
    UsageFloor,
    idempotency_key,
)

MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class RestoreApplied:
    """What one ``SpendLedger.apply_restore`` wrote (G13): the allocations it sealed, the
    months it raised to their floor and the envelopes it closed."""

    sealed: tuple[str, ...]
    floors: tuple[str, ...]
    closed: tuple[str, ...]
    unknown: tuple[str, ...] = ()  # G21: the holds and charges recorded OUTCOME_UNKNOWN


_MADE = object()
_SPENDING = ("ALLOCATE", "CALL_HOLD", "HOLD_NEXT_MONTH")


class LedgerStart:
    """One start of P1, as the ledger handles opened in it know it (G16).

    Made by ``LedgerStart.first()`` (the first start: the ledger holds no record) or
    ``LedgerStart.restart()`` (every other start); a handle cannot be opened without
    one. The handles of one start share it: what one of them learns or applies (the
    first look at the store, the restore) holds for all of them."""

    __slots__ = (
        "_first_look",
        "_first_recorded",
        "_kind",
        "_restore_pending",
        "_spending_stopped",
        "_start_id",
    )

    def __init__(self, kind: Literal["FIRST", "RESTART"], made: object = None) -> None:
        if made is not _MADE or kind not in ("FIRST", "RESTART"):
            raise TypeError("LedgerStart.first() or LedgerStart.restart()")
        self._kind = kind
        self._restore_pending = kind == "RESTART"
        self._first_look: int | None = None  # the head seq of the first read
        self._first_recorded = False
        self._spending_stopped: str | None = None
        self._start_id = secrets.token_hex(16)

    @classmethod
    def first(cls) -> LedgerStart:
        return cls("FIRST", _MADE)

    @classmethod
    def restart(cls) -> LedgerStart:
        return cls("RESTART", _MADE)

    @property
    def kind(self) -> Literal["FIRST", "RESTART"]:
        return self._kind

    @property
    def start_id(self) -> str:
        """Names this start in the records ``FIRST_START`` and ``RESTORE_APPLIED``."""
        return self._start_id

    @property
    def after_restart(self) -> bool:
        return self._kind == "RESTART"

    @property
    def restore_pending(self) -> bool:
        """A restart no restore was applied in yet: no new spending."""
        return self._restore_pending

    @property
    def not_first(self) -> bool:
        """Told to be a first start, but its first read found a ledger with records:
        no new spending, ever."""
        return self._kind == "FIRST" and bool(self._first_look)

    @property
    def spending_stopped(self) -> str | None:
        """G19: why the handles of this start give no new spending any more, or None."""
        return self._spending_stopped

    def _stop_spending(self, reason: str) -> None:
        if self._spending_stopped is None:
            self._spending_stopped = reason

    def _looked(self, head_seq: int) -> None:
        if self._first_look is None:
            self._first_look = head_seq


_STOP_PENDING = {
    "USAGE_FLOOR": "FLOORED_STOP_PENDING",
    "ALLOCATION_SEAL": "SEALED_STOP_PENDING",
    "CHARGE": "CHARGED_STOP_PENDING",
    "HOLD_NEXT_MONTH": "HELD_STOP_PENDING",
    "HOLD_SETTLE": "SETTLED_STOP_PENDING",
}


class SpendLedger:
    """One writer handle on a Spend Ledger store. Several handles may share a store.

    ``start`` (G16, required: there is no default) is the start of P1 this handle is
    opened in; see ``LedgerStart`` and the module's text.

    ``ledger_id`` names this ledger (G06d); it is required with ``owner_verifier``,
    because the owner's ``MONTH_RESUME`` signature covers it. Each ledger needs its
    own id: two ledgers given the same id are one ledger to the owner's signature.

    ``checkpoint`` (G06e) keeps the verified mark across restarts; one handle per
    checkpoint (a second handle saving an older mark only makes the next restart read
    more)."""

    def __init__(
        self,
        *,
        store: SpendLedgerStore,
        signer: Signer,
        verifier: Signer | None = None,
        owner_verifier: Signer | None = None,
        ledger_id: str | None = None,
        checkpoint: SpendCheckpointStore | None = None,
        start: LedgerStart,
    ) -> None:
        if type(start) is not LedgerStart:
            raise TypeError("start")
        self._store = store
        self._signer = signer
        self._verifier = verifier if verifier is not None else signer
        if owner_verifier is not None and owner_verifier.key_id in (
            signer.key_id,
            self._verifier.key_id,
        ):
            raise ValueError("OWNER_KEY_IS_P1")
        if owner_verifier is not None and ledger_id is None:
            raise ValueError("LEDGER_ID_REQUIRED")
        self._owner = owner_verifier
        self._ledger_id = None if ledger_id is None else valid_ledger_id(ledger_id)
        self._checkpoint = checkpoint
        self._mark: SpendLedgerState | None = None
        self._saved_head = -1
        self._start = start

    @property
    def ledger_id(self) -> str | None:
        return self._ledger_id

    @property
    def start(self) -> LedgerStart:
        return self._start

    @property
    def after_restart(self) -> bool:
        """This handle was opened in a start of P1 that is not its first (G15)."""
        return self._start.after_restart

    @property
    def restore_pending(self) -> bool:
        """G15: opened in a restart no restore was applied in yet: it gives no
        ``ALLOCATE``, ``CALL_HOLD`` or ``HOLD_NEXT_MONTH``."""
        return self._start.restore_pending

    @property
    def spending_stopped(self) -> str | None:
        """G18: why this handle gives no new spending any more (a write that failed), or
        None."""
        store = self._store
        if isinstance(store, SpendingStopStore):  # G19: the folder's stop
            held = store.spending_stopped
            if held is not None:
                return held
        return self._start.spending_stopped

    def stop_spending(self, reason: str) -> None:
        """G18: give no new spending from now on (see the module text). The first reason
        is kept. G19: the stop is kept by the store when it keeps one (P1's folder: every
        handle on it, now and later), else by this handle's start (every handle of it)."""
        if not reason:
            raise ValueError("reason")
        if isinstance(self._store, SpendingStopStore):
            self._store.stop_spending(reason)
        self._start._stop_spending(reason)

    def _no_spending_before_the_restore(self) -> None:
        if self.spending_stopped is not None:  # G19: the stop is said first
            raise SpendRefusedError("SPENDING_STOPPED")
        if self._start.restore_pending:
            raise SpendRefusedError("RESTORE_NOT_APPLIED")

    def state(self) -> SpendLedgerState:
        base = self._mark if self._mark is not None else self._load()
        from_seq = base.head_seq if base is not None and base.head_seq > 0 else 1
        try:
            entries = self._store.read(from_seq)
        except StoreReadError as exc:
            if exc.partial:
                self._advance(base, exc.partial)  # what was received and verified stays
            raise SpendStoreError("UNAVAILABLE") from exc
        except Exception as exc:  # outside the store's contract: fail closed (G06b)
            raise SpendStoreError("UNAVAILABLE") from exc
        state = self._advance(base, entries)
        self._start._looked(state.head_seq)  # G16: the first look of this start
        return state

    def record_first_start(self) -> SignedEntry:
        """G16: record that this handle's start, a first start, took this ledger
        (``FIRST_START``). ``SpendRefusedError``: ``NOT_FIRST_START`` (the handle was
        opened in a restart), ``LEDGER_NOT_EMPTY`` (the ledger holds a record: this is
        not its first start), ``FIRST_START_RECORDED`` (this start recorded it already,
        or another start did). Nothing is written then."""
        start = self._start
        if start.kind != "FIRST":
            raise SpendRefusedError("NOT_FIRST_START")
        if start._first_recorded:
            raise SpendRefusedError("FIRST_START_RECORDED")
        try:
            entry = self._write(FirstStartRecord(start_id=start.start_id))
        except SpendConflictError:
            raise SpendRefusedError("FIRST_START_RECORDED") from None
        start._first_recorded = True
        return entry

    # ---------------------------------------------------------------- the mark (G06e)

    def _advance(
        self, base: SpendLedgerState | None, entries: tuple[SignedEntry, ...]
    ) -> SpendLedgerState:
        if base is None:
            state = fold(
                entries, self._verifier, owner_verifier=self._owner, ledger_id=self._ledger_id
            )
        else:
            rest = self._after_mark(base, entries)
            state = fold_more(base, rest, self._verifier) if rest else base
        self._mark = state
        self._save(state)
        return state

    def _after_mark(
        self, base: SpendLedgerState, entries: tuple[SignedEntry, ...]
    ) -> tuple[SignedEntry, ...]:
        """The records after the mark, once the first one read is the mark's own."""
        head = base.head_entry
        if head is None:
            return entries
        if not entries:
            raise SpendIntegrityError("MARK_MISSING", head.seq)
        first = entries[0]
        if first != head:
            if first.seq != head.seq:
                raise SpendIntegrityError("SEQ", head.seq)
            if first.prev_hash != head.prev_hash:
                raise SpendIntegrityError("PREV_HASH", head.seq)
            if not self._verifier.verify(entry_message(first), first.signature):
                raise SpendIntegrityError("SIGNATURE", head.seq)
            raise SpendIntegrityError("MARK_MISMATCH", head.seq)
        return entries[1:]

    def _load(self) -> SpendLedgerState | None:
        if self._checkpoint is None:
            return None
        try:
            data = self._checkpoint.load()
        except Exception as exc:  # any failure to load: the Run does not start
            raise SpendStoreError("CHECKPOINT_UNAVAILABLE") from exc
        if data is None:
            return None
        state = read_checkpoint(
            data, self._verifier, owner_verifier=self._owner, ledger_id=self._ledger_id
        )
        self._saved_head = state.head_seq
        return state

    def _save(self, state: SpendLedgerState) -> None:
        if self._checkpoint is None or state.head_seq == self._saved_head:
            return
        data = make_checkpoint(state, self._signer)
        try:
            self._checkpoint.save(data)
        except Exception as exc:  # any failure to save: the Run does not start
            raise SpendStoreError("CHECKPOINT_UNAVAILABLE") from exc
        self._saved_head = state.head_seq

    # ---------------------------------------------------------------- writes

    def open_envelope(
        self, *, envelope_id: str, env_id: str, month: str, amount: int, monthly_cap: int
    ) -> SignedEntry:
        return self._write(
            EnvelopeOpen(
                envelope_id=envelope_id,
                env_id=env_id,
                month=month,
                amount=amount,
                monthly_cap=monthly_cap,
            )
        )

    def close_envelope(self, *, envelope_id: str) -> SignedEntry:
        return self._write(EnvelopeClose(envelope_id=envelope_id))

    def allocate(
        self,
        *,
        alloc_id: str,
        run_plan_id: str,
        run_id: str,
        env_id: str,
        month: str,
        amount_max: int,
    ) -> SignedEntry:
        self._no_spending_before_the_restore()
        return self._write(
            Allocate(
                alloc_id=alloc_id,
                run_plan_id=run_plan_id,
                run_id=run_id,
                env_id=env_id,
                month=month,
                amount_max=amount_max,
            )
        )

    def allocate_from(self, body: Allocate) -> SignedEntry:
        """G20: ``allocate`` with the body ``allocation_for`` gives (was GAP-14)."""
        if type(body) is not Allocate:
            raise TypeError("Allocate")
        self._no_spending_before_the_restore()
        return self._write(body)

    def record_revocation(
        self, *, revocation_gen: int, cause: str, scopes: Collection[str]
    ) -> SignedEntry:
        """G20: record a revocation at ``revocation_gen`` (``REVOCATION_RECORDED``)."""
        if isinstance(scopes, str):
            raise TypeError("scopes")  # one string is not a set of scope names
        return self._write(
            RevocationRecorded(
                revocation_gen=revocation_gen, cause=cause, scopes=tuple(sorted(set(scopes)))
            )
        )

    def charge(
        self, *, alloc_id: str, charge_id: str, actual_confirmed: int, pending_unknown: int
    ) -> SignedEntry:
        return self._write_then_stops(
            Charge(
                alloc_id=alloc_id,
                charge_id=charge_id,
                actual_confirmed=actual_confirmed,
                pending_unknown=pending_unknown,
            )
        )

    def release(self, *, alloc_id: str, release_id: str, release_amount: int) -> SignedEntry:
        return self._write(
            Release(alloc_id=alloc_id, release_id=release_id, release_amount=release_amount)
        )

    def hold_call(self, *, alloc_id: str, hold_id: str, month: str, amount: int) -> SignedEntry:
        """G12: hold ``amount`` (the call's largest cost) of ``alloc_id`` for one call made
        in the budget month ``month``, before it is sent. The call may be sent only when
        this returns. ``SpendRefusedError`` when the ledger does not give the hold:
        ``UNKNOWN_ALLOCATION``, ``ALLOCATION_RELEASED``, ``HOLD_MONTH_MISMATCH``,
        ``MONTH_STOPPED``, ``ABOVE_ALLOCATION`` or ``OVER_MONTH_CAP``; nothing is written.
        The hold is the allocation's ``pending_unknown`` from then on: the ``CHARGE``
        after the call sets the totals (an answered call's real cost, a call that was
        not sent without its hold, a call whose outcome is unknown with it kept).

        G13: also refused are a hold of 0 (``HOLD_AMOUNT_ZERO``), a hold on a sealed
        allocation (``ABOVE_ALLOCATION``; after a restore) and one whose envelope is
        closed (``ENVELOPE_NOT_OPEN``). A ``hold_id`` is good for one call: asked again
        before anything else was recorded for its allocation, the same record comes
        back; once the allocation was charged, released or sealed after it, the hold is
        over and the id is refused (``HOLD_SETTLED``), so a second call cannot ride on
        the first call's hold. The caller takes a new hold under a new id."""

        def not_settled(state: SpendLedgerState) -> None:
            if state.call_hold_settled(hold_id):
                raise SpendRefusedError("HOLD_SETTLED")

        self._no_spending_before_the_restore()
        body = CallHold(alloc_id=alloc_id, hold_id=hold_id, month=month, amount=amount)
        return self._write(body, found_guard=not_settled)

    def seal_allocation(self, *, alloc_id: str, witness_seq: int, witness_hash: str) -> SignedEntry:
        """G13: record that a restore, decided at the witness head ``witness_seq`` /
        ``witness_hash``, found ``alloc_id`` not released. Its whole amount counts as
        used from then on and it takes no new hold (``ALLOCATION_SEAL``).
        ``SpendRefusedError``: ``UNKNOWN_ALLOCATION``, ``ALLOCATION_RELEASED``. The same
        seal again is found by its key (allocation and witness seq) and changes
        nothing; another hash under that key is a ``SpendConflictError``. The month stop
        it may owe is written after it."""
        return self._write_then_stops(
            AllocationSeal(alloc_id=alloc_id, witness_seq=witness_seq, witness_hash=witness_hash)
        )

    def apply_restore(
        self,
        *,
        witness_seq: int,
        witness_hash: str,
        usage_floor: Mapping[str, int],
        void_envelopes: Collection[str],
    ) -> RestoreApplied:
        """G13: put a restore's corrections into this (restored) ledger, decided at the
        witness head ``witness_seq`` / ``witness_hash`` (the restore gate's
        ``witness_head`` / ``witness_head_hash``, ``usage_floor`` and ``void_envelopes``):

        1. every allocation without a release is sealed (``seal_allocation``): what was
           spent of it after the backup is not known, so all of it counts and none of it
           is handed out again;
        2. every month whose usage in this ledger is below its floor gets a
           ``USAGE_FLOOR`` record;
        3. every void envelope that is open is closed (one this ledger does not hold is
           passed over: nothing can be allocated from it);
        4. G15: the record ``RESTORE_APPLIED`` for this witness head is written (the
           ledger takes it only when step 1 left no allocation open), and the handles
           of this restart give new spending from then on.

        Nothing here is refused by a stop. Run again after a failure in the middle, it
        writes only what is missing. Returns what this call wrote.

        G16: a restore is applied once at a witness head. When ``RESTORE_APPLIED`` for
        this head is already in the ledger -- written by another start, or by this
        start in a call that ended -- ``SpendRefusedError("RESTORE_ALREADY_APPLIED")``
        and nothing is written. (Another hash under that seq is a ``SpendConflictError``,
        as for the other records.) The head is checked before anything is written."""
        # the witness head in the records' own form, before anything is read or written
        start = self._start
        applied = AppliedRestore(
            witness_seq=witness_seq, witness_hash=witness_hash, start_id=start.start_id
        )
        seq, digest = applied.witness_seq, applied.witness_hash
        found = self.state().entry_by_key(idempotency_key(applied))
        if found is not None:
            body = found.body
            if not isinstance(body, AppliedRestore) or body.witness_hash != digest:
                raise SpendConflictError(found.idempotency_key)
            if body.start_id != start.start_id or not start.restore_pending:
                raise SpendRefusedError("RESTORE_ALREADY_APPLIED")
        floors = [
            UsageFloor(month=month, floor=usage_floor[month], witness_seq=seq, witness_hash=digest)
            for month in sorted(usage_floor)
        ]
        unknown: list[str] = []
        for subject, ref_id, alloc_id, amount in self.state().open_sends():
            mark = OutcomeUnknown(
                subject=subject,
                ref_id=ref_id,
                alloc_id=alloc_id,
                amount=amount,
                witness_seq=seq,
                witness_hash=digest,
            )
            new = self.state().entry_by_key(idempotency_key(mark)) is None
            self._write(mark)
            if new:
                unknown.append(ref_id)
        sealed: list[str] = []
        for view in self.state().allocations():
            if view.release_done:
                continue
            seal_body = AllocationSeal(alloc_id=view.alloc_id, witness_seq=seq, witness_hash=digest)
            new = self.state().entry_by_key(idempotency_key(seal_body)) is None
            self._write_then_stops(seal_body)
            if new:
                sealed.append(view.alloc_id)
        floored: list[str] = []
        for floor in floors:
            state = self.state()
            if state.entry_by_key(idempotency_key(floor)) is not None:
                self._write_then_stops(floor)  # the same record, or a conflict
            elif state.month_usage(floor.month) < floor.floor:
                self._write_then_stops(floor)
                floored.append(floor.month)
        closed: list[str] = []
        for envelope_id in sorted(void_envelopes):
            if self.state().envelope_state(envelope_id) == "OPEN":
                self.close_envelope(envelope_id=envelope_id)
                closed.append(envelope_id)
        self._write(applied)
        start._restore_pending = False
        return RestoreApplied(
            sealed=tuple(sealed),
            floors=tuple(floored),
            closed=tuple(closed),
            unknown=tuple(sorted(unknown)),
        )

    def resume_after_restore(self, *, witness_seq: int, owner_signature: Signature) -> SignedEntry:
        """G21 (E 21.3 R12): record the owner's ``RESTORE_RESUME`` of the restore applied
        at the witness head ``witness_seq``. The owner signs
        ``chain.restore_resume_message`` with this ledger's ``ledger_id``, the witness
        seq and the hash of that restore's ``RESTORE_APPLIED`` record; the ledger checks
        it as it checks a ``MONTH_RESUME``. ``SpendRefusedError``: ``NOT_RECOVERING`` (no
        restore applied at that head), ``OWNER_UNVERIFIABLE``, ``OWNER_KEY_IS_P1``,
        ``OWNER_SIGNATURE``. It starts nothing: the Runs of before the restore stay
        sealed, and a new Run needs a new approval."""
        if self._ledger_id is None:
            raise SpendRefusedError("OWNER_UNVERIFIABLE")
        applied = self.state().entry_by_key(f"restore_applied:{witness_seq}")
        if applied is None:
            raise SpendRefusedError("NOT_RECOVERING")
        return self._write(
            RestoreResume(
                ledger_id=self._ledger_id,
                witness_seq=witness_seq,
                applied_hash=entry_hash(applied),
                owner_signature=owner_signature,
            )
        )

    def restore_resumed(self, witness_seq: int) -> bool:
        """G21: whether the owner's ``RESTORE_RESUME`` of the restore applied at the
        witness head ``witness_seq`` is in this ledger."""
        return self.state().entry_by_key(f"restore_resume:{witness_seq}") is not None

    def record_usage_floor(
        self, *, month: str, floor: int, witness_seq: int, witness_hash: str
    ) -> SignedEntry:
        """G12: record that a restore found ``month`` used up to ``floor`` (the restore
        gate's ``usage_floor``), decided at the witness head ``witness_seq`` /
        ``witness_hash``. The month's count is raised to the floor if it is below and
        never lowered; the same record again is found by its key (month and witness
        seq) and adds nothing, and another floor under that key is a
        ``SpendConflictError``. The month stop it may owe is written after it."""
        return self._write_then_stops(
            UsageFloor(month=month, floor=floor, witness_seq=witness_seq, witness_hash=witness_hash)
        )

    def hold_next_month(
        self, *, hold_id: str, alloc_id: str, month: str, call_id: str, amount: int
    ) -> SignedEntry:
        """G04 decision 3: hold ``amount`` in the later ``month`` for the call ``call_id``
        of ``alloc_id`` that may be billed there. One hold per call (G06c).

        The call may be sent only when this returns (G06d part 4). Every exception means
        it is not sent: the hold is not written, or it is written but its month stop is
        left to write (``SpendStopPendingError``, ``HELD_STOP_PENDING``), or it is written
        and its month is stopped (``SpendHoldNotSendableError``, ``HOLD_MONTH_STOPPED``;
        a hold is a record and is never refused by a stop). Calling it again gives the
        same answer while the month is stopped.

        A settled hold is not used again (G06f, Q14 3-1): when the hold found is settled
        (``settle_unsent_hold`` or ``settle_hold``), ``SpendRefusedError("HOLD_SETTLED")``,
        whether or not its month is stopped. The caller asks for a new hold with a new
        ``call_id``, judged on the month's stop and cap as they are then."""
        self._no_spending_before_the_restore()
        entry = self._write_then_stops(
            HoldNextMonth(
                hold_id=hold_id, alloc_id=alloc_id, month=month, call_id=call_id, amount=amount
            )
        )
        state = self.state()
        view = state.hold(hold_id)
        if view is None or view.settled:
            raise SpendRefusedError("HOLD_SETTLED")
        if state.outcome_unknown(hold_id):
            raise SpendRefusedError("OUTCOME_UNKNOWN")  # G21 (R9): never sent again
        if state.month_stopped(month):
            raise SpendHoldNotSendableError("HOLD_MONTH_STOPPED", entry=entry, month=month)
        return entry

    def settle_hold(self, *, hold_id: str, settle_id: str, kept: int) -> SignedEntry:
        return self._write_then_stops(HoldSettle(hold_id=hold_id, settle_id=settle_id, kept=kept))

    def settle_unsent_hold(self, *, hold_id: str, settle_id: str) -> SignedEntry:
        """Reconciliation of a call that was not sent (G06e, the decision on G06d part 4's
        point 1): its hold is settled with ``kept=0``, so it no longer counts in its month.
        Only for a hold the ledger shows was not sent (``HoldView.unsent``: written while
        its month was stopped, no ``MONTH_RESUME`` of that month since); checked on the
        state each append is made on. Otherwise ``SpendRefusedError``: ``UNKNOWN_HOLD``,
        ``HOLD_SETTLED`` or ``HOLD_MAY_HAVE_BEEN_SENT``."""

        def unsent(state: SpendLedgerState) -> None:
            view = state.hold(hold_id)
            if view is None:
                raise SpendRefusedError("UNKNOWN_HOLD")
            if view.settled:
                raise SpendRefusedError("HOLD_SETTLED")
            if not view.unsent:
                raise SpendRefusedError("HOLD_MAY_HAVE_BEEN_SENT")

        body = HoldSettle(hold_id=hold_id, settle_id=settle_id, kept=0)
        return self._write_then_stops(body, guard=unsent)

    def write_owed_stops(self) -> tuple[SignedEntry, ...]:
        """Record every month stop the ledger owes (G06b). An owed stop already stops
        its month; this writes it down. Returns the stops written or found."""
        written: list[SignedEntry] = []
        for _ in range(MAX_ATTEMPTS):
            owed = self.state().owed_stops()
            if not owed:
                return tuple(written)
            for stop in owed:
                written.append(self._write(stop))
        raise SpendStoreError("NOT_CONFIRMED")

    def resume_month(
        self, *, month: str, stop_no: int, stop_hash: str, owner_signature: Signature
    ) -> SignedEntry:
        """Record the owner's ``MONTH_RESUME`` of the month's stop ``stop_no``. Accepted
        only while the month's ``actual + pending`` and holds fit its monthly cap. The
        owner signs ``chain.month_resume_message`` with this ledger's ``ledger_id``. The
        stops owed (in any month) are written first."""
        if self._ledger_id is None:
            raise SpendRefusedError("OWNER_UNVERIFIABLE")
        self.write_owed_stops()
        return self._write(
            MonthResume(
                ledger_id=self._ledger_id,
                month=month,
                stop_no=stop_no,
                stop_hash=stop_hash,
                owner_signature=owner_signature,
            )
        )

    def move_envelope(
        self,
        *,
        old_envelope_id: str,
        new_envelope_id: str,
        new_env_id: str,
        month: str,
        amount: int,
        monthly_cap: int,
    ) -> tuple[SignedEntry, SignedEntry]:
        """E 34.3: moving an environment inside a month closes the old envelope and
        opens a new one. The old envelope's allocations keep counting toward the
        month, so the new amount fits only in what is left of the monthly cap."""
        closed = self.close_envelope(envelope_id=old_envelope_id)
        opened = self.open_envelope(
            envelope_id=new_envelope_id,
            env_id=new_env_id,
            month=month,
            amount=amount,
            monthly_cap=monthly_cap,
        )
        return closed, opened

    # ---------------------------------------------------------------- core

    def _write_then_stops(
        self,
        body: Charge | HoldNextMonth | HoldSettle | UsageFloor | AllocationSeal,
        guard: Callable[[SpendLedgerState], None] | None = None,
    ) -> SignedEntry:
        entry = self._write(body, guard)
        try:
            self.write_owed_stops()
        except SpendStoreError as exc:
            # The record is stored; only its stop is left (G06d). Other errors (a ledger
            # that fails its checks, a refusal, a conflict) are not wrapped.
            raise SpendStopPendingError(
                _STOP_PENDING[body.kind], entry=entry, store_reason=exc.reason
            ) from exc
        return entry

    def _write(
        self,
        body: Body | MonthStop | MonthResume,
        guard: Callable[[SpendLedgerState], None] | None = None,
        found_guard: Callable[[SpendLedgerState], None] | None = None,
    ) -> SignedEntry:
        """``guard`` is asked before a new record is appended; ``found_guard`` (G13) before
        a record already stored under the key is handed back, on the state it is in."""
        if body.kind in _SPENDING and self.spending_stopped is not None:
            raise SpendRefusedError("SPENDING_STOPPED")  # G18; nothing is written
        handed = [False]
        try:
            return self._write_once(body, guard, found_guard, handed)
        except SpendStoreError as exc:
            if handed[0]:  # G18: a record went to the store and the write failed
                self.stop_spending(exc.reason)
            raise

    def _write_once(
        self,
        body: Body | MonthStop | MonthResume,
        guard: Callable[[SpendLedgerState], None] | None,
        found_guard: Callable[[SpendLedgerState], None] | None,
        handed: list[bool],
    ) -> SignedEntry:
        key = idempotency_key(body)
        for _ in range(MAX_ATTEMPTS):
            state = self.state()
            if body.kind in _SPENDING and self._start.not_first:
                raise SpendRefusedError("NOT_FIRST_START")  # G16; nothing is written
            found = state.entry_by_key(key)
            if found is not None:
                if found_guard is not None:
                    found_guard(state)
                return _same(found, body)
            if guard is not None:
                guard(state)  # on the state this append is made on (G06e)
            state.check(body)
            entry = seal(
                seq=state.head_seq + 1, prev_hash=state.head_hash, body=body, signer=self._signer
            )
            handed[0] = True
            try:
                result = self._store.append_conditional(entry, state.head_seq)
            except StoreWriteError as exc:
                raise SpendStoreError("WRITE_FAILED") from exc
            except StoreOutcomeUnknownError:
                continue
            except Exception as exc:  # outside the store's contract: outcome unknown (G06b)
                raise SpendStoreError("STORE_ERROR") from exc
            if result.status is AppendStatus.APPENDED:
                if result.head_seq != entry.seq:
                    continue  # an APPENDED for another seq is not trusted: read it back
                return entry
            if result.status is AppendStatus.DUPLICATE:
                if result.existing is None:
                    raise SpendStoreError("BAD_RESPONSE")
                self._verify_answer(result.existing, key)
                if found_guard is not None:
                    found_guard(self.state())
                return _same(result.existing, body)
        return self._confirmed(key, body, found_guard)

    def _verify_answer(self, existing: SignedEntry, key: str) -> None:
        """A DUPLICATE record is used only if it is the key's record, signed by P1."""
        if existing.idempotency_key != key:
            raise SpendStoreError("DUPLICATE_NOT_VERIFIED")
        if not self._verifier.verify(entry_message(existing), existing.signature):
            raise SpendStoreError("DUPLICATE_NOT_VERIFIED")

    def _confirmed(
        self,
        key: str,
        body: Body | MonthStop | MonthResume,
        found_guard: Callable[[SpendLedgerState], None] | None = None,
    ) -> SignedEntry:
        state = self.state()
        found = state.entry_by_key(key)
        if found is None:
            raise SpendStoreError("NOT_CONFIRMED")
        if found_guard is not None:
            found_guard(state)
        return _same(found, body)


def _same(found: SignedEntry, body: Body | MonthStop | MonthResume) -> SignedEntry:
    if found.body != body:
        raise SpendConflictError(found.idempotency_key)
    return found


__all__ = ["MAX_ATTEMPTS", "RestoreApplied", "SpendLedger", "SpendLedgerState"]
