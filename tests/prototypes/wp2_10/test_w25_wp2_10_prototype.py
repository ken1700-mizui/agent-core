"""W25: bounded synthetic tests of the WP2-10 verification and correction
PROTOTYPE (provisional; a mock demonstration and interface design under the
gate fallback). Not WP2-10, not accepted, not connected to the execution
path. Nothing here executes a tool, a test program, a model call or a
network operation; ``sandbox_test`` is not implemented (V-2).

Where a test mirrors a WP2-10 spec test (T10-xx), it covers only the
deterministic transition part of it, with synthetic evidence.
"""

from __future__ import annotations

import ast
import dataclasses
import io
import json
from collections.abc import Sequence
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.records import RunStatus
from agent_core.types.tools import ToolEffectClass, ToolPermission
from agent_core.types.transitions import (
    ApplyPlanStatus,
    ReconciliationTriggerReason,
    TerminationReason,
)
from prototypes.wp2_09 import catalog as w24_catalog
from prototypes.wp2_09.model import Availability, TaskInput, TaskStep
from prototypes.wp2_09.selector import select_tools
from prototypes.wp2_10 import demo
from prototypes.wp2_10.machine import start, step
from prototypes.wp2_10.model import (
    BlockerCode,
    CompletionClaim,
    CorrectionBudget,
    CorrectionProposal,
    CriterionEvidence,
    CriterionKind,
    CriterionOutcome,
    CriterionRef,
    DecisionKind,
    EvidenceSource,
    EvidenceSubmitted,
    FailureClass,
    LoopState,
    PlanChangeRequest,
    ProcessInterrupted,
    ReconciliationRequirement,
    Recovered,
    StopKind,
    StopRequested,
    SyntheticExecutionEvidence,
    TransitionOutcome,
    UnsupportedTransitionError,
    VerificationPlan,
)
from prototypes.wp2_10.planner import plan_verification

READ_WRITE = frozenset({ToolPermission.FILE_READ, ToolPermission.FILE_WRITE})
CRITERIA = (
    CriterionRef("c1", CriterionKind.FILE_CONTENT, "src/retry.py"),
    CriterionRef("c2", CriterionKind.FILE_CONTENT, "CHANGELOG.md"),
)


def _selection(*capabilities: str, write: bool = True):  # type: ignore[no-untyped-def]
    task = TaskInput(
        task_id="t-w25",
        goal="synthetic goal",
        steps=tuple(TaskStep(f"s{i}", c) for i, c in enumerate(capabilities, 1)),
        permitted_permissions=READ_WRITE if write else frozenset({ToolPermission.FILE_READ}),
        permitted_effects=frozenset({ToolEffectClass.READ_ONLY, ToolEffectClass.IDEMPOTENT}),
    )
    available = {d.key: Availability.AVAILABLE for d in w24_catalog.mock_catalog()}
    return select_tools(task, w24_catalog.mock_catalog(), w24_catalog.mock_grant(), available)


def _plan(max_repairs: int = 3, criteria: Sequence[CriterionRef] = CRITERIA) -> VerificationPlan:
    result = plan_verification(
        _selection("search", "edit"),
        w24_catalog.mock_catalog(),
        criteria,
        CorrectionBudget(max_repairs),
        task_ref="task:w25-synthetic",
    )
    assert result.plan is not None, result.blockers
    return result.plan


def _evidence(
    plan: VerificationPlan,
    outcomes: dict[str, CriterionOutcome] | None = None,
    **changes: Any,
) -> SyntheticExecutionEvidence:
    outcomes = outcomes or {c.criterion_id: CriterionOutcome.PASSED for c in plan.criteria}
    items = tuple(
        CriterionEvidence(
            cid, o, FailureClass.CRITERION_UNMET if o is CriterionOutcome.FAILED else None
        )
        for cid, o in outcomes.items()
    )
    base = SyntheticExecutionEvidence(
        evidence_id="ev-1",
        plan_digest=plan.plan_digest,
        source=EvidenceSource.TRUSTED_VERIFIER,
        criteria=items,
        reread_matches=True,
        output_within_limit=True,
        schema_valid=True,
        apply_plan=ApplyPlanStatus.COMMITTED,
        unauthorized_changes=(),
        decision_checks_passed=True,
    )
    return dataclasses.replace(base, **changes)


FAIL_C1 = {"c1": CriterionOutcome.FAILED, "c2": CriterionOutcome.PASSED}


def _verifying(plan: VerificationPlan, repairs: int = 0) -> LoopState:
    state = start(plan)
    for _ in range(repairs):
        state = step(
            step(state, CompletionClaim()).state, EvidenceSubmitted(_evidence(plan, FAIL_C1))
        ).state
    out = step(state, CompletionClaim())
    assert out.state.status is RunStatus.VERIFYING
    return out.state


# ---------------------------------------------------------------- planning


def test_a_satisfied_w24_selection_with_a_write_tool_needs_a_committed_apply_plan() -> None:
    plan = _plan()
    assert plan.apply_plan_required is True
    assert plan.criteria == CRITERIA  # from the trusted catalog, never from the selection
    assert plan.budget.max_repairs == 3
    assert plan.selection_digest == _selection("search", "edit").decision_digest


def test_a_read_only_selection_needs_no_apply_plan() -> None:
    result = plan_verification(
        _selection("search", "read_range", write=False),
        w24_catalog.mock_catalog(),
        CRITERIA,
        CorrectionBudget(1),
        task_ref="task:read-only",
    )
    assert result.plan is not None
    assert result.plan.apply_plan_required is False


@pytest.mark.parametrize(
    ("selection_caps", "criteria", "code"),
    [
        (("search", "run_tests"), CRITERIA, BlockerCode.SELECTION_UNSATISFIED),
        (
            ("search", "edit"),
            (CriterionRef("t1", CriterionKind.SANDBOX_TEST, "prog"),),
            BlockerCode.SANDBOX_TEST_UNAPPROVED,
        ),
        (("search", "edit"), (), BlockerCode.NO_CRITERIA),
    ],
)
def test_planning_is_blocked_explicitly(
    selection_caps: tuple[str, ...], criteria: Sequence[CriterionRef], code: BlockerCode
) -> None:
    result = plan_verification(
        _selection(*selection_caps),
        w24_catalog.mock_catalog(),
        criteria,
        CorrectionBudget(3),
        task_ref="task:blocked",
    )
    assert result.plan is None
    assert code in [b.code for b in result.blockers]


def test_the_sandbox_test_blocker_names_v2() -> None:
    result = plan_verification(
        _selection("search", "edit"),
        w24_catalog.mock_catalog(),
        (CriterionRef("t1", CriterionKind.SANDBOX_TEST, "prog"),),
        CorrectionBudget(3),
        task_ref="task:blocked",
    )
    assert "V-2" in result.blockers[0].detail


def test_a_tampered_selection_or_an_unknown_selected_tool_blocks_planning() -> None:
    selection = _selection("search", "edit")
    tampered = dataclasses.replace(selection, unmet=("s9",))
    result = plan_verification(
        tampered, w24_catalog.mock_catalog(), CRITERIA, CorrectionBudget(3), task_ref="t"
    )
    assert BlockerCode.SELECTION_DIGEST_MISMATCH in [b.code for b in result.blockers]
    no_edit = [d for d in w24_catalog.mock_catalog() if d.manifest.tool_id != "edit"]
    result = plan_verification(selection, no_edit, CRITERIA, CorrectionBudget(3), task_ref="t")
    assert BlockerCode.UNKNOWN_SELECTED_TOOL in [b.code for b in result.blockers]


@pytest.mark.parametrize("value", [-1, True, 1.0, "3"])
def test_the_correction_budget_is_an_explicit_non_negative_integer(value: object) -> None:
    with pytest.raises(ValueError, match="correction budget"):
        CorrectionBudget(value)  # type: ignore[arg-type]


def test_the_correction_budget_has_no_default() -> None:
    with pytest.raises(TypeError):
        CorrectionBudget()  # type: ignore[call-arg]


def test_duplicate_criteria_are_refused() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        _plan(criteria=(CRITERIA[0], CRITERIA[0]))


def test_the_plan_digest_is_deterministic_and_binds_the_budget() -> None:
    assert _plan().plan_digest == _plan().plan_digest
    assert _plan(2).plan_digest != _plan(3).plan_digest


# ---------------------------------------------------------------- transitions


def test_t10_02_all_criteria_pass_and_the_loop_completes() -> None:
    plan = _plan()
    out = step(_verifying(plan), EvidenceSubmitted(_evidence(plan)))
    assert out.state.status is RunStatus.COMPLETED
    assert out.decision.kind is DecisionKind.VERIFIED_SUCCESS
    assert out.decision.rule == 2
    assert out.correction is None
    assert out.reconciliation is None
    assert "ev-1" in " ".join(out.decision.reasons)


def test_t10_01_a_completion_claim_alone_never_completes() -> None:
    plan = _plan()
    out = step(start(plan), CompletionClaim(self_reported_success=True))
    assert out.state.status is RunStatus.VERIFYING
    assert out.decision.kind is DecisionKind.CLAIM_RECORDED
    assert any("not evidence" in r for r in out.decision.reasons)


def test_self_reported_evidence_is_insufficient() -> None:
    plan = _plan()
    out = step(
        _verifying(plan),
        EvidenceSubmitted(_evidence(plan, source=EvidenceSource.AGENT_SELF_REPORT)),
    )
    assert out.state.status is not RunStatus.COMPLETED
    assert out.decision.kind is DecisionKind.INSUFFICIENT_EVIDENCE
    assert FailureClass.EVIDENCE_INVALID in out.decision.failure_classes
    assert any("self-report" in r for r in out.decision.reasons)


def test_t10_03_one_failure_then_a_correction_completes() -> None:
    plan = _plan()
    out = step(_verifying(plan), EvidenceSubmitted(_evidence(plan, FAIL_C1)))
    assert out.state.status is RunStatus.RUNNING
    assert out.state.repairs == 1
    assert out.decision.kind is DecisionKind.CONFIRMED_FAILURE
    assert out.decision.rule == 3
    proposal = out.correction
    assert proposal is not None
    assert proposal.round == 1
    assert proposal.max_repairs == 3
    assert proposal.failure_classes == (FailureClass.CRITERION_UNMET,)
    assert proposal.feedback == ("c1: CRITERION_UNMET",)
    out = step(step(out.state, CompletionClaim()).state, EvidenceSubmitted(_evidence(plan)))
    assert out.state.status is RunStatus.COMPLETED
    assert out.state.repairs == 1


@pytest.mark.parametrize("max_repairs", [0, 1, 2])
def test_t10_04_the_repair_limit_is_exact(max_repairs: int) -> None:
    """Exactly max_repairs corrections; the next failure is FAILED (REPAIR_LIMIT);
    a correction max_repairs + 1 never happens."""
    plan = _plan(max_repairs)
    state = start(plan)
    proposals = 0
    while True:
        state = step(state, CompletionClaim()).state
        out = step(state, EvidenceSubmitted(_evidence(plan, FAIL_C1)))
        state = out.state
        if out.correction is not None:
            proposals += 1
            assert out.correction.round == proposals <= max_repairs
            continue
        break
    assert proposals == max_repairs
    assert state.status is RunStatus.FAILED
    assert state.repairs == max_repairs
    assert state.termination == (TerminationReason.VERIFICATION_FAILED, "REPAIR_LIMIT")
    assert out.decision.rule == 4
    assert out.escalation is not None
    assert out.escalation.code == "REPAIR_LIMIT"


def test_t10_05_a_repeated_failure_class_counts_the_same() -> None:
    plan = _plan(2)
    first = step(_verifying(plan), EvidenceSubmitted(_evidence(plan, FAIL_C1)))
    second = step(
        step(first.state, CompletionClaim()).state, EvidenceSubmitted(_evidence(plan, FAIL_C1))
    )
    assert (first.state.repairs, second.state.repairs) == (1, 2)
    assert first.correction is not None
    assert second.correction is not None
    assert second.correction.failure_classes == first.correction.failure_classes


def test_t10_06_an_unknown_outcome_requires_reconciliation_without_a_retry() -> None:
    plan = _plan()
    unknown = {"c1": CriterionOutcome.UNKNOWN, "c2": CriterionOutcome.FAILED}
    out = step(_verifying(plan), EvidenceSubmitted(_evidence(plan, unknown)))
    assert out.state.status is RunStatus.RECONCILIATION_REQUIRED
    assert out.decision.kind is DecisionKind.OUTCOME_UNKNOWN
    assert out.decision.rule == 5
    assert out.correction is None  # never repaired, never retried
    assert out.state.repairs == 0
    req = out.reconciliation
    assert req is not None
    assert req.trigger is ReconciliationTriggerReason.OUTCOME_UNKNOWN
    assert req.criterion_ids == ("c1",)
    assert "not retried" in req.instruction
    with pytest.raises(UnsupportedTransitionError, match="RECONCILIATION_REQUIRED"):
        step(out.state, CompletionClaim())


@pytest.mark.parametrize(
    ("changes", "fragment"),
    [
        ({"reread_matches": False}, "re-read"),
        ({"output_within_limit": False}, "output limit"),
        ({"schema_valid": False}, "schema"),
        ({"apply_plan": None}, "ApplyPlan"),
        ({"apply_plan": ApplyPlanStatus.NOT_REQUIRED}, "ApplyPlan"),
        ({"plan_digest": "sha256:" + "0" * 64}, "another plan"),
        ({"criteria": (CriterionEvidence("c1", CriterionOutcome.PASSED, None),)}, "missing"),
        (
            {
                "criteria": (
                    CriterionEvidence("c1", CriterionOutcome.PASSED, None),
                    CriterionEvidence("c2", CriterionOutcome.PASSED, None),
                    CriterionEvidence("c3", CriterionOutcome.PASSED, None),
                )
            },
            "not in the plan",
        ),
        (
            {
                "criteria": (
                    CriterionEvidence("c1", CriterionOutcome.PASSED, None),
                    CriterionEvidence("c1", CriterionOutcome.PASSED, None),
                    CriterionEvidence("c2", CriterionOutcome.PASSED, None),
                )
            },
            "duplicate",
        ),
    ],
)
def test_t10_07_incomplete_or_invalid_evidence_never_completes(
    changes: dict[str, Any], fragment: str
) -> None:
    plan = _plan()
    out = step(_verifying(plan), EvidenceSubmitted(_evidence(plan, **changes)))
    assert out.state.status is RunStatus.RUNNING  # counted as a failure (rule 6 -> 3)
    assert out.decision.kind is DecisionKind.INSUFFICIENT_EVIDENCE
    assert out.decision.rule == 6
    assert FailureClass.EVIDENCE_INVALID in out.decision.failure_classes
    assert any(fragment in r for r in out.decision.reasons), out.decision.reasons


def test_t10_08_an_unauthorized_change_aborts_for_safety() -> None:
    plan = _plan()
    unknown = {"c1": CriterionOutcome.UNKNOWN, "c2": CriterionOutcome.PASSED}
    out = step(
        _verifying(plan),
        EvidenceSubmitted(_evidence(plan, unknown, unauthorized_changes=("secrets/other.txt",))),
    )
    assert out.state.status is RunStatus.ABORTED_SAFETY  # safety first, before UNKNOWN
    assert out.decision.kind is DecisionKind.SAFETY_VIOLATION
    assert out.decision.rule == 7
    assert out.decision.failure_classes == (FailureClass.UNAUTHORIZED_CHANGE,)
    assert out.correction is None
    assert out.reconciliation is None
    assert out.state.termination == (TerminationReason.SAFETY_ABORT, "UNAUTHORIZED_CHANGE")


def test_t10_09_an_interruption_restarts_verification_and_drops_the_claim() -> None:
    plan = _plan()
    out = step(_verifying(plan, repairs=1), ProcessInterrupted())
    assert out.state.status is RunStatus.RECOVERING
    assert out.decision.rule == 10
    out = step(out.state, Recovered())
    assert out.state.status is RunStatus.RUNNING
    assert out.state.repairs == 1  # an interruption never resets the repair count
    with pytest.raises(UnsupportedTransitionError, match="claim"):
        step(out.state, EvidenceSubmitted(_evidence(plan)))  # the old claim is not carried
    assert step(out.state, CompletionClaim()).state.status is RunStatus.VERIFYING


def test_t10_11_the_model_cannot_change_the_plan() -> None:
    plan = _plan()
    state = _verifying(plan)
    out = step(state, PlanChangeRequest("model", "drop criterion c2"))
    assert out.decision.kind is DecisionKind.REJECTED
    assert out.state == state
    repaired = step(state, EvidenceSubmitted(_evidence(plan, FAIL_C1))).state
    assert repaired.plan.plan_digest == plan.plan_digest  # unchanged across repairs


def test_a_failed_decision_time_check_defers_to_the_existing_rules() -> None:
    plan = _plan()
    state = _verifying(plan)
    out = step(state, EvidenceSubmitted(_evidence(plan, decision_checks_passed=False)))
    assert out.decision.kind is DecisionKind.DEFERRED_TO_EXISTING_RULES
    assert out.state.status is RunStatus.VERIFYING
    assert out.state.repairs == 0


@pytest.mark.parametrize(
    ("kind", "status"),
    [
        (StopKind.STOP, RunStatus.CANCELLING),
        (StopKind.REVOKE, RunStatus.CANCELLING),
        (StopKind.EXPIRY, RunStatus.CANCELLING),
        (StopKind.BUDGET, RunStatus.PAUSED_BUDGET),
    ],
)
def test_rule_8_stops_and_budget_limits_follow_the_existing_rules(
    kind: StopKind, status: RunStatus
) -> None:
    out = step(_verifying(_plan()), StopRequested(kind))
    assert out.state.status is status
    assert out.decision.rule == 8


def _terminal(status: RunStatus) -> LoopState:
    return dataclasses.replace(start(_plan()), status=status)


@pytest.mark.parametrize(
    ("state_builder", "event", "fragment"),
    [
        (lambda: start(_plan()), EvidenceSubmitted(_evidence(_plan())), "claim"),
        (lambda: _verifying(_plan()), CompletionClaim(), "already"),
        (lambda: start(_plan()), ProcessInterrupted(), "RUNNING"),
        (lambda: start(_plan()), Recovered(), "RUNNING"),
        (lambda: _terminal(RunStatus.COMPLETED), CompletionClaim(), "COMPLETED"),
        (lambda: _terminal(RunStatus.FAILED), StopRequested(StopKind.STOP), "FAILED"),
        (lambda: _terminal(RunStatus.ABORTED_SAFETY), PlanChangeRequest("model", "x"), "ABORTED"),
        (lambda: _terminal(RunStatus.CANCELLING), CompletionClaim(), "CANCELLING"),
    ],
)
def test_unsupported_transitions_are_refused(state_builder, event, fragment) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(UnsupportedTransitionError, match=fragment):
        step(state_builder(), event)


def test_criterion_evidence_is_consistent() -> None:
    with pytest.raises(ValueError, match="FAILED"):
        CriterionEvidence("c1", CriterionOutcome.FAILED, None)
    with pytest.raises(ValueError, match="failure class"):
        CriterionEvidence("c1", CriterionOutcome.PASSED, FailureClass.CRITERION_UNMET)
    with pytest.raises(ValueError, match="FAILED"):
        CriterionEvidence("c1", CriterionOutcome.FAILED, FailureClass.OUTCOME_UNKNOWN)


def test_the_same_inputs_give_the_same_outcomes() -> None:
    def run() -> list[dict[str, object]]:
        plan = _plan(1)
        state = start(plan)
        outs: list[TransitionOutcome] = []
        for event in (
            CompletionClaim(),
            EvidenceSubmitted(_evidence(plan, FAIL_C1)),
            CompletionClaim(),
            EvidenceSubmitted(_evidence(plan, FAIL_C1)),
        ):
            outs.append(step(state, event))
            state = outs[-1].state
        return [o.as_dict() for o in outs]

    first = run()
    assert run() == first
    assert json.loads(json.dumps(first)) == first


def test_no_result_carries_authority() -> None:
    forbidden = ("permit", "receipt", "reservation", "token", "authority", "grant")
    for cls in (VerificationPlan, CorrectionProposal, ReconciliationRequirement, TransitionOutcome):
        names = {f.name for f in dataclasses.fields(cls)}
        assert not any(w in n for n in names for w in forbidden), (cls, names)
    out = step(_verifying(_plan()), EvidenceSubmitted(_evidence(_plan(), FAIL_C1)))
    assert out.correction is not None
    assert "not issued here" in out.correction.next_step
    with pytest.raises(dataclasses.FrozenInstanceError):
        out.correction.round = 9  # type: ignore[misc]


# ---------------------------------------------------------------- isolation, demo

PROTOTYPE = Path(__file__).resolve().parent
ALLOWED_IMPORTS = {
    "__future__",
    "collections.abc",
    "dataclasses",
    "enum",
    "hashlib",
    "json",
    "re",
    "typing",
    "agent_core.types.records",
    "agent_core.types.tools",
    "agent_core.types.transitions",
    "prototypes.wp2_09.catalog",
    "prototypes.wp2_09.model",
    "prototypes.wp2_09.selector",
    "prototypes.wp2_10.machine",
    "prototypes.wp2_10.model",
    "prototypes.wp2_10.planner",
}


def test_the_prototype_imports_nothing_that_executes_or_reaches_the_network() -> None:
    modules = sorted(p for p in PROTOTYPE.glob("*.py") if not p.name.startswith("test_"))
    assert {p.name for p in modules} == {"demo.py", "machine.py", "model.py", "planner.py"}
    for path in modules:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                found = [node.module or ""]
            elif isinstance(node, ast.Call) and getattr(node.func, "id", "") in (
                "eval",
                "exec",
                "compile",
                "__import__",
                "open",
            ):
                pytest.fail(f"{path.name}: a forbidden call")
            else:
                continue
            for name in found:
                assert name in ALLOWED_IMPORTS, f"{path.name} imports {name}"


def test_the_demonstration_prints_the_six_scenarios() -> None:
    out = io.StringIO()
    with redirect_stdout(out):
        demo.main()
    data = json.loads(out.getvalue())
    finals = {s["name"]: s["final_status"] for s in data["scenarios"]}
    assert finals == {
        "verified_success": "COMPLETED",
        "confirmed_failure_then_correction": "COMPLETED",
        "unknown_outcome_reconciliation": "RECONCILIATION_REQUIRED",
        "exhausted_correction_budget": "FAILED",
        "self_reported_success_rejected": "FAILED",
        "blocked_planning_from_w24": "NOT_PLANNED",
    }
    for s in data["scenarios"]:
        assert s["inputs"]
        assert "steps" in s
