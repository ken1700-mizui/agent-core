"""W25: verification planning from a W24 SelectionResult (PROTOTYPE, provisional).

The criteria come from a trusted catalog stand-in passed in by the caller,
never from the selection or from the model. Unresolved requirements become
explicit blockers instead of a plan.
"""

from __future__ import annotations

from collections.abc import Sequence

from prototypes.wp2_09.model import SelectionResult, SelectionStatus, ToolDescription
from prototypes.wp2_10.model import (
    BlockerCode,
    CorrectionBudget,
    CriterionKind,
    CriterionRef,
    PlanBlocker,
    PlanningResult,
    VerificationPlan,
    canonical_digest,
)


def plan_verification(
    selection: SelectionResult,
    catalog: Sequence[ToolDescription],
    criteria: Sequence[CriterionRef],
    budget: CorrectionBudget,
    *,
    task_ref: str,
) -> PlanningResult:
    ids = [c.criterion_id for c in criteria]
    if len(set(ids)) != len(ids):
        raise ValueError(f"duplicate criterion ids: {sorted(ids)}")

    blockers: list[PlanBlocker] = []
    if selection.recompute_digest() != selection.decision_digest:
        blockers.append(
            PlanBlocker(
                BlockerCode.SELECTION_DIGEST_MISMATCH,
                "the selection result does not match its own decision digest",
            )
        )
    if selection.status is not SelectionStatus.ALL_SELECTED:
        blockers.append(
            PlanBlocker(
                BlockerCode.SELECTION_UNSATISFIED,
                f"steps without a selectable tool: {', '.join(selection.unmet) or '-'}",
            )
        )

    by_pin = {d.pin: d for d in catalog}
    selected = [d.selected for d in selection.decisions if d.selected is not None]
    tools: list[ToolDescription] = []
    for candidate in selected:
        found = by_pin.get(candidate.pin)
        if found is None:
            blockers.append(
                PlanBlocker(
                    BlockerCode.UNKNOWN_SELECTED_TOOL,
                    f"step {candidate.step_id}: the selected pin is not in the trusted catalog",
                )
            )
        else:
            tools.append(found)

    if not criteria:
        blockers.append(PlanBlocker(BlockerCode.NO_CRITERIA, "no verification criteria"))
    for c in criteria:
        if c.kind is CriterionKind.SANDBOX_TEST:
            blockers.append(
                PlanBlocker(
                    BlockerCode.SANDBOX_TEST_UNAPPROVED,
                    f"{c.criterion_id}: sandbox_test is not approved (V-2 unresolved)",
                )
            )

    if blockers:
        return PlanningResult(plan=None, blockers=tuple(blockers))

    draft = VerificationPlan(
        task_ref=task_ref,
        criteria=tuple(criteria),
        apply_plan_required=any(t.manifest.declares_writes for t in tools),
        budget=budget,
        selection_digest=selection.decision_digest,
        plan_digest="",
    )
    plan = VerificationPlan(
        task_ref=draft.task_ref,
        criteria=draft.criteria,
        apply_plan_required=draft.apply_plan_required,
        budget=draft.budget,
        selection_digest=draft.selection_digest,
        plan_digest=canonical_digest(draft.body()),
    )
    return PlanningResult(plan=plan, blockers=())
