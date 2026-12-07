"""D79-F: the remaining D79 finding (D79-01, LOW) on B.

D79-01: the collection is interrupted BEFORE the drive (its failure is
caught by ``collect_case_execution`` and reported in its problems; the
collection returns), so the dynamic operation's finalization runs only
after the collection, in ``_run_one``. When that finalization ALSO
failed, its exception left ``_run_one`` and REPLACED the collection's own
failure: the report kept only the secondary failure.

Bounded synthetic fixtures only (the FC-08 standalone run): the
pre-drive failure is FC-08's fault adapter refusing to apply its fault;
the finalization failure is the created receipt's resolution, which runs
only inside the operation's finalization on this path.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_fc08 as f08
from support import supervisor_world as dsw
from support.e6_coordinator import RunReport, run_e6
from support.e6_harness import SYNTHETIC_TRUST
from support.sqlite_tracking import ConnectionTracker, tracked_connections

PRE_DRIVE = "synthetic: the fault could not be applied"
FINALIZATION = "synthetic: the created receipt could not be resolved"


@pytest.fixture
def tracker() -> Iterator[ConnectionTracker]:
    with tracked_connections() as t:
        try:
            yield t
        finally:
            t.close_all()


@dataclasses.dataclass
class _FailingFault:
    """FC-08's fault adapter, failing to APPLY (before the drive); its
    restore (the recovery) is the real one."""

    real: Any

    def apply(self, fault: str, target: str) -> None:
        raise RuntimeError(PRE_DRIVE)

    def restore(self, fault: str, target: str) -> None:
        self.real.restore(fault, target)

    def is_active(self, fault: str, target: str) -> bool:
        return bool(self.real.is_active(fault, target))


@dataclasses.dataclass
class _Observed:
    """Counts of what the run did: the operation's authorization closes
    (its finalization attempts), the receipt resolutions, the finishes."""

    closes: list[str] = dataclasses.field(default_factory=list)
    resolves: list[str] = dataclasses.field(default_factory=list)
    finishes: int = 0


def _run(
    run: f08.FC08Run,
    seen: _Observed,
    monkeypatch: pytest.MonkeyPatch,
    *,
    pre_drive: bool,
    finalization: bool,
) -> RunReport:
    monitor = run.adapters.dispatch_monitor
    real_close = monitor.close

    def close() -> Any:
        auth = real_close()
        seen.closes.append(auth.invocation_id)
        return auth

    monkeypatch.setattr(monitor, "close", close)

    def plan_with(p: Any) -> Any:
        if p.resolve is None:
            return p
        real = p.resolve

        def resolve(attempt: str) -> Any:
            seen.resolves.append(attempt)
            if finalization:
                raise RuntimeError(FINALIZATION)
            return real(attempt)

        return dataclasses.replace(p, resolve=resolve)

    adapters = run.adapters
    if pre_drive:
        adapters = dataclasses.replace(
            adapters, fault_adapter=_FailingFault(adapters.fault_adapter)
        )
    real_finish = run.finish

    def finish() -> None:
        seen.finishes += 1
        real_finish()

    return run_e6(
        run.spec, [plan_with(p) for p in run.plan], adapters=adapters,
        record_path=run.record_path, key=dsw.DS_KEY, facts=run.facts,
        preflight_ledger=run.ledger, clock=run.clock,
        finish=finish, trust=SYNTHETIC_TRUST,
    )  # fmt: skip


def _row(report: RunReport) -> Any:
    return next(o for o in report.outcomes if o.case_id == "FC-08")


def _unobserved(report: RunReport) -> list[str]:
    seals = [o for o in report.evidence.observations if o.kind == "seal"]
    assert len(seals) == 1
    return list(seals[0].payload.get("unobserved") or [])


OPERATION = "inv-s-fc08"


def test_d79_01_valid_run_finalizes_the_operation_once(
    tmp_path: Path, tracker: ConnectionTracker, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    seen = _Observed()
    report = _run(run, seen, monkeypatch, pre_drive=False, finalization=False)
    assert report.verdict == e6.PASS, report.as_dict()
    assert seen.closes.count(OPERATION) == 1  # the operation's finalization: once
    assert seen.finishes == 1
    assert _unobserved(report) == []
    assert run.world.monitor.active is None
    assert tracker.still_open() == []


def test_d79_01_a_pre_drive_failure_alone_is_reported_and_finalized_once(
    tmp_path: Path, tracker: ConnectionTracker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Single failure: the collection is interrupted before the drive; the
    operation (nothing dispatched) is still finalized once and observed."""
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    seen = _Observed()
    report = _run(run, seen, monkeypatch, pre_drive=True, finalization=False)
    row = _row(report)
    assert row.reasons[0] == f"collection interrupted: RuntimeError: {PRE_DRIVE}", row.reasons
    assert not any("finalization failed" in r for r in row.reasons), row.reasons
    assert row.status != "collected"
    assert report.verdict != e6.PASS  # fail-closed
    assert seen.closes.count(OPERATION) == 1
    assert len(seen.resolves) == 1  # the finalization's resolution, once
    assert _unobserved(report) == []  # the reserved invocation was observed
    assert seen.finishes == 1
    assert run.world.monitor.active is None
    assert tracker.still_open() == []


def test_d79_01_pre_drive_and_finalization_failures_are_both_kept_separately(
    tmp_path: Path, tracker: ConnectionTracker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Combined failure (the D79-01 counterexample). Before D79-F the report
    kept ONLY the finalization's failure: the collection's own was lost."""
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    seen = _Observed()
    report = _run(run, seen, monkeypatch, pre_drive=True, finalization=True)
    row = _row(report)
    reasons = list(row.reasons)
    original = f"collection interrupted: RuntimeError: {PRE_DRIVE}"
    secondary = f"the dynamic operation's finalization failed: RuntimeError: {FINALIZATION}"
    # the ORIGINAL failure stays available, first, unchanged
    assert reasons[0] == original, reasons
    # the secondary failure is recorded SEPARATELY, after it
    assert secondary in reasons, reasons
    assert reasons.index(original) < reasons.index(secondary)
    assert not any("no authorization is open" in r for r in reasons)
    # the operation was never observed: the collection is incomplete
    assert "the dynamic operation s-fc08 was not observed" in reasons
    assert row.status != "collected"
    assert report.verdict != e6.PASS
    assert report.acceptance is not None
    assert report.acceptance.result == e6.FAIL
    assert "1 reserved invocations were never observed" in report.acceptance.reasons
    assert _unobserved(report) == [OPERATION]
    # single-shot finalization, the authorization closed, resources released
    assert seen.closes.count(OPERATION) == 1
    assert len(seen.resolves) == 1
    assert seen.finishes == 1
    assert run.world.monitor.active is None
    assert tracker.still_open() == []
