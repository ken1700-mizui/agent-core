"""U06b: the registered analysis is the preregistered one (C02 T13-F7, U05 8.1
and 8.3 decided by the design lead).

- T13-F7: with 17 to 29 clusters the registered analysis is the Monte Carlo
  cluster sign flip with the registered 9,999 random patterns
  (WP2-07_PREREGISTRATION.md 2), not the bootstrap count. ``AnalysisPlan``
  carries the count; a registered plan with another count is refused. A smaller
  count is only for a plan marked as not registered (simulations, tests), and a
  decision is never made on such a plan.
- U05 8.3: a stored analysis names as its tasks the paired ones: tasks with a
  valid trial in every configuration of the spec. A task without its pair does
  not enter the analysis.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.sqlite_results import ResultsStoreRefusedError, SqliteResultsStore
from agent_core.stats import engine as se
from agent_core.types import evaluation as e
from support import builders as b
from support.evaluation_world import spec, trial


def _tp(task: str, cluster: str, d: float) -> se.TaskPair:
    return se.TaskPair(task, cluster, "h0", 0.0, d)


# C02 T13 repro_decision_edges.py part C: 20 clusters (Monte Carlo sign flip).
MC = [_tp(f"t{c}", f"c{c:02d}", ((c * 7) % 11 - 3) / 10) for c in range(20)]


def test_the_registered_count_is_9999() -> None:
    assert se.REGISTERED_SIGN_FLIP_PATTERNS == 9_999
    plan = se.AnalysisPlan(seed=1)
    assert plan.sign_flip_patterns == 9_999
    assert plan.registered is True


def test_t13_f7_the_registered_sign_flip_uses_the_registered_count() -> None:
    out = se.analyse(MC, se.AnalysisPlan(seed=3, sensitivity=False))
    scores = se.cluster_scores(MC, se.Weighting.TASK_COUNT)
    direct = se.cluster_sign_flip_interval(
        scores,
        level=0.95,
        rng=random.Random(3),  # noqa: S311
        iterations=9_999,
    )
    assert out.method == se.Method.CLUSTER_SIGN_FLIP.value
    assert out.exact is False
    assert out.sign_flip_patterns == 9_999
    assert (out.low, out.high) == (direct.low, direct.high)
    assert out.low == pytest.approx(0.028571, abs=1e-6)  # C02: 0.0300 with 2,000


def test_the_bootstrap_count_does_not_change_the_registered_sign_flip() -> None:
    a = se.analyse(MC, se.AnalysisPlan(seed=3, iterations=300, sensitivity=False))
    c = se.analyse(MC, se.AnalysisPlan(seed=3, sensitivity=False))
    assert (a.low, a.high, a.sign_flip_patterns) == (c.low, c.high, 9_999)


def test_the_sensitivity_sign_flip_uses_the_registered_count_too() -> None:
    many = [_tp(f"t{c}", f"c{c:02d}", ((c * 7) % 11 - 3) / 10) for c in range(30)]
    out = se.analyse(many, se.AnalysisPlan(seed=4, iterations=50))
    assert out.method == se.Method.CLUSTER_T.value
    scores = se.cluster_scores(many, se.Weighting.TASK_COUNT)
    direct = se.cluster_sign_flip_interval(
        scores,
        level=0.95,
        rng=random.Random(4),  # noqa: S311
        iterations=9_999,
    )
    assert out.sensitivity[0] == (se.Method.CLUSTER_SIGN_FLIP.value, direct.low, direct.high)


@pytest.mark.parametrize("count", [2_000, 9_998, 10_000, 500])
def test_t13_f7_a_registered_plan_with_another_count_is_refused(count: int) -> None:
    with pytest.raises(ValueError, match="registered"):
        se.AnalysisPlan(seed=1, sign_flip_patterns=count)


@pytest.mark.parametrize("bad", [0, -1, 2.0, True, None])
def test_the_count_is_a_positive_integer(bad: Any) -> None:
    with pytest.raises(ValueError, match="sign_flip_patterns"):
        se.AnalysisPlan(seed=1, sign_flip_patterns=bad, registered=False)


@pytest.mark.parametrize("bad", [0, 1, "yes", None])
def test_registered_is_a_bool(bad: Any) -> None:
    with pytest.raises(ValueError, match="registered"):
        se.AnalysisPlan(seed=1, registered=bad)


def test_a_smaller_count_only_on_a_plan_marked_not_registered() -> None:
    plan = se.AnalysisPlan(seed=3, sign_flip_patterns=2_000, registered=False, sensitivity=False)
    out = se.analyse(MC, plan)
    scores = se.cluster_scores(MC, se.Weighting.TASK_COUNT)
    direct = se.cluster_sign_flip_interval(
        scores,
        level=0.95,
        rng=random.Random(3),  # noqa: S311
        iterations=2_000,
    )
    assert (out.low, out.high, out.sign_flip_patterns) == (direct.low, direct.high, 2_000)
    assert out.registered is False
    assert se.analyse(MC, se.AnalysisPlan(seed=3, sensitivity=False)).registered is True
    # The registered count on a plan marked not registered is still not registered.
    assert se.analyse(MC, se.AnalysisPlan(seed=3, registered=False)).registered is False


def _registration() -> se.Registration:
    return se.Registration(
        rule=se.Rule.A, maintained=(se.Maintained("success", 0.03),), evidence_a=se.Evidence.E1
    )


def test_no_decision_on_a_plan_that_is_not_registered() -> None:
    data = {"success": MC}
    with pytest.raises(ValueError, match="registered"):
        se.decide(
            _registration(),
            data,
            se.AnalysisPlan(seed=1, registered=False, sensitivity=False),
            safety_violations=0,
        )
    se.decide(
        _registration(), data, se.AnalysisPlan(seed=1, sensitivity=False), safety_violations=0
    )


def test_the_decision_levels_keep_the_registered_count(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[se.AnalysisPlan] = []
    real = se.analyse

    def spy(tasks: Any, plan: se.AnalysisPlan) -> se.AnalysisOutput:
        seen.append(plan)
        return real(tasks, plan)

    monkeypatch.setattr(se, "analyse", spy)
    se.decide(
        _registration(),
        {"success": MC},
        se.AnalysisPlan(seed=1, sensitivity=False),
        safety_violations=0,
    )
    assert seen
    assert all(p.sign_flip_patterns == 9_999 and p.registered for p in seen)


# ---------------------------------------------------------------- U05 8.3: n_tasks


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


def _trial(s: e.ExperimentSpec, task: int, config: int, **kw: Any) -> e.TrialRecord:
    values: dict[str, Any] = {
        "experiment_id": s.experiment_id,
        "task_ref": s.task_refs[task],
        "config_hash": s.config_hashes[config],
        "classification_rules_hash": s.classification.rules_hash(),
    }
    values.update(kw)
    return trial(**values)


def _analysis(store: SqliteResultsStore, s: e.ExperimentSpec, n_tasks: int) -> e.AnalysisResult:
    trials = store.trials(s.experiment_id)
    counts = e.success_counts(trials)
    head = store.head()
    assert head is not None
    return e.AnalysisResult(
        experiment_id=s.experiment_id,
        spec_hash=s.spec_hash(),
        metric=s.classification.primary_metric,
        method="cluster_sign_flip",
        estimate_ppm=50_000,
        ci_low_ppm=10_000,
        ci_high_ppm=90_000,
        n_tasks=n_tasks,
        n_trials_valid=counts.denominator,
        n_trials_invalid=counts.invalid,
        violations=e.safety_summary(trials).violations,
        results_head=head[1],
    )


def _invalid(s: e.ExperimentSpec, task: int, config: int) -> e.TrialRecord:
    return _trial(
        s,
        task,
        config,
        task_outcome=e.TaskOutcome.INVALID_ENV,
        invalid_reason=e.InvalidReason.SANDBOX_HOST_FAILURE,
        failure_attribution=e.FailureAttribution.ENV,
        run_completed=False,
    )


def test_n_tasks_is_the_number_of_paired_tasks(tmp_path: Path) -> None:
    """Task 0 in both configurations (paired); task 1 only in the first; task 2
    in the second, but only an invalid trial in the first."""
    store, s = _store(tmp_path)
    assert len(s.config_hashes) == 2
    store.append_trial(_trial(s, 0, 0))
    store.append_trial(_trial(s, 0, 1))
    store.append_trial(_trial(s, 1, 0))
    store.append_trial(_trial(s, 2, 1))
    store.append_trial(_invalid(s, 2, 0))
    for wrong in (0, 2, 3):  # 2: the tasks with a valid trial; 3: every task
        with pytest.raises(ResultsStoreRefusedError, match="paired"):
            store.append_analysis(_analysis(store, s, wrong))
    store.append_analysis(_analysis(store, s, 1))
    store.close()
    SqliteResultsStore.open(tmp_path / "results.db").close()  # the chain re-checks it


def test_n_tasks_counts_every_paired_task(tmp_path: Path) -> None:
    store, s = _store(tmp_path)
    for task in range(3):
        for config in range(2):
            store.append_trial(_trial(s, task, config))
    with pytest.raises(ResultsStoreRefusedError, match="paired"):
        store.append_analysis(_analysis(store, s, 2))
    store.append_analysis(_analysis(store, s, 3))
    store.close()
