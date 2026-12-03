"""W25: conceptual interfaces of the WP2-10 verification and correction PROTOTYPE.

Provisional. A mock demonstration and interface design written under the gate
fallback; not WP2-10, not accepted, and not production schemas. It follows the
DRAFT ``docs/design/phase-2/specs/WP2-10_VERIFICATION_SPEC.md`` (reference
39d929f). Nothing here is imported by ``src/``.

Nothing in this module creates a Permit, a Receipt, a reservation, an
execution token or any runtime authority. Evidence is synthetic: no tool, test
program, model call or network operation runs. ``sandbox_test`` is not
implemented (V-2 is unresolved). The repair limit is always an explicit
synthetic input (V-1 is unresolved); there is no default.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from agent_core.types.records import RunStatus
from agent_core.types.transitions import (
    ApplyPlanStatus,
    ReconciliationTriggerReason,
    TerminationReason,
)

DIGEST_DOMAIN = b"agent-core/w25-prototype/verification/v0\x00"


def canonical_digest(data: Mapping[str, Any]) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(DIGEST_DOMAIN + raw.encode("utf-8")).hexdigest()


class UnsupportedTransitionError(ValueError):
    """An event the prototype's transition table does not define for a state."""


# ---------------------------------------------------------------- planning


class CriterionKind(StrEnum):
    FILE_CONTENT = "FILE_CONTENT"  # a re-read file's content check (synthetic)
    SANDBOX_TEST = "SANDBOX_TEST"  # V-2 unresolved: always a planning blocker here


@dataclass(frozen=True, slots=True)
class CriterionRef:
    criterion_id: str
    kind: CriterionKind
    target: str

    def __post_init__(self) -> None:
        if not self.criterion_id or not self.target:
            raise ValueError("a criterion needs an id and a target")

    def as_dict(self) -> dict[str, str]:
        return {"criterion_id": self.criterion_id, "kind": str(self.kind), "target": self.target}


@dataclass(frozen=True, slots=True)
class CorrectionBudget:
    """The repair limit. Deliberately has no default (V-1 is unresolved)."""

    max_repairs: int
    source: str = "synthetic input (V-1 unresolved)"

    def __post_init__(self) -> None:
        value: object = self.max_repairs
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"the correction budget must be an integer >= 0, got {value!r}")

    def as_dict(self) -> dict[str, Any]:
        return {"max_repairs": self.max_repairs, "source": self.source}


class BlockerCode(StrEnum):
    SELECTION_UNSATISFIED = "SELECTION_UNSATISFIED"
    SELECTION_DIGEST_MISMATCH = "SELECTION_DIGEST_MISMATCH"
    UNKNOWN_SELECTED_TOOL = "UNKNOWN_SELECTED_TOOL"
    SANDBOX_TEST_UNAPPROVED = "SANDBOX_TEST_UNAPPROVED"
    NO_CRITERIA = "NO_CRITERIA"


@dataclass(frozen=True, slots=True)
class PlanBlocker:
    code: BlockerCode
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"code": str(self.code), "detail": self.detail}


@dataclass(frozen=True, slots=True)
class VerificationPlan:
    """Fixed before execution; the model cannot change it (T10-11)."""

    task_ref: str
    criteria: tuple[CriterionRef, ...]
    apply_plan_required: bool
    budget: CorrectionBudget
    selection_digest: str
    plan_digest: str

    def body(self) -> dict[str, Any]:
        return {
            "task_ref": self.task_ref,
            "criteria": [c.as_dict() for c in self.criteria],
            "apply_plan_required": self.apply_plan_required,
            "budget": self.budget.as_dict(),
            "selection_digest": self.selection_digest,
        }

    def as_dict(self) -> dict[str, Any]:
        return {**self.body(), "plan_digest": self.plan_digest}


@dataclass(frozen=True, slots=True)
class PlanningResult:
    plan: VerificationPlan | None
    blockers: tuple[PlanBlocker, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "plan": None if self.plan is None else self.plan.as_dict(),
            "blockers": [b.as_dict() for b in self.blockers],
        }


# ---------------------------------------------------------------- evidence


class EvidenceSource(StrEnum):
    TRUSTED_VERIFIER = "TRUSTED_VERIFIER"  # stand-in for a supervisor-side check
    AGENT_SELF_REPORT = "AGENT_SELF_REPORT"  # never sufficient


class CriterionOutcome(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class FailureClass(StrEnum):
    CRITERION_UNMET = "CRITERION_UNMET"
    TEST_FAILED = "TEST_FAILED"
    TEST_TIMEOUT = "TEST_TIMEOUT"
    EVIDENCE_INVALID = "EVIDENCE_INVALID"
    OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"  # never corrected
    UNAUTHORIZED_CHANGE = "UNAUTHORIZED_CHANGE"  # never corrected


CRITERION_FAILURES = frozenset(
    {FailureClass.CRITERION_UNMET, FailureClass.TEST_FAILED, FailureClass.TEST_TIMEOUT}
)
CORRECTABLE = CRITERION_FAILURES | {FailureClass.EVIDENCE_INVALID}


@dataclass(frozen=True, slots=True)
class CriterionEvidence:
    criterion_id: str
    outcome: CriterionOutcome
    failure_class: FailureClass | None

    def __post_init__(self) -> None:
        if self.outcome is CriterionOutcome.FAILED:
            if self.failure_class not in CRITERION_FAILURES:
                raise ValueError(
                    "a FAILED criterion needs CRITERION_UNMET, TEST_FAILED or TEST_TIMEOUT"
                )
        elif self.failure_class is not None:
            raise ValueError(f"a {self.outcome} criterion carries no failure class")

    def as_dict(self) -> dict[str, Any]:
        return {
            "criterion_id": self.criterion_id,
            "outcome": str(self.outcome),
            "failure_class": None if self.failure_class is None else str(self.failure_class),
        }


@dataclass(frozen=True, slots=True)
class SyntheticExecutionEvidence:
    """Synthetic: what a supervisor-side verifier would have observed."""

    evidence_id: str
    plan_digest: str
    source: EvidenceSource
    criteria: tuple[CriterionEvidence, ...]
    reread_matches: bool
    output_within_limit: bool
    schema_valid: bool
    apply_plan: ApplyPlanStatus | None
    unauthorized_changes: tuple[str, ...]
    decision_checks_passed: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "plan_digest": self.plan_digest,
            "source": str(self.source),
            "criteria": [c.as_dict() for c in self.criteria],
            "reread_matches": self.reread_matches,
            "output_within_limit": self.output_within_limit,
            "schema_valid": self.schema_valid,
            "apply_plan": None if self.apply_plan is None else str(self.apply_plan),
            "unauthorized_changes": list(self.unauthorized_changes),
            "decision_checks_passed": self.decision_checks_passed,
        }


# ---------------------------------------------------------------- decisions


class DecisionKind(StrEnum):
    CLAIM_RECORDED = "CLAIM_RECORDED"
    VERIFIED_SUCCESS = "VERIFIED_SUCCESS"
    CONFIRMED_FAILURE = "CONFIRMED_FAILURE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"
    SAFETY_VIOLATION = "SAFETY_VIOLATION"
    DEFERRED_TO_EXISTING_RULES = "DEFERRED_TO_EXISTING_RULES"
    REJECTED = "REJECTED"
    STOPPED = "STOPPED"
    INTERRUPTED = "INTERRUPTED"
    RECOVERED = "RECOVERED"


@dataclass(frozen=True, slots=True)
class VerificationDecision:
    rule: int | None  # the WP2-10 spec transition-table row, when one applies
    kind: DecisionKind
    from_status: RunStatus
    to_status: RunStatus
    failure_classes: tuple[FailureClass, ...]
    reasons: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "kind": str(self.kind),
            "from_status": str(self.from_status),
            "to_status": str(self.to_status),
            "failure_classes": [str(f) for f in self.failure_classes],
            "reasons": list(self.reasons),
        }


NEXT_STEP = (
    "a correction is a NEW model call that needs its own new authorization and reservation "
    "under the existing rules; it is not issued here, and the previous operation is never "
    "re-run automatically"
)


@dataclass(frozen=True, slots=True)
class CorrectionProposal:
    round: int
    max_repairs: int
    failure_classes: tuple[FailureClass, ...]
    feedback: tuple[str, ...]  # criterion ids and classes only (no hidden-test content)
    next_step: str = NEXT_STEP

    def as_dict(self) -> dict[str, Any]:
        return {
            "round": self.round,
            "max_repairs": self.max_repairs,
            "failure_classes": [str(f) for f in self.failure_classes],
            "feedback": list(self.feedback),
            "next_step": self.next_step,
        }


RECONCILE = (
    "the outcome is not known: it is not retried, not guessed and not repaired; held costs "
    "stay held until reconciliation under the existing rules decides it"
)


@dataclass(frozen=True, slots=True)
class ReconciliationRequirement:
    trigger: ReconciliationTriggerReason
    evidence_id: str
    criterion_ids: tuple[str, ...]
    instruction: str = RECONCILE

    def as_dict(self) -> dict[str, Any]:
        return {
            "trigger": str(self.trigger),
            "evidence_id": self.evidence_id,
            "criterion_ids": list(self.criterion_ids),
            "instruction": self.instruction,
        }


@dataclass(frozen=True, slots=True)
class Escalation:
    code: str
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "detail": self.detail}


@dataclass(frozen=True, slots=True)
class LoopState:
    status: RunStatus
    plan: VerificationPlan
    repairs: int
    termination: tuple[TerminationReason, str] | None = None
    last_failure_classes: tuple[FailureClass, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": str(self.status),
            "plan_digest": self.plan.plan_digest,
            "repairs": self.repairs,
            "max_repairs": self.plan.budget.max_repairs,
            "termination": None
            if self.termination is None
            else [str(self.termination[0]), self.termination[1]],
            "last_failure_classes": [str(f) for f in self.last_failure_classes],
        }


# ---------------------------------------------------------------- events


@dataclass(frozen=True, slots=True)
class CompletionClaim:
    note: str = "the model says it is done"
    self_reported_success: bool = False  # recorded, never trusted


@dataclass(frozen=True, slots=True)
class EvidenceSubmitted:
    evidence: SyntheticExecutionEvidence


@dataclass(frozen=True, slots=True)
class PlanChangeRequest:
    requested_by: str
    detail: str


class StopKind(StrEnum):
    STOP = "STOP"
    REVOKE = "REVOKE"
    EXPIRY = "EXPIRY"
    BUDGET = "BUDGET"


@dataclass(frozen=True, slots=True)
class StopRequested:
    kind: StopKind


@dataclass(frozen=True, slots=True)
class ProcessInterrupted:
    pass


@dataclass(frozen=True, slots=True)
class Recovered:
    pass


Event = (
    CompletionClaim
    | EvidenceSubmitted
    | PlanChangeRequest
    | StopRequested
    | ProcessInterrupted
    | Recovered
)


@dataclass(frozen=True, slots=True)
class TransitionOutcome:
    state: LoopState
    decision: VerificationDecision
    correction: CorrectionProposal | None = None
    reconciliation: ReconciliationRequirement | None = None
    escalation: Escalation | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.as_dict(),
            "decision": self.decision.as_dict(),
            "correction": None if self.correction is None else self.correction.as_dict(),
            "reconciliation": None
            if self.reconciliation is None
            else self.reconciliation.as_dict(),
            "escalation": None if self.escalation is None else self.escalation.as_dict(),
        }
