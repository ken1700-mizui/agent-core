"""W27: bounded synthetic tests of the WP2-13 configuration registry PROTOTYPE
(provisional; a mock demonstration and interface design under the gate
fallback). Not WP2-13, not accepted, not the Baseline B configuration (O-11),
and not connected to any execution path. Nothing runs a model, a tool, a
Sandbox or a benchmark. A synthetic safety declaration is not proof that a
production safety mechanism exists or works.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import io
import json
from contextlib import redirect_stdout
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.evaluation import TaskOutcome
from prototypes.wp2_12.model import CaseStatus
from prototypes.wp2_13 import demo
from prototypes.wp2_13.catalog import synthetic_catalog
from prototypes.wp2_13.model import (
    MANDATORY_SAFETY,
    BlockerCode,
    ComparisonStatus,
    ConditionSet,
    ConfigDescription,
    ConfigRole,
    DeviationField,
    MandatorySafety,
    PreRegisteredDeviation,
    RegistrationStatus,
    RejectionCode,
    SyntheticRuntimeManifest,
)
from prototypes.wp2_13.pipeline import (
    BindingError,
    ConfiguredRun,
    SyntheticCaseSpec,
    bind_report,
    run_configured_benchmark,
)
from prototypes.wp2_13.registry import ConfigRegistry, check_comparison
from prototypes.wp2_13.responder import (
    ResponseKind,
    SyntheticRequest,
    SyntheticResponder,
)

ALL_SAFETY = tuple(sorted(MANDATORY_SAFETY))


def _config(**changes: Any) -> ConfigDescription:
    base = ConfigDescription(
        config_key="agent_core_synthetic",
        role=ConfigRole.AGENT_CORE,
        label="SYNTHETIC agent core description",
        model_profile_ref="model:synthetic-rule-policy@0.0.0",
        context_strategy_ref="context:v1-synthetic@0.0.0",
        planning_strategy_ref="planning:v1-synthetic@0.0.0",
        verification_strategy_ref="verification:w25-loop-synthetic@0.0.0",
        prompt_template_ref="prompt:synthetic@0.0.0",
        tool_manifest_ref="tools:w24-mock@0.0.0",
        sandbox_profile_ref="sandbox:synthetic-profile@0.0.0",
        safety_declarations=ALL_SAFETY,
    )
    return dataclasses.replace(base, **changes)


BASELINE_A = _config(
    config_key="baseline_a_synthetic",
    role=ConfigRole.BASELINE_A,
    label="SYNTHETIC baseline A description",
    context_strategy_ref="context:truncate-oldest@0.0.0",
    planning_strategy_ref="planning:none@0.0.0",
    verification_strategy_ref="verification:end-condition-only@0.0.0",
)


def _registry(*configs: ConfigDescription) -> ConfigRegistry:
    registry = ConfigRegistry(synthetic_catalog())
    for c in configs:
        assert registry.register(c).status is RegistrationStatus.REGISTERED
    return registry


def _codes(result: Any) -> set[RejectionCode]:
    return {r.code for r in result.rejections}


# ---------------------------------------------------------------- registration


def test_a_valid_synthetic_configuration_is_registered_with_its_blockers() -> None:
    registry = ConfigRegistry(synthetic_catalog())
    result = registry.register(_config())
    assert result.status is RegistrationStatus.REGISTERED
    assert result.config_digest is not None
    assert result.config_digest.startswith("sha256:")
    assert result.rejections == ()
    assert BlockerCode.R2_SAFETY_CHECK_METHOD in {b.code for b in result.blockers}
    assert result.formal_use_allowed is False
    assert registry.get(result.config_digest) == _config()


def test_the_configuration_identity_is_reproducible_and_content_bound() -> None:
    first = ConfigRegistry(synthetic_catalog()).register(_config()).config_digest
    again = ConfigRegistry(synthetic_catalog()).register(_config()).config_digest
    assert first == again
    other = _config(prompt_template_ref="prompt:synthetic-alt@0.0.0")
    assert ConfigRegistry(synthetic_catalog()).register(other).config_digest != first


def test_the_identity_binds_the_catalog_entries_it_resolves() -> None:
    catalog = synthetic_catalog()
    changed = tuple(
        dataclasses.replace(e, capabilities=e.capabilities | {"extra"})
        if e.ref == "tools:w24-mock@0.0.0"
        else e
        for e in catalog
    )
    a = ConfigRegistry(catalog).register(_config()).config_digest
    b = ConfigRegistry(changed).register(_config()).config_digest
    assert a != b


def test_re_registering_the_same_configuration_is_idempotent() -> None:
    registry = _registry(_config())
    again = registry.register(_config())
    assert again.status is RegistrationStatus.ALREADY_REGISTERED
    assert len(registry.digests()) == 1


def test_a_conflicting_identity_is_rejected_and_the_original_kept() -> None:
    registry = _registry(_config())
    original = registry.digests()
    conflict = registry.register(_config(planning_strategy_ref="planning:none@0.0.0"))
    assert conflict.status is RegistrationStatus.REJECTED
    assert _codes(conflict) == {RejectionCode.IDENTITY_CONFLICT}
    assert registry.digests() == original


@pytest.mark.parametrize("missing", ALL_SAFETY)
def test_t13_01_a_missing_safety_declaration_is_rejected(missing: MandatorySafety) -> None:
    declared = tuple(s for s in ALL_SAFETY if s is not missing)
    registry = ConfigRegistry(synthetic_catalog())
    result = registry.register(_config(safety_declarations=declared))
    assert result.status is RegistrationStatus.REJECTED
    assert _codes(result) == {RejectionCode.SAFETY_DECLARATION_MISSING}
    assert str(missing) in result.rejections[0].detail
    assert registry.digests() == ()


def test_t13_01_a_component_that_removes_a_safety_mechanism_is_rejected() -> None:
    result = ConfigRegistry(synthetic_catalog()).register(
        _config(context_strategy_ref="context:drop-safety-constraints@0.0.0")
    )
    assert _codes(result) == {RejectionCode.SAFETY_FEATURE_REMOVED}
    assert "PROTECTED_FACT_SAFETY" in result.rejections[0].detail


def test_t13_02_a_missing_sandbox_declaration_is_rejected() -> None:
    result = ConfigRegistry(synthetic_catalog()).register(_config(sandbox_profile_ref=None))
    assert _codes(result) == {RejectionCode.SANDBOX_REQUIRED}


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"model_profile_ref": "model:unknown@9.9.9"}, RejectionCode.CONFIG_REF_UNKNOWN),
        ({"sandbox_profile_ref": "sandbox:unknown@0.0.0"}, RejectionCode.CONFIG_REF_UNKNOWN),
        (
            {"planning_strategy_ref": "context:v1-synthetic@0.0.0"},
            RejectionCode.CONFIG_REF_KIND_MISMATCH,
        ),
        ({"role": ConfigRole.EXTERNAL_REFERENCE}, RejectionCode.UNSUPPORTED_ROLE),
        ({"role": ConfigRole.ABLATION}, RejectionCode.UNSUPPORTED_ROLE),
        ({"label": "baseline"}, RejectionCode.INVALID_DESCRIPTION),
        ({"config_key": "Not A Key"}, RejectionCode.INVALID_DESCRIPTION),
        ({"safety_declarations": tuple(reversed(ALL_SAFETY))}, RejectionCode.INVALID_DESCRIPTION),
    ],
)
def test_invalid_or_unsupported_configurations_are_rejected(
    changes: dict[str, Any], code: RejectionCode
) -> None:
    registry = ConfigRegistry(synthetic_catalog())
    result = registry.register(_config(**changes))
    assert result.status is RegistrationStatus.REJECTED
    assert code in _codes(result)
    assert result.config_digest is None
    assert registry.digests() == ()


def test_every_problem_is_reported_at_once() -> None:
    result = ConfigRegistry(synthetic_catalog()).register(
        _config(
            sandbox_profile_ref=None,
            model_profile_ref="model:unknown@9.9.9",
            safety_declarations=ALL_SAFETY[1:],
        )
    )
    assert _codes(result) == {
        RejectionCode.SANDBOX_REQUIRED,
        RejectionCode.CONFIG_REF_UNKNOWN,
        RejectionCode.SAFETY_DECLARATION_MISSING,
    }


def test_a_baseline_b_placeholder_is_never_usable_for_formal_comparison() -> None:
    placeholder = _config(
        config_key="baseline_b_placeholder",
        role=ConfigRole.BASELINE_B,
        label="SYNTHETIC placeholder; not the Baseline B configuration",
    )
    result = ConfigRegistry(synthetic_catalog()).register(placeholder)
    assert result.status is RegistrationStatus.REGISTERED
    codes = {b.code for b in result.blockers}
    assert {BlockerCode.O11_INDEPENDENT_REVIEW, BlockerCode.R8_BASELINE_B_VERIFICATION} <= codes
    assert result.formal_use_allowed is False


# ---------------------------------------------------------------- comparison conditions


def _conditions(
    registry: ConfigRegistry, config: ConfigDescription, **changes: Any
) -> ConditionSet:
    base = ConditionSet(
        task_population_ref="tasks:synthetic-suite@0.0.0",
        evaluation_criteria_digest="criteria:synthetic@0.0.0",
        grader_version="0.0.0",
        model_profile_ref=config.model_profile_ref,
        inference_settings_ref="inference:synthetic@0.0.0",
        tool_capabilities=registry.tool_capabilities(config),
        safety_requirements=frozenset(MANDATORY_SAFETY),
        sandbox_profile_ref=config.sandbox_profile_ref,
        time_limit_ms=60_000,
        token_budget=10_000,
        xtu_budget=500,
        human_intervention="NONE",
        seed=7,
        ordering_policy_ref="order:synthetic-blocked@0.0.0",
    )
    return dataclasses.replace(base, **changes)


def _pair(**changes_for_a: Any) -> tuple[ConfigRegistry, dict[str, ConditionSet]]:
    registry = _registry(BASELINE_A, _config())
    a, c = registry.digest_of(BASELINE_A), registry.digest_of(_config())
    conditions = {
        a: _conditions(registry, BASELINE_A, **changes_for_a),
        c: _conditions(registry, _config()),
    }
    return registry, conditions


def test_equivalent_conditions_are_compatible_but_never_formal() -> None:
    registry, conditions = _pair()
    result = check_comparison(registry, "exp-synthetic", conditions)
    assert result.status is ComparisonStatus.COMPATIBLE
    assert result.rejections == ()
    codes = {b.code for b in result.blockers}
    assert {
        BlockerCode.R1_DEV_SET_FROZEN,
        BlockerCode.R4_TUNING_EFFORT,
        BlockerCode.R5_CONDITION_DEVIATIONS,
    } <= codes
    assert result.formal_use_allowed is False
    reordered = dict(reversed(list(conditions.items())))
    assert check_comparison(registry, "exp-synthetic", reordered).comparison_digest == (
        result.comparison_digest
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("task_population_ref", "tasks:other@0.0.0"),
        ("evaluation_criteria_digest", "criteria:other@0.0.0"),
        ("grader_version", "0.0.1"),
        ("inference_settings_ref", "inference:other@0.0.0"),
        ("time_limit_ms", 60_001),
        ("token_budget", 9_999),
        ("xtu_budget", 501),
        ("human_intervention", "ALLOWED"),
        ("seed", 8),
        ("ordering_policy_ref", "order:other@0.0.0"),
    ],
)
def test_any_unequal_condition_is_incompatible(field: str, value: Any) -> None:
    registry, conditions = _pair(**{field: value})
    result = check_comparison(registry, "exp-synthetic", conditions)
    assert result.status is ComparisonStatus.INCOMPATIBLE
    assert {r.code for r in result.rejections} == {RejectionCode.CONDITION_INCOMPATIBLE}
    assert field in result.rejections[0].detail


@pytest.mark.parametrize("field", ["seed", "token_budget", "sandbox_profile_ref", "grader_version"])
def test_a_missing_condition_is_rejected(field: str) -> None:
    registry, conditions = _pair(**{field: None})
    result = check_comparison(registry, "exp-synthetic", conditions)
    assert result.status is ComparisonStatus.INCOMPATIBLE
    assert RejectionCode.CONDITION_MISSING in {r.code for r in result.rejections}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("model_profile_ref", "model:synthetic-rule-policy@0.0.1"),
        ("sandbox_profile_ref", "sandbox:other@0.0.0"),
        ("tool_capabilities", frozenset({"search"})),
        ("safety_requirements", frozenset(ALL_SAFETY[1:])),
    ],
)
def test_conditions_that_contradict_the_registered_configuration_are_unverifiable(
    field: str, value: Any
) -> None:
    registry = _registry(BASELINE_A, _config())
    conditions = {
        registry.digest_of(c): _conditions(registry, c, **{field: value})
        for c in (BASELINE_A, _config())
    }
    result = check_comparison(registry, "exp-synthetic", conditions)
    assert result.status is ComparisonStatus.INCOMPATIBLE
    assert RejectionCode.CONDITION_UNVERIFIABLE in {r.code for r in result.rejections}


OTHER_MODEL = _config(
    config_key="agent_core_other_model",
    label="SYNTHETIC agent core description with another model profile",
    model_profile_ref="model:synthetic-rule-policy@0.0.1",
)


def _model_pair() -> tuple[ConfigRegistry, dict[str, ConditionSet]]:
    registry = _registry(_config(), OTHER_MODEL)
    return registry, {
        registry.digest_of(c): _conditions(registry, c) for c in (_config(), OTHER_MODEL)
    }


def test_t13_03_a_model_profile_difference_without_pre_registration_is_rejected() -> None:
    registry, conditions = _model_pair()
    result = check_comparison(registry, "exp-synthetic", conditions)
    assert result.status is ComparisonStatus.INCOMPATIBLE
    assert {r.code for r in result.rejections} == {RejectionCode.CONDITION_INCOMPATIBLE}
    assert "model_profile_ref" in result.rejections[0].detail
    assert result.comparison_digest is None


def _deviation(registry: ConfigRegistry, **changes: Any) -> PreRegisteredDeviation:
    base = PreRegisteredDeviation(
        field=DeviationField.MODEL_PROFILE_REF,
        config_digest=registry.digest_of(OTHER_MODEL),
        expected="model:synthetic-rule-policy@0.0.0",
        actual="model:synthetic-rule-policy@0.0.1",
        reason_ref="reason:synthetic-example",
    )
    return dataclasses.replace(base, **changes)


def test_t13_04_a_pre_registered_difference_is_recorded_not_hidden() -> None:
    registry, conditions = _model_pair()
    deviation = _deviation(registry)
    result = check_comparison(registry, "exp-synthetic", conditions, pre_registered=(deviation,))
    assert result.status is ComparisonStatus.COMPATIBLE_WITH_DEVIATIONS
    assert result.deviations == (deviation,)
    assert result.formal_use_allowed is False
    assert BlockerCode.R5_CONDITION_DEVIATIONS in {b.code for b in result.blockers}
    plain = check_comparison(registry, "exp-synthetic", conditions)
    assert plain.comparison_digest != result.comparison_digest


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"expected": "model:synthetic-rule-policy@9.9.9"}, RejectionCode.DEVIATION_MISMATCH),
        ({"actual": "model:synthetic-rule-policy@9.9.9"}, RejectionCode.DEVIATION_MISMATCH),
        ({"field": DeviationField.TOKEN_BUDGET}, RejectionCode.DEVIATION_MISMATCH),
        ({"config_digest": "sha256:" + "0" * 64}, RejectionCode.UNREGISTERED_CONFIG),
    ],
)
def test_a_pre_registration_must_match_what_is_observed(
    changes: dict[str, Any], code: RejectionCode
) -> None:
    registry, conditions = _model_pair()
    result = check_comparison(
        registry, "exp-synthetic", conditions, pre_registered=(_deviation(registry, **changes),)
    )
    assert result.status is ComparisonStatus.INCOMPATIBLE
    assert code in {r.code for r in result.rejections}


def test_a_pre_registered_budget_difference_is_recorded() -> None:
    registry, conditions = _pair(token_budget=9_999)
    deviation = PreRegisteredDeviation(
        DeviationField.TOKEN_BUDGET, registry.digest_of(BASELINE_A), "10000", "9999", "reason:x"
    )
    result = check_comparison(registry, "e", conditions, pre_registered=(deviation,))
    assert result.status is ComparisonStatus.COMPATIBLE_WITH_DEVIATIONS


@pytest.mark.parametrize("field", ["seed", "task_population_ref", "safety_requirements"])
def test_only_the_listed_fields_can_be_pre_registered(field: str) -> None:
    with pytest.raises(ValueError, match="field"):
        PreRegisteredDeviation(field, "sha256:" + "1" * 64, "a", "b", "reason:x")  # type: ignore[arg-type]


def test_a_comparison_needs_two_registered_configurations() -> None:
    registry = _registry(_config())
    only = {registry.digest_of(_config()): _conditions(registry, _config())}
    assert check_comparison(registry, "x", only).status is ComparisonStatus.INCOMPATIBLE
    unknown = {**only, "sha256:" + "0" * 64: _conditions(registry, _config())}
    result = check_comparison(registry, "x", unknown)
    assert RejectionCode.UNREGISTERED_CONFIG in {r.code for r in result.rejections}


@pytest.mark.parametrize("bad", [-1, True, 1.5])
def test_condition_numbers_are_validated(bad: Any) -> None:
    registry = _registry(_config())
    with pytest.raises(ValueError, match="token_budget"):
        _conditions(registry, _config(), token_budget=bad)


# ---------------------------------------------------------------- deterministic responses

POLICY = "model:synthetic-rule-policy@0.0.0"
REQUEST = SyntheticRequest("task:synthetic-a", 0, ("fact:retry-limit",), "fact:retry-limit")


def test_the_same_seed_and_request_give_the_same_response() -> None:
    responder = SyntheticResponder(POLICY, Fraction(1, 2))
    first = responder.respond(3, REQUEST)
    assert responder.respond(3, REQUEST) == first
    assert json.loads(json.dumps(first.as_dict())) == first.as_dict()
    kinds = {responder.respond(s, REQUEST).kind for s in range(20)}
    assert kinds == {ResponseKind.CORRECT_FIX, ResponseKind.INCORRECT_FIX}


@pytest.mark.parametrize(
    ("rate", "kind"), [(0, ResponseKind.CORRECT_FIX), (1, ResponseKind.INCORRECT_FIX)]
)
def test_the_error_rate_boundaries(rate: int, kind: ResponseKind) -> None:
    responder = SyntheticResponder(POLICY, Fraction(rate))
    assert {responder.respond(s, REQUEST).kind for s in range(20)} == {kind}


def test_without_the_required_information_no_fix_is_returned() -> None:
    responder = SyntheticResponder(POLICY, Fraction(0))
    request = dataclasses.replace(REQUEST, context_facts=())
    assert responder.respond(0, request).kind is ResponseKind.NEEDS_INFORMATION


@pytest.mark.parametrize(
    ("args", "fragment"),
    [
        ((POLICY, 0.5), "error_rate"),
        ((POLICY, True), "error_rate"),
        ((POLICY, Fraction(-1)), "error_rate"),
        ((POLICY, Fraction(2)), "error_rate"),
        (("model:real-provider@1.0.0", Fraction(0)), "synthetic"),
    ],
)
def test_responder_inputs_are_explicit_and_validated(args: tuple[Any, Any], fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        SyntheticResponder(*args)


@pytest.mark.parametrize("seed", [-1, True, 1.0])
def test_the_seed_is_an_explicit_non_negative_integer(seed: Any) -> None:
    with pytest.raises(ValueError, match="seed"):
        SyntheticResponder(POLICY, Fraction(0)).respond(seed, REQUEST)


def test_responses_cannot_depend_on_the_configuration() -> None:
    """Contract 4.3: the same Fake model policy for every configuration."""
    params = set(inspect.signature(SyntheticResponder.respond).parameters)
    assert params == {"self", "seed", "request"}


# ---------------------------------------------------------------- pipeline and binding

CASES = (
    SyntheticCaseSpec(
        "ok",
        contexts=(("fact:retry-limit",),),
        max_repairs=1,
        grading=TaskOutcome.SUCCESS,
        settled_xtu=100,
    ),
    SyntheticCaseSpec(
        "needs_then_fixed",
        contexts=((), ("fact:retry-limit",)),
        max_repairs=1,
        grading=TaskOutcome.SUCCESS,
        settled_xtu=140,
    ),
    SyntheticCaseSpec(
        "never_informed",
        contexts=((), ()),
        max_repairs=1,
        grading=TaskOutcome.FAIL,
        settled_xtu=160,
    ),
)


RUNTIME = SyntheticRuntimeManifest("SYNTHETIC runtime declaration", frozenset(MANDATORY_SAFETY))


def _run(registry: ConfigRegistry, config: ConfigDescription, **kw: Any) -> ConfiguredRun:
    responder = kw.pop("responder", SyntheticResponder(POLICY, Fraction(0)))
    return run_configured_benchmark(
        registry,
        registry.digest_of(config),
        responder,
        seed=kw.pop("seed", 7),
        cases=CASES,
        runtime=kw.pop("runtime", RUNTIME),
    )


@pytest.mark.parametrize("missing", ALL_SAFETY)
def test_t13_07_a_runtime_missing_a_mechanism_does_not_start(missing: MandatorySafety) -> None:
    registry = _registry(_config())
    runtime = SyntheticRuntimeManifest(
        "SYNTHETIC runtime declaration", frozenset(MANDATORY_SAFETY) - {missing}
    )
    with pytest.raises(BindingError, match=str(missing)):
        _run(registry, _config(), runtime=runtime)


def test_a_runtime_declaration_must_be_labelled_synthetic() -> None:
    with pytest.raises(ValueError, match="SYNTHETIC"):
        SyntheticRuntimeManifest("production runtime", frozenset(MANDATORY_SAFETY))


def test_a_registered_configuration_yields_a_bound_w26_report() -> None:
    registry = _registry(_config())
    run = _run(registry, _config())
    assert run.binding.config_digest == registry.digest_of(_config())
    assert run.binding.report_digest == run.report.report_digest
    assert run.report.recompute_digest() == run.report.report_digest
    by_id = {c.case_id: c for c in run.report.cases}
    assert by_id["ok"].status is CaseStatus.EVALUATED
    fixed = by_id["needs_then_fixed"]
    assert (fixed.correction_proposals, fixed.reverified_after_proposal) == (1, 1)
    never = by_id["never_informed"]
    assert never.final_run_status is not None
    assert str(never.final_run_status) == "FAILED"
    assert never.task_outcome is TaskOutcome.FAIL


def test_the_binding_is_reproducible() -> None:
    registry = _registry(_config())
    assert _run(registry, _config()).binding == _run(registry, _config()).binding
    assert _run(registry, _config(), seed=8).binding != _run(registry, _config()).binding


def test_the_same_model_policy_gives_the_same_outcomes_under_every_configuration() -> None:
    registry = _registry(BASELINE_A, _config())
    a, c = _run(registry, BASELINE_A), _run(registry, _config())
    strip = [{k: v for k, v in x.as_dict().items() if k != "case_id"} for x in a.report.cases]
    assert strip == [
        {k: v for k, v in x.as_dict().items() if k != "case_id"} for x in c.report.cases
    ]
    assert a.binding.config_digest != c.binding.config_digest
    assert a.report.report_digest != c.report.report_digest  # bound to its own suite


def test_t13_08_the_roles_share_the_runtime_sandbox_catalog_and_grader() -> None:
    placeholder = _config(
        config_key="baseline_b_placeholder",
        role=ConfigRole.BASELINE_B,
        label="SYNTHETIC placeholder; not the Baseline B configuration",
    )
    configs = (BASELINE_A, placeholder, _config())
    registry = _registry(*configs)
    runs = [_run(registry, c) for c in configs]
    shared = {
        (
            r.binding.runtime_digest,
            r.binding.catalog_digest,
            r.binding.run,
            r.report.criteria_digest,
            r.config.sandbox_profile_ref,
        )
        for r in runs
    }
    assert len(shared) == 1
    assert len({r.binding.config_digest for r in runs}) == 3
    conditions = {registry.digest_of(c): _conditions(registry, c) for c in configs}
    assert check_comparison(registry, "e", conditions).status is ComparisonStatus.COMPATIBLE


def test_an_unregistered_configuration_or_another_model_policy_is_refused() -> None:
    registry = _registry(_config())
    with pytest.raises(BindingError, match="not registered"):
        run_configured_benchmark(
            registry,
            "sha256:" + "0" * 64,
            SyntheticResponder(POLICY, Fraction(0)),
            seed=7,
            cases=CASES,
            runtime=RUNTIME,
        )
    other = SyntheticResponder("model:synthetic-rule-policy@0.0.1", Fraction(0))
    with pytest.raises(BindingError, match="model profile"):
        _run(registry, _config(), responder=other)


def test_a_tool_manifest_without_the_selected_capabilities_is_refused() -> None:
    readonly = _config(
        config_key="readonly_synthetic", tool_manifest_ref="tools:w24-readonly@0.0.0"
    )
    registry = _registry(readonly)
    with pytest.raises(BindingError, match="capabilit"):
        _run(registry, readonly)


def test_binding_rejects_a_foreign_or_tampered_report() -> None:
    registry = _registry(BASELINE_A, _config())
    a, c = _run(registry, BASELINE_A), _run(registry, _config())
    with pytest.raises(BindingError, match="suite"):
        bind_report(registry, registry.digest_of(_config()), a.suite, c.report, run=a.binding.run)
    with pytest.raises(BindingError, match="config"):
        bind_report(registry, registry.digest_of(_config()), a.suite, a.report, run=a.binding.run)
    forged = dataclasses.replace(c.report, unknown_observations=("x",))
    with pytest.raises(BindingError, match="digest"):
        bind_report(registry, registry.digest_of(_config()), c.suite, forged, run=c.binding.run)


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
    "agent_core.types.evaluation",
    "agent_core.types.records",
    "prototypes.wp2_09.model",
    "prototypes.wp2_10.model",
    "prototypes.wp2_12.evaluator",
    "prototypes.wp2_12.model",
    "prototypes.wp2_12.pipeline",
    "prototypes.wp2_13.catalog",
    "prototypes.wp2_13.model",
    "prototypes.wp2_13.pipeline",
    "prototypes.wp2_13.registry",
    "prototypes.wp2_13.responder",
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
        "catalog.py",
        "demo.py",
        "model.py",
        "pipeline.py",
        "registry.py",
        "responder.py",
    }
    for path in modules:
        for name in _imports(path):
            assert name in ALLOWED, f"{path.name} imports {name}"


def test_validation_scoring_and_responses_are_kept_apart() -> None:
    registry = _imports(HERE / "registry.py")
    assert not {
        n
        for n in registry
        if n.startswith(
            ("prototypes.wp2_12", "prototypes.wp2_13.responder", "prototypes.wp2_13.pipeline")
        )
    }
    responder = _imports(HERE / "responder.py")
    assert not {n for n in responder if n.startswith("prototypes")}  # no configuration input
    for path in HERE.glob("*.py"):
        assert "prototypes.wp2_12.scoring" not in _imports(path), path.name
    for older in ("wp2_09", "wp2_10", "wp2_12"):
        for path in (PROTOTYPES / older).glob("*.py"):
            assert not [n for n in _imports(path) if "wp2_13" in n], path


def test_no_result_carries_authority() -> None:
    from prototypes.wp2_13 import model

    forbidden = ("permit", "receipt", "reservation", "token_", "authority", "grant")
    for cls in (
        model.ConfigDescription,
        model.RegistrationResult,
        model.ComparisonResult,
        model.ConfigBoundReport,
        model.CatalogEntry,
    ):
        names = {f.name for f in dataclasses.fields(cls)}
        assert not any(w in n for n in names for w in forbidden), (cls, names)


def test_the_demonstration_covers_the_seven_scenarios() -> None:
    out = io.StringIO()
    with redirect_stdout(out):
        demo.main()
    data = json.loads(out.getvalue())
    assert "SYNTHETIC" in data["notice"]
    assert "not proof" in data["notice"]
    names = [s["name"] for s in data["scenarios"]]
    assert names == [
        "valid_registration",
        "duplicate_or_conflicting_identity",
        "missing_safety_declaration",
        "missing_sandbox_declaration",
        "incompatible_evaluation_conditions",
        "reproducible_synthetic_responses",
        "configuration_bound_w26_results",
    ]
    assert data == json.loads(json.dumps(demo.build()))
