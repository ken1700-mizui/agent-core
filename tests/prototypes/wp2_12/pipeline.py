"""W26: the synthetic EXECUTION side of the pipeline (PROTOTYPE, provisional).

Task input -> W24 tool-selection proposal -> synthetic execution evidence ->
W25 verification and correction decisions -> ``ExecutionRecord``.

Nothing is executed: the selection is computed from the W24 mock catalog, the
evidence is hand-written, and a W25 correction proposal is only a proposal.
This module never imports the evaluator or the scoring (the execution side
cannot reach grading, classification or scores).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from agent_core.types.evaluation import LimitKind
from agent_core.types.tools import ToolEffectClass, ToolPermission
from agent_core.types.transitions import ApplyPlanStatus
from prototypes.wp2_09.catalog import mock_catalog, mock_grant
from prototypes.wp2_09.model import Availability, SelectionResult, TaskInput, TaskStep
from prototypes.wp2_09.selector import select_tools
from prototypes.wp2_10.machine import start, step
from prototypes.wp2_10.model import (
    CompletionClaim,
    CorrectionBudget,
    CriterionEvidence,
    CriterionKind,
    CriterionOutcome,
    CriterionRef,
    Event,
    EvidenceSource,
    EvidenceSubmitted,
    FailureClass,
    StopKind,
    StopRequested,
    SyntheticExecutionEvidence,
    TransitionOutcome,
    VerificationPlan,
)
from prototypes.wp2_10.planner import plan_verification
from prototypes.wp2_12.model import ExecutionRecord

# The trusted-catalog stand-in for the runtime verification criteria (W25).
CRITERIA = (
    CriterionRef("c1", CriterionKind.FILE_CONTENT, "src/retry.py: RETRY_LIMIT = 5"),
    CriterionRef("c2", CriterionKind.FILE_CONTENT, "CHANGELOG.md: mentions the new limit"),
)

Step = str | tuple[CriterionOutcome, ...]


@dataclass(frozen=True, slots=True)
class Scenario:
    """Synthetic execution steps: a claim, a budget stop, or one evidence submission
    (one synthetic outcome per W25 criterion). ``max_repairs`` is a synthetic input."""

    CLAIM: ClassVar[str] = "claim"
    STOP_BUDGET: ClassVar[str] = "stop:budget"

    max_repairs: int
    steps: tuple[Step, ...]


def guarded_edit_selection() -> SelectionResult:
    """The W24 ``guarded_edit`` demo task, recomputed from the W24 mock catalog."""
    task = TaskInput(
        task_id="demo-raise-retry-limit",
        goal="find the retry limit and change it, guarded by the file's expected state",
        steps=(TaskStep("s1", "search"), TaskStep("s2", "edit")),
        permitted_permissions=frozenset({ToolPermission.FILE_READ, ToolPermission.FILE_WRITE}),
        permitted_effects=frozenset({ToolEffectClass.READ_ONLY, ToolEffectClass.IDEMPOTENT}),
    )
    available = {t.key: Availability.AVAILABLE for t in mock_catalog()}
    return select_tools(task, mock_catalog(), mock_grant(), available)


def _evidence(
    plan: VerificationPlan, evidence_id: str, outcomes: tuple[CriterionOutcome, ...]
) -> SyntheticExecutionEvidence:
    items = tuple(
        CriterionEvidence(
            c.criterion_id,
            o,
            FailureClass.CRITERION_UNMET if o is CriterionOutcome.FAILED else None,
        )
        for c, o in zip(plan.criteria, outcomes, strict=True)
    )
    return SyntheticExecutionEvidence(
        evidence_id=evidence_id,
        plan_digest=plan.plan_digest,
        source=EvidenceSource.TRUSTED_VERIFIER,  # a W25 synthetic label, not authentication
        criteria=items,
        reread_matches=True,
        output_within_limit=True,
        schema_valid=True,
        apply_plan=ApplyPlanStatus.COMMITTED,
        unauthorized_changes=(),
        decision_checks_passed=True,
    )


def _event(plan: VerificationPlan, case_id: str, index: int, item: Step) -> Event:
    if item == Scenario.CLAIM:
        return CompletionClaim()
    if item == Scenario.STOP_BUDGET:
        return StopRequested(StopKind.BUDGET)
    if isinstance(item, tuple):
        return EvidenceSubmitted(_evidence(plan, f"{case_id}-ev{index}", item))
    raise ValueError(f"unknown synthetic step {item!r}")


def run_case(
    case_id: str, scenario: Scenario, *, limits_hit: tuple[LimitKind, ...] = ()
) -> ExecutionRecord:
    selection = guarded_edit_selection()
    planning = plan_verification(
        selection,
        mock_catalog(),
        CRITERIA,
        CorrectionBudget(scenario.max_repairs),
        task_ref=f"benchmark:{case_id}",
    )
    if planning.plan is None:
        raise ValueError(f"verification planning is blocked: {planning.blockers}")
    state = start(planning.plan)
    outcomes: list[TransitionOutcome] = []
    for index, item in enumerate(scenario.steps):
        out = step(state, _event(planning.plan, case_id, index, item))
        outcomes.append(out)
        state = out.state
    return ExecutionRecord(
        case_id=case_id,
        selection_digest=selection.decision_digest,
        plan_digest=planning.plan.plan_digest,
        outcomes=tuple(outcomes),
        limits_hit=limits_hit,
    )
