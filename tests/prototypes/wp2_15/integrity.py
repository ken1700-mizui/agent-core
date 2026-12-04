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

W35 (W34 findings): the selection and plan are compared by content with the ones
the request gives, on the BLOCKED path as well as the completed one; a stored
digest is never trusted without its content (``_proposals``). The binding is
compared in full. A completed run's findings must be exactly the ones re-derived
from the request through ``stages.replay_population``, ``stages.evaluation_findings``
and the comparison stage: same codes, stages, details and case attribution, in the
same order and multiplicity (``_findings``). These are the orchestrator's own
functions (common mode); the W35 tests compare them with hand-derived values.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from enum import Enum
from typing import Any

from prototypes.wp2_10.model import canonical_digest as plan_digest
from prototypes.wp2_12.model import BenchmarkObservation, EvaluationReport
from prototypes.wp2_12.scoring import score
from prototypes.wp2_13.model import canonical_digest
from prototypes.wp2_13.pipeline import CRITERIA
from prototypes.wp2_15.accounting import expected_accounting
from prototypes.wp2_15.model import (
    Finding,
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
    Admission,
    admit,
    bind,
    compare_stage,
    evaluate_suite,
    evaluation_findings,
    freeze,
    lifecycle_conditions,
    new_registry,
    replay_population,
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


SELECTION_PARTS = ("task_id", "status", "decisions", "unmet", "screening", "decision_digest")


def _form(value: object) -> object:
    """W37-A (W36-01): a value with the exact type of every nested part, so that a
    comparison cannot pass on Python's value equality alone (``2.0 == 2``,
    ``False == 0``, a plain str equal to a StrEnum member)."""
    kind = type(value).__qualname__
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return (
            kind,
            tuple((f.name, _form(getattr(value, f.name))) for f in dataclasses.fields(value)),
        )
    if isinstance(value, Enum):
        return (kind, value.value)
    if isinstance(value, (tuple, list)):
        return (kind, tuple(_form(v) for v in value))
    if isinstance(value, (set, frozenset)):
        return (kind, tuple(sorted((_form(v) for v in value), key=repr)))
    if isinstance(value, Mapping):
        return (kind, tuple(sorted(((_form(k), _form(v)) for k, v in value.items()), key=repr)))
    return (kind, value)


def _differs(got: object, want: object) -> bool:
    """Different by value, or equal only by Python's value equality (W37-A)."""
    return bool(got != want) or _form(got) != _form(want)


def _differing(got: object, want: object, parts: tuple[str, ...]) -> list[str]:
    return [p for p in parts if _differs(getattr(got, p), getattr(want, p))]


def _proposals(run: IntegratedRun, fresh: Admission) -> list[IntegrityReason]:
    """W35-A: the W24 selection and the W25 plan, whatever the status, by their
    content: each must match its own digest, name the request's task, and be equal,
    part by part, to the one the request gives."""
    req, found = run.request, []
    selection, planning = run.selection, run.planning
    plan = None if planning is None else planning.plan
    if selection is not None:
        if selection.recompute_digest() != selection.decision_digest:
            found.append(IntegrityReason(INC, "the W24 selection does not match its digest"))
        if selection.task_id != req.task.task.task_id:
            found.append(IntegrityReason(INC, "the W24 selection is for another task"))
    if plan is not None:
        if plan_digest(plan.body()) != plan.plan_digest:  # the W25 digest domain
            found.append(IntegrityReason(INC, "the W25 plan does not match its digest"))
        if selection is not None and (
            plan.task_ref != req.task.task_ref or plan.selection_digest != selection.decision_digest
        ):
            found.append(IntegrityReason(INC, "the W25 plan names another task or selection"))
    want_selection, want_planning = fresh.selection, fresh.planning
    if selection is None or want_selection is None or planning is None or want_planning is None:
        if _differs((selection, planning), (want_selection, want_planning)):
            found.append(
                IntegrityReason(SUB, "the stage proposals are not the ones the request gives")
            )
        return found
    if _differs(selection, want_selection):
        found.append(IntegrityReason(SUB, "the W24 selection is not the one the task gives"))
        found += [
            IntegrityReason(SUB, f"the W24 selection's {part} is not the one the request gives")
            for part in _differing(selection, want_selection, SELECTION_PARTS)
        ]
    if _differs(planning, want_planning):
        found.append(IntegrityReason(SUB, "the W25 plan is not the one the task gives"))
        if _differs(planning.blockers, want_planning.blockers):
            found.append(
                IntegrityReason(SUB, "the W25 plan's blockers are not the ones the request gives")
            )
    return found


def _admission(run: IntegratedRun) -> list[IntegrityReason]:
    """W33-A/B: the run must be what its own request gives before any observation:
    status, registration, configuration identity and, for a refusal, the blocking
    findings and stage proposals (by content, W35). Nothing of the request is keyed
    by case id here."""
    fresh = admit(run.request, new_registry())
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
    if _differs(run.registration, fresh.registration):
        found.append(
            IntegrityReason(
                SUB, "the registration is not the one the request's configuration gives"
            )
        )
    if _differs(run.config_digest, fresh.config_digest):
        found.append(
            IntegrityReason(
                SUB, "the configuration identity is not the one the request's configuration gives"
            )
        )
    if run.status is not PipelineStatus.BLOCKED:
        return found
    if _differs(run.findings, fresh.blocking):
        found.append(
            IntegrityReason(SUB, "the blocking findings are not the ones the request gives")
        )
    return found + _proposals(run, fresh)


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


Replayed = tuple[tuple[Any, ...], tuple[BenchmarkObservation, ...], tuple[Finding, ...]]


def _lifecycle(
    run: IntegratedRun, fresh: Admission
) -> tuple[list[IntegrityReason], Replayed | None]:
    """The proposals, the case population, the independent accounting and every
    observation against the request's replay. Returns the replay (case runs,
    observations, lifecycle findings) when the request admits one."""
    req = run.request
    selection, planning = run.selection, run.planning
    if selection is None or planning is None or planning.plan is None:
        return [IntegrityReason(M, "a completed run needs its selection and plan")], None
    population, single = _population(run)  # first: nothing below keys another id
    found = _proposals(run, fresh) + population
    fresh_plan = None if fresh.planning is None else fresh.planning.plan
    replayed: Replayed | None = None
    if fresh.status is not PipelineStatus.STAGES_COMPLETED or fresh.selection is None:
        found.append(IntegrityReason(M, "the request gives no selection or plan"))
    elif fresh_plan is not None:  # the request passed intake: one fixture per case
        replayed = replay_population(req, fresh_plan, fresh.selection.decision_digest)
    found += _accounting(run, single)
    if replayed is None:
        return found, None
    expected = {o.case_id: o for o in replayed[1]}
    for obs in run.observations:
        cid = obs.case_id
        if cid not in single:
            continue
        for part in ("execution", "grading", "safety", "ledger", "env_fault"):
            if _differs(getattr(obs, part), getattr(expected[cid], part)):
                found.append(IntegrityReason(SUB, f"{cid}: the {part} record is not the fixture's"))
        outcomes = obs.execution.outcomes
        proposals = sum(1 for o in outcomes if o.correction is not None)
        if outcomes and outcomes[-1].state.repairs != proposals:
            found.append(IntegrityReason(INC, f"{cid}: repairs differ from the proposals"))
    return found, replayed


def _evaluation(
    run: IntegratedRun, replayed: Replayed | None
) -> tuple[list[IntegrityReason], EvaluationReport | None]:
    """The suite, report, score and binding, each in full. Returns the evaluation
    of the replayed observations (the source of the evaluation findings)."""
    req, found = run.request, []
    suite, report, scored, binding = run.suite, run.report, run.score, run.binding
    if suite is None or report is None or scored is None or binding is None:
        missing = "a completed run needs its suite, report, score and binding"
        return [IntegrityReason(M, missing)], None
    if run.config_digest is None:
        return [IntegrityReason(M, "a completed run needs its configuration identity")], None
    fresh_suite = freeze(req.task, run.config_digest, req.case_ids)
    fresh_report = None if replayed is None else evaluate_suite(fresh_suite, replayed[1])
    if _differs(suite, fresh_suite):
        found.append(IntegrityReason(SUB, "the suite is not the population's frozen suite"))
    if suite.criteria_digest != CRITERIA.digest():
        found.append(IntegrityReason(INC, "the suite was frozen with other criteria"))
    if report.recompute_digest() != report.report_digest:
        found.append(IntegrityReason(INC, "the W26 report does not match its digest"))
    if _differs(evaluate_suite(suite, run.observations), report) or (
        fresh_report is not None and _differs(fresh_report, report)
    ):
        found.append(
            IntegrityReason(SUB, "the W26 report is not the evaluation of the observations")
        )
    if _differs(scored, score(report, req.scoring_policy)):
        found.append(IntegrityReason(SUB, "the score is not the report's under the stated policy"))
    if binding.binding_digest != canonical_digest(binding.body()):
        found.append(IntegrityReason(INC, "the W27 binding does not match its digest"))
    if (binding.config_digest, binding.report_digest, binding.suite_digest) != (
        run.config_digest,
        report.report_digest,
        suite.suite_digest,
    ) or binding.run != lifecycle_conditions(req):
        found.append(IntegrityReason(SUB, "the W27 binding binds another configuration or report"))
    # W35-D: every field (catalog, suite id, criteria), not only the digests above
    registry = new_registry()
    if (
        fresh_report is not None
        and registry.register(req.config).config_digest == run.config_digest
        and _differs(binding, bind(registry, req, run.config_digest, fresh_suite, fresh_report))
    ):
        found.append(
            IntegrityReason(SUB, "the W27 binding is not the one the request's records give")
        )
    return found, fresh_report


def _comparison(run: IntegratedRun) -> tuple[list[IntegrityReason], list[Finding] | None]:
    """The W28 stage and result against the request's. Returns the comparison
    findings the request gives (none without a comparison; None when they cannot
    be re-derived, which is always reported)."""
    req, result, stage = run.request, run.comparison, run.comparison_stage
    if req.comparison is None:
        if result is not None or stage is not None:
            return [IntegrityReason(INC, "a comparison is present that was never requested")], []
        return [], []
    if stage is None or run.config_digest is None:
        return [IntegrityReason(M, "the requested comparison stage is missing")], None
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
        recompute = IntegrityReason(INC, "the configuration identity does not recompute")
        return [*found, recompute], None
    fresh_stage, fresh, fresh_findings = compare_stage(registry, req, run.config_digest)
    if _differs(result, fresh) or _differs(stage, fresh_stage):
        found.append(IntegrityReason(SUB, "the comparison is not the one the request gives"))
    return found, fresh_findings


def _label(f: Finding) -> str:
    return f"{f.code} ({f.stage}, {f.case_id or 'run'})"


def _findings(got: tuple[Finding, ...], want: list[Finding]) -> list[IntegrityReason]:
    """W35-B: a finding's identity is its code, stage, detail and case; the list must
    be the derived one exactly (order and multiplicity). Every difference is named:
    another case, another detail, a missing finding, an unsupported one, the order."""
    if not _differs(list(got), want):
        return []
    missing, extra = list(want), []
    for f in got:
        if f in missing:
            missing.remove(f)
        else:
            extra.append(f)
    found: list[IntegrityReason] = []
    for f in list(extra):
        twin = next(
            (m for m in missing if (m.code, m.stage, m.detail) == (f.code, f.stage, f.detail)),
            None,
        )
        if twin is None:
            twin = next(
                (
                    m
                    for m in missing
                    if (m.code, m.stage, m.case_id) == (f.code, f.stage, f.case_id)
                ),
                None,
            )
            what = "its detail is not the one the records give"
        else:
            what = f"the records give it to {twin.case_id or 'the run'}"
        if twin is not None:
            found.append(IntegrityReason(SUB, f"the finding {_label(f)}: {what}"))
            extra.remove(f)
            missing.remove(twin)
    found += [
        IntegrityReason(M, f"the finding {_label(f)} is missing: the validated records give it")
        for f in missing
    ]
    found += [
        IntegrityReason(SUB, f"the finding {_label(f)} is not supported by the validated records")
        for f in extra
    ]
    if not found:
        found.append(IntegrityReason(INC, "the findings are not in their derivation order"))
    return found


def verify_integration(run: IntegratedRun) -> IntegrityResult:
    if run.status is PipelineStatus.REJECTED:
        return IntegrityResult(run.integrity.reasons)  # a rejection is final
    found = _admission(run)
    if found or run.status is PipelineStatus.BLOCKED:
        return IntegrityResult(tuple(found))
    found, replayed = _lifecycle(run, admit(run.request, new_registry()))
    evaluated, fresh_report = _evaluation(run, replayed)
    compared, comparison_findings = _comparison(run)
    found += evaluated + compared
    if replayed is not None and fresh_report is not None and comparison_findings is not None:
        want = [*replayed[2], *evaluation_findings(fresh_report), *comparison_findings]
        found += _findings(run.findings, want)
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
