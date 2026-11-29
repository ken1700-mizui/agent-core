"""D39-R03 (MEDIUM, D40): a plan with an unresolved failure is never DONE.

Found by the independent review (D39): ``write -> verify -> failed(write)``
was DONE -- ``status()`` checked the current completions before the failures,
and a step that failed after it had been done still counted as current, so an
earlier verification stood for an artifact that may have changed since.

Rules (``planning/planner.py``):

- an unresolved failure in the current plan is judged before completion:
  NEEDS_REVISION, or STOPPED when no revision is left; never DONE;
- a step that failed after its completion is not current, and neither is any
  step depending on it; once it is done again, its dependents (the final
  verification) must be done again after it;
- failures are kept in order (``Progress.failures``), never rewritten; the
  progress is refused when its failures are inconsistent;
- a revision's budget counts every step that is not current (new, failed,
  stale), so a re-verification is never left out;
- no automatic re-run: the planner only answers; parallel plans, the revision
  limit and the budget limit are unchanged; the runtime's completion check
  (WP-15) is not touched.
"""

from __future__ import annotations

import pytest

from agent_core.planning import planner as pl
from agent_core.types.records import StepKind
from support import builders as b

LIMITS = pl.PlanLimits(max_steps=12, max_revisions=2, step_cost_xtu=100)
V = StepKind.VERIFICATION
P = pl.PlanStatus


def _step(key: str, *deps: str, kind: StepKind = StepKind.TOOL_CALL) -> pl.PlanStep:
    return pl.PlanStep(
        key=key, kind=kind, depends_on=tuple(sorted(deps)), purpose_ref=b.digest(key)
    )


def _plan(*steps: pl.PlanStep, version: int = 1) -> pl.Plan:
    return pl.validate(
        pl.Plan(
            task_ref=b.digest("task"), criteria=(b.digest("c1"),), version=version, steps=steps
        ),
        LIMITS,
    )


CHAIN = _plan(_step("write"), _step("verify", "write", kind=V))
WIDE = _plan(_step("a"), _step("b"), _step("a2", "a"), _step("verify", "a2", "b", kind=V))


def _status(plan: pl.Plan, progress: pl.Progress, left: int = 1) -> pl.PlanStatus:
    return pl.status(plan, progress, revisions_left=left)


# ---------------------------------------------------------------- 1 to 4


def test_1_write_verify_then_a_failed_write_is_not_done() -> None:
    """The review's reproduction."""
    progress = pl.Progress().done("write").done("verify").failed("write")
    assert _status(CHAIN, progress) is P.NEEDS_REVISION
    assert _status(CHAIN, progress, left=0) is P.STOPPED
    assert pl.ready(CHAIN, progress) == ()  # nothing runs on by itself


def test_2_a_failed_final_verification_is_not_done() -> None:
    progress = pl.Progress().done("write").done("verify").failed("verify")
    assert _status(CHAIN, progress) is P.NEEDS_REVISION
    first = pl.Progress().done("write").failed("verify")
    assert _status(CHAIN, first, left=0) is P.STOPPED


def test_3_a_done_step_that_fails_later_is_no_longer_current() -> None:
    progress = pl.Progress().done("a").done("b").done("a2").failed("b")
    assert _status(WIDE, progress) is P.NEEDS_REVISION
    assert "b" not in pl._current(WIDE, progress)
    assert "verify" not in pl._current(WIDE, progress)


def test_4_a_failure_below_its_dependents_takes_them_with_it() -> None:
    progress = pl.Progress().done("a").done("b").done("a2").done("verify").failed("a")
    current = pl._current(WIDE, progress)
    assert {"a", "a2", "verify"}.isdisjoint(current)  # a and everything above it
    assert "b" in current  # a parallel branch it does not feed
    assert _status(WIDE, progress) is P.NEEDS_REVISION


# ---------------------------------------------------------------- 5, 6, 7, 8


def test_5_doing_it_again_and_verifying_again_is_a_legitimate_done() -> None:
    failed = pl.Progress().done("write").done("verify").failed("write")
    redone = failed.done("write")
    assert _status(CHAIN, redone) is P.RUNNING  # the old verification is stale
    assert pl.ready(CHAIN, redone) == ("verify",)
    assert _status(CHAIN, redone.done("verify")) is P.DONE
    assert redone.done("verify").failures == (("write", 2),)  # the history is kept


def test_6_no_revision_left_stops_the_plan() -> None:
    progress = pl.Progress().done("write").failed("verify")
    assert _status(CHAIN, progress, left=0) is P.STOPPED
    with pytest.raises(pl.PlanLimitError):
        pl.revise(
            CHAIN,
            _plan(_step("write"), _step("verify", "write", kind=V), version=2),
            progress,
            limits=LIMITS,
            revisions_used=LIMITS.max_revisions,
            remaining_budget_xtu=9_999,
        )


def test_7_after_a_revision_the_old_verification_is_not_used() -> None:
    progress = pl.Progress().done("write").done("verify").failed("write")
    revised = pl.revise(  # done steps kept as they were; new work and a new final check
        CHAIN,
        _plan(
            _step("write"),
            _step("verify", "write", kind=V),
            _step("fix", "write"),
            _step("check", "fix", "verify", kind=V),
            version=2,
        ),
        progress,
        limits=LIMITS,
        revisions_used=0,
        remaining_budget_xtu=9_999,
    )
    assert _status(revised, progress) is P.NEEDS_REVISION  # write is still failed
    redone = progress.done("write").done("fix")
    assert _status(revised, redone) is P.RUNNING
    assert pl.ready(revised, redone) == ("verify",)  # the old verification is stale
    again = redone.done("verify")
    assert pl.ready(revised, again) == ("check",)
    assert _status(revised, again.done("check")) is P.DONE


def test_8_a_revision_budget_counts_failed_and_stale_steps() -> None:
    progress = pl.Progress().done("write").done("verify").failed("write")
    same = _plan(_step("write"), _step("verify", "write", kind=V), version=2)
    # write (failed) and verify (stale once write is redone): 2 steps, 200
    with pytest.raises(pl.PlanLimitError, match="budget"):
        pl.revise(CHAIN, same, progress, limits=LIMITS, revisions_used=0, remaining_budget_xtu=199)
    assert (
        pl.revise(CHAIN, same, progress, limits=LIMITS, revisions_used=0, remaining_budget_xtu=200)
        is same
    )


# ---------------------------------------------------------------- the history


def test_the_failure_history_is_checked_and_kept() -> None:
    no_record = pl.Progress(
        done_keys=frozenset({"write"}), failed_keys=frozenset({"write"}), order=("write",)
    )
    with pytest.raises(pl.PlanRejectedError, match="record of a failure"):
        _status(CHAIN, no_record)
    out_of_order = pl.Progress(
        done_keys=frozenset({"write"}),
        failed_keys=frozenset({"write"}),
        order=("write",),
        failures=(("write", 5),),
    )
    with pytest.raises(pl.PlanRejectedError, match="out of the completion order"):
        _status(CHAIN, out_of_order)
    not_ready = pl.Progress().failed("verify")  # its prerequisite was never done
    with pytest.raises(pl.PlanRejectedError, match="not ready"):
        _status(CHAIN, not_ready)
    resolved_but_open = pl.Progress(
        done_keys=frozenset({"write"}),
        failed_keys=frozenset({"write"}),
        order=("write",),
        failures=(("write", 0),),
    )
    with pytest.raises(pl.PlanRejectedError, match="still open"):
        _status(CHAIN, resolved_but_open)


def test_a_parallel_plan_still_runs_in_parallel() -> None:
    assert pl.ready(WIDE, pl.Progress()) == ("a", "b")
    assert _status(WIDE, pl.Progress().done("a").done("b").done("a2").done("verify")) is P.DONE
