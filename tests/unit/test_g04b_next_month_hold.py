"""pre-3a G04b: the next-month hold in the Spend Ledger (G04 decision 3; E 39.3, E.Z37).

A call that may be billed to a later month is held there: the record points at its
ALLOCATE, counts toward that month's cap, and is counted when that month's envelope
is opened. It is a record of something that has happened, so no cap refuses it.
"""

from __future__ import annotations

import random

import pytest
from pydantic import ValidationError

from agent_core.spend.chain import entry_hash, seal
from agent_core.spend.errors import (
    SpendConflictError,
    SpendHoldNotSendableError,
    SpendIntegrityError,
    SpendRefusedError,
)
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.month import next_month_holds
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.state import fold
from agent_core.spend.types import (
    MAX_AMOUNT,
    Allocate,
    Charge,
    HoldNextMonth,
    HoldSettle,
    SignedEntry,
    idempotency_key,
)
from pre3a_support.spend_fakes import FakeSpendStore

DEC = "2026-12"
JAN = "2027-01"
FEB = "2027-02"


def _signer() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"k" * 32, key_id="spend-test-1")


def _ledger() -> tuple[SpendLedger, FakeSpendStore]:
    store = FakeSpendStore()
    return SpendLedger(store=store, signer=_signer(), start=LedgerStart.first()), store


def _open(ledger: SpendLedger, month: str, amount: int = 1000, cap: int = 1000) -> None:
    ledger.open_envelope(
        envelope_id=f"env-a-{month}", env_id="env-a", month=month, amount=amount, monthly_cap=cap
    )


def _alloc(ledger: SpendLedger, n: int, amount_max: int, month: str = DEC) -> None:
    ledger.allocate(
        alloc_id=f"alloc-{n}",
        run_plan_id=f"plan-{n}",
        run_id=f"run-{n}",
        env_id="env-a",
        month=month,
        amount_max=amount_max,
    )


def _hold(
    ledger: SpendLedger,
    hold_id: str,
    alloc: str,
    month: str,
    amount: int,
    call_id: str | None = None,
) -> SignedEntry:
    # G06c (P121 MEDIUM 1): a hold belongs to one call; by default each hold id is its
    # own call.
    return ledger.hold_next_month(
        hold_id=hold_id,
        alloc_id=alloc,
        month=month,
        call_id=call_id or f"call-{hold_id}",
        amount=amount,
    )


def _reason(exc: pytest.ExceptionInfo[SpendRefusedError]) -> str:
    return exc.value.reason


def _base() -> SpendLedger:
    ledger, _ = _ledger()
    _open(ledger, DEC)
    _alloc(ledger, 1, 300)
    return ledger


# ------------------------------------------------------------------ the records


def test_the_hold_records_are_strict_and_keyed_by_their_body() -> None:
    h = HoldNextMonth(hold_id="h-1", alloc_id="alloc-1", month=JAN, call_id="call-1", amount=10)
    s = HoldSettle(hold_id="h-1", settle_id="s-1", kept=0)
    assert idempotency_key(h) == "hold:alloc-1:2027-01:call-1"
    assert idempotency_key(s) == "hold_settle:s-1"
    for bad in (
        lambda: HoldNextMonth(
            hold_id="h-1", alloc_id="alloc-1", call_id="call-1", month="2027-13", amount=1
        ),
        lambda: HoldNextMonth(
            hold_id="h-1", alloc_id="alloc-1", call_id="call-1", month=JAN, amount=-1
        ),
        lambda: HoldNextMonth(
            hold_id="h-1", alloc_id="alloc-1", call_id="call-1", month=JAN, amount=True
        ),
        lambda: HoldSettle(hold_id="h-1", settle_id="s-1", kept=MAX_AMOUNT + 1),
        lambda: HoldNextMonth(hold_id="h-1", alloc_id="alloc-1", month=JAN, amount=1),  # type: ignore[call-arg]
    ):
        with pytest.raises(ValidationError):
            bad()


# ------------------------------------------------------------------ counting toward the later month


def test_a_hold_counts_toward_the_later_month_and_not_the_allocation_month() -> None:
    ledger = _base()
    _hold(ledger, "h-1", "alloc-1", JAN, 200)
    state = ledger.state()
    assert state.month_usage(DEC) == 300
    assert state.month_usage(JAN) == 200
    view = state.hold("h-1")
    assert view is not None
    assert (view.alloc_id, view.month, view.amount, view.usage, view.settled) == (
        "alloc-1",
        JAN,
        200,
        200,
        False,
    )


def test_a_hold_is_counted_when_the_later_month_envelope_is_opened() -> None:
    ledger = _base()
    _hold(ledger, "h-1", "alloc-1", JAN, 200)
    with pytest.raises(SpendRefusedError) as exc:
        _open(ledger, JAN, amount=801, cap=1000)
    assert _reason(exc) == "OVER_MONTH_CAP"
    _open(ledger, JAN, amount=800, cap=1000)


def test_a_hold_counts_toward_the_later_month_cap_for_allocations() -> None:
    ledger = _base()
    _open(ledger, JAN, amount=700, cap=1000)
    _hold(ledger, "h-1", "alloc-1", JAN, 300)
    _alloc(ledger, 2, 700, month=JAN)
    with pytest.raises(SpendRefusedError) as exc:
        _alloc(ledger, 3, 1, month=JAN)
    assert _reason(exc) == "OVER_MONTH_CAP"
    assert ledger.state().month_usage(JAN) == 1000


def test_a_hold_is_recorded_even_above_the_later_month_cap() -> None:
    ledger = _base()
    _open(ledger, JAN, amount=1000, cap=1000)
    _alloc(ledger, 2, 1000, month=JAN)
    _hold(ledger, "h-1", "alloc-1", JAN, 300)
    state = ledger.state()
    assert state.month_usage(JAN) == 1300
    with pytest.raises(SpendRefusedError):
        _alloc(ledger, 3, 0, month=JAN)


def test_a_hold_is_recorded_in_a_stopped_month() -> None:
    ledger = _base()
    _open(ledger, JAN, amount=500, cap=1000)
    _alloc(ledger, 2, 100, month=JAN)
    ledger.charge(alloc_id="alloc-2", charge_id="c2", actual_confirmed=101, pending_unknown=0)
    assert ledger.state().month_stopped(JAN)
    # G06d part 4: the hold is recorded and counted, but its call is not sent.
    with pytest.raises(SpendHoldNotSendableError):
        _hold(ledger, "h-1", "alloc-1", JAN, 50)
    assert ledger.state().month_usage(JAN) == 151


def test_a_hold_does_not_use_the_envelope_room() -> None:
    ledger = _base()
    _open(ledger, JAN, amount=500, cap=1000)
    _hold(ledger, "h-1", "alloc-1", JAN, 300)
    assert ledger.state().envelope_remaining(f"env-a-{JAN}") == 500
    _alloc(ledger, 2, 500, month=JAN)


# ------------------------------------------------------------------ the rules of a hold


def test_a_hold_needs_its_allocation() -> None:
    ledger = _base()
    with pytest.raises(SpendRefusedError) as exc:
        _hold(ledger, "h-1", "alloc-9", JAN, 1)
    assert _reason(exc) == "UNKNOWN_ALLOCATION"


@pytest.mark.parametrize("month", [DEC, "2026-11"])
def test_a_hold_is_for_a_later_month(month: str) -> None:
    ledger = _base()
    with pytest.raises(SpendRefusedError) as exc:
        _hold(ledger, "h-1", "alloc-1", month, 1)
    assert _reason(exc) == "HOLD_MONTH_NOT_LATER"


def test_a_hold_is_at_most_the_allocation() -> None:
    ledger = _base()
    with pytest.raises(SpendRefusedError) as exc:
        _hold(ledger, "h-1", "alloc-1", JAN, 301)
    assert _reason(exc) == "HOLD_ABOVE_ALLOCATION"
    _hold(ledger, "h-1", "alloc-1", JAN, 300)


def test_one_hold_per_allocation_month_and_call() -> None:
    # G06c (P121 MEDIUM 1): replaces "one hold per allocation and month". A second call
    # of the same allocation writes its own hold; the same call writes one.
    ledger = _base()
    _hold(ledger, "h-1", "alloc-1", JAN, 10, call_id="call-1")
    _hold(ledger, "h-2", "alloc-1", JAN, 10, call_id="call-2")
    assert ledger.state().month_usage(JAN) == 20
    with pytest.raises(SpendConflictError):
        _hold(ledger, "h-3", "alloc-1", JAN, 10, call_id="call-1")
    with pytest.raises(SpendRefusedError) as exc:
        _hold(ledger, "h-1", "alloc-1", FEB, 10, call_id="call-1")
    assert _reason(exc) == "HOLD_ID_EXISTS"
    _hold(ledger, "h-4", "alloc-1", FEB, 10, call_id="call-1")
    again = _hold(ledger, "h-1", "alloc-1", JAN, 10, call_id="call-1")
    assert again.body.hold_id == "h-1"  # type: ignore[union-attr]
    assert ledger.state().month_usage(JAN) == 20


def test_hold_sums_beyond_the_integer_bound_are_refused() -> None:
    ledger, _ = _ledger()
    _open(ledger, DEC, amount=MAX_AMOUNT, cap=MAX_AMOUNT)
    _alloc(ledger, 1, MAX_AMOUNT)
    _open(ledger, "2026-11", amount=MAX_AMOUNT, cap=MAX_AMOUNT)
    ledger.allocate(
        alloc_id="alloc-0",
        run_plan_id="plan-0",
        run_id="run-0",
        env_id="env-a",
        month="2026-11",
        amount_max=MAX_AMOUNT,
    )
    _hold(ledger, "h-1", "alloc-1", JAN, MAX_AMOUNT)
    with pytest.raises(SpendRefusedError) as exc:
        _hold(ledger, "h-0", "alloc-0", JAN, 1)
    assert _reason(exc) == "AMOUNT_OVERFLOW"


# ------------------------------------------------------------------ settling a hold


def test_settling_keeps_what_was_billed_to_the_later_month() -> None:
    ledger = _base()
    _hold(ledger, "h-1", "alloc-1", JAN, 200)
    _hold(ledger, "h-2", "alloc-1", FEB, 100)  # G06d: the holds sum to at most amount_max 300
    ledger.settle_hold(hold_id="h-1", settle_id="s-1", kept=0)
    ledger.settle_hold(hold_id="h-2", settle_id="s-2", kept=60)
    state = ledger.state()
    assert (state.month_usage(JAN), state.month_usage(FEB)) == (0, 60)
    view = state.hold("h-2")
    assert view is not None
    assert (view.settled, view.kept, view.usage) == (True, 60, 60)


def test_a_settled_amount_above_the_hold_counts_in_full() -> None:
    ledger = _base()
    _hold(ledger, "h-1", "alloc-1", JAN, 200)
    ledger.settle_hold(hold_id="h-1", settle_id="s-1", kept=250)
    assert ledger.state().month_usage(JAN) == 250


def test_a_hold_is_settled_once_and_must_exist() -> None:
    ledger = _base()
    with pytest.raises(SpendRefusedError) as exc:
        ledger.settle_hold(hold_id="h-9", settle_id="s-9", kept=0)
    assert _reason(exc) == "UNKNOWN_HOLD"
    _hold(ledger, "h-1", "alloc-1", JAN, 200)
    ledger.settle_hold(hold_id="h-1", settle_id="s-1", kept=10)
    with pytest.raises(SpendRefusedError) as exc:
        ledger.settle_hold(hold_id="h-1", settle_id="s-2", kept=0)
    assert _reason(exc) == "HOLD_SETTLED"
    assert ledger.state().month_usage(JAN) == 10


def test_until_settled_the_hold_is_not_released() -> None:
    ledger = _base()
    _hold(ledger, "h-1", "alloc-1", JAN, 200)
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=50, pending_unknown=0)
    ledger.release(alloc_id="alloc-1", release_id="r1", release_amount=250)
    assert ledger.state().month_usage(JAN) == 200


# ------------------------------------------------------------------ reading back (fold)


def test_a_signed_hold_that_breaks_the_rules_is_refused_on_read() -> None:
    ledger, store = _ledger()
    _open(ledger, DEC)
    _alloc(ledger, 1, 300)
    head = store.entries[-1]
    bad = HoldNextMonth(hold_id="h-x", alloc_id="alloc-1", month=DEC, call_id="c-x", amount=1)
    store.raw_append(seal(seq=3, prev_hash=entry_hash(head), body=bad, signer=_signer()))
    with pytest.raises(SpendIntegrityError) as exc:
        ledger.state()
    assert exc.value.reason == "RULE:HOLD_MONTH_NOT_LATER"


def test_holds_survive_a_fold_from_the_stored_records() -> None:
    ledger, store = _ledger()
    _open(ledger, DEC)
    _alloc(ledger, 1, 300)
    _hold(ledger, "h-1", "alloc-1", JAN, 120)
    again = fold(store.entries, _signer())
    assert again.month_usage(JAN) == 120
    assert [h.hold_id for h in again.holds()] == ["h-1"]


# ------------------------------------------------------------------ from G04's candidate months


def test_next_month_holds_cover_each_later_candidate_month() -> None:
    alloc = Allocate(
        alloc_id="alloc-1", run_plan_id="p", run_id="r", env_id="env-a", month=DEC, amount_max=300
    )
    holds = next_month_holds(alloc, call_id="call-7", months=(DEC, JAN, FEB), max_cost=90)
    assert [(h.alloc_id, h.month, h.amount) for h in holds] == [
        ("alloc-1", JAN, 90),
        ("alloc-1", FEB, 90),
    ]
    assert len({h.hold_id for h in holds}) == 2
    assert {h.call_id for h in holds} == {"call-7"}
    assert next_month_holds(alloc, call_id="call-7", months=(DEC,), max_cost=90) == ()
    again = next_month_holds(alloc, call_id="call-7", months=(DEC, JAN, FEB), max_cost=90)
    assert again == holds


def test_next_month_holds_go_into_the_ledger() -> None:
    ledger = _base()
    state = ledger.state()
    view = state.allocation("alloc-1")
    assert view is not None
    alloc = Allocate(
        alloc_id="alloc-1",
        run_plan_id=view.run_plan_id,
        run_id=view.run_id,
        env_id=view.env_id,
        month=view.month,
        amount_max=view.amount_max,
    )
    for h in next_month_holds(alloc, call_id="call-1", months=(DEC, JAN), max_cost=80):
        ledger.hold_next_month(
            hold_id=h.hold_id,
            alloc_id=h.alloc_id,
            month=h.month,
            call_id=h.call_id,
            amount=h.amount,
        )
    assert ledger.state().month_usage(JAN) == 80


# ------------------------------------------------------------------ random sequences


def _reference(entries: list[SignedEntry]) -> dict[str, int]:
    allocs: dict[str, list[int | str]] = {}
    holds: dict[str, list[int | str | bool]] = {}
    for e in entries:
        b = e.body
        if isinstance(b, Allocate):
            allocs[b.alloc_id] = [b.month, b.amount_max, 0, 0]
        elif isinstance(b, Charge):
            allocs[b.alloc_id][2] = b.actual_confirmed
            allocs[b.alloc_id][3] = b.pending_unknown
        elif isinstance(b, HoldNextMonth):
            holds[b.hold_id] = [b.month, b.amount]
        elif isinstance(b, HoldSettle):
            holds[b.hold_id][1] = b.kept
    out: dict[str, int] = {}
    for month, amax, act, pend in allocs.values():
        used = int(act) + int(pend)
        out[str(month)] = out.get(str(month), 0) + max(int(amax), used)
    for month, usage in holds.values():
        out[str(month)] = out.get(str(month), 0) + int(usage)
    return out


@pytest.mark.parametrize("seed", range(30))
def test_random_holds_keep_the_month_usage(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - a reproducible test sequence, not a secret
    ledger, store = _ledger()
    _open(ledger, DEC, amount=2000, cap=2000)
    for n in range(1, 6):
        _alloc(ledger, n, rng.randrange(0, 400))
    opened_jan = False
    for step in range(50):
        op = rng.choice(("hold", "hold", "settle", "open", "alloc", "charge"))
        try:
            if op == "hold":
                _hold(
                    ledger,
                    f"h{step}",
                    f"alloc-{rng.randrange(1, 6)}",
                    rng.choice((JAN, FEB)),
                    rng.randrange(0, 450),
                )
            elif op == "settle":
                ledger.settle_hold(
                    hold_id=f"h{rng.randrange(0, step + 1)}",
                    settle_id=f"s{step}",
                    kept=rng.randrange(0, 500),
                )
            elif op == "open" and not opened_jan:
                before = ledger.state().month_usage(JAN)
                amount = rng.randrange(0, 1500)
                _open(ledger, JAN, amount=amount, cap=1500)
                opened_jan = True
                assert before + amount <= 1500
            elif op == "alloc" and opened_jan:
                before = ledger.state().month_usage(JAN)
                amount = rng.randrange(0, 300)
                _alloc(ledger, 100 + step, amount, month=JAN)
                assert before + amount <= 1500
            elif op == "charge":
                n = rng.randrange(1, 6)
                v = ledger.state().allocation(f"alloc-{n}")
                assert v is not None
                ledger.charge(
                    alloc_id=f"alloc-{n}",
                    charge_id=f"c{step}",
                    actual_confirmed=v.actual_confirmed + rng.randrange(0, 50),
                    pending_unknown=rng.randrange(0, 50),
                )
        except SpendRefusedError:
            pass
        state = ledger.state()
        ref = _reference(store.entries)
        for month in (DEC, JAN, FEB):
            assert state.month_usage(month) == ref.get(month, 0)
