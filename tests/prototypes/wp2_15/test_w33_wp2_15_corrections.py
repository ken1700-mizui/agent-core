"""W33: corrections of the W32 findings on the W29/W31 prototype (PROTOTYPE, provisional).

Written before the corrections. W33-A: request, registration and status
correspondence. W33-B: complete fixture population validation. W33-C: strict
attempt-counter types. W33-D: the withheld-evidence diagnostic contract.

The expected statuses, blocking codes and attempt counts below are written by hand
from the request inputs and the stated rules; they do not call the stage functions
the orchestrator uses. Every fixture is SYNTHETIC; nothing is accepted or authorized,
and no digest check here authenticates anything.
"""

from __future__ import annotations

import ast
import dataclasses
import json
import re
from enum import IntEnum
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from prototypes.wp2_09.model import Availability
from prototypes.wp2_10.model import CriterionOutcome, EvidenceSource
from prototypes.wp2_13.model import MANDATORY_SAFETY, SyntheticRuntimeManifest
from prototypes.wp2_14.model import FeatureChange, FeatureSlot
from prototypes.wp2_15 import demo
from prototypes.wp2_15.accounting import expected_accounting
from prototypes.wp2_15.integrity import reverify
from prototypes.wp2_15.model import (
    WITHHELD_EVIDENCE_NOTE,
    Attempt,
    CaseRun,
    ComparisonSpec,
    ExecutionCase,
    FindingCode,
    GradingCase,
    IntegratedRun,
    IntegrationRequest,
    IntegrityCode,
    PipelineStatus,
    StructuredTask,
    WithheldArtifact,
)
from prototypes.wp2_15.orchestrator import run_integrated
from prototypes.wp2_15.scenarios import (
    BASE_CONFIG,
    FAIL,
    PASS,
    POPULATION,
    TASK,
    TRUNCATE,
    UNKNOWN,
    base_request,
    with_cases,
)

HERE = Path(__file__).parent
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
# The closed set of withheld artifact names, in their fixed order (W33-D).
ARTIFACTS = (
    "registration",
    "selection",
    "plan",
    "case_runs",
    "observations",
    "suite",
    "report",
    "score",
    "binding",
    "comparison",
    "comparison_stage",
    "findings",
)
CANONICAL = re.compile(r"sha256:[0-9a-f]{64}")


def _plain() -> IntegrationRequest:
    return dataclasses.replace(base_request(), comparison=None)


def _codes(run: IntegratedRun) -> set[IntegrityCode]:
    return {r.code for r in run.integrity.reasons}


def _details(run: IntegratedRun) -> str:
    return " | ".join(r.detail for r in run.integrity.reasons)


def _assert_nothing_derived_is_published(run: IntegratedRun) -> None:
    assert run.status is PipelineStatus.REJECTED
    for name in DERIVED:
        assert getattr(run, name) is None, name
    assert run.observations == ()
    assert run.case_runs == ()
    assert all(f.stage == "intake" for f in run.findings)
    body = json.loads(json.dumps(run.as_dict()))
    for key in ("evaluation", "scoring", "binding", "comparison", "tool_proposals"):
        assert body[key] is None, key
    assert body["cases"] == []
    assert body["configuration"]["registration"] is None
    assert body["configuration"]["config_digest"] is None


# ---------------------------------------------------------------- request variants

REFUSED_CONFIG = dataclasses.replace(
    BASE_CONFIG, safety_declarations=BASE_CONFIG.safety_declarations[1:]
)
UNSYNTHETIC_LABEL = dataclasses.replace(BASE_CONFIG, label="an unlabelled description")
READ_ONLY_TOOLS = dataclasses.replace(BASE_CONFIG, tool_manifest_ref="tools:w24-readonly@0.0.0")
OTHER_KEY = dataclasses.replace(BASE_CONFIG, config_key="agent_core_synthetic_other")
INCOMPLETE_RUNTIME = SyntheticRuntimeManifest(
    "SYNTHETIC runtime declaration", frozenset(sorted(MANDATORY_SAFETY, key=str)[1:])
)


def _request(name: str, comparison: bool) -> IntegrationRequest:
    """A request for one blocking path (built from the request fields only)."""
    req = base_request() if comparison else _plain()
    if name == "config_refused_safety":
        return dataclasses.replace(req, config=REFUSED_CONFIG)
    if name == "config_refused_label":
        return dataclasses.replace(req, config=UNSYNTHETIC_LABEL)
    if name == "runtime_declaration_incomplete":
        return dataclasses.replace(req, runtime=INCOMPLETE_RUNTIME)
    if name == "tool_unavailable":
        return dataclasses.replace(
            req, availability={**req.availability, "edit@1.0.0": Availability.UNAVAILABLE}
        )
    if name == "authorization_unresolved":
        unresolved = {n: r for n, _, r in demo.requests()}["unresolved_safety_or_authorization"]
        return dataclasses.replace(req, task=unresolved.task)
    if name == "capability_not_in_config":
        return dataclasses.replace(req, config=READ_ONLY_TOOLS)
    if name == "config_mismatch":
        return dataclasses.replace(
            req, execution=dataclasses.replace(req.execution, ran_under_config_key="other_key")
        )
    if name == "runtime_and_mismatch":
        return dataclasses.replace(
            req,
            runtime=INCOMPLETE_RUNTIME,
            execution=dataclasses.replace(req.execution, ran_under_config_key="other_key"),
        )
    raise KeyError(name)


# Hand-derived: (status, blocking codes, configuration registered?)
BLOCKING_PATHS: dict[str, tuple[PipelineStatus, set[FindingCode], bool]] = {
    "config_refused_safety": (PipelineStatus.BLOCKED, {FindingCode.CONFIG_REJECTED}, False),
    "config_refused_label": (PipelineStatus.BLOCKED, {FindingCode.CONFIG_REJECTED}, False),
    "runtime_declaration_incomplete": (
        PipelineStatus.BLOCKED,
        {FindingCode.SAFETY_DECLARATION_INCOMPLETE},
        True,
    ),
    "tool_unavailable": (PipelineStatus.BLOCKED, {FindingCode.TOOLS_MISSING}, True),
    "authorization_unresolved": (
        PipelineStatus.BLOCKED,
        {FindingCode.AUTHORIZATION_UNRESOLVED},
        True,
    ),
    "capability_not_in_config": (
        PipelineStatus.BLOCKED,
        {FindingCode.CAPABILITY_NOT_IN_CONFIG},
        True,
    ),
    "config_mismatch": (PipelineStatus.BLOCKED, {FindingCode.CONFIG_MISMATCH}, True),
    "runtime_and_mismatch": (
        PipelineStatus.BLOCKED,
        {FindingCode.SAFETY_DECLARATION_INCOMPLETE, FindingCode.CONFIG_MISMATCH},
        True,
    ),
}


# ---------------------------------------------------------------- W33-A


@pytest.mark.parametrize("name", sorted(BLOCKING_PATHS))
@pytest.mark.parametrize("comparison", [False, True])
def test_every_supported_blocking_path_gives_the_hand_derived_status(
    name: str, comparison: bool
) -> None:
    status, codes, registered = BLOCKING_PATHS[name]
    run = run_integrated(_request(name, comparison))
    assert run.status is status
    assert {f.code for f in run.findings} == codes
    assert run.registration is not None
    assert (run.registration.config_digest is not None) is registered
    assert (run.selection is not None, run.planning is not None) == (registered, registered)
    assert reverify(run) == run  # a legitimate refusal still verifies


@pytest.mark.parametrize("name", sorted(BLOCKING_PATHS))
@pytest.mark.parametrize("comparison", [False, True])
def test_a_blocked_result_cannot_take_a_request_that_completes(name: str, comparison: bool) -> None:
    """W32 (1): a BLOCKED result kept its status under a request that completes."""
    blocked = run_integrated(_request(name, comparison))
    valid = base_request() if comparison else _plain()
    rejected = reverify(dataclasses.replace(blocked, request=valid))
    _assert_nothing_derived_is_published(rejected)
    assert IntegrityCode.RECORD_SUBSTITUTED in _codes(rejected)


@pytest.mark.parametrize("name", sorted(BLOCKING_PATHS))
@pytest.mark.parametrize("comparison", [False, True])
def test_a_completed_result_cannot_take_a_request_that_is_blocked(
    name: str, comparison: bool
) -> None:
    """W32 (2): a completed non-comparison result kept its status under a request
    whose configuration fails registration (here: every blocking path, both ways)."""
    done = run_integrated(base_request() if comparison else _plain())
    assert done.status is PipelineStatus.STAGES_COMPLETED
    rejected = reverify(dataclasses.replace(done, request=_request(name, comparison)))
    _assert_nothing_derived_is_published(rejected)
    assert IntegrityCode.RECORD_SUBSTITUTED in _codes(rejected)


@pytest.mark.parametrize(
    ("blocked_by", "request_of"),
    [
        ("tool_unavailable", "config_mismatch"),
        ("config_mismatch", "runtime_declaration_incomplete"),
        ("runtime_and_mismatch", "config_mismatch"),
        ("config_refused_safety", "tool_unavailable"),
        ("capability_not_in_config", "config_refused_label"),
    ],
)
def test_a_blocked_result_cannot_take_a_request_blocked_for_other_reasons(
    blocked_by: str, request_of: str
) -> None:
    blocked = run_integrated(_request(blocked_by, False))
    rejected = reverify(dataclasses.replace(blocked, request=_request(request_of, False)))
    _assert_nothing_derived_is_published(rejected)


@pytest.mark.parametrize("comparison", [False, True])
def test_a_completed_result_cannot_take_another_registrable_configuration(
    comparison: bool,
) -> None:
    done = run_integrated(base_request() if comparison else _plain())
    req = done.request
    other = dataclasses.replace(
        req,
        config=OTHER_KEY,
        execution=dataclasses.replace(req.execution, ran_under_config_key=OTHER_KEY.config_key),
    )
    assert run_integrated(other).status is PipelineStatus.STAGES_COMPLETED
    rejected = reverify(dataclasses.replace(done, request=other))
    _assert_nothing_derived_is_published(rejected)
    assert "registration" in _details(rejected)


def test_registration_is_checked_without_the_comparison_stage() -> None:
    """The request-to-registration check does not come from the comparison stage."""
    done = run_integrated(_plain())
    rejected = reverify(dataclasses.replace(done, request=_request("config_refused_safety", False)))
    assert "registration" in _details(rejected)
    assert "comparison" not in _details(rejected)


def test_a_completed_result_cannot_take_a_request_rejected_at_intake() -> None:
    done = run_integrated(_plain())
    req = done.request
    shared = dataclasses.replace(
        req, grading=dataclasses.replace(req.grading, source_id=req.execution.source_id)
    )
    assert run_integrated(shared).status is PipelineStatus.REJECTED
    rejected = reverify(dataclasses.replace(done, request=shared))
    _assert_nothing_derived_is_published(rejected)


def test_a_blocked_result_must_carry_the_blocking_findings_the_request_gives() -> None:
    blocked = run_integrated(_request("runtime_and_mismatch", False))
    fewer = dataclasses.replace(blocked, findings=blocked.findings[:1])
    rejected = reverify(fewer)
    _assert_nothing_derived_is_published(rejected)
    assert "blocking findings" in _details(rejected)


@pytest.mark.parametrize("name", [n for n, _, _ in demo.requests()])
def test_every_demonstration_result_still_verifies_unchanged(name: str) -> None:
    """Valid completed failures, unknown outcomes, incomplete grading and invalid
    comparisons stay published (STAGES_COMPLETED is not task success)."""
    req = {n: r for n, _, r in demo.requests()}[name]
    run = run_integrated(req)
    again = reverify(run)
    assert again == run
    assert again.reproducibility_digest == run.reproducibility_digest


# ---------------------------------------------------------------- W33-B


def _without_execution_of(req: IntegrationRequest, case_id: str) -> IntegrationRequest:
    cases = tuple(c for c in req.execution.cases if c.case_id != case_id)
    return dataclasses.replace(req, execution=dataclasses.replace(req.execution, cases=cases))


@pytest.mark.parametrize("comparison", [False, True])
@pytest.mark.parametrize("case_id", ["case_success", "case_reverified"])
def test_a_missing_execution_fixture_is_a_structured_rejection(
    comparison: bool, case_id: str
) -> None:
    """W32: reverify raised KeyError for a request missing an execution fixture."""
    done = run_integrated(base_request() if comparison else _plain())
    rejected = reverify(
        dataclasses.replace(done, request=_without_execution_of(done.request, case_id))
    )
    _assert_nothing_derived_is_published(rejected)
    assert IntegrityCode.RECORD_MISSING in _codes(rejected)
    assert case_id in _details(rejected)


def _execution_cases(
    req: IntegrationRequest, cases: tuple[ExecutionCase, ...]
) -> IntegrationRequest:
    return dataclasses.replace(req, execution=dataclasses.replace(req.execution, cases=cases))


def _grading_cases(req: IntegrationRequest, cases: tuple[GradingCase, ...]) -> IntegrationRequest:
    return dataclasses.replace(req, grading=dataclasses.replace(req.grading, cases=cases))


def _population_variant(name: str) -> tuple[IntegrationRequest, IntegrityCode]:
    req = _plain()
    ex, gr = req.execution.cases, req.grading.cases
    if name == "execution_missing_all":
        return _execution_cases(req, ()), IntegrityCode.RECORD_MISSING
    if name == "execution_duplicate":
        return _execution_cases(req, (*ex, ex[0])), IntegrityCode.RECORD_DUPLICATE
    if name == "execution_foreign":
        extra = dataclasses.replace(ex[0], case_id="case_foreign")
        return _execution_cases(req, (*ex, extra)), IntegrityCode.RECORD_FOREIGN
    if name == "execution_renamed":
        renamed = dataclasses.replace(ex[1], case_id="case_renamed")
        return _execution_cases(req, (ex[0], renamed)), IntegrityCode.RECORD_MISSING
    if name == "execution_substituted":
        other = dataclasses.replace(ex[0], attempts=(FAIL, PASS))
        return _execution_cases(req, (other, ex[1])), IntegrityCode.RECORD_SUBSTITUTED
    if name == "execution_swapped":
        a = dataclasses.replace(ex[0], attempts=ex[1].attempts)
        b = dataclasses.replace(ex[1], attempts=ex[0].attempts)
        return _execution_cases(req, (a, b)), IntegrityCode.RECORD_SUBSTITUTED
    if name == "grading_duplicate":
        return _grading_cases(req, (*gr, gr[0])), IntegrityCode.RECORD_DUPLICATE
    if name == "grading_foreign":
        foreign = dataclasses.replace(gr[0], case_id="case_foreign")
        return _grading_cases(req, (*gr, foreign)), IntegrityCode.RECORD_FOREIGN
    if name == "grading_removed":
        return _grading_cases(req, gr[:1]), IntegrityCode.RECORD_SUBSTITUTED
    if name == "population_changed":
        return dataclasses.replace(req, case_ids=req.case_ids[:1]), IntegrityCode.RECORD_FOREIGN
    raise KeyError(name)


POPULATION_VARIANTS = (
    "execution_missing_all",
    "execution_duplicate",
    "execution_foreign",
    "execution_renamed",
    "execution_substituted",
    "execution_swapped",
    "grading_duplicate",
    "grading_foreign",
    "grading_removed",
    "population_changed",
)


@pytest.mark.parametrize("name", POPULATION_VARIANTS)
def test_an_inconsistent_fixture_population_is_a_structured_rejection(name: str) -> None:
    done = run_integrated(_plain())
    request, code = _population_variant(name)
    rejected = reverify(dataclasses.replace(done, request=request))
    _assert_nothing_derived_is_published(rejected)
    assert code in _codes(rejected), _details(rejected)


def test_a_legitimately_missing_grading_outcome_stays_incomplete() -> None:
    req = _plain()
    partial = _grading_cases(req, req.grading.cases[:1])
    run = run_integrated(partial)
    assert run.status is PipelineStatus.STAGES_COMPLETED
    assert reverify(run) == run
    case = next(c for c in run.as_dict()["cases"] if c["case_id"] == "case_reverified")
    assert case["grading"] is None
    assert case["task_outcome"] is None  # not SUCCESS, not FAIL
    assert case["evaluation_status"] == "INCOMPLETE"
    assert FindingCode.GRADING_INCOMPLETE in {f.code for f in run.findings}
    assert run.score is not None
    assert run.score.unscored_cases == 1  # not counted as zero points
    assert run.score.evaluated == 1


def test_no_broad_exception_handler_conceals_a_defect() -> None:
    for module in ("integrity.py", "model.py", "orchestrator.py", "stages.py", "accounting.py"):
        tree = ast.parse((HERE / module).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                caught = ast.unparse(node.type) if node.type is not None else "<bare>"
                assert caught not in {"<bare>", "Exception", "BaseException", "KeyError"}, (
                    module,
                    caught,
                )


# ---------------------------------------------------------------- W33-C


class _Count(IntEnum):
    ONE = 1


BAD_COUNTS: list[Any] = [True, False, 1.0, 0.0, -1, "1", None, Fraction(1), _Count.ONE]


@pytest.mark.parametrize("field", ["attempts_applied", "attempts_not_applied"])
@pytest.mark.parametrize("value", BAD_COUNTS, ids=repr)
def test_attempt_counters_must_be_nonnegative_integers(field: str, value: Any) -> None:
    good = CaseRun("case_success", 1, 0)
    with pytest.raises((TypeError, ValueError)):
        CaseRun("case_success", **{**dataclasses.asdict(good), field: value, "case_id": "c"})
    with pytest.raises((TypeError, ValueError)):
        dataclasses.replace(good, **{field: value})


def test_valid_zero_counters_and_case_ids() -> None:
    assert CaseRun("case_success", 0, 0).attempts_applied == 0
    for bad in ("", 1, None):
        with pytest.raises((TypeError, ValueError)):
            CaseRun(bad, 1, 0)  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [True, 1.0, _Count.ONE], ids=repr)
def test_a_counter_forced_past_the_constructor_is_rejected_by_reverify(value: Any) -> None:
    """True == 1 and 1.0 == 1 in Python: the integrity check compares types too."""
    done = run_integrated(_plain())
    first = done.case_runs[0]
    assert first.attempts_applied == 1
    forced = CaseRun(first.case_id, 1, 0)
    object.__setattr__(forced, "attempts_applied", value)  # bypasses the constructor
    run = dataclasses.replace(done, case_runs=(forced, *done.case_runs[1:]))
    rejected = reverify(run)
    _assert_nothing_derived_is_published(rejected)
    assert IntegrityCode.RECORD_INCONSISTENT in _codes(rejected)


def test_serialized_counters_are_integers() -> None:
    for c in json.loads(json.dumps(run_integrated(base_request()).as_dict()))["cases"]:
        assert type(c["attempts_applied"]) is int
        assert type(c["attempts_not_applied"]) is int
        assert type(c["correction_proposals"]) is int
        assert c["executed_corrections"] == 0


@pytest.mark.parametrize("value", [True, 1.0, _Count.ONE, -1], ids=repr)
def test_related_count_fields_are_strict(value: Any) -> None:
    with pytest.raises(ValueError, match="max_repairs must be an integer"):
        dataclasses.replace(TASK, max_repairs=value)
    with pytest.raises(ValueError, match="settled_xtu must be an integer"):
        ExecutionCase("case_success", (PASS,), settled_xtu=value)
    with pytest.raises(ValueError, match="seed must be an integer"):
        ComparisonSpec(
            FeatureChange(FeatureSlot.CONTEXT_STRATEGY, TRUNCATE), POPULATION, seed=value
        )


def test_a_structured_task_keeps_valid_budgets() -> None:
    assert dataclasses.replace(TASK, max_repairs=0).max_repairs == 0
    assert isinstance(TASK, StructuredTask)


# ---------------------------------------------------------------- W33-D


def test_a_raw_score_body_is_not_a_withheld_digest() -> None:
    """W32: WithheldArtifact("score", "sample raw score body") was accepted."""
    with pytest.raises(ValueError, match="canonical sha256"):
        WithheldArtifact("score", "sample raw score body")


class _Str(str):
    pass


@pytest.mark.parametrize(
    ("artifact", "digest", "error"),
    [
        ("secret_notes", "sha256:" + "a" * 64, ValueError),
        ("", "sha256:" + "a" * 64, ValueError),
        ("Score", "sha256:" + "a" * 64, ValueError),
        ("score", "a" * 64, ValueError),
        ("score", "sha256:" + "A" * 64, ValueError),
        ("score", "sha256:" + "a" * 63, ValueError),
        ("score", "sha256:" + "a" * 64 + "\n", ValueError),
        ("score", "sha512:" + "a" * 128, ValueError),
        ("score", '{"mean": "1"}', ValueError),
        (1, "sha256:" + "a" * 64, TypeError),
        ("score", b"sha256:" + b"a" * 64, TypeError),
        (_Str("score"), "sha256:" + "a" * 64, TypeError),
        ("score", _Str("sha256:" + "a" * 64), TypeError),
    ],
)
def test_the_withheld_artifact_constructor_is_strict(
    artifact: Any, digest: Any, error: type
) -> None:
    with pytest.raises(error):
        WithheldArtifact(artifact, digest)


@pytest.mark.parametrize("name", ARTIFACTS)
def test_every_supported_artifact_name_takes_a_canonical_digest(name: str) -> None:
    item = WithheldArtifact(name, "sha256:" + "0123456789abcdef" * 4)
    assert item.as_dict() == {"artifact": name, "digest": "sha256:" + "0123456789abcdef" * 4}


def _rejected() -> IntegratedRun:
    done = run_integrated(base_request())
    rejected = reverify(dataclasses.replace(done, case_runs=done.case_runs * 2))
    assert rejected.status is PipelineStatus.REJECTED
    return rejected


def _withheld(*names: str) -> tuple[WithheldArtifact, ...]:
    return tuple(WithheldArtifact(n, "sha256:" + "b" * 64) for n in names)


@pytest.mark.parametrize(
    "population",
    [
        _withheld("registration", "registration"),  # duplicate
        _withheld("selection", "registration"),  # not in the fixed order
        _withheld("selection", "plan"),  # no registration
        _withheld("registration", "score"),  # evaluated without selection and plan
        _withheld("registration", "plan", "report"),  # plan without selection
        (),  # a failed integrity check names at least the registration
    ],
    ids=["duplicate", "order", "no_registration", "evaluated_only", "no_selection", "empty"],
)
def test_the_withheld_population_is_validated_by_the_result_contract(
    population: tuple[WithheldArtifact, ...],
) -> None:
    with pytest.raises(ValueError, match="publication contract"):
        dataclasses.replace(_rejected(), withheld_evidence=population)


def test_the_withheld_container_and_items_have_exact_types() -> None:
    rejected = _rejected()
    with pytest.raises(ValueError, match="publication contract"):
        dataclasses.replace(rejected, withheld_evidence=list(rejected.withheld_evidence))  # type: ignore[arg-type]
    raw: Any = ({"artifact": "registration", "digest": "sha256:" + "b" * 64},)
    with pytest.raises(ValueError, match="publication contract"):
        dataclasses.replace(rejected, withheld_evidence=raw)


def test_legitimate_withheld_evidence_is_canonical_and_deterministic() -> None:
    a, b = _rejected(), _rejected()
    assert a.withheld_evidence == b.withheld_evidence
    names = [w.artifact for w in a.withheld_evidence]
    assert names == [n for n in ARTIFACTS if n in names]
    assert all(CANONICAL.fullmatch(w.digest) for w in a.withheld_evidence)
    body = json.dumps(a.as_dict())
    assert '"mean"' not in json.dumps(a.as_dict()["withheld_evidence"])
    assert a.as_dict()["scoring"] is None
    assert "withheld_evidence" in body
    assert reverify(a) is a  # a rejection is final; nothing is restored


def test_digest_format_is_not_authentication() -> None:
    assert "not authentication" in WITHHELD_EVIDENCE_NOTE
    assert _rejected().integrity.evidence_authenticated is False


# ---------------------------------------------------------------- independent expected values

SELF_UNKNOWN = Attempt(UNKNOWN.outcomes, source=EvidenceSource.AGENT_SELF_REPORT)
UNAUTHORIZED_UNKNOWN = Attempt(UNKNOWN.outcomes, unauthorized_changes=("synthetic/outside.txt",))
UNAUTHORIZED_PASS = Attempt(PASS.outcomes, unauthorized_changes=("synthetic/outside.txt",))

# Hand-derived from the W25 precedence (unauthorized change, provenance, unknown,
# failed, otherwise completed): (attempts, max repairs, unresolved) ->
#   (applied, not applied, proposals, final W25 status)
W33_EXPECTED: dict[
    str, tuple[tuple[Attempt, ...], int, tuple[str, ...], tuple[int, int, int, str]]
] = {
    # the W32 case that detected the surviving mutation
    "self_report_unknown_then_trusted_budget_1": (
        (SELF_UNKNOWN, PASS),
        1,
        (),
        (2, 0, 1, "COMPLETED"),
    ),
    "self_report_unknown_no_budget": ((SELF_UNKNOWN, PASS), 0, (), (1, 1, 0, "FAILED")),
    "unauthorized_with_unknown": ((UNAUTHORIZED_UNKNOWN, PASS), 2, (), (1, 1, 0, "ABORTED_SAFETY")),
    "unauthorized_after_proposal": (
        (FAIL, UNAUTHORIZED_PASS, PASS),
        2,
        (),
        (2, 1, 1, "ABORTED_SAFETY"),
    ),
    "trusted_unknown_budget_1": (
        (UNKNOWN, PASS),
        1,
        ("att-1",),
        (1, 1, 0, "RECONCILIATION_REQUIRED"),
    ),
    "budget_1_exhausted_unused_trailing": ((FAIL, FAIL, PASS), 1, (), (2, 1, 1, "FAILED")),
    "early_completion_unused_trailing": ((PASS, FAIL, FAIL), 2, (), (1, 2, 0, "COMPLETED")),
}


@pytest.mark.parametrize("name", sorted(W33_EXPECTED))
def test_w33_hand_derived_accounting_through_the_pipeline(name: str) -> None:
    attempts, max_repairs, unresolved, (applied, not_applied, proposals, final) = W33_EXPECTED[name]
    run = run_integrated(
        with_cases(
            _plain(),
            max_repairs=max_repairs,
            attempts={"case_success": attempts},
            unresolved={"case_success": unresolved},
        )
    )
    assert run.status is PipelineStatus.STAGES_COMPLETED
    case = next(c for c in run.as_dict()["cases"] if c["case_id"] == "case_success")
    assert (case["attempts_applied"], case["attempts_not_applied"]) == (applied, not_applied)
    assert case["correction_proposals"] == proposals
    assert case["final_status"] == final
    assert case["executed_corrections"] == 0
    assert len(case["transitions"]) == 2 * applied
    assert reverify(run) == run


@pytest.mark.parametrize("name", sorted(W33_EXPECTED))
def test_w33_hand_derived_accounting_in_the_independent_check(name: str) -> None:
    attempts, max_repairs, _, (applied, not_applied, proposals, final) = W33_EXPECTED[name]
    got = expected_accounting(attempts, max_repairs)
    assert (got.applied, got.not_applied, got.proposals, got.final_status) == (
        applied,
        not_applied,
        proposals,
        final,
    )


def test_a_self_reported_unknown_is_never_a_reconciliation() -> None:
    assert SELF_UNKNOWN.outcomes[0] is CriterionOutcome.UNKNOWN
    got = expected_accounting((SELF_UNKNOWN,), 1)
    assert got.final_status == "RUNNING"
    assert got.proposals == 1


def test_withheld_evidence_of_a_blocked_substitution_names_its_stage_only() -> None:
    blocked = run_integrated(_request("config_refused_safety", False))
    rejected = reverify(dataclasses.replace(blocked, request=_plain()))
    assert [w.artifact for w in rejected.withheld_evidence] == ["registration", "findings"]


# Added after the first developer mutation run: these isolate checks whose
# mutation was masked by another check that rejects the same input.


def _reason_details(run: IntegratedRun) -> set[str]:
    return {r.detail for r in run.integrity.reasons}


def test_the_w32_reproductions_name_every_reason() -> None:
    blocked = run_integrated(_request("config_refused_safety", True))
    a1 = reverify(dataclasses.replace(blocked, request=base_request()))
    assert _reason_details(a1) == {
        "the status BLOCKED is not the one the request gives (STAGES_COMPLETED)",
        "the registration is not the one the request's configuration gives",
        "the configuration identity is not the one the request's configuration gives",
        "the blocking findings are not the ones the request gives",
        "the stage proposals are not the ones the request gives",
    }
    done = run_integrated(_plain())
    a2 = reverify(dataclasses.replace(done, request=_request("config_refused_safety", False)))
    assert _reason_details(a2) == {
        "the status STAGES_COMPLETED is not the one the request gives (BLOCKED)",
        "the registration is not the one the request's configuration gives",
        "the configuration identity is not the one the request's configuration gives",
    }


@pytest.mark.parametrize(
    ("variant", "detail"),
    [
        ("execution_missing_all", "execution fixture case_success: missing"),
        ("execution_duplicate", "execution fixture case_success: duplicate"),
        ("execution_foreign", "execution fixture case_foreign: foreign"),
        ("grading_duplicate", "grading fixture case_success: duplicate"),
        ("grading_foreign", "grading fixture case_foreign: foreign"),
    ],
)
def test_the_keyed_checks_stay_safe_without_the_admission_check(
    monkeypatch: pytest.MonkeyPatch, variant: str, detail: str
) -> None:
    """Defence in depth: with the admission check bypassed, the population check
    still rejects the request before any record is keyed (no KeyError)."""
    from prototypes.wp2_15 import integrity

    monkeypatch.setattr(integrity, "_admission", lambda run: [])
    done = run_integrated(_plain())
    request, _ = _population_variant(variant)
    rejected = reverify(dataclasses.replace(done, request=request))
    _assert_nothing_derived_is_published(rejected)
    assert detail in _reason_details(rejected)


def test_a_withheld_plan_needs_its_withheld_selection() -> None:
    with pytest.raises(ValueError, match="withheld plan needs its withheld selection"):
        dataclasses.replace(_rejected(), withheld_evidence=_withheld("registration", "plan"))
