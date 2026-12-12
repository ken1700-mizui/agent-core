"""pre-3a G06b: the fixes of Q07's findings on G02-G04 (designer decisions 1-7).

1. A month stopped by an overrun is stopped by a record (``MONTH_STOP``, written
   automatically) and lifted only by the next month or an owner-signed
   ``MONTH_RESUME`` accepted while the month's ``actual + pending`` fits its cap.
2. and 3. The DUPLICATE answer paths and a changed copy of a binding are tested.
4. The store's DUPLICATE record is verified; unexpected store errors become
   ``SpendStoreError``.
5. The binding book's epoch floor is checked by ``register``, ``start`` and ``retry``.
6. ``fold`` checks that each record's key follows its body.
7. The tests record the time zone table they ran with.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from agent_core.spend.approval import RunPlan, RunRequest, SpendApproval
from agent_core.spend.binding import BindingBook, allocation_for
from agent_core.spend.chain import entry_hash, message_bytes, month_resume_message, seal
from agent_core.spend.errors import (
    SpendConflictError,
    SpendHoldNotSendableError,
    SpendIntegrityError,
    SpendRefusedError,
    SpendStoreError,
)
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer, Signature
from agent_core.spend.state import fold
from agent_core.spend.store import AppendResult, AppendStatus
from agent_core.spend.types import (
    Allocate,
    Charge,
    MonthResume,
    MonthStop,
    SignedEntry,
)
from pre3a_support.spend_fakes import FakeSpendStore, applied_restart
from pre3a_support.tz_version import tzdata_version

DEC = "2026-12"
JAN = "2027-01"
P1_KEY_ID = "spend-test-1"
OWNER_KEY_ID = "owner-1"
LEDGER_ID = "ledger-1"  # G06d: the resume signature covers the ledger id


def _p1() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"k" * 32, key_id=P1_KEY_ID)


def _owner() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"o" * 32, key_id=OWNER_KEY_ID)


def _ledger(
    store: FakeSpendStore | None = None, *, owner: HmacSha256Signer | None = None
) -> tuple[SpendLedger, FakeSpendStore]:
    # G16: a handle on a store the test hands in (it may hold records) is opened as a
    # restart whose restore is applied; one on a new store as a first start
    start = LedgerStart.first() if store is None else applied_restart()
    store = store if store is not None else FakeSpendStore()
    owner_verifier = owner if owner is not None else _owner()
    ledger = SpendLedger(
        store=store,
        signer=_p1(),
        owner_verifier=owner_verifier,
        ledger_id=LEDGER_ID,
        start=start,
    )
    return ledger, store


def _open(ledger: SpendLedger, month: str = DEC, *, amount: int, cap: int, env: str = "a") -> None:
    ledger.open_envelope(
        envelope_id=f"env-{env}-{month}", env_id=f"env-{env}", month=month, amount=amount,
        monthly_cap=cap,
    )  # fmt: skip


def _alloc(ledger: SpendLedger, n: int, amount_max: int, month: str = DEC) -> SignedEntry:
    return ledger.allocate(
        alloc_id=f"alloc-{n}",
        run_plan_id=f"plan-{n}",
        run_id=f"run-{n}",
        env_id="env-a",
        month=month,
        amount_max=amount_max,
    )


def _charge(ledger: SpendLedger, n: int, cid: str, actual: int, pending: int) -> SignedEntry:
    return ledger.charge(
        alloc_id=f"alloc-{n}", charge_id=cid, actual_confirmed=actual, pending_unknown=pending
    )


def _stops(store: FakeSpendStore, month: str = DEC) -> list[SignedEntry]:
    return [e for e in store.entries if isinstance(e.body, MonthStop) and e.body.month == month]


def _reason(exc: pytest.ExceptionInfo[Any]) -> str:
    return str(exc.value.reason)


def _resume(
    ledger: SpendLedger,
    stop: SignedEntry,
    *,
    signer: HmacSha256Signer | None = None,
    stop_no: int | None = None,
    stop_hash: str | None = None,
) -> SignedEntry:
    assert isinstance(stop.body, MonthStop)
    no = stop.body.stop_no if stop_no is None else stop_no
    digest = entry_hash(stop) if stop_hash is None else stop_hash
    sig = (signer or _owner()).sign(
        month_resume_message(
            ledger_id=LEDGER_ID, month=stop.body.month, stop_no=no, stop_hash=digest
        )
    )
    return ledger.resume_month(
        month=stop.body.month, stop_no=no, stop_hash=digest, owner_signature=sig
    )


def _overrun_by_pending(
    cap: int = 10_000, pending: int = 600
) -> tuple[SpendLedger, FakeSpendStore]:
    """Q07 G02-7: an allocation of 500 gets 600 pending: the month stops."""
    ledger, store = _ledger()
    _open(ledger, amount=cap, cap=cap)
    _alloc(ledger, 1, 500)
    _charge(ledger, 1, "c1", 0, pending)
    return ledger, store


# ------------------------------------------------------------------ 1. the stop is a record


def test_an_overrun_writes_a_month_stop_record() -> None:
    ledger, store = _overrun_by_pending()
    charge_seq = next(e.seq for e in store.entries if isinstance(e.body, Charge))
    (stop,) = _stops(store)
    assert stop.body == MonthStop(
        month=DEC, stop_no=1, reason="ALLOCATION_OVERRUN", cause_seq=charge_seq
    )
    assert stop.idempotency_key == f"month_stop:{DEC}:1"
    assert ledger.state().month_stopped(DEC)


def test_a_charge_that_lowers_the_pending_does_not_lift_the_stop() -> None:
    ledger, store = _overrun_by_pending()
    _charge(ledger, 1, "c2", 0, 0)
    state = ledger.state()
    view = state.allocation("alloc-1")
    assert view is not None
    assert not view.overrun
    assert state.month_stopped(DEC)
    with pytest.raises(SpendRefusedError) as exc:
        _alloc(ledger, 2, 1)
    assert _reason(exc) == "MONTH_STOPPED"
    with pytest.raises(SpendRefusedError) as exc:
        _open(ledger, amount=1, cap=10_000, env="b")
    assert _reason(exc) == "MONTH_STOPPED"
    assert len(_stops(store)) == 1


def test_a_resume_inside_the_cap_lifts_the_stop() -> None:
    ledger, store = _overrun_by_pending()
    _charge(ledger, 1, "c2", 0, 0)
    (stop,) = _stops(store)
    resumed = _resume(ledger, stop)
    assert resumed.body == MonthResume(
        ledger_id=LEDGER_ID,
        month=DEC,
        stop_no=1,
        stop_hash=entry_hash(stop),
        owner_signature=resumed.body.owner_signature,  # type: ignore[union-attr]
    )
    assert resumed.idempotency_key == f"month_resume:{DEC}:1"
    assert not ledger.state().month_stopped(DEC)
    _alloc(ledger, 2, 100)


def test_a_resume_while_still_over_the_cap_is_refused_and_equal_is_inside() -> None:
    ledger, store = _overrun_by_pending(cap=1000, pending=1200)
    (stop,) = _stops(store)
    assert ledger.state().month_total(DEC) == 1200
    with pytest.raises(SpendRefusedError) as exc:
        _resume(ledger, stop)
    assert _reason(exc) == "STILL_OVER"
    assert ledger.state().month_stopped(DEC)
    _charge(ledger, 1, "c2", 0, 1000)  # equal to the cap: inside
    assert ledger.state().month_total(DEC) == 1000
    _resume(ledger, stop)
    assert not ledger.state().month_stopped(DEC)


def test_the_next_month_is_not_stopped() -> None:
    ledger, _ = _overrun_by_pending()
    _charge(ledger, 1, "c2", 0, 0)
    _open(ledger, JAN, amount=100, cap=100)
    _alloc(ledger, 2, 100, month=JAN)
    assert ledger.state().month_stopped(DEC)
    assert not ledger.state().month_stopped(JAN)


def test_a_month_over_its_cap_stops_without_an_allocation_overrun() -> None:
    ledger, store = _ledger()
    _open(ledger, amount=1000, cap=1000)
    _alloc(ledger, 1, 500)
    _charge(ledger, 1, "c1", 100, 0)
    ledger.release(alloc_id="alloc-1", release_id="r1", release_amount=400)
    _alloc(ledger, 2, 900)
    _charge(ledger, 2, "c2", 0, 900)
    assert ledger.state().month_total(DEC) == 1000  # equal to the cap: not over
    assert not ledger.state().month_stopped(DEC)
    assert _stops(store) == []
    _charge(ledger, 1, "c3", 100, 400)  # within alloc-1's 500, the month goes to 1400
    (stop,) = _stops(store)
    assert isinstance(stop.body, MonthStop)
    assert stop.body.reason == "OVER_MONTH_CAP"
    assert ledger.state().month_stopped(DEC)


def test_a_hold_that_puts_the_month_over_its_cap_stops_it() -> None:
    ledger, store = _ledger()
    _open(ledger, DEC, amount=1000, cap=1000)
    _alloc(ledger, 1, 100)
    _open(ledger, JAN, amount=1000, cap=1000)
    _alloc(ledger, 2, 1000, month=JAN)
    _charge(ledger, 2, "c2", 0, 1000)
    assert not ledger.state().month_stopped(JAN)
    # G06d part 4: the hold is written, but its month is now stopped, so it is not sent.
    with pytest.raises(SpendHoldNotSendableError):
        ledger.hold_next_month(
            hold_id="h-1", alloc_id="alloc-1", month=JAN, call_id="call-1", amount=1
        )
    assert ledger.state().month_total(JAN) == 1001
    (stop,) = _stops(store, JAN)
    assert isinstance(stop.body, MonthStop)
    assert stop.body.reason == "OVER_MONTH_CAP"
    assert not ledger.state().month_stopped(DEC)


def test_after_a_resume_only_a_growing_overrun_stops_again() -> None:
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)
    _charge(ledger, 1, "c1", 501, 0)  # a confirmed overrun stays an overrun
    (stop,) = _stops(store)
    _resume(ledger, stop)
    _charge(ledger, 1, "c2", 501, 0)  # the same cost again: not a new overrun
    assert not ledger.state().month_stopped(DEC)
    _alloc(ledger, 2, 100)
    _charge(ledger, 1, "c3", 502, 0)
    stops = _stops(store)
    assert len(stops) == 2
    assert isinstance(stops[1].body, MonthStop)
    assert stops[1].body.stop_no == 2
    assert ledger.state().month_stopped(DEC)


def test_a_resume_needs_the_owner_signature() -> None:
    ledger, store = _overrun_by_pending()
    _charge(ledger, 1, "c2", 0, 0)
    (stop,) = _stops(store)
    forger = HmacSha256Signer(key=b"f" * 32, key_id=OWNER_KEY_ID)
    with pytest.raises(SpendRefusedError) as exc:
        _resume(ledger, stop, signer=forger)
    assert _reason(exc) == "OWNER_SIGNATURE"
    assert ledger.state().month_stopped(DEC)


def test_a_resume_names_the_last_stop_by_number_and_hash() -> None:
    ledger, store = _overrun_by_pending()
    _charge(ledger, 1, "c2", 0, 0)
    (stop,) = _stops(store)
    other = store.entries[0]
    with pytest.raises(SpendRefusedError) as exc:
        _resume(ledger, stop, stop_hash=entry_hash(other))
    assert _reason(exc) == "STOP_MISMATCH"
    with pytest.raises(SpendRefusedError) as exc:
        _resume(ledger, stop, stop_no=2)
    assert _reason(exc) == "STOP_MISMATCH"
    assert ledger.state().month_stopped(DEC)


def test_a_resume_of_a_month_that_is_not_stopped_is_refused() -> None:
    ledger, store = _overrun_by_pending()
    (stop,) = _stops(store)
    _charge(ledger, 1, "c2", 0, 0)
    _resume(ledger, stop)
    sig = _owner().sign(
        month_resume_message(ledger_id=LEDGER_ID, month=DEC, stop_no=2, stop_hash=entry_hash(stop))
    )
    with pytest.raises(SpendRefusedError) as exc:
        ledger.resume_month(month=DEC, stop_no=2, stop_hash=entry_hash(stop), owner_signature=sig)
    assert _reason(exc) == "NOT_STOPPED"


def test_the_p1_key_cannot_be_the_owner_key() -> None:
    with pytest.raises(ValueError, match="OWNER_KEY_IS_P1"):
        SpendLedger(
            store=FakeSpendStore(),
            signer=_p1(),
            owner_verifier=_p1(),
            ledger_id=LEDGER_ID,
            start=LedgerStart.first(),
        )
    ledger, store = _overrun_by_pending()
    _charge(ledger, 1, "c2", 0, 0)
    (stop,) = _stops(store)
    _resume(ledger, stop)
    # Read with the P1 key as the owner verifier: the resume must not be trusted.
    with pytest.raises(SpendIntegrityError) as exc:
        fold(store.entries, _p1(), owner_verifier=_p1(), ledger_id=LEDGER_ID)
    assert exc.value.reason == "RULE:OWNER_KEY_IS_P1"


def test_a_resume_signed_with_the_p1_key_is_refused_even_by_a_p1_keyed_reader() -> None:
    store = FakeSpendStore()
    ledger, _ = _ledger(store)
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)
    _charge(ledger, 1, "c1", 0, 600)
    _charge(ledger, 1, "c2", 0, 0)
    (stop,) = _stops(store)
    head = store.entries[-1]
    sig = _p1().sign(
        month_resume_message(ledger_id=LEDGER_ID, month=DEC, stop_no=1, stop_hash=entry_hash(stop))
    )
    body = MonthResume(
        ledger_id=LEDGER_ID, month=DEC, stop_no=1, stop_hash=entry_hash(stop), owner_signature=sig
    )
    store.raw_append(seal(seq=head.seq + 1, prev_hash=entry_hash(head), body=body, signer=_p1()))
    with pytest.raises(SpendIntegrityError) as exc:
        fold(store.entries, _p1(), owner_verifier=_p1(), ledger_id=LEDGER_ID)
    assert exc.value.reason == "RULE:OWNER_KEY_IS_P1"


def test_a_resume_cannot_be_read_without_the_owner_verifier() -> None:
    ledger, store = _overrun_by_pending()
    _charge(ledger, 1, "c2", 0, 0)
    (stop,) = _stops(store)
    _resume(ledger, stop)
    fold(store.entries, _p1(), owner_verifier=_owner(), ledger_id=LEDGER_ID)
    with pytest.raises(SpendIntegrityError) as exc:
        fold(store.entries, _p1())
    assert exc.value.reason == "RULE:OWNER_UNVERIFIABLE"
    no_owner = SpendLedger(store=FakeSpendStore(), signer=_p1(), start=LedgerStart.first())
    _open(no_owner, amount=10_000, cap=10_000)
    _alloc(no_owner, 1, 500)
    _charge(no_owner, 1, "c1", 0, 600)
    _charge(no_owner, 1, "c2", 0, 0)
    stop2 = no_owner.state().entry_by_key(f"month_stop:{DEC}:1")
    assert stop2 is not None
    with pytest.raises(SpendRefusedError) as exc2:
        _resume(no_owner, stop2)
    assert _reason(exc2) == "OWNER_UNVERIFIABLE"


def test_a_month_stop_without_an_owed_stop_is_not_trusted() -> None:
    ledger, store = _ledger()
    _open(ledger, amount=1000, cap=1000)
    head = store.entries[-1]
    body = MonthStop(month=DEC, stop_no=1, reason="ALLOCATION_OVERRUN", cause_seq=1)
    store.raw_append(seal(seq=head.seq + 1, prev_hash=entry_hash(head), body=body, signer=_p1()))
    with pytest.raises(SpendIntegrityError) as exc:
        fold(store.entries, _p1())
    assert exc.value.reason == "RULE:NOT_OWED"


def test_a_month_stop_must_carry_the_owed_reason_and_cause() -> None:
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)
    head = store.entries[-1]
    charge = Charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=0, pending_unknown=600)
    store.raw_append(seal(seq=head.seq + 1, prev_hash=entry_hash(head), body=charge, signer=_p1()))
    head = store.entries[-1]
    wrong = MonthStop(month=DEC, stop_no=1, reason="OVER_MONTH_CAP", cause_seq=head.seq)
    store.raw_append(seal(seq=head.seq + 1, prev_hash=entry_hash(head), body=wrong, signer=_p1()))
    with pytest.raises(SpendIntegrityError) as exc:
        fold(store.entries, _p1())
    assert exc.value.reason == "RULE:STOP_MISMATCH"


def test_a_stop_left_unwritten_still_stops_and_is_written_later() -> None:
    # A writer stopped between the overrun and its MONTH_STOP: the stop is owed.
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)
    head = store.entries[-1]
    charge = Charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=0, pending_unknown=600)
    store.raw_append(seal(seq=head.seq + 1, prev_hash=entry_hash(head), body=charge, signer=_p1()))
    head = store.entries[-1]
    lower = Charge(alloc_id="alloc-1", charge_id="c2", actual_confirmed=0, pending_unknown=0)
    store.raw_append(seal(seq=head.seq + 1, prev_hash=entry_hash(head), body=lower, signer=_p1()))
    assert _stops(store) == []
    assert ledger.state().month_stopped(DEC)
    with pytest.raises(SpendRefusedError) as exc:
        _alloc(ledger, 2, 1)
    assert _reason(exc) == "MONTH_STOPPED"
    (written,) = ledger.write_owed_stops()
    assert isinstance(written.body, MonthStop)
    assert written.body.cause_seq == head.seq
    assert ledger.write_owed_stops() == ()
    _resume(ledger, written)
    _alloc(ledger, 2, 1)


def test_a_hold_beyond_the_integer_bound_is_refused_before_it_is_stored() -> None:
    # Added after the implementation: G04b's Q13 survived on the G06b tree because the
    # reading after the write (for owed stops) also raised AMOUNT_OVERFLOW, after the
    # record had been stored. A refusal must store nothing and leave the ledger readable.
    big = 2**63 - 1
    ledger, store = _ledger()
    _open(ledger, DEC, amount=big, cap=big)
    _alloc(ledger, 1, big)
    _open(ledger, "2026-11", amount=big, cap=big)
    ledger.allocate(
        alloc_id="alloc-0", run_plan_id="plan-0", run_id="run-0", env_id="env-a",
        month="2026-11", amount_max=big,
    )  # fmt: skip
    ledger.hold_next_month(
        hold_id="h-1", alloc_id="alloc-1", month=JAN, call_id="call-1", amount=big
    )
    before = list(store.entries)
    with pytest.raises(SpendRefusedError) as exc:
        ledger.hold_next_month(
            hold_id="h-0", alloc_id="alloc-0", month=JAN, call_id="call-0", amount=1
        )
    assert _reason(exc) == "AMOUNT_OVERFLOW"
    assert store.entries == before
    assert ledger.state().hold("h-0") is None


# ------------------------------------------------------------------ 2. the DUPLICATE answer paths


def test_another_writer_with_the_same_key_and_another_body_is_a_conflict() -> None:
    # Q07 G02-8: between the read and the append another writer stores alloc:a1 (900).
    store = FakeSpendStore()
    a, _ = _ledger(store)
    b, _ = _ledger(store)
    _open(a, amount=1000, cap=1000)

    def other_writer(_: FakeSpendStore) -> None:
        b.allocate(
            alloc_id="a1", run_plan_id="plan-b", run_id="run-b", env_id="env-a", month=DEC,
            amount_max=900,
        )  # fmt: skip

    store.append_faults.append(other_writer)
    with pytest.raises(SpendConflictError):
        a.allocate(
            alloc_id="a1", run_plan_id="plan-a", run_id="run-a", env_id="env-a", month=DEC,
            amount_max=100,
        )  # fmt: skip
    view = a.state().allocation("a1")
    assert view is not None
    assert view.amount_max == 900


class _ScriptedStore(FakeSpendStore):
    """The next append answers what ``answer`` returns instead of storing."""

    def __init__(self) -> None:
        super().__init__()
        self.answer: Any = None

    def append_conditional(self, entry: SignedEntry, expected_head_seq: int) -> AppendResult:
        if self.answer is None:
            return super().append_conditional(entry, expected_head_seq)
        answer, self.answer = self.answer, None
        result: AppendResult = answer(entry)
        return result


def test_a_duplicate_answer_without_the_record_is_a_bad_response() -> None:
    store = _ScriptedStore()
    ledger, _ = _ledger(store)
    _open(ledger, amount=1000, cap=1000)
    store.answer = lambda _e: AppendResult(AppendStatus.DUPLICATE, store.head_seq, None)
    with pytest.raises(SpendStoreError) as exc:
        _alloc(ledger, 1, 10)
    assert _reason(exc) == "BAD_RESPONSE"
    assert ledger.state().allocation("alloc-1") is None


# ------------------------------------------------------------------ 3. a changed copy of a binding


def _approval(epoch: int = 7, approval_id: str = "appr-1", plan: str = "plan-1") -> SpendApproval:
    t0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    return SpendApproval(
        approval_id=approval_id,
        approver="owner",
        approval_epoch=epoch,
        valid_from=t0 - timedelta(hours=1),
        expires_at=t0 + timedelta(hours=1),
        monthly_cap=1000,
        model_ids=("model-a",),
        environment_id="env-a",
        site_id="site-1",
        run_plans=(
            RunPlan(
                run_plan_id=plan,
                task_id="task-1",
                config_id="cfg-1",
                config_hash="sha256:" + "1" * 64,
                model_id="model-a",
                estimate=80,
                max_cost=100,
            ),
        ),
    )


T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _request(epoch: int = 7, run: str = "run-1", plan: str = "plan-1") -> RunRequest:
    return RunRequest(
        run_id=run,
        run_plan_id=plan,
        approval_id="appr-1",
        approval_epoch=epoch,
        task_id="task-1",
        config_id="cfg-1",
        config_hash="sha256:" + "1" * 64,
        model_id="model-a",
        environment_id="env-a",
        site_id="site-1",
        max_cost=100,
    )


def test_allocation_for_refuses_a_changed_copy_of_the_binding() -> None:
    book = BindingBook()
    book.register(_approval())
    bound = book.start(_request(), now=T0, current_epoch=7, run_recovering=False).binding
    allocation_for(book, bound, alloc_id="alloc-1", month=DEC)
    forged = replace(bound, run_id="run-forged")
    with pytest.raises(SpendRefusedError) as exc:
        allocation_for(book, forged, alloc_id="alloc-1", month=DEC)
    assert _reason(exc) == "NOT_BOUND"


# ------------------------------------------------------------------ 4. the store's answers


def test_a_duplicate_record_with_a_bad_signature_is_not_taken() -> None:
    # Q07 G02-6 (i): the store answers DUPLICATE with a copy whose signature is zeroed.
    store = _ScriptedStore()
    ledger, _ = _ledger(store)
    _open(ledger, amount=1000, cap=1000)

    def zeroed(entry: SignedEntry) -> AppendResult:
        bad = entry.model_copy(update={"signature": Signature(key_id=P1_KEY_ID, value="0" * 64)})
        return AppendResult(AppendStatus.DUPLICATE, store.head_seq, bad)

    store.answer = zeroed
    with pytest.raises(SpendStoreError) as exc:
        _alloc(ledger, 1, 10)
    assert _reason(exc) == "DUPLICATE_NOT_VERIFIED"
    assert ledger.state().allocation("alloc-1") is None


def test_a_duplicate_record_of_another_key_is_not_taken() -> None:
    store = _ScriptedStore()
    ledger, _ = _ledger(store)
    _open(ledger, amount=1000, cap=1000)
    envelope = store.entries[0]  # validly signed, but another record
    store.answer = lambda _e: AppendResult(AppendStatus.DUPLICATE, store.head_seq, envelope)
    with pytest.raises(SpendStoreError) as exc:
        _alloc(ledger, 1, 10)
    assert _reason(exc) == "DUPLICATE_NOT_VERIFIED"


class _BrokenStore(FakeSpendStore):
    def __init__(self) -> None:
        super().__init__()
        self.break_append = False
        self.break_read = False

    def append_conditional(self, entry: SignedEntry, expected_head_seq: int) -> AppendResult:
        if self.break_append:
            raise OSError("disk gone")
        return super().append_conditional(entry, expected_head_seq)

    def read(self, from_seq: int) -> tuple[SignedEntry, ...]:
        if self.break_read:
            raise OSError("disk gone")
        return super().read(from_seq)


def test_an_unexpected_append_error_is_a_store_error() -> None:
    store = _BrokenStore()
    ledger, _ = _ledger(store)
    _open(ledger, amount=1000, cap=1000)
    store.break_append = True
    with pytest.raises(SpendStoreError) as exc:
        _alloc(ledger, 1, 10)
    assert _reason(exc) == "STORE_ERROR"
    assert isinstance(exc.value.__cause__, OSError)


def test_an_unexpected_read_error_is_a_store_error() -> None:
    store = _BrokenStore()
    ledger, _ = _ledger(store)
    store.break_read = True
    with pytest.raises(SpendStoreError) as exc:
        ledger.state()
    assert _reason(exc) == "UNAVAILABLE"
    assert isinstance(exc.value.__cause__, OSError)


# ------------------------------------------------------------------ 5. the epoch floor


def test_register_refuses_an_approval_older_than_the_epoch_floor() -> None:
    book = BindingBook()
    book.advance_epoch(5)
    with pytest.raises(SpendRefusedError) as exc:
        book.register(_approval(epoch=3))
    assert _reason(exc) == "EPOCH_STALE"
    assert book.approval("appr-1") is None
    book.register(_approval(epoch=5))


def test_start_and_retry_refuse_a_current_epoch_below_the_floor() -> None:
    book = BindingBook()
    book.register(_approval(epoch=3))
    book.start(_request(epoch=3), now=T0, current_epoch=3, run_recovering=False)
    book.advance_epoch(5)
    with pytest.raises(SpendRefusedError) as exc:
        book.start(_request(epoch=3), now=T0, current_epoch=3, run_recovering=True)
    assert _reason(exc) == "EPOCH_BELOW_FLOOR"
    with pytest.raises(SpendRefusedError) as exc:
        book.retry("run-1", now=T0, current_epoch=3)
    assert _reason(exc) == "EPOCH_BELOW_FLOOR"


# ------------------------------------------------------------------ 6. the key follows the body


def test_fold_refuses_a_signed_record_whose_key_does_not_follow_its_body() -> None:
    # Q07 G02-2: the key holder signs ALLOCATE x1 under the key alloc:other.
    ledger, store = _ledger()
    _open(ledger, amount=1000, cap=1000)
    head = store.entries[-1]
    body = Allocate(
        alloc_id="x1", run_plan_id="p-x", run_id="r-x", env_id="env-a", month=DEC, amount_max=10
    )
    seq, prev = head.seq + 1, entry_hash(head)
    sig = _p1().sign(message_bytes(seq=seq, prev_hash=prev, key="alloc:other", body=body))
    forged = SignedEntry.model_construct(
        seq=seq, prev_hash=prev, idempotency_key="alloc:other", body=body, signature=sig
    )
    store.raw_append(forged)
    with pytest.raises(SpendIntegrityError) as exc:
        fold(store.entries, _p1())
    assert exc.value.reason == "KEY_MISMATCH"


# ------------------------------------------------------------------ 7. the time zone table


def test_the_time_zone_table_is_named_with_its_version() -> None:
    version = tzdata_version()
    print(f"TZDATA {version}")  # recorded in the -s test log on purpose
    source, _, number = version.partition(" ")
    assert source.startswith(("system:", "package:"))
    assert number
