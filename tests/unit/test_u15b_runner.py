"""U15b: the WP2-12 Runner, stage 1, continued (U13 design; the design lead's
decisions on U13 and on U15a's two notices): the analysis and the decision
(E1-E6), switching homes between trials (U07 3 item 9), the event cap of a Run
(item 8, U13 decision 9), the outside check of an analysis (decision 7), and the
catalog's references at the start (S2).

U13 decision 4 (a signed ``AnalysisResult`` v2) and decision 6 (the band near
the boundary) wait for the owner's approval: the tests that need them are
marked ``xfail(strict=True)`` (they fail now and must be changed when built).

Synthetic only (XTU, the synthetic gate, a synthetic grader and hidden tests).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import check_analysis
from agent_core.adapters.sqlite_results import ResultsStoreRefusedError
from agent_core.catalog import CatalogNotFrozenError
from agent_core.evaluation import controller as ctl
from agent_core.evaluation.plan import AnalysisPlanDoc, AnalysisPlanError, check_plan, plan_ref
from agent_core.evaluation.rules import censoring_of
from agent_core.runtime import experiment_budget as eb
from agent_core.runtime.agent_loop import LoopLimits
from agent_core.stats.cost_quality import Censoring
from agent_core.stats.engine import AnalysisPlan, Maintained, Registration, Rule
from agent_core.types import evaluation as e
from agent_core.types.cost import BudgetScopeType
from agent_core.types.ledger import SetBudgetCap
from agent_core.types.records import RunStatus
from support import builders as b
from support import experiment_world as ew
from support import ledger_world as lw
from support import loop_world as lp
from support import runner_world as rw

S, F = e.TaskOutcome.SUCCESS, e.TaskOutcome.FAIL
T8 = rw.tasks(8, 8)  # eight tasks in eight clusters: the exact sign flip can bound
KEYS = {t.task_ref(): int(t.task_key.rsplit("_", 1)[1]) for t in T8}


def _script(candidate_ok: set[int], baseline_ok: set[int]) -> Callable[[Any, int], rw.Behaviour]:
    def script(slot: Any, n: int) -> rw.Behaviour:
        i = KEYS[slot.task_ref]
        ok = i in (candidate_ok if slot.config_hash == rw.CONFIGS[1] else baseline_ok)
        return rw.Behaviour(grade=S if ok else F)

    return script


BETTER = (set(range(8)), {0, 1})  # the candidate succeeds on 6 more tasks
SAME = (set(range(4)), set(range(4)))
SLIGHT = ({0, 1, 2, 3, 4}, {0, 1, 2, 3})
WORSE = ({0, 1}, set(range(8)))


def _world(tmp_path: Path, outcome: tuple[set[int], set[int]], **kw: Any) -> rw.World:
    return rw.world(tmp_path, task_specs=T8, script=_script(*outcome), **kw)


# ---------------------------------------------------------------- E1-E6


def test_an_improvement_is_analysed_and_adopted(tmp_path: Path) -> None:
    w = _world(tmp_path, BETTER)
    assert w.controller.run(w.spec, w.doc).stopped is None
    head_before = w.store.head()
    record, ref = w.controller.analyse(w.spec, w.doc)
    assert head_before is not None
    assert record.results_head == head_before[1]  # item 15: the head before the analysis
    assert w.store.head() == (head_before[0] + 1, ref)  # item 15: the analysis entry's hash
    assert (record.method, record.n_tasks) == ("cluster_sign_flip", 8)
    assert (record.estimate_ppm, record.ci_low_ppm, record.ci_high_ppm) == (
        750_000,
        333_333,
        1_000_000,
    )
    assert (record.n_trials_valid, record.n_trials_invalid, record.violations) == (16, 0, 0)
    decision = w.controller.decide(w.spec, w.doc, ref)
    assert decision.verdict is e.Verdict.ADOPT
    assert decision.safety_gate_passed
    assert decision.analysis_ref == ref
    w.close()


@pytest.mark.parametrize(
    ("outcome", "verdict"), [(SLIGHT, e.Verdict.INCONCLUSIVE), (SAME, e.Verdict.INCONCLUSIVE)]
)
def test_no_shown_improvement_is_not_adopted(
    tmp_path: Path, outcome: tuple[set[int], set[int]], verdict: e.Verdict
) -> None:
    """SLIGHT: non-inferior, improvement not shown (INCONCLUSIVE, D 1 rule 6).
    SAME: every difference 0 (a degenerate interval): nothing is decided
    (INCONCLUSIVE). U18 (P124 #1): the preregistration (WP2-07 53), D20, the
    contract (240) and E 10.3 decide it so; U15b's REJECT (the D 9 table) is
    corrected to them."""
    w = _world(tmp_path, outcome)
    w.controller.run(w.spec, w.doc)
    _, ref = w.controller.analyse(w.spec, w.doc)
    decision = w.controller.decide(w.spec, w.doc, ref)
    assert decision.verdict is verdict
    assert "improvement_not_shown" in decision.reasons
    w.close()


def test_16_no_analysis_while_a_hold_is_unsettled(tmp_path: Path) -> None:
    def script(slot: Any, n: int) -> rw.Behaviour:
        base = _script(*BETTER)(slot, n)
        if slot.order_index == 0:
            base.final = False
        return base

    w = rw.world(tmp_path, task_specs=T8, script=script)
    w.controller.run(w.spec, w.doc)
    with pytest.raises(ctl.ExperimentStopped, match="HOLDS_UNSETTLED"):
        w.controller.analyse(w.spec, w.doc)
    assert not any(
        isinstance(r, e.AnalysisResult) for *_, r in w.store.entries()
    )  # nothing written
    ew.reconcile(w.first, w.executor.started[0], 300)
    record, _ = w.controller.analyse(w.spec, w.doc)  # E1 reconciles it first
    assert record.n_tasks == 8
    assert len(w.store.reconciliations(w.spec.experiment_id)) == 1
    w.close()


def test_17_n_tasks_counts_only_the_paired_tasks(tmp_path: Path) -> None:
    def script(slot: Any, n: int) -> rw.Behaviour:
        if KEYS[slot.task_ref] == 7 and slot.config_hash == rw.CONFIGS[0]:
            return rw.Behaviour(invalid=e.InvalidReason.SANDBOX_HOST_FAILURE)
        return _script(*BETTER)(slot, n)

    w = rw.world(tmp_path, task_specs=T8, script=script, max_retries=0)
    w.controller.run(w.spec, w.doc)
    record, _ = w.controller.analyse(w.spec, w.doc)
    assert record.n_tasks == 7  # task 7 has no valid baseline trial
    assert (record.n_trials_valid, record.n_trials_invalid) == (15, 1)
    w.close()


def test_25_a_decision_needs_the_latest_analysis(tmp_path: Path) -> None:
    w = _world(tmp_path, BETTER)
    _cap = 14 * 300 + 1_999  # the tenant has room for 14 trials, then the run stops
    w.first.st.owner(
        SetBudgetCap(
            op="set_budget_cap",
            scope_type=BudgetScopeType.TENANT,
            scope_id=str(b.TENANT),
            cap=lw.xtu(_cap),
        )
    )
    assert w.controller.run(w.spec, w.doc).stopped is not None
    _, early = w.controller.analyse(w.spec, w.doc)
    w.first.st.owner(
        SetBudgetCap(
            op="set_budget_cap",
            scope_type=BudgetScopeType.TENANT,
            scope_id=str(b.TENANT),
            cap=lw.xtu(100_000),
        )
    )
    assert w.controller.run(w.spec, w.doc).stopped is None  # trials after the analysis
    with pytest.raises(ResultsStoreRefusedError, match="analyse again"):
        w.controller.decide(w.spec, w.doc, early)
    record, late = w.controller.analyse(w.spec, w.doc)
    assert record.n_trials_valid == 16
    assert w.controller.decide(w.spec, w.doc, late).verdict is e.Verdict.ADOPT
    w.close()


def test_a_v1_analysis_cannot_hold_a_worse_candidate(tmp_path: Path) -> None:
    """U13 decision 4: a v1 ``AnalysisResult`` has no negative ``Ppm``, so the v1
    record of such an analysis is None (the outside check's v1 path); U28 writes
    the v2 record (``test_decision_4_...``)."""
    from agent_core.evaluation.analysis import analysis_record, task_pairs
    from agent_core.stats.engine import analyse

    w = _world(tmp_path, WORSE)
    w.controller.run(w.spec, w.doc)
    trials = w.store.trials(w.spec.experiment_id)
    pairs = task_pairs(w.spec, w.doc, trials, w.store.task)
    output = analyse(pairs, w.doc.analysis_plan())
    assert output.estimate < 0
    assert analysis_record(w.spec, output, trials, len(pairs), "sha256:" + "0" * 64) is None
    w.close()


def test_decision_4_a_worse_candidate_is_recorded_and_rejected(tmp_path: Path) -> None:
    w = _world(tmp_path, WORSE)
    w.controller.run(w.spec, w.doc)
    record, ref = w.controller.analyse(w.spec, w.doc)
    assert record.estimate_ppm < 0
    assert w.controller.decide(w.spec, w.doc, ref).verdict is e.Verdict.REJECT
    w.close()


@pytest.mark.xfail(
    strict=True,
    reason="U13 decision 6 (the band near the boundary, 17-29 clusters): awaiting the owner",
)
def test_decision_6_the_registered_plan_names_the_monte_carlo_band() -> None:
    doc = rw.plan_doc()
    assert doc.registration.model_dump()["mc_band_standard_errors"] == 3


def test_stage_1_analyses_the_primary_success_only(tmp_path: Path) -> None:
    doc = rw.plan_doc(
        registration=Registration(
            rule=Rule.A,
            maintained=(Maintained("success", 0.1), Maintained("cost", 0.2)),
        )
    )
    w = rw.world(tmp_path, task_specs=T8, script=_script(*BETTER), doc=doc)
    w.controller.run(w.spec, w.doc)
    with pytest.raises(AnalysisPlanError, match="primary success only"):
        w.controller.analyse(w.spec, w.doc)
    w.close()


# ---------------------------------------------------------------- items 18, 19, 21: the plan


def test_19_a_plan_with_baseline_and_candidate_reversed_is_refused(tmp_path: Path) -> None:
    w = _world(tmp_path, BETTER)
    w.controller.run(w.spec, w.doc)
    reversed_doc = rw.plan_doc(baseline=rw.CONFIGS[1], candidate=rw.CONFIGS[0])
    assert plan_ref(reversed_doc) != w.spec.analysis_plan_ref
    with pytest.raises(AnalysisPlanError, match="not the one the spec names"):
        w.controller.analyse(w.spec, reversed_doc)
    w.close()


@pytest.mark.parametrize(
    ("baseline", "candidate"),
    [(rw.CONFIGS[0], rw.CONFIGS[0]), (rw.CONFIGS[0], b.digest("config-other"))],
)
def test_19_a_plan_whose_configurations_are_not_the_specs_two_is_refused(
    baseline: str, candidate: str
) -> None:
    doc = rw.plan_doc(baseline=baseline, candidate=candidate)
    spec = rw.spec(doc)  # the spec names this very plan, still refused
    with pytest.raises(AnalysisPlanError, match="baseline and candidate"):
        check_plan(spec, doc)


def test_18_an_analysis_on_a_plan_that_is_not_registered_is_refused(tmp_path: Path) -> None:
    w = _world(tmp_path, BETTER)
    w.controller.run(w.spec, w.doc)
    loose = AnalysisPlanDoc.of(
        AnalysisPlan(seed=11, sign_flip_patterns=99, registered=False),
        Registration(rule=Rule.A, maintained=(Maintained("success", 0.1),)),
        baseline_config=rw.CONFIGS[0],
        candidate_config=rw.CONFIGS[1],
    )
    with pytest.raises(AnalysisPlanError):
        w.controller.analyse(w.spec, loose)
    w.close()


# ---------------------------------------------------------------- decision 7: the outside check


def test_7_the_outside_check_recomputes_every_analysis(tmp_path: Path) -> None:
    w = _world(tmp_path, BETTER)
    w.controller.run(w.spec, w.doc)
    w.controller.analyse(w.spec, w.doc)
    w.close()
    plan = tmp_path / "plan.json"
    plan.write_text(w.doc.model_dump_json())
    status, lines = check_analysis.check(tmp_path / "results.db", plan, str(w.spec.experiment_id))
    assert status == 0
    assert len(lines) == 1
    assert lines[0].startswith("OK ")
    other = tmp_path / "other.json"
    other.write_text(rw.plan_doc(seed=12).model_dump_json())
    assert check_analysis.check(tmp_path / "results.db", other, str(w.spec.experiment_id))[0] == 2


def test_7_the_outside_check_finds_an_analysis_another_plan_made(tmp_path: Path) -> None:
    """An analysis written with another seed than the registered plan's (the
    store cannot tell, U06b) is a MISMATCH for the check."""
    w = _world(tmp_path, BETTER)
    w.controller.run(w.spec, w.doc)
    head = w.store.head()
    assert head is not None
    from agent_core.evaluation.analysis import analysis_record_v2, task_pairs
    from agent_core.stats.engine import analyse

    trials = w.store.trials(w.spec.experiment_id)
    pairs = task_pairs(w.spec, w.doc, trials, w.store.task)
    other = analyse(pairs, AnalysisPlan(seed=11, level=0.5))  # not the registered level
    record = analysis_record_v2(w.spec, other, trials, len(pairs), head[1])  # U28: v2
    w.store.append_analysis(record)
    w.close()
    plan = tmp_path / "plan.json"
    plan.write_text(w.doc.model_dump_json())
    status, lines = check_analysis.check(tmp_path / "results.db", plan, str(w.spec.experiment_id))
    assert status == 1
    assert lines[0].startswith("MISMATCH ")


def test_7_the_check_runs_as_a_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    w = _world(tmp_path, BETTER)
    w.controller.run(w.spec, w.doc)
    w.controller.analyse(w.spec, w.doc)
    w.close()
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(w.doc.model_dump(mode="json")))
    argv = ["--results", str(tmp_path / "results.db"), "--plan", str(plan)]
    assert check_analysis.main([*argv, "--experiment", str(w.spec.experiment_id)]) == 0
    assert capsys.readouterr().out.startswith("OK ")


# ---------------------------------------------------------------- item 9: switching homes


def _small_homes(**kw: Any) -> dict[str, Any]:
    """A trial uses one work unit here; a home of 12 has room for 3 trials of 10."""
    return {"trial_event_cap": 10, "events_per_home": 12, "max_homes": 8, **kw}


def test_9_homes_are_switched_between_trials_and_the_cap_does_not_grow(tmp_path: Path) -> None:
    w = rw.world(tmp_path, switch_homes=True, **_small_homes())
    assert w.controller.run(w.spec, w.doc).stopped is None
    trials = sorted(w.store.trials(w.spec.experiment_id), key=lambda t: t.order_index)
    homes = [t.journal_ref.home_id for t in trials if t.journal_ref is not None]
    assert len(set(homes)) == 2
    assert homes[:3] == [homes[0]] * 3
    assert homes[3:] == [homes[3]] * 3
    st = eb.state(w.chain, w.spec.experiment_id)
    assert len(st.openings) == 2
    assert st.openings[1].prior_settled_xtu == 900
    assert st.openings[1].cap_xtu == w.spec.budget.experiment_cap_xtu - 900
    check = eb.check_chain(w.chain, w.controller._homes, w.spec)
    assert check.consistent
    assert check.settled_xtu == 1_800
    w.close()


def test_9_without_a_home_provider_the_full_home_stops_the_experiment(tmp_path: Path) -> None:
    w = rw.world(tmp_path, **_small_homes())
    report = w.controller.run(w.spec, w.doc)
    assert report.stopped == "HOME_FULL"
    assert len(report.trials) == 3
    w.close()


def test_9_a_home_without_room_for_a_trials_events_is_switched(tmp_path: Path) -> None:
    w = rw.world(tmp_path, switch_homes=True)
    w.capacity.trial_limited = True  # a new trial's events would reach the P-2 limit
    assert w.controller.run(w.spec, w.doc).stopped is None
    assert len(eb.state(w.chain, w.spec.experiment_id).openings) == 2
    first = w.first.home_id
    refs = [t.journal_ref for t in w.store.trials(w.spec.experiment_id)]
    assert all(r is not None and r.home_id != first for r in refs)
    w.close()


def test_9_a_home_already_at_the_limit_cannot_be_closed_and_the_experiment_stops(
    tmp_path: Path,
) -> None:
    """Closing lowers the home's caps (``SetBudgetCap``), which the P-2 rule
    counts as new work: refused at ``LIMITED`` (the CLI's rule, unchanged). The
    Runner stops; the owner decides (the closed side)."""
    w = rw.world(tmp_path, switch_homes=True)
    w.capacity.limited = True
    report = w.controller.run(w.spec, w.doc)
    assert report.stopped == "CAPACITY_LIMITED"
    assert w.store.trials(w.spec.experiment_id) == ()
    assert len(eb.state(w.chain, w.spec.experiment_id).openings) == 1
    w.close()


def test_5_a_carried_hold_is_resolved_in_its_origin_before_the_analysis(tmp_path: Path) -> None:
    def script(slot: Any, n: int) -> rw.Behaviour:
        return rw.Behaviour(final=slot.order_index != 2)  # the last trial of the first home

    w = rw.world(tmp_path, switch_homes=True, script=script, **_small_homes())
    w.controller.run(w.spec, w.doc)
    assert len(eb.state(w.chain, w.spec.experiment_id).unresolved) == 1
    with pytest.raises(ctl.ExperimentStopped, match="CARRIED_HOLDS_UNRESOLVED"):
        w.controller.analyse(w.spec, w.doc)
    ew.reconcile(w.first, w.executor.started[2], 300)  # settled in its origin home
    assert w.controller.resolve_carried(w.spec) == 1
    assert eb.state(w.chain, w.spec.experiment_id).unresolved == ()
    (rec,) = w.controller.reconcile_holds(w.spec)
    assert (rec.settled_xtu, rec.released_xtu) == (300, 700)
    check = eb.check_chain(w.chain, w.controller._homes, w.spec)
    assert check.completable
    w.close()


# ------------------------------------------------- item 8: the event cap (decision 9)


def _loop_limits(cap: int | None) -> LoopLimits:
    return LoopLimits(
        max_repairs=3,
        max_model_calls=10,
        max_tool_calls=10,
        max_iterations=20,
        max_elapsed_ms=600_000,
        max_run_events=cap,
    )


def _drive(wd: lp.World) -> Any:
    outcome = wd.loop.run(wd.run.run_id)
    while outcome.status is RunStatus.WAITING_APPROVAL and outcome.pending_action_hash:
        outcome = lp.approve_pending(wd, outcome)
    return outcome


def test_8_without_an_event_cap_the_run_completes(tmp_path: Path) -> None:
    wd = lp.world(tmp_path, [lp.write(), lp.done()], limits=_loop_limits(None))
    outcome = _drive(wd)
    assert outcome.status is RunStatus.COMPLETED
    assert wd.st.sm.state.run_seqs[wd.run.run_id] == 82  # the events this script writes


@pytest.mark.parametrize("cap", [3, 9, 40, 60])
def test_8_the_run_ends_at_the_event_cap(tmp_path: Path, cap: int) -> None:
    wd = lp.world(tmp_path, [lp.write(), lp.done()], limits=_loop_limits(cap))
    outcome = _drive(wd)
    assert (outcome.status, outcome.reason) == (RunStatus.FAILED, "EVENT_LIMIT")
    used = wd.st.sm.state.run_seqs[wd.run.run_id]
    assert cap <= used < 82
    assert used - cap <= 13  # one operation's and the termination's events at most (measured)


def test_8_an_event_cap_end_is_budget_exceeded_and_not_a_budget_censoring() -> None:
    """The design lead's decision on U15a's notice: BUDGET_EXCEEDED needs the
    BUDGET limit in the record; an event cap's end is (BUDGET, EVENTS), OTHER."""
    trial = e.TrialRecord.model_validate(
        {
            **_trial_values(),
            "task_outcome": e.TaskOutcome.BUDGET_EXCEEDED,
            "failure_attribution": e.FailureAttribution.AGENT,
            "limits_hit": (e.LimitKind.BUDGET, e.LimitKind.EVENTS),
        }
    )
    assert trial.limits_hit == (e.LimitKind.BUDGET, e.LimitKind.EVENTS)
    assert censoring_of(trial, rw.spec(rw.plan_doc()).classification) is Censoring.OTHER


def _trial_values() -> dict[str, Any]:
    from support import evaluation_world as ev

    return ev.trial().model_dump()


# ---------------------------------------------------------------- S2: the catalog


def test_s2_the_candidate_set_gives_no_experiment_tasks() -> None:
    from agent_core_eval.compose import catalog_task_refs

    root = Path(__file__).resolve().parents[2] / "evaluation"
    with pytest.raises(CatalogNotFrozenError):
        catalog_task_refs(root, "0.1.0", owner_key=b"u15b synthetic owner key", hidden_tests={})
