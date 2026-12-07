"""U04: small fixes after the U02/U03 decisions.

- CLI (decision 4): the owner's budget resume (``SetBudgetStop`` with
  ``stopped=False``) is new work, refused at the capacity limit like a cap or a
  grant; the owner's stop is not (a stop is never refused).
- D 12.1 (decision 5): the actual cost per valid trial is reported as total,
  mean, median, p90 and maximum, never the median alone; the costliest failed
  trials are listed, never hidden.
"""

from __future__ import annotations

from typing import Any

import pytest

from agent_core.stats import cost_quality as cq
from agent_core.types.capacity import CapacityLevel
from agent_core.types.cost import BudgetScopeType
from agent_core.types.errors import CapacityLimitedError
from agent_core.types.ledger import SetBudgetCap, SetBudgetStop
from agent_core.types.values import Budget, Currency
from agent_core_cli import environment as env


def _budget_stop(*, stopped: bool) -> SetBudgetStop:
    return SetBudgetStop(
        op="set_budget_stop",
        scope_type=BudgetScopeType.EXPERIMENT,
        scope_id="exp",
        stopped=stopped,
        evidence_ref="sha256:" + "0" * 64,
    )


class _Capacity:
    def __init__(self, level: CapacityLevel) -> None:
        self._level = level

    def level(self) -> CapacityLevel:
        return self._level


class _Session:
    """What ``Session._owner_ops`` reads: the capacity, the owner and the gate."""

    def __init__(self, level: CapacityLevel) -> None:
        self.sm = type("Sm", (), {"capacity": _Capacity(level)})()
        self.applied: list[Any] = []
        self.owner = type("Owner", (), {"sign": staticmethod(lambda *ops: ops)})()
        self.gate = type("Gate", (), {"stop": staticmethod(self.applied.append)})()


def _owner_ops(session: _Session, *ops: Any) -> None:
    env.Session._owner_ops(session, *ops)  # type: ignore[arg-type]


def test_a_budget_resume_is_refused_at_the_capacity_limit() -> None:
    limited = _Session(CapacityLevel.LIMITED)
    with pytest.raises(CapacityLimitedError):
        _owner_ops(limited, _budget_stop(stopped=False))
    assert limited.applied == []


def test_a_budget_stop_is_never_refused_at_the_limit() -> None:
    limited = _Session(CapacityLevel.LIMITED)
    _owner_ops(limited, _budget_stop(stopped=True))
    assert len(limited.applied) == 1


def test_a_budget_resume_below_the_limit_goes_through() -> None:
    normal = _Session(CapacityLevel.WARNING)
    _owner_ops(normal, _budget_stop(stopped=False))
    assert len(normal.applied) == 1


def test_a_batch_with_a_resume_is_refused_whole() -> None:
    limited = _Session(CapacityLevel.LIMITED)
    cap = SetBudgetCap(
        op="set_budget_cap",
        scope_type=BudgetScopeType.EXPERIMENT,
        scope_id="exp",
        cap=Budget(currency=Currency.XTU, micro_units=1),
    )
    with pytest.raises(CapacityLimitedError):
        _owner_ops(limited, _budget_stop(stopped=True), _budget_stop(stopped=False))
    with pytest.raises(CapacityLimitedError):
        _owner_ops(limited, cap)
    assert limited.applied == []


# ---------------------------------------------------------------- D 12.1


def test_the_actual_cost_summary() -> None:
    summary = cq.spend_summary([400, 100, 300, 200, 1_000, 0, 600, 500, 800, 700])
    assert (summary.trials, summary.total_micro, summary.max_micro) == (10, 4_600, 1_000)
    assert summary.mean_micro == 460.0
    assert summary.median_micro == 450.0
    assert summary.p90_micro == 800  # nearest rank: the 9th of 10


@pytest.mark.parametrize(
    ("costs", "p90"),
    [
        ([5], 5),
        ([1, 2], 2),
        ([1, 2, 3, 4, 5, 6, 7, 8, 9], 9),
        (list(range(1, 11)), 9),  # 10: the 9th
        (list(range(1, 12)), 10),  # 11 (U05, the design lead's request): ceil(9.9) = the 10th
        (list(range(1, 21)), 18),
    ],
)
def test_p90_is_the_nearest_rank(costs: list[int], p90: int) -> None:
    assert cq.spend_summary(costs).p90_micro == p90


def test_no_trial_has_no_summary_value() -> None:
    summary = cq.spend_summary([])
    assert (summary.trials, summary.total_micro) == (0, 0)
    assert (summary.mean_micro, summary.median_micro, summary.p90_micro, summary.max_micro) == (
        None,
        None,
        None,
        None,
    )


def test_invalid_costs_are_refused() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        cq.spend_summary([1, -1])
    with pytest.raises(ValueError, match="non-negative"):
        cq.spend_summary([True])


def test_the_costliest_failures_are_listed() -> None:
    trials = [
        ("t1", cq.TrialCost(900, True)),
        ("t2", cq.TrialCost(800, False, cq.Censoring.OTHER)),
        ("t3", cq.TrialCost(50, False, cq.Censoring.BUDGET_CAP)),
        ("t4", cq.TrialCost(800, False, cq.Censoring.BUDGET_CAP)),
        ("t5", cq.TrialCost(1_000, False, cq.Censoring.OTHER)),
    ]
    top = cq.costliest_failures(trials, 3)
    assert [(c.trial_id, c.cost_micro) for c in top] == [("t5", 1_000), ("t2", 800), ("t4", 800)]
    assert cq.costliest_failures(trials, 0) == ()
    assert len(cq.costliest_failures(trials, 10)) == 4  # every failure, never a success
    with pytest.raises(ValueError, match="non-negative"):
        cq.costliest_failures(trials, -1)
