"""D65-A: regressions for D64-01 (incomplete historical membership).

Fakes only: the "moved out" member is a trusted administrator's change in a
fake cgroup tree, not a demonstrated escape of an untrusted container."""

from __future__ import annotations

import os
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
    observation_problems,
    verify_diagnostic,
)
from agent_core_supervisor.record import SupervisorRecord
from agent_core_supervisor.supervisor import DsRefusedError, Supervisor
from support import builders as b
from support import supervisor_world as dsw

MEMBER = 9_100


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


class World:
    def __init__(self, where: Path) -> None:
        self.where = where
        self.sandbox = FakeSandbox()
        self.cg = dsw.ParentCgroups(self.sandbox)
        self.boot = Boot()
        self.n = 0
        self.ds = self.open()

    def open(self, *, init: bool = True, invocation: str = "inv-fixed", **kw: Any) -> Supervisor:
        return dsw.supervisor(
            self.where,
            self.cg,
            boot=self.boot,
            layout="a1-parent",
            init=init,
            invocation=invocation,
            **kw,
        )

    def restart(self, *, invocation: str = "inv-fixed") -> Supervisor:
        self.ds.close()
        self.n += 1
        self.ds = self.open(init=False, instance_id=f"ds-{self.n + 1}", invocation=invocation)
        return self.ds

    def attached(self) -> ReceiptId:
        receipt = b.new_id(ReceiptId)
        reserved = self.ds.reserve(receipt)
        self.sandbox.create(
            receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent
        )
        self.ds.register(
            Registration(
                receipt_id=receipt,
                attempt_id=b.new_id(AttemptId),
                container_id=container_id_of(receipt),
                deadline_ms=5_000,
                grace_ms=1_000,
                p2_instance=b.new_id(BrokerInstanceId),
            )
        )
        self.ds.confirm_start(receipt)
        self.sandbox.start_created(receipt)
        self.ds.started(receipt, fake_pid(receipt))
        return receipt


def _fail_next_append(ds: Supervisor) -> None:
    """The next members append fails before any byte (and the record breaks)."""
    record = ds._record
    assert record is not None
    real = record.append

    def append(event: dict[str, Any]) -> None:
        if event.get("kind") == "members":
            raise OSError("no space left on device")
        real(event)

    record.append = append  # type: ignore[method-assign]


def _member_seen_then_crash(w: World, receipt: ReceiptId, *, fail: bool) -> str:
    """At the deadline a live member never recorded before is seen; its
    append fails (``fail``) or succeeds; the kill fails; the unit crashes."""
    target = parent_name(receipt)
    w.cg.extra[target] = {MEMBER}
    w.cg.fail_kill.add(target)
    w.boot.ms += 6_000
    if fail:
        _fail_next_append(w.ds)
    w.ds.tick()
    assert w.ds.view(receipt).state is S.KILL_REQUESTED
    return target


def _member_moves_out(w: World, target: str) -> None:
    w.cg.outside.add(MEMBER)  # alive, elsewhere
    w.cg.extra.pop(target, None)


def _cgroup_disappears(w: World, receipt: ReceiptId, target: str) -> None:
    w.sandbox.containers[receipt].state = SandboxState.STOPPED  # its init ends
    w.cg.parents.pop(target, None)


def _final(ds: Supervisor, receipt: ReceiptId, w: World) -> S:
    ds.tick()
    w.boot.ms += 3_000
    ds.tick()
    return ds.view(receipt).state


def _no_namespace_init_kill(ds: Supervisor) -> bool:
    return not any(
        (e.get("basis") or {}).get("confirmation_basis") == "ended_namespace_init"
        for e in ds.record_entries()
        if e.get("state") == "KILLED"
    )


# ---------------------------------------------------------------- the D64-01 counterexample


def test_d64_01_a_complete_current_list_after_a_restart_is_not_a_complete_history(
    tmp_path: Path,
) -> None:
    """1. a new live member is not persisted (the append fails); 2. crash;
    3. restart; 4. a complete CURRENT list is read; 5. the cgroup disappears;
    6. the unrecorded member lives on. Before D65: KILLED (namespace init)."""
    w = World(tmp_path / "ds")
    receipt = w.attached()
    target = _member_seen_then_crash(w, receipt, fail=True)
    _member_moves_out(w, target)
    again = w.restart()
    again.tick()  # a complete current list: the init only (the member left)
    _cgroup_disappears(w, receipt, target)
    assert _final(again, receipt, w) is S.KILL_UNCONFIRMED
    assert _no_namespace_init_kill(again)
    with pytest.raises(DsRefusedError):  # admission stays refused
        again.reserve(b.new_id(ReceiptId))


def test_d64_01_repeated_current_reads_never_restore_the_history(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt = w.attached()
    target = _member_seen_then_crash(w, receipt, fail=True)
    _member_moves_out(w, target)
    again = w.restart()
    for _ in range(4):  # list after list, every one complete
        again.tick()
        w.boot.ms += 500
    _cgroup_disappears(w, receipt, target)
    assert _final(again, receipt, w) is S.KILL_UNCONFIRMED
    assert _no_namespace_init_kill(again)


def test_d64_01_uncertainty_survives_several_restarts(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt = w.attached()
    target = _member_seen_then_crash(w, receipt, fail=True)
    _member_moves_out(w, target)
    for _ in range(3):
        w.restart().tick()  # each instance reads a complete current list
    _cgroup_disappears(w, receipt, target)
    assert _final(w.ds, receipt, w) is S.KILL_UNCONFIRMED
    assert _no_namespace_init_kill(w.ds)
    basis = next(
        e["basis"]
        for e in reversed(w.ds.record_entries())
        if e.get("receipt_id") == str(receipt) and e.get("state") == "KILL_UNCONFIRMED"
    )
    ended = basis.get("ended") or {}
    assert (ended.get("supporting") or {}).get("member_history") == (
        "continuity_unprovable_after_restart"
    )


def test_d64_01_control_a_successful_append_still_gives_no_inference_after_restart(
    tmp_path: Path,
) -> None:
    """The control: the append succeeded. The member is in the record, so
    the restart's alive check sees it; the inference is refused anyway
    (continuity is not provable after a restart; the conservative rule)."""
    w = World(tmp_path / "ds")
    receipt = w.attached()
    target = _member_seen_then_crash(w, receipt, fail=False)
    _member_moves_out(w, target)
    again = w.restart()
    again.tick()
    _cgroup_disappears(w, receipt, target)
    assert _final(again, receipt, w) is S.KILL_UNCONFIRMED


def test_d64_01_control_the_original_cp1_prime_without_a_current_read(tmp_path: Path) -> None:
    """The original CP-1' (D63-A): the cgroup is gone before the restart."""
    w = World(tmp_path / "ds")
    receipt = w.attached()
    target = _member_seen_then_crash(w, receipt, fail=True)
    _member_moves_out(w, target)
    _cgroup_disappears(w, receipt, target)
    again = w.restart()
    assert _final(again, receipt, w) is S.KILL_UNCONFIRMED


# ---------------------------------------------------------------- what still confirms


def test_d64_01_the_same_instance_keeps_its_namespace_init_confirmation(tmp_path: Path) -> None:
    """No restart: this instance watched the receipt from its registration
    (every write is applied in memory, a failed one included), so the end
    of the recorded init with every recorded member ended still confirms."""
    w = World(tmp_path / "ds")
    receipt = w.attached()
    target = parent_name(receipt)
    w.cg.fail_kill.add(target)
    w.boot.ms += 6_000
    w.ds.tick()
    _cgroup_disappears(w, receipt, target)
    w.cg.fail_kill.clear()
    w.ds.tick()
    w.ds.tick()
    assert w.ds.view(receipt).state is S.KILLED
    basis = next(e["basis"] for e in w.ds.record_entries() if e.get("state") == "KILLED")
    assert basis["confirmation_basis"] == "ended_namespace_init"


def test_d64_01_same_identity_empty_still_confirms_after_a_restart(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt = w.attached()
    target = _member_seen_then_crash(w, receipt, fail=True)
    w.cg.fail_kill.clear()
    w.cg.outside.add(MEMBER)
    w.cg.extra.pop(target, None)  # the member gone, the parent still there
    again = w.restart()
    again.tick()
    again.tick()
    assert again.view(receipt).state is S.KILLED
    basis = next(e["basis"] for e in again.record_entries() if e.get("state") == "KILLED")
    assert basis["confirmation_basis"] == "same_cgroup_empty"


def test_d64_01_a_new_boot_still_confirms_after_a_restart(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt = w.attached()
    target = _member_seen_then_crash(w, receipt, fail=True)
    _member_moves_out(w, target)
    again = w.restart()
    again.tick()
    _cgroup_disappears(w, receipt, target)
    w.boot.boot_id = "boot-b"
    again.tick()
    assert again.view(receipt).state is S.KILLED
    basis = next(e["basis"] for e in again.record_entries() if e.get("state") == "KILLED")
    assert basis["confirmation_basis"] == "ended_new_boot"


def test_d64_01_a_unit_stop_still_confirms_an_unseen_absent_cgroup(tmp_path: Path) -> None:
    """The unit was stopped (KillMode=control-group) and its cgroup removed
    before the new invocation ever saw it: the unit-stop path, unchanged."""
    w = World(tmp_path / "ds")
    receipt = w.attached()
    target = parent_name(receipt)
    _cgroup_disappears(w, receipt, target)
    again = w.restart(invocation="inv-second")
    w.boot.ms += 6_000
    again.tick()
    again.tick()
    assert again.view(receipt).state in (S.KILLED, S.EXPIRED_UNSEEN)
    for e in again.record_entries():
        if e.get("receipt_id") == str(receipt) and e.get("state") == "KILLED":
            assert e["basis"]["confirmation_basis"] == "ended_unit_stop"


# ---------------------------------------------------------------- D64-05 observation validity


KEY = dsw.DS_KEY


def _record(tmp_path: Path) -> tuple[Path, str]:
    path = tmp_path / "ds" / "deadline-supervisor.log"
    Supervisor.initialize(path, KEY)
    record = SupervisorRecord.open(path, KEY)
    record_id = record.record_id
    record.close()
    return path, record_id


NEED = RequiredObservation(
    "removal", "r-1", "rcp-1", site="release", fields=("result", "start_ns", "return_ns")
)
ROW: dict[str, Any] = {
    "kind": "removal",
    "target": "r-1",
    "receipt_id": "rcp-1",
    "site": "release",
    "result": "removed_by_ds",
    "seen_before": "empty",
    "seen_after": "absent",
    "start_ns": 10,
    "return_ns": 20,
}


def _verdict(tmp_path: Path, rows: list[dict[str, Any]], need: list[RequiredObservation]) -> Any:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id, start_thread=False)
    w.begin("s1", need, run_id="run-1")
    for row in rows:
        w.submit(**row)
    w.seal("s1")
    w.run_pending()
    return verify_diagnostic(path, KEY, record_id, "s1", required=need, run_id="run-1")


def test_d64_05_one_valid_operation_is_complete(tmp_path: Path) -> None:
    assert _verdict(tmp_path, [ROW], [NEED]).complete


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"start_ns": -5}, "invalid start_ns"),  # before D65: complete
        ({"result": {}}, "invalid result"),  # an empty result object: before D65 complete
        ({"result": "made_up"}, "invalid result"),
        ({"result": "failed"}, "without its error"),
        ({"start_ns": 30}, "returns before it starts"),
        ({"seen_before": "nowhere"}, "invalid seen_before"),
        ({"return_ns": True}, "invalid return_ns"),
        ({"receipt_id": {}}, "missing removal"),  # not this episode at all
        ({"site": "cleanup_retry"}, "missing removal"),  # another operation
        ({"target": "r-2"}, "missing removal"),
    ],
)
def test_d64_05_invalid_values_or_identities_are_incomplete(
    tmp_path: Path, change: dict[str, Any], problem: str
) -> None:
    verdict = _verdict(tmp_path, [{**ROW, **change}], [NEED])
    assert not verdict.complete
    assert any(problem in p for p in verdict.problems), verdict.problems


def test_d64_05_one_observation_never_satisfies_two_requirements(tmp_path: Path) -> None:
    """Before D65: two identical requirements, one observation: complete."""
    verdict = _verdict(tmp_path, [ROW], [NEED, NEED])
    assert not verdict.complete
    assert any("ambiguous" in p for p in verdict.problems)


def test_d64_05_a_siteless_requirement_beside_a_specific_one_is_ambiguous(
    tmp_path: Path,
) -> None:
    loose = RequiredObservation("removal", "r-1", "rcp-1", site=None)
    verdict = _verdict(tmp_path / "a", [ROW, {**ROW, "start_ns": 11}], [NEED, loose])
    assert not verdict.complete
    assert any("ambiguous" in p for p in verdict.problems)


def test_d64_05_repeated_episodes_need_their_multiplicity(tmp_path: Path) -> None:
    twice = RequiredObservation(
        "removal", "r-1", "rcp-1", site="release", count=2, fields=("result",)
    )
    second = {**ROW, "start_ns": 30, "return_ns": 40}
    assert _verdict(tmp_path / "a", [ROW, second], [twice]).complete
    assert not _verdict(tmp_path / "b", [ROW], [twice]).complete
    assert not _verdict(tmp_path / "c", [ROW, second, second], [twice]).complete


def test_d64_05_supplementary_rows_are_validated_and_extras_refused(tmp_path: Path) -> None:
    persisted = {"kind": "persisted", "receipt_id": "rcp-1", "main_seq": 3, "persisted_ns": 5}
    assert _verdict(tmp_path / "a", [ROW, persisted], [NEED]).complete
    bad = {**persisted, "persisted_ns": -1}
    assert not _verdict(tmp_path / "b", [ROW, bad], [NEED]).complete
    stray = {**ROW, "kind": "kill_attempt_failed"}
    assert not _verdict(tmp_path / "c", [ROW, stray], [NEED]).complete


def test_d64_05_observation_problems_of_a_genuine_supervisor_row() -> None:
    genuine = {
        "kind": "removal",
        "v": 1,
        "site": "release",
        "target": "agentcore-x",
        "receipt_id": "rcp-1",
        "expected_ino": {"not_applicable": "no_identity_recorded"},
        "boot_id": "boot-a",
        "invocation": {"not_observed": "no_invocation"},
        "main_ref": {"not_applicable": "no_main_record_event"},
        "result": "left:foreign",
        "seen_before": "foreign",
        "seen_after": "foreign",
        "ino": None,
        "start_ns": 1,
        "return_ns": 2,
    }
    assert observation_problems(genuine) == []


# ---------------------------------------------------------------- D64-06 timeout semantics


def _slow(seconds: float) -> Any:
    def fsync(fd: int) -> None:
        time.sleep(seconds)
        os.fsync(fd)

    return fsync


def test_d64_06_a_synchronous_writer_never_writes_inside_flush(tmp_path: Path) -> None:
    """Before D65: flush(0.005) wrote the row itself and returned after the
    slow fsync (about 60 ms), late, then said False."""
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id, start_thread=False)
    w.fsync = _slow(0.06)
    w.submit(**ROW)
    started = time.monotonic()
    assert w.flush(0.005) is False
    assert time.monotonic() - started < 0.03
    assert w.written == 0  # still queued: incomplete evidence, never lost
    assert w.run_pending() is True  # the explicitly synchronous, unbounded path
    assert w.written == 1
    assert w.flush(0.005) is True  # nothing left: flushed
    assert w.close(1.0)


def test_d64_06_a_threaded_writer_keeps_the_callers_timeout(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id)
    w.fsync = _slow(0.1)
    w.submit(**ROW)
    started = time.monotonic()
    assert w.flush(0.005) is False
    assert time.monotonic() - started < 0.05
    assert w.flush(5.0) is True  # it completes later, in the writer
    assert w.close(2.0)
    assert w._fd == -1


def test_d64_06_a_late_writer_still_gives_its_file_back(tmp_path: Path) -> None:
    path, record_id = _record(tmp_path)
    w = DiagnosticWriter(path, KEY, record_id)
    w.fsync = _slow(0.2)
    w.submit(**ROW)
    time.sleep(0.02)  # the writer is inside the slow fsync
    assert w.close(0.01) is False  # not in time: reported, the file left to the writer
    assert w.failed is not None
    deadline = time.monotonic() + 2.0
    while w._fd != -1 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert w._fd == -1  # reclaimed by the writer itself
