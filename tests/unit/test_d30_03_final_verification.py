"""D30-03 (MEDIUM, D31): the final verification is enforced by the plan's
dependencies, not only by its place at the end of the list.

Rules (``planning/planner.py``):

- every other step is a transitive prerequisite of the final verification (no
  work path is left unconnected; parallel branches are fine);
- progress has a completion order: a step that finished before all its
  prerequisites had finished is refused, and so is any DONE judged on it;
- a step finished again after its dependents (an artifact changed after it was
  verified) makes those dependents stale: they must be done again before DONE;
- after a revision, an earlier verification never stands for the new work: the
  new final verification depends on every new step and must be done after
  them; done steps and the history are kept, never rewritten.

The runtime's own completion check (WP-15) is not changed by this.
"""

from __future__ import annotations

import pytest

from agent_core.planning import planner as pl
from agent_core.types.records import StepKind
from support import builders as b

LIMITS = pl.PlanLimits(max_steps=12, max_revisions=2, step_cost_xtu=100)
V = StepKind.VERIFICATION


def _step(key: str, *deps: str, kind: StepKind = StepKind.TOOL_CALL) -> pl.PlanStep:
    return pl.PlanStep(
        key=key, kind=kind, depends_on=tuple(sorted(deps)), purpose_ref=b.digest(key)
    )


def _plan(*steps: pl.PlanStep, version: int = 1) -> pl.Plan:
    return pl.Plan(
        task_ref=b.digest("task"), criteria=(b.digest("c1"),), version=version, steps=steps
    )


def test_a_write_not_under_the_final_verification_is_refused() -> None:
    plan = _plan(_step("write"), _step("verify", kind=V))  # last, but independent
    with pytest.raises(pl.PlanRejectedError, match="final verification"):
        pl.validate(plan, LIMITS)


def test_an_unconnected_branch_is_refused_but_parallel_branches_are_fine() -> None:
    unconnected = _plan(
        _step("a"), _step("b"), _step("c", "a"), _step("verify", "c", kind=V)
    )  # b is a work path nobody verifies
    with pytest.raises(pl.PlanRejectedError, match="final verification"):
        pl.validate(unconnected, LIMITS)
    parallel = pl.validate(
        _plan(
            _step("a"),
            _step("b"),
            _step("a2", "a"),
            _step("b2", "b"),
            _step("verify", "a2", "b2", kind=V),
        ),
        LIMITS,
    )
    assert pl.ready(parallel, pl.Progress()) == ("a", "b")  # still parallel


def test_the_final_verification_cannot_be_done_first() -> None:
    plan = pl.validate(_plan(_step("write"), _step("verify", "write", kind=V)), LIMITS)
    early = pl.Progress().done("verify").done("write")
    with pytest.raises(pl.PlanRejectedError, match="not ready"):
        early.check_against(plan)
    with pytest.raises(pl.PlanRejectedError, match="not ready"):
        pl.status(plan, early, revisions_left=0)  # never judged DONE


def test_several_branches_must_all_finish_before_the_final_verification() -> None:
    plan = pl.validate(_plan(_step("a"), _step("b"), _step("verify", "a", "b", kind=V)), LIMITS)
    progress = pl.Progress().done("a")
    assert "verify" not in pl.ready(plan, progress)
    with pytest.raises(pl.PlanRejectedError, match="not ready"):
        pl.status(plan, progress.done("verify").done("b"), revisions_left=0)
    finished = progress.done("b").done("verify")
    assert pl.status(plan, finished, revisions_left=0) is pl.PlanStatus.DONE


def test_an_artifact_changed_after_its_verification_needs_a_new_verification() -> None:
    plan = pl.validate(_plan(_step("write"), _step("verify", "write", kind=V)), LIMITS)
    verified = pl.Progress().done("write").done("verify")
    assert pl.status(plan, verified, revisions_left=0) is pl.PlanStatus.DONE
    changed = verified.done("write")  # the write ran again after the verification
    assert pl.status(plan, changed, revisions_left=0) is pl.PlanStatus.RUNNING
    assert pl.ready(plan, changed) == ("verify",)
    assert pl.status(plan, changed.done("verify"), revisions_left=0) is pl.PlanStatus.DONE
    assert changed.order == ("write", "verify", "write")  # the history is kept


def test_progress_without_a_completion_order_is_refused() -> None:
    plan = pl.validate(_plan(_step("write"), _step("verify", "write", kind=V)), LIMITS)
    forged = pl.Progress(done_keys=frozenset({"write", "verify"}))
    with pytest.raises(pl.PlanRejectedError, match="order"):
        pl.status(plan, forged, revisions_left=0)


def test_after_a_revision_an_old_verification_never_stands_for_new_work() -> None:
    plan = pl.validate(
        _plan(
            _step("a"),
            _step("check", "a", kind=V),  # verified the artifact of a
            _step("b", "check"),
            _step("verify", "b", kind=V),
        ),
        LIMITS,
    )
    progress = pl.Progress().done("a").done("check").failed("b")
    # keeping the old final verification while adding work it does not cover
    reuse = _plan(
        _step("a"),
        _step("check", "a", kind=V),
        _step("b2", "check"),
        _step("c", "a"),
        _step("verify", "b2", kind=V),
        version=2,
    )
    with pytest.raises(pl.PlanRejectedError, match="final verification"):
        pl.revise(
            plan, reuse, progress, limits=LIMITS, revisions_used=0, remaining_budget_xtu=9_999
        )
    revised = pl.revise(
        plan,
        _plan(
            _step("a"),
            _step("check", "a", kind=V),
            _step("b2", "check"),
            _step("c", "a"),
            _step("verify", "b2", "c", kind=V),
            version=2,
        ),
        progress,
        limits=LIMITS,
        revisions_used=0,
        remaining_budget_xtu=9_999,
    )
    assert pl.status(revised, progress, revisions_left=1) is pl.PlanStatus.RUNNING
    assert pl.ready(revised, progress) == ("b2", "c")  # the old failure is history only
    after = progress.done("b2").done("c")
    assert pl.status(revised, after, revisions_left=1) is pl.PlanStatus.RUNNING
    done = after.done("verify")
    assert pl.status(revised, done, revisions_left=1) is pl.PlanStatus.DONE
    assert done.order[:2] == ("a", "check")  # done steps and their order are kept


def test_invalid_progress_never_reaches_done() -> None:
    plan = pl.validate(_plan(_step("a"), _step("b", "a"), _step("verify", "b", kind=V)), LIMITS)
    for bad in (
        pl.Progress().done("b").done("a").done("verify"),  # b before its prerequisite
        pl.Progress().done("a").done("verify").done("b"),  # verify before b
        pl.Progress().done("a").done("b").done("verify").done("zzz"),  # outside the plan
    ):
        with pytest.raises(pl.PlanRejectedError):
            pl.status(plan, bad, revisions_left=0)
