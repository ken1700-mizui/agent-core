"""pre-3a G06d (part 4): a hold into a stopped month is not sent.

The owner's decision on docs/reviews/G06D_Q09_FIXES.md ch. 9 point 3, with its scope:
``hold_next_month`` answers with a value only when the call may be sent. A hold whose
month stop could not be written (``HELD_STOP_PENDING``) is not sent; a hold whose month
is stopped (a written stop or an owed one, whatever its cause, before or after the
hold) is written but answered with ``SpendHoldNotSendableError("HOLD_MONTH_STOPPED")``.
Calling it again gives the same answer while the month is stopped.
docs/reviews/G06D_HOLD_SEND.md.
"""

from __future__ import annotations

from typing import Any

import pytest

from agent_core.spend.chain import entry_hash, month_resume_message
from agent_core.spend.errors import (
    SpendHoldNotSendableError,
    SpendLedgerError,
    SpendRefusedError,
    SpendStopPendingError,
    SpendStoreError,
)
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.types import HoldNextMonth, MonthStop, SignedEntry
from pre3a_support.spend_fakes import FakeSpendStore, applied_restart

DEC = "2026-12"
JAN = "2027-01"
LEDGER_ID = "ledger-a"


def _owner() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"o" * 32, key_id="owner-1")


def _ledger() -> tuple[SpendLedger, FakeSpendStore]:
    store = FakeSpendStore()
    ledger = SpendLedger(
        store=store,
        signer=HmacSha256Signer(key=b"k" * 32, key_id="spend-test-1"),
        owner_verifier=_owner(),
        ledger_id=LEDGER_ID,
        start=LedgerStart.first(),
    )
    return ledger, store


def _ok(store: FakeSpendStore) -> None:
    """A fault slot that lets the append through."""
    del store


def _open(ledger: SpendLedger, month: str, *, amount: int, cap: int, env: str = "a") -> None:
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


def _hold(ledger: SpendLedger, amount: int, *, n: int = 1, call: str = "call-1") -> SignedEntry:
    return ledger.hold_next_month(
        hold_id=f"h-{n}-{call}", alloc_id=f"alloc-{n}", month=JAN, call_id=call, amount=amount
    )


def _holds(store: FakeSpendStore) -> list[SignedEntry]:
    return [e for e in store.entries if isinstance(e.body, HoldNextMonth)]


def _stops(store: FakeSpendStore, month: str = JAN) -> list[SignedEntry]:
    return [e for e in store.entries if isinstance(e.body, MonthStop) and e.body.month == month]


def _resume(ledger: SpendLedger, stop: SignedEntry) -> SignedEntry:
    assert isinstance(stop.body, MonthStop)
    signature = _owner().sign(
        month_resume_message(
            ledger_id=LEDGER_ID,
            month=stop.body.month,
            stop_no=stop.body.stop_no,
            stop_hash=entry_hash(stop),
        )
    )
    return ledger.resume_month(
        month=stop.body.month,
        stop_no=stop.body.stop_no,
        stop_hash=entry_hash(stop),
        owner_signature=signature,
    )


def _not_sendable(call: Any) -> SpendHoldNotSendableError:
    with pytest.raises(SpendHoldNotSendableError) as exc:
        call()
    assert exc.value.reason == "HOLD_MONTH_STOPPED"
    assert exc.value.month == JAN
    return exc.value


def _base(jan_cap: int = 300) -> tuple[SpendLedger, FakeSpendStore]:
    ledger, store = _ledger()
    _open(ledger, DEC, amount=10_000, cap=10_000)
    _open(ledger, JAN, amount=jan_cap, cap=jan_cap)
    _alloc(ledger, 1, 500)
    return ledger, store


# ------------------------------------------------------------------ the decision itself


def test_held_stop_pending_is_not_sent_and_a_later_call_again_is_not_sent_either() -> None:
    ledger, store = _base()
    store.append_faults.extend([_ok, "fail"])  # the hold is stored, its stop is not
    with pytest.raises(SpendStopPendingError) as exc:
        _hold(ledger, 400)
    assert exc.value.reason == "HELD_STOP_PENDING"
    hold = exc.value.entry
    assert _stops(store) == []
    ledger.write_owed_stops()
    assert len(_stops(store)) == 1
    # G18: the handle whose write failed refuses the same call again outright (no send)
    with pytest.raises(SpendRefusedError) as stopped:
        _hold(ledger, 400)
    assert stopped.value.reason == "SPENDING_STOPPED"
    # The caller lost the answer and calls again on the next start's handle: still no
    # value, so no send.
    again = SpendLedger(
        store=store,
        signer=HmacSha256Signer(key=b"k" * 32, key_id="spend-test-1"),
        owner_verifier=_owner(),
        ledger_id=LEDGER_ID,
        start=applied_restart(),
    )
    err = _not_sendable(lambda: _hold(again, 400))
    assert err.entry == hold
    assert _holds(store) == [hold]


def test_a_hold_that_puts_its_month_over_the_cap_is_written_and_not_sent() -> None:
    ledger, store = _base()
    err = _not_sendable(lambda: _hold(ledger, 400))
    (hold,) = _holds(store)
    assert err.entry == hold
    assert isinstance(err.entry.body, HoldNextMonth)
    assert err.entry.body.hold_id == "h-1-call-1"
    assert ledger.state().hold("h-1-call-1") is not None
    (stop,) = _stops(store)
    assert isinstance(stop.body, MonthStop)
    assert (stop.body.reason, stop.body.cause_seq) == ("OVER_MONTH_CAP", hold.seq)
    # The same call again: the same answer, nothing more written.
    again = _not_sendable(lambda: _hold(ledger, 400))
    assert again.entry == hold
    assert _holds(store) == [hold]
    assert len(_stops(store)) == 1


def test_a_hold_into_a_month_already_stopped_over_its_cap_is_not_sent() -> None:
    ledger, store = _base()
    _alloc(ledger, 2, 500)
    _not_sendable(lambda: _hold(ledger, 400))  # puts January over its cap
    err = _not_sendable(lambda: _hold(ledger, 10, n=2, call="call-2"))
    assert isinstance(err.entry.body, HoldNextMonth)
    assert err.entry.body.call_id == "call-2"
    assert len(_holds(store)) == 2
    assert len(_stops(store)) == 1


def test_a_hold_into_a_month_stopped_by_an_allocation_overrun_is_not_sent() -> None:
    ledger, store = _base(jan_cap=10_000)
    _alloc(ledger, 3, 100, month=JAN)
    ledger.charge(alloc_id="alloc-3", charge_id="c3", actual_confirmed=101, pending_unknown=0)
    (stop,) = _stops(store)
    assert isinstance(stop.body, MonthStop)
    assert stop.body.reason == "ALLOCATION_OVERRUN"
    state = ledger.state()
    cap = state.month_cap(JAN)
    assert cap is not None
    assert state.month_total(JAN) <= cap  # stopped, though not over its cap
    err = _not_sendable(lambda: _hold(ledger, 50))
    assert ledger.state().month_usage(JAN) == 151
    assert err.entry == _holds(store)[0]


def test_only_the_month_of_the_hold_is_looked_at() -> None:
    ledger, store = _base(jan_cap=10_000)
    # G06e: another allocation overruns (a hold now counts its own allocation's charges).
    _alloc(ledger, 2, 100)
    ledger.charge(alloc_id="alloc-2", charge_id="c1", actual_confirmed=101, pending_unknown=0)
    assert ledger.state().month_stopped(DEC)
    entry = _hold(ledger, 400)  # December is stopped, January is not: sent
    assert isinstance(entry.body, HoldNextMonth)
    assert not ledger.state().month_stopped(JAN)
    assert _stops(store) == []


def test_a_hold_inside_the_cap_is_answered_with_its_record() -> None:
    ledger, store = _base()
    entry = _hold(ledger, 300)  # exactly the cap
    assert _holds(store) == [entry]
    assert _stops(store) == []
    assert _hold(ledger, 300) == entry


def test_after_the_owners_resume_a_settled_call_is_not_answered_again() -> None:
    # G06f (Q14 3-1): a settled hold is not used again. In G06d this call was answered
    # with its record after the resume (it may be sent), though its hold counted 0.
    ledger, store = _base()
    _not_sendable(lambda: _hold(ledger, 400))
    ledger.settle_hold(hold_id="h-1-call-1", settle_id="s1", kept=0)
    (stop,) = _stops(store)
    _resume(ledger, stop)
    assert not ledger.state().month_stopped(JAN)
    with pytest.raises(SpendRefusedError) as exc:
        _hold(ledger, 400)
    assert exc.value.reason == "HOLD_SETTLED"


def test_the_new_error_is_its_own_kind() -> None:
    ledger, _ = _base()
    err = _not_sendable(lambda: _hold(ledger, 400))
    assert isinstance(err, SpendLedgerError)
    for other in (SpendRefusedError, SpendStopPendingError, SpendStoreError):
        assert not isinstance(err, other)
    assert "400" not in str(err)
    assert str(err) == f"HOLD_MONTH_STOPPED ({JAN})"


def test_a_hold_that_cannot_be_written_is_still_a_store_error() -> None:
    ledger, store = _base()
    store.append_faults.append("fail")
    with pytest.raises(SpendStoreError):
        _hold(ledger, 400)
    assert _holds(store) == []
