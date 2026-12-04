"""W37: the W36 findings (W36-01..03) in the WP2-15 prototype (PROTOTYPE).

W37-A: the score's counts, and every count the report publishes, keep their exact
types (an int is not a float equal to it, and never a bool) through construction,
re-verification and the final JSON form. W37-B: no supported publication entry
point (``as_dict``, ``body``, the reproducibility digest, the text rendering and the
demo) presents a stored integrity verdict for content it no longer describes.
W37-C: a prohibited artifact is absent exactly when it is None (or the empty tuple),
never because it is falsy. W37-E: the publication matrix, both by direct
publication and by explicit ``reverify``.

Expected values are written by hand here (the score table, the W35 digests of the
12 displayed scenarios, the messages); none is computed by the function under test.
"""

from __future__ import annotations

import copy
import dataclasses
import inspect
import json
from fractions import Fraction
from typing import Any

import pytest

from prototypes.wp2_10.model import BlockerCode, PlanBlocker
from prototypes.wp2_13.model import canonical_digest as w27_digest
from prototypes.wp2_15 import demo, model
from prototypes.wp2_15.integrity import reverify, verify_integration
from prototypes.wp2_15.model import (
    Finding,
    FindingCode,
    IntegratedRun,
    PipelineStatus,
    PublicationError,
    WithheldArtifact,
    published_problems,
)
from prototypes.wp2_15.orchestrator import run_integrated
from prototypes.wp2_15.render import render_text
from prototypes.wp2_15.scenarios import base_request

REQUESTS = {name: req for name, _, req in demo.requests()}
DONE = "complete_successful_run"
STALE = "the stored integrity verdict does not apply to the current content"


def _run(name: str) -> IntegratedRun:
    return run_integrated(REQUESTS[name])


def _replace(obj: Any, **changes: Any) -> Any:
    return dataclasses.replace(obj, **changes)


def _with(run: IntegratedRun, **changes: Any) -> IntegratedRun:
    return dataclasses.replace(run, **changes)


def _details(run: IntegratedRun) -> list[str]:
    return [r.detail for r in run.integrity.reasons]


def _rejected() -> IntegratedRun:
    done = _run(DONE)
    return reverify(_replace(done, case_runs=done.case_runs * 2))


def _published(run: IntegratedRun) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(json.dumps(run.as_dict()))
    return loaded


# ---------------------------------------------------------------- W37-A score types

# (evaluated, excluded_invalid, unscored_cases, mean, lower, upper), by hand from the
# grading fixtures: two graded cases each, except incomplete_grading (none graded).
HAND_SCORES: dict[str, tuple[int, int, int, str | None, str, str] | None] = {
    "complete_successful_run": (2, 0, 0, "1", "1", "1"),
    "confirmed_failure": (2, 0, 0, "0", "0", "0"),
    "eligible_correction_proposal": (2, 0, 0, "0", "0", "0"),
    "correction_budget_exhaustion": (2, 0, 0, "0", "0", "0"),
    "missing_required_tools": None,
    "unknown_execution_outcome": (2, 0, 0, "1", "1", "1"),
    "invalid_evidence": (2, 0, 0, "1", "1", "1"),
    "incomplete_grading": (0, 0, 2, None, "0", "1"),
    "configuration_mismatch": None,
    "invalid_feature_comparison": (2, 0, 0, "1", "1", "1"),
    "unresolved_safety_or_authorization": None,
}
COUNTS = ("evaluated", "excluded_invalid", "unscored_cases")


def test_w36_01_reproduction_float_and_bool_counts_are_refused() -> None:
    done = _run(DONE)
    with pytest.raises(ValueError, match=r"score\.evaluated must be an integer >= 0"):
        _replace(done, score=_replace(done.score, evaluated=2.0))
    with pytest.raises(ValueError, match=r"score\.excluded_invalid must be an integer >= 0"):
        _replace(done, score=_replace(done.score, excluded_invalid=False))


def _malformed(value: int) -> list[object]:
    return [float(value), True, False, -1, str(value), None, Fraction(value)]


@pytest.mark.parametrize("field", COUNTS)
@pytest.mark.parametrize("index", range(7))
def test_every_score_count_refuses_every_malformed_type(field: str, index: int) -> None:
    done = _run(DONE)
    bad = _malformed(getattr(done.score, field))[index]
    with pytest.raises(ValueError, match=rf"score\.{field} must be an integer >= 0"):
        _replace(done, score=_replace(done.score, **{field: bad}))


@pytest.mark.parametrize("bad", [Fraction(1), 1.0, 1, b"1"])
@pytest.mark.parametrize("field", ["mean", "lower", "upper"])
def test_score_fractions_stay_strings_or_none(field: str, bad: object) -> None:
    done = _run(DONE)
    with pytest.raises(ValueError, match=rf"score\.{field} must be str or None"):
        _replace(done, score=_replace(done.score, **{field: bad}))


@pytest.mark.parametrize("field", ["policy_digest", "report_digest", "label", "notice"])
def test_score_texts_stay_strings(field: str) -> None:
    done = _run(DONE)
    with pytest.raises(ValueError, match=rf"score\.{field} must be str"):
        _replace(done, score=_replace(done.score, **{field: None}))


def test_a_well_typed_but_different_optional_fraction_is_rejected_not_coerced() -> None:
    done = _run(DONE)
    changed = _replace(done, score=_replace(done.score, mean=None))  # a legal type
    rejected = reverify(changed)
    assert rejected.status is PipelineStatus.REJECTED
    assert "the score is not the report's under the stated policy" in _details(rejected)


@pytest.mark.parametrize("name", sorted(HAND_SCORES))
def test_every_scenario_publishes_the_hand_scores_with_exact_json_types(name: str) -> None:
    scoring = _published(_run(name))["scoring"]
    expected = HAND_SCORES[name]
    if expected is None:
        assert scoring is None
        return
    got = tuple(scoring[k] for k in (*COUNTS, "mean", "lower", "upper"))
    assert got == expected
    assert all(type(scoring[k]) is int for k in COUNTS)


# ---- the final JSON form, checked on its own (independent of the construction gate)


def _report_with(path: tuple[str, ...], value: object, name: str = DONE) -> dict[str, Any]:
    report = copy.deepcopy(_run(name).as_dict())
    node = report
    for part in path[:-1]:
        node = node[part]
    node[path[-1]] = value
    return report


JSON_CASES = [
    (("scoring", "evaluated"), 2.0, "scoring.evaluated is a float where none is published"),
    (("scoring", "excluded_invalid"), False, "scoring.excluded_invalid is a boolean"),
    (("scoring", "unscored_cases"), "0", "scoring.unscored_cases must be an integer >= 0"),
    (("scoring", "evaluated"), -1, "scoring.evaluated must be an integer >= 0"),
    (("evaluation", "coverage", "planned"), True, "evaluation.coverage.planned is a boolean"),
    (("evaluation", "cost", "settled_xtu"), 100.0, "evaluation.cost.settled_xtu is a float"),
    (("budgets", "comparison_xtu", "enforced"), 1, "budgets.comparison_xtu.enforced must be a"),
    (("integrity", "ok"), "true", "integrity.ok must be a boolean"),
    (("binding", "run", "seed"), 7.0, "binding.run.seed is a float"),
    (("budgets", "correction_budget", "max_repairs"), "2", "max_repairs must be an integer"),
]


@pytest.mark.parametrize(("path", "value", "message"), JSON_CASES)
def test_the_final_json_form_refuses_type_confusion(
    path: tuple[str, ...], value: object, message: str
) -> None:
    problems = published_problems(_report_with(path, value))
    assert any(message in p for p in problems), problems


def test_the_final_json_form_of_a_comparison_keeps_its_float_and_counts() -> None:
    report = _run(DONE).as_dict()
    assert type(report["comparison"]["primary_difference"]) is float
    problems = published_problems(_report_with(("comparison", "primary_difference"), 0))
    assert "comparison.primary_difference must be a float" in problems
    summary = _report_with(("comparison", "base_summary", "cases"), 2.0)
    assert "comparison.base_summary.cases is a float where none is published" in (
        published_problems(summary)
    )


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_every_legitimate_report_passes_the_final_json_check(name: str) -> None:
    assert published_problems(_run(name).as_dict()) == []


# ---- nested artifacts compared by exact type, not by Python equality


def _floated_report(run: IntegratedRun) -> IntegratedRun:
    report = run.report
    assert report is not None
    changed = _replace(report, coverage=_replace(report.coverage, planned=2.0))
    return _with(run, report=_replace(changed, report_digest=changed.recompute_digest()))


def test_a_float_ledger_count_is_refused_where_the_ledger_is_built() -> None:
    ledger = _run(DONE).observations[0].ledger
    assert ledger is not None
    with pytest.raises(ValueError, match="settled_xtu must be an integer >= 0"):
        _replace(ledger, settled_xtu=float(ledger.settled_xtu))


def _floated_seed(run: IntegratedRun) -> IntegratedRun:
    binding = run.binding
    assert binding is not None
    changed = _replace(binding, run=_replace(binding.run, seed=float(binding.run.seed)))
    return _with(run, binding=_replace(changed, binding_digest=w27_digest(changed.body())))


def _floated_summary(run: IntegratedRun) -> IntegratedRun:
    result = run.comparison
    assert result is not None
    assert result.base_summary is not None
    summary = _replace(result.base_summary, cases=float(result.base_summary.cases))
    changed = _replace(result, base_summary=summary)
    digest = w27_digest(changed.body())
    return _with(run, comparison=_replace(changed, comparison_digest=digest))


def _plain_status(run: IntegratedRun) -> IntegratedRun:
    selection = run.selection
    assert selection is not None
    return _with(run, selection=_replace(selection, status=str(selection.status)))


NESTED = {
    "report_count_float": (
        _floated_report,
        "the W26 report is not the evaluation of the observations",
    ),
    "binding_seed_float": (
        _floated_seed,
        "the W27 binding is not the one the request's records give",
    ),
    "comparison_count_float": (_floated_summary, "the comparison is not the one the request gives"),
    "selection_status_str": (
        _plain_status,
        "the W24 selection's status is not the one the request gives",
    ),
}


@pytest.mark.parametrize("case", sorted(NESTED))
def test_a_nested_value_equal_only_by_python_equality_is_rejected(case: str) -> None:
    change, reason = NESTED[case]
    changed = change(_run(DONE))
    rejected = reverify(changed)
    assert rejected.status is PipelineStatus.REJECTED
    assert reason in _details(rejected)
    with pytest.raises(PublicationError, match=STALE):
        changed.as_dict()


# ---------------------------------------------------------------- W37-B publication boundary


def _fabricated_safety(run: IntegratedRun) -> IntegratedRun:
    fake = Finding(
        FindingCode.SAFETY_VIOLATION,
        "execution",
        "an unauthorized change was reported: ABORTED_SAFETY",
        run.request.case_ids[0],
    )
    return _with(run, findings=(*run.findings, fake))


def test_w36_02_reproduction_direct_publication_refuses_a_stale_verdict() -> None:
    stale = _fabricated_safety(_run(DONE))
    assert stale.integrity.ok  # the stored verdict is the old content's
    for publish in (
        stale.as_dict,
        stale.body,
        lambda: stale.reproducibility_digest,
        lambda: render_text(stale.as_dict()),
    ):
        with pytest.raises(PublicationError, match=STALE):
            publish()
    published = _published(reverify(stale))
    assert published["status"] == "REJECTED"
    assert published["findings"] == []
    assert published["scoring"] is None
    assert published["comparison"] is None
    assert published["integrity"]["ok"] is False


def _other_score(run: IntegratedRun) -> IntegratedRun:
    return _with(run, score=_replace(run.score, mean="0", lower="0", upper="0"))


def _other_binding(run: IntegratedRun) -> IntegratedRun:
    binding = _replace(run.binding, catalog_digest="sha256:" + "d" * 64)
    return _with(run, binding=_replace(binding, binding_digest=w27_digest(binding.body())))


def _fabricated_blocker(run: IntegratedRun) -> IntegratedRun:
    blocker = PlanBlocker(BlockerCode.SANDBOX_TEST_UNAPPROVED, "fabricated")
    return _with(run, planning=_replace(run.planning, blockers=(blocker,)))


def _forged_selection(run: IntegratedRun) -> IntegratedRun:
    return _with(run, selection=_replace(run.selection, task_id="task-other", decisions=()))


def _removed_finding(run: IntegratedRun) -> IntegratedRun:
    return _with(run, findings=run.findings[1:])


# W37-E: each structurally valid replacement, the scenario it applies to, and the
# reason the current content gives (written by hand).
REPLACEMENTS = {
    "fabricated_finding": (DONE, _fabricated_safety, "is not supported by the validated records"),
    "removed_finding": ("unknown_execution_outcome", _removed_finding, "is missing"),
    "score": (DONE, _other_score, "the score is not the report's under the stated policy"),
    "binding": (DONE, _other_binding, "the W27 binding is not the one the request's records give"),
    "planning": (DONE, _fabricated_blocker, "the W25 plan is not the one the task gives"),
    "selection_blocked": (
        "missing_required_tools",
        _forged_selection,
        "the W24 selection does not match its digest",
    ),
    "nested_report": (DONE, _floated_report, "the W26 report is not the evaluation"),
}


@pytest.mark.parametrize("case", sorted(REPLACEMENTS))
def test_direct_publication_and_reverify_agree_on_every_replacement(case: str) -> None:
    name, change, reason = REPLACEMENTS[case]
    changed = change(_run(name))
    with pytest.raises(PublicationError, match=STALE):
        changed.as_dict()  # no caller asked for reverify
    rejected = reverify(changed)
    assert rejected.status is PipelineStatus.REJECTED
    assert any(reason in d for d in _details(rejected))
    published = _published(rejected)  # the current verdict is publishable
    for section in ("tool_proposals", "evaluation", "scoring", "binding", "comparison"):
        assert published[section] is None
    assert published["configuration"]["config_digest"] is None


@pytest.mark.parametrize(
    ("name", "status"),
    [
        (DONE, PipelineStatus.BLOCKED),
        (DONE, PipelineStatus.REJECTED),
        ("missing_required_tools", PipelineStatus.STAGES_COMPLETED),
    ],
)
def test_a_replaced_status_is_refused_at_construction(name: str, status: PipelineStatus) -> None:
    with pytest.raises(ValueError, match="publication contract"):
        _replace(_run(name), status=status)


def test_withheld_metadata_outside_the_reachable_population_is_refused() -> None:
    rejected = _rejected()
    score_only = tuple(w for w in rejected.withheld_evidence if w.artifact != "report")
    with pytest.raises(ValueError, match="a withheld score needs its withheld report"):
        _replace(rejected, withheld_evidence=score_only)


def test_withheld_digests_are_diagnostics_that_cannot_be_rechecked() -> None:
    """Documented limit: another canonical digest in a reachable population is
    publishable, because nothing withheld can be re-derived. It never publishes an
    artifact, and the verdict it carries is a rejection."""
    rejected = _rejected()
    other = tuple(
        WithheldArtifact(w.artifact, "sha256:" + "e" * 64) for w in rejected.withheld_evidence
    )
    published = _published(_replace(rejected, withheld_evidence=other))
    assert published["integrity"]["ok"] is False
    assert published["scoring"] is None
    assert published["cases"] == []


# W35 doc 12 (recorded before W37): the 12 displayed scenarios' digests.
W35_DIGESTS = {
    "complete_successful_run": "2f0f34f69b4fb0be5ef729e4ad39fef89e7050a0775f660b808ba447f67480e2",
    "confirmed_failure": "99b633714a925e4eb63f9bb081c636f35fa9b961b71ce5e24dac279dcadae501",
    "eligible_correction_proposal": (
        "f10c6e4e71bc5e177c021d6da44af364176fb6493fc043b09a2b95d24d48e07a"
    ),
    "correction_budget_exhaustion": (
        "f2e985dabb15b753344e6077bba854e9bcc8dde73cfd564301b14a97098c4341"
    ),
    "missing_required_tools": "b6540ccce3df5c115fe943b2a3f798c826e2811aab4b19938ed60a59fc3fb307",
    "unknown_execution_outcome": "7ad8435af6dff8509b177b5d8abbe8503901c33a0885ae6565be741a7daab852",
    "invalid_evidence": "209f43e2c083220305fb59655858c10fc70e6d628851ff79e435c55346f2e5c7",
    "incomplete_grading": "a914dc5470f0acb1be0ed64ba54123eab1da0b4fbff71dedd6ade89eb3061916",
    "configuration_mismatch": "b080ac374779c65400aa8b2d27df164eabc5eba9843e4a3cff3130b4595917aa",
    "invalid_feature_comparison": (
        "0d9e7d6c5dcf9be2b58d837bca35f59e7700838e818e00857c792120fe60705b"
    ),
    "unresolved_safety_or_authorization": (
        "33ef950196cf4a1e7e5d526ceb98bbafc55e3a1d9d1e3370b6dbd26c8b6859cc"
    ),
    "substituted_record_rejected": (
        "754efeb00b19b9a29439eb5352f132fa94bb3dfbb968c0917ff454be5699a750"
    ),
}


def test_every_displayed_scenario_is_still_published_unchanged() -> None:
    scenarios = demo.build()["scenarios"]
    got = {s["name"]: s["report"]["reproducibility_digest"] for s in scenarios}
    assert got == {name: f"sha256:{digest}" for name, digest in W35_DIGESTS.items()}


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_a_legitimate_result_stays_publishable_and_reverify_keeps_it(name: str) -> None:
    run = _run(name)
    assert reverify(run).as_dict() == run.as_dict()
    assert render_text(run.as_dict())


def test_no_publication_entry_point_takes_a_bypass_flag() -> None:
    for method in (IntegratedRun.as_dict, IntegratedRun.body):
        assert list(inspect.signature(method).parameters) == ["self"]


def test_verification_never_renders(monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run(DONE)

    def refuse(self: IntegratedRun) -> dict[str, Any]:
        raise AssertionError("verification must not render the report")

    monkeypatch.setattr(IntegratedRun, "as_dict", refuse)
    monkeypatch.setattr(IntegratedRun, "body", refuse)
    assert verify_integration(run).ok
    assert reverify(_fabricated_safety(run)).status is PipelineStatus.REJECTED


# ---------------------------------------------------------------- W37-C exact absence


def test_w36_03_reproduction_an_empty_configuration_identity_is_refused() -> None:
    with pytest.raises(ValueError, match="config_digest must be a canonical sha256 digest"):
        _replace(_rejected(), config_digest="")


def _refused_registration() -> IntegratedRun:
    req = base_request()
    config = _replace(req.config, safety_declarations=req.config.safety_declarations[1:])
    run = run_integrated(_replace(req, config=config))
    assert run.status is PipelineStatus.BLOCKED
    assert run.registration is not None
    assert run.registration.config_digest is None
    return run


@pytest.mark.parametrize("bad", ["", "0", "sha256:", "SHA256:" + "a" * 64, "sha256:" + "A" * 64])
@pytest.mark.parametrize("which", ["rejected", "refused_registration", "completed"])
def test_a_configuration_identity_is_a_canonical_digest_or_none(which: str, bad: str) -> None:
    run = {"rejected": _rejected, "refused_registration": _refused_registration}.get(
        which, lambda: _run(DONE)
    )()
    with pytest.raises(ValueError, match="config_digest must be a canonical sha256 digest"):
        _replace(run, config_digest=bad)


def test_absence_is_exactly_none_or_the_empty_tuple() -> None:
    present = model._present
    assert present(None) is False
    assert present(()) is False
    falsy: tuple[object, ...] = ("", 0, False, 0.0, frozenset(), (None,))
    for falsy_but_present in falsy:
        assert present(falsy_but_present) is True


def test_a_rejected_run_cannot_publish_a_real_configuration_identity() -> None:
    rejected = _rejected()
    with pytest.raises(ValueError, match="a REJECTED run publishes config_digest"):
        _replace(rejected, config_digest="sha256:" + "a" * 64)


ABSENCE_CASES = [
    ("REJECTED", ("configuration", "config_digest"), "", "shows configuration.config_digest"),
    ("REJECTED", ("configuration", "registration"), {}, "shows configuration.registration"),
    ("REJECTED", ("tool_proposals",), {}, "shows tool_proposals"),
    ("REJECTED", ("verification", "plan_digest"), "", "shows verification.plan_digest"),
    ("REJECTED", ("scoring",), {}, "shows scoring"),
    ("REJECTED", ("evaluation",), 0, "shows evaluation"),
    ("REJECTED", ("binding",), False, "shows binding"),
    ("REJECTED", ("comparison",), [], "shows comparison"),
    ("REJECTED", ("cases",), None, "shows cases"),
    ("REJECTED", ("verification", "blockers"), [{}], "shows verification.blockers"),
    ("BLOCKED", ("scoring",), {}, "shows scoring"),
    ("BLOCKED", ("evaluation",), "", "shows evaluation"),
    ("BLOCKED", ("cases",), [{}], "shows cases"),
]


@pytest.mark.parametrize(("status", "path", "value", "message"), ABSENCE_CASES)
def test_a_prohibited_section_is_exactly_null_in_the_final_json(
    status: str, path: tuple[str, ...], value: object, message: str
) -> None:
    run = _rejected() if status == "REJECTED" else _run("missing_required_tools")
    report = copy.deepcopy(run.as_dict())
    node = report
    for part in path[:-1]:
        node = node[part]
    node[path[-1]] = value
    assert any(message in p for p in published_problems(report))


def test_the_legitimate_rejected_and_blocked_reports_show_no_prohibited_section() -> None:
    for run in (_rejected(), _run("missing_required_tools"), _refused_registration()):
        assert published_problems(run.as_dict()) == []
