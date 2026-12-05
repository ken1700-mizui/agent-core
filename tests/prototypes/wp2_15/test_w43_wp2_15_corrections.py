"""W43: the W42 findings W42-01..W42-04 in the WP2-15 prototype (PROTOTYPE).

W43-B (W42-01, W42-02): an immutable object is given its content once, when it is
made. ``FrozenMapping`` and ``VerifiedPublication`` write their content in
``__new__``; a repeated ``__init__`` call is refused with ``TypeError`` and changes
nothing (content, aliases, equality, hash, dictionary-key membership). Every
frozen dataclass of ``model`` refuses a repeated ``__init__`` the same way. A
publication verifies and serializes one private snapshot of the run, so objects
the prototype does not own (the W24-W28 dataclasses inside a run) cannot be
switched between the two steps.

W43-C (W42-03, W42-04): a published registration record carries
``formal_use_allowed`` as an exact boolean; ``demo.build`` takes no publication
from outside and every displayed scenario is derived from its own run.

Ordinary API only: constructors, ``__init__``, ``copy``, ``pickle``, dictionaries,
the public validator, the demo. The W42-01 switch is placed with
``threading.Event`` and ``sys.setprofile`` (observation of the call boundary, which
changes nothing that runs). No private attribute writes, no ``object.__setattr__``,
no replaced verification function. Expected values are written by hand; every
wait is bounded; nothing sleeps.
"""

from __future__ import annotations

import copy
import dataclasses
import inspect
import json
import pickle
import sys
import threading
from collections.abc import Callable, Mapping
from fractions import Fraction
from types import FrameType
from typing import Any

import pytest

from agent_core.types.evaluation import TaskOutcome
from prototypes.wp2_09.model import Availability
from prototypes.wp2_12 import scoring as w26_scoring
from prototypes.wp2_12.model import ScoringPolicy
from prototypes.wp2_15 import demo, integrity, model
from prototypes.wp2_15.model import (
    FrozenMapping,
    IntegratedRun,
    PublicationError,
    VerifiedPublication,
    publish_verified,
    published_problems,
)
from prototypes.wp2_15.orchestrator import run_integrated
from prototypes.wp2_15.render import render_text, render_verified
from prototypes.wp2_15.scenarios import POLICY, base_request

WAIT = 10.0  # seconds; every wait is bounded
REINIT = "is initialized once"
DONE_DIGEST = "sha256:2f0f34f69b4fb0be5ef729e4ad39fef89e7050a0775f660b808ba447f67480e2"
RUNS = {name: run for name, _, run in demo.runs()}
DESCRIPTIONS = {name: description for name, description, _ in demo.runs()}
DONE = "complete_successful_run"
BLOCKED = "missing_required_tools"
REJECTED = "substituted_record_rejected"
EDIT = "edit@1.0.0"
# the frozen dataclasses of model (W43-B inventory, written by hand)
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


def _summary(pub: VerifiedPublication) -> tuple[str, bool, str | None]:
    report = pub.as_dict()
    scoring = report["scoring"]
    return report["status"], report["integrity"]["ok"], None if scoring is None else scoring["mean"]


def _fields(obj: Any) -> dict[str, Any]:
    return {f.name: getattr(obj, f.name) for f in dataclasses.fields(obj) if f.init}


def _bounded_threads(work: Callable[[], None], count: int) -> list[BaseException]:
    errors: list[BaseException] = []
    lock = threading.Lock()

    def wrapped() -> None:
        try:
            work()
        except BaseException as exc:  # noqa: BLE001 - recorded and asserted by the caller
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=wrapped) for _ in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT)
    assert not any(t.is_alive() for t in threads)
    return errors


def _switched(
    run: IntegratedRun,
    set_a: Callable[[], None],
    set_b: Callable[[], None],
    boundary: Any,
) -> VerifiedPublication | BaseException:
    """State A, then publish in a second thread; when that thread enters
    ``boundary`` (observed with ``sys.setprofile``), a third thread switches to
    state B, and the publication continues (``threading.Event``, bounded)."""
    set_a()
    reached, switched = threading.Event(), threading.Event()
    out: list[VerifiedPublication | BaseException] = []

    def observe(frame: FrameType, event: str, arg: object) -> None:
        if event == "call" and frame.f_code is boundary and not reached.is_set():
            sys.setprofile(None)
            reached.set()
            assert switched.wait(WAIT)

    def publisher() -> None:
        sys.setprofile(observe)
        try:
            out.append(publish_verified(run))
        except BaseException as exc:  # noqa: BLE001 - returned to the test
            out.append(exc)
        finally:
            sys.setprofile(None)

    def switcher() -> None:
        assert reached.wait(WAIT)
        set_b()
        switched.set()

    t1, t2 = threading.Thread(target=publisher), threading.Thread(target=switcher)
    t2.start()
    t1.start()
    t1.join(WAIT)
    t2.join(WAIT)
    assert not t1.is_alive()
    assert not t2.is_alive()
    assert reached.is_set(), "the publication never reached the boundary"
    return out[0]


# ---------------------------------------------------------------- W42-01: FrozenMapping


def _admitted() -> tuple[IntegratedRun, FrozenMapping, FrozenMapping]:
    run = run_integrated(base_request())
    availability = run.request.availability
    points = run.request.scoring_policy.outcome_points
    assert type(availability) is FrozenMapping
    assert type(points) is FrozenMapping
    return run, availability, points


def _state_a(points: Mapping[Any, Any]) -> tuple[tuple[Any, Any], ...]:
    """Scoring inconsistent: SUCCESS is worth 1/2 instead of 1."""
    return tuple((k, Fraction(1, 2) if k is TaskOutcome.SUCCESS else v) for k, v in points.items())


def _state_b(availability: Mapping[Any, Any]) -> tuple[tuple[Any, Any], ...]:
    """The edit tool unavailable."""
    return tuple((k, Availability.UNAVAILABLE if k == EDIT else v) for k, v in availability.items())


def test_w42_01_an_admitted_mapping_refuses_a_repeated_init() -> None:
    run, availability, points = _admitted()
    avail_items, point_items = tuple(availability.items()), tuple(points.items())
    avail_hash, points_hash = hash(availability), hash(points)
    with pytest.raises(TypeError, match=REINIT):
        availability.__init__(_state_b(availability))  # type: ignore[misc]
    with pytest.raises(TypeError, match=REINIT):
        points.__init__(_state_a(points))  # type: ignore[misc]
    assert tuple(availability.items()) == avail_items
    assert tuple(points.items()) == point_items
    assert availability[EDIT] is Availability.AVAILABLE
    assert points[TaskOutcome.SUCCESS] == Fraction(1)
    assert (hash(availability), hash(points)) == (avail_hash, points_hash)
    assert publish_verified(run).as_dict()["reproducibility_digest"] == DONE_DIGEST


def test_w42_01_each_isolated_state_is_refused_where_it_can_be_built() -> None:
    """The two W42-01 states, built the supported way (new admitted requests): each
    is refused at publication when the stored run does not match it."""
    run = run_integrated(base_request())
    a_policy = dataclasses.replace(
        run.request.scoring_policy,
        outcome_points=dict(_state_a(run.request.scoring_policy.outcome_points)),
    )
    state_a = dataclasses.replace(
        run, request=dataclasses.replace(run.request, scoring_policy=a_policy)
    )
    state_b = dataclasses.replace(
        run,
        request=dataclasses.replace(
            run.request, availability=dict(_state_b(run.request.availability))
        ),
    )
    with pytest.raises(PublicationError, match="the score is not the report's"):
        publish_verified(state_a)
    with pytest.raises(PublicationError, match=r"not the one the request gives \(BLOCKED\)"):
        publish_verified(state_b)


def test_w42_01_the_exact_two_state_switch_cannot_be_set_up() -> None:
    """The W42-01 sequence: state A, publish, switch to state B when verification
    begins the score read. W41 published STAGES_COMPLETED, ok=True, score "1"; now
    state A cannot be entered, so nothing is published from a mixed state."""
    run, availability, points = _admitted()
    original = (tuple(availability.items()), tuple(points.items()))
    a_points, b_avail = _state_a(points), _state_b(availability)

    def set_a() -> None:
        points.__init__(a_points)  # type: ignore[misc]

    def set_b() -> None:
        availability.__init__(b_avail)  # type: ignore[misc]
        points.__init__(original[1])  # type: ignore[misc]

    with pytest.raises(TypeError, match=REINIT):
        _switched(run, set_a, set_b, w26_scoring.score.__code__)
    assert (tuple(availability.items()), tuple(points.items())) == original
    assert _summary(publish_verified(run)) == ("STAGES_COMPLETED", True, "1")


def test_w42_01_adjacent_w26_objects_cannot_switch_between_serialization_and_verification() -> None:
    """The same defect class through an object the prototype does not own: the
    run's W26 ScoreResult (a frozen dataclass of W26) re-initialized to score "0"
    (state A, refused alone), then restored when verification begins. W41
    serialized state A and verified the restored state (ok=True, score "0"); the
    publication now verifies and serializes one snapshot taken first.

    W45 adaptation (W45-C requirement 2; recorded in the W45 review document): the
    object ``run.score`` returns is a copy, so re-initializing it no longer changes
    the run. State A is built as a run whose own score is rewritten; the caller's
    rewritten object is then restored when verification begins (the same switch)."""
    run = run_integrated(base_request())
    score = run.score
    assert score is not None
    original = _fields(score)
    rewritten = {**original, "mean": "0", "lower": "0", "upper": "0"}

    score.__init__(**rewritten)  # type: ignore[misc]
    assert run.score is not None
    assert run.score.mean == "1"  # W45: a copy was rewritten
    assert _summary(publish_verified(run)) == ("STAGES_COMPLETED", True, "1")
    mine = dataclasses.replace(score)  # the caller's own ScoreResult, in state A
    state_a = dataclasses.replace(run, score=mine)
    with pytest.raises(PublicationError, match="the score is not the report's"):
        publish_verified(state_a)

    result = _switched(
        state_a,
        lambda: mine.__init__(**rewritten),  # type: ignore[misc]
        lambda: mine.__init__(**original),  # type: ignore[misc]
        integrity.verify_integration.__code__,
    )
    assert isinstance(result, PublicationError), result
    assert "the score is not the report's" in str(result)
    assert mine.mean == "1"  # the switch happened; the run kept its own state A
    assert _summary(publish_verified(run)) == ("STAGES_COMPLETED", True, "1")


def test_w42_01_the_requests_own_scoring_policy_refuses_a_repeated_init() -> None:
    """The request's scoring policy is its own copy (``OwnedScoringPolicy``, a W26
    ScoringPolicy that refuses a repeated ``__init__``): the W42-01 scoring state
    cannot be entered through the policy either. The caller's W26 policy is never
    read after admission."""
    run = run_integrated(base_request())
    policy = run.request.scoring_policy
    assert type(policy) is model.OwnedScoringPolicy
    assert isinstance(policy, ScoringPolicy)
    original = _fields(policy)
    before, digest = repr(policy), policy.digest()
    with pytest.raises(TypeError, match=REINIT):
        policy.__init__(**{**original, "outcome_points": dict(_state_a(policy.outcome_points))})  # type: ignore[misc]
    assert (repr(policy), policy.digest()) == (before, digest)
    assert policy.outcome_points[TaskOutcome.SUCCESS] == Fraction(1)
    assert policy.digest() == POLICY.digest()  # the same W26 policy in every other respect
    assert _summary(publish_verified(run)) == ("STAGES_COMPLETED", True, "1")


def test_the_owned_policy_cannot_be_rewritten_through_the_w26_initializer() -> None:
    """Calling the W26 ``ScoringPolicy.__init__`` (or ``__post_init__``) directly on
    the request's policy bypasses its own ``__init__``; it fails at its first write
    (read-only fields) and nothing changes."""
    run = run_integrated(base_request())
    policy = run.request.scoring_policy
    original = _fields(policy)
    before, digest = repr(policy), policy.digest()
    a_state = {**original, "outcome_points": dict(_state_a(policy.outcome_points))}
    with pytest.raises(AttributeError, match="has no setter"):
        ScoringPolicy.__init__(policy, **a_state)
    with pytest.raises(AttributeError, match="has no setter"):
        ScoringPolicy.__post_init__(policy)
    assert (repr(policy), policy.digest()) == (before, digest)
    assert policy.outcome_points[TaskOutcome.SUCCESS] == Fraction(1)
    assert _summary(publish_verified(run)) == ("STAGES_COMPLETED", True, "1")


def test_the_owned_policy_copies_and_replacements() -> None:
    policy = run_integrated(base_request()).request.scoring_policy
    for other in (copy.copy(policy), copy.deepcopy(policy), pickle.loads(pickle.dumps(policy))):  # noqa: S301 - our own bytes
        assert type(other) is model.OwnedScoringPolicy
        assert other == policy
        assert hash(other) == hash(policy)
        with pytest.raises(TypeError, match=REINIT):
            other.__init__(**_fields(policy))  # type: ignore[misc]
    renamed = dataclasses.replace(policy, policy_id="another-synthetic-policy")
    assert type(renamed) is model.OwnedScoringPolicy
    assert renamed.policy_id == "another-synthetic-policy"
    assert policy.policy_id == POLICY.policy_id
    with pytest.raises(ValueError, match="SYNTHETIC"):
        dataclasses.replace(policy, label="not synthetic")


def test_frozen_mapping_copies_keep_their_content_and_refuse_init() -> None:
    _, availability, _ = _admitted()
    items = tuple(availability.items())
    for other in (
        copy.copy(availability),
        copy.deepcopy(availability),
        pickle.loads(pickle.dumps(availability)),  # noqa: S301 - our own bytes
    ):
        assert type(other) is FrozenMapping
        assert other == availability
        assert hash(other) == hash(availability)
        with pytest.raises(TypeError, match=REINIT):
            other.__init__(_state_b(availability))  # type: ignore[misc]
        assert tuple(other.items()) == items
    assert tuple(availability.items()) == items


def test_frozen_mapping_refuses_init_with_its_own_content_too() -> None:
    mapping = FrozenMapping((("a", 1), ("b", 2)))
    with pytest.raises(TypeError, match=REINIT):
        mapping.__init__((("a", 1), ("b", 2)))  # type: ignore[misc]
    assert dict(mapping.items()) == {"a": 1, "b": 2}


def test_frozen_mapping_failed_reinit_leaves_it_unchanged() -> None:
    mapping = FrozenMapping((("a", 1),))
    for bad in ((("x", 1), ("x", 2)), (("y", 3),), ()):
        with pytest.raises(TypeError, match=REINIT):
            mapping.__init__(bad)  # type: ignore[misc]
    assert dict(mapping.items()) == {"a": 1}
    with pytest.raises(ValueError, match="distinct keys"):
        FrozenMapping((("x", 1), ("x", 2)))


def test_frozen_mapping_made_with_new_is_initialized_at_most_once() -> None:
    made = FrozenMapping.__new__(FrozenMapping, (("a", 1),))
    assert dict(made.items()) == {"a": 1}
    made.__init__((("a", 1),))  # type: ignore[misc]  # the one construction call
    with pytest.raises(TypeError, match=REINIT):
        made.__init__((("b", 2),))  # type: ignore[misc]
    assert dict(made.items()) == {"a": 1}


def test_frozen_mapping_keeps_its_dictionary_key_membership() -> None:
    mapping = FrozenMapping((("a", 1),))
    table = {mapping: "kept"}
    with pytest.raises(TypeError, match=REINIT):
        mapping.__init__((("b", 2),))  # type: ignore[misc]
    assert table[mapping] == "kept"
    assert table[FrozenMapping((("a", 1),))] == "kept"


def test_concurrent_reinit_of_an_admitted_mapping_is_refused_every_time() -> None:
    _, availability, _ = _admitted()
    items = tuple(availability.items())
    workers = 8
    barrier = threading.Barrier(workers, timeout=WAIT)
    b_items = _state_b(availability)

    def work() -> None:
        barrier.wait()
        availability.__init__(b_items)  # type: ignore[misc]

    errors = _bounded_threads(work, workers)
    assert len(errors) == workers
    assert all(type(e) is TypeError and REINIT in str(e) for e in errors)
    assert tuple(availability.items()) == items


def test_concurrent_construction_gives_independent_mappings() -> None:
    workers = 8
    barrier = threading.Barrier(workers, timeout=WAIT)
    made: list[FrozenMapping] = []
    lock = threading.Lock()

    def work() -> None:
        barrier.wait()
        mapping = FrozenMapping((("k", threading.get_ident()),))
        with lock:
            made.append(mapping)

    assert _bounded_threads(work, workers) == []
    assert len({id(m) for m in made}) == workers
    assert all(len(m) == 1 for m in made)


# ---------------------------------------------------------------- W42-02: VerifiedPublication


class _Pretend(IntegratedRun):
    """A run subclass: never accepted by the publication."""


def test_w42_02_a_publication_refuses_a_repeated_init() -> None:
    pub = publish_verified(RUNS[DONE])
    assert copy.copy(pub) is pub
    assert copy.deepcopy(pub) is pub
    alias, text = copy.copy(pub), pub.report_json
    before = (pub.scenario_id, pub.status, hash(pub))
    table = {pub: "complete"}
    with pytest.raises(TypeError, match=REINIT):
        pub.__init__(RUNS[REJECTED])  # type: ignore[misc]
    assert (pub.scenario_id, pub.status, hash(pub)) == before
    assert before[:2] == (DONE, "STAGES_COMPLETED")
    assert pub.report_json == text
    assert alias.report_json == text
    assert table[pub] == "complete"
    assert pub == publish_verified(RUNS[DONE])
    assert pub.as_dict()["reproducibility_digest"] == DONE_DIGEST


@pytest.mark.parametrize(
    "other", ["a run of another scenario", "the same run", "an object", "a subclass"]
)
def test_failed_publication_reinit_leaves_it_unchanged(other: str) -> None:
    pub = publish_verified(RUNS[DONE])
    text = pub.report_json
    argument: object = {
        "a run of another scenario": RUNS[BLOCKED],
        "the same run": RUNS[DONE],
        "an object": object(),
        "a subclass": _Pretend(**_fields(RUNS[DONE])),
    }[other]
    with pytest.raises(TypeError, match=REINIT):
        pub.__init__(argument)  # type: ignore[misc]
    assert pub.report_json == text


def test_a_publication_made_with_new_is_verified_and_initialized_at_most_once() -> None:
    made = VerifiedPublication.__new__(VerifiedPublication, RUNS[DONE])
    assert made.as_dict()["reproducibility_digest"] == DONE_DIGEST
    made.__init__(RUNS[DONE])  # type: ignore[misc]  # the one construction call
    with pytest.raises(TypeError, match=REINIT):
        made.__init__(RUNS[REJECTED])  # type: ignore[misc]
    assert made.status == "STAGES_COMPLETED"
    with pytest.raises(TypeError, match="made only by publishing an IntegratedRun"):
        VerifiedPublication.__new__(VerifiedPublication, object())  # type: ignore[arg-type]


def test_concurrent_reinit_of_one_publication_is_refused_every_time() -> None:
    pub = publish_verified(RUNS[DONE])
    text, digest = pub.report_json, hash(pub)
    others = [RUNS[name] for name in (BLOCKED, REJECTED, "confirmed_failure", "invalid_evidence")]
    workers = 8
    barrier = threading.Barrier(workers, timeout=WAIT)
    turn = iter(range(workers))
    lock = threading.Lock()

    def work() -> None:
        with lock:
            i = next(turn)
        barrier.wait()
        pub.__init__(others[i % len(others)])  # type: ignore[misc]

    errors = _bounded_threads(work, workers)
    assert len(errors) == workers
    assert all(REINIT in str(e) for e in errors)
    assert (pub.report_json, hash(pub)) == (text, digest)


def test_concurrent_publication_of_one_run_gives_one_text() -> None:
    workers = 8
    barrier = threading.Barrier(workers, timeout=WAIT)
    texts: list[str] = []
    lock = threading.Lock()

    def work() -> None:
        barrier.wait()
        text = publish_verified(RUNS[DONE]).report_json
        with lock:
            texts.append(text)

    assert _bounded_threads(work, workers) == []
    assert len(texts) == workers
    assert len(set(texts)) == 1


# ---------------------------------------------------------------- adjacent: model dataclasses


def _fresh_runs() -> dict[str, IntegratedRun]:
    """New runs for a test that calls ``__init__`` again: if a repeated call were
    accepted (W41), only these objects would change, never the shared ``RUNS``."""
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


def test_every_frozen_dataclass_of_the_model_is_in_the_inventory() -> None:
    found = sorted(
        name
        for name, value in vars(model).items()
        if isinstance(value, type)
        and value.__module__ == model.__name__
        and dataclasses.is_dataclass(value)
    )
    assert found == sorted((*MODEL_DATACLASSES, "OwnedScoringPolicy"))
    assert sorted(_instances()) == sorted(MODEL_DATACLASSES)
    assert sorted(c.__name__ for c in model._INIT_ONCE) == found


@pytest.mark.parametrize("name", MODEL_DATACLASSES)
def test_a_model_dataclass_refuses_a_repeated_init(name: str) -> None:
    obj = _instances()[name]
    assert type(obj).__name__ == name
    before = repr(obj)
    with pytest.raises(TypeError, match=REINIT):
        obj.__init__(**_fields(obj))
    assert repr(obj) == before


@pytest.mark.parametrize("name", MODEL_DATACLASSES)
def test_a_copied_model_dataclass_refuses_a_repeated_init(name: str) -> None:
    obj = _instances()[name]
    for other in (copy.copy(obj), copy.deepcopy(obj)):
        assert other == obj
        with pytest.raises(TypeError, match=REINIT):
            other.__init__(**_fields(obj))
        assert other == obj


def test_a_request_cannot_be_reinitialized_with_another_scenario() -> None:
    request = _fresh_runs()[DONE].request
    before, hashed = repr(request), hash(request)
    with pytest.raises(TypeError, match=REINIT):
        request.__init__(**_fields(RUNS[BLOCKED].request))  # type: ignore[misc]
    assert (repr(request), hash(request)) == (before, hashed)
    assert request.availability[EDIT] is Availability.AVAILABLE


def test_a_run_cannot_be_reinitialized_with_another_scenario() -> None:
    run = run_integrated(base_request())
    before = repr(run)
    with pytest.raises(TypeError, match=REINIT):
        run.__init__(**_fields(RUNS[REJECTED]))  # type: ignore[misc]
    assert repr(run) == before
    assert publish_verified(run).as_dict()["reproducibility_digest"] == DONE_DIGEST


def test_replace_still_makes_new_objects() -> None:
    run = RUNS[DONE]
    renamed = dataclasses.replace(run.request, scenario_id="another")
    assert renamed.scenario_id == "another"
    assert run.request.scenario_id == DONE
    assert renamed.availability == run.request.availability
    assert dataclasses.replace(run) == run
    assert dataclasses.replace(run) is not run


def test_a_publication_does_not_change_the_run() -> None:
    run = run_integrated(base_request())
    before = repr(run)
    publish_verified(run)
    render_verified(run)
    assert repr(run) == before


# ---------------------------------------------------------------- W42-03: registration

REG = ("configuration", "registration", "formal_use_allowed")
REG_WHERE = "configuration.registration.formal_use_allowed"
MISSING = object()


def _with_registration_value(report: dict[str, Any], value: object) -> dict[str, Any]:
    edited: dict[str, Any] = json.loads(json.dumps(report))
    registration = edited["configuration"]["registration"]
    if value is MISSING:
        del registration["formal_use_allowed"]
    else:
        registration["formal_use_allowed"] = value
    return edited


@pytest.mark.parametrize("scenario", [DONE, BLOCKED])
@pytest.mark.parametrize(
    "value",
    [MISSING, None, {}, [], 0, 1, 0.0, 1.0, "false", "true", ""],
    ids=["missing", "null", "{}", "[]", "0", "1", "0.0", "1.0", "'false'", "'true'", "''"],
)
def test_w42_03_a_registration_needs_a_boolean_formal_use_allowed(
    scenario: str, value: object
) -> None:
    report = publish_verified(RUNS[scenario]).as_dict()
    assert type(report["configuration"]["registration"]) is dict
    problems = published_problems(_with_registration_value(report, value))
    assert problems, value
    assert all(REG_WHERE in p for p in problems), problems


@pytest.mark.parametrize("scenario", [DONE, BLOCKED])
@pytest.mark.parametrize("value", [True, False])
def test_a_boolean_formal_use_allowed_passes_the_form_check(scenario: str, value: bool) -> None:
    report = publish_verified(RUNS[scenario]).as_dict()
    assert published_problems(_with_registration_value(report, value)) == []


@pytest.mark.parametrize(
    "value", [MISSING, [], 5, "x", True], ids=["missing", "[]", "5", "'x'", "true"]
)
def test_the_registration_record_is_an_object_or_null(value: object) -> None:
    edited = json.loads(json.dumps(publish_verified(RUNS[DONE]).as_dict()))
    if value is MISSING:
        del edited["configuration"]["registration"]
    else:
        edited["configuration"]["registration"] = value
    problems = published_problems(edited)
    assert problems
    assert all("configuration.registration" in p for p in problems), problems


def test_an_absent_registration_record_stays_valid() -> None:
    report = publish_verified(RUNS[REJECTED]).as_dict()
    assert report["configuration"]["registration"] is None
    assert published_problems(report) == []


def test_every_legitimate_publication_has_a_boolean_registration_or_none() -> None:
    for name, run in RUNS.items():
        report = publish_verified(run).as_dict()
        registration = report["configuration"]["registration"]
        assert registration is None or type(registration["formal_use_allowed"]) is bool, name
        assert published_problems(report) == [], name


# ---------------------------------------------------------------- W42-04: demo correspondence


def test_w42_04_build_takes_no_publication_from_outside() -> None:
    assert list(inspect.signature(demo.build).parameters) == []


def test_w42_04_a_mismatched_publication_never_reaches_the_build() -> None:
    """W41 built outer success-scenario claims around a REJECTED publication."""
    rejected = publish_verified(RUNS[REJECTED])
    with pytest.raises((TypeError, ValueError)):
        demo.build(published=[(DONE, DESCRIPTIONS[DONE], rejected)])  # type: ignore[call-arg]


def test_w42_04_a_scenario_cannot_show_another_scenarios_publication() -> None:
    rejected = publish_verified(RUNS[REJECTED]).as_dict()
    with pytest.raises(ValueError, match="cannot show the publication of"):
        demo._scenario(DONE, DESCRIPTIONS[DONE], rejected)


def test_every_displayed_scenario_is_derived_from_its_own_run() -> None:
    data = demo.build()
    names = [s["name"] for s in data["scenarios"]]
    assert names == list(RUNS)
    assert len(names) == 12
    for scenario in data["scenarios"]:
        name = scenario["name"]
        assert scenario["report"]["scenario_id"] == name
        assert scenario["description"] == f"SYNTHETIC: {DESCRIPTIONS[name]}"
        assert scenario["claims"] == demo.CLAIMS.get(name, {})
        assert scenario["report"] == publish_verified(RUNS[name]).as_dict()
    last = data["scenarios"][-1]
    assert last["name"] == REJECTED
    assert last["integrity"] == last["report"]["integrity"]
    assert last["integrity"]["ok"] is False


def test_the_json_cli_is_the_build(capsys: pytest.CaptureFixture[str]) -> None:
    demo.main(["--json"])
    assert json.loads(capsys.readouterr().out) == demo.build()


# ---------------------------------------------------------------- the W41 boundaries are kept


def test_the_verified_and_raw_rendering_boundaries_are_kept() -> None:
    pub = publish_verified(RUNS[DONE])
    with pytest.raises(TypeError, match="render_verified takes an IntegratedRun"):
        render_verified(pub)  # type: ignore[arg-type]
    assert render_verified(RUNS[DONE]) == render_text(pub.as_dict())
    with pytest.raises(TypeError, match="made only by publishing an IntegratedRun"):
        VerifiedPublication(pub.as_dict())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        dataclasses.replace(pub)  # type: ignore[type-var]
