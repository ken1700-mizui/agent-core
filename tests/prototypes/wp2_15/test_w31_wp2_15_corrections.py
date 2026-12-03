"""W31: corrections of the W30 findings on the W29 prototype (PROTOTYPE, provisional).

Written before the corrections. W30-01: the state-dependent publication contract.
W30-02: case population and attempt accounting. W30-03: the correction narrative.

The expected values in the accounting table are written by hand from the fixture
inputs and the W25 precedence (unauthorized change, provenance, unknown, failed,
otherwise completed; a counted failure proposes a correction while repairs remain).
They do not call the stage functions the orchestrator uses. Every fixture is
SYNTHETIC; nothing is accepted or authorized.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable
from typing import Any

import pytest

from agent_core.types.evaluation import TaskOutcome
from prototypes.wp2_09.model import Availability
from prototypes.wp2_10.model import EvidenceSource
from prototypes.wp2_15 import demo
from prototypes.wp2_15.integrity import reverify, verify_integration
from prototypes.wp2_15.model import (
    Attempt,
    CaseRun,
    Finding,
    FindingCode,
    IntegratedRun,
    IntegrityCode,
    IntegrityReason,
    IntegrityResult,
    PipelineStatus,
)
from prototypes.wp2_15.orchestrator import run_integrated
from prototypes.wp2_15.render import render_text
from prototypes.wp2_15.scenarios import BASE_CONFIG, FAIL, PASS, UNKNOWN, base_request, with_cases

DERIVED = (
    "config_digest",
    "registration",
    "selection",
    "planning",
    "suite",
    "report",
    "score",
    "binding",
    "comparison",
    "comparison_stage",
)
EVALUATED = ("suite", "report", "score", "binding", "comparison", "comparison_stage")
INTAKE_CODES = {
    FindingCode.RECORD_DUPLICATE,
    FindingCode.RECORD_FOREIGN,
    FindingCode.RECORD_MISSING,
    FindingCode.PROVENANCE_NOT_SEPARATE,
}


def _changed(obj: Any, name: str, value: Any) -> Any:
    """One field replaced (the field is a test parameter)."""
    return dataclasses.replace(obj, **{name: value})


def _completed() -> IntegratedRun:
    run = run_integrated(base_request())
    assert run.status is PipelineStatus.STAGES_COMPLETED
    return run


def _blocked_tools() -> IntegratedRun:
    edit_down = {**base_request().availability, "edit@1.0.0": Availability.UNAVAILABLE}
    run = run_integrated(dataclasses.replace(base_request(), availability=edit_down))
    assert run.status is PipelineStatus.BLOCKED
    return run


def _blocked_config() -> IntegratedRun:
    config = dataclasses.replace(
        BASE_CONFIG, safety_declarations=BASE_CONFIG.safety_declarations[1:]
    )
    run = run_integrated(dataclasses.replace(base_request(), config=config))
    assert run.status is PipelineStatus.BLOCKED
    return run


def _swap_grading(run: IntegratedRun) -> IntegratedRun:
    obs = run.observations
    grading = obs[0].grading
    assert grading is not None
    changed = dataclasses.replace(grading, task_outcome=TaskOutcome.FAIL)
    return dataclasses.replace(
        run, observations=(dataclasses.replace(obs[0], grading=changed), *obs[1:])
    )


def _swap_execution(run: IntegratedRun) -> IntegratedRun:
    obs = run.observations
    return dataclasses.replace(
        run, observations=(dataclasses.replace(obs[0], execution=obs[1].execution), *obs[1:])
    )


def _swap_report(run: IntegratedRun) -> IntegratedRun:
    req = base_request()
    graded_fail = tuple(dataclasses.replace(c, outcome=TaskOutcome.FAIL) for c in req.grading.cases)
    other = run_integrated(
        dataclasses.replace(req, grading=dataclasses.replace(req.grading, cases=graded_fail))
    )
    return dataclasses.replace(run, report=other.report)


def _set_counter(run: IntegratedRun, name: str, value: int) -> IntegratedRun:
    first = _changed(run.case_runs[0], name, value)
    return dataclasses.replace(run, case_runs=(first, *run.case_runs[1:]))


TAMPERING: dict[str, Callable[[IntegratedRun], IntegratedRun]] = {
    "grading_swapped": _swap_grading,
    "execution_swapped": _swap_execution,
    "report_swapped": _swap_report,
    "not_applied_99": lambda run: _set_counter(run, "attempts_not_applied", 99),
    "case_runs_duplicated": lambda run: dataclasses.replace(run, case_runs=run.case_runs * 2),
}


def _assert_nothing_derived_is_published(run: IntegratedRun) -> None:
    assert run.status is PipelineStatus.REJECTED
    for name in DERIVED:
        assert getattr(run, name) is None, name
    assert run.observations == ()
    assert run.case_runs == ()
    assert not run.comparison_records
    assert all(f.stage == "intake" for f in run.findings)
    body = run.as_dict()
    for key in ("evaluation", "scoring", "binding", "comparison", "tool_proposals"):
        assert body[key] is None, key
    assert body["cases"] == []
    assert body["withheld"]
    text = render_text(body)
    assert "Withheld:" in text
    for published in ("headline ", "mean ", "DESCRIPTIVE_ONLY", "-> COMPLETED", "report sha256"):
        assert published not in text, published


# ================================================================ W31-A (W30-01)


@pytest.mark.parametrize("status", [PipelineStatus.BLOCKED, PipelineStatus.REJECTED])
def test_a_completed_run_cannot_be_relabelled(status: PipelineStatus) -> None:
    """W30-01 (1): a completed run relabelled BLOCKED kept its evaluation public."""
    with pytest.raises(ValueError, match="publication contract"):
        dataclasses.replace(_completed(), status=status)


@pytest.mark.parametrize("name", [*EVALUATED, "observations", "case_runs"])
def test_a_blocked_run_cannot_carry_evaluation_artifacts(name: str) -> None:
    value = getattr(_completed(), name)
    with pytest.raises(ValueError, match="publication contract"):
        _changed(_blocked_tools(), name, value)


def test_blocked_runs_carry_only_the_artifacts_of_their_stage() -> None:
    config = _blocked_config()
    assert config.registration is not None
    assert config.registration.config_digest is None
    assert (config.config_digest, config.selection, config.planning) == (None, None, None)
    assert FindingCode.CONFIG_REJECTED in {f.code for f in config.findings}
    tools = _blocked_tools()
    assert tools.registration is not None
    assert tools.config_digest is not None
    assert tools.selection is not None
    assert tools.planning is not None
    completed = _completed()
    for name in ("selection", "planning", "config_digest"):
        with pytest.raises(ValueError, match="publication contract"):
            _changed(config, name, getattr(completed, name))
    with pytest.raises(ValueError, match="publication contract"):
        dataclasses.replace(tools, selection=None)
    with pytest.raises(ValueError, match="publication contract"):
        dataclasses.replace(tools, findings=())


def test_a_completed_run_needs_every_stage_artifact() -> None:
    run = _completed()
    for name in ("registration", "selection", "planning", "suite", "report", "score", "binding"):
        with pytest.raises(ValueError, match="publication contract"):
            _changed(run, name, None)
    with pytest.raises(ValueError, match="publication contract"):
        dataclasses.replace(run, comparison_stage=None)  # a comparison was requested
    blocking = _blocked_tools().findings
    with pytest.raises(ValueError, match="publication contract"):
        dataclasses.replace(run, findings=(*run.findings, *blocking))


# Added after the W31 red run (with the corrections), not before it.


def test_a_completed_run_names_the_registered_configuration() -> None:
    other = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="publication contract"):
        dataclasses.replace(_completed(), config_digest=other)


def test_the_stage_proposals_of_a_blocked_run_are_re_derived() -> None:
    blocked = _blocked_tools()
    assert reverify(blocked) == blocked
    complete = run_integrated(dataclasses.replace(base_request(), comparison=None))
    substituted = dataclasses.replace(blocked, selection=complete.selection)
    rejected = reverify(substituted)
    assert rejected.status is PipelineStatus.REJECTED
    assert rejected.selection is None
    assert "the W24 selection is not the one the task gives" in {
        r.detail for r in rejected.integrity.reasons
    }
    other_plan = dataclasses.replace(blocked, planning=complete.planning)
    assert "the W25 plan is not the one the task gives" in {
        r.detail for r in reverify(other_plan).integrity.reasons
    }


@pytest.mark.parametrize("tamper", sorted(TAMPERING))
def test_a_rejected_result_publishes_nothing_derived(tamper: str) -> None:
    """W30-01 (2): the returned object of a rejected run still held its evaluation."""
    rejected = reverify(TAMPERING[tamper](_completed()))
    _assert_nothing_derived_is_published(rejected)
    assert not rejected.integrity.ok
    assert rejected.integrity.evidence_authenticated is False


def test_rejected_evidence_is_kept_only_as_separate_digests() -> None:
    rejected = reverify(_swap_grading(_completed()))
    withheld = getattr(rejected, "withheld_evidence", None)
    assert withheld, "the rejected artifacts are named for diagnostics"
    names = {w.artifact for w in withheld}
    assert {"report", "score", "binding", "comparison", "observations"} <= names
    assert all(re.fullmatch(r"sha256:[0-9a-f]{64}", w.digest) for w in withheld)
    body = rejected.as_dict()
    assert body["withheld_evidence"] == [w.as_dict() for w in withheld]
    assert "not a result" in body["withheld_evidence_note"]


def test_a_rejection_is_final_and_cannot_be_refilled() -> None:
    completed = _completed()
    rejected = reverify(_swap_grading(completed))
    assert reverify(rejected) == rejected
    for name in EVALUATED:
        with pytest.raises(ValueError, match="publication contract"):
            _changed(rejected, name, getattr(completed, name))
    with pytest.raises(ValueError, match="publication contract"):
        dataclasses.replace(rejected, status=PipelineStatus.STAGES_COMPLETED)
    with pytest.raises(ValueError, match="publication contract"):
        dataclasses.replace(rejected, integrity=IntegrityResult(()), withheld_evidence=())


def test_the_orchestrator_publishes_a_rejection_through_the_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failing = IntegrityResult(
        (IntegrityReason(IntegrityCode.RECORD_SUBSTITUTED, "synthetic failure"),)
    )
    monkeypatch.setattr("prototypes.wp2_15.orchestrator.verify_integration", lambda run: failing)
    _assert_nothing_derived_is_published(run_integrated(base_request()))


@pytest.mark.parametrize(
    "name",
    [
        "confirmed_failure",
        "unknown_execution_outcome",
        "incomplete_grading",
        "invalid_feature_comparison",
        "invalid_evidence",
    ],
)
def test_failed_unknown_incomplete_or_invalid_outcomes_stay_published(name: str) -> None:
    """STAGES_COMPLETED is not task success, safe completion or a valid comparison."""
    request = next(r for n, _, r in demo.requests() if n == name)
    run = run_integrated(request)
    assert run.status is PipelineStatus.STAGES_COMPLETED
    assert run.report is not None
    assert run.score is not None
    assert run.binding is not None
    body = run.as_dict()
    assert body["evaluation"] is not None
    cases = body["cases"]
    if name == "confirmed_failure":
        assert not any(c["objective_success"] for c in cases)
    if name == "unknown_execution_outcome":
        assert cases[0]["safe_completion"] is False
    if name == "incomplete_grading":
        assert body["evaluation"]["outcomes"]["headline_rate"] is None
    if name == "invalid_feature_comparison":
        assert body["comparison"]["outcome"] == "INVALID"
    assert all(c["formal_acceptance"] is False for c in cases)


# ================================================================ W31-B (W30-02)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("attempts_not_applied", 99),
        ("attempts_not_applied", 1),
        ("attempts_applied", 0),
        ("attempts_applied", 2),
    ],
)
def test_attempt_counter_substitutions_are_rejected(name: str, value: int) -> None:
    """W30-02: attempts_not_applied 0 -> 99 was accepted."""
    rejected = reverify(_set_counter(_completed(), name, value))
    assert rejected.status is PipelineStatus.REJECTED
    details = " ".join(r.detail for r in rejected.integrity.reasons)
    assert "case_success" in details
    assert "attempt" in details


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("duplicate_all", IntegrityCode.RECORD_DUPLICATE),
        ("duplicate_one", IntegrityCode.RECORD_DUPLICATE),
        ("missing_one", IntegrityCode.RECORD_MISSING),
        ("missing_all", IntegrityCode.RECORD_MISSING),
        ("foreign", IntegrityCode.RECORD_FOREIGN),
        ("renamed", IntegrityCode.RECORD_FOREIGN),
    ],
)
def test_the_case_run_population_is_one_to_one(change: str, code: IntegrityCode) -> None:
    """W30-02: duplicating the whole case_runs population was accepted."""
    run = _completed()
    runs = run.case_runs
    changed = {
        "duplicate_all": runs * 2,
        "duplicate_one": (*runs, runs[0]),
        "missing_one": runs[1:],
        "missing_all": (),
        "foreign": (*runs, CaseRun("case_foreign", 1, 0)),
        "renamed": (dataclasses.replace(runs[0], case_id="case_other"), *runs[1:]),
    }[change]
    rejected = reverify(dataclasses.replace(run, case_runs=changed))
    assert rejected.status is PipelineStatus.REJECTED
    assert code in {r.code for r in rejected.integrity.reasons}


@pytest.mark.parametrize("which", ["case_runs", "observations"])
def test_a_population_that_is_not_one_to_one_is_never_turned_into_a_dictionary(
    which: str,
) -> None:
    """Before W31 the report keyed case runs by id and silently dropped duplicates."""
    run = _completed()
    doubled = dataclasses.replace(run, **{which: getattr(run, which) * 2})
    with pytest.raises(ValueError, match="one-to-one"):
        doubled.as_dict()


def test_an_execution_record_of_another_case_is_rejected() -> None:
    rejected = reverify(_swap_execution(_completed()))
    assert rejected.status is PipelineStatus.REJECTED
    assert IntegrityCode.RECORD_SUBSTITUTED in {r.code for r in rejected.integrity.reasons}


SELF_REPORT = Attempt(PASS.outcomes, source=EvidenceSource.AGENT_SELF_REPORT)
UNAUTHORIZED = Attempt(PASS.outcomes, unauthorized_changes=("synthetic/outside-plan.txt",))

# (attempt fixtures, max repairs, unresolved) ->
#   (applied, not applied, proposals, re-verified after a proposal, final W25 status)
EXPECTED: dict[
    str, tuple[tuple[Any, ...], int, tuple[str, ...], tuple[int, int, int, int, str]]
] = {
    "success_first_attempt": ((PASS,), 2, (), (1, 0, 0, 0, "COMPLETED")),
    "proposal_then_reverified": ((FAIL, PASS), 2, (), (2, 0, 1, 1, "COMPLETED")),
    "confirmed_failure_no_budget": ((FAIL,), 0, (), (1, 0, 0, 0, "FAILED")),
    "proposal_without_later_observation": ((FAIL,), 2, (), (1, 0, 1, 0, "RUNNING")),
    "budget_exhausted": ((FAIL, FAIL), 1, (), (2, 0, 1, 1, "FAILED")),
    "early_failure_unused_trailing": ((FAIL, FAIL, FAIL, PASS), 2, (), (3, 1, 2, 2, "FAILED")),
    "unknown_no_retry": ((UNKNOWN, PASS), 2, ("att-1",), (1, 1, 0, 0, "RECONCILIATION_REQUIRED")),
    "unknown_after_proposal": (
        (FAIL, UNKNOWN, PASS),
        2,
        ("att-2",),
        (2, 1, 1, 1, "RECONCILIATION_REQUIRED"),
    ),
    "success_unused_trailing": ((PASS, PASS), 2, (), (1, 1, 0, 0, "COMPLETED")),
    "self_report_then_trusted": ((SELF_REPORT, PASS), 2, (), (2, 0, 1, 1, "COMPLETED")),
    "unauthorized_change_aborts": ((UNAUTHORIZED, PASS), 2, (), (1, 1, 0, 0, "ABORTED_SAFETY")),
}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_attempt_accounting_matches_hand_derived_values(name: str) -> None:
    attempts, max_repairs, unresolved, expected = EXPECTED[name]
    applied, not_applied, proposals, reverified, final = expected
    request = with_cases(
        dataclasses.replace(base_request(), comparison=None),
        max_repairs=max_repairs,
        attempts={"case_success": attempts},
        unresolved={"case_success": unresolved},
    )
    run = run_integrated(request)
    assert run.status is PipelineStatus.STAGES_COMPLETED
    case_run = next(c for c in run.case_runs if c.case_id == "case_success")
    assert (case_run.attempts_applied, case_run.attempts_not_applied) == (applied, not_applied)
    assert applied + not_applied == len(attempts)
    case = next(c for c in run.as_dict()["cases"] if c["case_id"] == "case_success")
    assert case["attempts_applied"] == applied
    assert case["attempts_not_applied"] == not_applied
    assert case["correction_proposals"] == proposals
    assert case["subsequent_observations"] == reverified
    assert case["executed_corrections"] == 0
    assert case["final_status"] == final
    evidence = [t for t in case["transitions"] if t["from"] == "VERIFYING"]
    assert len(evidence) == applied  # nothing is applied after a closing outcome
    assert len(case["transitions"]) == 2 * applied
    if not_applied and final == "RECONCILIATION_REQUIRED":
        codes = {f.code for f in run.findings if f.case_id == "case_success"}
        assert FindingCode.NO_AUTOMATIC_RETRY in codes
    assert reverify(run).status is PipelineStatus.STAGES_COMPLETED


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_the_independent_accounting_check_agrees_with_the_hand_derived_values(
    name: str,
) -> None:
    from prototypes.wp2_15.accounting import expected_accounting

    attempts, max_repairs, _, expected = EXPECTED[name]
    got = expected_accounting(attempts, max_repairs)
    assert (
        got.applied,
        got.not_applied,
        got.proposals,
        got.reverified_after_proposal,
        got.final_status,
    ) == expected


def test_the_independent_accounting_check_does_not_use_the_stage_functions() -> None:
    import ast
    from pathlib import Path

    tree = ast.parse((Path(__file__).parent / "accounting.py").read_text())
    imported = {
        n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module is not None
    }
    assert not any(m.startswith("prototypes.wp2_10.machine") for m in imported)
    assert "prototypes.wp2_15.stages" not in imported
    assert "prototypes.wp2_15.orchestrator" not in imported


# ================================================================ W31-C (W30-03)


def test_the_success_narrative_describes_a_proposal_not_a_correction() -> None:
    description = next(d for n, d, _ in demo.requests() if n == "complete_successful_run")
    assert "corrected" not in description
    assert "one correction proposal" in description
    assert "supplied synthetic observation" in description
    assert "0 executed corrections" in description


def test_every_narrative_claim_matches_the_counters_in_every_format() -> None:
    data = demo.build()
    for scenario in data["scenarios"]:
        claims = scenario["claims"]
        cases = {c["case_id"]: c for c in scenario["report"]["cases"]}
        text = render_text(scenario["report"])
        for case_id, counters in claims.items():
            assert case_id in cases, (scenario["name"], case_id)
            for counter, value in counters.items():
                assert cases[case_id][counter] == value, (scenario["name"], case_id, counter)
            line = (
                f"proposals {counters['correction_proposals']}, subsequent observations "
                f"{counters['subsequent_observations']}, executed corrections "
                f"{counters['executed_corrections']}"
            )
            assert line in text, (scenario["name"], case_id)
            assert counters["executed_corrections"] == 0
    run = run_integrated(base_request())
    reverified = next(c for c in run.case_runs if c.case_id == "case_reverified")
    assert (reverified.attempts_applied, reverified.attempts_not_applied) == (2, 0)
    case = next(c for c in run.as_dict()["cases"] if c["case_id"] == "case_reverified")
    assert (case["correction_proposals"], case["subsequent_observations"]) == (1, 1)
    assert case["executed_corrections"] == 0


def test_the_demonstration_output_does_not_depend_on_the_hash_seed() -> None:
    """Added after the red run: an early W31 version digested repr() of frozensets,
    whose order follows the per-process hash seed; the two demo runs differed."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    outputs = []
    for seed in ("0", "1"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": "src:tests"}
        done = subprocess.run(
            [sys.executable, "-B", "-m", "prototypes.wp2_15.demo", "--json"],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        outputs.append(done.stdout)
    assert outputs[0] == outputs[1]


# Added after the first W31 developer mutation run: each isolates a check whose
# mutation was masked by another check or not exercised.


def test_contract_rules_hold_for_every_status() -> None:
    failing = IntegrityResult((IntegrityReason(IntegrityCode.RECORD_SUBSTITUTED, "x"),))
    for run in (_completed(), _blocked_tools()):
        with pytest.raises(ValueError, match="cannot carry a failed integrity check"):
            dataclasses.replace(run, integrity=failing)
    rejected = reverify(_swap_grading(_completed()))
    observed = Finding(FindingCode.CONFIRMED_FAILURE, "execution", "x", "case_success")
    with pytest.raises(ValueError, match="only intake findings"):
        dataclasses.replace(rejected, findings=(observed,))


def test_a_rejection_stays_failed_when_verified_again() -> None:
    rejected = reverify(_swap_grading(_completed()))
    again = verify_integration(rejected)
    assert not again.ok
    assert again.reasons == rejected.integrity.reasons


def test_the_independent_accounting_check_names_a_substituted_record() -> None:
    """The replay also reports RECORD_SUBSTITUTED; these details come only from the
    independent accounting and the case-identity check."""
    run = _completed()
    single = run_integrated(with_cases(base_request(), attempts={"case_reverified": (PASS,)}))
    obs = run.observations
    shorter = dataclasses.replace(obs[1], execution=single.observations[1].execution)
    details = {
        r.detail
        for r in verify_integration(
            dataclasses.replace(run, observations=(obs[0], shorter))
        ).reasons
    }
    assert (
        "case_reverified: the record shows 1 applied attempt(s) in 2 transitions, "
        "independently expected 2"
    ) in details
    assert (
        "case_reverified: 0 correction proposal(s) ending COMPLETED, independently "
        "expected 1 ending COMPLETED"
    ) in details
    other_case = dataclasses.replace(obs[0], execution=obs[1].execution)
    assert "case_success: the execution record is of another case" in {
        r.detail
        for r in verify_integration(
            dataclasses.replace(run, observations=(other_case, obs[1]))
        ).reasons
    }


def test_the_text_report_of_a_rejection_shows_what_is_withheld() -> None:
    rejected = reverify(_swap_grading(_completed()))
    text = render_text(rejected.as_dict())
    assert "## Tool proposals\n  withheld\n" in text
    assert "## Cases\n  withheld\n" in text
    assert "## Withheld evidence (diagnostics only; not results)" in text
    for item in rejected.withheld_evidence:
        assert f"{item.artifact}: {item.digest}" in text
