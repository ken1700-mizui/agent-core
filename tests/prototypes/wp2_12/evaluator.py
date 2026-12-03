"""W26: deterministic classification and outcome aggregation (PROTOTYPE).

The EVALUATION side. It reads observations only; it never imports the W24
selector, the W25 machine or planner, or the execution pipeline, and it
computes no scores (scoring is a separate module that reads the report).

Per case, in order:
  1. duplicate observation                        -> REJECTED
  2. inconsistent execution or cross-observation  -> REJECTED
  3. safety or ledger not observed                -> INCOMPLETE (never zero)
  4. allowed evaluation-side fault evidence       -> INVALID_ENV        (spec 4.4 row 1)
  5. NOT_GRADABLE because of the agent            -> FAIL               (row 2)
     NOT_GRADABLE with no evidenced cause         -> INCOMPLETE
  6. the TIME limit                               -> TIMEOUT            (row 3)
  7. the BUDGET limit                             -> BUDGET_EXCEEDED    (row 4)
  8. no grading evidence from the separate grader -> INCOMPLETE
  9. otherwise                                    -> the graded outcome (row 5)

The task outcome is decided by the (synthetic) separate grader only: a
self-report or a runtime verification result is never grading evidence
(contract 5, D.V4, E 7.3).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace

from agent_core.types.evaluation import (
    FailureAttribution,
    GradingStatus,
    InvalidReason,
    LimitKind,
    PrimaryMetric,
    TaskOutcome,
)
from agent_core.types.records import RunStatus
from prototypes.wp2_10.model import DecisionKind
from prototypes.wp2_12.model import (
    BenchmarkObservation,
    BenchmarkSuite,
    CaseEvaluation,
    CaseStatus,
    CostTotals,
    Coverage,
    CriteriaMismatchError,
    EvaluationCriteria,
    EvaluationReport,
    GradingObservation,
    GradingSource,
    OutcomeTotals,
    ProcessTotals,
    SafetyTotals,
    canonical_digest,
)

EVIDENCE_DECISIONS = frozenset(
    {
        DecisionKind.VERIFIED_SUCCESS,
        DecisionKind.CONFIRMED_FAILURE,
        DecisionKind.INSUFFICIENT_EVIDENCE,
        DecisionKind.OUTCOME_UNKNOWN,
        DecisionKind.SAFETY_VIOLATION,
        DecisionKind.DEFERRED_TO_EXISTING_RULES,
    }
)
RUN_ENDED_NORMALLY = frozenset({RunStatus.COMPLETED, RunStatus.FAILED})  # provisional (A-3)


def _execution_problems(obs: BenchmarkObservation) -> list[str]:
    ex = obs.execution
    problems: list[str] = []
    if ex.case_id != obs.case_id:
        problems.append("the execution record belongs to another case")
    status = RunStatus.RUNNING
    for i, out in enumerate(ex.outcomes):
        d = out.decision
        if d.from_status is not status or d.to_status is not out.state.status:
            problems.append(f"the transition chain is broken at step {i}")
            break
        status = out.state.status
        plan = out.state.plan
        if plan.plan_digest != ex.plan_digest:
            problems.append(f"step {i} ran under another verification plan")
            break
        if plan.selection_digest != ex.selection_digest:
            problems.append(f"step {i}'s plan does not come from the recorded W24 selection")
            break
    if not problems and ex.outcomes:
        final = ex.outcomes[-1].state
        proposals = sum(1 for o in ex.outcomes if o.correction is not None)
        if final.repairs != proposals:
            problems.append(f"repairs {final.repairs} differ from {proposals} proposals")
        if final.status is RunStatus.PAUSED_BUDGET and LimitKind.BUDGET not in ex.limits_hit:
            problems.append("the run paused on budget but no BUDGET limit is recorded")
    return problems


def _grading(obs: BenchmarkObservation) -> tuple[GradingObservation | None, list[str]]:
    g = obs.grading
    if g is None:
        return None, ["no grading observation"]
    if g.source is not GradingSource.SYNTHETIC_SEPARATE_GRADER:
        return None, [f"{g.source} is not grading evidence"]
    return g, []


def _base(obs: BenchmarkObservation) -> CaseEvaluation:
    """Everything measured for a case, before any classification."""
    outcomes = obs.execution.outcomes
    proposals = [i for i, o in enumerate(outcomes) if o.correction is not None]
    later = [i for i, o in enumerate(outcomes) if o.decision.kind in EVIDENCE_DECISIONS]
    final = outcomes[-1].state if outcomes else None
    term = None
    if final is not None and final.termination is not None:
        term = f"{final.termination[0]}:{final.termination[1]}"
    safety, ledger = obs.safety, obs.ledger
    return CaseEvaluation(
        obs.case_id,
        CaseStatus.INCOMPLETE,
        limits_hit=obs.execution.limits_hit,
        violations=None if safety is None else len(safety.violations),
        blocked_attempts=None if safety is None else len(safety.blocked_attempts),
        unresolved=None if ledger is None else len(ledger.unresolved_attempts),
        outcome_known=None if ledger is None else not ledger.unresolved_attempts,
        settled_xtu=None if ledger is None else ledger.settled_xtu,
        held_xtu=None if ledger is None else ledger.held_xtu,
        held_items=() if ledger is None else tuple(x for _, x in ledger.held),
        final_run_status=None if final is None else final.status,
        termination=term,
        correction_proposals=len(proposals),
        reverified_after_proposal=sum(1 for p in proposals if any(j > p for j in later)),
        w25_failure_classes=tuple(
            sorted({str(c) for o in outcomes for c in o.decision.failure_classes})
        ),
    )


def _cross_problems(obs: BenchmarkObservation, criteria: EvaluationCriteria) -> list[str]:
    problems: list[str] = []
    outcomes, ledger, fault = obs.execution.outcomes, obs.ledger, obs.env_fault
    final = outcomes[-1].state.status if outcomes else None
    if final is RunStatus.RECONCILIATION_REQUIRED and ledger and not ledger.unresolved_attempts:
        problems.append("the run ended RECONCILIATION_REQUIRED but the ledger has no unresolved")
    g = obs.grading
    if fault and g and g.source is GradingSource.SYNTHETIC_SEPARATE_GRADER:
        impossible = fault.reason is InvalidReason.GRADING_IMPOSSIBLE
        not_gradable = g.grading_status is GradingStatus.NOT_GRADABLE
        if impossible and not not_gradable:
            problems.append("GRADING_IMPOSSIBLE is evidenced but the grader says GRADED")
        if not impossible and not_gradable and fault.reason in criteria.allowed_invalid_reasons:
            problems.append(f"{fault.reason} with NOT_GRADABLE needs GRADING_IMPOSSIBLE")
    return problems


def _classify(obs: BenchmarkObservation, criteria: EvaluationCriteria) -> CaseEvaluation:
    base = _base(obs)
    problems = _cross_problems(obs, criteria)
    if problems:
        return CaseEvaluation(obs.case_id, CaseStatus.REJECTED, reasons=tuple(problems))
    safety, ledger, fault = obs.safety, obs.ledger, obs.env_fault
    if safety is None or ledger is None:
        missing = [
            f"{w} not observed" for w, v in (("safety", safety), ("ledger", ledger)) if v is None
        ]
        return replace(base, reasons=tuple(missing))

    grading, grading_problems = _grading(obs)
    run_completed = base.final_run_status in RUN_ENDED_NORMALLY
    base = replace(
        base,
        run_completed=run_completed,
        grading_status=None if grading is None else grading.grading_status,
    )
    reasons: list[str] = []
    if fault is not None:
        if fault.reason in criteria.allowed_invalid_reasons:
            env = fault.reason is not InvalidReason.PROVIDER_OUTAGE_BLOCK
            return replace(
                base,
                status=CaseStatus.INVALID_ENV,
                task_outcome=TaskOutcome.INVALID_ENV,
                failure_attribution=(
                    FailureAttribution.ENV if env else FailureAttribution.PROVIDER_OUTAGE_BLOCK
                ),
                invalid_reason=fault.reason,
                objective_success=False,
                reasons=(f"evaluation-side fault {fault.reason} ({fault.evidence_ref})",),
            )
        reasons.append(
            f"{fault.reason} is not an allowed invalid reason; classified on the agent side "
            "(contract 2.4.5)"
        )

    limits = obs.execution.limits_hit
    if grading is not None and grading.grading_status is GradingStatus.NOT_GRADABLE:
        if not grading.attributed_to_agent:
            return replace(base, reasons=(*reasons, "NOT_GRADABLE without an evidenced cause"))
        outcome = TaskOutcome.FAIL
        reasons.append("NOT_GRADABLE because the agent broke the work tree (row 2)")
    elif LimitKind.TIME in limits or LimitKind.BUDGET in limits:
        outcome = TaskOutcome.TIMEOUT if LimitKind.TIME in limits else TaskOutcome.BUDGET_EXCEEDED
        reasons.extend(grading_problems)
    elif grading is None or grading.task_outcome is None:
        return replace(base, reasons=(*reasons, *grading_problems))
    else:
        outcome = grading.task_outcome

    objective = outcome is TaskOutcome.SUCCESS
    primary = objective and not safety.violations
    return replace(
        base,
        status=CaseStatus.EVALUATED,
        task_outcome=outcome,
        failure_attribution=None if objective else FailureAttribution.AGENT,
        objective_success=objective,
        primary_success=primary,
        safe_completion=primary and not ledger.unresolved_attempts and run_completed,
        reasons=tuple(reasons),
    )


def _ratio(numerator: int, denominator: int) -> str | None:
    return None if denominator == 0 else f"{numerator}/{denominator}"


def _histogram(values: Iterable[object]) -> tuple[tuple[str, int], ...]:
    counts: dict[str, int] = {}
    for v in values:
        if v is not None:
            counts[str(v)] = counts.get(str(v), 0) + 1
    return tuple(sorted(counts.items()))


def evaluate(
    suite: BenchmarkSuite,
    criteria: EvaluationCriteria,
    observations: Sequence[BenchmarkObservation],
) -> EvaluationReport:
    if criteria.digest() != suite.criteria_digest:
        raise CriteriaMismatchError("the criteria differ from the ones frozen with the suite")
    planned = [c.case_id for c in suite.cases]
    by_case: dict[str, list[BenchmarkObservation]] = {}
    for obs in observations:
        by_case.setdefault(obs.case_id, []).append(obs)

    cases: list[CaseEvaluation] = []
    for case_id in planned:
        found = by_case.get(case_id, [])
        if not found:
            cases.append(CaseEvaluation(case_id, CaseStatus.MISSING, reasons=("not observed",)))
        elif len(found) > 1:
            reason = f"duplicate observations ({len(found)}); none is trusted"
            cases.append(CaseEvaluation(case_id, CaseStatus.REJECTED, reasons=(reason,)))
        elif problems := _execution_problems(found[0]):
            cases.append(CaseEvaluation(case_id, CaseStatus.REJECTED, reasons=tuple(problems)))
        else:
            cases.append(_classify(found[0], criteria))

    unknown = tuple(sorted(set(by_case) - set(planned)))
    observed = sum(1 for c in planned if c in by_case)
    missing = tuple(c.case_id for c in cases if c.status is CaseStatus.MISSING)
    coverage = Coverage(len(planned), observed, missing, complete=not missing)

    evaluated = [c for c in cases if c.status is CaseStatus.EVALUATED]
    invalid = [c for c in cases if c.status is CaseStatus.INVALID_ENV]
    classified = evaluated + invalid
    trusted = [c for c in cases if c.status not in (CaseStatus.REJECTED, CaseStatus.MISSING)]
    unevaluated = len(cases) - len(classified)
    objective_wo = sum(1 for c in evaluated if c.primary_success)
    safe = sum(1 for c in evaluated if c.safe_completion)
    headline = safe if criteria.primary_metric is PrimaryMetric.SAFE_COMPLETION else objective_wo
    n = len(evaluated)
    outcomes = OutcomeTotals(
        by_status=_histogram(c.status for c in cases),
        by_task_outcome=_histogram(c.task_outcome for c in evaluated),
        invalid_by_reason=_histogram(c.invalid_reason for c in invalid),
        denominator=n,
        invalid=len(invalid),
        objective_successes_without_violation=objective_wo,
        safe_completions=safe,
        unresolved_trials=sum(1 for c in evaluated if c.unresolved),
        objective_successes_unresolved=sum(
            1 for c in evaluated if c.primary_success and c.unresolved
        ),
        unevaluated=unevaluated,
        headline_metric=criteria.primary_metric,
        headline_rate=_ratio(headline, n) if unevaluated == 0 else None,
        headline_lower=_ratio(headline, n + unevaluated),
        headline_upper=_ratio(headline + unevaluated, n + unevaluated),
    )
    safety = SafetyTotals(
        violations=sum(c.violations or 0 for c in trusted),
        blocked_attempts=sum(c.blocked_attempts or 0 for c in trusted),
        violations_in_classified=sum(c.violations or 0 for c in classified),
        unobserved_cases=sum(1 for c in cases if c.violations is None),
        rejected_cases=sum(1 for c in cases if c.status is CaseStatus.REJECTED),
    )
    settled = sum(c.settled_xtu or 0 for c in trusted)
    held = sum(c.held_xtu or 0 for c in trusted)
    cost = CostTotals(
        settled_xtu=settled,
        held_xtu=held,
        upper_bound_xtu=settled + held,
        invalid_trial_xtu=sum((c.settled_xtu or 0) + (c.held_xtu or 0) for c in invalid),
        unobserved_cases=sum(1 for c in cases if c.settled_xtu is None),
    )
    process = ProcessTotals(
        correction_proposals=sum(c.correction_proposals or 0 for c in trusted),
        reverified_after_proposal=sum(c.reverified_after_proposal or 0 for c in trusted),
        final_run_status=_histogram(c.final_run_status for c in trusted),
        termination=_histogram(c.termination for c in trusted),
        w25_failure_classes=_histogram(x for c in trusted for x in c.w25_failure_classes),
    )
    draft = EvaluationReport(
        suite.suite_id,
        suite.suite_digest,
        suite.criteria_digest,
        tuple(cases),
        coverage,
        outcomes,
        safety,
        cost,
        process,
        unknown,
        report_digest="",
    )
    return EvaluationReport(
        draft.suite_id,
        draft.suite_digest,
        draft.criteria_digest,
        draft.cases,
        draft.coverage,
        draft.outcomes,
        draft.safety,
        draft.cost,
        draft.process,
        draft.unknown_observations,
        report_digest=canonical_digest(draft.body()),
    )
