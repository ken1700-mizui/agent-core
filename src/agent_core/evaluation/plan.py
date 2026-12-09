"""U15a (U13 decision 3): the analysis plan document and its digest.

``AnalysisPlanDoc`` holds every field of the registered ``AnalysisPlan`` and of
the ``Registration`` (stats.engine), and which of the spec's two configurations
is the baseline and which the candidate (U15b). Its digest (a fixed domain, the canonical
JSON) is ``ExperimentSpec.analysis_plan_ref``. The owner keeps the document next
to the spec (U07 6, item 10); the Results Store does not hold it (no record
format change). The Controller recomputes the digest before it analyses or
decides, and refuses a document that does not match or is not registered.

U28b (U13 decision 6, the preregistration's revision 1, approved by the owner
on 2026-12-08): the registration names the width of the Monte Carlo band
(``mc_band_standard_errors``; U13 decision 3: "the band's width goes here
too"). The format is v3; a v2 document (without the band) is refused.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Literal

from agent_core.stats.engine import (
    REGISTERED_MC_BAND_STANDARD_ERRORS,
    AnalysisPlan,
    Evidence,
    Maintained,
    Registration,
    Rule,
    Weighting,
)
from agent_core.types.base import FrozenModel
from agent_core.types.errors import AgentCoreError
from agent_core.types.evaluation import ExperimentSpec
from agent_core.types.serialization import dump_json
from agent_core.types.values import Digest

_DOMAIN = b"agent-core/analysis-plan/v3\x00"


class AnalysisPlanError(AgentCoreError):
    """The analysis plan document does not bind the experiment: refused."""

    code = "ANALYSIS_PLAN_REFUSED"


class PlanFields(FrozenModel):
    seed: int
    iterations: int
    level: float
    weighting: Weighting
    min_clusters_for_t: int
    sensitivity: bool
    sign_flip_patterns: int
    registered: bool


class MaintainedFields(FrozenModel):
    name: str
    delta_ni: float
    allow_degraded_within_margin: bool


class RegistrationFields(FrozenModel):
    rule: Rule
    maintained: tuple[MaintainedFields, ...]
    primary: str
    delta_imp_primary: float
    evidence_a: Evidence
    rule_b: tuple[str, ...]
    delta_imp_b: float
    evidence_b: Evidence
    alpha_one_sided: float
    mc_band_standard_errors: int  # U28b (U13 decision 6)


class AnalysisPlanDoc(FrozenModel):
    """The plan of one experiment's analysis and decision (never a store record)."""

    format: Literal["agent-core/analysis-plan/v3"]
    # U15b: which of the spec's two configurations is the baseline and which the
    # candidate (the spec does not say; its record format is not changed).
    baseline_config: Digest
    candidate_config: Digest
    plan: PlanFields
    registration: RegistrationFields

    @classmethod
    def of(
        cls,
        plan: AnalysisPlan,
        registration: Registration,
        *,
        baseline_config: str,
        candidate_config: str,
    ) -> AnalysisPlanDoc:
        return cls(
            format="agent-core/analysis-plan/v3",
            baseline_config=baseline_config,
            candidate_config=candidate_config,
            plan=PlanFields(
                seed=plan.seed,
                iterations=plan.iterations,
                level=plan.level,
                weighting=plan.weighting,
                min_clusters_for_t=plan.min_clusters_for_t,
                sensitivity=plan.sensitivity,
                sign_flip_patterns=plan.sign_flip_patterns,
                registered=plan.registered,
            ),
            registration=RegistrationFields(
                rule=registration.rule,
                maintained=tuple(
                    MaintainedFields(
                        name=m.name,
                        delta_ni=m.delta_ni,
                        allow_degraded_within_margin=m.allow_degraded_within_margin,
                    )
                    for m in registration.maintained
                ),
                primary=registration.primary,
                delta_imp_primary=registration.delta_imp_primary,
                evidence_a=registration.evidence_a,
                rule_b=registration.rule_b,
                delta_imp_b=registration.delta_imp_b,
                evidence_b=registration.evidence_b,
                alpha_one_sided=registration.alpha_one_sided,
                mc_band_standard_errors=registration.mc_band_standard_errors,
            ),
        )

    def analysis_plan(self) -> AnalysisPlan:
        """The plan (``AnalysisPlan`` refuses a registered plan with another
        threshold or count: U06b, U11)."""
        p = self.plan
        return AnalysisPlan(
            seed=p.seed,
            iterations=p.iterations,
            level=p.level,
            weighting=p.weighting,
            min_clusters_for_t=p.min_clusters_for_t,
            sensitivity=p.sensitivity,
            sign_flip_patterns=p.sign_flip_patterns,
            registered=p.registered,
        )

    def registration_of(self) -> Registration:
        r = self.registration
        return Registration(
            rule=r.rule,
            maintained=tuple(
                Maintained(m.name, m.delta_ni, m.allow_degraded_within_margin) for m in r.maintained
            ),
            primary=r.primary,
            delta_imp_primary=r.delta_imp_primary,
            evidence_a=r.evidence_a,
            rule_b=r.rule_b,
            delta_imp_b=r.delta_imp_b,
            evidence_b=r.evidence_b,
            alpha_one_sided=r.alpha_one_sided,
            mc_band_standard_errors=r.mc_band_standard_errors,
        )


def plan_ref(doc: AnalysisPlanDoc) -> Digest:
    """The digest an ``ExperimentSpec.analysis_plan_ref`` names."""
    return "sha256:" + hashlib.sha256(_DOMAIN + dump_json(doc)).hexdigest()


def check_plan(spec: ExperimentSpec, doc: AnalysisPlanDoc) -> tuple[AnalysisPlan, Registration]:
    """The registered plan and registration of ``spec`` (U07 3, items 18, 19, 21):
    refused unless the document is the one the spec names, and registered."""
    if not hmac.compare_digest(plan_ref(doc), spec.analysis_plan_ref):
        raise AnalysisPlanError("the analysis plan is not the one the spec names")
    if not doc.plan.registered:
        raise AnalysisPlanError("an experiment is analysed on a registered plan only")
    if doc.registration.mc_band_standard_errors != REGISTERED_MC_BAND_STANDARD_ERRORS:
        raise AnalysisPlanError(  # U28b: the preregistered band (revision 1)
            "the analysis plan does not name the registered band of 3 standard errors"
        )
    configs = {str(c) for c in spec.config_hashes}
    if doc.baseline_config == doc.candidate_config or configs != {
        doc.baseline_config,
        doc.candidate_config,
    }:
        raise AnalysisPlanError(
            "the plan's baseline and candidate are not the spec's two configurations"
        )
    try:
        return doc.analysis_plan(), doc.registration_of()
    except ValueError as exc:
        raise AnalysisPlanError(f"the analysis plan is refused: {exc}") from None
