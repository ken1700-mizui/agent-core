"""W25: synthetic demonstration of verification and correction (PROTOTYPE).

Runs nothing: the W24 selection is computed from the mock catalog, and every
piece of execution evidence below is a hand-written synthetic value. Run with
``PYTHONPATH=src:tests python -m prototypes.wp2_10.demo``.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from typing import Any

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
    SyntheticExecutionEvidence,
    VerificationPlan,
)
from prototypes.wp2_10.planner import plan_verification

NOTICE = (
    "W25 provisional prototype (mock demonstration). Not WP2-10, not accepted, not connected "
    "to the execution path. Evidence is synthetic; nothing is executed, retried or authorized. "
    "Every repair limit below is a synthetic input (V-1 unresolved)."
)

# The trusted-catalog stand-in for the criteria (never taken from the model).
CRITERIA = (
    CriterionRef("c1", CriterionKind.FILE_CONTENT, "src/retry.py: RETRY_LIMIT = 5"),
    CriterionRef("c2", CriterionKind.FILE_CONTENT, "CHANGELOG.md: mentions the new limit"),
)
P, F, U = CriterionOutcome.PASSED, CriterionOutcome.FAILED, CriterionOutcome.UNKNOWN


def _selections() -> tuple[SelectionResult, SelectionResult]:
    """The two W24 demo tasks, recomputed from the W24 mock catalog."""
    available = {t.key: Availability.AVAILABLE for t in mock_catalog()}
    degraded = {**available, "read_range@1.1.0": Availability.SELF_DIAGNOSTIC_FAILED}
    investigation = TaskInput(
        task_id="demo-investigate-retry-limit",
        goal="find where the retry limit is defined, read it, and run the unit tests",
        steps=(TaskStep("s1", "search"), TaskStep("s2", "read_range"), TaskStep("s3", "run_tests")),
        permitted_permissions=frozenset({ToolPermission.FILE_READ}),
        permitted_effects=frozenset({ToolEffectClass.READ_ONLY}),
    )
    edit = TaskInput(
        task_id="demo-raise-retry-limit",
        goal="find the retry limit and change it, guarded by the file's expected state",
        steps=(TaskStep("s1", "search"), TaskStep("s2", "edit")),
        permitted_permissions=frozenset({ToolPermission.FILE_READ, ToolPermission.FILE_WRITE}),
        permitted_effects=frozenset({ToolEffectClass.READ_ONLY, ToolEffectClass.IDEMPOTENT}),
    )
    tools = mock_catalog()
    return (
        select_tools(investigation, tools, mock_grant(exclude=("edit",)), degraded),
        select_tools(edit, tools, mock_grant(), available),
    )


def _evidence(
    plan: VerificationPlan, evidence_id: str, outcomes: tuple[CriterionOutcome, ...], **changes: Any
) -> SyntheticExecutionEvidence:
    items = tuple(
        CriterionEvidence(c.criterion_id, o, FailureClass.CRITERION_UNMET if o is F else None)
        for c, o in zip(plan.criteria, outcomes, strict=True)
    )
    base = SyntheticExecutionEvidence(
        evidence_id=evidence_id,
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


def _run(
    name: str,
    selection: SelectionResult,
    max_repairs: int,
    events: Callable[[VerificationPlan], list[Event]],
) -> dict[str, Any]:
    planning = plan_verification(
        selection, mock_catalog(), CRITERIA, CorrectionBudget(max_repairs), task_ref=name
    )
    assert planning.plan is not None
    state = start(planning.plan)
    steps: list[dict[str, Any]] = []
    for event in events(planning.plan):
        out = step(state, event)
        record: dict[str, Any] = {"event": type(event).__name__}
        if isinstance(event, EvidenceSubmitted):
            record["evidence"] = event.evidence.as_dict()
        steps.append({**record, **out.as_dict()})
        state = out.state
    return {
        "name": name,
        "inputs": {
            "w24_selection": {
                "task_id": selection.task_id,
                "status": str(selection.status),
                "decision_digest": selection.decision_digest,
            },
            "planning": planning.as_dict(),
        },
        "steps": steps,
        "final_status": str(state.status),
    }


def _submit(
    plan: VerificationPlan, evidence_id: str, outcomes: tuple[CriterionOutcome, ...], **changes: Any
) -> EvidenceSubmitted:
    return EvidenceSubmitted(_evidence(plan, evidence_id, outcomes, **changes))


def build() -> dict[str, Any]:
    investigation, edit = _selections()
    claim = CompletionClaim()
    scenarios = [
        _run("verified_success", edit, 3, lambda p: [claim, _submit(p, "ev-1", (P, P))]),
        _run(
            "confirmed_failure_then_correction",
            edit,
            3,
            lambda p: [claim, _submit(p, "ev-1", (F, P)), claim, _submit(p, "ev-2", (P, P))],
        ),
        _run(
            "unknown_outcome_reconciliation",
            edit,
            3,
            lambda p: [claim, _submit(p, "ev-1", (U, P), apply_plan=None)],
        ),
        _run(
            "exhausted_correction_budget",
            edit,
            1,
            lambda p: [claim, _submit(p, "ev-1", (F, P)), claim, _submit(p, "ev-2", (F, F))],
        ),
        _run(
            "self_reported_success_rejected",
            edit,
            0,
            lambda p: [
                CompletionClaim(self_reported_success=True),
                _submit(p, "ev-self", (P, P), source=EvidenceSource.AGENT_SELF_REPORT),
            ],
        ),
    ]
    blocked = plan_verification(
        investigation,
        mock_catalog(),
        (*CRITERIA, CriterionRef("t1", CriterionKind.SANDBOX_TEST, "unit tests of retry")),
        CorrectionBudget(3),
        task_ref="blocked_planning_from_w24",
    )
    scenarios.append(
        {
            "name": "blocked_planning_from_w24",
            "inputs": {
                "w24_selection": {
                    "task_id": investigation.task_id,
                    "status": str(investigation.status),
                    "unmet": list(investigation.unmet),
                    "decision_digest": investigation.decision_digest,
                },
                "planning": blocked.as_dict(),
            },
            "steps": [],
            "final_status": "NOT_PLANNED",
        }
    )
    return {"notice": NOTICE, "scenarios": scenarios}


def main() -> None:
    print(json.dumps(build(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
