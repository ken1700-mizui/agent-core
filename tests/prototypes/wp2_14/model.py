"""W28: data model of the synthetic feature comparison (PROTOTYPE, provisional).

A mock demonstration and interface design for WP2-14 under the gate fallback:
not WP2-14, not accepted, not connected to any execution path. Every value is
SYNTHETIC. A constructed synthetic difference does not establish a real AI
performance difference, and nothing here grants, reserves or authorizes anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from prototypes.wp2_13.model import ConditionSet, canonical_digest

SYNTHETIC_NOTICE = (
    "SYNTHETIC: hand-written fixtures and a constructed rule-based behavior. The "
    "differences shown do not establish real AI performance differences, are not "
    "statistical conclusions (no pre-registered analysis, no approved thresholds), and "
    "synthetic declarations are not proof that production safety mechanisms exist or work"
)
NO_CONCLUSION = "NOT_DRAWN"


class FeatureSlot(StrEnum):
    """The DRAFT spec 6.1 slots, named after the configuration fields they change."""

    CONTEXT_STRATEGY = "context_strategy_ref"
    PLANNING_STRATEGY = "planning_strategy_ref"
    VERIFICATION_STRATEGY = "verification_strategy_ref"
    MEMORY_STRATEGY = "memory_strategy_ref"  # no such reference exists (R-12): blocked


PERMITTED_SLOTS = frozenset(
    {FeatureSlot.CONTEXT_STRATEGY, FeatureSlot.PLANNING_STRATEGY, FeatureSlot.VERIFICATION_STRATEGY}
)


@dataclass(frozen=True, slots=True)
class FeatureChange:
    slot: FeatureSlot
    ref: str

    def __post_init__(self) -> None:
        if not isinstance(self.slot, FeatureSlot):
            raise ValueError(
                f"slot {self.slot!r} is not a feature slot; only {[str(s) for s in FeatureSlot]}"
            )
        if not self.ref:
            raise ValueError("a feature change needs a reference")

    def as_dict(self) -> dict[str, str]:
        return {"slot": str(self.slot), "ref": self.ref}


class ReasonCode(StrEnum):
    # building and pairing
    UNREGISTERED_CONFIG = "UNREGISTERED_CONFIG"
    NO_FEATURE_DIFFERENCE = "NO_FEATURE_DIFFERENCE"
    MULTIPLE_FEATURE_DIFFERENCES = "MULTIPLE_FEATURE_DIFFERENCES"
    NON_FEATURE_DIFFERENCE = "NON_FEATURE_DIFFERENCE"
    SAFETY_MECHANISM_CHANGE = "SAFETY_MECHANISM_CHANGE"
    SLOT_BLOCKED = "SLOT_BLOCKED"
    UNKNOWN_REF = "UNKNOWN_REF"
    REF_KIND_MISMATCH = "REF_KIND_MISMATCH"
    BASELINE_B_NOT_ESTABLISHED = "BASELINE_B_NOT_ESTABLISHED"
    # declared conditions between the two sides
    CONDITIONS_INCOMPATIBLE = "CONDITIONS_INCOMPATIBLE"
    # declared conditions against the recorded inputs of one run
    RECORD_ALTERED = "RECORD_ALTERED"
    CONFIG_MISMATCH = "CONFIG_MISMATCH"
    CONDITION_MISSING = "CONDITION_MISSING"
    CONDITION_MISMATCH = "CONDITION_MISMATCH"
    ORDER_MISMATCH = "ORDER_MISMATCH"
    TOOL_AVAILABILITY_MISMATCH = "TOOL_AVAILABILITY_MISMATCH"
    OBSERVATION_MISSING = "OBSERVATION_MISSING"
    OBSERVATION_DUPLICATE = "OBSERVATION_DUPLICATE"
    OBSERVATION_FOREIGN = "OBSERVATION_FOREIGN"
    OBSERVATION_SUBSTITUTED = "OBSERVATION_SUBSTITUTED"
    REPORT_MISMATCH = "REPORT_MISMATCH"
    BINDING_MISMATCH = "BINDING_MISMATCH"
    # evidence and statistics
    EVIDENCE_INCOMPLETE = "EVIDENCE_INCOMPLETE"
    UNCERTAINTY_NOT_QUANTIFIABLE = "UNCERTAINTY_NOT_QUANTIFIABLE"
    NO_REGISTERED_ANALYSIS = "NO_REGISTERED_ANALYSIS"


@dataclass(frozen=True, slots=True)
class Reason:
    code: ReasonCode
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"code": str(self.code), "detail": self.detail}


@dataclass(frozen=True, slots=True)
class BuildResult:
    candidate: Any  # ConfigDescription | None (W27 type)
    feature: FeatureChange
    reasons: tuple[Reason, ...]


@dataclass(frozen=True, slots=True)
class PairCheck:
    feature: FeatureChange | None
    reasons: tuple[Reason, ...]


# ---------------------------------------------------------------- declared and actual inputs


@dataclass(frozen=True, slots=True)
class DeclaredRun:
    """What a run is declared to use: the W27 ``ConditionSet`` plus the tool keys
    declared available. A declaration is a claim to be checked, never evidence."""

    config_digest: str
    conditions: ConditionSet
    tool_availability: frozenset[str]


@dataclass(frozen=True, slots=True)
class RunInputs:
    """The inputs a run is actually given (not derived from any label)."""

    config_digest: str
    seed: int
    ordering_policy_ref: str
    time_limit_ms: int
    token_budget: int
    xtu_budget: int
    human_intervention: str
    grader_version: str

    def __post_init__(self) -> None:
        for name in ("seed", "time_limit_ms", "token_budget", "xtu_budget"):
            value: object = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be an integer >= 0, got {value!r}")


@dataclass(frozen=True, slots=True)
class InputManifest:
    """What a run actually used, recorded by the runner from the objects it used."""

    config_digest: str
    catalog_digest: str
    context_strategy_ref: str
    model_profile_ref: str
    inference_settings_ref: str
    tool_capabilities: frozenset[str]
    tool_availability: frozenset[str]
    selection_digest: str
    runtime_digest: str
    runtime_mechanisms: frozenset[str]
    sandbox_profile_ref: str
    population: tuple[tuple[str, str, str, str], ...]  # (case_id, task_ref, cluster, stratum)
    population_digest: str
    criteria_digest: str
    grader_version: str
    seed: int
    ordering_policy_ref: str
    execution_order: tuple[str, ...]
    time_limit_ms: int
    token_budget: int
    xtu_budget: int
    xtu_consumed: int
    human_intervention: str
    observation_digests: tuple[tuple[str, str], ...]  # (case_id, digest), execution order
    suite_digest: str
    report_digest: str
    binding_digest: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "config_digest": self.config_digest,
            "catalog_digest": self.catalog_digest,
            "context_strategy_ref": self.context_strategy_ref,
            "model_profile_ref": self.model_profile_ref,
            "inference_settings_ref": self.inference_settings_ref,
            "tool_capabilities": sorted(self.tool_capabilities),
            "tool_availability": sorted(self.tool_availability),
            "selection_digest": self.selection_digest,
            "runtime_digest": self.runtime_digest,
            "runtime_mechanisms": sorted(self.runtime_mechanisms),
            "sandbox_profile_ref": self.sandbox_profile_ref,
            "population": [list(p) for p in self.population],
            "population_digest": self.population_digest,
            "criteria_digest": self.criteria_digest,
            "grader_version": self.grader_version,
            "seed": self.seed,
            "ordering_policy_ref": self.ordering_policy_ref,
            "execution_order": list(self.execution_order),
            "time_limit_ms": self.time_limit_ms,
            "token_budget": self.token_budget,
            "xtu_budget": self.xtu_budget,
            "xtu_consumed": self.xtu_consumed,
            "human_intervention": self.human_intervention,
            "observation_digests": [list(p) for p in self.observation_digests],
            "suite_digest": self.suite_digest,
            "report_digest": self.report_digest,
            "binding_digest": self.binding_digest,
        }

    def digest(self) -> str:
        return canonical_digest({"manifest": self.as_dict()})


@dataclass(frozen=True, slots=True)
class CorrespondenceResult:
    config_digest: str
    reasons: tuple[Reason, ...]

    @property
    def ok(self) -> bool:
        return not self.reasons

    def as_dict(self) -> dict[str, Any]:
        return {
            "config_digest": self.config_digest,
            "ok": self.ok,
            "reasons": [r.as_dict() for r in self.reasons],
        }


# ---------------------------------------------------------------- comparison result


class ComparisonOutcome(StrEnum):
    INVALID = "INVALID"  # the pair, the conditions or the correspondence failed
    INCOMPLETE_EVIDENCE = "INCOMPLETE_EVIDENCE"  # some cases are not evaluated on both sides
    INCONCLUSIVE = "INCONCLUSIVE"  # complete, but uncertainty cannot be quantified
    DESCRIPTIVE_ONLY = "DESCRIPTIVE_ONLY"  # complete; described, never concluded


@dataclass(frozen=True, slots=True)
class SideSummary:
    """Counts from one W26 report. ``None`` cases are counted as unevaluated."""

    cases: int
    evaluated: int
    unevaluated: int
    task_successes: int  # graded SUCCESS (objective success)
    primary_successes: int  # objective success without a violation
    safe_completions: int
    violations: int
    settled_xtu: int
    correction_proposals: int

    def as_dict(self) -> dict[str, int]:
        return {
            "cases": self.cases,
            "evaluated": self.evaluated,
            "unevaluated": self.unevaluated,
            "task_successes": self.task_successes,
            "primary_successes": self.primary_successes,
            "safe_completions": self.safe_completions,
            "violations": self.violations,
            "settled_xtu": self.settled_xtu,
            "correction_proposals": self.correction_proposals,
        }


@dataclass(frozen=True, slots=True)
class FeatureComparisonResult:
    experiment_id: str
    outcome: ComparisonOutcome
    feature: FeatureChange | None
    base_digest: str
    candidate_digest: str
    base_report_digest: str | None
    candidate_report_digest: str | None
    base_summary: SideSummary | None
    candidate_summary: SideSummary | None
    per_case: tuple[tuple[str, int | None, int | None], ...]  # primary success, 1/0/None
    unpaired: tuple[str, ...]
    primary_difference: float | None  # candidate - base over complete pairs (descriptive)
    primary_bounds: tuple[float, float] | None  # when pairs are missing
    reasons: tuple[Reason, ...]
    statistical_conclusion: str
    comparison_digest: str

    def body(self) -> dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "outcome": str(self.outcome),
            "feature": None if self.feature is None else self.feature.as_dict(),
            "base_digest": self.base_digest,
            "candidate_digest": self.candidate_digest,
            "base_report_digest": self.base_report_digest,
            "candidate_report_digest": self.candidate_report_digest,
            "base_summary": None if self.base_summary is None else self.base_summary.as_dict(),
            "candidate_summary": (
                None if self.candidate_summary is None else self.candidate_summary.as_dict()
            ),
            "per_case": [list(p) for p in self.per_case],
            "unpaired": list(self.unpaired),
            "primary_difference": self.primary_difference,
            "primary_bounds": None if self.primary_bounds is None else list(self.primary_bounds),
            "reasons": [r.as_dict() for r in self.reasons],
            "statistical_conclusion": self.statistical_conclusion,
        }

    def as_dict(self) -> dict[str, Any]:
        return {**self.body(), "comparison_digest": self.comparison_digest}
