"""pre-3a G06d: the fixes of Q09's low findings on G06b (designer decisions 1-3).

1. The owner's ``MONTH_RESUME`` signature covers the ledger's id: a signature for one
   ledger does not lift the stop of another ledger, even one with the same records.
2. When a ``CHARGE`` (or a hold, or a settle) is stored but the month stop it owes
   cannot be written, the answer says so (``SpendStopPendingError``,
   ``CHARGED_STOP_PENDING``); it is not a ``SpendStoreError`` (nothing to write again).
   The owed stop is written later by ``write_owed_stops``, by calling the same charge
   again, by the next write that owes stops, or by ``resume_month``.
3. Tests for Q09's surviving mutants Z5, Z6, Z9 and Z10.

The designer's later decisions, added to G06d:

4. The holds of one allocation sum to at most its ``amount_max`` (G06c point 2).
5. The send gate's stop takes the write lock and returns an ack, as revocation does
   (G06 point 1).
6. An exception inside ``_apply`` while folding is a ``SpendIntegrityError`` (G06b
   point 6).
7. P3 counts reads and appends apart; P1 keeps the records it read and asks only for
   those after them (G07 point 3).
8. A test that the two copies of the admin messages are the same (G07 point 6).
"""

from __future__ import annotations

import json
import os
import threading
import typing
from typing import Any

import pytest

import agent_core.spend.errors as spend_errors
from agent_core.spend import admin_client
from agent_core.spend.admin_client import LedgerAdminStore
from agent_core.spend.chain import GENESIS_HASH, entry_hash, month_resume_message, seal
from agent_core.spend.errors import (
    SpendIntegrityError,
    SpendLedgerError,
    SpendRefusedError,
    SpendStoreError,
)
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.state import SpendLedgerState, fold
from agent_core.spend.store import AppendStatus, StoreReadError
from agent_core.spend.types import (
    AnyBody,
    Charge,
    EnvelopeOpen,
    HoldNextMonth,
    HoldSettle,
    MonthResume,
    MonthStop,
    SignedEntry,
)
from agent_core_egress import ledger_admin
from agent_core_egress.gate import Ack, AttemptState, Dispatch, Receipt, ReceiptState, SendGate
from agent_core_egress.ledger_admin import BackendReadError, LedgerAdminService, PeerCred
from pre3a_support.admin_fakes import FakeAudit, FakeBackend, SocketPairLink
from pre3a_support.egress_fakes import FakeClock, FakePepInstances, FakeTransport
from pre3a_support.gate_requests import KEY, SEALED, registry
from pre3a_support.spend_fakes import FakeSpendStore, applied_restart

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
    ledger = SpendLedger(
        store=store,
        signer=_p1(),
        owner_verifier=_owner(),
        ledger_id=ledger_id,
        start=LedgerStart.first(),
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
        SpendLedger(
            store=FakeSpendStore(), signer=_p1(), owner_verifier=_owner(), start=LedgerStart.first()
        )
    with pytest.raises(ValueError, match="LEDGER_ID_REQUIRED"):
        fold((), _p1(), owner_verifier=_owner())


@pytest.mark.parametrize("bad", ["", "-x", "a b", "x" * 129, 7])
def test_a_ledger_id_of_a_bad_shape_is_refused(bad: Any) -> None:
    with pytest.raises(ValueError, match="BAD_LEDGER_ID"):
        SpendLedger(
            store=FakeSpendStore(),
            signer=_p1(),
            owner_verifier=_owner(),
            ledger_id=bad,
            start=LedgerStart.first(),
        )
    with pytest.raises(ValueError, match="BAD_LEDGER_ID"):
        fold((), _p1(), owner_verifier=_owner(), ledger_id=bad)


def test_the_ledger_reads_its_id() -> None:
    ledger, _ = _ledger(ledger_id=LEDGER_B)
    assert ledger.ledger_id == LEDGER_B
    assert (
        SpendLedger(store=FakeSpendStore(), signer=_p1(), start=LedgerStart.first()).ledger_id
        is None
    )


def test_a_ledger_without_an_id_cannot_resume() -> None:
    no_owner = SpendLedger(store=FakeSpendStore(), signer=_p1(), start=LedgerStart.first())
    _overrun(no_owner)
    (stop,) = _stops(no_owner._store)  # type: ignore[arg-type]
    with pytest.raises(SpendRefusedError) as exc:
        no_owner.resume_month(
            month=DEC, stop_no=1, stop_hash=entry_hash(stop), owner_signature=_sign(stop, LEDGER_A)
        )
    assert _reason(exc) == "OWNER_UNVERIFIABLE"


def test_a_ledger_with_an_id_but_no_owner_verifier_cannot_resume() -> None:
    ledger = SpendLedger(
        store=FakeSpendStore(), signer=_p1(), ledger_id=LEDGER_A, start=LedgerStart.first()
    )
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
    # G18: the handle whose write failed gives no new spending at all until a restart
    with pytest.raises(SpendRefusedError) as exc2:
        _alloc(ledger, 2, 1)
    assert _reason(exc2) == "SPENDING_STOPPED"
    assert ledger.spending_stopped == "WRITE_FAILED"
    # a handle of the next start reads the same store: the owed stop stops the month
    again = SpendLedger(
        store=store,
        signer=_p1(),
        owner_verifier=_owner(),
        ledger_id=LEDGER_A,
        start=applied_restart(),
    )
    with pytest.raises(SpendRefusedError) as exc3:
        _alloc(again, 2, 1)
    assert _reason(exc3) == "MONTH_STOPPED"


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
    # As _overrun, with a second allocation for the hold: G06e counts an allocation's
    # charges in its holds, so the overrun allocation itself takes none.
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)
    _alloc(ledger, 2, 500)
    _charge(ledger, 1, "c1", 0, 600)
    (stop,) = _stops(store)
    # A hold that puts January over its cap, stored without its stop (a writer stopped).
    _plant(
        store,
        HoldNextMonth(hold_id="h1", alloc_id="alloc-2", month=JAN, call_id="call-1", amount=400),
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


# ------------------------------------------------------------------ 4. the sum of the holds

FEB = "2027-02"


def _hold(
    ledger: SpendLedger, n: int, amount: int, month: str = JAN, alloc: int = 1
) -> SignedEntry:
    return ledger.hold_next_month(
        hold_id=f"h{n}", alloc_id=f"alloc-{alloc}", month=month, call_id=f"call-{n}", amount=amount
    )


def _hold_ledger() -> tuple[SpendLedger, FakeSpendStore]:
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)
    return ledger, store


def test_the_holds_of_an_allocation_fit_its_amount_max_in_every_month() -> None:
    ledger, store = _hold_ledger()
    _hold(ledger, 1, 300, JAN)
    _hold(ledger, 2, 200, FEB)  # 500: equal to amount_max is inside
    before = len(store.entries)
    with pytest.raises(SpendRefusedError) as exc:
        _hold(ledger, 3, 1, FEB)
    assert _reason(exc) == "HOLDS_ABOVE_ALLOCATION"
    assert len(store.entries) == before
    assert ledger.state().hold("h3") is None


def test_a_settle_that_keeps_less_frees_room_for_new_holds() -> None:
    ledger, _ = _hold_ledger()
    _hold(ledger, 1, 300)
    _hold(ledger, 2, 200)
    ledger.settle_hold(hold_id="h1", settle_id="s1", kept=100)
    _hold(ledger, 3, 200)  # 100 + 200 + 200 = 500
    with pytest.raises(SpendRefusedError) as exc:
        _hold(ledger, 4, 1)
    assert _reason(exc) == "HOLDS_ABOVE_ALLOCATION"


def test_a_settle_above_its_hold_is_recorded_and_then_new_holds_are_refused() -> None:
    ledger, _ = _hold_ledger()
    _hold(ledger, 1, 400)
    ledger.settle_hold(hold_id="h1", settle_id="s1", kept=600)  # a fact: never refused
    hold = ledger.state().hold("h1")
    assert hold is not None
    assert hold.usage == 600
    with pytest.raises(SpendRefusedError) as exc:
        _hold(ledger, 2, 1)
    assert _reason(exc) == "HOLDS_ABOVE_ALLOCATION"


def test_the_holds_of_other_allocations_do_not_count() -> None:
    ledger, _ = _hold_ledger()
    _alloc(ledger, 2, 500)
    _hold(ledger, 1, 500, alloc=1)
    _hold(ledger, 2, 500, alloc=2)
    assert len(ledger.state().holds()) == 2


def test_fold_refuses_a_stored_hold_above_the_allocation() -> None:
    ledger, store = _hold_ledger()
    _hold(ledger, 1, 500)
    _plant(
        store,
        HoldNextMonth(hold_id="h2", alloc_id="alloc-1", month=FEB, call_id="call-2", amount=1),
    )
    with pytest.raises(SpendIntegrityError) as exc:
        fold(store.entries, _p1(), owner_verifier=_owner(), ledger_id=LEDGER_A)
    assert exc.value.reason == "RULE:HOLDS_ABOVE_ALLOCATION"


# ------------------------------------------------------------------ 5. the gate's stop


PEP = "pep-1"
DEST = "fake-model"
WAIT = 10.0  # a safety bound on event waits only; no test logic depends on time
AS = AttemptState


def _receipt(n: int) -> Receipt:
    return Receipt(
        request_hash=SEALED.request_hash,  # G12: the Receipt names its request
        destination_id=SEALED.request.destination_id,
        receipt_id=f"rcpt-{n}",
        permit_id=f"permit-{n}",
        attempt_id=f"att-{n}",
        pep_instance_id=PEP,
        revocation_gen=7,
        expires_mono=1100.0,
        approval_expires_mono=1200.0,
    )


def _gate(**kw: Any) -> tuple[SendGate, FakeTransport]:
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
        **kw,
    )
    gate.grant_lease(3.0)
    return gate, transport


def _partial(gate: SendGate, transport: FakeTransport, n: int) -> Dispatch:
    transport.write_scripts.append([3])
    gate.accept_receipt(_receipt(n))
    d = gate.begin(f"rcpt-{n}", SEALED)
    assert d.step() is False
    assert d.bytes_sent == 3
    return d


def test_stop_waits_for_a_send_inside_the_gate_and_nothing_starts_after_the_ack() -> None:
    writer_waiting = threading.Event()
    gate, transport = _gate(on_write_wait=writer_waiting.set)
    gate.accept_receipt(_receipt(1))
    gate.accept_receipt(_receipt(2))
    acked = threading.Event()
    acks: list[Ack] = []
    observed: list[bool] = []

    def stop() -> None:
        acks.append(gate.stop())
        acked.set()

    def inside_open(_dest: str) -> None:
        if transport.context == "att-1":
            threading.Thread(target=stop).start()
            assert writer_waiting.wait(WAIT)
            observed.append(acked.is_set())

    transport.on_open = inside_open
    transport.context = "att-1"
    d1 = gate.begin("rcpt-1", SEALED)
    assert acked.wait(WAIT)
    assert observed == [False]  # the stop waited for the send inside the gate
    assert acks[0].started_before == ("att-1",)
    assert (d1.state, d1.reason) == (AS.FAILED_DEFINITE, "STOPPED")
    events_at_ack = len(transport.events)
    assert d1.step() is True
    transport.context = "att-2"
    d2 = gate.begin("rcpt-2", SEALED)
    assert (d2.state, d2.reason) == (AS.ABORTED_BEFORE_DISPATCH, "STOPPED")
    assert gate.receipt_state("rcpt-2") is ReceiptState.NOT_DISPATCHED
    assert len(transport.events) == events_at_ack
    assert transport.writes_after_close == 0


def test_stop_closes_the_unfinished_writes_and_acks_every_started_attempt() -> None:
    gate, transport = _gate()
    gate.accept_receipt(_receipt(1))
    done = gate.send("rcpt-1", SEALED)
    assert done.written
    d2 = _partial(gate, transport, 2)
    ack = gate.stop()
    assert ack == Ack(revocation_gen=7, started_before=("att-1", "att-2"), close_failed=())
    assert (d2.state, d2.reason) == (AS.OUTCOME_UNKNOWN, "STOPPED")
    assert transport.connections[1].closed
    assert not transport.connections[0].closed  # a written request is left to receive
    assert done.state is AS.REQUEST_SENT_POSSIBLY
    assert d2.step() is True
    assert transport.writes_after_close == 0


def test_stop_lists_a_connection_that_did_not_close() -> None:
    gate, transport = _gate()
    _partial(gate, transport, 1)

    def fail_close(_conn: Any) -> None:
        raise OSError("close failed")

    transport.on_close = fail_close
    ack = gate.stop()
    assert ack.close_failed == ("att-1",)


def test_a_stopped_gate_sends_again_only_after_resume() -> None:
    gate, _ = _gate()
    assert gate.stop() == Ack(revocation_gen=7, started_before=(), close_failed=())
    gate.accept_receipt(_receipt(1))
    d1 = gate.begin("rcpt-1", SEALED)
    assert (d1.state, d1.reason) == (AS.ABORTED_BEFORE_DISPATCH, "STOPPED")
    gate.resume()
    gate.accept_receipt(_receipt(2))
    assert gate.send("rcpt-2", SEALED).written
    assert not hasattr(gate, "set_stopped")


# ------------------------------------------------------------------ 6. exceptions of _apply in fold


def _charged_store() -> FakeSpendStore:
    ledger, store = _ledger()
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)
    _charge(ledger, 1, "c1", 100, 0)
    return store


def test_a_refusal_inside_apply_is_an_integrity_error(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _charged_store()

    def overflow(*_args: Any) -> None:
        raise SpendRefusedError("AMOUNT_OVERFLOW")

    monkeypatch.setattr(SpendLedgerState, "_owe_stop", overflow)
    with pytest.raises(SpendIntegrityError) as exc:
        fold(store.entries, _p1())
    assert exc.value.reason == "RULE:AMOUNT_OVERFLOW"
    assert exc.value.seq == 3
    assert isinstance(exc.value.__cause__, SpendRefusedError)


def test_any_other_exception_inside_apply_is_an_integrity_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _charged_store()

    def broken(*_args: Any) -> None:
        raise KeyError("alloc-1")

    monkeypatch.setattr(SpendLedgerState, "_owe_stop", broken)
    with pytest.raises(SpendIntegrityError) as exc:
        fold(store.entries, _p1())
    assert exc.value.reason == "APPLY_ERROR"
    assert exc.value.seq == 3
    assert isinstance(exc.value.__cause__, KeyError)


# ------------------------------------------------------------------ 7. the admin channel's counts


class _AdminRig:
    def __init__(self) -> None:
        self.backend = FakeBackend()
        self.service = LedgerAdminService(
            backend=self.backend,
            audit=FakeAudit(),
            clock=FakeClock(),
            p1_uid=P1_UID,
            is_stopped=lambda: False,
        )
        self.link = SocketPairLink(self.service)
        self.client = LedgerAdminStore(self.link)

    @property
    def store(self) -> FakeSpendStore:
        return self.backend.store

    def ask(self, request: bytes, *, uid: int = -1) -> dict[str, Any]:
        peer = PeerCred(pid=4242, uid=P1_UID if uid == -1 else uid, gid=100)
        decoded: dict[str, Any] = json.loads(self.service.handle(peer, request))
        return decoded

    def reads_from(self) -> list[int]:
        return [n for op, n in self.backend.calls if op == "read"]


P1_UID = os.getuid()
ADMIN_PROTO = "agent-core/v1/ledger-admin"


def _enc(obj: dict[str, Any]) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def _read_req(from_seq: int = 1) -> bytes:
    return _enc({"proto": ADMIN_PROTO, "op": "LEDGER_READ", "from_seq": from_seq})


def _entries(n: int) -> list[SignedEntry]:
    out: list[SignedEntry] = []
    prev = GENESIS_HASH
    for i in range(1, n + 1):
        body = EnvelopeOpen(
            envelope_id=f"env-{i}", env_id=f"e-{i}", month=DEC, amount=10, monthly_cap=100
        )
        e = seal(seq=i, prev_hash=prev, body=body, signer=_p1())
        out.append(e)
        prev = entry_hash(e)
    return out


def _append_req(entry: SignedEntry) -> bytes:
    return _enc(
        {
            "proto": ADMIN_PROTO,
            "op": "LEDGER_APPEND_CONDITIONAL",
            "entry": entry.model_dump(mode="json"),
            "expected_head_seq": entry.seq - 1,
            "idempotency_key": entry.idempotency_key,
        }
    )


def _refusal(answer: dict[str, Any]) -> str | None:
    return answer.get("reason") if answer["answer"] == "REFUSED" else None


def test_the_count_limits_are_provisional_and_apart() -> None:
    assert ledger_admin.READ_RATE_LIMIT == 60
    assert ledger_admin.APPEND_RATE_LIMIT == 60
    assert ledger_admin.RATE_WINDOW_S == 3600.0
    assert not hasattr(ledger_admin, "RATE_LIMIT")


def test_reads_do_not_use_the_count_of_appends() -> None:
    rig = _AdminRig()
    for _ in range(60):
        assert rig.ask(_read_req())["answer"] == "READ_RESULT"
    assert _refusal(rig.ask(_read_req())) == "RATE_LIMITED"
    (entry,) = _entries(1)
    answer = rig.ask(_append_req(entry))
    assert (answer["answer"], answer["status"]) == ("APPEND_RESULT", "APPENDED")


def test_appends_do_not_use_the_count_of_reads() -> None:
    rig = _AdminRig()
    (entry,) = _entries(1)
    for _ in range(60):
        assert rig.ask(_append_req(entry))["answer"] == "APPEND_RESULT"
    calls = len(rig.backend.calls)
    assert _refusal(rig.ask(_append_req(entry))) == "RATE_LIMITED"
    assert len(rig.backend.calls) == calls
    assert rig.ask(_read_req())["answer"] == "READ_RESULT"


@pytest.mark.parametrize(
    "bad", [b"not json", b"x" * (64 * 1024 + 1)], ids=["malformed", "too-large"]
)
def test_a_request_of_unknown_op_counts_as_an_append(bad: bytes) -> None:
    rig = _AdminRig()
    for _ in range(60):
        assert _refusal(rig.ask(bad)) in ("BAD_REQUEST", "TOO_LARGE")
    assert _refusal(rig.ask(bad)) == "RATE_LIMITED"
    (entry,) = _entries(1)
    assert _refusal(rig.ask(_append_req(entry))) == "RATE_LIMITED"
    assert rig.ask(_read_req())["answer"] == "READ_RESULT"


def test_requests_of_other_peers_are_not_counted_on_either_side() -> None:
    rig = _AdminRig()
    (entry,) = _entries(1)
    for _ in range(70):
        assert _refusal(rig.ask(_read_req(), uid=P1_UID + 1)) == "PEER_NOT_P1"
        assert _refusal(rig.ask(_append_req(entry), uid=P1_UID + 1)) == "PEER_NOT_P1"
    assert rig.ask(_read_req())["answer"] == "READ_RESULT"
    assert rig.ask(_append_req(entry))["answer"] == "APPEND_RESULT"


# ------------------------------------------------------------------ 8. P1 keeps what it read


def test_the_client_keeps_nothing_and_p1_reads_on_from_its_mark() -> None:
    # G06e (Q12 2.2): the client keeps nothing; P1's ledger keeps what it verified and
    # reads on from its mark (in G06d the client kept the records it read).
    rig = _AdminRig()
    entries = _entries(5)
    for e in entries[:3]:
        rig.store.raw_append(e)
    assert rig.client.read(1) == tuple(entries[:3])
    assert rig.client.read(2) == tuple(entries[1:3])
    ledger = SpendLedger(store=rig.client, signer=_p1(), start=LedgerStart.first())
    assert ledger.state().head_seq == 3
    for e in entries[3:]:
        rig.store.raw_append(e)
    assert ledger.state().head_seq == 5
    assert ledger.state().head_seq == 5
    assert rig.reads_from() == [1, 2, 1, 3, 5]


def test_a_ledger_over_the_channel_reads_from_its_head() -> None:
    rig = _AdminRig()
    ledger = SpendLedger(store=rig.client, signer=_p1(), start=LedgerStart.first())
    _open(ledger, amount=10_000, cap=10_000)
    _alloc(ledger, 1, 500)
    reads = rig.reads_from()
    appended = [n for op, n in rig.backend.calls if op == "append"]
    assert appended == [0, 1]
    # Every read asks only for what follows the records P1 already holds.
    assert reads[0] == 1
    assert all(n in (1, 2, 3) for n in reads)
    assert reads == sorted(reads)
    # P1 held record 1 when it appended record 2, so the next read asks from 1, then 2
    # (G06e: from the mark, its own record again first; in G06d from 2, then 3).
    assert ledger.state().head_seq == 2
    assert rig.reads_from()[-1] == 1
    assert ledger.state().head_seq == 2
    assert rig.reads_from()[-1] == 2


def test_a_read_that_fails_part_way_hands_over_the_pages_before() -> None:
    # G06d (Q10 1): the pages received before the failure are kept; the next read goes on
    # from them (it was "keeps nothing" before Q10).
    rig = _AdminRig()
    entries = _entries(300)
    for e in entries:
        rig.store.raw_append(e)

    def fail() -> None:
        raise BackendReadError("injected")

    rig.backend.read_hooks.extend([lambda: None, fail])
    with pytest.raises(StoreReadError) as exc:
        rig.client.read(1)
    # G06e: the client gives them (``partial``) and keeps nothing; the ledger keeps them.
    assert exc.value.partial == tuple(entries[:256])
    assert rig.client.read(1) == tuple(entries)
    assert rig.reads_from() == [1, 257, 1, 257]


# ------------------------------------------------------------------ 9. the two message copies


def test_the_two_copies_of_the_message_definitions_are_the_same() -> None:
    for name in (
        "PROTO",
        "APPEND",
        "READ",
        "APPEND_FIELDS",
        "READ_FIELDS",
        "ANSWERS",
        "APPEND_RESULT_FIELDS",
        "READ_RESULT_FIELDS",
        "APPEND_STATUSES",
        "MAX_REQUEST_BYTES",
        "MAX_ANSWER_BYTES",
    ):
        assert getattr(admin_client, name) == getattr(ledger_admin, name), name
    assert frozenset(s.value for s in AppendStatus) == ledger_admin.APPEND_STATUSES
    kinds = {model.model_fields["kind"].default for model in typing.get_args(AnyBody)}
    assert kinds == set(ledger_admin.ENTRY_KINDS)


def test_p3s_answers_have_the_fields_of_the_definitions() -> None:
    rig = _AdminRig()
    (entry,) = _entries(1)
    assert set(rig.ask(_append_req(entry))) == ledger_admin.APPEND_RESULT_FIELDS
    assert set(rig.ask(_read_req())) == ledger_admin.READ_RESULT_FIELDS
    refused = rig.ask(_read_req(), uid=P1_UID + 1)
    assert refused["answer"] in ledger_admin.ANSWERS
    request = json.loads(_append_req(entry))
    assert set(request) == admin_client.APPEND_FIELDS
    assert set(json.loads(_read_req())) == admin_client.READ_FIELDS
