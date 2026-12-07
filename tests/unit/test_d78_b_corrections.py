"""D78: the B-specific corrections of the D77 preliminary review.

- D77-01 (MEDIUM): the finalization ORDER. D76 checked only timestamp
  containment; under a frozen (or coarse) clock every timestamp is equal
  and the ORIGINAL D75-C counterexample -- the final reading recorded
  after the finalization completed -- was PASS. The authenticated record
  order is now checked as well: every final reading (its lifecycle and
  each final P1 outcome) after every case and judged lifecycle record,
  each final P1 outcome before its reading's completion record, and all
  of them before the finalization's completion record.
- D77-02 (LOW, B part): the BLOCKED and deadline-rejection runs of
  test_d72_b_lifecycle left the FC-08 world (P1's journal) open.
- D77-03 (LOW): exceptional finalization. A failure inside the dynamic
  operation's finalization (``flush``) was followed by a SECOND flush that
  failed on the already-closed authorization and replaced the original
  failure; a failing final-reading observation skipped the run's finish;
  a failing seal skipped the world's release.
"""

from __future__ import annotations

import dataclasses
import importlib
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from support import e6_coordinator as coord
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_fc08 as f08
from support import supervisor_world as dsw
from support.e6_cases import accept_e6
from support.e6_coordinator import RunReport, run_e6
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_lifecycle import _finalization_order, lifecycle_verdict, whole_run_verdict
from support.e6_observations import ObservationError, reseal, resign
from support.sqlite_tracking import ConnectionTracker, tracked_connections


def _run(run: f08.FC08Run, **kw: Any) -> RunReport:
    return run_e6(
        run.spec, run.plan, adapters=kw.pop("adapters", run.adapters),
        record_path=run.record_path, key=dsw.DS_KEY, facts=run.facts,
        preflight_ledger=run.ledger, clock=run.clock,
        finish=kw.pop("finish", run.finish), trust=SYNTHETIC_TRUST, **kw,
    )  # fmt: skip


@pytest.fixture
def tracker() -> Iterator[ConnectionTracker]:
    with tracked_connections() as t:
        try:
            yield t
        finally:
            t.close_all()


@pytest.fixture
def passed(tmp_path: Path) -> tuple[f08.FC08Run, RunReport]:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    report = _run(run)
    assert report.verdict == e6.PASS, report.as_dict()
    return run, report


def _phase(o: Any, phase: str) -> bool:
    return bool(o.kind == "lifecycle" and o.payload.get("phase") == phase)


def _final_reading(o: Any) -> bool:
    return _phase(o, "final_reading") or (o.kind == "p1_outcome" and o.payload.get("final") is True)


def _reordered(obs: list[Any], order: list[Any]) -> tuple[Any, ...]:
    """The same observations, timestamps UNCHANGED, recorded in another
    order (re-numbered and re-sealed by the synthetic trust)."""
    assert sorted(id(o) for o in order) == sorted(id(o) for o in obs if o.kind != "seal")
    return tuple(reseal([*order, *(o for o in obs if o.kind == "seal")], SYNTHETIC_TRUST))


def _verdicts(run: f08.FC08Run, report: RunReport, stream: tuple[Any, ...]) -> tuple[Any, Any]:
    life = lifecycle_verdict(run.spec, [o for o in stream if o.kind != "seal"])
    evidence = dataclasses.replace(report.evidence, observations=stream)
    return life, whole_run_verdict(accept_e6(run.spec, evidence, trust=SYNTHETIC_TRUST), life)


def _equal_timestamps(obs: list[Any]) -> int:
    stamps = {
        t
        for o in obs
        if o.kind in ("lifecycle", "p1_outcome")
        for t in (o.started_ns, o.completed_ns)
    }
    assert len(stamps) == 1, stamps  # a frozen clock: every timestamp is the same
    stamp: int = stamps.pop()
    return stamp


# ---------------------------------------------------------------- D77-01


def test_d77_01_the_original_ordering_only_counterexample_is_never_pass(passed: Any) -> None:
    """The D75-C counterexample WITHOUT changing any timestamp: the final
    reading and the final P1 outcome recorded after the finalization's
    completion record. Every timestamp lies inside the finalization, so
    the D76 (timestamp-only) check was PASS."""
    run, report = passed
    obs = list(report.evidence.observations)
    _equal_timestamps(obs)
    body = [o for o in obs if o.kind != "seal"]
    order = [o for o in body if not _final_reading(o)] + [o for o in body if _final_reading(o)]
    life, whole = _verdicts(run, report, _reordered(obs, order))
    assert life.result == e6.FAIL, life
    assert any("after the finalization's completion record" in r for r in life.reasons)
    assert whole.result == e6.FAIL


@pytest.mark.parametrize("moved", ["p1_outcome", "final_reading"])
def test_d77_01_equal_timestamps_with_a_reading_before_the_case_record(
    passed: Any, moved: str
) -> None:
    """Equal timestamps, wrong order: a final reading recorded BEFORE the
    case lifecycle it must follow."""
    run, report = passed
    obs = list(report.evidence.observations)
    _equal_timestamps(obs)
    body = [o for o in obs if o.kind != "seal"]
    early = next(
        o
        for o in body
        if (o.kind == "p1_outcome" if moved == "p1_outcome" else _phase(o, "final_reading"))
    )
    case = next(o for o in body if _phase(o, "case"))
    order: list[Any] = []
    for o in body:
        if o is early:
            continue
        if o is case:
            order.append(early)
        order.append(o)
    life, whole = _verdicts(run, report, _reordered(obs, order))
    assert life.result == e6.FAIL, life
    assert any("before a case or judged lifecycle record" in r for r in life.reasons)
    assert whole.result == e6.FAIL


def test_d77_01_equal_timestamps_with_the_outcome_after_its_reading(passed: Any) -> None:
    """The final P1 outcome is read BY the final reading: recorded after the
    reading's completion record it is not that reading's outcome."""
    run, report = passed
    obs = list(report.evidence.observations)
    _equal_timestamps(obs)
    body = [o for o in obs if o.kind != "seal"]
    outcome = next(o for o in body if o.kind == "p1_outcome")
    reading = next(o for o in body if _phase(o, "final_reading"))
    order: list[Any] = []
    for o in body:
        if o is outcome:
            continue
        order.append(o)
        if o is reading:
            order.append(outcome)
    life, _ = _verdicts(run, report, _reordered(obs, order))
    assert life.result == e6.FAIL, life
    assert any("after its final reading's completion record" in r for r in life.reasons)


def test_d77_01_correct_ordering_with_equal_timestamps_is_pass(passed: Any) -> None:
    """The valid positive: every timestamp equal, the recorded order right."""
    run, report = passed
    obs = list(report.evidence.observations)
    _equal_timestamps(obs)
    life, whole = _verdicts(run, report, tuple(obs))
    assert life.result == e6.PASS, life
    assert whole.result == e6.PASS
    seq = {o.seq: o for o in obs}
    case = max(s for s, o in seq.items() if _phase(o, "case"))
    fin = next(s for s, o in seq.items() if _phase(o, "finalization"))
    reads = [s for s, o in seq.items() if _final_reading(o)]
    assert reads
    assert all(case < s < fin for s in reads)


def _ticking(step: float) -> Any:
    def tick(self: Any) -> float:
        self.t += step
        return float(self.t)

    return tick


def test_d77_01_a_valid_run_on_an_advancing_clock_is_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    monkeypatch.setattr(fk.FakeClock, "__call__", _ticking(0.001))
    report = _run(run)
    monkeypatch.undo()
    assert run.clock.t > 0.01  # the clock genuinely advanced
    obs = list(report.evidence.observations)
    stamps = {o.completed_ns for o in obs if o.kind == "lifecycle"}
    assert len(stamps) > 1  # not equal timestamps
    life = lifecycle_verdict(run.spec, [o for o in obs if o.kind != "seal"])
    assert life.result == e6.PASS, life
    assert report.verdict == e6.PASS, report.as_dict()


def test_d77_01_advancing_clock_with_a_reading_moved_after_the_finalization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With an advancing clock the timestamps of the moved reading stay
    inside the finalization; the order alone refuses it."""
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    monkeypatch.setattr(fk.FakeClock, "__call__", _ticking(0.001))
    report = _run(run)
    monkeypatch.undo()
    obs = list(report.evidence.observations)
    body = [o for o in obs if o.kind != "seal"]
    order = [o for o in body if not _final_reading(o)] + [o for o in body if _final_reading(o)]
    life, whole = _verdicts(run, report, _reordered(obs, order))
    assert life.result == e6.FAIL
    assert whole.result == e6.FAIL


def _o(seq: int, kind: str, phase: str = "", final: bool | None = None) -> Any:
    payload: dict[str, Any] = {"phase": phase} if phase else {}
    if final is not None:
        payload["final"] = final
    return SimpleNamespace(seq=seq, kind=kind, payload=payload, started_ns=5, completed_ns=5)


def test_d77_01_judged_records_are_ordered_too() -> None:
    """Bounded synthetic fixture: a judged lifecycle recorded after the
    final reading (equal timestamps) is refused; before it, accepted."""
    fin = _o(9, "lifecycle", "finalization")
    reading = _o(7, "lifecycle", "final_reading")
    outcome = _o(6, "p1_outcome", final=True)
    late_judged = _o(8, "lifecycle", "judged")
    life = [_o(1, "lifecycle", "case"), late_judged, reading, fin]
    out = _finalization_order(fin, life, [*life, outcome])
    assert any("before a case or judged lifecycle record" in r for r in out), out
    good = [_o(1, "lifecycle", "case"), _o(2, "lifecycle", "judged"), reading, fin]
    assert _finalization_order(fin, good, [*good, outcome]) == []


def test_d77_01_time_containment_is_kept(passed: Any) -> None:
    """The D76 timestamp containment still holds with the right order."""
    run, report = passed
    obs = list(report.evidence.observations)
    fin = next(o for o in obs if _phase(o, "finalization"))
    changed = [
        resign(o, SYNTHETIC_TRUST, completed_ns=fin.completed_ns + 1)
        if _phase(o, "final_reading") else o
        for o in obs
    ]  # fmt: skip
    stream = tuple(reseal(changed, SYNTHETIC_TRUST))
    life = lifecycle_verdict(run.spec, [o for o in stream if o.kind != "seal"])
    assert life.result == e6.FAIL


# ---------------------------------------------------------------- D77-02 (B)


@pytest.mark.parametrize(
    "name",
    [
        "test_d71_02_without_a_dispatch_boundary_nothing_dynamic_runs",
        "test_d71_04_a_final_reading_past_the_deadline_is_refused",
    ],
)
def test_d77_02_the_blocked_and_deadline_runs_close_every_connection(
    tmp_path: Path, tracker: ConnectionTracker, name: str
) -> None:
    test = getattr(importlib.import_module("test_d72_b_lifecycle"), name)
    test(tmp_path)
    assert tracker.opened
    assert tracker.still_open() == []


def test_d77_02_the_world_closes_once_and_is_idempotent(
    tmp_path: Path, tracker: ConnectionTracker
) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    run.close()
    run.close()  # a second release is a no-op, never an error
    assert tracker.still_open() == []


# ---------------------------------------------------------------- D77-03


def _failing_resolve(run: f08.FC08Run, calls: list[str]) -> list[Any]:
    def plan_with(p: Any) -> Any:
        if p.resolve is None:
            return p
        real = p.resolve

        def resolve(attempt: str) -> Any:
            calls.append(attempt)
            if len(calls) == 1:  # the dynamic operation's finalization
                raise RuntimeError("synthetic: the created receipt could not be resolved")
            return real(attempt)

        return dataclasses.replace(p, resolve=resolve)

    return [plan_with(p) for p in run.plan]


def test_d77_03_a_failing_operation_finalization_keeps_its_original_failure(
    tmp_path: Path, tracker: ConnectionTracker
) -> None:
    """Before: the failed flush was repeated by the drive's clean-up; the
    second flush failed on the closed authorization ("no authorization is
    open") and REPLACED the original failure in the report."""
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    calls: list[str] = []
    report = run_e6(
        run.spec, _failing_resolve(run, calls), adapters=run.adapters,
        record_path=run.record_path, key=dsw.DS_KEY, facts=run.facts,
        preflight_ledger=run.ledger, clock=run.clock,
        finish=run.finish, trust=SYNTHETIC_TRUST,
    )  # fmt: skip
    row = next(o for o in report.outcomes if o.case_id == "FC-08")
    text = " ".join(row.reasons)
    assert "could not be resolved" in text, row.reasons  # the ORIGINAL failure
    assert "no authorization is open" not in text  # never replaced by a repetition
    assert run.world.monitor.active is None  # the authorization is closed
    assert report.verdict != e6.PASS  # the operation was never observed: incomplete
    assert row.status != "collected"
    assert tracker.still_open() == []  # the run still finished: the world released


def test_d77_03_a_failing_drive_and_finalization_keep_both_reasons(
    tmp_path: Path, tracker: ConnectionTracker
) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    calls: list[str] = []
    plan = _failing_resolve(run, calls)

    def failing_drive(probe: Any) -> None:
        raise RuntimeError("synthetic: the drive failed")

    plan = [dataclasses.replace(p, drive=failing_drive) if p.resolve else p for p in plan]
    report = run_e6(
        run.spec, plan, adapters=run.adapters,
        record_path=run.record_path, key=dsw.DS_KEY, facts=run.facts,
        preflight_ledger=run.ledger, clock=run.clock,
        finish=run.finish, trust=SYNTHETIC_TRUST,
    )  # fmt: skip
    row = next(o for o in report.outcomes if o.case_id == "FC-08")
    text = " ".join(row.reasons)
    assert text.index("the drive failed") < text.index("could not be resolved"), row.reasons
    assert "no authorization is open" not in text
    assert len(calls) >= 1
    assert report.verdict != e6.PASS
    assert run.world.monitor.active is None
    assert tracker.still_open() == []


def test_d77_03_a_failing_final_reading_observation_still_finishes_the_run(
    tmp_path: Path, tracker: ConnectionTracker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before: the finalization's reading lifecycle could not be observed,
    and the run's finish (seal, release) was skipped."""
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    real = coord.observe_lifecycle  # type: ignore[attr-defined]

    def failing(collector: Any, name: str, **kw: Any) -> Any:
        if name == "final_reading":
            raise ObservationError("synthetic: the reading lifecycle could not be observed")
        return real(collector, name, **kw)

    monkeypatch.setattr(coord, "observe_lifecycle", failing)
    finished: list[int] = []
    real_finish = run.finish

    def finish() -> None:
        finished.append(1)
        real_finish()

    report = _run(run, finish=finish)
    assert finished == [1]  # finished exactly once
    assert report.verdict != e6.PASS
    assert report.acceptance is not None
    assert any("could not be observed" in r for r in report.acceptance.reasons), report.acceptance
    assert tracker.still_open() == []


def test_d77_03_a_failing_seal_still_releases_the_world(
    tmp_path: Path, tracker: ConnectionTracker, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)

    def seal(scope: Any) -> None:
        raise OSError("synthetic: the seal could not be written")

    monkeypatch.setattr(run.world.writer, "seal", seal)
    with pytest.raises(OSError, match="seal could not be written"):
        run.finish()
    assert tracker.still_open() == []  # broker, supervisor and P1's journal released
    run.finish()  # a repeated finish is a no-op: nothing sealed or released twice
    assert tracker.still_open() == []


def test_d77_03_a_valid_run_finishes_once(tmp_path: Path, tracker: ConnectionTracker) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    report = _run(run)
    assert report.verdict == e6.PASS, report.as_dict()
    assert tracker.still_open() == []
