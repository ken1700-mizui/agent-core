"""W10 (provisional): the whole-run coordinator on a synthetic run (fake
adapters, the real supervisor logic, fake cgroups and clocks)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import AttemptId, ReceiptId
from support import builders as b
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_harness as harness
from support import supervisor_world as dsw
from support.e6_adapters import AdapterSet
from support.e6_coordinator import BLOCKED, PlannedCase, RunReport, run_e6
from support.e6_evidence import FAIL, PASS, UNCONFIRMED
from support.e6_trace import CpuStats


def _run(c: fk.CoordinatedRun, plan: Any = None, adapters: Any = None) -> RunReport:
    return run_e6(
        c.spec,
        c.plan if plan is None else plan,
        adapters=c.adapters if adapters is None else adapters,
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        clock=c.clock,
        finish=c.finish,
    )


def _status(report: RunReport) -> dict[str, str]:
    return {o.case_id: o.status for o in report.outcomes}


def test_the_whole_synthetic_run_passes(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    report = _run(c)
    assert report.verdict == PASS, report.as_dict()
    assert _status(report) == {"FC-05": "collected", "J-01": "collected", "C-01": "collected"}
    assert c.run_adapter.calls.count("arm") == 3  # one protected lifecycle per case
    assert all(o.cleanup_verified for o in report.outcomes)


def test_a_missing_adapter_blocks_before_anything_runs(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    report = _run(c, adapters=AdapterSet(fault_adapter=fk.FakeFaults(c.world)))
    assert report.verdict == BLOCKED
    assert "run_adapter" in report.missing_adapters
    assert not any(e.get("kind") == "register" for e in c.world.ds.record_entries())


def test_an_altered_spec_runs_nothing(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    object.__setattr__(c.spec, "run_id", "run-other")
    report = _run(c)
    assert report.verdict == FAIL
    assert report.outcomes == ()


def test_a_case_never_planned_is_reported_missing(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    report = _run(c, plan=c.plan[:2])
    assert report.verdict != PASS
    assert _status(report)["C-01"] == "missing"


def test_a_duplicate_plan_entry_is_never_executed(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    report = _run(c, plan=[*c.plan, c.plan[2]])
    assert report.verdict == FAIL
    assert [o.status for o in report.outcomes if o.case_id == "C-01"] == ["duplicate", "duplicate"]


def test_an_entry_outside_the_manifest_is_unexpected(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    stray = dataclasses.replace(
        c.plan[2], request=dataclasses.replace(c.plan[2].request, receipt="rcp-not-approved")
    )
    report = _run(c, plan=[*c.plan, stray])
    assert report.verdict == FAIL
    assert any(o.status == "unexpected" for o in report.outcomes)


@pytest.mark.parametrize(
    ("fail", "status"),
    [
        ("arm", "failed"),  # partial preparation: the arm's outcome is unknown
        ("limits", "failed"),
        ("slow", "failed"),  # the preparation exhausted the time budget
        ("cleanup", "failed"),
        ("disarm", "failed"),
        ("emergency", "emergency"),
    ],
)
def test_every_lifecycle_failure_is_an_outcome(tmp_path: Path, fail: str, status: str) -> None:
    c = fk.coordinated_run(tmp_path / "ds", run_fail=fail)
    report = _run(c)
    assert report.verdict == FAIL, report.as_dict()
    assert {o.status for o in report.outcomes} == {status}


def test_an_emergency_intervention_never_establishes_the_deadline(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds", run_fail="emergency")
    report = _run(c)
    assert report.verdict == FAIL
    for o in report.outcomes:
        assert o.status == "emergency"
        assert any("not by the supervisor" in r for r in o.reasons)


def test_one_failed_case_is_never_hidden_by_the_others(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")

    def interrupted(probe: Any) -> None:
        raise RuntimeError("synthetic: the collection was interrupted")

    plan = [dataclasses.replace(c.plan[0], drive=interrupted), *c.plan[1:]]
    report = _run(c, plan=plan)
    assert report.verdict == FAIL
    assert _status(report) == {"FC-05": "failed", "J-01": "collected", "C-01": "collected"}


def test_the_report_holds_every_outcome(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    doc = _run(c, plan=[c.plan[0], c.plan[0]]).as_dict()
    assert {o["status"] for o in doc["outcomes"]} == {"duplicate", "missing"}
    assert len(doc["outcomes"]) == 4  # two duplicates and two missing: none dropped


# ---------------------------------------------------------------- D65 gaps -> D67 rejections


def test_d65_gap_an_unevaluated_receipt_of_an_executed_case(tmp_path: Path) -> None:
    """D65 ``accept_e6`` reconciled case IDS, not receipts: a second FC-05
    receipt left with an UNCONFIRMED stop and never evaluated was PASS
    (the gap). D67 (D66-02): ``accept_e6`` ITSELF reconciles receipts, so
    the same adversarial run is never PASS -- not only through the
    coordinator."""
    extra, attempt = b.new_id(ReceiptId), b.new_id(AttemptId)

    def add(doc: dict[str, Any]) -> None:
        doc["manifest"]["receipts"][str(extra)] = {
            "attempt_id": str(attempt),
            "case_id": "FC-05",
            "expect": "fault_case",
        }

    c = fk.coordinated_run(tmp_path / "ds", change_doc=add)

    def prepare_c01() -> None:
        assert c.plan[2].prepare is not None
        c.plan[2].prepare()
        c.world.register("attached", receipt=extra, attempt=attempt)
        c.world.cg.fail_populated.add(fk.target_of(str(extra)))  # its stop stays unconfirmed

    plan = [*c.plan[:2], dataclasses.replace(c.plan[2], prepare=prepare_c01)]
    report = _run(c, plan=plan)
    assert report.acceptance is not None
    assert report.acceptance.result == UNCONFIRMED  # D67: accept_e6 sees the receipt
    assert any(str(extra) in r and "not executed" in r for r in report.acceptance.reasons)
    assert report.verdict == UNCONFIRMED  # the coordinator: it was never planned
    assert {(o.receipt, o.status) for o in report.outcomes} >= {(str(extra), "missing")}
    events = e6.load_record(c.world.path, dsw.DS_KEY, c.spec.manifest)
    last = [e.get("state") for e in events if e.get("receipt_id") == str(extra)][-1]
    assert last in ("KILL_REQUESTED", "KILL_UNCONFIRMED")  # an unconfirmed stop, unjudged


def test_d65_gap_a_duplicate_trace_window_id_hides_an_incomplete_one(tmp_path: Path) -> None:
    """D65 ``accept_e6`` keyed trace windows by id: the last of two windows
    with one id was the one judged (the gap). D67 (D66-02): a duplicated
    window id FAILS in ``accept_e6`` whichever order; the coordinator still
    never lets two planned cases share a window id."""
    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    (good,) = evidence.traces
    broken = harness.complete_window(spec.run_id, good.receipt, good.cgroup_id)
    broken.collector.stats[0] = CpuStats(9, 0, 0, 1)  # buffered entries never read
    assert broken.collector.complete().result != PASS
    hidden = dataclasses.replace(evidence, traces=(broken, good))
    assert cases.accept_e6(spec, hidden).result == FAIL  # D67: no longer hidden
    shown = dataclasses.replace(evidence, traces=(good, broken))
    assert cases.accept_e6(spec, shown).result == FAIL
    c = fk.coordinated_run(tmp_path / "coord")
    same = [
        dataclasses.replace(p, request=dataclasses.replace(p.request, window_id="w-same"))
        for p in c.plan
    ]
    report = _run(c, plan=same)
    assert {o.status for o in report.outcomes} == {"duplicate"}


def test_planned_case_is_immutable() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        PlannedCase.__setattr__(PlannedCase(None, lambda p: None), "drive", None)  # type: ignore[arg-type]
