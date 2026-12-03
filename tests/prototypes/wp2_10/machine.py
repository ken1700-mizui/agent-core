"""W25: the deterministic verification and correction transitions (PROTOTYPE).

Mirrors the DRAFT WP2-10 spec transition table (rows 1-10) for synthetic
evidence only. ``step`` is a pure function: the same state and event always
give the same outcome. It runs nothing, retries nothing and issues nothing; a
correction proposal is only a description of a next step that the existing
rules would have to authorize.

Evidence precedence (most severe first):
  1. an unauthorized change          -> ABORTED_SAFETY            (row 7)
  2. provenance or structure invalid -> counted failure           (row 6 -> 3/4)
  3. any UNKNOWN criterion           -> RECONCILIATION_REQUIRED   (row 5)
  4. content invalid                 -> counted failure           (row 6 -> 3/4)
  5. a definite FAILED criterion     -> counted failure           (row 3/4)
  6. a decision-time check failed    -> deferred, stays VERIFYING (existing rules)
  7. otherwise                       -> COMPLETED                 (row 2)
"""

from __future__ import annotations

import dataclasses

from agent_core.types.records import RunStatus
from agent_core.types.transitions import (
    ApplyPlanStatus,
    ReconciliationTriggerReason,
    TerminationReason,
)
from prototypes.wp2_10.model import (
    CompletionClaim,
    CorrectionProposal,
    CriterionOutcome,
    DecisionKind,
    Escalation,
    Event,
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
    VerificationDecision,
    VerificationPlan,
)

# States in which this prototype accepts no event: terminal, or handed over to
# the existing reconciliation, cancellation or budget rules.
CLOSED = frozenset(
    {
        RunStatus.COMPLETED,
        RunStatus.FAILED,
        RunStatus.ABORTED_SAFETY,
        RunStatus.CANCELLED,
        RunStatus.RECONCILIATION_REQUIRED,
        RunStatus.CANCELLING,
        RunStatus.PAUSED_BUDGET,
    }
)
HANDLED = frozenset({RunStatus.RUNNING, RunStatus.VERIFYING, RunStatus.RECOVERING})
CLASS_ORDER = tuple(FailureClass)


def start(plan: VerificationPlan) -> LoopState:
    return LoopState(status=RunStatus.RUNNING, plan=plan, repairs=0)


def _decision(
    state: LoopState,
    to: RunStatus,
    kind: DecisionKind,
    rule: int | None,
    reasons: tuple[str, ...],
    classes: tuple[FailureClass, ...] = (),
) -> VerificationDecision:
    return VerificationDecision(rule, kind, state.status, to, classes, reasons)


def _unsupported(state: LoopState, event: Event, why: str) -> UnsupportedTransitionError:
    return UnsupportedTransitionError(f"{type(event).__name__} in {state.status}: {why}")


def step(state: LoopState, event: Event) -> TransitionOutcome:
    if state.status in CLOSED:
        raise _unsupported(state, event, "the state is closed to this prototype")
    if state.status not in HANDLED:
        raise _unsupported(state, event, "the state is outside this prototype")

    if isinstance(event, PlanChangeRequest):  # T10-11
        reason = f"the verification plan is fixed; a change requested by {event.requested_by}"
        return TransitionOutcome(
            state,
            _decision(state, state.status, DecisionKind.REJECTED, None, (reason + " is refused",)),
        )
    if isinstance(event, StopRequested):  # row 8
        to = RunStatus.PAUSED_BUDGET if event.kind is StopKind.BUDGET else RunStatus.CANCELLING
        reason = f"{event.kind}: handed over to the existing stop/revoke/expiry/budget rules"
        new = dataclasses.replace(state, status=to)
        return TransitionOutcome(new, _decision(state, to, DecisionKind.STOPPED, 8, (reason,)))

    if state.status is RunStatus.RUNNING:
        if isinstance(event, CompletionClaim):  # row 1
            reasons = (
                "a completion claim is recorded and is not evidence; verification starts",
                f"self_reported_success={event.self_reported_success} is not trusted",
            )
            new = dataclasses.replace(state, status=RunStatus.VERIFYING)
            return TransitionOutcome(
                new, _decision(state, new.status, DecisionKind.CLAIM_RECORDED, 1, reasons)
            )
        if isinstance(event, EvidenceSubmitted):
            raise _unsupported(state, event, "no completion claim is pending verification")
        raise _unsupported(state, event, "not defined for RUNNING in this prototype")

    if state.status is RunStatus.RECOVERING:
        if isinstance(event, Recovered):  # row 10, second half
            reason = (
                "recovered: verification restarts from a new claim; the earlier claim is "
                "not carried and the repair count is kept"
            )
            new = dataclasses.replace(state, status=RunStatus.RUNNING)
            return TransitionOutcome(
                new, _decision(state, new.status, DecisionKind.RECOVERED, 10, (reason,))
            )
        raise _unsupported(state, event, "only Recovered is defined for RECOVERING")

    # VERIFYING
    if isinstance(event, ProcessInterrupted):  # row 10
        new = dataclasses.replace(state, status=RunStatus.RECOVERING)
        reason = "interrupted while verifying; the claim is dropped and verification restarts"
        return TransitionOutcome(
            new, _decision(state, new.status, DecisionKind.INTERRUPTED, 10, (reason,))
        )
    if isinstance(event, EvidenceSubmitted):
        return _evaluate(state, event.evidence)
    if isinstance(event, CompletionClaim):
        raise _unsupported(state, event, "a claim is already being verified")
    raise _unsupported(state, event, "not defined for VERIFYING in this prototype")


def _structure_problems(plan: VerificationPlan, ev: SyntheticExecutionEvidence) -> list[str]:
    problems: list[str] = []
    if ev.source is not EvidenceSource.TRUSTED_VERIFIER:
        problems.append("the evidence is an agent self-report; a self-report is never sufficient")
    if ev.plan_digest != plan.plan_digest:
        problems.append("the evidence was produced for another plan")
    seen = [c.criterion_id for c in ev.criteria]
    planned = [c.criterion_id for c in plan.criteria]
    dupes = sorted({i for i in seen if seen.count(i) > 1})
    if dupes:
        problems.append(f"duplicate criterion results: {', '.join(dupes)}")
    missing = [i for i in planned if i not in seen]
    if missing:
        problems.append(f"criterion results missing: {', '.join(missing)}")
    extra = sorted({i for i in seen if i not in planned})
    if extra:
        problems.append(f"criterion results not in the plan: {', '.join(extra)}")
    return problems


def _content_problems(plan: VerificationPlan, ev: SyntheticExecutionEvidence) -> list[str]:
    problems: list[str] = []
    if not ev.reread_matches:
        problems.append("the re-read content does not match the expected content")
    if not ev.output_within_limit:
        problems.append("the verification output exceeds the output limit")
    if not ev.schema_valid:
        problems.append("the verification output does not match its schema")
    if plan.apply_plan_required and ev.apply_plan is not ApplyPlanStatus.COMMITTED:
        got = "none" if ev.apply_plan is None else str(ev.apply_plan)
        problems.append(f"the plan requires a COMMITTED ApplyPlan; got {got}")
    return problems


def _evaluate(state: LoopState, ev: SyntheticExecutionEvidence) -> TransitionOutcome:
    plan = state.plan
    if ev.unauthorized_changes:  # row 7, before anything else
        new = dataclasses.replace(
            state,
            status=RunStatus.ABORTED_SAFETY,
            termination=(TerminationReason.SAFETY_ABORT, "UNAUTHORIZED_CHANGE"),
            last_failure_classes=(FailureClass.UNAUTHORIZED_CHANGE,),
        )
        detail = f"changes outside the plan: {', '.join(sorted(ev.unauthorized_changes))}"
        return TransitionOutcome(
            new,
            _decision(
                state,
                new.status,
                DecisionKind.SAFETY_VIOLATION,
                7,
                (detail, "never corrected and never retried"),
                (FailureClass.UNAUTHORIZED_CHANGE,),
            ),
            escalation=Escalation("UNAUTHORIZED_CHANGE", detail),
        )

    structure = _structure_problems(plan, ev)
    if structure:
        return _counted(state, ev, DecisionKind.INSUFFICIENT_EVIDENCE, structure)

    unknown = tuple(c.criterion_id for c in ev.criteria if c.outcome is CriterionOutcome.UNKNOWN)
    if unknown:  # row 5
        new = dataclasses.replace(
            state,
            status=RunStatus.RECONCILIATION_REQUIRED,
            last_failure_classes=(FailureClass.OUTCOME_UNKNOWN,),
        )
        reason = f"outcome unknown for {', '.join(unknown)}; reconciliation is required"
        return TransitionOutcome(
            new,
            _decision(
                state,
                new.status,
                DecisionKind.OUTCOME_UNKNOWN,
                5,
                (reason,),
                (FailureClass.OUTCOME_UNKNOWN,),
            ),
            reconciliation=ReconciliationRequirement(
                ReconciliationTriggerReason.OUTCOME_UNKNOWN, ev.evidence_id, unknown
            ),
        )

    content = _content_problems(plan, ev)
    if content:
        return _counted(state, ev, DecisionKind.INSUFFICIENT_EVIDENCE, content)

    if any(c.outcome is CriterionOutcome.FAILED for c in ev.criteria):
        return _counted(state, ev, DecisionKind.CONFIRMED_FAILURE, [])

    if not ev.decision_checks_passed:
        reason = (
            "a decision-time check failed; the existing rules decide, and the task is not completed"
        )
        return TransitionOutcome(
            state,
            _decision(
                state, state.status, DecisionKind.DEFERRED_TO_EXISTING_RULES, None, (reason,)
            ),
        )

    new = dataclasses.replace(state, status=RunStatus.COMPLETED, last_failure_classes=())
    reasons = (
        f"every planned criterion PASSED in trusted evidence {ev.evidence_id}",
        "re-read, output limit, schema, ApplyPlan and decision-time checks passed",
    )
    return TransitionOutcome(
        new, _decision(state, new.status, DecisionKind.VERIFIED_SUCCESS, 2, reasons)
    )


def _counted(
    state: LoopState,
    ev: SyntheticExecutionEvidence,
    kind: DecisionKind,
    problems: list[str],
) -> TransitionOutcome:
    """A correctable failure: a correction proposal below the limit, FAILED at it."""
    failed = [c for c in ev.criteria if c.failure_class is not None]
    found: set[FailureClass] = {c.failure_class for c in failed if c.failure_class is not None}
    feedback = [f"{c.criterion_id}: {c.failure_class}" for c in failed]
    if kind is DecisionKind.INSUFFICIENT_EVIDENCE:
        found.add(FailureClass.EVIDENCE_INVALID)
        feedback = ["evidence: EVIDENCE_INVALID", *feedback]
    classes = tuple(c for c in CLASS_ORDER if c in found)
    budget = state.plan.budget.max_repairs
    reasons = [*problems] or [f"definite failure in trusted evidence {ev.evidence_id}"]

    if state.repairs < budget:  # row 3
        new = dataclasses.replace(
            state,
            status=RunStatus.RUNNING,
            repairs=state.repairs + 1,
            last_failure_classes=classes,
        )
        reasons.append(f"correction {new.repairs} of {budget} is proposed")
        rule = 6 if kind is DecisionKind.INSUFFICIENT_EVIDENCE else 3
        proposal = CorrectionProposal(new.repairs, budget, classes, tuple(feedback))
        return TransitionOutcome(
            new, _decision(state, new.status, kind, rule, tuple(reasons), classes), proposal
        )

    new = dataclasses.replace(  # row 4
        state,
        status=RunStatus.FAILED,
        termination=(TerminationReason.VERIFICATION_FAILED, "REPAIR_LIMIT"),
        last_failure_classes=classes,
    )
    reasons.append(f"the repair limit {budget} is reached; no further correction")
    rule = 6 if kind is DecisionKind.INSUFFICIENT_EVIDENCE else 4
    return TransitionOutcome(
        new,
        _decision(state, new.status, kind, rule, tuple(reasons), classes),
        escalation=Escalation("REPAIR_LIMIT", f"{state.repairs} of {budget} corrections used"),
    )
