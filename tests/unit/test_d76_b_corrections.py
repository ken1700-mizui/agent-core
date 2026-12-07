"""D76 (D75-C): the B-specific corrections, with bounded synthetic
regressions built from Claude Code B's reproductions (reviews/d75c,
RECOVERED copies) and the developer verification's additional findings.

- D75C-01: the lifecycle contract -- only the approved phases, each name
  of its phase, protection where the phase needs it, coherent intervals.
- D75C-02: a verified bundle's evidence is the replay's OWN retained copy,
  bound by content; a replay without a work directory returns no evidence
  that points at deleted files.
- D75C-03: a dynamic operation's authorization is closed on every exit
  path, including a failure before its drive.
- D75C-04: an admission probe reserves its observation before dispatching
  and is never dispatched without a controlled boundary.
- D75C-05: the final reading lies within the finalization, which follows
  every case and judged execution.
- D75C-06: an advancing clock is a valid run; lifecycle starts are on the
  collector's clock.
"""

from __future__ import annotations

import dataclasses
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agent_core.types.ids import ReceiptId
from support import builders as b
from support import e6_artifacts as art
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_fc08 as f08
from support import e6_replay as replay
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_cases import Probe, accept_e6, binding_of
from support.e6_coordinator import BLOCKED, RunReport, run_e6
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_identity import TrustAnchor
from support.e6_lifecycle import lifecycle_verdict, whole_run_verdict
from support.e6_observations import (
    Binding,
    CollectorTrust,
    DispatchMonitor,
    DispatchRefusedError,
    Limits,
    ObservationError,
    TrustedCollector,
    reseal,
    resign,
    verify_stream,
)
from support.e6_probes import AllocationProber, ProbeAuthorizationError

V_SHA = "f" * 40
ANCHOR = trust.OwnerAnchor("anchor-synthetic", b"synthetic-owner-anchor-key-d76-b")


def _run(run: f08.FC08Run, **kw: Any) -> RunReport:
    return run_e6(
        run.spec, run.plan, adapters=kw.pop("adapters", run.adapters),
        record_path=run.record_path, key=dsw.DS_KEY, facts=run.facts,
        preflight_ledger=kw.pop("preflight_ledger", run.ledger), clock=run.clock,
        finish=run.finish, trust=SYNTHETIC_TRUST, **kw,
    )  # fmt: skip


@pytest.fixture
def passed(tmp_path: Path) -> tuple[f08.FC08Run, RunReport]:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    report = _run(run)
    assert report.verdict == e6.PASS, report.as_dict()
    return run, report


def _body(report: RunReport) -> list[Any]:
    return list(report.evidence.observations)  # the seal kept: it is re-sealed


def _life(spec: Any, obs: list[Any]) -> e6.Verdict:
    stream = reseal(obs, SYNTHETIC_TRUST)
    return lifecycle_verdict(spec, [o for o in stream if o.kind != "seal"])


def _phase(o: Any, phase: str) -> bool:
    return bool(o.kind == "lifecycle" and o.payload.get("phase") == phase)


def _bounds(obs: list[Any]) -> tuple[int, int]:
    p = next(o for o in obs if _phase(o, "run")).payload
    deadline = p["run_start_ns"] + (p["collector_now_ns"] - p["run_clock_now_ns"]) + p["total_ns"]
    return deadline - p["finalization_ns"], deadline


# ---------------------------------------------------------------- D75C-01


def test_d75c_01_a_relabelled_unprotected_late_case_is_never_pass(passed: Any) -> None:
    """Claude B's counterexample: the case lifecycle relabelled "x", its
    protection removed, ended after the work limit -- the verdict was PASS."""
    run, report = passed
    obs = _body(report)
    work_limit, _ = _bounds(obs)
    changed = [
        resign(o, SYNTHETIC_TRUST, completed_ns=work_limit + 1, payload={
            **o.payload, "phase": "x", "token": None, "emergency": None, "protection": {}})
        if _phase(o, "case") else o
        for o in obs
    ]  # fmt: skip
    verdict = _life(run.spec, changed)
    assert verdict.result == e6.FAIL, verdict
    assert any("not an approved lifecycle phase" in r for r in verdict.reasons)


@pytest.mark.parametrize("phase", ["judged", "finalization", "final_reading", "run2", ""])
def test_d75c_01_a_name_must_be_of_its_phase(passed: Any, phase: str) -> None:
    run, report = passed
    changed = [
        resign(o, SYNTHETIC_TRUST, payload={**o.payload, "phase": phase})
        if _phase(o, "case") else o
        for o in _body(report)
    ]  # fmt: skip
    assert _life(run.spec, changed).result == e6.FAIL


@pytest.mark.parametrize("phase", ["case", "finalization"])
def test_d75c_01_missing_protection_is_never_pass(passed: Any, phase: str) -> None:
    run, report = passed
    changed = [
        resign(o, SYNTHETIC_TRUST, payload={**o.payload, "protection": {}})
        if _phase(o, phase) else o
        for o in _body(report)
    ]  # fmt: skip
    assert _life(run.spec, changed).result != e6.PASS


def test_d75c_01_an_inverted_interval_is_never_pass(passed: Any) -> None:
    run, report = passed
    changed = [
        resign(o, SYNTHETIC_TRUST, started_ns=o.completed_ns + 1) if _phase(o, "case") else o
        for o in _body(report)
    ]
    verdict = _life(run.spec, changed)
    assert verdict.result == e6.FAIL
    assert any("interval" in r for r in verdict.reasons)


def test_d75c_01_phase_plus_protection_plus_interval(passed: Any) -> None:
    """Combined: an unknown phase, no protection and an inverted interval
    on one lifecycle -- each is reported, the verdict FAIL."""
    run, report = passed
    changed = [
        resign(o, SYNTHETIC_TRUST, started_ns=o.completed_ns + 1, payload={
            **o.payload, "phase": "x", "protection": {}})
        if _phase(o, "case") else o
        for o in _body(report)
    ]  # fmt: skip
    verdict = _life(run.spec, changed)
    assert verdict.result == e6.FAIL
    assert any("phase" in r for r in verdict.reasons)
    assert any("interval" in r for r in verdict.reasons)


# ---------------------------------------------------------------- D75C-05


def _final_reading(o: Any) -> bool:
    return _phase(o, "final_reading") or (o.kind == "p1_outcome" and o.payload.get("final") is True)


def test_d75c_05_a_final_reading_after_the_finalization_is_never_pass(passed: Any) -> None:
    """Claude B's counterexample: the final reading moved after the
    finalization completed -- case, lifecycle and whole verdicts were PASS."""
    run, report = passed
    obs = _body(report)
    _, deadline = _bounds(obs)
    fin = next(o for o in obs if _phase(o, "finalization"))
    late = fin.completed_ns + 1
    assert late < deadline
    changed = [
        resign(o, SYNTHETIC_TRUST, started_ns=late, completed_ns=late)
        if _final_reading(o) else o
        for o in obs
    ]  # fmt: skip
    ordered = (
        [o for o in changed if not _final_reading(o) and o.kind != "seal"]
        + [o for o in changed if _final_reading(o)]
        + [o for o in changed if o.kind == "seal"]
    )
    stream = tuple(reseal(ordered, SYNTHETIC_TRUST))
    verdict = lifecycle_verdict(run.spec, [o for o in stream if o.kind != "seal"])
    assert verdict.result == e6.FAIL
    assert any("finalization" in r for r in verdict.reasons)
    evidence = dataclasses.replace(report.evidence, observations=stream)
    whole = whole_run_verdict(accept_e6(run.spec, evidence, trust=SYNTHETIC_TRUST), verdict)
    assert whole.result == e6.FAIL


def test_d75c_05_the_finalization_follows_every_execution(passed: Any) -> None:
    run, report = passed
    obs = _body(report)
    case = next(o for o in obs if _phase(o, "case"))
    changed = [
        resign(o, SYNTHETIC_TRUST, started_ns=case.completed_ns - 1)
        if _phase(o, "finalization") else o
        for o in obs
    ]  # fmt: skip
    verdict = _life(run.spec, changed)
    assert verdict.result == e6.FAIL
    assert any("before every" in r for r in verdict.reasons)


# ---------------------------------------------------------------- D75C-06


def _ticking(step: float) -> Any:
    def tick(self: Any) -> float:
        self.t += step
        return float(self.t)

    return tick


def test_d75c_06_an_advancing_clock_is_a_valid_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Claude B's reproduction (1 ms per reading) was FAIL: lifecycle starts
    were read on the run clock, the stream on the collector's."""
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    monkeypatch.setattr(fk.FakeClock, "__call__", _ticking(0.001))
    report = _run(run)
    monkeypatch.undo()
    assert run.clock.t > 0.01  # the clock genuinely advanced
    obs = report.evidence.observations
    stream = verify_stream(obs, SYNTHETIC_TRUST, binding_of(run.spec), 1 << 62)
    assert stream.contrary == ()
    assert stream.missing == ()
    assert lifecycle_verdict(run.spec, [o for o in obs if o.kind != "seal"]).result == e6.PASS
    assert report.verdict == e6.PASS, report.as_dict()


def test_d75c_06_advancing_clock_plus_a_late_final_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    monkeypatch.setattr(fk.FakeClock, "__call__", _ticking(0.001))
    report = _run(run)
    monkeypatch.undo()
    obs = _body(report)
    fin = next(o for o in obs if _phase(o, "finalization"))
    changed = [
        resign(o, SYNTHETIC_TRUST, completed_ns=fin.completed_ns + 1)
        if _phase(o, "final_reading") else o
        for o in obs
    ]  # fmt: skip
    assert _life(run.spec, changed).result == e6.FAIL


# ---------------------------------------------------------------- D75C-03


def test_d75c_03_a_failure_before_the_drive_closes_the_authorization(tmp_path: Path) -> None:
    """Claude B's counterexample: the fault adapter failed before the
    drive; the authorization stayed open and a later, unauthorized
    reservation was dispatched under it."""
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    monitor = run.adapters.dispatch_monitor

    def failing(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("synthetic fault-adapter failure before the drive")

    run.adapters.fault_adapter.apply = failing
    report = _run(run)
    assert report.verdict != e6.PASS
    assert monitor.active is None
    with pytest.raises(DispatchRefusedError):  # refused AT the boundary, before any effect
        run.world.ds.reserve(b.new_id(ReceiptId))
    # the invocation was observed (not left reserved): the stream is sealed clean
    stream = verify_stream(report.evidence.observations, SYNTHETIC_TRUST,
                           binding_of(run.spec), 1 << 62)  # fmt: skip
    assert not any("never observed" in r for r in stream.contrary)


# ---------------------------------------------------------------- D75C-04 and 01d


class _Inner:
    def __init__(self, target: Any) -> None:
        self.effects: list[tuple[str, str | None]] = []
        self.monitor_target = target  # the controlled boundary it dispatches through

    def head(self) -> int:
        return len(self.effects)

    def window(self, lo: int, hi: int) -> dict[str, list[str]]:
        return {"created": ["rcp-1"], "effects": ["reserve"], "ended": []}

    def probe(self, operation: str, slot: str | None = None) -> Probe:
        self.monitor_target.reserve(slot)
        self.effects.append((operation, slot))  # the real side effect
        return Probe(operation, len(self.effects), "inv", False)


def _prober(limit: int, monitored: bool = True) -> tuple[AllocationProber, _Inner, Any]:
    collector = TrustedCollector(
        CollectorTrust("c", b"k" * 32, "synthetic", "sess"),
        Binding("run", "env", "cfg", "spec", "rec"),
        lambda: 0,
        Limits(max_stream_observations=limit),
    )
    target = SimpleNamespace(reserve=lambda receipt: None)
    inner = _Inner(target)
    monitor = DispatchMonitor()
    monitor.install(target, "reserve", "reserve", target_of=lambda receipt: str(receipt))
    slot = SimpleNamespace(operation="reserve", slot_id="s-1", instance_id="i-1",
                           bind_value="rcp-1", phase="execution")  # fmt: skip
    prober = AllocationProber(inner, "run", (slot,), collector,
                              monitor=monitor if monitored else None,
                              phase_now=lambda: "execution")  # fmt: skip
    return prober, inner, collector


def test_d75c_04_a_full_stream_never_dispatches_the_probe() -> None:
    """Claude B's counterexample: the probe ran (a real side effect), then
    its observation was refused for capacity."""
    prober, inner, collector = _prober(limit=2)  # one observation and the seal
    collector.observe("operation", invocation_id="other", status="admitted")
    with pytest.raises(ObservationError):
        prober.probe("reserve")
    assert inner.effects == []
    assert prober.monitor.active is None


def test_d75c_04_a_probe_is_reserved_then_observed_once() -> None:
    prober, inner, collector = _prober(limit=4)
    prober.probe("reserve")
    assert inner.effects == [("reserve", "rcp-1")]
    assert not collector.outstanding
    assert [o.invocation_id for o in collector.stream] == ["inv-s-1"]
    assert prober.monitor.active is None


def test_d75c_04_no_probe_without_a_controlled_boundary() -> None:
    prober, inner, _ = _prober(limit=4, monitored=False)
    with pytest.raises(ProbeAuthorizationError, match="boundary"):
        prober.probe("reserve")
    assert inner.effects == []


def test_d75c_01d_a_coordinated_fake_world_has_its_boundary(tmp_path: Path) -> None:
    """The fake world's coordinated run dispatches only through its
    controlled boundary: setup is explicitly authorized, a bare reservation
    is refused, and a run without a boundary is blocked, never unmonitored."""
    c = fk.coordinated_run(tmp_path / "ds")
    assert c.adapters.dispatch_monitor is c.world.monitor
    with pytest.raises(DispatchRefusedError):
        c.world.ds.reserve(b.new_id(ReceiptId))
    from support.e6_adapters import UnavailableDispatchMonitor

    bare = dataclasses.replace(c.adapters, dispatch_monitor=UnavailableDispatchMonitor())
    report = run_e6(
        c.spec, c.plan, adapters=bare, record_path=c.world.path, key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger, clock=c.clock, finish=c.finish, trust=SYNTHETIC_TRUST,
    )  # fmt: skip
    assert report.verdict == BLOCKED
    assert "E6_ADAPTER_MISSING: dispatch_monitor" in report.reasons


# ---------------------------------------------------------------- D75C-02


def test_d75c_02_a_replay_without_a_work_directory_returns_no_dangling_evidence(
    tmp_path: Path, passed: Any
) -> None:
    run, report = passed
    digest = _export(run, report, tmp_path / "export")
    kw = _replay_kw(run, digest)
    found = replay.replay_export(tmp_path / "export", **kw)
    assert found.verdict is not None
    assert found.verdict.result == e6.PASS
    assert found.evidence is None  # its private copy is gone: nothing points at it
    work = tmp_path / "work"
    work.mkdir(mode=0o700)
    kept = replay.replay_export(tmp_path / "export", workdir=work, **kw)
    assert kept.verdict is not None
    assert kept.verdict.result == e6.PASS
    assert Path(kept.evidence.record_path).is_file()
    assert work in Path(kept.evidence.record_path).parents
    assert all(Path(s.path).is_file() for s in kept.evidence.p1_snapshots)
    with pytest.raises(replay.ReplayError, match="empty"):
        replay.replay_export(tmp_path / "export", workdir=work, **kw)


def _replay_kw(run: f08.FC08Run, digest: str) -> dict[str, Any]:
    return {"approved_spec_digest": run.spec.digest, "execution_sha": run.spec.execution_sha,
            "approval_commit": V_SHA, "expected_digest": digest, "key": dsw.DS_KEY,
            "trust": SYNTHETIC_TRUST, "preflight_ledger": run.ledger}  # fmt: skip


def _export(run: f08.FC08Run, report: RunReport, out: Path) -> str:
    result = art.export_run(
        run.spec, report, record_path=run.record_path, facts=run.facts, directory=out,
        execution_sha=run.spec.execution_sha, approval_commit=V_SHA,
        clock_relations=fk.CLOCK_RELATIONS,
    )  # fmt: skip
    assert result.status == "complete", result.problems
    assert result.manifest is not None
    return str(result.manifest["manifest_sha256"])


@pytest.fixture
def verified(tmp_path: Path, passed: Any) -> dict[str, Any]:
    run, report = passed
    digest = _export(run, report, tmp_path / "export")
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    data = trust.runspec_input(run.spec)
    (inputs / trust.RUNSPEC_INPUT).write_bytes(data)
    os.chmod(inputs / trust.RUNSPEC_INPUT, 0o444)
    root = tmp_path / "authority"
    root.mkdir(mode=0o700)
    launcher = trust.SyntheticLauncher(ANCHOR, record_key=dsw.DS_KEY, evidence_root=root)
    grant = launcher.grant(
        TrustAnchor(V_SHA, run.spec.execution_sha, run.spec.digest), SYNTHETIC_TRUST,
        {trust.RUNSPEC_INPUT: data},
    )  # fmt: skip
    launcher.ledger.retain(run.spec.run_id, digest)
    launcher.preflight.record(run.spec.run_id, run.ledger)  # D121 (D-13): out of the VM
    bundle = launcher.verify_run(grant, run_id=run.spec.run_id, input_root=inputs,
                                 export_dir=tmp_path / "export")  # fmt: skip
    return {"run": run, "launcher": launcher, "bundle": bundle, "root": root}


def _formal(v: dict[str, Any], bundle: Any) -> e6.Verdict:
    return trust.formal_acceptance(
        v["run"].spec, bundle, anchor=ANCHOR, collector=SYNTHETIC_TRUST,
        ledger=v["launcher"].ledger,
    )  # fmt: skip


def test_d75c_02_the_real_replay_evidence_is_retained_then_synthetic(verified: Any) -> None:
    """Claude B's counterexample: the bundle's record path pointed at the
    replay's DELETED directory, and a recreated path with other bytes kept
    the same evidence digest. Now the evidence is retained and accepted --
    and synthetic provenance still never qualifies."""
    bundle = verified["bundle"]
    assert bundle.replay.result == e6.PASS
    record = Path(bundle.evidence.record_path)
    assert record.is_file()
    assert Path(bundle.evidence_dir).parent == verified["root"]
    assert all(Path(s.path).is_file() for s in bundle.evidence.p1_snapshots)
    verdict = _formal(verified, bundle)
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == ("synthetic provenance never qualifies",)


@pytest.mark.parametrize("change", ["tamper", "delete", "release"])
def test_d75c_02_changed_or_unavailable_evidence_is_never_accepted(
    verified: Any, change: str
) -> None:
    bundle = verified["bundle"]
    record = Path(bundle.evidence.record_path)
    if change == "tamper":
        os.chmod(record, 0o600)
        data = bytearray(record.read_bytes())
        data[-2] ^= 0x01
        record.write_bytes(bytes(data))
    elif change == "delete":
        os.remove(record)
    else:
        assert verified["launcher"].release(bundle) is True
    verdict = _formal(verified, bundle)
    assert verdict.result == e6.FAIL
    assert "retained evidence" in verdict.reasons[0]


def test_d75c_02_exceptional_completion_cleans_up(
    tmp_path: Path, passed: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Combined: the replay fails part-way; nothing is retained."""
    run, report = passed
    digest = _export(run, report, tmp_path / "export")
    root = tmp_path / "authority"
    root.mkdir(mode=0o700)
    launcher = trust.SyntheticLauncher(ANCHOR, record_key=dsw.DS_KEY, evidence_root=root)
    data = trust.runspec_input(run.spec)
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / trust.RUNSPEC_INPUT).write_bytes(data)
    os.chmod(inputs / trust.RUNSPEC_INPUT, 0o444)
    grant = launcher.grant(TrustAnchor(V_SHA, run.spec.execution_sha, run.spec.digest),
                           SYNTHETIC_TRUST, {trust.RUNSPEC_INPUT: data})  # fmt: skip
    launcher.ledger.retain(run.spec.run_id, digest)
    launcher.preflight.record(run.spec.run_id, run.ledger)  # D121 (D-13): out of the VM

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise replay.ReplayError("synthetic failure part-way")

    monkeypatch.setattr(replay, "_snapshots", broken)
    with pytest.raises(trust.TrustError):
        launcher.verify_run(grant, run_id=run.spec.run_id, input_root=inputs,
                            export_dir=tmp_path / "export")  # fmt: skip
    assert list(root.iterdir()) == []


# ---------------------------------------------------------------- ResourceWarning


def test_d76_the_fc08_run_leaves_no_sqlite_connection_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[sqlite3.Connection] = []
    real = sqlite3.connect

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        conn: sqlite3.Connection = real(*args, **kwargs)
        opened.append(conn)
        return conn

    monkeypatch.setattr(sqlite3, "connect", connect)
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    _run(run)
    assert opened
    still_open = []
    for conn in opened:
        try:
            conn.execute("SELECT 1")
        except sqlite3.ProgrammingError:
            continue
        still_open.append(conn)
    assert still_open == []
