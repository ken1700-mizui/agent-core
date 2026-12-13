"""G13 (pre-3a): the fixes after review P135 (docs/reviews/G13_P135_FIXES.md).

1. After a restore the rest of an allocation does not come back: the restore is applied by
   a part (``RestoreApplication``, ``SpendLedger.apply_restore``); an allocation the
   restored ledger has not released is sealed (``ALLOCATION_SEAL``: its whole amount counts
   as used, and it takes no new hold); a ``CALL_HOLD`` also looks at the envelope; an
   ExactApproval is bound to the owner epoch it was granted in; a Run needs a live binding
   for a call. P135's three scenes are the tests ``test_p135_``.
2. The send gate takes values of the exact types only and sends what it hashed.
3. A hold id whose allocation was charged, released or sealed since is ``HOLD_SETTLED``.
4. No hold of 0; a secret split over two query pairs is found; a request record always
   carries its head.
5. Tests for the reviewer's surviving mutants (the gate's type checks, the mark's floors).

New names are reached through their modules, so that on a tree without them each test
fails by itself. Fakes only.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

import pytest

from agent_core.ports.witness import WitnessUnreachableError
from agent_core.runtime import restore_gate
from agent_core.safety import sag_checks
from agent_core.safety.approval import check_approval
from agent_core.safety.sag_checks import (
    CredentialScanner,
    Form,
    Label,
    Profile,
    SagLimits,
    StoreRequest,
    Target,
    check_store,
    fingerprint,
    request_head,
)
from agent_core.spend import types as spend_types
from agent_core.spend.admin_client import LedgerAdminStore
from agent_core.spend.approval import RunPlan, RunRequest, SpendApproval
from agent_core.spend.binding import BindingBook, BindingState
from agent_core.spend.checkpoint import read_checkpoint, seal_checkpoint
from agent_core.spend.errors import SpendConflictError, SpendIntegrityError, SpendRefusedError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.state import SpendLedgerState, fold
from agent_core.spend.store import AppendResult, AppendStatus
from agent_core.spend.types import MonthStop, SignedEntry
from agent_core.types.errors import ApprovalRejectedError
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.gate import AttemptState, Receipt, ReceiptState, SendGate
from agent_core_egress.ledger_admin import ENTRY_KINDS, STOPPED_ALLOWED, LedgerAdminService
from agent_core_egress.request import (
    CanonicalRequest,
    Credential,
    SealedRequest,
    request_hash,
)
from pre3a_support import chain as chain_module
from pre3a_support.admin_fakes import FakeAudit, FakeBackend, SocketPairLink
from pre3a_support.chain import (
    DEC,
    DEST,
    MAX_APPROVAL_TTL_MS,
    TENANT,
    Backup,
    Chain,
    body_of,
    owner_resumes_restore,
)
from pre3a_support.egress_fakes import FakeClock, FakePepInstances, FakeTransport
from pre3a_support.gate_requests import DEST as GATE_DEST
from pre3a_support.gate_requests import KEY, SEALED, WIRE, registry
from pre3a_support.spend_fakes import FakeSpendStore, applied_restart

S = AttemptState
PEP = "pep-1"
ENV = "env-a"
LEDGER_ID = "ledger-g13-1"
WH = "sha256:" + "7" * 64
OTHER_WH = "sha256:" + "8" * 64


def _refused(reason: str) -> Any:
    return pytest.raises(SpendRefusedError, match=rf"^{reason}$")


# ============================================================== the ledger


def _p1() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"p" * 32, key_id="p1-spend-1")


def _owner() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"w" * 32, key_id="owner-spend-1")


def _ledger(store: Any = None) -> tuple[SpendLedger, FakeSpendStore]:
    raw = FakeSpendStore()
    ledger = SpendLedger(
        store=store if store is not None else raw,
        signer=_p1(),
        owner_verifier=_owner(),
        ledger_id=LEDGER_ID,
        # G16: a handle on a store the test hands in (it may hold records) is opened as
        # a restart whose restore is applied; one on a new store as a first start
        start=LedgerStart.first() if store is None else applied_restart(),
    )
    return ledger, raw


def _open(ledger: SpendLedger, *, amount: int = 300, cap: int = 300, env: str = "envl-1") -> None:
    ledger.open_envelope(envelope_id=env, env_id=ENV, month=DEC, amount=amount, monthly_cap=cap)


def _alloc(ledger: SpendLedger, n: int, amount: int) -> str:
    ledger.allocate(
        alloc_id=f"alloc-{n}",
        run_plan_id=f"plan-{n}",
        run_id=f"run-{n}",
        env_id=ENV,
        month=DEC,
        amount_max=amount,
    )
    return f"alloc-{n}"


def _hold(ledger: SpendLedger, alloc: str, hold: str, amount: int) -> SignedEntry:
    return ledger.hold_call(alloc_id=alloc, hold_id=hold, month=DEC, amount=amount)


def _charge(ledger: SpendLedger, alloc: str, n: int, confirmed: int, pending: int = 0) -> None:
    ledger.charge(
        alloc_id=alloc, charge_id=f"c-{n}", actual_confirmed=confirmed, pending_unknown=pending
    )


def _seal(ledger: SpendLedger, alloc: str, seq: int = 9, witness_hash: str = WH) -> SignedEntry:
    return ledger.seal_allocation(alloc_id=alloc, witness_seq=seq, witness_hash=witness_hash)


def _view(ledger: SpendLedger, alloc: str) -> tuple[int, int, bool]:
    v = ledger.state().allocation(alloc)
    assert v is not None
    return v.actual_confirmed, v.pending_unknown, v.sealed


def _kinds(raw: FakeSpendStore) -> list[str]:
    return [e.body.kind for e in raw.entries]


def _in_flight(cap: int = 100) -> tuple[SpendLedger, FakeSpendStore, str]:
    """P135 H08: an allocation of 100; 10 charged; the backup; 60 more charged (70 of
    100 really spent); P1 lost. The ledger returned is the backup's records."""
    first, store = _ledger()
    _open(first, amount=cap, cap=cap)
    a = _alloc(first, 1, 100)
    _hold(first, a, "h1", 10)
    _charge(first, a, 1, 10)
    backup = list(store.entries)
    _hold(first, a, "h2", 60)
    _charge(first, a, 2, 70)
    old = FakeSpendStore()
    old.entries.extend(backup)
    restored, _ = _ledger(old)
    return restored, old, a


# ---------------------------------------------------------------- 1a. ALLOCATION_SEAL


def test_a_sealed_allocation_counts_in_full_and_takes_no_hold_ever_again() -> None:
    ledger, raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    _hold(ledger, a, "h1", 10)
    _charge(ledger, a, 1, 10)
    assert ledger.state().month_total(DEC) == 10
    entry = _seal(ledger, a)
    assert entry.body.kind == "ALLOCATION_SEAL"
    assert entry.idempotency_key == "allocation_seal:alloc-1:9"
    assert (entry.body.witness_seq, entry.body.witness_hash) == (9, WH)
    assert _view(ledger, a) == (10, 90, True)  # the rest is unknown, all of it
    state = ledger.state()
    assert (state.month_usage(DEC), state.month_total(DEC)) == (100, 100)
    with _refused("ABOVE_ALLOCATION"):
        _hold(ledger, a, "h-new", 1)
    with _refused("ABOVE_ALLOCATION"):
        _hold(ledger, a, "h-new", 90)
    # the real cost is learned later (a CHARGE is a fact and is taken), and the
    # allocation stays sealed. G16 (review P136, low 1) changed what is counted then:
    # a sealed allocation never counts less than at its seal, so the rest stays unknown
    # (before: the count followed the charge down to 70 and the rest could be released)
    _charge(ledger, a, 2, 70)
    assert _view(ledger, a) == (70, 30, True)
    assert ledger.state().month_total(DEC) == 100
    with _refused("ABOVE_ALLOCATION"):
        _hold(ledger, a, "h-new", 1)
    assert _kinds(raw).count("CALL_HOLD") == 1
    # read again from the stored records alone
    again = fold(raw.entries, _p1(), owner_verifier=_owner(), ledger_id=LEDGER_ID)
    assert again.allocation(a) == ledger.state().allocation(a)
    assert again.allocation(a).sealed  # type: ignore[union-attr]


def test_a_seal_is_raised_once_and_never_lowers() -> None:
    ledger, raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    b = _alloc(ledger, 2, 50)
    _charge(ledger, b, 1, 30, 40)  # b ran over: 70 of 50
    first = _seal(ledger, a)
    assert _seal(ledger, a) == first  # the same record
    assert _kinds(raw).count("ALLOCATION_SEAL") == 1
    with pytest.raises(SpendConflictError):
        _seal(ledger, a, witness_hash=OTHER_WH)
    _seal(ledger, a, seq=12)  # a second restore: another record, nothing more to count
    assert _view(ledger, a) == (0, 100, True)
    _seal(ledger, b)  # more than its amount is already counted: not lowered
    assert _view(ledger, b) == (30, 40, True)
    _charge(ledger, a, 2, 20, 0)
    _seal(ledger, a, seq=15)  # sealed again after it was reconciled: unknown again
    assert _view(ledger, a) == (20, 80, True)


def test_a_seal_is_for_an_allocation_that_is_not_released() -> None:
    ledger, raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    with _refused("UNKNOWN_ALLOCATION"):
        _seal(ledger, "alloc-9")
    ledger.release(alloc_id=a, release_id="r-1", release_amount=100)
    with _refused("ALLOCATION_RELEASED"):
        _seal(ledger, a)
    b = _alloc(ledger, 2, 50)
    for seq, witness_hash in ((0, WH), (-1, WH), (9, "7" * 64), (9, "sha256:xyz")):
        with pytest.raises(ValueError, match="validation error"):
            _seal(ledger, b, seq=seq, witness_hash=witness_hash)
    assert "ALLOCATION_SEAL" not in _kinds(raw)


def test_a_sealed_allocation_is_not_released() -> None:
    """G16 (review P136, low 1) changed this test, which was
    ``test_a_sealed_allocation_is_released_only_for_what_is_known_unused``: after a
    later CHARGE of 70 the rest of 30 was released and the month counted 70. A direct
    caller could so lower the count below what was spent (CHARGE(10, 0), then RELEASE
    of 90). Now nothing of a sealed allocation is released and the month keeps 100."""
    ledger, _ = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    _charge(ledger, a, 1, 10)
    _seal(ledger, a)
    with _refused("ALLOCATION_SEALED"):
        ledger.release(alloc_id=a, release_id="r-1", release_amount=1)
    _charge(ledger, a, 2, 70)  # reconciled: 70 was the real cost
    with _refused("HOLDS_ABOVE_ALLOCATION"):  # nor a hold into the next month, ever
        ledger.hold_next_month(
            alloc_id=a, hold_id="nm-1", month="2027-01", call_id="call-1", amount=1
        )
    for amount in (30, 0):
        with _refused("ALLOCATION_SEALED"):
            ledger.release(alloc_id=a, release_id="r-1", release_amount=amount)
    assert ledger.state().month_usage(DEC) == 100


def test_a_seal_that_puts_the_month_above_its_cap_stops_the_month() -> None:
    ledger, raw = _ledger()
    _open(ledger, amount=100, cap=100)
    a = _alloc(ledger, 1, 100)
    _charge(ledger, a, 1, 10)
    # the witness saw 150 used: 50 above the allocation; the total is 10 + 50
    ledger.record_usage_floor(month=DEC, floor=150, witness_seq=9, witness_hash=WH)
    assert not ledger.state().month_stopped(DEC)
    _seal(ledger, a)
    state = ledger.state()
    assert state.month_total(DEC) == 150
    assert state.month_stopped(DEC)
    stop = raw.entries[-1].body
    assert isinstance(stop, MonthStop)
    assert stop.reason == "OVER_MONTH_CAP"


def test_the_checkpoint_keeps_seals_and_settled_holds() -> None:
    ledger, _ = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    b = _alloc(ledger, 2, 50)
    c = _alloc(ledger, 3, 20)
    d = _alloc(ledger, 4, 20)
    _hold(ledger, a, "h1", 10)
    _hold(ledger, b, "h2", 5)
    _hold(ledger, c, "h3", 5)
    _hold(ledger, d, "h4", 5)
    _seal(ledger, a)  # h1 is over by a seal,
    ledger.release(alloc_id=c, release_id="r-c", release_amount=15)  # h3 by a release,
    _charge(ledger, d, 1, 3)  # h4 by a charge; h2 is live
    body = ledger.state().to_checkpoint_body()
    back = SpendLedgerState.from_checkpoint_body(body, verifier=_p1(), owner_verifier=_owner())
    for alloc in (a, b, c, d):
        assert back.allocation(alloc) == ledger.state().allocation(alloc)
    assert [back.allocation(x).sealed for x in (a, b, c, d)] == [True, False, False, False]  # type: ignore[union-attr]
    assert [back.call_hold_settled(h) for h in ("h1", "h2", "h3", "h4", "h9")] == [
        True,
        False,
        True,
        True,
        None,
    ]
    with _refused("ABOVE_ALLOCATION"):
        back.check(spend_types.CallHold(alloc_id=a, hold_id="h5", month=DEC, amount=1))

    def broken(reason: str, **change: Any) -> None:
        with pytest.raises(ValueError, match=rf"^{reason}$"):
            SpendLedgerState.from_checkpoint_body(
                {**body, **change}, verifier=_p1(), owner_verifier=_owner()
            )

    allocs, holds = body["allocs"], body["call_holds"]
    rest = allocs[2:]
    broken(
        "CHECKPOINT_FORM",
        allocs=[{k: v for k, v in allocs[0].items() if k != "sealed"}, *allocs[1:]],
    )
    broken("CHECKPOINT_FORM", allocs=[{**allocs[0], "sealed": 1}, *allocs[1:]])
    # a seal without its record, and a seal's record without the seal
    broken("CHECKPOINT_PARTS", allocs=[allocs[0], {**allocs[1], "sealed": True}, *rest])
    broken("CHECKPOINT_PARTS", allocs=[{**allocs[0], "sealed": False}, *allocs[1:]])
    # each hold as the records leave it: over after a seal, a release, a charge; else live
    for n in range(4):
        flipped = [{**h, "settled": not h["settled"]} if i == n else h for i, h in enumerate(holds)]
        broken("CHECKPOINT_PARTS", call_holds=flipped)
    broken("CHECKPOINT_PARTS", call_holds=holds[:3])  # a hold of the records is missing
    broken("CHECKPOINT_PARTS", call_holds=[*holds, {**holds[1], "hold_id": "h9"}])
    broken(
        "CHECKPOINT_PARTS", call_holds=[holds[0], {**holds[1], "alloc_id": "alloc-9"}, *holds[2:]]
    )
    broken("CHECKPOINT_FORM", call_holds=[*holds, holds[1]])  # an id twice
    broken("CHECKPOINT_FORM", call_holds=[holds[0], {**holds[1], "settled": "no"}, *holds[2:]])
    broken("CHECKPOINT_FORM", call_holds=[holds[0], {**holds[1], "more": 1}, *holds[2:]])
    broken("CHECKPOINT_FORM", call_holds={"h1": holds[0]})
    without = {k: v for k, v in body.items() if k != "call_holds"}
    with pytest.raises(ValueError, match=r"^CHECKPOINT_FORM$"):
        SpendLedgerState.from_checkpoint_body(without, verifier=_p1(), owner_verifier=_owner())


# ---------------------------------------------------------------- 1b, 3, 4. CALL_HOLD


def test_a_hold_on_an_allocation_of_a_closed_envelope_is_refused() -> None:
    """P135 H09."""
    ledger, raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    _hold(ledger, a, "h1", 10)
    ledger.close_envelope(envelope_id="envl-1")
    with _refused("ENVELOPE_NOT_OPEN"):
        _hold(ledger, a, "h2", 10)
    assert _kinds(raw).count("CALL_HOLD") == 1
    _charge(ledger, a, 1, 10)  # what happened is still recorded
    assert _view(ledger, a)[:2] == (10, 0)


def test_a_hold_of_nothing_is_refused() -> None:
    ledger, raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    with _refused("HOLD_AMOUNT_ZERO"):
        _hold(ledger, a, "h1", 0)
    assert "CALL_HOLD" not in _kinds(raw)
    _hold(ledger, a, "h1", 1)


def test_the_id_of_a_hold_that_was_charged_is_settled() -> None:
    """P135 #3: after the call's CHARGE the same ``hold_call`` gave back the first
    record and held nothing."""
    ledger, raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    b = _alloc(ledger, 2, 100)
    first = _hold(ledger, a, "h1", 40)
    _hold(ledger, b, "h2", 40)
    assert ledger.state().call_hold_settled("h1") is False
    assert _hold(ledger, a, "h1", 40) == first  # asked again before anything else: the same
    _charge(ledger, b, 1, 5)  # another allocation's charge settles nothing of this one
    assert _hold(ledger, a, "h1", 40) == first
    before = ledger.state()
    _charge(ledger, a, 2, 25)  # the call's cost: the hold is over
    assert ledger.state().call_hold_settled("h1") is True
    assert before.call_hold_settled("h1") is False  # a state already read is not changed
    with _refused("HOLD_SETTLED"):
        _hold(ledger, a, "h1", 40)
    with _refused("HOLD_SETTLED"):  # also with another amount (not a conflict first)
        _hold(ledger, a, "h1", 41)
    with _refused("HOLD_SETTLED"):
        _hold(ledger, b, "h2", 40)
    assert _view(ledger, a)[:2] == (25, 0)
    assert _kinds(raw).count("CALL_HOLD") == 2
    _hold(ledger, a, "h3", 40)  # a new id takes a new hold
    assert _view(ledger, a)[:2] == (25, 40)
    assert ledger.state().call_hold_settled("h-none") is None


def test_a_hold_id_is_settled_by_a_release_and_by_a_seal() -> None:
    ledger, _ = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    b = _alloc(ledger, 2, 100)
    _hold(ledger, a, "h1", 40)
    _hold(ledger, b, "h2", 40)
    ledger.release(alloc_id=a, release_id="r-1", release_amount=60)
    with _refused("HOLD_SETTLED"):
        _hold(ledger, a, "h1", 40)
    _seal(ledger, b)
    with _refused("HOLD_SETTLED"):  # P135 H08f: an id of before the restore
        _hold(ledger, b, "h2", 40)


class _Racing(FakeSpendStore):
    """A store with another writer: before each of the next appends the other writer
    gets in (``others``), and the append is answered ``HEAD_MOVED``."""

    def __init__(self) -> None:
        super().__init__()
        self.others: list[Callable[[], None]] = []
        self._other_writes = False

    def append_conditional(self, entry: SignedEntry, expected_head_seq: int) -> AppendResult:
        if self.others and not self._other_writes:
            self._other_writes = True
            try:
                self.others.pop(0)()
            finally:
                self._other_writes = False
            return AppendResult(
                status=AppendStatus.HEAD_MOVED, head_seq=self.head_seq, existing=None
            )
        return super().append_conditional(entry, expected_head_seq)


def _two_writers() -> tuple[SpendLedger, SpendLedger, _Racing, str]:
    raw = _Racing()
    mine, _ = _ledger(raw)
    other, _ = _ledger(raw)
    _open(mine)
    return mine, other, raw, _alloc(mine, 1, 100)


def _call_and_charge(other: SpendLedger, a: str) -> None:
    _hold(other, a, "h1", 40)
    _charge(other, a, 1, 25)


def test_a_hold_another_writer_took_and_settled_is_not_handed_out_as_a_duplicate() -> None:
    """The id is not in the state this writer read; the store answers DUPLICATE."""
    mine, other, raw, a = _two_writers()
    raw.append_faults.append(lambda _store: _call_and_charge(other, a))  # just before the append
    with _refused("HOLD_SETTLED"):
        _hold(mine, a, "h1", 40)
    assert _kinds(raw).count("CALL_HOLD") == 1
    assert _view(mine, a)[:2] == (25, 0)

    # the other writer's hold, not yet settled, is the same hold: handed back
    def other_holds(_store: FakeSpendStore) -> None:
        _hold(other, a, "h2", 30)

    raw.append_faults.append(other_holds)
    assert _hold(mine, a, "h2", 30).body.hold_id == "h2"  # type: ignore[union-attr]
    assert _kinds(raw).count("CALL_HOLD") == 2


def test_a_hold_settled_while_the_write_was_not_confirmed_is_not_handed_out() -> None:
    """Every try is answered HEAD_MOVED; on the last one the other writer takes the
    same hold and charges it. What is read back at the end is a settled hold."""
    mine, other, raw, a = _two_writers()
    raw.others = [lambda: None, lambda: None, lambda: _call_and_charge(other, a)]
    with _refused("HOLD_SETTLED"):
        _hold(mine, a, "h1", 40)
    assert raw.others == []
    assert _kinds(raw).count("CALL_HOLD") == 1


def test_a_seal_goes_through_the_admin_channel_while_stopped() -> None:
    assert "ALLOCATION_SEAL" in ENTRY_KINDS
    # a seal only raises what is counted, and a restore writes it while stopped
    # (G15: RESTORE_APPLIED, the last record of a restore's application, joined the list)
    # G20 changed it again: REVOCATION_RECORDED (a revocation only takes away) joined.
    # G21 changed it again: OUTCOME_UNKNOWN (a restore's record, no sum moves) joined.
    assert (
        frozenset(
            {
                "OUTCOME_UNKNOWN",
                "ENVELOPE_CLOSE",
                "CHARGE",
                "MONTH_STOP",
                "USAGE_FLOOR",
                "ALLOCATION_SEAL",
                "RESTORE_APPLIED",
                "REVOCATION_RECORDED",
            }
        )
        == STOPPED_ALLOWED
    )
    raw = FakeSpendStore()
    stopped = [False]
    service = LedgerAdminService(
        backend=FakeBackend(raw),
        audit=FakeAudit(),
        clock=FakeClock(),
        p1_uid=os.getuid(),
        is_stopped=lambda: stopped[0],
    )
    ledger, _ = _ledger(LedgerAdminStore(SocketPairLink(service)))
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    _hold(ledger, a, "h1", 10)
    stopped[0] = True
    _seal(ledger, a)
    assert _kinds(raw)[-1] == "ALLOCATION_SEAL"
    stopped[0] = False
    with _refused("HOLD_SETTLED"):
        _hold(ledger, a, "h1", 10)


# ---------------------------------------------------------------- 1a, 1d. apply_restore


def _apply(ledger: SpendLedger, **kw: Any) -> Any:
    args: dict[str, Any] = {
        "witness_seq": 9,
        "witness_hash": WH,
        "usage_floor": {DEC: 100},
        "void_envelopes": frozenset({"envl-1"}),
    }
    args.update(kw)
    return ledger.apply_restore(**args)


@pytest.mark.parametrize("cap", [100, 300])
def test_p135_the_ledger_alone_after_a_restore_gives_no_rest_back(cap: int) -> None:
    """P135 H08 (the ledger's own form): 70 of 100 was really spent, the restored ledger
    knows 10. A hold of 90 was written; 70 + 90 = 160 against an allocation of 100."""
    ledger, raw, a = _in_flight(cap)
    real_use = 70
    done = _apply(ledger)
    assert (done.sealed, done.floors, done.closed) == ((a,), (), ("envl-1",))
    owner_resumes_restore(ledger, 9, signer=_owner())  # G21 changed: RECOVERING until resumed
    assert _view(ledger, a) == (10, 90, True)
    for amount in (90, 1):
        with _refused("ABOVE_ALLOCATION"):
            _hold(ledger, a, "h-new", amount)
    with _refused("HOLD_SETTLED"):  # the id of a hold the backup holds
        _hold(ledger, a, "h1", 10)
    state = ledger.state()
    assert state.month_total(DEC) == 100
    assert state.month_total(DEC) >= real_use
    assert state.envelope_state("envl-1") == "CLOSED"
    assert _kinds(raw).count("CALL_HOLD") == 1  # the backup's own, none since
    # the ledger read again from its records alone still refuses
    alone, _ = _ledger(raw)
    with _refused("ABOVE_ALLOCATION"):
        _hold(alone, a, "h-new", 90)
    # also when the envelope is not closed and the caller reconciles to what it knows
    _charge(ledger, a, 9, 10)
    with _refused("ABOVE_ALLOCATION"):
        _hold(ledger, a, "h-new", 1)


def test_apply_restore_seals_floors_and_closes_once() -> None:
    ledger, raw = _ledger()
    _open(ledger, amount=300, cap=400)
    a = _alloc(ledger, 1, 100)
    b = _alloc(ledger, 2, 50)
    c = _alloc(ledger, 3, 30)
    ledger.release(alloc_id=b, release_id="r-b", release_amount=50)
    ledger.open_envelope(
        envelope_id="envl-jan", env_id=ENV, month="2027-01", amount=10, monthly_cap=10
    )
    before = len(raw.entries)
    done = _apply(
        ledger,
        usage_floor={DEC: 200, "2027-01": 0, "2026-11": 40},
        void_envelopes=frozenset({"envl-1", "envl-gone"}),
    )
    # unreleased allocations are sealed (not the released one); only months below their
    # floor get a record; only an open envelope of the void ones is closed
    assert done.sealed == (a, c)
    assert done.floors == ("2026-11", DEC)
    assert done.closed == ("envl-1",)
    assert _kinds(raw)[before:] == [
        "ALLOCATION_SEAL",
        "ALLOCATION_SEAL",
        "USAGE_FLOOR",
        "USAGE_FLOOR",
        "ENVELOPE_CLOSE",
        "RESTORE_APPLIED",  # G15: the application's last record
    ]
    state = ledger.state()
    assert (state.month_usage(DEC), state.month_usage("2026-11")) == (200, 40)
    assert state.month_total(DEC) == 100 + 30 + 70
    assert state.envelope_state("envl-jan") == "OPEN"
    assert not state.allocation(b).sealed  # type: ignore[union-attr]
    # applied again after it ended: G16 (review P136, low 2) changed this. Before, the
    # second application went through and wrote nothing; now a restore is applied once
    # at a witness head and the second one is refused (still nothing is written).
    with _refused("RESTORE_ALREADY_APPLIED"):
        _apply(
            ledger,
            usage_floor={DEC: 200, "2027-01": 0, "2026-11": 40},
            void_envelopes=frozenset({"envl-1", "envl-gone"}),
        )
    assert len(raw.entries) == before + 6
    empty, raw_empty = _ledger()  # also with nothing to write: the head is checked first
    for bad in ({"witness_seq": 0}, {"witness_hash": "x"}):
        for target in (ledger, empty):
            with pytest.raises(ValueError, match="validation error"):
                _apply(target, usage_floor={}, void_envelopes=(), **bad)
    assert len(raw.entries) == before + 6
    assert raw_empty.entries == []


def test_apply_restore_writes_the_month_stop_a_seal_owes() -> None:
    ledger, raw = _ledger()
    _open(ledger, amount=100, cap=100)
    a = _alloc(ledger, 1, 100)
    _charge(ledger, a, 1, 10)
    ledger.record_usage_floor(month=DEC, floor=150, witness_seq=4, witness_hash=OTHER_WH)
    assert not ledger.state().month_stopped(DEC)  # 10 + 50 of a cap of 100
    done = _apply(ledger, usage_floor={DEC: 150}, void_envelopes=())
    assert (done.sealed, done.floors, done.closed) == ((a,), (), ())
    # 100 + 50: the stop at once (G15: then the application's last record)
    assert _kinds(raw)[-3:] == ["ALLOCATION_SEAL", "MONTH_STOP", "RESTORE_APPLIED"]
    state = ledger.state()
    assert state.month_stopped(DEC)
    assert state.owed_stops() == ()


# ============================================================== 1a. RestoreApplication


class _Ledger:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.resumed: set[int] = set()  # G21: the witness seqs the owner resumed

    def apply_restore(self, **kw: Any) -> str:
        self.calls.append(kw)
        return "ledger-result"

    def restore_resumed(self, witness_seq: int) -> bool:
        return witness_seq in self.resumed


class _Bindings:
    def __init__(self) -> None:
        self.voided: list[str] = []

    def void_approval(self, approval_id: str) -> tuple[()]:
        self.voided.append(approval_id)
        return ()


class _Pep:
    def __init__(self) -> None:
        self.revoked: list[int] = []

    def revoke(self, new_gen: int) -> str:
        self.revoked.append(new_gen)
        return f"ack-{new_gen}"


def _decision(blocked: tuple[str, ...] = ()) -> Any:
    gens = restore_gate.Generations(owner_epoch=6, access_epoch=7, revocation_gen=10, worker_gen=3)
    decision = restore_gate.RestoreDecision(
        blocked=blocked,
        witness_head=9,
        void_approvals=frozenset({"appr-1", "appr-2"}),
        void_envelopes=frozenset() if blocked else frozenset({"envl-1"}),
        usage_floor={} if blocked else {DEC: 85},
        new_generations=None if blocked else gens,
        witness_head_hash=None if blocked else WH,
    )
    # G16: an application takes only a decision the gate sealed. These tests are about
    # the application's steps for a decision of a chosen shape, so the test stands in
    # for the gate here (its private seal); that a hand-made decision is refused is
    # pinned in test_g16.
    return restore_gate._sealed(decision)


class _Witness:
    """G20: an open restore writes its generation floor to the witness first."""

    def __init__(self) -> None:
        self.floors: list[object] = []

    def floor(self, generations: object) -> None:
        self.floors.append(generations)


def _restore_refused(reason: str) -> Any:
    return pytest.raises(restore_gate.RestoreRefusedError, match=rf"^{reason}$")


def test_a_restore_is_stopped_until_it_is_applied_and_the_owner_resumes() -> None:
    app = restore_gate.RestoreApplication(_decision())
    ledger, bindings, pep = _Ledger(), _Bindings(), _Pep()
    assert (app.stopped, app.blocked, app.applied) == (True, (), False)
    with _restore_refused("STOPPED"):
        app.check()
    with _restore_refused("RESTORE_NOT_APPLIED"):  # R5 only after the corrections are in
        app.owner_resume()
    witness = _Witness()  # G20: required for an open restore
    done = app.apply(ledger=ledger, bindings=bindings, peps=(pep,), witness=witness)
    assert len(witness.floors) == 1
    assert bindings.voided == ["appr-1", "appr-2"]
    assert ledger.calls == [
        {
            "witness_seq": 9,
            "witness_hash": WH,
            "usage_floor": {DEC: 85},
            "void_envelopes": frozenset({"envl-1"}),
        }
    ]
    assert pep.revoked == [10]
    assert (done.ledger, done.acks, done.void_approvals) == (
        "ledger-result",
        ("ack-10",),
        ("appr-1", "appr-2"),
    )
    assert (app.stopped, app.applied) == (True, True)
    with _restore_refused("STOPPED"):  # applied, and still stopped: only the owner lifts it
        app.check()
    # G21 changed this expectation: the owner's resume must be in the ledger first (R12)
    with _restore_refused("OWNER_RESUME_NOT_RECORDED"):
        app.owner_resume()
    ledger.resumed.add(9)
    app.owner_resume()
    assert not app.stopped
    app.check()


def test_a_blocked_restore_voids_the_approvals_and_cannot_be_resumed() -> None:
    app = restore_gate.RestoreApplication(_decision(("WITNESS_ROLLED_BACK", "POLICY_FORKED")))
    ledger, bindings, pep = _Ledger(), _Bindings(), _Pep()
    done = app.apply(ledger=ledger, bindings=bindings, peps=(pep,))
    assert bindings.voided == ["appr-1", "appr-2"]  # R7 holds also when blocked
    assert (ledger.calls, pep.revoked) == ([], [])  # no correction is handed out
    assert (done.ledger, done.acks) == (None, ())
    assert app.blocked == ("WITNESS_ROLLED_BACK", "POLICY_FORKED")
    with _restore_refused("WITNESS_ROLLED_BACK"):
        app.check()
    with _restore_refused("RESTORE_BLOCKED"):
        app.owner_resume()
    assert app.stopped


def test_a_restore_whose_application_fails_stays_stopped() -> None:
    class Failing(_Ledger):
        def apply_restore(self, **kw: Any) -> str:
            raise SpendRefusedError("UNKNOWN_ALLOCATION")

    app = restore_gate.RestoreApplication(_decision())
    with _refused("UNKNOWN_ALLOCATION"):
        app.apply(ledger=Failing(), bindings=_Bindings(), witness=_Witness())
    assert not app.applied
    with _restore_refused("RESTORE_NOT_APPLIED"):
        app.owner_resume()
    again = _Ledger()
    app.apply(ledger=again, bindings=_Bindings(), witness=_Witness())  # tried again
    again.resumed.add(9)  # G21: the owner's resume is in the ledger (R12)
    app.owner_resume()
    with pytest.raises(TypeError):
        restore_gate.RestoreApplication("open")  # type: ignore[arg-type]


def test_an_approved_action_is_bound_to_the_owner_epoch() -> None:
    bind = restore_gate.epoch_bound_action
    action = "sha256:" + "a" * 64
    at_5 = bind(action, 5)
    assert at_5 == bind(action, 5)
    assert at_5.startswith("sha256:")
    assert len(at_5) == 71
    assert len({at_5, bind(action, 6), bind("sha256:" + "b" * 64, 5), action}) == 4
    for bad_action, bad_epoch in (("a" * 64, 5), (action, -1), (action, True), (action, "5")):
        with pytest.raises(ValueError, match=r"BAD_ACTION|BAD_EPOCH"):
            bind(bad_action, bad_epoch)  # type: ignore[arg-type]


# ============================================================== 1c. the binding of a call


def _book() -> BindingBook:
    from datetime import UTC, datetime, timedelta

    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    book = BindingBook()
    book.register(
        SpendApproval(
            approval_id="appr-1",
            approver="owner",
            approval_epoch=5,
            valid_from=now - timedelta(hours=1),
            expires_at=now + timedelta(days=1),
            monthly_cap=1000,
            model_ids=("model-a",),
            environment_id=ENV,
            site_id="site-1",
            run_plans=tuple(
                RunPlan(
                    run_plan_id=f"plan-{n}",
                    task_id=f"task-{n}",
                    config_id="cfg-1",
                    config_hash="sha256:" + "1" * 64,
                    model_id="model-a",
                    estimate=10,
                    max_cost=10,
                )
                for n in (1, 2, 3)
            ),
        )
    )
    for n in (1, 2):
        book.start(
            RunRequest(
                run_id=f"run-{n}",
                run_plan_id=f"plan-{n}",
                approval_id="appr-1",
                approval_epoch=5,
                task_id=f"task-{n}",
                config_id="cfg-1",
                config_hash="sha256:" + "1" * 64,
                model_id="model-a",
                environment_id=ENV,
                site_id="site-1",
                max_cost=10,
            ),
            now=now,
            current_epoch=5,
            run_recovering=False,
        )
    return book


def test_a_call_needs_the_live_binding_of_its_run() -> None:
    book = _book()
    from datetime import UTC, datetime

    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)  # G23: check_call asks the time too
    bound = book.check_call("run-1", current_epoch=5, now=now)
    assert (bound.run_id, bound.state) == ("run-1", BindingState.BOUND)
    with _refused("NOT_BOUND"):
        book.check_call("run-9", current_epoch=5, now=now)
    with _refused("EPOCH_STALE"):
        book.check_call("run-1", current_epoch=6, now=now)
    book.consume("run-2")
    with _refused("BINDING_CONSUMED"):
        book.check_call("run-2", current_epoch=5, now=now)
    book.void_approval("appr-1")  # what a restore does (R7)
    with _refused("BINDING_VOID"):
        book.check_call("run-1", current_epoch=5, now=now)
    book.advance_epoch(6)
    with _refused("EPOCH_BELOW_FLOOR"):  # the book's floor: an older epoch is not asked
        book.check_call("run-1", current_epoch=5, now=now)


# ============================================================== 2, 5. the send gate


def _receipt(n: int = 1, request: SealedRequest = SEALED) -> Receipt:
    return Receipt(
        receipt_id=f"rcpt-{n}",
        permit_id=f"permit-{n}",
        attempt_id=f"att-{n}",
        pep_instance_id=PEP,
        revocation_gen=7,
        expires_mono=1100.0,
        approval_expires_mono=1200.0,
        request_hash=request.request_hash,
        destination_id=request.request.destination_id,
    )


def _gate() -> tuple[SendGate, FakeTransport]:
    transport = FakeTransport()
    gate = SendGate(
        pep_instance_id=PEP,
        revocation_gen=7,
        clock=FakeClock(),
        transport=transport,
        margin=0.5,
        instances=FakePepInstances(),
        registry=registry(),
        key=KEY,
    )
    gate.grant_lease(3.0)
    return gate, transport


EVIL = b'{"t": "NOT-APPROVED"}'


class _Body(bytes):
    def __radd__(self, head: bytes) -> bytes:  # head + body, when the wire is built
        return bytes(head) + EVIL


class _Text(str):
    __slots__ = ()

    def __format__(self, spec: str) -> str:  # an f-string, when the wire is built
        return "v\r\nx-injected: 1"

    def __add__(self, other: str) -> str:
        return "/v1/files/evil" + other


class _Request(CanonicalRequest):
    def canonical_bytes(self) -> bytes:  # the approved request's form, whatever it holds
        return SEALED.request.canonical_bytes()


def _with(**change: Any) -> SealedRequest:
    """SEALED with fields of its request replaced without validation."""
    fields = {name: getattr(SEALED.request, name) for name in CanonicalRequest.model_fields}
    built = CanonicalRequest.model_construct(**{**fields, **change})
    return SEALED.model_copy(update={"request": built})


def _bare_request() -> SealedRequest:
    bare = CanonicalRequest.model_construct(destination_id=GATE_DEST)  # type: ignore[call-arg]
    return SEALED.model_copy(update={"request": bare})


def _lying_seal() -> SealedRequest:
    fields = {name: getattr(SEALED.request, name) for name in CanonicalRequest.model_fields}
    lying = _Request(**{**fields, "body": EVIL})
    assert request_hash(lying, KEY) == SEALED.request_hash  # the hash of the approved one
    return SealedRequest(
        request=lying,
        request_hash=SEALED.request_hash,
        labels=SEALED.labels,
        action_hash=SEALED.action_hash,
    )


def _validated_with_a_body_subclass() -> SealedRequest:
    fields = {name: getattr(SEALED.request, name) for name in CanonicalRequest.model_fields}
    request = CanonicalRequest(**{**fields, "body": _Body(SEALED.request.body or b"")})
    return SEALED.model_copy(update={"request": request})


ODD_REQUESTS: dict[str, Callable[[], SealedRequest]] = {
    "body-subclass-validated": _validated_with_a_body_subclass,
    "body-subclass": lambda: _with(body=_Body(SEALED.request.body or b"")),
    "body-bytearray": lambda: _with(body=bytearray(SEALED.request.body or b"")),
    "path-subclass": lambda: _with(path=_Text(SEALED.request.path)),
    "method-subclass": lambda: _with(method=_Text("POST")),
    "host-subclass": lambda: _with(host=_Text(SEALED.request.host)),
    "port-bool": lambda: _with(port=True),
    "port-out-of-range": lambda: _with(port=70000),
    "scheme-other": lambda: _with(scheme="http"),
    "fields-missing": _bare_request,
    "header-value-subclass": lambda: _with(headers=(("accept", _Text("x")),)),
    "header-name-subclass": lambda: _with(headers=((_Text("accept"), "x"),)),
    "headers-list": lambda: _with(headers=[("accept", "x")]),
    "header-pair-list": lambda: _with(headers=(["accept", "x"],)),
    "query-value-subclass": lambda: _with(query=(("a", _Text("1")),)),
    "query-triple": lambda: _with(query=(("a", "1", "2"),)),
    "request-subclass": _lying_seal,  # the reviewer's mutant X01
    "seal-hash-subclass": lambda: SEALED.model_copy(
        update={"request_hash": _Text(SEALED.request_hash)}
    ),
}


@pytest.mark.parametrize("name", sorted(ODD_REQUESTS))
def test_the_gate_takes_values_of_the_exact_types_only(name: str) -> None:
    """P135 #2: with a body of a subclass of ``bytes`` the hash was the approved one and
    other bytes went out. Refused before the claim: the Receipt is still good."""
    gate, transport = _gate()
    gate.accept_receipt(_receipt())
    odd = ODD_REQUESTS[name]()
    for call in (gate.send, gate.begin):
        with pytest.raises(EgressRefusedError, match=r"^BAD_REQUEST$"):
            call("rcpt-1", odd)
    assert transport.events == []
    assert gate.receipt_state("rcpt-1") is ReceiptState.ISSUED
    assert gate.send("rcpt-1", SEALED).written
    assert bytes(transport.connections[0].received) == WIRE


class _Credential(Credential):
    pass


@pytest.mark.parametrize(
    "credential",
    [
        Credential(destination_id=GATE_DEST, value=_Text("v" * 20)),
        Credential(destination_id=_Text(GATE_DEST), value="v" * 20),
        _Credential(destination_id=GATE_DEST, value="v" * 20),  # the reviewer's mutant X03
    ],
    ids=["value-subclass", "destination-subclass", "credential-subclass"],
)
def test_the_gate_takes_a_credential_of_the_exact_types_only(credential: Credential) -> None:
    gate, transport = _gate()
    gate.accept_receipt(_receipt())
    with pytest.raises(EgressRefusedError, match=r"^BAD_REQUEST$"):
        gate.send("rcpt-1", SEALED, credential)
    assert transport.events == []
    assert gate.receipt_state("rcpt-1") is ReceiptState.ISSUED
    good = Credential(destination_id=GATE_DEST, value="v" * 20)
    assert gate.send("rcpt-1", SEALED, good).written
    assert b"x-injected" not in bytes(transport.connections[0].received)


def test_the_gate_sends_the_very_values_it_hashed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The caller's object is changed between the hash and the build (as another thread
    could): what goes out is still what was hashed, because the gate works on its own
    copy, taken once."""
    gate, transport = _gate()
    gate.accept_receipt(_receipt())
    mine = SEALED.model_copy(update={"request": SEALED.request.model_copy()})
    real = request_hash
    seen: list[CanonicalRequest] = []

    def hash_then_swap(request: CanonicalRequest, key: bytes) -> str:
        digest = real(request, key)
        seen.append(request)
        object.__setattr__(mine.request, "body", EVIL)  # the caller's object, after the hash
        return digest

    monkeypatch.setattr("agent_core_egress.gate.request_hash", hash_then_swap)
    d = gate.send("rcpt-1", mine)
    assert d.written
    assert mine.request.body == EVIL  # the caller's object was changed
    assert bytes(transport.connections[0].received) == WIRE
    assert seen
    assert all(r is not mine.request for r in seen)  # the gate's own copy was hashed
    assert all(type(r) is CanonicalRequest for r in seen)


# ============================================================== 4. the SAG

SECRET = "my-registered-secret-value-0001"  # noqa: S105 - a fake registered secret
CANARY = "canary-g13-do-not-send"
SCAN_KEY = b"s" * 32
AUDIT_KEY = b"a" * 32
LIMITS = SagLimits(
    max_bytes={t: 4096 for t in Target},
    max_retention_days={t: 30 for t in Target},
    record_keys=frozenset({"run_id", "event"}),
    max_record_bytes=4096,
)


def _record(head: bytes, *, data: bytes = b'{"t": "hello"}', form: Form = Form.BODY) -> Any:
    request = StoreRequest(
        target=Target.REQUEST_RECORD,
        form=form,
        data=data,
        labels=frozenset({Label.INTERNAL}),
        encryption_key_id="run-key-1",
        lineage_ref="lineage-1",
        retention_days=7,
        profile=Profile.STANDARD,
        head=head,
    )
    scanner = CredentialScanner(
        scan_key=SCAN_KEY,
        fingerprints=frozenset({fingerprint(SECRET, SCAN_KEY)}),
        canaries=(CANARY,),
    )
    return check_store(request, scanner=scanner, limits=LIMITS, audit_key=AUDIT_KEY)


def _head(**kw: Any) -> bytes:
    args: dict[str, Any] = {"method": "POST", "path": "/v1/messages", "query": (), "headers": ()}
    args.update(kw)
    return request_head(**args)


A, B = SECRET[:15], SECRET[15:]
C1, C2 = CANARY[:11], CANARY[11:]
SPLIT_HEADS: dict[str, dict[str, Any]] = {
    "two-query-values": {"query": (("a", A), ("b", B))},
    "two-query-values-among-others": {"query": (("x", "1"), ("a", A), ("b", B), ("y", "2"))},
    "two-query-values-not-next-to-each-other": {"query": (("a", A), ("m", ""), ("b", B))},
    "two-query-names": {"query": ((A, "1"), (B, "2"))},
    "canary-in-two-query-values": {"query": (("a", C1), ("b", C2))},
    "two-header-values": {"headers": (("accept", A), ("accept-language", B))},
}


@pytest.mark.parametrize("name", sorted(SPLIT_HEADS))
def test_the_sag_finds_a_secret_split_over_two_pairs_of_the_head(name: str) -> None:
    """P135 #7: a secret cut in two query values was not found (each half is clean)."""
    facts = _record(_head(**SPLIT_HEADS[name]))
    assert facts.decision == "DENIED"
    assert "CREDENTIAL_FOUND" in facts.reasons
    assert all(f.view.startswith("head_") for f in facts.findings)
    record = repr(facts.to_record())
    assert SECRET not in record
    assert CANARY not in record


def test_the_joined_lines_of_a_head() -> None:
    one = request_head(
        method="POST", path="/v1/messages", query=(("a", "1"),), headers=(("accept", "x"),)
    )
    assert one == b"POST /v1/messages\na=1\naccept: x\n"  # one pair: nothing to join
    two = request_head(
        method="POST",
        path="/v1/messages",
        query=(("a", "1"), ("b", "2")),
        headers=(("accept", "x"), ("accept-language", "y")),
    )
    assert two == b"POST /v1/messages\na=1\nb=2\naccept: x\naccept-language: y\nab\n12\nxy\n"
    # clean halves that are not a secret together pass
    near = _record(_head(query=(("a", A), ("b", B[:-1] + "2"))))
    assert near.allowed
    assert near.findings == ()


@pytest.mark.parametrize("form", [Form.BODY, Form.RECORD])
def test_a_request_record_carries_its_head_in_every_form(form: Form) -> None:
    """P135 #7: as a RECORD a request record passed without a head."""
    data = b'{"run_id": "r-1", "event": "request"}'
    facts = _record(b"", data=data, form=form)
    assert facts.decision == "DENIED"
    assert "REQUEST_HEAD_REQUIRED" in facts.reasons
    with_head = _record(_head(), data=data, form=form)
    assert "REQUEST_HEAD_REQUIRED" not in with_head.reasons
    in_head = _record(_head(path=f"/v1/files/{SECRET}"), data=data, form=form)
    assert "CREDENTIAL_FOUND" in in_head.reasons
    assert sag_checks.Target.REQUEST_RECORD is Target.REQUEST_RECORD


# ============================================================== 5. the mark's floors


def _floored() -> tuple[SpendLedger, dict[str, Any]]:
    ledger, _ = _ledger()
    _open(ledger, amount=100, cap=100)
    a = _alloc(ledger, 1, 40)
    _charge(ledger, a, 1, 25)
    ledger.release(alloc_id=a, release_id="r-1", release_amount=15)
    ledger.record_usage_floor(month=DEC, floor=85, witness_seq=4, witness_hash=WH)
    return ledger, ledger.state().to_checkpoint_body()


def _read(body: dict[str, Any]) -> SpendLedgerState:
    return SpendLedgerState.from_checkpoint_body(body, verifier=_p1(), owner_verifier=_owner())


def test_a_mark_holds_a_floor_only_for_a_month_with_a_floor_record_and_only_once() -> None:
    """The reviewer's mutants X10 and X11 lived: nothing looked at these two checks."""
    _, body = _floored()
    assert body["floors"] == [[DEC, 60]]
    assert _read(body).month_usage(DEC) == 85
    with pytest.raises(ValueError, match=r"^CHECKPOINT_PARTS$"):  # X10: no USAGE_FLOOR record
        _read({**body, "floors": [[DEC, 60], ["2026-11", 5]]})
    with pytest.raises(ValueError, match=r"^CHECKPOINT_PARTS$"):
        _read({**body, "floors": [["2027-01", 60]]})
    with pytest.raises(ValueError, match=r"^CHECKPOINT_FORM$"):  # X11: the month twice
        _read({**body, "floors": [[DEC, 30], [DEC, 30]]})
    with pytest.raises(ValueError, match=r"^CHECKPOINT_FORM$"):
        _read({**body, "floors": [[DEC, 60], [DEC, 60]]})


def test_a_mark_of_an_older_form_is_refused() -> None:
    """A mark written before G12 has no ``floors``; one written before G13 has no
    ``call_holds`` and no ``sealed``. None is read as if the part were empty."""
    _, body = _floored()
    for missing in ("floors", "call_holds"):
        old = {k: v for k, v in body.items() if k != missing}
        with pytest.raises(ValueError, match=r"^CHECKPOINT_FORM$"):
            _read(old)
    old_allocs = [{k: v for k, v in a.items() if k != "sealed"} for a in body["allocs"]]
    with pytest.raises(ValueError, match=r"^CHECKPOINT_FORM$"):
        _read({**body, "allocs": old_allocs})
    with pytest.raises(ValueError, match=r"^CHECKPOINT_FORM$"):
        _read({**body, "more": []})


class _Mark:
    def __init__(self, data: bytes | None) -> None:
        self.data = data

    def load(self) -> bytes | None:
        return self.data

    def save(self, data: bytes) -> None:
        self.data = data


@pytest.mark.parametrize("missing", ["floors", "call_holds", "sealed"])
def test_a_ledger_does_not_start_from_a_signed_mark_of_an_older_form(missing: str) -> None:
    """The mark is P1's own, signed, and still not read: its form is the older one."""
    first, raw = _ledger()
    _open(first)
    _hold(first, _alloc(first, 1, 100), "h1", 10)
    body = first.state().to_checkpoint_body()
    assert (
        read_checkpoint(
            seal_checkpoint(body, _p1()), _p1(), owner_verifier=_owner(), ledger_id=LEDGER_ID
        ).call_hold_settled("h1")
        is False
    )
    if missing == "sealed":
        old = {**body, "allocs": [{k: v for k, v in body["allocs"][0].items() if k != missing}]}
    else:
        old = {k: v for k, v in body.items() if k != missing}
    ledger = SpendLedger(
        store=raw,
        signer=_p1(),
        owner_verifier=_owner(),
        ledger_id=LEDGER_ID,
        checkpoint=_Mark(seal_checkpoint(old, _p1())),
        start=LedgerStart.first(),
    )
    with pytest.raises(SpendIntegrityError, match=r"^CHECKPOINT_INVALID"):
        ledger.state()
    with pytest.raises(SpendIntegrityError, match=r"^CHECKPOINT_INVALID"):
        _hold(ledger, "alloc-1", "h2", 10)
    assert _kinds(raw).count("CALL_HOLD") == 1


# ============================================================== 1d. P135's scenes in the chain


def _lost_in_flight() -> tuple[Chain, Backup, Any]:
    """P135 C1: an envelope and a cap of 100, run-1's allocation of 100; 10 charged; the
    backup; 60 more charged with the approval ``used`` (70 of 100); P1 is lost."""
    chain = Chain()
    chain.boot()
    chain.owner_opens_envelope("envl-1", amount=100, monthly_cap=100)
    chain.owner_spend_approval(("plan-1", 100))
    chain.start_run("plan-1", "run-1")
    one = body_of("one")
    chain.answer(chain.call("run-1", chain.owner_approves(one, max_cost=10), body=one), actual=10)
    backup = chain.backup()
    two = body_of("two")
    used = chain.owner_approves(two, max_cost=60)
    first = chain.call("run-1", used, body=two)
    assert first.sent
    chain.answer(first, actual=60)
    assert chain.call("run-1", used, body=two).stage == "APPROVAL"  # used: not a second time
    return chain, backup, used


REAL_USE = 70


def _sent_bytes(chain: Chain) -> int:
    return sum(len(conn.received) for conn in chain.p3.transport.connections)


def test_p135_a_call_of_90_by_the_old_run_after_a_restore_is_not_sent() -> None:
    """P135 C1f: it was SENT; the ledger then showed a month total of 100 under a cap of
    100 while 70 + 90 = 160 was really spent or held."""
    chain, backup, _used = _lost_in_flight()
    head_seq, head_hash = chain.witness.head_seq, chain.witness.head_hash
    decision, restored = chain.restore(backup)
    assert decision.open
    assert decision.unreleased_allocations == ("alloc-run-1",)
    assert head_seq > 1
    # the seal names the witness head the decision was made at (not the first record)
    assert (decision.witness_head, decision.witness_head_hash) == (head_seq, head_hash)
    seal_entry = restored.raw_store.entries[len(backup.entries)]
    assert seal_entry.body.kind == "ALLOCATION_SEAL"
    assert (seal_entry.body.witness_seq, seal_entry.body.witness_hash) == (head_seq, head_hash)
    # the restore sealed the allocation in the ledger: all of it counts, before any resume
    view = restored.state().allocation("alloc-run-1")
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown, view.sealed) == (10, 90, True)
    assert restored.state().month_total(DEC) == 100
    three = body_of("three")
    stopped = restored.call("run-1", restored.owner_approves(three, max_cost=90), body=three)
    assert (stopped.stage, stopped.reason) == ("RESTORE", "STOPPED")
    restored.owner_resumes_after_restore()
    got = restored.call("run-1", restored.owner_approves(three, max_cost=90), body=three)
    assert not got.sent
    assert (got.stage, got.reason) == ("BINDING", "NOT_BOUND")
    assert _sent_bytes(restored) == 0
    # each lock holds by itself, whatever the caller does first:
    # the ledger gives the old allocation no hold (and its envelope is closed)
    for amount in (90, 1):
        with _refused("ABOVE_ALLOCATION"):
            restored.ledger.hold_call(
                alloc_id="alloc-run-1", hold_id="h-new", month=DEC, amount=amount
            )
    assert restored.state().envelope_state("envl-1") == "CLOSED"
    # the month never shows less than what was really spent
    state = restored.state()
    assert state.month_total(DEC) >= REAL_USE
    assert state.month_usage(DEC) >= REAL_USE
    since = restored.raw_store.entries[len(backup.entries) :]
    assert "CALL_HOLD" not in [e.body.kind for e in since]
    # to go on, the owner approves anew: a new plan, a new allocation (here: no room is left)
    restored.owner_spend_approval(("plan-2", 10), approval_id="appr-2")
    with _refused("NO_OPEN_ENVELOPE"):
        restored.start_run("plan-2", "run-2", approval_id="appr-2")
    with _refused("OVER_MONTH_CAP"):
        restored.owner_opens_envelope("envl-2", amount=10, monthly_cap=100)


def test_p135_an_approval_used_before_the_crash_is_not_good_after_the_restore() -> None:
    """P135 C1k: the ExactApproval used before the crash was SENT once more (the restored
    P1 has lost the count of its uses)."""
    chain, backup, used = _lost_in_flight()
    old_epoch = chain.generations.owner_epoch
    _decision, restored = chain.restore(backup)
    restored.owner_resumes_after_restore()
    two = body_of("two")
    got = restored.call("run-1", used, body=two)
    assert not got.sent
    assert _sent_bytes(restored) == 0
    assert restored.generations.owner_epoch > old_epoch
    # the approval by itself (whatever the Run's state): it was signed for the epoch
    # before the restore; in the new epoch it approves nothing, used or not
    action_then = restored.approved_action(DEST, used.request_hash, 60, owner_epoch=old_epoch)
    action_now = restored.approved_action(DEST, used.request_hash, 60)
    assert used.signed.approval.action_hash == action_then
    assert action_now != action_then
    now_ms = int(restored.wall.now().timestamp() * 1000)
    with pytest.raises(ApprovalRejectedError) as exc:
        check_approval(
            used.signed,
            key=chain_module._OWNER_APPROVAL_KEY,
            action_hash=action_now,
            tenant_id=TENANT,
            now_ms=now_ms,
            max_ttl_ms=MAX_APPROVAL_TTL_MS,
            uses=0,  # the restored P1 does not know it was used
            revoked=False,
        )
    assert [str(r) for r in exc.value.reasons] == ["WRONG_ACTION"]
    # an approval never used before the crash is no better
    unused = chain.owner_approves(body_of("never sent"), max_cost=5)
    assert unused.signed.approval.action_hash != restored.approved_action(
        DEST, unused.request_hash, 5
    )


def test_p135_after_a_restore_a_new_approval_and_a_new_allocation_go_on() -> None:
    """The same history under a cap with room: the old Run stays shut, a new Run under a
    new approval, envelope and allocation sends; the old receipt is dead at the old PEP."""
    chain = Chain()
    chain.boot()
    chain.owner_opens_envelope("envl-1", amount=100, monthly_cap=300)
    chain.owner_spend_approval(("plan-1", 100))
    chain.start_run("plan-1", "run-1")
    one = body_of("one")
    chain.answer(chain.call("run-1", chain.owner_approves(one, max_cost=10), body=one), actual=10)
    backup = chain.backup()
    two = body_of("two")
    started = chain.call("run-1", chain.owner_approves(two, max_cost=60), body=two, begin_only=True)
    assert started.stage == "STARTED"  # a Receipt in use at the PEP when P1 is lost
    old_pep = chain.p3
    decision, restored = chain.restore(backup)
    assert decision.new_generations is not None
    # the PEP that outlived P1 has the new generation: its unfinished attempt is closed
    assert old_pep.revocation_gen == decision.new_generations.revocation_gen
    assert started.dispatch is not None
    assert started.dispatch.state is not AttemptState.DISPATCH_STARTED
    assert not started.dispatch.written
    restored.owner_resumes_after_restore()
    three = body_of("three")
    old = restored.call("run-1", restored.owner_approves(three, max_cost=20), body=three)
    assert (old.stage, old.reason) == ("BINDING", "NOT_BOUND")
    restored.owner_opens_envelope("envl-2", amount=100, monthly_cap=300)
    restored.owner_spend_approval(("plan-2", 50), approval_id="appr-2")
    restored.start_run("plan-2", "run-2", approval_id="appr-2")
    new = restored.call("run-2", restored.owner_approves(three, max_cost=20), body=three)
    assert new.sent
    state = restored.state()
    assert state.month_total(DEC) == 100 + 20  # the sealed 100 and the new hold
    assert state.month_usage(DEC) == 100 + 50


def test_the_mark_of_the_witness_head_is_raised_before_the_record_is_added() -> None:
    """G10 chapter 7 point 3 says so; the glue raised it after (P135 #6). If P1 is lost
    between the two, the mark is ahead of the witness and the restore stops: safe."""
    chain = Chain()
    chain.boot()
    chain.owner_opens_envelope("envl-1", amount=100, monthly_cap=100)
    chain.owner_spend_approval(("plan-1", 50), ("plan-2", 50))
    chain.start_run("plan-1", "run-1")
    backup = chain.backup()
    head = chain.witness.head_seq
    chain.witness.append_faults.append("unreachable")
    with pytest.raises(WitnessUnreachableError, match="WITNESS_UNREACHABLE"):
        chain.start_run("plan-2", "run-2")  # the ledger wrote; the witness did not
    assert chain.witness.head_seq == head
    assert chain.durable.mark is not None
    assert chain.durable.mark.seq == head + 1  # raised first
    decision, restored = chain.restore(backup)
    assert decision.blocked == ("WITNESS_ROLLED_BACK",)
    with _refused("RESTORE_BLOCKED"):
        restored.start_run("plan-2", "run-2b")
