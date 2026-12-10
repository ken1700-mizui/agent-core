"""U19: the event cap holds on the resume after an approval too (U13 decision
9; P124 #2; the design lead's decision after U17's table of operations).

``AgentLoop._resume_tool`` checked the stop, the costs, the time and the calls
before the approved action ran, but not the Run's events: an approved write ran
after the cap and the Run ended 18 events above it. Now the resume checks the
cap like every other path; without ``max_run_events`` (Phase 1's interactive
Runs) nothing changes.

Synthetic only (the scripted Fake provider, a synthetic tree).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.evaluation import controller as ctl
from agent_core.runtime.agent_loop import LoopLimits
from agent_core.types import evaluation as e
from agent_core.types.records import AttemptState, RunStatus
from support import loop_runner_world as lr
from support import loop_world as lp
from support import runner_world as rw


def _limits(cap: int | None) -> LoopLimits:
    return LoopLimits(
        max_repairs=3,
        max_model_calls=10,
        max_tool_calls=10,
        max_iterations=20,
        max_elapsed_ms=600_000,
        max_run_events=cap,
    )


def _until_wait(wd: lp.World) -> Any:
    outcome = wd.loop.run(wd.run.run_id)
    assert outcome.status is RunStatus.WAITING_APPROVAL
    return outcome


def _target(wd: lp.World) -> Path:
    return wd.tree.root / lp.TARGET


@pytest.mark.parametrize("cap", [21, 28, 29])
def test_an_approved_write_does_not_run_after_the_cap(tmp_path: Path, cap: int) -> None:
    """P124 #2: the Run waits for the approval at 28 events (the cap was not
    reached before the write); approved, the resume (29 with its RUNNING event)
    checks the cap: at or above it, the write does not run."""
    wd = lp.world(tmp_path, [lp.write(), lp.done()], limits=_limits(cap))
    waiting = _until_wait(wd)
    seq = wd.st.sm.state.run_seqs[wd.run.run_id]
    assert seq == 28  # the events when the Run waits (P124's scene)
    outcome = lp.approve_pending(wd, waiting)
    assert (outcome.status, outcome.reason) == (RunStatus.FAILED, "EVENT_LIMIT")
    assert not _target(wd).exists()  # the approved write did not run
    pending = [
        a for a in wd.st.sm.state.attempts.values() if a.state is AttemptState.APPROVAL_PENDING
    ]
    assert pending == []  # the waiting action was ended first
    assert wd.st.sm.state.run_seqs[wd.run.run_id] - cap <= 14  # within one operation


@pytest.mark.parametrize("cap", [30, 38])
def test_below_the_cap_the_approved_write_runs_and_the_run_ends_within_one_operation(
    tmp_path: Path, cap: int
) -> None:
    """Before U19 the same caps ended 18 events above (P124 #2, cap 38)."""
    wd = lp.world(tmp_path, [lp.write(), lp.done()], limits=_limits(cap))
    outcome = lp.approve_pending(wd, _until_wait(wd))
    assert _target(wd).exists()
    assert (outcome.status, outcome.reason) == (RunStatus.FAILED, "EVENT_LIMIT")
    assert 1 <= wd.st.sm.state.run_seqs[wd.run.run_id] - cap <= 14


def test_without_an_event_cap_the_resume_is_unchanged(tmp_path: Path) -> None:
    """Phase 1's interactive Run (no ``max_run_events``): approved, it completes
    with the same events as before U19 (82)."""
    wd = lp.world(tmp_path, [lp.write(), lp.done()], limits=_limits(None))
    outcome = lp.approve_pending(wd, _until_wait(wd))
    assert outcome.status is RunStatus.COMPLETED
    assert _target(wd).read_text() == lp.GOOD
    assert wd.st.sm.state.run_seqs[wd.run.run_id] == 82


def _drive(wd: lp.World) -> Any:
    outcome = wd.loop.run(wd.run.run_id)
    while outcome.status is RunStatus.WAITING_APPROVAL:
        outcome = lp.approve_pending(wd, outcome)
    return outcome


@pytest.mark.parametrize(("cap", "ends_at"), [(7, 21), (39, 53), (53, 67)])
def test_the_boundaries_p124_found_are_one_operation(
    tmp_path: Path, cap: int, ends_at: int
) -> None:
    """P124's boundaries (the Run's events one below the cap when an operation
    is due): 14 above it, one operation's events (U17's table)."""
    wd = lp.world(tmp_path, [lp.write(), lp.done()], limits=_limits(cap))
    _drive(wd)
    used = wd.st.sm.state.run_seqs[wd.run.run_id]
    assert (used, used - cap) == (ends_at, 14)


def test_every_cap_ends_within_one_operation_on_the_approval_path(tmp_path: Path) -> None:
    """Every cap from 3 to 82 with the write's approval: at most 14 above it
    (before U19: 18 at the caps whose wait was below them)."""
    over = {}
    for cap in range(3, 83):
        wd = lp.world(tmp_path / str(cap), [lp.write(), lp.done()], limits=_limits(cap))
        outcome = _drive(wd)
        if outcome.reason == "EVENT_LIMIT":
            over[cap] = wd.st.sm.state.run_seqs[wd.run.run_id] - cap
    assert over
    assert max(over.values()) == 14
    assert max(over.values()) == ctl.MAX_OPERATION_EVENTS  # U24 (P125 #3): the reserve's bound
    assert min(over.values()) >= 1


def test_no_approval_boundaries_in_the_trial_world(tmp_path: Path) -> None:
    """The same rule on the path without approvals (the loop executor's trials)."""
    w = lr.world(tmp_path, trial_event_cap=18, task_specs=rw.tasks(1, 1))
    w.run()
    assert w.first.st.sm.state.run_seqs[w.site.runs[0].run_id] - 18 == 14
    w.close()


def test_the_event_end_on_the_resume_comes_before_the_approval_is_used(tmp_path: Path) -> None:
    """The waiting write is ended (aborted, cancelled) before the approval is
    confirmed: it never reaches APPROVED, so nothing is dispatched (WP15-R04)."""
    wd = lp.world(tmp_path, [lp.write(), lp.done()], limits=_limits(21))
    waiting = _until_wait(wd)
    attempt = next(
        a for a in wd.st.sm.state.attempts.values() if a.state is AttemptState.APPROVAL_PENDING
    )
    lp.approve_pending(wd, waiting)
    after = wd.st.sm.state.attempts[attempt.attempt_id]
    assert after.state is AttemptState.ABORTED_BEFORE_DISPATCH
    assert after.permit_id is None  # no permit was issued for it


# ------------------------------------------------- the design lead's decision on U18


T8 = rw.tasks(8, 8)
KEYS = {t.task_ref(): int(t.task_key.rsplit("_", 1)[1]) for t in T8}


def _better(first_invalid: e.InvalidReason | None) -> Any:
    """The candidate succeeds on six more tasks; the first trial's first attempt
    is invalid with ``first_invalid`` (its tokens are counted: 10 and 5)."""

    def script(slot: Any, n: int) -> rw.Behaviour:
        if first_invalid is not None and slot.order_index == 0 and n == 0:
            return rw.Behaviour(invalid=first_invalid)
        i = KEYS[slot.task_ref]
        ok = slot.config_hash == rw.CONFIGS[1] or i in {0, 1}
        return rw.Behaviour(grade=e.TaskOutcome.SUCCESS if ok else e.TaskOutcome.FAIL)

    return script


def _decide(w: rw.World) -> e.Decision:
    w.controller.run(w.spec, w.doc)
    _, ref = w.controller.analyse(w.spec, w.doc)
    return w.controller.decide(w.spec, w.doc, ref)


def test_an_improvement_without_unmeasured_trials_is_adopted(tmp_path: Path) -> None:
    w = rw.world(tmp_path, task_specs=T8, script=_better(None))
    assert _decide(w).verdict is e.Verdict.ADOPT
    w.close()


def test_a_runner_failure_the_executor_reported_keeps_from_adopt(tmp_path: Path) -> None:
    """U28 (the record format v2): the record says whether the safety was
    measured. U29 (Q16 2-4, the design lead's decision): a trial recorded as a
    runner failure has no measured safety, whatever the executor reported (U19's
    closed side again; U28a read it as measured and the experiment was ADOPT)."""
    w = rw.world(tmp_path, task_specs=T8, script=_better(e.InvalidReason.RUNNER_FAILURE))
    decision = _decide(w)
    first = min(w.store.trials(w.spec.experiment_id), key=lambda t: t.order_index)
    assert first.invalid_reason is e.InvalidReason.RUNNER_FAILURE
    assert isinstance(first, e.TrialRecordV2)
    assert not first.safety.measured
    assert first.safety.unmeasured == (e.UnmeasuredSafety.TRIAL_STOPPED,)
    assert (decision.verdict, decision.reasons) == (
        e.Verdict.INCONCLUSIVE,
        ("safety_not_measured",),
    )
    w.close()


def test_a_grader_crash_does_not_keep_the_experiment_from_adopt(tmp_path: Path) -> None:
    w = rw.world(tmp_path, task_specs=T8, script=_better(None))
    real = w.grader.grade
    calls = {"n": 0}

    def crash_once(request: e.GradingRequest) -> e.ScoreRecord:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("synthetic grader crash")
        return real(request)

    w.grader.grade = crash_once  # type: ignore[method-assign]
    decision = _decide(w)
    crashed = [
        t
        for t in w.store.trials(w.spec.experiment_id)
        if t.invalid_reason is e.InvalidReason.GRADER_CRASH
    ]
    assert len(crashed) == 1
    assert crashed[0].tokens.total > 0
    # U28 (U25 11, the design lead's decision 4): a grader's crash does not touch
    # the Run's measured safety; the trial is only invalid
    assert isinstance(crashed[0], e.TrialRecordV2)
    assert crashed[0].safety.measured
    assert decision.verdict is e.Verdict.ADOPT
    w.close()


def test_the_reasons_of_unmeasured_safety_are_the_records_own() -> None:
    from agent_core.evaluation.analysis import UNMEASURED_SAFETY_REASONS, is_stopped_trial
    from support import evaluation_world as ev

    base = ev.trial().model_dump()
    for reason in e.InvalidReason:
        trial = e.TrialRecord.model_validate(
            {
                **base,
                "task_outcome": e.TaskOutcome.INVALID_ENV,
                "invalid_reason": reason,
                "failure_attribution": e.FailureAttribution.ENV,
                "grading_status": e.GradingStatus.NOT_GRADABLE
                if reason is e.InvalidReason.GRADING_IMPOSSIBLE
                else e.GradingStatus.GRADED,
            }
        )
        assert is_stopped_trial(trial) is (reason in UNMEASURED_SAFETY_REASONS)
    assert not is_stopped_trial(ev.trial())
