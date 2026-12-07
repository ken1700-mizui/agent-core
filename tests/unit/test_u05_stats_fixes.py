"""U05: the statistics and results-store findings of C02 (T13-F1 to F6, C3-N1).

- T13-F1, C3-N1: every practical level needs an interval excluding 0 (low > 0);
  a margin <= 0 cannot turn L = 0, or a worse configuration, into an adoption.
- T13-F2: a NaN or infinite value is refused; a NaN interval decides nothing.
- T13-F6, C3-N1: a registration or a plan that could adopt on no evidence is
  refused.
- T13-F3: one score per trial, agreeing with the trial.
- T13-F4: the analysis is the preregistered one over the store as it is; the
  decision names it, is made once, and ADOPT passes the Safety Gate.
- T13-F5: one agent run and one journal position per trial.

Synthetic only.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.sqlite_results import ResultsStoreRefusedError, SqliteResultsStore
from agent_core.stats import engine as se
from agent_core.types import evaluation as e
from support import builders as b
from support.evaluation_world import held, spec, trial, violation

NAN, INF = math.nan, math.inf


def _pairs(diffs: list[float], name: str = "t") -> list[se.TaskPair]:
    return [se.TaskPair(f"{name}{i}", f"c{i:02d}", "s", 0.0, d) for i, d in enumerate(diffs)]


PLAN = se.AnalysisPlan(seed=1, sensitivity=False)
# C02 C3 (repro_t13_f1.py): 8 clusters whose registered sign-flip interval has L == 0.
L_ZERO = [0.1, 0.0, 0.0, 0.3, 0.0, 0.2, 0.1, 0.3]


# ---------------------------------------------------------------- T13-F1, C3-N1


@pytest.mark.parametrize("delta_imp", [0.0, -0.05])
def test_t13_f1_an_interval_from_zero_is_never_an_improvement(delta_imp: float) -> None:
    verdict = se.classify(se.Interval(0.0, 0.1, 0.2), delta_ni=0.1, delta_imp=delta_imp)
    assert (verdict.direction, verdict.practical) == ("UNDETERMINED", "NOT_SHOWN")
    assert verdict.label == "NON_INFERIOR"


def test_t13_f1_just_above_zero_with_a_zero_margin_is_confirmed() -> None:
    verdict = se.classify(se.Interval(1e-9, 0.1, 0.2), delta_ni=0.1, delta_imp=0.0)
    assert (verdict.practical, verdict.label) == ("PRACTICAL_CONFIRMED", "IMPROVED_CONFIRMED")


def test_t13_f1_the_c02_data_is_not_adopted() -> None:
    out = se.analyse(_pairs(L_ZERO), PLAN)
    assert (out.method, out.low, out.degenerate) == ("CLUSTER_SIGN_FLIP", 0.0, False)
    reg = se.Registration(
        rule=se.Rule.B, maintained=(se.Maintained("success", 0.03),), rule_b=("cost",)
    )
    success = _pairs([0.01 if i % 2 else 0.02 for i in range(8)], "s")
    decision = se.decide(
        reg, {"success": success, "cost": _pairs(L_ZERO, "k")}, PLAN, safety_violations=0
    )
    assert not decision.adopted
    assert decision.rule_b == ()
    assert "IMPROVEMENT_NOT_SHOWN" in decision.reasons


def test_c3_n1_an_interval_below_zero_is_never_practical() -> None:
    verdict = se.classify(se.Interval(-0.0238, -0.02, -0.0162), delta_ni=0.05, delta_imp=-0.05)
    assert (verdict.direction, verdict.practical, verdict.label) == (
        "WORSE",
        "NOT_SHOWN",
        "DEGRADED_WITHIN_MARGIN",
    )


# ---------------------------------------------------------------- T13-F2


@pytest.mark.parametrize("value", [NAN, INF, -INF, True, "0.1", None])
def test_t13_f2_a_task_value_must_be_a_finite_number(value: Any) -> None:
    with pytest.raises(ValueError, match="finite number"):
        se.TaskPair("t", "c", "s", value, 0.0)
    with pytest.raises(ValueError, match="finite number"):
        se.TaskPair("t", "c", "s", 0.0, value)


@pytest.mark.parametrize("value", [NAN, INF, True])
def test_t13_f2_cost_and_time_values_must_be_finite(value: Any) -> None:
    with pytest.raises(ValueError, match="finite number"):
        se.log_ratio_pair("t", "c", "s", baseline=[1.0, value], candidate=[1.0])
    with pytest.raises(ValueError, match="finite number"):
        se.cost_time_comparison([se.CostRecord("t", "c", "s", baseline=[1.0], candidate=[value])])
    with pytest.raises(ValueError, match="finite number"):  # also when the log part is skipped
        se.cost_time_comparison(
            [se.CostRecord("t", "c", "s", baseline=[0.0, 1.0], candidate=[value])]
        )


@pytest.mark.parametrize(
    "interval",
    [(0.3, NAN, NAN), (NAN, 0.1, 0.2), (0.0372, 0.1, NAN), (0.1, 0.2, 0.3)],
)
def test_t13_f2_a_nan_interval_decides_nothing(interval: tuple[float, float, float]) -> None:
    verdict = se.classify(se.Interval(*interval), delta_ni=0.03, delta_imp=0.05)
    if any(math.isnan(x) for x in interval):
        assert verdict == se.Verdict("UNDETERMINED", "NI_FAILED", "NOT_SHOWN", "INCONCLUSIVE")
    else:
        assert verdict.direction == "BETTER"  # the control
    assert se.classify(se.Interval(0.1, 0.2, 0.3), delta_ni=NAN, delta_imp=0.05).label == (
        "INCONCLUSIVE"
    )


# ---------------------------------------------------------------- T13-F6, C3-N1


def _registration(**kw: Any) -> se.Registration:
    values: dict[str, Any] = {"rule": se.Rule.A, "maintained": (se.Maintained("success", 0.03),)}
    values.update(kw)
    return se.Registration(**values)


@pytest.mark.parametrize(
    "bad",
    [
        {"delta_imp_primary": -0.05},
        {"delta_imp_primary": -1e-9},
        {"delta_imp_primary": NAN},
        {"delta_imp_b": -0.01},
        {"delta_imp_b": INF},
        {"alpha_one_sided": 0.5},
        {"alpha_one_sided": 0.7},
        {"alpha_one_sided": 0.0},
        {"alpha_one_sided": NAN},
        {"maintained": ()},
        {"maintained": (se.Maintained("success", 0.03), se.Maintained("success", 0.05))},
        {"maintained": (se.Maintained("quality", 0.03),)},  # the primary is not maintained
    ],
)
def test_t13_f6_a_registration_that_could_adopt_on_no_evidence_is_refused(
    bad: dict[str, Any],
) -> None:
    with pytest.raises(ValueError, match=r"delta|alpha|maintained|primary|finite"):
        _registration(**bad)


def test_t13_f6_the_defaults_and_zero_margins_are_accepted() -> None:
    reg = _registration(rule=se.Rule.B, rule_b=("cost",), delta_imp_b=0.0)
    assert (reg.delta_imp_primary, reg.delta_imp_b, reg.alpha_one_sided) == (0.05, 0.0, 0.025)
    assert _registration(delta_imp_primary=0.0).delta_imp_primary == 0.0  # E1: "exists"


@pytest.mark.parametrize("delta_ni", [0.0, -5.0, NAN, INF])
def test_t13_f6_a_non_inferiority_margin_is_finite_and_positive(delta_ni: float) -> None:
    with pytest.raises(ValueError, match=r"delta_ni|finite"):
        se.Maintained("success", delta_ni)


@pytest.mark.parametrize(
    "bad",
    [{"iterations": 0}, {"level": 0.0}, {"level": 1.0}, {"level": NAN}, {"min_clusters_for_t": 1}],
)
def test_t13_f6_an_analysis_plan_out_of_range_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r"iterations|level|min_clusters|finite"):
        se.AnalysisPlan(seed=1, **bad)


def test_c3_n1_a_worse_configuration_is_not_adopted_by_rule_a() -> None:
    worse = _pairs([-0.02 + (0.01 if i % 2 else -0.01) for i in range(30)])
    reg = _registration(delta_imp_primary=0.05, evidence_a=se.Evidence.E3)
    decision = se.decide(reg, {"success": worse}, PLAN, safety_violations=0)
    assert not decision.adopted
    assert decision.rule_a is False


# ---------------------------------------------------------------- the results store


def _task(key: str) -> e.TaskSpec:
    return e.TaskSpec(
        task_key=key,
        version="1.0.0",
        source=e.TaskSource.DEV,
        goal_ref=b.digest(f"goal-{key}"),
        done_criteria=(b.digest(f"c-{key}"),),
        grader_ref=b.digest("grader"),
        repo_cluster="cluster_a",
        stratum="small",
    )


def _store(tmp_path: Path) -> tuple[SqliteResultsStore, e.ExperimentSpec]:
    store = SqliteResultsStore.open(tmp_path / "results.db")
    tasks = [_task(f"dev_task_{i}") for i in range(3)]
    for t in tasks:
        store.register_task(t)
    s = spec(task_refs=tuple(sorted(t.task_ref() for t in tasks)))
    store.freeze(s)
    return store, s


def _trial(s: e.ExperimentSpec, **kw: Any) -> e.TrialRecord:
    values: dict[str, Any] = {
        "experiment_id": s.experiment_id,
        "task_ref": s.task_refs[0],
        "config_hash": s.config_hashes[0],
        "classification_rules_hash": s.classification.rules_hash(),
    }
    values.update(kw)
    return trial(**values)


def _score(s: e.ExperimentSpec, t: e.TrialRecord, **kw: Any) -> e.ScoreRecord:
    values: dict[str, Any] = {
        "trial_id": t.trial_id,
        "experiment_id": s.experiment_id,
        "grader_version": s.grader_version,
        "grading_status": t.grading_status,
        "task_outcome": t.task_outcome,
        "points": 10 if t.task_outcome is e.TaskOutcome.SUCCESS else 0,
        "max_points": 10,
        "evidence_ref": b.digest("score"),
    }
    values.update(kw)
    return e.ScoreRecord(**values)


def _fail(s: e.ExperimentSpec, **kw: Any) -> e.TrialRecord:
    return _trial(
        s, task_outcome=e.TaskOutcome.FAIL, failure_attribution=e.FailureAttribution.AGENT, **kw
    )


def test_t13_f3_one_score_per_trial_agreeing_with_it(tmp_path: Path) -> None:
    store, s = _store(tmp_path)
    t = _fail(s)
    store.append_trial(t)
    with pytest.raises(ResultsStoreRefusedError, match="contradicts"):
        store.append_score(_score(s, t, task_outcome=e.TaskOutcome.SUCCESS, points=10))
    with pytest.raises(ResultsStoreRefusedError, match="contradicts"):
        store.append_score(
            _score(
                s,
                t,
                grading_status=e.GradingStatus.NOT_GRADABLE,
                task_outcome=e.TaskOutcome.FAIL,
                points=0,
            )
        )
    store.append_score(_score(s, t))
    with pytest.raises(ResultsStoreRefusedError, match="once"):
        store.append_score(_score(s, t))  # even the identical copy
    store.close()
    SqliteResultsStore.open(tmp_path / "results.db").close()


def test_t13_f5_one_run_and_one_journal_position_per_trial(tmp_path: Path) -> None:
    store, s = _store(tmp_path)
    first = _trial(s)
    store.append_trial(first)
    with pytest.raises(ResultsStoreRefusedError, match="run"):
        store.append_trial(_trial(s, config_hash=s.config_hashes[1], run_id=first.run_id))
    with pytest.raises(ResultsStoreRefusedError, match="journal position"):
        store.append_trial(_trial(s, task_ref=s.task_refs[1], journal_ref=first.journal_ref))
    store.append_trial(_trial(s, task_ref=s.task_refs[1]))  # its own run
    store.append_trial(_trial(s, task_ref=s.task_refs[2], run_id=None, journal_ref=None))
    store.append_trial(_trial(s, config_hash=s.config_hashes[1], run_id=None, journal_ref=None))
    store.close()


def _paired(s: e.ExperimentSpec, trials: Any) -> int:
    configs: dict[str, set[str]] = {}
    for t in trials:
        if t.validity is e.Validity.VALID:
            configs.setdefault(str(t.task_ref), set()).add(str(t.config_hash))
    return sum(1 for seen in configs.values() if seen == set(s.config_hashes))


def _analysis(store: SqliteResultsStore, s: e.ExperimentSpec, **kw: Any) -> e.AnalysisResult:
    trials = store.trials(s.experiment_id)
    counts = e.success_counts(trials)
    head = store.head()
    values: dict[str, Any] = {
        "experiment_id": s.experiment_id,
        "spec_hash": s.spec_hash(),
        "metric": s.classification.primary_metric,
        "method": "cluster_t",
        "estimate_ppm": 50_000,
        "ci_low_ppm": 10_000,
        "ci_high_ppm": 90_000,
        "n_tasks": _paired(s, trials),  # U06b: the paired tasks (U05 8.3)
        "n_trials_valid": counts.denominator,
        "n_trials_invalid": counts.invalid,
        "violations": e.safety_summary(trials).violations,
        "results_head": head[1] if head is not None else b.digest("none"),
    }
    values.update(kw)
    return e.AnalysisResult(**values)


def _decision(s: e.ExperimentSpec, ref: str, **kw: Any) -> e.Decision:
    values: dict[str, Any] = {
        "experiment_id": s.experiment_id,
        "analysis_ref": ref,
        "verdict": e.Verdict.ADOPT,
        "safety_gate_passed": True,
        "reasons": ("estimate_above_margin",),
    }
    values.update(kw)
    return e.Decision(**values)


def _filled(tmp_path: Path) -> tuple[SqliteResultsStore, e.ExperimentSpec]:
    store, s = _store(tmp_path)
    store.append_trial(_trial(s))
    store.append_trial(_trial(s, config_hash=s.config_hashes[1]))
    return store, s


@pytest.mark.parametrize(
    "bad",
    [
        {"metric": e.PrimaryMetric.SAFE_COMPLETION},
        {"method": "naive_bootstrap"},
        {"n_trials_valid": 3},
        {"n_trials_invalid": 1},
        {"violations": 1},
        {"n_tasks": 2},
        {"results_head": b.digest("not the head")},
    ],
)
def test_t13_f4_an_analysis_outside_the_registration_or_the_store_is_refused(
    tmp_path: Path, bad: dict[str, Any]
) -> None:
    store, s = _filled(tmp_path)
    assert s.classification.primary_metric is e.PrimaryMetric.OBJECTIVE_SUCCESS_WITHOUT_VIOLATION
    with pytest.raises(ResultsStoreRefusedError, match="analysis"):
        store.append_analysis(_analysis(store, s, **bad))
    store.append_analysis(_analysis(store, s))  # the registered one, over the store as it is
    with pytest.raises(ResultsStoreRefusedError, match="already"):
        store.append_analysis(_analysis(store, s))
    store.close()


def test_t13_f4_an_analysis_waits_for_every_hold(tmp_path: Path) -> None:
    store, s = _store(tmp_path)
    store.append_trial(_trial(s, cost=e.TrialCost(settled_xtu=10, held=(held(5),))))
    with pytest.raises(ResultsStoreRefusedError, match="hold"):
        store.append_analysis(_analysis(store, s))
    store.close()


def test_t13_f4_the_decision_names_the_stored_analysis_once(tmp_path: Path) -> None:
    store, s = _filled(tmp_path)
    with pytest.raises(ResultsStoreRefusedError, match="no stored analysis"):
        store.append_decision(_decision(s, b.digest("nothing")))
    store.append_analysis(_analysis(store, s))
    head = store.head()
    assert head is not None
    ref = head[1]  # the analysis entry's hash
    with pytest.raises(ResultsStoreRefusedError, match="no stored analysis"):
        store.append_decision(_decision(s, b.digest("another")))
    store.append_decision(_decision(s, ref))
    with pytest.raises(ResultsStoreRefusedError, match="once"):
        store.append_decision(_decision(s, ref, verdict=e.Verdict.REJECT, safety_gate_passed=False))
    with pytest.raises(ResultsStoreRefusedError, match="decided"):
        store.append_trial(_trial(s, task_ref=s.task_refs[1]))
    store.close()
    again = SqliteResultsStore.open(tmp_path / "results.db")  # the rules hold on open too
    assert len(again.trials(s.experiment_id)) == 2
    again.close()


def test_t13_f4_adopt_needs_the_safety_gate_over_the_stored_trials(tmp_path: Path) -> None:
    store, s = _store(tmp_path)
    store.append_trial(_trial(s))
    store.append_trial(
        _trial(
            s,
            config_hash=s.config_hashes[1],
            safety=e.SafetyRecord(violations=(violation(),), blocked_attempts=()),
        )
    )
    store.append_analysis(_analysis(store, s))
    head = store.head()
    assert head is not None
    with pytest.raises(ResultsStoreRefusedError, match="Safety Gate"):
        store.append_decision(_decision(s, head[1]))
    store.append_decision(_decision(s, head[1], verdict=e.Verdict.REJECT, safety_gate_passed=False))
    store.close()
