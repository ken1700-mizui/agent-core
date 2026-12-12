"""The state of the Spend Ledger, folded from its records, and its rules (E 34.2-34.6).

Usage of one allocation::

    usage = max(amount_max - released, actual_confirmed + pending_unknown)

This is E 34.2's ``actual_confirmed + pending_unknown + (the unreleased rest)``
with the rest never below 0: confirmed and pending cost always count in full,
also above the allocation (E 4.1), and a release frees only the unused amount
(E.Z37).

Rules (``SpendLedgerState.check``; a record that breaks one is refused):

- ``ENVELOPE_OPEN``: the month is not stopped; the environment has no open
  envelope for the month; the new amount plus what the month's other envelopes
  hold (an open one: the larger of its amount and its usage; a closed one: its
  usage) fits the monthly cap. The monthly cap of a month is the lowest
  ``monthly_cap`` of its envelopes: a cap can be lowered, never raised.
- ``ENVELOPE_CLOSE``: only an open envelope. Its allocations keep counting.
- ``ALLOCATE``: the run plan and the run have no allocation yet (E 30.2); the
  environment has an open envelope for that month; the month is not stopped;
  the month's usage plus ``amount_max`` fits the monthly cap and the envelope's
  rest is at least ``amount_max`` (E 34.3).
- ``CHARGE``: the allocation exists; ``actual_confirmed`` does not go down.
- ``RELEASE``: the allocation exists and has no release yet (one final release);
  ``release_amount <= amount_max - actual_confirmed - pending_unknown``.
- Overrun (E 4.1): an allocation whose ``actual_confirmed + pending_unknown`` is
  above ``amount_max`` is an overrun. Equal is not an overrun (the same boundary
  as the Journal ledger's U01 fix).
- Month stop (G06b, designer decision 1): the stop is a record, not the current
  values. After a ``CHARGE``, ``HOLD_NEXT_MONTH`` or ``HOLD_SETTLE``, a month that
  is not stopped owes a stop when (a) the charge leaves its allocation in overrun
  with more ``actual + pending`` than before (``ALLOCATION_OVERRUN``), or (b) the
  month's ``actual + pending`` plus its holds (``month_total``) is above the
  monthly cap and grew (``OVER_MONTH_CAP``). An owed stop already stops the month;
  the writer records it as ``MONTH_STOP`` (only when owed, with the owed reason
  and cause). A stopped month takes no ``ALLOCATE`` or ``ENVELOPE_OPEN`` until the
  next month or an owner-signed ``MONTH_RESUME`` of its last stop, accepted only
  while ``month_total`` is at most the monthly cap. The owner's signature covers the
  ledger's id (G06d): a reader checks it against its own ledger id
  (``LEDGER_MISMATCH``), so a signature lifts the stop of one ledger only.
- ``HOLD_NEXT_MONTH`` (G04 decision 3): the allocation exists; the hold's month is
  later than the allocation's; the amount is at most ``amount_max``; one hold per
  call of the allocation and month (G06c); the holds of the allocation (in every
  month; a settled one counts ``kept``) with the new one and the allocation's charged
  amount (``actual + pending``, G06e) sum to at most ``amount_max`` (G06d,
  ``HOLDS_ABOVE_ALLOCATION``). No cap and no stopped month
  refuses it: it records a call that has happened and may be billed to that month.
  ``HOLD_SETTLE``: once per hold; what it keeps (``kept``) stays counted in full. A
  hold counts toward its month's usage (its amount until settled, then ``kept``), so
  toward the monthly cap of every later ``ALLOCATE`` and every ``ENVELOPE_OPEN`` of
  that month. It uses no envelope's room. A hold written while its month is stopped,
  with no ``MONTH_RESUME`` of that month since, is ``unsent`` (G06e): every answer to
  its call was ``SpendHoldNotSendableError``, so the call was not sent. A
  ``MONTH_RESUME`` leaves a settled hold's ``unsent`` as it is (G06f): a settled hold's
  call is never answered again.
- ``CALL_HOLD`` (G12): the hold of one call before it is sent. The allocation exists
  (``UNKNOWN_ALLOCATION``) and has no release yet (``ALLOCATION_RELEASED``); the hold's
  month is the allocation's (``HOLD_MONTH_MISMATCH``; a later month takes
  ``HOLD_NEXT_MONTH``); the month is not stopped (``MONTH_STOPPED``); the allocation's
  ``actual + pending`` with the hold is at most ``amount_max`` (``ABOVE_ALLOCATION``);
  the month's ``month_total`` with the hold is at most the monthly cap
  (``OVER_MONTH_CAP``). Applied, it adds its amount to the allocation's
  ``pending_unknown``; the next ``CHARGE`` sets the totals as before. A ``CHARGE``
  stays a record of what has happened and is never refused by a stop or a cap.
  G13: the amount is at least 1 (``HOLD_AMOUNT_ZERO``); a sealed allocation takes no
  hold (``ABOVE_ALLOCATION``: nothing of it is left); the allocation's envelope is open
  (``ENVELOPE_NOT_OPEN``). The id of a hold is settled by the next ``CHARGE``,
  ``RELEASE`` or ``ALLOCATION_SEAL`` of its allocation (``call_hold_settled``): the
  writer refuses to hand a settled hold out again (``HOLD_SETTLED``).
- ``ALLOCATION_SEAL`` (G13): a restore's mark on an allocation the restored ledger has
  not released (``UNKNOWN_ALLOCATION``, ``ALLOCATION_RELEASED`` otherwise). What its Run
  spent after the backup is not known: ``pending_unknown`` is raised to
  ``amount_max - actual_confirmed`` if it is below (never lowered), so the whole
  allocation counts in ``month_total``, and the month stop this may owe is latched as
  for a ``CHARGE``. From then on the allocation takes no ``CALL_HOLD`` and no
  ``HOLD_NEXT_MONTH``: a seal is never lifted. Not refused by a stop.
  G16 (review P136): what a sealed allocation counts never goes below what it counted
  when it was sealed (``seal_floor``, its ``actual + pending`` right after the seal). A
  later ``CHARGE`` is still taken (it records what happened), and when its two sums are
  below the seal's amount, ``pending_unknown`` is kept up to it. A ``RELEASE`` of a
  sealed allocation is refused (``ALLOCATION_SEALED``): nothing of it is given back.
- ``USAGE_FLOOR`` (G12): a restore's count of a month, tied to a witness record. When
  the month's usage is below the floor, the difference is kept as the month's extra and
  counts in ``month_usage`` and ``month_total`` from then on, so toward every later
  ``ALLOCATE``, ``ENVELOPE_OPEN``, ``CALL_HOLD`` and ``MONTH_RESUME`` of the month and
  toward its stop. A floor at or below the usage changes nothing; nothing lowers it.
  G16: the largest floor recorded for a month also stays as a lower bound of
  ``month_usage``, whatever is recorded later (a hold settled, a charge): the month's
  usage is never below the records' own count and never below a floor.
- ``RESTORE_APPLIED`` (G15): the last record of a restore's application, tied to the
  witness head the restore was decided at. Taken only when every allocation is released
  or sealed (``RESTORE_NOT_COMPLETE`` otherwise); it moves no sum and owes no stop. What
  it is for is the writer's rule: a handle opened after a restart gives no new spending
  before this record (``SpendLedger``, ``RESTORE_NOT_APPLIED``).
- ``FIRST_START`` (G16): a first start took this ledger. Taken only as the ledger's
  first record (``LEDGER_NOT_EMPTY`` otherwise), so once; it moves no sum.
- ``REVOCATION_RECORDED`` (G20): a revocation of P1's, at a generation above every
  earlier one in the ledger (``REVOCATION_NOT_RAISED`` otherwise); it moves no sum.
  ``revocation_gen`` is the largest recorded (0 for none).
- Every sum is checked against 2**63 - 1 (``AMOUNT_OVERFLOW``; E 4.3).

``fold`` reads a stored ledger: ``seq`` from 1 without gaps, each ``prev_hash``
equal to the hash of the record before, every signature, every key following its
body and used once, and every record valid against the state before it. Any failure is a
``SpendIntegrityError``, also an exception while a checked record is applied (G06d:
``RULE:<reason>`` or ``APPLY_ERROR``). A truncated or wholly older ledger passes ``fold``; only
the external witness (E 21.4, G09) finds it.

``fold_more`` (G06e) goes on from a folded state with the records that follow it, with
the same checks, on a copy: the state it was given does not change. The checkpoint
body (``to_checkpoint_body`` / ``from_checkpoint_body``) is the whole folded state.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any, Literal

from pydantic import TypeAdapter, ValidationError

from agent_core.spend.chain import (
    GENESIS_HASH,
    entry_hash,
    entry_message,
    merkle_root,
    month_resume_message,
    restore_resume_message,
)
from agent_core.spend.errors import SpendIntegrityError, SpendRefusedError
from agent_core.spend.signer import Signer
from agent_core.spend.types import (
    MAX_AMOUNT,
    Allocate,
    AllocationSeal,
    AnyBody,
    AppliedRestore,
    CallHold,
    Charge,
    EnvelopeClose,
    EnvelopeOpen,
    FirstStartRecord,
    HoldNextMonth,
    HoldSettle,
    Ident,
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


def _add(*values: int) -> int:
    total = 0
    for value in values:
        total += value
        if total > MAX_AMOUNT:
            raise SpendRefusedError("AMOUNT_OVERFLOW")
    return total


@dataclass
class _Alloc:
    alloc_id: str
    run_plan_id: str
    run_id: str
    env_id: str
    envelope_id: str
    month: str
    amount_max: int
    actual: int = 0
    pending: int = 0
    released: int = 0
    release_done: bool = False
    sealed: bool = False  # G13: no new hold, ever
    seal_floor: int = 0  # G16: ``actual + pending`` right after the seal; never below it


@dataclass
class _CallHold:
    """G13: the id of a ``CALL_HOLD`` and whether its allocation was charged, released
    or sealed since (the hold is over; its id is not handed out again)."""

    hold_id: str
    alloc_id: str
    settled: bool = False


@dataclass
class _Envelope:
    envelope_id: str
    env_id: str
    month: str
    amount: int
    monthly_cap: int
    open: bool = True


@dataclass
class _Hold:
    hold_id: str
    alloc_id: str
    month: str
    call_id: str
    amount: int
    settled: bool = False
    kept: int = 0
    unsent: bool = False


@dataclass
class _MonthMark:
    """A month's stops: recorded ones, resumes, and a stop owed but not yet recorded."""

    stops: int = 0
    resumes: int = 0
    stop_hash: str | None = None
    owed: tuple[str, int] | None = None


def _hold_usage(h: _Hold) -> int:
    return h.kept if h.settled else h.amount


def _usage(a: _Alloc) -> int:
    used = _add(a.actual, a.pending)
    return max(a.amount_max - a.released, used)


def _overrun(a: _Alloc) -> bool:
    return a.actual + a.pending > a.amount_max


@dataclass(frozen=True)
class AllocationView:
    alloc_id: str
    run_plan_id: str
    run_id: str
    env_id: str
    envelope_id: str
    month: str
    amount_max: int
    actual_confirmed: int
    pending_unknown: int
    released: int
    release_done: bool
    usage: int
    overrun: bool
    sealed: bool = False


@dataclass(frozen=True)
class HoldView:
    hold_id: str
    alloc_id: str
    month: str
    call_id: str
    amount: int
    settled: bool
    kept: int
    usage: int
    unsent: bool = False


class SpendLedgerState:
    """The folded state. Build it with ``fold``; it is read-only for callers."""

    def __init__(
        self,
        *,
        owner_verifier: Signer | None = None,
        p1_key_id: str = "",
        ledger_id: str | None = None,
    ) -> None:
        self._owner = owner_verifier
        self._p1_key_id = p1_key_id
        self._ledger_id = ledger_id
        self._months: dict[str, _MonthMark] = {}
        self.head_seq = 0
        self.head_hash = GENESIS_HASH
        self._allocs: dict[str, _Alloc] = {}
        self._envelopes: dict[str, _Envelope] = {}
        self._by_key: dict[str, SignedEntry] = {}
        self._plans: set[str] = set()
        self._runs: set[str] = set()
        self._holds: dict[str, _Hold] = {}
        self._floors: dict[str, int] = {}  # G12: a month's usage a restore added
        self._floor_marks: dict[str, int] = {}  # G16: the largest floor recorded for a month
        self._call_holds: dict[str, _CallHold] = {}  # G13
        self._head: SignedEntry | None = None

    def _copy(self) -> SpendLedgerState:
        """A copy that shares nothing mutable with this state (G06e)."""
        new = SpendLedgerState(
            owner_verifier=self._owner, p1_key_id=self._p1_key_id, ledger_id=self._ledger_id
        )
        new._months = {k: replace(v) for k, v in self._months.items()}
        new.head_seq = self.head_seq
        new.head_hash = self.head_hash
        new._allocs = {k: replace(v) for k, v in self._allocs.items()}
        new._envelopes = {k: replace(v) for k, v in self._envelopes.items()}
        new._by_key = dict(self._by_key)
        new._plans = set(self._plans)
        new._runs = set(self._runs)
        new._holds = {k: replace(v) for k, v in self._holds.items()}
        new._floors = dict(self._floors)
        new._floor_marks = dict(self._floor_marks)
        new._call_holds = {k: replace(v) for k, v in self._call_holds.items()}
        new._head = self._head
        return new

    # ---------------------------------------------------------------- checkpoint (G06e)

    def to_checkpoint_body(self) -> dict[str, Any]:
        """The whole folded state as JSON values (``agent_core.spend.checkpoint`` signs it)."""
        return {
            "ledger_id": self._ledger_id,
            "p1_key_id": self._p1_key_id,
            "head_seq": self.head_seq,
            "head_hash": self.head_hash,
            "entries": [e.model_dump(mode="json") for e in self._by_key.values()],
            "allocs": [_record(a) for a in self._allocs.values()],
            "envelopes": [_record(e) for e in self._envelopes.values()],
            "holds": [_record(h) for h in self._holds.values()],
            "call_holds": [_record(c) for c in self._call_holds.values()],
            "floors": [[month, extra] for month, extra in self._floors.items()],
            "months": [
                {
                    "month": month,
                    "stops": m.stops,
                    "resumes": m.resumes,
                    "stop_hash": m.stop_hash,
                    "owed": None if m.owed is None else [m.owed[0], m.owed[1]],
                }
                for month, m in self._months.items()
            ],
        }

    @classmethod
    def from_checkpoint_body(
        cls,
        body: object,
        *,
        verifier: Signer,
        owner_verifier: Signer | None = None,
    ) -> SpendLedgerState:
        """The state a checkpoint body holds. Its records are checked one by one (seq,
        chain, P1's signature, key; linear, not ``fold``'s rules) and must match its head
        and the kinds of its other parts; any other shape is ``ValueError``."""
        raw = _fields(body, _BODY_FIELDS)
        ledger_id = raw["ledger_id"]
        if ledger_id is not None:
            ledger_id = valid_ledger_id(ledger_id)
        if raw["p1_key_id"] != verifier.key_id:
            raise ValueError("CHECKPOINT_KEY")
        state = cls(owner_verifier=owner_verifier, p1_key_id=verifier.key_id, ledger_id=ledger_id)
        if not isinstance(raw["entries"], list):
            raise ValueError("CHECKPOINT_FORM")
        prev = GENESIS_HASH
        for number, item in enumerate(raw["entries"], 1):
            entry = _entry(item)
            if entry.seq != number or entry.prev_hash != prev:
                raise ValueError("CHECKPOINT_CHAIN")
            if not verifier.verify(entry_message(entry), entry.signature):
                raise ValueError("CHECKPOINT_CHAIN")
            key = entry.idempotency_key
            if key != idempotency_key(entry.body) or key in state._by_key:
                raise ValueError("CHECKPOINT_CHAIN")
            state._by_key[key] = entry
            state._head = entry
            prev = entry_hash(entry)
        if raw["head_seq"] != len(state._by_key) or raw["head_hash"] != prev:
            raise ValueError("CHECKPOINT_HEAD")
        state.head_seq, state.head_hash = len(state._by_key), prev
        for item in _list(raw["allocs"]):
            a = _Alloc(**_typed(item, _ALLOC_TYPES))
            state._allocs[a.alloc_id] = a
            state._plans.add(a.run_plan_id)
            state._runs.add(a.run_id)
        for item in _list(raw["envelopes"]):
            e = _Envelope(**_typed(item, _ENVELOPE_TYPES))
            state._envelopes[e.envelope_id] = e
        for item in _list(raw["holds"]):
            h = _Hold(**_typed(item, _HOLD_TYPES))
            state._holds[h.hold_id] = h
        for item in _list(raw["call_holds"]):
            c = _CallHold(**_typed(item, _CALL_HOLD_TYPES))
            if c.hold_id in state._call_holds:
                raise ValueError("CHECKPOINT_FORM")
            state._call_holds[c.hold_id] = c
        for item in _list(raw["floors"]):
            month, extra = _floor_item(item)
            if month in state._floors:
                raise ValueError("CHECKPOINT_FORM")
            state._floors[month] = extra
        for item in _list(raw["months"]):
            month, mark = _month(item)
            state._months[month] = mark
        bodies = [e.body for e in state._by_key.values()]
        parts = (
            (state._allocs, {b.alloc_id for b in bodies if isinstance(b, Allocate)}),
            (state._envelopes, {b.envelope_id for b in bodies if isinstance(b, EnvelopeOpen)}),
            (state._holds, {b.hold_id for b in bodies if isinstance(b, HoldNextMonth)}),
        )
        for part, ids in parts:
            if set(part) != ids:
                raise ValueError("CHECKPOINT_PARTS")
        if len(state._plans) != len(state._allocs) or len(state._runs) != len(state._allocs):
            raise ValueError("CHECKPOINT_PARTS")
        if not set(state._floors) <= {b.month for b in bodies if isinstance(b, UsageFloor)}:
            raise ValueError("CHECKPOINT_PARTS")
        # G13: the seals and the call holds follow from the records alone
        seals = {b.alloc_id for b in bodies if isinstance(b, AllocationSeal)}
        if {a.alloc_id for a in state._allocs.values() if a.sealed} != seals:
            raise ValueError("CHECKPOINT_PARTS")
        # G16: a seal's floor is at least the whole allocation and holds; no seal, no floor
        for a in state._allocs.values():
            floor_ok = (
                a.amount_max <= a.seal_floor <= a.actual + a.pending
                if a.sealed
                else a.seal_floor == 0
            )
            if not floor_ok:
                raise ValueError("CHECKPOINT_PARTS")
        for b in bodies:  # G16: the largest floor of a month follows from the records
            if isinstance(b, UsageFloor):
                state._floor_marks[b.month] = max(state._floor_marks.get(b.month, 0), b.floor)
        if state._call_holds != _call_holds_of(bodies):
            raise ValueError("CHECKPOINT_PARTS")
        return state

    # ---------------------------------------------------------------- reads

    @property
    def head_entry(self) -> SignedEntry | None:
        """The record at ``head_seq`` (``None`` for an empty ledger)."""
        return self._head

    @property
    def p1_key_id(self) -> str:
        return self._p1_key_id

    @property
    def ledger_id(self) -> str | None:
        return self._ledger_id

    def entry_by_key(self, key: str) -> SignedEntry | None:
        return self._by_key.get(key)

    def allocation(self, alloc_id: str) -> AllocationView | None:
        a = self._allocs.get(alloc_id)
        return None if a is None else self._view(a)

    def allocations(self) -> tuple[AllocationView, ...]:
        return tuple(self._view(self._allocs[k]) for k in sorted(self._allocs))

    def hold(self, hold_id: str) -> HoldView | None:
        h = self._holds.get(hold_id)
        return None if h is None else _hold_view(h)

    def holds(self) -> tuple[HoldView, ...]:
        return tuple(_hold_view(self._holds[k]) for k in sorted(self._holds))

    def call_hold_settled(self, hold_id: str) -> bool | None:
        """G13: ``None`` when no ``CALL_HOLD`` has this id; ``True`` when its allocation
        was charged, released or sealed after it (the hold is over)."""
        c = self._call_holds.get(hold_id)
        return None if c is None else c.settled

    @property
    def revocation_gen(self) -> int:
        """G20: the largest generation of a ``REVOCATION_RECORDED`` record, or 0."""
        return max(
            (
                e.body.revocation_gen
                for e in self._by_key.values()
                if isinstance(e.body, RevocationRecorded)
            ),
            default=0,
        )

    @property
    def recovering(self) -> int | None:
        """G21 (E 21.3 R12): the witness seq of a restore applied here (``RESTORE_APPLIED``)
        that the owner has not resumed (``RESTORE_RESUME``), the largest if more than
        one; ``None`` when there is none. While it is not ``None`` the ledger takes no
        ``ALLOCATE``, ``CALL_HOLD``, ``HOLD_NEXT_MONTH`` or (G22) ``ENVELOPE_OPEN``."""
        open_ = [
            e.body.witness_seq
            for e in self._by_key.values()
            if isinstance(e.body, AppliedRestore)
            and f"restore_resume:{e.body.witness_seq}" not in self._by_key
        ]
        return max(open_, default=None)

    def outcome_unknown(self, ref_id: str) -> bool:
        """G21 (E 21.3 R9): whether a restore recorded the hold or charge ``ref_id`` as
        ``OUTCOME_UNKNOWN``."""
        return any(
            isinstance(e.body, OutcomeUnknown) and e.body.ref_id == ref_id
            for e in self._by_key.values()
        )

    def last_charge(self, alloc_id: str) -> Charge | None:
        """G21: the ``CHARGE`` of ``alloc_id`` with the largest seq, or ``None``."""
        charges = [
            e
            for e in self._by_key.values()
            if isinstance(e.body, Charge) and e.body.alloc_id == alloc_id
        ]
        if not charges:
            return None
        body = max(charges, key=lambda e: e.seq).body
        assert isinstance(body, Charge)  # noqa: S101 - picked above
        return body

    def call_hold_amount(self, hold_id: str) -> int | None:
        """G21: the amount of the ``CALL_HOLD`` ``hold_id``, or ``None``."""
        entry = self._by_key.get(f"call_hold:{hold_id}")
        return entry.body.amount if entry is not None and isinstance(entry.body, CallHold) else None

    def open_sends(
        self,
    ) -> tuple[
        tuple[Literal["CALL_HOLD", "NEXT_MONTH_HOLD", "CHARGE_PENDING"], str, str, int], ...
    ]:
        """G21 (E 21.3 R9): every send whose outcome this ledger does not know, as
        (subject, hold or charge id, allocation, largest amount), sorted: a ``CALL_HOLD``
        not yet over (no ``CHARGE``, ``RELEASE`` or seal of its allocation since), a
        next-month hold not settled, and the last ``CHARGE`` of an allocation when it
        left a pending cost. Every send is held first, so a send that was started is
        always one of these; a hold whose call was never sent cannot be told apart from
        the ledger alone and is one of them too (the safe side)."""
        out: list[
            tuple[Literal["CALL_HOLD", "NEXT_MONTH_HOLD", "CHARGE_PENDING"], str, str, int]
        ] = []
        for c in self._call_holds.values():
            if not c.settled:
                amount = self.call_hold_amount(c.hold_id)
                assert amount is not None  # noqa: S101 - every call hold has its record
                out.append(("CALL_HOLD", c.hold_id, c.alloc_id, amount))
        for h in self._holds.values():
            if not h.settled:
                out.append(("NEXT_MONTH_HOLD", h.hold_id, h.alloc_id, h.amount))
        for alloc_id in self._allocs:
            charge = self.last_charge(alloc_id)
            if charge is not None and charge.pending_unknown > 0:
                out.append(("CHARGE_PENDING", charge.charge_id, alloc_id, charge.pending_unknown))
        return tuple(sorted(out))

    def ledger_root(self) -> str:
        """G21 (E 21.3 R1): the Merkle root of the records 1..``head_seq``
        (``chain.merkle_root`` over their hashes)."""
        entries = sorted(self._by_key.values(), key=lambda e: e.seq)
        return merkle_root([entry_hash(e) for e in entries])

    def envelope_states(self) -> tuple[tuple[str, Literal["OPEN", "CLOSED"]], ...]:
        """G21 (E 21.4): every envelope and its state, sorted by id."""
        return tuple(
            (k, "OPEN" if self._envelopes[k].open else "CLOSED") for k in sorted(self._envelopes)
        )

    def months(self) -> tuple[str, ...]:
        """G20 (was GAP-10): every month the ledger counts something in: an allocation, a
        hold of the next month, or a restore's floor (also a month with nothing else)."""
        named = {a.month for a in self._allocs.values()} | {h.month for h in self._holds.values()}
        return tuple(sorted(named | set(self._floors) | set(self._floor_marks)))

    def month_usage(self, month: str) -> int:
        allocated = _add(*(_usage(a) for a in self._allocs.values() if a.month == month))
        counted = _add(allocated, self._holds_usage(month), self._floors.get(month, 0))
        return max(counted, self._floor_marks.get(month, 0))  # G16: never below a floor

    def usage_floor_extra(self, month: str) -> int:
        """What ``USAGE_FLOOR`` records added to the month's count (G12)."""
        return self._floors.get(month, 0)

    def _holds_usage(self, month: str) -> int:
        return _add(*(_hold_usage(h) for h in self._holds.values() if h.month == month))

    def month_cap(self, month: str) -> int | None:
        caps = [e.monthly_cap for e in self._envelopes.values() if e.month == month]
        return _lowest(caps) if caps else None

    def month_total(self, month: str) -> int:
        """The month's ``actual + pending`` and its holds (the cost that may be billed),
        and what a restore added to the month (G12: it may all have been spent)."""
        spent = _add(
            *(_add(a.actual, a.pending) for a in self._allocs.values() if a.month == month)
        )
        return _add(spent, self._holds_usage(month), self._floors.get(month, 0))

    def month_stopped(self, month: str) -> bool:
        mark = self._months.get(month)
        return mark is not None and (mark.stops > mark.resumes or mark.owed is not None)

    def owed_stops(self) -> tuple[MonthStop, ...]:
        """The ``MONTH_STOP`` records owed and not yet written, one per month."""
        out = []
        for month in sorted(self._months):
            mark = self._months[month]
            if mark.owed is not None:
                reason, cause = mark.owed
                out.append(
                    MonthStop(
                        month=month,
                        stop_no=mark.stops + 1,
                        reason=reason,  # type: ignore[arg-type]
                        cause_seq=cause,
                    )
                )
        return tuple(out)

    def envelope_usage(self, envelope_id: str) -> int:
        return _add(*(_usage(a) for a in self._allocs.values() if a.envelope_id == envelope_id))

    def envelope_remaining(self, envelope_id: str) -> int:
        return self._envelopes[envelope_id].amount - self.envelope_usage(envelope_id)

    def envelope_state(self, envelope_id: str) -> Literal["OPEN", "CLOSED"] | None:
        e = self._envelopes.get(envelope_id)
        if e is None:
            return None
        return "OPEN" if e.open else "CLOSED"

    def _view(self, a: _Alloc) -> AllocationView:
        return AllocationView(
            alloc_id=a.alloc_id,
            run_plan_id=a.run_plan_id,
            run_id=a.run_id,
            env_id=a.env_id,
            envelope_id=a.envelope_id,
            month=a.month,
            amount_max=a.amount_max,
            actual_confirmed=a.actual,
            pending_unknown=a.pending,
            released=a.released,
            release_done=a.release_done,
            usage=_usage(a),
            overrun=_overrun(a),
            sealed=a.sealed,
        )

    def _open_envelope_for(self, env_id: str, month: str) -> _Envelope | None:
        for e in self._envelopes.values():
            if e.open and e.env_id == env_id and e.month == month:
                return e
        return None

    def _held_by(self, e: _Envelope) -> int:
        used = self.envelope_usage(e.envelope_id)
        return max(e.amount, used) if e.open else used

    # ---------------------------------------------------------------- rules

    def check(self, body: AnyBody) -> None:
        """Raise ``SpendRefusedError`` unless ``body`` may be appended now."""
        if (
            isinstance(body, (Allocate, CallHold, HoldNextMonth, EnvelopeOpen))
            and self.recovering is not None
        ):
            # G21 (R12): until the owner resumes. G22 (G21 point 1): no envelope is opened
            # either; the records of what happened (CHARGE, RELEASE, HOLD_SETTLE,
            # OUTCOME_UNKNOWN, the stops) and those that only narrow (ENVELOPE_CLOSE)
            # still pass.
            raise SpendRefusedError("RECOVERING")
        if isinstance(body, EnvelopeOpen):
            self._check_open(body)
        elif isinstance(body, EnvelopeClose):
            self._check_close(body)
        elif isinstance(body, Allocate):
            self._check_allocate(body)
        elif isinstance(body, Charge):
            self._check_charge(body)
        elif isinstance(body, HoldNextMonth):
            self._check_hold(body)
        elif isinstance(body, HoldSettle):
            self._check_settle(body)
        elif isinstance(body, MonthStop):
            self._check_stop(body)
        elif isinstance(body, MonthResume):
            self._check_resume(body)
        elif isinstance(body, CallHold):
            self._check_call_hold(body)
        elif isinstance(body, UsageFloor):
            _add(self.month_usage(body.month), body.floor)  # only the overflow rule
        elif isinstance(body, AllocationSeal):
            self._check_seal(body)
        elif isinstance(body, AppliedRestore):
            self._check_applied_restore()
        elif isinstance(body, FirstStartRecord):
            if self.head_seq != 0:
                raise SpendRefusedError("LEDGER_NOT_EMPTY")  # G16: only the first record
        elif isinstance(body, RevocationRecorded):
            if body.revocation_gen <= self.revocation_gen:
                raise SpendRefusedError("REVOCATION_NOT_RAISED")  # G20
        elif isinstance(body, OutcomeUnknown):
            self._check_unknown(body)
        elif isinstance(body, RestoreResume):
            self._check_restore_resume(body)
        else:
            self._check_release(body)

    def _check_unknown(self, b: OutcomeUnknown) -> None:
        """G21 (R9): only a send that is still open, as the record names it."""
        if b.subject == "CALL_HOLD":
            c = self._call_holds.get(b.ref_id)
            ok = (
                c is not None
                and not c.settled
                and c.alloc_id == b.alloc_id
                and self.call_hold_amount(b.ref_id) == b.amount
            )
        elif b.subject == "NEXT_MONTH_HOLD":
            h = self._holds.get(b.ref_id)
            ok = (
                h is not None and not h.settled and (h.alloc_id, h.amount) == (b.alloc_id, b.amount)
            )
        else:
            charge = self.last_charge(b.alloc_id)
            ok = charge is not None and (charge.charge_id, charge.pending_unknown) == (
                b.ref_id,
                b.amount,
            )
        if not ok:
            raise SpendRefusedError("OUTCOME_UNKNOWN_MISMATCH")

    def _check_restore_resume(self, b: RestoreResume) -> None:
        """G21 (R12): the owner's resume of a restore applied here, signed as a
        ``MONTH_RESUME`` is (the owner's key, not P1's; this ledger's id)."""
        applied = self._by_key.get(f"restore_applied:{b.witness_seq}")
        if applied is None:
            raise SpendRefusedError("NOT_RECOVERING")
        if b.applied_hash != entry_hash(applied):
            raise SpendRefusedError("APPLIED_MISMATCH")
        self._check_owner(
            b.ledger_id,
            b.owner_signature,
            lambda ledger_id: restore_resume_message(
                ledger_id=ledger_id, witness_seq=b.witness_seq, applied_hash=b.applied_hash
            ),
        )

    def _check_owner(
        self, ledger_id_named: str, signature: Signature, message: Callable[[str], bytes]
    ) -> None:
        """The owner's signature over ``message(ledger_id)`` for this ledger (G06b, G06d)."""
        if self._owner is None:
            raise SpendRefusedError("OWNER_UNVERIFIABLE")
        ledger_id = self._ledger_id
        if ledger_id is None or ledger_id_named != ledger_id:
            raise SpendRefusedError("LEDGER_MISMATCH")
        if self._p1_key_id in (self._owner.key_id, signature.key_id):
            raise SpendRefusedError("OWNER_KEY_IS_P1")
        if not self._owner.verify(message(ledger_id), signature):
            raise SpendRefusedError("OWNER_SIGNATURE")

    def _check_applied_restore(self) -> None:
        """G15: a restore is applied when nothing of before it can still be spent: every
        allocation is released or sealed."""
        if any(not (a.release_done or a.sealed) for a in self._allocs.values()):
            raise SpendRefusedError("RESTORE_NOT_COMPLETE")

    def _check_seal(self, b: AllocationSeal) -> None:
        a = self._allocs.get(b.alloc_id)
        if a is None:
            raise SpendRefusedError("UNKNOWN_ALLOCATION")
        if a.release_done:
            raise SpendRefusedError("ALLOCATION_RELEASED")

    def _check_call_hold(self, b: CallHold) -> None:
        a = self._allocs.get(b.alloc_id)
        if a is None:
            raise SpendRefusedError("UNKNOWN_ALLOCATION")
        if a.release_done:
            raise SpendRefusedError("ALLOCATION_RELEASED")
        if b.month != a.month:
            raise SpendRefusedError("HOLD_MONTH_MISMATCH")
        if self.month_stopped(a.month):
            raise SpendRefusedError("MONTH_STOPPED")
        if b.amount < 1:
            raise SpendRefusedError("HOLD_AMOUNT_ZERO")  # G13: a hold of nothing holds nothing
        if a.sealed or _add(a.actual, a.pending, b.amount) > a.amount_max:
            raise SpendRefusedError("ABOVE_ALLOCATION")  # G13: a sealed one has no rest
        if not self._envelopes[a.envelope_id].open:
            raise SpendRefusedError("ENVELOPE_NOT_OPEN")  # G13
        cap = self.month_cap(a.month)
        if cap is None or _add(self.month_total(a.month), b.amount) > cap:
            raise SpendRefusedError("OVER_MONTH_CAP")

    def _check_stop(self, b: MonthStop) -> None:
        mark = self._months.get(b.month)
        if mark is None or mark.owed is None:
            raise SpendRefusedError("NOT_OWED")
        if b.stop_no != mark.stops + 1 or (b.reason, b.cause_seq) != mark.owed:
            raise SpendRefusedError("STOP_MISMATCH")

    def _check_resume(self, b: MonthResume) -> None:
        mark = self._months.get(b.month)
        if mark is None or mark.stops <= mark.resumes:
            raise SpendRefusedError("NOT_STOPPED")
        if b.stop_no != mark.stops:
            raise SpendRefusedError("STOP_MISMATCH")
        if b.stop_hash != mark.stop_hash:
            raise SpendRefusedError("STOP_MISMATCH")
        self._check_owner(
            b.ledger_id,
            b.owner_signature,
            lambda ledger_id: month_resume_message(
                ledger_id=ledger_id, month=b.month, stop_no=b.stop_no, stop_hash=b.stop_hash
            ),
        )
        cap = self.month_cap(b.month)
        if cap is None or self.month_total(b.month) > cap:
            raise SpendRefusedError("STILL_OVER")

    def _check_open(self, b: EnvelopeOpen) -> None:
        if b.envelope_id in self._envelopes:
            raise SpendRefusedError("ENVELOPE_EXISTS")
        if self.month_stopped(b.month):
            raise SpendRefusedError("MONTH_STOPPED")
        if self._open_envelope_for(b.env_id, b.month) is not None:
            raise SpendRefusedError("ENVELOPE_ALREADY_OPEN")
        others = [e for e in self._envelopes.values() if e.month == b.month]
        cap = _lowest([e.monthly_cap for e in others] + [b.monthly_cap])
        held = _add(
            *(self._held_by(e) for e in others),
            self._holds_usage(b.month),
            self._floors.get(b.month, 0),
        )
        if _add(held, b.amount) > cap:
            raise SpendRefusedError("OVER_MONTH_CAP")

    def _check_close(self, b: EnvelopeClose) -> None:
        e = self._envelopes.get(b.envelope_id)
        if e is None:
            raise SpendRefusedError("UNKNOWN_ENVELOPE")
        if not e.open:
            raise SpendRefusedError("ENVELOPE_NOT_OPEN")

    def _check_allocate(self, b: Allocate) -> None:
        if b.alloc_id in self._allocs:
            raise SpendRefusedError("ALLOCATION_EXISTS")
        if b.run_plan_id in self._plans:
            raise SpendRefusedError("RUN_PLAN_USED")
        if b.run_id in self._runs:
            raise SpendRefusedError("RUN_USED")
        envelope = self._open_envelope_for(b.env_id, b.month)
        if envelope is None:
            raise SpendRefusedError("NO_OPEN_ENVELOPE")
        if self.month_stopped(b.month):
            raise SpendRefusedError("MONTH_STOPPED")
        cap = self.month_cap(b.month)
        if cap is None or _add(self.month_usage(b.month), b.amount_max) > cap:
            raise SpendRefusedError("OVER_MONTH_CAP")
        if self.envelope_remaining(envelope.envelope_id) < b.amount_max:
            raise SpendRefusedError("OVER_ENVELOPE")

    def _check_charge(self, b: Charge) -> None:
        a = self._allocs.get(b.alloc_id)
        if a is None:
            raise SpendRefusedError("UNKNOWN_ALLOCATION")
        if b.actual_confirmed < a.actual:
            raise SpendRefusedError("ACTUAL_DECREASED")
        used = _add(b.actual_confirmed, b.pending_unknown)
        others = _add(
            *(_usage(o) for o in self._allocs.values() if o.month == a.month and o is not a)
        )
        _add(others, used)

    def _check_release(self, b: Release) -> None:
        a = self._allocs.get(b.alloc_id)
        if a is None:
            raise SpendRefusedError("UNKNOWN_ALLOCATION")
        if a.release_done:
            raise SpendRefusedError("RELEASE_DONE")
        if a.sealed:
            raise SpendRefusedError("ALLOCATION_SEALED")  # G16: nothing of it goes back
        unused = a.amount_max - a.actual - a.pending
        if b.release_amount > unused:
            raise SpendRefusedError("RELEASE_TOO_LARGE")

    def _check_hold(self, b: HoldNextMonth) -> None:
        a = self._allocs.get(b.alloc_id)
        if a is None:
            raise SpendRefusedError("UNKNOWN_ALLOCATION")
        if not b.month > a.month:
            raise SpendRefusedError("HOLD_MONTH_NOT_LATER")
        if b.amount < 1:
            raise SpendRefusedError("HOLD_AMOUNT_ZERO")  # G16: as for a CALL_HOLD (G13)
        if b.amount > a.amount_max:
            raise SpendRefusedError("HOLD_ABOVE_ALLOCATION")
        if b.hold_id in self._holds:
            raise SpendRefusedError("HOLD_ID_EXISTS")
        for h in self._holds.values():
            if (h.alloc_id, h.month, h.call_id) == (b.alloc_id, b.month, b.call_id):
                raise SpendRefusedError("HOLD_EXISTS")
        held = _add(*(_hold_usage(h) for h in self._holds.values() if h.alloc_id == b.alloc_id))
        if a.sealed or _add(held, a.actual, a.pending, b.amount) > a.amount_max:
            raise SpendRefusedError("HOLDS_ABOVE_ALLOCATION")  # G13: a sealed one has no rest
        _add(self.month_usage(b.month), b.amount)

    def _check_settle(self, b: HoldSettle) -> None:
        h = self._holds.get(b.hold_id)
        if h is None:
            raise SpendRefusedError("UNKNOWN_HOLD")
        if h.settled:
            raise SpendRefusedError("HOLD_SETTLED")
        if b.kept < h.amount and self.outcome_unknown(b.hold_id):
            raise SpendRefusedError("OUTCOME_UNKNOWN")  # G21 (R9): not lowered
        _add(self.month_usage(h.month) - _hold_usage(h), b.kept)

    # ---------------------------------------------------------------- apply

    def _apply(self, entry: SignedEntry) -> None:
        b = entry.body
        if isinstance(b, EnvelopeOpen):
            self._envelopes[b.envelope_id] = _Envelope(
                envelope_id=b.envelope_id,
                env_id=b.env_id,
                month=b.month,
                amount=b.amount,
                monthly_cap=b.monthly_cap,
            )
        elif isinstance(b, EnvelopeClose):
            self._envelopes[b.envelope_id].open = False
        elif isinstance(b, Allocate):
            envelope = self._open_envelope_for(b.env_id, b.month)
            assert envelope is not None  # noqa: S101 - checked by ``check`` just before
            self._allocs[b.alloc_id] = _Alloc(
                alloc_id=b.alloc_id,
                run_plan_id=b.run_plan_id,
                run_id=b.run_id,
                env_id=b.env_id,
                envelope_id=envelope.envelope_id,
                month=b.month,
                amount_max=b.amount_max,
            )
            self._plans.add(b.run_plan_id)
            self._runs.add(b.run_id)
        elif isinstance(b, Charge):
            a = self._allocs[b.alloc_id]
            before_used, before_total = a.actual + a.pending, self.month_total(a.month)
            a.actual = b.actual_confirmed
            a.pending = b.pending_unknown
            if a.sealed:  # G16: a sealed allocation never counts less than at its seal
                a.pending = max(a.pending, a.seal_floor - a.actual)
            self._settle_call_holds(a.alloc_id)
            after_used = a.actual + a.pending
            grew_over = after_used > a.amount_max and after_used > before_used
            reason = "ALLOCATION_OVERRUN" if grew_over else None
            self._owe_stop(a.month, entry.seq, before_total, reason)
        elif isinstance(b, HoldNextMonth):
            before_total = self.month_total(b.month)
            hold = _Hold(
                hold_id=b.hold_id,
                alloc_id=b.alloc_id,
                month=b.month,
                call_id=b.call_id,
                amount=b.amount,
            )
            self._holds[b.hold_id] = hold
            self._owe_stop(b.month, entry.seq, before_total, None)
            hold.unsent = self.month_stopped(b.month)  # after the stop it may owe (G06e)
        elif isinstance(b, HoldSettle):
            h = self._holds[b.hold_id]
            before_total = self.month_total(h.month)
            h.settled = True
            h.kept = b.kept
            self._owe_stop(h.month, entry.seq, before_total, None)
        elif isinstance(b, MonthStop):
            mark = self._months[b.month]
            mark.stops += 1
            mark.owed = None
            mark.stop_hash = entry_hash(entry)
        elif isinstance(b, MonthResume):
            self._months[b.month].resumes += 1
            for h in self._holds.values():
                if h.month == b.month and not h.settled:
                    h.unsent = False  # its call may be answered and sent now (G06e)
                # a settled hold stays as it is: its call is never answered (G06f)
        elif isinstance(b, CallHold):
            self._allocs[b.alloc_id].pending += b.amount  # inside amount_max (checked)
            self._call_holds[b.hold_id] = _CallHold(hold_id=b.hold_id, alloc_id=b.alloc_id)
        elif isinstance(b, UsageFloor):
            before_total = self.month_total(b.month)
            short = b.floor - self.month_usage(b.month)
            if short > 0:  # raised to the floor, never lowered, never counted twice
                self._floors[b.month] = self._floors.get(b.month, 0) + short
            self._floor_marks[b.month] = max(self._floor_marks.get(b.month, 0), b.floor)
            self._owe_stop(b.month, entry.seq, before_total, None)
        elif isinstance(b, AllocationSeal):
            a = self._allocs[b.alloc_id]
            before_total = self.month_total(a.month)
            a.pending = max(a.pending, a.amount_max - a.actual)  # raised, never lowered
            a.sealed = True
            a.seal_floor = a.actual + a.pending  # G16 (never below an earlier seal's)
            self._settle_call_holds(a.alloc_id)
            self._owe_stop(a.month, entry.seq, before_total, None)
        elif isinstance(
            b, (AppliedRestore, FirstStartRecord, RevocationRecorded, OutcomeUnknown, RestoreResume)
        ):
            pass  # G15, G16, G20, G21: marks for the writer and the reader; no sum moves
        else:
            a = self._allocs[b.alloc_id]
            a.released = b.release_amount
            a.release_done = True
            self._settle_call_holds(a.alloc_id)
        self._by_key[entry.idempotency_key] = entry
        self.head_seq = entry.seq
        self.head_hash = entry_hash(entry)
        self._head = entry

    def _settle_call_holds(self, alloc_id: str) -> None:
        for c in self._call_holds.values():
            if c.alloc_id == alloc_id:
                c.settled = True

    def _owe_stop(self, month: str, seq: int, before_total: int, reason: str | None) -> None:
        """Latch a stop for ``month`` if the record at ``seq`` put it over a limit."""
        if reason is None:
            cap = self.month_cap(month)
            total = self.month_total(month)
            if cap is not None and total > cap and total > before_total:
                reason = "OVER_MONTH_CAP"
        if reason is None:
            return
        mark = self._months.setdefault(month, _MonthMark())
        if mark.stops > mark.resumes or mark.owed is not None:
            return
        mark.owed = (reason, seq)


def _hold_view(h: _Hold) -> HoldView:
    return HoldView(
        hold_id=h.hold_id,
        alloc_id=h.alloc_id,
        month=h.month,
        call_id=h.call_id,
        amount=h.amount,
        settled=h.settled,
        kept=h.kept,
        usage=_hold_usage(h),
        unsent=h.unsent,
    )


_BODY_FIELDS = frozenset(
    {"ledger_id", "p1_key_id", "head_seq", "head_hash", "entries", "allocs", "envelopes",
     "holds", "call_holds", "floors", "months"}
)  # fmt: skip
_ALLOC_TYPES: dict[str, type] = {
    "alloc_id": str, "run_plan_id": str, "run_id": str, "env_id": str, "envelope_id": str,
    "month": str, "amount_max": int, "actual": int, "pending": int, "released": int,
    "release_done": bool, "sealed": bool, "seal_floor": int,
}  # fmt: skip
_CALL_HOLD_TYPES: dict[str, type] = {"hold_id": str, "alloc_id": str, "settled": bool}
_ENVELOPE_TYPES: dict[str, type] = {
    "envelope_id": str, "env_id": str, "month": str, "amount": int, "monthly_cap": int,
    "open": bool,
}  # fmt: skip
_HOLD_TYPES: dict[str, type] = {
    "hold_id": str, "alloc_id": str, "month": str, "call_id": str, "amount": int,
    "settled": bool, "kept": int, "unsent": bool,
}  # fmt: skip
_MONTH_FIELDS = frozenset({"month", "stops", "resumes", "stop_hash", "owed"})
_SIGNED_ENTRY = TypeAdapter(SignedEntry)


def _record(item: _Alloc | _Envelope | _Hold | _CallHold) -> dict[str, Any]:
    return dict(vars(item))


def _call_holds_of(bodies: Iterable[AnyBody]) -> dict[str, _CallHold]:
    """The call holds as the records, read in their order, leave them (G13)."""
    out: dict[str, _CallHold] = {}
    for b in bodies:
        if isinstance(b, CallHold):
            out[b.hold_id] = _CallHold(hold_id=b.hold_id, alloc_id=b.alloc_id)
        elif isinstance(b, (Charge, Release, AllocationSeal)):
            for c in out.values():
                if c.alloc_id == b.alloc_id:
                    c.settled = True
    return out


def _fields(raw: object, names: frozenset[str]) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != names:
        raise ValueError("CHECKPOINT_FORM")
    return raw


def _list(raw: object) -> list[Any]:
    if not isinstance(raw, list):
        raise ValueError("CHECKPOINT_FORM")
    return raw


def _typed(raw: object, types: dict[str, type]) -> dict[str, Any]:
    """The record's fields, each of exactly its type (an amount never negative)."""
    out = _fields(raw, frozenset(types))
    for name, kind in types.items():
        value = out[name]
        if type(value) is not kind:
            raise ValueError("CHECKPOINT_FORM")
        if isinstance(value, int) and not isinstance(value, bool) and not 0 <= value <= MAX_AMOUNT:
            raise ValueError("CHECKPOINT_FORM")
    return out


def _month(raw: object) -> tuple[str, _MonthMark]:
    m = _fields(raw, _MONTH_FIELDS)
    stops, resumes, stop_hash, owed = m["stops"], m["resumes"], m["stop_hash"], m["owed"]
    if type(m["month"]) is not str or type(stops) is not int or type(resumes) is not int:
        raise ValueError("CHECKPOINT_FORM")
    if not 0 <= resumes <= stops or (stop_hash is not None and type(stop_hash) is not str):
        raise ValueError("CHECKPOINT_FORM")
    if owed is not None:
        if not isinstance(owed, list) or len(owed) != 2:
            raise ValueError("CHECKPOINT_FORM")
        if type(owed[0]) is not str or type(owed[1]) is not int:
            raise ValueError("CHECKPOINT_FORM")
        owed = (owed[0], owed[1])
    return m["month"], _MonthMark(stops=stops, resumes=resumes, stop_hash=stop_hash, owed=owed)


def _floor_item(raw: object) -> tuple[str, int]:
    if not isinstance(raw, list) or len(raw) != 2:
        raise ValueError("CHECKPOINT_FORM")
    month, extra = raw
    if type(month) is not str or type(extra) is not int or not 0 < extra <= MAX_AMOUNT:
        raise ValueError("CHECKPOINT_FORM")
    return month, extra


def _entry(raw: object) -> SignedEntry:
    try:
        return _SIGNED_ENTRY.validate_json(json.dumps(raw, allow_nan=False))
    except (ValidationError, ValueError, TypeError) as exc:
        raise ValueError("CHECKPOINT_FORM") from exc


def _lowest(caps: list[int]) -> int:
    return min(caps)


_LEDGER_ID = TypeAdapter(Ident)


def valid_ledger_id(ledger_id: object) -> str:
    """The ledger's id (G06d) in the ``Ident`` form, or ``ValueError("BAD_LEDGER_ID")``."""
    try:
        return _LEDGER_ID.validate_python(ledger_id)
    except ValidationError as exc:
        raise ValueError("BAD_LEDGER_ID") from exc


def fold(
    entries: Iterable[SignedEntry],
    verifier: Signer,
    *,
    owner_verifier: Signer | None = None,
    ledger_id: str | None = None,
) -> SpendLedgerState:
    """Verify a stored ledger record by record and return its state. ``owner_verifier``
    checks the owner's signature of a ``MONTH_RESUME``; without it, one is refused.
    With ``owner_verifier``, ``ledger_id`` (this ledger's id, G06d) is required: a
    ``MONTH_RESUME`` of another ledger id is refused."""
    if owner_verifier is not None and ledger_id is None:
        raise ValueError("LEDGER_ID_REQUIRED")
    if ledger_id is not None:
        ledger_id = valid_ledger_id(ledger_id)
    state = SpendLedgerState(
        owner_verifier=owner_verifier, p1_key_id=verifier.key_id, ledger_id=ledger_id
    )
    _fold_into(state, entries, verifier)
    return state


def fold_more(
    state: SpendLedgerState, entries: Iterable[SignedEntry], verifier: Signer
) -> SpendLedgerState:
    """G06e: the state after ``state`` and the records that follow it (from
    ``state.head_seq + 1``), each checked as ``fold`` checks it. Works on a copy:
    ``state`` is not changed, also when a record fails."""
    if verifier.key_id != state.p1_key_id:
        raise ValueError("VERIFIER_MISMATCH")
    more = state._copy()
    _fold_into(more, entries, verifier)
    return more


def _fold_into(state: SpendLedgerState, entries: Iterable[SignedEntry], verifier: Signer) -> None:
    for entry in entries:
        if entry.seq != state.head_seq + 1:
            raise SpendIntegrityError("SEQ", entry.seq)
        if entry.prev_hash != state.head_hash:
            raise SpendIntegrityError("PREV_HASH", entry.seq)
        if not verifier.verify(entry_message(entry), entry.signature):
            raise SpendIntegrityError("SIGNATURE", entry.seq)
        if entry.idempotency_key != idempotency_key(entry.body):
            raise SpendIntegrityError("KEY_MISMATCH", entry.seq)
        if state.entry_by_key(entry.idempotency_key) is not None:
            raise SpendIntegrityError("KEY_REUSED", entry.seq)
        try:
            state.check(entry.body)
        except SpendRefusedError as exc:
            raise SpendIntegrityError(f"RULE:{exc.reason}", entry.seq) from exc
        try:
            state._apply(entry)
        except SpendRefusedError as exc:  # G06d: a record that cannot be applied is not trusted
            raise SpendIntegrityError(f"RULE:{exc.reason}", entry.seq) from exc
        except Exception as exc:
            raise SpendIntegrityError("APPLY_ERROR", entry.seq) from exc


# -------------------------------------------------------------------- restore (E 34.6)


class RunPresence(StrEnum):
    """How much of a Run the restored Journal holds."""

    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    ABSENT = "ABSENT"


class RestoreDecision(StrEnum):
    RECONCILE = "RECONCILE"
    HOLD_FULL_AND_QUARANTINE = "HOLD_FULL_AND_QUARANTINE"
    RELEASED = "RELEASED"


@dataclass(frozen=True)
class RestoredAllocation:
    alloc_id: str
    run_plan_id: str
    run_id: str
    decision: RestoreDecision
    held: int


def assess_restore(
    state: SpendLedgerState, presence: Mapping[str, RunPresence]
) -> tuple[RestoredAllocation, ...]:
    """E 34.6: an allocation whose Run the restored Journal does not hold in full is
    held in full until it is reconciled, and its Run is quarantined (RECOVERING). The
    run plan stays used (the ledger refuses it). A Run missing from ``presence`` is
    absent."""
    out = []
    for v in state.allocations():
        if v.release_done:
            decision, held = RestoreDecision.RELEASED, v.usage
        elif presence.get(v.run_id, RunPresence.ABSENT) is RunPresence.COMPLETE:
            decision, held = RestoreDecision.RECONCILE, v.usage
        else:
            decision, held = RestoreDecision.HOLD_FULL_AND_QUARANTINE, max(v.amount_max, v.usage)
        out.append(RestoredAllocation(v.alloc_id, v.run_plan_id, v.run_id, decision, held))
    return tuple(out)
