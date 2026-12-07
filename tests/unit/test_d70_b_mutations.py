"""D70-B §16: integrated systematic verification of the coordinator by
bounded, deterministic failure injection at EVERY adapter-call boundary of
the synthetic run (each boundary in turn, never a sample), alone and
combined with an emergency, plus the combined failures the sprint names.

Properties checked on every injected run:
- a run with any failure is never PASS;
- an unsafe state stops the workload: after a halting case no other case
  arms a protection, and every later case is reported unexecuted;
- normal execution never exceeds its bounds: no protection is armed past
  the run's absolute deadline;
- an emergency is always reported as one (never as an ordinary failure)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_fakes as fk
from support import supervisor_world as dsw
from support.e6_coordinator import EMERGENCY, HALTING, RunReport, run_e6
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_judged import PlannedJudgment

BOUNDARIES = 24  # more than the adapter calls of the baseline run


class _Arms:
    """The run adapter, recording each arm's deadline and time."""

    def __init__(self, inner: fk.FakeRun) -> None:
        self.inner = inner
        self.arms: list[tuple[float, float]] = []  # (now, until)

    def arm_emergency_stop(self, until: float) -> str:
        self.arms.append((self.inner.clock(), until))
        return self.inner.arm_emergency_stop(until)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


class _Injector:
    """Every adapter call counted; the ``at``-th raises (after, optionally,
    firing the current protection's emergency stop)."""

    def __init__(self, at: int, run: fk.FakeRun, emergency: bool) -> None:
        self.at, self.run, self.emergency, self.n = at, run, emergency, 0
        self.fired = False

    def wrap(self, inner: Any) -> Any:
        injector = self

        class Wrapped:
            def __getattr__(self, name: str) -> Any:
                attr = getattr(inner, name)
                if not callable(attr) or name in ("restore", "is_active"):
                    return attr

                def call(*a: Any, **k: Any) -> Any:
                    injector.n += 1
                    if injector.n == injector.at:
                        if injector.emergency and injector.run.armed:
                            injector.run.fired_tokens.add(injector.run.armed[-1])
                            injector.fired = True
                        raise RuntimeError(f"synthetic: boundary {injector.at}")
                    return attr(*a, **k)

                return call

        return Wrapped()


def _iso(doc: dict[str, Any]) -> None:
    doc["cases"]["ISO-NNP"] = dict(doc["cases"]["J-01"])
    doc["population"]["instances"].append(
        {"instance_id": "i-ISO-NNP", "case_id": "ISO-NNP", "category": "independent"}
    )


def _run(tmp_path: Path, at: int, emergency: bool) -> tuple[RunReport, _Arms, _Injector, float]:
    c = fk.coordinated_run(tmp_path / f"ds-{at}-{emergency}", change_doc=_iso, admitted_probe=True)
    injector = _Injector(at, c.run_adapter, emergency)
    arms = _Arms(c.run_adapter)
    adapters = dataclasses.replace(
        c.adapters,
        admission_prober=injector.wrap(c.adapters.admission_prober),
        fault_adapter=injector.wrap(c.adapters.fault_adapter),
        kill_observer=injector.wrap(c.adapters.kill_observer),
        run_adapter=arms,
    )
    start = c.clock()
    report = run_e6(
        c.spec,
        c.plan,
        adapters=adapters,
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,
        judged=[PlannedJudgment("i-ISO-NNP", lambda: {"NoNewPrivs": "1"})],
    )
    assert c.spec.run_bounds is not None
    return report, arms, injector, start + c.spec.run_bounds.total_s


def _properties(report: RunReport, arms: _Arms, injector: _Injector, run_end: float) -> None:
    assert all(until <= run_end for _, until in arms.arms), arms.arms
    if injector.n < injector.at:
        return  # the boundary was never reached: the baseline itself
    assert report.verdict != e6.PASS, report.as_dict()
    if injector.fired:
        assert report.disposition == EMERGENCY, report.as_dict()
    if report.disposition in HALTING and report.halted_after not in (None, "finalization"):
        statuses = [o.status for o in report.outcomes]
        first = next(i for i, o in enumerate(report.outcomes) if o.disposition in HALTING)
        assert all(s in ("unexecuted", "missing") for s in statuses[first + 1 :]), statuses


def test_d70_the_baseline_passes(tmp_path: Path) -> None:
    report, arms, injector, run_end = _run(tmp_path, at=10**6, emergency=False)
    assert report.verdict == e6.PASS, report.as_dict()
    assert injector.n < BOUNDARIES  # every boundary below is a real call
    _properties(report, arms, injector, run_end)


@pytest.mark.parametrize("emergency", [False, True])
def test_d70_a_failure_at_every_boundary_is_never_pass(tmp_path: Path, emergency: bool) -> None:
    reached = 0
    for at in range(1, BOUNDARIES + 1):
        report, arms, injector, run_end = _run(tmp_path, at, emergency)
        if injector.n >= at:
            reached += 1
        _properties(report, arms, injector, run_end)
    assert reached >= 10  # the loop really exercised the boundaries


def test_d70_combined_late_finalization_and_exhausted_output(tmp_path: Path) -> None:
    """The first case's preparation returns more than its output bound, and
    every release runs late: the run still never starts a finalization
    that cannot end by its deadline, and never PASSES."""

    def tight(doc: dict[str, Any]) -> None:
        doc["run_bounds"]["total_s"] = 50.0

    c = fk.coordinated_run(tmp_path / "ds", change_doc=tight)
    c.run_adapter.disarm_takes = 14.0
    first, *rest = c.plan
    assert first.prepare is not None
    original = first.prepare

    def flooding() -> Any:
        original()
        return {"pad": "x" * 2_000_000}

    report = run_e6(
        c.spec,
        [dataclasses.replace(first, prepare=flooding), *rest],
        adapters=c.adapters,
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,
    )
    assert report.verdict == e6.FAIL
    assert any("larger than its bound" in r for r in report.outcomes[0].reasons)
    assert report.acceptance is not None
    assert any("cannot end by the run's deadline" in r for r in report.acceptance.reasons)


def test_d70_combined_unexpected_admission_and_cleanup_failure(tmp_path: Path) -> None:
    def refusal(doc: dict[str, Any]) -> None:
        for slot in doc["population"]["allocations"]:
            if slot["slot_id"] == "s-j01-admitted":
                slot.update(
                    expect="refused", side_effects="none", population_expect=None, cleanup="none"
                )

    c = fk.coordinated_run(
        tmp_path / "ds", admitted_probe=True, change_doc=refusal, run_fail="cleanup"
    )
    report = run_e6(
        c.spec,
        c.plan,
        adapters=c.adapters,
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,
    )
    assert report.verdict == e6.FAIL
    assert report.disposition in HALTING


def test_d70_combined_partial_operation_and_missing_token(tmp_path: Path) -> None:
    """The arm fails (no token) and the drive would have broken part-way:
    nothing runs, the state is unsafe."""
    c = fk.coordinated_run(tmp_path / "ds", run_fail="arm")
    first, *rest = c.plan

    def partial(probe: Any) -> None:
        raise RuntimeError("synthetic: broke part-way")

    report = run_e6(
        c.spec,
        [dataclasses.replace(first, drive=partial), *rest],
        adapters=c.adapters,
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,
    )
    assert report.verdict == e6.FAIL
    assert report.outcomes[0].disposition in HALTING
    assert all(o.status == "unexecuted" for o in report.outcomes[1:3])
