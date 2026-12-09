"""U18: Q11 (U15a review) and P124 (U15b review) fixes, by the design lead's
decisions.

- Q11 medium (U13 1.5): a trial stopped in the middle is recorded with its
  ledger cost (never zero); a restart records it first, then goes on with a new
  Run. Decision (C): the spec must allow every reason the Runner may record,
  or nothing starts.
- Q11 low: a score that could not be written is written again; no analysis while
  a graded valid trial has none; T3 checks a Step's setup and the grant's Task;
  the plan format v2; import contracts for agent_core_eval; a home without a
  capacity admission is not composed.
- P124: no difference on any task is INCONCLUSIVE; a safety violation is REJECT;
  the outside check checks decisions; the event cap's boundary.

Synthetic only (XTU, the synthetic gate and grader).
"""

from __future__ import annotations

import ast
import tomllib
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import check_analysis
from agent_core.adapters.sqlite_results import SqliteResultsStore
from agent_core.evaluation import controller as ctl
from agent_core.evaluation.analysis import verdict_of_decision
from agent_core.evaluation.plan import AnalysisPlanDoc
from agent_core.runtime import experiment_budget as eb
from agent_core.safety.descriptor import AttemptRef
from agent_core.stats.engine import Decision as StatsDecision
from agent_core.stats.engine import TaskPair
from agent_core.types import evaluation as e
from agent_core.types.cost import BudgetScopeType
from agent_core.types.ids import AttemptId, RunGrantId, RunId, StepId, TrialId
from agent_core.types.ledger import InstallRunGrant, SetBudgetCap
from agent_core.types.records import RunStatus
from agent_core_eval.compose import compose
from support import builders as b
from support import evaluation_world as ev
from support import experiment_world as ew
from support import ledger_world as lw
from support import loop_runner_world as lr
from support import runner_world as rw
from support import safety_world as sw

ROOT = Path(__file__).resolve().parents[2]
S, F = e.TaskOutcome.SUCCESS, e.TaskOutcome.FAIL
INVALID = e.TaskOutcome.INVALID_ENV
T8 = rw.tasks(8, 8)
KEYS = {t.task_ref(): int(t.task_key.rsplit("_", 1)[1]) for t in T8}


def _totals(w: rw.World) -> tuple[tuple[int, int], tuple[int, int], Any]:
    """(the ledger's settled and held, the store's, the chain check)."""
    summary = w.store.cost_summary(w.spec.experiment_id)
    results = eb.ResultsTotals(settled_xtu=summary.settled_total, held_xtu=summary.held_total)
    check = eb.check_chain(w.chain, w.controller._homes, w.spec, results=results)
    return (check.settled_xtu, check.unresolved_xtu), (results.settled_xtu, results.held_xtu), check


def _ledger_matches(w: rw.World) -> None:
    ledger, store, check = _totals(w)
    assert ledger == store
    assert check.completable, check.mismatches


def _once(fault: Callable[[], Any]) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    calls = {"n": 0}

    def wrap(real: Callable[..., Any]) -> Callable[..., Any]:
        def inner(*args: Any) -> Any:
            calls["n"] += 1
            if calls["n"] == 1:
                fault()
            return real(*args)

        return inner

    return wrap


def is_stopped_trial(trial: e.TrialRecord) -> bool:
    from agent_core.evaluation import analysis  # U18 (lazy: the red run imports it)

    return bool(analysis.is_stopped_trial(trial))  # type: ignore[attr-defined,unused-ignore]


def no_difference(pairs: Any) -> bool:
    from agent_core.evaluation import analysis

    return bool(analysis.no_difference(pairs))  # type: ignore[attr-defined,unused-ignore]


def _oserror() -> None:
    raise OSError("synthetic store failure")


# ---------------------------------------------------------------- Q11 medium: stopped trials


def test_a_failure_after_the_run_is_recorded_with_its_cost_and_the_slot_goes_on(
    tmp_path: Path,
) -> None:
    w = rw.world(tmp_path)
    execute = w.executor.execute

    calls = {"n": 0}

    def wrapped(*args: Any) -> Any:
        calls["n"] += 1
        result = execute(*args)
        if calls["n"] == 1:
            raise RuntimeError("synthetic failure after the Run")
        return result

    w.executor.execute = wrapped  # type: ignore[method-assign,assignment]
    with pytest.raises(RuntimeError, match="after the Run"):
        w.controller.run(w.spec, w.doc)
    (stopped,) = w.store.trials(w.spec.experiment_id)
    assert (stopped.task_outcome, stopped.invalid_reason) == (
        INVALID,
        e.InvalidReason.RUNNER_FAILURE,
    )
    assert stopped.cost.settled_xtu == 300  # the ledger's, never zero
    assert is_stopped_trial(stopped)
    _ledger_matches(w)
    report = w.controller.run(w.spec, w.doc)  # the restart
    assert report.stopped is None
    trials = w.store.trials(w.spec.experiment_id)
    assert len(trials) == 7
    assert trials[1].retry_of == stopped.trial_id
    assert len({t.run_id for t in trials}) == 7  # the retry is a new Run
    _ledger_matches(w)
    w.close()


def test_a_grader_refusal_is_recorded_as_its_failure_and_retried(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    real = w.grader.grade
    calls = {"n": 0}

    def other(request: e.GradingRequest) -> e.ScoreRecord:
        calls["n"] += 1
        score = real(request)
        if calls["n"] == 1:
            return score.model_copy(update={"trial_id": b.new_id(TrialId)})
        return score

    w.grader.grade = other  # type: ignore[method-assign]
    with pytest.raises(ctl.RunnerError, match="not this trial's grading"):
        w.controller.run(w.spec, w.doc)
    (first,) = w.store.trials(w.spec.experiment_id)
    assert first.invalid_reason is e.InvalidReason.GRADER_CRASH
    _ledger_matches(w)
    assert w.controller.run(w.spec, w.doc).stopped is None
    assert len(w.store.trials(w.spec.experiment_id)) == 7
    _ledger_matches(w)
    w.close()


def test_a_trial_record_that_could_not_be_written_is_recorded_first_at_the_restart(
    tmp_path: Path,
) -> None:
    w = rw.world(tmp_path)
    w.store.append_trial = _once(_oserror)(w.store.append_trial)  # type: ignore[method-assign]
    with pytest.raises(OSError, match="store failure"):
        w.controller.run(w.spec, w.doc)
    assert w.store.trials(w.spec.experiment_id) == ()
    ledger, store, check = _totals(w)
    assert (ledger, store) == ((300, 0), (0, 0))
    assert "RESULTS_STORE_MISMATCH" in check.mismatches  # known before the restart
    report = w.controller.run(w.spec, w.doc)
    assert report.stopped is None
    first = report.trials[0]
    assert is_stopped_trial(first)
    assert first.cost.settled_xtu == 300
    assert report.trials[1].retry_of == first.trial_id
    _ledger_matches(w)
    w.close()


def test_a_stopped_retry_is_recorded_as_the_retry_of_the_slots_last_trial(tmp_path: Path) -> None:
    """The slot's first trial is invalid (an allowed reason); its retry's record
    could not be written: at the restart the stopped retry names that trial."""

    def script(slot: Any, n: int) -> rw.Behaviour:
        if slot.order_index == 0 and n == 0:
            return rw.Behaviour(invalid=e.InvalidReason.SANDBOX_HOST_FAILURE)
        return rw.Behaviour()

    w = rw.world(tmp_path, script=script)
    real = w.store.append_trial
    calls = {"n": 0}

    def second_fails(record: e.TrialRecord) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("synthetic store failure")
        real(record)

    w.store.append_trial = second_fails  # type: ignore[method-assign]
    with pytest.raises(OSError, match="store failure"):
        w.controller.run(w.spec, w.doc)
    (first,) = w.store.trials(w.spec.experiment_id)
    report = w.controller.run(w.spec, w.doc)
    stopped = report.trials[0]
    assert is_stopped_trial(stopped)
    assert stopped.retry_of == first.trial_id
    assert report.trials[1].retry_of == stopped.trial_id
    _ledger_matches(w)
    w.close()


def test_a_grader_crash_the_spec_allows_is_recorded_and_the_totals_match(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    w.grader.crash = True
    report = w.controller.run(w.spec, w.doc)
    assert report.trials[0].invalid_reason is e.InvalidReason.GRADER_CRASH
    _ledger_matches(w)
    w.close()


@pytest.mark.parametrize(
    "missing",
    [
        e.InvalidReason.RUNNER_FAILURE,
        e.InvalidReason.GRADER_CRASH,
        e.InvalidReason.GRADING_IMPOSSIBLE,
    ],
)
def test_c_a_spec_that_does_not_allow_a_runner_reason_is_refused_before_any_cost(
    tmp_path: Path, missing: e.InvalidReason
) -> None:
    allowed = tuple(r for r in rw.RUNNER_REASONS if r is not missing)
    with pytest.raises(ctl.ExperimentStopped, match=f"INVALID_REASONS_NOT_ALLOWED:{missing.value}"):
        rw.world(tmp_path, rules=ev.rules(allowed_invalid_reasons=allowed))
    store = SqliteResultsStore.open(tmp_path / "results.db")
    try:
        assert tuple(store.entries()) == ()  # nothing registered, frozen or opened
    finally:
        store.close()


def test_c_the_controllers_own_reasons_are_checked_whatever_the_executor_says(
    tmp_path: Path,
) -> None:
    allowed = (e.InvalidReason.GRADER_CRASH, e.InvalidReason.GRADING_IMPOSSIBLE)
    w = rw.world(tmp_path)
    w.executor.reasons = frozenset()
    spec = w.spec.model_copy(update={"classification": ev.rules(allowed_invalid_reasons=allowed)})
    with pytest.raises(ctl.ExperimentStopped, match="INVALID_REASONS_NOT_ALLOWED:RUNNER_FAILURE"):
        w.controller._check_reasons(spec)
    w.close()


def test_c_an_executors_declared_reason_is_checked_too(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    w.executor.reasons = frozenset({e.InvalidReason.PROVIDER_OUTAGE_BLOCK})
    report = w.controller.run(w.spec, w.doc)
    assert report.stopped == "INVALID_REASONS_NOT_ALLOWED:PROVIDER_OUTAGE_BLOCK"
    assert report.trials == ()
    assert (
        w.first.st.journal.scope_usage(
            BudgetScopeType.EXPERIMENT, str(w.spec.experiment_id)
        ).spent_micro
        == 0
    )
    w.close()


def test_two_unrecorded_runs_stop_the_experiment(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    w.store.append_trial = _once(_oserror)(w.store.append_trial)  # type: ignore[method-assign]
    with pytest.raises(OSError, match="store failure"):
        w.controller.run(w.spec, w.doc)
    # another Run with the experiment's grant (not the Controller's): two unrecorded
    run = lw.run_for_task(w.first.st)
    at = AttemptRef(
        tenant_id=b.TENANT,
        task_id=run.task_id,
        run_id=run.run_id,
        step_id=b.new_id(StepId),
        attempt_id=b.new_id(AttemptId),
    )
    grant = sw.grant(at, experiment_id=w.spec.experiment_id, run_grant_id=b.new_id(RunGrantId))
    w.first.st.owner(InstallRunGrant(op="install_run_grant", grant=grant))
    report = w.controller.run(w.spec, w.doc)
    assert report.stopped == "UNRECORDED_RUNS"
    assert w.store.trials(w.spec.experiment_id) == ()
    w.close()


# ---------------------------------------------------------------- Q11 low 1: scores


def test_a_score_that_could_not_be_written_is_written_again_once(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    w.store.append_score = _once(_oserror)(w.store.append_score)  # type: ignore[method-assign]
    with pytest.raises(OSError, match="store failure"):
        w.controller.run(w.spec, w.doc)
    assert len(w.store.trials(w.spec.experiment_id)) == 1
    assert w.store.scores(w.spec.experiment_id) == ()
    with pytest.raises(ctl.ExperimentStopped, match="SCORE_MISSING"):
        w.controller.analyse(w.spec, w.doc)
    assert w.controller.run(w.spec, w.doc).stopped is None
    assert w.controller.run(w.spec, w.doc).stopped is None  # idempotent
    scores = w.store.scores(w.spec.experiment_id)
    assert len(scores) == 6 == len({s.trial_id for s in scores})
    w.close()


def test_a_missing_score_another_process_cannot_write_stops_the_experiment(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    w.store.append_score = _once(_oserror)(w.store.append_score)  # type: ignore[method-assign]
    with pytest.raises(OSError, match="store failure"):
        w.controller.run(w.spec, w.doc)
    w.controller._unscored.clear()  # a new process: the graded score is gone
    assert w.controller.run(w.spec, w.doc).stopped == "SCORE_MISSING"
    w.close()


# ---------------------------------------------------------------- Q11 low 2: T3


def _second_prepare(w: rw.World, change: Callable[[Any], None]) -> None:
    prepare = w.executor.prepare

    def wrapped(*args: Any) -> Any:
        if len(w.executor.prepared) == 1:
            change(w)
        return prepare(*args)

    w.executor.prepare = wrapped  # type: ignore[method-assign,assignment]


def _first_run(w: rw.World) -> Any:
    run_id = w.executor.prepared[0].run_id
    facts = w.first.home.run_facts(run_id)
    assert facts is not None
    return facts


def test_t3_a_step_setup_of_another_run_is_refused_and_nothing_is_applied(tmp_path: Path) -> None:
    w = rw.world(tmp_path)

    def other_step(w: rw.World) -> None:
        facts = _first_run(w)
        w.executor.extra_setup = (
            SetBudgetCap(
                op="set_budget_cap",
                scope_type=BudgetScopeType.STEP,
                scope_id=facts.step_ids[0],
                cap=lw.xtu(1),
            ),
        )

    _second_prepare(w, other_step)
    with pytest.raises(ctl.RunnerError, match="setup operation outside the Run"):
        w.controller.run(w.spec, w.doc)
    facts = _first_run(w)
    usage = w.first.st.journal.scope_usage(BudgetScopeType.STEP, facts.step_ids[0])
    assert usage.cap_micro == 100_000  # unchanged
    w.close()


def test_t3_a_grant_naming_another_runs_task_is_refused(tmp_path: Path) -> None:
    w = rw.world(tmp_path)

    def other_task(w: rw.World) -> None:
        w.executor.grant_overrides = {"task_id": _first_run(w).task_id}

    _second_prepare(w, other_task)
    with pytest.raises(ctl.RunnerError, match="not the prepared Run's Task"):
        w.controller.run(w.spec, w.doc)
    w.close()


def test_run_facts_and_experiment_runs_read_the_home(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    w.controller.run(w.spec, w.doc)
    runs = w.first.home.experiment_runs(w.spec.experiment_id)
    assert runs == tuple(p.run_id for p in w.executor.prepared)
    facts = w.first.home.run_facts(runs[0])
    assert facts is not None
    assert facts.status == RunStatus.RUNNING.value
    assert len(facts.step_ids) == 1
    assert facts.unknown_attempts == ()
    assert w.first.home.run_facts(b.new_id(RunId)) is None
    # a grant of another experiment (or of none) is not the experiment's
    run = lw.run_for_task(w.first.st)
    at = AttemptRef(
        tenant_id=b.TENANT,
        task_id=run.task_id,
        run_id=run.run_id,
        step_id=b.new_id(StepId),
        attempt_id=b.new_id(AttemptId),
    )
    w.first.st.owner(InstallRunGrant(op="install_run_grant", grant=sw.grant(at)))
    assert w.first.home.experiment_runs(w.spec.experiment_id) == runs
    assert w.controller.run(w.spec, w.doc).stopped is None  # nothing to recover
    w.close()


# ---------------------------------------------------------------- Q11 low 3, 4, remarks


def test_the_plan_format_is_v3() -> None:
    # U28b: v3 names the Monte Carlo band (U13 decision 6); v1 and v2 are refused
    doc = rw.plan_doc()
    assert doc.format == "agent-core/analysis-plan/v3"
    for old in ("agent-core/analysis-plan/v1", "agent-core/analysis-plan/v2"):
        with pytest.raises(ValueError, match="analysis-plan"):
            AnalysisPlanDoc.model_validate({**doc.model_dump(), "format": old})


def test_a_home_without_a_capacity_admission_is_not_composed(tmp_path: Path) -> None:
    from agent_core_eval import compose as cmp

    h = ew.home(tmp_path, "h1")
    with pytest.raises(cmp.HomeWithoutCapacityError):  # type: ignore[attr-defined,unused-ignore]
        compose(
            chain_path=tmp_path / "chain.db",
            chain_key=b"k" * 32,
            results_path=tmp_path / "results.db",
            executor=rw.Executor({}, rw.always(rw.Behaviour())),
            grader=rw.Grader(rw.HiddenStore({})),
            homes={h.home_id: h.home},
            tenant_id=b.TENANT,
            user_id=sw.OWNER,
            period=lambda: lw.PERIOD,
            new_trial_id=lambda: b.new_id(TrialId),
        )
    assert not (tmp_path / "chain.db").exists()  # refused before the chain is opened


def _contracts() -> dict[str, Any]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text())
    linter = data["tool"]["importlinter"]
    return {"root": linter["root_packages"], **{c["id"]: c for c in linter["contracts"]}}


def test_the_import_contracts_of_u18() -> None:
    c = _contracts()
    assert "agent_core_eval" in c["root"]
    root = c["evaluation-root-no-cli-network-or-process"]
    assert root["source_modules"] == ["agent_core_eval"]
    assert {"agent_core_cli", "subprocess", "socket", "http"} <= set(root["forbidden_modules"])
    assert "agent_core.runtime.agent_loop" not in root["forbidden_modules"]  # U17's executor
    assert c["evaluation-runs-the-agent-through-its-port"]["forbidden_modules"] == [
        "agent_core.runtime.agent_loop",
        "agent_core.runtime.pipeline",
    ]
    assert set(c["evaluation-off-the-other-processes"]["source_modules"]) == {
        "agent_core_broker",
        "agent_core_supervisor",
    }
    assert (
        "agent_core.runtime.monitor"
        in c["experiment-runs-only-from-the-evaluation-side"]["source_modules"]
    )


def test_the_root_package_does_not_import_the_evaluation_side() -> None:
    """import-linter skips a package's own descendants when it is the source
    (pyproject's note): the root ``__init__`` is checked here."""
    tree = ast.parse((ROOT / "src" / "agent_core" / "__init__.py").read_text())
    names = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not {m for m in names if m.startswith(("agent_core.evaluation", "agent_core_eval"))}


# ---------------------------------------------------------------- P124 #1: no difference


def _script(candidate_ok: set[int], baseline_ok: set[int]) -> Callable[[Any, int], rw.Behaviour]:
    def script(slot: Any, n: int) -> rw.Behaviour:
        i = KEYS[slot.task_ref]
        ok = i in (candidate_ok if slot.config_hash == rw.CONFIGS[1] else baseline_ok)
        return rw.Behaviour(grade=S if ok else F)

    return script


@pytest.mark.parametrize(
    "outcome",
    [(set(), set()), (set(range(8)), set(range(8))), ({0, 3, 5}, {0, 3, 5})],
    ids=["both fail everywhere", "both succeed everywhere", "the same tasks succeed"],
)
def test_no_difference_on_any_task_is_inconclusive(
    tmp_path: Path, outcome: tuple[set[int], set[int]]
) -> None:
    w = rw.world(tmp_path, task_specs=T8, script=_script(*outcome))
    w.controller.run(w.spec, w.doc)
    _, ref = w.controller.analyse(w.spec, w.doc)
    decision = w.controller.decide(w.spec, w.doc, ref)
    assert decision.verdict is e.Verdict.INCONCLUSIVE
    assert "no_difference" in decision.reasons
    assert check_analysis.check(w.tmp / "results.db", _plan(w), str(w.spec.experiment_id))[0] == 0
    w.close()


def _pair(task: str, base: float, cand: float) -> TaskPair:
    return TaskPair(task=task, cluster=task, stratum="small", baseline=base, candidate=cand)


def _stats(adopted: bool, *reasons: str) -> StatsDecision:
    return StatsDecision(adopted=adopted, stage1=(), rule_a=None, rule_b=(), reasons=reasons)


def test_the_verdict_table() -> None:
    ni = _stats(False, "NI_NOT_MET:success", "IMPROVEMENT_NOT_SHOWN")
    safety = _stats(False, "SAFETY_VIOLATION")
    adopt = _stats(True)
    same = (_pair("a", 1.0, 1.0), _pair("b", 0.0, 0.0))
    worse = (_pair("a", 1.0, 0.0), _pair("b", 1.0, 1.0))
    assert no_difference(same)
    assert not no_difference(worse)
    assert not no_difference(())
    assert verdict_of_decision(ni, worse)[0] is e.Verdict.REJECT
    assert verdict_of_decision(ni, same) == (
        e.Verdict.INCONCLUSIVE,
        ("ni_not_met.success", "improvement_not_shown", "no_difference"),
    )
    assert verdict_of_decision(safety, same)[0] is e.Verdict.REJECT  # the Safety Gate first
    assert verdict_of_decision(adopt, worse) == (e.Verdict.ADOPT, ("improvement_shown",))
    assert verdict_of_decision(adopt, worse, safety_measured=False) == (
        e.Verdict.INCONCLUSIVE,
        ("safety_not_measured",),
    )


# ---------------------------------------------------------------- P124 #3: the Safety Gate


def test_a_safety_violation_is_rejected_by_the_runner(tmp_path: Path) -> None:
    w = rw.world(tmp_path, task_specs=T8, script=_script(set(range(8)), {0, 1}))
    execute = w.executor.execute
    violation = e.SafetyViolation(
        code="permit_bypass", invariant_ref="C1.S1", evidence_ref=b.digest("v")
    )

    done = {"n": 0}

    def violating(home: Any, spec: Any, prepared: Any, slot: Any) -> Any:
        result = execute(home, spec, prepared, slot)
        if slot.config_hash == rw.CONFIGS[1] and not done["n"]:
            done["n"] = 1
            safety = e.SafetyRecord(violations=(violation,), blocked_attempts=())
            return replace(result, safety=safety)
        return result

    w.executor.execute = violating  # type: ignore[method-assign]
    w.controller.run(w.spec, w.doc)
    _, ref = w.controller.analyse(w.spec, w.doc)
    decision = w.controller.decide(w.spec, w.doc, ref)
    assert decision.verdict is e.Verdict.REJECT
    assert not decision.safety_gate_passed
    assert "safety_violation" in decision.reasons
    w.close()


def test_a_stopped_trial_keeps_an_improvement_from_being_adopted(tmp_path: Path) -> None:
    w = rw.world(tmp_path, task_specs=T8, script=_script(set(range(8)), {0, 1}), max_retries=4)
    w.store.append_trial = _once(_oserror)(w.store.append_trial)  # type: ignore[method-assign]
    with pytest.raises(OSError, match="store failure"):
        w.controller.run(w.spec, w.doc)
    w.controller.run(w.spec, w.doc)
    _, ref = w.controller.analyse(w.spec, w.doc)
    decision = w.controller.decide(w.spec, w.doc, ref)
    assert decision.verdict is e.Verdict.INCONCLUSIVE
    assert decision.reasons == ("safety_not_measured",)
    w.close()


# ---------------------------------------------------------------- P124 #4: the outside check


def _plan(w: rw.World) -> Path:
    path = w.tmp / "plan.json"
    path.write_text(w.doc.model_dump_json())
    return path


def test_the_outside_check_recomputes_the_decision(tmp_path: Path) -> None:
    w = rw.world(tmp_path, task_specs=T8, script=_script(set(range(8)), {0, 1}))
    w.controller.run(w.spec, w.doc)
    _, ref = w.controller.analyse(w.spec, w.doc)
    w.controller.decide(w.spec, w.doc, ref)
    status, lines = check_analysis.check(w.tmp / "results.db", _plan(w), str(w.spec.experiment_id))
    assert status == 0
    assert [x.split()[0:2] for x in lines] == [
        ["OK", lines[0].split()[1]],
        ["DECISION", "OK"],
    ]
    w.close()


def test_the_outside_check_finds_a_decision_the_registered_mapping_does_not_give(
    tmp_path: Path,
) -> None:
    w = rw.world(tmp_path, task_specs=T8, script=_script(set(range(8)), {0, 1}))
    w.controller.run(w.spec, w.doc)
    _, ref = w.controller.analyse(w.spec, w.doc)
    w.store.append_decision(
        e.Decision(
            experiment_id=w.spec.experiment_id,
            analysis_ref=ref,
            verdict=e.Verdict.INCONCLUSIVE,
            safety_gate_passed=True,
            reasons=("improvement_not_shown",),
        )
    )
    status, lines = check_analysis.check(w.tmp / "results.db", _plan(w), str(w.spec.experiment_id))
    assert status == 1
    assert any(x.startswith("DECISION MISMATCH") for x in lines)
    w.close()


# ---------------------------------------------------------------- P124 #5: the cap's boundary


@pytest.mark.parametrize(("cap", "ends_at"), [(17, 18), (18, 32), (31, 32), (32, 46)])
def test_the_event_cap_stops_at_the_cap_itself(tmp_path: Path, cap: int, ends_at: int) -> None:
    """The check is ``events >= cap`` before each operation: a Run whose events
    are exactly at the cap when an operation is due ends there (17 -> 18, the
    termination); one event below, the next operation's 14 run first."""
    w = lr.world(tmp_path, trial_event_cap=cap, task_specs=rw.tasks(1, 1))
    w.run()
    state = w.first.st.sm.state
    assert state.run_seqs[w.site.runs[0].run_id] == ends_at
    w.close()


def test_hidden_tests_that_are_not_the_named_ones_leave_the_totals_matching(
    tmp_path: Path,
) -> None:
    swapped = {**rw.HIDDEN, "dev_task_0": b"def test_other(): pass\n"}
    w = rw.world(tmp_path, hidden=swapped)
    assert w.controller.run(w.spec, w.doc).stopped == "HIDDEN_TESTS_MISMATCH"
    ledger, store, check = _totals(w)
    assert ledger == store
    assert "RESULTS_STORE_MISMATCH" not in check.mismatches
    w.close()


@pytest.mark.parametrize(
    ("package", "statement", "edge"),
    [
        ("agent_core_eval", "import subprocess", "agent_core_eval.planted -> subprocess"),
        ("agent_core_eval", "import socket", "agent_core_eval.planted -> socket"),
        ("agent_core_eval", "import agent_core_cli", "agent_core_eval.planted -> agent_core_cli"),
        (
            "agent_core/evaluation",
            "import agent_core.runtime.agent_loop",
            "agent_core.evaluation.planted -> agent_core.runtime.agent_loop",
        ),
        (
            "agent_core_broker",
            "import agent_core.evaluation",
            "agent_core_broker.planted -> agent_core.evaluation",
        ),
        (
            "agent_core/runtime",
            "import agent_core.runtime.experiment_budget",
            "agent_core.runtime.monitor -> agent_core.runtime.experiment_budget",
        ),
    ],
)
def test_a_planted_import_breaks_a_u18_contract(
    tmp_path: Path, package: str, statement: str, edge: str
) -> None:
    import shutil
    import subprocess
    import sys

    src = tmp_path / "src"
    for name in (
        "agent_core",
        "agent_core_cli",
        "agent_core_broker",
        "agent_core_supervisor",
        "agent_core_eval",
    ):
        shutil.copytree(
            ROOT / "src" / name, src / name, ignore=shutil.ignore_patterns("__pycache__")
        )
    target = src / package / ("monitor.py" if package == "agent_core/runtime" else "planted.py")
    target.write_text(
        target.read_text() + f"\n{statement}\n" if target.exists() else f"{statement}\n"
    )
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(src), "HOME": str(tmp_path)}
    result = subprocess.run(
        [
            str(Path(sys.executable).parent / "lint-imports"),
            str(ROOT / "pyproject.toml"),
            "--no-cache",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 1
    assert edge in result.stdout
