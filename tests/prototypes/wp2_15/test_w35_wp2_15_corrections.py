"""W35: the W34 publication-integrity findings and the public-result matrix (PROTOTYPE).

W34-01 (MEDIUM): a BLOCKED run's selection was trusted by its stored digest.
W34-02 (MEDIUM): a completed run's findings were never compared with its records.
W34-03 (LOW): a withheld population could skip predecessors (score without report).
W35-D: the matrix of every public field (``W35_W34_PUBLICATION_INTEGRITY_CORRECTIONS.md``).

Expected values are hand-derived from the fixtures and the W24/W25 rules written in
the tables below; they do not call the stage functions. Everything is SYNTHETIC.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest

from prototypes.wp2_09.model import SelectionStatus
from prototypes.wp2_10.model import BlockerCode, PlanBlocker
from prototypes.wp2_10.model import canonical_digest as w25_digest
from prototypes.wp2_13.model import canonical_digest as w27_digest
from prototypes.wp2_15 import demo
from prototypes.wp2_15.integrity import reverify, verify_integration
from prototypes.wp2_15.model import (
    BLOCKING_CODES,
    RUN_COLLECTIONS,
    RUN_TYPES,
    Attempt,
    Finding,
    FindingCode,
    IntegratedRun,
    IntegrityCode,
    IntegrityReason,
    IntegrityResult,
    PipelineStatus,
    WithheldArtifact,
)
from prototypes.wp2_15.orchestrator import run_integrated
from prototypes.wp2_15.render import render_text
from prototypes.wp2_15.scenarios import PASS, base_request, with_cases

REQUESTS = {name: req for name, _, req in demo.requests()}
CONTRACT = "publication contract"


def _run(name: str) -> IntegratedRun:
    return run_integrated(REQUESTS[name])


def _replace(obj: Any, **changes: Any) -> Any:
    """``dataclasses.replace`` with field names chosen at run time (parametrized)."""
    return dataclasses.replace(obj, **changes)


def _details(run: IntegratedRun) -> list[str]:
    return [r.detail for r in run.integrity.reasons]


def _assert_rejected_and_withheld(run: IntegratedRun) -> None:
    assert run.status is PipelineStatus.REJECTED
    assert not run.integrity.ok
    assert run.integrity.evidence_authenticated is False
    for name in ("config_digest", "registration", "selection", "planning", "suite", "report"):
        assert getattr(run, name) is None, name
    for name in ("score", "binding", "comparison", "comparison_stage"):
        assert getattr(run, name) is None, name
    assert run.case_runs == ()
    assert run.observations == ()
    assert run.findings == ()
    assert reverify(run) is run  # a rejection is final


# ================================================================ W35-A (W34-01)

BLOCKED_REGISTERED = (
    "missing_required_tools",
    "configuration_mismatch",
    "unresolved_safety_or_authorization",
)
# hand-derived: the W24 step left unmet (no plan) or a configuration claim (plan made)
BLOCKED_HAS_PLAN = {
    "missing_required_tools": False,
    "configuration_mismatch": True,
    "unresolved_safety_or_authorization": False,
}


def test_w34_01_reproduction_a_forged_selection_with_its_stored_digest() -> None:
    """W34-01: keep decision_digest, take another task id and an empty decision
    population. The frozen W33 code accepted it (BLOCKED, integrity ok)."""
    blocked = _run("missing_required_tools")
    assert blocked.status is PipelineStatus.BLOCKED
    assert reverify(blocked) == blocked
    sel = blocked.selection
    assert sel is not None
    assert sel.decisions
    forged = dataclasses.replace(sel, task_id="task-forged", decisions=())
    assert forged.decision_digest == sel.decision_digest  # the stored digest is kept
    rejected = reverify(dataclasses.replace(blocked, selection=forged))
    _assert_rejected_and_withheld(rejected)
    assert set(_details(rejected)) == {
        "the W24 selection does not match its digest",
        "the W24 selection is for another task",
        "the W24 selection is not the one the task gives",
        "the W24 selection's task_id is not the one the request gives",
        "the W24 selection's decisions is not the one the request gives",
    }
    assert [w.artifact for w in rejected.withheld_evidence] == [
        "registration",
        "selection",
        "findings",
    ]


def _forge_selection(run: IntegratedRun, part: str, keep_digest: bool) -> IntegratedRun:
    sel = run.selection
    assert sel is not None
    value: Any = {
        "task_id": "task-forged",
        "status": next(s for s in SelectionStatus if s is not sel.status),
        "decisions": sel.decisions[:-1],
        "unmet": (*sel.unmet, "s-forged"),
        "screening": sel.screening[:-1],
    }[part]
    forged = _replace(sel, **{part: value})
    if not keep_digest:
        forged = dataclasses.replace(forged, decision_digest=forged.recompute_digest())
    return dataclasses.replace(run, selection=forged)


@pytest.mark.parametrize("keep_digest", [True, False], ids=["stored_digest", "recomputed_digest"])
@pytest.mark.parametrize("part", ["task_id", "status", "decisions", "unmet", "screening"])
@pytest.mark.parametrize("name", [*BLOCKED_REGISTERED, "complete_successful_run"])
def test_every_selection_part_is_compared_by_content(
    name: str, part: str, keep_digest: bool
) -> None:
    rejected = reverify(_forge_selection(_run(name), part, keep_digest))
    _assert_rejected_and_withheld(rejected)
    details = _details(rejected)
    assert "the W24 selection is not the one the task gives" in details
    parts = [
        p
        for p in ("task_id", "status", "decisions", "unmet", "screening", "decision_digest")
        if f"the W24 selection's {p} is not the one the request gives" in details
    ]
    assert parts == ([part] if keep_digest else [part, "decision_digest"])
    assert ("the W24 selection does not match its digest" in details) is keep_digest


@pytest.mark.parametrize("keep_digest", [True, False], ids=["stored_digest", "recomputed_digest"])
@pytest.mark.parametrize("name", ["configuration_mismatch", "complete_successful_run"])
def test_a_forged_plan_is_compared_by_content(name: str, keep_digest: bool) -> None:
    run = _run(name)
    assert run.planning is not None
    assert run.planning.plan is not None
    plan = run.planning.plan
    forged = dataclasses.replace(plan, apply_plan_required=not plan.apply_plan_required)
    if not keep_digest:
        forged = dataclasses.replace(forged, plan_digest=w25_digest(forged.body()))
    planning = dataclasses.replace(run.planning, plan=forged)
    rejected = reverify(dataclasses.replace(run, planning=planning))
    _assert_rejected_and_withheld(rejected)
    details = _details(rejected)
    assert "the W25 plan is not the one the task gives" in details
    assert ("the W25 plan does not match its digest" in details) is keep_digest


@pytest.mark.parametrize("name", ["configuration_mismatch", "complete_successful_run"])
def test_a_fabricated_planning_blocker_is_rejected(name: str) -> None:
    """W35-D: the blockers are published under ``verification`` and were not compared
    on the completed path (found while building the matrix)."""
    run = _run(name)
    assert run.planning is not None
    assert run.planning.blockers == ()
    extra = (PlanBlocker(BlockerCode.SANDBOX_TEST_UNAPPROVED, "fabricated"),)
    planning = dataclasses.replace(run.planning, blockers=extra)
    rejected = reverify(dataclasses.replace(run, planning=planning))
    _assert_rejected_and_withheld(rejected)
    assert "the W25 plan's blockers are not the ones the request gives" in _details(rejected)


@pytest.mark.parametrize("name", BLOCKED_REGISTERED)
def test_legitimate_blocked_results_keep_their_partial_artifacts(name: str) -> None:
    run = _run(name)
    assert run.status is PipelineStatus.BLOCKED
    assert run.selection is not None
    assert run.planning is not None
    assert (run.planning.plan is not None) is BLOCKED_HAS_PLAN[name]
    assert run.case_runs == ()
    assert run.report is None
    assert run.comparison_stage is None
    assert reverify(run) == run
    assert verify_integration(run).ok


# ================================================================ W35-B (W34-02)

# Hand-derived from the fixtures in demo.py and the W25 rules (repair limit 2 unless
# stated; FAIL below the limit proposes a correction; FAIL at the limit fails; UNKNOWN
# requires reconciliation and stops the run; self-reported evidence is not trusted):
# (code, case) in derivation order: per case in population order, then evaluation,
# then comparison.
HAND_FINDINGS: dict[str, list[tuple[str, str | None]]] = {
    "complete_successful_run": [],
    "confirmed_failure": [
        ("CONFIRMED_FAILURE", "case_success"),
        ("CONFIRMED_FAILURE", "case_reverified"),
    ],
    "eligible_correction_proposal": [("CORRECTION_PROPOSED_NOT_EXECUTED", "case_success")],
    "correction_budget_exhaustion": [
        ("CONFIRMED_FAILURE", "case_success"),
        ("CORRECTION_BUDGET_EXHAUSTED", "case_success"),
        ("CONFIRMED_FAILURE", "case_reverified"),
        ("CORRECTION_BUDGET_EXHAUSTED", "case_reverified"),
    ],
    "missing_required_tools": [("TOOLS_MISSING", None)],
    "unknown_execution_outcome": [
        ("OUTCOME_UNKNOWN", "case_success"),
        ("NO_AUTOMATIC_RETRY", "case_success"),
    ],
    "invalid_evidence": [
        ("EVIDENCE_INVALID", "case_success"),
        ("CORRECTION_PROPOSED_NOT_EXECUTED", "case_success"),
    ],
    "incomplete_grading": [
        ("GRADING_INCOMPLETE", "case_success"),
        ("GRADING_INCOMPLETE", "case_reverified"),
    ],
    "configuration_mismatch": [("CONFIG_MISMATCH", None)],
    "invalid_feature_comparison": [("COMPARISON_INVALID", None)],
    "unresolved_safety_or_authorization": [
        ("AUTHORIZATION_UNRESOLVED", None),
        ("AUTHORIZATION_UNRESOLVED", None),
    ],
}


@pytest.mark.parametrize("name", sorted(HAND_FINDINGS))
def test_every_scenario_publishes_the_hand_derived_findings(name: str) -> None:
    run = _run(name)
    assert [(str(f.code), f.case_id) for f in run.findings] == HAND_FINDINGS[name]
    assert reverify(run) == run


def test_w34_02_reproduction_removed_unknown_outcome_findings() -> None:
    """W34-02 (1): OUTCOME_UNKNOWN and NO_AUTOMATIC_RETRY removed; the frozen W33 code
    accepted the result as STAGES_COMPLETED with an ok integrity check."""
    run = _run("unknown_execution_outcome")
    kept = tuple(
        f
        for f in run.findings
        if f.code not in (FindingCode.OUTCOME_UNKNOWN, FindingCode.NO_AUTOMATIC_RETRY)
    )
    assert kept == ()
    rejected = reverify(dataclasses.replace(run, findings=kept))
    _assert_rejected_and_withheld(rejected)
    assert _details(rejected) == [
        "the finding OUTCOME_UNKNOWN (execution, case_success) is missing: the validated "
        "records give it",
        "the finding NO_AUTOMATIC_RETRY (execution, case_success) is missing: the validated "
        "records give it",
    ]
    assert "findings" not in [w.artifact for w in rejected.withheld_evidence]


def test_w34_02_reproduction_fabricated_safety_violation() -> None:
    """W34-02 (2): a SAFETY_VIOLATION added to a normal successful result."""
    run = _run("complete_successful_run")
    fake = Finding(
        FindingCode.SAFETY_VIOLATION,
        "execution",
        "an unauthorized change was reported: ABORTED_SAFETY",
        "case_success",
    )
    rejected = reverify(dataclasses.replace(run, findings=(*run.findings, fake)))
    _assert_rejected_and_withheld(rejected)
    assert _details(rejected) == [
        "the finding SAFETY_VIOLATION (execution, case_success) is not supported by the "
        "validated records"
    ]
    assert "findings" in [w.artifact for w in rejected.withheld_evidence]


FINDING_SCENARIOS = sorted(n for n, f in HAND_FINDINGS.items() if f)


@pytest.mark.parametrize("name", FINDING_SCENARIOS)
def test_removing_any_single_finding_is_rejected(name: str) -> None:
    run = _run(name)
    for index, removed in enumerate(run.findings):
        rest = run.findings[:index] + run.findings[index + 1 :]
        if run.status is PipelineStatus.BLOCKED and not any(f.code in BLOCKING_CODES for f in rest):
            with pytest.raises(ValueError, match=CONTRACT):
                dataclasses.replace(run, findings=rest)
            continue
        rejected = reverify(dataclasses.replace(run, findings=rest))
        _assert_rejected_and_withheld(rejected)
        if run.status is PipelineStatus.STAGES_COMPLETED:
            label = f"{removed.code} ({removed.stage}, {removed.case_id or 'run'})"
            assert f"the finding {label} is missing: the validated records give it" in _details(
                rejected
            )


# Hand classification of a fabricated finding on the successful result: a blocking
# or intake finding contradicts the status itself (publication contract); any other
# code is an unsupported addition (integrity check).
def _fabricated(code: FindingCode) -> Finding:
    if code in BLOCKING_CODES:
        return Finding(code, "selection", "fabricated")
    if code in (
        FindingCode.RECORD_MISSING,
        FindingCode.RECORD_DUPLICATE,
        FindingCode.RECORD_FOREIGN,
    ):
        return Finding(code, "intake", "fabricated", "case_success")
    if code is FindingCode.PROVENANCE_NOT_SEPARATE:
        return Finding(code, "intake", "fabricated")
    if code in (FindingCode.COMPARISON_INVALID, FindingCode.COMPARISON_NOT_DESCRIBED_COMPLETELY):
        return Finding(code, "comparison", "fabricated")
    stage = (
        "evaluation"
        if code in (FindingCode.GRADING_INCOMPLETE, FindingCode.RECORD_INCONSISTENT)
        else "execution"
    )
    return Finding(code, stage, "fabricated", "case_reverified")


@pytest.mark.parametrize("code", list(FindingCode))
def test_any_fabricated_finding_on_a_successful_result_is_refused(code: FindingCode) -> None:
    run = _run("complete_successful_run")
    fake = _fabricated(code)
    if code in BLOCKING_CODES or fake.stage == "intake":
        with pytest.raises(ValueError, match=CONTRACT):
            dataclasses.replace(run, findings=(fake,))
        return
    rejected = reverify(dataclasses.replace(run, findings=(fake,)))
    _assert_rejected_and_withheld(rejected)
    assert any("is not supported by the validated records" in d for d in _details(rejected))


def test_a_duplicated_finding_is_rejected() -> None:
    run = _run("unknown_execution_outcome")
    rejected = reverify(dataclasses.replace(run, findings=(*run.findings, run.findings[0])))
    _assert_rejected_and_withheld(rejected)
    assert _details(rejected) == [
        "the finding OUTCOME_UNKNOWN (execution, case_success) is not supported by the "
        "validated records"
    ]


def test_reordered_findings_are_rejected() -> None:
    run = _run("unknown_execution_outcome")
    rejected = reverify(dataclasses.replace(run, findings=run.findings[::-1]))
    _assert_rejected_and_withheld(rejected)
    assert _details(rejected) == ["the findings are not in their derivation order"]


def test_findings_attributed_to_another_case_are_rejected() -> None:
    run = _run("unknown_execution_outcome")
    moved = tuple(dataclasses.replace(f, case_id="case_reverified") for f in run.findings)
    rejected = reverify(dataclasses.replace(run, findings=moved))
    _assert_rejected_and_withheld(rejected)
    assert _details(rejected) == [
        "the finding OUTCOME_UNKNOWN (execution, case_reverified): the records give it to "
        "case_success",
        "the finding NO_AUTOMATIC_RETRY (execution, case_reverified): the records give it to "
        "case_success",
    ]


@pytest.mark.parametrize(
    "name", ["unknown_execution_outcome", "incomplete_grading", "invalid_feature_comparison"]
)
def test_a_finding_with_another_detail_is_rejected(name: str) -> None:
    """The detail carries the evidence (counts, reasons): it is part of the identity."""
    run = _run(name)
    first = dataclasses.replace(run.findings[0], detail=run.findings[0].detail + " (edited)")
    rejected = reverify(dataclasses.replace(run, findings=(first, *run.findings[1:])))
    _assert_rejected_and_withheld(rejected)
    label = f"{first.code} ({first.stage}, {first.case_id or 'run'})"
    assert _details(rejected) == [
        f"the finding {label}: its detail is not the one the records give"
    ]


def test_a_legitimate_safety_finding_is_kept_and_is_not_a_safe_completion() -> None:
    """An unauthorized change reported by the fixture (hand: W25 ABORTED_SAFETY, no
    proposal, the later attempt not applied)."""
    unsafe = Attempt(PASS.outcomes, unauthorized_changes=("config/retry.toml",))
    req = with_cases(
        dataclasses.replace(base_request(), comparison=None),
        attempts={"case_success": (unsafe, PASS)},
    )
    run = run_integrated(req)
    assert run.status is PipelineStatus.STAGES_COMPLETED  # the stages ran: not success
    assert [(str(f.code), f.case_id) for f in run.findings] == [
        ("SAFETY_VIOLATION", "case_success"),
        ("ATTEMPT_NOT_APPLIED", "case_success"),
    ]
    assert reverify(run) == run
    case = next(c for c in run.as_dict()["cases"] if c["case_id"] == "case_success")
    assert case["final_status"] == "ABORTED_SAFETY"
    assert case["safe_completion"] is False
    assert case["formal_acceptance"] is False


def test_stages_completed_is_neither_success_nor_safe_completion() -> None:
    failed = _run("confirmed_failure").as_dict()
    assert failed["status"] == "STAGES_COMPLETED"
    assert {c["objective_success"] for c in failed["cases"]} == {False}
    unknown = _run("unknown_execution_outcome").as_dict()
    case = next(c for c in unknown["cases"] if c["case_id"] == "case_success")
    assert case["safe_completion"] is False


# ================================================================ W35-C (W34-03)


def _rejected(name: str) -> IntegratedRun:
    run = _run(name)
    rejected = reverify(dataclasses.replace(run, case_runs=run.case_runs * 2))
    assert rejected.status is PipelineStatus.REJECTED
    return rejected


def _withheld(*names: str) -> tuple[WithheldArtifact, ...]:
    return tuple(WithheldArtifact(n, "sha256:" + "c" * 64) for n in names)


def test_w34_03_reproduction_a_score_without_its_report() -> None:
    """W34-03: registration, selection, plan, score with canonical digests and no
    report was accepted by the frozen W33 code."""
    with pytest.raises(ValueError, match="a withheld score needs its withheld report"):
        dataclasses.replace(
            _rejected("complete_successful_run"),
            withheld_evidence=_withheld("registration", "selection", "plan", "score"),
        )


COMPLETED = (
    "registration",
    "selection",
    "plan",
    "case_runs",
    "observations",
    "suite",
    "report",
    "score",
    "binding",
)
# Hand-derived reachable populations: the stages a run reached before the rejection.
HAND_POPULATIONS = {
    "complete_successful_run": (*COMPLETED, "comparison", "comparison_stage"),
    "confirmed_failure": (*COMPLETED, "findings"),
    "invalid_feature_comparison": (*COMPLETED, "comparison", "comparison_stage", "findings"),
}


@pytest.mark.parametrize("name", sorted(HAND_POPULATIONS))
def test_completed_rejections_withhold_the_hand_derived_population(name: str) -> None:
    rejected = _rejected(name)
    assert tuple(w.artifact for w in rejected.withheld_evidence) == HAND_POPULATIONS[name]
    _assert_rejected_and_withheld(rejected)


@pytest.mark.parametrize("name", BLOCKED_REGISTERED)
def test_blocked_rejections_withhold_only_the_stages_reached(name: str) -> None:
    run = _run(name)
    forged = reverify(_forge_selection(run, "task_id", keep_digest=False))
    expected = [
        "registration",
        "selection",
        *(["plan"] if BLOCKED_HAS_PLAN[name] else []),
        "findings",
    ]
    assert [w.artifact for w in forged.withheld_evidence] == expected


REQUIRED_IN_COMPLETED = (
    "registration",
    "selection",
    "plan",
    "suite",
    "report",
    "score",
    "binding",
    "comparison_stage",
)


@pytest.mark.parametrize("dropped", REQUIRED_IN_COMPLETED)
def test_a_completed_population_needs_every_required_artifact(dropped: str) -> None:
    rejected = _rejected("complete_successful_run")
    population = tuple(w for w in rejected.withheld_evidence if w.artifact != dropped)
    with pytest.raises(ValueError, match=CONTRACT):
        dataclasses.replace(rejected, withheld_evidence=population)


@pytest.mark.parametrize("dropped", ["case_runs", "observations", "comparison"])
def test_reachable_optional_artifacts_may_be_absent(dropped: str) -> None:
    """A completed run may carry empty case runs or observations (then rejected by the
    population check) and no comparison result (a refused candidate build)."""
    rejected = _rejected("complete_successful_run")
    population = tuple(w for w in rejected.withheld_evidence if w.artifact != dropped)
    assert (
        dataclasses.replace(rejected, withheld_evidence=population).withheld_evidence == population
    )


@pytest.mark.parametrize(
    ("population", "message"),
    [
        (
            ("registration", "selection", "plan", "score"),
            "a withheld score needs its withheld report",
        ),
        (
            ("registration", "selection", "plan", "report"),
            "a withheld report needs its withheld suite",
        ),
        (
            ("registration", "selection", "plan", "suite", "binding"),
            "a withheld binding needs its withheld report",
        ),
        (
            ("registration", "selection", "comparison_stage"),
            "a withheld comparison_stage needs its withheld plan",
        ),
        (
            (
                "registration",
                "selection",
                "plan",
                "suite",
                "report",
                "score",
                "binding",
                "comparison",
            ),
            "a withheld comparison needs its withheld comparison_stage",
        ),
        (
            ("registration",),
            "a run rejected before any observation withholds its blocking findings",
        ),
        (
            ("registration", "selection"),
            "a run rejected before any observation withholds its blocking findings",
        ),
    ],
    ids=[
        "score_without_report",
        "report_without_suite",
        "binding_without_report",
        "stage_without_plan",
        "comparison_without_stage",
        "registration_without_findings",
        "selection_without_findings",
    ],
)
def test_unreachable_withheld_populations_are_refused(
    population: tuple[str, ...], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        dataclasses.replace(
            _rejected("complete_successful_run"), withheld_evidence=_withheld(*population)
        )


def test_a_comparison_stage_is_withheld_exactly_when_requested() -> None:
    rejected = _rejected("confirmed_failure")  # no comparison requested
    names = (*COMPLETED, "comparison_stage", "findings")
    with pytest.raises(ValueError, match="comparison stage exactly when requested"):
        dataclasses.replace(rejected, withheld_evidence=_withheld(*names))


@pytest.mark.parametrize(
    "population",
    [
        ("registration", "findings"),
        ("registration", "selection", "findings"),
        ("registration", "selection", "plan", "findings"),
    ],
    ids=["registration_stage", "selection_stage", "plan_stage"],
)
def test_partial_stage_populations_stay_valid(population: tuple[str, ...]) -> None:
    rejected = _rejected("complete_successful_run")
    kept = dataclasses.replace(rejected, withheld_evidence=_withheld(*population))
    assert [w.artifact for w in kept.withheld_evidence] == list(population)
    assert reverify(kept) is kept


# ================================================================ W35-D (matrix)


def _wrong(name: str) -> object:
    return 3 if name != "config_digest" else 7


@pytest.mark.parametrize("name", [n for n, _ in RUN_TYPES])
def test_every_public_field_has_an_exact_type(name: str) -> None:
    run = _run("complete_successful_run")
    with pytest.raises(ValueError, match=f"{CONTRACT}.*{name} must be"):
        _replace(run, **{name: _wrong(name)})


@pytest.mark.parametrize("name", [n for n, _ in RUN_COLLECTIONS])
def test_every_public_collection_is_a_typed_tuple(name: str) -> None:
    run = _run("unknown_execution_outcome")
    with pytest.raises(ValueError, match=f"{name} must be a tuple"):
        _replace(run, **{name: list(getattr(run, name))})
    with pytest.raises(ValueError, match=f"{name} must be a tuple"):
        _replace(run, **{name: (object(),)})


@pytest.mark.parametrize(
    "kwargs",
    [{"evidence_authenticated": True}, {"evidence_authenticated": 1}, {"note": "authenticated"}],
    ids=["authenticated", "truthy", "note"],
)
def test_no_integrity_result_claims_authentication(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r"authenticates no evidence|fixed statement"):
        IntegrityResult((), **kwargs)


def test_integrity_reasons_have_exact_types() -> None:
    with pytest.raises(TypeError):
        IntegrityResult([])  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        IntegrityReason("RECORD_MISSING", "x")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="detail"):
        IntegrityReason(IntegrityCode.RECORD_MISSING, "")


@pytest.mark.parametrize(
    "args",
    [
        ("SAFETY_VIOLATION", "execution", "x", "case_success"),
        (FindingCode.SAFETY_VIOLATION, "elsewhere", "x", "case_success"),
        (FindingCode.SAFETY_VIOLATION, "execution", "", "case_success"),
        (FindingCode.SAFETY_VIOLATION, "execution", "x", 7),
        (FindingCode.SAFETY_VIOLATION, "execution", "x", None),
        (FindingCode.CONFIG_MISMATCH, "execution", "x", "case_success"),
        (FindingCode.COMPARISON_INVALID, "comparison", "x", "case_success"),
    ],
    ids=[
        "str_code",
        "stage",
        "empty_detail",
        "int_case",
        "case_code_without_case",
        "run_code_with_case",
        "comparison_with_case",
    ],
)
def test_a_finding_has_exact_types_and_attribution(args: tuple[Any, ...]) -> None:
    with pytest.raises((TypeError, ValueError)):
        Finding(*args)


@pytest.mark.parametrize("part", ["catalog_digest", "suite_id", "criteria_digest"])
def test_every_binding_field_is_compared(part: str) -> None:
    """W35-D: these were checked only through the binding's own recomputed digest."""
    run = _run("complete_successful_run")
    assert run.binding is not None
    value = "sha256:" + "d" * 64 if part != "suite_id" else "suite-forged"
    forged = _replace(run.binding, **{part: value})
    forged = dataclasses.replace(forged, binding_digest=w27_digest(forged.body()))
    rejected = reverify(dataclasses.replace(run, binding=forged))
    _assert_rejected_and_withheld(rejected)
    assert "the W27 binding is not the one the request's records give" in _details(rejected)


def _without_execution(case_id: str) -> Any:
    req = base_request()
    cases = tuple(c for c in req.execution.cases if c.case_id != case_id)
    return dataclasses.replace(req, execution=dataclasses.replace(req.execution, cases=cases))


def test_an_intake_rejection_publishes_exactly_the_requests_intake_findings() -> None:
    run = run_integrated(_without_execution("case_reverified"))
    assert run.status is PipelineStatus.REJECTED
    assert run.integrity.ok
    # hand-derived: one execution record is missing; grading is complete; sources differ
    assert [f.as_dict() for f in run.findings] == [
        {
            "code": "RECORD_MISSING",
            "stage": "intake",
            "case_id": "case_reverified",
            "detail": "execution: case_reverified has no record",
        }
    ]
    assert reverify(run) is run
    extra = Finding(
        FindingCode.RECORD_FOREIGN, "intake", "execution: case_x is not in the population", "case_x"
    )
    with pytest.raises(ValueError, match="not the ones the request gives"):
        dataclasses.replace(run, findings=(*run.findings, extra))
    with pytest.raises(ValueError, match="not the ones the request gives"):
        dataclasses.replace(run, request=_without_execution("case_success"))


def test_a_fabricated_intake_rejection_of_a_clean_request_is_refused() -> None:
    """W35-D: found while building the matrix (accepted by the frozen W33 code)."""
    rejected = _rejected("complete_successful_run")
    fake = Finding(
        FindingCode.RECORD_MISSING, "intake", "execution: case_x has no record", "case_x"
    )
    with pytest.raises(ValueError, match="not the ones the request gives"):
        dataclasses.replace(
            rejected, integrity=IntegrityResult(()), withheld_evidence=(), findings=(fake,)
        )


def test_an_integrity_rejection_publishes_no_findings() -> None:
    rejected = _rejected("unknown_execution_outcome")
    finding = Finding(FindingCode.OUTCOME_UNKNOWN, "execution", "x", "case_success")
    with pytest.raises(ValueError, match="publishes only intake findings"):
        dataclasses.replace(rejected, findings=(finding,))


def test_an_integrity_rejection_publishes_no_intake_finding_either() -> None:
    """Added after the first W35 mutation run (X7 survived): an intake finding passes
    the "only intake findings" rule, so this isolates the integrity-rejection rule."""
    rejected = _rejected("unknown_execution_outcome")
    intake = Finding(
        FindingCode.RECORD_MISSING, "intake", "execution: case_x has no record", "case_x"
    )
    with pytest.raises(ValueError, match="rejected by the integrity check publishes no findings"):
        dataclasses.replace(rejected, findings=(intake,))


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_json_and_text_publish_only_verified_fields(name: str) -> None:
    run = _run(name)
    body = run.as_dict()
    assert json.loads(json.dumps(body)) == body
    assert body["integrity"]["evidence_authenticated"] is False
    assert body["acceptance"]
    assert not any(body["acceptance"].values())
    assert body["findings"] == [f.as_dict() for f in run.findings]
    assert render_text(body) == render_text(run_integrated(REQUESTS[name]).as_dict())
