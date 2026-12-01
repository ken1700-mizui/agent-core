"""D63-A: regressions for D62-01, 02, 06 and 07 (reconstructed from the
descriptions and the source; synthetic only: fake cgroups, fake clocks,
temporary directories, simulated persistence failures and crashes)."""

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
    verify_diagnostic,
)
from agent_core_supervisor.record import SupervisorRecord
from agent_core_supervisor.supervisor import Supervisor
from agent_core_supervisor.transition import TransitionError, TransitionLease
from support import builders as b
from support import supervisor_world as dsw

KEY = dsw.DS_KEY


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


class Crash(BaseException):
    pass


def _open(where: Path, cg: Any, boot: Boot, *, init: bool = True, **kw: Any) -> Supervisor:
    kw.setdefault("invocation", "inv-fixed")  # one unit start: no unit-stop inference
    return dsw.supervisor(where, cg, boot=boot, layout="a1-parent", init=init, **kw)


def _attached(ds: Supervisor, sandbox: FakeSandbox) -> ReceiptId:
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(
        Registration(
            receipt_id=receipt,
            attempt_id=b.new_id(AttemptId),
            container_id=container_id_of(receipt),
            deadline_ms=5_000,
            grace_ms=1_000,
            p2_instance=b.new_id(BrokerInstanceId),
        )
    )
    ds.confirm_start(receipt)
    sandbox.start_created(receipt)
    ds.started(receipt, fake_pid(receipt))
    return receipt


def _fail_intent(ds: Supervisor, mode: str, path: Path) -> None:
    """The first members/intent append fails in ``mode``."""
    record = ds._record
    assert record is not None
    real = record.append
    state = {"done": False}

    def append(event: dict[str, Any]) -> None:
        if "intent" not in event or state["done"]:
            real(event)
            return
        state["done"] = True
        if mode == "before_bytes":
            raise OSError("no space left on device")
        if mode == "partial":
            with path.open("ab") as f:
                f.write(b'{"event": {"kind": "members", "rec')
            raise OSError("a partial write")
        if mode == "fsync":
            original = os.fsync

            def broken_fsync(fd: int) -> None:
                raise OSError("fsync failed")

            os.fsync = broken_fsync  # type: ignore[assignment]  # the record's own os.fsync
            try:
                real(event)
            finally:
                os.fsync = original
            return
        if mode == "head":
            original_head = record._write_head

            def broken_head() -> None:
                raise OSError("head write failed")

            record._write_head = broken_head  # type: ignore[method-assign]
            try:
                real(event)
            finally:
                record._write_head = original_head  # type: ignore[method-assign]
            return
        raise AssertionError(mode)

    record.append = append  # type: ignore[method-assign]


def _killed_basis(ds: Supervisor) -> dict[str, Any]:
    return dict(next(e for e in ds.record_entries() if e.get("state") == "KILLED")["basis"])


# ---------------------------------------------------------------- D62-01


@pytest.mark.parametrize("mode", ["before_bytes", "partial", "fsync", "head"])
def test_d62_01_a_failed_intent_then_a_crash_never_yields_a_later_first_attempt(
    tmp_path: Path, mode: str
) -> None:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = _open(tmp_path / "ds", cg, boot, stamp=Stamp(5_000_000_000))
    receipt = _attached(ds, sandbox)
    cg.fail_kill.add(parent_name(receipt))  # the first kill fails too
    boot.ms += 6_000
    _fail_intent(ds, mode, tmp_path / "ds" / "deadline-supervisor.log")
    ds.tick()  # the intent fails; the kill is still attempted (enforcement goes on)
    assert cg.fail_kill  # the attempt happened and failed
    ds.close()  # interrupted
    cg.fail_kill.clear()
    again = _open(
        tmp_path / "ds", cg, boot, init=False, instance_id="ds-2", stamp=Stamp(8_000_000_000)
    )
    again.tick()
    again.tick()
    assert again.view(receipt).state is S.KILLED
    basis = _killed_basis(again)
    if "first_intent_ns" in basis:  # only an intent that is really the first
        assert basis["first_intent_ns"] < 6_000_000_000
        intent = again.record_entries()[basis["first_intent_seq"]]["intent"]
        assert intent["first_attempt_proven"] is True
    else:
        assert basis["first_intent"]["not_observed"] in (
            "earlier_attempt_possible",
            "no_durable_intent_recorded",
        )


def test_d62_01_the_reported_reference_shift_is_marked_uncertain(tmp_path: Path) -> None:
    """Reconstructed: the append fails before any byte, the kill goes on, a
    crash, a restart attempting near 8 000 005 000 ns."""
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = _open(tmp_path / "ds", cg, boot, stamp=Stamp(5_000_000_000))
    receipt = _attached(ds, sandbox)
    cg.fail_kill.add(parent_name(receipt))
    boot.ms += 6_000
    _fail_intent(ds, "before_bytes", tmp_path / "ds" / "deadline-supervisor.log")
    ds.tick()
    assert ds.broken is not None
    ds.close()
    cg.fail_kill.clear()
    again = _open(
        tmp_path / "ds", cg, boot, init=False, instance_id="ds-2", stamp=Stamp(8_000_000_000)
    )
    again.tick()
    again.tick()
    basis = _killed_basis(again)
    assert basis["first_intent"] == {"not_observed": "earlier_attempt_possible"}
    assert "first_intent_ns" not in basis
    later = again.record_entries()[basis["earliest_recorded_intent_seq"]]["intent"]
    assert later["intent_ns"] > 8_000_000_000
    assert later["first_attempt_proven"] is False


def _cp1_prime(tmp_path: Path, *, fail: bool) -> S:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = _open(tmp_path / "ds", cg, boot)
    receipt = _attached(ds, sandbox)  # its init recorded from the start report
    target = parent_name(receipt)
    cg.extra[target] = {9_100}  # a live member never recorded before
    cg.fail_kill.add(target)
    boot.ms += 6_000
    if fail:
        _fail_intent(ds, "before_bytes", tmp_path / "ds" / "deadline-supervisor.log")
    ds.tick()
    ds.close()
    sandbox.containers[receipt].state = SandboxState.STOPPED  # the init ends
    cg.outside.add(9_100)  # the member lives on, elsewhere
    cg.extra.pop(target, None)
    cg.parents.pop(target, None)
    cg.fail_kill.clear()
    again = _open(tmp_path / "ds", cg, boot, init=False, instance_id="ds-2")
    again.tick()
    assert again.view(receipt).state not in (S.KILLED, S.EXPIRED_UNSEEN)
    boot.ms += 3_000  # past any confirmation window
    again.tick()
    return again.view(receipt).state


def test_d62_01_a_member_lost_with_a_failed_append_never_closes_the_target(tmp_path: Path) -> None:
    """Reconstructed CP-1' (fakes: a trusted administrator's change, not an
    escape): before D63 the restart closed it as EXPIRED_UNSEEN."""
    assert _cp1_prime(tmp_path / "a", fail=True) is S.KILL_UNCONFIRMED
    assert _cp1_prime(tmp_path / "b", fail=False) is S.KILL_UNCONFIRMED  # the control


def test_d62_01_after_a_durable_intent_and_before_the_kill(tmp_path: Path) -> None:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = _open(tmp_path / "ds", cg, boot, stamp=Stamp(5_000_000_000))
    _attached(ds, sandbox)
    boot.ms += 6_000

    def crash(target: str, ino: int) -> None:
        raise Crash

    real = cg.kill_checked
    cg.kill_checked = crash  # type: ignore[method-assign]
    with pytest.raises(Crash):
        ds.tick()
    ds.close()
    cg.kill_checked = real  # type: ignore[method-assign]
    again = _open(
        tmp_path / "ds", cg, boot, init=False, instance_id="ds-2", stamp=Stamp(8_000_000_000)
    )
    again.tick()
    again.tick()
    basis = _killed_basis(again)
    assert basis["first_intent_ns"] < 6_000_000_000  # the durable, proven first intent


def test_d62_01_repeated_failed_attempts_keep_the_first_reference(tmp_path: Path) -> None:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = _open(tmp_path / "ds", cg, boot, stamp=Stamp(5_000_000_000))
    receipt = _attached(ds, sandbox)
    cg.fail_kill.add(parent_name(receipt))
    boot.ms += 6_000
    for _ in range(3):
        ds.tick()
        boot.ms += 1_000
    cg.fail_kill.clear()
    ds.tick()
    ds.tick()
    basis = _killed_basis(ds)
    assert basis["attempts"]["failed"] == 3
    assert basis["first_intent_ns"] < 5_000_010_000
    intents = [e for e in ds.record_entries() if "intent" in e]
    assert len(intents) == 1  # one episode, one intent


def test_d62_01_new_boot_and_empty_confirmations_still_hold_after_a_restart(tmp_path: Path) -> None:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = _open(tmp_path / "ds", cg, boot)
    receipt = _attached(ds, sandbox)
    ds.close()
    boot.ms += 6_000
    again = _open(tmp_path / "ds", cg, boot, init=False, instance_id="ds-2")
    again.tick()  # restored, listed here, killed here
    again.tick()
    assert again.view(receipt).state is S.KILLED
    assert _killed_basis(again)["confirmation_basis"] == "same_cgroup_empty"


# ---------------------------------------------------------------- D62-02


def _lease(tmp_path: Path) -> tuple[TransitionLease, Any]:
    path = tmp_path / "ds" / "deadline-supervisor.log"
    Supervisor.initialize(path, KEY)
    lease = TransitionLease(path, KEY)
    lease.inspect(dsw.SandboxCgroups(FakeSandbox()), layout="systemd", boot=Boot())  # type: ignore[arg-type]
    return lease, lease.authorize()


def test_d62_02_a_release_waits_for_a_running_consumption(tmp_path: Path) -> None:
    lease, auth = _lease(tmp_path)
    assert auth is not None
    inside, go = threading.Event(), threading.Event()
    order: list[str] = []

    def operation() -> str:
        inside.set()
        go.wait(5)
        order.append("operation done")
        return "switched"

    worker = threading.Thread(target=lambda: order.append(lease.consume(auth, operation)))
    worker.start()
    assert inside.wait(5)

    def release() -> None:
        lease.release()
        order.append("released")

    releaser = threading.Thread(target=release)
    releaser.start()
    time.sleep(0.1)
    assert "released" not in order  # the release cannot race the operation
    go.set()
    worker.join(5)
    releaser.join(5)
    assert order == ["operation done", "switched", "released"]


def test_d62_02_stale_replayed_and_foreign_authorizations_permit_nothing(tmp_path: Path) -> None:
    lease, auth = _lease(tmp_path / "a")
    assert auth is not None
    assert lease.consume(auth, lambda: 1) == 1
    with pytest.raises(TransitionError):
        lease.consume(auth, lambda: 2)  # replayed
    second = lease.authorize()
    assert second is not None
    lease.inspect(dsw.SandboxCgroups(FakeSandbox()), layout="systemd", boot=Boot())  # type: ignore[arg-type]
    with pytest.raises(TransitionError):
        lease.consume(second, lambda: 3)  # voided by a new inspection
    other, other_auth = _lease(tmp_path / "b")
    assert other_auth is not None
    with pytest.raises(TransitionError):
        lease.consume(other_auth, lambda: 4)  # another lease's
    third = lease.authorize()
    assert third is not None
    lease.release()
    with pytest.raises(TransitionError):
        lease.consume(third, lambda: 5)  # released
    assert lease.authorize() is None
    other.release()


# ---------------------------------------------------------------- D62-06


def _record(tmp_path: Path) -> tuple[Path, str]:
    path = tmp_path / "ds" / "deadline-supervisor.log"
    Supervisor.initialize(path, KEY)
    record = SupervisorRecord.open(path, KEY)
    record_id = record.record_id
    record.close()
    return path, record_id


NEED = RequiredObservation("removal", "r-1", "rcp-1", site="release", fields=("result", "start_ns"))


def _collect(tmp_path: Path, rows: list[dict[str, Any]], need: list[RequiredObservation]) -> Any:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id, start_thread=False)
    w.begin("s1", need, run_id="run-1")
    for row in rows:
        w.submit(**row)
    w.seal("s1")
    w.run_pending()
    return verify_diagnostic(path, KEY, record_id, "s1", required=need, run_id="run-1")


GOOD: dict[str, Any] = {
    "kind": "removal",
    "target": "r-1",
    "receipt_id": "rcp-1",
    "site": "release",
    "result": "removed_by_ds",
    "start_ns": 1,
    "return_ns": 2,  # D65 (D64-05): a removal carries its whole time
}


def test_d62_06_one_complete_operation_is_complete(tmp_path: Path) -> None:
    assert _collect(tmp_path, [GOOD], [NEED]).complete


@pytest.mark.parametrize(
    ("rows", "problem"),
    [
        ([GOOD, GOOD], "unexplained duplicate"),
        ([GOOD, {**GOOD, "target": "r-9"}], "outside the approved inventory"),
        ([{**GOOD, "start_ns": None}], "lacks start_ns"),
        ([{**GOOD, "receipt_id": "rcp-2"}], "missing removal of r-1"),
        ([], "missing removal of r-1"),
    ],
)
def test_d62_06_duplicates_extras_and_missing_fields_are_incomplete(
    tmp_path: Path, rows: list[dict[str, Any]], problem: str
) -> None:
    verdict = _collect(tmp_path, rows, [NEED])
    assert not verdict.complete
    assert any(problem in p for p in verdict.problems), verdict.problems


def test_d62_06_separate_operations_are_counted(tmp_path: Path) -> None:
    twice = RequiredObservation("removal", "r-1", "rcp-1", site="release", count=2)
    assert _collect(tmp_path / "a", [GOOD, GOOD], [twice]).complete
    assert not _collect(tmp_path / "b", [GOOD], [twice]).complete


def test_d62_06_the_inventory_is_bound_to_its_run(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id, start_thread=False)
    w.begin("s1", [NEED], run_id="run-1")
    w.submit(**GOOD)
    w.seal("s1")
    w.run_pending()
    assert not verify_diagnostic(
        path, KEY, record_id, "s1", required=[NEED], run_id="run-2"
    ).complete


# ---------------------------------------------------------------- D62-07


def _stalled(tmp_path: Path, **kw: Any) -> tuple[DiagnosticWriter, threading.Event]:
    path, record_id = _record(tmp_path)
    gate = threading.Event()
    calls = {"n": 0}

    def fsync(fd: int) -> None:
        calls["n"] += 1
        if calls["n"] > 3:
            gate.wait(10)
        os.fsync(fd)

    return DiagnosticWriter(path, KEY, record_id, fsync=fsync, **kw), gate


def test_d62_07_flush_shares_one_deadline(tmp_path: Path) -> None:
    w, gate = _stalled(tmp_path, max_queue=1)
    w.submit("removal", target="r-0")
    time.sleep(0.2)
    w.submit("removal", target="r-1")
    started = time.monotonic()
    assert w.flush(0.4) is False
    assert time.monotonic() - started < 0.6  # not 0.4 for the put and 0.4 more for the wait
    gate.set()
    w.close(2.0)


def test_d62_07_run_pending_keeps_its_deadline(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id, start_thread=False)
    for i in range(20):
        w.submit("removal", target=f"r-{i}")
    assert w.run_pending(time.monotonic() - 1) is False  # already past: nothing hidden
    assert w.run_pending(time.monotonic() + 10) is True


def test_d62_07_a_writer_stopping_late_still_gives_back_its_file(tmp_path: Path) -> None:
    w, gate = _stalled(tmp_path)
    w.submit("removal", target="r-0")
    time.sleep(0.2)
    assert w.close(0.2) is False  # timed out: the file is not closed under the writer
    assert w._fd >= 0
    gate.set()
    assert w._thread is not None
    w._thread.join(5)
    assert not w._thread.is_alive()
    assert w._fd == -1
    assert json.loads(Path(path_of(w)).read_text().splitlines()[0])["row"]["kind"] == "genesis"


def path_of(w: DiagnosticWriter) -> str:
    return str(w.record_path.with_name(w.record_path.name + ".diag"))
