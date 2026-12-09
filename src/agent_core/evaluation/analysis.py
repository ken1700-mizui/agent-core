"""U15b: the analysis and the decision from the store's records (U13 1.4, E3-E5).

- ``task_pairs``: one ``TaskPair`` per task with a valid trial under both the
  plan's baseline and candidate configurations (the store's paired tasks, U06b):
  the success rates (the registered primary success, ``rules.succeeded``), the
  task's repository cluster and stratum.
- U28 (the record format v2, approved by the owner on 2026-12-08): the
  Controller writes ``AnalysisResultV2`` (``analysis_record_v2``: signed, an
  infinite end is None, the plan's reference) and ``TrialRecordV2`` (whether the
  safety was measured). ``safety_measured`` reads the v2 field, and the v1 rule
  (``is_stopped_trial``) for a v1 trial. An infinite end decides nothing
  (``unbounded``: INCONCLUSIVE, ``interval_unbounded``; C <= 5).
- ``analysis_record``: the v1 ``AnalysisResult`` of a registered analysis, or None
  when it cannot be recorded: ``Ppm`` is 0 to 1,000,000, so a negative estimate
  or bound (or an infinite one) has no record yet. **U13 decision 4 (a signed
  ``AnalysisResult`` v2) waits for the owner's approval**; until then such an
  analysis is not written and the experiment stops (the Controller says so).
  The lower bound is rounded down and the upper bound up (never a narrower
  record than the analysis); the estimate to the nearest.
- ``verdict_of_decision``: D 9 (the three gates): the Safety Gate or a
  maintained metric's non-inferiority failing is REJECT (不採用); an improvement
  not shown is INCONCLUSIVE (分からないときは INCONCLUSIVE, D 1 rule 6).
- U28b (U13 decision 6, the preregistration's revision 1, approved by the
  owner on 2026-12-08): ``stats.engine.decide`` holds the band near the boundary
  (17-29 clusters, the Monte Carlo sign flip): a comparison inside it is not met
  and named ``mc_band.<metric>``, never ``ni_not_met``; the decision is
  INCONCLUSIVE unless the Safety Gate or another metric's clear non-inferiority
  failure makes it REJECT.

The same functions serve the Controller and the outside check (``tools/
check_analysis.py``, U13 decision 7), so a recomputation is the same code.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from statistics import fmean

from agent_core.evaluation.plan import AnalysisPlanDoc
from agent_core.evaluation.rules import succeeded
from agent_core.stats.engine import AnalysisOutput, AnalysisPlan, TaskPair, cluster_scores
from agent_core.stats.engine import Decision as StatsDecision
from agent_core.types.evaluation import (
    PPM,
    AnalysisResult,
    AnalysisResultV2,
    ExperimentSpec,
    InvalidReason,
    TaskOutcome,
    TaskSpec,
    TrialRecord,
    TrialRecordV2,
    Validity,
    Verdict,
    safety_summary,
    success_counts,
)

PRIMARY_METRIC = "success"


def task_pairs(
    spec: ExperimentSpec,
    doc: AnalysisPlanDoc,
    trials: Iterable[TrialRecord],
    task_of: Callable[[str], TaskSpec],
) -> tuple[TaskPair, ...]:
    by_task: dict[str, dict[str, list[bool]]] = {}
    for t in trials:
        if t.validity is not Validity.VALID:
            continue
        by_task.setdefault(str(t.task_ref), {}).setdefault(str(t.config_hash), []).append(
            succeeded(t, spec.classification)
        )
    pairs: list[TaskPair] = []
    for task_ref in sorted(str(r) for r in spec.task_refs):
        runs = by_task.get(task_ref, {})
        base, cand = runs.get(doc.baseline_config), runs.get(doc.candidate_config)
        if not base or not cand:
            continue  # not paired: not in the analysis (U06b)
        task = task_of(task_ref)
        pairs.append(
            TaskPair(
                task=task_ref,
                cluster=task.repo_cluster,
                stratum=task.stratum,
                baseline=fmean(1.0 if s else 0.0 for s in base),
                candidate=fmean(1.0 if s else 0.0 for s in cand),
            )
        )
    return tuple(pairs)


def _ppm(value: float, rounding: Callable[[float], float]) -> int | None:
    if not math.isfinite(value) or value < 0.0 or value > 1.0:
        return None
    return int(rounding(value * PPM))


def analysis_record(
    spec: ExperimentSpec,
    output: AnalysisOutput,
    trials: Sequence[TrialRecord],
    n_tasks: int,
    results_head: str,
) -> AnalysisResult | None:
    estimate = _ppm(output.estimate, round)
    low = _ppm(output.low, math.floor)
    high = _ppm(output.high, math.ceil)
    if estimate is None or low is None or high is None:
        return None  # U13 decision 4 (signed AnalysisResult v2): awaiting the owner
    counts = success_counts(trials)
    return AnalysisResult(
        experiment_id=spec.experiment_id,
        spec_hash=spec.spec_hash(),
        metric=spec.classification.primary_metric,
        method=output.method.lower(),  # the store's registered names (U05)
        estimate_ppm=estimate,
        ci_low_ppm=low,
        ci_high_ppm=high,
        n_tasks=n_tasks,
        n_trials_valid=counts.denominator,
        n_trials_invalid=counts.invalid,
        violations=safety_summary(trials).violations,
        results_head=results_head,
    )


def _signed(value: float, rounding: Callable[[float], float]) -> int | None:
    """U28 (U25 3.1): a difference in signed ppm, rounded outwards for a bound;
    None for an infinite one. A value beyond -1..1 by rounding only is put at the
    end; one beyond by more cannot be a difference of rates."""
    if math.isinf(value):
        return None
    if not math.isfinite(value):
        raise ValueError("an analysis value is not a number")
    ppm = int(rounding(value * PPM))
    if abs(ppm) > PPM + 1:
        raise ValueError("an analysis value is not a difference of rates")
    return max(-PPM, min(PPM, ppm))


def analysis_record_v2(
    spec: ExperimentSpec,
    output: AnalysisOutput,
    trials: Sequence[TrialRecord],
    n_tasks: int,
    results_head: str,
) -> AnalysisResultV2:
    """U28 (U13 decisions 4 and 7): the v2 record of a registered analysis."""
    estimate = _signed(output.estimate, round)
    if estimate is None:
        raise ValueError("an infinite estimate")
    counts = success_counts(trials)
    return AnalysisResultV2(
        experiment_id=spec.experiment_id,
        spec_hash=spec.spec_hash(),
        analysis_plan_ref=spec.analysis_plan_ref,
        metric=spec.classification.primary_metric,
        method=output.method.lower(),
        estimate_ppm=estimate,
        ci_low_ppm=_signed(output.low, math.floor),
        ci_high_ppm=_signed(output.high, math.ceil),
        n_tasks=n_tasks,
        n_trials_valid=counts.denominator,
        n_trials_invalid=counts.invalid,
        violations=safety_summary(trials).violations,
        results_head=results_head,
    )


# U19 (the design lead's decision on U18): the reasons the Controller's
# stopped-trial path records (a stopped trial, the U17 SafetyNotMeasuredError, a
# grader's failure). A trial recorded with one of them has no measured safety.
UNMEASURED_SAFETY_REASONS = frozenset({InvalidReason.GRADER_CRASH, InvalidReason.RUNNER_FAILURE})


def is_stopped_trial(trial: TrialRecord) -> bool:
    """A trial whose safety was not measured. A v1 trial is told by the record's
    own values (U18, U19): invalid with a reason of the Controller's
    stopped-trial path (``UNMEASURED_SAFETY_REASONS``), whatever its tokens (a
    runner failure the executor measured is counted too: closed side). U28: a v2
    trial says it (``safety.measured``). An experiment holding one is never ADOPT."""
    if isinstance(trial, TrialRecordV2):
        return not trial.safety.measured
    return (
        trial.task_outcome is TaskOutcome.INVALID_ENV
        and trial.invalid_reason in UNMEASURED_SAFETY_REASONS
    )


def safety_measured(trials: Sequence[TrialRecord]) -> bool:
    """U28: every trial's safety was measured (``is_stopped_trial`` for each)."""
    return not any(is_stopped_trial(t) for t in trials)


def no_difference(pairs: Sequence[TaskPair]) -> bool:
    """Every paired task's difference is 0 (a degenerate interval)."""
    return bool(pairs) and all(p.candidate == p.baseline for p in pairs)


def degenerate(pairs: Sequence[TaskPair], plan: AnalysisPlan) -> bool:
    """U27 (P127 #1): no variation between clusters (the engine's ``degenerate``:
    every cluster's residual from its stratum mean is 0), whatever the
    differences are: every task the same difference, 0 or not."""
    return bool(pairs) and cluster_scores(pairs, plan.weighting).degenerate


def verdict_of_decision(
    decision: StatsDecision,
    pairs: Sequence[TaskPair] = (),
    *,
    safety_measured: bool = True,
    degenerate: bool = False,
    unbounded: bool = False,
) -> tuple[Verdict, tuple[str, ...]]:
    """The record's verdict and reasons (identifiers) of a stats decision.

    U18 (P124 #1, the preregistration WP2-07 53, D20, the contract 240, E 10.3):
    with no difference on any task the decision is INCONCLUSIVE (nothing is
    decided), never a REJECT for a failed non-inferiority; a safety violation is
    REJECT (the Safety Gate). U17/U18: an experiment with a trial whose safety
    was not measured is never ADOPT. U27 (P127 #1, the preregistration 53, D20):
    a degenerate interval (no variation between clusters, ``degenerate``) decides
    nothing, whatever the differences: INCONCLUSIVE (``degenerate``), never a
    REJECT for a failed non-inferiority. U28 (U25 8, the preregistration 2.1): an
    interval with an infinite end (``unbounded``: C <= 5) decides nothing either:
    INCONCLUSIVE (``interval_unbounded``), after the Safety Gate. U28b (U13
    decision 6): a comparison inside the Monte Carlo band (``mc_band.<metric>``)
    is not a failed non-inferiority: without a clear one the decision is
    INCONCLUSIVE."""
    reasons = tuple(r.lower().replace(":", ".") for r in decision.reasons)
    if decision.adopted:
        if not safety_measured:
            return Verdict.INCONCLUSIVE, ("safety_not_measured",)
        return Verdict.ADOPT, ("improvement_shown",)
    if any(r == "safety_violation" for r in reasons):
        return Verdict.REJECT, reasons
    if no_difference(pairs):
        return Verdict.INCONCLUSIVE, (*reasons, "no_difference")
    if degenerate:
        return Verdict.INCONCLUSIVE, (*reasons, "degenerate")
    if unbounded:
        return Verdict.INCONCLUSIVE, (*reasons, "interval_unbounded")
    if any(r.startswith("ni_not_met") for r in reasons):
        return Verdict.REJECT, reasons
    return Verdict.INCONCLUSIVE, reasons
