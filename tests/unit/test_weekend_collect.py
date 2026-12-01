"""W9 (provisional): the adapter-to-CaseExecution harness, on FAKE adapters
over the real supervisor logic. Synthetic only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import ReceiptId
from agent_core.types.supervisor import TargetState as S
from support import builders as b
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_fakes as fk
from support.e6_adapters import AdapterSet
from support.e6_collect import CaseRequest, collect_case_execution, required_adapters
from support.e6_trace import KERNEL_SOURCE_SIGNAL_RESULTS


def _case(case_id: str) -> cases.CaseDef:
    return next(c for c in cases.CASES if c.case_id == case_id)


def _request(w: fk.FakeE6World, case_id: str, receipt: str, state: str, **kw: Any) -> CaseRequest:
    pid = w.pid_of(receipt)
    base: dict[str, Any] = {
        "run_id": "run-1",
        "case_id": case_id,
        "receipt": receipt,
        "state": state,
        "target": fk.target_of(receipt),
        "boot_id": "boot-a",
        "attempt_id": w.attempts.get(receipt),
        "window_id": f"w-{receipt}",
        "cgroup_id": 7,
        "members_at_start": frozenset({(pid, 1)}),
        "known_at_start": fk.identities(),
        "known_at_end": fk.identities(),
        "expected_cpus": frozenset({0}),
        # D67 (D66-04): the old Supervisor and the qualified result mapping
        "supervisor_members": frozenset({(fk.SUPERVISOR_PID, 1)}),
        "signal_results": KERNEL_SOURCE_SIGNAL_RESULTS,
    }
    base.update(kw)
    return CaseRequest(**base)


def _drive(
    w: fk.FakeE6World, advance_ms: int = 6_000, ticks: int = 2, *, probe_first: bool = False
) -> Any:
    """Advance to the deadline, tick, and probe after the first tick (while
    the stop is under way); ``probe_first``: probe before any tick."""

    def drive(probe: Any) -> None:
        if probe_first:
            probe()
        w.boot.ms += advance_ms
        for n in range(ticks):
            w.ds.tick()
            if n == 0 and not probe_first:
                probe()
            w.boot.ms += 100

    return drive


def _judge(w: fk.FakeE6World, result: Any) -> e6.Verdict:
    assert result.complete, (result.blockers, result.problems)
    case = _case(result.request.case_id)
    return cases.evaluate_case(case, result.execution, w.ds.record_entries())


# ---------------------------------------------------------------- blockers


def test_a_missing_adapter_is_a_blocker_and_nothing_is_touched(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    faults = fk.FakeFaults(w)
    only_faults = AdapterSet(fault_adapter=faults)
    result = collect_case_execution(
        _case("FC-05"), _request(w, "FC-05", receipt, "ATTACHED"), only_faults, drive=_drive(w)
    )
    assert result.execution is None
    assert "E6_ADAPTER_MISSING: admission_prober" in result.blockers
    assert faults.applied == []  # no fault applied when the run cannot be observed


def test_each_case_names_the_adapters_it_needs() -> None:
    assert "trace_source" in required_adapters(_case("SV-02"))
    assert "unit_inspector" in required_adapters(_case("SV-04"))
    assert "p1_journal_reader" in required_adapters(_case("FC-08"))
    assert "fault_adapter" not in required_adapters(_case("J-01"))


# ---------------------------------------------------------------- cases through the harness


@pytest.mark.parametrize("case_id", ["FC-02", "FC-03", "FC-04", "FC-05", "FC-09"])
def test_cgroup_fault_cases_collected_end_to_end(tmp_path: Path, case_id: str) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    result = collect_case_execution(
        _case(case_id),
        _request(w, case_id, receipt, "ATTACHED"),
        fk.fake_adapters(w, receipt),
        drive=_drive(w),
    )
    assert _judge(w, result).result == e6.PASS


def test_fc01_without_a_diagnostic_source_stays_unconfirmed(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    result = collect_case_execution(
        _case("FC-01"),
        _request(w, "FC-01", receipt, "ATTACHED"),
        fk.fake_adapters(w, receipt),
        drive=_drive(w),
    )
    verdict = _judge(w, result)
    assert verdict.result == e6.UNCONFIRMED
    assert any("removal" in r for r in verdict.reasons)


def test_fc06_refusals_while_stopping(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    request = _request(w, "FC-06", receipt, "KILL_REQUESTED", probes=("release", "reserve"))
    result = collect_case_execution(
        _case("FC-06"), request, fk.fake_adapters(w, receipt), drive=_drive(w, ticks=1)
    )
    assert w.ds.view(ReceiptId(receipt)).state in (S.KILL_REQUESTED, S.KILL_UNCONFIRMED)
    assert _judge(w, result).result == e6.PASS


def test_fc07_refusal_after_a_unit_restart(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    w.cg.fail_populated.add(fk.target_of(receipt))  # an unconfirmable stop first
    _drive(w, ticks=1)(lambda: None)
    w.boot.ms += 3_000
    w.ds.tick()
    assert w.ds.view(ReceiptId(receipt)).state is S.KILL_UNCONFIRMED
    request = _request(w, "FC-07", receipt, "KILL_UNCONFIRMED")
    result = collect_case_execution(
        _case("FC-07"),
        request,
        fk.fake_adapters(w, receipt),
        drive=_drive(w, 0, 1, probe_first=True),
    )
    assert _judge(w, result).result == e6.PASS


@pytest.mark.parametrize("case_id", ["SV-01", "SV-02", "SV-03", "SV-04"])
def test_supervisor_cases_collected_end_to_end(tmp_path: Path, case_id: str) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    result = collect_case_execution(
        _case(case_id),
        _request(w, case_id, receipt, "ATTACHED"),
        fk.fake_adapters(w, receipt),
        drive=_drive(w, 20_000),
    )
    assert _judge(w, result).result == e6.PASS


def test_rs01_reservation_stage_through_the_harness(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = b.new_id(ReceiptId)
    w.ds.reserve(receipt)
    request = _request(w, "RS-01", str(receipt), "RESERVED", members_at_start=frozenset())
    result = collect_case_execution(
        _case("RS-01"),
        request,
        fk.fake_adapters(w, str(receipt)),
        drive=_drive(w, 0, 1),
    )
    assert _judge(w, result).result == e6.PASS


# ---------------------------------------------------------------- failure branches


def test_an_interrupted_collection_restores_the_fault_and_carries_nothing(
    tmp_path: Path,
) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    trace = fk.FakeTrace(w)

    def boom(probe: Any) -> None:
        raise RuntimeError("synthetic: the run was interrupted")

    result = collect_case_execution(
        _case("SV-02"),
        _request(w, "SV-02", receipt, "ATTACHED"),
        fk.fake_adapters(w, receipt, trace_source=trace),
        drive=boom,
    )
    assert result.execution is None
    assert any("interrupted" in p for p in result.problems)
    assert trace.started == set()  # the open window was stopped


def test_a_failed_restore_is_never_swallowed(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    faults = fk.FakeFaults(w, fail_restore=True)
    result = collect_case_execution(
        _case("FC-05"),
        _request(w, "FC-05", receipt, "ATTACHED"),
        fk.fake_adapters(w, receipt, fault_adapter=faults),
        drive=_drive(w),
    )
    assert result.execution is None
    # D67 (D66-06): the fault is not SHOWN recovered: the collection is unsafe
    assert any("the fault not shown recovered" in p for p in result.problems)
    assert result.recovery == "unverified"


def test_p1_outcomes_of_another_attempt_are_refused(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register(stage="confirmed")
    other = cases.P1Outcome("att-other", "OUTCOME_UNKNOWN", "UNKNOWN")
    attempt = w.attempts[receipt]
    wrong = fk.FakeP1({attempt: other})  # keyed by ours, about another
    result = collect_case_execution(
        _case("FC-08"),
        _request(w, "FC-08", receipt, "CONFIRMED"),
        fk.fake_adapters(w, receipt, p1_journal_reader=wrong),
        drive=_drive(w),
    )
    assert result.execution is None
    assert any("another attempt" in p for p in result.problems)


def test_a_request_for_a_state_the_case_does_not_run_in_is_refused(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()
    faults = fk.FakeFaults(w)
    result = collect_case_execution(
        _case("FC-05"),
        _request(w, "FC-05", receipt, "RESERVED"),
        fk.fake_adapters(w, receipt, fault_adapter=faults),
        drive=_drive(w),
    )
    assert result.execution is None
    assert faults.applied == []


def test_trace_loss_makes_the_collection_incomplete(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    w.lose_trace = True
    receipt = w.register()
    result = collect_case_execution(
        _case("SV-03"),
        _request(w, "SV-03", receipt, "ATTACHED"),
        fk.fake_adapters(w, receipt),
        drive=_drive(w, 20_000),
    )
    assert result.execution is None
    assert any("lost" in p for p in result.problems)


def test_a_run_that_never_probes_admission_is_incomplete(tmp_path: Path) -> None:
    w = fk.FakeE6World(tmp_path / "ds")
    receipt = w.register()

    def no_probe(probe: Any) -> None:
        w.boot.ms += 6_000
        w.ds.tick()

    result = collect_case_execution(
        _case("FC-05"),
        _request(w, "FC-05", receipt, "ATTACHED"),
        fk.fake_adapters(w, receipt),
        drive=no_probe,
    )
    assert result.execution is None
    assert "the run made no admission probe" in result.problems
