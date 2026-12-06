"""W48: a run and a request refuse a container of another type than declared (PROTOTYPE).

Decision (W47 review, section 3.3; the design owner's decision for W48): a
container whose type differs from the declared type of its field (a list, a
dict, a FrozenMapping or a frozenset where a tuple is declared, a tuple where a
frozenset is declared, any container where a W28 ``DeclaredRun`` is declared) is
refused when the run or the request is made, with the same kind of exception as
the W45 refusal of an unknown type (``ValueError``, "unsupported value in a
run: ..."). Such a run never exists, so the publication stage is never reached.

The W45 copy promise is unchanged: a W29 part on its own still keeps its own copy
of what it is given (W47, adapted); only the owners (the run and the request)
refuse what does not conform. Inputs of the declared types are admitted as
before.

Ordinary API only: constructors, ``dataclasses.replace``, the public publication
functions. The publication stage is observed with ``sys.setprofile`` (a call
boundary observation that changes nothing that runs). Expected values are written
by hand. Nothing sleeps.
"""

from __future__ import annotations

import dataclasses
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from types import FrameType
from typing import Any

import pytest

from prototypes.wp2_15 import demo
from prototypes.wp2_15.integrity import reverify
from prototypes.wp2_15.model import (
    ComparisonStage,
    FrozenMapping,
    IntegratedRun,
    IntegrationRequest,
    publish_verified,
)
from prototypes.wp2_15.orchestrator import run_integrated

DONE = "complete_successful_run"
RUN_REFUSAL = "unsupported value in a run: "
REQUEST_REFUSAL = "unsupported value in a request: "
# the publication stage: building, verifying and serializing a report
PUBLICATION_STAGE = frozenset(
    {"publish_verified", "_verified_json", "_publishable_body", "_report_body", "reverify"}
)
# the complete successful run's published digest (unchanged since W41; written by hand)
DONE_DIGEST = "sha256:2f0f34f69b4fb0be5ef729e4ad39fef89e7050a0775f660b808ba447f67480e2"


def _loose(value: object) -> Any:
    """A value of another type than its field declares (the point of these tests)."""
    return value


def _runs() -> dict[str, IntegratedRun]:
    return {name: run for name, _, run in demo.runs()}


def _with_selection(run: IntegratedRun, **parts: Any) -> IntegratedRun:
    selection = run.selection
    assert selection is not None
    return dataclasses.replace(run, selection=dataclasses.replace(selection, **parts))


@contextmanager
def _observed_calls() -> Iterator[set[str]]:
    """The names of the prototype functions called inside the block."""
    names: set[str] = set()

    def profile(frame: FrameType, event: str, _arg: object) -> None:
        if event == "call" and "prototypes" in frame.f_code.co_filename:
            names.add(frame.f_code.co_name)

    previous = sys.getprofile()
    sys.setprofile(profile)
    try:
        yield names
    finally:
        sys.setprofile(previous)


def _refused_before_publication(make: Callable[[], object], message: str) -> None:
    with _observed_calls() as called, pytest.raises(ValueError, match=re.escape(message)) as caught:
        make()
    assert type(caught.value) is ValueError
    assert message in str(caught.value), str(caught.value)
    assert not called & PUBLICATION_STAGE, sorted(called & PUBLICATION_STAGE)


# ---------------------------------------------------------------- the run refuses


def test_a_run_refuses_a_list_where_a_tuple_is_declared() -> None:
    run = _runs()[DONE]
    selection = run.selection
    assert selection is not None
    _refused_before_publication(
        lambda: _with_selection(run, decisions=list(selection.decisions)),
        RUN_REFUSAL + "selection.decisions is a list where tuple is declared",
    )


def test_a_run_refuses_a_frozen_mapping_where_a_tuple_is_declared() -> None:
    run = _runs()[DONE]
    selection = run.selection
    assert selection is not None
    _refused_before_publication(
        lambda: _with_selection(run, decisions=FrozenMapping(enumerate(selection.decisions))),
        RUN_REFUSAL + "selection.decisions is a FrozenMapping where tuple is declared",
    )


def test_a_run_refuses_a_dict_where_a_tuple_is_declared() -> None:
    run = _runs()[DONE]
    selection = run.selection
    assert selection is not None
    screening = {screen.tool: screen for screen in selection.screening}
    _refused_before_publication(
        lambda: _with_selection(run, screening=screening),
        RUN_REFUSAL + "selection.screening is a dict where tuple is declared",
    )


def test_a_run_refuses_a_frozenset_where_a_tuple_is_declared() -> None:
    run = _runs()[DONE]
    _refused_before_publication(
        lambda: _with_selection(run, unmet=frozenset({"SYNTHETIC: unmet"})),
        RUN_REFUSAL + "selection.unmet is a frozenset where tuple is declared",
    )


def test_a_run_refuses_a_wrong_container_further_down() -> None:
    run = _runs()[DONE]
    selection = run.selection
    assert selection is not None
    first = selection.decisions[0]
    changed = dataclasses.replace(first, rejected=_loose(list(first.rejected)))
    _refused_before_publication(
        lambda: _with_selection(run, decisions=(changed, *selection.decisions[1:])),
        RUN_REFUSAL + "selection.decisions[0].rejected is a list where tuple is declared",
    )


def test_a_run_refuses_a_tuple_where_a_frozenset_is_declared() -> None:
    run = _runs()[DONE]
    stage = run.comparison_stage
    assert stage is not None
    base = stage.declared[0]
    changed = dataclasses.replace(
        base, tool_availability=_loose(tuple(sorted(base.tool_availability)))
    )
    odd = ComparisonStage(
        stage.candidate_digest, stage.build_reasons, (changed, *stage.declared[1:]), stage.records
    )
    _refused_before_publication(
        lambda: dataclasses.replace(run, comparison_stage=odd),
        RUN_REFUSAL
        + "comparison_stage.declared[0].tool_availability is a tuple where frozenset is declared",
    )


def test_a_run_refuses_a_container_where_a_declared_run_is_declared() -> None:
    """``ComparisonStage.declared`` names the W28 ``DeclaredRun`` (W48: it was
    ``tuple[Any, ...]``, which admitted any container as an element)."""
    run = _runs()[DONE]
    stage = run.comparison_stage
    assert stage is not None
    odd = ComparisonStage(
        stage.candidate_digest,
        stage.build_reasons,
        (_loose(list(dataclasses.astuple(stage.declared[0]))), *stage.declared[1:]),
        stage.records,
    )
    _refused_before_publication(
        lambda: dataclasses.replace(run, comparison_stage=odd),
        RUN_REFUSAL + "comparison_stage.declared[0] is a list where DeclaredRun is declared",
    )


def test_the_refusal_is_the_same_kind_as_the_unknown_type_refusal() -> None:
    run = _runs()[DONE]
    stage = run.comparison_stage
    assert stage is not None
    selection = run.selection
    assert selection is not None
    odd = ComparisonStage(
        stage.candidate_digest, stage.build_reasons, _loose((bytearray(b"x"),)), stage.records
    )
    with pytest.raises(ValueError, match=re.escape(RUN_REFUSAL)) as unknown:
        dataclasses.replace(run, comparison_stage=odd)
    with pytest.raises(ValueError, match=re.escape(RUN_REFUSAL)) as wrong:
        _with_selection(run, decisions=list(selection.decisions))
    assert type(unknown.value) is type(wrong.value) is ValueError
    assert str(unknown.value).startswith(RUN_REFUSAL)
    assert str(wrong.value).startswith(RUN_REFUSAL)


# ---------------------------------------------------------------- the request refuses


def test_a_request_refuses_a_frozenset_where_a_tuple_is_declared() -> None:
    request = demo.requests()[0][2]
    with pytest.raises(ValueError, match=re.escape(REQUEST_REFUSAL)) as caught:
        dataclasses.replace(request, case_ids=_loose(frozenset(request.case_ids)))
    assert type(caught.value) is ValueError
    assert REQUEST_REFUSAL + "case_ids is a frozenset where tuple is declared" in str(caught.value)


def test_a_request_refuses_a_wrong_container_inside_its_parts() -> None:
    request = demo.requests()[0][2]
    task = dataclasses.replace(request.task, criteria=_loose(frozenset(request.task.criteria)))
    runtime = dataclasses.replace(
        request.runtime, mechanisms=_loose(tuple(request.runtime.mechanisms))
    )
    for change, message in (
        ({"task": task}, "task.criteria is a frozenset where tuple is declared"),
        ({"runtime": runtime}, "runtime.mechanisms is a tuple where frozenset is declared"),
    ):
        with pytest.raises(ValueError, match=re.escape(REQUEST_REFUSAL)) as caught:
            dataclasses.replace(request, **change)
        assert type(caught.value) is ValueError
        assert REQUEST_REFUSAL + message in str(caught.value)


def test_a_request_keeps_refusing_mutable_containers_as_before() -> None:
    """The W39 input contract comes first and is unchanged: a list or a dict in a
    request is refused with ``TypeError`` before the W48 check."""
    request = demo.requests()[0][2]
    with pytest.raises(TypeError, match=r"case_ids is a list"):
        dataclasses.replace(request, case_ids=_loose(list(request.case_ids)))


# ---------------------------------------------------------------- admitted as before


def test_inputs_of_the_declared_types_are_admitted_as_before() -> None:
    for name, _, request in demo.requests():
        assert dataclasses.replace(request) == request, name
        assert type(dataclasses.replace(request)) is IntegrationRequest
    for name, run in _runs().items():
        again = dataclasses.replace(run)
        assert again == run, name
        assert publish_verified(again) == publish_verified(run), name
    run = run_integrated(demo.requests()[0][2])
    assert publish_verified(run).as_dict()["reproducibility_digest"] == DONE_DIGEST
    assert reverify(run).integrity.ok


def test_mappings_where_a_mapping_is_declared_are_admitted() -> None:
    request = demo.requests()[0][2]
    availability = dict(request.availability.items())
    again = dataclasses.replace(request, availability=availability)
    assert type(again.availability) is FrozenMapping
    assert again.availability == request.availability
    assert again == request
