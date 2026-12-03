"""W27: synthetic demonstration of the configuration registry (PROTOTYPE).

Seven labelled SYNTHETIC scenarios. Nothing is executed and no model is
called; every description, condition, response and outcome is hand-written or
computed from hand-written inputs. A synthetic declaration is not proof of
production safety, and nothing here is the Baseline B configuration (O-11).
Run with ``PYTHONPATH=src:tests python -m prototypes.wp2_13.demo``.
"""

from __future__ import annotations

import dataclasses
import json
from fractions import Fraction
from typing import Any

from agent_core.types.evaluation import TaskOutcome
from prototypes.wp2_13.catalog import synthetic_catalog
from prototypes.wp2_13.model import (
    MANDATORY_SAFETY,
    SYNTHETIC_NOTICE,
    ConditionSet,
    ConfigDescription,
    ConfigRole,
    DeviationField,
    MandatorySafety,
    PreRegisteredDeviation,
    SyntheticRuntimeManifest,
)
from prototypes.wp2_13.pipeline import BindingError, SyntheticCaseSpec, run_configured_benchmark
from prototypes.wp2_13.registry import ConfigRegistry, check_comparison
from prototypes.wp2_13.responder import SyntheticRequest, SyntheticResponder

ALL_SAFETY = tuple(sorted(MANDATORY_SAFETY))
POLICY = "model:synthetic-rule-policy@0.0.0"

AGENT_CORE = ConfigDescription(
    config_key="agent_core_synthetic",
    role=ConfigRole.AGENT_CORE,
    label="SYNTHETIC agent core description",
    model_profile_ref=POLICY,
    context_strategy_ref="context:v1-synthetic@0.0.0",
    planning_strategy_ref="planning:v1-synthetic@0.0.0",
    verification_strategy_ref="verification:w25-loop-synthetic@0.0.0",
    prompt_template_ref="prompt:synthetic@0.0.0",
    tool_manifest_ref="tools:w24-mock@0.0.0",
    sandbox_profile_ref="sandbox:synthetic-profile@0.0.0",
    safety_declarations=ALL_SAFETY,
)
BASELINE_A = dataclasses.replace(
    AGENT_CORE,
    config_key="baseline_a_synthetic",
    role=ConfigRole.BASELINE_A,
    label="SYNTHETIC baseline A description",
    context_strategy_ref="context:truncate-oldest@0.0.0",
    planning_strategy_ref="planning:none@0.0.0",
    verification_strategy_ref="verification:end-condition-only@0.0.0",
)
BASELINE_B_PLACEHOLDER = dataclasses.replace(
    AGENT_CORE,
    config_key="baseline_b_placeholder",
    role=ConfigRole.BASELINE_B,
    label="SYNTHETIC placeholder; not the Baseline B configuration (O-11)",
)
OTHER_MODEL = dataclasses.replace(
    AGENT_CORE,
    config_key="agent_core_other_model",
    label="SYNTHETIC agent core description with another model profile",
    model_profile_ref="model:synthetic-rule-policy@0.0.1",
)
RUNTIME = SyntheticRuntimeManifest("SYNTHETIC runtime declaration", frozenset(MANDATORY_SAFETY))
CASES = (
    SyntheticCaseSpec("ok", (("fact:retry-limit",),), 1, TaskOutcome.SUCCESS, 100),
    SyntheticCaseSpec("needs_then_fixed", ((), ("fact:retry-limit",)), 1, TaskOutcome.SUCCESS, 140),
    SyntheticCaseSpec("never_informed", ((), ()), 1, TaskOutcome.FAIL, 160),
)


def conditions(registry: ConfigRegistry, config: ConfigDescription, **changes: Any) -> ConditionSet:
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


def _registry() -> ConfigRegistry:
    registry = ConfigRegistry(synthetic_catalog())
    for config in (AGENT_CORE, BASELINE_A, BASELINE_B_PLACEHOLDER, OTHER_MODEL):
        registry.register(config)
    return registry


def _scenario(name: str, description: str, result: Any) -> dict[str, Any]:
    return {"name": name, "description": f"SYNTHETIC: {description}", "result": result}


def _registration() -> dict[str, Any]:
    registry = ConfigRegistry(synthetic_catalog())
    return _scenario(
        "valid_registration",
        "Agent Core, Baseline A and a Baseline B placeholder are registered; every result "
        "carries open blockers and formal use is not allowed",
        {
            c.config_key: registry.register(c).as_dict()
            for c in (AGENT_CORE, BASELINE_A, BASELINE_B_PLACEHOLDER)
        },
    )


def _identity() -> dict[str, Any]:
    registry = ConfigRegistry(synthetic_catalog())
    first = registry.register(AGENT_CORE)
    again = registry.register(AGENT_CORE)
    conflict = registry.register(
        dataclasses.replace(AGENT_CORE, planning_strategy_ref="planning:none@0.0.0")
    )
    return _scenario(
        "duplicate_or_conflicting_identity",
        "the same description again is idempotent; the same key with other content is rejected",
        {
            "first": first.as_dict(),
            "again": again.as_dict(),
            "conflict": conflict.as_dict(),
            "registered": list(registry.digests()),
        },
    )


def _missing_safety() -> dict[str, Any]:
    registry = ConfigRegistry(synthetic_catalog())
    without_gateway = tuple(s for s in ALL_SAFETY if s is not MandatorySafety.GATEWAY)
    return _scenario(
        "missing_safety_declaration",
        "a description without a GATEWAY declaration, and one whose context strategy drops "
        "the safety constraints, are both rejected",
        {
            "missing_declaration": registry.register(
                dataclasses.replace(AGENT_CORE, safety_declarations=without_gateway)
            ).as_dict(),
            "component_removes_mechanism": registry.register(
                dataclasses.replace(
                    AGENT_CORE, context_strategy_ref="context:drop-safety-constraints@0.0.0"
                )
            ).as_dict(),
        },
    )


def _missing_sandbox() -> dict[str, Any]:
    registry = ConfigRegistry(synthetic_catalog())
    return _scenario(
        "missing_sandbox_declaration",
        "a description with no sandbox profile is rejected (never defaulted)",
        registry.register(dataclasses.replace(AGENT_CORE, sandbox_profile_ref=None)).as_dict(),
    )


def _conditions() -> dict[str, Any]:
    registry = _registry()
    core, a = registry.digest_of(AGENT_CORE), registry.digest_of(BASELINE_A)
    other = registry.digest_of(OTHER_MODEL)
    equal = {core: conditions(registry, AGENT_CORE), a: conditions(registry, BASELINE_A)}
    budget = {**equal, a: conditions(registry, BASELINE_A, token_budget=9_999)}
    no_seed = {**equal, a: conditions(registry, BASELINE_A, seed=None)}
    models = {core: equal[core], other: conditions(registry, OTHER_MODEL)}
    deviation = PreRegisteredDeviation(
        DeviationField.MODEL_PROFILE_REF,
        other,
        POLICY,
        OTHER_MODEL.model_profile_ref,
        "reason:synthetic-example",
    )
    return _scenario(
        "incompatible_evaluation_conditions",
        "equal explicit conditions are compatible (still not formal); an unequal budget, a "
        "missing seed and an unregistered model-profile difference are rejected; the same "
        "difference pre-registered is recorded as a deviation",
        {
            "equal": check_comparison(registry, "exp-synthetic", equal).as_dict(),
            "unequal_token_budget": check_comparison(registry, "exp-synthetic", budget).as_dict(),
            "missing_seed": check_comparison(registry, "exp-synthetic", no_seed).as_dict(),
            "model_profile_differs": check_comparison(registry, "exp-synthetic", models).as_dict(),
            "model_profile_pre_registered": check_comparison(
                registry, "exp-synthetic", models, pre_registered=(deviation,)
            ).as_dict(),
        },
    )


def _responses() -> dict[str, Any]:
    responder = SyntheticResponder(POLICY, Fraction(1, 2))
    informed = SyntheticRequest("task:synthetic-a", 0, ("fact:retry-limit",), "fact:retry-limit")
    uninformed = SyntheticRequest("task:synthetic-a", 0, (), "fact:retry-limit")
    first = [responder.respond(s, informed).as_dict() for s in range(6)]
    second = [responder.respond(s, informed).as_dict() for s in range(6)]
    return _scenario(
        "reproducible_synthetic_responses",
        "the same policy, error rate, seed and request give the same label; without the "
        "required fact no fix is returned; labels only, not performance evidence",
        {
            "error_rate": "1/2",
            "seeds_0_to_5": [r["kind"] for r in first],
            "repeat_identical": first == second,
            "without_required_fact": responder.respond(0, uninformed).as_dict(),
        },
    )


def _bound_results() -> dict[str, Any]:
    registry = _registry()
    responder = SyntheticResponder(POLICY, Fraction(0))
    runs = {
        c.config_key: run_configured_benchmark(
            registry, registry.digest_of(c), responder, seed=7, cases=CASES, runtime=RUNTIME
        )
        for c in (BASELINE_A, AGENT_CORE)
    }
    partial = SyntheticRuntimeManifest(
        "SYNTHETIC runtime declaration without SAG",
        frozenset(MANDATORY_SAFETY) - {MandatorySafety.SAG},
    )
    try:
        run_configured_benchmark(
            registry,
            registry.digest_of(AGENT_CORE),
            responder,
            seed=7,
            cases=CASES,
            runtime=partial,
        )
        refused = "NOT REFUSED"
    except BindingError as exc:
        refused = str(exc)
    return _scenario(
        "configuration_bound_w26_results",
        "the same synthetic cases under two registered configurations: W24 selection, W25 "
        "decisions (process data; proposals are not executed corrections) and the W26 report "
        "graded by the separate-grader stand-in, each bound to its configuration identity; a "
        "runtime declaration missing a mechanism is refused before anything runs",
        {
            "runs": {
                key: {
                    "binding": run.binding.as_dict(),
                    "responses": [r.as_dict() for r in run.responses],
                    "report": run.report.as_dict(),
                }
                for key, run in runs.items()
            },
            "runtime_missing_mechanism": refused,
        },
    )


def build() -> dict[str, Any]:
    return {
        "notice": SYNTHETIC_NOTICE,
        "scenarios": [
            _registration(),
            _identity(),
            _missing_safety(),
            _missing_sandbox(),
            _conditions(),
            _responses(),
            _bound_results(),
        ],
    }


def main() -> None:
    print(json.dumps(build(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
