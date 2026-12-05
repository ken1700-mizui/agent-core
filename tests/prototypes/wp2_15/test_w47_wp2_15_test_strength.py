"""W47: test strength for the W46 pre-review findings PW46-01 and PW46-02 (PROTOTYPE).

PW46-01: the list, dict and FrozenMapping branches of the W45 ownership copy had
no test of their own. A caller that builds a run with
``dataclasses.replace(run, selection=replace(selection, decisions=...))`` and then
pops its list, clears its dict or re-initializes a W24 value inside its
FrozenMapping must not change the run: its state, its representation, its hash
and the outcome of its publication stay what they were.

The W45 promise for containers (W45 review, section 3 inventory and section 4):
"list and dict are copied; tuple and frozenset holding unshareable parts are
rebuilt; an unknown type is refused by the request (``_mutable_parts``) and the
run (``_foreign_parts``)". It does not promise a type check of nested W24-W28
fields at construction. The tests below fix that promise as it is: a run given a
list (or a FrozenMapping) where W24 declares a tuple is made, holds its own copy,
and is never published. The kind of refusal differs (see the last PW46-01 test);
which one is wanted is recorded as an open decision, not changed here.

PW46-02: thirteen mutations were each detected by exactly one test. Each test
here detects one of them by another route (another input, another observation
point or another operation) than the existing detector named in its docstring,
so that each meaning is detected by at least two independent tests.

Ordinary API only: constructors, ``__init__``, ``dataclasses.replace``, the public
validator and renderer, and the demo's scenario builder. No private attribute
writes. Expected values are written by hand. Nothing sleeps.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest

from agent_core.types.safety import ToolPin
from prototypes.wp2_15 import demo, model
from prototypes.wp2_15.integrity import reverify
from prototypes.wp2_15.model import (
    ComparisonStage,
    FrozenMapping,
    IntegratedRun,
    PipelineStatus,
    PublicationError,
    VerifiedPublication,
    publish_verified,
    published_problems,
)
from prototypes.wp2_15.orchestrator import run_integrated
from prototypes.wp2_15.render import render_text
from prototypes.wp2_15.scenarios import POPULATION, base_request

DONE = "complete_successful_run"
BLOCKED = "missing_required_tools"
INVALID_COMPARISON = "invalid_feature_comparison"
# the complete successful run's published digest (unchanged since W41; written by hand)
DONE_DIGEST = "sha256:2f0f34f69b4fb0be5ef729e4ad39fef89e7050a0775f660b808ba447f67480e2"
STALE = "the stored integrity verdict does not apply to the current content"
REWRITTEN_NOTE = "SYNTHETIC: a note written by the caller after the run was made"


def _runs() -> dict[str, IntegratedRun]:
    """New runs for each test: whatever a test re-initializes, only these objects
    could be reached."""
    return {name: run for name, _, run in demo.runs()}


def _descriptions() -> dict[str, str]:
    return {name: description for name, description, _ in demo.runs()}


def _publication_outcome(run: IntegratedRun) -> str:
    """The digest of the publication, or the kind and text of its refusal."""
    try:
        return str(publish_verified(run).as_dict()["reproducibility_digest"])
    except (PublicationError, AttributeError) as exc:  # AttributeError: see PW46-01 below
        return f"{type(exc).__name__}: {exc}"


def _hash_or_refusal(value: object) -> int | str:
    try:
        return hash(value)
    except TypeError as exc:
        return f"TypeError: {exc}"


def _observed(run: IntegratedRun) -> tuple[str, int | str, int, str]:
    return (repr(run), _hash_or_refusal(run), hash(run.request), _publication_outcome(run))


def _with_selection(run: IntegratedRun, **parts: Any) -> IntegratedRun:
    """A new run whose W24 selection has ``parts`` replaced; the parts may have
    another type than W24 declares (PW46-01)."""
    selection = run.selection
    assert selection is not None
    return dataclasses.replace(run, selection=dataclasses.replace(selection, **parts))


def _held(run: IntegratedRun) -> Any:
    """The run's selection as a reader sees it, typed loosely for the PW46-01 checks."""
    selection = run.selection
    assert selection is not None
    return selection


# ---------------------------------------------------------------- PW46-01


def test_pw46_01_a_list_the_caller_pops_does_not_change_the_run() -> None:
    """Detects MI (a list shared instead of copied). The caller keeps the list it
    gave as the W24 decisions and empties it after the run is made."""
    run = _runs()[DONE]
    selection = run.selection
    assert selection is not None
    given = list(selection.decisions)
    assert len(given) == 2
    made = _with_selection(run, decisions=given)
    before = _observed(made)
    assert _held(made).decisions is not given
    given.pop()
    given.clear()
    assert len(_held(made).decisions) == 2
    assert _observed(made) == before
    assert before[3].startswith(f"PublicationError: publication refused: {STALE}")


def test_pw46_01_a_dict_the_caller_clears_does_not_change_the_run() -> None:
    """Detects MI (a dict shared instead of copied). The caller keeps the dict it gave
    as the W24 screening and clears it after the run is made."""
    run = _runs()[DONE]
    selection = run.selection
    assert selection is not None
    given = {screen.tool: screen for screen in selection.screening}
    count = len(given)
    assert count > 0
    made = _with_selection(run, screening=given)
    before = _observed(made)
    given.clear()
    assert len(_held(made).screening) == count
    assert _observed(made) == before


def test_pw46_01_a_frozen_mapping_value_the_caller_reinitializes_does_not_change_the_run() -> None:
    """Detects MK (a FrozenMapping holding an unshareable value shared instead of
    rebuilt). The caller keeps the W24 decision inside the FrozenMapping it gave and
    re-initializes it (W24 objects are not initialized-once) after the run is made."""
    run = _runs()[DONE]
    selection = run.selection
    assert selection is not None
    decision = selection.decisions[0]
    note = decision.note
    given = FrozenMapping([("first", decision)])
    made = _with_selection(run, decisions=given)
    before = _observed(made)
    assert type(before[1]) is int  # hashable: FrozenMapping and the W24 objects hash
    decision.__init__(decision.step_id, decision.capability, None, (), REWRITTEN_NOTE)  # type: ignore[misc]
    assert decision.note == REWRITTEN_NOTE
    held = _held(made)
    assert held.decisions["first"].note == note
    assert held.decisions["first"].selected is not None
    assert _observed(made) == before


def test_pw46_01_a_frozen_mapping_of_shareable_values_is_kept_as_it_is() -> None:
    """The other side of the FrozenMapping branch: a mapping whose parts cannot
    change through the ordinary API is shared, not copied (W45 section 3)."""
    given = FrozenMapping([("unmet", "SYNTHETIC: nothing")])
    made = _with_selection(_runs()[DONE], unmet=given)
    assert _held(made).unmet is given


def test_pw46_01_type_violating_containers_are_copied_and_never_published() -> None:
    """The W45 promise for a container where W24 declares a tuple: the run is made,
    holds its own copy (a new object on every read, never the caller's), and is
    never published.

    Recorded, not decided (W47 review, PW46-01): a list is refused at publication
    with ``PublicationError`` (the integrity check sees a selection that is not the
    one the request gives); a FrozenMapping in the same field reaches the report
    builder, which fails with ``AttributeError`` before verification. Both fail
    closed; whether such a run should be refused at construction, or its
    publication refused with ``PublicationError``, is an open decision."""
    run = _runs()[DONE]
    selection = run.selection
    assert selection is not None
    as_list = _with_selection(run, decisions=list(selection.decisions))
    first, second = _held(as_list), _held(as_list)
    assert type(first.decisions) is list
    assert first.decisions is not second.decisions
    assert first.decisions == second.decisions
    assert reverify(as_list).status is PipelineStatus.REJECTED
    with pytest.raises(PublicationError, match=STALE):
        publish_verified(as_list)

    as_mapping = _with_selection(run, decisions=FrozenMapping(enumerate(selection.decisions)))
    assert type(_held(as_mapping).decisions) is FrozenMapping
    with pytest.raises(AttributeError, match="has no attribute 'step_id'"):
        publish_verified(as_mapping)


# ---------------------------------------------------------------- PW46-02


def test_pw46_02_m2_a_selected_tool_reason_equal_only_as_a_plain_string_is_refused() -> None:
    """M2 (exact-type form comparison removed). Existing detector: W37
    ``test_a_nested_value_equal_only_by_python_equality_is_rejected[selection_status_str]``
    (the selection's status, read through ``reverify``). Here: another part of the
    selection (a decision's selected tool reason code, two levels down), read
    through the publication and through the integrity reasons."""
    run = _runs()[DONE]
    selection = run.selection
    assert selection is not None
    decision = selection.decisions[0]
    selected = decision.selected
    assert selected is not None
    plain_code: Any = str(selected.reason_code)
    plain = dataclasses.replace(selected, reason_code=plain_code)
    assert plain.reason_code == selected.reason_code  # equal by value only
    decisions = (dataclasses.replace(decision, selected=plain), *selection.decisions[1:])
    changed_selection = dataclasses.replace(selection, decisions=decisions)
    assert changed_selection.recompute_digest() == selection.decision_digest
    changed = dataclasses.replace(run, selection=changed_selection)
    with pytest.raises(PublicationError, match=STALE):
        publish_verified(changed)
    details = [r.detail for r in reverify(changed).integrity.reasons]
    assert "the W24 selection's decisions is not the one the request gives" in details


class _FalsyButPresent:
    def __bool__(self) -> bool:
        return False


class _EmptySized:
    def __len__(self) -> int:
        return 0


def test_pw46_02_m4_absence_is_not_decided_by_truth_value() -> None:
    """M4 (``_present`` reverted to truthiness). Existing detector: W37
    ``test_absence_is_exactly_none_or_the_empty_tuple`` (built-in falsy values).
    Here: objects whose own truth value is false (an empty FrozenMapping, an object
    with ``__bool__`` or ``__len__``). Through a run the meaning is not observable:
    the run's type gate admits no value that is falsy and present (W47 review)."""
    present = model._present
    for value in (FrozenMapping([]), _FalsyButPresent(), _EmptySized()):
        assert not value
        assert present(value) is True, type(value).__name__
    assert present(None) is False
    assert present(()) is False


def _incomplete_report() -> dict[str, Any]:
    base = base_request()
    assert base.comparison is not None
    population = tuple(
        dataclasses.replace(c, gradable=False) if i in (0, 1) else c
        for i, c in enumerate(POPULATION)
    )
    request = dataclasses.replace(
        base,
        scenario_id="incomplete_comparison",
        comparison=dataclasses.replace(base.comparison, population=population),
    )
    return publish_verified(run_integrated(request)).as_dict()


def test_pw46_02_m_int1d_the_real_interval_swapped_is_refused_by_the_renderer() -> None:
    """M-INT1d (interval order check removed). Existing detector: W39
    ``test_a_malformed_interval_is_refused_without_coercion[reversed]`` (a fixed pair
    through ``published_problems``). Here: the interval a real incomplete
    comparison published, its endpoints swapped, refused by ``render_text``."""
    report = _incomplete_report()
    comparison = report["comparison"]
    assert comparison["outcome"] == "INCOMPLETE_EVIDENCE"
    lower, upper = comparison["primary_bounds"]
    assert lower < upper
    assert published_problems(report) == []
    comparison["primary_bounds"] = [upper, lower]
    with pytest.raises(PublicationError, match="lower bound above its upper bound"):
        render_text(report)


def test_pw46_02_m_int1e_bounds_on_an_invalid_comparison_are_refused_by_the_renderer() -> None:
    """M-INT1e (bounds allowed outside INCOMPLETE_EVIDENCE). Existing detector: W39
    ``test_bounds_on_a_complete_comparison_are_prohibited`` (a DESCRIPTIVE_ONLY
    comparison through ``published_problems``). Here: an INVALID comparison,
    refused by ``render_text``."""
    report = publish_verified(_runs()[INVALID_COMPARISON]).as_dict()
    assert report["comparison"]["outcome"] == "INVALID"
    assert report["comparison"]["primary_bounds"] is None
    report["comparison"]["primary_bounds"] = [0.0, 0.0]
    with pytest.raises(
        PublicationError, match=r"comparison\.primary_bounds is shown for a INVALID comparison"
    ):
        render_text(report)


def test_pw46_02_m_int2b_a_bounds_leaf_name_under_the_binding_is_not_a_float_path() -> None:
    """M-INT2b (a float allowed wherever the leaf is named ``primary_bounds``).
    Existing detector: W39
    ``test_the_interval_path_is_the_only_place_a_bounds_float_is_published``
    (under ``evaluation``). Here: under ``binding``, a single float and a pair."""
    for value, path in ((0.25, "binding.primary_bounds"), ([0.0, 0.5], "binding.primary_bounds[]")):
        report = publish_verified(_runs()[DONE]).as_dict()
        report["binding"]["primary_bounds"] = value
        assert f"{path} is a float where none is published" in published_problems(report)


def test_pw46_02_m_req4_a_null_tally_in_another_map_is_refused_by_the_renderer() -> None:
    """M-REQ4 (a null tally admitted). Existing detector: W39
    ``test_a_tally_value_is_never_null`` (``by_status`` through ``published_problems``).
    Here: ``by_task_outcome``, refused by ``render_text``."""
    report = publish_verified(_runs()[DONE]).as_dict()
    outcomes = report["evaluation"]["outcomes"]["by_task_outcome"]
    assert outcomes == {"SUCCESS": 2}
    outcomes["SUCCESS"] = None
    with pytest.raises(
        PublicationError,
        match=r"evaluation\.outcomes\.by_task_outcome\.SUCCESS must be an integer >= 0",
    ):
        render_text(report)


def test_pw46_02_m_req5_the_renderer_refuses_an_unpublished_field() -> None:
    """M-REQ5 (``render_text`` formats without the form check). Existing detector:
    W39 ``test_raw_formatting_refuses_a_malformed_report`` (a null count). Here: a
    field no publication shows, which the formatter itself would ignore."""
    report = publish_verified(_runs()[DONE]).as_dict()
    report["accepted_by_owner"] = True
    with pytest.raises(PublicationError, match="unpublished fields"):
        render_text(report)


def test_pw46_02_mw3_the_verified_text_of_a_real_publication_does_not_make_one() -> None:
    """MW3 (the constructor accepts caller-supplied text). Existing detector: W41
    ``test_w40_01_the_public_constructor_cannot_build_a_publication_from_fields``
    (fabricated text, through the class). Here: the exact JSON of a real verified
    publication, given to the constructor reached through that publication."""
    publication = publish_verified(_runs()[DONE])
    text = json.dumps(publication.as_dict())
    cls = type(publication)
    assert cls is VerifiedPublication
    with pytest.raises(TypeError, match="made only by publishing an IntegratedRun"):
        cls(text)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="got str"):
        cls.__new__(cls, text)  # type: ignore[arg-type]


def test_pw46_02_mx4a_the_scenario_builder_refuses_a_foreign_or_unnamed_report() -> None:
    """MX4a (mismatched demo metadata accepted). Existing detector: W43
    ``test_w42_04_a_scenario_cannot_show_another_scenarios_publication`` (the rejected
    report shown as the complete run). Here: the complete run's report shown as the
    blocked scenario, and a report without a scenario id."""
    descriptions = _descriptions()
    report = publish_verified(_runs()[DONE]).as_dict()
    with pytest.raises(
        ValueError, match="cannot show the publication of 'complete_successful_run'"
    ):
        demo._scenario(BLOCKED, descriptions[BLOCKED], report)
    del report["scenario_id"]
    with pytest.raises(ValueError, match="cannot show the publication of None"):
        demo._scenario(DONE, descriptions[DONE], report)


def test_pw46_02_my7_md_a_foreign_value_inside_a_w24_object_is_refused() -> None:
    """MY7 (the run's foreign check disabled) and MD (an unknown type reported as
    nothing). Existing detector: W45 ``test_a_run_refuses_a_value_no_owner_copies``
    (inside the W29 comparison stage). Here: inside the W24 selection's first
    decision."""
    run = _runs()[DONE]
    selection = run.selection
    assert selection is not None
    decision = dataclasses.replace(selection.decisions[0], note=bytearray(b"SYNTHETIC"))  # type: ignore[arg-type]
    odd = dataclasses.replace(selection, decisions=(decision, *selection.decisions[1:]))
    with pytest.raises(
        ValueError,
        match=r"unsupported value in a run: selection\.decisions\[0\]\.note is a bytearray",
    ):
        dataclasses.replace(run, selection=odd)


def test_pw46_02_ml_md_a_foreign_value_in_another_field_of_a_w29_object_is_refused() -> None:
    """ML (the inside of W29 objects not checked), MD and MY7. Existing detector: W45
    ``test_a_run_refuses_a_value_no_owner_copies`` (the stage's ``declared``). Here:
    the stage's ``candidate_digest`` and its ``build_reasons``, the only W29 object
    whose constructor admits such a value (W47 review)."""
    run = _runs()[DONE]
    stage = run.comparison_stage
    assert stage is not None
    odd_digest = ComparisonStage(
        bytearray(b"sha256:"),  # type: ignore[arg-type]
        stage.build_reasons,
        stage.declared,
        stage.records,
    )
    with pytest.raises(
        ValueError,
        match=r"unsupported value in a run: comparison_stage\.candidate_digest is a bytearray",
    ):
        dataclasses.replace(run, comparison_stage=odd_digest)
    odd_reasons = ComparisonStage(
        stage.candidate_digest,
        (bytearray(b"SYNTHETIC"),),  # type: ignore[arg-type]
        stage.declared,
        stage.records,
    )
    with pytest.raises(
        ValueError,
        match=r"unsupported value in a run: comparison_stage\.build_reasons\[0\] is a bytearray",
    ):
        dataclasses.replace(run, comparison_stage=odd_reasons)


def test_pw46_02_mh_a_tool_pin_the_caller_gave_and_reinitialized_does_not_reach_the_run() -> None:
    """MH (a frozen production model shared instead of copied). Existing detector: W45
    ``test_handed_out_pydantic_models_do_not_reach_the_run`` (the pin a reader
    was handed out). Here: the caller's own pin, given to a new run and then
    rewritten with pydantic's ``__init__`` and ``__setstate__``."""
    run = _runs()[DONE]
    selection = run.selection
    assert selection is not None
    decision = selection.decisions[0]
    selected = decision.selected
    assert selected is not None
    original = selected.pin.model_dump()
    pin = ToolPin(**original)
    given = dataclasses.replace(selected, pin=pin)
    decisions = (dataclasses.replace(decision, selected=given), *selection.decisions[1:])
    made = dataclasses.replace(run, selection=dataclasses.replace(selection, decisions=decisions))
    assert _publication_outcome(made) == DONE_DIGEST
    before = _observed(made)
    rewritten = {**original, "version": "9.9.9"}
    pin.__init__(**rewritten)  # type: ignore[misc]
    assert pin.version == "9.9.9"
    held = made.selection
    assert held is not None
    held_selected = held.decisions[0].selected
    assert held_selected is not None
    assert held_selected.pin.model_dump() == original
    assert _observed(made) == before
    pin.__setstate__(ToolPin(**{**original, "version": "8.8.8"}).__getstate__())
    assert pin.version == "8.8.8"
    assert _observed(made) == before
    assert _publication_outcome(made) == DONE_DIGEST
