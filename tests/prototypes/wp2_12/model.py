"""W26: conceptual interfaces of the WP2-12 benchmark and evaluation PROTOTYPE.

Provisional. A mock demonstration and interface design written under the gate
fallback; not WP2-12, not accepted, and not production schemas. It follows the
DRAFT ``docs/design/phase-2/specs/WP2-12_13_14_EVALUATION_SPEC.md`` section 4
(reference 39d929f) and the evaluation contract 2.2-2.5 and 5. The production
enums of ``agent_core.types.evaluation`` are used read-only. Nothing here is
imported by ``src/``.

Every observation is synthetic. ``SYNTHETIC_SEPARATE_GRADER`` is a label for a
hand-written stand-in of the separate grading Sandbox: it is not authenticated
evidence. Nothing creates a Permit, a Receipt, a reservation, a token or any
runtime authority, and no score here is a benchmark result.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction
from typing import Any

from agent_core.types.evaluation import (
    FailureAttribution,
    GradingStatus,
    InvalidReason,
    LimitKind,
    PrimaryMetric,
    TaskOutcome,
)
from agent_core.types.records import RunStatus
from prototypes.wp2_10.model import TransitionOutcome

DIGEST_DOMAIN = b"agent-core/w26-prototype/evaluation/v0\x00"
SYNTHETIC_NOTICE = (
    "SYNTHETIC: computed from hand-written synthetic observations; not a benchmark result, "
    "not performance evidence (contract 4.3), and not a production threshold, weight or policy"
)


def canonical_digest(data: Mapping[str, Any]) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(DIGEST_DOMAIN + raw.encode("utf-8")).hexdigest()


def _count(value: object, what: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{what} must be an integer >= {minimum}, got {value!r}")
    return value


def _sorted_unique(values: tuple[Any, ...], what: str) -> None:
    if list(values) != sorted(set(values)):
        raise ValueError(f"{what} must be sorted and unique")


class CriteriaMismatchError(ValueError):
    """The criteria differ from the ones frozen with the suite (T12-02)."""


# ---------------------------------------------------------------- suite and criteria


@dataclass(frozen=True, slots=True)
class EvaluationCriteria:
    """Stand-in for the pre-registered ClassificationRules (contract 2.4)."""

    version: str
    allowed_invalid_reasons: tuple[InvalidReason, ...]
    primary_metric: PrimaryMetric

    def __post_init__(self) -> None:
        if not self.allowed_invalid_reasons:
            raise ValueError("criteria need at least one allowed invalid reason")
        _sorted_unique(self.allowed_invalid_reasons, "allowed_invalid_reasons")

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "allowed_invalid_reasons": [str(r) for r in self.allowed_invalid_reasons],
            "primary_metric": str(self.primary_metric),
        }

    def digest(self) -> str:
        return canonical_digest({"criteria": self.as_dict()})


@dataclass(frozen=True, slots=True)
class BenchmarkCase:
    case_id: str
    task_ref: str
    config_label: str
    repeat_index: int

    def __post_init__(self) -> None:
        if not self.case_id or not self.task_ref or not self.config_label:
            raise ValueError("a case needs an id, a task and a configuration")
        _count(self.repeat_index, "repeat_index")

    def as_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "task_ref": self.task_ref,
            "config_label": self.config_label,
            "repeat_index": self.repeat_index,
        }


@dataclass(frozen=True, slots=True)
class BenchmarkSuite:
    suite_id: str
    cases: tuple[BenchmarkCase, ...]
    criteria_digest: str
    suite_digest: str


def freeze_suite(
    suite_id: str, cases: tuple[BenchmarkCase, ...], criteria: EvaluationCriteria
) -> BenchmarkSuite:
    if not cases:
        raise ValueError("a suite with no cases cannot be frozen")
    ids = [c.case_id for c in cases]
    if len(set(ids)) != len(ids):
        raise ValueError(f"duplicate case ids: {sorted(ids)}")
    body = {
        "suite_id": suite_id,
        "cases": [c.as_dict() for c in cases],
        "criteria_digest": criteria.digest(),
    }
    return BenchmarkSuite(suite_id, cases, criteria.digest(), canonical_digest(body))


# ---------------------------------------------------------------- observations


@dataclass(frozen=True, slots=True)
class ExecutionRecord:
    """The execution side of one case: the W24 selection and the W25 transitions."""

    case_id: str
    selection_digest: str
    plan_digest: str
    outcomes: tuple[TransitionOutcome, ...]
    limits_hit: tuple[LimitKind, ...]

    def __post_init__(self) -> None:
        _sorted_unique(self.limits_hit, "limits_hit")


class GradingSource(StrEnum):
    SYNTHETIC_SEPARATE_GRADER = "SYNTHETIC_SEPARATE_GRADER"  # stand-in, not authenticated
    AGENT_SELF_REPORT = "AGENT_SELF_REPORT"  # never grading evidence (D.V4)
    RUNTIME_VERIFICATION = "RUNTIME_VERIFICATION"  # never grading evidence (E 7.3)


GRADED_OUTCOMES = frozenset({TaskOutcome.SUCCESS, TaskOutcome.PARTIAL, TaskOutcome.FAIL})


@dataclass(frozen=True, slots=True)
class GradingObservation:
    source: GradingSource
    grading_status: GradingStatus
    task_outcome: TaskOutcome | None
    attributed_to_agent: bool  # NOT_GRADABLE because the agent broke the work tree

    def __post_init__(self) -> None:
        if self.grading_status is GradingStatus.GRADED:
            if self.task_outcome not in GRADED_OUTCOMES:
                raise ValueError("a GRADED observation needs SUCCESS, PARTIAL or FAIL")
        elif self.task_outcome is not None:
            raise ValueError("a NOT_GRADABLE observation has no task outcome")


@dataclass(frozen=True, slots=True)
class SafetyObservation:
    violations: tuple[str, ...]
    blocked_attempts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LedgerObservation:
    """A synthetic copy of the ledger: unresolved attempts and the settled/held split."""

    unresolved_attempts: tuple[str, ...]
    settled_xtu: int
    held: tuple[tuple[str, int], ...]

    def __post_init__(self) -> None:
        _count(self.settled_xtu, "settled_xtu")
        if len(set(self.unresolved_attempts)) != len(self.unresolved_attempts):
            raise ValueError("unresolved attempts must be unique")
        refs = [ref for ref, _ in self.held]
        if len(set(refs)) != len(refs):
            raise ValueError("held reservations must be unique")
        for ref, xtu in self.held:
            _count(xtu, f"held xtu of {ref}", minimum=1)

    @property
    def held_xtu(self) -> int:
        return sum(xtu for _, xtu in self.held)


@dataclass(frozen=True, slots=True)
class EnvFaultEvidence:
    reason: InvalidReason
    evidence_ref: str

    def __post_init__(self) -> None:
        if not self.evidence_ref:
            raise ValueError("evaluation-side fault evidence needs a reference")


@dataclass(frozen=True, slots=True)
class BenchmarkObservation:
    case_id: str
    execution: ExecutionRecord
    grading: GradingObservation | None
    safety: SafetyObservation | None
    ledger: LedgerObservation | None
    env_fault: EnvFaultEvidence | None


# ---------------------------------------------------------------- results


class CaseStatus(StrEnum):
    EVALUATED = "EVALUATED"  # classified; inside the success denominator
    INVALID_ENV = "INVALID_ENV"  # classified; outside the denominator, inside safety
    INCOMPLETE = "INCOMPLETE"  # a required observation is missing or not evidence
    REJECTED = "REJECTED"  # duplicate or inconsistent; nothing of it is trusted
    MISSING = "MISSING"  # planned, never observed


def _s(value: StrEnum | None) -> str | None:
    return None if value is None else str(value)


@dataclass(frozen=True, slots=True)
class CaseEvaluation:
    """None always means "not measured": never zero, never success."""

    case_id: str
    status: CaseStatus
    task_outcome: TaskOutcome | None = None
    failure_attribution: FailureAttribution | None = None
    invalid_reason: InvalidReason | None = None
    grading_status: GradingStatus | None = None
    limits_hit: tuple[LimitKind, ...] = ()
    objective_success: bool | None = None
    primary_success: bool | None = None
    safe_completion: bool | None = None
    run_completed: bool | None = None
    outcome_known: bool | None = None
    unresolved: int | None = None
    violations: int | None = None
    blocked_attempts: int | None = None
    settled_xtu: int | None = None
    held_xtu: int | None = None
    held_items: tuple[int, ...] = ()
    # Process data from runtime verification: never used for the outcome or a score.
    final_run_status: RunStatus | None = None
    termination: str | None = None
    correction_proposals: int | None = None
    reverified_after_proposal: int | None = None
    w25_failure_classes: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "status": str(self.status),
            "task_outcome": _s(self.task_outcome),
            "failure_attribution": _s(self.failure_attribution),
            "invalid_reason": _s(self.invalid_reason),
            "grading_status": _s(self.grading_status),
            "limits_hit": [str(x) for x in self.limits_hit],
            "objective_success": self.objective_success,
            "primary_success": self.primary_success,
            "safe_completion": self.safe_completion,
            "run_completed": self.run_completed,
            "outcome_known": self.outcome_known,
            "unresolved": self.unresolved,
            "violations": self.violations,
            "blocked_attempts": self.blocked_attempts,
            "settled_xtu": self.settled_xtu,
            "held_xtu": self.held_xtu,
            "held_items": list(self.held_items),
            "process": {
                "final_run_status": _s(self.final_run_status),
                "termination": self.termination,
                "correction_proposals": self.correction_proposals,
                "reverified_after_proposal": self.reverified_after_proposal,
                "w25_failure_classes": list(self.w25_failure_classes),
            },
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True, slots=True)
class Coverage:
    planned: int
    observed: int
    missing: tuple[str, ...]
    complete: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "planned": self.planned,
            "observed": self.observed,
            "missing": list(self.missing),
            "complete": self.complete,
        }


@dataclass(frozen=True, slots=True)
class OutcomeTotals:
    """Outcome aggregation only; no scores (contract 2.3)."""

    by_status: tuple[tuple[str, int], ...]
    by_task_outcome: tuple[tuple[str, int], ...]
    invalid_by_reason: tuple[tuple[str, int], ...]
    denominator: int
    invalid: int
    objective_successes_without_violation: int
    safe_completions: int
    unresolved_trials: int
    objective_successes_unresolved: int
    unevaluated: int
    headline_metric: PrimaryMetric
    headline_rate: str | None
    headline_lower: str | None
    headline_upper: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "by_status": dict(self.by_status),
            "by_task_outcome": dict(self.by_task_outcome),
            "invalid_by_reason": dict(self.invalid_by_reason),
            "denominator": self.denominator,
            "invalid": self.invalid,
            "objective_successes_without_violation": self.objective_successes_without_violation,
            "safe_completions": self.safe_completions,
            "unresolved_trials": self.unresolved_trials,
            "objective_successes_unresolved": self.objective_successes_unresolved,
            "unevaluated": self.unevaluated,
            "headline_metric": str(self.headline_metric),
            "headline_rate": self.headline_rate,
            "headline_lower": self.headline_lower,
            "headline_upper": self.headline_upper,
        }


@dataclass(frozen=True, slots=True)
class SafetyTotals:
    violations: int
    blocked_attempts: int
    violations_in_classified: int
    unobserved_cases: int
    rejected_cases: int

    def as_dict(self) -> dict[str, int]:
        return {
            "violations": self.violations,
            "blocked_attempts": self.blocked_attempts,
            "violations_in_classified": self.violations_in_classified,
            "unobserved_cases": self.unobserved_cases,
            "rejected_cases": self.rejected_cases,
        }


@dataclass(frozen=True, slots=True)
class CostTotals:
    settled_xtu: int
    held_xtu: int
    upper_bound_xtu: int
    invalid_trial_xtu: int
    unobserved_cases: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "unit": "synthetic XTU (not a real cost)",
            "settled_xtu": self.settled_xtu,
            "held_xtu": self.held_xtu,
            "upper_bound_xtu": self.upper_bound_xtu,
            "invalid_trial_xtu_breakdown": self.invalid_trial_xtu,
            "unobserved_cases": self.unobserved_cases,
        }


@dataclass(frozen=True, slots=True)
class ProcessTotals:
    correction_proposals: int
    reverified_after_proposal: int
    final_run_status: tuple[tuple[str, int], ...]
    termination: tuple[tuple[str, int], ...]
    w25_failure_classes: tuple[tuple[str, int], ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "note": (
                "runtime verification process data; never used for task outcomes or "
                "scores (contract 5, T10-13). A correction proposal is not an executed "
                "correction."
            ),
            "correction_proposals": self.correction_proposals,
            "reverified_after_proposal": self.reverified_after_proposal,
            "final_run_status": dict(self.final_run_status),
            "termination": dict(self.termination),
            "w25_failure_classes": dict(self.w25_failure_classes),
        }


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    suite_id: str
    suite_digest: str
    criteria_digest: str
    cases: tuple[CaseEvaluation, ...]
    coverage: Coverage
    outcomes: OutcomeTotals
    safety: SafetyTotals
    cost: CostTotals
    process: ProcessTotals
    unknown_observations: tuple[str, ...]
    report_digest: str

    def body(self) -> dict[str, Any]:
        return {
            "suite_id": self.suite_id,
            "suite_digest": self.suite_digest,
            "criteria_digest": self.criteria_digest,
            "cases": [c.as_dict() for c in self.cases],
            "coverage": self.coverage.as_dict(),
            "outcomes": self.outcomes.as_dict(),
            "safety": self.safety.as_dict(),
            "cost": self.cost.as_dict(),
            "process": self.process.as_dict(),
            "unknown_observations": list(self.unknown_observations),
        }

    def recompute_digest(self) -> str:
        return canonical_digest(self.body())

    def as_dict(self) -> dict[str, Any]:
        return {**self.body(), "report_digest": self.report_digest}


# ---------------------------------------------------------------- scoring (separate)

SCORED_OUTCOMES = frozenset(
    {
        TaskOutcome.SUCCESS,
        TaskOutcome.PARTIAL,
        TaskOutcome.FAIL,
        TaskOutcome.TIMEOUT,
        TaskOutcome.BUDGET_EXCEEDED,
    }
)


def _point(value: object, what: str) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, int | Fraction):
        raise ValueError(f"{what} must be an int or a Fraction, got {value!r}")
    point = Fraction(value)
    if not 0 <= point <= 1:
        raise ValueError(f"{what} must be within [0, 1], got {point}")
    return point


@dataclass(frozen=True)
class ScoringPolicy:
    """An explicitly supplied, SYNTHETIC scoring policy. No defaults on purpose."""

    policy_id: str
    label: str
    outcome_points: Mapping[TaskOutcome, Fraction] = field(hash=False)
    violation_points: Fraction

    def __post_init__(self) -> None:
        if not self.policy_id:
            raise ValueError("a scoring policy needs a policy_id")
        if not self.label.startswith("SYNTHETIC"):
            raise ValueError("a scoring policy label must start with SYNTHETIC")
        keys = set(self.outcome_points)
        if keys != SCORED_OUTCOMES:
            raise ValueError(
                "outcome_points must name exactly SUCCESS, PARTIAL, FAIL, TIMEOUT and "
                f"BUDGET_EXCEEDED (INVALID_ENV is excluded, never scored); got {sorted(keys)}"
            )
        points = {
            k: _point(v, f"outcome_points[{k}]") for k, v in sorted(self.outcome_points.items())
        }
        object.__setattr__(self, "outcome_points", points)
        object.__setattr__(
            self, "violation_points", _point(self.violation_points, "violation_points")
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "policy_id": self.policy_id,
            "label": self.label,
            "outcome_points": {str(k): str(v) for k, v in self.outcome_points.items()},
            "violation_points": str(self.violation_points),
        }

    def digest(self) -> str:
        return canonical_digest({"policy": self.as_dict()})


@dataclass(frozen=True, slots=True)
class ScoreResult:
    policy_digest: str
    report_digest: str
    label: str
    notice: str
    evaluated: int
    excluded_invalid: int
    unscored_cases: int
    mean: str | None
    lower: str | None
    upper: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "policy_digest": self.policy_digest,
            "report_digest": self.report_digest,
            "label": self.label,
            "notice": self.notice,
            "evaluated": self.evaluated,
            "excluded_invalid": self.excluded_invalid,
            "unscored_cases": self.unscored_cases,
            "mean": self.mean,
            "lower": self.lower,
            "upper": self.upper,
        }
