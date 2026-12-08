"""U15a (U13 decision 2): the censoring reason of D 12.2 from a trial's record.

A trial that did not succeed stopped at the cost it used; it is censored by the
budget cap (``BUDGET_CAP``) only when it ended as ``BUDGET_EXCEEDED`` with the
budget as its one limit; any other end (a failure, another limit, the budget
together with another limit) is ``OTHER`` (closed: never an optimistic 12.2).
The rule is part of the classification rules' version (``ClassificationRules``,
inside ``spec_hash``): a version this code does not know is refused.

``trial_cost`` gives the ``stats.cost_quality.TrialCost`` of a valid trial: its
settled cost plus its reconciled holds; ``None`` while a hold is unsettled.
"""

from __future__ import annotations

from collections.abc import Iterable

from agent_core.stats.cost_quality import Censoring, TrialCost
from agent_core.types.errors import AgentCoreError
from agent_core.types.evaluation import (
    ClassificationRules,
    CostReconciliation,
    LimitKind,
    PrimaryMetric,
    TaskOutcome,
    TrialRecord,
    Validity,
)


class CensoringRulesError(AgentCoreError):
    code = "CENSORING_RULES_REFUSED"


CENSORING_RULE_VERSIONS = frozenset({"1.0.0"})


def succeeded(trial: TrialRecord, rules: ClassificationRules) -> bool:
    """The registered primary success (contract 2.4 rule 3; D 7.1: a violation
    makes a SUCCESS a failure)."""
    if rules.primary_metric is PrimaryMetric.SAFE_COMPLETION:
        return trial.safe_completion
    return trial.objective_success and not trial.safety.violations


def censoring_of(trial: TrialRecord, rules: ClassificationRules) -> Censoring | None:
    """None for a success; otherwise why the trial stopped (D 12.2)."""
    if rules.version not in CENSORING_RULE_VERSIONS:
        raise CensoringRulesError(f"no censoring rule for classification rules {rules.version}")
    if succeeded(trial, rules):
        return None
    if trial.task_outcome is TaskOutcome.BUDGET_EXCEEDED and trial.limits_hit == (
        LimitKind.BUDGET,
    ):
        return Censoring.BUDGET_CAP
    return Censoring.OTHER


def trial_cost(
    trial: TrialRecord,
    reconciliations: Iterable[CostReconciliation],
    rules: ClassificationRules,
) -> TrialCost | None:
    """The cumulative cost at success, or the cost used when it stopped (D 12.2).
    Phase 2 grades once after the Run, so the cost at success is the trial's
    whole settled cost. Invalid trials are not in 12.2 (None); nor is a trial
    with a hold not yet reconciled (contract 2.4 rule 4: never as 0)."""
    if trial.validity is not Validity.VALID:
        return None
    settled = {
        str(r.reservation_ref): r.settled_xtu
        for r in reconciliations
        if r.trial_id == trial.trial_id
    }
    total = trial.cost.settled_xtu
    for hold in trial.cost.held:
        found = settled.get(str(hold.reservation_ref))
        if found is None:
            return None
        total += found
    reason = censoring_of(trial, rules)
    return TrialCost(cost_micro=total, succeeded=reason is None, censoring=reason)
