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
  above ``amount_max`` stops its month: no new ``ALLOCATE`` or ``ENVELOPE_OPEN``.
  Equal is not an overrun (the same boundary as the Journal ledger's U01 fix).
- Every sum is checked against 2**63 - 1 (``AMOUNT_OVERFLOW``; E 4.3).

``fold`` reads a stored ledger: ``seq`` from 1 without gaps, each ``prev_hash``
equal to the hash of the record before, every signature, every key used once,
and every record valid against the state before it. Any failure is a
``SpendIntegrityError``. A truncated or wholly older ledger passes ``fold``; only
the external witness (E 21.4, G09) finds it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from agent_core.spend.chain import GENESIS_HASH, entry_hash, entry_message
from agent_core.spend.errors import SpendIntegrityError, SpendRefusedError
from agent_core.spend.signer import Signer
from agent_core.spend.types import (
    MAX_AMOUNT,
    Allocate,
    Charge,
    EnvelopeClose,
    EnvelopeOpen,
    Release,
    SignedEntry,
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


@dataclass
class _Envelope:
    envelope_id: str
    env_id: str
    month: str
    amount: int
    monthly_cap: int
    open: bool = True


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


class SpendLedgerState:
    """The folded state. Build it with ``fold``; it is read-only for callers."""

    def __init__(self) -> None:
        self.head_seq = 0
        self.head_hash = GENESIS_HASH
        self._allocs: dict[str, _Alloc] = {}
        self._envelopes: dict[str, _Envelope] = {}
        self._by_key: dict[str, SignedEntry] = {}
        self._plans: set[str] = set()
        self._runs: set[str] = set()

    # ---------------------------------------------------------------- reads

    def entry_by_key(self, key: str) -> SignedEntry | None:
        return self._by_key.get(key)

    def allocation(self, alloc_id: str) -> AllocationView | None:
        a = self._allocs.get(alloc_id)
        return None if a is None else self._view(a)

    def allocations(self) -> tuple[AllocationView, ...]:
        return tuple(self._view(self._allocs[k]) for k in sorted(self._allocs))

    def month_usage(self, month: str) -> int:
        return _add(*(_usage(a) for a in self._allocs.values() if a.month == month))

    def month_cap(self, month: str) -> int | None:
        caps = [e.monthly_cap for e in self._envelopes.values() if e.month == month]
        return _lowest(caps) if caps else None

    def month_stopped(self, month: str) -> bool:
        return any(_overrun(a) for a in self._allocs.values() if a.month == month)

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

    def check(self, body: EnvelopeOpen | EnvelopeClose | Allocate | Charge | Release) -> None:
        """Raise ``SpendRefusedError`` unless ``body`` may be appended now."""
        if isinstance(body, EnvelopeOpen):
            self._check_open(body)
        elif isinstance(body, EnvelopeClose):
            self._check_close(body)
        elif isinstance(body, Allocate):
            self._check_allocate(body)
        elif isinstance(body, Charge):
            self._check_charge(body)
        else:
            self._check_release(body)

    def _check_open(self, b: EnvelopeOpen) -> None:
        if b.envelope_id in self._envelopes:
            raise SpendRefusedError("ENVELOPE_EXISTS")
        if self.month_stopped(b.month):
            raise SpendRefusedError("MONTH_STOPPED")
        if self._open_envelope_for(b.env_id, b.month) is not None:
            raise SpendRefusedError("ENVELOPE_ALREADY_OPEN")
        others = [e for e in self._envelopes.values() if e.month == b.month]
        cap = _lowest([e.monthly_cap for e in others] + [b.monthly_cap])
        held = _add(*(self._held_by(e) for e in others))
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
        unused = a.amount_max - a.actual - a.pending
        if b.release_amount > unused:
            raise SpendRefusedError("RELEASE_TOO_LARGE")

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
            a.actual = b.actual_confirmed
            a.pending = b.pending_unknown
        else:
            a = self._allocs[b.alloc_id]
            a.released = b.release_amount
            a.release_done = True
        self._by_key[entry.idempotency_key] = entry
        self.head_seq = entry.seq
        self.head_hash = entry_hash(entry)


def _lowest(caps: list[int]) -> int:
    return min(caps)


def fold(entries: Iterable[SignedEntry], verifier: Signer) -> SpendLedgerState:
    """Verify a stored ledger record by record and return its state."""
    state = SpendLedgerState()
    for entry in entries:
        if entry.seq != state.head_seq + 1:
            raise SpendIntegrityError("SEQ", entry.seq)
        if entry.prev_hash != state.head_hash:
            raise SpendIntegrityError("PREV_HASH", entry.seq)
        if not verifier.verify(entry_message(entry), entry.signature):
            raise SpendIntegrityError("SIGNATURE", entry.seq)
        if state.entry_by_key(entry.idempotency_key) is not None:
            raise SpendIntegrityError("KEY_REUSED", entry.seq)
        try:
            state.check(entry.body)
        except SpendRefusedError as exc:
            raise SpendIntegrityError(f"RULE:{exc.reason}", entry.seq) from exc
        state._apply(entry)
    return state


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
