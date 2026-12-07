"""D67-B (D66-05 unsafe coordinator continuation, D66-06 partial preparation
recovery): permanent regressions on the synthetic harness. Fake adapters
over the real supervisor logic; no real fault, trace or emergency stop."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import ReceiptId
from support import builders as b
from support import e6_cases as cases
from support import e6_fakes as fk
from support import supervisor_world as dsw
from support.e6_collect import CaseRequest, collect_case_execution, recover
from support.e6_coordinator import RunReport, run_e6
from support.e6_evidence import FAIL, PASS
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_trace import KERNEL_SOURCE_SIGNAL_RESULTS


def _run(c: fk.CoordinatedRun, plan: Any = None, adapters: Any = None) -> RunReport:
    return run_e6(
        c.spec,
        c.plan if plan is None else plan,
        adapters=c.adapters if adapters is None else adapters,
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,  # D70: the launcher's trust source
    )


def _status(report: RunReport) -> dict[str, str]:
    return {o.case_id: o.status for o in report.outcomes}


def _case(case_id: str) -> cases.CaseDef:
    return next(c for c in cases.CASES if c.case_id == case_id)


def _request(w: fk.FakeE6World, case_id: str, receipt: str) -> CaseRequest:
    return CaseRequest(
        run_id="run-1",
        case_id=case_id,
        receipt=receipt,
        state="ATTACHED",
        target=fk.target_of(receipt),
        boot_id="boot-a",
        attempt_id=w.attempts.get(receipt),
        window_id=f"w-{receipt}",
        cgroup_id=7,
        members_at_start=frozenset({(w.pid_of(receipt), 1)}),
        known_at_start=fk.identities(),
        known_at_end=fk.identities(),
        expected_cpus=frozenset({0}),
        supervisor_members=frozenset({(fk.SUPERVISOR_PID, 1)}),
        signal_results=KERNEL_SOURCE_SIGNAL_RESULTS,
    )


def _drive(w: fk.FakeE6World) -> Any:
    def drive(probe: Any) -> None:
        w.boot.ms += 20_000
        w.ds.tick()
        probe()
        w.boot.ms += 100
        w.ds.tick()

    return drive


# ---------------------------------------------------------------- D66-05 gate and deadlines


def test_d66_05_a_prepare_that_returns_late_is_a_detected_violation(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    first = c.plan[0]

    def late() -> None:
        assert first.prepare is not None
        first.prepare()
        c.clock.t += 9.0  # past the work end (10 s less the 2 s reserve)

    report = _run(c, plan=[dataclasses.replace(first, prepare=late), *c.plan[1:]])
    fc05 = next(o for o in report.outcomes if o.case_id == "FC-05")
    assert fc05.status == "failed"
    assert any("prepare returned after its deadline" in r for r in fc05.reasons)
    assert any("detected after the return" in r for r in fc05.reasons)
    assert fc05.disposition == "ordinary_failure"  # the clean-up was verified
    assert report.verdict == FAIL


def test_d66_05_probes_beyond_the_approved_operations_are_refused(tmp_path: Path) -> None:
    """A drive that probes more often than the case's ``max_operations``
    cannot: the gate refuses the step before it starts (here the probe's
    own authorization allows ten)."""

    def generous(doc: dict[str, Any]) -> None:
        # D68: ten approved refusal slots (the probe mechanism is now the
        # approved population's allocations)
        (slot,) = doc["population"]["allocations"]
        doc["population"]["allocations"] = [
            {
                **slot,
                "slot_id": f"s-fc05-probe-{n}",
                "bind": {"receipt_id": str(b.new_id(ReceiptId))},
            }
            for n in range(10)
        ]
        for inst in doc["population"]["instances"]:
            if inst["case_id"] == "FC-05":
                inst["max_allocations"] = 10
        # D70: every adapter call is metered; FC-05's synthetic budget is
        # set so that ten probes cannot fit (the fixture's default is 64)
        doc["cases"]["FC-05"]["max_operations"] = 20

    c = fk.coordinated_run(tmp_path / "ds", change_doc=generous)
    first = c.plan[0]

    def greedy(probe: Any) -> None:
        # D76 (D75-C 01d): the fake world's boundary now enforces the slot's
        # approved phase, so the probes are made during the stop, as approved
        c.world.boot.ms += 6_000
        c.world.ds.tick()
        for _ in range(10):
            probe()

    report = _run(c, plan=[dataclasses.replace(first, drive=greedy), *c.plan[1:]])
    fc05 = next(o for o in report.outcomes if o.case_id == "FC-05")
    assert fc05.status == "failed"
    assert any("operations" in r for r in fc05.reasons)


def test_d66_10_a_probe_beyond_its_authorized_count_is_never_made(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    first = c.plan[0]

    def twice(probe: Any) -> None:
        c.world.boot.ms += 6_000  # D76: in the approved phase (during the stop)
        c.world.ds.tick()
        probe()
        probe()

    report = _run(c, plan=[dataclasses.replace(first, drive=twice), *c.plan[1:]])
    fc05 = next(o for o in report.outcomes if o.case_id == "FC-05")
    assert fc05.status == "failed"
    assert any("not authorized" in r for r in fc05.reasons)


def test_d66_05_no_step_starts_without_time_left(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    first = c.plan[0]
    started: list[str] = []

    def drive(probe: Any) -> None:
        started.append("drive")

    def exhausted() -> None:
        c.clock.t += 8.0  # exactly the work end: nothing may start after it

    report = _run(c, plan=[dataclasses.replace(first, prepare=exhausted, drive=drive), *c.plan[1:]])
    fc05 = next(o for o in report.outcomes if o.case_id == "FC-05")
    assert fc05.status == "failed"
    assert started == []  # the drive was never started


def test_d66_05_a_case_that_cannot_fit_the_run_deadline_is_never_started(
    tmp_path: Path,
) -> None:
    """The run's deadline is the sum of the planned cases' approved
    durations (and the finalization's). Time spent OUTSIDE the cases'
    protected windows (here: slow releases of the protection) leaves the
    last case no room: it is reported, never started."""

    def tight(doc: dict[str, Any]) -> None:
        # D68: the deadline is the APPROVED total (synthetic): exactly
        # preparation + three cases + finalization
        doc["run_bounds"]["total_s"] = 50.0

    c = fk.coordinated_run(tmp_path / "ds", change_doc=tight)
    c.run_adapter.disarm_takes = 16.0
    report = _run(c)
    assert _status(report)["C-01"] == "unexecuted"
    c01 = next(o for o in report.outcomes if o.case_id == "C-01")
    assert any("cannot fit" in r for r in c01.reasons)
    assert report.verdict != PASS


def test_d66_05_an_unverified_finalization_is_never_judged(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")

    def broken() -> None:
        raise OSError("synthetic: the record could not be sealed")

    c.finish = broken  # type: ignore[method-assign]
    report = _run(c)
    assert report.verdict != PASS
    assert report.acceptance is not None
    assert any("did not finish" in r for r in report.acceptance.reasons)


# ---------------------------------------------------------------- D66-06 partial preparation


def test_d66_06_a_fault_that_took_effect_before_failing_is_recovered(tmp_path: Path) -> None:
    """The D66 counterexample: ``apply`` made its effect and then raised;
    ``restore`` was never called. Now responsibility is taken before the
    call and the effect is shown undone."""
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    faults = fk.FakeFaults(w, fail_after_effect=True)
    result = collect_case_execution(
        _case("FC-05"),
        _request(w, "FC-05", receipt),
        fk.fake_adapters(w, receipt, fault_adapter=faults),
        drive=_drive(w),
    )
    assert result.execution is None
    assert faults.restores >= 1
    assert not faults.is_active("make_unreadable", fk.target_of(receipt))
    assert result.recovery == "verified"


def test_d66_06_a_window_opened_before_start_failed_is_closed(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    trace = fk.FakeTrace(w, fail_after_open=True)
    result = collect_case_execution(
        _case("SV-02"),
        _request(w, "SV-02", receipt),
        fk.fake_adapters(w, receipt, trace_source=trace),
        drive=_drive(w),
    )
    assert result.execution is None
    assert trace.started == set()
    assert result.recovery == "verified"


@pytest.mark.parametrize(("failures", "recovery"), [(1, "verified"), (2, "unverified")])
def test_d66_06_recovery_is_bounded_and_verified(
    tmp_path: Path, failures: int, recovery: str
) -> None:
    """A stop that fails during recovery is retried once; still open after
    the bound, the recovery is unverified (never assumed)."""
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    trace = fk.FakeTrace(w, fail_after_open=True, fail_stop=failures)
    result = collect_case_execution(
        _case("SV-02"),
        _request(w, "SV-02", receipt),
        fk.fake_adapters(w, receipt, trace_source=trace),
        drive=_drive(w),
    )
    assert result.recovery == recovery
    assert not result.complete


def test_d66_06_recovery_is_idempotent(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    faults = fk.FakeFaults(w)
    adapters = fk.fake_adapters(w, receipt, fault_adapter=faults)
    request = _request(w, "FC-05", receipt)
    faults.apply("make_unreadable", request.target)
    assert recover(_case("FC-05"), request, adapters, ["fault"])[0] == "verified"
    assert recover(_case("FC-05"), request, adapters, ["fault"])[0] == "verified"
    assert recover(_case("FC-05"), request, adapters, [])[0] == "none_needed"


def test_d66_06_an_adapter_that_cannot_show_absence_is_unverified(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()

    class Blind:
        def apply(self, fault: str, target: str) -> None:
            raise TimeoutError("synthetic: no answer (the token never came back)")

        def restore(self, fault: str, target: str) -> None:
            return None

    result = collect_case_execution(
        _case("FC-05"),
        _request(w, "FC-05", receipt),
        fk.fake_adapters(w, receipt, fault_adapter=Blind()),
        drive=_drive(w),
    )
    assert result.recovery == "unverified"


def test_d66_06_an_unrecovered_case_halts_the_run(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    adapters = dataclasses.replace(
        c.adapters, fault_adapter=fk.FakeFaults(c.world, fail_restore=True)
    )
    report = _run(c, adapters=adapters)
    assert report.verdict == FAIL
    assert report.disposition == "incomplete_recovery"
    assert _status(report) == {"FC-05": "failed", "J-01": "unexecuted", "C-01": "unexecuted"}


def test_d66_06_a_recovered_partial_fault_lets_the_run_continue(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    adapters = dataclasses.replace(
        c.adapters, fault_adapter=fk.FakeFaults(c.world, fail_after_effect=True)
    )
    report = _run(c, adapters=adapters)
    assert _status(report) == {"FC-05": "failed", "J-01": "collected", "C-01": "collected"}
    assert report.disposition == "ordinary_failure"
    assert report.verdict == FAIL
