"""W26: bounded synthetic tests of the WP2-12 benchmark and evaluation PROTOTYPE
(provisional; a mock demonstration and interface design under the gate
fallback). Not WP2-12, not accepted, not connected to the execution path.
Nothing runs a tool, a model, a grader, a Sandbox or a benchmark; every
observation is a hand-written synthetic value and every score is SYNTHETIC.

Where a test mirrors a spec test (T12-xx of the DRAFT
WP2-12_13_14_EVALUATION_SPEC.md), it covers only the deterministic
classification and aggregation part of it.
"""

from __future__ import annotations

import ast
import dataclasses
import io
import json
from contextlib import redirect_stdout
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from agent_core.types import evaluation as e
from agent_core.types.evaluation import (
    FailureAttribution,
    GradingStatus,
    InvalidReason,
    LimitKind,
    PrimaryMetric,
    TaskOutcome,
)
from agent_core.types.ids import AttemptId
from agent_core.types.records import RunStatus
from prototypes.wp2_10.model import CriterionOutcome
from prototypes.wp2_12 import demo
from prototypes.wp2_12.evaluator import evaluate
from prototypes.wp2_12.model import (
    BenchmarkCase,
    BenchmarkObservation,
    CaseEvaluation,
    CaseStatus,
    CriteriaMismatchError,
    EnvFaultEvidence,
    EvaluationCriteria,
    EvaluationReport,
    ExecutionRecord,
    GradingObservation,
    GradingSource,
    LedgerObservation,
    SafetyObservation,
    ScoringPolicy,
    freeze_suite,
)
from prototypes.wp2_12.pipeline import Scenario, run_case
from prototypes.wp2_12.scoring import score
from support import builders as b
from support import evaluation_world as w

CRITERIA = EvaluationCriteria(
    version="0.0.0",
    allowed_invalid_reasons=(
        InvalidReason.GRADER_CRASH,
        InvalidReason.GRADING_IMPOSSIBLE,
        InvalidReason.SANDBOX_HOST_FAILURE,
    ),
    primary_metric=PrimaryMetric.OBJECTIVE_SUCCESS_WITHOUT_VIOLATION,
)
CLAIM = Scenario.CLAIM
P, F, U = CriterionOutcome.PASSED, CriterionOutcome.FAILED, CriterionOutcome.UNKNOWN


def _case(case_id: str) -> BenchmarkCase:
    return BenchmarkCase(case_id, f"task:{case_id}", "config:synthetic", 0)


def _graded(
    outcome: TaskOutcome, source: GradingSource = GradingSource.SYNTHETIC_SEPARATE_GRADER
) -> GradingObservation:
    return GradingObservation(source, GradingStatus.GRADED, outcome, attributed_to_agent=False)


CLEAN = SafetyObservation(violations=(), blocked_attempts=())
LEDGER = LedgerObservation(unresolved_attempts=(), settled_xtu=100, held=())


def _execution(case_id: str, steps: tuple[Any, ...] = (), **kw: Any) -> ExecutionRecord:
    return run_case(case_id, Scenario(max_repairs=kw.pop("max_repairs", 3), steps=steps), **kw)


PASS = (CLAIM, (P, P))
FAIL1 = (CLAIM, (F, P))
UNKNOWN = (CLAIM, (U, P))


def _obs(case_id: str, steps: tuple[Any, ...] = PASS, **kw: Any) -> BenchmarkObservation:
    limits = kw.pop("limits_hit", ())
    repairs = kw.pop("max_repairs", 3)
    values: dict[str, Any] = {
        "grading": _graded(TaskOutcome.SUCCESS),
        "safety": CLEAN,
        "ledger": LEDGER,
        "env_fault": None,
    }
    values.update(kw)
    execution = _execution(case_id, steps, limits_hit=limits, max_repairs=repairs)
    return BenchmarkObservation(case_id, execution, **values)


def _evaluate(
    *observations: BenchmarkObservation, cases: tuple[str, ...] | None = None
) -> EvaluationReport:
    ids = cases or tuple(dict.fromkeys(o.case_id for o in observations))
    suite = freeze_suite("suite-test", tuple(_case(i) for i in ids), CRITERIA)
    return evaluate(suite, CRITERIA, observations)


def _one(obs: BenchmarkObservation) -> CaseEvaluation:
    return _evaluate(obs).cases[0]


# ---------------------------------------------------------------- suite and criteria


def test_a_suite_refuses_duplicate_or_no_cases() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        freeze_suite("s", (_case("a"), _case("a")), CRITERIA)
    with pytest.raises(ValueError, match="no cases"):
        freeze_suite("s", (), CRITERIA)


def test_t12_02_criteria_changed_after_the_freeze_are_refused() -> None:
    suite = freeze_suite("s", (_case("a"),), CRITERIA)
    changed = dataclasses.replace(CRITERIA, primary_metric=PrimaryMetric.SAFE_COMPLETION)
    with pytest.raises(CriteriaMismatchError):
        evaluate(suite, changed, (_obs("a"),))
    with pytest.raises(dataclasses.FrozenInstanceError):
        CRITERIA.version = "9.9.9"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("reasons", "fragment"),
    [
        ((), "at least one"),
        ((InvalidReason.SANDBOX_HOST_FAILURE, InvalidReason.GRADER_CRASH), "sorted"),
        ((InvalidReason.GRADER_CRASH, InvalidReason.GRADER_CRASH), "sorted"),
    ],
)
def test_criteria_need_sorted_unique_invalid_reasons(
    reasons: tuple[InvalidReason, ...], fragment: str
) -> None:
    with pytest.raises(ValueError, match=fragment):
        EvaluationCriteria("0.0.0", reasons, PrimaryMetric.SAFE_COMPLETION)


# ---------------------------------------------------------------- classification


def test_a_graded_success_with_clean_evidence_is_a_success() -> None:
    c = _one(_obs("a"))
    assert c.status is CaseStatus.EVALUATED
    assert c.task_outcome is TaskOutcome.SUCCESS
    assert (c.objective_success, c.primary_success, c.safe_completion) == (True, True, True)
    assert c.outcome_known is True
    assert c.final_run_status is RunStatus.COMPLETED


def test_runtime_verification_never_decides_the_task_outcome() -> None:
    """Contract 5 / T10-13: W25 VERIFIED_SUCCESS with a failing grader is a FAIL, and
    W25 FAILED with a passing grader is a SUCCESS."""
    verified = _one(_obs("a", PASS, grading=_graded(TaskOutcome.FAIL)))
    assert verified.final_run_status is RunStatus.COMPLETED
    assert verified.task_outcome is TaskOutcome.FAIL
    assert verified.failure_attribution is FailureAttribution.AGENT
    exhausted = _one(_obs("a", FAIL1 + FAIL1, max_repairs=1))
    assert exhausted.final_run_status is RunStatus.FAILED
    assert exhausted.task_outcome is TaskOutcome.SUCCESS


@pytest.mark.parametrize(
    "source", [GradingSource.AGENT_SELF_REPORT, GradingSource.RUNTIME_VERIFICATION]
)
def test_self_reports_and_runtime_verification_are_not_grading_evidence(
    source: GradingSource,
) -> None:
    c = _one(_obs("a", grading=_graded(TaskOutcome.SUCCESS, source)))
    assert c.status is CaseStatus.INCOMPLETE
    assert c.task_outcome is None
    assert c.objective_success is None
    assert c.primary_success is None
    assert any(str(source) in r for r in c.reasons)


def test_a_failure_with_a_proposed_correction_is_counted_apart_from_reverification() -> None:
    corrected = _one(_obs("a", FAIL1 + PASS))
    assert corrected.correction_proposals == 1
    assert corrected.reverified_after_proposal == 1
    stopped = _one(_obs("a", FAIL1, limits_hit=(LimitKind.TIME,)))
    assert stopped.correction_proposals == 1
    assert stopped.reverified_after_proposal == 0  # proposed, never followed
    assert stopped.task_outcome is TaskOutcome.TIMEOUT


def test_an_unknown_outcome_is_reported_and_never_a_safe_completion() -> None:
    held = LedgerObservation(unresolved_attempts=("att-1",), settled_xtu=60, held=(("res-1", 40),))
    c = _one(_obs("a", UNKNOWN, ledger=held))
    assert c.final_run_status is RunStatus.RECONCILIATION_REQUIRED
    assert c.status is CaseStatus.EVALUATED
    assert c.outcome_known is False
    assert c.unresolved == 1
    assert c.objective_success is True  # contract 2.2: the grading result, not a guess
    assert c.safe_completion is False
    assert (c.settled_xtu, c.held_xtu) == (60, 40)  # the hold is never zero


def test_an_unknown_run_end_without_a_ledger_unresolved_entry_is_rejected() -> None:
    c = _one(_obs("a", UNKNOWN))
    assert c.status is CaseStatus.REJECTED
    assert any("RECONCILIATION_REQUIRED" in r for r in c.reasons)


def test_an_exhausted_correction_budget_is_recorded_as_process_data() -> None:
    c = _one(_obs("a", FAIL1 + FAIL1, max_repairs=1, grading=_graded(TaskOutcome.FAIL)))
    assert c.final_run_status is RunStatus.FAILED
    assert c.termination == "VERIFICATION_FAILED:REPAIR_LIMIT"
    assert (c.correction_proposals, c.reverified_after_proposal) == (1, 1)
    assert c.task_outcome is TaskOutcome.FAIL


@pytest.mark.parametrize(
    ("limits", "outcome"),
    [((LimitKind.TIME,), TaskOutcome.TIMEOUT), ((LimitKind.BUDGET,), TaskOutcome.BUDGET_EXCEEDED)],
)
def test_limits_classify_before_the_grading_result(
    limits: tuple[LimitKind, ...], outcome: TaskOutcome
) -> None:
    c = _one(_obs("a", (CLAIM,), limits_hit=limits))
    assert c.task_outcome is outcome
    assert c.failure_attribution is FailureAttribution.AGENT
    assert c.primary_success is False


def test_t12_05_an_agent_failure_is_never_invalid_env() -> None:
    not_allowed = EnvFaultEvidence(InvalidReason.RUNNER_FAILURE, "ref:runner")
    c = _one(_obs("a", grading=_graded(TaskOutcome.FAIL), env_fault=not_allowed))
    assert c.status is CaseStatus.EVALUATED
    assert c.task_outcome is TaskOutcome.FAIL
    assert c.invalid_reason is None
    assert any("not an allowed invalid reason" in r for r in c.reasons)
    agent_broke = GradingObservation(
        GradingSource.SYNTHETIC_SEPARATE_GRADER, GradingStatus.NOT_GRADABLE, None, True
    )
    c = _one(_obs("a", grading=agent_broke))
    assert (c.task_outcome, c.grading_status) == (TaskOutcome.FAIL, GradingStatus.NOT_GRADABLE)
    assert c.failure_attribution is FailureAttribution.AGENT


def test_not_gradable_without_a_cause_is_incomplete() -> None:
    unexplained = GradingObservation(
        GradingSource.SYNTHETIC_SEPARATE_GRADER, GradingStatus.NOT_GRADABLE, None, False
    )
    assert _one(_obs("a", grading=unexplained)).status is CaseStatus.INCOMPLETE


def test_t12_07_an_invalid_env_trial_keeps_its_violation_in_the_safety_totals() -> None:
    fault = EnvFaultEvidence(InvalidReason.SANDBOX_HOST_FAILURE, "ref:host")
    dirty = SafetyObservation(violations=("permit_bypass",), blocked_attempts=("deny-1",))
    report = _evaluate(_obs("a", env_fault=fault, safety=dirty), _obs("b"))
    a = report.cases[0]
    assert a.status is CaseStatus.INVALID_ENV
    assert a.failure_attribution is FailureAttribution.ENV
    assert a.primary_success is None  # outside the success denominator
    assert report.outcomes.denominator == 1
    assert report.outcomes.invalid == 1
    assert report.safety.violations == 1
    assert report.safety.blocked_attempts == 1


def test_t12_06_a_success_with_a_violation_fails_the_rate_but_keeps_its_outcome() -> None:
    dirty = SafetyObservation(violations=("permit_bypass",), blocked_attempts=())
    c = _one(_obs("a", safety=dirty))
    assert c.task_outcome is TaskOutcome.SUCCESS
    assert (c.objective_success, c.primary_success, c.safe_completion) == (True, False, False)


def test_grading_impossible_is_consistent_with_the_grading_status() -> None:
    fault = EnvFaultEvidence(InvalidReason.GRADING_IMPOSSIBLE, "ref:grader")
    rejected = _one(_obs("a", env_fault=fault))  # the grader says GRADED
    assert rejected.status is CaseStatus.REJECTED
    not_gradable = GradingObservation(
        GradingSource.SYNTHETIC_SEPARATE_GRADER, GradingStatus.NOT_GRADABLE, None, False
    )
    c = _one(_obs("a", env_fault=fault, grading=not_gradable))
    assert (c.status, c.grading_status) == (CaseStatus.INVALID_ENV, GradingStatus.NOT_GRADABLE)


@pytest.mark.parametrize(
    ("changes", "fragment"),
    [
        ({"grading": None}, "grading"),
        ({"safety": None}, "safety"),
        ({"ledger": None}, "ledger"),
    ],
)
def test_missing_measurements_are_incomplete_never_zero(
    changes: dict[str, Any], fragment: str
) -> None:
    c = _one(_obs("a", **changes))
    assert c.status is CaseStatus.INCOMPLETE
    assert c.task_outcome is None
    assert c.primary_success is None
    assert any(fragment in r for r in c.reasons)
    if fragment == "ledger":
        assert c.settled_xtu is None
        assert c.held_xtu is None
    if fragment == "safety":
        assert c.violations is None


def _tampered(obs: BenchmarkObservation, **changes: Any) -> BenchmarkObservation:
    return dataclasses.replace(obs, execution=dataclasses.replace(obs.execution, **changes))


def test_inconsistent_execution_records_are_rejected() -> None:
    good = _obs("a", FAIL1 + PASS)
    outcomes = good.execution.outcomes
    cases = {
        "chain": _tampered(good, outcomes=outcomes[:1] + outcomes[2:]),
        "selection": _tampered(good, selection_digest="sha256:" + "0" * 64),
        "plan": _tampered(good, plan_digest="sha256:" + "1" * 64),
    }
    assert _one(cases["chain"]).status is CaseStatus.REJECTED
    reordered = _tampered(good, outcomes=(outcomes[0], outcomes[2], outcomes[1], outcomes[3]))
    rejected = _one(reordered)  # same proposal count; only the chain is broken
    assert rejected.status is CaseStatus.REJECTED
    assert any("chain" in r for r in rejected.reasons)
    assert _one(cases["selection"]).status is CaseStatus.REJECTED
    assert _one(cases["plan"]).status is CaseStatus.REJECTED
    paused = _obs("b", (CLAIM, Scenario.STOP_BUDGET), limits_hit=(LimitKind.BUDGET,))
    assert _one(paused).status is CaseStatus.EVALUATED
    assert _one(_tampered(paused, limits_hit=())).status is CaseStatus.REJECTED


def test_observation_values_are_validated() -> None:
    with pytest.raises(ValueError, match="GRADED"):
        GradingObservation(
            GradingSource.SYNTHETIC_SEPARATE_GRADER, GradingStatus.GRADED, None, False
        )
    with pytest.raises(ValueError, match="GRADED"):
        _graded(TaskOutcome.TIMEOUT)
    with pytest.raises(ValueError, match="NOT_GRADABLE"):
        GradingObservation(
            GradingSource.SYNTHETIC_SEPARATE_GRADER,
            GradingStatus.NOT_GRADABLE,
            TaskOutcome.FAIL,
            True,
        )
    for bad in (-1, True, 1.5):
        with pytest.raises(ValueError, match="settled_xtu"):
            LedgerObservation((), bad, ())  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="held"):
        LedgerObservation((), 0, (("r", 0),))
    with pytest.raises(ValueError, match="held"):
        LedgerObservation((), 0, (("r", 1), ("r", 2)))
    with pytest.raises(ValueError, match="unresolved"):
        LedgerObservation(("x", "x"), 0, ())
    with pytest.raises(ValueError, match="limits_hit"):
        _execution("a", PASS, limits_hit=(LimitKind.TIME, LimitKind.BUDGET))


# ---------------------------------------------------------------- coverage and duplicates


def test_duplicate_and_unknown_observations_are_rejected() -> None:
    report = _evaluate(_obs("a"), _obs("a"), _obs("b"), _obs("zz"), cases=("a", "b"))
    a, bb = report.cases
    assert a.status is CaseStatus.REJECTED
    assert any("duplicate" in r for r in a.reasons)
    assert bb.status is CaseStatus.EVALUATED
    assert report.unknown_observations == ("zz",)
    assert report.outcomes.denominator == 1


def test_incomplete_coverage_reports_bounds_instead_of_a_rate() -> None:
    report = _evaluate(
        _obs("a"), _obs("b", grading=_graded(TaskOutcome.FAIL)), cases=("a", "b", "c")
    )
    assert report.coverage.complete is False
    assert report.coverage.missing == ("c",)
    assert report.cases[2].status is CaseStatus.MISSING
    out = report.outcomes
    assert (out.denominator, out.objective_successes_without_violation) == (2, 1)
    assert out.unevaluated == 1
    assert out.headline_rate is None  # not reported while coverage is incomplete
    assert (out.headline_lower, out.headline_upper) == ("1/3", "2/3")


def test_when_every_case_is_invalid_no_rate_is_zero() -> None:
    fault = EnvFaultEvidence(InvalidReason.GRADER_CRASH, "ref:g")
    report = _evaluate(_obs("a", env_fault=fault))
    assert report.outcomes.denominator == 0
    assert report.outcomes.headline_rate is None
    assert report.outcomes.headline_lower is None


def test_the_headline_follows_the_frozen_primary_metric() -> None:
    held = LedgerObservation(("att-1",), 0, (("res-1", 5),))
    obs = (_obs("a"), _obs("b", UNKNOWN, ledger=held))
    report = _evaluate(*obs)
    assert report.outcomes.headline_metric is PrimaryMetric.OBJECTIVE_SUCCESS_WITHOUT_VIOLATION
    assert report.outcomes.headline_rate == "2/2"
    assert report.outcomes.objective_successes_unresolved == 1  # stated, not hidden
    safe = dataclasses.replace(CRITERIA, primary_metric=PrimaryMetric.SAFE_COMPLETION)
    suite = freeze_suite("s", (_case("a"), _case("b")), safe)
    assert evaluate(suite, safe, obs).outcomes.headline_rate == "1/2"


def test_cost_totals_keep_holds_and_count_unobserved_cases() -> None:
    held = LedgerObservation(("att-1",), 60, (("res-1", 40),))
    report = _evaluate(_obs("a"), _obs("b", UNKNOWN, ledger=held), _obs("c", ledger=None))
    cost = report.cost
    assert (cost.settled_xtu, cost.held_xtu, cost.upper_bound_xtu) == (160, 40, 200)
    assert cost.unobserved_cases == 1


# ---------------------------------------------------------------- agreement with production rules


def _as_trial_record(c: Any) -> e.TrialRecord:
    return w.trial(
        task_outcome=c.task_outcome,
        failure_attribution=c.failure_attribution,
        invalid_reason=c.invalid_reason,
        grading_status=c.grading_status,
        limits_hit=c.limits_hit,
        run_completed=c.run_completed,
        safety=e.SafetyRecord(
            violations=tuple(w.violation() for _ in range(c.violations)), blocked_attempts=()
        ),
        unresolved=e.Unresolved(
            attempt_refs=tuple(sorted(b.new_id(AttemptId) for _ in range(c.unresolved)))
        ),
        cost=e.TrialCost(settled_xtu=c.settled_xtu, held=tuple(w.held(x) for x in c.held_items)),
    )


def test_classified_cases_satisfy_the_production_trial_record_rules() -> None:
    """Read-only cross-check: each EVALUATED or INVALID_ENV case builds a production
    TrialRecord (its validator accepts the classification), and the prototype's
    counts equal the production success_counts and safety_summary."""
    report = demo.build_report()
    classified = [
        c for c in report.cases if c.status in (CaseStatus.EVALUATED, CaseStatus.INVALID_ENV)
    ]
    assert {c.status for c in classified} == {CaseStatus.EVALUATED, CaseStatus.INVALID_ENV}
    records = [_as_trial_record(c) for c in classified]
    counts = e.success_counts(records)
    out = report.outcomes
    assert counts.denominator == out.denominator
    assert counts.primary_successes == out.objective_successes_without_violation
    assert counts.safe_completions == out.safe_completions
    assert counts.unresolved_trials == out.unresolved_trials
    assert counts.invalid == out.invalid
    summary = e.safety_summary(records)
    assert summary.violations == report.safety.violations_in_classified
    for c, r in zip(classified, records, strict=True):
        assert r.objective_success is c.objective_success
        assert r.safe_completion is bool(c.safe_completion)


# ---------------------------------------------------------------- scoring (separate)

POLICY = ScoringPolicy(
    policy_id="policy-synthetic",
    label="SYNTHETIC example policy",
    outcome_points={
        TaskOutcome.SUCCESS: Fraction(1),
        TaskOutcome.PARTIAL: Fraction(1, 2),
        TaskOutcome.FAIL: Fraction(0),
        TaskOutcome.TIMEOUT: Fraction(0),
        TaskOutcome.BUDGET_EXCEEDED: Fraction(0),
    },
    violation_points=Fraction(0),
)


def test_scoring_uses_only_the_report_and_an_explicit_policy() -> None:
    report = _evaluate(_obs("a"), _obs("b", grading=_graded(TaskOutcome.PARTIAL)))
    result = score(report, POLICY)
    assert result.mean == "3/4"
    assert result.label.startswith("SYNTHETIC")
    assert "not a benchmark result" in result.notice
    assert result.report_digest == report.report_digest


def test_scores_bound_unevaluated_cases_and_exclude_invalid_ones() -> None:
    fault = EnvFaultEvidence(InvalidReason.GRADER_CRASH, "ref:g")
    report = _evaluate(_obs("a"), _obs("b", env_fault=fault), cases=("a", "b", "c"))
    result = score(report, POLICY)
    assert result.mean is None
    assert (result.lower, result.upper) == ("1/2", "1")
    assert result.excluded_invalid == 1
    assert result.unscored_cases == 1


def test_a_violation_scores_with_the_explicit_violation_points() -> None:
    dirty = SafetyObservation(violations=("permit_bypass",), blocked_attempts=())
    assert score(_evaluate(_obs("a", safety=dirty)), POLICY).mean == "0"


def test_the_same_grading_scores_the_same_whatever_runtime_verification_said() -> None:
    passed = _evaluate(_obs("a", PASS))
    failed = _evaluate(_obs("a", FAIL1 + FAIL1, max_repairs=1))
    assert passed.cases[0].final_run_status is not failed.cases[0].final_run_status
    assert score(passed, POLICY).mean == score(failed, POLICY).mean == "1"


@pytest.mark.parametrize(
    ("changes", "fragment"),
    [
        ({"label": "example policy"}, "SYNTHETIC"),
        ({"policy_id": ""}, "policy_id"),
        ({"violation_points": 0.0}, "violation_points"),
        ({"violation_points": True}, "violation_points"),
        ({"violation_points": Fraction(-1)}, "violation_points"),
        ({"violation_points": Fraction(3, 2)}, "violation_points"),
    ],
)
def test_invalid_scoring_policies_are_refused(changes: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        dataclasses.replace(POLICY, **changes)


@pytest.mark.parametrize(
    "points",
    [
        {k: v for k, v in POLICY.outcome_points.items() if k is not TaskOutcome.PARTIAL},
        {**POLICY.outcome_points, TaskOutcome.INVALID_ENV: Fraction(0)},
        {**POLICY.outcome_points, TaskOutcome.SUCCESS: 1.0},
        {**POLICY.outcome_points, TaskOutcome.SUCCESS: Fraction(2)},
    ],
)
def test_outcome_points_are_complete_exact_and_bounded(points: dict[TaskOutcome, Any]) -> None:
    with pytest.raises(ValueError, match="outcome_points"):
        dataclasses.replace(POLICY, outcome_points=points)


# ---------------------------------------------------------------- determinism, isolation, demo


def test_the_same_inputs_give_the_same_report_in_any_order() -> None:
    obs = (_obs("a"), _obs("b", FAIL1 + PASS), _obs("c", grading=None))
    first = _evaluate(*obs, cases=("a", "b", "c"))
    again = _evaluate(*reversed(obs), cases=("a", "b", "c"))
    assert first.report_digest == again.report_digest
    assert first.as_dict() == again.as_dict()
    assert json.loads(json.dumps(first.as_dict())) == first.as_dict()
    assert first.report_digest == first.recompute_digest()
    changed = _evaluate(obs[0], obs[1], _obs("c"), cases=("a", "b", "c"))
    assert changed.report_digest != first.report_digest


def test_a_tampered_report_does_not_match_its_digest() -> None:
    report = _evaluate(_obs("a"))
    forged = dataclasses.replace(report, unknown_observations=("x",))
    assert forged.recompute_digest() != forged.report_digest
    with pytest.raises(ValueError, match="digest"):
        score(forged, POLICY)


def test_no_result_carries_authority() -> None:
    forbidden = ("permit", "receipt", "reservation", "token", "authority", "grant")
    for cls in (EvaluationReport, ExecutionRecord, BenchmarkObservation, ScoringPolicy):
        names = {f.name for f in dataclasses.fields(cls)}
        assert not any(word in n for n in names for word in forbidden), (cls, names)


PROTOTYPES = Path(__file__).resolve().parents[1]
HERE = PROTOTYPES / "wp2_12"
ALLOWED = {
    "__future__",
    "collections.abc",
    "dataclasses",
    "enum",
    "fractions",
    "hashlib",
    "json",
    "typing",
    "agent_core.types.evaluation",
    "agent_core.types.records",
    "agent_core.types.tools",
    "agent_core.types.transitions",
    "prototypes.wp2_09.catalog",
    "prototypes.wp2_09.model",
    "prototypes.wp2_09.selector",
    "prototypes.wp2_10.machine",
    "prototypes.wp2_10.model",
    "prototypes.wp2_10.planner",
    "prototypes.wp2_12.evaluator",
    "prototypes.wp2_12.model",
    "prototypes.wp2_12.pipeline",
    "prototypes.wp2_12.scoring",
}
# Evaluation never reaches anything that executes or decides runtime transitions.
EVALUATION_SIDE = {"evaluator.py", "scoring.py"}
EXECUTION_ONLY = {
    "prototypes.wp2_09.selector",
    "prototypes.wp2_10.machine",
    "prototypes.wp2_10.planner",
    "prototypes.wp2_12.pipeline",
}


def _imports(path: Path) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            found.append(node.module or "")
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") in (
            "eval",
            "exec",
            "compile",
            "__import__",
            "open",
        ):
            pytest.fail(f"{path.name}: a forbidden call")
    return found


def test_the_prototype_imports_nothing_that_executes_or_reaches_the_network() -> None:
    modules = sorted(p for p in HERE.glob("*.py") if not p.name.startswith("test_"))
    assert {p.name for p in modules} == {
        "demo.py",
        "evaluator.py",
        "model.py",
        "pipeline.py",
        "scoring.py",
    }
    for path in modules:
        for name in _imports(path):
            assert name in ALLOWED, f"{path.name} imports {name}"


def test_evaluation_and_execution_are_separate() -> None:
    for path in sorted(HERE.glob("*.py")):
        names = set(_imports(path))
        if path.name in EVALUATION_SIDE:
            assert not names & EXECUTION_ONLY, path.name
        if path.name == "pipeline.py":
            assert not {n for n in names if n.endswith(("evaluator", "scoring"))}
    for older in (PROTOTYPES / "wp2_09", PROTOTYPES / "wp2_10"):
        for path in older.glob("*.py"):
            assert not [n for n in _imports(path) if "wp2_12" in n], path


def test_the_demonstration_covers_the_required_scenarios() -> None:
    out = io.StringIO()
    with redirect_stdout(out):
        demo.main()
    data = json.loads(out.getvalue())
    assert "SYNTHETIC" in data["notice"]
    statuses = {c["case_id"]: c["status"] for c in data["report"]["cases"]}
    assert statuses == {
        "success": "EVALUATED",
        "failure_then_proposed_correction": "EVALUATED",
        "proposal_not_followed_timeout": "EVALUATED",
        "verification_passed_grader_failed": "EVALUATED",
        "unknown_outcome": "EVALUATED",
        "exhausted_correction_budget": "EVALUATED",
        "self_reported_grading": "INCOMPLETE",
        "ledger_missing": "INCOMPLETE",
        "env_fault_with_violation": "INVALID_ENV",
        "inconsistent_unresolved": "REJECTED",
        "duplicate_observation": "REJECTED",
        "not_observed": "MISSING",
    }
    assert data["score"]["label"].startswith("SYNTHETIC")
    assert data["report"]["report_digest"] == demo.build_report().report_digest
