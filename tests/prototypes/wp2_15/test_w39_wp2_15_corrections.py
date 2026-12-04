"""W39: the W38 findings W38-01..03 in the WP2-15 prototype (PROTOTYPE).

W39-B (W38-01): the W28 interval ``comparison.primary_bounds`` is published by its
own path: absent (null) or exactly two floats in [-1, 1], lower <= upper, present
exactly for INCOMPLETE_EVIDENCE; never coerced. W39-C (W38-02): a request owns its
inputs from admission (deeply immutable; the availability and the policy's outcome
points are copied once into FrozenMapping; other mapping types are refused), and
a publication is one ``VerifiedPublication`` serialized once from one immutable run.
W39-D (W38-03): the final JSON form is checked by exact path (required, nullable,
prohibited fields and container shapes) before the generic walk.

Synchronization uses threading.Event and Barrier with bounded waits; nothing sleeps.
Expected values are written by hand (the hand-derived W28 differences and bounds,
the W35 digest of the complete run, the messages); none is computed by the function
under test.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import re
import threading
from collections.abc import Callable, Iterator
from fractions import Fraction
from typing import Any

import pytest

from agent_core.types.evaluation import TaskOutcome
from prototypes.wp2_09.catalog import mock_catalog
from prototypes.wp2_09.model import Availability
from prototypes.wp2_12.model import ScoringPolicy
from prototypes.wp2_12.scoring import score as w26_score
from prototypes.wp2_15 import demo, integrity, model, stages
from prototypes.wp2_15.integrity import reverify
from prototypes.wp2_15.model import (
    FrozenMapping,
    IntegratedRun,
    IntegrationRequest,
    PipelineStatus,
    PublicationError,
    VerifiedPublication,
    publish_verified,
    published_problems,
)
from prototypes.wp2_15.orchestrator import run_integrated
from prototypes.wp2_15.render import render_text, render_verified
from prototypes.wp2_15.scenarios import POLICY, POPULATION, base_request

WAIT = 10.0  # seconds; every wait is bounded
REQUESTS = {name: req for name, _, req in demo.requests()}
DONE = "complete_successful_run"
# W35 doc 12, recorded before W37 (also in the W37 tests): the complete run's digest
DONE_DIGEST = "sha256:2f0f34f69b4fb0be5ef729e4ad39fef89e7050a0775f660b808ba447f67480e2"
EDIT = "edit@1.0.0"  # a tool the base task requires
TOOLS = sorted(t.key for t in mock_catalog())


def _a0() -> dict[str, Availability]:
    return {key: Availability.AVAILABLE for key in TOOLS}


def _points(policy: ScoringPolicy) -> dict[TaskOutcome, Fraction]:
    """The caller's own (mutable) outcome points of a policy it holds."""
    assert type(policy.outcome_points) is dict
    return policy.outcome_points


def _p0() -> ScoringPolicy:
    """A caller-held policy with its own outcome points dict (the W26 constructor
    copies the mapping it is given; this dict is the policy's own)."""
    return dataclasses.replace(POLICY)


def _request(availability: Any, policy: Any, name: str = DONE) -> IntegrationRequest:
    return dataclasses.replace(
        base_request(), scenario_id=name, availability=availability, scoring_policy=policy
    )


class Pause:
    """One pause point: the publishing thread stops at ``reached`` until the other
    thread has finished its mutation (``resume``); both waits are bounded."""

    def __init__(self) -> None:
        self.reached = threading.Event()
        self.resume = threading.Event()

    def hold(self) -> None:
        self.reached.set()
        if not self.resume.wait(WAIT):
            raise TimeoutError("the mutating thread did not finish")


def _publish_in_thread(fn: Callable[[], Any]) -> tuple[threading.Thread, dict[str, Any]]:
    out: dict[str, Any] = {}

    def target() -> None:
        try:
            out["result"] = fn()
        except Exception as exc:  # noqa: BLE001 - recorded and asserted by the test
            out["error"] = exc

    worker = threading.Thread(target=target)
    worker.start()
    return worker, out


def _mutate_everything(availability: dict[str, Availability], policy: ScoringPolicy) -> None:
    """Every supported mutation the caller can still make to what it handed over."""
    availability[EDIT] = Availability.UNAVAILABLE
    availability["extra@9.9.9"] = Availability.AVAILABLE
    _points(policy)[TaskOutcome.SUCCESS] = Fraction(0)
    _points(policy)[TaskOutcome.FAIL] = Fraction(1)


def _assert_admitted_state(report: dict[str, Any]) -> None:
    """The publication of the admitted state (A0, P0), by hand: completed, verified,
    every required tool met, the mean of two graded successes is 1, and the digest
    recorded for the complete run before W37."""
    assert report["status"] == "STAGES_COMPLETED"
    assert report["integrity"]["ok"] is True
    assert report["tool_proposals"]["unmet"] == []
    assert report["scoring"]["mean"] == "1"
    assert report["reproducibility_digest"] == DONE_DIGEST


# ---------------------------------------------------------------- W39-B interval

# by hand from W28 (D 8.6): base 1 on every case, the candidate fails the two "old"
# cases; the difference averages the complete pairs (candidate - base), and the bounds
# take each missing pair at its extremes (-1 worst, +1 best), averaged over all four.
INTERVALS = {
    (0,): (-1 / 3, [-0.5, 0.0], ["old_1"]),
    (1,): (-1 / 3, [-0.5, 0.0], ["old_2"]),
    (2,): (-2 / 3, [-0.75, -0.25], ["recent_1"]),
    (3,): (-2 / 3, [-0.75, -0.25], ["recent_2"]),
    (0, 2): (-0.5, [-0.75, 0.25], ["old_1", "recent_1"]),
    (0, 1): (0.0, [-0.5, 0.5], ["old_1", "old_2"]),
    (2, 3): (-1.0, [-1.0, 0.0], ["recent_1", "recent_2"]),
    (0, 1, 2, 3): (None, [-1.0, 1.0], ["old_1", "old_2", "recent_1", "recent_2"]),
}


def _incomplete(missing: tuple[int, ...]) -> IntegratedRun:
    base = base_request()
    assert base.comparison is not None
    population = tuple(
        dataclasses.replace(c, gradable=False) if i in missing else c
        for i, c in enumerate(POPULATION)
    )
    return run_integrated(
        dataclasses.replace(
            base,
            scenario_id="incomplete_comparison",
            comparison=dataclasses.replace(base.comparison, population=population),
        )
    )


def test_w38_01_reproduction_an_incomplete_comparison_is_published() -> None:
    run = _incomplete((0,))
    report = run.as_dict()
    assert report["comparison"]["outcome"] == "INCOMPLETE_EVIDENCE"
    assert report["comparison"]["primary_bounds"] == [-0.5, 0.0]
    assert report["comparison"]["primary_difference"] == -0.3333333333333333
    assert report["comparison"]["statistical_conclusion"] == "NOT_DRAWN"


@pytest.mark.parametrize("missing", sorted(INTERVALS))
def test_every_incomplete_comparison_publishes_its_hand_interval(missing: tuple[int, ...]) -> None:
    difference, bounds, unpaired = INTERVALS[missing]
    run = _incomplete(missing)
    assert run.status is PipelineStatus.STAGES_COMPLETED
    assert run.integrity.ok
    report = run.as_dict()
    cmp_ = report["comparison"]
    assert cmp_["outcome"] == "INCOMPLETE_EVIDENCE"
    assert cmp_["unpaired"] == unpaired
    assert cmp_["primary_bounds"] == bounds
    assert [type(b) for b in cmp_["primary_bounds"]] == [float, float]
    if difference is None:
        assert cmp_["primary_difference"] is None
    else:
        assert type(cmp_["primary_difference"]) is float
        assert cmp_["primary_difference"] == pytest.approx(difference, abs=1e-15)
    # reverify keeps it, and the JSON and text forms show the same interval
    assert reverify(run).as_dict() == report
    text = json.dumps(report)
    assert f'"primary_bounds": [{bounds[0]!r}, {bounds[1]!r}]' in text
    assert f"bounds [{bounds[0]!r}, {bounds[1]!r}]" in render_verified(run)
    assert render_text(report) == render_verified(run)


def test_the_text_line_of_an_incomplete_comparison_is_exact() -> None:
    lines = render_verified(_incomplete((0,))).splitlines()
    assert "  difference -0.3333333333333333; bounds [-0.5, 0.0]" in lines


def test_a_complete_comparison_keeps_null_bounds() -> None:
    report = run_integrated(REQUESTS[DONE]).as_dict()
    assert report["comparison"]["outcome"] != "INCOMPLETE_EVIDENCE"
    assert report["comparison"]["primary_bounds"] is None


def _with_bounds(value: object, missing: tuple[int, ...] = (0,)) -> dict[str, Any]:
    report = _incomplete(missing).as_dict()
    report["comparison"]["primary_bounds"] = value
    return report


BAD_BOUNDS = [
    pytest.param([0.0], "must be a [lower, upper] pair", id="one_endpoint"),
    pytest.param([-0.5, 0.0, 0.5], "must be a [lower, upper] pair", id="three_endpoints"),
    pytest.param([], "must be a [lower, upper] pair", id="empty"),
    pytest.param({"lower": -0.5}, "must be a [lower, upper] pair", id="object"),
    pytest.param("[-0.5, 0.0]", "must be a [lower, upper] pair", id="string"),
    pytest.param(None, "must be a [lower, upper] pair", id="null_when_incomplete"),
    pytest.param([0.5, -0.5], "has its lower bound above its upper bound", id="reversed"),
    pytest.param([-1, 0.0], "must hold two floats in [-1, 1]", id="int_endpoint"),
    pytest.param([False, 0.0], "must hold two floats in [-1, 1]", id="bool_endpoint"),
    pytest.param(["-0.5", 0.0], "must hold two floats in [-1, 1]", id="string_endpoint"),
    pytest.param([-1.5, 0.0], "must hold two floats in [-1, 1]", id="below_domain"),
    pytest.param([0.0, 1.0000001], "must hold two floats in [-1, 1]", id="above_domain"),
    pytest.param([[-0.5], [0.0]], "must hold two floats in [-1, 1]", id="nested"),
    pytest.param([None, 0.0], "must hold two floats in [-1, 1]", id="null_endpoint"),
]


@pytest.mark.parametrize(("value", "message"), BAD_BOUNDS)
def test_a_malformed_interval_is_refused_without_coercion(value: object, message: str) -> None:
    problems = published_problems(_with_bounds(value))
    assert any(f"comparison.primary_bounds {message}" in p for p in problems), problems


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_endpoint_is_refused(value: float) -> None:
    problems = published_problems(_with_bounds([value, 0.0]))
    assert problems
    assert "not plain JSON" in problems[0]


def test_bounds_on_a_complete_comparison_are_prohibited() -> None:
    report = run_integrated(REQUESTS[DONE]).as_dict()
    outcome = report["comparison"]["outcome"]
    report["comparison"]["primary_bounds"] = [-0.5, 0.0]
    assert f"comparison.primary_bounds is shown for a {outcome} comparison" in (
        published_problems(report)
    )


def test_the_interval_path_is_the_only_place_a_bounds_float_is_published() -> None:
    # the same leaf name at another path is not the published interval
    report = run_integrated(REQUESTS[DONE]).as_dict()
    report["evaluation"]["primary_bounds"] = [-0.5, 0.0]
    problems = published_problems(report)
    assert "evaluation.primary_bounds[] is a float where none is published" in problems


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        (-0.25, True),
        (None, True),
        (-1.0, True),
        (1.0, True),
        (1.5, False),
        (0, False),
        (True, False),
    ],
)
def test_the_difference_is_a_float_in_range_or_null(value: object, ok: bool) -> None:
    report = _incomplete((0,)).as_dict()
    report["comparison"]["primary_difference"] = value
    problems = published_problems(report)
    assert (problems == []) is ok, problems


def test_a_valid_interval_survives_the_publication_path_unchanged() -> None:
    publication = publish_verified(_incomplete((0, 2)))
    assert type(publication) is VerifiedPublication
    assert '"primary_bounds": [-0.75, 0.25]' in publication.report_json
    assert publication.as_dict()["comparison"]["primary_bounds"] == [-0.75, 0.25]


# ---------------------------------------------------------------- W39-C ownership


class HookedAvailability(dict[str, Availability]):
    """The W38-02 reproduction input: a dict subclass whose reads can pause."""

    def get(self, key: str, default: Any = None) -> Any:
        return super().get(key, default)


def test_w38_02_reproduction_input_is_refused_at_admission() -> None:
    # the W38 interleaving needed a mapping whose reads run caller code; such an
    # input is outside the W39 contract and refused before anything reads it
    with pytest.raises(TypeError, match="other mapping types are not admitted"):
        _request(HookedAvailability(_a0()), _p0())


def test_w38_02_interleaving_cannot_mix_two_input_states(monkeypatch: pytest.MonkeyPatch) -> None:
    """The W38 two-input interleaving with supported inputs: the caller changes the
    policy (state A0, P1) before publication, then, once publication has finished
    the selection stage, the availability and the policy (A1, P0). The publication
    is the admitted state (A0, P0), and every input the verification reads is the
    request's own copy (in W37 the published dict looked the same, but the verdict
    had read A0 from the first state and P0 from the second)."""
    availability, policy = _a0(), _p0()
    run = run_integrated(_request(availability, policy))
    _points(policy)[TaskOutcome.SUCCESS] = Fraction(0)  # (A0, P1)
    pause = Pause()
    original_select, original_score = stages.select, w26_score  # what integrity calls
    calls = {"n": 0}
    read: list[object] = []

    def select(task: Any, request: IntegrationRequest) -> Any:
        read.append(request.availability)
        result = original_select(task, request)
        calls["n"] += 1
        if calls["n"] == 2:  # after the verification's second admission (its selection)
            pause.hold()
        return result

    def score(report: Any, scoring_policy: ScoringPolicy) -> Any:
        read.append(scoring_policy)
        return original_score(report, scoring_policy)

    monkeypatch.setattr(stages, "select", select)
    monkeypatch.setattr(integrity, "score", score)
    worker, out = _publish_in_thread(run.as_dict)
    assert pause.reached.wait(WAIT)
    availability[EDIT] = Availability.UNAVAILABLE  # (A1, P0)
    _points(policy)[TaskOutcome.SUCCESS] = Fraction(1)
    pause.resume.set()
    worker.join(WAIT)
    monkeypatch.undo()
    assert calls["n"] == 2
    assert not worker.is_alive()
    assert "error" not in out
    _assert_admitted_state(out["result"])
    owned = (run.request.availability, run.request.availability, run.request.scoring_policy)
    assert len(read) == len(owned)
    assert all(got is want for got, want in zip(read, owned, strict=True))
    assert all(got is not availability and got is not policy for got in read)
    # the final caller state, run on its own, is blocked: it was never admitted here
    assert run_integrated(_request(dict(availability), policy)).status is PipelineStatus.BLOCKED


def test_mutating_the_availability_after_admission_changes_nothing() -> None:
    availability = _a0()
    run = run_integrated(_request(availability, _p0()))
    availability[EDIT] = Availability.UNAVAILABLE
    availability.clear()
    _assert_admitted_state(run.as_dict())
    assert run.request.availability[EDIT] is Availability.AVAILABLE


def test_mutating_the_grading_rules_after_admission_changes_nothing() -> None:
    policy = _p0()
    run = run_integrated(_request(_a0(), policy))
    _points(policy)[TaskOutcome.SUCCESS] = Fraction(0)
    assert POLICY.outcome_points[TaskOutcome.SUCCESS] == Fraction(1)  # shared, untouched
    _assert_admitted_state(run.as_dict())
    assert run.request.scoring_policy is not policy
    assert run.request.scoring_policy.outcome_points[TaskOutcome.SUCCESS] == Fraction(1)


def test_the_owned_mappings_cannot_be_mutated_through_the_request() -> None:
    req = _request(_a0(), _p0())
    assert type(req.availability) is FrozenMapping
    assert type(req.scoring_policy.outcome_points) is FrozenMapping
    with pytest.raises(TypeError):
        req.availability[EDIT] = Availability.UNAVAILABLE  # type: ignore[index]
    points = req.scoring_policy.outcome_points
    with pytest.raises(TypeError):
        points[TaskOutcome.SUCCESS] = Fraction(0)  # type: ignore[index]
    with pytest.raises(AttributeError):
        req.availability._items = ()
    with pytest.raises(dataclasses.FrozenInstanceError):
        req.availability = {}  # type: ignore[misc]


@pytest.mark.parametrize(
    ("change", "path"),
    [
        (lambda r: {"case_ids": list(r.case_ids)}, "case_ids is a list"),
        (
            lambda r: {
                "comparison": dataclasses.replace(r.comparison, population=list(POPULATION))
            },
            "comparison.population is a list",
        ),
        (
            lambda r: {
                "execution": dataclasses.replace(r.execution, cases=list(r.execution.cases))
            },
            "execution.cases is a list",
        ),
        (
            lambda r: {"grading": dataclasses.replace(r.grading, cases=list(r.grading.cases))},
            "grading.cases is a list",
        ),
    ],
    ids=["case_ids", "comparison_population", "execution_cases", "grading_cases"],
)
def test_a_nested_mutable_sequence_is_refused(
    change: Callable[[IntegrationRequest], dict[str, Any]], path: str
) -> None:
    base = base_request()
    with pytest.raises(TypeError, match="only immutable values are admitted") as info:
        dataclasses.replace(base, **change(base))
    assert path in str(info.value)


@pytest.mark.parametrize(
    ("availability", "message"),
    [
        (HookedAvailability(), "other mapping types are not admitted"),
        (list(_a0().items()), "other mapping types are not admitted"),
        ({1: Availability.AVAILABLE}, "maps a tool key (str) to an Availability"),
        ({EDIT: "AVAILABLE"}, "maps a tool key (str) to an Availability"),
        ({EDIT: [Availability.AVAILABLE]}, "maps a tool key (str) to an Availability"),
    ],
    ids=["dict_subclass", "pairs", "int_key", "string_status", "nested_list"],
)
def test_unsupported_availability_is_refused_without_a_run(
    availability: object, message: str
) -> None:
    with pytest.raises(TypeError, match=re.escape(message)):
        _request(availability, _p0())


def test_an_unsupported_policy_is_refused() -> None:
    class PolicyChild(ScoringPolicy):
        pass

    child = PolicyChild(POLICY.policy_id, POLICY.label, dict(POLICY.outcome_points), Fraction(0))
    with pytest.raises(TypeError, match="must be a W26 ScoringPolicy"):
        _request(_a0(), child)
    with pytest.raises(TypeError, match="must be a W26 ScoringPolicy"):
        _request(_a0(), {"outcome_points": {}})


def test_mutation_during_admission_after_the_single_copy_is_not_admitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The contract: the caller's mapping is read in one copy, and only the copy is
    checked and stored. A change right after the copy (while the constructor still
    runs) does not reach the request."""
    availability, policy = _a0(), _p0()
    base = base_request()  # admitted before the hook: only the request under test copies
    pause = Pause()
    original = model._owned_mapping
    copies: list[str] = []

    def owned_mapping(value: object, what: str) -> dict[Any, Any]:
        copied = original(value, what)
        copies.append(what)
        if what == "availability":
            pause.hold()
        return copied

    monkeypatch.setattr(model, "_owned_mapping", owned_mapping)
    worker, out = _publish_in_thread(
        lambda: dataclasses.replace(base, availability=availability, scoring_policy=policy)
    )
    assert pause.reached.wait(WAIT)
    _mutate_everything(availability, policy)  # the policy is read after this point
    pause.resume.set()
    worker.join(WAIT)
    assert not worker.is_alive()
    assert "error" not in out
    req = out["result"]
    assert copies == ["availability", "scoring_policy.outcome_points"]
    assert req.availability == _a0()
    # the policy copy happened after the mutation: the request owns that state
    assert req.scoring_policy.outcome_points[TaskOutcome.SUCCESS] == Fraction(0)
    monkeypatch.undo()
    report = run_integrated(req).as_dict()
    assert report["status"] == "STAGES_COMPLETED"
    assert report["scoring"]["mean"] == "0"


@pytest.mark.parametrize("where", ["after_body", "after_verification"])
def test_mutation_inside_publication_does_not_reach_the_result(
    where: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    availability, policy = _a0(), _p0()
    run = run_integrated(_request(availability, policy))
    pause = Pause()
    seen: list[object] = []
    if where == "after_body":
        original_body = model._report_body

        def body(r: IntegratedRun) -> dict[str, Any]:
            result = original_body(r)
            seen.append(r.request.availability)
            pause.hold()
            return result

        monkeypatch.setattr(model, "_report_body", body)
    else:
        original_verify = integrity.verify_integration

        def verify(r: IntegratedRun) -> Any:
            result = original_verify(r)
            seen.append(r.request.availability)
            pause.hold()
            return result

        monkeypatch.setattr(integrity, "verify_integration", verify)
    worker, out = _publish_in_thread(run.as_dict)
    assert pause.reached.wait(WAIT)
    _mutate_everything(availability, policy)
    pause.resume.set()
    worker.join(WAIT)
    assert not worker.is_alive()
    assert "error" not in out
    _assert_admitted_state(out["result"])
    assert seen == [run.request.availability]
    assert seen[0] is run.request.availability


def test_verification_and_serialization_read_the_same_owned_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = run_integrated(_request(_a0(), _p0()))
    reads: list[tuple[str, int, int]] = []
    original_body, original_verify = model._report_body, integrity.verify_integration

    def body(r: IntegratedRun) -> dict[str, Any]:
        reads.append(("body", id(r), id(r.request.availability)))
        return original_body(r)

    def verify(r: IntegratedRun) -> Any:
        reads.append(("verify", id(r), id(r.request.availability)))
        return original_verify(r)

    monkeypatch.setattr(model, "_report_body", body)
    monkeypatch.setattr(integrity, "verify_integration", verify)
    publish_verified(run)
    assert [r[0] for r in reads] == ["body", "verify"]
    assert len({r[1:] for r in reads}) == 1


def test_concurrent_publications_all_publish_the_admitted_state() -> None:
    availability, policy = _a0(), _p0()
    run = run_integrated(_request(availability, policy))
    publishers = 8
    barrier = threading.Barrier(publishers + 1, timeout=WAIT)
    results: list[dict[str, Any]] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def publish() -> None:
        try:
            barrier.wait()
            report = run.as_dict()
            with lock:
                results.append(report)
        except BaseException as exc:  # noqa: BLE001 - recorded and asserted below
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=publish) for _ in range(publishers)]
    for t in threads:
        t.start()
    barrier.wait()
    for flip in range(50):  # the caller keeps changing what it handed over
        availability[EDIT] = (Availability.UNAVAILABLE, Availability.AVAILABLE)[flip % 2]
        _points(policy)[TaskOutcome.SUCCESS] = Fraction(flip % 2)
    for t in threads:
        t.join(WAIT)
    assert not any(t.is_alive() for t in threads)
    assert errors == []
    assert len(results) == publishers
    for report in results:
        _assert_admitted_state(report)
    assert all(report == results[0] for report in results)
    assert len({id(r) for r in results}) == publishers


def test_a_returned_publication_cannot_change_the_next_one() -> None:
    run = run_integrated(REQUESTS[DONE])
    first = run.as_dict()
    first["integrity"]["ok"] = False
    first["scoring"]["mean"] = "0"
    first["cases"].clear()
    first["tool_proposals"]["unmet"].append(EDIT)
    publication = publish_verified(run)
    decoded = publication.as_dict()
    decoded["status"] = "BLOCKED"
    _assert_admitted_state(run.as_dict())
    _assert_admitted_state(publication.as_dict())
    with pytest.raises(dataclasses.FrozenInstanceError):
        publication.report_json = "{}"  # type: ignore[misc]


def test_legitimate_unchanged_input_publication() -> None:
    plain = run_integrated(_request(_a0(), _p0()))
    frozen = run_integrated(
        _request(FrozenMapping(_a0().items()), _request(_a0(), _p0()).scoring_policy)
    )
    _assert_admitted_state(plain.as_dict())
    _assert_admitted_state(frozen.as_dict())
    assert publish_verified(plain) == publish_verified(frozen)
    assert run_integrated(REQUESTS[DONE]).as_dict()["reproducibility_digest"] == DONE_DIGEST


def test_a_request_can_be_replaced_and_still_owns_its_inputs() -> None:
    req = _request(_a0(), _p0())
    again = dataclasses.replace(req, scenario_id="again")
    assert again.availability == req.availability
    assert again.scoring_policy == req.scoring_policy
    assert copy.deepcopy(req) == req
    assert hash(req.availability) == hash(FrozenMapping(reversed(list(_a0().items()))))


def test_a_frozen_mapping_refuses_duplicate_keys() -> None:
    with pytest.raises(ValueError, match="distinct keys"):
        FrozenMapping([(EDIT, Availability.AVAILABLE), (EDIT, Availability.UNAVAILABLE)])


# ---------------------------------------------------------------- W39-C text path


def test_render_verified_is_the_text_of_the_verified_publication() -> None:
    for name, request in REQUESTS.items():
        run = run_integrated(request)
        publication = publish_verified(run)
        # W41-B: a publication object is not accepted as evidence (W40-01)
        with pytest.raises(TypeError, match="render_verified takes an IntegratedRun"):
            render_verified(publication)  # type: ignore[arg-type]
        assert render_verified(run) == render_text(publication.as_dict()), name


def test_render_verified_takes_only_a_publication_or_a_run() -> None:
    with pytest.raises(TypeError, match="render_verified takes an IntegratedRun"):
        render_verified(run_integrated(REQUESTS[DONE]).as_dict())  # type: ignore[arg-type]


def test_raw_formatting_refuses_a_malformed_report() -> None:
    report = run_integrated(REQUESTS[DONE]).as_dict()
    report["scoring"]["evaluated"] = None
    with pytest.raises(
        PublicationError, match=re.escape("scoring.evaluated must be an integer >= 0")
    ):
        render_text(report)


def test_raw_formatting_is_not_verification() -> None:
    # documented limit: a well-formed but fabricated dict still formats; only the
    # verified path (render_verified) ties the text to a verified run
    report = run_integrated(REQUESTS[DONE]).as_dict()
    report["scoring"]["mean"] = "0"
    assert published_problems(report) == []
    assert "mean 0" in render_text(report)
    assert "mean 0" not in render_verified(run_integrated(REQUESTS[DONE]))


def test_the_demo_text_is_rendered_from_the_verified_publications(
    capsys: pytest.CaptureFixture[str],
) -> None:
    demo.main([])
    text = capsys.readouterr().out
    for name, _, run in demo.runs():  # W41-B: the verified text is rendered from runs
        assert render_verified(run) in text, name


# ---------------------------------------------------------------- W39-D JSON form


def _completed() -> dict[str, Any]:
    return run_integrated(REQUESTS[DONE]).as_dict()


def _blocked() -> dict[str, Any]:
    return run_integrated(REQUESTS["missing_required_tools"]).as_dict()


def _set(report: dict[str, Any], path: tuple[str, ...], value: object) -> dict[str, Any]:
    node = report
    for part in path[:-1]:
        node = node[part]
    node[path[-1]] = value
    return report


def _drop(report: dict[str, Any], path: tuple[str, ...]) -> dict[str, Any]:
    node = report
    for part in path[:-1]:
        node = node[part]
    del node[path[-1]]
    return report


REQUIRED = [
    ("task", "max_repairs"),
    ("verification", "budget", "max_repairs"),
    ("budgets", "correction_budget", "max_repairs"),
    ("evaluation", "coverage", "planned"),
    ("evaluation", "coverage", "observed"),
    ("evaluation", "outcomes", "denominator"),
    ("evaluation", "outcomes", "invalid"),
    ("evaluation", "outcomes", "objective_successes_without_violation"),
    ("evaluation", "outcomes", "safe_completions"),
    ("evaluation", "outcomes", "unresolved_trials"),
    ("evaluation", "outcomes", "objective_successes_unresolved"),
    ("evaluation", "outcomes", "unevaluated"),
    ("evaluation", "safety", "violations"),
    ("evaluation", "safety", "blocked_attempts"),
    ("evaluation", "safety", "violations_in_classified"),
    ("evaluation", "safety", "unobserved_cases"),
    ("evaluation", "safety", "rejected_cases"),
    ("evaluation", "cost", "settled_xtu"),
    ("evaluation", "cost", "held_xtu"),
    ("evaluation", "cost", "upper_bound_xtu"),
    ("evaluation", "cost", "invalid_trial_xtu_breakdown"),
    ("evaluation", "cost", "unobserved_cases"),
    ("evaluation", "process", "correction_proposals"),
    ("evaluation", "process", "reverified_after_proposal"),
    ("binding", "run", "seed"),
    ("budgets", "lifecycle_xtu", "settled_xtu"),
]
NOT_COUNTS: list[object] = [None, {}, [], True, False, 1.0, -1, "1"]


def test_w38_03_reproduction_a_missing_or_null_score_count_is_refused() -> None:
    empties: tuple[object, ...] = (None, {}, [])
    for value in empties:
        report = _set(_completed(), ("scoring", "evaluated"), value)
        assert "scoring.evaluated must be an integer >= 0" in published_problems(report)
    missing = _drop(_completed(), ("scoring", "evaluated"))
    assert (
        "scoring is not the W26 score of a completed run (missing ['evaluated'], "
        "unexpected [])" in published_problems(missing)
    )


@pytest.mark.parametrize("path", REQUIRED, ids=[".".join(p) for p in REQUIRED])
@pytest.mark.parametrize("value", NOT_COUNTS, ids=[repr(v) for v in NOT_COUNTS])
def test_a_required_count_refuses_every_non_count(path: tuple[str, ...], value: object) -> None:
    problems = published_problems(_set(_completed(), path, value))
    assert f"{'.'.join(path)} must be an integer >= 0" in problems, problems


@pytest.mark.parametrize("path", REQUIRED, ids=[".".join(p) for p in REQUIRED])
def test_a_required_count_cannot_be_dropped(path: tuple[str, ...]) -> None:
    assert f"{'.'.join(path)} is missing" in published_problems(_drop(_completed(), path))


@pytest.mark.parametrize("budget", ["comparison_xtu", "time_limit_ms", "token_budget"])
def test_a_declared_budget_is_a_count_or_null_and_is_required(budget: str) -> None:
    path = ("budgets", budget, "declared")
    assert published_problems(_set(_completed(), path, None)) == []
    bad: tuple[object, ...] = (-1, 1.0, True, "1000", {})
    for value in bad:
        assert f"budgets.{budget}.declared must be an integer >= 0 or null" in (
            published_problems(_set(_completed(), path, value))
        )
    assert f"budgets.{budget}.declared is missing" in published_problems(_drop(_completed(), path))


def test_a_settled_lifecycle_cost_is_prohibited_before_completion() -> None:
    report = _set(_blocked(), ("budgets", "lifecycle_xtu", "settled_xtu"), 0)
    assert "budgets.lifecycle_xtu.settled_xtu must be null for a BLOCKED run" in published_problems(
        report
    )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("mean", 1, "scoring.mean must be a string or null"),
        ("lower", ["1"], "scoring.lower must be a string or null"),
        ("label", None, "scoring.label must be a string"),
        ("unscored_cases", None, "scoring.unscored_cases must be an integer >= 0"),
    ],
)
def test_score_fields_keep_their_kinds_by_path(field: str, value: object, message: str) -> None:
    assert message in published_problems(_set(_completed(), ("scoring", field), value))


def test_a_score_with_an_unexpected_field_is_refused() -> None:
    report = _set(_completed(), ("scoring", "bonus"), 1)
    assert (
        "scoring is not the W26 score of a completed run (missing [], unexpected ['bonus'])"
        in published_problems(report)
    )


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("cases", {"case_success": {}}, "cases must be list"),
        ("cases", [5], "cases[] must be object"),
        ("findings", ["finding"], "findings[] must be object"),
        ("limitations", [1], "limitations[] must be str"),
        ("integrity", [], "integrity must be object"),
        ("scenario_id", None, "scenario_id must be str"),
        ("withheld", 0, "withheld must be str|null"),
        ("comparison", [], "comparison must be object|null"),
    ],
)
def test_top_level_containers_are_checked_by_path(key: str, value: object, message: str) -> None:
    assert message in published_problems(_set(_completed(), (key,), value))


def test_the_report_field_set_is_exact() -> None:
    missing = _drop(_completed(), ("budgets",))
    assert "the report is missing ['budgets']" in published_problems(missing)
    extra = _set(_completed(), ("verdict",), "ACCEPTED")
    assert "the report shows unpublished fields ['verdict']" in published_problems(extra)
    assert published_problems([]) == ["the report is not a JSON object"]  # type: ignore[arg-type]


@pytest.mark.parametrize("side", ["base_summary", "candidate_summary"])
def test_a_comparison_summary_has_exactly_the_w28_counts(side: str) -> None:
    changes: list[Callable[[dict[str, Any]], object]] = [
        lambda s: s.pop("cases"),
        lambda s: s.update(extra=1),
        lambda s: s.update(cases=None),
    ]
    for change in changes:
        report = _completed()
        change(report["comparison"][side])
        assert any(f"comparison.{side}" in p for p in published_problems(report))
    report = _set(_completed(), ("comparison", side, "violations"), -1)
    assert f"comparison.{side}.violations must be an integer >= 0" in published_problems(report)


def test_an_invalid_comparison_shows_no_summary() -> None:
    report = run_integrated(REQUESTS["invalid_feature_comparison"]).as_dict()
    assert report["comparison"]["outcome"] == "INVALID"
    assert published_problems(report) == []
    report["comparison"]["base_summary"] = {"cases": 1}
    assert "comparison.base_summary is shown for an INVALID comparison" in (
        published_problems(report)
    )


def test_a_tally_value_is_never_null() -> None:
    report = _completed()
    report["evaluation"]["outcomes"]["by_status"]["EVALUATED"] = None
    assert "evaluation.outcomes.by_status.EVALUATED must be an integer >= 0" in (
        published_problems(report)
    )


def _empty_collections() -> Iterator[tuple[str, dict[str, Any]]]:
    for name, request in REQUESTS.items():
        yield name, run_integrated(request).as_dict()


def test_valid_empty_collections_and_nullable_fields_stay_valid() -> None:
    seen_empty_cases = seen_null_mean = False
    for name, report in _empty_collections():
        assert published_problems(report) == [], name
        seen_empty_cases |= report["cases"] == []
        seen_null_mean |= report["scoring"] is not None and report["scoring"]["mean"] is None
    assert seen_empty_cases
    rejected = reverify(
        dataclasses.replace(
            run_integrated(REQUESTS[DONE]),
            observations=(),
        )
    ).as_dict()
    assert rejected["status"] == "REJECTED"
    assert rejected["cases"] == []
    assert published_problems(rejected) == []


def test_the_validator_checks_form_not_truth() -> None:
    # documented guarantee boundary: a well-formed report with false values passes
    # the form check; only the verification in publish_verified ties it to a run
    report = _completed()
    report["evaluation"]["safety"]["violations"] = 7
    assert published_problems(report) == []


# ---------------------------------------------------------------- W39-H matrix

# every supported publication entry point, and what each returns for the admitted
# complete run, by hand: the W35 digest, the completed status, the mean of 1
ENTRY_POINTS: dict[str, Callable[[IntegratedRun], Any]] = {
    "as_dict": lambda r: r.as_dict(),
    "body": lambda r: r.body(),
    "reproducibility_digest": lambda r: r.reproducibility_digest,
    "publish_verified": lambda r: publish_verified(r).as_dict(),
    "render_verified": render_verified,
}


def _admitted(name: str, value: Any) -> None:
    if name == "reproducibility_digest":
        assert value == DONE_DIGEST
    elif name == "render_verified":
        assert "Status: STAGES_COMPLETED (stages only; nothing is accepted)" in value
        assert "  mean 1 (bounds 1..1)" in value
    else:
        assert value["status"] == "STAGES_COMPLETED"
        assert value["integrity"]["ok"] is True
        assert value["scoring"]["mean"] == "1"
        assert value["tool_proposals"]["unmet"] == []
        if name != "body":
            assert value["reproducibility_digest"] == DONE_DIGEST


@pytest.mark.parametrize("name", sorted(ENTRY_POINTS))
def test_matrix_coherent_acquisition_and_ownership(name: str) -> None:
    availability, policy = _a0(), _p0()
    run = run_integrated(_request(availability, policy))
    _mutate_everything(availability, policy)
    _admitted(name, ENTRY_POINTS[name](run))


@pytest.mark.parametrize("name", sorted(ENTRY_POINTS))
def test_matrix_current_content_verification(name: str) -> None:
    run = run_integrated(REQUESTS[DONE])
    fake = model.Finding(
        model.FindingCode.SAFETY_VIOLATION,
        "execution",
        "an unauthorized change was reported: ABORTED_SAFETY",
        run.request.case_ids[0],
    )
    stale = dataclasses.replace(run, findings=(*run.findings, fake))
    with pytest.raises(PublicationError, match="the stored integrity verdict does not apply"):
        ENTRY_POINTS[name](stale)
    assert reverify(stale).status is PipelineStatus.REJECTED


@pytest.mark.parametrize("name", sorted(ENTRY_POINTS))
def test_matrix_interval_through_every_entry_point(name: str) -> None:
    value = ENTRY_POINTS[name](_incomplete((0,)))
    if name == "reproducibility_digest":
        assert value.startswith("sha256:")
        assert len(value) == len("sha256:") + 64
    elif name == "render_verified":
        assert "  difference -0.3333333333333333; bounds [-0.5, 0.0]" in value.splitlines()
    else:
        assert value["comparison"]["primary_bounds"] == [-0.5, 0.0]


@pytest.mark.parametrize("name", ["as_dict", "body", "publish_verified"])
def test_matrix_returned_output_is_not_internal_state(name: str) -> None:
    run = run_integrated(REQUESTS[DONE])
    first = ENTRY_POINTS[name](run)
    first["status"] = "BLOCKED"
    first["scoring"]["mean"] = "0"
    first["tool_proposals"]["unmet"].append(EDIT)
    _admitted(name, ENTRY_POINTS[name](run))


def test_matrix_withheld_population_and_provenance_limits_are_unchanged() -> None:
    # a rejected run still withholds every derived section, and nothing claims
    # authentication: the digest is internal consistency only
    report = reverify(
        dataclasses.replace(run_integrated(REQUESTS[DONE]), observations=())
    ).as_dict()
    assert report["status"] == "REJECTED"
    assert (report["evaluation"], report["scoring"], report["comparison"]) == (None, None, None)
    assert report["integrity"]["evidence_authenticated"] is False
    assert report["acceptance"]["formal_acceptance"] is False
