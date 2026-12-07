"""D72 (D71-02, D71-04, D71-05): the coordinator's operation identity, the
protected final reading of P1's journal and the whole-run replay, on the
FC-08 run (real P1, broker and supervisor logic over fakes; synthetic
trust; temporary directories). Nothing here touches Docker, systemd,
tracefs or a network."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from support import e6_artifacts as art
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_fc08 as f08
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_adapters import UnavailableDispatchMonitor
from support.e6_coordinator import RunReport, run_e6
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_observations import DispatchMonitor, reseal, resign
from support.e6_p1_journal import P1Snapshot
from support.e6_replay import replay_export

V_SHA = "f" * 40


def _run(run: f08.FC08Run, **kw: Any) -> RunReport:
    return run_e6(
        run.spec,
        kw.pop("plan", run.plan),
        adapters=kw.pop("adapters", run.adapters),
        record_path=run.record_path,
        key=dsw.DS_KEY,
        facts=run.facts,
        preflight_ledger=run.ledger,
        clock=run.clock,
        finish=kw.pop("finish", run.finish),
        trust=SYNTHETIC_TRUST,
        **kw,
    )


def _has(verdict: Any, text: str) -> bool:
    return verdict is not None and any(text in r for r in verdict.reasons)


def _export(run: f08.FC08Run, report: RunReport, out: Path) -> Any:
    result = art.export_run(
        run.spec,
        report,
        record_path=run.record_path,
        facts=run.facts,
        directory=out,
        execution_sha=run.spec.execution_sha,
        approval_commit=V_SHA,
        clock_relations=fk.CLOCK_RELATIONS,
    )
    assert result.status == "complete", result.problems
    assert result.manifest is not None
    digest = str(result.manifest["manifest_sha256"])
    return replay_export(
        out,
        approved_spec_digest=run.spec.digest,
        execution_sha=run.spec.execution_sha,
        approval_commit=V_SHA,
        expected_digest=digest,
        key=dsw.DS_KEY,
        trust=SYNTHETIC_TRUST,
        preflight_ledger=run.ledger,  # D121 (D-13): the authority's out-of-VM record
    )


def _reader(run: f08.FC08Run, snapshot: Any) -> Any:
    class Reader(f08.JournalP1):
        def snapshot(self, dest: Path) -> Any:
            return snapshot(self, dest)

    return dataclasses.replace(run.adapters, p1_journal_reader=Reader(run.world.st))


def _phase(report: RunReport, phase: str) -> list[Any]:
    return [
        o
        for o in report.evidence.observations
        if o.kind == "lifecycle" and o.payload.get("phase") == phase
    ]


# ---------------------------------------------------------------- D71-02


def test_d71_02_fc08_approved_and_labelled_reserve_is_a_sandbox_run(tmp_path: Path) -> None:
    """The D71 counterexample: the approved slot AND the plan's label said
    reserve while the drive executed a sandbox run. D74 (D73-01): the
    sandbox start is refused AT the boundary, before it runs."""

    def reserve(doc: dict[str, Any]) -> None:
        for a in doc["population"]["allocations"]:
            if a["slot_id"] == "s-fc08":
                a.update(operation="reserve")

    run = f08.fc08_run(tmp_path / "run", standalone=True, change_doc=reserve)
    assert not hasattr(run.plan[0], "operation")
    report = _run(run)
    op = next(o for o in report.evidence.observations if o.slot_id == "s-fc08")
    assert op.payload["refused_at_boundary"][0][0] == "sandbox_run"
    assert run.world.monitor.refused[0][0] == "sandbox_run"
    assert report.verdict == e6.FAIL
    assert _has(report.acceptance, "the boundary refused")


def test_d71_02_an_uncontrolled_operation_is_refused_before_the_drive(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)

    class Elsewhere:
        def touch(self) -> None:
            return None

    partial = DispatchMonitor()  # a boundary that does not control sandbox runs
    partial.install(Elsewhere(), "touch", "reserve")
    adapters = dataclasses.replace(run.adapters, dispatch_monitor=partial)
    report = _run(run, adapters=adapters)
    assert report.verdict != e6.PASS
    assert run.world.monitor.refused == []  # the drive never reached the real boundary
    assert not [o for o in report.evidence.observations if o.slot_id == "s-fc08"]


def test_d71_02_without_a_dispatch_boundary_nothing_dynamic_runs(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    adapters = dataclasses.replace(run.adapters, dispatch_monitor=UnavailableDispatchMonitor())
    try:
        report = _run(run, adapters=adapters)
    finally:
        run.close()  # D78 (D77-02): a BLOCKED run never finishes: its owner releases it
    assert report.verdict == "BLOCKED"
    assert "dispatch_monitor" in report.missing_adapters
    assert run.world.monitor.refused == []


# ---------------------------------------------------------------- D71-04


def test_d71_04_the_final_reading_is_inside_the_protected_finalization(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    report = _run(run)
    assert report.verdict == e6.PASS, report.as_dict()
    (final,) = _phase(report, "finalization")
    (reading,) = _phase(report, "final_reading")
    assert reading.status == "completed"
    assert final.started_ns <= reading.started_ns <= reading.completed_ns <= final.completed_ns
    assert final.payload["token"] is not None  # a protection was armed for it


def _failing_reader(run: f08.FC08Run, *, fire: bool = False) -> Any:
    def snapshot(self: Any, dest: Path) -> Any:
        if fire:  # the external stop intervenes during the reading
            run.run_adapter.fired_tokens.add(run.run_adapter.armed[-1])
        raise OSError("the journal could not be read")

    return _reader(run, snapshot)


def test_d71_04_a_failed_final_reading_alone_is_incomplete_not_lost(tmp_path: Path) -> None:
    """The D71 counterexample: the reading ran outside any protection and
    its exception escaped the run, so nothing was finalized or reported."""
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    report = _run(run, adapters=_failing_reader(run))  # never raises
    assert report.verdict == e6.UNCONFIRMED
    assert report.disposition == "ordinary_failure"
    (reading,) = _phase(report, "final_reading")
    assert reading.status == "unknown"
    assert "the final reading failed" in reading.payload["reasons"][0]
    assert _phase(report, "finalization")  # the run still finished and was sealed
    assert report.evidence.observations[-1].kind == "seal"


def test_d71_04_final_reading_failure_with_an_emergency_fails(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    report = _run(run, adapters=_failing_reader(run, fire=True))
    assert report.verdict == e6.FAIL
    assert report.disposition == "emergency"


def test_d71_04_an_oversized_final_reading_is_refused_and_recorded(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)

    def huge(self: Any, dest: Path) -> Any:
        return P1Snapshot(dest, "0" * (16 << 20), "tenant")

    report = _run(run, adapters=_reader(run, huge))
    assert report.verdict != e6.PASS
    (reading,) = _phase(report, "final_reading")
    assert reading.status == "unknown"


def test_d71_04_a_final_reading_past_the_deadline_is_refused(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)

    def slow(self: Any, dest: Path) -> Any:
        run.clock.t += 10_000.0  # returns long after every deadline
        return ()

    try:
        report = _run(run, adapters=_reader(run, slow))
    finally:
        run.close()  # D78 (D77-02): the finish is refused past the deadline: released here
    assert report.verdict != e6.PASS


def test_d71_04_failed_reading_plus_failed_cleanup_is_unsafe(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True, run_fail="cleanup")
    report = _run(run, adapters=_failing_reader(run))
    assert report.verdict != e6.PASS
    assert report.disposition in ("unsafe", "incomplete_recovery")


# ---------------------------------------------------------------- D71-05


@pytest.fixture
def passed(tmp_path: Path) -> tuple[f08.FC08Run, RunReport]:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    report = _run(run)
    assert report.verdict == e6.PASS, report.as_dict()
    return run, report


def _with_stream(report: RunReport, change: Any) -> RunReport:
    stream = reseal(change(list(report.evidence.observations)), SYNTHETIC_TRUST)
    return dataclasses.replace(
        report, evidence=dataclasses.replace(report.evidence, observations=stream)
    )


def test_d71_05_a_passing_run_replays_as_pass(tmp_path: Path, passed: Any) -> None:
    run, report = passed
    replay = _export(run, report, tmp_path / "out")
    assert replay.verdict is not None
    assert replay.verdict.result == e6.PASS, replay.verdict.reasons
    assert replay.verdict.values["clock"] == "validated"
    clocks = json.loads((tmp_path / "out" / art.CLOCKS).read_text())
    assert "observed" in clocks


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"total_ns": 1}, "not the approved ones"),
        ({"collector_now_ns": 10**18}, "invalid clock evidence"),
        ({"run_start_ns": None}, "invalid clock evidence"),
    ],
)
def test_d71_05_clock_substitution_is_never_pass(
    tmp_path: Path, passed: Any, change: dict[str, Any], why: str
) -> None:
    """The D71 counterexample: invalid clock evidence exported and replayed
    as PASS. The clock relation is now an observation the replay validates."""
    run, report = passed

    def edit(obs: list[Any]) -> list[Any]:
        return [
            resign(o, SYNTHETIC_TRUST, payload={**o.payload, **change})
            if o.kind == "lifecycle" and o.payload.get("phase") == "run"
            else o
            for o in obs
        ]

    replay = _export(run, _with_stream(report, edit), tmp_path / "out")
    assert replay.verdict is not None
    assert replay.verdict.result == e6.FAIL
    assert _has(replay.verdict, why), replay.verdict.reasons


@pytest.mark.parametrize("phase", ["finalization", "final_reading", "run"])
def test_d71_05_missing_lifecycle_evidence_is_never_pass(
    tmp_path: Path, passed: Any, phase: str
) -> None:
    run, report = passed

    def drop(obs: list[Any]) -> list[Any]:
        return [o for o in obs if not (o.kind == "lifecycle" and o.payload.get("phase") == phase)]

    if phase == "run":  # the export itself needs the observed clock relation
        bad = _with_stream(report, drop)
        result = art.export_run(
            run.spec, bad, record_path=run.record_path, facts=run.facts,
            directory=tmp_path / "out", execution_sha=run.spec.execution_sha,
            approval_commit=V_SHA, clock_relations=fk.CLOCK_RELATIONS,
        )  # fmt: skip
        assert result.status != "complete"
        return
    replay = _export(run, _with_stream(report, drop), tmp_path / "out")
    assert replay.verdict is not None
    assert replay.verdict.result != e6.PASS


@pytest.mark.parametrize("fail", ["emergency", "cleanup"])
def test_d71_05_emergency_and_failed_cleanup_never_replay_as_pass(
    tmp_path: Path, fail: str
) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True, run_fail=fail)
    report = _run(run)
    assert report.verdict != e6.PASS
    replay = _export(run, report, tmp_path / "out")
    assert replay.verdict is not None
    assert replay.verdict.result != e6.PASS
    assert replay.verdict.values["lifecycle"] != e6.PASS


def test_d71_05_an_unconfirmed_finalization_never_replays_as_pass(tmp_path: Path) -> None:
    """The D71 counterexample: an UNCONFIRMED finalization replayed as PASS
    (only a report comparison warned). The replay derives it now."""
    run = f08.fc08_run(tmp_path / "run", standalone=True)

    def finish() -> None:
        run.finish()
        raise RuntimeError("the supervisor's release could not be confirmed")

    report = _run(run, finish=finish)
    assert report.verdict == e6.UNCONFIRMED
    replay = _export(run, report, tmp_path / "out")
    assert replay.verdict is not None
    assert replay.verdict.result == e6.UNCONFIRMED
    assert replay.verdict.values["lifecycle"] == e6.UNCONFIRMED
    assert _has(replay.verdict, "lifecycle finalization")


def test_d71_05_invalid_clock_plus_failed_finalization(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)

    def finish() -> None:
        run.finish()
        raise RuntimeError("not confirmed")

    report = _run(run, finish=finish)

    def edit(obs: list[Any]) -> list[Any]:
        return [
            resign(o, SYNTHETIC_TRUST, payload={**o.payload, "total_ns": 7})
            if o.kind == "lifecycle" and o.payload.get("phase") == "run"
            else o
            for o in obs
        ]

    replay = _export(run, _with_stream(report, edit), tmp_path / "out")
    assert replay.verdict is not None
    assert replay.verdict.result == e6.FAIL  # the stronger of the two


def test_d71_05_the_report_is_never_the_authority(tmp_path: Path, passed: Any) -> None:
    run, report = passed
    lying = dataclasses.replace(
        report,
        verdict=e6.FAIL,
        disposition="emergency",
        acceptance=e6.Verdict(e6.FAIL, ("claimed",)),
    )
    replay = _export(run, lying, tmp_path / "out")
    assert replay.verdict is not None
    assert replay.verdict.result == e6.PASS  # derived from the evidence ...
    assert any("the report says" in p for p in replay.problems)  # ... compared only
    _ = trust  # the formal binding of this export: test_d72_a_formal (D71-08)
