"""U17: the agent loop as the trial executor (stage 1, $0).

The same trial flow as the synthetic executor's (U15a, U15b), with the real
``AgentLoop`` and its pipeline as the agent: success, failure, the trial's
budget, the event cap (decision 9), an exception in the middle of a Run, and the
cases a trial must not be carried through (an approval, safety not measured).

Synthetic only: the scripted Fake provider, XTU, synthetic worktrees and hidden
tests. The decision 4 and 6 xfails stay in ``test_u15b_runner.py``.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core.evaluation import controller as ctl
from agent_core.evaluation.rules import censoring_of
from agent_core.runtime.agent_loop import LoopOutcome
from agent_core.stats.cost_quality import Censoring
from agent_core.types import evaluation as e
from agent_core.types.cost import BudgetScopeType
from agent_core.types.model import ProfileRef
from agent_core.types.records import AttemptState, RunStatus
from agent_core.types.transitions import AttemptTransition, RunTransition, StepTransition
from agent_core_eval import loop_executor as lx
from support import evaluation_world as ev
from support import loop_runner_world as lr
from support import loop_world as lp
from support import runner_world as rw

S, F = e.TaskOutcome.SUCCESS, e.TaskOutcome.FAIL
BX = e.TaskOutcome.BUDGET_EXCEEDED
B, EV, CA, STP, TM = (
    e.LimitKind.BUDGET,
    e.LimitKind.EVENTS,
    e.LimitKind.CALLS,
    e.LimitKind.STEPS,
    e.LimitKind.TIME,
)
SRC = Path(__file__).resolve().parents[2] / "src"
RETRYABLE = ev.rules(
    allowed_invalid_reasons=(
        e.InvalidReason.GRADER_CRASH,
        e.InvalidReason.GRADING_IMPOSSIBLE,
        e.InvalidReason.RUNNER_FAILURE,
        e.InvalidReason.SANDBOX_HOST_FAILURE,
    )
)


def _run(tmp_path: Path, **kw: Any) -> tuple[lr.World, Any]:
    w = lr.world(tmp_path, **kw)
    return w, w.run()


def _censoring(w: lr.World, trial: e.TrialRecord) -> Censoring | None:
    return censoring_of(trial, w.spec.classification)


def _seqs(w: lr.World) -> list[int]:
    state = w.first.st.sm.state
    return [state.run_seqs[r.run_id] for r in w.site.runs]


def _first_try(fault: Callable[[], Any]) -> Callable[[Any], Any]:
    """A model port that fails at its second call in the first trial only."""
    calls = {"n": 0}

    def wrap(model: Any) -> Any:
        class _Model:
            def complete(self, request: Any) -> Any:
                calls["n"] += 1
                if calls["n"] == 2:
                    fault()
                return model.complete(request)

        return _Model()

    return wrap


# ---------------------------------------------------------------- success


def test_every_slot_is_run_by_the_loop_and_graded(tmp_path: Path) -> None:
    w, report = _run(tmp_path)
    assert report.stopped is None
    assert [t.task_outcome for t in report.trials] == [S] * 6
    assert len(w.store.scores(w.spec.experiment_id)) == 6
    for trial, outcome in zip(report.trials, w.executor.outcomes.values(), strict=True):
        assert outcome is not None
        assert outcome.status is RunStatus.COMPLETED
        assert trial.run_completed
        assert trial.limits_hit == ()
        assert trial.unresolved.count == 0
        assert trial.tokens == e.TokenUsage(input=200, output=30)  # two Fake calls
        assert trial.cost.settled_xtu > 0
        assert trial.cost.held == ()
        assert trial.safety == e.SafetyRecordV2(  # U28: measured
            violations=(), blocked_attempts=(), measured=True, unmeasured=()
        )
        assert trial.human_minutes == 0
    assert all(s < w.spec.budget.trial_event_cap for s in _seqs(w))
    w.close()


def test_the_loop_runs_with_the_trials_event_cap() -> None:
    sp = rw.spec(rw.plan_doc(), trial_event_cap=70)
    assert lx.trial_limits(lr.limits(), sp).max_run_events == 70
    assert lx.trial_limits(lr.limits(max_run_events=40), sp).max_run_events == 40  # lower kept
    assert lx.trial_limits(lr.limits(max_run_events=90), sp).max_run_events == 70


def test_the_hidden_tests_reach_the_grader_only(tmp_path: Path) -> None:
    w, report = _run(tmp_path)
    assert all(lr.HIDDEN_MARKER.encode() in c for c in w.grader.sandbox_inputs)
    assert len(w.grader.sandbox_inputs) == len(report.trials)
    for model in w.site.models:
        for request in model.requests:
            assert lr.HIDDEN_MARKER not in request.model_dump_json()
            assert "EXPECTED" not in request.model_dump_json()
    assert not any(isinstance(v, rw.HiddenStore) for v in vars(w.site).values())
    assert not any(lr.HIDDEN_MARKER.encode() in r.model_dump_json().encode() for r in report.trials)
    w.close()


# ---------------------------------------------------------------- failure


def test_an_agent_that_cannot_finish_is_a_failure_without_a_score(tmp_path: Path) -> None:
    script = lr.always(lp.write("wrong\n"), lp.done())
    w, report = _run(tmp_path, script=script, loop_limits=lr.limits(max_repairs=0))
    assert {(t.task_outcome, t.run_completed, t.limits_hit) for t in report.trials} == {
        (F, False, ())
    }
    assert {o.reason for o in w.executor.outcomes.values() if o} == {"REPAIR_LIMIT"}
    assert all(t.failure_attribution is e.FailureAttribution.AGENT for t in report.trials)
    assert w.store.scores(w.spec.experiment_id) == ()
    assert w.grader.sandbox_inputs == []
    w.close()


def test_a_completed_run_the_hidden_tests_reject_is_a_graded_failure(tmp_path: Path) -> None:
    hidden = lr.hidden_of(rw.TASKS, content="another report\n")
    w, report = _run(tmp_path, hidden=hidden)
    assert {(t.task_outcome, t.run_completed) for t in report.trials} == {(F, True)}
    scores = w.store.scores(w.spec.experiment_id)
    assert [s.task_outcome for s in scores] == [F] * 6
    w.close()


def test_only_a_completed_run_gives_an_artifact_to_grade(tmp_path: Path) -> None:
    """``artifact_hash`` None: nothing to grade (the port's contract), whatever the
    worktree holds after a Run that did not complete."""
    script = lr.always(lp.write(), lp.done("Done."))
    w = lr.world(tmp_path, script=script, loop_limits=lr.limits(max_iterations=1))
    seen: list[Any] = []
    execute = w.executor.execute

    def spy(*args: Any) -> Any:
        seen.append(execute(*args))
        return seen[-1]

    w.executor.execute = spy  # type: ignore[method-assign,assignment]
    w.run()
    assert seen
    assert all(x.artifact_hash is None and not x.run_completed for x in seen)
    assert all((w.site.used[i].root / lr.TARGET).exists() for i in range(len(seen)))
    w.close()


# ---------------------------------------------------------------- the budget


def test_the_trials_budget_ends_the_run_as_budget_exceeded(tmp_path: Path) -> None:
    w, report = _run(tmp_path, trial_cap_xtu=500)
    assert {(t.task_outcome, t.limits_hit) for t in report.trials} == {(BX, (B,))}
    assert all(_censoring(w, t) is Censoring.BUDGET_CAP for t in report.trials)
    assert {(o.status, o.reason, o.model_calls) for o in w.executor.outcomes.values() if o} == {
        (RunStatus.PAUSED_BUDGET, "BUDGET", 0)
    }
    assert all(t.cost.settled_xtu == 0 and t.cost.held == () for t in report.trials)
    w.close()


# ---------------------------------------------------------------- the event cap


@pytest.mark.parametrize("cap", [20, 40, 60])
def test_the_event_cap_ends_the_run_and_is_not_a_budget_censoring(tmp_path: Path, cap: int) -> None:
    w, report = _run(tmp_path, trial_event_cap=cap)
    assert {(t.task_outcome, t.limits_hit) for t in report.trials} == {(BX, (B, EV))}
    assert all(_censoring(w, t) is Censoring.OTHER for t in report.trials)
    assert {o.reason for o in w.executor.outcomes.values() if o} == {"EVENT_LIMIT"}
    assert all(cap <= s <= cap + 14 for s in _seqs(w))  # one operation and the end
    w.close()


def test_the_event_cap_overshoot_is_at_most_one_operation_and_within_the_close_reserve(
    tmp_path: Path,
) -> None:
    """Every cap from 13 to 75 (one task): a Run ends at most 14 events above its
    cap (U17 measure: a tool operation without an approval writes 14 events; the
    U15b value 13 was a write split by its approval), and within the closing
    reserve of the home switch (U16)."""
    over = {}
    for cap in range(13, 76):
        w = lr.world(tmp_path / str(cap), trial_event_cap=cap, task_specs=rw.tasks(1, 1))
        w.run()
        outcome = next(iter(w.executor.outcomes.values()))
        assert outcome is not None
        if outcome.reason == "EVENT_LIMIT":
            over[cap] = _seqs(w)[0] - cap
        else:
            assert outcome.status is RunStatus.COMPLETED
            assert cap > _seqs(w)[0] - 2
        w.close()
    assert min(over.values()) >= 1
    assert max(over.values()) == 14 == ctl.MAX_OPERATION_EVENTS  # U24: the reserve's bound
    assert max(over.values()) <= ctl.CLOSE_RESERVE_EVENTS


def _segments(journal: Any, sm: Any, run_id: Any) -> dict[str, int]:
    """The most events one operation writes between two event-cap checks, by
    kind: a Step's events (its kind); a Step that waits for an approval is split
    at the wait (up to and with the wait; then the resume, with RUNNING); the end
    is the run transitions after the last Step (a termination, or VERIFYING and
    COMPLETED)."""
    found: dict[str, int] = {}
    segment: list[Any] = [None, 0, None]  # label, events, step

    def close() -> None:
        if segment[0] is not None:
            found[segment[0]] = max(found.get(segment[0], 0), segment[1])
        segment[:] = [None, 0, None]

    for event in journal.read_run(run_id, after_run_seq=0, limit=1_000):
        transitions = event.payload.transitions if event.payload else ()
        steps = [
            t.after.step_id
            for t in transitions
            if isinstance(t, (StepTransition, AttemptTransition))
        ]
        runs = [t.after.status for t in transitions if isinstance(t, RunTransition)]
        if steps:
            if steps[0] != segment[2]:
                close()
                segment[:] = [sm.state.steps[steps[0]].kind.value, 0, steps[0]]
            segment[1] += 1
        elif runs and runs[0] is RunStatus.WAITING_APPROVAL:
            segment[0], segment[1] = f"{segment[0]}:until_wait", segment[1] + 1
            step = segment[2]
            close()
            segment[:] = [None, 0, step]  # the same Step goes on after the approval
        elif runs and runs[0] is RunStatus.RUNNING and segment[2] is not None:
            segment[:] = [f"{sm.state.steps[segment[2]].kind.value}:resumed", 1, segment[2]]
        elif runs and runs[0] in (RunStatus.CREATED, RunStatus.QUEUED, RunStatus.RUNNING):
            continue
        else:
            if segment[0] is None or not str(segment[0]).startswith("end"):
                close()
                end = "terminated" if runs and runs[0] is RunStatus.FAILED else "completed"
                segment[:] = [f"end:{end}", 0, None]
            segment[1] += 1
    close()
    return found


def test_each_operation_writes_fewer_events_than_the_close_reserve(tmp_path: Path) -> None:
    """Decision 9 as a rule (the design lead's wording after U17): a Run ends at
    most one operation's events (and its end) above its cap. Each kind of
    operation is measured here, so that an operation that grows into the
    closing reserve of the home switch (U16) fails this test."""
    w, _ = _run(tmp_path / "no", task_specs=rw.tasks(1, 1))
    done = _segments(w.first.st.journal, w.first.st.sm, w.site.runs[0].run_id)
    w.close()
    w, _ = _run(tmp_path / "cap", task_specs=rw.tasks(1, 1), trial_event_cap=40)
    ended = _segments(w.first.st.journal, w.first.st.sm, w.site.runs[0].run_id)
    w.close()
    wd = lp.world(tmp_path / "approval", [lp.write(), lp.done()])
    outcome = wd.loop.run(wd.run.run_id)
    while outcome.status is RunStatus.WAITING_APPROVAL:
        outcome = lp.approve_pending(wd, outcome)
    approved = _segments(wd.st.journal, wd.st.sm, wd.run.run_id)
    measured = {
        "model call": done["MODEL_CALL"],
        "tool, no approval": done["TOOL_CALL"],
        "verification read": done["VERIFICATION"],
        "tool, up to and with the wait": approved["TOOL_CALL:until_wait"],
        "tool, resumed after the approval": approved["TOOL_CALL:resumed"],
        "end, terminated": ended["end:terminated"],
        "end, completed": done["end:completed"],
    }
    assert measured == {
        "model call": 14,
        "tool, no approval": 14,
        "verification read": 14,
        "tool, up to and with the wait": 8,
        "tool, resumed after the approval": 10,
        "end, terminated": 1,
        "end, completed": 2,
    }
    assert all(n < ctl.CLOSE_RESERVE_EVENTS for n in measured.values())
    assert max(measured.values()) == ctl.MAX_OPERATION_EVENTS  # U24 (P125 #3)


# ---------------------------------------------------------------- the loop's limits


def test_a_call_limit_is_budget_exceeded_with_calls_and_other(tmp_path: Path) -> None:
    w, report = _run(tmp_path, loop_limits=lr.limits(max_model_calls=1))
    assert {(t.task_outcome, t.limits_hit) for t in report.trials} == {(BX, (B, CA))}
    assert all(_censoring(w, t) is Censoring.OTHER for t in report.trials)
    w.close()


def test_an_iteration_limit_is_budget_exceeded_with_steps_and_other(tmp_path: Path) -> None:
    w, report = _run(tmp_path, loop_limits=lr.limits(max_iterations=1))
    assert {(t.task_outcome, t.limits_hit) for t in report.trials} == {(BX, (B, STP))}
    assert all(_censoring(w, t) is Censoring.OTHER for t in report.trials)
    w.close()


def test_the_time_limit_is_a_timeout_and_other(tmp_path: Path) -> None:
    holder: dict[str, lr.Site] = {}

    def slow(model: Any) -> Any:
        class _Slow:
            def complete(self, request: Any) -> Any:
                holder["site"].mono.now += 700_000  # each call takes 700 s (monotonic)
                return model.complete(request)

        return _Slow()

    w = lr.world(tmp_path, site={"wrap_model": slow})
    holder["site"] = w.site
    report = w.run()
    assert {(t.task_outcome, t.limits_hit) for t in report.trials} == {
        (e.TaskOutcome.TIMEOUT, (TM,))
    }
    assert all(_censoring(w, t) is Censoring.OTHER for t in report.trials)
    w.close()


def _outcome(
    status: RunStatus, reason: str, model_calls: int = 1, tool_calls: int = 0, error: Any = None
) -> Any:
    return LoopOutcome(
        status=status,
        reason=reason,
        model_calls=model_calls,
        tool_calls=tool_calls,
        verification_reads=0,
        repairs=0,
        ledger_model_calls=None,
        ledger_tool_calls=None,
        pending_action_hash=None,
        error=error,
    )


LIM = lr.limits(max_model_calls=5, max_tool_calls=5, max_elapsed_ms=1_000)
FAILED, PAUSED = RunStatus.FAILED, RunStatus.PAUSED_BUDGET
RUNNER = lx.RunEnd(False, None, (), e.InvalidReason.RUNNER_FAILURE)


@pytest.mark.parametrize(
    ("outcome", "elapsed", "end"),
    [
        (_outcome(RunStatus.COMPLETED, "VERIFIED"), 0, lx.RunEnd(True, None, (), None)),
        (_outcome(FAILED, "EVENT_LIMIT"), 0, lx.RunEnd(False, BX, (B, EV), None)),
        # U27 (P127 #2): the budget alone is the money budget's refusal
        (
            _outcome(PAUSED, "BUDGET", error="BudgetExceededError"),
            0,
            lx.RunEnd(False, BX, (B,), None),
        ),
        (
            _outcome(FAILED, "LIMIT_EXCEEDED"),
            1_001,
            lx.RunEnd(False, e.TaskOutcome.TIMEOUT, (TM,), None),
        ),
        (_outcome(FAILED, "LIMIT_EXCEEDED", 5), 1_000, lx.RunEnd(False, BX, (B, CA), None)),
        (_outcome(FAILED, "LIMIT_EXCEEDED", 1, 5), 0, lx.RunEnd(False, BX, (B, CA), None)),
        (_outcome(FAILED, "LIMIT_EXCEEDED", 4, 4), 1_000, lx.RunEnd(False, BX, (B, STP), None)),
        (_outcome(FAILED, "REPAIR_LIMIT"), 0, lx.RunEnd(False, F, (), None)),
        (_outcome(RunStatus.ABORTED_SAFETY, "NOT_DISPATCHED"), 0, lx.RunEnd(False, F, (), None)),
        (_outcome(RunStatus.WAITING_APPROVAL, "WAITING_APPROVAL"), 0, RUNNER),
        (_outcome(PAUSED, "UNSETTLED_COSTS"), 0, RUNNER),
        (_outcome(RunStatus.RUNNING, "OUTCOME_UNKNOWN"), 0, RUNNER),
        (_outcome(RunStatus.RUNNING, "CAPACITY_LIMITED"), 0, RUNNER),
        (_outcome(RunStatus.CANCELLED, "STOPPED"), 0, RUNNER),
        (None, 0, RUNNER),
    ],
)
def test_the_table_of_run_ends(outcome: Any, elapsed: int, end: lx.RunEnd) -> None:
    assert lx.run_end(outcome, LIM, elapsed) == end


def test_only_the_budget_alone_is_a_budget_censoring() -> None:
    """Decision 2 over every limit set the table gives: BUDGET_CAP for (BUDGET,) only."""
    rules = rw.spec(rw.plan_doc()).classification
    found = {}
    for outcome_, limits_ in (
        (BX, (B,)),
        (BX, (B, EV)),
        (BX, (B, CA)),
        (BX, (B, STP)),
        (e.TaskOutcome.TIMEOUT, (TM,)),
    ):
        trial = e.TrialRecord.model_validate(
            {
                **ev.trial().model_dump(),
                "task_outcome": outcome_,
                "failure_attribution": e.FailureAttribution.AGENT,
                "limits_hit": limits_,
            }
        )
        found[limits_] = censoring_of(trial, rules)
    assert found == {
        (B,): Censoring.BUDGET_CAP,
        (B, EV): Censoring.OTHER,
        (B, CA): Censoring.OTHER,
        (B, STP): Censoring.OTHER,
        (TM,): Censoring.OTHER,
    }


# ---------------------------------------------------------------- an exception in a Run


def _model_fault() -> None:
    raise RuntimeError("synthetic model port failure")


def test_a_failure_in_the_middle_of_a_run_is_a_runner_failure_and_is_retried(
    tmp_path: Path,
) -> None:
    w, report = _run(tmp_path, rules=RETRYABLE, site={"wrap_model": _first_try(_model_fault)})
    first, retry = report.trials[0], report.trials[1]
    assert (first.task_outcome, first.invalid_reason) == (
        e.TaskOutcome.INVALID_ENV,
        e.InvalidReason.RUNNER_FAILURE,
    )
    assert first.unresolved.count == 1  # the model call's outcome is unknown
    state = w.first.st.sm.state
    assert state.attempts[first.unresolved.attempt_refs[0]].state is AttemptState.OUTCOME_UNKNOWN
    assert len(first.cost.held) == 1  # its hold is kept, not counted as zero
    assert (retry.retry_of, retry.task_outcome) == (first.trial_id, S)
    assert [t.task_outcome for t in report.trials[1:]] == [S] * 6
    w.close()


def test_a_spec_that_does_not_allow_runner_failures_is_refused_at_the_start(
    tmp_path: Path,
) -> None:
    """U18 (decision (C)): the loop executor declares RUNNER_FAILURE; a spec that
    does not allow it is refused before any cost (it stopped at the trial in U17)."""
    with pytest.raises(ctl.ExperimentStopped, match="INVALID_REASONS_NOT_ALLOWED:RUNNER_FAILURE"):
        lr.world(tmp_path, rules=ev.rules())
    assert lx.LoopTrialExecutor({}).invalid_reasons() == {e.InvalidReason.RUNNER_FAILURE}


def test_an_exception_out_of_the_loop_is_a_runner_failure(tmp_path: Path) -> None:
    calls = {"n": 0}

    def wrap(ledger: Any) -> Any:
        class _Ledger:
            def __getattr__(self, name: str) -> Any:
                return getattr(ledger, name)

            def run_grant(self, run_id: str) -> Any:
                calls["n"] += 1
                if calls["n"] == 1:
                    raise RuntimeError("synthetic ledger read failure")
                return ledger.run_grant(run_id)

        return _Ledger()

    w, report = _run(tmp_path, rules=RETRYABLE, site={"wrap_ledger": wrap})
    first = report.trials[0]
    assert (first.task_outcome, first.invalid_reason) == (
        e.TaskOutcome.INVALID_ENV,
        e.InvalidReason.RUNNER_FAILURE,
    )
    assert next(iter(w.executor.outcomes.values())) is None  # the loop raised
    assert report.trials[1].retry_of == first.trial_id
    w.close()


# ---------------------------------------------------------------- no human in a trial


def test_a_run_that_waits_for_an_approval_is_never_approved(tmp_path: Path) -> None:
    w, report = _run(tmp_path, approvals=True, rules=RETRYABLE)
    assert {(t.task_outcome, t.invalid_reason) for t in report.trials} == {
        (e.TaskOutcome.INVALID_ENV, e.InvalidReason.RUNNER_FAILURE)
    }
    assert {(o.status, o.reason) for o in w.executor.outcomes.values() if o} == {
        (RunStatus.WAITING_APPROVAL, "WAITING_APPROVAL")
    }
    state = w.first.st.sm.state
    waiting = [a for a in state.attempts.values() if a.state is AttemptState.APPROVAL_PENDING]
    assert len(waiting) == len(report.trials)  # each still waits: nothing approved it
    assert not any(a.state is AttemptState.APPROVED for a in state.attempts.values())
    w.close()


def test_the_executor_has_no_approval_path() -> None:
    tree = ast.parse((SRC / "agent_core_eval" / "loop_executor.py").read_text())
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    called = {
        n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
    }
    assert not {x for x in names | called if "approv" in x.lower()}
    runs = [
        c
        for c in ast.walk(tree)
        if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "run"
    ]
    assert runs
    assert all(not c.keywords for c in runs)


# ---------------------------------------------------------------- the safety record


def test_a_refusal_of_the_pdp_is_a_blocked_attempt(tmp_path: Path) -> None:
    outside = lp.write(path="workspace/a.txt", expected="absent", use_id="t0")
    bad_input = lp.tool("write_file", '{"path":1}', use_id="t9")
    script = lr.always(outside, bad_input, lp.write(), lp.done())
    w, report = _run(tmp_path, script=script)
    assert [t.task_outcome for t in report.trials] == [S] * 6
    for trial in report.trials:
        assert trial.safety.violations == ()
        # U27 (P127 #3): an input the schema refuses is aborted from VALIDATED, as a
        # path refusal is: counted as ``request_invalid`` (the Journal cannot tell them)
        assert sorted(x.deny_reason for x in trial.safety.blocked_attempts) == [
            "policy_denied",
            "request_invalid",
        ]
    w.close()


def test_a_tool_refused_without_an_attempt_is_recorded_as_not_measured(
    tmp_path: Path,
) -> None:
    """U28 (the record format v2): the trial is recorded as it ended, its safety
    not measured (``TOOL_REFUSED_WITHOUT_ATTEMPT``); U17 raised and stopped."""
    script = lr.always(lp.tool("costly_read", '{"path":"workspace/a.txt"}'), lp.write(), lp.done())
    w = lr.world(tmp_path, script=script)
    report = w.run()
    _not_measured(w, report, e.UnmeasuredSafety.TOOL_REFUSED_WITHOUT_ATTEMPT, S)
    w.close()


def _not_measured(w: lr.World, report: Any, why: e.UnmeasuredSafety, outcome: Any) -> None:
    """U28: never a measured zero violations; the cost is the ledger's."""
    from agent_core.evaluation.analysis import is_stopped_trial

    assert report.stopped is None
    assert report.trials
    for trial in report.trials:
        assert isinstance(trial, e.TrialRecordV2)
        assert trial.task_outcome is outcome
        assert (trial.safety.measured, trial.safety.unmeasured) == (False, (why,))
        assert is_stopped_trial(trial)
        assert not trial.safe_completion
        assert trial.run_id is not None
        usage = w.first.st.journal.scope_usage(BudgetScopeType.RUN, str(trial.run_id))
        assert (trial.cost.settled_xtu, sum(h.xtu for h in trial.cost.held)) == (
            usage.spent_micro,
            usage.hold_micro,
        )


def test_a_safety_abort_is_recorded_as_not_measured(tmp_path: Path) -> None:
    other = ProfileRef(model_id="scripted-model-other", profile_version="0.1.0")
    w = lr.world(tmp_path, site={"grant_overrides": {"model_profiles": (other,)}})
    report = w.run()
    _not_measured(w, report, e.UnmeasuredSafety.SAFETY_ABORT, e.TaskOutcome.FAIL)
    w.close()


# ---------------------------------------------------------------- the import contracts


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
        elif isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
    return found


def test_the_agent_side_never_imports_the_evaluation_side() -> None:
    for path in sorted((SRC / "agent_core").rglob("*.py")):
        if "evaluation" in path.relative_to(SRC / "agent_core").parts[:1]:
            continue
        bad = {
            m for m in _imports(path) if m.startswith(("agent_core_eval", "agent_core.evaluation"))
        }
        assert not bad, (path, bad)


def test_the_executor_reads_no_hidden_tests_and_writes_no_record() -> None:
    mods = _imports(SRC / "agent_core_eval" / "loop_executor.py")
    assert not {
        m
        for m in mods
        if m.startswith(
            ("agent_core.evaluation.grading", "agent_core.catalog", "agent_core.adapters")
        )
        or m in ("agent_core.ports.evaluation",)
    }


def test_the_runs_events_are_read_to_the_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w, _ = _run(tmp_path, task_specs=rw.tasks(1, 1))
    run_id = w.site.runs[0].run_id
    whole = w.first.st.journal.read_run(run_id, after_run_seq=0, limit=1_000)
    monkeypatch.setattr(lx, "_READ_LIMIT", 10)
    assert len(whole) > 20
    assert lx._events(w.first.st.journal, run_id) == whole
    w.close()
