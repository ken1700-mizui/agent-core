"""D117 (C02 T18-F2, T18-F3, T18-F4): the coordinator's recovery, interruption
and clean-up verdict.

- T18-F2: the collection's recovery of an open trace window went through the
  metered gate; once the work time was used up, the gate refused the stop and
  the window stayed open. Since D117 the recovery's stop is outside the gate
  (like ``restore`` and ``is_active``): the window is closed whatever is left
  of the budget.
- T18-F3: a ``KeyboardInterrupt`` (any exception) escaping a case left no
  report and never called ``finish`` (seal, release of the supervisor). Since
  D117 the run records what happened (the interrupted case, the rest
  unexecuted, disposition unsafe), runs the halted finalization (``finish``)
  and raises the SAME exception again with the report attached
  (``e6_report``) -- the D111 policy. An interruption the clean-up turned into
  a ``CleanupIncompleteError`` is raised too (it is never taken for an
  ordinary failure); an interruption during ``finish`` is raised with the
  first as its context.
- T18-F4: an emergency whose clean-up also failed reported
  ``cleanup_verified=True``. Since D117 it is False (from the failure's type).

Fakes and a synthetic clock only.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from support import e6_fakes as fk
from support import supervisor_world as dsw
from support.e6_collect import RECOVERY_VERIFIED
from support.e6_coordinator import EMERGENCY, UNSAFE, run_e6
from support.e6_evidence import FAIL
from support.e6_harness import SYNTHETIC_TRUST


def _go(c: Any, plan: list[Any] | None = None) -> Any:
    return run_e6(
        c.spec, c.plan if plan is None else plan, adapters=c.adapters,
        record_path=c.world.path, key=dsw.DS_KEY, facts=c.facts,
        preflight_ledger=c.ledger, clock=c.clock,
        finish=c.finish, trust=SYNTHETIC_TRUST,
    )  # fmt: skip


def _finish_counter(c: Any) -> list[int]:
    calls: list[int] = []
    real = c.finish

    def counted() -> None:
        calls.append(1)
        real()

    c.finish = counted
    return calls


# ------------------------------------------------------------------ T18-F2


def test_t18_f2_the_trace_window_is_closed_when_the_budget_is_used_up(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds", sv03=True)
    bounds = c.spec.cases["SV-03"]
    sv = c.plan[3]
    started: dict[str, float] = {}

    def prepare() -> None:
        started["t"] = c.clock.t
        assert sv.prepare is not None
        sv.prepare()

    def late(probe: Any) -> None:
        sv.drive(probe)  # returns after the work time, inside the clean-up reserve
        c.clock.t = started["t"] + (bounds.max_duration_s - bounds.cleanup_reserve_s) + 0.001

    plan = [*c.plan[:3], dataclasses.replace(sv, drive=late, prepare=prepare)]
    trace = c.adapters.trace_source
    report = _go(c, plan)
    outcome = report.outcomes[-1]
    assert sorted(trace.started) == []  # closed (before D117: left open)
    assert outcome.collection is not None
    assert outcome.collection.recovery == RECOVERY_VERIFIED
    assert not any("trace window not shown recovered" in r for r in outcome.reasons)
    assert report.verdict == FAIL  # the late drive is still a failure


# ------------------------------------------------------------------ T18-F3


@pytest.mark.parametrize("kind", [KeyboardInterrupt, SystemExit])
def test_t18_f3_an_interrupted_run_is_reported_finished_and_raised(
    tmp_path: Path, kind: type[BaseException]
) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    finished = _finish_counter(c)
    interruption = kind("synthetic interruption")

    def interrupted(probe: Any) -> None:
        raise interruption

    plan = list(c.plan)
    plan[1] = dataclasses.replace(plan[1], drive=interrupted)
    with pytest.raises(kind) as caught:
        _go(c, plan)
    assert caught.value is interruption  # the same exception, raised again
    report = caught.value.e6_report  # type: ignore[attr-defined]
    assert report.verdict == FAIL
    assert report.disposition == UNSAFE
    statuses = [o.status for o in report.outcomes]
    assert statuses[1] == "failed"
    assert any("interrupted" in r for r in report.outcomes[1].reasons)
    assert set(statuses[2:]) == {"unexecuted"}
    assert len(report.outcomes) == len(plan)
    assert finished == [1]  # the halted finalization ran: seal and release
    assert c._finished is True
    assert c.run_adapter.armed == []
    assert any("interrupted" in r for r in report.acceptance.reasons)


def test_t18_f3_an_interruption_the_clean_up_turned_into_a_failure_is_raised(
    tmp_path: Path,
) -> None:
    """The clean-up fails while the interruption is handled: ``bounded_run``
    raises ``CleanupIncompleteError`` from it. The interruption is not taken
    for an ordinary failure: it is raised, the case's clean-up is not
    verified."""
    c = fk.coordinated_run(tmp_path / "ds")
    finished = _finish_counter(c)
    run = c.run_adapter
    real_cleanup = run.cleanup

    def cleanup(deadline: float) -> bool:
        real_cleanup(deadline)
        return run.arms != 2  # the second case's clean-up fails

    run.cleanup = cleanup  # type: ignore[method-assign]

    def interrupted(probe: Any) -> None:
        raise KeyboardInterrupt("synthetic Ctrl-C")

    plan = list(c.plan)
    plan[1] = dataclasses.replace(plan[1], drive=interrupted)
    with pytest.raises(KeyboardInterrupt) as caught:
        _go(c, plan)
    report = caught.value.e6_report  # type: ignore[attr-defined]
    assert report.outcomes[1].cleanup_verified is False
    assert report.outcomes[1].disposition == UNSAFE
    assert report.verdict == FAIL
    assert finished == [1]


def test_t18_f3_an_interruption_during_the_finish_is_raised_with_the_first(
    tmp_path: Path,
) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    first = KeyboardInterrupt("first")
    second = KeyboardInterrupt("second")
    real = c.finish

    def finish() -> None:
        try:
            real()
        finally:
            raise second

    c.finish = finish  # type: ignore[method-assign]

    def interrupted(probe: Any) -> None:
        raise first

    plan = list(c.plan)
    plan[1] = dataclasses.replace(plan[1], drive=interrupted)
    with pytest.raises(KeyboardInterrupt) as caught:
        _go(c, plan)
    assert caught.value is second
    assert caught.value.__context__ is first
    report = caught.value.e6_report  # type: ignore[attr-defined]
    assert report.verdict == FAIL
    assert c._finished is True


def test_t18_f3_an_uninterrupted_run_is_unchanged(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    finished = _finish_counter(c)
    report = _go(c)
    assert finished == [1]
    assert all(o.status != "unexecuted" for o in report.outcomes)


# ------------------------------------------------------------------ T18-F4


def test_t18_f4_an_emergency_with_a_failed_clean_up_is_not_verified(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    run = c.run_adapter
    real_cleanup = run.cleanup

    def cleanup(deadline: float) -> bool:
        real_cleanup(deadline)
        if run.arms == 1:  # the first case: the stop fired and the clean-up failed
            run.fired_tokens.add(run.armed[-1])
            return False
        return True

    run.cleanup = cleanup  # type: ignore[method-assign]
    report = _go(c)
    first = report.outcomes[0]
    assert first.disposition == EMERGENCY
    assert first.cleanup_verified is False  # before D117: True
    assert report.as_dict()["outcomes"][0]["cleanup_verified"] is False
    assert report.verdict == FAIL
    c.finish()


def test_t18_f4_an_emergency_with_a_verified_clean_up_stays_verified(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    run = c.run_adapter
    real_cleanup = run.cleanup

    def cleanup(deadline: float) -> bool:
        ok = real_cleanup(deadline)
        if run.arms == 1:
            run.fired_tokens.add(run.armed[-1])
        return bool(ok)

    run.cleanup = cleanup  # type: ignore[method-assign]
    report = _go(c)
    first = report.outcomes[0]
    assert first.disposition == EMERGENCY
    assert first.cleanup_verified is True
    c.finish()
