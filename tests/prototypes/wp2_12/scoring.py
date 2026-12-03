"""W26: SYNTHETIC scoring, kept apart from outcome aggregation (PROTOTYPE).

Reads only an ``EvaluationReport`` whose digest recomputes, and an explicitly
supplied ``ScoringPolicy``. No points, weights or thresholds are built in; the
example policies are synthetic inputs, not production policies. INVALID_ENV is
excluded (never scored). Unevaluated cases (incomplete, rejected, missing) are
never scored as zero or as success: they only widen the [lower, upper] bounds,
and no mean is reported while any exists.
"""

from __future__ import annotations

from fractions import Fraction

from prototypes.wp2_12.model import (
    SYNTHETIC_NOTICE,
    CaseStatus,
    EvaluationReport,
    ScoreResult,
    ScoringPolicy,
)


def score(report: EvaluationReport, policy: ScoringPolicy) -> ScoreResult:
    if report.recompute_digest() != report.report_digest:
        raise ValueError("the report does not match its digest")
    points: list[Fraction] = []
    excluded = unscored = 0
    for case in report.cases:
        if case.status is CaseStatus.INVALID_ENV:
            excluded += 1
        elif case.status is CaseStatus.EVALUATED and case.task_outcome is not None:
            violated = bool(case.violations)
            points.append(
                policy.violation_points if violated else policy.outcome_points[case.task_outcome]
            )
        else:
            unscored += 1
    candidates = [*policy.outcome_points.values(), policy.violation_points]
    total, n = sum(points, Fraction(0)), len(points) + unscored
    return ScoreResult(
        policy_digest=policy.digest(),
        report_digest=report.report_digest,
        label=policy.label,
        notice=SYNTHETIC_NOTICE,
        evaluated=len(points),
        excluded_invalid=excluded,
        unscored_cases=unscored,
        mean=str(total / len(points)) if points and not unscored else None,
        lower=str((total + min(candidates) * unscored) / n) if n else None,
        upper=str((total + max(candidates) * unscored) / n) if n else None,
    )
