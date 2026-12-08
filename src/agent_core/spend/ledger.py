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
"""

from __future__ import annotations

from agent_core.spend.chain import entry_message, seal
from agent_core.spend.errors import (
    SpendConflictError,
    SpendHoldNotSendableError,
    SpendRefusedError,
    SpendStopPendingError,
    SpendStoreError,
)
from agent_core.spend.signer import Signer
from agent_core.spend.state import SpendLedgerState, fold, valid_ledger_id
from agent_core.spend.store import (
    AppendStatus,
    SpendLedgerStore,
    StoreOutcomeUnknownError,
    StoreReadError,
    StoreWriteError,
)
from agent_core.spend.types import (
    Allocate,
    Body,
    Charge,
    EnvelopeClose,
    EnvelopeOpen,
    HoldNextMonth,
    HoldSettle,
    MonthResume,
    MonthStop,
    Release,
    Signature,
    SignedEntry,
    idempotency_key,
)

MAX_ATTEMPTS = 3

_STOP_PENDING = {
    "CHARGE": "CHARGED_STOP_PENDING",
    "HOLD_NEXT_MONTH": "HELD_STOP_PENDING",
    "HOLD_SETTLE": "SETTLED_STOP_PENDING",
}


class SpendLedger:
    """One writer handle on a Spend Ledger store. Several handles may share a store.

    ``ledger_id`` names this ledger (G06d); it is required with ``owner_verifier``,
    because the owner's ``MONTH_RESUME`` signature covers it. Each ledger needs its
    own id: two ledgers given the same id are one ledger to the owner's signature."""

    def __init__(
        self,
        *,
        store: SpendLedgerStore,
        signer: Signer,
        verifier: Signer | None = None,
        owner_verifier: Signer | None = None,
        ledger_id: str | None = None,
    ) -> None:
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

    @property
    def ledger_id(self) -> str | None:
        return self._ledger_id

    def state(self) -> SpendLedgerState:
        try:
            entries = self._store.read(1)
        except StoreReadError as exc:
            raise SpendStoreError("UNAVAILABLE") from exc
        except Exception as exc:  # outside the store's contract: fail closed (G06b)
            raise SpendStoreError("UNAVAILABLE") from exc
        return fold(entries, self._verifier, owner_verifier=self._owner, ledger_id=self._ledger_id)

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
        same answer while the month is stopped."""
        entry = self._write_then_stops(
            HoldNextMonth(
                hold_id=hold_id, alloc_id=alloc_id, month=month, call_id=call_id, amount=amount
            )
        )
        if self.state().month_stopped(month):
            raise SpendHoldNotSendableError("HOLD_MONTH_STOPPED", entry=entry, month=month)
        return entry

    def settle_hold(self, *, hold_id: str, settle_id: str, kept: int) -> SignedEntry:
        return self._write_then_stops(HoldSettle(hold_id=hold_id, settle_id=settle_id, kept=kept))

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

    def _write_then_stops(self, body: Charge | HoldNextMonth | HoldSettle) -> SignedEntry:
        entry = self._write(body)
        try:
            self.write_owed_stops()
        except SpendStoreError as exc:
            # The record is stored; only its stop is left (G06d). Other errors (a ledger
            # that fails its checks, a refusal, a conflict) are not wrapped.
            raise SpendStopPendingError(
                _STOP_PENDING[body.kind], entry=entry, store_reason=exc.reason
            ) from exc
        return entry

    def _write(self, body: Body | MonthStop | MonthResume) -> SignedEntry:
        key = idempotency_key(body)
        for _ in range(MAX_ATTEMPTS):
            state = self.state()
            found = state.entry_by_key(key)
            if found is not None:
                return _same(found, body)
            state.check(body)
            entry = seal(
                seq=state.head_seq + 1, prev_hash=state.head_hash, body=body, signer=self._signer
            )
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
                return _same(result.existing, body)
        return self._confirmed(key, body)

    def _verify_answer(self, existing: SignedEntry, key: str) -> None:
        """A DUPLICATE record is used only if it is the key's record, signed by P1."""
        if existing.idempotency_key != key:
            raise SpendStoreError("DUPLICATE_NOT_VERIFIED")
        if not self._verifier.verify(entry_message(existing), existing.signature):
            raise SpendStoreError("DUPLICATE_NOT_VERIFIED")

    def _confirmed(self, key: str, body: Body | MonthStop | MonthResume) -> SignedEntry:
        found = self.state().entry_by_key(key)
        if found is None:
            raise SpendStoreError("NOT_CONFIRMED")
        return _same(found, body)


def _same(found: SignedEntry, body: Body | MonthStop | MonthResume) -> SignedEntry:
    if found.body != body:
        raise SpendConflictError(found.idempotency_key)
    return found


__all__ = ["MAX_ATTEMPTS", "SpendLedger", "SpendLedgerState"]
