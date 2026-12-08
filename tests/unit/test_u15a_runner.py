"""U15a: the WP2-12 Runner, stage 1 (U13 design; the design lead's decisions on
U13: 1, 2, 3, 5, 8 as recommended). The start of an experiment and its trials
(S1-S7, T0-T8) in the synthetic world (``support/runner_world.py``): synthetic
XTU, the synthetic gate, a synthetic grader and synthetic hidden tests.

U07 3 items: 1 (the grant), 2 (only through admit_trial), 3 (the chain's lock),
10 (sync_stops first), 11 (no resume), 12 (TrialCost from the records), 13 (the
censoring rule), 20 (hidden tests checked at their use, never recorded), 24
(the P-2 limit), and the reproducibility of the trial order.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.sqlite_home_chain import ChainBusyError
from agent_core.evaluation import controller as ctl
from agent_core.evaluation.order import trial_slots
from agent_core.evaluation.plan import AnalysisPlanDoc, AnalysisPlanError, check_plan, plan_ref
from agent_core.evaluation.rules import CensoringRulesError, censoring_of
from agent_core.runtime import experiment_budget as eb
from agent_core.stats.cost_quality import Censoring, TrialCost
from agent_core.stats.engine import AnalysisPlan, Maintained, Registration, Rule
from agent_core.types import evaluation as e
from agent_core.types.cost import BudgetScopeType
from agent_core.types.errors import CapacityLimitedError
from agent_core.types.ids import ExperimentId, TrialId
from agent_core.types.ledger import SetBudgetCap, SetBudgetStop
from support import builders as b
from support import evaluation_world as ev
from support import experiment_world as ew
from support import ledger_world as lw
from support import runner_world as rw

SUCCESS = e.TaskOutcome.SUCCESS
EV = b.digest("u15a-owner-investigation")


def _cap(h: ew.Home, kind: BudgetScopeType, scope_id: str, micro: int) -> None:
    h.st.owner(
        SetBudgetCap(op="set_budget_cap", scope_type=kind, scope_id=scope_id, cap=lw.xtu(micro))
    )


def _projection(records: Any) -> list[tuple[Any, ...]]:
    return [
        (
            r.order_index,
            str(r.task_ref),
            str(r.config_hash),
            r.repeat_index,
            r.seed,
            r.task_outcome,
            r.cost.settled_xtu,
        )
        for r in sorted(records, key=lambda r: (r.order_index, r.retry_of is not None))
    ]


# ---------------------------------------------------------------- the flow


def test_every_slot_is_run_once_and_recorded_with_its_score(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    report = w.controller.run(w.spec, w.doc)
    assert report.stopped is None
    trials = w.store.trials(w.spec.experiment_id)
    assert len(trials) == len(trial_slots(w.spec)) == 6
    assert sorted(t.order_index for t in trials) == list(range(6))
    assert {(str(t.task_ref), str(t.config_hash)) for t in trials} == {
        (str(t), str(c)) for t in w.spec.task_refs for c in w.spec.config_hashes
    }
    assert all(t.task_outcome is SUCCESS and t.cost.settled_xtu == 300 for t in trials)
    assert len({t.journal_ref for t in trials}) == 6
    assert ew.usage(w.first, w.spec).spent_micro == 6 * 300  # the tip's experiment scope
    assert w.controller.run(w.spec, w.doc).trials == ()  # nothing left: no second trial
    w.close()


def test_the_order_and_the_seeds_are_reproducible(tmp_path: Path) -> None:
    a = rw.world(tmp_path / "a")
    a.controller.run(a.spec, a.doc)
    c = rw.world(tmp_path / "c")
    c.controller.run(c.spec, c.doc)
    assert _projection(a.store.trials(a.spec.experiment_id)) == _projection(
        c.store.trials(c.spec.experiment_id)
    )
    other = rw.spec(a.doc, seed=6)
    assert [s.key for s in trial_slots(other)] != [s.key for s in trial_slots(a.spec)]
    a.close()
    c.close()


def test_a_limit_or_a_failure_is_recorded_without_a_score(tmp_path: Path) -> None:
    script = {
        0: rw.Behaviour(ended_by=e.TaskOutcome.TIMEOUT, limits=(e.LimitKind.TIME,)),
        1: rw.Behaviour(ended_by=e.TaskOutcome.BUDGET_EXCEEDED, limits=(e.LimitKind.BUDGET,)),
        2: rw.Behaviour(artifact=False),
        3: rw.Behaviour(grade=e.TaskOutcome.FAIL),
    }
    w = rw.world(tmp_path, script=lambda slot, n: script.get(slot.order_index, rw.Behaviour()))
    assert w.controller.run(w.spec, w.doc).stopped is None
    by_order = {t.order_index: t for t in w.store.trials(w.spec.experiment_id)}
    assert by_order[0].task_outcome is e.TaskOutcome.TIMEOUT
    assert by_order[1].task_outcome is e.TaskOutcome.BUDGET_EXCEEDED
    assert (by_order[2].task_outcome, by_order[2].grading_status) == (
        e.TaskOutcome.FAIL,
        e.GradingStatus.NOT_GRADABLE,
    )
    assert by_order[3].task_outcome is e.TaskOutcome.FAIL
    assert by_order[3].failure_attribution is e.FailureAttribution.AGENT
    assert w.store.cost_summary(w.spec.experiment_id).settled_total == 300 * 6
    w.close()


# ---------------------------------------------------------------- item 1: the grant


def test_1_the_grant_names_the_experiment_and_the_admitted_scopes(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    w.controller.run(w.spec, w.doc)
    for prepared in w.executor.prepared:
        grant = w.first.st.journal.run_grant(str(prepared.run_id))
        assert grant is not None
        assert grant.experiment_id == w.spec.experiment_id
        assert (grant.tenant_id, grant.user_id, grant.period_id) == (
            b.TENANT,
            ew.next_scopes().user_id,
            lw.PERIOD,
        )
    w.close()


@pytest.mark.parametrize(
    "override",
    [
        {"experiment_id": b.new_id(ExperimentId)},
        {"period_id": "synthetic-2026-12"},
        {"experiment_id": None},
    ],
)
def test_1_a_grant_outside_the_experiment_or_its_scopes_is_refused_before_anything_is_applied(
    tmp_path: Path, override: dict[str, Any]
) -> None:
    w = rw.world(tmp_path)
    w.executor.grant_overrides = override
    with pytest.raises(ctl.RunnerError, match="grant"):
        w.controller.run(w.spec, w.doc)
    run_id = str(w.executor.prepared[0].run_id)
    assert w.first.st.journal.run_grant(run_id) is None
    assert w.store.trials(w.spec.experiment_id) == ()
    w.close()


@pytest.mark.parametrize(
    ("kind", "scope_id"),
    [
        (BudgetScopeType.TENANT, str(b.TENANT)),
        (BudgetScopeType.TASK, "not-the-runs-task"),
        (BudgetScopeType.RUN, "not-the-run"),
        (BudgetScopeType.EXPERIMENT, "the-experiment"),
    ],
)
def test_1_a_setup_operation_outside_the_run_is_refused(
    tmp_path: Path, kind: BudgetScopeType, scope_id: str
) -> None:
    w = rw.world(tmp_path)
    sid = str(w.spec.experiment_id) if kind is BudgetScopeType.EXPERIMENT else scope_id
    w.executor.extra_setup = (
        SetBudgetCap(op="set_budget_cap", scope_type=kind, scope_id=sid, cap=lw.xtu(10_000_000)),
    )
    with pytest.raises(ctl.RunnerError, match="setup operation outside the Run"):
        w.controller.run(w.spec, w.doc)
    assert ew.usage(w.first, w.spec).spent_micro == 0
    w.close()


def test_a_score_that_is_not_this_trials_grading_is_refused(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    real = w.grader.grade

    def other(request: e.GradingRequest) -> e.ScoreRecord:
        return real(request).model_copy(update={"trial_id": b.new_id(TrialId)})

    w.grader.grade = other  # type: ignore[method-assign]
    with pytest.raises(ctl.RunnerError, match="not this trial's grading"):
        w.controller.run(w.spec, w.doc)
    # U18 (Q11 #1.2): recorded first as the grader's failure, with its cost
    (trial,) = w.store.trials(w.spec.experiment_id)
    assert (trial.task_outcome, trial.invalid_reason) == (
        e.TaskOutcome.INVALID_ENV,
        e.InvalidReason.GRADER_CRASH,
    )
    assert trial.cost.settled_xtu == 300
    assert w.store.scores(w.spec.experiment_id) == ()
    w.close()


# ---------------------------------------------------------------- items 2, 10, 11


def test_2_a_refused_admission_prepares_no_run_and_a_restart_goes_on(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    _cap(w.first, BudgetScopeType.TENANT, str(b.TENANT), 600 + 1_999)  # room for 2 trials
    report = w.controller.run(w.spec, w.doc)
    assert report.stopped == "NOT_ADMITTED:SHARED_REMAINING_BELOW_TRIAL_CAP"
    assert report.scopes == (("TENANT", str(b.TENANT)),)
    assert len(report.trials) == len(w.executor.prepared) == 2  # nothing prepared after it
    _cap(w.first, BudgetScopeType.TENANT, str(b.TENANT), 100_000)  # the owner raises the cap
    again = w.controller.run(w.spec, w.doc)
    assert again.stopped is None
    trials = w.store.trials(w.spec.experiment_id)
    assert sorted(t.order_index for t in trials) == list(range(6))  # each slot once
    w.close()


def test_10_sync_stops_with_every_home_comes_before_each_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, int]] = []
    real_sync, real_admit = eb.sync_stops, eb.admit_trial

    def sync(chain: Any, homes: Any, spec: Any) -> bool:
        calls.append(("sync", len(homes)))
        return real_sync(chain, homes, spec)

    def admit(chain: Any, home: Any, spec: Any, **kw: Any) -> Any:
        calls.append(("admit", 1))
        return real_admit(chain, home, spec, **kw)

    monkeypatch.setattr(eb, "sync_stops", sync)
    monkeypatch.setattr(eb, "admit_trial", admit)
    w = rw.world(tmp_path)
    w.controller.run(w.spec, w.doc)
    assert calls == [("sync", 1), ("admit", 1)] * 6
    w.close()


def test_10_a_stopped_experiment_starts_no_trial(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    w.first.st.owner(
        SetBudgetStop(
            op="set_budget_stop",
            scope_type=BudgetScopeType.EXPERIMENT,
            scope_id=str(w.spec.experiment_id),
            stopped=True,
            evidence_ref=EV,
        )
    )
    report = w.controller.run(w.spec, w.doc)
    assert report.stopped == "BUDGET_STOPPED"
    assert w.executor.prepared == []
    w.close()


def test_11_the_runner_has_no_path_that_lifts_a_stop() -> None:
    root = Path(ctl.__file__).parent
    for path in sorted(root.glob("*.py")):
        text = path.read_text()
        assert "resume(" not in text, path.name
        assert "stopped=False" not in text, path.name
        assert "ResumeScope" not in text, path.name


def test_3_a_second_runner_of_the_experiment_cannot_open_its_chain(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    with pytest.raises(ChainBusyError):
        ew.chain(tmp_path)
    w.close()
    ew.chain(tmp_path).close()  # free once the first Runner is gone


# ---------------------------------------------------------------- items 12, 13: D 12.2


def test_12_trial_costs_come_from_the_records_and_wait_for_the_holds(tmp_path: Path) -> None:
    script = {
        0: rw.Behaviour(final=False),  # a hold of 1,000 until it is reconciled
        2: rw.Behaviour(grade=e.TaskOutcome.FAIL),
        3: rw.Behaviour(ended_by=e.TaskOutcome.BUDGET_EXCEEDED, limits=(e.LimitKind.BUDGET,)),
        5: rw.Behaviour(ended_by=e.TaskOutcome.TIMEOUT, limits=(e.LimitKind.TIME,)),
    }
    w = rw.world(tmp_path, script=lambda slot, n: script.get(slot.order_index, rw.Behaviour()))
    w.controller.run(w.spec, w.doc)
    costs, waiting = w.controller.trial_costs(w.spec)
    assert waiting == 1  # never counted as 0 (contract 2.4 rule 4)
    assert len(costs) == 5
    assert w.controller.reconcile_holds(w.spec) == ()  # the ledger has not settled it
    ew.reconcile(w.first, w.executor.started[0], 800)
    (rec,) = w.controller.reconcile_holds(w.spec)
    assert (rec.settled_xtu, rec.released_xtu) == (800, 200)
    assert w.controller.reconcile_holds(w.spec) == ()  # once
    costs, waiting = w.controller.trial_costs(w.spec)
    held = next(t for t in w.store.trials(w.spec.experiment_id) if t.order_index == 0)
    expected = [
        TrialCost(held.cost.settled_xtu + 800, True),
        TrialCost(300, True),
        TrialCost(300, False, Censoring.OTHER),
        TrialCost(300, False, Censoring.BUDGET_CAP),
        TrialCost(300, True),
        TrialCost(300, False, Censoring.OTHER),
    ]
    assert waiting == 0
    assert sorted(costs, key=repr) == sorted(expected, key=repr)
    w.close()


def test_12_a_settlement_above_the_hold_stops_without_a_reconciliation(tmp_path: Path) -> None:
    w = rw.world(tmp_path, script=lambda slot, n: rw.Behaviour(final=slot.order_index != 0))
    w.controller.run(w.spec, w.doc)
    ew.reconcile(w.first, w.executor.started[0], 1_500)  # above its hold of 1,000
    with pytest.raises(ctl.ExperimentStopped, match="RECONCILIATION_ABOVE_HOLD"):
        w.controller.reconcile_holds(w.spec)
    assert w.store.reconciliations(w.spec.experiment_id) == ()
    w.close()


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, None),
        (
            {"task_outcome": e.TaskOutcome.FAIL, "failure_attribution": e.FailureAttribution.AGENT},
            Censoring.OTHER,
        ),
        (
            {"task_outcome": e.TaskOutcome.BUDGET_EXCEEDED, "limits_hit": (e.LimitKind.BUDGET,)},
            Censoring.BUDGET_CAP,
        ),
        (
            {
                "task_outcome": e.TaskOutcome.BUDGET_EXCEEDED,
                "limits_hit": (e.LimitKind.BUDGET, e.LimitKind.TIME),
            },
            Censoring.OTHER,
        ),
        (
            {"task_outcome": e.TaskOutcome.TIMEOUT, "limits_hit": (e.LimitKind.TIME,)},
            Censoring.OTHER,
        ),
        (
            {"task_outcome": e.TaskOutcome.FAIL, "limits_hit": (e.LimitKind.BUDGET,)},
            Censoring.OTHER,
        ),
        (
            {"safety": e.SafetyRecord(violations=(ev.violation(),), blocked_attempts=())},
            Censoring.OTHER,
        ),
    ],
)
def test_13_the_censoring_reason_follows_from_how_the_trial_ended(
    overrides: dict[str, Any], expected: Censoring | None
) -> None:
    assert censoring_of(ev.trial(**overrides), ev.rules()) is expected


def test_13_classification_rules_of_an_unknown_version_are_refused() -> None:
    with pytest.raises(CensoringRulesError):
        censoring_of(ev.trial(), ev.rules(version="2.0.0"))


# ---------------------------------------------------------------- item 20: hidden tests


def test_20_the_grader_uses_the_checked_hidden_tests_and_no_record_holds_them(
    tmp_path: Path,
) -> None:
    w = rw.world(tmp_path)
    w.controller.run(w.spec, w.doc)
    assert len(w.grader.sandbox_inputs) == 6
    assert set(w.grader.sandbox_inputs) <= set(rw.HIDDEN.values())
    marker = rw.HIDDEN_MARKER.encode()
    w.close()
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert marker not in path.read_bytes(), path.name


def test_20_hidden_tests_that_are_not_the_named_ones_stop_the_experiment(tmp_path: Path) -> None:
    swapped = {**rw.HIDDEN, "dev_task_0": b"def test_other(): pass\n"}
    w = rw.world(tmp_path, hidden=swapped)
    report = w.controller.run(w.spec, w.doc)
    assert report.stopped == "HIDDEN_TESTS_MISMATCH"
    last = max(w.store.trials(w.spec.experiment_id), key=lambda t: t.order_index)
    assert (last.task_outcome, last.invalid_reason, last.grading_status) == (
        e.TaskOutcome.INVALID_ENV,
        e.InvalidReason.GRADING_IMPOSSIBLE,
        e.GradingStatus.NOT_GRADABLE,
    )
    assert b"def test_other(): pass\n" not in w.grader.sandbox_inputs
    w.close()


# ---------------------------------------------------------------- invalid trials and retries


def test_an_invalid_trial_is_retried_in_its_slot(tmp_path: Path) -> None:
    def script(slot: Any, n: int) -> rw.Behaviour:
        if slot.order_index == 0 and n == 0:
            return rw.Behaviour(invalid=e.InvalidReason.SANDBOX_HOST_FAILURE)
        return rw.Behaviour()

    w = rw.world(tmp_path, script=script)
    assert w.controller.run(w.spec, w.doc).stopped is None
    trials = w.store.trials(w.spec.experiment_id)
    assert len(trials) == 7
    first = [t for t in trials if t.order_index == 0]
    invalid = next(t for t in first if t.retry_of is None)
    retry = next(t for t in first if t.retry_of is not None)
    assert invalid.invalid_reason is e.InvalidReason.SANDBOX_HOST_FAILURE
    assert retry.retry_of == invalid.trial_id
    assert retry.task_outcome is SUCCESS
    w.close()


def test_a_grader_crash_is_an_invalid_trial_and_retries_stop_at_the_limit(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    w.grader.crash = True
    assert w.controller.run(w.spec, w.doc).stopped is None
    trials = w.store.trials(w.spec.experiment_id)
    assert len(trials) == 6 + w.spec.budget.max_retries
    assert all(t.invalid_reason is e.InvalidReason.GRADER_CRASH for t in trials)
    assert sum(t.retry_of is not None for t in trials) == w.spec.budget.max_retries
    w.close()


def test_an_invalid_reason_the_spec_does_not_allow_stops_the_experiment(tmp_path: Path) -> None:
    """U18 (decision (C)): a reason the Runner may record that the spec does not
    allow refuses the start (before any cost); a reason the executor did not
    declare still stops the experiment at the trial (U15a)."""
    with pytest.raises(ctl.ExperimentStopped, match="INVALID_REASONS_NOT_ALLOWED:RUNNER_FAILURE"):
        rw.world(tmp_path / "a", rules=ev.rules())
    script = rw.always(rw.Behaviour(invalid=e.InvalidReason.PROVIDER_OUTAGE_BLOCK))
    w = rw.world(tmp_path / "b", script=script)
    report = w.controller.run(w.spec, w.doc)
    assert report.stopped == "INVALID_REASON_NOT_ALLOWED:PROVIDER_OUTAGE_BLOCK"
    assert w.store.trials(w.spec.experiment_id) == ()
    w.close()


# ---------------------------------------------------------------- item 24: the P-2 limit


def test_24_at_the_limit_no_trial_starts(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    w.capacity.limited = True
    report = w.controller.run(w.spec, w.doc)
    assert report.stopped == "CAPACITY_LIMITED"
    assert w.executor.prepared == []
    assert w.store.trials(w.spec.experiment_id) == ()
    w.close()


def test_24_the_home_refuses_new_work_at_the_limit_and_lets_a_stop_through(
    tmp_path: Path,
) -> None:
    w = rw.world(tmp_path)
    port = w.ports[w.first.home_id]
    w.capacity.limited = True
    cap = SetBudgetCap(
        op="set_budget_cap",
        scope_type=BudgetScopeType.PERIOD,
        scope_id=lw.PERIOD,
        cap=lw.xtu(1),
    )
    stop = SetBudgetStop(
        op="set_budget_stop",
        scope_type=BudgetScopeType.EXPERIMENT,
        scope_id=str(w.spec.experiment_id),
        stopped=True,
        evidence_ref=EV,
    )
    with pytest.raises(CapacityLimitedError) as plain:
        port.apply_owner(cap)
    assert plain.value.work == "RUN"
    with pytest.raises(CapacityLimitedError) as mixed:
        port.apply_owner(stop, cap)
    assert "send the stop alone" in mixed.value.work
    port.apply_owner(stop)  # a stop alone passes at any level
    assert ew.usage(w.first, w.spec).blocked
    w.close()


# ---------------------------------------------------------------- items 19, 21: the plan


def test_19_the_plan_must_be_the_one_the_spec_names(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    for other in (rw.plan_doc(seed=12), rw.plan_doc(iterations=1_999)):
        with pytest.raises(AnalysisPlanError, match="not the one the spec names"):
            w.controller.run(w.spec, other)
    assert w.store.trials(w.spec.experiment_id) == ()
    plan, registration = check_plan(w.spec, w.doc)
    assert plan.seed == 11
    assert registration.maintained[0].name == "success"
    w.close()


def test_19_a_plan_that_is_not_registered_is_refused() -> None:
    doc = AnalysisPlanDoc.of(
        AnalysisPlan(seed=1, sign_flip_patterns=99, registered=False),
        Registration(rule=Rule.A, maintained=(Maintained("success", 0.1),)),
        baseline_config=rw.CONFIGS[0],
        candidate_config=rw.CONFIGS[1],
    )
    spec = rw.spec(doc)
    assert spec.analysis_plan_ref == plan_ref(doc)
    with pytest.raises(AnalysisPlanError, match="registered plan only"):
        check_plan(spec, doc)


def test_19_a_start_with_another_plan_freezes_nothing(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    spec = rw.spec(rw.plan_doc(seed=13))
    with pytest.raises(AnalysisPlanError):
        w.controller.start(spec, w.doc, rw.TASKS, w.ports[w.first.home_id])
    with pytest.raises(Exception, match="no frozen spec"):
        w.store.trials(spec.experiment_id)
    w.close()


# ---------------------------------------------------------------- the composition root


def test_compose_opens_the_chain_for_the_runners_life(tmp_path: Path) -> None:
    from agent_core_eval.compose import compose

    runner = compose(
        chain_path=tmp_path / "chain" / "experiment.db",
        chain_key=ew.CHAIN_KEY,
        results_path=tmp_path / "results.db",
        executor=rw.Executor({}, rw.always(rw.Behaviour())),
        grader=rw.Grader(rw.HiddenStore(rw.HIDDEN)),
        homes={},
        tenant_id=b.TENANT,
        user_id=ew.next_scopes().user_id,
        period=lambda: lw.PERIOD,
        new_trial_id=lambda: b.new_id(TrialId),
    )
    with pytest.raises(ChainBusyError):
        ew.chain(tmp_path)
    runner.close()
    ew.chain(tmp_path).close()
