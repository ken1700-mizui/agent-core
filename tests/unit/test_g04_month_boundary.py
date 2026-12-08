"""pre-3a G04: the month boundary (E 39, AUDIT-02, E.Z44, E.Z11, E.Z37).

The budget time zone and the margin come from configuration (provisional values:
America/Winnipeg and 30 minutes). The clock is injected; nothing here reads the
real time.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from agent_core.spend.errors import SpendRefusedError
from agent_core.spend.month import (
    PROVISIONAL_BUDGET_MONTH,
    BudgetMonthConfig,
    CallExposure,
    CallGate,
    billing_months,
    budget_month,
    check_continuation,
    latest_call_start,
    next_boundary,
)
from agent_core.spend.types import Allocate
from pre3a_support.tz_version import tzdata_version

WPG = BudgetMonthConfig(timezone="America/Winnipeg", margin=timedelta(minutes=30))
TOKYO = BudgetMonthConfig(timezone="Asia/Tokyo", margin=timedelta(minutes=30))
UTC_ONLY = BudgetMonthConfig(timezone="UTC", margin=timedelta(0))
NEW_YEAR = datetime(2027, 1, 1, tzinfo=UTC)
US = timedelta(microseconds=1)

# Winnipeg's offset from UTC depends on the time zone table (UTC-6 or UTC-5 in winter;
# Q07 item 7). The assertions below hold for any offset west of UTC by more than
# 2:10, so they do not depend on the table's version. The table used is printed.


@pytest.fixture(autouse=True, scope="module")
def _record_the_time_zone_table() -> None:
    print(f"TZDATA {tzdata_version()}")  # recorded in the -s test log on purpose


class FakeClock:
    def __init__(self, at: datetime) -> None:
        self.at = at
        self.reads = 0

    def now(self) -> datetime:
        self.reads += 1
        return self.at


def _u(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


# ------------------------------------------------------------------ configuration


def test_the_provisional_configuration_is_winnipeg_and_30_minutes() -> None:
    assert PROVISIONAL_BUDGET_MONTH.timezone == "America/Winnipeg"
    assert PROVISIONAL_BUDGET_MONTH.margin == timedelta(minutes=30)


def test_the_configuration_is_read_from_settings() -> None:
    cfg = BudgetMonthConfig.from_settings({"timezone": "Asia/Tokyo", "margin_minutes": 45})
    assert cfg.timezone == "Asia/Tokyo"
    assert cfg.margin == timedelta(minutes=45)
    with pytest.raises((ValidationError, KeyError, TypeError)):
        BudgetMonthConfig.from_settings({"timezone": "Asia/Tokyo"})


def test_an_unknown_time_zone_is_refused() -> None:
    for name in ("Mars/Olympus", "", "../etc/passwd", "America/winnipeg_x"):
        with pytest.raises(ValidationError, match="UNKNOWN_TIMEZONE"):
            BudgetMonthConfig(timezone=name, margin=timedelta(minutes=30))


def test_a_negative_margin_is_refused() -> None:
    BudgetMonthConfig(timezone="UTC", margin=timedelta(0))
    with pytest.raises(ValidationError, match="NEGATIVE_MARGIN"):
        BudgetMonthConfig(timezone="UTC", margin=-US)


# ------------------------------------------------------------------ the budget month (39.1)


def test_the_budget_month_takes_the_earlier_boundary_west_of_utc() -> None:
    # Winnipeg is west of UTC: the UTC month turns first.
    assert budget_month(NEW_YEAR - US, WPG) == "2026-12"
    assert budget_month(NEW_YEAR, WPG) == "2027-01"
    # Before or after Winnipeg's own midnight (05:00 or 06:00 UTC, by the table): 2027-01.
    assert budget_month(_u(2027, 1, 1, 5, 59), WPG) == "2027-01"


def test_the_budget_month_takes_the_earlier_boundary_east_of_utc() -> None:
    # Tokyo is UTC+9: the local month turns first, at 15:00 UTC on Dec 31.
    turn = _u(2026, 12, 31, 15)
    assert budget_month(turn - US, TOKYO) == "2026-12"
    assert budget_month(turn, TOKYO) == "2027-01"
    assert budget_month(_u(2026, 12, 31, 23), TOKYO) == "2027-01"


def test_the_budget_month_does_not_depend_on_the_offset_of_the_input() -> None:
    t = _u(2027, 1, 1, 2)
    for hours in (-12, -6, 0, 5, 14):
        assert budget_month(t.astimezone(timezone(timedelta(hours=hours))), WPG) == "2027-01"


def test_next_boundary_is_the_turn_into_the_next_budget_month() -> None:
    assert next_boundary(_u(2026, 12, 15), WPG) == NEW_YEAR
    # After the UTC turn, Winnipeg's own midnight (05:00 or 06:00 UTC, by the table) is
    # not a second boundary.
    assert next_boundary(_u(2027, 1, 1, 2), WPG) == _u(2027, 2, 1)
    assert next_boundary(NEW_YEAR, WPG) == _u(2027, 2, 1)
    assert next_boundary(NEW_YEAR - US, WPG) == NEW_YEAR
    assert next_boundary(_u(2026, 12, 20), TOKYO) == _u(2026, 12, 31, 15)


def test_next_boundary_in_summer_time() -> None:
    # Winnipeg is west of UTC in July too; the UTC turn is still first.
    assert next_boundary(_u(2027, 6, 30, 12), WPG) == _u(2027, 7, 1)
    assert budget_month(_u(2027, 7, 1, 4, 59), WPG) == "2027-07"


def test_leap_years_and_month_lengths() -> None:
    assert next_boundary(_u(2028, 2, 28, 12), UTC_ONLY) == _u(2028, 3, 1)
    assert budget_month(_u(2028, 2, 29, 23, 59), UTC_ONLY) == "2028-02"
    assert next_boundary(_u(2027, 2, 28, 12), UTC_ONLY) == _u(2027, 3, 1)
    assert next_boundary(_u(2027, 4, 30, 23), UTC_ONLY) == _u(2027, 5, 1)
    assert next_boundary(_u(2027, 12, 31, 23), UTC_ONLY) == _u(2028, 1, 1)


def test_naive_times_are_refused() -> None:
    naive = datetime(2027, 1, 1)
    for call in (
        lambda: budget_month(naive, WPG),
        lambda: next_boundary(naive, WPG),
        lambda: billing_months(naive, NEW_YEAR, WPG),
        lambda: latest_call_start(naive, timedelta(minutes=1), WPG),
    ):
        with pytest.raises(ValueError, match="NAIVE_TIME"):
            call()


# ------------------------------------------------------------------ starting a call (39.2)


def test_a_call_may_start_only_if_it_and_the_margin_end_before_the_boundary() -> None:
    clock = FakeClock(NEW_YEAR - timedelta(minutes=40) - US)
    gate = CallGate(config=WPG, clock=clock)
    window = gate.check(timedelta(minutes=10))
    assert window.month == "2026-12"
    assert window.start == clock.at
    assert window.deadline == clock.at + timedelta(minutes=10)
    clock.at = NEW_YEAR - timedelta(minutes=40)  # now + 10 min + 30 min == boundary
    with pytest.raises(SpendRefusedError) as exc:
        gate.check(timedelta(minutes=10))
    assert exc.value.reason == "NEAR_MONTH_BOUNDARY"


@pytest.mark.parametrize(
    ("before", "duration", "allowed"),
    [
        (timedelta(minutes=31), timedelta(seconds=59), True),
        (timedelta(minutes=31), timedelta(minutes=1), False),
        (timedelta(minutes=29), timedelta(seconds=1), False),
        (timedelta(hours=3), timedelta(hours=2, minutes=29), True),
        (timedelta(hours=3), timedelta(hours=2, minutes=30), False),
        (timedelta(0), timedelta(seconds=1), True),  # just after the turn: a new month
    ],
)
def test_the_start_condition_around_the_boundary(
    before: timedelta, duration: timedelta, allowed: bool
) -> None:
    gate = CallGate(config=WPG, clock=FakeClock(NEW_YEAR - before))
    if allowed:
        gate.check(duration)
    else:
        with pytest.raises(SpendRefusedError):
            gate.check(duration)


def test_the_margin_comes_from_the_configuration() -> None:
    at = NEW_YEAR - timedelta(minutes=20)
    zero = BudgetMonthConfig(timezone="America/Winnipeg", margin=timedelta(0))
    CallGate(config=zero, clock=FakeClock(at)).check(timedelta(minutes=19))
    with pytest.raises(SpendRefusedError):
        CallGate(config=WPG, clock=FakeClock(at)).check(timedelta(minutes=19))


def test_the_gate_reads_the_clock_at_each_check() -> None:
    clock = FakeClock(_u(2026, 12, 1))
    gate = CallGate(config=WPG, clock=clock)
    gate.check(timedelta(minutes=10))
    clock.at = NEW_YEAR - timedelta(minutes=5)
    with pytest.raises(SpendRefusedError):
        gate.check(timedelta(minutes=1))
    assert clock.reads == 2


def test_a_call_needs_a_positive_maximum_duration() -> None:
    gate = CallGate(config=WPG, clock=FakeClock(_u(2026, 12, 1)))
    for bad in (timedelta(0), -US):
        with pytest.raises(ValueError, match="NON_POSITIVE_DURATION"):
            gate.check(bad)


def test_a_naive_clock_is_refused() -> None:
    gate = CallGate(config=WPG, clock=FakeClock(datetime(2026, 12, 1)))
    with pytest.raises(ValueError, match="NAIVE_TIME"):
        gate.check(timedelta(minutes=1))


def test_the_latest_start_is_the_boundary_less_margin_and_duration() -> None:
    d = timedelta(minutes=10)
    latest = latest_call_start(_u(2026, 12, 31, 12), d, WPG)
    assert latest == NEW_YEAR - timedelta(minutes=40)
    CallGate(config=WPG, clock=FakeClock(latest - US)).check(d)
    with pytest.raises(SpendRefusedError):
        CallGate(config=WPG, clock=FakeClock(latest)).check(d)


# ------------------------------------------------------------------ billing month candidates (39.3)


def test_a_call_inside_one_month_has_one_candidate() -> None:
    assert billing_months(_u(2026, 12, 10), _u(2026, 12, 10, 1), WPG) == ("2026-12",)


def test_a_call_across_the_boundary_has_both_months() -> None:
    assert billing_months(
        NEW_YEAR - timedelta(minutes=5), NEW_YEAR + timedelta(minutes=5), WPG
    ) == (
        "2026-12",
        "2027-01",
    )


def test_a_call_between_the_two_clocks_turns_has_both_months() -> None:
    # 02:00-02:10 UTC on Jan 1 is still Dec 31 in Winnipeg (UTC-5 or UTC-6): the provider
    # may bill either.
    assert billing_months(_u(2027, 1, 1, 2), _u(2027, 1, 1, 2, 10), WPG) == ("2026-12", "2027-01")


def test_a_call_that_ends_on_the_utc_turn_already_touches_the_next_month() -> None:
    assert billing_months(NEW_YEAR - timedelta(minutes=5), NEW_YEAR, UTC_ONLY) == (
        "2026-12",
        "2027-01",
    )
    assert billing_months(NEW_YEAR - timedelta(minutes=5), NEW_YEAR - US, UTC_ONLY) == ("2026-12",)


def test_billing_months_need_an_end_not_before_the_start() -> None:
    with pytest.raises(ValueError, match="END_BEFORE_START"):
        billing_months(NEW_YEAR, NEW_YEAR - US, WPG)


# ------------------------------------------------------------------ both months held (39.3, E.Z37)


def test_an_unreconciled_call_across_the_boundary_is_held_in_both_months() -> None:
    ex = CallExposure(config=WPG)
    ex.start("call-1", at=NEW_YEAR - timedelta(minutes=50), max_cost=100)
    assert ex.months_of("call-1") == ("2026-12",)
    assert (ex.exposure("2026-12"), ex.exposure("2027-01")) == (100, 0)
    ex.extend("call-1", now=NEW_YEAR + timedelta(minutes=3))
    assert ex.months_of("call-1") == ("2026-12", "2027-01")
    assert (ex.exposure("2026-12"), ex.exposure("2027-01")) == (100, 100)


def test_reconciling_settles_the_billed_month_and_frees_the_other() -> None:
    ex = CallExposure(config=WPG)
    ex.start("call-1", at=NEW_YEAR - timedelta(minutes=50), max_cost=100)
    ex.extend("call-1", now=NEW_YEAR + timedelta(minutes=3))
    ex.reconcile("call-1", billed_month="2027-01", actual=70)
    assert (ex.exposure("2026-12"), ex.exposure("2027-01")) == (0, 70)


def test_a_reconciled_actual_above_the_estimate_counts_in_full() -> None:
    ex = CallExposure(config=WPG)
    ex.start("call-1", at=_u(2026, 12, 10), max_cost=100)
    ex.reconcile("call-1", billed_month="2026-12", actual=130)
    assert ex.exposure("2026-12") == 130


def test_a_billing_month_outside_the_candidates_is_refused() -> None:
    ex = CallExposure(config=WPG)
    ex.start("call-1", at=_u(2026, 12, 10), max_cost=100)
    with pytest.raises(SpendRefusedError) as exc:
        ex.reconcile("call-1", billed_month="2027-01", actual=10)
    assert exc.value.reason == "UNEXPECTED_BILLING_MONTH"
    assert ex.exposure("2026-12") == 100


def test_a_call_is_reconciled_once() -> None:
    ex = CallExposure(config=WPG)
    ex.start("call-1", at=_u(2026, 12, 10), max_cost=100)
    ex.reconcile("call-1", billed_month="2026-12", actual=90)
    with pytest.raises(SpendRefusedError) as exc:
        ex.reconcile("call-1", billed_month="2026-12", actual=10)
    assert exc.value.reason == "ALREADY_RECONCILED"
    assert ex.exposure("2026-12") == 90


def test_the_exposure_book_refuses_unknown_and_repeated_calls() -> None:
    ex = CallExposure(config=WPG)
    ex.start("call-1", at=_u(2026, 12, 10), max_cost=100)
    cases: list[tuple[Callable[[], object], str]] = [
        (lambda: ex.start("call-1", at=_u(2026, 12, 10), max_cost=1), "CALL_EXISTS"),
        (lambda: ex.extend("call-9", now=_u(2026, 12, 11)), "UNKNOWN_CALL"),
        (lambda: ex.reconcile("call-9", billed_month="2026-12", actual=1), "UNKNOWN_CALL"),
        (lambda: ex.extend("call-1", now=_u(2026, 12, 9)), "TIME_BACKWARDS"),
    ]
    for op, code in cases:
        with pytest.raises(SpendRefusedError) as exc:
            op()
        assert exc.value.reason == code


@pytest.mark.parametrize("seed", range(30))
def test_random_calls_are_never_under_counted(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - a reproducible test sequence, not a secret
    cfg = rng.choice((WPG, TOKYO, UTC_ONLY))
    ex = CallExposure(config=cfg)
    base = NEW_YEAR - timedelta(hours=12)
    truth: dict[str, tuple[datetime, datetime, int]] = {}
    for n in range(20):
        start = base + timedelta(minutes=rng.randrange(0, 24 * 60))
        end = start + timedelta(minutes=rng.randrange(0, 600))
        cost = rng.randrange(0, 500)
        ex.start(f"c{n}", at=start, max_cost=cost)
        ex.extend(f"c{n}", now=end)
        truth[f"c{n}"] = (start, end, cost)
    for call_id, (start, end, cost) in truth.items():
        # Any month either clock shows at the start or the end may be billed: it is held.
        for t in (start, end):
            for z in (cfg.zone, UTC):
                month = t.astimezone(z).strftime("%Y-%m")
                assert month in ex.months_of(call_id)
                assert ex.exposure(month) >= cost


# ------------------------------------------------------------------ next month (39.4, E.Z11)


def _alloc(run: str, plan: str, month: str, amount: int) -> Allocate:
    return Allocate(
        alloc_id=f"a-{run}",
        run_plan_id=plan,
        run_id=run,
        env_id="env-a",
        month=month,
        amount_max=amount,
    )


def test_continuing_next_month_needs_a_new_run_a_new_plan_and_a_later_month() -> None:
    prev = _alloc("run-1", "plan-1", "2026-12", 300)
    check_continuation(
        prev, _alloc("run-2", "plan-2", "2027-01", 200), task_cap=1000, task_used=300
    )
    for nxt, code in (
        (_alloc("run-1", "plan-2", "2027-01", 200), "SAME_RUN"),
        (_alloc("run-2", "plan-1", "2027-01", 200), "SAME_RUN_PLAN"),
        (_alloc("run-2", "plan-2", "2026-12", 200), "NOT_A_LATER_MONTH"),
        (_alloc("run-2", "plan-2", "2026-11", 200), "NOT_A_LATER_MONTH"),
    ):
        with pytest.raises(SpendRefusedError) as exc:
            check_continuation(prev, nxt, task_cap=1000, task_used=300)
        assert exc.value.reason == code


def test_the_task_cap_carries_over_and_is_not_reset() -> None:
    prev = _alloc("run-1", "plan-1", "2026-12", 600)
    check_continuation(
        prev, _alloc("run-2", "plan-2", "2027-01", 400), task_cap=1000, task_used=600
    )
    with pytest.raises(SpendRefusedError) as exc:
        check_continuation(
            prev, _alloc("run-2", "plan-2", "2027-01", 401), task_cap=1000, task_used=600
        )
    assert exc.value.reason == "OVER_TASK_CAP"
    with pytest.raises(SpendRefusedError):
        check_continuation(
            prev, _alloc("run-2", "plan-2", "2027-01", 1), task_cap=1000, task_used=1000
        )
    with pytest.raises(ValueError, match="NEGATIVE"):
        check_continuation(
            prev, _alloc("run-2", "plan-2", "2027-01", 1), task_cap=1000, task_used=-1
        )
