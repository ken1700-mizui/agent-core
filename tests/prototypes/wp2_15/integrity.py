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
"""

from __future__ import annotations

import dataclasses

from prototypes.wp2_12.scoring import score
from prototypes.wp2_13.model import canonical_digest
from prototypes.wp2_13.pipeline import CRITERIA
from prototypes.wp2_15.model import (
    IntegratedRun,
    IntegrityCode,
    IntegrityReason,
    IntegrityResult,
    PipelineStatus,
)
from prototypes.wp2_15.stages import (
    compare_stage,
    evaluate_suite,
    freeze,
    lifecycle_conditions,
    new_registry,
    observation,
    replay_case,
    select,
    verification_plan,
)

M, D, F = IntegrityCode.RECORD_MISSING, IntegrityCode.RECORD_DUPLICATE, IntegrityCode.RECORD_FOREIGN
INC, SUB = IntegrityCode.RECORD_INCONSISTENT, IntegrityCode.RECORD_SUBSTITUTED


def _stopped_run(run: IntegratedRun) -> list[IntegrityReason]:
    """A blocked or rejected run must not carry anything evaluated."""
    carried = [
        name
        for name, value in (
            ("observations", run.observations),
            ("report", run.report),
            ("score", run.score),
            ("binding", run.binding),
            ("comparison", run.comparison),
        )
        if value
    ]
    if carried:
        return [IntegrityReason(INC, f"a {run.status} run carries {carried}")]
    return []


def _population(run: IntegratedRun) -> tuple[list[IntegrityReason], set[str]]:
    found: list[IntegrityReason] = []
    population = set(run.request.case_ids)
    counts: dict[str, int] = {}
    for obs in run.observations:
        counts[obs.case_id] = counts.get(obs.case_id, 0) + 1
    for cid in sorted(c for c, n in counts.items() if n > 1):
        found.append(IntegrityReason(D, f"observation {cid} appears {counts[cid]} times"))
    for cid in sorted(set(counts) - population):
        found.append(IntegrityReason(F, f"observation {cid} is not in the population"))
    for cid in sorted(population - set(counts)):
        found.append(IntegrityReason(M, f"observation {cid} is missing"))
    single = {c for c, n in counts.items() if n == 1} & population
    return found, single


def _lifecycle(run: IntegratedRun) -> list[IntegrityReason]:
    req, found = run.request, []
    selection, planning = run.selection, run.planning
    if selection is None or planning is None or planning.plan is None:
        return [IntegrityReason(M, "a completed run needs its selection and plan")]
    if selection.recompute_digest() != selection.decision_digest:
        found.append(IntegrityReason(INC, "the W24 selection does not match its digest"))
    if selection.task_id != req.task.task.task_id:
        found.append(IntegrityReason(INC, "the W24 selection is for another task"))
    fresh_selection = select(req.task, req)
    if selection.decision_digest != fresh_selection.decision_digest:
        found.append(IntegrityReason(SUB, "the W24 selection is not the one the task gives"))
    fresh_plan = verification_plan(req.task, fresh_selection).plan
    plan = planning.plan
    if fresh_plan is None or plan != fresh_plan:
        found.append(IntegrityReason(SUB, "the W25 plan is not the one the task gives"))
    if plan.task_ref != req.task.task_ref or plan.selection_digest != selection.decision_digest:
        found.append(IntegrityReason(INC, "the W25 plan names another task or selection"))

    population, single = _population(run)
    found += population
    executions = {c.case_id: c for c in req.execution.cases}
    gradings = {c.case_id: c for c in req.grading.cases}
    applied = {c.case_id: c for c in run.case_runs}
    for obs in run.observations:
        cid = obs.case_id
        if cid not in single or cid not in executions or fresh_plan is None:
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
        if cid not in applied or 2 * applied[cid].attempts_applied != len(outcomes):
            found.append(IntegrityReason(INC, f"{cid}: the applied attempts are misrecorded"))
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
    if run.report is None and run.status is not PipelineStatus.STAGES_COMPLETED:
        return IntegrityResult(tuple(_stopped_run(run)))
    found = _lifecycle(run) + _evaluation(run) + _comparison(run)
    return IntegrityResult(tuple(found))


def reverify(run: IntegratedRun) -> IntegratedRun:
    """The run with a fresh integrity result; a failed check makes it REJECTED."""
    result = verify_integration(run)
    status = run.status if result.ok else PipelineStatus.REJECTED
    return dataclasses.replace(run, integrity=result, status=status)
