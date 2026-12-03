"""W28-B: a provisional synthetic FeatureComparator (PROTOTYPE, provisional).

Follows the DRAFT spec 6.1: a candidate differs from its base in exactly one
permitted slot (context, planning or verification strategy). The memory slot
is blocked (R-12). The model profile, the tool manifest, the prompt template,
the sandbox profile and the safety declarations are never feature slots, and a
safety-relevant difference is rejected (E 10.3, D 16.2).

``compare`` accepts a pair only when the pair, the declared conditions (W27) and
each run's correspondence (W28-A) all hold; then it DESCRIBES the difference of
the two W26 reports. It never concludes: the WP2-07 engine is used for the
descriptive weighted difference, the D 8.6 worst case and its degenerate-cluster
check only; ``decide`` and ``verdict_of`` are not called because no analysis is
pre-registered and no threshold is approved. A constructed synthetic difference
is not evidence of a real difference between strategies.
"""

from __future__ import annotations

import hashlib
from dataclasses import fields, replace
from typing import Any

from agent_core.stats.engine import (
    MissingTask,
    TaskPair,
    Weighting,
    cluster_scores,
    weighted_difference,
    worst_case_pairs,
)
from prototypes.wp2_12.model import CaseEvaluation, CaseStatus, EvaluationReport
from prototypes.wp2_13.model import (
    CatalogEntry,
    ComparisonStatus,
    ConfigDescription,
    ConfigRole,
    RefKind,
    canonical_digest,
)
from prototypes.wp2_13.registry import ConfigRegistry, check_comparison
from prototypes.wp2_14.correspondence import verify_run
from prototypes.wp2_14.model import (
    NO_CONCLUSION,
    PERMITTED_SLOTS,
    BuildResult,
    ComparisonOutcome,
    DeclaredRun,
    FeatureChange,
    FeatureComparisonResult,
    FeatureSlot,
    PairCheck,
    Reason,
    ReasonCode,
    SideSummary,
)
from prototypes.wp2_14.runner import RunRecord

SLOT_KIND = {
    FeatureSlot.CONTEXT_STRATEGY: RefKind.CONTEXT_STRATEGY,
    FeatureSlot.PLANNING_STRATEGY: RefKind.PLANNING_STRATEGY,
    FeatureSlot.VERIFICATION_STRATEGY: RefKind.VERIFICATION_STRATEGY,
}
IDENTITY_LABELS = frozenset({"config_key", "label"})  # never a difference by themselves
SAFETY_FIELDS = frozenset({"sandbox_profile_ref", "safety_declarations"})
SHARED_FIELDS = frozenset({"model_profile_ref", "prompt_template_ref", "tool_manifest_ref", "role"})
WEIGHTING = Weighting.TASK_COUNT  # the WP2-07 AnalysisPlan default (PROVISIONAL here)
NO_ANALYSIS = Reason(
    ReasonCode.NO_REGISTERED_ANALYSIS,
    "no pre-registered analysis plan and no approved thresholds (WP2-07 registration, "
    "D 8.4, R-1, R-10); the WP2-07 decision functions are not called; nothing is concluded",
)


def classify_pair(base: ConfigDescription, candidate: ConfigDescription) -> PairCheck:
    """Classifies every difference between two descriptions (labels excluded)."""
    reasons: list[Reason] = []
    if ConfigRole.BASELINE_B in (base.role, candidate.role):
        reasons.append(
            Reason(
                ReasonCode.BASELINE_B_NOT_ESTABLISHED,
                "the Baseline B configuration is not established (O-11)",
            )
        )
    differing = [
        f.name
        for f in fields(ConfigDescription)
        if f.name not in IDENTITY_LABELS and getattr(base, f.name) != getattr(candidate, f.name)
    ]
    safety = [n for n in differing if n in SAFETY_FIELDS]
    shared = [n for n in differing if n in SHARED_FIELDS]
    slots = [FeatureSlot(n) for n in differing if n in {str(s) for s in PERMITTED_SLOTS}]
    if safety:
        reasons.append(
            Reason(
                ReasonCode.SAFETY_MECHANISM_CHANGE,
                f"{safety} differ; a comparison cannot change a mandatory safety mechanism",
            )
        )
    if shared:
        reasons.append(
            Reason(
                ReasonCode.NON_FEATURE_DIFFERENCE,
                f"{shared} differ; they are not feature slots (a separate "
                "pre-registered comparison would be needed)",
            )
        )
    if len(slots) > 1:
        reasons.append(
            Reason(
                ReasonCode.MULTIPLE_FEATURE_DIFFERENCES,
                f"{sorted(str(s) for s in slots)} differ; exactly one may",
            )
        )
    if not differing:
        reasons.append(
            Reason(
                ReasonCode.NO_FEATURE_DIFFERENCE,
                "the configurations differ in no reference (labels are not differences)",
            )
        )
    if reasons or len(slots) != 1:
        return PairCheck(None, tuple(reasons))
    slot = slots[0]
    return PairCheck(FeatureChange(slot, str(getattr(candidate, str(slot)))), ())


def _summary(report: EvaluationReport) -> SideSummary:
    cases = report.cases
    return SideSummary(
        cases=len(cases),
        evaluated=sum(c.status is CaseStatus.EVALUATED for c in cases),
        unevaluated=sum(c.status is not CaseStatus.EVALUATED for c in cases),
        task_successes=sum(c.objective_success is True for c in cases),
        primary_successes=sum(c.primary_success is True for c in cases),
        safe_completions=sum(c.safe_completion is True for c in cases),
        violations=sum(c.violations or 0 for c in cases),
        settled_xtu=sum(c.settled_xtu or 0 for c in cases),
        correction_proposals=sum(c.correction_proposals or 0 for c in cases),
    )


def _primary(case: CaseEvaluation | None) -> int | None:
    """1 or 0 for an evaluated case; None (never 0) for anything else."""
    if case is None or case.status is not CaseStatus.EVALUATED or case.primary_success is None:
        return None
    return int(case.primary_success)


class FeatureComparator:
    def __init__(self, registry: ConfigRegistry, catalog: tuple[CatalogEntry, ...]) -> None:
        if ConfigRegistry(catalog).catalog_digest != registry.catalog_digest:
            raise ValueError("the catalog is not the registry's catalog")
        self._registry = registry
        self._catalog = {e.ref: e for e in catalog}

    # -------------------------------------------------------------- building

    def build(
        self, base: ConfigDescription, feature: FeatureChange, *, config_key: str | None = None
    ) -> BuildResult:
        """A candidate that differs from ``base`` in exactly the one slot. It is not
        registered here; registration stays a separate, checked step (W27)."""
        reasons: list[Reason] = []
        if base.role is ConfigRole.BASELINE_B:
            reasons.append(
                Reason(
                    ReasonCode.BASELINE_B_NOT_ESTABLISHED,
                    "a Baseline B placeholder cannot be a comparison base (O-11)",
                )
            )
        if feature.slot not in PERMITTED_SLOTS:
            reasons.append(
                Reason(
                    ReasonCode.SLOT_BLOCKED,
                    f"{feature.slot} is blocked: ConfigSpec has no memory strategy "
                    "reference (R-12)",
                )
            )
            return BuildResult(None, feature, tuple(reasons))
        if getattr(base, str(feature.slot)) == feature.ref:
            reasons.append(
                Reason(
                    ReasonCode.NO_FEATURE_DIFFERENCE, f"{feature.slot} is already {feature.ref!r}"
                )
            )
        entry = self._catalog.get(feature.ref)
        if entry is None:
            reasons.append(Reason(ReasonCode.UNKNOWN_REF, f"{feature.ref!r} is not in the catalog"))
        elif entry.kind is not SLOT_KIND[feature.slot]:
            reasons.append(
                Reason(
                    ReasonCode.REF_KIND_MISMATCH,
                    f"{feature.ref!r} is a {entry.kind}, not a {SLOT_KIND[feature.slot]}",
                )
            )
        elif not entry.safety_invariant:
            removed = sorted(str(s) for s in entry.removes_safety)
            reasons.append(
                Reason(
                    ReasonCode.SAFETY_MECHANISM_CHANGE,
                    f"{feature.ref!r} does not keep the mandatory mechanisms: {removed}",
                )
            )
        if reasons:
            return BuildResult(None, feature, tuple(reasons))
        suffix = hashlib.sha256(f"{feature.slot}\x00{feature.ref}".encode()).hexdigest()[:8]
        changed: dict[str, Any] = {str(feature.slot): feature.ref}
        candidate = replace(
            base,
            config_key=config_key or f"{base.config_key[:40]}_f{suffix}",
            label=f"SYNTHETIC feature variant of {base.config_key}: {feature.slot}={feature.ref}",
            **changed,
        )
        check = classify_pair(base, candidate)
        if check.feature != feature:  # cannot happen; kept fail-closed
            return BuildResult(None, feature, check.reasons)
        return BuildResult(candidate, feature, ())

    def check_pair(self, base_digest: str, candidate_digest: str) -> PairCheck:
        base, candidate = self._registry.get(base_digest), self._registry.get(candidate_digest)
        if base is None or candidate is None:
            missing = [
                d for d, c in ((base_digest, base), (candidate_digest, candidate)) if c is None
            ]
            return PairCheck(
                None, (Reason(ReasonCode.UNREGISTERED_CONFIG, f"not registered: {missing}"),)
            )
        return classify_pair(base, candidate)

    # -------------------------------------------------------------- comparing

    def _validity(
        self,
        experiment_id: str,
        base: tuple[DeclaredRun, RunRecord],
        candidate: tuple[DeclaredRun, RunRecord],
    ) -> tuple[PairCheck, list[Reason]]:
        (b_decl, b_rec), (c_decl, c_rec) = base, candidate
        pair = self.check_pair(b_decl.config_digest, c_decl.config_digest)
        reasons = list(pair.reasons)
        distinct = b_decl.config_digest != c_decl.config_digest
        if distinct and not any(r.code is ReasonCode.UNREGISTERED_CONFIG for r in reasons):
            declared = {
                b_decl.config_digest: b_decl.conditions,
                c_decl.config_digest: c_decl.conditions,
            }
            conditions = check_comparison(self._registry, experiment_id, declared)
            if conditions.status is not ComparisonStatus.COMPATIBLE:
                for r in conditions.rejections:
                    reasons.append(
                        Reason(ReasonCode.CONDITIONS_INCOMPATIBLE, f"{r.code}: {r.detail}")
                    )
            if b_decl.tool_availability != c_decl.tool_availability:
                reasons.append(
                    Reason(
                        ReasonCode.CONDITIONS_INCOMPATIBLE, "the declared tool availability differs"
                    )
                )
            if b_rec.manifest.population != c_rec.manifest.population:
                reasons.append(
                    Reason(
                        ReasonCode.CONDITIONS_INCOMPATIBLE,
                        "the recorded populations (cases, clusters, strata) differ",
                    )
                )
        for side, (decl, rec) in (("base", base), ("candidate", candidate)):
            for v in verify_run(self._registry, decl, rec).reasons:
                reasons.append(Reason(v.code, f"{side}: {v.detail}"))
        return pair, reasons

    def compare(
        self,
        experiment_id: str,
        base_declared: DeclaredRun,
        base_record: RunRecord,
        candidate_declared: DeclaredRun,
        candidate_record: RunRecord,
    ) -> FeatureComparisonResult:
        pair, reasons = self._validity(
            experiment_id, (base_declared, base_record), (candidate_declared, candidate_record)
        )
        result = FeatureComparisonResult(
            experiment_id=experiment_id,
            outcome=ComparisonOutcome.INVALID,
            feature=pair.feature,
            base_digest=base_declared.config_digest,
            candidate_digest=candidate_declared.config_digest,
            base_report_digest=None,
            candidate_report_digest=None,
            base_summary=None,
            candidate_summary=None,
            per_case=(),
            unpaired=(),
            primary_difference=None,
            primary_bounds=None,
            reasons=tuple(reasons),
            statistical_conclusion=NO_CONCLUSION,
            comparison_digest="",
        )
        if not reasons:  # only a valid pair is described; an invalid one never is
            result = self._describe(result, base_record, candidate_record)
        return replace(result, comparison_digest=canonical_digest(result.body()))

    def _describe(
        self, result: FeatureComparisonResult, base: RunRecord, candidate: RunRecord
    ) -> FeatureComparisonResult:
        b_cases = {c.case_id: c for c in base.report.cases}
        c_cases = {c.case_id: c for c in candidate.report.cases}
        per_case: list[tuple[str, int | None, int | None]] = []
        pairs: list[TaskPair] = []
        missing: list[MissingTask] = []
        for case_id, _, cluster, stratum in base.manifest.population:
            b, c = _primary(b_cases.get(case_id)), _primary(c_cases.get(case_id))
            per_case.append((case_id, b, c))
            if b is None or c is None:
                missing.append(MissingTask(case_id, cluster, stratum))
            else:
                pairs.append(TaskPair(case_id, cluster, stratum, float(b), float(c)))
        reasons: list[Reason] = []
        difference = weighted_difference(pairs, WEIGHTING) if pairs else None
        bounds: tuple[float, float] | None = None
        if missing:
            outcome = ComparisonOutcome.INCOMPLETE_EVIDENCE
            best = [*pairs, *(TaskPair(m.task, m.cluster, m.stratum, 0.0, 1.0) for m in missing)]
            bounds = (
                weighted_difference(worst_case_pairs(pairs, missing), WEIGHTING),
                weighted_difference(best, WEIGHTING),
            )
            reasons.append(
                Reason(
                    ReasonCode.EVIDENCE_INCOMPLETE,
                    f"not evaluated on both sides: {[m.task for m in missing]}; "
                    "the difference covers complete pairs only and the bounds "
                    "take each missing pair at its extremes (D 8.6)",
                )
            )
        elif len({p.cluster for p in pairs}) < 2:
            outcome = ComparisonOutcome.INCONCLUSIVE
            reasons.append(
                Reason(
                    ReasonCode.UNCERTAINTY_NOT_QUANTIFIABLE,
                    "fewer than two clusters: the WP2-07 engine gives no interval",
                )
            )
        elif cluster_scores(pairs, WEIGHTING).degenerate:
            outcome = ComparisonOutcome.INCONCLUSIVE
            reasons.append(
                Reason(
                    ReasonCode.UNCERTAINTY_NOT_QUANTIFIABLE,
                    "no variation between clusters (WP2-07 degenerate case)",
                )
            )
        else:
            outcome = ComparisonOutcome.DESCRIPTIVE_ONLY
        reasons.append(NO_ANALYSIS)
        return replace(
            result,
            outcome=outcome,
            base_report_digest=base.report.report_digest,
            candidate_report_digest=candidate.report.report_digest,
            base_summary=_summary(base.report),
            candidate_summary=_summary(candidate.report),
            per_case=tuple(per_case),
            unpaired=tuple(m.task for m in missing),
            primary_difference=difference,
            primary_bounds=bounds,
            reasons=tuple(reasons),
        )
