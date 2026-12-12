"""G16: the fixes for review P136 and the start kind of a ledger handle.

1. A sealed allocation never counts less than at its seal, nothing of it is released,
   and a month's usage is never below a floor recorded for it (P136, low 1).
2. A ledger is taken by one first start, once, and the ledger records it; a restore is
   applied once at a witness head; a hold id asked again with other content is refused
   (P136, low 2).
3. Every ledger handle is told its start (a ``LedgerStart``; there is no default). A
   restart gives no new spending before ``RESTORE_APPLIED``; a first start gives none
   on a ledger that already holds records (G15's judgement point 1).
4. ``RestoreApplication`` takes only a decision the restore gate made.
5. Small fixes: a ``HOLD_NEXT_MONTH`` of 0, the clean-up on a ``KeyboardInterrupt``,
   and three faults that now end as refusals.
6. The three harmful surviving mutants of P136, and two restores through the chain.
"""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Iterator, Mapping
from typing import Any

import pytest

from agent_core.ports.witness import CostCheckpointBody
from agent_core.runtime import restore_gate
from agent_core.runtime.restore_gate import (
    RestoreApplication,
    RestoreDecision,
    RestoreRefusedError,
    first_start,
)
from agent_core.runtime.send_entrance import EntranceRefusedError, SendEntrance
from agent_core.spend.admin_client import LedgerAdminStore
from agent_core.spend.checkpoint import read_checkpoint, seal_checkpoint
from agent_core.spend.errors import (
    SpendConflictError,
    SpendIntegrityError,
    SpendRefusedError,
    SpendStoreError,
)
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.state import fold
from agent_core.spend.store import StoreReadError
from agent_core.spend.types import AppliedRestore, CallHold, FirstStartRecord, idempotency_key
from agent_core_egress.entry import HmacReceiptVerifier
from agent_core_egress.gate import AttemptState
from agent_core_egress.ledger_admin import LedgerAdminService
from pre3a_support.admin_fakes import FakeAudit, FakeBackend, SocketPairLink
from pre3a_support.chain import (
    DEC,
    LEDGER_ID,
    RECEIPT_KEY_GEN,
    Backup,
    Chain,
    body_of,
    owner_resumes_restore,
    owner_signer,
    p1_signer,
    witness_writer_for,
)
from pre3a_support.egress_fakes import FakeClock
from pre3a_support.spend_fakes import FakeSpendStore, applied_restart
from pre3a_support.witness_fakes import FakeWitness

BODY = body_of("the draft the owner read and approved")
ENV = "env-a"
JAN = "2027-01"
WH = "sha256:" + "7" * 64
OTHER_WH = "sha256:" + "8" * 64


# ---------------------------------------------------------------- helpers


def _ledger(
    store: Any = None, *, start: LedgerStart | None = None, checkpoint: Any = None
) -> tuple[SpendLedger, FakeSpendStore]:
    raw = FakeSpendStore()
    ledger = SpendLedger(
        store=store if store is not None else raw,
        signer=p1_signer(),
        owner_verifier=owner_signer(),
        ledger_id=LEDGER_ID,
        start=start if start is not None else LedgerStart.first(),
        checkpoint=checkpoint,
    )
    return ledger, raw


def _open(
    ledger: SpendLedger,
    envelope: str = "envl-1",
    *,
    month: str = DEC,
    amount: int = 300,
    cap: int = 300,
) -> None:
    ledger.open_envelope(
        envelope_id=envelope, env_id=ENV, month=month, amount=amount, monthly_cap=cap
    )


def _alloc(ledger: SpendLedger, n: int, amount: int = 100) -> str:
    ledger.allocate(
        alloc_id=f"alloc-{n}",
        run_plan_id=f"plan-{n}",
        run_id=f"run-{n}",
        env_id=ENV,
        month=DEC,
        amount_max=amount,
    )
    return f"alloc-{n}"


def _charge(ledger: SpendLedger, alloc: str, n: int, confirmed: int, pending: int = 0) -> None:
    ledger.charge(
        alloc_id=alloc, charge_id=f"c-{n}", actual_confirmed=confirmed, pending_unknown=pending
    )


def _apply(ledger: SpendLedger, seq: int = 9, witness_hash: str = WH, **kw: Any) -> Any:
    args: dict[str, Any] = {"usage_floor": {}, "void_envelopes": frozenset()}
    args.update(kw)
    return ledger.apply_restore(witness_seq=seq, witness_hash=witness_hash, **args)


def _view(ledger: SpendLedger, alloc: str) -> tuple[int, int, bool]:
    view = ledger.state().allocation(alloc)
    assert view is not None
    return view.actual_confirmed, view.pending_unknown, view.sealed


def _raw_kinds(raw: FakeSpendStore) -> list[str]:
    return [e.body.kind for e in raw.entries]


def _kinds(chain: Chain) -> list[str]:
    return _raw_kinds(chain.raw_store)


def _reason(call: Any) -> str:
    with pytest.raises((SpendRefusedError, EntranceRefusedError, RestoreRefusedError)) as exc:
        call()
    error = exc.value
    assert isinstance(error, (SpendRefusedError, EntranceRefusedError, RestoreRefusedError))
    return str(error.reason)


def _restored_store(cap: int = 300) -> tuple[FakeSpendStore, str]:
    """A backup's records, put back: an allocation of 100 of which 10 are confirmed.
    (P136's scene: after the backup the real spending went on to 70.)"""
    first, store = _ledger()
    _open(first, amount=cap, cap=cap)
    a = _alloc(first, 1)
    first.hold_call(alloc_id=a, hold_id="h1", month=DEC, amount=10)
    _charge(first, a, 1, 10)
    old = FakeSpendStore()
    old.entries.extend(store.entries)
    return old, a


def _running() -> Chain:
    """A started P1 with run-1 (plan of 100) under way, December open."""
    chain = Chain()
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100), ("plan-3", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    chain.start_run("plan-1", "run-1")
    return chain


def _one_call(chain: Chain, text: str, cost: int, run: str = "run-1") -> Any:
    body = body_of(text)
    result = chain.call(run, chain.owner_approves(body, max_cost=cost), body=body)
    assert result.sent, (result.stage, result.reason)
    chain.answer(result, actual=cost)
    return result


def _sums(chain: Chain, alloc_id: str = "alloc-run-1") -> tuple[int, int]:
    view = chain.state().allocation(alloc_id)
    assert view is not None
    return view.actual_confirmed, view.pending_unknown


# ---------------------------------------------------------------- 1. a sealed allocation (low 1)


def test_p136_a_charge_and_a_release_do_not_lower_a_sealed_allocation() -> None:
    """P136's scene, by a caller that holds the ledger handle: after the seal,
    CHARGE(10, 0) and then RELEASE(90) left the month at 10 while 70 were spent."""
    store, a = _restored_store()
    ledger, _ = _ledger(store, start=LedgerStart.restart())
    done = _apply(ledger)
    assert done.sealed == (a,)
    assert _view(ledger, a) == (10, 90, True)
    assert ledger.state().month_usage(DEC) == 100
    # the charge is a record of what happened and is taken; what the allocation counts
    # does not go below what it counted at its seal
    _charge(ledger, a, 2, 10, 0)
    assert _view(ledger, a) == (10, 90, True)
    assert ledger.state().month_usage(DEC) == 100
    before = list(store.entries)
    for amount in (90, 1, 0):
        assert (
            _reason(lambda n=amount: ledger.release(alloc_id=a, release_id="r-1", release_amount=n))
            == "ALLOCATION_SEALED"
        )
    assert store.entries == before
    assert ledger.state().month_usage(DEC) == 100
    # a real cost above the seal's amount is counted as it is
    _charge(ledger, a, 3, 120, 0)
    assert _view(ledger, a) == (120, 0, True)
    assert ledger.state().month_usage(DEC) == 120
    # read again from the stored records alone: the same
    again = fold(store.entries, p1_signer(), owner_verifier=owner_signer(), ledger_id=LEDGER_ID)
    assert again.allocation(a) == ledger.state().allocation(a)
    assert again.month_usage(DEC) == 120


def test_p136_with_a_floor_of_130_the_month_stays_at_130() -> None:
    """The same scene with the restore's floor of 130: the floor was kept as a
    difference (30), so the month fell to 40."""
    store, a = _restored_store()
    ledger, _ = _ledger(store, start=LedgerStart.restart())
    done = _apply(ledger, usage_floor={DEC: 130})
    assert (done.sealed, done.floors) == ((a,), (DEC,))
    assert ledger.state().month_usage(DEC) == 130
    _charge(ledger, a, 2, 10, 0)
    assert _reason(lambda: ledger.release(alloc_id=a, release_id="r-1", release_amount=90)) == (
        "ALLOCATION_SEALED"
    )
    assert ledger.state().month_usage(DEC) == 130


def test_p136_with_a_floor_equal_to_the_usage_no_new_room_appears() -> None:
    """Cap 100, all of it counted after the restore: before, the two records made room
    for a new allocation of 90."""
    store, a = _restored_store(cap=100)
    ledger, _ = _ledger(store, start=LedgerStart.restart())
    _apply(ledger, usage_floor={DEC: 100})
    owner_resumes_restore(ledger, 9)  # G21 changed: RECOVERING until the owner resumes
    _charge(ledger, a, 2, 10, 0)
    assert _reason(lambda: ledger.release(alloc_id=a, release_id="r-1", release_amount=90)) == (
        "ALLOCATION_SEALED"
    )
    assert ledger.state().month_usage(DEC) == 100
    before = list(store.entries)
    for amount in (90, 1):
        refused = _reason(lambda n=amount: _alloc(ledger, 2, n))
        assert refused in {"OVER_MONTH_CAP", "OVER_ENVELOPE", "MONTH_STOPPED"}, refused
    assert store.entries == before


def test_a_months_usage_is_never_below_a_floor_whatever_is_recorded_later() -> None:
    """The floor as a mark of its own, without a seal: an allocation that is charged
    down and released after a floor was recorded does not take the month below it."""
    ledger, raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1)
    _charge(ledger, a, 1, 0, 100)
    ledger.record_usage_floor(month=DEC, floor=130, witness_seq=9, witness_hash=WH)
    assert ledger.state().month_usage(DEC) == 130
    _charge(ledger, a, 2, 10, 0)
    ledger.release(alloc_id=a, release_id="r-1", release_amount=90)
    state = ledger.state()
    assert state.month_usage(DEC) == 130  # was 40: the records' 10 and the difference 30
    # the same through a checkpoint: the floor's mark is read from the records it holds
    mark = seal_checkpoint(state.to_checkpoint_body(), p1_signer())
    read = read_checkpoint(mark, p1_signer(), owner_verifier=owner_signer(), ledger_id=LEDGER_ID)
    assert read.month_usage(DEC) == 130
    # a later, lower floor does not lower the mark; a higher one raises it
    ledger.record_usage_floor(month=DEC, floor=50, witness_seq=10, witness_hash=WH)
    assert ledger.state().month_usage(DEC) == 130
    ledger.record_usage_floor(month=DEC, floor=150, witness_seq=11, witness_hash=WH)
    assert ledger.state().month_usage(DEC) == 150
    # and the usage is not below the records either: a new allocation counts on top of
    # what the records hold, and the month's count follows once it passes the floor
    b = _alloc(ledger, 2, 100)
    _charge(ledger, b, 3, 100, 0)
    assert ledger.state().month_usage(DEC) >= 150
    again = fold(raw.entries, p1_signer(), owner_verifier=owner_signer(), ledger_id=LEDGER_ID)
    assert again.month_usage(DEC) == ledger.state().month_usage(DEC)


def test_a_later_seal_raises_the_seals_amount_and_never_lowers_it() -> None:
    ledger, _raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1)
    _charge(ledger, a, 1, 10, 0)
    ledger.seal_allocation(alloc_id=a, witness_seq=9, witness_hash=WH)
    assert _view(ledger, a) == (10, 90, True)
    _charge(ledger, a, 2, 150, 0)  # a real cost above the allocation
    ledger.seal_allocation(alloc_id=a, witness_seq=12, witness_hash=WH)  # a later restore
    assert _view(ledger, a) == (150, 0, True)
    _charge(ledger, a, 3, 150, 0)
    assert _view(ledger, a) == (150, 0, True)
    assert ledger.state().month_usage(DEC) == 150
    # sealed while more than the allocation is counted: that amount is the seal's
    other, _ = _ledger()
    _open(other)
    b = _alloc(other, 2)
    _charge(other, b, 4, 10, 120)
    other.seal_allocation(alloc_id=b, witness_seq=9, witness_hash=WH)
    assert _view(other, b) == (10, 120, True)
    _charge(other, b, 5, 10, 0)
    assert _view(other, b) == (10, 120, True)
    _charge(other, b, 6, 50, 0)
    assert _view(other, b) == (50, 80, True)
    assert other.state().month_usage(DEC) == 130


class _Mark:
    def __init__(self, data: bytes | None = None) -> None:
        self.data = data

    def load(self) -> bytes | None:
        return self.data

    def save(self, data: bytes) -> None:
        self.data = data


def test_the_seals_amount_and_the_floor_go_through_the_checkpoint() -> None:
    store, a = _restored_store()
    mark = _Mark()
    ledger, _ = _ledger(store, start=LedgerStart.restart(), checkpoint=mark)
    _apply(ledger, usage_floor={DEC: 130})
    _charge(ledger, a, 2, 10, 0)
    state = ledger.state()
    assert mark.data is not None
    warm, _ = _ledger(store, start=applied_restart(), checkpoint=mark)
    store.calls.clear()
    again = warm.state()
    assert store.calls == [("read", state.head_seq)]  # from the mark, not from the start
    assert again.allocation(a) == state.allocation(a)
    assert again.month_usage(DEC) == state.month_usage(DEC) == 130
    assert _reason(lambda: warm.release(alloc_id=a, release_id="r-1", release_amount=90)) == (
        "ALLOCATION_SEALED"
    )
    # a mark whose seal amount does not fit its records is not taken
    body = state.to_checkpoint_body()
    for bad in (0, 99, 101):
        allocs = [{**item, "seal_floor": bad} for item in body["allocs"]]
        forged = seal_checkpoint({**body, "allocs": allocs}, p1_signer())
        with pytest.raises(SpendIntegrityError, match=r"^CHECKPOINT_INVALID"):
            read_checkpoint(forged, p1_signer(), owner_verifier=owner_signer(), ledger_id=LEDGER_ID)
    good = seal_checkpoint(body, p1_signer())
    read = read_checkpoint(good, p1_signer(), owner_verifier=owner_signer(), ledger_id=LEDGER_ID)
    assert read.month_usage(DEC) == 130
    # an allocation that is not sealed has no seal amount
    open_ledger, _ = _ledger()
    _open(open_ledger)
    _alloc(open_ledger, 1)
    open_body = open_ledger.state().to_checkpoint_body()
    assert [item["seal_floor"] for item in open_body["allocs"]] == [0]
    allocs = [{**item, "seal_floor": 5} for item in open_body["allocs"]]
    forged = seal_checkpoint({**open_body, "allocs": allocs}, p1_signer())
    with pytest.raises(SpendIntegrityError, match=r"^CHECKPOINT_INVALID"):
        read_checkpoint(forged, p1_signer(), owner_verifier=owner_signer(), ledger_id=LEDGER_ID)


# ---------------------------------------------------------------- 2. one first start (low 2)


def test_the_ledger_records_a_first_start_once() -> None:
    ledger, raw = _ledger()
    entry = ledger.record_first_start()
    body = entry.body
    assert isinstance(body, FirstStartRecord)
    assert (entry.seq, entry.idempotency_key) == (1, "first_start")
    assert body.start_id == ledger.start.start_id
    assert idempotency_key(body) == "first_start"
    assert _raw_kinds(raw) == ["FIRST_START"]
    # it moves no sum and the ledger goes on as ever
    _open(ledger)
    a = _alloc(ledger, 1)
    assert ledger.state().month_usage(DEC) == 100
    # a second time: refused, by this start and by any other, and nothing is written
    count = len(raw.entries)
    assert _reason(ledger.record_first_start) == "FIRST_START_RECORDED"
    same_start, _ = _ledger(raw, start=ledger.start)
    assert _reason(same_start.record_first_start) == "FIRST_START_RECORDED"
    other, _ = _ledger(raw)
    assert _reason(other.record_first_start) == "FIRST_START_RECORDED"
    restart, _ = _ledger(raw, start=LedgerStart.restart())
    assert _reason(restart.record_first_start) == "NOT_FIRST_START"
    assert len(raw.entries) == count
    # the record is taken only as the first one, whoever asks
    late = FirstStartRecord(start_id="0" * 32)
    assert _reason(lambda: ledger.state().check(late)) == "LEDGER_NOT_EMPTY"
    filled, raw_filled = _ledger()
    _open(filled)
    assert _reason(filled.record_first_start) == "LEDGER_NOT_EMPTY"
    assert _raw_kinds(raw_filled) == ["ENVELOPE_OPEN"]
    # read again from the records, and through the mark
    again = fold(raw.entries, p1_signer(), owner_verifier=owner_signer(), ledger_id=LEDGER_ID)
    assert again.entry_by_key("first_start") == entry
    assert again.allocation(a) == ledger.state().allocation(a)
    body_ = ledger.state().to_checkpoint_body()
    read = read_checkpoint(
        seal_checkpoint(body_, p1_signer()),
        p1_signer(),
        owner_verifier=owner_signer(),
        ledger_id=LEDGER_ID,
    )
    assert read.entry_by_key("first_start") == entry
    for bad in ("", "0" * 31, "G" * 32, 7):
        with pytest.raises(ValueError, match="validation error"):
            FirstStartRecord(start_id=bad)  # type: ignore[arg-type]


def test_a_first_start_whose_write_was_not_confirmed_is_found_again() -> None:
    ledger, raw = _ledger()
    raw.append_faults.append("unknown_after")  # the append lands, its answer is lost
    entry = ledger.record_first_start()
    assert _raw_kinds(raw) == ["FIRST_START"]
    assert raw.entries == [entry]
    assert _reason(ledger.record_first_start) == "FIRST_START_RECORDED"


def test_two_first_starts_at_once_take_the_ledger_once() -> None:
    """Both look at the empty ledger; one record lands; the other is refused."""
    first, raw = _ledger()
    second, _ = _ledger(raw)
    assert second.state().head_seq == 0  # the second start looked: empty

    def the_first_one_lands(_: FakeSpendStore) -> None:
        first.record_first_start()

    raw.append_faults.append(the_first_one_lands)
    assert _reason(second.record_first_start) == "FIRST_START_RECORDED"
    assert _raw_kinds(raw) == ["FIRST_START"]
    body = raw.entries[0].body
    assert isinstance(body, FirstStartRecord)
    assert body.start_id == first.start.start_id


def test_the_first_start_record_goes_through_the_admin_channel_and_not_while_stopped() -> None:
    raw = FakeSpendStore()
    stopped = [False]
    service = LedgerAdminService(
        backend=FakeBackend(raw),
        audit=FakeAudit(),
        clock=FakeClock(),
        p1_uid=os.getuid(),
        is_stopped=lambda: stopped[0],
    )
    stopped[0] = True
    behind, _ = _ledger(LedgerAdminStore(SocketPairLink(service)))
    with pytest.raises(SpendStoreError, match=r"^WRITE_FAILED$"):
        behind.record_first_start()
    assert raw.entries == []
    stopped[0] = False
    behind.record_first_start()
    assert _raw_kinds(raw) == ["FIRST_START"]


def test_p136_a_second_first_start_opens_no_second_entrance() -> None:
    """P136's scene: while the witness is still empty, ``first_start`` gives a second
    mark, and a second entrance opened on the same ledger; its first call took the first
    entrance's hold ``call-w0-1`` as its own."""
    chain = Chain()
    assert chain.entrance is not None
    assert _kinds(chain) == ["FIRST_START"]
    body = chain.raw_store.entries[0].body
    assert isinstance(body, FirstStartRecord)
    assert body.start_id == chain.ledger.start.start_id
    assert chain.witness.head_seq == 0  # nothing witnessed yet: a second mark is given
    second = first_start(witness=chain.witness, seen_head=chain.durable.mark)
    chain.open_entrance(second)
    assert _no_entrance(chain) == "FIRST_START_RECORDED"
    assert _kinds(chain) == ["FIRST_START"]
    # once the first entrance's ledger holds more than the record: not empty
    busy = _running()
    assert _opening(busy, first_start(witness=FakeWitness(), seen_head=None)) == "LEDGER_NOT_EMPTY"
    # a second start of P1 with its own handle on the same store, told "first": the same
    twin = Chain(durable=chain.durable, entries=tuple(chain.raw_store.entries), wall=chain.wall)
    assert _no_entrance(twin) == "LEDGER_NOT_EMPTY"
    assert _kinds(twin) == ["FIRST_START"]


def _no_entrance(chain: Chain) -> str:
    assert chain.entrance is None
    return chain.entrance_refused


def _applied(app: RestoreApplication) -> bool:
    return app.applied


def _not_first(ledger: SpendLedger) -> bool:
    return ledger.start.not_first


def _pending(ledger: SpendLedger) -> bool:
    return ledger.restore_pending


def _fail_the_read_that_would_confirm_it(raw: FakeSpendStore) -> None:
    real_read = raw.read
    failed: list[int] = []

    def read(from_seq: int) -> Any:
        if raw.entries and not failed:
            failed.append(1)
            raise StoreReadError("injected")
        return real_read(from_seq)

    raw.read = read  # type: ignore[method-assign]


def test_an_opening_that_failed_at_the_first_record_is_tried_again() -> None:
    """A store fault while the first start is recorded is raised, the entrance does
    not open and its mark is used up. With a new mark the same start opens: on the
    empty ledger, or on its own record when that had landed without an answer."""
    chain = Chain()
    for landed in (False, True):
        ledger, raw = _ledger()
        if landed:
            raw.append_faults.append("unknown_after")
            _fail_the_read_that_would_confirm_it(raw)
        else:
            raw.append_faults.append("fail")
        mark = first_start(witness=FakeWitness(), seen_head=None)
        with pytest.raises(
            SpendStoreError, match=r"^UNAVAILABLE$" if landed else r"^WRITE_FAILED$"
        ):
            _opening(chain, mark, ledger=ledger)
        assert _raw_kinds(raw) == (["FIRST_START"] if landed else [])
        assert _opening(chain, mark, ledger=ledger) == "START_MARK_USED"
        again = first_start(witness=FakeWitness(), seen_head=None)
        with pytest.raises(AssertionError, match="the entrance opened"):
            _opening(chain, again, ledger=ledger)
        assert _raw_kinds(raw) == ["FIRST_START"]
        # and that was the one opening: a third mark is refused
        third = first_start(witness=FakeWitness(), seen_head=None)
        assert _opening(chain, third, ledger=ledger) == "FIRST_START_RECORDED"
        # another start finds a ledger that is not its own
        other, _ = _ledger(raw)
        assert (
            _opening(chain, first_start(witness=FakeWitness(), seen_head=None), ledger=other)
            == "LEDGER_NOT_EMPTY"
        )


def test_an_entrance_that_loses_the_race_for_the_first_start_does_not_open() -> None:
    chain = Chain()  # the ledger of this P1 is taken by its own first start
    other, raw = _ledger()
    winner, _ = _ledger(raw)

    def the_other_start_lands(_: FakeSpendStore) -> None:
        winner.record_first_start()

    raw.append_faults.append(the_other_start_lands)
    mark = first_start(witness=FakeWitness(), seen_head=None)
    assert _opening(chain, mark, ledger=other) == "FIRST_START_RECORDED"
    assert _raw_kinds(raw) == ["FIRST_START"]


def _opening(chain: Chain, start: object, **change: object) -> str:
    """Open another entrance on ``chain``'s parts with ``start``; why it did not open."""
    assert chain.entrance is not None
    parts: dict[str, object] = {
        "ledger": chain.ledger,
        "receipt_signer": chain.receipt_signer,
        "bindings": chain.book,
        "call_gate": chain.call_gate,
        "revocations": chain.revocations,
        "uses": chain.uses,
        "approval_key": chain.owner_channel._key,
        "tenant_id": "t",
        "max_approval_ttl_ms": 1,
        "owner_epoch": 1,
        "access_epoch": 1,
        "sealer": chain.sealer,
        "sag": chain.entrance._sag,
        "records": chain.records,
        "wall": chain.wall,
        "mono": chain.mono,
        "call_seconds": 60.0,
    }
    parts.update(change)
    # G20: the entrance writes to the witness itself (a writer of its own here)
    if isinstance(parts["ledger"], SpendLedger):
        parts.setdefault("witness", witness_writer_for(parts["ledger"]))
    parts.setdefault("worker_gen", 0)
    try:
        SendEntrance(start=start, **parts)  # type: ignore[arg-type]
    except (EntranceRefusedError, RestoreRefusedError) as exc:
        return exc.reason
    raise AssertionError("the entrance opened")


def _history() -> tuple[Chain, Backup]:
    """Run 1 has one call answered (10); the backup; then a second call of 60."""
    chain = _running()
    _one_call(chain, "one", 10)
    backup = chain.backup()
    _one_call(chain, "two", 60)
    return chain, backup


def test_p136_the_same_decision_is_applied_once() -> None:
    """P136's scene: two ``RestoreApplication`` of one decision; the second opened an
    entrance under the same head, with the same call ids."""
    chain, backup = _history()
    decision, restored = chain.restore(backup)
    assert decision.open
    applied = [e.body for e in restored.raw_store.entries if isinstance(e.body, AppliedRestore)]
    assert len(applied) == 1
    assert applied[0].witness_seq == decision.witness_head
    assert applied[0].start_id == restored.ledger.start.start_id
    before = list(restored.raw_store.entries)
    again = RestoreApplication(decision)
    with pytest.raises(SpendRefusedError, match=r"^RESTORE_ALREADY_APPLIED$"):
        again.apply(ledger=restored.ledger, bindings=restored.book, witness=restored.witness_writer)
    assert not again.applied
    assert restored.raw_store.entries == before
    assert _opening(restored, again) == "RESTORE_NOT_APPLIED"
    with pytest.raises(RestoreRefusedError, match=r"^RESTORE_NOT_APPLIED$"):
        again.owner_resume()
    # a new handle of another start on the same store: the same
    other, _ = _ledger(restored.raw_store, start=LedgerStart.restart())
    third = RestoreApplication(decision)
    with pytest.raises(SpendRefusedError, match=r"^RESTORE_ALREADY_APPLIED$"):
        third.apply(ledger=other, bindings=restored.book, witness=restored.witness_writer)
    assert other.restore_pending
    assert restored.raw_store.entries == before
    # the first application goes on as it was
    restored.owner_resumes_after_restore()
    assert restored.restore_app is not None
    restored.restore_app.check()


class _CountingLedger:
    def __init__(self) -> None:
        self.calls = 0

    def apply_restore(self, **kw: Any) -> str:
        self.calls += 1
        return f"result-{self.calls}"

    def restore_resumed(self, witness_seq: int) -> bool:
        return False  # G21: the protocol's question (R12); no owner resume here


class _Book:
    def void_approval(self, approval_id: str) -> None:
        return None


class _Witness:
    """G20: an open restore writes its generation floor to the witness first."""

    def __init__(self) -> None:
        self.floors = 0

    def floor(self, generations: object) -> None:
        self.floors += 1


class _Pep:
    def __init__(self, fail: int = 0) -> None:
        self.fail = fail
        self.revoked: list[int] = []

    def revoke(self, new_gen: int) -> str:
        if self.fail:
            self.fail -= 1
            raise RuntimeError("the PEP did not answer")
        self.revoked.append(new_gen)
        return f"ack-{new_gen}"


def _gate_decision() -> RestoreDecision:
    """An open decision the gate made (through the chain)."""
    chain, backup = _history()
    return chain.restore(backup)[0]


def test_an_application_run_again_after_a_fault_behind_the_ledger_asks_it_once() -> None:
    """The ledger takes a restore once, so ``apply`` does not ask it a second time when
    a later step failed and it is run again (it would be refused and never end)."""
    decision = _gate_decision()
    app = RestoreApplication(decision)
    ledger, pep, witness = _CountingLedger(), _Pep(fail=1), _Witness()
    with pytest.raises(RuntimeError, match="the PEP did not answer"):
        app.apply(ledger=ledger, bindings=_Book(), peps=(pep,), witness=witness)
    assert not _applied(app)
    assert _reason(app.owner_resume) == "RESTORE_NOT_APPLIED"
    done = app.apply(ledger=ledger, bindings=_Book(), peps=(pep,), witness=witness)
    assert ledger.calls == 1
    assert witness.floors == 1  # G20: nor the witness
    assert done.ledger == "result-1"
    assert _applied(app)
    assert len(pep.revoked) == 1
    # another ledger object is asked (and, were it the same store, would refuse)
    other = _CountingLedger()
    app.apply(ledger=other, bindings=_Book(), witness=witness)
    assert other.calls == 1


def test_a_hold_id_asked_again_with_other_content_is_refused_by_the_ledger() -> None:
    ledger, raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1)
    b = _alloc(ledger, 2)
    first = ledger.hold_call(alloc_id=a, hold_id="h1", month=DEC, amount=10)
    count = len(raw.entries)
    for other in (
        {"alloc_id": a, "month": DEC, "amount": 11},
        {"alloc_id": b, "month": DEC, "amount": 10},
        {"alloc_id": a, "month": JAN, "amount": 10},
    ):
        with pytest.raises(SpendConflictError, match=r"^call_hold:h1$"):
            ledger.hold_call(hold_id="h1", **other)  # type: ignore[arg-type]
    assert len(raw.entries) == count
    assert _view(ledger, a) == (0, 10, False)
    assert _view(ledger, b) == (0, 0, False)
    # the same request again is the same record (G13), not a second hold
    assert ledger.hold_call(alloc_id=a, hold_id="h1", month=DEC, amount=10) == first
    assert len(raw.entries) == count


def test_the_entrance_ends_a_call_whose_hold_id_is_held_with_other_content() -> None:
    """A caller that holds the ledger handle wrote the entrance's next id with another
    amount. The entrance's call is refused at the hold; the other record is not taken
    as this call's and is not given back by it."""
    chain = _running()
    chain.ledger.hold_call(alloc_id="alloc-run-1", hold_id="call-w0-1", month=DEC, amount=5)
    before = _kinds(chain)
    result = chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY)
    assert (result.stage, result.reason) == ("HOLD", "HOLD_ID_CONFLICT")
    assert not result.sent
    assert _kinds(chain) == before  # no hold, no give-back
    assert _sums(chain) == (0, 5)
    assert chain.p3.transport.events == []
    assert chain.exact_uses == {}
    # the next call has the next id and passes
    again = chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY)
    assert again.sent
    assert again.call_id == "call-w0-2"


# ---------------------------------------------------------------- 3. a handle is told its start


def test_a_handle_is_opened_with_a_start_and_there_is_no_default() -> None:
    with pytest.raises(TypeError):
        SpendLedger(store=FakeSpendStore(), signer=p1_signer())  # type: ignore[call-arg]
    for bad in (None, True, False, "FIRST", "RESTART", 0, object()):
        with pytest.raises(TypeError, match=r"^start$"):
            SpendLedger(store=FakeSpendStore(), signer=p1_signer(), start=bad)  # type: ignore[arg-type]

    class Sub(LedgerStart):
        pass

    with pytest.raises(TypeError, match="LedgerStart"):
        Sub("FIRST")
    # a start is made by its two makers only
    for args in (("FIRST",), ("RESTART",), ("FIRST", object()), ("OTHER", None)):
        with pytest.raises(TypeError, match="LedgerStart"):
            LedgerStart(*args)
    first, restart = LedgerStart.first(), LedgerStart.restart()
    assert (first.kind, first.after_restart, first.restore_pending, first.not_first) == (
        "FIRST",
        False,
        False,
        False,
    )
    assert (restart.kind, restart.after_restart, restart.restore_pending, restart.not_first) == (
        "RESTART",
        True,
        True,
        False,
    )
    ids = {LedgerStart.first().start_id for _ in range(20)} | {first.start_id, restart.start_id}
    assert len(ids) == 22
    assert all(len(i) == 32 and set(i) <= set("0123456789abcdef") for i in ids)
    ledger, _ = _ledger(start=restart)
    assert ledger.start is restart
    assert (ledger.after_restart, ledger.restore_pending) == (True, True)


def test_a_first_start_gives_no_spending_on_a_ledger_that_holds_records() -> None:
    store, a = _restored_store()
    ledger, _ = _ledger(store)  # told: a first start
    store.calls.clear()
    before = list(store.entries)
    assert not _not_first(ledger)  # it has not looked yet
    assert _reason(lambda: ledger.hold_call(alloc_id=a, hold_id="h2", month=DEC, amount=10)) == (
        "NOT_FIRST_START"
    )
    assert _not_first(ledger)
    assert _reason(lambda: _alloc(ledger, 2)) == "NOT_FIRST_START"
    assert (
        _reason(
            lambda: ledger.hold_next_month(
                hold_id="nm-1", alloc_id=a, month=JAN, call_id="c1", amount=5
            )
        )
        == "NOT_FIRST_START"
    )
    # also the hold id that is already there (no answer from the old records)
    assert _reason(lambda: ledger.hold_call(alloc_id=a, hold_id="h1", month=DEC, amount=10)) == (
        "NOT_FIRST_START"
    )
    assert store.entries == before
    # no read is made for the rule: one read per refused write, as for any write
    assert store.calls == [("read", 1), ("read", 4), ("read", 4), ("read", 4)]
    # what already happened can still be written down
    _charge(ledger, a, 2, 25)
    ledger.release(alloc_id=a, release_id="r-1", release_amount=75)
    assert _raw_kinds(store)[len(before) :] == ["CHARGE", "RELEASE"]
    # a restore applied through it does not make it a first start
    _apply(ledger)
    assert _reason(lambda: _alloc(ledger, 2)) == "NOT_FIRST_START"
    # the handles of one start share what the first of them saw
    late, _ = _ledger(FakeSpendStore(), start=ledger.start)
    assert _reason(lambda: _open_then_alloc(late)) == "NOT_FIRST_START"


def _open_then_alloc(ledger: SpendLedger) -> None:
    _open(ledger)
    _alloc(ledger, 1)


def test_a_first_start_that_looked_at_an_empty_ledger_goes_on_spending() -> None:
    ledger, raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1)
    # another writer adds records later: this start's first look was at an empty ledger
    other, _ = _ledger(raw, start=applied_restart())
    other.hold_call(alloc_id=a, hold_id="h-other", month=DEC, amount=5)
    ledger.hold_call(alloc_id=a, hold_id="h1", month=DEC, amount=10)
    _alloc(ledger, 2)
    assert not ledger.start.not_first
    assert _raw_kinds(raw)[-3:] == ["CALL_HOLD", "CALL_HOLD", "ALLOCATE"]
    # a read that fails is not a look
    unread, store = _ledger()
    store.entries.extend(raw.entries)
    store.read_faults.append("fail")
    with pytest.raises(Exception, match="UNAVAILABLE"):
        unread.state()
    assert not unread.start.not_first
    assert _reason(lambda: _alloc(unread, 3)) == "NOT_FIRST_START"


def test_the_handles_of_one_restart_open_together() -> None:
    store, a = _restored_store()
    start = LedgerStart.restart()
    one, _ = _ledger(store, start=start)
    two, _ = _ledger(store, start=start)
    assert _reason(lambda: _alloc(two, 2)) == "RESTORE_NOT_APPLIED"
    _apply(one)
    assert (one.restore_pending, two.restore_pending) == (False, False)
    owner_resumes_restore(two, 9)  # G21 changed: RECOVERING until the owner resumes (R12)
    _alloc(two, 2)
    # a handle of another restart on the same store is still shut
    three, _ = _ledger(store, start=LedgerStart.restart())
    assert _reason(lambda: _alloc(three, 3)) == "RESTORE_NOT_APPLIED"
    assert _reason(lambda: three.hold_call(alloc_id=a, hold_id="h9", month=DEC, amount=1)) == (
        "RESTORE_NOT_APPLIED"
    )


def test_an_application_that_failed_in_the_middle_is_run_again_by_its_own_start() -> None:
    """The record names the start that applied it: a start whose last write was not
    confirmed finds its own record and ends; another start is refused."""
    store, _a = _restored_store()
    ledger, _ = _ledger(store, start=LedgerStart.restart())
    real_read = store.read
    appends = [0]
    real_append = store.append_conditional

    def lose_the_last_answer(entry_: Any, expected_head_seq: int) -> Any:
        appends[0] += 1
        result = real_append(entry_, expected_head_seq)
        if entry_.body.kind == "RESTORE_APPLIED":
            store.read = _boom  # type: ignore[method-assign, assignment]
            raise OSError("the answer was lost")
        return result

    store.append_conditional = lose_the_last_answer  # type: ignore[method-assign, assignment]
    with pytest.raises(SpendStoreError, match=r"^STORE_ERROR$"):
        _apply(ledger)
    store.read = real_read  # type: ignore[method-assign]
    store.append_conditional = real_append  # type: ignore[method-assign]
    assert _raw_kinds(store)[-1] == "RESTORE_APPLIED"  # it landed
    assert _pending(ledger)  # and this start does not know
    count = len(store.entries)
    other, _ = _ledger(store, start=LedgerStart.restart())
    assert _reason(lambda: _apply(other)) == "RESTORE_ALREADY_APPLIED"
    assert other.restore_pending
    done = _apply(ledger)  # its own record: found, nothing new
    assert (done.sealed, done.floors, done.closed) == ((), (), ())
    assert not _pending(ledger)
    assert len(store.entries) == count
    assert _reason(lambda: _apply(ledger)) == "RESTORE_ALREADY_APPLIED"


def _boom(*args: object, **kwargs: object) -> object:
    raise RuntimeError("a part broke")


def test_an_ordinary_restart_goes_through_the_gate_and_the_record() -> None:
    """Nothing was lost: the backup is the ledger as P1 left it. The restart still
    passes the restore gate and ``apply_restore``; before ``RESTORE_APPLIED`` its
    handle gives nothing."""
    chain = _running()
    _one_call(chain, "one", 10)
    backup = chain.backup()
    probe = Chain(
        durable=chain.durable,
        entries=backup.entries,
        generations=backup.generations,
        wall=chain.wall,
        with_pep=False,
        restored=True,
    )
    assert probe.ledger.restore_pending
    assert (
        _reason(
            lambda: probe.ledger.hold_call(
                alloc_id="alloc-run-1", hold_id="direct-1", month=DEC, amount=1
            )
        )
        == "RESTORE_NOT_APPLIED"
    )
    decision, restarted = chain.restore(backup)
    assert decision.open
    assert not decision.ledger_rolled_back
    assert not restarted.ledger.restore_pending
    # the allocation in flight is sealed and the envelope of before is closed (G13)
    assert _kinds(restarted)[len(backup.entries) :] == [
        "ALLOCATION_SEAL",
        "ENVELOPE_CLOSE",
        "RESTORE_APPLIED",
    ]
    assert restarted.entrance is not None
    # stopped until the owner resumes; then a new run gets a call through
    blocked = restarted.call("run-1", restarted.owner_approves(BODY, max_cost=5), body=BODY)
    assert (blocked.stage, blocked.reason) == ("RESTORE", "STOPPED")
    restarted.owner_resumes_after_restore()
    restarted.owner_opens_envelope("envl-2", amount=100, monthly_cap=300)
    restarted.owner_spend_approval(("plan-9", 50), approval_id="appr-9")
    restarted.start_run("plan-9", "run-9", approval_id="appr-9")
    result = _one_call(restarted, "after", 20, run="run-9")
    assert result.call_id == f"call-w{decision.witness_head}-1"
    # the run in flight at the restart: its allocation is sealed and takes no new call
    old = restarted.call("run-1", restarted.owner_approves(BODY, max_cost=5), body=BODY)
    assert not old.sent


# ---------------------------------------------------------------- 4. the gate's decisions only


def _hand_made(blocked: tuple[str, ...] = ()) -> RestoreDecision:
    gens = restore_gate.Generations(owner_epoch=6, access_epoch=7, revocation_gen=10, worker_gen=3)
    return RestoreDecision(
        blocked=blocked,
        witness_head=9,
        void_approvals=frozenset({"appr-1"}),
        void_envelopes=frozenset(),
        usage_floor={},
        new_generations=None if blocked else gens,
        witness_head_hash=None if blocked else WH,
    )


def test_p136_a_hand_made_decision_is_not_applied() -> None:
    """P136: a decision built by hand as "open" passed the application, the entrance
    and the owner's resume."""
    for decision in (_hand_made(), _hand_made(("WITNESS_ROLLED_BACK",))):
        assert decision.seal == b""
        with pytest.raises(RestoreRefusedError, match=r"^DECISION_NOT_FROM_GATE$"):
            RestoreApplication(decision)
    with pytest.raises(TypeError, match="RestoreDecision"):
        RestoreApplication("open")  # type: ignore[arg-type]
    # the seal is not a field a caller can give
    with pytest.raises(TypeError):
        RestoreDecision(  # type: ignore[call-arg]
            blocked=(),
            witness_head=9,
            void_approvals=frozenset(),
            void_envelopes=frozenset(),
            seal=b"x" * 32,
        )
    real = _gate_decision()
    assert len(real.seal) == 32
    assert "seal" not in repr(real)
    RestoreApplication(real)  # the gate's own: taken
    # a copy with other values, with or without the real seal put on it
    changes: tuple[dict[str, Any], ...] = (
        {"blocked": ("WITNESS_ROLLED_BACK",)},
        {"witness_head": real.witness_head + 1},
        {"usage_floor": {**real.usage_floor, "2031-01": 1}},
        {"void_approvals": real.void_approvals | {"appr-x"}},
        {"void_envelopes": real.void_envelopes | {"envl-x"}},
        {"new_generations": real.new_generations.model_copy(update={"owner_epoch": 99})},  # type: ignore[union-attr]
        {"witness_head_hash": OTHER_WH},
        {"unreleased_allocations": (*real.unreleased_allocations, "alloc-x")},
        {"ledger_rolled_back": not real.ledger_rolled_back},
        {"ledger_seq_restored": real.ledger_seq_restored + 1},
        {"ledger_seq_witnessed": real.ledger_seq_witnessed + 1},
        {"lost_runs": ("run-x",)},
        {
            "ledger_corrections": (
                *real.ledger_corrections,
                restore_gate.LedgerCorrection(
                    month="2031-01", restored=0, corrected=1, source="WITNESS_CHECKPOINT"
                ),
            )
        },
    )
    for change in changes:
        copy = dataclasses.replace(real, **change)
        assert copy.seal == b""
        with pytest.raises(RestoreRefusedError, match=r"^DECISION_NOT_FROM_GATE$"):
            RestoreApplication(copy)
        assert copy != real
        object.__setattr__(copy, "seal", real.seal)
        with pytest.raises(RestoreRefusedError, match=r"^DECISION_NOT_FROM_GATE$"):
            RestoreApplication(copy)
    for bad in ("x", 7, None, b"", bytearray(real.seal), b"0" * 32):
        forged = dataclasses.replace(real)
        object.__setattr__(forged, "seal", bad)
        with pytest.raises(RestoreRefusedError, match=r"^DECISION_NOT_FROM_GATE$"):
            RestoreApplication(forged)
    # a hand-made decision of a shape the seal cannot be computed for
    odd = _hand_made()
    object.__setattr__(odd, "usage_floor", None)
    object.__setattr__(odd, "seal", b"1" * 32)
    with pytest.raises(RestoreRefusedError, match=r"^DECISION_NOT_FROM_GATE$"):
        RestoreApplication(odd)


def test_a_decision_changed_after_it_was_taken_is_not_applied() -> None:
    real = _gate_decision()
    app = RestoreApplication(real)
    object.__setattr__(real, "usage_floor", {})
    object.__setattr__(real, "void_approvals", frozenset())
    ledger = _CountingLedger()
    with pytest.raises(RestoreRefusedError, match=r"^DECISION_NOT_FROM_GATE$"):
        app.apply(ledger=ledger, bindings=_Book())
    assert ledger.calls == 0
    assert not app.applied
    assert _reason(app.owner_resume) == "RESTORE_NOT_APPLIED"


def test_the_gate_seals_a_blocked_decision_too() -> None:
    chain, backup = _history()
    stale = dataclasses.replace(backup, witness_seq=backup.witness_seq + 50)
    decision, restored = chain.restore(stale)
    assert not decision.open
    assert len(decision.seal) == 32
    assert restored.restore_app is not None
    assert restored.restore_app.blocked == decision.blocked
    assert not restored.restore_app.applied


# ---------------------------------------------------------------- 5. small fixes


def test_a_hold_into_the_next_month_of_zero_is_refused() -> None:
    ledger, raw = _ledger()
    _open(ledger)
    _open(ledger, "envl-jan", month=JAN)
    a = _alloc(ledger, 1)
    count = len(raw.entries)
    assert (
        _reason(
            lambda: ledger.hold_next_month(
                hold_id="nm-0", alloc_id=a, month=JAN, call_id="c0", amount=0
            )
        )
        == "HOLD_AMOUNT_ZERO"
    )
    assert len(raw.entries) == count
    ledger.hold_next_month(hold_id="nm-1", alloc_id=a, month=JAN, call_id="c1", amount=1)
    assert _raw_kinds(raw)[-1] == "HOLD_NEXT_MONTH"


def _interrupt(*args: object, **kwargs: object) -> object:
    raise KeyboardInterrupt


@pytest.mark.parametrize("target", ["egress", "record", "permit"])
def test_an_interrupt_before_the_send_gives_the_hold_back(
    monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    """P136's surviving mutant X-01: the clean-up also runs for what is not an
    ``Exception`` (a ``KeyboardInterrupt`` left the hold of 40 counted)."""
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    obj, name = {
        "egress": (chain.p3, "check"),
        "record": (chain.records, "store"),
        "permit": (chain.revocations, "check_issue"),
    }[target]
    monkeypatch.setattr(obj, name, _interrupt)
    with pytest.raises(KeyboardInterrupt):
        chain.call("run-1", approved, body=BODY)
    assert _kinds(chain)[-2:] == ["CALL_HOLD", "CHARGE"]
    assert _sums(chain) == (0, 0)
    assert chain.p3.transport.events == []
    monkeypatch.undo()
    assert chain.call("run-1", approved, body=BODY).sent


def test_an_interrupt_out_of_the_send_keeps_the_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whether anything left the host is not known then: the hold is not given back."""
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    monkeypatch.setattr(chain.p3, "send", _interrupt)
    with pytest.raises(KeyboardInterrupt):
        chain.call("run-1", approved, body=BODY)
    assert _kinds(chain)[-1] == "CALL_HOLD"
    assert _sums(chain) == (0, 40)


def test_an_answer_for_a_call_that_was_only_begun_is_refused() -> None:
    """Before, the Gateway's own error came out of ``answer`` (EgressRefusedError)."""
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    started = chain.call("run-1", approved, body=BODY, begin_only=True)
    assert started.stage == "STARTED"
    before = _kinds(chain)
    assert _reason(lambda: chain.answer(started, actual=7)) == "CALL_NOT_SENT"
    assert _kinds(chain) == before
    assert _sums(chain) == (0, 40)  # still held
    assert started.dispatch is not None
    assert started.dispatch.state is not AttemptState.COMPLETED
    # written out, the same call is answered
    while not started.dispatch.written:
        started.dispatch.step()
    chain.answer(started, actual=7)
    assert _sums(chain) == (7, 0)


def test_a_mark_that_is_not_plain_text_is_no_mark() -> None:
    """Before, a lone surrogate in the mark raised ``UnicodeEncodeError`` out of the
    verifier and out of the door."""
    key = b"k" * 32
    verifier = HmacReceiptVerifier(key, key_generation=RECEIPT_KEY_GEN)
    for mac in ("\ud800", "a" * 63 + "\udfff", "é" * 64, chr(0xFF10) * 64, ""):
        assert verifier.verify(b"message", mac) is False
    chain = _running()
    sealed = _sealed(chain)
    for n, mac in enumerate(("\ud800", "0" * 63 + "\udc00", "é" * 64)):
        receipt = {**_fields(chain, f"s{n}", sealed), "mac": mac}
        attempt = chain.p3.push(receipt, sealed)
        assert (attempt.state, attempt.reason, attempt.refused_at) == (
            AttemptState.ABORTED_BEFORE_DISPATCH,
            "RECEIPT_NOT_AUTHENTIC",
            "EGRESS",
        )
    # the same in a field the mark is made over: the form is refused, nothing is raised
    odd = {**_fields(chain, "s9", sealed, hold_id="call-\ud800"), "mac": "0" * 64}
    attempt = chain.p3.push(odd, sealed)
    assert attempt.state is AttemptState.ABORTED_BEFORE_DISPATCH
    assert attempt.reason in {"BAD_RECEIPT", "RECEIPT_NOT_AUTHENTIC"}
    assert chain.p3.transport.events == []


class _RaisingMapping(Mapping[str, object]):
    def __init__(self, inner: dict[str, object], where: str, error: type[Exception]) -> None:
        self._inner, self._where, self._error = inner, where, error

    def __getitem__(self, key: str) -> object:
        if self._where == "getitem":
            raise self._error("read failed")
        return self._inner[key]

    def __iter__(self) -> Iterator[str]:
        if self._where == "iter":
            raise self._error("read failed")
        return iter(self._inner)

    def __len__(self) -> int:
        return len(self._inner)

    def keys(self) -> Any:
        if self._where == "keys":
            raise self._error("read failed")
        return super().keys()


def test_a_receipt_that_raises_when_it_is_read_is_refused() -> None:
    chain = _running()
    sealed = _sealed(chain)
    n = 0
    for where in ("getitem", "iter", "keys"):
        for error in (RuntimeError, KeyError, OSError, AttributeError):
            n += 1
            receipt = _RaisingMapping(_marked(chain, f"m{n}", sealed), where, error)
            attempt = chain.p3.push(receipt, sealed)
            assert (attempt.state, attempt.reason, attempt.refused_at) == (
                AttemptState.ABORTED_BEFORE_DISPATCH,
                "BAD_RECEIPT",
                "EGRESS",
            ), (where, error)
    assert chain.p3.transport.events == []
    # read without a fault, the same Receipt is sent
    good = _RaisingMapping(_marked(chain, "ok", sealed), "never", RuntimeError)
    assert chain.p3.push(good, sealed).state is not AttemptState.ABORTED_BEFORE_DISPATCH


def test_a_verifier_that_fails_has_not_verified(monkeypatch: pytest.MonkeyPatch) -> None:
    chain = _running()
    sealed = _sealed(chain)
    verifier = chain.p3.entrance._verifier
    for n, answer in enumerate((_boom, lambda *a: 1, lambda *a: "yes", lambda *a: None)):
        monkeypatch.setattr(type(verifier), "verify", answer)
        attempt = chain.p3.push(_marked(chain, f"v{n}", sealed), sealed)
        assert (attempt.state, attempt.reason) == (
            AttemptState.ABORTED_BEFORE_DISPATCH,
            "RECEIPT_NOT_AUTHENTIC",
        )
    assert chain.p3.transport.events == []


def _sealed(chain: Chain) -> Any:
    from agent_core_egress.destination import DataLabel
    from agent_core_egress.request import request_hash, seal
    from pre3a_support.chain import DEST, PATH, SEAL_KEY, action_digest, bare

    request = chain.build(BODY, PATH, DEST)
    action = bare(action_digest(DEST, request_hash(request, SEAL_KEY), 10))
    return seal(request, labels=frozenset({DataLabel.INTERNAL}), action_hash=action, key=SEAL_KEY)


_NONCE = [0]


def _fields(chain: Chain, name: str, sealed: Any, **change: object) -> dict[str, object]:
    _NONCE[0] += 1
    fields: dict[str, object] = {
        "receipt_id": f"rcpt-{name}",
        "permit_id": f"permit-{name}",
        "attempt_id": f"att-{name}",
        "pep_instance_id": chain.p3.pep_instance_id,
        "revocation_gen": chain.p3.revocation_gen,
        "expires_mono": chain.mono.now() + 60.0,
        "approval_expires_mono": chain.mono.now() + 60.0,
        "request_hash": sealed.request_hash,
        "destination_id": sealed.request.destination_id,
        "hold_id": f"call-{name}",
        "approval_id": f"apv-{name}",
        "owner_epoch": chain.approval_epoch,
        "ledger_id": LEDGER_ID,
        "nonce": f"nonce-g16-{_NONCE[0]}",
        "key_generation": RECEIPT_KEY_GEN,
    }
    fields.update(change)
    return fields


def _marked(chain: Chain, name: str, sealed: Any, **change: object) -> dict[str, object]:
    return chain.marked_receipt(**_fields(chain, name, sealed, **change))


# ---------------------------------------------------------------- 6. survivors, two restores


def test_the_witness_gets_a_mark_after_every_charge() -> None:
    """P136's surviving mutant X-03: the entrance calls ``after_charge`` after each
    CHARGE it writes, so the witness knows every confirmed amount."""
    chain = _running()

    def checkpoints() -> list[int]:
        return [
            r.body.ledger_seq
            for r in chain.witness.read(1)
            if isinstance(r.body, CostCheckpointBody)
        ]

    def charges() -> list[int]:
        return [e.seq for e in chain.raw_store.entries if e.body.kind == "CHARGE"]

    assert charges() == []
    start = len(checkpoints())
    _one_call(chain, "one", 10)  # answered: CHARGE done
    lost = chain.call("run-1", chain.owner_approves(body_of("x"), max_cost=5), body=body_of("x"))
    chain.answer_lost(lost)  # unknown: CHARGE unknown
    chain.reconcile(lost, actual=3)  # CHARGE reconciled
    chain.p3.entrance.raise_access_epoch(7)
    refused = chain.call("run-1", chain.owner_approves(BODY, max_cost=4), body=BODY)
    assert not refused.sent  # refused at the door: CHARGE not-sent
    assert len(charges()) == 4
    assert checkpoints()[start:] == charges()
    # a second entrance-level check: the callback itself, once per CHARGE
    seen: list[int] = []
    probe = _running()
    assert probe.entrance is not None
    probe.entrance._after_charge = lambda: seen.append(len(probe.raw_store.entries))
    _one_call(probe, "one", 10)
    assert seen == [e.seq for e in probe.raw_store.entries if e.body.kind == "CHARGE"]


def test_apply_restore_checks_the_head_before_it_writes_anything() -> None:
    """P136's surviving mutant X-08 (W11): with nothing to seal and no floor, a void
    envelope was closed before the bad head was refused."""
    for bad in ({"seq": 0}, {"witness_hash": "x"}, {"seq": -1}, {"witness_hash": WH[:-1]}):
        ledger, raw = _ledger()
        _open(ledger)
        before = list(raw.entries)
        raw.calls.clear()
        with pytest.raises(ValueError, match="validation error"):
            _apply(ledger, void_envelopes=frozenset({"envl-1"}), **bad)
        assert raw.entries == before
        assert raw.calls == []  # nothing read either
        assert ledger.state().envelope_state("envl-1") == "OPEN"
        # with something to seal and a floor as well
        a = _alloc(ledger, 1)
        with pytest.raises(ValueError, match="validation error"):
            _apply(ledger, usage_floor={DEC: 200}, void_envelopes=frozenset({"envl-1"}), **bad)
        assert _raw_kinds(raw) == ["ENVELOPE_OPEN", "ALLOCATE"]
        assert _view(ledger, a) == (0, 0, False)


def test_two_restores_through_the_chain_one_after_the_other() -> None:
    """A restored P1 that lost nothing confirmed runs on, is lost again and comes back
    from a backup of its own: a new decision at a new witness head, a second
    ``RESTORE_APPLIED`` of another start, and call ids under the new head."""
    chain = _running()
    _one_call(chain, "one", 10)
    first_backup = chain.backup()
    first, one = chain.restore(first_backup)
    assert first.open
    one.owner_resumes_after_restore()
    one.owner_opens_envelope("envl-2", amount=100, monthly_cap=300)
    one.owner_spend_approval(("plan-8", 50), approval_id="appr-8")
    one.start_run("plan-8", "run-8", approval_id="appr-8")
    mid = _one_call(one, "mid", 20, run="run-8")
    assert mid.call_id == f"call-w{first.witness_head}-1"
    usage = one.state().month_usage(DEC)
    second_backup = one.backup()
    second, two = one.restore(second_backup)
    assert second.open, second.blocked
    assert second.witness_head > first.witness_head
    applied = [e.body for e in two.raw_store.entries if isinstance(e.body, AppliedRestore)]
    assert [b.witness_seq for b in applied] == [first.witness_head, second.witness_head]
    assert applied[0].start_id == one.ledger.start.start_id
    assert applied[1].start_id == two.ledger.start.start_id
    assert applied[0].start_id != applied[1].start_id
    assert not two.ledger.restore_pending
    # nothing counted went down: the allocations in flight are sealed in full
    assert two.state().month_usage(DEC) >= usage
    for view in two.state().allocations():
        assert view.sealed or view.release_done
    # stopped until the owner resumes; then a new run's call goes out under the new head
    stopped = two.call("run-8", two.owner_approves(BODY, max_cost=5), body=BODY)
    assert (stopped.stage, stopped.reason) == ("RESTORE", "STOPPED")
    two.owner_resumes_after_restore()
    two.owner_opens_envelope("envl-3", amount=100, monthly_cap=300)
    two.owner_spend_approval(("plan-9", 50), approval_id="appr-9")
    two.start_run("plan-9", "run-9", approval_id="appr-9")
    last = _one_call(two, "last", 20, run="run-9")
    assert last.call_id == f"call-w{second.witness_head}-1"
    ids = [e.body.hold_id for e in two.raw_store.entries if isinstance(e.body, CallHold)]
    assert len(ids) == len(set(ids)) == 3
    # the first restore's decision is not applied a second time on the way
    again = RestoreApplication(first)
    with pytest.raises(SpendRefusedError, match=r"^RESTORE_ALREADY_APPLIED$"):
        again.apply(ledger=two.ledger, bindings=two.book, witness=two.witness_writer)


@pytest.mark.parametrize("charged_after", [False, True])
def test_a_second_restore_after_one_that_lost_a_confirmed_charge_is_blocked(
    charged_after: bool,
) -> None:
    """P136's note 1, pinned as it is (not changed in G16): the first restore lost a
    CHARGE the witness knows (60). The restored P1's ledger is then another one than
    the witness last saw: a restore from its backup stops as ``LEDGER_FORKED``, and
    once the restored P1 has charged again (its checkpoint holds a smaller confirmed
    amount than the witness knew) as ``WITNESS_INVALID``. The way out is the owner's
    (the document's operating rule), not a part's."""
    chain, backup = _history()  # the backup is from before the charge of 60
    first, one = chain.restore(backup)
    assert first.open
    assert first.ledger_rolled_back
    one.owner_resumes_after_restore()
    if charged_after:
        one.owner_opens_envelope("envl-2", amount=100, monthly_cap=300)
        one.owner_spend_approval(("plan-8", 50), approval_id="appr-8")
        one.start_run("plan-8", "run-8", approval_id="appr-8")
        _one_call(one, "mid", 20, run="run-8")
    second_backup = one.backup()
    second, two = one.restore(second_backup)
    assert not second.open
    # G20 changed this expectation: the entrance writes a checkpoint as soon as it opens
    # on the applied restore (its seals), so the witness holds the restored ledger's
    # smaller confirmed amount also without a later charge: WITNESS_INVALID both ways
    # (before: LEDGER_FORKED without the later charge). Blocked either way.
    reason = "WITNESS_INVALID"
    assert second.blocked == (reason,)
    assert two.ledger.restore_pending  # nothing was applied: no new spending
    assert (
        _reason(
            lambda: two.ledger.hold_call(
                alloc_id="alloc-run-1", hold_id="direct-1", month=DEC, amount=1
            )
        )
        == "RESTORE_NOT_APPLIED"
    )
    blocked = two.call("run-1", two.owner_approves(BODY, max_cost=5), body=BODY)
    assert (blocked.stage, blocked.reason) == ("RESTORE", reason)


# ---------------------------------------------------------------- 7. two facts that are intended


def test_an_answer_above_the_approved_cost_is_recorded_and_the_month_stops() -> None:
    """P136's fact, intended (the document's chapter on it): the owner approved a
    largest cost of 10 and the real bill is 500. The bill is what happened; the ledger
    records it as it is, so that the count is right, and the month stops."""
    chain = _running()
    result = chain.call("run-1", chain.owner_approves(BODY, max_cost=10), body=BODY)
    assert result.sent
    chain.answer(result, actual=500)
    assert _sums(chain) == (500, 0)
    state = chain.state()
    assert state.month_usage(DEC) == 500
    assert state.month_stopped(DEC)
    other = body_of("the next one")
    after = chain.call("run-1", chain.owner_approves(other, max_cost=1), body=other)
    assert not after.sent
    assert chain.state().month_usage(DEC) == 500


def test_an_approval_is_used_also_when_the_gate_refused_the_send() -> None:
    """P136's fact, intended: an ExactApproval is good for one try. Its use is counted
    at the permit, before the PEP's send; a send the gate then refuses (here the
    connection is not opened) does not give the use back. The hold is given back."""
    chain = _running()
    chain.p3.transport.open_faults.append("fail")
    approved = chain.owner_approves(BODY, max_cost=40)
    result = chain.call("run-1", approved, body=BODY)
    assert (result.stage, result.sent) == ("GATE", False)
    assert _sums(chain) == (0, 0)
    assert chain.exact_uses == {approved.approval_id: 1}
    assert chain.call("run-1", approved, body=BODY).reason == "USED"
    assert chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY).sent
