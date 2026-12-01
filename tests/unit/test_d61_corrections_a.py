"""D61-A: regressions for D60-R01 to R05, R07 and R08.

Each test reconstructs a reported counterexample from its description and the
source (the original independent scripts were not received). Synthetic only:
fake cgroups, fake clocks, temporary directories, simulated crashes.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.sandbox import SandboxState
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
from agent_core_supervisor.record import (
    SupervisorRecord,
    SupervisorRecordBusyError,
    acquire_lock,
)
from agent_core_supervisor.supervisor import Supervisor
from agent_core_supervisor.transition import TransitionLease, check_transition
from support import builders as b
from support import supervisor_world as dsw

KEY = dsw.DS_KEY
DEADLINE_MS, GRACE_MS = 5_000, 1_000


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


class Stamp:
    def __init__(self, start: int) -> None:
        self.ns = start

    def __call__(self) -> int:
        self.ns += 1_000
        return self.ns


def _any(value: Any) -> Any:
    return value


class Crash(BaseException):
    """A simulated crash: nothing after it runs, nothing catches it."""


def _reg(receipt: ReceiptId) -> Registration:
    return Registration(
        receipt_id=receipt,
        attempt_id=b.new_id(AttemptId),
        container_id=container_id_of(receipt),
        deadline_ms=DEADLINE_MS,
        grace_ms=GRACE_MS,
        p2_instance=b.new_id(BrokerInstanceId),
    )


def _open(where: Path, cg: Any, boot: Boot, *, init: bool = True, **kw: Any) -> Supervisor:
    return dsw.supervisor(where, cg, boot=boot, layout="a1-parent", init=init, **kw)


def _attached(ds: Supervisor, sandbox: FakeSandbox) -> ReceiptId:
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(receipt))
    ds.confirm_start(receipt)
    sandbox.start_created(receipt)
    ds.started(receipt, fake_pid(receipt))
    return receipt


def _crash_after_first_kill(ds: Supervisor, cg: dsw.ParentCgroups) -> dict[str, int]:
    """Crash at the first record write that follows a kill ATTEMPT (failed
    or not): what was not durable before the kill is lost."""
    attempts = {"n": 0}
    real_kill = cg.kill_checked

    def kill_checked(target: str, ino: int) -> None:
        attempts["n"] += 1
        real_kill(target, ino)

    cg.kill_checked = kill_checked  # type: ignore[method-assign]
    record = ds._record
    assert record is not None
    real_append = record.append

    def append(event: dict[str, Any]) -> None:
        if attempts["n"]:
            raise Crash
        real_append(event)

    record.append = append  # type: ignore[method-assign]
    return attempts


# ---------------------------------------------------------------- R01


def test_r01_the_old_snapshot_released_its_lock_before_the_check_ended(tmp_path: Path) -> None:
    """Reconstructed counterexample: ``inspect`` gives the lock back at once,
    so another holder could take it while the D59 check went on to READY."""
    path = tmp_path / "ds" / "deadline-supervisor.log"
    Supervisor.initialize(path, KEY)
    SupervisorRecord.inspect(path, KEY)
    other = acquire_lock(path)  # reacquired while a check would still be running
    os.close(other)


def test_r01_a_lease_keeps_every_other_holder_out_until_released(tmp_path: Path) -> None:
    path = tmp_path / "ds" / "deadline-supervisor.log"
    Supervisor.initialize(path, KEY)
    tries: list[str] = []

    class RacingCgroups(dsw.SandboxCgroups):
        def observe(self, target: str) -> Any:
            try:
                os.close(acquire_lock(path))
                tries.append("acquired")
            except SupervisorRecordBusyError:
                tries.append("refused")
            return super().observe(target)

        def targets(self) -> tuple[str, ...]:
            try:
                os.close(acquire_lock(path))
                tries.append("acquired")
            except SupervisorRecordBusyError:
                tries.append("refused")
            return ()

    boot = Boot()
    cg: Any = RacingCgroups(FakeSandbox())
    with TransitionLease(path, KEY) as lease:
        report = lease.inspect(cg, layout="systemd", boot=boot)
        assert report.ready
        assert report.clear
        with pytest.raises(SupervisorRecordBusyError):
            acquire_lock(path)  # still excluded after the inspection
        assert lease.authorize() is not None
    assert tries
    assert set(tries) == {"refused"}  # never during the inspection
    assert lease.authorize() is None  # released: no authorization
    os.close(acquire_lock(path))


def test_r01_a_standalone_check_is_never_an_authorization(tmp_path: Path) -> None:
    path = tmp_path / "ds" / "deadline-supervisor.log"
    Supervisor.initialize(path, KEY)
    report = check_transition(
        path, KEY, _any(dsw.SandboxCgroups(FakeSandbox())), layout="systemd", boot=Boot()
    )
    assert report.clear
    assert not report.ready
    assert any("snapshot only" in r for r in report.reasons)


def test_r01_a_running_supervisor_means_no_lease(tmp_path: Path) -> None:
    sandbox = FakeSandbox()
    ds = _open(tmp_path / "ds", dsw.ParentCgroups(sandbox), Boot())
    with pytest.raises(SupervisorRecordBusyError):
        TransitionLease(tmp_path / "ds" / "deadline-supervisor.log", KEY)
    ds.close()


# ---------------------------------------------------------------- R02


def _record(tmp_path: Path) -> tuple[Path, str]:
    path = tmp_path / "ds" / "deadline-supervisor.log"
    Supervisor.initialize(path, KEY)
    record = SupervisorRecord.open(path, KEY)
    record_id = record.record_id
    record.close()
    return path, record_id


@pytest.mark.parametrize(
    "line",
    [
        {"seq": 0, "prev": "0" * 64, "mac": "x"},  # the reported case: no "row"
        {"seq": 0, "prev": "0" * 64, "row": "genesis", "mac": "x"},
        ["not", "an", "object"],
        {"seq": "0", "prev": "0" * 64, "row": {}, "mac": "x"},
    ],
)
def test_r02_a_malformed_diagnostic_file_never_stops_the_supervisor(
    tmp_path: Path, line: Any
) -> None:
    path, record_id = _record(tmp_path)
    diag_path(path).write_text(json.dumps(line) + "\n")
    os.chmod(diag_path(path), 0o600)
    writer = DiagnosticWriter(path, KEY, record_id, start_thread=False)  # no exception
    assert writer.failed is not None
    verdict = verify_diagnostic(path, KEY, record_id, "s1", required=[], approved_empty=True)
    assert not verdict.complete
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = _open(path.parent, cg, boot, init=False, diagnostic=writer)
    receipt = _attached(ds, sandbox)
    boot.ms += DEADLINE_MS + GRACE_MS
    ds.tick()
    ds.tick()
    assert ds.view(receipt).state is S.KILLED  # enforcement unaffected


def test_r02_a_malformed_head_is_incomplete_evidence_not_an_error(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id, start_thread=False)
    w.begin("s1", required=[])
    w.seal("s1")
    w.run_pending()
    diag_head_path(path).write_text("[1, 2, 3]")
    verdict = verify_diagnostic(path, KEY, record_id, "s1", required=[], approved_empty=True)
    assert not verdict.complete
    assert "no valid head" in verdict.problems


# ---------------------------------------------------------------- R03


def test_r03_the_first_attempt_survives_a_crash_before_the_request_record(
    tmp_path: Path,
) -> None:
    """Reconstructed: a failed first kill near 5 000 004 000 ns, a crash
    before the main record keeps it, a restart whose attempt is near
    8 000 004 000 ns. The episode's reference must stay the first one."""
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = _open(tmp_path / "ds", cg, boot, stamp=Stamp(5_000_000_000))
    receipt = _attached(ds, sandbox)
    cg.fail_kill.add(parent_name(receipt))
    boot.ms += DEADLINE_MS + GRACE_MS
    _crash_after_first_kill(ds, cg)
    with pytest.raises(Crash):
        ds.tick()
    ds.close()
    cg.fail_kill.clear()
    again = _open(
        tmp_path / "ds", cg, boot, init=False, instance_id="ds-2", stamp=Stamp(8_000_000_000)
    )
    again.tick()
    again.tick()
    assert again.view(receipt).state is S.KILLED
    basis = next(e for e in again.record_entries() if e.get("state") == "KILLED")["basis"]
    assert basis["first_intent_ns"] < 6_000_000_000  # the first, never the later retry
    intent = again.record_entries()[basis["first_intent_seq"]]
    assert intent["kind"] == "members"
    assert intent["intent"]["intent_ns"] == basis["first_intent_ns"]


def test_r03_no_durable_intent_is_said_so_never_a_shorter_interval(tmp_path: Path) -> None:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = _open(tmp_path / "ds", cg, boot, stamp=Stamp(5_000_000_000))
    receipt = _attached(ds, sandbox)
    cg.recreate(parent_name(receipt))  # REPLACED: KILL_UNCONFIRMED with no kill at all
    ds.tick()
    boot.boot_id = "boot-b"
    ds.tick()
    basis = next(e for e in ds.record_entries() if e.get("state") == "KILLED")["basis"]
    assert basis["first_intent"] == {"not_observed": "no_durable_intent_recorded"}
    assert basis["request"] == {"not_applicable": "no_stop_request"}


# ---------------------------------------------------------------- R04


def test_r04_a_member_seen_before_a_crash_is_never_omitted_by_an_init_inference(
    tmp_path: Path,
) -> None:
    """Reconstructed (fake; an administrator's change, not an escape): an
    init is recorded from the start report; at enforcement a new live member
    is seen; a crash follows the kill. The init then ends, the new member
    lives on elsewhere and the cgroup is gone: no inference may end it."""
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = _open(tmp_path / "ds", cg, boot)
    receipt = _attached(ds, sandbox)
    target = parent_name(receipt)
    cg.extra[target] = {9_100}  # a member never recorded before
    cg.fail_kill.add(target)
    boot.ms += DEADLINE_MS + GRACE_MS
    _crash_after_first_kill(ds, cg)
    with pytest.raises(Crash):
        ds.tick()
    ds.close()
    sandbox.containers[receipt].state = SandboxState.STOPPED  # its init ended
    cg.outside.add(9_100)  # moved out, alive
    cg.extra.pop(target, None)
    cg.parents.pop(target, None)  # the cgroup is gone
    cg.fail_kill.clear()
    again = _open(tmp_path / "ds", cg, boot, init=False, instance_id="ds-2")
    again.tick()
    assert again.view(receipt).state is not S.KILLED
    assert again.view(receipt).state is S.KILL_UNCONFIRMED


# ---------------------------------------------------------------- R05


def test_r05_no_ordinary_stop_begins_before_the_exact_b(tmp_path: Path) -> None:
    """Reconstructed: a registration 0.9 ms after a whole ms. Truncating it
    to the ms made B 900 000 ns early."""
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    precise = {"ns": 1_000_000_900_000}
    ds = _open(tmp_path / "ds", cg, boot, boot_ns=lambda: ("boot-a", precise["ns"]))
    receipt = _attached(ds, sandbox)
    event = next(e for e in ds.record_entries() if e.get("kind") == "register")
    b_ns = 1_000_000_900_000 + (DEADLINE_MS + GRACE_MS) * 1_000_000
    assert event["deadline_boot_ns"] == b_ns
    assert event["final_bound_boot_ns"] == b_ns + 1_000_000_000
    assert event["deadline_boot_ms"] == b_ns // 1_000_000 + 1  # rounded UP
    boot.ms = b_ns // 1_000_000  # this ms may still be before B
    ds.tick()
    assert ds.view(receipt).state is S.ATTACHED
    boot.ms += 1
    ds.tick()
    assert ds.view(receipt).state is S.KILL_REQUESTED


def test_r05_a_new_boot_still_stops_at_once(tmp_path: Path) -> None:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = _open(tmp_path / "ds", cg, boot, boot_ns=lambda: ("boot-a", 1_000_000_900_000))
    receipt = _attached(ds, sandbox)
    boot.boot_id = "boot-b"  # an immediate safety stop: not bound to B
    ds.tick()
    assert ds.view(receipt).state is not S.ATTACHED


def test_r05_the_d59_records_keep_their_stored_deadline(tmp_path: Path) -> None:
    path = tmp_path / "ds" / "deadline-supervisor.log"
    Supervisor.initialize(path, KEY)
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
            "boot_id": "boot-a",
            "at_boot_ms": 1_000_000,
            "start_by_boot_ms": 1_010_000,
            "deadline_boot_ms": 1_006_000,
            "final_bound_boot_ms": 1_007_000,
            "timing": 2,  # D59: ms-truncated
        }
    )
    record.append({"kind": "state", "receipt_id": receipt, "state": "CONFIRMED"})
    record.close()
    boot = Boot()
    ds = dsw.supervisor(tmp_path / "ds", dsw.SandboxCgroups(FakeSandbox()), boot=boot, init=False)
    assert ds.draining() == [receipt]  # D59 records are historical for the drain
    boot.ms = 1_005_999
    ds.tick()
    assert ds.view(ReceiptId(receipt)).state is S.CONFIRMED  # the stored value, as is


# ---------------------------------------------------------------- R07


def test_r07_a_scope_with_no_required_inventory_is_never_complete(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id, start_thread=False)
    w.begin("s1")
    w.seal("s1")
    w.run_pending()
    assert not verify_diagnostic(path, KEY, record_id, "s1").complete
    assert not verify_diagnostic(path, KEY, record_id, "s1", required=[]).complete


def test_r07_an_approved_empty_scope_differs_from_missing_evidence(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id, start_thread=False)
    w.begin("empty", required=[])
    w.seal("empty")
    w.begin("one", required=[RequiredObservation("removal", "r-1", None)])
    w.seal("one")  # the required removal was never observed (lost before submit)
    w.run_pending()
    assert verify_diagnostic(
        path, KEY, record_id, "empty", required=[], approved_empty=True
    ).complete
    missing = verify_diagnostic(
        path, KEY, record_id, "one", required=[RequiredObservation("removal", "r-1", None)]
    )
    assert not missing.complete
    assert any("missing removal of r-1" in p for p in missing.problems)
    other = verify_diagnostic(
        path, KEY, record_id, "one", required=[RequiredObservation("removal", "r-2", None)]
    )
    assert any("not bound to this required inventory" in p for p in other.problems)


def test_r07_a_cut_line_after_a_complete_collection_makes_it_incomplete(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id, start_thread=False)
    required = [RequiredObservation("removal", "r-0", None)]
    w.begin("s1", required=required)
    w.submit(
        "removal", site="test", target="r-0", result="removed_by_ds", start_ns=1, return_ns=2
    )  # D65 (D64-05)
    w.seal("s1")
    w.run_pending()
    assert verify_diagnostic(path, KEY, record_id, "s1", required=required).complete
    with diag_path(path).open("ab") as f:
        f.write(b'{"seq": 9, "prev"')
    verdict = verify_diagnostic(path, KEY, record_id, "s1", required=required)
    assert not verdict.complete
    assert any("cut line" in p for p in verdict.problems)
    assert DiagnosticWriter(path, KEY, record_id, start_thread=False).failed is not None


# ---------------------------------------------------------------- R08


def test_r08_a_row_is_sized_before_it_is_queued(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id, start_thread=False, max_queue=4)
    w.submit("removal", target="x" * 100_000)
    queued = w._queue.get_nowait()
    assert queued["kind"] == "oversize"
    assert len(json.dumps(queued)) < w.max_row_bytes


def test_r08_pending_seals_are_bounded(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id, start_thread=False, max_seals=2)
    w.begin("s1", required=[])
    assert w.seal("s1")
    assert w.seal("s2")
    assert not w.seal("s3")
    assert w.seal_overflow == 1
    w.run_pending()
    verdict = verify_diagnostic(path, KEY, record_id, "s1", required=[], approved_empty=True)
    assert any("seal_overflow" in p for p in verdict.problems)


def _stalled(tmp_path: Path, **kw: Any) -> tuple[DiagnosticWriter, threading.Event]:
    path, record_id = _record(tmp_path)
    gate = threading.Event()
    calls = {"n": 0}

    def fsync(fd: int) -> None:
        calls["n"] += 1
        if calls["n"] > 3:  # after the genesis: the writer stalls in fsync
            gate.wait(10)
        os.fsync(fd)

    w = DiagnosticWriter(path, KEY, record_id, fsync=fsync, **kw)
    return w, gate


def test_r08_flush_and_close_keep_their_timeouts_with_a_stalled_writer(tmp_path: Path) -> None:
    w, gate = _stalled(tmp_path, max_queue=1)
    w.submit("removal", target="r-0")  # the writer takes it and stalls
    time.sleep(0.2)
    w.submit("removal", target="r-1")  # fills the one place
    started = time.monotonic()
    assert w.flush(0.3) is False  # never blocked before its timeout
    assert w.close(0.3) is False  # the writer did not stop: the file is not closed under it
    assert time.monotonic() - started < 2.0
    assert w.failed is not None
    gate.set()


def test_r08_close_stops_the_writer_and_later_rows_are_counted_lost(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id)
    w.submit("removal", target="r-0")
    assert w.flush(2.0)
    assert w.close(2.0)
    assert w._thread is not None
    assert not w._thread.is_alive()
    w.submit("removal", target="r-1")
    assert w.dropped == 1  # evidence-incomplete, never silent
    assert w.seal("s1") is False
