"""U03: the WP2-08 gaps of Q04 chapter 3 (D 10.2, 12.2, 12.3, 12.4; E 10.2).

- D 12.2 (cost to quality): a trial without success is censored at the cost it
  actually used; a Kaplan-Meier estimate gives the cost at the target
  probability or "beyond the observed range"; only as a sensitivity analysis
  and only when every censoring is the budget cap (E 10.2). On simulated data
  with a known answer it is right, and it differs from filling the censored
  trials as failures at the cap (D 16.1).
- D 12.3 (zeros): undefined ratios, log ratios and cost per success.
- D 10.2 (cancel, timeout): in ``test_u03_ledger_cancel_timeout.py``.
- D 12.4 (reconciliation): explained differences within the tolerance, any
  unexplained difference fails, the bill within the approved cap.

Synthetic only (XTU, the synthetic gate, the test price table).
"""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

import pytest

from agent_core.cost import reconciliation as rq
from agent_core.stats import cost_quality as cq
from agent_core.types.cost import ReservationState
from agent_core.types.ledger import Correct, Unexplained
from agent_core.types.records import AttemptState
from support import builders as b
from support import ledger_world as lw

CAP = cq.Censoring.BUDGET_CAP
OTHER = cq.Censoring.OTHER
RS = ReservationState
A = AttemptState


def _won(cost: int) -> cq.TrialCost:
    return cq.TrialCost(cost, True)


def _stopped(cost: int, why: cq.Censoring = CAP) -> cq.TrialCost:
    return cq.TrialCost(cost, False, why)


# ---------------------------------------------------------------- D 12.2


def test_the_kaplan_meier_curve_by_hand() -> None:
    trials = [_won(100), _stopped(200), _won(300), _won(400), _stopped(500)]
    curve = cq.success_curve(trials)
    assert [p.cost_micro for p in curve] == [100, 300, 400]
    assert [round(p.probability, 6) for p in curve] == [0.2, round(1 - 0.8 * 2 / 3, 6), 0.733333]
    half = cq.cost_to_quality(trials, target=0.5)
    assert (half.applicable, half.value_micro, half.beyond_observed) == (True, 400, False)
    assert (half.trials, half.successes, half.sensitivity_only) == (5, 3, True)


def test_a_success_and_a_censoring_at_the_same_cost() -> None:
    curve = cq.success_curve([_won(100), _stopped(100)])
    assert [(p.cost_micro, p.probability) for p in curve] == [(100, 0.5)]


def test_a_curve_below_the_target_is_beyond_the_observed_range() -> None:
    trials = [_won(100), _stopped(200), _won(300), _won(400), _stopped(500)]
    result = cq.cost_to_quality(trials, target=0.8)
    assert (result.value_micro, result.beyond_observed, result.max_observed_micro) == (
        None,
        True,
        500,
    )


def test_the_target_reached_exactly() -> None:
    result = cq.cost_to_quality([_won(10), _stopped(20)], target=0.5)
    assert result.value_micro == 10


def test_no_value_when_a_trial_stopped_for_another_reason() -> None:
    """E 10.2: a failure or giving up is not an independent censoring."""
    result = cq.cost_to_quality([_won(100), _stopped(50, OTHER), _won(300)], target=0.5)
    assert (result.applicable, result.value_micro, result.beyond_observed, result.curve) == (
        False,
        None,
        False,
        (),
    )


def test_the_fixed_budget_rate_and_the_actual_cost() -> None:
    trials = [_won(100), _stopped(200), _won(300), _stopped(50, OTHER)]
    rate = cq.fixed_budget_success_rate(trials, 300)
    assert (rate.successes, rate.trials, rate.rate, rate.total_cost_micro) == (2, 4, 0.5, 650)
    assert cq.fixed_budget_success_rate(trials, 299).successes == 1
    assert cq.fixed_budget_success_rate([], 10).rate is None


@pytest.mark.parametrize(
    "build",
    [
        lambda: cq.TrialCost(-1, True),
        lambda: cq.TrialCost(True, True),
        lambda: cq.TrialCost(1, 1),  # type: ignore[arg-type]
        lambda: cq.TrialCost(1, True, CAP),
        lambda: cq.TrialCost(1, False),
        lambda: cq.TrialCost(1, False, "BUDGET_CAP"),  # type: ignore[arg-type]
        lambda: cq.cost_to_quality([_won(1)], target=0.0),
        lambda: cq.cost_to_quality([_won(1)], target=1.5),
        lambda: cq.cost_to_quality([_won(1)], target=1),
        lambda: cq.cost_to_quality([], target=0.5),
    ],
)
def test_invalid_input_is_refused(build: Any) -> None:
    with pytest.raises(ValueError, match=r"integer|bool|why|Censoring|target|no trials"):
        build()


def _simulated(seed: int, n: int) -> tuple[list[cq.TrialCost], list[int]]:
    """Success costs ~ exponential (mean 1,000 micro); each trial has its own
    budget cap ~ uniform(200, 3,000): a trial whose success would cost more is
    stopped at its cap (censored by the cap only, independent of the cost)."""
    rng = random.Random(seed)  # noqa: S311 (simulated data, not a secret)
    trials, caps = [], []
    for _ in range(n):
        cost = math.ceil(rng.expovariate(1 / 1_000))
        cap = rng.randint(200, 3_000)
        caps.append(cap)
        trials.append(_won(cost) if cost <= cap else _stopped(cap))
    return trials, caps


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_estimate_is_right_on_simulated_data_and_filling_with_the_cap_is_not(
    seed: int,
) -> None:
    trials, _ = _simulated(seed, 4_000)
    curve = cq.success_curve(trials)

    def at(budget: int) -> float:
        return max((p.probability for p in curve if p.cost_micro <= budget), default=0.0)

    for budget in (500, 1_000, 1_500, 2_000):
        truth = 1 - math.exp(-budget / 1_000)
        assert abs(at(budget) - truth) < 0.03, budget
    # Filling the censored trials as failures (as if they had paid the cap and
    # failed) underestimates the probability of success by cost b.
    filled = cq.fixed_budget_success_rate(trials, 2_000)
    assert filled.rate is not None
    assert (1 - math.exp(-2)) - filled.rate > 0.1
    median = cq.cost_to_quality(trials, target=0.5)
    assert median.applicable
    assert median.value_micro is not None
    assert abs(median.value_micro - 1_000 * math.log(2)) < 60


def test_a_trial_without_success_is_censored_at_the_cost_it_used() -> None:
    """D 12.2: never charged the cap. A stopped trial at 50 leaves the risk set at 50."""
    used = cq.success_curve([_stopped(50), _won(100), _won(200)])
    assert [round(p.probability, 6) for p in used] == [0.5, 1.0]


# ---------------------------------------------------------------- D 12.3


def test_a_ratio_with_a_zero_denominator_is_undefined() -> None:
    assert cq.ratio(5, 0) == cq.Ratio(5, 0, None)
    assert cq.ratio(0, 5) == cq.Ratio(0, 5, 0.0)
    assert cq.ratio(6, 4).value == 1.5


def test_a_log_ratio_with_a_zero_is_undefined() -> None:
    assert cq.log_ratio(0, 5).value is None
    assert cq.log_ratio(5, 0).value is None
    assert cq.log_ratio(0, 0) == cq.Ratio(0, 0, None)
    value = cq.log_ratio(10, 5).value
    assert value is not None
    assert math.isclose(value, math.log(2))


def test_the_cost_per_success_without_a_success_is_undefined() -> None:
    assert cq.cost_per_success(900, 0, 4) == cq.CostPerSuccess(900, 0, 4, None)
    assert cq.cost_per_success(900, 3, 4).value == 300.0
    assert cq.cost_per_success(0, 2, 4).value == 0.0  # a zero cost is a known zero
    with pytest.raises(ValueError, match="more successes than trials"):
        cq.cost_per_success(900, 5, 4)
    with pytest.raises(ValueError, match="non-negative"):
        cq.ratio(-1, 1)


# ---------------------------------------------------------------- D 12.4: reconciliation


def _period(
    *,
    reconciled: int = 10_000_000,
    explained: tuple[int, ...] = (),
    unexplained: tuple[int, ...] = (),
    billed: int = 10_000_000,
    cap: int = 20_000_000,
) -> rq.PeriodFigures:
    return rq.PeriodFigures(reconciled, explained, unexplained, billed, cap)


def test_the_tolerance_is_the_larger_of_the_floor_and_the_share() -> None:
    tol = rq.Tolerance()
    assert (tol.floor_micro, tol.rate_bp) == (1_000_000, 200)  # PROVISIONAL (D 12.4)
    assert tol.of(10_000_000) == 1_000_000  # 2 % is 200,000: the floor
    assert tol.of(100_000_000) == 2_000_000  # 2 %
    assert rq.Tolerance(floor_micro=0, rate_bp=200).of(149) == 2  # 2.98: rounded down
    with pytest.raises(ValueError, match="at most 10,000"):
        rq.Tolerance(rate_bp=10_001)


def test_explained_differences_within_the_tolerance_pass() -> None:
    at = rq.check_period(_period(explained=(600_000, 400_000)))
    assert (at.passed, at.reasons, at.explained_total_micro) == (True, (), 1_000_000)
    signed = rq.check_period(_period(explained=(-1_500_000, 700_000)))
    assert signed.passed  # |-800,000| within 1,000,000


def test_explained_differences_above_the_tolerance_fail() -> None:
    above = rq.check_period(_period(explained=(1_000_001,)))
    assert (above.passed, above.reasons) == (False, ("EXPLAINED_ABOVE_TOLERANCE",))
    negative = rq.check_period(_period(explained=(-1_000_001,)))
    assert negative.reasons == ("EXPLAINED_ABOVE_TOLERANCE",)


def test_any_unexplained_difference_fails_whatever_its_size() -> None:
    one = rq.check_period(_period(unexplained=(1,)))
    assert (one.passed, one.reasons, one.unexplained_count) == (
        False,
        ("UNEXPLAINED_DIFFERENCE",),
        1,
    )
    netted = rq.check_period(_period(unexplained=(5, -5)))
    assert netted.reasons == ("UNEXPLAINED_DIFFERENCE",)  # never netted away
    assert rq.check_period(_period(unexplained=(0,))).passed


def test_a_bill_above_the_approved_cap_fails() -> None:
    assert rq.check_period(_period(billed=20_000_000)).passed
    above = rq.check_period(_period(billed=20_000_001))
    assert above.reasons == ("ABOVE_APPROVED_CAP",)
    every = rq.check_period(_period(explained=(2_000_000,), unexplained=(3,), billed=20_000_001))
    assert every.reasons == (
        "UNEXPLAINED_DIFFERENCE",
        "EXPLAINED_ABOVE_TOLERANCE",
        "ABOVE_APPROVED_CAP",
    )


@pytest.mark.parametrize(
    "build",
    [
        lambda: rq.PeriodFigures(-1, (), (), 0, 0),
        lambda: rq.PeriodFigures(0, [1], (), 0, 0),  # type: ignore[arg-type]
        lambda: rq.PeriodFigures(0, (True,), (), 0, 0),
        lambda: rq.PeriodFigures(0, (), (1.0,), 0, 0),  # type: ignore[arg-type]
        lambda: rq.check_period(None),  # type: ignore[arg-type]
    ],
)
def test_invalid_figures_are_refused(build: Any) -> None:
    with pytest.raises(ValueError, match=r"integer|tuples|PeriodFigures"):
        build()


def test_the_differences_come_from_the_ledger(tmp_path: Path) -> None:
    st = lw.setup(tmp_path)
    try:
        step = lw.step_in(st)
        scopes = lw.scopes_of(st.sm, step)
        lw.caps(st, scopes, micro=100_000)
        attempt = lw.reserve(st, lw.fixed_attempt(st, step, scopes), 1_000)
        rid = lw.rsv(attempt)
        st.owner(
            Correct(
                op="correct",
                reservation_id=rid,
                delta_micro=40,
                refers_to_entry=1,
                evidence_ref=b.digest("explained"),
            )
        )
        explained, unexplained = rq.ledger_differences(st.journal.ledger_entries(rid))
        assert (explained, unexplained) == ((40,), ())
        st.owner(
            Unexplained(
                op="unexplained", reservation_id=rid, delta_micro=7, evidence_ref=b.digest("u")
            )
        )
        explained, unexplained = rq.ledger_differences(st.journal.ledger_entries(rid))
        assert (explained, unexplained) == ((40,), (7,))
        result = rq.check_period(
            rq.PeriodFigures(
                1_000, explained, unexplained, billed_micro=1_047, approved_cap_micro=5_000
            )
        )
        assert result.reasons == ("UNEXPLAINED_DIFFERENCE",)
    finally:
        st.close()
