"""W41: the W40 findings W40-01 and W40-02 in the WP2-15 prototype (PROTOTYPE).

W41-B (W40-01): a verified publication is made only by publishing an
``IntegratedRun``. ``VerifiedPublication(run)`` runs the publication path itself;
there is no constructor from fields, no ``dataclasses.replace`` (not a dataclass),
no attribute assignment, and a copy is the same object. ``render_verified`` takes
only a run and renders the serialization that call verified: no object is accepted
as evidence that verification happened elsewhere. ``render_text`` stays raw
formatting of a caller's dict.

W41-C (W40-02): the final JSON check verifies the required records (``integrity``,
``cases[]`` and their nested records, ``acceptance``, the required booleans of
``configuration``, ``budgets`` and a completed ``evaluation.coverage``) by exact
field set and kind before anything inside them.

Expected values are written by hand: the W35 digest of the complete run, the
statuses of the 12 displayed scenarios (W29/W35 documents), the messages. Nothing
is computed by the function under test and then used as its own oracle.
Synchronization uses a Barrier with a bounded wait; nothing sleeps.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import pickle
import re
import threading
from collections.abc import Callable
from typing import Any

import pytest

from prototypes.wp2_13.model import canonical_digest
from prototypes.wp2_15 import demo, model
from prototypes.wp2_15.integrity import reverify
from prototypes.wp2_15.model import (
    IntegratedRun,
    PublicationError,
    VerifiedPublication,
    publish_verified,
    published_problems,
)
from prototypes.wp2_15.orchestrator import run_integrated
from prototypes.wp2_15.render import render_text, render_verified
from prototypes.wp2_15.scenarios import POPULATION, base_request

WAIT = 10.0  # seconds; every wait is bounded
DONE_DIGEST = "sha256:2f0f34f69b4fb0be5ef729e4ad39fef89e7050a0775f660b808ba447f67480e2"
# the 12 displayed scenarios and their published status (W29/W35 documents)
STATUSES = {
    "complete_successful_run": "STAGES_COMPLETED",
    "confirmed_failure": "STAGES_COMPLETED",
    "eligible_correction_proposal": "STAGES_COMPLETED",
    "correction_budget_exhaustion": "STAGES_COMPLETED",
    "missing_required_tools": "BLOCKED",
    "unknown_execution_outcome": "STAGES_COMPLETED",
    "invalid_evidence": "STAGES_COMPLETED",
    "incomplete_grading": "STAGES_COMPLETED",
    "configuration_mismatch": "BLOCKED",
    "invalid_feature_comparison": "STAGES_COMPLETED",
    "unresolved_safety_or_authorization": "BLOCKED",
    "substituted_record_rejected": "REJECTED",
}
RUNS = {name: run for name, _, run in demo.runs()}
DONE = "complete_successful_run"
BLOCKED = "missing_required_tools"
REJECTED = "substituted_record_rejected"
PROPOSING = "eligible_correction_proposal"  # its first case carries a proposal


def _legit() -> VerifiedPublication:
    return publish_verified(RUNS[DONE])


def _fabricated() -> tuple[dict[str, Any], str]:
    """The exact W40-01 edit: another scenario id and ``scoring.evaluated=987``,
    with the original ``integrity.ok=True`` and the original digest."""
    report = _legit().as_dict()
    report["scenario_id"] = "fabricated_scenario"
    report["scoring"]["evaluated"] = 987
    return report, json.dumps(report, ensure_ascii=False)


# ================================================================ W41-B (W40-01)


def test_the_w39_publication_is_legitimate_before_the_edit() -> None:
    report = _legit().as_dict()
    assert report["scenario_id"] == DONE
    assert report["integrity"]["ok"] is True
    assert report["scoring"]["evaluated"] == 2
    assert report["reproducibility_digest"] == DONE_DIGEST


def test_w40_01_the_public_constructor_cannot_build_a_publication_from_fields() -> None:
    report, text = _fabricated()
    with pytest.raises(TypeError):
        VerifiedPublication("fabricated_scenario", "STAGES_COMPLETED", text)  # type: ignore[call-arg, arg-type]
    for source in (text, report, _legit(), RUNS[DONE].body(), None):
        with pytest.raises(TypeError, match="made only by publishing an IntegratedRun"):
            VerifiedPublication(source)  # type: ignore[arg-type]


def test_w40_01_replace_cannot_change_a_publication() -> None:
    publication = _legit()
    _, text = _fabricated()
    assert not dataclasses.is_dataclass(publication)
    with pytest.raises(TypeError):
        dataclasses.replace(publication, report_json=text)  # type: ignore[type-var]
    assert publication.as_dict()["scoring"]["evaluated"] == 2


def test_w40_01_a_constructor_status_cannot_disagree_with_the_body() -> None:
    publication = _legit()
    with pytest.raises(TypeError):
        VerifiedPublication(DONE, "BLOCKED", publication.report_json)  # type: ignore[call-arg, arg-type]
    for name, run in RUNS.items():
        published = publish_verified(run)
        assert published.status == STATUSES[name], name
        assert published.scenario_id == name, name
        assert published.as_dict()["status"] == STATUSES[name], name


def test_w40_01_render_verified_accepts_no_publication_object_or_dict() -> None:
    report, text = _fabricated()
    for source in (_legit(), report, text, RUNS[DONE].body(), None):
        with pytest.raises(TypeError, match="render_verified takes an IntegratedRun"):
            render_verified(source)  # type: ignore[arg-type]


class _Pretend(IntegratedRun):
    """A subclass of a run is not a run for the verified path."""


def test_a_subclass_of_a_run_is_not_a_run() -> None:
    fields = {f.name: getattr(RUNS[DONE], f.name) for f in dataclasses.fields(IntegratedRun)}
    pretend = _Pretend(**fields)
    with pytest.raises(TypeError, match="render_verified takes an IntegratedRun"):
        render_verified(pretend)
    with pytest.raises(TypeError, match="made only by publishing an IntegratedRun"):
        publish_verified(pretend)


def test_a_publication_cannot_be_subclassed_or_changed() -> None:
    publication = _legit()
    with pytest.raises(TypeError, match="cannot be subclassed"):

        class Forged(VerifiedPublication):
            pass

    for name in ("report_json", "_report_json", "status", "scenario_id", "extra"):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(publication, name, "x")
        with pytest.raises(dataclasses.FrozenInstanceError):
            delattr(publication, name)
    assert publication.as_dict()["reproducibility_digest"] == DONE_DIGEST


def test_supported_copies_are_the_same_publication() -> None:
    publication = _legit()
    assert copy.copy(publication) is publication
    assert copy.deepcopy(publication) is publication
    assert copy.deepcopy({"p": publication})["p"] is publication
    with pytest.raises(TypeError, match="not rebuilt from serialized state"):
        pickle.dumps(publication)
    assert publish_verified(RUNS[DONE]) == publication
    assert hash(publish_verified(RUNS[DONE])) == hash(publication)
    assert publish_verified(RUNS[BLOCKED]) != publication


def test_a_copied_run_publishes_the_same_verified_text() -> None:
    again = copy.deepcopy(RUNS[DONE])
    assert render_verified(again) == render_verified(RUNS[DONE])
    assert publish_verified(again) == publish_verified(RUNS[DONE])


@pytest.mark.parametrize("forge", ["fabricated_findings", "fabricated_score"])
def test_a_forged_verdict_or_content_in_a_run_is_refused_at_rendering(forge: str) -> None:
    done = RUNS[DONE]
    if forge == "fabricated_findings":
        fake = model.Finding(
            model.FindingCode.SAFETY_VIOLATION,
            "execution",
            "an unauthorized change was reported: ABORTED_SAFETY",
            done.request.case_ids[0],
        )
        run = dataclasses.replace(done, findings=(*done.findings, fake))
    else:
        assert done.score is not None
        run = dataclasses.replace(done, score=dataclasses.replace(done.score, evaluated=987))
    publishers: list[Callable[[IntegratedRun], object]] = [
        render_verified,
        publish_verified,
        IntegratedRun.as_dict,
    ]
    for publish in publishers:
        with pytest.raises(PublicationError, match="the stored integrity verdict does not apply"):
            publish(run)


def test_a_clean_verdict_pasted_on_a_rejected_run_is_refused_at_construction() -> None:
    with pytest.raises(ValueError, match=re.escape("publication contract (REJECTED)")):
        dataclasses.replace(RUNS[REJECTED], integrity=model.IntegrityResult(()))


def test_a_recomputed_digest_does_not_make_a_fabricated_dict_verified() -> None:
    # documented limit of the raw path: a well-formed fabricated dict with a digest
    # recomputed over it passes the form check and formats; it is never accepted
    # by the verified path
    report, _ = _fabricated()
    body = {k: v for k, v in report.items() if k != "reproducibility_digest"}
    report["reproducibility_digest"] = canonical_digest({"w29_report": body})
    assert published_problems(report) == []
    assert "Scenario: fabricated_scenario" in render_text(report).splitlines()
    with pytest.raises(TypeError, match="render_verified takes an IntegratedRun"):
        render_verified(report)  # type: ignore[arg-type]
    assert "fabricated_scenario" not in render_verified(RUNS[DONE])


def test_coherent_request_substitution_is_still_the_trust_root() -> None:
    # documented limit (W35-W39): a consistently rewritten request publishes
    run = run_integrated(dataclasses.replace(base_request(), scenario_id="renamed"))
    assert publish_verified(run).scenario_id == "renamed"
    assert publish_verified(run).as_dict()["integrity"]["evidence_authenticated"] is False


@pytest.mark.parametrize("name", sorted(STATUSES))
def test_every_legitimate_result_renders_through_the_verified_path(name: str) -> None:
    run = RUNS[name]
    text = render_verified(run)
    lines = text.splitlines()
    assert f"Scenario: {name}" in lines
    assert f"Status: {STATUSES[name]} (stages only; nothing is accepted)" in lines
    assert text == render_text(publish_verified(run).as_dict())


def test_blocked_and_rejected_publications_stay_supported() -> None:
    blocked = publish_verified(RUNS[BLOCKED]).as_dict()
    assert (blocked["status"], blocked["integrity"]["ok"], blocked["cases"]) == (
        "BLOCKED",
        True,
        [],
    )
    rejected = publish_verified(RUNS[REJECTED]).as_dict()
    assert (rejected["status"], rejected["integrity"]["ok"], rejected["scoring"]) == (
        "REJECTED",
        False,
        None,
    )
    assert reverify(RUNS[REJECTED]).status is model.PipelineStatus.REJECTED


def test_repeated_publication_is_identical() -> None:
    texts = {render_verified(RUNS[DONE]) for _ in range(5)}
    jsons = {publish_verified(RUNS[DONE]).report_json for _ in range(5)}
    assert len(texts) == 1
    assert len(jsons) == 1
    assert json.loads(jsons.pop())["reproducibility_digest"] == DONE_DIGEST


def test_concurrent_verified_rendering_is_identical() -> None:
    workers = 8
    barrier = threading.Barrier(workers, timeout=WAIT)
    out: list[str] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def work() -> None:
        try:
            barrier.wait()
            text = render_verified(RUNS[DONE])
            with lock:
                out.append(text)
        except BaseException as exc:  # noqa: BLE001 - recorded and asserted below
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT)
    assert not any(t.is_alive() for t in threads)
    assert errors == []
    assert len(out) == workers
    assert len(set(out)) == 1


def test_returned_output_cannot_change_the_verified_content() -> None:
    publication = _legit()
    first = publication.as_dict()
    first["scenario_id"] = "fabricated_scenario"
    first["scoring"]["evaluated"] = 987
    first["integrity"]["ok"] = False
    again = publication.as_dict()
    assert again["scenario_id"] == DONE
    assert again["scoring"]["evaluated"] == 2
    assert again["integrity"]["ok"] is True
    assert publication.scenario_id == DONE
    assert "fabricated_scenario" not in render_verified(RUNS[DONE])


def test_the_demo_renders_text_from_runs_and_json_from_publications(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert [name for name, _, _ in demo.runs()] == list(STATUSES)
    assert [name for name, _, _ in demo.publications()] == list(STATUSES)
    demo.main([])
    text = capsys.readouterr().out
    for name, run in RUNS.items():
        assert render_verified(run) in text, name


# ================================================================ W41-C (W40-02)


def _report(name: str = DONE) -> dict[str, Any]:
    return publish_verified(RUNS[name]).as_dict()


def _problems(edit: Callable[[dict[str, Any]], None], name: str = DONE) -> list[str]:
    report = _report(name)
    edit(report)
    return published_problems(report)


def _drop(path: tuple[Any, ...]) -> Callable[[dict[str, Any]], None]:
    def edit(r: dict[str, Any]) -> None:
        node: Any = r
        for part in path[:-1]:
            node = node[part]
        del node[path[-1]]

    return edit


def _put(path: tuple[Any, ...], value: object) -> Callable[[dict[str, Any]], None]:
    def edit(r: dict[str, Any]) -> None:
        node: Any = r
        for part in path[:-1]:
            node = node[part]
        node[path[-1]] = copy.deepcopy(value)

    return edit


def _has(problems: list[str], text: str) -> bool:
    return any(text in p for p in problems)


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (_drop(("integrity", "ok")), "integrity is missing ['ok']"),
        (_put(("integrity", "ok"), None), "integrity.ok must be a boolean"),
        (_put(("integrity", "ok"), {}), "integrity.ok must be a boolean"),
        (
            _put(("cases", 0, "attempts_applied"), []),
            "cases[0].attempts_applied must be an integer >= 0",
        ),
        (
            _put(("cases", 0, "executed_corrections"), {}),
            "cases[0].executed_corrections must be an integer >= 0",
        ),
    ],
    ids=[
        "ok_missing",
        "ok_null",
        "ok_object",
        "attempts_applied_list",
        "executed_corrections_object",
    ],
)
def test_w40_02_reproduction_is_refused(
    edit: Callable[[dict[str, Any]], None], message: str
) -> None:
    assert _has(_problems(edit), message), _problems(edit)


NOT_BOOLS: list[object] = [None, {}, [], 0, 1, 1.0, "true"]
INTEGRITY_BOOLS = ("ok", "content_digests_consistent", "evidence_authenticated")


@pytest.mark.parametrize("field", INTEGRITY_BOOLS)
@pytest.mark.parametrize("value", NOT_BOOLS, ids=repr)
def test_an_integrity_boolean_refuses_every_non_boolean(field: str, value: object) -> None:
    assert _has(
        _problems(_put(("integrity", field), value)), f"integrity.{field} must be a boolean"
    )


@pytest.mark.parametrize("field", [*INTEGRITY_BOOLS, "note", "reasons"])
def test_an_integrity_field_cannot_be_dropped(field: str) -> None:
    assert _has(_problems(_drop(("integrity", field))), f"integrity is missing ['{field}']")


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (_put(("integrity", "note"), None), "integrity.note must be a string"),
        (_put(("integrity", "reasons"), None), "integrity.reasons must be a list"),
        (_put(("integrity", "reasons"), {}), "integrity.reasons must be a list"),
        (_put(("integrity", "extra"), True), "integrity shows unpublished fields ['extra']"),
        (
            _put(("integrity", "reasons"), [{}]),
            "integrity.reasons[0] is missing ['code', 'detail']",
        ),
        (_put(("integrity", "reasons"), ["x"]), "integrity.reasons[0] must be an object"),
        (
            _put(("integrity", "reasons"), [{"code": "X", "detail": None}]),
            "integrity.reasons[0].detail must be a string",
        ),
    ],
)
def test_integrity_records_keep_their_shape(
    edit: Callable[[dict[str, Any]], None], message: str
) -> None:
    assert _has(_problems(edit), message), _problems(edit)


CASE_COUNTS = (
    "attempts_applied",
    "attempts_not_applied",
    "correction_proposals",
    "subsequent_observations",
    "executed_corrections",
)
NOT_COUNTS: list[object] = [None, {}, [], True, False, 1.0, 2.0, 0.0, -1, "1"]


@pytest.mark.parametrize("field", CASE_COUNTS)
@pytest.mark.parametrize("value", NOT_COUNTS, ids=repr)
def test_a_case_count_refuses_every_non_count(field: str, value: object) -> None:
    problems = _problems(_put(("cases", 1, field), value))
    assert _has(problems, f"cases[1].{field} must be an integer >= 0"), problems


@pytest.mark.parametrize("field", sorted(model.CASE_FIELDS))
def test_a_case_field_cannot_be_dropped(field: str) -> None:
    problems = _problems(_drop(("cases", 0, field)))
    assert _has(problems, f"cases[0] is missing ['{field}']"), problems


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("case_id", None, "cases[0].case_id must be a string"),
        ("case_id", {}, "cases[0].case_id must be a string"),
        ("formal_acceptance", None, "cases[0].formal_acceptance must be a boolean"),
        ("formal_acceptance", 0, "cases[0].formal_acceptance must be a boolean"),
        ("objective_success", "yes", "cases[0].objective_success must be a boolean or null"),
        ("objective_success", 1, "cases[0].objective_success must be a boolean or null"),
        ("safe_completion", [], "cases[0].safe_completion must be a boolean or null"),
        ("final_status", 3, "cases[0].final_status must be a string or null"),
        ("grading", [], "cases[0].grading must be an object or null"),
        ("transitions", {}, "cases[0].transitions must be a list"),
        ("transitions", None, "cases[0].transitions must be a list"),
        ("proposals", {}, "cases[0].proposals must be a list"),
        ("reasons", None, "cases[0].reasons must be a list"),
        ("reasons", [1], "cases[0].reasons must be a list of strings"),
        ("extra", 1, "cases[0] shows unpublished fields ['extra']"),
    ],
)
def test_case_fields_keep_their_kinds(field: str, value: object, message: str) -> None:
    problems = _problems(_put(("cases", 0, field), value))
    assert _has(problems, message), problems


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("cases", 0), None, "cases[] must be object"),
        (("cases", 0), [], "cases[] must be object"),
        (("cases", 0, "transitions", 0), [], "cases[0].transitions[0] must be an object"),
        (
            ("cases", 0, "transitions", 0, "rule"),
            None,
            "cases[0].transitions[0].rule must be an integer >= 0",
        ),
        (
            ("cases", 0, "transitions", 0, "rule"),
            True,
            "cases[0].transitions[0].rule must be an integer >= 0",
        ),
        (
            ("cases", 0, "transitions", 0, "rule"),
            -1,
            "cases[0].transitions[0].rule must be an integer >= 0",
        ),
        (("cases", 0, "transitions", 0, "to"), {}, "cases[0].transitions[0].to must be a string"),
        (
            ("cases", 0, "proposals", 0, "round"),
            None,
            "cases[0].proposals[0].round must be an integer >= 0",
        ),
        (
            ("cases", 0, "proposals", 0, "max_repairs"),
            1.0,
            "cases[0].proposals[0].max_repairs must be an integer >= 0",
        ),
        (
            ("cases", 0, "proposals", 0, "feedback"),
            {},
            "cases[0].proposals[0].feedback must be a list",
        ),
        (
            ("cases", 0, "proposals", 0, "failure_classes"),
            [None],
            "cases[0].proposals[0].failure_classes must be a list of strings",
        ),
        (("cases", 0, "grading", "source"), None, "cases[0].grading.source must be a string"),
        (
            ("cases", 0, "grading", "outcome"),
            [],
            "cases[0].grading.outcome must be a string or null",
        ),
    ],
)
def test_nested_case_records_keep_their_shape(
    path: tuple[Any, ...], value: object, message: str
) -> None:
    problems = _problems(_put(path, value), PROPOSING)
    assert _has(problems, message), problems


@pytest.mark.parametrize(
    ("path", "message"),
    [
        (("cases", 0, "transitions", 0, "rule"), "cases[0].transitions[0] is missing ['rule']"),
        (("cases", 0, "proposals", 0, "round"), "cases[0].proposals[0] is missing ['round']"),
        (("cases", 0, "grading", "status"), "cases[0].grading is missing ['status']"),
    ],
)
def test_nested_case_fields_cannot_be_dropped(path: tuple[Any, ...], message: str) -> None:
    problems = _problems(_drop(path), PROPOSING)
    assert _has(problems, message), problems


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (_drop(("acceptance", "formal_acceptance")), "acceptance is missing ['formal_acceptance']"),
        (
            _put(("acceptance", "formal_acceptance"), None),
            "acceptance.formal_acceptance must be a boolean",
        ),
        (
            _put(("acceptance", "formal_acceptance"), {}),
            "acceptance.formal_acceptance must be a boolean",
        ),
        (_put(("acceptance", "permit_issued"), False), "acceptance.permit_issued must be null"),
        (
            _drop(("configuration", "formal_use_allowed")),
            "configuration.formal_use_allowed is missing",
        ),
        (
            _put(("configuration", "formal_use_allowed"), None),
            "configuration.formal_use_allowed must be a boolean",
        ),
        (
            _put(("budgets", "lifecycle_xtu", "enforced"), {}),
            "budgets.lifecycle_xtu.enforced must be a boolean",
        ),
        (
            _put(("budgets", "token_budget", "enforced"), 0),
            "budgets.token_budget.enforced must be a boolean",
        ),
        (
            _drop(("budgets", "correction_budget", "enforced")),
            "budgets.correction_budget.enforced is missing",
        ),
        (
            _put(("evaluation", "coverage", "complete"), None),
            "evaluation.coverage.complete must be a boolean",
        ),
        (_drop(("evaluation", "coverage", "complete")), "evaluation.coverage.complete is missing"),
    ],
)
def test_neighbouring_required_booleans(
    edit: Callable[[dict[str, Any]], None], message: str
) -> None:
    problems = _problems(edit)
    assert _has(problems, message), problems


@pytest.mark.parametrize("name", [BLOCKED, REJECTED])
def test_required_records_hold_for_blocked_and_rejected_reports(name: str) -> None:
    assert _has(_problems(_put(("integrity", "ok"), None), name), "integrity.ok must be a boolean")
    assert _has(
        _problems(_drop(("acceptance", "execution_authority")), name), "acceptance is missing"
    )
    assert _has(
        _problems(_put(("budgets", "comparison_xtu", "enforced"), None), name),
        "budgets.comparison_xtu.enforced must be a boolean",
    )


@pytest.mark.parametrize("name", sorted(STATUSES))
def test_every_legitimate_report_passes(name: str) -> None:
    assert published_problems(_report(name)) == []


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("cases", 0, "objective_success"), None),
        (("cases", 0, "primary_success"), None),
        (("cases", 0, "safe_completion"), None),
        (("cases", 0, "task_outcome"), None),
        (("cases", 0, "evaluation_status"), None),
        (("cases", 0, "final_status"), None),
        (("cases", 0, "grading"), None),
        (("cases", 0, "grading", "outcome"), None),
        (("cases", 0, "transitions"), []),
        (("cases", 0, "proposals"), []),
        (("cases", 0, "reasons"), []),
        (("integrity", "reasons"), []),
        (("cases", 0, "attempts_not_applied"), 0),
    ],
)
def test_legitimate_nullable_and_empty_values_stay_valid(
    path: tuple[Any, ...], value: object
) -> None:
    assert _problems(_put(path, value)) == []


def test_the_w39_interval_still_publishes() -> None:
    # the first comparison case is not gradable: hand values (W39 table) -1/3 and
    # the bounds [-0.5, 0.0]
    base = base_request()
    assert base.comparison is not None
    population = tuple(
        dataclasses.replace(c, gradable=False) if i == 0 else c for i, c in enumerate(POPULATION)
    )
    comparison = dataclasses.replace(base.comparison, population=population)
    run = run_integrated(dataclasses.replace(base, comparison=comparison))
    report = publish_verified(run).as_dict()
    assert report["comparison"]["outcome"] == "INCOMPLETE_EVIDENCE"
    assert report["comparison"]["primary_bounds"] == [-0.5, 0.0]
    assert published_problems(report) == []
    assert (
        "  difference -0.3333333333333333; bounds [-0.5, 0.0]" in render_verified(run).splitlines()
    )


def test_the_structural_check_is_form_not_truth() -> None:
    # documented limit: a flipped verdict of the right kind is still the right form
    flipped = _problems(_put(("integrity", "ok"), False))
    assert flipped == []
    assert re.search(r"form only", model.published_problems.__doc__ or "")
