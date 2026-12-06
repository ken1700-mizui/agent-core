"""W45: the W44 findings W44-01..W44-03 in the WP2-15 prototype (PROTOTYPE).

W45-C (W44-01, W44-02): a request and a run own their state from the moment they
are made. Every field of a W29 frozen dataclass keeps the object's own copy of the
W24-W28 objects it is given (the caller's object is never kept) and hands out a new
copy on every read (the kept object is never handed out). Re-initializing an object
the caller kept, or one a reader was given, changes nothing a request, a run or a
publication holds; a publication reads the run's own state and samples nothing.

W45-D (W44-03): a W29 frozen dataclass refuses ``__setstate__`` on an existing object
and its ``__init__`` no longer exposes the generated initializer through
``__wrapped__``; restoration into a new object (copy, deepcopy, pickle,
``cls.__new__`` with ``__setstate__``) works as before.

Ordinary API only: constructors, ``__init__``, ``__setstate__``, ``inspect.unwrap``,
``dataclasses.replace``, ``copy``, ``pickle``, dictionaries, the public validator.
The switch points are placed with ``threading.Event`` and ``sys.setprofile``
(observation of a call boundary, which changes nothing that runs). No private
attribute writes, no ``object.__setattr__``, no replaced verification function.
Expected values are written by hand; every wait is bounded; nothing sleeps.
"""

from __future__ import annotations

import copy
import dataclasses
import inspect
import pickle
import sys
import threading
from collections.abc import Callable
from types import CodeType, FrameType
from typing import Any

import pytest

from agent_core.types.safety import ToolPin
from prototypes.wp2_09.model import SelectionResult, TaskInput, TaskStep
from prototypes.wp2_10.model import CriterionRef
from prototypes.wp2_12.model import ScoreResult
from prototypes.wp2_13.model import ConfigDescription, SyntheticRuntimeManifest
from prototypes.wp2_14.model import FeatureChange
from prototypes.wp2_14.runner import FeatureCase
from prototypes.wp2_15 import demo, integrity, model
from prototypes.wp2_15.integrity import reverify
from prototypes.wp2_15.model import (
    ComparisonStage,
    FrozenMapping,
    IntegratedRun,
    IntegrationRequest,
    IntegrityResult,
    PipelineStatus,
    PublicationError,
    StructuredTask,
    VerifiedPublication,
    publish_verified,
)
from prototypes.wp2_15.orchestrator import run_integrated
from prototypes.wp2_15.scenarios import base_request

WAIT = 10.0  # seconds; every wait is bounded
REINIT = "is initialized once"
DONE = "complete_successful_run"
BLOCKED = "missing_required_tools"
REJECTED = "substituted_record_rejected"
DONE_SUMMARY = ("STAGES_COMPLETED", True, "1")
# the complete successful run's published digest (unchanged since W41; written by hand)
DONE_DIGEST = "sha256:2f0f34f69b4fb0be5ef729e4ad39fef89e7050a0775f660b808ba447f67480e2"
CHANGED_GOAL = "SYNTHETIC: a different goal written after admission"
OTHER_TASK = "another-task"
SCORE_REFUSED = "the score is not the report's"
SELECTION_REFUSED = "the W24 selection"
# the W29 frozen dataclasses (the W43 inventory, unchanged)
MODEL_DATACLASSES = (
    "StructuredTask",
    "Attempt",
    "ExecutionCase",
    "ExecutionFixture",
    "GradingCase",
    "GradingFixture",
    "ComparisonSpec",
    "IntegrationRequest",
    "Finding",
    "IntegrityReason",
    "IntegrityResult",
    "CaseRun",
    "ComparisonStage",
    "WithheldArtifact",
    "IntegratedRun",
)


def _fields(obj: Any) -> dict[str, Any]:
    return {f.name: getattr(obj, f.name) for f in dataclasses.fields(obj) if f.init}


def _summary(pub: VerifiedPublication) -> tuple[str, bool, str | None]:
    report = pub.as_dict()
    scoring = report["scoring"]
    return report["status"], report["integrity"]["ok"], None if scoring is None else scoring["mean"]


def _outcome(run: IntegratedRun) -> tuple[str, bool, str | None] | str:
    try:
        return _summary(publish_verified(run))
    except PublicationError as exc:
        return f"PublicationError: {exc}"


def _fresh_runs() -> dict[str, IntegratedRun]:
    """New runs for a test that re-initializes objects: whatever is changed, only
    these objects could be reached, never other tests' runs."""
    return {name: run for name, _, run in demo.runs()}


def _instances() -> dict[str, Any]:
    runs = _fresh_runs()
    done, blocked, rejected = runs[DONE], runs[BLOCKED], runs[REJECTED]
    request = done.request
    return {
        "StructuredTask": request.task,
        "Attempt": request.execution.cases[0].attempts[0],
        "ExecutionCase": request.execution.cases[0],
        "ExecutionFixture": request.execution,
        "GradingCase": request.grading.cases[0],
        "GradingFixture": request.grading,
        "ComparisonSpec": request.comparison,
        "IntegrationRequest": request,
        "Finding": blocked.findings[0],
        "IntegrityReason": rejected.integrity.reasons[0],
        "IntegrityResult": done.integrity,
        "CaseRun": done.case_runs[0],
        "ComparisonStage": done.comparison_stage,
        "WithheldArtifact": rejected.withheld_evidence[0],
        "IntegratedRun": done,
    }


def _acquisition() -> CodeType:
    """The function through which a publication reads the run's objects: W45's
    ``_detach`` (an owned field handing out a copy of its own state), or, on the
    frozen W43 tree (red phase), the W43 publication snapshot."""
    function = getattr(model, "_detach", None) or getattr(model, "_snapshot")  # noqa: B009
    code: CodeType = function.__code__
    return code


Predicate = Callable[[FrameType], bool]


def _calls(code: CodeType) -> Predicate:
    return lambda frame: frame.f_code is code


def _reads(kind: type) -> Predicate:
    """The publication reads (acquires) an object of ``kind``."""
    code = _acquisition()
    return lambda frame: frame.f_code is code and type(frame.f_locals.get("value")) is kind


def _publish_switching(
    run: IntegratedRun, at: Predicate, switch: Callable[[], None]
) -> tuple[str, bool, str | None] | str:
    """Publish ``run`` in a thread; when a call satisfying ``at`` begins there
    (observed with ``sys.setprofile``), a second thread runs ``switch``, and the
    publication then continues (``threading.Event``, bounded)."""
    reached, switched = threading.Event(), threading.Event()
    out: list[tuple[str, bool, str | None] | str] = []
    failures: list[BaseException] = []

    def observe(frame: FrameType, event: str, arg: object) -> None:
        if event == "call" and not reached.is_set() and at(frame):
            sys.setprofile(None)
            reached.set()
            switched.wait(WAIT)

    def publisher() -> None:
        sys.setprofile(observe)
        try:
            out.append(_outcome(run))
        except BaseException as exc:  # noqa: BLE001 - asserted below
            failures.append(exc)
        finally:
            sys.setprofile(None)

    def switcher() -> None:
        try:
            if reached.wait(WAIT):
                switch()
        except BaseException as exc:  # noqa: BLE001 - asserted below
            failures.append(exc)
        finally:
            switched.set()

    t1, t2 = threading.Thread(target=publisher), threading.Thread(target=switcher)
    t2.start()
    t1.start()
    t1.join(WAIT * 2)
    t2.join(WAIT * 2)
    assert not t1.is_alive()
    assert not t2.is_alive()
    assert failures == []
    assert reached.is_set(), "the publication never reached the switch point"
    return out[0]


def _score_states(score: ScoreResult) -> tuple[dict[str, Any], dict[str, Any]]:
    valid = _fields(score)
    return valid, {**valid, "mean": "0", "lower": "0", "upper": "0"}


def _selection_states(selection: SelectionResult) -> tuple[dict[str, Any], dict[str, Any]]:
    valid = _fields(selection)
    return valid, {**valid, "task_id": OTHER_TASK}


# ---------------------------------------------------------------- W44-01: mixed state


def test_w44_01_the_exact_mixed_state_switch_publishes_only_the_runs_own_state() -> None:
    """The W44-01 procedure: state A (selection valid, score zero) set with the W24
    and W26 initializers on the objects the run hands out; publish; when the
    publication reads the score, the selection becomes invalid and the score valid
    (state B; never both valid). W43 published STAGES_COMPLETED, ok, "1" although
    the run held state A when the publication began and state B afterwards. Now
    the run never holds either state: every publication of it, before, during and
    after the switch, is the publication of its own state."""
    run = _fresh_runs()[DONE]
    selection, score = run.selection, run.score
    assert selection is not None
    assert score is not None
    sel_valid, sel_b = _selection_states(selection)
    score_valid, score_a = _score_states(score)
    assert _outcome(run) == DONE_SUMMARY

    selection.__init__(**sel_valid)  # type: ignore[misc]
    score.__init__(**score_a)  # type: ignore[misc]
    assert score.mean == "0"  # state A on the objects the caller holds
    assert run.score is not None
    assert run.score.mean == "1"  # not on the run
    before = _outcome(run)

    def to_state_b() -> None:
        selection.__init__(**sel_b)  # type: ignore[misc]
        score.__init__(**score_valid)  # type: ignore[misc]

    during = _publish_switching(run, _reads(ScoreResult), to_state_b)
    assert selection.task_id == OTHER_TASK  # the switch happened
    assert score.mean == "1"
    after = _outcome(run)
    assert before == during == after == DONE_SUMMARY
    assert run.selection is not None
    assert run.selection.task_id != OTHER_TASK
    assert publish_verified(run).as_dict()["reproducibility_digest"] == DONE_DIGEST


def _state_a_run() -> tuple[IntegratedRun, ScoreResult, dict[str, Any], dict[str, Any]]:
    """A run whose own score is state A (zero), made from a ScoreResult the caller
    keeps (``mine``): the supported way to give a run a state."""
    run = _fresh_runs()[DONE]
    assert run.score is not None
    valid, zero = _score_states(run.score)
    mine = ScoreResult(**zero)
    return dataclasses.replace(run, score=mine), mine, valid, zero


def _state_b_run() -> tuple[IntegratedRun, SelectionResult, dict[str, Any], dict[str, Any]]:
    run = _fresh_runs()[DONE]
    assert run.selection is not None
    valid, other = _selection_states(run.selection)
    mine = SelectionResult(**other)
    return dataclasses.replace(run, selection=mine), mine, valid, other


def test_each_owned_state_is_refused_alone() -> None:
    state_a = _state_a_run()[0]
    state_b = _state_b_run()[0]
    with pytest.raises(PublicationError, match=SCORE_REFUSED):
        publish_verified(state_a)
    with pytest.raises(PublicationError, match=SELECTION_REFUSED):
        publish_verified(state_b)


# the boundaries every publication reaches, a refused one included
SWITCH_POINTS: dict[str, Callable[[], Predicate]] = {
    "score acquisition": lambda: _reads(ScoreResult),
    "selection acquisition": lambda: _reads(SelectionResult),
    "verification begins": lambda: _calls(integrity.verify_integration.__code__),
    "serialization begins": lambda: _calls(model._report_body.__code__),
}
# and the final form check, which only a publication that passed verification reaches
VALID_SWITCH_POINTS: dict[str, Callable[[], Predicate]] = {
    **SWITCH_POINTS,
    "final form check": lambda: _calls(model.published_problems.__code__),
}


@pytest.mark.parametrize("point", sorted(SWITCH_POINTS))
def test_a_run_owning_state_a_stays_refused_when_the_caller_restores_its_object(
    point: str,
) -> None:
    """A -> valid: the caller's ScoreResult is restored to the valid score at each
    acquisition boundary. The run owns state A, so the publication is refused at
    every point (W43 published the restored score when the switch came before the
    snapshot copied it)."""
    state_a, mine, valid, _ = _state_a_run()
    result = _publish_switching(state_a, SWITCH_POINTS[point](), lambda: mine.__init__(**valid))  # type: ignore[misc]
    assert mine.mean == "1"  # the switch happened
    assert isinstance(result, str), result
    assert SCORE_REFUSED in result
    with pytest.raises(PublicationError, match=SCORE_REFUSED):
        publish_verified(state_a)


@pytest.mark.parametrize("point", sorted(SWITCH_POINTS))
def test_a_run_owning_state_b_stays_refused_when_the_caller_restores_its_object(
    point: str,
) -> None:
    """The reverse switch: the run owns state B (selection for another task); the
    caller's SelectionResult is restored at each boundary."""
    state_b, mine, valid, _ = _state_b_run()
    result = _publish_switching(state_b, SWITCH_POINTS[point](), lambda: mine.__init__(**valid))  # type: ignore[misc]
    assert mine.task_id != OTHER_TASK  # the switch happened
    assert isinstance(result, str), result
    assert SELECTION_REFUSED in result
    with pytest.raises(PublicationError, match=SELECTION_REFUSED):
        publish_verified(state_b)


@pytest.mark.parametrize("point", sorted(VALID_SWITCH_POINTS))
def test_a_valid_run_stays_published_when_handed_out_objects_are_invalidated(
    point: str,
) -> None:
    """valid -> A and B at each boundary, through the objects the run hands out
    (and through the caller's objects the run was made from): the publication is
    the run's own valid state."""
    run = _fresh_runs()[DONE]
    selection, score = run.selection, run.score
    assert selection is not None
    assert score is not None
    _, sel_b = _selection_states(selection)
    _, score_a = _score_states(score)

    def invalidate() -> None:
        selection.__init__(**sel_b)  # type: ignore[misc]
        score.__init__(**score_a)  # type: ignore[misc]

    assert _publish_switching(run, VALID_SWITCH_POINTS[point](), invalidate) == DONE_SUMMARY
    assert (selection.task_id, score.mean) == (OTHER_TASK, "0")  # the switch happened
    assert publish_verified(run).as_dict()["reproducibility_digest"] == DONE_DIGEST


def test_objects_given_to_a_run_do_not_reach_it_afterwards() -> None:
    """Mutation after the run is made (no concurrency): the caller's selection and
    score, given to ``dataclasses.replace``, are re-initialized afterwards."""
    run = _fresh_runs()[DONE]
    assert run.selection is not None
    assert run.score is not None
    sel_valid, sel_b = _selection_states(run.selection)
    score_valid, score_a = _score_states(run.score)
    my_selection, my_score = SelectionResult(**sel_valid), ScoreResult(**score_valid)
    rebuilt = dataclasses.replace(run, selection=my_selection, score=my_score)
    my_selection.__init__(**sel_b)  # type: ignore[misc]
    my_score.__init__(**score_a)  # type: ignore[misc]
    assert rebuilt == run
    assert publish_verified(rebuilt).as_dict()["reproducibility_digest"] == DONE_DIGEST
    assert rebuilt.selection is not my_selection
    assert rebuilt.score is not my_score


def test_concurrent_publications_while_handed_out_objects_change_give_one_text() -> None:
    run = _fresh_runs()[DONE]
    publishers = 6
    barrier = threading.Barrier(publishers + 1, timeout=WAIT)
    texts: list[str] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def publish() -> None:
        try:
            barrier.wait()
            text = publish_verified(run).report_json
            with lock:
                texts.append(text)
        except BaseException as exc:  # noqa: BLE001 - asserted below
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=publish) for _ in range(publishers)]
    for t in threads:
        t.start()
    score = run.score
    assert score is not None
    valid, zero = _score_states(score)
    barrier.wait()
    for state in (zero, valid, zero):
        score.__init__(**state)  # type: ignore[misc]
    for t in threads:
        t.join(WAIT * 3)
    assert not any(t.is_alive() for t in threads)
    assert errors == []
    assert len(texts) == publishers
    assert len(set(texts)) == 1


def test_verification_and_serialization_read_the_same_owned_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both steps receive the run itself and read the same content; every object
    a step reads is a copy the step alone holds."""
    run = _fresh_runs()[DONE]
    reads: list[tuple[str, IntegratedRun, ScoreResult | None]] = []
    original_body, original_verify = model._report_body, integrity.verify_integration

    def body(r: IntegratedRun) -> dict[str, Any]:
        reads.append(("body", r, r.score))
        return original_body(r)

    def verify(r: IntegratedRun) -> Any:
        reads.append(("verify", r, r.score))
        return original_verify(r)

    monkeypatch.setattr(model, "_report_body", body)
    monkeypatch.setattr(integrity, "verify_integration", verify)
    publish_verified(run)
    assert [r[0] for r in reads] == ["body", "verify"]
    (_, r1, s1), (_, r2, s2) = reads
    assert r1 == r2 == run
    assert s1 == s2 == run.score
    assert s1 is not s2  # each read is a new copy


def test_invalid_replacement_data_never_reuses_an_earlier_publication() -> None:
    run = _fresh_runs()[DONE]
    first = publish_verified(run)
    text, hashed = first.report_json, hash(first)
    assert run.score is not None
    _, zero = _score_states(run.score)
    replaced = dataclasses.replace(run, score=ScoreResult(**zero))
    with pytest.raises(PublicationError, match=SCORE_REFUSED):
        publish_verified(replaced)
    assert reverify(replaced).status is PipelineStatus.REJECTED
    assert (first.report_json, hash(first)) == (text, hashed)  # the earlier one is stable
    assert publish_verified(run) == first


def test_legitimate_blocked_and_rejected_runs_keep_their_status() -> None:
    runs = _fresh_runs()
    assert publish_verified(runs[BLOCKED]).status == "BLOCKED"
    assert publish_verified(runs[REJECTED]).status == "REJECTED"
    for run in runs.values():
        assert publish_verified(run) == publish_verified(copy.deepcopy(run))


# ---------------------------------------------------------------- W44-02: admission


def _own_task_input() -> TaskInput:
    return TaskInput(**_fields(base_request().task.task))


def test_w44_02_the_callers_task_input_is_not_kept_by_the_request() -> None:
    """The W44-02 procedure: a TaskInput the caller keeps, admitted through
    ``dataclasses.replace``, then re-initialized with a changed goal after
    admission. W43 kept the caller's object: the request, the run and the next
    publication (verified, ok) all carried the new goal."""
    base = base_request()
    mine = _own_task_input()
    request = dataclasses.replace(base, task=dataclasses.replace(base.task, task=mine))
    run = run_integrated(request)
    before = publish_verified(run)
    TaskInput.__init__(mine, **{**_fields(mine), "goal": CHANGED_GOAL})
    assert mine.goal == CHANGED_GOAL  # the caller's object changed
    assert request.task.task.goal != CHANGED_GOAL
    assert run.request.task.task.goal != CHANGED_GOAL
    after = publish_verified(run)
    assert after == before
    assert CHANGED_GOAL not in after.report_json
    assert after.as_dict()["reproducibility_digest"] == DONE_DIGEST
    assert request.task.task is not mine
    assert run.request.task.task is not mine


def test_a_structured_task_does_not_keep_the_callers_task_input() -> None:
    mine = _own_task_input()
    task = StructuredTask(mine, base_request().task.criteria, 2, "SYNTHETIC: a task")
    TaskInput.__init__(mine, **{**_fields(mine), "goal": CHANGED_GOAL})
    assert task.task.goal != CHANGED_GOAL


def test_nested_parts_the_caller_keeps_do_not_reach_the_request() -> None:
    """Nested container ownership: a TaskStep inside the caller's TaskInput."""
    step = TaskStep("s1", "search")
    mine = dataclasses.replace(_own_task_input(), steps=(step, TaskStep("s2", "edit")))
    base = base_request()
    request = dataclasses.replace(base, task=dataclasses.replace(base.task, task=mine))
    TaskStep.__init__(step, "s1", "edit")
    assert request.task.task.steps[0].capability == "search"
    assert request == base


def _replace_criterion(request: IntegrationRequest, mine: CriterionRef) -> IntegrationRequest:
    criteria = (mine, *request.task.criteria[1:])
    return dataclasses.replace(request, task=dataclasses.replace(request.task, criteria=criteria))


def _replace_comparison(request: IntegrationRequest, **parts: Any) -> IntegrationRequest:
    assert request.comparison is not None
    return dataclasses.replace(request, comparison=dataclasses.replace(request.comparison, **parts))


def _descendant_cases() -> list[tuple[str, Callable[[IntegrationRequest], Any], Any]]:
    """(name, make the caller's own copy of the part, admit it) for every caller-
    owned W24-W28 part of a request the ownership inventory lists."""
    base = base_request()
    assert base.comparison is not None
    return [
        ("criterion", lambda r: CriterionRef(**_fields(r.task.criteria[0])), _replace_criterion),
        (
            "config",
            lambda r: ConfigDescription(**_fields(r.config)),
            lambda r, m: dataclasses.replace(r, config=m),
        ),
        (
            "runtime",
            lambda r: SyntheticRuntimeManifest(**_fields(r.runtime)),
            lambda r, m: dataclasses.replace(r, runtime=m),
        ),
        (
            "comparison feature",
            lambda r: FeatureChange(**_fields(r.comparison.feature)),  # type: ignore[union-attr]
            lambda r, m: _replace_comparison(r, feature=m),
        ),
        (
            "comparison population",
            lambda r: FeatureCase(**_fields(r.comparison.population[0])),  # type: ignore[union-attr]
            lambda r, m: _replace_comparison(r, population=(m, *r.comparison.population[1:])),
        ),
        (
            "comparison candidate",
            lambda r: ConfigDescription(
                **{**_fields(r.config), "config_key": "agent_core_candidate"}
            ),
            lambda r, m: _replace_comparison(r, candidate=m),
        ),
    ]


DESCENDANTS = {name: (make, admit) for name, make, admit in _descendant_cases()}
REWRITES: dict[str, dict[str, Any]] = {
    "criterion": {"target": "another-target"},
    "config": {"label": "SYNTHETIC rewritten after admission"},
    "runtime": {"label": "SYNTHETIC rewritten after admission"},
    "comparison feature": {"ref": "context:rewritten@0.0.0"},
    "comparison population": {"case_id": "rewritten"},
    "comparison candidate": {"label": "SYNTHETIC rewritten after admission"},
}


@pytest.mark.parametrize("name", sorted(DESCENDANTS))
def test_caller_owned_descendants_do_not_reach_the_request_run_or_publication(name: str) -> None:
    make, admit = DESCENDANTS[name]
    base = base_request()
    mine = make(base)
    request = admit(base, mine)
    run = run_integrated(request)
    snapshot_request, before = copy.deepcopy(request), _outcome(run)
    type(mine).__init__(mine, **{**_fields(mine), **REWRITES[name]})
    assert all(getattr(mine, k) == v for k, v in REWRITES[name].items())  # it changed
    assert request == snapshot_request
    assert run.request == snapshot_request
    assert _outcome(run) == before


@pytest.mark.parametrize("name", sorted(DESCENDANTS))
def test_handed_out_descendants_do_not_reach_the_request(name: str) -> None:
    """The objects a request hands out are new copies; re-initializing one changes
    neither the request nor its hash nor its dictionary-key membership."""
    make, admit = DESCENDANTS[name]
    base = base_request()
    request = run_integrated(admit(base, make(base))).request
    comparison = request.comparison
    assert comparison is not None
    reads: dict[str, Callable[[], Any]] = {
        "criterion": lambda: request.task.criteria[0],
        "config": lambda: request.config,
        "runtime": lambda: request.runtime,
        "comparison feature": lambda: comparison.feature,
        "comparison population": lambda: comparison.population[0],
        "comparison candidate": lambda: comparison.candidate,
    }
    view = reads[name]()
    assert view == reads[name]()
    hashed, table, before = hash(request), {request: "kept"}, copy.deepcopy(request)
    type(view).__init__(view, **{**_fields(view), **REWRITES[name]})
    assert request == before
    assert hash(request) == hashed
    assert table[request] == "kept"
    assert view is not reads[name]()


def test_handed_out_task_input_does_not_reach_the_request() -> None:
    run = _fresh_runs()[DONE]
    view = run.request.task.task
    TaskInput.__init__(view, **{**_fields(view), "goal": CHANGED_GOAL})
    assert run.request.task.task.goal != CHANGED_GOAL
    assert publish_verified(run).as_dict()["reproducibility_digest"] == DONE_DIGEST
    assert view is not run.request.task.task


def test_handed_out_pydantic_models_do_not_reach_the_run() -> None:
    """A frozen production model inside the run (the W24 selection's ToolPin):
    pydantic's ``__init__`` and ``__setstate__`` rewrite the copy handed out."""
    run = _fresh_runs()[DONE]
    assert run.selection is not None
    selected = run.selection.decisions[0].selected
    assert selected is not None
    pin = selected.pin
    assert type(pin) is ToolPin
    original = pin.model_dump()
    rewritten = {**original, "version": "9.9.9"}
    pin.__init__(**rewritten)  # type: ignore[misc]
    assert pin.version == "9.9.9"
    other = ToolPin(**original)
    other.__setstate__(ToolPin(**rewritten).__getstate__())
    assert other.version == "9.9.9"
    fresh = run.selection.decisions[0].selected
    assert fresh is not None
    assert fresh.pin.model_dump() == original
    assert publish_verified(run).as_dict()["reproducibility_digest"] == DONE_DIGEST


def test_legitimate_construction_and_replacement() -> None:
    base = base_request()
    renamed = dataclasses.replace(base, scenario_id="another")
    assert renamed.scenario_id == "another"
    assert base.scenario_id == DONE
    assert renamed.task == base.task
    assert renamed.config == base.config
    other_goal = dataclasses.replace(base.task.task, goal="SYNTHETIC: another goal")
    changed = dataclasses.replace(base, task=dataclasses.replace(base.task, task=other_goal))
    assert changed.task.task.goal == "SYNTHETIC: another goal"
    assert base.task.task.goal != "SYNTHETIC: another goal"
    assert dataclasses.replace(base) == base
    run = run_integrated(base)
    assert dataclasses.replace(run) == run
    assert publish_verified(dataclasses.replace(run)) == publish_verified(run)


def test_a_view_is_the_readers_own_object() -> None:
    """A reader may change the copy it was given (a supported operation on its own
    object); only that copy changes."""
    run = _fresh_runs()[DONE]
    first, second = run.score, run.score
    assert first is not None
    assert second is not None
    assert first == second
    _, zero = _score_states(first)
    first.__init__(**zero)  # type: ignore[misc]
    assert first.mean == "0"
    assert second.mean == "1"
    assert run.score is not None
    assert run.score.mean == "1"
    assert first is not second


def test_a_run_refuses_a_value_no_owner_copies() -> None:
    """A part of an unsupported type would stay reachable by whoever made it: a run
    holding one is refused."""
    run = _fresh_runs()[DONE]
    stage = run.comparison_stage
    assert stage is not None
    odd = ComparisonStage(
        stage.candidate_digest,
        stage.build_reasons,
        (bytearray(b"x"),),  # type: ignore[arg-type]  # W48: declared names DeclaredRun
        stage.records,
    )
    with pytest.raises(ValueError, match=r"unsupported value in a run: comparison_stage\.declared"):
        dataclasses.replace(run, comparison_stage=odd)


# ---------------------------------------------------------------- W44-03: restoration


def test_w44_03_an_existing_integrity_result_refuses_restoration() -> None:
    """The W44-03 procedure: the state of a valid rejected IntegrityResult applied
    to an existing successful one with its exposed ``__setstate__``. W43 replaced its
    content: aliases saw it, its hash changed and dictionary lookups failed."""
    runs = _fresh_runs()
    good, bad = runs[DONE].integrity, runs[REJECTED].integrity
    assert good.ok
    assert not bad.ok
    alias, hashed, table = good, hash(good), {good: "ok"}
    with pytest.raises(TypeError, match=REINIT):
        good.__setstate__(bad.__getstate__())  # type: ignore[attr-defined]
    assert good.ok
    assert alias is good
    assert hash(good) == hashed
    assert table[good] == "ok"
    assert table[IntegrityResult(())] == "ok"
    assert publish_verified(runs[DONE]).as_dict()["reproducibility_digest"] == DONE_DIGEST


def test_w44_03_the_unwrapped_initializer_is_guarded() -> None:
    """W43 exposed the generated initializer through ``__wrapped__``; ``inspect.unwrap``
    now returns the guarded ``__init__`` itself."""
    runs = _fresh_runs()
    good, bad = runs[DONE].integrity, runs[REJECTED].integrity
    hashed, table = hash(good), {good: "ok"}
    unwrapped = inspect.unwrap(IntegrityResult.__init__)
    with pytest.raises(TypeError, match=REINIT):
        unwrapped(good, bad.reasons)
    assert good.ok
    assert hash(good) == hashed
    assert table[good] == "ok"
    assert unwrapped is IntegrityResult.__init__


@pytest.mark.parametrize("name", MODEL_DATACLASSES)
def test_every_model_dataclass_refuses_restoration_into_an_existing_object(name: str) -> None:
    obj = _instances()[name]
    state = obj.__getstate__()
    alias, before, hashed = obj, repr(obj), hash(obj)
    table = {obj: name}
    with pytest.raises(TypeError, match=REINIT):
        obj.__setstate__(state)
    assert repr(alias) == before
    assert hash(obj) == hashed
    assert table[obj] == name


@pytest.mark.parametrize("name", MODEL_DATACLASSES)
def test_every_model_dataclass_guards_its_unwrapped_initializer(name: str) -> None:
    obj = _instances()[name]
    kind = type(obj)
    before = repr(obj)
    with pytest.raises(TypeError, match=REINIT):
        inspect.unwrap(kind.__init__)(obj, **_fields(obj))
    assert repr(obj) == before
    assert inspect.unwrap(kind.__init__) is kind.__init__


@pytest.mark.parametrize("name", MODEL_DATACLASSES)
def test_restoration_into_new_objects_still_works(name: str) -> None:
    obj = _instances()[name]
    kind = type(obj)
    fresh = object.__new__(kind)  # the same as kind.__new__(kind): no __new__ is defined
    fresh.__setstate__(obj.__getstate__())
    made = (
        copy.copy(obj),
        copy.deepcopy(obj),
        pickle.loads(pickle.dumps(obj)),  # noqa: S301 - our own bytes
        fresh,
    )
    for other in made:
        assert type(other) is kind
        assert other == obj
        assert hash(other) == hash(obj)
        with pytest.raises(TypeError, match=REINIT):
            other.__setstate__(obj.__getstate__())


def test_the_other_owned_types_expose_no_restoration_method() -> None:
    """The owned policy, mapping and publication are rebuilt by ``__reduce__`` (or
    not at all): none has a method that restores state into an existing object."""
    for kind in (model.OwnedScoringPolicy, FrozenMapping, VerifiedPublication):
        assert not hasattr(kind, "__setstate__")
    policy = _fresh_runs()[DONE].request.scoring_policy
    for other in (copy.copy(policy), copy.deepcopy(policy), pickle.loads(pickle.dumps(policy))):  # noqa: S301
        assert type(other) is model.OwnedScoringPolicy
        assert other == policy
        assert hash(other) == hash(policy)


def test_a_restored_run_owns_its_state() -> None:
    """A run restored into a new object (copy, pickle) holds its own copies too."""
    run = _fresh_runs()[DONE]
    for other in (copy.copy(run), copy.deepcopy(run), pickle.loads(pickle.dumps(run))):  # noqa: S301
        view = other.score
        assert view is not None
        _, zero = _score_states(view)
        view.__init__(**zero)  # type: ignore[misc]
        assert other.score is not None
        assert other.score.mean == "1"
        assert publish_verified(other).as_dict()["reproducibility_digest"] == DONE_DIGEST
