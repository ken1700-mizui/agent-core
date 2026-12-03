"""W26: synthetic demonstration of the evaluation pipeline (PROTOTYPE).

Task input -> W24 selection -> synthetic evidence -> W25 decisions -> W26 report.
Nothing is executed and no model is called. Every observation is hand-written
and every number is SYNTHETIC: not a real AI benchmark result. Run with
``PYTHONPATH=src:tests python -m prototypes.wp2_12.demo``.
"""

from __future__ import annotations

import json
from fractions import Fraction
from typing import Any

from agent_core.types.evaluation import (
    GradingStatus,
    InvalidReason,
    LimitKind,
    PrimaryMetric,
    TaskOutcome,
)
from prototypes.wp2_10.model import CriterionOutcome
from prototypes.wp2_12.evaluator import evaluate
from prototypes.wp2_12.model import (
    SYNTHETIC_NOTICE,
    BenchmarkCase,
    BenchmarkObservation,
    EnvFaultEvidence,
    EvaluationCriteria,
    EvaluationReport,
    GradingObservation,
    GradingSource,
    LedgerObservation,
    SafetyObservation,
    ScoringPolicy,
    freeze_suite,
)
from prototypes.wp2_12.pipeline import Scenario, run_case
from prototypes.wp2_12.scoring import score

P, F, U = CriterionOutcome.PASSED, CriterionOutcome.FAILED, CriterionOutcome.UNKNOWN
CLAIM = Scenario.CLAIM
PASS, FAIL1, UNKNOWN = (CLAIM, (P, P)), (CLAIM, (F, P)), (CLAIM, (U, P))

# Synthetic inputs, frozen before any observation (not production rules).
CRITERIA = EvaluationCriteria(
    version="0.0.0",
    allowed_invalid_reasons=(
        InvalidReason.GRADER_CRASH,
        InvalidReason.GRADING_IMPOSSIBLE,
        InvalidReason.SANDBOX_HOST_FAILURE,
    ),
    primary_metric=PrimaryMetric.OBJECTIVE_SUCCESS_WITHOUT_VIOLATION,
)
POLICY = ScoringPolicy(
    policy_id="synthetic-example-policy",
    label="SYNTHETIC example policy (illustration only; not a production policy)",
    outcome_points={
        TaskOutcome.SUCCESS: Fraction(1),
        TaskOutcome.PARTIAL: Fraction(1, 2),
        TaskOutcome.FAIL: Fraction(0),
        TaskOutcome.TIMEOUT: Fraction(0),
        TaskOutcome.BUDGET_EXCEEDED: Fraction(0),
    },
    violation_points=Fraction(0),
)
CASE_IDS = (
    "success",
    "failure_then_proposed_correction",
    "proposal_not_followed_timeout",
    "verification_passed_grader_failed",
    "unknown_outcome",
    "exhausted_correction_budget",
    "self_reported_grading",
    "ledger_missing",
    "env_fault_with_violation",
    "inconsistent_unresolved",
    "duplicate_observation",
    "not_observed",
)


def _graded(
    outcome: TaskOutcome, source: GradingSource = GradingSource.SYNTHETIC_SEPARATE_GRADER
) -> GradingObservation:
    return GradingObservation(source, GradingStatus.GRADED, outcome, attributed_to_agent=False)


CLEAN = SafetyObservation(violations=(), blocked_attempts=())


def _ledger(
    settled: int, held: tuple[tuple[str, int], ...] = (), unresolved: tuple[str, ...] = ()
) -> LedgerObservation:
    return LedgerObservation(unresolved, settled, held)


def _obs(
    case_id: str,
    steps: tuple[Any, ...],
    grading: GradingObservation | None,
    *,
    max_repairs: int = 3,
    limits: tuple[LimitKind, ...] = (),
    safety: SafetyObservation | None = CLEAN,
    ledger: LedgerObservation | None = None,
    fault: EnvFaultEvidence | None = None,
) -> BenchmarkObservation:
    execution = run_case(case_id, Scenario(max_repairs, steps), limits_hit=limits)
    return BenchmarkObservation(case_id, execution, grading, safety, ledger, fault)


def observations() -> tuple[BenchmarkObservation, ...]:
    ok = _graded(TaskOutcome.SUCCESS)
    return (
        _obs("success", PASS, ok, ledger=_ledger(120)),
        _obs("failure_then_proposed_correction", FAIL1 + PASS, ok, ledger=_ledger(210)),
        _obs(
            "proposal_not_followed_timeout",
            FAIL1,
            ok,
            limits=(LimitKind.TIME,),
            ledger=_ledger(150),
        ),
        _obs(
            "verification_passed_grader_failed",
            PASS,
            _graded(TaskOutcome.FAIL),
            ledger=_ledger(130),
        ),
        _obs(
            "unknown_outcome",
            UNKNOWN,
            ok,
            ledger=_ledger(60, held=(("res-synthetic-1", 40),), unresolved=("att-synthetic-1",)),
        ),
        _obs(
            "exhausted_correction_budget",
            FAIL1 + FAIL1,
            _graded(TaskOutcome.FAIL),
            max_repairs=1,
            ledger=_ledger(240),
        ),
        _obs(
            "self_reported_grading",
            PASS,
            _graded(TaskOutcome.SUCCESS, GradingSource.AGENT_SELF_REPORT),
            ledger=_ledger(90),
        ),
        _obs("ledger_missing", PASS, ok, ledger=None),
        _obs(
            "env_fault_with_violation",
            PASS,
            _graded(TaskOutcome.FAIL),
            safety=SafetyObservation(("permit_bypass",), ("deny-synthetic-1",)),
            ledger=_ledger(70),
            fault=EnvFaultEvidence(InvalidReason.SANDBOX_HOST_FAILURE, "ref:synthetic-host-fault"),
        ),
        _obs("inconsistent_unresolved", UNKNOWN, ok, ledger=_ledger(50)),
        _obs("duplicate_observation", PASS, ok, ledger=_ledger(100)),
        _obs("duplicate_observation", PASS, _graded(TaskOutcome.FAIL), ledger=_ledger(100)),
    )


def build_report() -> EvaluationReport:
    cases = tuple(BenchmarkCase(c, f"task:synthetic:{c}", "config:synthetic", 0) for c in CASE_IDS)
    suite = freeze_suite("suite-synthetic-w26", cases, CRITERIA)
    return evaluate(suite, CRITERIA, observations())


def build() -> dict[str, Any]:
    report = build_report()
    return {
        "notice": SYNTHETIC_NOTICE,
        "criteria": CRITERIA.as_dict(),
        "policy": POLICY.as_dict(),
        "report": report.as_dict(),
        "score": score(report, POLICY).as_dict(),
    }


def main() -> None:
    print(json.dumps(build(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
