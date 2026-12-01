"""D59 I-1 (G3, G4): the diagnostic record (D57 4.4 option A, D58-05) and
the read-only transition check (D58-04).

Synthetic: files in a temporary directory, fake cgroups, simulated I/O
failures. No real fault is injected.
"""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.supervisor import Registration, parent_name
from agent_core.types.supervisor import TargetState as S
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor.diagnostic import (
    DiagnosticWriter,
    RequiredObservation,
    diag_head_path,
    diag_path,
    verify_diagnostic,
)
from agent_core_supervisor.record import SupervisorRecord, lock_path
from agent_core_supervisor.supervisor import Supervisor
from agent_core_supervisor.transition import check_transition
from support import builders as b
from support import supervisor_world as dsw

KEY = dsw.DS_KEY


def _record(tmp_path: Path) -> tuple[Path, str]:
    path = tmp_path / "ds" / "deadline-supervisor.log"
    Supervisor.initialize(path, KEY)
    record = SupervisorRecord.open(path, KEY)
    record_id = record.record_id
    record.close()
    return path, record_id


def _writer(path: Path, record_id: str, **kw: Any) -> DiagnosticWriter:
    return DiagnosticWriter(path, KEY, record_id, start_thread=False, **kw)


def _required(rows: int) -> list[RequiredObservation]:
    """D61 (D60-R07), D63 (D62-06): every collection is bound to its
    operation-level inventory."""
    return [RequiredObservation("removal", f"r-{i}", None) for i in range(rows)]


def _collect(w: DiagnosticWriter, scope: str, rows: int) -> None:
    w.begin(scope, required=_required(rows))
    for i in range(rows):
        # D65 (D64-05): a complete, valid removal
        w.submit(
            "removal", site="test", target=f"r-{i}", result="removed_by_ds", start_ns=1, return_ns=2
        )
    w.seal(scope)
    w.run_pending()


# ---------------------------------------------------------------- authentication


def test_a_complete_collection_verifies(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = _writer(path, record_id)
    _collect(w, "s1", 3)
    verdict = verify_diagnostic(path, KEY, record_id, "s1", required=_required(3))
    assert verdict.complete, verdict.problems
    assert [r["kind"] for r in verdict.rows] == ["begin", "removal", "removal", "removal", "seal"]
    assert os.stat(diag_path(path)).st_mode & 0o777 == 0o600


def test_rows_and_head_use_their_own_domains_and_the_main_records_id(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = _writer(path, record_id)
    _collect(w, "s1", 1)
    assert not verify_diagnostic(path, KEY, "another-record", "s1").complete
    assert not verify_diagnostic(path, b"another key of sixteen bytes+", record_id, "s1").complete
    # a diagnostic line is not a valid main-record line, and the reverse
    lines = diag_path(path).read_bytes().splitlines()
    head = json.loads(diag_head_path(path).read_bytes())
    head["seq"] = 0  # a head made to name an earlier line fails its MAC
    diag_head_path(path).write_text(json.dumps(head))
    verdict = verify_diagnostic(path, KEY, record_id, "s1")
    assert not verdict.complete
    assert "no valid head" in verdict.problems
    assert len(lines) == 4  # genesis, begin, one row, seal


def test_a_changed_row_is_refused(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    _collect(_writer(path, record_id), "s1", 2)
    data = diag_path(path).read_text().replace('"r-1"', '"r-9"')
    diag_path(path).write_text(data)
    verdict = verify_diagnostic(path, KEY, record_id, "s1")
    assert not verdict.complete
    assert "MAC" in verdict.problems[0]


# ---------------------------------------------------------------- completeness


def test_a_valid_prefix_without_its_seal_is_incomplete(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = _writer(path, record_id)
    w.begin("s1")
    w.submit("removal", target="r-0")
    w.run_pending()  # interrupted: the collection never completed
    verdict = verify_diagnostic(path, KEY, record_id, "s1")
    assert not verdict.complete
    assert any("seal" in p for p in verdict.problems)


def test_a_missing_suffix_is_incomplete(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    _collect(_writer(path, record_id), "s1", 2)
    lines = diag_path(path).read_bytes().splitlines(keepends=True)
    diag_path(path).write_bytes(b"".join(lines[:-1]))  # the seal line lost
    verdict = verify_diagnostic(path, KEY, record_id, "s1")
    assert not verdict.complete


def test_a_full_queue_counts_what_it_drops_and_the_collection_is_incomplete(
    tmp_path: Path,
) -> None:
    path, record_id = _record(tmp_path)
    w = _writer(path, record_id, max_queue=2)
    w.begin("s1", required=_required(5))
    for i in range(5):
        w.submit("removal", target=f"r-{i}")
    assert w.dropped == 4  # the begin took one place, one row took the other
    w.seal("s1")
    w.run_pending()
    verdict = verify_diagnostic(path, KEY, record_id, "s1", required=_required(5))
    assert not verdict.complete
    assert any("dropped" in p for p in verdict.problems)


def test_an_oversize_row_is_written_as_such_and_makes_it_incomplete(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = _writer(path, record_id, max_row_bytes=256, max_file_bytes=64 * 1024)
    w.begin("s1")
    w.submit("removal", target="x" * 1_000)
    w.seal("s1")
    w.run_pending()
    verdict = verify_diagnostic(path, KEY, record_id, "s1")
    assert not verdict.complete
    assert any(r.get("kind") == "oversize" for r in verdict.rows)


def test_an_exhausted_file_stops_growing_and_is_incomplete(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = _writer(path, record_id, max_row_bytes=256, max_file_bytes=2_048)
    w.begin("s1")
    for i in range(30):
        w.submit("removal", target=f"r-{i}")
    w.seal("s1")
    w.run_pending()
    assert w.exhausted
    assert diag_path(path).stat().st_size <= 2_048
    assert not verify_diagnostic(path, KEY, record_id, "s1").complete


def test_a_failed_fsync_stops_the_writer_and_leaves_no_seal(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    calls = {"n": 0}

    def fsync(fd: int) -> None:
        calls["n"] += 1
        if calls["n"] > 6:
            raise OSError("I/O error")
        os.fsync(fd)

    w = _writer(path, record_id, fsync=fsync)
    _collect(w, "s1", 3)
    assert w.failed is not None
    assert not verify_diagnostic(path, KEY, record_id, "s1").complete


def test_the_writer_thread_handles_rows_without_the_caller_waiting(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id)  # its own thread
    w.begin("s1", required=_required(1))
    w.submit(
        "removal", site="test", target="r-0", result="removed_by_ds", start_ns=1, return_ns=2
    )  # D65 (D64-05)
    w.seal("s1")
    assert w.flush(5.0)
    assert verify_diagnostic(path, KEY, record_id, "s1", required=_required(1)).complete
    assert w.close(2.0)


# ---------------------------------------------------------------- isolation from L1


class BrokenDiag:
    def submit(self, kind: str, **fields: Any) -> int:
        raise RuntimeError("the diagnostic writer is gone")


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


def _reg(receipt: ReceiptId) -> Registration:
    return Registration(
        receipt_id=receipt,
        attempt_id=b.new_id(AttemptId),
        container_id=container_id_of(receipt),
        deadline_ms=5_000,
        grace_ms=1_000,
        p2_instance=b.new_id(BrokerInstanceId),
    )


def _attached(ds: Supervisor, sandbox: FakeSandbox) -> ReceiptId:
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(receipt))
    ds.confirm_start(receipt)
    sandbox.start_created(receipt)
    ds.started(receipt, fake_pid(receipt))
    return receipt


def test_a_failing_diagnostic_record_changes_no_decision(tmp_path: Path) -> None:
    def run(diagnostic: Any, where: Path) -> list[str]:
        sandbox = FakeSandbox()
        cg = dsw.ParentCgroups(sandbox)
        boot = Boot()
        ds = dsw.supervisor(where, cg, boot=boot, layout="a1-parent", diagnostic=diagnostic)
        receipt = _attached(ds, sandbox)
        cg.fail_kill.add(parent_name(receipt))  # failed attempts would be diagnosed
        boot.ms += 6_000
        ds.tick()
        cg.fail_kill.clear()
        boot.ms += 3_000
        ds.tick()
        ds.tick()
        ds.release(receipt)
        ds.tick()
        return [e["state"] for e in ds.record_entries() if e.get("kind") == "state"]

    assert run(BrokenDiag(), tmp_path / "a") == run(None, tmp_path / "b")


def test_a_damaged_diagnostic_file_never_affects_the_main_record(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    _collect(_writer(path, record_id), "s1", 1)
    diag_path(path).write_text("not a diagnostic record\n")
    diag_head_path(path).write_text("garbage")
    record = SupervisorRecord.open(path, KEY)  # older and current readers alike
    assert record.record_id == record_id
    record.close()
    w = _writer(path, record_id)  # never continues a file it cannot verify
    assert w.failed is not None


def test_removals_go_to_the_diagnostic_record(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = dsw.supervisor(path.parent, cg, boot=boot, layout="a1-parent", init=False)
    w = _writer(path, record_id)
    ds.attach_diagnostic(w)
    receipt = _attached(ds, sandbox)
    required = [
        RequiredObservation(
            "removal",
            parent_name(receipt),
            str(receipt),
            site="release",
            fields=("result", "start_ns", "return_ns", "boot_id"),
        )
    ]
    w.begin("s1", required=required)
    sandbox.containers[receipt].state = type(sandbox.containers[receipt].state)("STOPPED")
    ds.release(receipt)
    w.seal("s1")
    w.run_pending()
    verdict = verify_diagnostic(path, KEY, record_id, "s1", required=required)
    assert verdict.complete, verdict.problems
    removal = next(r for r in verdict.rows if r.get("kind") == "removal")
    assert removal["site"] == "release"
    assert removal["result"] == "removed_by_ds"
    assert removal["receipt_id"] == str(receipt)
    assert removal["main_ref"] == {"not_applicable": "no_main_record_event"}


# ---------------------------------------------------------------- transition (D58-04)


def test_the_check_is_not_ready_while_a_supervisor_holds_the_record(tmp_path: Path) -> None:
    path, _ = _record(tmp_path)
    fd = os.open(lock_path(path), os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        report = check_transition(
            path, KEY, dsw.ParentCgroups(FakeSandbox()), layout="a1-parent", boot=Boot()
        )
    finally:
        os.close(fd)
    assert report.clear is False  # D63 (D62-11): never the vacuous `not ready`
    assert "no exclusion" in report.reasons[0]


def _cgroups() -> Any:
    return dsw.SandboxCgroups(FakeSandbox())


def _historical(path: Path, boot: Boot, state: str | None) -> str:
    record = SupervisorRecord.open(path, KEY)
    receipt = str(b.new_id(ReceiptId))
    cid = container_id_of(ReceiptId(receipt))
    record.append(
        {
            "kind": "register",
            "receipt_id": receipt,
            "attempt_id": str(b.new_id(AttemptId)),
            "container_id": cid,
            "target": f"docker-{cid}.scope",
            "p2_instance": str(b.new_id(BrokerInstanceId)),
            "boot_id": boot.boot_id,
            "at_boot_ms": boot.ms,
            "start_by_boot_ms": boot.ms + 10_000,
            "deadline_boot_ms": boot.ms + 7_000,
        }
    )
    if state is not None:
        record.append({"kind": "state", "receipt_id": receipt, "state": state})
    record.close()
    return receipt


def test_an_open_historical_entry_is_not_ready_and_nothing_is_written(tmp_path: Path) -> None:
    path, _ = _record(tmp_path)
    boot = Boot()
    _historical(path, boot, "CONFIRMED")
    before = path.read_bytes()
    report = check_transition(path, KEY, _cgroups(), layout="systemd", boot=boot)
    assert report.clear is False
    assert any("may still run" in r for r in report.reasons), report.reasons
    assert len(report.open_entries) == 1
    assert path.read_bytes() == before


def test_closed_historical_entries_and_empty_cgroups_are_ready(tmp_path: Path) -> None:
    path, _ = _record(tmp_path)
    boot = Boot()
    _historical(path, boot, "RELEASED")
    report = check_transition(path, KEY, _cgroups(), layout="systemd", boot=boot)
    assert report.clear, report.reasons
    assert not report.ready  # D61 (D60-R01): a snapshot never authorizes a switch


def test_a_label_alone_is_not_enough_the_cgroups_are_read(tmp_path: Path) -> None:
    path, _ = _record(tmp_path)
    boot = Boot()
    receipt = _historical(path, boot, "RELEASED")
    cg: Any = _cgroups()
    cg.extra[f"docker-{container_id_of(ReceiptId(receipt))}.scope"] = True  # a process is there
    report = check_transition(path, KEY, cg, layout="systemd", boot=boot)
    assert report.clear is False
    assert any("POPULATED" in r.upper() or "process" in r for r in report.reasons)


def test_an_expired_unseen_entry_before_its_stored_deadline_is_still_open(
    tmp_path: Path,
) -> None:
    path, _ = _record(tmp_path)
    boot = Boot()
    _historical(path, boot, "EXPIRED_UNSEEN")
    cg: Any = _cgroups()
    early = check_transition(path, KEY, cg, layout="systemd", boot=boot)
    assert early.clear is False
    assert any("may still run" in r for r in early.reasons), early.reasons
    boot.ms += 7_000  # its stored deadline: a late start could no longer run
    assert check_transition(path, KEY, cg, layout="systemd", boot=boot).clear


def test_a_partial_last_line_is_not_ready(tmp_path: Path) -> None:
    path, _ = _record(tmp_path)
    with path.open("ab") as f:
        f.write(b'{"seq": 1, "prev"')
    report = check_transition(path, KEY, _cgroups(), layout="systemd", boot=Boot())
    assert report.clear is False
    assert any("partial line" in r for r in report.reasons), report.reasons


@pytest.mark.parametrize("state", [None, "KILL_REQUESTED", "KILL_UNCONFIRMED", "ATTACHED"])
def test_unfinished_historical_states_are_open(tmp_path: Path, state: str | None) -> None:
    path, _ = _record(tmp_path)
    boot = Boot()
    _historical(path, boot, state)
    report = check_transition(path, KEY, _cgroups(), layout="systemd", boot=boot)
    assert report.clear is False
    assert any("may still run" in r for r in report.reasons), report.reasons
    assert S.KILLED.value not in (state or "")
