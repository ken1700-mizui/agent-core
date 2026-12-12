"""The month boundary (E 39, AUDIT-02, E.Z44).

The budget time zone and the margin come from configuration (``BudgetMonthConfig``).
Until the owner records them (E 39.1) and the provider's billing month is known,
both clocks count: a month begins at the earlier of its start in the budget time
zone and its start in UTC, so the budget month of an instant is the later of the
two months, and a call that either clock could bill to another month is held in
every such month until it is reconciled.

The clock is injected (``Clock``); nothing here reads the real time. Times must be
timezone-aware. The time zone table is the host's (``zoneinfo``); an unknown zone
is refused, never replaced by UTC.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Protocol, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from agent_core.spend.errors import SpendRefusedError
from agent_core.spend.types import MAX_AMOUNT, Allocate, HoldNextMonth


class Clock(Protocol):
    def now(self) -> datetime: ...


class BudgetMonthConfig(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    timezone: str
    margin: timedelta = Field(strict=True)

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("UNKNOWN_TIMEZONE") from exc
        return value

    @field_validator("margin")
    @classmethod
    def _non_negative(cls, value: timedelta) -> timedelta:
        if value < timedelta(0):
            raise ValueError("NEGATIVE_MARGIN")
        return value

    @property
    def zone(self) -> tzinfo:
        return ZoneInfo(self.timezone)

    @classmethod
    def from_settings(cls, settings: Mapping[str, object]) -> Self:
        minutes = settings["margin_minutes"]
        if type(minutes) is not int:
            raise TypeError("margin_minutes must be an int")
        return cls(timezone=settings["timezone"], margin=timedelta(minutes=minutes))  # type: ignore[arg-type]


# PROVISIONAL (E 39.1, 39.2): the owner has not yet recorded the budget time zone; the
# 30-minute margin is provisional. Callers take the values from their configuration.
PROVISIONAL_BUDGET_MONTH = BudgetMonthConfig(
    timezone="America/Winnipeg", margin=timedelta(minutes=30)
)


def _aware(t: datetime) -> datetime:
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError("NAIVE_TIME")
    return t


def _ym(t: datetime, zone: tzinfo) -> tuple[int, int]:
    local = t.astimezone(zone)
    return local.year, local.month


def _label(ym: tuple[int, int]) -> str:
    return f"{ym[0]:04d}-{ym[1]:02d}"


def _following(ym: tuple[int, int]) -> tuple[int, int]:
    year, month = ym
    return (year + 1, 1) if month == 12 else (year, month + 1)


def _start_in(ym: tuple[int, int], zone: tzinfo) -> datetime:
    return datetime(ym[0], ym[1], 1, tzinfo=zone).astimezone(UTC)


def _budget_ym(t: datetime, config: BudgetMonthConfig) -> tuple[int, int]:
    return max(_ym(t, config.zone), _ym(t, UTC))


def _turn_into(ym: tuple[int, int], config: BudgetMonthConfig) -> datetime:
    return min(_start_in(ym, config.zone), _start_in(ym, UTC))


def budget_month(instant: datetime, config: BudgetMonthConfig) -> str:
    """The budget month: the later of the budget time zone's month and UTC's."""
    return _label(_budget_ym(_aware(instant), config))


def next_boundary(instant: datetime, config: BudgetMonthConfig) -> datetime:
    """When the next budget month begins (the earlier of its two starts)."""
    return _turn_into(_following(_budget_ym(_aware(instant), config)), config)


def latest_call_start(
    now: datetime, max_duration: timedelta, config: BudgetMonthConfig
) -> datetime:
    """A call of ``max_duration`` may start only before this instant (E 39.2). The Run
    is paused (``PAUSED_BUDGET``) before it."""
    return next_boundary(now, config) - config.margin - max_duration


@dataclass(frozen=True)
class CallWindow:
    month: str
    start: datetime
    deadline: datetime


class CallGate:
    """E 39.2: start an external call only if ``now + max_duration + margin`` is
    before the next boundary. The clock is read at every check."""

    def __init__(self, *, config: BudgetMonthConfig, clock: Clock) -> None:
        self._config = config
        self._clock = clock

    @property
    def config(self) -> BudgetMonthConfig:
        """G20: the month settings (the send entrance names a Run's month with them)."""
        return self._config

    def check(self, max_duration: timedelta) -> CallWindow:
        if max_duration <= timedelta(0):
            raise ValueError("NON_POSITIVE_DURATION")
        now = _aware(self._clock.now())
        if not now + max_duration + self._config.margin < next_boundary(now, self._config):
            raise SpendRefusedError("NEAR_MONTH_BOUNDARY")
        return CallWindow(
            month=budget_month(now, self._config), start=now, deadline=now + max_duration
        )


def billing_months(start: datetime, end: datetime, config: BudgetMonthConfig) -> tuple[str, ...]:
    """Every month either clock shows from ``start`` to ``end``: the provider may bill
    the call to any of them (E 39.3)."""
    _aware(start)
    _aware(end)
    if end < start:
        raise ValueError("END_BEFORE_START")
    seen = [_ym(t, z) for t in (start, end) for z in (config.zone, UTC)]
    first, last = min(seen), max(seen)
    out = [first]
    while out[-1] < last:
        out.append(_following(out[-1]))
    return tuple(_label(ym) for ym in out)


@dataclass
class _Call:
    start: datetime
    last_seen: datetime
    max_cost: int
    billed_month: str | None = None
    actual: int = 0


class CallExposure:
    """How much each month holds for external calls (E 39.3, E.Z37). An unreconciled
    call holds its ``max_cost`` in every candidate month; reconciling settles the
    billed month at the actual cost (in full, also above the estimate) and frees the
    others. Nothing is released before reconciliation."""

    def __init__(self, *, config: BudgetMonthConfig) -> None:
        self._config = config
        self._calls: dict[str, _Call] = {}

    def start(self, call_id: str, *, at: datetime, max_cost: int) -> None:
        if call_id in self._calls:
            raise SpendRefusedError("CALL_EXISTS")
        if type(max_cost) is not int or not 0 <= max_cost <= MAX_AMOUNT:
            raise ValueError("BAD_AMOUNT")
        _aware(at)
        self._calls[call_id] = _Call(start=at, last_seen=at, max_cost=max_cost)

    def extend(self, call_id: str, *, now: datetime) -> None:
        """The call is still going (or ended) at ``now``."""
        call = self._get(call_id)
        _aware(now)
        if now < call.last_seen:
            raise SpendRefusedError("TIME_BACKWARDS")
        call.last_seen = now

    def months_of(self, call_id: str) -> tuple[str, ...]:
        call = self._get(call_id)
        return billing_months(call.start, call.last_seen, self._config)

    def reconcile(self, call_id: str, *, billed_month: str, actual: int) -> None:
        call = self._get(call_id)
        if call.billed_month is not None:
            raise SpendRefusedError("ALREADY_RECONCILED")
        if billed_month not in self.months_of(call_id):
            raise SpendRefusedError("UNEXPECTED_BILLING_MONTH")
        if type(actual) is not int or not 0 <= actual <= MAX_AMOUNT:
            raise ValueError("BAD_AMOUNT")
        call.billed_month = billed_month
        call.actual = actual

    def exposure(self, month: str) -> int:
        total = 0
        for call_id, call in self._calls.items():
            if call.billed_month is not None:
                total += call.actual if call.billed_month == month else 0
            elif month in self.months_of(call_id):
                total += call.max_cost
        return total

    def _get(self, call_id: str) -> _Call:
        call = self._calls.get(call_id)
        if call is None:
            raise SpendRefusedError("UNKNOWN_CALL")
        return call


def check_continuation(
    previous: Allocate, following: Allocate, *, task_cap: int, task_used: int
) -> None:
    """E 39.4, E.Z11: work goes on in a later month only as a new Run, under a new
    approved plan, with an ``ALLOCATE`` of that month; the Task's cap carries over
    (``task_used`` is what the Task's earlier Runs use, in the Spend Ledger's terms)."""
    if task_cap < 0 or task_used < 0:
        raise ValueError("NEGATIVE")
    if following.run_id == previous.run_id:
        raise SpendRefusedError("SAME_RUN")
    if following.run_plan_id == previous.run_plan_id:
        raise SpendRefusedError("SAME_RUN_PLAN")
    if not following.month > previous.month:
        raise SpendRefusedError("NOT_A_LATER_MONTH")
    if task_used + following.amount_max > task_cap:
        raise SpendRefusedError("OVER_TASK_CAP")


def next_month_holds(
    alloc: Allocate, *, call_id: str, months: tuple[str, ...], max_cost: int
) -> tuple[HoldNextMonth, ...]:
    """G04 decision 3: one ``HOLD_NEXT_MONTH`` body for each candidate billing month
    of the call (``CallExposure.months_of``) that is later than the allocation's
    month. The hold id follows from the call and the month, so writing them again
    is idempotent."""
    return tuple(
        HoldNextMonth(
            hold_id=f"hold-{call_id}-{month}",
            alloc_id=alloc.alloc_id,
            month=month,
            call_id=call_id,
            amount=max_cost,
        )
        for month in months
        if month > alloc.month
    )
