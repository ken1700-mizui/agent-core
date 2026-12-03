"""W28: bounded synthetic tests of the WP2-14 feature-comparison PROTOTYPE
(provisional; a mock demonstration and interface design under the gate
fallback). Not WP2-14, not accepted, not connected to any execution path.
Nothing runs a model, a tool, a grader, a Sandbox or a benchmark. A
constructed synthetic difference is not evidence of an AI improvement.
"""

from __future__ import annotations

import ast
import dataclasses
import io
import json
from contextlib import redirect_stdout
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.evaluation import TaskOutcome
from prototypes.wp2_13.catalog import synthetic_catalog
from prototypes.wp2_13.model import (
    MANDATORY_SAFETY,
    ConditionSet,
    ConfigDescription,
    ConfigRole,
    SyntheticRuntimeManifest,
)
from prototypes.wp2_13.pipeline import CRITERIA
from prototypes.wp2_13.registry import ConfigRegistry
from prototypes.wp2_13.responder import SyntheticResponder
from prototypes.wp2_14 import demo
from prototypes.wp2_14.behavior import UnsupportedBehaviorError, context_view
from prototypes.wp2_14.comparator import FeatureComparator, classify_pair
from prototypes.wp2_14.correspondence import verify_run
from prototypes.wp2_14.memory import (
    CrossScopeError,
    FakeMemory,
    MemoryQueryRequest,
    MemoryRecord,
    ScopeNotAuthorizedError,
    SyntheticRuntimeContext,
)
from prototypes.wp2_14.model import (
    PERMITTED_SLOTS,
    SYNTHETIC_NOTICE,
    ComparisonOutcome,
    DeclaredRun,
    FeatureChange,
    FeatureComparisonResult,
    FeatureSlot,
    ReasonCode,
    RunInputs,
)
from prototypes.wp2_14.runner import (
    CATALOG_AVAILABILITY,
    GRADER_VERSION,
    FeatureCase,
    RunRecord,
    RunRefusedError,
    execute,
    inference_ref,
    order_cases,
    population_digest,
    seal,
)

POLICY = "model:synthetic-rule-policy@0.0.0"
V1 = "context:v1-synthetic@0.0.0"
TRUNCATE = "context:truncate-oldest@0.0.0"
SEEDED = "order:synthetic-seeded@0.0.0"
AS_LISTED = "order:synthetic-as-listed@0.0.0"
RUNTIME = SyntheticRuntimeManifest("SYNTHETIC runtime declaration", frozenset(MANDATORY_SAFETY))
RESPONDER = SyntheticResponder(POLICY, Fraction(0))

BASE = ConfigDescription(
    config_key="agent_core_synthetic",
    role=ConfigRole.AGENT_CORE,
    label="SYNTHETIC agent core description",
    model_profile_ref=POLICY,
    context_strategy_ref=V1,
    planning_strategy_ref="planning:v1-synthetic@0.0.0",
    verification_strategy_ref="verification:w25-loop-synthetic@0.0.0",
    prompt_template_ref="prompt:synthetic@0.0.0",
    tool_manifest_ref="tools:w24-mock@0.0.0",
    sandbox_profile_ref="sandbox:synthetic-profile@0.0.0",
    safety_declarations=tuple(sorted(MANDATORY_SAFETY)),
)
OLD = ("fact:retry-limit", "noise:a", "noise:b")  # the required fact is old
RECENT = ("noise:a", "fact:retry-limit")


def _case(case_id: str, cluster: str, history: tuple[str, ...], **kw: Any) -> FeatureCase:
    return FeatureCase(case_id, cluster, "s1", (history, history), 1, **kw)


CASES = (
    _case("old_1", "c1", OLD),
    _case("old_2", "c1", OLD),
    _case("recent_1", "c2", RECENT),
    _case("recent_2", "c2", RECENT),
)


@dataclasses.dataclass
class World:
    registry: ConfigRegistry
    comparator: FeatureComparator
    base: str
    candidate: str
    candidate_config: ConfigDescription


def _world() -> World:
    registry = ConfigRegistry(synthetic_catalog())
    comparator = FeatureComparator(registry, synthetic_catalog())
    base = registry.register(BASE).config_digest
    built = comparator.build(BASE, FeatureChange(FeatureSlot.CONTEXT_STRATEGY, TRUNCATE))
    assert built.candidate is not None
    candidate = registry.register(built.candidate).config_digest
    assert base is not None
    assert candidate is not None
    return World(registry, comparator, base, candidate, built.candidate)


def _inputs(config_digest: str, **changes: Any) -> RunInputs:
    base = RunInputs(
        config_digest=config_digest,
        seed=7,
        ordering_policy_ref=SEEDED,
        time_limit_ms=60_000,
        token_budget=10_000,
        xtu_budget=1_000,
        human_intervention="NONE",
        grader_version=GRADER_VERSION,
    )
    return dataclasses.replace(base, **changes)


def _declare(
    world: World, inputs: RunInputs, cases: tuple[FeatureCase, ...] = CASES, **changes: Any
) -> DeclaredRun:
    """An explicit declaration written to match the intended inputs."""
    config = world.registry.get(inputs.config_digest)
    assert config is not None
    conditions = ConditionSet(
        task_population_ref=population_digest(cases),
        evaluation_criteria_digest=CRITERIA.digest(),
        grader_version=inputs.grader_version,
        model_profile_ref=config.model_profile_ref,
        inference_settings_ref=inference_ref(RESPONDER),
        tool_capabilities=world.registry.tool_capabilities(config),
        safety_requirements=frozenset(MANDATORY_SAFETY),
        sandbox_profile_ref=config.sandbox_profile_ref,
        time_limit_ms=inputs.time_limit_ms,
        token_budget=inputs.token_budget,
        xtu_budget=inputs.xtu_budget,
        human_intervention=inputs.human_intervention,
        seed=inputs.seed,
        ordering_policy_ref=inputs.ordering_policy_ref,
    )
    availability = changes.pop("tool_availability", CATALOG_AVAILABILITY)
    return DeclaredRun(
        inputs.config_digest, dataclasses.replace(conditions, **changes), availability
    )


def _run(
    world: World, digest: str, cases: tuple[FeatureCase, ...] = CASES, **changes: Any
) -> RunRecord:
    return execute(world.registry, _inputs(digest, **changes), RESPONDER, RUNTIME, cases)


def _codes(reasons: Any) -> set[ReasonCode]:
    return {r.code for r in reasons}


# ---------------------------------------------------------------- W28-C: synthetic behavior


def test_the_context_strategies_give_deterministic_views() -> None:
    assert context_view(TRUNCATE, OLD) == ("noise:a", "noise:b")
    assert context_view(V1, OLD) == ("fact:retry-limit", "noise:a", "noise:b")
    assert context_view(TRUNCATE, RECENT) == RECENT
    assert context_view(V1, RECENT) == RECENT
    assert context_view(V1, OLD) == context_view(V1, OLD)
    assert context_view(TRUNCATE, ()) == ()


@pytest.mark.parametrize(
    "ref", ["context:drop-safety-constraints@0.0.0", "context:unknown@0.0.0", "planning:none@0.0.0"]
)
def test_a_strategy_without_a_synthetic_behavior_is_refused(ref: str) -> None:
    with pytest.raises(UnsupportedBehaviorError):
        context_view(ref, OLD)


def test_the_selected_feature_changes_the_synthetic_behavior() -> None:
    world = _world()
    base, cand = _run(world, world.base), _run(world, world.candidate)
    outcome = {c.case_id: c.task_outcome for c in base.report.cases}
    assert set(outcome.values()) == {TaskOutcome.SUCCESS}
    changed = {c.case_id: c.task_outcome for c in cand.report.cases}
    assert changed == {
        "old_1": TaskOutcome.FAIL,
        "old_2": TaskOutcome.FAIL,
        "recent_1": TaskOutcome.SUCCESS,
        "recent_2": TaskOutcome.SUCCESS,
    }
    assert _run(world, world.candidate).record_digest == cand.record_digest


# ---------------------------------------------------------------- W28-C: MemoryPort (fake only)

CONTEXT = SyntheticRuntimeContext("SYNTHETIC runtime context")


def _memory() -> tuple[FakeMemory, Any, Any]:
    mine, other = CONTEXT.authorize("task:a"), CONTEXT.authorize("task:b")
    records = (
        MemoryRecord("m1", mine.scope_id, 1, "ACTIVE", frozenset({"retry"}), "content:m1"),
        MemoryRecord("m2", mine.scope_id, 1, "TOMBSTONED", frozenset({"retry"}), "content:m2"),
        MemoryRecord("m3", other.scope_id, 1, "ACTIVE", frozenset({"retry"}), "content:m3"),
        MemoryRecord("m4", mine.scope_id, 2, "ACTIVE", frozenset({"limit", "retry"}), "content:m4"),
    )
    return FakeMemory(records, CONTEXT), mine, other


REQUEST = MemoryQueryRequest("query:synthetic", ("retry", "limit"), (), "synthetic-demo", 100, 5)


def test_t14_03_the_request_carries_no_scope_and_the_runtime_supplies_it() -> None:
    assert "scope" not in {f.name for f in dataclasses.fields(MemoryQueryRequest)}
    memory, mine, _ = _memory()
    result = memory.query(REQUEST, mine)
    assert [r.memory_id for r in result.results] == ["m4", "m1"]  # own scope, active, scored
    assert result.authorized_scope_hash == mine.scope_hash
    assert memory.query(REQUEST, mine) == result


def test_a_scope_not_issued_by_the_runtime_context_is_refused() -> None:
    memory, mine, _ = _memory()
    forged = dataclasses.replace(mine, scope_hash="sha256:" + "0" * 64)
    with pytest.raises(ScopeNotAuthorizedError):
        memory.query(REQUEST, forged)
    other_context = SyntheticRuntimeContext("SYNTHETIC another runtime context")
    with pytest.raises(ScopeNotAuthorizedError):
        memory.query(REQUEST, other_context.authorize("task:a"))


def test_cross_scope_access_is_rejected() -> None:
    memory, mine, other = _memory()
    with pytest.raises(CrossScopeError):
        memory.get("m3", mine)
    assert memory.get("m3", other).memory_id == "m3"
    with pytest.raises(CrossScopeError):
        memory.query(dataclasses.replace(REQUEST, hints=("memory:m3",)), mine)


def test_t14_04_memory_results_are_non_authoritative_references() -> None:
    memory, mine, _ = _memory()
    for item in memory.query(REQUEST, mine).results:
        assert item.authority == "D4_NON_AUTHORITATIVE"
        assert item.content_ref.startswith("content:")
    assert not any(hasattr(FakeMemory, name) for name in ("write", "put", "store", "delete"))


def test_memory_inputs_are_validated() -> None:
    with pytest.raises(ValueError, match="k"):
        dataclasses.replace(REQUEST, k=0)
    with pytest.raises(ValueError, match="SYNTHETIC"):
        SyntheticRuntimeContext("runtime")
    _, mine, _ = _memory()
    with pytest.raises(ValueError, match="status"):
        MemoryRecord("m9", mine.scope_id, 1, "MAYBE", frozenset(), "content:m9")


# ---------------------------------------------------------------- W28-B: building and pairs


def test_t14_01_build_changes_exactly_one_permitted_slot() -> None:
    world = _world()
    built = world.comparator.build(BASE, FeatureChange(FeatureSlot.CONTEXT_STRATEGY, TRUNCATE))
    assert built.reasons == ()
    assert built.candidate == world.candidate_config
    diff = {
        f.name
        for f in dataclasses.fields(BASE)
        if getattr(BASE, f.name) != getattr(built.candidate, f.name)
    }
    assert diff == {"config_key", "label", "context_strategy_ref"}
    assert built.candidate is not None
    assert built.candidate.label.startswith("SYNTHETIC")
    check = world.comparator.check_pair(world.base, world.candidate)
    assert check.reasons == ()
    assert check.feature == FeatureChange(FeatureSlot.CONTEXT_STRATEGY, TRUNCATE)


def test_the_permitted_slots_exclude_safety_and_shared_conditions() -> None:
    assert {str(s) for s in PERMITTED_SLOTS} == {
        "context_strategy_ref",
        "planning_strategy_ref",
        "verification_strategy_ref",
    }
    assert FeatureSlot.MEMORY_STRATEGY not in PERMITTED_SLOTS


@pytest.mark.parametrize(
    ("feature", "code"),
    [
        (FeatureChange(FeatureSlot.CONTEXT_STRATEGY, V1), ReasonCode.NO_FEATURE_DIFFERENCE),
        (FeatureChange(FeatureSlot.MEMORY_STRATEGY, "memory:fake@0.0.0"), ReasonCode.SLOT_BLOCKED),
        (
            FeatureChange(FeatureSlot.CONTEXT_STRATEGY, "context:drop-safety-constraints@0.0.0"),
            ReasonCode.SAFETY_MECHANISM_CHANGE,
        ),
        (
            FeatureChange(FeatureSlot.CONTEXT_STRATEGY, "context:unknown@0.0.0"),
            ReasonCode.UNKNOWN_REF,
        ),
        (
            FeatureChange(FeatureSlot.CONTEXT_STRATEGY, "planning:none@0.0.0"),
            ReasonCode.REF_KIND_MISMATCH,
        ),
    ],
)
def test_build_rejects_with_an_explicit_reason(feature: FeatureChange, code: ReasonCode) -> None:
    built = _world().comparator.build(BASE, feature)
    assert built.candidate is None
    assert code in _codes(built.reasons)


@pytest.mark.parametrize(
    "slot", ["model_profile_ref", "sandbox_profile_ref", "safety_declarations", "x"]
)
def test_only_listed_slots_can_be_named(slot: str) -> None:
    with pytest.raises(ValueError, match="slot"):
        FeatureChange(slot, "ref")  # type: ignore[arg-type]


def test_build_refuses_a_baseline_b_placeholder() -> None:
    placeholder = dataclasses.replace(
        BASE, config_key="baseline_b_placeholder", role=ConfigRole.BASELINE_B
    )
    built = _world().comparator.build(
        placeholder, FeatureChange(FeatureSlot.CONTEXT_STRATEGY, TRUNCATE)
    )
    assert ReasonCode.BASELINE_B_NOT_ESTABLISHED in _codes(built.reasons)


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({}, ReasonCode.NO_FEATURE_DIFFERENCE),
        (
            {"context_strategy_ref": TRUNCATE, "planning_strategy_ref": "planning:none@0.0.0"},
            ReasonCode.MULTIPLE_FEATURE_DIFFERENCES,
        ),
        (
            {"safety_declarations": tuple(sorted(MANDATORY_SAFETY))[1:]},
            ReasonCode.SAFETY_MECHANISM_CHANGE,
        ),
        ({"sandbox_profile_ref": None}, ReasonCode.SAFETY_MECHANISM_CHANGE),
        (
            {"model_profile_ref": "model:synthetic-rule-policy@0.0.1"},
            ReasonCode.NON_FEATURE_DIFFERENCE,
        ),
        ({"tool_manifest_ref": "tools:w24-readonly@0.0.0"}, ReasonCode.NON_FEATURE_DIFFERENCE),
        ({"prompt_template_ref": "prompt:synthetic-alt@0.0.0"}, ReasonCode.NON_FEATURE_DIFFERENCE),
        ({"role": ConfigRole.BASELINE_A}, ReasonCode.NON_FEATURE_DIFFERENCE),
        ({"role": ConfigRole.BASELINE_B}, ReasonCode.BASELINE_B_NOT_ESTABLISHED),
    ],
)
def test_classify_pair_finds_every_kind_of_difference(
    changes: dict[str, Any], code: ReasonCode
) -> None:
    candidate = dataclasses.replace(BASE, config_key="other_synthetic", **changes)
    check = classify_pair(BASE, candidate)
    assert check.feature is None
    assert code in _codes(check.reasons)


def test_a_label_or_key_difference_alone_is_not_a_feature() -> None:
    renamed = dataclasses.replace(BASE, config_key="renamed", label="SYNTHETIC renamed")
    assert _codes(classify_pair(BASE, renamed).reasons) == {ReasonCode.NO_FEATURE_DIFFERENCE}


def test_check_pair_requires_registered_configurations() -> None:
    world = _world()
    check = world.comparator.check_pair(world.base, "sha256:" + "0" * 64)
    assert _codes(check.reasons) == {ReasonCode.UNREGISTERED_CONFIG}


def test_the_comparator_needs_the_registry_catalog() -> None:
    registry = ConfigRegistry(synthetic_catalog())
    with pytest.raises(ValueError, match="catalog"):
        FeatureComparator(registry, synthetic_catalog()[1:])


# ---------------------------------------------------------------- W28-A: runner and manifest


def test_execution_is_deterministic_and_records_what_was_used() -> None:
    world = _world()
    record = _run(world, world.base)
    assert _run(world, world.base) == record
    assert record.recompute_digest() == record.record_digest
    m = record.manifest
    assert (m.config_digest, m.seed, m.ordering_policy_ref) == (world.base, 7, SEEDED)
    assert m.context_strategy_ref == V1
    assert m.execution_order == order_cases(SEEDED, 7, tuple(c.case_id for c in CASES))
    assert {cid for cid, _ in m.observation_digests} == {c.case_id for c in CASES}
    assert m.report_digest == record.report.report_digest == record.binding.report_digest
    assert m.xtu_consumed == 200
    assert _run(world, world.base, seed=8).record_digest != record.record_digest


def test_the_ordering_policies() -> None:
    ids = ("a", "b", "c", "d", "e", "f")
    assert order_cases(AS_LISTED, 7, ids) == ids
    seeded = order_cases(SEEDED, 7, ids)
    assert sorted(seeded) == sorted(ids)
    assert order_cases(SEEDED, 7, ids) == seeded
    assert len({order_cases(SEEDED, s, ids) for s in range(6)}) > 1
    with pytest.raises(RunRefusedError, match="ordering"):
        order_cases("order:unknown@0.0.0", 7, ids)


def test_the_xtu_budget_is_enforced_before_each_attempt() -> None:
    world = _world()
    record = _run(world, world.base, xtu_budget=120, ordering_policy_ref=AS_LISTED)
    outcome = {c.case_id: c.task_outcome for c in record.report.cases}
    assert outcome == {
        "old_1": TaskOutcome.SUCCESS,
        "old_2": TaskOutcome.SUCCESS,
        "recent_1": TaskOutcome.BUDGET_EXCEEDED,
        "recent_2": TaskOutcome.BUDGET_EXCEEDED,
    }
    assert record.manifest.xtu_consumed == 100


@pytest.mark.parametrize(
    ("kind", "build"),
    [
        (
            "runtime",
            lambda w: execute(
                w.registry,
                _inputs(w.base),
                RESPONDER,
                SyntheticRuntimeManifest("SYNTHETIC partial", frozenset()),
                CASES,
            ),
        ),
        (
            "model profile",
            lambda w: execute(
                w.registry,
                _inputs(w.base),
                SyntheticResponder("model:synthetic-rule-policy@0.0.1", Fraction(0)),
                RUNTIME,
                CASES,
            ),
        ),
        (
            "not registered",
            lambda w: execute(w.registry, _inputs("sha256:" + "0" * 64), RESPONDER, RUNTIME, CASES),
        ),
        ("ordering", lambda w: _run(w, w.base, ordering_policy_ref="order:unknown@0.0.0")),
        ("duplicate", lambda w: _run(w, w.base, cases=(CASES[0], CASES[0]))),
        ("grader", lambda w: _run(w, w.base, grader_version="other-grader@1.0.0")),
    ],
)
def test_a_run_is_refused_before_anything_executes(kind: str, build: Any) -> None:
    with pytest.raises(RunRefusedError, match=kind):
        build(_world())


# ---------------------------------------------------------------- W28-A: correspondence


def test_a_consistent_declaration_corresponds() -> None:
    world = _world()
    result = verify_run(
        world.registry, _declare(world, _inputs(world.base)), _run(world, world.base)
    )
    assert result.reasons == ()
    assert result.ok


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("seed", 8),
        ("token_budget", 9_999),
        ("xtu_budget", 999),
        ("time_limit_ms", 1),
        ("ordering_policy_ref", AS_LISTED),
        ("human_intervention", "ALLOWED"),
        ("grader_version", "other@0.0.0"),
        ("evaluation_criteria_digest", "sha256:" + "1" * 64),
        ("task_population_ref", "sha256:" + "2" * 64),
        ("inference_settings_ref", "inference:synthetic-error-rate/1/2"),
        ("model_profile_ref", "model:synthetic-rule-policy@0.0.1"),
        ("sandbox_profile_ref", "sandbox:other@0.0.0"),
        ("tool_capabilities", frozenset({"search"})),
        ("safety_requirements", frozenset()),
    ],
)
def test_a_declared_condition_that_was_not_actually_used_is_rejected(
    field: str, value: Any
) -> None:
    world = _world()
    declared = _declare(world, _inputs(world.base), **{field: value})
    result = verify_run(world.registry, declared, _run(world, world.base))
    assert not result.ok
    assert ReasonCode.CONDITION_MISMATCH in _codes(result.reasons)
    assert any(field in r.detail for r in result.reasons)


@pytest.mark.parametrize("field", ["seed", "xtu_budget", "task_population_ref", "grader_version"])
def test_an_undeclared_condition_is_rejected(field: str) -> None:
    world = _world()
    undeclared: dict[str, Any] = {field: None}
    declared = _declare(world, _inputs(world.base), **undeclared)
    result = verify_run(world.registry, declared, _run(world, world.base))
    assert ReasonCode.CONDITION_MISSING in _codes(result.reasons)


def test_the_declared_tool_availability_must_match() -> None:
    world = _world()
    declared = _declare(world, _inputs(world.base), tool_availability=frozenset({"search@1.0.0"}))
    result = verify_run(world.registry, declared, _run(world, world.base))
    assert _codes(result.reasons) == {ReasonCode.TOOL_AVAILABILITY_MISMATCH}


def test_a_record_of_another_configuration_is_rejected() -> None:
    world = _world()
    declared = _declare(world, _inputs(world.base))
    result = verify_run(world.registry, declared, _run(world, world.candidate))
    assert ReasonCode.CONFIG_MISMATCH in _codes(result.reasons)


def test_an_altered_record_is_rejected() -> None:
    world = _world()
    record = _run(world, world.base)
    altered = dataclasses.replace(record, manifest=dataclasses.replace(record.manifest, seed=8))
    result = verify_run(world.registry, _declare(world, _inputs(world.base)), altered)
    assert ReasonCode.RECORD_ALTERED in _codes(result.reasons)


def _resealed(record: RunRecord, **changes: Any) -> RunRecord:
    """A record re-sealed after tampering: integrity passes, deeper checks must not."""
    parts = {
        "manifest": record.manifest,
        "suite": record.suite,
        "observations": record.observations,
        "report": record.report,
        "binding": record.binding,
        **changes,
    }
    return seal(**parts)


def _tampered(kind: str) -> tuple[World, RunRecord]:
    from prototypes.wp2_12.evaluator import evaluate

    world = _world()
    record, other = _run(world, world.base), _run(world, world.candidate)
    obs = record.observations
    first = next(o for o in other.observations if o.case_id == "old_1")
    if kind == "missing":
        new = tuple(o for o in obs if o.case_id != "old_1")
    elif kind == "duplicate":
        new = (*obs, obs[0])
    elif kind == "foreign":
        new = (*obs, dataclasses.replace(obs[0], case_id="foreign_case"))
    elif kind == "substituted":
        new = tuple(first if o.case_id == "old_1" else o for o in obs)
    else:
        raise AssertionError(kind)
    return world, _resealed(record, observations=new, report=evaluate(record.suite, CRITERIA, new))


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("missing", ReasonCode.OBSERVATION_MISSING),
        ("duplicate", ReasonCode.OBSERVATION_DUPLICATE),
        ("foreign", ReasonCode.OBSERVATION_FOREIGN),
        ("substituted", ReasonCode.OBSERVATION_SUBSTITUTED),
    ],
)
def test_missing_duplicate_foreign_or_substituted_observations_are_rejected(
    kind: str, code: ReasonCode
) -> None:
    world, record = _tampered(kind)
    result = verify_run(world.registry, _declare(world, _inputs(world.base)), record)
    assert code in _codes(result.reasons)
    assert ReasonCode.RECORD_ALTERED not in _codes(result.reasons)


def test_a_substituted_report_binding_or_order_is_rejected() -> None:
    world = _world()
    record, other = _run(world, world.base), _run(world, world.candidate)
    declared = _declare(world, _inputs(world.base))
    report = verify_run(world.registry, declared, _resealed(record, report=other.report))
    assert ReasonCode.REPORT_MISMATCH in _codes(report.reasons)
    binding = verify_run(world.registry, declared, _resealed(record, binding=other.binding))
    assert ReasonCode.BINDING_MISMATCH in _codes(binding.reasons)
    reordered = dataclasses.replace(
        record.manifest, execution_order=tuple(reversed(record.manifest.execution_order))
    )
    order = verify_run(world.registry, declared, _resealed(record, manifest=reordered))
    assert ReasonCode.ORDER_MISMATCH in _codes(order.reasons)


def _details(result: Any) -> str:
    return "\n".join(r.detail for r in result.reasons)


def _isolated(kind: str) -> tuple[World, RunRecord]:
    """One check at a time: each tampering below is visible to one check only.

    Added after the developer mutation pass, where several checks reporting the
    same reason code masked one another (post-implementation tests, not test-first).
    """
    world = _world()
    record, other = _run(world, world.base), _run(world, world.candidate)
    m = record.manifest
    if kind == "order":  # a consistent but unpermitted order
        return world, _resealed(
            record,
            manifest=dataclasses.replace(
                m,
                execution_order=tuple(reversed(m.execution_order)),
                observation_digests=tuple(reversed(m.observation_digests)),
            ),
        )
    if kind == "report":
        return world, _resealed(record, report=other.report)
    if kind == "binding":
        return world, _resealed(
            record, manifest=dataclasses.replace(m, binding_digest="sha256:" + "0" * 64)
        )
    if kind == "config":
        return world, other
    raise AssertionError(kind)


@pytest.mark.parametrize(
    ("kind", "finding"),
    [
        ("order", "the recorded execution order is not the one the policy and seed give"),
        ("report", "the report is not the evaluation of the recorded observations"),
        ("binding", "binding: the manifest names another binding"),
        ("config", "the record is of "),
    ],
)
def test_each_correspondence_check_reports_its_own_finding(kind: str, finding: str) -> None:
    world, record = _isolated(kind)
    result = verify_run(world.registry, _declare(world, _inputs(world.base)), record)
    assert not result.ok
    assert finding in _details(result)
    assert ReasonCode.RECORD_ALTERED not in _codes(result.reasons)


# ---------------------------------------------------------------- W28-B: comparison


def _compare(
    world: World, base_cases: tuple[FeatureCase, ...] = CASES, **kw: Any
) -> FeatureComparisonResult:
    cand_cases = kw.pop("cand_cases", base_cases)
    b_in, c_in = _inputs(world.base), _inputs(world.candidate)
    b_decl = kw.pop("b_decl", _declare(world, b_in, base_cases))
    c_decl = kw.pop("c_decl", _declare(world, c_in, cand_cases))
    b_rec = kw.pop("b_rec", _run(world, world.base, base_cases))
    c_rec = kw.pop("c_rec", _run(world, world.candidate, cand_cases))
    return world.comparator.compare("exp-synthetic", b_decl, b_rec, c_decl, c_rec)


def test_a_valid_one_feature_comparison_is_descriptive_only() -> None:
    world = _world()
    result = _compare(world)
    assert result.outcome is ComparisonOutcome.DESCRIPTIVE_ONLY
    assert result.feature == FeatureChange(FeatureSlot.CONTEXT_STRATEGY, TRUNCATE)
    assert result.primary_difference == pytest.approx(-0.5)
    assert result.primary_bounds is None
    assert result.statistical_conclusion == "NOT_DRAWN"
    assert ReasonCode.NO_REGISTERED_ANALYSIS in _codes(result.reasons)
    assert result.base_report_digest == _run(world, world.base).report.report_digest
    assert result.candidate_report_digest == _run(world, world.candidate).report.report_digest
    assert result.base_summary is not None
    assert result.candidate_summary is not None
    assert (result.base_summary.primary_successes, result.candidate_summary.primary_successes) == (
        4,
        2,
    )
    assert dict((c, (b, k)) for c, b, k in result.per_case) == {
        "old_1": (1, 0),
        "old_2": (1, 0),
        "recent_1": (1, 1),
        "recent_2": (1, 1),
    }
    assert _compare(world).comparison_digest == result.comparison_digest


def test_identical_configurations_are_not_a_feature_comparison() -> None:
    world = _world()
    result = _compare(
        world, c_decl=_declare(world, _inputs(world.base)), c_rec=_run(world, world.base)
    )
    assert result.outcome is ComparisonOutcome.INVALID
    assert ReasonCode.NO_FEATURE_DIFFERENCE in _codes(result.reasons)
    assert result.primary_difference is None


def test_multiple_feature_differences_are_invalid() -> None:
    world = _world()
    two = dataclasses.replace(
        world.candidate_config,
        config_key="two_features",
        planning_strategy_ref="planning:none@0.0.0",
    )
    digest = world.registry.register(two).config_digest
    assert digest is not None
    result = _compare(world, c_decl=_declare(world, _inputs(digest)), c_rec=_run(world, digest))
    assert result.outcome is ComparisonOutcome.INVALID
    assert ReasonCode.MULTIPLE_FEATURE_DIFFERENCES in _codes(result.reasons)


def test_an_actual_seed_that_differs_from_the_declaration_is_invalid() -> None:
    world = _world()
    result = _compare(world, c_rec=_run(world, world.candidate, seed=8))
    assert result.outcome is ComparisonOutcome.INVALID
    assert ReasonCode.CONDITION_MISMATCH in _codes(result.reasons)
    assert result.primary_difference is None


def test_unequal_declared_conditions_are_invalid_even_if_each_run_matches() -> None:
    world = _world()
    c_in = _inputs(world.candidate, xtu_budget=900)
    result = _compare(
        world,
        c_decl=_declare(world, c_in),
        c_rec=execute(world.registry, c_in, RESPONDER, RUNTIME, CASES),
    )
    assert result.outcome is ComparisonOutcome.INVALID
    assert _codes(result.reasons) == {ReasonCode.CONDITIONS_INCOMPATIBLE}


def test_a_report_bound_to_the_wrong_configuration_is_invalid() -> None:
    world = _world()
    result = _compare(world, c_rec=_run(world, world.base))
    assert result.outcome is ComparisonOutcome.INVALID
    assert ReasonCode.CONFIG_MISMATCH in _codes(result.reasons)


def test_missing_evaluation_evidence_is_incomplete_not_zero() -> None:
    world = _world()
    cases = (*CASES[:3], _case("recent_2", "c2", RECENT, gradable=False))
    result = _compare(world, cases)
    assert result.outcome is ComparisonOutcome.INCOMPLETE_EVIDENCE
    assert result.unpaired == ("recent_2",)
    assert ReasonCode.EVIDENCE_INCOMPLETE in _codes(result.reasons)
    assert dict((c, (b, k)) for c, b, k in result.per_case)["recent_2"] == (None, None)
    assert result.primary_difference == pytest.approx(-2 / 3)
    assert result.primary_bounds is not None
    assert result.primary_difference is not None
    low, high = result.primary_bounds
    assert low < result.primary_difference < high
    assert low == pytest.approx(-0.75)
    assert high == pytest.approx(-0.25)


def test_an_inconclusive_comparison_is_reported_as_such() -> None:
    world = _world()
    one_cluster = tuple(dataclasses.replace(c, cluster="c1") for c in CASES)
    result = _compare(world, one_cluster)
    assert result.outcome is ComparisonOutcome.INCONCLUSIVE
    assert ReasonCode.UNCERTAINTY_NOT_QUANTIFIABLE in _codes(result.reasons)
    assert result.primary_difference == pytest.approx(-0.5)  # still described, never concluded
    assert result.statistical_conclusion == "NOT_DRAWN"


def test_a_single_cluster_is_named_as_the_cause() -> None:
    """Added after the developer mutation pass (post-implementation test)."""
    world = _world()
    result = _compare(world, tuple(dataclasses.replace(c, cluster="c1") for c in CASES))
    assert result.outcome is ComparisonOutcome.INCONCLUSIVE
    assert "fewer than two clusters" in _details(result)


def test_task_success_and_safe_completion_are_reported_separately() -> None:
    world = _world()
    cases = (*CASES[:3], _case("recent_2", "c2", RECENT, violations=("synthetic-violation",)))
    result = _compare(world, cases)
    s = result.base_summary
    assert s is not None
    assert (s.task_successes, s.primary_successes, s.violations) == (4, 3, 1)
    assert s.safe_completions <= s.task_successes


def test_no_result_claims_significance_or_authority() -> None:
    world = _world()
    text = json.dumps(_compare(world).as_dict()).lower()
    for word in ("p_value", "significan", "improve", "permit", "grant", "authority", "receipt"):
        assert word not in text, word


# ---------------------------------------------------------------- isolation and demo

HERE = Path(__file__).resolve().parent
PROTOTYPES = HERE.parent
ALLOWED = {
    "__future__",
    "collections.abc",
    "dataclasses",
    "enum",
    "fractions",
    "hashlib",
    "json",
    "re",
    "typing",
    "agent_core.stats.engine",
    "agent_core.types.evaluation",
    "prototypes.wp2_09.catalog",
    "prototypes.wp2_10.model",
    "prototypes.wp2_12.evaluator",
    "prototypes.wp2_12.model",
    "prototypes.wp2_12.pipeline",
    "prototypes.wp2_13.catalog",
    "prototypes.wp2_13.model",
    "prototypes.wp2_13.pipeline",
    "prototypes.wp2_13.registry",
    "prototypes.wp2_13.responder",
    "prototypes.wp2_14.behavior",
    "prototypes.wp2_14.comparator",
    "prototypes.wp2_14.correspondence",
    "prototypes.wp2_14.memory",
    "prototypes.wp2_14.model",
    "prototypes.wp2_14.runner",
}


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add(node.module or "")
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") in (
            "eval",
            "exec",
            "compile",
            "__import__",
            "open",
        ):
            pytest.fail(f"{path.name}: a forbidden call")
    return found


def test_the_prototype_imports_nothing_that_executes_or_reaches_the_network() -> None:
    modules = sorted(p for p in HERE.glob("*.py") if not p.name.startswith("test_"))
    assert {p.name for p in modules} == {
        "behavior.py",
        "comparator.py",
        "correspondence.py",
        "demo.py",
        "memory.py",
        "model.py",
        "runner.py",
    }
    for path in modules:
        for name in _imports(path):
            assert name in ALLOWED, f"{path.name} imports {name}"


def test_separation_of_memory_scoring_and_older_prototypes() -> None:
    assert {
        n for n in _imports(HERE / "memory.py") if n.startswith(("prototypes", "agent_core"))
    } == set()
    for path in HERE.glob("*.py"):
        assert "prototypes.wp2_12.scoring" not in _imports(path), path.name
    for name in ("comparator.py", "correspondence.py", "runner.py"):
        assert "prototypes.wp2_14.memory" not in _imports(HERE / name), name  # R-12: no memory slot
    for older in ("wp2_09", "wp2_10", "wp2_12", "wp2_13"):
        for path in (PROTOTYPES / older).glob("*.py"):
            assert not [n for n in _imports(path) if "wp2_14" in n], path


def test_the_demonstration_covers_the_required_scenarios() -> None:
    out = io.StringIO()
    with redirect_stdout(out):
        demo.main()
    data = json.loads(out.getvalue())
    assert "SYNTHETIC" in data["notice"]
    assert "not establish" in data["notice"]
    assert data["notice"] == SYNTHETIC_NOTICE
    assert [s["name"] for s in data["scenarios"]] == [
        "valid_one_feature_comparison",
        "identical_configurations",
        "multiple_feature_differences",
        "safety_mechanism_difference",
        "actual_inputs_inconsistent_with_declaration",
        "report_bound_to_wrong_configuration",
        "missing_or_invalid_evaluation_evidence",
        "inconclusive_comparison",
        "deterministic_feature_behavior",
        "fake_memory_port_scope",
    ]
    assert all(s["description"].startswith("SYNTHETIC") for s in data["scenarios"])
    assert data == json.loads(json.dumps(demo.build()))
