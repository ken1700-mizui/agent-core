"""Cost to quality and the zero cases (D 12.1-12.3, E 10.2; U03, U04). Standard
library only; pure. Amounts are integer micro units of one currency.

- The actual cost (D 12.1): total, mean, median, p90 and maximum together
  (``spend_summary``); the costliest failed trials (``costliest_failures``).
- The basis (E 10.2): the success rate actually measured at a fixed budget, and
  the cumulative actual cost (``fixed_budget_success_rate``).
- Cost to quality (D 12.2): each trial gives the cumulative cost at which it
  succeeded, or, if it did not, the cost it actually used; a trial that did not
  succeed is censored there (never charged the cap). A Kaplan-Meier estimate of
  "the probability of success by cost b" gives the cost at which it reaches the
  target probability, or "beyond the observed range". Per E 10.2 this is a
  sensitivity analysis only, and only when every censoring is the budget cap: a
  trial that stopped for another reason (a failure, giving up) is not an
  independent censoring, and then no value is given.
- The zero cases (D 12.3): a ratio with a zero denominator, a log ratio with a
  zero on either side, and the cost per success with no success are undefined
  (``None``), with the numbers they come from.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

MAX_INT64 = 2**63 - 1


def _amount(value: object, name: str) -> int:
    if type(value) is not int or not 0 <= value <= MAX_INT64:
        raise ValueError(f"{name} is a non-negative 64-bit integer")
    return value


def _count(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} is a non-negative integer")
    return value


# ---------------------------------------------------------------- D 12.2: cost to quality


class Censoring(StrEnum):
    BUDGET_CAP = "BUDGET_CAP"  # stopped by the budget cap only
    OTHER = "OTHER"  # a failure, giving up, an error: not an independent censoring


@dataclass(frozen=True)
class TrialCost:
    """One valid trial: the cumulative cost at success, or the cost actually used
    when it stopped without success (``censoring`` says why)."""

    cost_micro: int
    succeeded: bool
    censoring: Censoring | None = None

    def __post_init__(self) -> None:
        _amount(self.cost_micro, "cost_micro")
        if type(self.succeeded) is not bool:
            raise ValueError("succeeded is a bool")
        if self.succeeded != (self.censoring is None):
            raise ValueError("a trial that did not succeed says why it stopped, and only it")
        if self.censoring is not None and type(self.censoring) is not Censoring:
            raise ValueError("censoring is a Censoring")


@dataclass(frozen=True)
class CurvePoint:
    cost_micro: int
    probability: float  # P(success by this cost)


@dataclass(frozen=True)
class CostToQuality:
    target: float
    applicable: bool  # False: a censoring other than the budget cap (E 10.2)
    value_micro: int | None  # None: not applicable, or beyond the observed range
    beyond_observed: bool  # the curve never reaches the target ("> max_observed")
    max_observed_micro: int
    curve: tuple[CurvePoint, ...]
    trials: int
    successes: int
    sensitivity_only: bool = True  # E 10.2: never the primary result


def _check_trials(trials: Sequence[TrialCost]) -> None:
    if not trials:
        raise ValueError("no trials")
    if any(type(t) is not TrialCost for t in trials):
        raise ValueError("trials are TrialCost")


def success_curve(trials: Sequence[TrialCost]) -> tuple[CurvePoint, ...]:
    """Kaplan-Meier: success is the event, a stop without success censors at the
    cost actually used. At a tie, successes come before the censorings."""
    _check_trials(trials)
    survival = 1.0
    points: list[CurvePoint] = []
    for cost in sorted({t.cost_micro for t in trials if t.succeeded}):
        at_risk = sum(1 for t in trials if t.cost_micro >= cost)
        events = sum(1 for t in trials if t.succeeded and t.cost_micro == cost)
        survival *= 1.0 - events / at_risk
        points.append(CurvePoint(cost, 1.0 - survival))
    return tuple(points)


def cost_to_quality(trials: Sequence[TrialCost], *, target: float = 0.5) -> CostToQuality:
    """D 12.2: the cost at which the probability of success reaches ``target``."""
    _check_trials(trials)
    if type(target) is not float or not 0.0 < target <= 1.0:
        raise ValueError("the target probability is a float in (0, 1]")
    applicable = all(t.censoring in (None, Censoring.BUDGET_CAP) for t in trials)
    curve = success_curve(trials)
    reached = next((p.cost_micro for p in curve if p.probability >= target), None)
    return CostToQuality(
        target=target,
        applicable=applicable,
        value_micro=reached if applicable else None,
        beyond_observed=applicable and reached is None,
        max_observed_micro=max(t.cost_micro for t in trials),
        curve=curve if applicable else (),
        trials=len(trials),
        successes=sum(1 for t in trials if t.succeeded),
    )


@dataclass(frozen=True)
class FixedBudgetRate:
    budget_micro: int
    successes: int  # succeeded at a cumulative cost within the budget
    trials: int
    rate: float | None  # None when there is no trial
    total_cost_micro: int  # the cumulative actual cost of every trial


def fixed_budget_success_rate(trials: Sequence[TrialCost], budget_micro: int) -> FixedBudgetRate:
    """E 10.2: the success rate actually measured at a fixed budget, and the
    cumulative actual cost (no censoring model)."""
    _amount(budget_micro, "budget_micro")
    if any(type(t) is not TrialCost for t in trials):
        raise ValueError("trials are TrialCost")
    successes = sum(1 for t in trials if t.succeeded and t.cost_micro <= budget_micro)
    total = sum(t.cost_micro for t in trials)
    return FixedBudgetRate(
        budget_micro=budget_micro,
        successes=successes,
        trials=len(trials),
        rate=None if not trials else successes / len(trials),
        total_cost_micro=total,
    )


# ---------------------------------------------------------------- D 12.1: the actual cost


@dataclass(frozen=True)
class SpendSummary:
    """D 12.1: the actual cost per valid trial (no censoring). Never the median
    alone: the total and the mean go with it. ``None`` when there is no trial."""

    trials: int
    total_micro: int
    mean_micro: float | None
    median_micro: float | None
    p90_micro: int | None  # nearest rank: the ceil(0.9 n)-th smallest
    max_micro: int | None


def spend_summary(costs: Sequence[int]) -> SpendSummary:
    values = sorted(_amount(c, "a cost") for c in costs)
    if not values:
        return SpendSummary(0, 0, None, None, None, None)
    total = sum(values)
    n = len(values)
    middle = n // 2
    median = float(values[middle]) if n % 2 else (values[middle - 1] + values[middle]) / 2
    rank = -(-9 * n // 10)  # ceil(0.9 n), integers only
    return SpendSummary(n, total, total / n, median, values[rank - 1], values[-1])


@dataclass(frozen=True)
class CostlyFailure:
    trial_id: str
    cost_micro: int
    censoring: Censoring


def costliest_failures(
    trials: Sequence[tuple[str, TrialCost]], n: int
) -> tuple[CostlyFailure, ...]:
    """D 12.1: the ``n`` failed trials that cost the most (never hidden). Ties in
    the order of the trial id."""
    _count(n, "n")
    failed = [
        CostlyFailure(trial_id, t.cost_micro, t.censoring)
        for trial_id, t in trials
        if type(t) is TrialCost and t.censoring is not None
    ]
    if len(failed) != sum(1 for _, t in trials if type(t) is not TrialCost or not t.succeeded):
        raise ValueError("trials are TrialCost")
    return tuple(sorted(failed, key=lambda f: (-f.cost_micro, f.trial_id))[:n])


# ---------------------------------------------------------------- D 12.3: the zero cases


@dataclass(frozen=True)
class Ratio:
    numerator: int
    denominator: int
    value: float | None  # None: undefined; report the numerator and the denominator


def ratio(numerator: int, denominator: int) -> Ratio:
    """D 12.3: undefined when the denominator is zero."""
    _amount(numerator, "numerator")
    _amount(denominator, "denominator")
    return Ratio(numerator, denominator, None if denominator == 0 else numerator / denominator)


def log_ratio(numerator: int, denominator: int) -> Ratio:
    """D 12.3: undefined when either side is zero (only the absolute difference
    is then given)."""
    _amount(numerator, "numerator")
    _amount(denominator, "denominator")
    if numerator == 0 or denominator == 0:
        return Ratio(numerator, denominator, None)
    return Ratio(numerator, denominator, math.log(numerator / denominator))


@dataclass(frozen=True)
class CostPerSuccess:
    total_cost_micro: int  # every valid trial, failures included (D 12.1)
    successes: int
    trials: int
    value: float | None  # None: no success (D 12.3); report the total and the trials


def cost_per_success(total_cost_micro: int, successes: int, trials: int) -> CostPerSuccess:
    _amount(total_cost_micro, "total_cost_micro")
    _count(successes, "successes")
    _count(trials, "trials")
    if successes > trials:
        raise ValueError("more successes than trials")
    value = None if successes == 0 else total_cost_micro / successes
    return CostPerSuccess(total_cost_micro, successes, trials, value)
