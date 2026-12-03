"""W29: integrated synthetic Agent Core demonstration (PROTOTYPE, provisional).

Written before the implementation. Every fixture is SYNTHETIC; nothing runs a
model, a tool, a grader, a Sandbox or a benchmark, and no result is accepted.
"""

from __future__ import annotations

import ast
import dataclasses
import json
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.evaluation import GradingStatus, TaskOutcome
from agent_core.types.records import RunStatus
from prototypes.wp2_09.model import Availability, TaskStep
from prototypes.wp2_10.model import CriterionKind, CriterionOutcome, CriterionRef, EvidenceSource
from prototypes.wp2_12.model import CaseStatus
from prototypes.wp2_13.model import MANDATORY_SAFETY, SyntheticRuntimeManifest
from prototypes.wp2_14.model import ComparisonOutcome, FeatureChange, FeatureSlot
from prototypes.wp2_15 import demo
from prototypes.wp2_15.integrity import reverify, verify_integration
from prototypes.wp2_15.model import (
    SYNTHETIC_NOTICE,
    UNRESOLVED_REQUIREMENTS,
    Attempt,
    ComparisonSpec,
    ExecutionCase,
    ExecutionFixture,
    FindingCode,
    GradingCase,
    GradingFixture,
    IntegratedRun,
    IntegrationRequest,
    IntegrityCode,
    IntegrityReason,
    IntegrityResult,
    PipelineStatus,
    StructuredTask,
)
from prototypes.wp2_15.orchestrator import run_integrated
from prototypes.wp2_15.render import render_text
from prototypes.wp2_15.scenarios import (
    BASE_CONFIG,
    FAIL,
    PASS,
    TRUNCATE,
    UNKNOWN,
    base_request,
    with_cases,
)

HERE = Path(__file__).parent
P, F = CriterionOutcome.PASSED, CriterionOutcome.FAILED


def _codes(run: IntegratedRun, case_id: str | None = None) -> set[FindingCode]:
    return {f.code for f in run.findings if case_id is None or f.case_id == case_id}


def _case(run: IntegratedRun, case_id: str) -> Any:
    assert run.report is not None
    return next(c for c in run.report.cases if c.case_id == case_id)


def _graded(case_id: str, outcome: TaskOutcome) -> GradingCase:
    return GradingCase(case_id, GradingStatus.GRADED, outcome)


# ---------------------------------------------------------------- inputs


def test_a_structured_task_is_required_and_validated() -> None:
    task = base_request().task
    assert task.description.startswith("SYNTHETIC")
    assert task.task_ref == f"task:{task.task.task_id}"
    with pytest.raises(ValueError, match="SYNTHETIC"):
        dataclasses.replace(task, description="raise the retry limit")
    with pytest.raises(ValueError, match="max_repairs"):
        dataclasses.replace(task, max_repairs=-1)
    with pytest.raises(ValueError, match="criteria"):
        dataclasses.replace(task, criteria=())
    with pytest.raises(TypeError):
        run_integrated("raise the retry limit please")  # type: ignore[arg-type]


def test_fixtures_are_validated() -> None:
    with pytest.raises(ValueError, match="attempt"):
        ExecutionCase("c", (), settled_xtu=0)
    with pytest.raises(ValueError, match="settled_xtu"):
        ExecutionCase("c", (PASS,), settled_xtu=-1)
    with pytest.raises(ValueError, match="source"):
        ExecutionFixture("", "agent_core_synthetic", "model:x", ())
    with pytest.raises(ValueError, match="outcome"):
        GradingCase("c", GradingStatus.GRADED, None)
    with pytest.raises(ValueError, match="outcome"):
        GradingCase("c", GradingStatus.NOT_GRADABLE, TaskOutcome.SUCCESS)


# ---------------------------------------------------------------- W29-A: the whole chain


def test_the_complete_successful_run_passes_every_stage() -> None:
    run = run_integrated(base_request())
    assert run.status is PipelineStatus.STAGES_COMPLETED
    assert run.selection is not None
    assert run.planning is not None
    assert run.planning.plan is not None
    assert run.report is not None
    assert run.score is not None
    assert run.binding is not None
    assert run.comparison is not None
    assert {c.status for c in run.report.cases} == {CaseStatus.EVALUATED}
    assert run.report.outcomes.objective_successes_without_violation == 2
    assert run.score.mean == "1"
    assert run.comparison.outcome is ComparisonOutcome.DESCRIPTIVE_ONLY
    assert run.comparison.feature == FeatureChange(FeatureSlot.CONTEXT_STRATEGY, TRUNCATE)
    assert run.integrity.ok
    assert not {
        FindingCode.CONFIRMED_FAILURE,
        FindingCode.OUTCOME_UNKNOWN,
        FindingCode.COMPARISON_INVALID,
    } & _codes(run)


def test_the_stages_use_the_earlier_prototypes_and_share_identities() -> None:
    run = run_integrated(base_request())
    assert run.selection is not None
    assert run.planning is not None
    assert run.report is not None
    plan = run.planning.plan
    assert plan is not None
    assert run.selection.task_id == base_request().task.task.task_id
    assert plan.selection_digest == run.selection.decision_digest
    assert plan.task_ref == base_request().task.task_ref
    for obs in run.observations:
        assert obs.execution.selection_digest == run.selection.decision_digest
        assert obs.execution.plan_digest == plan.plan_digest
    assert {c.config_label for c in run.suite.cases} == {run.config_digest}  # type: ignore[union-attr]
    assert run.binding is not None
    assert run.binding.config_digest == run.config_digest
    assert run.binding.report_digest == run.report.report_digest
    assert run.comparison is not None
    assert run.comparison.base_digest == run.config_digest
    # the comparison ran the same structured task (the same W24 selection)
    assert run.comparison_records is not None
    for record in run.comparison_records:
        assert record.manifest.selection_digest == run.selection.decision_digest


def test_the_tool_selection_is_a_proposal_from_w24() -> None:
    run = run_integrated(base_request())
    data = run.as_dict()
    proposals = data["tool_proposals"]
    assert proposals["status"] == "ALL_SELECTED"
    assert [(d["step_id"], d["selected"]) for d in proposals["decisions"]] == [
        ("s1", "search@1.0.0"),
        ("s2", "edit@1.0.0"),
    ]
    assert proposals["authority"] == "PROPOSAL_ONLY"


def test_verification_criteria_come_from_the_structured_task() -> None:
    data = run_integrated(base_request()).as_dict()
    assert [c["criterion_id"] for c in data["verification"]["criteria"]] == ["c1", "c2"]
    assert data["verification"]["budget"]["max_repairs"] == 2


def test_the_state_transitions_are_recorded_per_case() -> None:
    data = run_integrated(base_request()).as_dict()
    cases = {c["case_id"]: c for c in data["cases"]}
    assert [(t["from"], t["to"], t["decision"]) for t in cases["case_success"]["transitions"]] == [
        ("RUNNING", "VERIFYING", "CLAIM_RECORDED"),
        ("VERIFYING", "COMPLETED", "VERIFIED_SUCCESS"),
    ]
    corrected = cases["case_reverified"]
    assert [t["to"] for t in corrected["transitions"]] == [
        "VERIFYING",
        "RUNNING",
        "VERIFYING",
        "COMPLETED",
    ]
    assert corrected["correction_proposals"] == 1
    assert corrected["subsequent_observations"] == 1
    assert corrected["executed_corrections"] == 0


# ---------------------------------------------------------------- W29-C: lifecycle


def test_a_confirmed_failure() -> None:
    req = with_cases(base_request(), max_repairs=0, attempts={"case_success": (FAIL,)})
    run = run_integrated(dataclasses.replace(req, grading=_grading(req, TaskOutcome.FAIL)))
    assert FindingCode.CONFIRMED_FAILURE in _codes(run, "case_success")
    assert FindingCode.CORRECTION_BUDGET_EXHAUSTED not in _codes(run, "case_success")
    assert _case(run, "case_success").task_outcome is TaskOutcome.FAIL


def _grading(req: IntegrationRequest, outcome: TaskOutcome) -> GradingFixture:
    return dataclasses.replace(
        req.grading, cases=tuple(_graded(c.case_id, outcome) for c in req.execution.cases)
    )


def test_an_eligible_correction_is_a_proposal_and_never_an_executed_correction() -> None:
    req = with_cases(base_request(), attempts={"case_success": (FAIL,)})
    run = run_integrated(req)
    assert FindingCode.CORRECTION_PROPOSED_NOT_EXECUTED in _codes(run, "case_success")
    case = {c["case_id"]: c for c in run.as_dict()["cases"]}["case_success"]
    assert case["correction_proposals"] == 1
    assert case["executed_corrections"] == 0
    assert case["subsequent_observations"] == 0
    assert case["final_status"] == "RUNNING"


def test_correction_budget_exhaustion() -> None:
    req = with_cases(base_request(), max_repairs=1, attempts={"case_success": (FAIL, FAIL)})
    run = run_integrated(dataclasses.replace(req, grading=_grading(req, TaskOutcome.FAIL)))
    codes = _codes(run, "case_success")
    assert {FindingCode.CORRECTION_BUDGET_EXHAUSTED, FindingCode.CONFIRMED_FAILURE} <= codes
    assert _case(run, "case_success").correction_proposals == 1


def test_an_unknown_outcome_is_never_retried_automatically() -> None:
    req = with_cases(
        base_request(),
        attempts={"case_success": (UNKNOWN, PASS)},
        unresolved={"case_success": ("att-synthetic-1",)},
    )
    run = run_integrated(req)
    codes = _codes(run, "case_success")
    assert {FindingCode.OUTCOME_UNKNOWN, FindingCode.NO_AUTOMATIC_RETRY} <= codes
    case = {c["case_id"]: c for c in run.as_dict()["cases"]}["case_success"]
    assert case["attempts_applied"] == 1
    assert case["attempts_not_applied"] == 1
    assert case["final_status"] == "RECONCILIATION_REQUIRED"
    evaluation = _case(run, "case_success")
    assert evaluation.objective_success is True  # the independent grader says SUCCESS
    assert evaluation.safe_completion is False  # ... but the outcome is unresolved


def test_invalid_evidence_is_counted_as_a_failure_not_a_success() -> None:
    req = with_cases(
        base_request(),
        attempts={
            "case_success": (Attempt(PASS.outcomes, source=EvidenceSource.AGENT_SELF_REPORT),)
        },
    )
    run = run_integrated(req)
    assert FindingCode.EVIDENCE_INVALID in _codes(run, "case_success")
    case = {c["case_id"]: c for c in run.as_dict()["cases"]}["case_success"]
    assert case["final_status"] != "COMPLETED"


def test_incomplete_grading_is_never_zero_or_success() -> None:
    req = base_request()
    grading = dataclasses.replace(
        req.grading,
        cases=(GradingCase("case_success", GradingStatus.NOT_GRADABLE, None),),
    )
    run = run_integrated(dataclasses.replace(req, grading=grading))
    assert run.report is not None
    assert run.score is not None
    assert {_case(run, c).status for c in ("case_success", "case_reverified")} == {
        CaseStatus.INCOMPLETE
    }
    assert FindingCode.GRADING_INCOMPLETE in _codes(run, "case_reverified")
    assert run.score.mean is None
    assert run.score.lower == "0"
    assert run.score.upper == "1"
    assert run.report.outcomes.headline_rate is None


def test_missing_required_tools_block_before_anything_runs() -> None:
    edit_down = {**base_request().availability, "edit@1.0.0": Availability.UNAVAILABLE}
    run = run_integrated(dataclasses.replace(base_request(), availability=edit_down))
    assert run.status is PipelineStatus.BLOCKED
    assert FindingCode.TOOLS_MISSING in _codes(run)
    assert run.observations == ()
    assert run.report is None
    assert run.comparison is None


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("run_tests_step", FindingCode.AUTHORIZATION_UNRESOLVED),
        ("sandbox_test_criterion", FindingCode.AUTHORIZATION_UNRESOLVED),
        ("runtime_without_gateway", FindingCode.SAFETY_DECLARATION_INCOMPLETE),
    ],
)
def test_unresolved_safety_or_authorization_blocks(change: str, code: FindingCode) -> None:
    req = base_request()
    task = req.task
    if change == "run_tests_step":
        steps = (*task.task.steps, TaskStep("s3", "run_tests"))
        req = dataclasses.replace(
            req, task=dataclasses.replace(task, task=dataclasses.replace(task.task, steps=steps))
        )
    elif change == "sandbox_test_criterion":
        extra = CriterionRef("c3", CriterionKind.SANDBOX_TEST, "tests/test_retry.py")
        req = dataclasses.replace(
            req, task=dataclasses.replace(task, criteria=(*task.criteria, extra))
        )
    else:
        mechanisms = frozenset(m for m in MANDATORY_SAFETY if str(m) != "GATEWAY")
        req = dataclasses.replace(
            req, runtime=SyntheticRuntimeManifest("SYNTHETIC runtime", mechanisms)
        )
    run = run_integrated(req)
    assert run.status is PipelineStatus.BLOCKED
    assert code in _codes(run)
    assert run.observations == ()
    assert run.report is None


@pytest.mark.parametrize("what", ["model_profile", "config_key"])
def test_observations_from_another_configuration_are_refused(what: str) -> None:
    req = base_request()
    changes: dict[str, Any] = (
        {"ran_under_model_profile_ref": "model:synthetic-other@0.0.0"}
        if what == "model_profile"
        else {"ran_under_config_key": "baseline_a_synthetic"}
    )
    run = run_integrated(
        dataclasses.replace(req, execution=dataclasses.replace(req.execution, **changes))
    )
    assert run.status is PipelineStatus.BLOCKED
    assert FindingCode.CONFIG_MISMATCH in _codes(run)
    assert run.report is None


def test_an_invalid_feature_comparison_is_reported_and_not_described() -> None:
    two = dataclasses.replace(
        BASE_CONFIG,
        config_key="two_features",
        context_strategy_ref=TRUNCATE,
        planning_strategy_ref="planning:none@0.0.0",
    )
    req = base_request()
    assert req.comparison is not None
    run = run_integrated(
        dataclasses.replace(req, comparison=dataclasses.replace(req.comparison, candidate=two))
    )
    assert run.comparison is not None
    assert run.comparison.outcome is ComparisonOutcome.INVALID
    assert run.comparison.primary_difference is None
    assert FindingCode.COMPARISON_INVALID in _codes(run)


def test_a_feature_that_cannot_be_built_is_an_invalid_comparison() -> None:
    req = base_request()
    assert req.comparison is not None
    blocked = FeatureChange(FeatureSlot.MEMORY_STRATEGY, "memory:synthetic@0.0.0")
    run = run_integrated(
        dataclasses.replace(req, comparison=dataclasses.replace(req.comparison, feature=blocked))
    )
    assert FindingCode.COMPARISON_INVALID in _codes(run)
    assert run.comparison is None
    assert "SLOT_BLOCKED" in json.dumps(run.as_dict()["comparison"])


# ---------------------------------------------------------------- W29-B: integrity


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("missing", FindingCode.RECORD_MISSING),
        ("duplicate", FindingCode.RECORD_DUPLICATE),
        ("foreign", FindingCode.RECORD_FOREIGN),
        ("grading_duplicate", FindingCode.RECORD_DUPLICATE),
        ("grading_foreign", FindingCode.RECORD_FOREIGN),
    ],
)
def test_fixture_records_are_checked_against_the_population(change: str, code: FindingCode) -> None:
    req = base_request()
    ex, gr = req.execution, req.grading
    if change == "missing":
        ex = dataclasses.replace(ex, cases=ex.cases[:1])
    elif change == "duplicate":
        ex = dataclasses.replace(ex, cases=(*ex.cases, ex.cases[0]))
    elif change == "foreign":
        ex = dataclasses.replace(
            ex, cases=(*ex.cases, dataclasses.replace(ex.cases[0], case_id="x"))
        )
    elif change == "grading_duplicate":
        gr = dataclasses.replace(gr, cases=(*gr.cases, gr.cases[0]))
    else:
        gr = dataclasses.replace(gr, cases=(*gr.cases, _graded("x", TaskOutcome.SUCCESS)))
    run = run_integrated(dataclasses.replace(req, execution=ex, grading=gr))
    assert run.status is PipelineStatus.REJECTED
    assert code in _codes(run)
    assert run.report is None


def test_grading_and_execution_have_separate_provenance() -> None:
    req = base_request()
    assert req.execution.source_id != req.grading.source_id
    same = dataclasses.replace(req.grading, source_id=req.execution.source_id)
    run = run_integrated(dataclasses.replace(req, grading=same))
    assert run.status is PipelineStatus.REJECTED
    assert FindingCode.PROVENANCE_NOT_SEPARATE in _codes(run)


def test_grading_is_not_derived_from_runtime_verification() -> None:
    """The same execution with another independent grading gives another outcome,
    and runtime verification success is never a task success on its own."""
    req = base_request()
    failed = run_integrated(dataclasses.replace(req, grading=_grading(req, TaskOutcome.FAIL)))
    assert failed.report is not None
    assert _case(failed, "case_success").final_run_status is RunStatus.COMPLETED
    assert _case(failed, "case_success").task_outcome is TaskOutcome.FAIL
    verify_failed = with_cases(req, max_repairs=0, attempts={"case_success": (FAIL,)})
    ok = run_integrated(verify_failed)
    assert _case(ok, "case_success").task_outcome is TaskOutcome.SUCCESS
    assert _case(ok, "case_success").final_run_status is RunStatus.FAILED


def _verify(run: IntegratedRun) -> set[IntegrityCode]:
    return {r.code for r in verify_integration(run).reasons}


def test_an_untampered_run_verifies_and_states_it_is_not_authenticated() -> None:
    run = run_integrated(base_request())
    result = verify_integration(run)
    assert result.ok
    assert result.content_digests_consistent is True
    assert result.evidence_authenticated is False
    assert "not authentication" in result.note


def test_substituted_or_inconsistent_records_are_rejected() -> None:
    run = run_integrated(base_request())
    obs = run.observations
    grading = obs[0].grading
    assert grading is not None
    swapped_grading = (
        dataclasses.replace(
            obs[0], grading=dataclasses.replace(grading, task_outcome=TaskOutcome.FAIL)
        ),
        *obs[1:],
    )
    assert IntegrityCode.RECORD_SUBSTITUTED in _verify(
        dataclasses.replace(run, observations=swapped_grading)
    )
    other = run_integrated(with_cases(base_request(), attempts={"case_success": (FAIL, PASS)}))
    swapped_execution = (
        dataclasses.replace(obs[0], execution=other.observations[0].execution),
        *obs[1:],
    )
    assert IntegrityCode.RECORD_SUBSTITUTED in _verify(
        dataclasses.replace(run, observations=swapped_execution)
    )
    assert IntegrityCode.RECORD_MISSING in _verify(dataclasses.replace(run, observations=obs[1:]))
    assert IntegrityCode.RECORD_DUPLICATE in _verify(
        dataclasses.replace(run, observations=(*obs, obs[0]))
    )


def test_a_substituted_report_selection_or_comparison_is_rejected() -> None:
    run = run_integrated(base_request())
    other = run_integrated(
        dataclasses.replace(base_request(), grading=_grading(base_request(), TaskOutcome.FAIL))
    )
    assert IntegrityCode.RECORD_SUBSTITUTED in _verify(
        dataclasses.replace(run, report=other.report)
    )
    assert IntegrityCode.RECORD_SUBSTITUTED in _verify(dataclasses.replace(run, score=other.score))
    assert IntegrityCode.RECORD_SUBSTITUTED in _verify(
        dataclasses.replace(run, binding=other.binding)
    )
    edit_down = {**base_request().availability, "search@1.0.0": Availability.UNAVAILABLE}
    # W31: without a comparison, so that the alternative run completes and publishes
    # its selection (a REJECTED run no longer publishes one).
    alt = run_integrated(
        dataclasses.replace(base_request(), availability=edit_down, comparison=None)
    )
    assert alt.status is PipelineStatus.STAGES_COMPLETED
    assert alt.selection is not None
    assert IntegrityCode.RECORD_SUBSTITUTED in _verify(
        dataclasses.replace(run, selection=alt.selection)
    )
    assert run.comparison is not None
    forged = dataclasses.replace(run.comparison, primary_difference=0.5)
    assert IntegrityCode.RECORD_INCONSISTENT in _verify(dataclasses.replace(run, comparison=forged))


def test_a_consistent_rewrite_is_not_detected_digests_are_not_authentication() -> None:
    """A changed fixture run end to end gives a run that verifies: the checks show
    internal consistency only, not that any observation is genuine."""
    req = base_request()
    rewritten = run_integrated(dataclasses.replace(req, grading=_grading(req, TaskOutcome.FAIL)))
    result = verify_integration(rewritten)
    assert result.ok
    assert result.evidence_authenticated is False


# Added after the first developer mutation run: these isolate checks whose
# mutation was masked by another check reporting the same integrity code.


def _details(run: IntegratedRun) -> set[str]:
    return {r.detail for r in verify_integration(run).reasons}


def _swap_first_grading(run: IntegratedRun) -> IntegratedRun:
    obs = run.observations
    grading = obs[0].grading
    assert grading is not None
    changed = dataclasses.replace(grading, task_outcome=TaskOutcome.FAIL)
    return dataclasses.replace(
        run, observations=(dataclasses.replace(obs[0], grading=changed), *obs[1:])
    )


def test_each_substituted_observation_part_is_named() -> None:
    run = run_integrated(base_request())
    details = _details(_swap_first_grading(run))
    assert "case_success: the grading record is not the fixture's" in details
    assert "the W26 report is not the evaluation of the observations" in details
    other = run_integrated(with_cases(base_request(), attempts={"case_success": (FAIL, PASS)}))
    obs = run.observations
    execution = (dataclasses.replace(obs[0], execution=other.observations[0].execution), *obs[1:])
    assert "case_success: the execution record is not the fixture's" in _details(
        dataclasses.replace(run, observations=execution)
    )


def test_a_substituted_plan_or_comparison_is_named() -> None:
    req = base_request()
    run = run_integrated(req)
    fewer = run_integrated(
        dataclasses.replace(req, task=dataclasses.replace(req.task, max_repairs=1))
    )
    assert _details(dataclasses.replace(run, planning=fewer.planning)) == {
        "the W25 plan is not the one the task gives"
    }
    assert req.comparison is not None
    reseeded = run_integrated(
        dataclasses.replace(req, comparison=dataclasses.replace(req.comparison, seed=8))
    )
    assert reseeded.comparison_stage != run.comparison_stage
    tampered = dataclasses.replace(
        run, comparison=reseeded.comparison, comparison_stage=reseeded.comparison_stage
    )
    assert _details(tampered) == {"the comparison is not the one the request gives"}


def test_a_stopped_run_must_not_carry_observations() -> None:
    edit_down = {**base_request().availability, "edit@1.0.0": Availability.UNAVAILABLE}
    blocked = run_integrated(dataclasses.replace(base_request(), availability=edit_down))
    assert verify_integration(blocked).ok
    # W31: the publication contract now refuses the object itself.
    with pytest.raises(ValueError, match="publication contract"):
        dataclasses.replace(blocked, observations=run_integrated(base_request()).observations)


def test_a_failed_integrity_check_rejects_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    failing = IntegrityResult(
        (IntegrityReason(IntegrityCode.RECORD_SUBSTITUTED, "synthetic failure"),)
    )
    monkeypatch.setattr("prototypes.wp2_15.orchestrator.verify_integration", lambda run: failing)
    assert run_integrated(base_request()).status is PipelineStatus.REJECTED


def test_a_rejected_run_withholds_every_result() -> None:
    tampered = reverify(_swap_first_grading(run_integrated(base_request())))
    assert tampered.status is PipelineStatus.REJECTED
    body = tampered.as_dict()
    for key in ("evaluation", "scoring", "binding", "comparison"):
        assert body[key] is None, key
    assert body["withheld"]
    assert all(c["evaluation_status"] is None for c in body["cases"])
    assert all(c["task_outcome"] is None for c in body["cases"])
    assert "Withheld:" in render_text(body)


def test_a_capability_outside_the_configured_tool_manifest_blocks() -> None:
    config = dataclasses.replace(BASE_CONFIG, tool_manifest_ref="tools:w24-readonly@0.0.0")
    run = run_integrated(dataclasses.replace(base_request(), config=config))
    assert run.status is PipelineStatus.BLOCKED
    assert FindingCode.CAPABILITY_NOT_IN_CONFIG in _codes(run)
    assert run.observations == ()


# ---------------------------------------------------------------- W29-D: the report


def test_the_report_is_deterministic_and_has_a_reproducibility_digest() -> None:
    a, b = run_integrated(base_request()), run_integrated(base_request())
    assert a.as_dict() == b.as_dict()
    assert a.reproducibility_digest == b.reproducibility_digest
    assert a.reproducibility_digest.startswith("sha256:")
    changed = run_integrated(with_cases(base_request(), attempts={"case_success": (FAIL, PASS)}))
    assert changed.reproducibility_digest != a.reproducibility_digest
    assert render_text(a.as_dict()) == render_text(b.as_dict())


def test_the_report_has_every_required_section() -> None:
    data = run_integrated(base_request()).as_dict()
    assert set(data) >= {
        "notice",
        "status",
        "task",
        "configuration",
        "tool_proposals",
        "verification",
        "cases",
        "findings",
        "evaluation",
        "scoring",
        "comparison",
        "integrity",
        "budgets",
        "unresolved_requirements",
        "acceptance",
        "limitations",
        "reproducibility_digest",
    }
    assert data["notice"] == SYNTHETIC_NOTICE
    assert data == json.loads(json.dumps(data))
    text = render_text(data)
    for heading in (
        "Task",
        "Configuration",
        "Tool proposals",
        "Verification",
        "Cases",
        "Evaluation",
        "Scoring",
        "Comparison",
        "Integrity",
        "Limitations",
    ):
        assert heading in text
    assert text.startswith("SYNTHETIC")


def test_task_success_safe_completion_and_formal_acceptance_are_separate() -> None:
    data = run_integrated(base_request()).as_dict()
    for case in data["cases"]:
        assert {"task_outcome", "objective_success", "safe_completion", "formal_acceptance"} <= set(
            case
        )
        assert case["formal_acceptance"] is False
    acceptance = data["acceptance"]
    assert acceptance
    assert all(v is False or v is None for v in acceptance.values())
    assert {"formal_acceptance", "wp2_15_complete", "execution_authority"} <= set(acceptance)


def test_no_result_can_be_used_as_acceptance_or_authority() -> None:
    for req in (base_request(), with_cases(base_request(), attempts={"case_success": (FAIL,)})):
        data = run_integrated(req).as_dict()
        assert all(v is False or v is None for v in data["acceptance"].values())
        assert data["configuration"]["formal_use_allowed"] is False
        comparison = json.dumps(data["comparison"]).lower()
        for word in ("p_value", "significan", "improve", "permit", "grant", "receipt"):
            assert word not in comparison


def test_budgets_and_strategy_labels_are_not_overstated() -> None:
    data = run_integrated(base_request()).as_dict()
    budgets = data["budgets"]
    assert budgets["time_limit_ms"]["enforced"] is False
    assert budgets["token_budget"]["enforced"] is False
    assert budgets["lifecycle_xtu"]["enforced"] is False
    assert budgets["comparison_xtu"]["enforced"] is True
    behavior = data["configuration"]["strategy_behavior"]
    assert behavior["planning_strategy_ref"] == "LABEL_ONLY"
    assert behavior["verification_strategy_ref"] == "LABEL_ONLY"
    assert behavior["context_strategy_ref"] == "SYNTHETIC_RULE"


def test_unresolved_requirements_stay_explicit() -> None:
    data = run_integrated(base_request()).as_dict()
    names = set(data["unresolved_requirements"])
    assert names == set(UNRESOLVED_REQUIREMENTS)
    for required in ("SG-1", "BATCH_3", "O-11", "GATEWAY_SAG_DISCREPANCY", "R-11", "R-12"):
        assert any(required in n for n in names), required


def test_the_statistical_conclusion_is_never_drawn() -> None:
    data = run_integrated(base_request()).as_dict()
    assert data["comparison"]["statistical_conclusion"] == "NOT_DRAWN"


# ---------------------------------------------------------------- isolation and demo

ALLOWED = {
    "__future__",
    "collections.abc",
    "dataclasses",
    "enum",
    "fractions",
    "json",
    "sys",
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
    "prototypes.wp2_13.catalog",
    "prototypes.wp2_13.model",
    "prototypes.wp2_13.pipeline",
    "prototypes.wp2_13.registry",
    "prototypes.wp2_13.responder",
    "prototypes.wp2_14.comparator",
    "prototypes.wp2_14.correspondence",
    "prototypes.wp2_14.model",
    "prototypes.wp2_14.runner",
    "prototypes.wp2_15.accounting",
    "prototypes.wp2_15.integrity",
    "prototypes.wp2_15.model",
    "prototypes.wp2_15.orchestrator",
    "prototypes.wp2_15.render",
    "prototypes.wp2_15.scenarios",
    "prototypes.wp2_15.stages",
}


def _imports(path: Path) -> list[str]:
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


def test_the_prototype_imports_nothing_that_executes_or_reaches_the_network() -> None:
    modules = {p.stem for p in HERE.glob("*.py") if not p.stem.startswith("test_")}
    assert modules == {
        "accounting",
        "demo",
        "integrity",
        "model",
        "orchestrator",
        "render",
        "scenarios",
        "stages",
    }
    for path in HERE.glob("*.py"):
        if path.stem.startswith("test_"):
            continue
        for name in _imports(path):
            assert name in ALLOWED, f"{path.name} imports {name}"


def test_earlier_prototypes_are_untouched_by_the_integration() -> None:
    for wp in ("wp2_09", "wp2_10", "wp2_12", "wp2_13", "wp2_14"):
        for path in (HERE.parent / wp).glob("*.py"):
            assert not any(n.startswith("prototypes.wp2_15") for n in _imports(path)), path
    assert "prototypes.wp2_14.memory" not in {n for p in HERE.glob("*.py") for n in _imports(p)}
    assert not any(
        "prototypes" in n for p in (HERE.parents[2] / "src").rglob("*.py") for n in _imports(p)
    )


SCENARIOS = [
    "complete_successful_run",
    "confirmed_failure",
    "eligible_correction_proposal",
    "correction_budget_exhaustion",
    "missing_required_tools",
    "unknown_execution_outcome",
    "invalid_evidence",
    "incomplete_grading",
    "configuration_mismatch",
    "invalid_feature_comparison",
    "unresolved_safety_or_authorization",
    "substituted_record_rejected",
]


def test_the_demonstration_covers_every_scenario() -> None:
    data = demo.build()
    assert data["notice"] == SYNTHETIC_NOTICE
    assert [s["name"] for s in data["scenarios"]] == SCENARIOS
    assert all(s["description"].startswith("SYNTHETIC") for s in data["scenarios"])
    assert data == json.loads(json.dumps(data))
    assert data == demo.build()
    by_name = {s["name"]: s for s in data["scenarios"]}
    assert by_name["complete_successful_run"]["report"]["status"] == "STAGES_COMPLETED"
    for name in (
        "missing_required_tools",
        "configuration_mismatch",
        "unresolved_safety_or_authorization",
    ):
        assert by_name[name]["report"]["status"] == "BLOCKED", name
    assert by_name["substituted_record_rejected"]["integrity"]["ok"] is False
    assert by_name["invalid_feature_comparison"]["report"]["comparison"]["outcome"] == "INVALID"


def test_the_demonstration_prints_text_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    demo.main([])
    text = capsys.readouterr().out
    assert text.startswith("SYNTHETIC")
    assert "complete_successful_run" in text
    demo.main(["--json"])
    assert json.loads(capsys.readouterr().out) == demo.build()


def test_scoring_uses_an_explicit_synthetic_policy() -> None:
    req = base_request()
    assert req.scoring_policy.label.startswith("SYNTHETIC")
    assert req.scoring_policy.outcome_points[TaskOutcome.SUCCESS] == Fraction(1)
    data = run_integrated(req).as_dict()
    assert data["scoring"]["policy_digest"] == req.scoring_policy.digest()


def test_structured_task_input_is_the_only_entry() -> None:
    """No natural-language execution: a request must be a typed IntegrationRequest."""
    assert isinstance(base_request().task, StructuredTask)
    assert isinstance(base_request().comparison, ComparisonSpec)
    with pytest.raises(TypeError):
        run_integrated({"task": "do something"})  # type: ignore[arg-type]
