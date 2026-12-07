"""D119 (P117 F1, F2, F5 Z05-Z08): an interrupted run, wherever it is
interrupted, leaves its report and calls ``finish`` once; the clean-up of an
interrupted lifecycle is verified only from ``bounded_run``'s release.

- F1: an interruption (any ``BaseException``) in the normal finalization or
  after it (the seal, the acceptance), or before the cases, left no report;
  in 12 places ``finish`` was never called. Since D119 the whole run is one
  ``try/except BaseException`` (``run_e6`` -> ``_ended``). The sweep
  interrupts the run at every call of its clock.
- F2: an interruption inside the run adapter's ``cleanup`` (the clean-up never
  verified) gave the row ``cleanup_verified=True``. Since D119 it is True only
  when ``bounded_run`` released the protection (it disarms only after a
  clean-up verified in time); otherwise False.
- F5 (P117 survivors Z05-Z08): any failure escaping the cases is handled like
  an interruption (Z05); the interrupted run's collection is sealed (Z06); its
  finalization reads nothing (Z07); the interrupted row keeps its lifecycle's
  reasons (Z08).

Fakes and a synthetic clock only.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from support import e6_coordinator as co
from support import e6_fakes as fk
from support import supervisor_world as dsw
from support.e6_coordinator import UNSAFE, run_e6
from support.e6_evidence import FAIL
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_observations import TrustedCollector

NOT_IN_A_CASE = ("the preparation", "the finalization")


class _Clock:
    """The run's clock, raising ``kind`` at its ``at``-th call (never when
    ``at`` is 0)."""

    def __init__(self, inner: Any, at: int, kind: type[BaseException] = KeyboardInterrupt) -> None:
        self.inner, self.at, self.kind, self.calls = inner, at, kind, 0

    def __call__(self) -> float:
        self.calls += 1
        if self.calls == self.at:
            raise self.kind(f"synthetic at clock call {self.at}")
        return float(self.inner())


@pytest.fixture
def collectors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every collector the coordinator makes (to see its seal and stream)."""
    made: list[Any] = []

    class Recording(TrustedCollector):
        def __init__(self, *a: Any, **k: Any) -> None:
            super().__init__(*a, **k)
            made.append(self)

    monkeypatch.setattr(co, "TrustedCollector", Recording)
    return made


def _go(c: Any, *, clock: Any = None, plan: list[Any] | None = None) -> Any:
    return run_e6(
        c.spec, c.plan if plan is None else plan, adapters=c.adapters,
        record_path=c.world.path, key=dsw.DS_KEY, facts=c.facts, preflight_ledger=c.ledger,
        clock=c.clock if clock is None else clock, finish=c.finish, trust=SYNTHETIC_TRUST,
    )  # fmt: skip


def _counted(c: Any) -> list[int]:
    calls: list[int] = []
    real = c.finish

    def finish() -> None:
        calls.append(1)
        real()

    c.finish = finish
    return calls


def _final_reading(collector: Any) -> list[str]:
    return [
        o.status
        for o in collector.stream
        if o.kind == "lifecycle" and o.payload.get("phase") == "final_reading"
    ]


def _clean_calls(tmp_path: Path) -> tuple[int, int]:
    c = fk.coordinated_run(tmp_path / "clean")
    clock = _Clock(c.clock, 0)
    report = _go(c, clock=clock)
    assert report.verdict != FAIL
    return clock.calls, len(report.outcomes)


def _interrupted_at(
    tmp_path: Path, at: int, kind: type[BaseException], made: list[Any]
) -> tuple[Any, Any, list[int], Any]:
    """(the escaped failure or None, the report, finish calls, the run's
    collector or None)."""
    made.clear()
    c = fk.coordinated_run(tmp_path / f"{kind.__name__}-{at}")
    finished = _counted(c)
    try:
        report = _go(c, clock=_Clock(c.clock, at, kind))
        failure = None
    except BaseException as exc:  # examined by the caller
        if not isinstance(exc, kind):
            raise
        failure, report = exc, getattr(exc, "e6_report", None)
    collector = made[-1] if made else None
    armed = list(c.run_adapter.armed)
    if not c._finished:
        c.finish()
    return failure, report, finished, (collector, armed, c)


# ------------------------------------------------------------------ F1


def test_f1_an_interruption_at_every_clock_call_leaves_a_report_and_one_finish(
    tmp_path: Path, collectors: list[Any]
) -> None:
    total, rows = _clean_calls(tmp_path)
    assert total > 50  # the sweep covers the preparation, the cases and the finalization
    in_cases = 0
    for at in range(1, total + 1):
        failure, report, finished, (collector, armed, c) = _interrupted_at(
            tmp_path, at, KeyboardInterrupt, collectors
        )
        where = f"interrupted at clock call {at}"
        assert failure is not None, where  # the same interruption, raised again
        assert report is not None, where  # before D119: none at 21 of 105 calls
        assert report.verdict == FAIL, where
        assert report.disposition == UNSAFE, where
        assert len(report.outcomes) == rows, where
        assert any("interrupted" in r for r in report.acceptance.reasons), where
        assert finished == [1], where  # before D119: never called at 12 calls
        assert c._finished is True, where
        if collector is not None:
            assert collector.sealed, where  # (Z06)
        for o in report.outcomes:
            if o.cleanup_verified is True:
                assert o.token not in armed, where  # (F2) a released protection only
        if report.halted_after not in NOT_IN_A_CASE:  # the D117 report of a case
            in_cases += 1
            assert _final_reading(collector) == ["not_started"], where  # (Z07)
    assert in_cases > 20


def test_f1_any_failure_escaping_the_run_is_reported_like_an_interruption(
    tmp_path: Path, collectors: list[Any]
) -> None:
    """(Z05) A ``RuntimeError`` at any clock call: the run returns its report
    (a failure inside a lifecycle is an ordinary failure) or raises it with
    the report an interruption at the same call leaves."""
    total, rows = _clean_calls(tmp_path)
    raised = 0
    for at in range(1, total + 1):
        failure, report, finished, (collector, _, _) = _interrupted_at(
            tmp_path, at, RuntimeError, collectors
        )
        where = f"failure at clock call {at}"
        assert report is not None, where  # before D119: none at 10 calls
        assert finished == [1], where
        assert len(report.outcomes) == rows, where
        if failure is None:
            continue
        raised += 1
        stream = _final_reading(collector) if collector is not None else None
        _, first, _, (collector_ki, _, _) = _interrupted_at(
            tmp_path, at, KeyboardInterrupt, collectors
        )
        assert report.verdict == FAIL, where
        # the receipts are drawn per run: the case and the handling must agree
        assert report.halted_after.split("/")[0] == first.halted_after.split("/")[0], where
        assert [(o.case_id, o.status) for o in report.outcomes] == [
            (o.case_id, o.status) for o in first.outcomes
        ], where
        assert stream == (_final_reading(collector_ki) if collector_ki is not None else None), where
    assert raised > 10


def test_f1_a_failing_finish_after_an_interruption_is_raised_with_the_report(
    tmp_path: Path,
) -> None:
    """The finalization is interrupted before its ``finish``; the finish
    called then fails: that failure is raised, with the report, its context
    being the interruption."""
    probe = fk.coordinated_run(tmp_path / "probe")
    clock = _Clock(probe.clock, 0)
    at_finish: list[int] = []
    real = probe.finish

    def marking() -> None:
        at_finish.append(clock.calls)
        real()

    probe.finish = marking  # type: ignore[method-assign]
    _go(probe, clock=clock)
    assert at_finish
    c = fk.coordinated_run(tmp_path / "ds")
    calls: list[int] = []
    released = c.finish

    def failing() -> None:
        calls.append(1)
        released()
        raise OSError("synthetic: the release failed")

    c.finish = failing  # type: ignore[method-assign]
    caught: BaseException | None = None
    try:  # caught whole: an interruption escaping instead must fail this test, not the session
        _go(c, clock=_Clock(c.clock, at_finish[0]))  # the clock call just before finish
    except BaseException as exc:  # noqa: BLE001 -- examined below
        caught = exc
    assert isinstance(caught, OSError), repr(caught)
    assert str(caught) == "synthetic: the release failed"
    assert isinstance(caught.__context__, KeyboardInterrupt)
    report = caught.e6_report  # type: ignore[attr-defined]
    assert report.verdict == FAIL
    assert report.halted_after == "the finalization"
    assert any("the run's finish failed" in r for r in report.reasons)
    # interrupted inside the finalization's lifecycle: its reasons follow the first
    assert report.acceptance.reasons[0].startswith("the run was interrupted: ")
    assert len(report.acceptance.reasons) >= 2


def test_f1_an_interrupted_finish_is_never_called_again(tmp_path: Path) -> None:
    """``finish`` itself is interrupted in the normal finalization: the run
    is reported and the release is never repeated."""
    c = fk.coordinated_run(tmp_path / "ds")
    calls: list[int] = []
    real = c.finish

    def interrupted() -> None:
        calls.append(1)
        real()
        raise KeyboardInterrupt("synthetic in finish")

    c.finish = interrupted  # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt) as caught:
        _go(c)
    report = caught.value.e6_report  # type: ignore[attr-defined]
    assert report.verdict == FAIL
    assert report.halted_after == "the finalization"
    assert calls == [1]
    assert calls == [1]


# ------------------------------------------------------------------ F2


@pytest.mark.parametrize(
    ("where", "real_call_first"),
    [
        ("cleanup", True),  # cleaned, never verified by bounded_run
        ("cleanup", False),  # never cleaned
        ("disarm_emergency_stop", False),  # verified, the protection never released
        ("arm_emergency_stop", True),  # armed, its token never handed over
    ],
)
def test_f2_an_interruption_inside_the_protection_is_not_a_verified_clean_up(
    tmp_path: Path, where: str, real_call_first: bool
) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    run = c.run_adapter
    real = getattr(run, where)
    done: list[bool] = []
    nth = 2 if where != "arm_emergency_stop" else 1  # the second case's lifecycle

    def hook(*a: Any) -> Any:
        if run.arms == nth and not done:
            done.append(True)
            if real_call_first:
                real(*a)
            raise KeyboardInterrupt(f"synthetic in {where}")
        return real(*a)

    setattr(run, where, hook)
    with pytest.raises(KeyboardInterrupt) as caught:
        _go(c)
    report = caught.value.e6_report  # type: ignore[attr-defined]
    second = report.outcomes[1]
    assert second.status == "failed"
    assert second.disposition == UNSAFE
    assert second.cleanup_verified is False  # before D119: True
    assert report.as_dict()["outcomes"][1]["cleanup_verified"] is False
    assert report.verdict == FAIL
    assert c._finished is True


def test_f2_an_interrupted_case_whose_disarm_failed_is_not_verified(tmp_path: Path) -> None:
    """Interrupted in its work; the clean-up is verified but the disarm
    answers False (the protection may stay armed): not verified."""
    c = fk.coordinated_run(tmp_path / "ds")
    run = c.run_adapter
    real = run.disarm_emergency_stop

    def disarm(token: str) -> bool:
        real(token)
        return run.arms != 2

    run.disarm_emergency_stop = disarm  # type: ignore[method-assign]

    def interrupted(probe: Any) -> None:
        raise KeyboardInterrupt("synthetic Ctrl-C")

    plan = list(c.plan)
    plan[1] = dataclasses.replace(plan[1], drive=interrupted)
    with pytest.raises(KeyboardInterrupt) as caught:
        _go(c, plan=plan)
    second = caught.value.e6_report.outcomes[1]  # type: ignore[attr-defined]
    assert second.disposition == UNSAFE
    assert second.cleanup_verified is False


def test_f2_an_interrupted_case_whose_protection_was_released_is_verified(
    tmp_path: Path,
) -> None:
    """Interrupted in its work: ``bounded_run`` cleans up, verifies in time
    and releases the protection, then raises the interruption again."""
    c = fk.coordinated_run(tmp_path / "ds")

    def interrupted(probe: Any) -> None:
        raise KeyboardInterrupt("synthetic Ctrl-C")

    plan = list(c.plan)
    plan[1] = dataclasses.replace(plan[1], drive=interrupted)
    with pytest.raises(KeyboardInterrupt) as caught:
        _go(c, plan=plan)
    second = caught.value.e6_report.outcomes[1]  # type: ignore[attr-defined]
    assert second.cleanup_verified is True
    assert second.token is not None
    assert second.token not in c.run_adapter.armed


# ------------------------------------------------------------------ Z08


def test_z08_the_interrupted_row_keeps_its_lifecycle_reasons(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")

    def interrupted(probe: Any) -> None:
        raise SystemExit("synthetic stop")

    plan = list(c.plan)
    plan[1] = dataclasses.replace(plan[1], drive=interrupted)
    with pytest.raises(SystemExit) as caught:
        _go(c, plan=plan)
    reasons = caught.value.e6_report.outcomes[1].reasons  # type: ignore[attr-defined]
    assert reasons[0].startswith("the run was interrupted: ")
    assert len(reasons) >= 2  # the lifecycle's own reasons follow
    assert any("synthetic stop" in r for r in reasons[1:])
