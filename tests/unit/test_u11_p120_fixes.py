"""U11: the P120 check of U04-U06b (agent-core-evidence claude/p120-evidence
fcae978, reviews/p120/P120_REPORT.md), as the design lead decided.

- #1 (MEDIUM): a final report already recorded its excess; the settlement
  compares with that cost too, so the same excess is recorded and blocked once.
- #2 (MEDIUM): a decision is made on an analysis only while nothing of the
  experiment came after it; adding trials after an analysis is allowed, and a
  new analysis is then possible.
- #3: the registered plan's threshold (30 clusters) is fixed like the count.
- #4: ADOPT only on an analysis with ci_low > 0 and at least one task.
- #5: a refused batch that holds a stop says to send the stop alone.
- #6: a journal position is (home, seq); another head at the same seq is refused.
- #7: hidden tests are given for exactly the HIDDEN_TESTS tasks.
- #8: the owner's scope resume is new work at the capacity limit.
- #10: no score after the decision.
- #11: an infinite interval decides nothing.
- #12: empty hidden tests are refused; one content for two tasks is allowed.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from agent_core import catalog as cat
from agent_core.adapters.sqlite_results import ResultsStoreRefusedError, SqliteResultsStore
from agent_core.adapters.task_catalog_files import TaskCatalog
from agent_core.runtime.execution_gate import SyntheticResult
from agent_core.stats import engine as se
from agent_core.types import evaluation as e
from agent_core.types.capacity import CapacityLevel
from agent_core.types.cost import BudgetScopeType
from agent_core.types.errors import CapacityLimitedError
from agent_core.types.evaluation import TaskSource
from agent_core.types.ledger import Reconcile, ResumeScope, SetBudgetStop, StopScope
from agent_core.types.model import CostStatus, Usage, UsageStatus
from agent_core.types.safety import StopScopeType
from agent_core_cli import environment as env
from support import builders as b
from support import ledger_world as lw
from support.catalog_world import with_hidden_tests
from support.evaluation_world import spec, trial

RUN = BudgetScopeType.RUN
RESERVED = 5_000

# ---------------------------------------------------------------- #1


def _final_call(tmp_path: Path, *, tokens: int) -> tuple[lw.Setup, Any, Any]:
    """P120 test_p120_r4_orders._final_call: a final, complete report on the billed
    path (1 micro per input token in the test price table)."""
    st = lw.setup(tmp_path)
    step = lw.step_in(st)
    scopes = lw.scopes_of(st.sm, step)
    lw.caps(st, scopes, micro=10_000)
    a = lw.fixed_attempt(st, step, scopes, model=True)
    a = lw.consume(st, lw.issue(st, lw.intent(st, lw.reserve(st, a, RESERVED))))
    g = lw.gate(st)
    a, _ = g.start(g.claim(a, **lw.actual(st, a)))
    usage = Usage(
        status=UsageStatus.FINAL,
        input_tokens=tokens,
        output_tokens=0,
        total_tokens=tokens,
        cost=None,
        cost_status=CostStatus.UNKNOWN,
        synthetic=True,
    )
    a = g.finish(a, SyntheticResult(outcome="COMPLETED", usage=usage, final=True))
    return st, scopes, a


def _overruns(st: lw.Setup, a: Any) -> list[int]:
    return [e.delta_micro for e in st.journal.ledger_entries(lw.rsv(a)) if e.kind == "OVERRUN"]


def _reconcile(st: lw.Setup, a: Any, micro: int) -> None:
    st.owner(
        Reconcile(
            op="reconcile",
            reservation_id=lw.rsv(a),
            actual=lw.xtu(micro),
            evidence_ref=b.digest(f"bill-{micro}"),
        )
    )


@pytest.mark.parametrize(
    ("tokens", "settled", "deltas"),
    [
        (8_000, None, [3_000]),
        (8_000, 8_000, [3_000]),  # the same bill: the excess once
        (8_000, 9_000, [3_000, 1_000]),  # only what the bill adds
        (4_000, 6_000, [1_000]),  # no excess at the report
    ],
)
def test_p120_1_one_excess_once_on_the_final_report_path(
    tmp_path: Path, tokens: int, settled: int | None, deltas: list[int]
) -> None:
    st, _scopes, a = _final_call(tmp_path, tokens=tokens)
    try:
        if settled is not None:
            _reconcile(st, a, settled)
        assert _overruns(st, a) == deltas
    finally:
        st.close()


@pytest.mark.parametrize(("settled", "stops"), [(8_000, False), (8_001, True)])
def test_p120_1_a_resume_between_the_report_and_the_settlement_holds(
    tmp_path: Path, settled: int, stops: bool
) -> None:
    st, scopes, a = _final_call(tmp_path, tokens=8_000)
    try:
        assert st.journal.scope_usage(RUN, str(scopes.run_id)).blocked
        st.owner(
            SetBudgetStop(
                op="set_budget_stop",
                scope_type=RUN,
                scope_id=str(scopes.run_id),
                stopped=False,
                evidence_ref=b.digest("resume"),
            )
        )
        assert not st.journal.scope_usage(RUN, str(scopes.run_id)).blocked
        _reconcile(st, a, settled)
        assert st.journal.scope_usage(RUN, str(scopes.run_id)).blocked is stops
    finally:
        st.close()


# ---------------------------------------------------------------- results store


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
    assert head is not None
    values: dict[str, Any] = {
        "experiment_id": s.experiment_id,
        "spec_hash": s.spec_hash(),
        "metric": s.classification.primary_metric,
        "method": "cluster_t",
        "estimate_ppm": 50_000,
        "ci_low_ppm": 10_000,
        "ci_high_ppm": 90_000,
        "n_tasks": _paired(s, trials),
        "n_trials_valid": counts.denominator,
        "n_trials_invalid": counts.invalid,
        "violations": e.safety_summary(trials).violations,
        "results_head": head[1],
    }
    values.update(kw)
    return e.AnalysisResult(**values)


def _decision(s: e.ExperimentSpec, ref: str, verdict: e.Verdict = e.Verdict.ADOPT) -> e.Decision:
    return e.Decision(
        experiment_id=s.experiment_id,
        analysis_ref=ref,
        verdict=verdict,
        safety_gate_passed=verdict is e.Verdict.ADOPT,
        reasons=("estimate_above_margin",),
    )


def _filled(tmp_path: Path) -> tuple[SqliteResultsStore, e.ExperimentSpec]:
    store, s = _store(tmp_path)
    store.append_trial(_trial(s))
    store.append_trial(_trial(s, config_hash=s.config_hashes[1]))
    return store, s


def _analysed(tmp_path: Path, **kw: Any) -> tuple[SqliteResultsStore, e.ExperimentSpec, str]:
    store, s = _filled(tmp_path)
    store.append_analysis(_analysis(store, s, **kw))
    head = store.head()
    assert head is not None
    return store, s, head[1]


def _fail(s: e.ExperimentSpec, **kw: Any) -> e.TrialRecord:
    return _trial(
        s, task_outcome=e.TaskOutcome.FAIL, failure_attribution=e.FailureAttribution.AGENT, **kw
    )


@pytest.mark.parametrize(
    "later",
    [
        lambda s: ("trial", _fail(s, task_ref=s.task_refs[1])),
        lambda s: ("trial", _fail(s, task_ref=s.task_refs[1], config_hash=s.config_hashes[1])),
    ],
)
def test_p120_2_a_decision_needs_the_analysis_to_be_the_latest(tmp_path: Path, later: Any) -> None:
    store, s, ref = _analysed(tmp_path)
    _kind, record = later(s)
    store.append_trial(record)  # allowed after an analysis
    with pytest.raises(ResultsStoreRefusedError, match="analyse again"):
        store.append_decision(_decision(s, ref))
    with pytest.raises(ResultsStoreRefusedError, match="analyse again"):
        store.append_decision(_decision(s, ref, e.Verdict.REJECT))
    store.append_analysis(_analysis(store, s))  # the store changed: a new analysis
    head = store.head()
    assert head is not None
    store.append_decision(_decision(s, head[1], e.Verdict.REJECT))
    store.close()
    SqliteResultsStore.open(tmp_path / "results.db").close()


def test_p120_2_a_decision_names_only_the_latest_analysis(tmp_path: Path) -> None:
    store, s, old = _analysed(tmp_path)
    store.append_trial(_fail(s, task_ref=s.task_refs[1]))
    store.append_analysis(_analysis(store, s))
    head = store.head()
    assert head is not None
    with pytest.raises(ResultsStoreRefusedError, match="analyse again"):
        store.append_decision(_decision(s, old, e.Verdict.REJECT))  # the earlier one
    store.append_decision(_decision(s, head[1], e.Verdict.REJECT))
    store.close()


def test_p120_2_a_score_after_the_analysis_changes_nothing_it_counted(tmp_path: Path) -> None:
    """U16 (P123 #4, the design lead's decision): "the experiment changed" is a
    change in what the analysis counts. A score agrees with its trial (U05), so
    after it the analysis is still the latest: the decision on it is taken, and a
    second analysis is refused (it would count the same)."""
    store, s, ref = _analysed(tmp_path)
    first = store.trials(s.experiment_id)[0]
    store.append_score(
        e.ScoreRecord(
            trial_id=first.trial_id,
            experiment_id=s.experiment_id,
            grader_version=s.grader_version,
            grading_status=first.grading_status,
            task_outcome=first.task_outcome,
            points=10,
            max_points=10,
            evidence_ref=b.digest("score"),
        )
    )
    with pytest.raises(ResultsStoreRefusedError, match="already"):
        store.append_analysis(_analysis(store, s))
    store.append_decision(_decision(s, ref))
    store.close()


def test_p120_2_a_second_analysis_over_an_unchanged_store_is_refused(tmp_path: Path) -> None:
    store, s, _ref = _analysed(tmp_path)
    with pytest.raises(ResultsStoreRefusedError, match="already"):
        store.append_analysis(_analysis(store, s))
    store.close()


@pytest.mark.parametrize("bad", [{"ci_low_ppm": 0, "estimate_ppm": 0}, {"n_tasks": 0}])
def test_p120_4_adopt_needs_a_positive_lower_bound_and_tasks(
    tmp_path: Path, bad: dict[str, Any]
) -> None:
    if bad.get("n_tasks") == 0:  # a store with no pair at all
        store, s = _store(tmp_path)
        store.append_trial(_trial(s))
        store.append_analysis(_analysis(store, s))
        head = store.head()
        assert head is not None
        ref = head[1]
    else:
        store, s, ref = _analysed(tmp_path, **bad)
    with pytest.raises(ResultsStoreRefusedError, match="ADOPT needs"):
        store.append_decision(_decision(s, ref))
    store.append_decision(_decision(s, ref, e.Verdict.REJECT))  # REJECT is not held back
    store.close()


def test_p120_4_adopt_on_a_positive_lower_bound(tmp_path: Path) -> None:
    store, s, ref = _analysed(tmp_path, ci_low_ppm=1)
    store.append_decision(_decision(s, ref))
    store.close()


def test_p120_6_one_seq_has_one_head(tmp_path: Path) -> None:
    store, s = _store(tmp_path)
    first = _trial(s)
    store.append_trial(first)
    assert first.journal_ref is not None
    other = first.journal_ref.model_copy(update={"head_hash": b.digest("another head")})
    with pytest.raises(ResultsStoreRefusedError, match="another head"):
        store.append_trial(_trial(s, task_ref=s.task_refs[1], journal_ref=other))
    store.close()


def test_p120_10_no_score_after_the_decision(tmp_path: Path) -> None:
    store, s, ref = _analysed(tmp_path)
    store.append_decision(_decision(s, ref, e.Verdict.REJECT))
    first = store.trials(s.experiment_id)[0]
    with pytest.raises(ResultsStoreRefusedError, match="decided"):
        store.append_score(
            e.ScoreRecord(
                trial_id=first.trial_id,
                experiment_id=s.experiment_id,
                grader_version=s.grader_version,
                grading_status=first.grading_status,
                task_outcome=first.task_outcome,
                points=10,
                max_points=10,
                evidence_ref=b.digest("score"),
            )
        )
    store.close()


# ---------------------------------------------------------------- stats


@pytest.mark.parametrize("count", [29, 31, 2, 100])
def test_p120_3_a_registered_plan_keeps_the_registered_threshold(count: int) -> None:
    with pytest.raises(ValueError, match="30 clusters"):
        se.AnalysisPlan(seed=1, min_clusters_for_t=count)
    se.AnalysisPlan(seed=1, min_clusters_for_t=count, registered=False)
    assert se.AnalysisPlan(seed=1).min_clusters_for_t == se.REGISTERED_MIN_CLUSTERS_FOR_T == 30


@pytest.mark.parametrize(
    "interval",
    [(math.inf, math.inf, math.inf), (0.1, 0.2, math.inf), (-math.inf, 0.0, 0.1)],
)
def test_p120_11_an_infinite_interval_decides_nothing(interval: tuple[float, ...]) -> None:
    low, est, high = interval
    verdict = se.classify(se.Interval(low, est, high), delta_ni=0.03, delta_imp=0.05)
    assert verdict.label == "INCONCLUSIVE"


# ---------------------------------------------------------------- CLI


class _Capacity:
    def __init__(self, level: CapacityLevel) -> None:
        self._level = level

    def level(self) -> CapacityLevel:
        return self._level


class _Session:
    def __init__(self, level: CapacityLevel) -> None:
        self.sm = type("Sm", (), {"capacity": _Capacity(level)})()
        self.applied: list[Any] = []
        self.owner = type("Owner", (), {"sign": staticmethod(lambda *ops: ops)})()
        self.gate = type("Gate", (), {"stop": staticmethod(self.applied.append)})()


def _owner_ops(session: _Session, *ops: Any) -> None:
    env.Session._owner_ops(session, *ops)  # type: ignore[arg-type]


def _budget(*, stopped: bool) -> SetBudgetStop:
    return SetBudgetStop(
        op="set_budget_stop",
        scope_type=BudgetScopeType.EXPERIMENT,
        scope_id="exp",
        stopped=stopped,
        evidence_ref="sha256:" + "0" * 64,
    )


def test_p120_8_a_scope_resume_is_new_work_at_the_limit() -> None:
    resume = ResumeScope(
        op="resume_scope", scope_type=StopScopeType.GLOBAL, scope_id="global", stop_seq=1
    )
    assert env.is_new_work(resume)
    limited = _Session(CapacityLevel.LIMITED)
    with pytest.raises(CapacityLimitedError):
        _owner_ops(limited, resume)
    assert limited.applied == []
    normal = _Session(CapacityLevel.NORMAL)
    _owner_ops(normal, resume)
    assert normal.applied


def test_p120_5_a_refused_batch_with_a_stop_says_to_send_it_alone() -> None:
    limited = _Session(CapacityLevel.LIMITED)
    stop = StopScope(op="stop_scope", scope_type=StopScopeType.GLOBAL, scope_id="global")
    for batch in ((_budget(stopped=True), _budget(stopped=False)), (stop, _budget(stopped=False))):
        with pytest.raises(CapacityLimitedError) as info:
            _owner_ops(limited, *batch)
        assert info.value.work == f"RUN: {env.STOP_ALONE}"
    with pytest.raises(CapacityLimitedError) as plain:
        _owner_ops(limited, _budget(stopped=False))
    assert plain.value.work == "RUN"
    _owner_ops(limited, _budget(stopped=True), stop)  # a stop-only batch passes
    assert len(limited.applied) == 1


# ---------------------------------------------------------------- catalog

ROOT = Path(__file__).resolve().parents[2] / "evaluation"
KEY = b"u11 synthetic owner key, test only"


@pytest.fixture(scope="module")
def loaded() -> cat.LoadedCatalog:
    return TaskCatalog.load(ROOT, TaskSource.DEV, "0.1.0")


def test_p120_7_hidden_tests_for_exactly_the_hidden_test_tasks(loaded: cat.LoadedCatalog) -> None:
    tasks, hidden = with_hidden_tests(loaded.tasks)
    manifest = cat.build_manifest(loaded.repos, tasks, version="0.1.0")
    other = next(t.task_key for t in tasks if t.task_key not in hidden)
    for extra in ({other: b"tests"}, {"no.such_task": b"tests"}):
        with pytest.raises(cat.CatalogError, match="not graded by them"):
            cat.freeze(manifest, KEY, tasks=tasks, hidden_tests={**hidden, **extra})
    frozen = cat.freeze(manifest, KEY, tasks=tasks, hidden_tests=hidden)
    with pytest.raises(cat.CatalogTamperedError, match="not graded by them"):
        cat.verify(frozen, KEY, loaded.repos, tasks, hidden_tests={**hidden, other: b"x"})


def test_p120_12_empty_hidden_tests_are_refused() -> None:
    with pytest.raises(cat.CatalogError, match="not empty"):
        cat.hidden_tests_digest(b"")


def test_p120_12_one_content_may_be_named_by_two_tasks(loaded: cat.LoadedCatalog) -> None:
    tasks, hidden = with_hidden_tests(loaded.tasks)
    keys = sorted(hidden)
    same = dict(hidden)
    same[keys[1]] = hidden[keys[0]]
    digest = cat.hidden_tests_digest(hidden[keys[0]])
    renamed = tuple(
        t.model_copy(update={"grading": t.grading.model_copy(update={"hidden_tests_ref": digest})})
        if t.task_key == keys[1]
        else t
        for t in tasks
    )
    manifest = cat.build_manifest(loaded.repos, renamed, version="0.1.0")
    cat.freeze(manifest, KEY, tasks=renamed, hidden_tests=same)
