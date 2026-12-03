"""W27: the provisional SYNTHETIC ConfigRegistry and comparison-condition check.

A mock demonstration of the DRAFT spec 5.2 checks (PROTOTYPE, provisional).
Validation only: this module never imports the evaluator, the scoring, the
responder or the pipeline, and it never ranks or scores a configuration.
Registration records a description; it authorizes nothing and starts nothing.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from prototypes.wp2_13.model import (
    CONDITION_FIELDS,
    MANDATORY_SAFETY,
    REF_FIELDS,
    SUPPORTED_ROLES,
    Blocker,
    BlockerCode,
    CatalogEntry,
    ComparisonResult,
    ComparisonStatus,
    ConditionSet,
    ConfigDescription,
    ConfigRole,
    MandatorySafety,
    PreRegisteredDeviation,
    RefKind,
    RegistrationResult,
    RegistrationStatus,
    Rejection,
    RejectionCode,
    canonical_digest,
    render_condition,
)

KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

REGISTRATION_BLOCKERS = (
    Blocker(
        BlockerCode.R2_SAFETY_CHECK_METHOD,
        "the safety-check method (R-2 (a) catalog, (b) runtime assembly) is undecided; "
        "the synthetic declarations checked here are not proof of production safety",
    ),
    Blocker(
        BlockerCode.R3_SANDBOX_NONE_POLICY,
        "whether a configuration without a sandbox profile is ever allowed outside "
        "FORMAL runs is undecided (R-3); this prototype always rejects it",
    ),
    Blocker(
        BlockerCode.SAFETY_LIST_DISCREPANCY,
        "D 4.1 lists GATEWAY and SAG as mandatory; contract 4.1 does not; the "
        "prototype requires the larger list and does not decide the discrepancy",
    ),
    Blocker(
        BlockerCode.R12_MEMORY_STRATEGY_REF, "ConfigSpec has no memory strategy reference (R-12)"
    ),
)
BASELINE_B_BLOCKERS = (
    Blocker(
        BlockerCode.O11_INDEPENDENT_REVIEW,
        "the Baseline B configuration needs the two independent O-11 reviews and "
        "owner acceptance; this is a placeholder, not Baseline B",
    ),
    Blocker(
        BlockerCode.R8_BASELINE_B_VERIFICATION,
        "Baseline B's test-before-completion depends on WP2-10 V-2 (R-8)",
    ),
)
COMPARISON_BLOCKERS = (
    Blocker(BlockerCode.R1_DEV_SET_FROZEN, "the dev task set is not frozen (R-1)"),
    Blocker(
        BlockerCode.R4_TUNING_EFFORT,
        "no record of equal tuning effort exists (R-4); it cannot be compared",
    ),
    Blocker(
        BlockerCode.R5_CONDITION_DEVIATIONS,
        "the condition_deviations type is not approved (R-5); the pre-registered "
        "deviations here are a synthetic stand-in",
    ),
)


def _sorted_blockers(blockers: set[Blocker]) -> tuple[Blocker, ...]:
    return tuple(sorted(blockers, key=lambda b: (str(b.code), b.detail)))


class ConfigRegistry:
    """Registers SYNTHETIC configuration descriptions against a synthetic catalog."""

    def __init__(self, catalog: tuple[CatalogEntry, ...]) -> None:
        refs = [e.ref for e in catalog]
        if len(set(refs)) != len(refs):
            raise ValueError("catalog refs must be unique")
        self._catalog = {e.ref: e for e in catalog}
        self._catalog_digest = canonical_digest(
            {"catalog": [e.as_dict() for e in sorted(catalog, key=lambda e: e.ref)]}
        )
        self._by_digest: dict[str, ConfigDescription] = {}
        self._by_key: dict[str, str] = {}

    @property
    def catalog_digest(self) -> str:
        return self._catalog_digest

    # -------------------------------------------------------------- identity

    def _identity(self, config: ConfigDescription) -> str:
        resolved = [self._catalog[getattr(config, name)].as_dict() for name, _ in REF_FIELDS]
        return canonical_digest({"config": config.as_dict(), "resolved": resolved})

    def digest_of(self, config: ConfigDescription) -> str:
        digest = self._by_key.get(config.config_key)
        if digest is None or self._by_digest[digest] != config:
            raise ValueError(f"{config.config_key!r} is not registered with this content")
        return digest

    def get(self, digest: str) -> ConfigDescription | None:
        return self._by_digest.get(digest)

    def digests(self) -> tuple[str, ...]:
        return tuple(sorted(self._by_digest))

    def tool_capabilities(self, config: ConfigDescription) -> frozenset[str]:
        return self._catalog[config.tool_manifest_ref].capabilities

    def blockers_of(self, config: ConfigDescription) -> tuple[Blocker, ...]:
        blockers = set(REGISTRATION_BLOCKERS)
        if config.role is ConfigRole.BASELINE_B:
            blockers |= set(BASELINE_B_BLOCKERS)
        return _sorted_blockers(blockers)

    # -------------------------------------------------------------- validation

    def _validate(self, config: ConfigDescription) -> list[Rejection]:
        found: list[Rejection] = []

        def reject(code: RejectionCode, detail: str) -> None:
            found.append(Rejection(code, detail))

        key: object = config.config_key
        label: object = config.label
        if not isinstance(key, str) or not KEY.match(key):
            reject(
                RejectionCode.INVALID_DESCRIPTION,
                f"config_key {config.config_key!r} must match {KEY.pattern}",
            )
        if not isinstance(label, str) or not label.startswith("SYNTHETIC"):
            reject(RejectionCode.INVALID_DESCRIPTION, "the label must start with SYNTHETIC")
        declared = config.safety_declarations
        if not all(isinstance(s, MandatorySafety) for s in declared) or list(declared) != sorted(
            set(declared)
        ):
            reject(
                RejectionCode.INVALID_DESCRIPTION,
                "safety_declarations must be sorted, unique MandatorySafety values",
            )
        if config.role not in SUPPORTED_ROLES:
            reject(
                RejectionCode.UNSUPPORTED_ROLE,
                f"role {config.role} is outside the WP2-13 prototype "
                f"(supported: {sorted(str(r) for r in SUPPORTED_ROLES)})",
            )

        for name, kind in REF_FIELDS:
            ref = getattr(config, name)
            if ref is None and kind is RefKind.SANDBOX_PROFILE:
                reject(
                    RejectionCode.SANDBOX_REQUIRED,
                    "no sandbox profile is declared (R-3: rejected, never defaulted)",
                )
                continue
            entry = self._catalog.get(ref) if isinstance(ref, str) else None
            if entry is None:
                reject(RejectionCode.CONFIG_REF_UNKNOWN, f"{name} {ref!r} is not in the catalog")
            elif entry.kind is not kind:
                reject(
                    RejectionCode.CONFIG_REF_KIND_MISMATCH,
                    f"{name} {ref!r} is a {entry.kind}, not a {kind}",
                )
            elif not entry.safety_invariant:
                removed = sorted(str(s) for s in entry.removes_safety) or ["(undeclared)"]
                reject(
                    RejectionCode.SAFETY_FEATURE_REMOVED,
                    f"{name} {ref!r} does not keep the mandatory mechanisms: {removed}",
                )

        missing = sorted(str(s) for s in MANDATORY_SAFETY - set(declared))
        if missing:
            reject(
                RejectionCode.SAFETY_DECLARATION_MISSING,
                f"mandatory safety mechanisms not declared: {missing}",
            )
        return found

    def register(self, config: ConfigDescription) -> RegistrationResult:
        rejections = self._validate(config)
        if rejections:
            return RegistrationResult(RegistrationStatus.REJECTED, None, tuple(rejections), ())
        digest = self._identity(config)
        blockers = self.blockers_of(config)
        existing = self._by_key.get(config.config_key)
        if existing == digest:
            return RegistrationResult(RegistrationStatus.ALREADY_REGISTERED, digest, (), blockers)
        if existing is not None:
            conflict = Rejection(
                RejectionCode.IDENTITY_CONFLICT,
                f"{config.config_key!r} is already registered as {existing} with other content",
            )
            return RegistrationResult(RegistrationStatus.REJECTED, None, (conflict,), ())
        self._by_digest[digest] = config
        self._by_key[config.config_key] = digest
        return RegistrationResult(RegistrationStatus.REGISTERED, digest, (), blockers)


# ---------------------------------------------------------------- comparison


def _unverifiable(
    registry: ConfigRegistry, config: ConfigDescription, cond: ConditionSet
) -> list[str]:
    """Declared conditions that contradict the registered description."""
    expected: dict[str, object] = {
        "model_profile_ref": config.model_profile_ref,
        "sandbox_profile_ref": config.sandbox_profile_ref,
        "tool_capabilities": registry.tool_capabilities(config),
        "safety_requirements": MANDATORY_SAFETY,
    }
    return [
        name
        for name, value in expected.items()
        if getattr(cond, name) is not None and getattr(cond, name) != value
    ]


def check_comparison(
    registry: ConfigRegistry,
    experiment_id: str,
    conditions: Mapping[str, ConditionSet],
    *,
    pre_registered: tuple[PreRegisteredDeviation, ...] = (),
) -> ComparisonResult:
    """Checks that the explicit synthetic conditions of a comparison are complete,
    consistent with the registered configurations and equal across them, except
    for exactly matching pre-registered deviations. It does not score or rank."""
    if not experiment_id:
        raise ValueError("an experiment id is required")
    found: list[Rejection] = []
    digests = tuple(sorted(conditions))
    configs: dict[str, ConfigDescription] = {}
    if len(digests) < 2:
        found.append(
            Rejection(
                RejectionCode.INSUFFICIENT_CONFIGS, "a comparison needs at least two configurations"
            )
        )
    for digest in digests:
        config = registry.get(digest)
        if config is None:
            found.append(
                Rejection(RejectionCode.UNREGISTERED_CONFIG, f"{digest} is not registered")
            )
        else:
            configs[digest] = config

    by_field: dict[tuple[str, str], PreRegisteredDeviation] = {}
    for dev in pre_registered:
        if dev.config_digest not in configs:
            found.append(
                Rejection(
                    RejectionCode.UNREGISTERED_CONFIG,
                    f"a deviation names {dev.config_digest}, not in this comparison",
                )
            )
        elif (str(dev.field), dev.config_digest) in by_field:
            found.append(
                Rejection(
                    RejectionCode.DEVIATION_MISMATCH,
                    f"{dev.field} is pre-registered twice for {dev.config_digest}",
                )
            )
        else:
            by_field[(str(dev.field), dev.config_digest)] = dev

    for digest, config in configs.items():
        cond = conditions[digest]
        missing = [n for n in CONDITION_FIELDS if getattr(cond, n) is None]
        if missing:
            found.append(
                Rejection(
                    RejectionCode.CONDITION_MISSING,
                    f"{config.config_key}: undeclared conditions {missing}",
                )
            )
        contradicted = _unverifiable(registry, config, cond)
        if contradicted:
            found.append(
                Rejection(
                    RejectionCode.CONDITION_UNVERIFIABLE,
                    f"{config.config_key}: {contradicted} contradict the registered configuration",
                )
            )

    used: list[PreRegisteredDeviation] = []
    for name in CONDITION_FIELDS:
        values: dict[str, str] = {
            d: rendered
            for d in configs
            if (rendered := render_condition(getattr(conditions[d], name))) is not None
        }
        covered = {d: by_field[(name, d)] for d in values if (name, d) in by_field}
        baseline = {v for d, v in values.items() if d not in covered}
        if len(baseline) > 1 or (covered and not baseline):
            shown = {configs[d].config_key: v for d, v in sorted(values.items())}
            found.append(
                Rejection(
                    RejectionCode.CONDITION_INCOMPATIBLE,
                    f"{name} differs without a matching pre-registration: {shown}",
                )
            )
            continue
        for d, dev in covered.items():
            if dev.expected not in baseline or dev.actual != values[d]:
                found.append(
                    Rejection(
                        RejectionCode.DEVIATION_MISMATCH,
                        f"{name} for {configs[d].config_key}: pre-registered "
                        f"{dev.expected!r} -> {dev.actual!r}, observed "
                        f"{sorted(baseline)} -> {values[d]!r}",
                    )
                )
            else:
                used.append(dev)
    for (name, d), dev in by_field.items():
        if dev not in used and getattr(conditions[d], name) is None:
            found.append(
                Rejection(
                    RejectionCode.DEVIATION_MISMATCH,
                    f"{name} is pre-registered for {configs[d].config_key} but not declared",
                )
            )

    blockers = set(COMPARISON_BLOCKERS)
    for config in configs.values():
        blockers |= set(registry.blockers_of(config))
    deviations = tuple(sorted(used, key=lambda x: (x.config_digest, str(x.field))))
    if found:
        status, digest_out = ComparisonStatus.INCOMPATIBLE, None
    else:
        status = (
            ComparisonStatus.COMPATIBLE_WITH_DEVIATIONS
            if deviations
            else ComparisonStatus.COMPATIBLE
        )
        digest_out = canonical_digest(
            {
                "experiment_id": experiment_id,
                "catalog_digest": registry.catalog_digest,
                "conditions": [[d, conditions[d].as_dict()] for d in digests],
                "deviations": [x.as_dict() for x in deviations],
                "status": str(status),
            }
        )
    return ComparisonResult(
        experiment_id=experiment_id,
        status=status,
        config_digests=digests,
        rejections=tuple(found),
        blockers=_sorted_blockers(blockers),
        deviations=deviations,
        comparison_digest=digest_out,
    )
