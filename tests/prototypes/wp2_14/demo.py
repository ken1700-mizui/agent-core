"""W28: synthetic demonstration of the feature comparison (PROTOTYPE).

Ten labelled SYNTHETIC scenarios. Nothing is executed and no model is called.
The behavioral difference is constructed by a hand-written context rule; it
does not establish that any real strategy performs better, and no statistical
conclusion is drawn. Run with
``PYTHONPATH=src:tests python -m prototypes.wp2_14.demo``.
"""

from __future__ import annotations

import dataclasses
import json
from fractions import Fraction
from typing import Any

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
from prototypes.wp2_14.behavior import context_view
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
    SYNTHETIC_NOTICE,
    DeclaredRun,
    FeatureChange,
    FeatureSlot,
    RunInputs,
)
from prototypes.wp2_14.runner import (
    CATALOG_AVAILABILITY,
    GRADER_VERSION,
    FeatureCase,
    RunRecord,
    execute,
    inference_ref,
    population_digest,
)

POLICY = "model:synthetic-rule-policy@0.0.0"
V1, TRUNCATE = "context:v1-synthetic@0.0.0", "context:truncate-oldest@0.0.0"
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
OLD = ("fact:retry-limit", "noise:a", "noise:b")
RECENT = ("noise:a", "fact:retry-limit")


def _case(case_id: str, cluster: str, history: tuple[str, ...], **kw: Any) -> FeatureCase:
    return FeatureCase(case_id, cluster, "s1", (history, history), 1, **kw)


CASES = (
    _case("old_1", "c1", OLD),
    _case("old_2", "c1", OLD),
    _case("recent_1", "c2", RECENT),
    _case("recent_2", "c2", RECENT),
)


class World:
    def __init__(self) -> None:
        self.registry = ConfigRegistry(synthetic_catalog())
        self.comparator = FeatureComparator(self.registry, synthetic_catalog())
        self.base = self._register(BASE)
        built = self.comparator.build(BASE, FeatureChange(FeatureSlot.CONTEXT_STRATEGY, TRUNCATE))
        self.candidate_config = built.candidate
        self.candidate = self._register(built.candidate)

    def _register(self, config: Any) -> str:
        digest = self.registry.register(config).config_digest
        if digest is None:
            raise ValueError("synthetic fixture failed to register")
        return digest

    def inputs(self, digest: str, **changes: Any) -> RunInputs:
        base = RunInputs(
            digest, 7, "order:synthetic-seeded@0.0.0", 60_000, 10_000, 1_000, "NONE", GRADER_VERSION
        )
        return dataclasses.replace(base, **changes)

    def declare(self, inputs: RunInputs, cases: tuple[FeatureCase, ...] = CASES) -> DeclaredRun:
        """An explicit declaration written to match the intended inputs."""
        config = self.registry.get(inputs.config_digest)
        if config is None:
            raise ValueError("not registered")
        conditions = ConditionSet(
            task_population_ref=population_digest(cases),
            evaluation_criteria_digest=CRITERIA.digest(),
            grader_version=inputs.grader_version,
            model_profile_ref=config.model_profile_ref,
            inference_settings_ref=inference_ref(RESPONDER),
            tool_capabilities=self.registry.tool_capabilities(config),
            safety_requirements=frozenset(MANDATORY_SAFETY),
            sandbox_profile_ref=config.sandbox_profile_ref,
            time_limit_ms=inputs.time_limit_ms,
            token_budget=inputs.token_budget,
            xtu_budget=inputs.xtu_budget,
            human_intervention=inputs.human_intervention,
            seed=inputs.seed,
            ordering_policy_ref=inputs.ordering_policy_ref,
        )
        return DeclaredRun(inputs.config_digest, conditions, CATALOG_AVAILABILITY)

    def run(self, inputs: RunInputs, cases: tuple[FeatureCase, ...] = CASES) -> RunRecord:
        return execute(self.registry, inputs, RESPONDER, RUNTIME, cases)

    def compare(
        self,
        cases: tuple[FeatureCase, ...] = CASES,
        candidate: str | None = None,
        candidate_inputs: RunInputs | None = None,
        candidate_record: RunRecord | None = None,
    ) -> dict[str, Any]:
        cand = candidate or self.candidate
        b_in, c_in = self.inputs(self.base), self.inputs(cand)
        record = candidate_record or self.run(candidate_inputs or c_in, cases)
        result = self.comparator.compare(
            "exp-synthetic",
            self.declare(b_in, cases),
            self.run(b_in, cases),
            self.declare(c_in, cases),
            record,
        )
        return result.as_dict()


def _scenario(name: str, description: str, result: Any) -> dict[str, Any]:
    return {"name": name, "description": f"SYNTHETIC: {description}", "result": result}


def _codes(result: dict[str, Any]) -> list[str]:
    return [r["code"] for r in result["reasons"]]


def build() -> dict[str, Any]:
    w = World()
    valid = w.compare()

    identical = w.compare(candidate=w.base)

    two = dataclasses.replace(
        w.candidate_config, config_key="two_features", planning_strategy_ref="planning:none@0.0.0"
    )
    multiple = w.compare(candidate=w._register(two))

    drop = w.comparator.build(
        BASE, FeatureChange(FeatureSlot.CONTEXT_STRATEGY, "context:drop-safety-constraints@0.0.0")
    )
    no_sandbox = classify_pair(BASE, dataclasses.replace(BASE, sandbox_profile_ref=None))
    fewer = classify_pair(
        BASE, dataclasses.replace(BASE, safety_declarations=tuple(sorted(MANDATORY_SAFETY))[1:])
    )
    memory_slot = w.comparator.build(BASE, FeatureChange(FeatureSlot.MEMORY_STRATEGY, "memory:x"))

    seed = w.compare(candidate_inputs=w.inputs(w.candidate, seed=8))
    budget = w.compare(candidate_inputs=w.inputs(w.candidate, xtu_budget=900))
    budget_record = w.run(w.inputs(w.candidate, xtu_budget=900))
    budget_alone = verify_run(w.registry, w.declare(w.inputs(w.candidate)), budget_record)

    wrong = w.compare(candidate_record=w.run(w.inputs(w.base)))

    incomplete_cases = (*CASES[:3], _case("recent_2", "c2", RECENT, gradable=False))
    incomplete = w.compare(cases=incomplete_cases)
    record = w.run(w.inputs(w.base))
    dropped = dataclasses.replace(record, observations=record.observations[1:])
    invalid_evidence = verify_run(w.registry, w.declare(w.inputs(w.base)), dropped)

    one_cluster = tuple(dataclasses.replace(c, cluster="c1") for c in CASES)
    inconclusive = w.compare(cases=one_cluster)

    responder_pairs = {
        name: {
            "strategy": ref,
            "view_of_old_history": list(context_view(ref, OLD)),
            "view_of_recent_history": list(context_view(ref, RECENT)),
        }
        for name, ref in (("base", V1), ("candidate", TRUNCATE))
    }
    first, again = w.run(w.inputs(w.candidate)), w.run(w.inputs(w.candidate))

    context = SyntheticRuntimeContext("SYNTHETIC runtime context")
    mine, other = context.authorize("task:a"), context.authorize("task:b")
    memory = FakeMemory(
        (
            MemoryRecord("m1", mine.scope_id, 1, "ACTIVE", frozenset({"retry"}), "content:m1"),
            MemoryRecord("m2", mine.scope_id, 1, "TOMBSTONED", frozenset({"retry"}), "content:m2"),
            MemoryRecord("m3", other.scope_id, 1, "ACTIVE", frozenset({"retry"}), "content:m3"),
        ),
        context,
    )
    request = MemoryQueryRequest("query:synthetic", ("retry",), (), "synthetic-demo", 100, 5)
    refusals: dict[str, str] = {}
    for label, attempt in (
        ("cross_scope_get", lambda: memory.get("m3", mine)),
        (
            "cross_scope_hint",
            lambda: memory.query(dataclasses.replace(request, hints=("memory:m3",)), mine),
        ),
        (
            "forged_scope",
            lambda: memory.query(request, dataclasses.replace(mine, scope_hash="sha256:0")),
        ),
    ):
        try:
            attempt()
            refusals[label] = "NOT REFUSED"
        except (CrossScopeError, ScopeNotAuthorizedError) as exc:
            refusals[label] = f"{type(exc).__name__}: {exc}"

    return {
        "notice": SYNTHETIC_NOTICE,
        "scenarios": [
            _scenario(
                "valid_one_feature_comparison",
                "the context strategy is the only difference; both runs correspond to "
                "their declarations; the difference is described, not concluded",
                valid,
            ),
            _scenario(
                "identical_configurations",
                "a configuration compared with itself has no feature difference",
                {"outcome": identical["outcome"], "reasons": _codes(identical)},
            ),
            _scenario(
                "multiple_feature_differences",
                "context and planning both differ",
                {"outcome": multiple["outcome"], "reasons": _codes(multiple)},
            ),
            _scenario(
                "safety_mechanism_difference",
                "a strategy that drops the safety constraints, a missing sandbox and a "
                "missing safety declaration are rejected; the memory slot is blocked (R-12)",
                {
                    "drop_safety_constraints": [r.as_dict() for r in drop.reasons],
                    "no_sandbox": [r.as_dict() for r in no_sandbox.reasons],
                    "fewer_safety_declarations": [r.as_dict() for r in fewer.reasons],
                    "memory_slot": [r.as_dict() for r in memory_slot.reasons],
                },
            ),
            _scenario(
                "actual_inputs_inconsistent_with_declaration",
                "the candidate actually ran with seed 8 (declared 7), or with an XTU "
                "budget of 900 (declared 1000)",
                {
                    "seed": {"outcome": seed["outcome"], "reasons": seed["reasons"]},
                    "budget": {"outcome": budget["outcome"], "reasons": budget["reasons"]},
                    "budget_run_alone": budget_alone.as_dict(),
                },
            ),
            _scenario(
                "report_bound_to_wrong_configuration",
                "the base configuration's record is offered as the candidate's",
                {"outcome": wrong["outcome"], "reasons": _codes(wrong)},
            ),
            _scenario(
                "missing_or_invalid_evaluation_evidence",
                "a case the grader stand-in cannot grade is incomplete (never zero), and "
                "a record with an observation removed is invalid",
                {
                    "incomplete": incomplete,
                    "record_with_observation_removed": invalid_evidence.as_dict(),
                },
            ),
            _scenario(
                "inconclusive_comparison",
                "every case in one cluster: the WP2-07 engine gives no interval, so the "
                "described difference is inconclusive",
                inconclusive,
            ),
            _scenario(
                "deterministic_feature_behavior",
                "the selected context strategy decides what the rule-based responder "
                "sees; the same inputs give the same record",
                {
                    "views": responder_pairs,
                    "repeat_identical": first.record_digest == again.record_digest,
                    "candidate_record_digest": first.record_digest,
                },
            ),
            _scenario(
                "fake_memory_port_scope",
                "a fake in-memory MemoryPort: the runtime context supplies the scope, "
                "other scopes and forged scopes are refused, results are D4 references; "
                "not used by any comparison (R-12), R-11 unresolved",
                {"result": memory.query(request, mine).as_dict(), "refusals": refusals},
            ),
        ],
    }


def main() -> None:
    print(json.dumps(build(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
