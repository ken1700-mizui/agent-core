"""W29-B: integration integrity across the whole synthetic pipeline (PROTOTYPE).

``verify_integration`` re-derives, from the run's own request and with the same
stage functions, what every record should be, and checks the identities that
link the stages: task, case population, configuration, W24 selection, W25 plan,
execution and grading observations, corrections, W26 report and score, W27
binding and the W28 comparison. Missing, duplicate, foreign, inconsistent and
substituted records are reported.

This is content-digest consistency, not authentication: there is no signature or
MAC, and a request rewritten consistently from the start would verify. The
result says so (``evidence_authenticated`` is always false).

Common mode: the replay re-derives records with the same stage functions the
orchestrator uses, so an error shared by both is not detected. W31 adds targeted
independent checks for the W30 findings only: the publication contract
(``model.publication_problems``), one-to-one case populations, and attempt
accounting derived by ``accounting.expected_accounting`` without the W25 machine.
A failed check publishes the run as REJECTED through ``model.withhold``; a
rejection is final.

W33 (W32 findings): before anything else, ``stages.admit`` is run again on the
run's own request and the status, registration, configuration identity, blocking
findings and stage proposals must be the ones it gives (with or without a
comparison). An intake problem of the request (missing, duplicate or foreign
execution or grading fixtures, shared provenance) is a structured rejection here,
before any record is keyed by case id. Attempt counters must be exact integers.
``admit`` is the orchestrator's own function, so this is common mode too.
"""

from __future__ import annotations

import dataclasses

from prototypes.wp2_12.scoring import score
from prototypes.wp2_13.model import canonical_digest
from prototypes.wp2_13.pipeline import CRITERIA
from prototypes.wp2_15.accounting import expected_accounting
from prototypes.wp2_15.model import (
    FindingCode,
    IntegratedRun,
    IntegrityCode,
    IntegrityReason,
    IntegrityResult,
    PipelineStatus,
    one_to_one_problems,
    withhold,
)
from prototypes.wp2_15.stages import (
    admit,
    compare_stage,
    evaluate_suite,
    freeze,
    lifecycle_conditions,
    new_registry,
    observation,
    replay_case,
)

M, D, F = IntegrityCode.RECORD_MISSING, IntegrityCode.RECORD_DUPLICATE, IntegrityCode.RECORD_FOREIGN
INC, SUB = IntegrityCode.RECORD_INCONSISTENT, IntegrityCode.RECORD_SUBSTITUTED


KIND_CODE = {"duplicate": D, "foreign": F, "missing": M}
INTAKE_CODE = {
    FindingCode.RECORD_MISSING: M,
    FindingCode.RECORD_DUPLICATE: D,
    FindingCode.RECORD_FOREIGN: F,
    FindingCode.PROVENANCE_NOT_SEPARATE: INC,
}


def _admission(run: IntegratedRun) -> list[IntegrityReason]:
    """W33-A/B: the run must be what its own request gives before any observation:
    status, registration, configuration identity and, for a refusal, the blocking
    findings and stage proposals. Nothing of the request is keyed by case id here."""
    req = run.request
    fresh = admit(req, new_registry())
    found = [
        IntegrityReason(INTAKE_CODE[f.code], f"the request's {f.detail}") for f in fresh.intake
    ]
    if run.status is not fresh.status:
        found.append(
            IntegrityReason(
                SUB, f"the status {run.status} is not the one the request gives ({fresh.status})"
            )
        )
    if fresh.intake:
        return found  # the request's fixtures are not one-to-one: stop before keyed access
    if run.registration != fresh.registration:
        found.append(
            IntegrityReason(
                SUB, "the registration is not the one the request's configuration gives"
            )
        )
    if run.config_digest != fresh.config_digest:
        found.append(
            IntegrityReason(
                SUB, "the configuration identity is not the one the request's configuration gives"
            )
        )
    if run.status is not PipelineStatus.BLOCKED:
        return found
    if run.findings != fresh.blocking:
        found.append(
            IntegrityReason(SUB, "the blocking findings are not the ones the request gives")
        )
    if run.selection is not None and fresh.selection is not None:
        if run.selection.decision_digest != fresh.selection.decision_digest:
            found.append(IntegrityReason(SUB, "the W24 selection is not the one the task gives"))
        if run.planning is not None and run.planning != fresh.planning:
            found.append(IntegrityReason(SUB, "the W25 plan is not the one the task gives"))
    elif (run.selection, run.planning) != (fresh.selection, fresh.planning):
        found.append(IntegrityReason(SUB, "the stage proposals are not the ones the request gives"))
    return found


def _population(run: IntegratedRun) -> tuple[list[IntegrityReason], set[str]]:
    """The execution fixtures, observations and case runs are each one-to-one with
    the requested population (grading fixtures may be missing, never duplicate or
    foreign). Returns the reasons and the case ids present exactly once in all
    three, the only ids that are ever keyed."""
    found: list[IntegrityReason] = []
    req = run.request
    population = req.case_ids
    single = set(population)
    grading = one_to_one_problems([c.case_id for c in req.grading.cases], population)
    for kind, cid in grading:
        if kind != "missing":
            found.append(IntegrityReason(KIND_CODE[kind], f"grading fixture {cid}: {kind}"))
            single.discard(cid)
    for name, ids in (
        ("execution fixture", [c.case_id for c in req.execution.cases]),
        ("observation", [o.case_id for o in run.observations]),
        ("case run", [c.case_id for c in run.case_runs]),
    ):
        for kind, cid in one_to_one_problems(ids, population):
            found.append(IntegrityReason(KIND_CODE[kind], f"{name} {cid}: {kind}"))
            single.discard(cid)
    for obs in run.observations:
        if obs.execution.case_id != obs.case_id:
            found.append(
                IntegrityReason(SUB, f"{obs.case_id}: the execution record is of another case")
            )
    return found, single


def _accounting(run: IntegratedRun, single: set[str]) -> list[IntegrityReason]:
    """Attempt accounting against values derived independently of the W25 machine."""
    found: list[IntegrityReason] = []
    req = run.request
    # keyed only by the ids that are present exactly once everywhere (``_population``)
    executions = {c.case_id: c for c in req.execution.cases if c.case_id in single}
    case_runs = {c.case_id: c for c in run.case_runs if c.case_id in single}
    observations = {o.case_id: o for o in run.observations if o.case_id in single}
    for cid in sorted(single):
        expected = expected_accounting(executions[cid].attempts, req.task.max_repairs)
        case_run = case_runs[cid]
        got = (case_run.attempts_applied, case_run.attempts_not_applied)
        if not all(type(n) is int for n in got):  # True == 1 and 1.0 == 1 in Python
            found.append(
                IntegrityReason(INC, f"{cid}: attempt counters must be integers, got {got!r}")
            )
        elif got != (expected.applied, expected.not_applied):
            found.append(
                IntegrityReason(
                    INC,
                    f"{cid}: attempts applied/not applied {got[0]}/{got[1]}, independently "
                    f"expected {expected.applied}/{expected.not_applied}",
                )
            )
        outcomes = observations[cid].execution.outcomes
        evidence = sum(1 for o in outcomes if str(o.decision.from_status) == "VERIFYING")
        proposals = sum(1 for o in outcomes if o.correction is not None)
        final = str(outcomes[-1].state.status) if outcomes else None
        if (evidence, len(outcomes)) != (expected.applied, 2 * expected.applied):
            found.append(
                IntegrityReason(
                    INC,
                    f"{cid}: the record shows {evidence} applied attempt(s) in {len(outcomes)} "
                    f"transitions, independently expected {expected.applied}",
                )
            )
        if (proposals, final) != (expected.proposals, expected.final_status):
            found.append(
                IntegrityReason(
                    INC,
                    f"{cid}: {proposals} correction proposal(s) ending {final}, independently "
                    f"expected {expected.proposals} ending {expected.final_status}",
                )
            )
    return found


def _lifecycle(run: IntegratedRun) -> list[IntegrityReason]:
    req, found = run.request, []
    selection, planning = run.selection, run.planning
    if selection is None or planning is None or planning.plan is None:
        return [IntegrityReason(M, "a completed run needs its selection and plan")]
    if selection.recompute_digest() != selection.decision_digest:
        found.append(IntegrityReason(INC, "the W24 selection does not match its digest"))
    if selection.task_id != req.task.task.task_id:
        found.append(IntegrityReason(INC, "the W24 selection is for another task"))
    population, single = _population(run)  # first: nothing below keys another id
    found += population
    admitted = admit(req, new_registry())
    fresh_selection, fresh_planning = admitted.selection, admitted.planning
    fresh_plan = None if fresh_planning is None else fresh_planning.plan
    if fresh_selection is None or fresh_plan is None:
        found.append(IntegrityReason(M, "the request gives no selection or plan"))
    elif selection.decision_digest != fresh_selection.decision_digest:
        found.append(IntegrityReason(SUB, "the W24 selection is not the one the task gives"))
    plan = planning.plan
    if fresh_plan is not None and plan != fresh_plan:
        found.append(IntegrityReason(SUB, "the W25 plan is not the one the task gives"))
    if plan.task_ref != req.task.task_ref or plan.selection_digest != selection.decision_digest:
        found.append(IntegrityReason(INC, "the W25 plan names another task or selection"))
    found += _accounting(run, single)
    executions = {c.case_id: c for c in req.execution.cases if c.case_id in single}
    gradings = {c.case_id: c for c in req.grading.cases if c.case_id in single}
    for obs in run.observations:
        cid = obs.case_id
        if cid not in single or fresh_plan is None or fresh_selection is None:
            continue
        expected = observation(
            replay_case(fresh_plan, fresh_selection.decision_digest, executions[cid])[0],
            executions[cid],
            gradings.get(cid),
        )
        for part in ("execution", "grading", "safety", "ledger", "env_fault"):
            if getattr(obs, part) != getattr(expected, part):
                found.append(IntegrityReason(SUB, f"{cid}: the {part} record is not the fixture's"))
        outcomes = obs.execution.outcomes
        proposals = sum(1 for o in outcomes if o.correction is not None)
        if outcomes and outcomes[-1].state.repairs != proposals:
            found.append(IntegrityReason(INC, f"{cid}: repairs differ from the proposals"))
    return found


def _evaluation(run: IntegratedRun) -> list[IntegrityReason]:
    req, found = run.request, []
    suite, report, scored, binding = run.suite, run.report, run.score, run.binding
    if suite is None or report is None or scored is None or binding is None:
        return [IntegrityReason(M, "a completed run needs its suite, report, score and binding")]
    if run.config_digest is None:
        return [IntegrityReason(M, "a completed run needs its configuration identity")]
    if suite != freeze(req.task, run.config_digest, req.case_ids):
        found.append(IntegrityReason(SUB, "the suite is not the population's frozen suite"))
    if suite.criteria_digest != CRITERIA.digest():
        found.append(IntegrityReason(INC, "the suite was frozen with other criteria"))
    if report.recompute_digest() != report.report_digest:
        found.append(IntegrityReason(INC, "the W26 report does not match its digest"))
    if evaluate_suite(suite, run.observations).report_digest != report.report_digest:
        found.append(
            IntegrityReason(SUB, "the W26 report is not the evaluation of the observations")
        )
    if scored != score(report, req.scoring_policy):
        found.append(IntegrityReason(SUB, "the score is not the report's under the stated policy"))
    if binding.binding_digest != canonical_digest(binding.body()):
        found.append(IntegrityReason(INC, "the W27 binding does not match its digest"))
    if (binding.config_digest, binding.report_digest, binding.suite_digest) != (
        run.config_digest,
        report.report_digest,
        suite.suite_digest,
    ) or binding.run != lifecycle_conditions(req):
        found.append(IntegrityReason(SUB, "the W27 binding binds another configuration or report"))
    return found


def _comparison(run: IntegratedRun) -> list[IntegrityReason]:
    req, result, stage = run.request, run.comparison, run.comparison_stage
    if req.comparison is None:
        if result is not None or stage is not None:
            return [IntegrityReason(INC, "a comparison is present that was never requested")]
        return []
    if stage is None or run.config_digest is None:
        return [IntegrityReason(M, "the requested comparison stage is missing")]
    found: list[IntegrityReason] = []
    if result is not None:
        if result.comparison_digest != canonical_digest(result.body()):
            found.append(IntegrityReason(INC, "the W28 comparison does not match its digest"))
        if result.base_digest != run.config_digest:
            found.append(IntegrityReason(INC, "the comparison's base is not the configuration"))
        if result.candidate_digest != stage.candidate_digest:
            found.append(IntegrityReason(INC, "the comparison's candidate is not the stage's"))
    selection = run.selection
    for record in stage.records:
        if record.recompute_digest() != record.record_digest:
            found.append(IntegrityReason(INC, "a W28 run record does not match its digest"))
        if selection is not None and record.manifest.selection_digest != selection.decision_digest:
            found.append(IntegrityReason(INC, "the comparison ran another task's selection"))
    registry = new_registry()
    if registry.register(req.config).config_digest != run.config_digest:
        return [*found, IntegrityReason(INC, "the configuration identity does not recompute")]
    fresh_stage, fresh, _ = compare_stage(registry, req, run.config_digest)
    fresh_digest = None if fresh is None else fresh.comparison_digest
    current = None if result is None else result.comparison_digest
    if current != fresh_digest or stage != fresh_stage:
        found.append(IntegrityReason(SUB, "the comparison is not the one the request gives"))
    return found


def verify_integration(run: IntegratedRun) -> IntegrityResult:
    if run.status is PipelineStatus.REJECTED:
        return IntegrityResult(run.integrity.reasons)  # a rejection is final
    found = _admission(run)
    if found or run.status is PipelineStatus.BLOCKED:
        return IntegrityResult(tuple(found))
    found = _lifecycle(run) + _evaluation(run) + _comparison(run)
    return IntegrityResult(tuple(found))


def publish(run: IntegratedRun, result: IntegrityResult) -> IntegratedRun:
    """The public result: the run with its integrity result, or, when the check
    failed, a REJECTED run that publishes nothing derived (``model.withhold``)."""
    if result.ok:
        return dataclasses.replace(run, integrity=result)
    return withhold(run, result)


def reverify(run: IntegratedRun) -> IntegratedRun:
    """The run checked again and published. A REJECTED run stays as it is."""
    if run.status is PipelineStatus.REJECTED:
        return run
    return publish(run, verify_integration(run))
