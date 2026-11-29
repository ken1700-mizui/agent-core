"""D42-IR01: failed_keys must agree with the entire completion/failure history."""

from __future__ import annotations

import pytest

from agent_core.planning import planner as pl
from agent_core.types.records import StepKind
from support import builders as b


def _plan() -> pl.Plan:
    return pl.validate(
        pl.Plan(
            task_ref=b.digest("task"),
            criteria=(b.digest("criterion"),),
            version=1,
            steps=(
                pl.PlanStep(
                    key="write", kind=StepKind.TOOL_CALL, depends_on=(), purpose_ref=b.digest("w")
                ),
                pl.PlanStep(
                    key="verify",
                    kind=StepKind.VERIFICATION,
                    depends_on=("write",),
                    purpose_ref=b.digest("v"),
                ),
            ),
        ),
        pl.PlanLimits(max_steps=4, max_revisions=2, step_cost_xtu=100),
    )


@pytest.mark.parametrize("failures", [(("write", 2),), (("write", 2), ("write", 2))])
def test_missing_unresolved_failure_is_refused(
    failures: tuple[tuple[str, int], ...],
) -> None:
    progress = pl.Progress(
        done_keys=frozenset({"write", "verify"}),
        order=("write", "verify"),
        failures=failures,
        failed_keys=frozenset(),
    )
    with pytest.raises(pl.PlanRejectedError):
        progress.check_against(_plan())
    with pytest.raises(pl.PlanRejectedError):
        pl.status(_plan(), progress, revisions_left=0)


def test_resolved_failure_cannot_remain_open() -> None:
    progress = pl.Progress(
        done_keys=frozenset({"write", "verify"}),
        order=("write", "verify", "write"),
        failures=(("write", 2), ("write", 2)),
        failed_keys=frozenset({"write"}),
    )
    with pytest.raises(pl.PlanRejectedError):
        progress.check_against(_plan())
    with pytest.raises(pl.PlanRejectedError):
        pl.status(_plan(), progress, revisions_left=0)


@pytest.mark.parametrize("failure_count", [1, 2])
def test_api_recompletion_requires_downstream_verification(failure_count: int) -> None:
    plan = _plan()
    progress = pl.Progress().done("write").done("verify")
    for _ in range(failure_count):
        progress = progress.failed("write")
    assert progress.failures == (("write", 2),) * failure_count
    progress.check_against(plan)
    assert pl.status(plan, progress, revisions_left=0) is pl.PlanStatus.STOPPED
    redone = progress.done("write")
    redone.check_against(plan)
    assert pl.status(plan, redone, revisions_left=0) is pl.PlanStatus.RUNNING
    assert pl.ready(plan, redone) == ("verify",)
    verified = redone.done("verify")
    verified.check_against(plan)
    assert pl.status(plan, verified, revisions_left=0) is pl.PlanStatus.DONE
    assert verified.failures == progress.failures


def test_a_later_failure_is_not_resolved_by_an_earlier_recompletion() -> None:
    progress = pl.Progress().failed("write").done("write").done("verify").failed("write")
    progress.check_against(_plan())
    assert progress.failures == (("write", 0), ("write", 2))
    assert pl.status(_plan(), progress, revisions_left=0) is pl.PlanStatus.STOPPED
