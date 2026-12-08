"""pre-3a G06d: the fixes of Q09's low findings on G06b (designer decisions 1-3).

1. The owner's ``MONTH_RESUME`` signature covers the ledger's id: a signature for one
   ledger does not lift the stop of another ledger, even one with the same records.
2. When a ``CHARGE`` (or a hold, or a settle) is stored but the month stop it owes
   cannot be written, the answer says so (``SpendStopPendingError``,
   ``CHARGED_STOP_PENDING``); it is not a ``SpendStoreError`` (nothing to write again).
   The owed stop is written later by ``write_owed_stops``, by calling the same charge
   again, by the next write that owes stops, or by ``resume_month``.
3. Tests for Q09's surviving mutants Z5, Z6, Z9 and Z10.
"""

from __future__ import annotations

from typing import Any

import pytest

import agent_core.spend.errors as spend_errors
from agent_core.spend.chain import entry_hash, month_resume_message, seal
from agent_core.spend.errors import (
    SpendIntegrityError,
    SpendLedgerError,
    SpendRefusedError,
    SpendStoreError,
)
from agent_core.spend.ledger import SpendLedger
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.state import fold
from agent_core.spend.types import (
    Charge,
    HoldNextMonth,
    HoldSettle,
    MonthResume,
    MonthStop,
    SignedEntry,
)
from pre3a_support.spend_fakes import FakeSpendStore

DEC = "2026-12"
JAN = "2027-01"
P1_KEY_ID = "spend-test-1"
OWNER_KEY_ID = "owner-1"
LEDGER_A = "ledger-a"
LEDGER_B = "ledger-b"


def _p1() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"k" * 32, key_id=P1_KEY_ID)


def _owner() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"o" * 32, key_id=OWNER_KEY_ID)


def _ledger(
    store: FakeSpendStore | None = None, *, ledger_id: str = LEDGER_A
) -> tuple[SpendLedger, FakeSpendStore]:
    store = store if store is not None else FakeSpendStore()
    ledger = SpendLedger(store=store, signer=_p1(), owner_verifier=_owner(), ledger_id=ledger_id)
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


def _resumes(store: FakeSpendStore) -> list[SignedEntry]:
    return [e for e in store.entries if isinstance(e.body, MonthResume)]


def _reason(exc: pytest.ExceptionInfo[Any]) -> str:
    return str(exc.value.reason)


def _sign(stop: SignedEntry, ledger_id: str) -> Any:
    assert isinstance(stop.body, MonthStop)
    return _owner().sign(
        month_resume_message(
            ledger_id=ledger_id,
            month=stop.body.month,
            stop_no=stop.body.stop_no,
            stop_hash=entry_hash(stop),
        )
    )


def _resume(ledger: SpendLedger, stop: SignedEntry, *, ledger_id: str | None = None) -> SignedEntry:
    assert isinstance(stop.body, MonthStop)
    lid = ledger.ledger_id if ledger_id is None else ledger_id
    assert lid is not None
    return ledger.resume_month(
        month=stop.body.month,
        stop_no=stop.body.stop_no,
        stop_hash=entry_hash(stop),
        owner_signature=_sign(stop, lid),
    )


def _plant(store: FakeSpendStore, body: Any, signer: HmacSha256Signer | None = None) -> None:
    head = store.entries[-1]
    store.raw_append(
        seal(seq=head.seq + 1, prev_hash=entry_hash(head), body=body, signer=signer or _p1())
    )


def _overrun(ledger: SpendLedger) -> None:
    """An allocation of 500 gets 600 pending: the month owes an ALLOCATION_OVERRUN stop.
    The month's total (600) fits its cap (10,000), so a resume is allowed."""
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)
    _charge(ledger, 1, "c1", 0, 600)


def _ok(_store: FakeSpendStore) -> None:
    """A queued append fault that lets the append go through."""


# ------------------------------------------------------------------ 1. the ledger's id


def _twin_ledgers() -> tuple[SpendLedger, FakeSpendStore, SpendLedger, FakeSpendStore]:
    a, store_a = _ledger(ledger_id=LEDGER_A)
    b, store_b = _ledger(ledger_id=LEDGER_B)
    for ledger in (a, b):
        _overrun(ledger)
    return a, store_a, b, store_b


def test_two_ledgers_with_the_same_records_have_the_same_stop() -> None:
    _, store_a, _, store_b = _twin_ledgers()
    assert store_a.entries == store_b.entries
    (stop_a,) = _stops(store_a)
    (stop_b,) = _stops(store_b)
    assert entry_hash(stop_a) == entry_hash(stop_b)


def test_a_resume_signature_lifts_only_the_stop_of_its_own_ledger() -> None:
    a, store_a, b, store_b = _twin_ledgers()
    (stop_a,) = _stops(store_a)
    (stop_b,) = _stops(store_b)
    sig_for_a = _sign(stop_a, LEDGER_A)
    with pytest.raises(SpendRefusedError) as exc:
        b.resume_month(
            month=DEC, stop_no=1, stop_hash=entry_hash(stop_b), owner_signature=sig_for_a
        )
    assert _reason(exc) == "OWNER_SIGNATURE"
    assert b.state().month_stopped(DEC)
    assert _resumes(store_b) == []
    with pytest.raises(SpendRefusedError) as exc2:
        _alloc(b, 2, 1)
    assert _reason(exc2) == "MONTH_STOPPED"
    # The same signature lifts the stop of the ledger it was made for.
    a.resume_month(month=DEC, stop_no=1, stop_hash=entry_hash(stop_a), owner_signature=sig_for_a)
    assert not a.state().month_stopped(DEC)
    _alloc(a, 2, 1)
    # And B's own signature lifts B's stop.
    _resume(b, stop_b)
    assert not b.state().month_stopped(DEC)


def test_a_resume_record_of_one_ledger_is_not_trusted_in_another() -> None:
    a, store_a, _, store_b = _twin_ledgers()
    (stop_a,) = _stops(store_a)
    _resume(a, stop_a)
    # The P1-signed resume record of ledger A, planted in ledger B (same chain place).
    store_b.raw_append(store_a.entries[-1])
    assert store_a.entries == store_b.entries
    fold(store_a.entries, _p1(), owner_verifier=_owner(), ledger_id=LEDGER_A)
    with pytest.raises(SpendIntegrityError) as exc:
        fold(store_b.entries, _p1(), owner_verifier=_owner(), ledger_id=LEDGER_B)
    assert exc.value.reason == "RULE:LEDGER_MISMATCH"
    assert exc.value.seq == len(store_b.entries)


def test_a_resume_naming_another_ledger_with_its_signature_is_refused() -> None:
    _, store_a, _, store_b = _twin_ledgers()
    (stop_a,) = _stops(store_a)
    sig_for_a = _sign(stop_a, LEDGER_A)
    # B's id in the body, A's signature: the signature does not cover B.
    body = MonthResume(
        ledger_id=LEDGER_B,
        month=DEC,
        stop_no=1,
        stop_hash=entry_hash(stop_a),
        owner_signature=sig_for_a,
    )
    _plant(store_b, body)
    with pytest.raises(SpendIntegrityError) as exc:
        fold(store_b.entries, _p1(), owner_verifier=_owner(), ledger_id=LEDGER_B)
    assert exc.value.reason == "RULE:OWNER_SIGNATURE"


def test_the_resume_message_carries_the_ledger_id() -> None:
    one = month_resume_message(
        ledger_id=LEDGER_A, month=DEC, stop_no=1, stop_hash="sha256:" + "a" * 64
    )
    two = month_resume_message(
        ledger_id=LEDGER_B, month=DEC, stop_no=1, stop_hash="sha256:" + "a" * 64
    )
    assert one != two
    assert b'"ledger_id":"ledger-a"' in one


def test_an_owner_verifier_needs_the_ledger_id() -> None:
    with pytest.raises(ValueError, match="LEDGER_ID_REQUIRED"):
        SpendLedger(store=FakeSpendStore(), signer=_p1(), owner_verifier=_owner())
    with pytest.raises(ValueError, match="LEDGER_ID_REQUIRED"):
        fold((), _p1(), owner_verifier=_owner())


@pytest.mark.parametrize("bad", ["", "-x", "a b", "x" * 129, 7])
def test_a_ledger_id_of_a_bad_shape_is_refused(bad: Any) -> None:
    with pytest.raises(ValueError, match="BAD_LEDGER_ID"):
        SpendLedger(store=FakeSpendStore(), signer=_p1(), owner_verifier=_owner(), ledger_id=bad)
    with pytest.raises(ValueError, match="BAD_LEDGER_ID"):
        fold((), _p1(), owner_verifier=_owner(), ledger_id=bad)


def test_the_ledger_reads_its_id() -> None:
    ledger, _ = _ledger(ledger_id=LEDGER_B)
    assert ledger.ledger_id == LEDGER_B
    assert SpendLedger(store=FakeSpendStore(), signer=_p1()).ledger_id is None


def test_a_ledger_without_an_id_cannot_resume() -> None:
    no_owner = SpendLedger(store=FakeSpendStore(), signer=_p1())
    _overrun(no_owner)
    (stop,) = _stops(no_owner._store)  # type: ignore[arg-type]
    with pytest.raises(SpendRefusedError) as exc:
        no_owner.resume_month(
            month=DEC, stop_no=1, stop_hash=entry_hash(stop), owner_signature=_sign(stop, LEDGER_A)
        )
    assert _reason(exc) == "OWNER_UNVERIFIABLE"


def test_a_ledger_with_an_id_but_no_owner_verifier_cannot_resume() -> None:
    ledger = SpendLedger(store=FakeSpendStore(), signer=_p1(), ledger_id=LEDGER_A)
    _overrun(ledger)
    (stop,) = _stops(ledger._store)  # type: ignore[arg-type]
    with pytest.raises(SpendRefusedError) as exc:
        _resume(ledger, stop)
    assert _reason(exc) == "OWNER_UNVERIFIABLE"


# ------------------------------------------------------------------ 2. the stop left to write


def test_a_charge_whose_stop_cannot_be_written_says_charged_stop_pending() -> None:
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)
    store.append_faults.extend([_ok, "fail"])
    with pytest.raises(spend_errors.SpendStopPendingError) as exc:
        _charge(ledger, 1, "c1", 0, 600)
    err = exc.value
    assert err.reason == "CHARGED_STOP_PENDING"
    assert not isinstance(err, SpendStoreError)
    assert isinstance(err, SpendLedgerError)
    assert err.store_reason == "WRITE_FAILED"
    assert isinstance(err.__cause__, SpendStoreError)
    assert err.__cause__.reason == "WRITE_FAILED"
    # The CHARGE is stored; the answer carries its record.
    assert err.entry == store.entries[-1]
    assert isinstance(err.entry.body, Charge)
    assert err.entry.body.charge_id == "c1"
    assert ledger.state().entry_by_key("charge:c1") == err.entry
    # The stop is owed, not written, and already stops the month.
    assert _stops(store) == []
    state = ledger.state()
    assert state.month_stopped(DEC)
    assert [s.month for s in state.owed_stops()] == [DEC]
    with pytest.raises(SpendRefusedError) as exc2:
        _alloc(ledger, 2, 1)
    assert _reason(exc2) == "MONTH_STOPPED"


def test_a_stop_pending_names_a_failed_read_too() -> None:
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)

    def fail_next_read(s: FakeSpendStore) -> None:
        s.read_faults.append("fail")

    # The charge is appended; the read that looks for owed stops fails.
    store.append_faults.append(fail_next_read)
    with pytest.raises(spend_errors.SpendStopPendingError) as exc:
        _charge(ledger, 1, "c1", 0, 600)
    assert exc.value.reason == "CHARGED_STOP_PENDING"
    assert exc.value.store_reason == "UNAVAILABLE"
    assert ledger.state().entry_by_key("charge:c1") == exc.value.entry


def _charge_with_stop_pending() -> tuple[SpendLedger, FakeSpendStore, SignedEntry]:
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)
    store.append_faults.extend([_ok, "fail"])
    with pytest.raises(spend_errors.SpendStopPendingError) as exc:
        _charge(ledger, 1, "c1", 0, 600)
    return ledger, store, exc.value.entry


def _later_by_write_owed_stops(ledger: SpendLedger, store: FakeSpendStore) -> None:
    (written,) = ledger.write_owed_stops()
    assert written == _stops(store)[0]


def _later_by_the_same_charge(ledger: SpendLedger, store: FakeSpendStore) -> None:
    before = store.entries[-1]
    again = _charge(ledger, 1, "c1", 0, 600)
    assert again == before  # the same record: nothing written again
    assert [e for e in store.entries if isinstance(e.body, Charge)] == [again]


def _later_by_the_next_charge(ledger: SpendLedger, store: FakeSpendStore) -> None:
    c2 = _charge(ledger, 1, "c2", 0, 650)
    assert store.entries[-1].seq == c2.seq + 1  # the stop follows the next charge


def _later_by_resume_month(ledger: SpendLedger, store: FakeSpendStore) -> None:
    state = ledger.state()
    (owed,) = state.owed_stops()
    expected = seal(seq=state.head_seq + 1, prev_hash=state.head_hash, body=owed, signer=_p1())
    _resume(ledger, expected)
    assert store.entries[-2] == expected
    assert isinstance(store.entries[-1].body, MonthResume)
    assert not ledger.state().month_stopped(DEC)


@pytest.mark.parametrize(
    "later",
    [
        _later_by_write_owed_stops,
        _later_by_the_same_charge,
        _later_by_the_next_charge,
        _later_by_resume_month,
    ],
)
def test_the_pending_stop_is_written_later(later: Any) -> None:
    ledger, store, charge = _charge_with_stop_pending()
    assert _stops(store) == []
    later(ledger, store)
    (stop,) = _stops(store)
    assert isinstance(stop.body, MonthStop)
    assert (stop.body.stop_no, stop.body.reason, stop.body.cause_seq) == (
        1,
        "ALLOCATION_OVERRUN",
        charge.seq,
    )
    assert ledger.state().owed_stops() == ()


def test_a_hold_whose_stop_cannot_be_written_says_held_stop_pending() -> None:
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _open(ledger, JAN, amount=300, cap=300)
    _alloc(ledger, 1, 500)
    store.append_faults.extend([_ok, "fail"])
    with pytest.raises(spend_errors.SpendStopPendingError) as exc:
        ledger.hold_next_month(
            hold_id="h1", alloc_id="alloc-1", month=JAN, call_id="call-1", amount=400
        )
    assert exc.value.reason == "HELD_STOP_PENDING"
    assert exc.value.store_reason == "WRITE_FAILED"
    assert isinstance(exc.value.entry.body, HoldNextMonth)
    state = ledger.state()
    assert state.hold("h1") is not None
    assert state.month_stopped(JAN)
    assert _stops(store, JAN) == []
    (written,) = ledger.write_owed_stops()
    assert isinstance(written.body, MonthStop)
    assert (written.body.month, written.body.reason) == (JAN, "OVER_MONTH_CAP")


def test_a_settle_whose_stop_cannot_be_written_says_settled_stop_pending() -> None:
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _open(ledger, JAN, amount=500, cap=1000)
    _alloc(ledger, 1, 500)
    ledger.hold_next_month(
        hold_id="h1", alloc_id="alloc-1", month=JAN, call_id="call-1", amount=400
    )
    store.append_faults.extend([_ok, "fail"])
    with pytest.raises(spend_errors.SpendStopPendingError) as exc:
        ledger.settle_hold(hold_id="h1", settle_id="s1", kept=1200)
    assert exc.value.reason == "SETTLED_STOP_PENDING"
    assert isinstance(exc.value.entry.body, HoldSettle)
    assert ledger.state().month_stopped(JAN)
    assert _stops(store, JAN) == []


def test_a_broken_ledger_while_writing_the_stop_is_not_a_stop_pending() -> None:
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)
    stranger = HmacSha256Signer(key=b"x" * 32, key_id=P1_KEY_ID)

    def plant_a_forged_record(s: FakeSpendStore) -> None:
        body = Charge(alloc_id="alloc-1", charge_id="forged", actual_confirmed=0, pending_unknown=0)
        _plant(s, body, stranger)

    # The charge goes through; while the stop is appended another (forged) record lands.
    store.append_faults.extend([_ok, plant_a_forged_record])
    with pytest.raises(SpendIntegrityError) as exc:
        _charge(ledger, 1, "c1", 0, 600)
    assert exc.value.reason == "SIGNATURE"


# ------------------------------------------------------------------ 3. Q09's surviving mutants


def test_z5_a_stopped_month_owes_no_second_stop_while_its_overrun_grows() -> None:
    ledger, store = _ledger()
    _overrun(ledger)
    _charge(ledger, 1, "c2", 0, 900)  # the overrun grows while the month is stopped
    _charge(ledger, 1, "c3", 100, 900)
    (stop,) = _stops(store)
    assert stop.body.stop_no == 1  # type: ignore[union-attr]
    assert ledger.state().owed_stops() == ()
    _resume(ledger, stop)
    assert not ledger.state().month_stopped(DEC)
    _alloc(ledger, 2, 1)


def test_z6_z9_a_settle_over_the_month_cap_stops_the_month_and_records_it() -> None:
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _open(ledger, JAN, amount=500, cap=1000)
    _alloc(ledger, 1, 500)
    ledger.hold_next_month(
        hold_id="h1", alloc_id="alloc-1", month=JAN, call_id="call-1", amount=400
    )
    assert _stops(store, JAN) == []
    settle = ledger.settle_hold(hold_id="h1", settle_id="s1", kept=1200)
    (stop,) = _stops(store, JAN)
    assert isinstance(stop.body, MonthStop)
    assert (stop.body.stop_no, stop.body.reason, stop.body.cause_seq) == (
        1,
        "OVER_MONTH_CAP",
        settle.seq,
    )
    assert ledger.state().owed_stops() == ()
    with pytest.raises(SpendRefusedError) as exc:
        _open(ledger, JAN, amount=1, cap=1000, env="b")
    assert _reason(exc) == "MONTH_STOPPED"


def test_z6_a_settle_inside_the_cap_does_not_stop() -> None:
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _open(ledger, JAN, amount=500, cap=1000)
    _alloc(ledger, 1, 500)
    ledger.hold_next_month(
        hold_id="h1", alloc_id="alloc-1", month=JAN, call_id="call-1", amount=400
    )
    ledger.settle_hold(hold_id="h1", settle_id="s1", kept=1000)
    assert _stops(store, JAN) == []
    assert not ledger.state().month_stopped(JAN)


def test_z10_resume_month_first_writes_the_stops_owed_in_other_months() -> None:
    ledger, store = _ledger()
    _open(ledger, JAN, amount=300, cap=300)
    _overrun(ledger)
    (stop,) = _stops(store)
    # A hold that puts January over its cap, stored without its stop (a writer stopped).
    _plant(
        store,
        HoldNextMonth(hold_id="h1", alloc_id="alloc-1", month=JAN, call_id="call-1", amount=400),
    )
    assert _stops(store, JAN) == []
    resume = _resume(ledger, stop)
    (jan_stop,) = _stops(store, JAN)
    assert jan_stop.seq < resume.seq
    assert ledger.state().owed_stops() == ()


def test_z10_an_old_resume_again_writes_the_new_owed_stop_and_lifts_nothing() -> None:
    ledger, store = _ledger()
    _overrun(ledger)
    (stop,) = _stops(store)
    _resume(ledger, stop)
    # The overrun grows after the resume: a second stop is owed, stored without its record.
    _plant(
        store, Charge(alloc_id="alloc-1", charge_id="c2", actual_confirmed=0, pending_unknown=700)
    )
    assert len(_stops(store)) == 1
    _resume(ledger, stop)  # the owner's old resume, sent again
    stops = _stops(store)
    assert [s.body.stop_no for s in stops] == [1, 2]  # type: ignore[union-attr]
    assert len(_resumes(store)) == 1
    assert ledger.state().month_stopped(DEC)
