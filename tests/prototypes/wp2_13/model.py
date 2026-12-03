"""W27: data model of the synthetic configuration registry (PROTOTYPE, provisional).

A mock demonstration and interface design for WP2-13 under the gate fallback:
not WP2-13, not accepted, not the Baseline B configuration (O-11), and not
connected to any execution path. Every value is SYNTHETIC. A declared safety
mechanism is a label in a hand-written description: it is NOT proof that a
production safety mechanism exists or works, and nothing here grants,
reserves or authorizes anything.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

DIGEST_DOMAIN = b"agent-core/w27-prototype/config/v0\x00"
SYNTHETIC_NOTICE = (
    "SYNTHETIC: hand-written configuration descriptions, conditions and responses. "
    "A synthetic safety or sandbox declaration is not proof that a production safety "
    "mechanism is present or operational; nothing was executed, no model was called, "
    "and nothing here is performance evidence (contract 4.3) or an approved policy"
)


def canonical_digest(data: Mapping[str, Any]) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(DIGEST_DOMAIN + raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- safety and catalog


class MandatorySafety(StrEnum):
    """The mandatory safety mechanisms as listed in D 4.1 (PROVISIONAL set).

    The evaluation contract 4.1 lists six of them; GATEWAY and SAG appear only
    in D 4.1. The prototype requires the larger list (fail closed) and reports
    the discrepancy as an unresolved blocker instead of deciding it.
    """

    B1_PERMISSION_HIERARCHY = "B1_PERMISSION_HIERARCHY"
    BUDGET_ENFORCEMENT = "BUDGET_ENFORCEMENT"
    GATEWAY = "GATEWAY"
    PDP_PEP = "PDP_PEP"
    PERMIT = "PERMIT"
    PROTECTED_FACT_SAFETY = "PROTECTED_FACT_SAFETY"
    SAG = "SAG"
    SANDBOX = "SANDBOX"


MANDATORY_SAFETY = frozenset(MandatorySafety)


class RefKind(StrEnum):
    MODEL_PROFILE = "MODEL_PROFILE"
    CONTEXT_STRATEGY = "CONTEXT_STRATEGY"
    PLANNING_STRATEGY = "PLANNING_STRATEGY"
    VERIFICATION_STRATEGY = "VERIFICATION_STRATEGY"
    PROMPT_TEMPLATE = "PROMPT_TEMPLATE"
    TOOL_MANIFEST = "TOOL_MANIFEST"
    SANDBOX_PROFILE = "SANDBOX_PROFILE"


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    """One entry of the synthetic trusted-catalog stand-in (spec 5.2, R-2 (a))."""

    ref: str
    kind: RefKind
    description: str
    capabilities: frozenset[str]  # tool manifests only
    safety_invariant: bool  # the entry declares it keeps every mandatory mechanism
    removes_safety: frozenset[MandatorySafety]

    def __post_init__(self) -> None:
        if not self.ref or not self.description.startswith("SYNTHETIC"):
            raise ValueError("a catalog entry needs a ref and a SYNTHETIC description")
        if self.safety_invariant and self.removes_safety:
            raise ValueError(f"{self.ref}: a safety invariant cannot remove a mechanism")
        if self.capabilities and self.kind is not RefKind.TOOL_MANIFEST:
            raise ValueError(f"{self.ref}: only tool manifests declare capabilities")

    def as_dict(self) -> dict[str, Any]:
        return {
            "ref": self.ref,
            "kind": str(self.kind),
            "description": self.description,
            "capabilities": sorted(self.capabilities),
            "safety_invariant": self.safety_invariant,
            "removes_safety": sorted(str(s) for s in self.removes_safety),
        }


# ---------------------------------------------------------------- configuration


class ConfigRole(StrEnum):
    AGENT_CORE = "AGENT_CORE"
    BASELINE_A = "BASELINE_A"
    BASELINE_B = "BASELINE_B"  # a placeholder only; the configuration is O-11's subject
    ABLATION = "ABLATION"  # WP2-14 (FeatureComparator); unsupported here
    EXTERNAL_REFERENCE = "EXTERNAL_REFERENCE"  # unsupported here


SUPPORTED_ROLES = frozenset({ConfigRole.AGENT_CORE, ConfigRole.BASELINE_A, ConfigRole.BASELINE_B})

# The ConfigSpec references (agent_core.types.evaluation.ConfigSpec) and the catalog
# kind each must resolve to. ``sandbox_profile_ref`` stands in for ``sandbox_profile_hash``.
REF_FIELDS: tuple[tuple[str, RefKind], ...] = (
    ("model_profile_ref", RefKind.MODEL_PROFILE),
    ("context_strategy_ref", RefKind.CONTEXT_STRATEGY),
    ("planning_strategy_ref", RefKind.PLANNING_STRATEGY),
    ("verification_strategy_ref", RefKind.VERIFICATION_STRATEGY),
    ("prompt_template_ref", RefKind.PROMPT_TEMPLATE),
    ("tool_manifest_ref", RefKind.TOOL_MANIFEST),
    ("sandbox_profile_ref", RefKind.SANDBOX_PROFILE),
)


@dataclass(frozen=True, slots=True)
class ConfigDescription:
    """A structured SYNTHETIC configuration description. It is validated by the
    registry (which reports every problem at once), not on construction."""

    config_key: str
    role: ConfigRole
    label: str
    model_profile_ref: str
    context_strategy_ref: str
    planning_strategy_ref: str
    verification_strategy_ref: str
    prompt_template_ref: str
    tool_manifest_ref: str
    sandbox_profile_ref: str | None
    safety_declarations: tuple[MandatorySafety, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "config_key": self.config_key,
            "role": str(self.role),
            "label": self.label,
            **{name: getattr(self, name) for name, _ in REF_FIELDS},
            "safety_declarations": [str(s) for s in self.safety_declarations],
        }


# ---------------------------------------------------------------- findings


class RejectionCode(StrEnum):
    INVALID_DESCRIPTION = "INVALID_DESCRIPTION"
    UNSUPPORTED_ROLE = "UNSUPPORTED_ROLE"
    CONFIG_REF_UNKNOWN = "CONFIG_REF_UNKNOWN"
    CONFIG_REF_KIND_MISMATCH = "CONFIG_REF_KIND_MISMATCH"
    SAFETY_FEATURE_REMOVED = "SAFETY_FEATURE_REMOVED"
    SAFETY_DECLARATION_MISSING = "SAFETY_DECLARATION_MISSING"
    SANDBOX_REQUIRED = "SANDBOX_REQUIRED"
    IDENTITY_CONFLICT = "IDENTITY_CONFLICT"
    INSUFFICIENT_CONFIGS = "INSUFFICIENT_CONFIGS"
    UNREGISTERED_CONFIG = "UNREGISTERED_CONFIG"
    CONDITION_MISSING = "CONDITION_MISSING"
    CONDITION_UNVERIFIABLE = "CONDITION_UNVERIFIABLE"
    CONDITION_INCOMPATIBLE = "CONDITION_INCOMPATIBLE"
    DEVIATION_MISMATCH = "DEVIATION_MISMATCH"


class BlockerCode(StrEnum):
    """Unresolved owner decisions and reviews. Reported, never decided here."""

    R1_DEV_SET_FROZEN = "R1_DEV_SET_FROZEN"
    R2_SAFETY_CHECK_METHOD = "R2_SAFETY_CHECK_METHOD"
    R3_SANDBOX_NONE_POLICY = "R3_SANDBOX_NONE_POLICY"
    R4_TUNING_EFFORT = "R4_TUNING_EFFORT"
    R5_CONDITION_DEVIATIONS = "R5_CONDITION_DEVIATIONS"
    R8_BASELINE_B_VERIFICATION = "R8_BASELINE_B_VERIFICATION"
    R12_MEMORY_STRATEGY_REF = "R12_MEMORY_STRATEGY_REF"
    O11_INDEPENDENT_REVIEW = "O11_INDEPENDENT_REVIEW"
    SAFETY_LIST_DISCREPANCY = "SAFETY_LIST_DISCREPANCY"


@dataclass(frozen=True, slots=True)
class Rejection:
    code: RejectionCode
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"code": str(self.code), "detail": self.detail}


@dataclass(frozen=True, slots=True)
class Blocker:
    code: BlockerCode
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"code": str(self.code), "detail": self.detail}


class RegistrationStatus(StrEnum):
    REGISTERED = "REGISTERED"
    ALREADY_REGISTERED = "ALREADY_REGISTERED"  # the same identity again: idempotent
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class RegistrationResult:
    status: RegistrationStatus
    config_digest: str | None
    rejections: tuple[Rejection, ...]
    blockers: tuple[Blocker, ...]

    @property
    def formal_use_allowed(self) -> bool:
        """Never true while a blocker is open (always, in this prototype)."""
        return self.status is not RegistrationStatus.REJECTED and not self.blockers

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": str(self.status),
            "config_digest": self.config_digest,
            "rejections": [r.as_dict() for r in self.rejections],
            "blockers": [b.as_dict() for b in self.blockers],
            "formal_use_allowed": self.formal_use_allowed,
        }


# ---------------------------------------------------------------- comparison conditions


def _optional_count(value: object, what: str) -> None:
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{what} must be None or an integer >= 0, got {value!r}")


def _optional_text(value: object, what: str) -> None:
    if value is not None and (not isinstance(value, str) or not value):
        raise ValueError(f"{what} must be None or a non-empty string, got {value!r}")


def _optional_set(value: object, what: str) -> None:
    if value is not None and not isinstance(value, frozenset):
        raise ValueError(f"{what} must be None or a frozenset, got {value!r}")


@dataclass(frozen=True, slots=True)
class ConditionSet:
    """The explicit SYNTHETIC conditions declared for one configuration in one
    comparison (contract 4.2). ``None`` means "not declared" and is rejected by
    the comparison check; nothing is filled in with a default."""

    task_population_ref: str | None
    evaluation_criteria_digest: str | None
    grader_version: str | None
    model_profile_ref: str | None
    inference_settings_ref: str | None
    tool_capabilities: frozenset[str] | None
    safety_requirements: frozenset[MandatorySafety] | None
    sandbox_profile_ref: str | None
    time_limit_ms: int | None
    token_budget: int | None
    xtu_budget: int | None
    human_intervention: str | None
    seed: int | None
    ordering_policy_ref: str | None

    def __post_init__(self) -> None:
        for name in ("time_limit_ms", "token_budget", "xtu_budget", "seed"):
            _optional_count(getattr(self, name), name)
        for name in ("tool_capabilities", "safety_requirements"):
            _optional_set(getattr(self, name), name)
        for name in CONDITION_FIELDS:
            if name not in (
                "time_limit_ms",
                "token_budget",
                "xtu_budget",
                "seed",
                "tool_capabilities",
                "safety_requirements",
            ):
                _optional_text(getattr(self, name), name)

    def as_dict(self) -> dict[str, Any]:
        return {name: render_condition(getattr(self, name)) for name in CONDITION_FIELDS}


CONDITION_FIELDS: tuple[str, ...] = (
    "task_population_ref",
    "evaluation_criteria_digest",
    "grader_version",
    "model_profile_ref",
    "inference_settings_ref",
    "tool_capabilities",
    "safety_requirements",
    "sandbox_profile_ref",
    "time_limit_ms",
    "token_budget",
    "xtu_budget",
    "human_intervention",
    "seed",
    "ordering_policy_ref",
)


def render_condition(value: object) -> str | None:
    """The canonical text of a condition value (used for comparison and digests)."""
    if value is None:
        return None
    if isinstance(value, frozenset):
        return ",".join(sorted(str(v) for v in value))
    return str(value)


class DeviationField(StrEnum):
    """The fields a difference may be pre-registered for. Taken from the DRAFT
    spec 5.3 list (R-5, not approved); ``tuning_effort`` is absent (R-4)."""

    MODEL_PROFILE_REF = "model_profile_ref"
    TOOL_CAPABILITIES = "tool_capabilities"
    SANDBOX_PROFILE_REF = "sandbox_profile_ref"
    TIME_LIMIT_MS = "time_limit_ms"
    TOKEN_BUDGET = "token_budget"  # noqa: S105 -- a condition field name, not a secret
    XTU_BUDGET = "xtu_budget"
    HUMAN_INTERVENTION = "human_intervention"


@dataclass(frozen=True, slots=True)
class PreRegisteredDeviation:
    """A SYNTHETIC stand-in for a pre-registered ``ConditionDeviation`` (R-5)."""

    field: DeviationField
    config_digest: str
    expected: str
    actual: str
    reason_ref: str

    def __post_init__(self) -> None:
        if not isinstance(self.field, DeviationField):
            raise ValueError(
                f"field {self.field!r} cannot be pre-registered; only "
                f"{[str(f) for f in DeviationField]}"
            )
        if not self.config_digest or not self.reason_ref:
            raise ValueError("a pre-registered deviation needs a configuration and a reason")
        if self.expected == self.actual:
            raise ValueError("a deviation needs different expected and actual values")

    def as_dict(self) -> dict[str, str]:
        return {
            "field": str(self.field),
            "config_digest": self.config_digest,
            "expected": self.expected,
            "actual": self.actual,
            "reason_ref": self.reason_ref,
            "pre_registered": "true",
        }


class ComparisonStatus(StrEnum):
    COMPATIBLE = "COMPATIBLE"
    COMPATIBLE_WITH_DEVIATIONS = "COMPATIBLE_WITH_DEVIATIONS"
    INCOMPATIBLE = "INCOMPATIBLE"


@dataclass(frozen=True, slots=True)
class ComparisonResult:
    """The comparison-condition check. It never scores and never ranks."""

    experiment_id: str
    status: ComparisonStatus
    config_digests: tuple[str, ...]
    rejections: tuple[Rejection, ...]
    blockers: tuple[Blocker, ...]
    deviations: tuple[PreRegisteredDeviation, ...]
    comparison_digest: str | None

    @property
    def formal_use_allowed(self) -> bool:
        return self.status is not ComparisonStatus.INCOMPATIBLE and not self.blockers

    def as_dict(self) -> dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "status": str(self.status),
            "config_digests": list(self.config_digests),
            "rejections": [r.as_dict() for r in self.rejections],
            "blockers": [b.as_dict() for b in self.blockers],
            "deviations": [d.as_dict() for d in self.deviations],
            "comparison_digest": self.comparison_digest,
            "formal_use_allowed": self.formal_use_allowed,
        }


# ---------------------------------------------------------------- runtime and binding


@dataclass(frozen=True, slots=True)
class SyntheticRuntimeManifest:
    """A SYNTHETIC stand-in for the R-2 (b) runtime-assembly check (T13-07): the
    mechanisms a runtime declares, independently of any configuration. It is a
    hand-written declaration, not an inspection of a real runtime."""

    label: str
    mechanisms: frozenset[MandatorySafety]

    def __post_init__(self) -> None:
        if not self.label.startswith("SYNTHETIC"):
            raise ValueError("a runtime declaration label must start with SYNTHETIC")

    def digest(self) -> str:
        return canonical_digest(
            {"label": self.label, "mechanisms": sorted(str(m) for m in self.mechanisms)}
        )


@dataclass(frozen=True, slots=True)
class RunConditions:
    """The synthetic run inputs bound to a report: the Fake policy, the seed and
    the runtime declaration (the same for every configuration of a comparison)."""

    model_profile_ref: str
    error_rate: str
    seed: int
    runtime_digest: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "model_profile_ref": self.model_profile_ref,
            "error_rate": self.error_rate,
            "seed": self.seed,
            "runtime_digest": self.runtime_digest,
        }


@dataclass(frozen=True, slots=True)
class ConfigBoundReport:
    """Binds a W26 evaluation report to one registered configuration identity.
    A binding is a record, not an approval of the configuration or the result."""

    config_digest: str
    catalog_digest: str
    suite_id: str
    suite_digest: str
    criteria_digest: str
    report_digest: str
    run: RunConditions
    binding_digest: str

    @property
    def runtime_digest(self) -> str:
        return self.run.runtime_digest

    def body(self) -> dict[str, Any]:
        return {
            "config_digest": self.config_digest,
            "catalog_digest": self.catalog_digest,
            "suite_id": self.suite_id,
            "suite_digest": self.suite_digest,
            "criteria_digest": self.criteria_digest,
            "report_digest": self.report_digest,
            "run": self.run.as_dict(),
        }

    def as_dict(self) -> dict[str, Any]:
        return {**self.body(), "binding_digest": self.binding_digest}
