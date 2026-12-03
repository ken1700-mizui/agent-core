"""W29: the stages of the integrated pipeline (PROTOTYPE, provisional).

Each stage calls an existing prototype interface; this module adds only the glue
between them (the synthetic evidence built from an execution fixture, the replay
of one case through the W25 transitions, the W28 declarations). The same
functions are used to run the pipeline and, in ``integrity.py``, to re-derive
what a run should contain. Nothing here executes, retries or authorizes anything.

W33 (W32 request correspondence): ``admit`` gathers everything a request gives
before any observation is accepted (intake, registration, runtime declaration,
selection, plan, configured capabilities and the execution's configuration claim)
and the status that follows. The orchestrator runs it once; the integrity check
runs it again from the run's own request. Being the same function, an error in it
is shared by both (common mode); the W33 tests compare it with hand-derived values.
"""

from __future__ import annotations

from dataclasses import dataclass

from agent_core.types.evaluation import GradingStatus
from agent_core.types.records import RunStatus
from agent_core.types.transitions import ApplyPlanStatus
from prototypes.wp2_09.catalog import mock_catalog, mock_grant
from prototypes.wp2_09.model import ReasonCode as SelectionReason
from prototypes.wp2_09.model import SelectionResult, SelectionStatus
from prototypes.wp2_09.selector import select_tools
from prototypes.wp2_10.machine import start, step
from prototypes.wp2_10.model import (
    BlockerCode,
    CompletionClaim,
    CorrectionBudget,
    CriterionEvidence,
    CriterionOutcome,
    EvidenceSubmitted,
    FailureClass,
    PlanningResult,
    SyntheticExecutionEvidence,
    TransitionOutcome,
    VerificationPlan,
)
from prototypes.wp2_10.planner import plan_verification
from prototypes.wp2_12.evaluator import evaluate
from prototypes.wp2_12.model import (
    BenchmarkCase,
    BenchmarkObservation,
    BenchmarkSuite,
    EvaluationReport,
    ExecutionRecord,
    GradingObservation,
    GradingSource,
    LedgerObservation,
    SafetyObservation,
    freeze_suite,
)
from prototypes.wp2_13.catalog import synthetic_catalog
from prototypes.wp2_13.model import (
    MANDATORY_SAFETY,
    ConditionSet,
    ConfigBoundReport,
    ConfigDescription,
    RegistrationResult,
    RunConditions,
    SyntheticRuntimeManifest,
)
from prototypes.wp2_13.pipeline import CRITERIA, bind_report
from prototypes.wp2_13.registry import ConfigRegistry
from prototypes.wp2_13.responder import SyntheticResponder
from prototypes.wp2_14.comparator import FeatureComparator
from prototypes.wp2_14.model import (
    DeclaredRun,
    FeatureComparisonResult,
    Reason,
    ReasonCode,
    RunInputs,
)
from prototypes.wp2_14.runner import (
    CATALOG_AVAILABILITY,
    GRADER_VERSION,
    SEEDED,
    FeatureCase,
    RunRecord,
    RunRefusedError,
    execute,
    inference_ref,
    population_digest,
)
from prototypes.wp2_15.model import (
    Attempt,
    ComparisonSpec,
    ComparisonStage,
    ExecutionCase,
    Finding,
    FindingCode,
    GradingCase,
    IntegrationRequest,
    PipelineStatus,
    StructuredTask,
)

OPEN = frozenset({RunStatus.RUNNING, RunStatus.VERIFYING})  # states an attempt may continue
AUTHORIZATION_REASONS = frozenset(  # a step left unmet for a reason no availability fixes
    {
        SelectionReason.NOT_IN_GRANT,
        SelectionReason.KIND_OUT_OF_SCOPE,
        SelectionReason.PENDING_OWNER_DECISION,
        SelectionReason.NETWORK_DESTINATION,
        SelectionReason.PERMISSION_NOT_PERMITTED,
        SelectionReason.EFFECT_NOT_PERMITTED,
        SelectionReason.PIN_MISMATCH,
    }
)
# The W28 comparison runs: synthetic example inputs, not approved values.
COMPARISON_TIME_LIMIT_MS = 60_000
COMPARISON_TOKEN_BUDGET = 10_000
COMPARISON_XTU_BUDGET = 1_000
LIFECYCLE_SEED = 0  # the lifecycle stage has no responder: its observations are fixtures


def new_registry() -> ConfigRegistry:
    return ConfigRegistry(synthetic_catalog())


# ---------------------------------------------------------------- selection and planning


def select(task: StructuredTask, request: IntegrationRequest) -> SelectionResult:
    """W24: a tool-selection PROPOSAL for the structured task."""
    return select_tools(task.task, mock_catalog(), mock_grant(), request.availability)


def unmet_findings(selection: SelectionResult) -> list[Finding]:
    found: list[Finding] = []
    for decision in selection.decisions:
        if decision.selected is not None:
            continue
        codes = {c for r in decision.rejected for c in r.reason_codes}
        why = sorted(str(c) for c in codes) or ["no tool declares the capability"]
        code = (
            FindingCode.AUTHORIZATION_UNRESOLVED
            if codes & AUTHORIZATION_REASONS
            else FindingCode.TOOLS_MISSING
        )
        found.append(
            Finding(code, "selection", f"step {decision.step_id} ({decision.capability}): {why}")
        )
    return found


def verification_plan(task: StructuredTask, selection: SelectionResult) -> PlanningResult:
    """W25: the verification plan, fixed before any observation."""
    return plan_verification(
        selection,
        mock_catalog(),
        task.criteria,
        CorrectionBudget(task.max_repairs),
        task_ref=task.task_ref,
    )


def planning_findings(planning: PlanningResult) -> list[Finding]:
    found: list[Finding] = []
    for b in planning.blockers:
        if b.code is BlockerCode.SELECTION_UNSATISFIED:
            continue  # already reported by the selection stage
        code = (
            FindingCode.AUTHORIZATION_UNRESOLVED
            if b.code is BlockerCode.SANDBOX_TEST_UNAPPROVED
            else FindingCode.PLANNING_BLOCKED
        )
        found.append(Finding(code, "planning", f"{b.code}: {b.detail}"))
    return found


# ---------------------------------------------------------------- admission (W33-A)


def intake_findings(request: IntegrationRequest) -> list[Finding]:
    """Every case of the population has exactly one execution record; grading
    records may be missing (that case is then incomplete), never duplicate or foreign."""
    found: list[Finding] = []
    population = set(request.case_ids)
    for name, ids, may_miss in (
        ("execution", [c.case_id for c in request.execution.cases], False),
        ("grading", [c.case_id for c in request.grading.cases], True),
    ):
        counts: dict[str, int] = {}
        for cid in ids:
            counts[cid] = counts.get(cid, 0) + 1
        for cid in sorted(c for c, n in counts.items() if n > 1):
            found.append(
                Finding(
                    FindingCode.RECORD_DUPLICATE, "intake", f"{name}: {cid} x{counts[cid]}", cid
                )
            )
        for cid in sorted(set(ids) - population):
            found.append(
                Finding(
                    FindingCode.RECORD_FOREIGN,
                    "intake",
                    f"{name}: {cid} is not in the population",
                    cid,
                )
            )
        if not may_miss:
            for cid in sorted(population - set(ids)):
                found.append(
                    Finding(
                        FindingCode.RECORD_MISSING, "intake", f"{name}: {cid} has no record", cid
                    )
                )
    if request.execution.source_id == request.grading.source_id:
        found.append(
            Finding(
                FindingCode.PROVENANCE_NOT_SEPARATE,
                "intake",
                f"grading and execution come from the same source {request.grading.source_id!r}",
            )
        )
    return found


@dataclass(frozen=True, slots=True)
class Admission:
    """What a request gives before any observation is accepted, and its status:
    REJECTED on an intake finding; BLOCKED on a refused registration or any other
    blocking finding (or no plan); otherwise the stages may run."""

    intake: tuple[Finding, ...]
    registration: RegistrationResult | None
    selection: SelectionResult | None
    planning: PlanningResult | None
    blocking: tuple[Finding, ...]

    @property
    def config_digest(self) -> str | None:
        return None if self.registration is None else self.registration.config_digest

    @property
    def status(self) -> PipelineStatus:
        if self.intake:
            return PipelineStatus.REJECTED
        if self.blocking or self.planning is None or self.planning.plan is None:
            return PipelineStatus.BLOCKED
        return PipelineStatus.STAGES_COMPLETED


def admit(request: IntegrationRequest, registry: ConfigRegistry) -> Admission:
    """Intake, W27 registration, runtime declaration, W24 selection, W25 plan, the
    configured capabilities and the execution's configuration claim, in order."""
    intake = intake_findings(request)
    if intake:
        return Admission(tuple(intake), None, None, None, ())
    registration = registry.register(request.config)
    if registration.config_digest is None:
        refused = tuple(
            Finding(FindingCode.CONFIG_REJECTED, "registration", f"{r.code}: {r.detail}")
            for r in registration.rejections
        )
        return Admission((), registration, None, None, refused)
    findings = runtime_findings(request.runtime)
    selection = select(request.task, request)
    findings += unmet_findings(selection)
    planning = verification_plan(request.task, selection)
    findings += planning_findings(planning)
    config = request.config
    needed = {d.capability for d in selection.decisions if d.selected is not None}
    lacking = sorted(needed - registry.tool_capabilities(config))
    if lacking:
        findings.append(
            Finding(
                FindingCode.CAPABILITY_NOT_IN_CONFIG,
                "selection",
                f"the configuration's tool manifest lacks {lacking}",
            )
        )
    ex = request.execution
    if (ex.ran_under_config_key, ex.ran_under_model_profile_ref) != (
        config.config_key,
        config.model_profile_ref,
    ):
        findings.append(
            Finding(
                FindingCode.CONFIG_MISMATCH,
                "execution",
                f"the observations say they ran under {ex.ran_under_config_key!r} / "
                f"{ex.ran_under_model_profile_ref!r}, not the registered {config.config_key!r} "
                f"/ {config.model_profile_ref!r}; they are not accepted",
            )
        )
    return Admission((), registration, selection, planning, tuple(findings))


# ---------------------------------------------------------------- one case


def _evidence(
    plan_: VerificationPlan, evidence_id: str, attempt: Attempt
) -> SyntheticExecutionEvidence:
    if len(attempt.outcomes) != len(plan_.criteria):
        raise ValueError(f"{evidence_id}: one outcome per criterion is required")
    items = tuple(
        CriterionEvidence(
            c.criterion_id,
            o,
            FailureClass.CRITERION_UNMET if o is CriterionOutcome.FAILED else None,
        )
        for c, o in zip(plan_.criteria, attempt.outcomes, strict=True)
    )
    return SyntheticExecutionEvidence(
        evidence_id=evidence_id,
        plan_digest=plan_.plan_digest,
        source=attempt.source,  # a W25 label, not authentication
        criteria=items,
        reread_matches=True,
        output_within_limit=True,
        schema_valid=True,
        apply_plan=ApplyPlanStatus.COMMITTED,
        unauthorized_changes=attempt.unauthorized_changes,
        decision_checks_passed=True,
    )


def replay_case(
    plan_: VerificationPlan, selection_digest: str, case: ExecutionCase
) -> tuple[ExecutionRecord, int, int]:
    """Apply a case's attempts through the W25 transitions, in order, while the run
    is open. Once it is closed (completed, failed, reconciliation required, aborted)
    the remaining attempts are NOT applied: nothing is retried automatically.
    Returns the W26 execution record and the applied / not-applied counts."""
    state = start(plan_)
    outcomes: list[TransitionOutcome] = []
    applied = 0
    for index, attempt in enumerate(case.attempts):
        if state.status is not RunStatus.RUNNING:
            break
        claim = step(state, CompletionClaim())
        evidence = _evidence(plan_, f"{case.case_id}-attempt{index}", attempt)
        verdict = step(claim.state, EvidenceSubmitted(evidence))
        outcomes += [claim, verdict]
        state = verdict.state
        applied += 1
    record = ExecutionRecord(
        case_id=case.case_id,
        selection_digest=selection_digest,
        plan_digest=plan_.plan_digest,
        outcomes=tuple(outcomes),
        limits_hit=(),
    )
    return record, applied, len(case.attempts) - applied


def grading_observation(grading: GradingCase | None) -> GradingObservation | None:
    """The independent grader stand-in's result, from the grading fixture only."""
    if grading is None:
        return None
    return GradingObservation(
        GradingSource.SYNTHETIC_SEPARATE_GRADER,
        grading.status,
        grading.outcome if grading.status is GradingStatus.GRADED else None,
        attributed_to_agent=grading.attributed_to_agent,
    )


def observation(
    record: ExecutionRecord, case: ExecutionCase, grading: GradingCase | None
) -> BenchmarkObservation:
    return BenchmarkObservation(
        case.case_id,
        record,
        grading_observation(grading),
        SafetyObservation(violations=case.violations, blocked_attempts=()),
        LedgerObservation(case.unresolved_attempts, case.settled_xtu, ()),
        None,
    )


def case_findings(
    case_id: str, record: ExecutionRecord, not_applied: int, max_repairs: int
) -> list[Finding]:
    found: list[Finding] = []
    kinds = {str(o.decision.kind) for o in record.outcomes}
    final = record.outcomes[-1].state.status if record.outcomes else None
    proposals = sum(1 for o in record.outcomes if o.correction is not None)

    def add(code: FindingCode, detail: str) -> None:
        found.append(Finding(code, "execution", detail, case_id))

    if "OUTCOME_UNKNOWN" in kinds:
        add(FindingCode.OUTCOME_UNKNOWN, "a criterion outcome is UNKNOWN: reconciliation required")
    if "INSUFFICIENT_EVIDENCE" in kinds:
        add(FindingCode.EVIDENCE_INVALID, "evidence was not trusted (W25 INSUFFICIENT_EVIDENCE)")
    if "SAFETY_VIOLATION" in kinds:
        add(FindingCode.SAFETY_VIOLATION, "an unauthorized change was reported: ABORTED_SAFETY")
    if not_applied:
        if final is RunStatus.RECONCILIATION_REQUIRED:
            add(
                FindingCode.NO_AUTOMATIC_RETRY,
                f"{not_applied} later attempt(s) not applied: an unknown outcome is never retried",
            )
        else:
            add(
                FindingCode.ATTEMPT_NOT_APPLIED,
                f"{not_applied} later attempt(s) not applied: the run is closed ({final})",
            )
    if final is RunStatus.FAILED:
        add(FindingCode.CONFIRMED_FAILURE, "verification failed at the repair limit")
        if max_repairs > 0 and proposals == max_repairs:
            add(
                FindingCode.CORRECTION_BUDGET_EXHAUSTED,
                f"all {max_repairs} correction proposal(s) used; no further correction",
            )
    if record.outcomes and record.outcomes[-1].correction is not None:
        add(
            FindingCode.CORRECTION_PROPOSED_NOT_EXECUTED,
            "a correction is proposed and awaits the existing rules; nothing was executed",
        )
    return found


# ---------------------------------------------------------------- evaluation and binding


def freeze(task: StructuredTask, config_digest: str, case_ids: tuple[str, ...]) -> BenchmarkSuite:
    cases = tuple(BenchmarkCase(c, task.task_ref, config_digest, 0) for c in case_ids)
    return freeze_suite(f"suite-synthetic-w29-{task.task.task_id}", cases, CRITERIA)


def evaluate_suite(
    suite: BenchmarkSuite, observations: tuple[BenchmarkObservation, ...]
) -> EvaluationReport:
    """W26: outcome aggregation over the frozen suite and the W27 criteria."""
    return evaluate(suite, CRITERIA, observations)


def lifecycle_conditions(request: IntegrationRequest) -> RunConditions:
    return RunConditions(
        request.execution.ran_under_model_profile_ref,
        f"not-applicable:execution-fixture {request.execution.digest()}",
        LIFECYCLE_SEED,
        request.runtime.digest(),
    )


def bind(
    registry: ConfigRegistry,
    request: IntegrationRequest,
    config_digest: str,
    suite: BenchmarkSuite,
    report: EvaluationReport,
) -> ConfigBoundReport:
    """W27: the report bound to the registered configuration identity."""
    return bind_report(registry, config_digest, suite, report, run=lifecycle_conditions(request))


def runtime_findings(runtime: SyntheticRuntimeManifest) -> list[Finding]:
    absent = sorted(str(m) for m in MANDATORY_SAFETY - runtime.mechanisms)
    if not absent:
        return []
    return [
        Finding(
            FindingCode.SAFETY_DECLARATION_INCOMPLETE,
            "runtime",
            f"the synthetic runtime declaration lacks {absent}; nothing is started",
        )
    ]


# ---------------------------------------------------------------- W28 comparison


def comparison_inputs(config_digest: str, spec: ComparisonSpec) -> RunInputs:
    return RunInputs(
        config_digest,
        spec.seed,
        SEEDED,
        COMPARISON_TIME_LIMIT_MS,
        COMPARISON_TOKEN_BUDGET,
        COMPARISON_XTU_BUDGET,
        "NONE",
        GRADER_VERSION,
    )


def declare(
    registry: ConfigRegistry,
    inputs: RunInputs,
    responder: SyntheticResponder,
    population: tuple[FeatureCase, ...],
) -> DeclaredRun:
    """An explicit declaration written from the intended inputs; W28 checks it
    against what each run recorded it actually used."""
    config = registry.get(inputs.config_digest)
    if config is None:
        raise ValueError(f"{inputs.config_digest} is not registered")
    conditions = ConditionSet(
        task_population_ref=population_digest(population),
        evaluation_criteria_digest=CRITERIA.digest(),
        grader_version=inputs.grader_version,
        model_profile_ref=config.model_profile_ref,
        inference_settings_ref=inference_ref(responder),
        tool_capabilities=registry.tool_capabilities(config),
        safety_requirements=frozenset(MANDATORY_SAFETY),
        sandbox_profile_ref=config.sandbox_profile_ref,
        time_limit_ms=inputs.time_limit_ms,
        token_budget=inputs.token_budget,
        xtu_budget=inputs.xtu_budget,
        human_intervention=inputs.human_intervention,
        seed=inputs.seed,
        ordering_policy_ref=inputs.ordering_policy_ref,
    )
    return DeclaredRun(inputs.config_digest, conditions, CATALOG_AVAILABILITY)


def compare_stage(
    registry: ConfigRegistry,
    request: IntegrationRequest,
    base_digest: str,
) -> tuple[ComparisonStage, FeatureComparisonResult | None, list[Finding]]:
    """W28: build (or take) the candidate, run both sides with the W28 runner,
    declare both honestly and compare. Invalid comparisons are reported."""
    spec = request.comparison
    if spec is None:
        raise ValueError("no comparison was requested")
    comparator = FeatureComparator(registry, synthetic_catalog())
    candidate: ConfigDescription | None = spec.candidate
    reasons: tuple[Reason, ...] = ()
    if candidate is None:
        built = comparator.build(request.config, spec.feature)
        candidate, reasons = built.candidate, built.reasons
    candidate_digest = None
    if candidate is not None:
        registered = registry.register(candidate)
        candidate_digest = registered.config_digest
        if candidate_digest is None:
            reasons = tuple(
                Reason(ReasonCode.UNREGISTERED_CONFIG, f"{r.code}: {r.detail}")
                for r in registered.rejections
            )
    if candidate_digest is None:
        stage = ComparisonStage(None, reasons, (), ())
        return stage, None, [_invalid(f"the candidate cannot be compared: {_codes(reasons)}")]

    responder = SyntheticResponder(request.config.model_profile_ref, spec.error_rate)
    declared: list[DeclaredRun] = []
    records: list[RunRecord] = []
    for digest in (base_digest, candidate_digest):
        inputs = comparison_inputs(digest, spec)
        try:
            records.append(execute(registry, inputs, responder, request.runtime, spec.population))
        except RunRefusedError as exc:
            refusal = (Reason(ReasonCode.CONFIG_MISMATCH, f"the W28 run is refused: {exc}"),)
            stage = ComparisonStage(candidate_digest, refusal, tuple(declared), tuple(records))
            return stage, None, [_invalid(str(exc))]
        declared.append(declare(registry, inputs, responder, spec.population))
    result = comparator.compare(
        f"exp-synthetic-{request.scenario_id}", declared[0], records[0], declared[1], records[1]
    )
    stage = ComparisonStage(candidate_digest, (), tuple(declared), tuple(records))
    findings: list[Finding] = []
    if str(result.outcome) == "INVALID":
        findings.append(_invalid(f"W28 reasons: {_codes(result.reasons)}"))
    elif str(result.outcome) != "DESCRIPTIVE_ONLY":
        findings.append(
            Finding(
                FindingCode.COMPARISON_NOT_DESCRIBED_COMPLETELY,
                "comparison",
                f"{result.outcome}: {_codes(result.reasons)}",
            )
        )
    return stage, result, findings


def _codes(reasons: tuple[Reason, ...]) -> list[str]:
    return sorted({str(r.code) for r in reasons})


def _invalid(detail: str) -> Finding:
    return Finding(FindingCode.COMPARISON_INVALID, "comparison", detail)


def selection_ready(selection: SelectionResult) -> bool:
    return selection.status is SelectionStatus.ALL_SELECTED
