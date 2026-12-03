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
inconsistent input stops it before anything is evaluated (REJECTED). Nothing is
executed, retried, accepted or authorized; every acceptance field stays false.
"""

from __future__ import annotations

import dataclasses

from prototypes.wp2_09.model import SelectionResult
from prototypes.wp2_10.model import PlanningResult
from prototypes.wp2_12.model import CaseStatus
from prototypes.wp2_12.scoring import score
from prototypes.wp2_13.model import RegistrationResult
from prototypes.wp2_15.integrity import verify_integration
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
    bind,
    case_findings,
    compare_stage,
    evaluate_suite,
    freeze,
    new_registry,
    observation,
    planning_findings,
    replay_case,
    runtime_findings,
    select,
    unmet_findings,
    verification_plan,
)


def _population(request: IntegrationRequest) -> list[Finding]:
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
    return dataclasses.replace(run, integrity=verify_integration(run))


def run_integrated(request: IntegrationRequest) -> IntegratedRun:
    if not isinstance(request, IntegrationRequest):
        raise TypeError("run_integrated takes a typed IntegrationRequest, nothing else")

    findings = _population(request)
    if findings:
        return _stopped(request, PipelineStatus.REJECTED, findings)

    registry = new_registry()
    registration = registry.register(request.config)
    digest = registration.config_digest
    if digest is None:
        findings = [
            Finding(FindingCode.CONFIG_REJECTED, "registration", f"{r.code}: {r.detail}")
            for r in registration.rejections
        ]
        return _stopped(request, PipelineStatus.BLOCKED, findings, registration=registration)

    findings += runtime_findings(request.runtime)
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
    if findings or planning.plan is None:
        return _stopped(
            request,
            PipelineStatus.BLOCKED,
            findings,
            config_digest=digest,
            registration=registration,
            selection=selection,
            planning=planning,
        )

    plan = planning.plan
    executions = {c.case_id: c for c in ex.cases}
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
    integrity = verify_integration(run)
    status = run.status if integrity.ok else PipelineStatus.REJECTED
    return dataclasses.replace(run, integrity=integrity, status=status)
