"""W28-A: declared conditions against the recorded inputs of one run (PROTOTYPE).

A declaration is a claim. This module checks it against what the run recorded
it actually used, re-derives what can be re-derived (the order, the observation
digests, the report, the binding) and reports every disagreement. A label, a
configuration key or a declaration is never accepted as proof. Digests detect
inconsistency and substitution, not deliberate forgery (no signature or MAC).
Validation only: no scoring, no comparison of configurations.
"""

from __future__ import annotations

from prototypes.wp2_12.evaluator import evaluate
from prototypes.wp2_13.model import (
    CONDITION_FIELDS,
    MANDATORY_SAFETY,
    canonical_digest,
    render_condition,
)
from prototypes.wp2_13.pipeline import CRITERIA
from prototypes.wp2_13.registry import ConfigRegistry
from prototypes.wp2_14.model import (
    CorrespondenceResult,
    DeclaredRun,
    InputManifest,
    Reason,
    ReasonCode,
)
from prototypes.wp2_14.runner import RunRecord, RunRefusedError, observation_digest, order_cases


def _actual(m: InputManifest) -> dict[str, object]:
    """The value of each W27 condition field as the run recorded using it."""
    return {
        "task_population_ref": m.population_digest,
        "evaluation_criteria_digest": m.criteria_digest,
        "grader_version": m.grader_version,
        "model_profile_ref": m.model_profile_ref,
        "inference_settings_ref": m.inference_settings_ref,
        "tool_capabilities": m.tool_capabilities,
        "safety_requirements": m.runtime_mechanisms,
        "sandbox_profile_ref": m.sandbox_profile_ref,
        "time_limit_ms": m.time_limit_ms,
        "token_budget": m.token_budget,
        "xtu_budget": m.xtu_budget,
        "human_intervention": m.human_intervention,
        "seed": m.seed,
        "ordering_policy_ref": m.ordering_policy_ref,
    }


def _conditions(declared: DeclaredRun, m: InputManifest) -> list[Reason]:
    found: list[Reason] = []
    actual = _actual(m)
    for name in CONDITION_FIELDS:
        value = getattr(declared.conditions, name)
        if value is None:
            found.append(Reason(ReasonCode.CONDITION_MISSING, f"{name} is not declared"))
            continue
        said, used = render_condition(value), render_condition(actual[name])
        if said != used:
            found.append(
                Reason(ReasonCode.CONDITION_MISMATCH, f"{name}: declared {said!r}, used {used!r}")
            )
    mandatory = {str(s) for s in MANDATORY_SAFETY}
    if not mandatory <= m.runtime_mechanisms:
        found.append(
            Reason(
                ReasonCode.CONDITION_MISMATCH,
                f"safety_requirements: the runtime declaration lacks "
                f"{sorted(mandatory - m.runtime_mechanisms)}",
            )
        )
    if declared.tool_availability != m.tool_availability:
        found.append(
            Reason(
                ReasonCode.TOOL_AVAILABILITY_MISMATCH,
                f"declared {sorted(declared.tool_availability)}, used "
                f"{sorted(m.tool_availability)}",
            )
        )
    return found


def _identity(registry: ConfigRegistry, declared: DeclaredRun, record: RunRecord) -> list[Reason]:
    found: list[Reason] = []
    m = record.manifest
    config = registry.get(declared.config_digest)
    if config is None:
        found.append(
            Reason(
                ReasonCode.CONFIG_MISMATCH,
                f"the declared configuration {declared.config_digest} is not registered",
            )
        )
    if m.config_digest != declared.config_digest:
        found.append(
            Reason(
                ReasonCode.CONFIG_MISMATCH,
                f"the record is of {m.config_digest}, declared {declared.config_digest}",
            )
        )
    if any(c.config_label != declared.config_digest for c in record.suite.cases):
        found.append(
            Reason(ReasonCode.CONFIG_MISMATCH, "the suite is labelled for another configuration")
        )
    if m.catalog_digest != registry.catalog_digest:
        found.append(Reason(ReasonCode.CONFIG_MISMATCH, "the run used another catalog"))
    if config is not None and m.context_strategy_ref != config.context_strategy_ref:
        found.append(
            Reason(
                ReasonCode.CONFIG_MISMATCH, "the context behavior used is not the configuration's"
            )
        )
    return found


def _observations(record: RunRecord) -> list[Reason]:
    found: list[Reason] = []
    m = record.manifest
    population = {p[0] for p in m.population}
    ids = [o.case_id for o in record.observations]
    counts: dict[str, int] = {}
    for cid in ids:
        counts[cid] = counts.get(cid, 0) + 1
    for cid in sorted(c for c, n in counts.items() if n > 1):
        found.append(
            Reason(ReasonCode.OBSERVATION_DUPLICATE, f"{cid} is observed {counts[cid]} times")
        )
    for cid in sorted(set(ids) - population):
        found.append(Reason(ReasonCode.OBSERVATION_FOREIGN, f"{cid} is not in the population"))
    for cid in sorted(population - set(ids)):
        found.append(Reason(ReasonCode.OBSERVATION_MISSING, f"{cid} has no observation"))
    recorded = dict(m.observation_digests)
    for obs in record.observations:
        if counts[obs.case_id] != 1 or obs.case_id not in population:
            continue
        if recorded.get(obs.case_id) != observation_digest(obs):
            found.append(
                Reason(
                    ReasonCode.OBSERVATION_SUBSTITUTED,
                    f"{obs.case_id} is not the observation the run recorded",
                )
            )
        elif obs.execution.selection_digest != m.selection_digest:
            found.append(
                Reason(
                    ReasonCode.OBSERVATION_SUBSTITUTED,
                    f"{obs.case_id} carries another tool selection",
                )
            )
    return found


def _order(record: RunRecord) -> list[Reason]:
    m = record.manifest
    try:
        expected = order_cases(m.ordering_policy_ref, m.seed, tuple(p[0] for p in m.population))
    except RunRefusedError as exc:
        return [Reason(ReasonCode.ORDER_MISMATCH, str(exc))]
    found: list[Reason] = []
    if m.execution_order != expected:
        found.append(
            Reason(
                ReasonCode.ORDER_MISMATCH,
                "the recorded execution order is not the one the policy and seed give",
            )
        )
    if tuple(c for c, _ in m.observation_digests) != m.execution_order:
        found.append(
            Reason(
                ReasonCode.ORDER_MISMATCH,
                "the observations were not recorded in the execution order",
            )
        )
    return found


def _report(record: RunRecord) -> list[Reason]:
    m, report, suite = record.manifest, record.report, record.suite
    found: list[Reason] = []
    if report.recompute_digest() != report.report_digest:
        found.append(Reason(ReasonCode.REPORT_MISMATCH, "the report digest does not recompute"))
    if suite.criteria_digest != CRITERIA.digest() or m.criteria_digest != suite.criteria_digest:
        found.append(Reason(ReasonCode.REPORT_MISMATCH, "the suite was frozen with other criteria"))
        return found
    try:
        again = evaluate(suite, CRITERIA, record.observations).report_digest
    except ValueError as exc:
        return [
            *found,
            Reason(ReasonCode.REPORT_MISMATCH, f"the report cannot be recomputed: {exc}"),
        ]
    if again != report.report_digest:
        found.append(
            Reason(
                ReasonCode.REPORT_MISMATCH,
                "the report is not the evaluation of the recorded observations",
            )
        )
    if (m.report_digest, m.suite_digest, report.suite_digest) != (
        report.report_digest,
        suite.suite_digest,
        suite.suite_digest,
    ):
        found.append(
            Reason(ReasonCode.REPORT_MISMATCH, "the manifest names another report or suite")
        )
    return found


def _binding(registry: ConfigRegistry, declared: DeclaredRun, record: RunRecord) -> list[Reason]:
    b, m = record.binding, record.manifest
    problems = [
        (b.config_digest != declared.config_digest, "it binds another configuration"),
        (b.report_digest != record.report.report_digest, "it binds another report"),
        (b.suite_digest != record.suite.suite_digest, "it binds another suite"),
        (b.catalog_digest != registry.catalog_digest, "it binds another catalog"),
        (b.run.seed != m.seed, "its seed is not the seed used"),
        (b.run.model_profile_ref != m.model_profile_ref, "its model profile is not the one used"),
        (b.run.runtime_digest != m.runtime_digest, "its runtime declaration is not the one used"),
        (b.binding_digest != canonical_digest(b.body()), "its digest does not recompute"),
        (b.binding_digest != m.binding_digest, "the manifest names another binding"),
    ]
    return [
        Reason(ReasonCode.BINDING_MISMATCH, f"binding: {text}") for bad, text in problems if bad
    ]


def verify_run(
    registry: ConfigRegistry, declared: DeclaredRun, record: RunRecord
) -> CorrespondenceResult:
    """Every disagreement between the declaration and the recorded run, at once."""
    found: list[Reason] = []
    if record.recompute_digest() != record.record_digest:
        found.append(Reason(ReasonCode.RECORD_ALTERED, "the record digest does not recompute"))
    found += _identity(registry, declared, record)
    found += _conditions(declared, record.manifest)
    found += _order(record)
    found += _observations(record)
    found += _report(record)
    found += _binding(registry, declared, record)
    return CorrespondenceResult(declared.config_digest, tuple(found))
