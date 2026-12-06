"""W47: test strength for the W46 pre-review findings PW46-01 and PW46-02 (PROTOTYPE).

PW46-01: the list, dict and FrozenMapping branches of the W45 ownership copy had
no test of their own. A caller that gives a W29 part a list or a dict it keeps,
or a FrozenMapping holding a W28 object it keeps, and then pops, clears or
re-initializes it, must not change the part: its state, its representation and
its hash stay what they were.

W48 adaptation (W48 review, section 5): W47 first observed this through a run
built with such a container, and fixed the publication refusals of that run. The
W48 decision refuses such a container when the run or the request is made, so
that run can no longer exist. The same caller operations are now applied to a
standalone W29 part (``ComparisonStage``, whose constructor admits them), which
still keeps its own copy (W45); each test also asserts that a run refuses the
part, before any publication function runs.

PW46-02: thirteen mutations were each detected by exactly one test. Each test
here detects one of them by another route (another input, another observation
point or another operation) than the existing detector named in its docstring,
so that each meaning is detected by at least two independent tests.

Ordinary API only: constructors, ``__init__``, ``dataclasses.replace``, the public
validator and renderer, and the demo's scenario builder. No private attribute
writes. The publication stage is observed with ``sys.setprofile`` (a call
boundary observation that changes nothing that runs). Expected values are written
by hand. Nothing sleeps.
"""

from __future__ import annotations

import dataclasses
import json
import re
import sys
from collections.abc import Callable
from types import FrameType
from typing import Any

import pytest

from agent_core.types.safety import ToolPin
from prototypes.wp2_15 import demo, model
from prototypes.wp2_15.integrity import reverify
from prototypes.wp2_15.model import (
    ComparisonStage,
    FrozenMapping,
    IntegratedRun,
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
RUN_REFUSAL = "unsupported value in a run: "
REWRITTEN_DIGEST = "sha256:" + "0" * 64
PUBLICATION_STAGE = frozenset(
    {"publish_verified", "_verified_json", "_publishable_body", "_report_body", "reverify"}
)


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
    except PublicationError as exc:
        return f"{type(exc).__name__}: {exc}"


def _hash_or_refusal(value: object) -> int | str:
    try:
        return hash(value)
    except TypeError as exc:
        return f"TypeError: {exc}"


def _observed(run: IntegratedRun) -> tuple[str, int | str, int, str]:
    return (repr(run), _hash_or_refusal(run), hash(run.request), _publication_outcome(run))


def _stage(run: IntegratedRun) -> ComparisonStage:
    stage = run.comparison_stage
    assert stage is not None
    return stage


def _part(stage: ComparisonStage, declared: Any) -> ComparisonStage:
    """A standalone W29 part given ``declared``, which may be of another type than
    declared (PW46-01)."""
    return dataclasses.replace(stage, declared=declared)


def _declared(part: ComparisonStage) -> Any:
    """The part's ``declared`` as a reader sees it, typed loosely for these checks."""
    return part.declared


def _refused_before_publication(make: Callable[[], object], message: str) -> None:
    called: set[str] = set()

    def profile(frame: FrameType, event: str, _arg: object) -> None:
        if event == "call" and "prototypes" in frame.f_code.co_filename:
            called.add(frame.f_code.co_name)

    previous = sys.getprofile()
    sys.setprofile(profile)
    try:
        with pytest.raises(ValueError, match=re.escape(message)) as caught:
            make()
    finally:
        sys.setprofile(previous)
    assert type(caught.value) is ValueError
    assert message in str(caught.value), str(caught.value)
    assert not called & PUBLICATION_STAGE, sorted(called & PUBLICATION_STAGE)


def _part_observed(part: ComparisonStage) -> tuple[str, int | str, str]:
    return (repr(part), _hash_or_refusal(part), repr(_declared(part)))


# ---------------------------------------------------------------- PW46-01


def test_pw46_01_a_list_the_caller_pops_does_not_change_the_part() -> None:
    """Detects MI (a list shared instead of copied). The caller keeps the list it
    gave a W29 part and empties it after the part is made; a run refuses the part."""
    run = _runs()[DONE]
    stage = _stage(run)
    given = list(stage.declared)
    assert len(given) == 2
    part = _part(stage, given)
    before = _part_observed(part)
    assert _declared(part) is not given
    given.pop()
    given.clear()
    assert len(_declared(part)) == 2
    assert _part_observed(part) == before
    _refused_before_publication(
        lambda: dataclasses.replace(run, comparison_stage=part),
        RUN_REFUSAL + "comparison_stage.declared is a list where tuple is declared",
    )


def test_pw46_01_a_dict_the_caller_clears_does_not_change_the_part() -> None:
    """Detects MI (a dict shared instead of copied). The caller keeps the dict it gave
    a W29 part and clears it after the part is made; a run refuses the part."""
    run = _runs()[DONE]
    stage = _stage(run)
    given = dict(enumerate(stage.declared))
    part = _part(stage, given)
    before = _part_observed(part)
    given.clear()
    assert len(_declared(part)) == 2
    assert _part_observed(part) == before
    _refused_before_publication(
        lambda: dataclasses.replace(run, comparison_stage=part),
        RUN_REFUSAL + "comparison_stage.declared is a dict where tuple is declared",
    )


def test_pw46_01_a_frozen_mapping_value_the_caller_reinitializes_does_not_change_the_part() -> None:
    """Detects MK (a FrozenMapping holding an unshareable value shared instead of
    rebuilt). The caller keeps the W28 declared run inside the FrozenMapping it gave
    a W29 part and re-initializes it (W28 objects are not initialized-once) after
    the part is made; a run refuses the part."""
    run = _runs()[DONE]
    stage = _stage(run)
    given = FrozenMapping(enumerate(stage.declared))
    declared_run = given[0]
    digest = declared_run.config_digest
    part = _part(stage, given)
    before = _part_observed(part)
    assert type(before[1]) is int  # hashable: FrozenMapping and the W28 objects hash
    declared_run.__init__(REWRITTEN_DIGEST, declared_run.conditions, declared_run.tool_availability)
    assert declared_run.config_digest == REWRITTEN_DIGEST
    assert _declared(part)[0].config_digest == digest
    assert _part_observed(part) == before
    _refused_before_publication(
        lambda: dataclasses.replace(run, comparison_stage=part),
        RUN_REFUSAL + "comparison_stage.declared is a FrozenMapping where tuple is declared",
    )


def test_pw46_01_a_frozen_mapping_of_shareable_values_is_kept_as_it_is() -> None:
    """The other side of the FrozenMapping branch: a mapping whose parts cannot
    change through the ordinary API is shared, not copied (W45 section 3); a run
    refuses the part."""
    run = _runs()[DONE]
    given = FrozenMapping([("declared", "SYNTHETIC: nothing")])
    part = _part(_stage(run), given)
    assert _declared(part) is given
    _refused_before_publication(
        lambda: dataclasses.replace(run, comparison_stage=part),
        RUN_REFUSAL + "comparison_stage.declared is a FrozenMapping where tuple is declared",
    )


def test_pw46_01_type_violating_containers_are_refused_when_the_run_is_made() -> None:
    """W48 (replacing the W47 record of the refusals at publication): a run given a
    list or a FrozenMapping where W24 declares a tuple is refused when it is made,
    with the same ``ValueError`` as an unknown type, and no publication function
    runs. W47 recorded ``PublicationError`` for the list and ``AttributeError`` for
    the FrozenMapping, both at publication."""
    run = _runs()[DONE]
    selection = run.selection
    assert selection is not None
    for given, kind in (
        (list(selection.decisions), "list"),
        (FrozenMapping(enumerate(selection.decisions)), "FrozenMapping"),
    ):
        changed: Any = given

        def make(changed: Any = changed) -> IntegratedRun:
            return dataclasses.replace(
                run, selection=dataclasses.replace(selection, decisions=changed)
            )

        _refused_before_publication(
            make,
            RUN_REFUSAL + f"selection.decisions is a {kind} where tuple is declared",
        )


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
