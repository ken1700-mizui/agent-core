"""W29-A: the single synthetic orchestration interface (PROTOTYPE, provisional).

``run_integrated`` takes one typed ``IntegrationRequest`` (no natural-language
execution) and runs, in order:

  intake (population, provenance) -> W27 registration -> runtime declaration ->
  W24 tool-selection proposal -> W25 verification plan -> configuration check of
  the execution fixture -> per case: W25 verification and correction decisions on
  explicit synthetic execution observations, plus the independent grading fixture
  -> W26 aggregation and scoring -> W27 binding -> W28 feature comparison ->
  W29-B integrity check.

A refusal stops the run before any observation is accepted (BLOCKED); an
inconsistent input stops it before anything is evaluated (REJECTED). A failed
integrity check also publishes the run as REJECTED, with nothing derived
published (W31, the publication contract in ``model.py``). The steps before any
observation are ``stages.admit`` (W33), which the integrity check runs again from
the run's own request. Nothing is executed,
retried, accepted or authorized; every acceptance field stays false.
"""

from __future__ import annotations

from prototypes.wp2_09.model import SelectionResult
from prototypes.wp2_10.model import PlanningResult
from prototypes.wp2_12.model import CaseStatus
from prototypes.wp2_12.scoring import score
from prototypes.wp2_13.model import RegistrationResult
from prototypes.wp2_15.integrity import publish, verify_integration
from prototypes.wp2_15.model import (
    CaseRun,
    Finding,
    FindingCode,
    IntegratedRun,
    IntegrationRequest,
    IntegrityResult,
    PipelineStatus,
)
from prototypes.wp2_15.stages import (
    admit,
    bind,
    case_findings,
    compare_stage,
    evaluate_suite,
    freeze,
    new_registry,
    observation,
    replay_case,
)


def _stopped(
    request: IntegrationRequest,
    status: PipelineStatus,
    findings: list[Finding],
    *,
    config_digest: str | None = None,
    registration: RegistrationResult | None = None,
    selection: SelectionResult | None = None,
    planning: PlanningResult | None = None,
) -> IntegratedRun:
    """A run stopped before any observation was accepted: the proposals made so
    far are kept for the report; nothing is executed, evaluated or compared."""
    run = IntegratedRun(
        request=request,
        status=status,
        config_digest=config_digest,
        registration=registration,
        selection=selection,
        planning=planning,
        case_runs=(),
        observations=(),
        suite=None,
        report=None,
        score=None,
        binding=None,
        comparison=None,
        comparison_stage=None,
        findings=tuple(findings),
        integrity=IntegrityResult(()),
    )
    return publish(run, verify_integration(run))


def run_integrated(request: IntegrationRequest) -> IntegratedRun:
    if not isinstance(request, IntegrationRequest):
        raise TypeError("run_integrated takes a typed IntegrationRequest, nothing else")

    registry = new_registry()
    admission = admit(request, registry)  # W33: the same function the integrity check uses
    if admission.status is PipelineStatus.REJECTED:
        return _stopped(request, PipelineStatus.REJECTED, list(admission.intake))
    if admission.status is PipelineStatus.BLOCKED:
        return _stopped(
            request,
            PipelineStatus.BLOCKED,
            list(admission.blocking),
            config_digest=admission.config_digest,
            registration=admission.registration,
            selection=admission.selection,
            planning=admission.planning,
        )
    registration, selection, planning = (
        admission.registration,
        admission.selection,
        admission.planning,
    )
    digest = admission.config_digest
    plan = None if planning is None else planning.plan
    if registration is None or selection is None or plan is None or digest is None:
        raise RuntimeError("an admitted request lacks its registration, selection or plan")
    findings: list[Finding] = []

    executions = {c.case_id: c for c in request.execution.cases}  # one-to-one (intake)
    gradings = {c.case_id: c for c in request.grading.cases}
    case_runs, observations = [], []
    for cid in request.case_ids:
        record, applied, not_applied = replay_case(plan, selection.decision_digest, executions[cid])
        findings += case_findings(cid, record, not_applied, request.task.max_repairs)
        case_runs.append(CaseRun(cid, applied, not_applied))
        observations.append(observation(record, executions[cid], gradings.get(cid)))

    suite = freeze(request.task, digest, request.case_ids)
    report = evaluate_suite(suite, tuple(observations))
    for case in report.cases:
        if case.status is CaseStatus.INCOMPLETE:
            findings.append(
                Finding(
                    FindingCode.GRADING_INCOMPLETE,
                    "evaluation",
                    "; ".join(case.reasons) or "incomplete",
                    case.case_id,
                )
            )
        elif case.status is not CaseStatus.EVALUATED:
            findings.append(
                Finding(
                    FindingCode.RECORD_INCONSISTENT,
                    "evaluation",
                    f"{case.status}: {'; '.join(case.reasons)}",
                    case.case_id,
                )
            )
    scored = score(report, request.scoring_policy)
    binding = bind(registry, request, digest, suite, report)

    comparison = stage = None
    if request.comparison is not None:
        stage, comparison, more = compare_stage(registry, request, digest)
        findings += more

    run = IntegratedRun(
        request=request,
        status=PipelineStatus.STAGES_COMPLETED,
        config_digest=digest,
        registration=registration,
        selection=selection,
        planning=planning,
        case_runs=tuple(case_runs),
        observations=tuple(observations),
        suite=suite,
        report=report,
        score=scored,
        binding=binding,
        comparison=comparison,
        comparison_stage=stage,
        findings=tuple(findings),
        integrity=IntegrityResult(()),
    )
    return publish(run, verify_integration(run))
