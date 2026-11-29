"""D41: the remaining safety conditions of D39-R02.

1. The cgroup that is checked is the cgroup that is acted on: ``cgroup.kill``,
   the removal and the member list go through the directory opened and
   identified (inode; A1: owner); a cgroup of the same name made in between is
   never killed, removed or listed; nothing is killed by its name alone (the
   FAIL_SAFE sweep of every sandbox cgroup under the delegated root, approved
   for an untrusted record, is the one exception, unchanged).
2. A target CONFIRMED (its start not reported) whose parent is lost while this
   instance runs is not known not to have run: KILL_UNCONFIRMED, new work
   refused, kept across a restart, never "not run".
3. The end of the RECORDED processes is not the end of every process: only a
   PID namespace's init among them (from the start report, or found in a list
   of its processes) carries the ones never recorded; a list without one
   proves nothing more than itself.
4. The legitimate end is still recognised: systemd's stop of the unit (a new
   invocation, KillMode=control-group killed the whole cgroup before removing
   it; D34, D38) ends what the earlier invocation recorded and this one never
   saw; a new boot ends everything.

Synthetic: fake cgroups (``supervisor_world``) and the real ``CgroupV2`` over
files in a temporary directory; kernfs itself and a real systemd stop are
checked only in a real environment (E-5).
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.supervisor import DsHealth, DsRefusal, Registration, parent_name
from agent_core.types.supervisor import TargetState as S
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor import cgroups as cgm
from agent_core_supervisor.supervisor import DsRefusedError, Supervisor
from support import builders as b
from support import supervisor_world as dsw

CONFIRM_MS = 2_000
START_WINDOW_MS = 10_000


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


def _world(tmp_path: Path) -> tuple[Supervisor, dsw.ParentCgroups, FakeSandbox, Boot]:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    return dsw.supervisor(tmp_path / "ds", cg, boot=boot, layout="a1-parent"), cg, sandbox, boot


def _reopen(tmp_path: Path, cg: dsw.ParentCgroups, boot: Boot, **kw: Any) -> Supervisor:
    return dsw.supervisor(
        tmp_path / "ds", cg, boot=boot, layout="a1-parent", init=False, instance_id="ds-2", **kw
    )


def _reg(receipt: ReceiptId) -> Registration:
    return Registration(
        receipt_id=receipt,
        attempt_id=b.new_id(AttemptId),
        container_id=container_id_of(receipt),
        deadline_ms=5_000,
        grace_ms=1_000,
        p2_instance=b.new_id(BrokerInstanceId),
    )


def _confirmed(ds: Supervisor, sandbox: FakeSandbox) -> tuple[ReceiptId, str]:
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(receipt))
    ds.confirm_start(receipt)
    return receipt, parent_name(receipt)


def _attached(ds: Supervisor, sandbox: FakeSandbox) -> tuple[ReceiptId, str]:
    receipt, target = _confirmed(ds, sandbox)
    sandbox.start_created(receipt)
    ds.started(receipt, fake_pid(receipt))
    return receipt, target


def _rogue(ds: Supervisor, cg: dsw.ParentCgroups, *, pid: int = 9_002) -> tuple[ReceiptId, str]:
    """A reserved parent holding a process that is not a namespace's init."""
    receipt = b.new_id(ReceiptId)
    ds.reserve(receipt)
    target = parent_name(receipt)
    cg.extra[target] = {pid}
    return receipt, target


def _reserve_state(ds: Supervisor, receipt: ReceiptId) -> str | None:
    states = [
        e["state"]
        for e in ds.record_entries()
        if e.get("kind") == "reserve_state" and e.get("receipt_id") == str(receipt)
    ]
    return states[-1] if states else None


def _refused(call: Any, code: DsRefusal = DsRefusal.UNCONFIRMED_STOP) -> None:
    with pytest.raises(DsRefusedError) as caught:
        call()
    assert caught.value.code is code


def _identity(ds: Supervisor, receipt: ReceiptId) -> str | None:
    found = [
        e.get("identity")
        for e in ds.record_entries()
        if e.get("receipt_id") == str(receipt) and e.get("state") == "KILL_UNCONFIRMED"
    ]
    return found[-1] if found else None


# ---------------------------------------------------------------- 1 to 4: checked = acted on


def test_1_2_a_cgroup_made_after_the_check_is_never_killed(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    first = cg.inos[target]
    boot.ms += 7_000  # past its deadline: it must be stopped
    cg.swap.add(target)  # replaced right between the observation and the kill
    ds.tick()
    assert cg.checked_kills == []  # the new one was never written to
    assert cg.inos[target] != first
    assert ds.view(receipt).state is S.KILL_REQUESTED
    assert [
        e.get("written") for e in ds.record_entries() if e.get("state") == "KILL_REQUESTED"
    ] == [False]
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED  # another cgroup now: unenforceable
    assert _identity(ds, receipt) == "replaced"
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP


def test_3_a_cgroup_made_before_the_removal_is_never_removed(tmp_path: Path) -> None:
    ds, cg, _sandbox, boot = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    ds.reserve(receipt)  # never registered: removed after its start window
    target = parent_name(receipt)
    cg.swap.add(target)
    boot.ms += START_WINDOW_MS + 1
    ds.tick()
    assert cg.removed == []
    assert cg.exists(target)  # the other cgroup is left alone
    assert ds.status().cleanup_pending == 1  # and stays counted


def test_4_an_unreadable_cgroup_is_killed_only_through_its_identity(tmp_path: Path) -> None:
    """Its state unreadable: the kill still goes only to the directory that
    opens as the recorded identity, owned (``kill_checked``); never by name."""
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    cg.fail_populated.add(target)
    boot.ms += 7_000
    ds.tick()
    first = cg.inos[target]
    assert cg.checked_kills == [(target, first)]
    cg.swap.add(target)  # now it would open as another one
    boot.ms += CONFIRM_MS
    ds.tick()
    assert cg.checked_kills == [(target, first)]  # the other one: never written to
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED


def test_4_no_identity_at_all_means_no_kill(tmp_path: Path) -> None:
    ds, cg, _sandbox, _boot = _world(tmp_path)
    nothing = cgm.Observation(cgm.UNREADABLE)  # could not even be opened
    assert ds._kill({"target": "r-" + "a" * 32}, nothing) is False
    assert cg.checked_kills == []
    assert cg.kills == []


def test_4_a_foreign_owner_stops_enforcement_without_a_kill(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    cg.foreign.add(target)
    boot.ms += 7_000
    ds.tick()
    assert cg.checked_kills == []
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    assert _identity(ds, receipt) == "foreign"


def test_the_fail_safe_sweep_keeps_its_approved_scope(tmp_path: Path) -> None:
    """An untrusted record (FAIL_SAFE): every sandbox cgroup under the
    delegated root is killed by name -- the one approved exception."""
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    cg.create("r-" + "a" * 32)
    cg.create("r-" + "b" * 32)
    path = tmp_path / "ds" / "deadline-supervisor.log"
    path.parent.mkdir(parents=True)
    path.write_text("not a record\n")
    ds = dsw.supervisor(tmp_path / "ds", cg, boot=Boot(), layout="a1-parent", init=False)
    assert ds.status().health is DsHealth.FAIL_SAFE
    assert sorted(cg.kills) == sorted(cg.parents)
    assert cg.checked_kills == []


# ---------------------------------------- 5, 6: CONFIRMED, its start unknown


def test_5_a_confirmed_target_lost_before_its_start_report_is_unknown(tmp_path: Path) -> None:
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt, target = _confirmed(ds, sandbox)
    sandbox.start_created(receipt)  # it did start; the report has not arrived
    cg.vanish(target, alive=True)
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    assert _identity(ds, receipt) == "start-unknown"
    view = ds.view(receipt)
    assert (view.stop_requested, view.stop_confirmed) == (True, False)


def test_5_a_start_seen_running_without_its_report_keeps_who_runs(tmp_path: Path) -> None:
    """CONFIRMED and populated: the processes are recorded (its init among
    them); once they ended, a later loss of the parent is shown to be an end."""
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt, target = _confirmed(ds, sandbox)
    sandbox.start_created(receipt)
    ds.tick()
    members = [e for e in ds.record_entries() if e.get("kind") == "members"]
    assert members[-1]["inits"] == [[fake_pid(receipt), 1]]
    cg.vanish(target, alive=False)  # it ended, then its parent was removed
    ds.tick()
    assert ds.view(receipt).state is S.CONFIRMED  # an end shown: nothing unknown
    assert ds.status().health is DsHealth.OK


def test_6_an_unknown_start_refuses_new_work(tmp_path: Path) -> None:
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt, target = _confirmed(ds, sandbox)
    cg.parents.pop(target)
    ds.tick()
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP
    _refused(lambda: ds.reserve(b.new_id(ReceiptId)))
    _refused(lambda: ds.register(_reg(b.new_id(ReceiptId))))
    _refused(lambda: ds.confirm_start(receipt))
    _refused(lambda: ds.release(receipt), DsRefusal.STILL_RUNNING)


# ---------------------------------------------------------------- 7, 8: recorded vs every process


def test_7_a_known_child_left_after_its_init_ended_is_not_an_end(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    cg.extra[target] = {9_001}  # a child of the container (not a namespace init)
    cg.resist.add(target)
    boot.ms += 7_000
    ds.tick()  # recorded: its init and the child
    sandbox.containers[receipt].state = sandbox.containers[receipt].state.__class__.STOPPED
    boot.ms += CONFIRM_MS
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED  # still populated by the child
    cg.vanish(target, alive=True)  # the child moved out, alive
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED  # a recorded one is alive


def test_8_a_list_without_an_init_proves_only_itself(tmp_path: Path) -> None:
    ds, cg, _sandbox, boot = _world(tmp_path)
    receipt, target = _rogue(ds, cg)
    cg.resist.add(target)
    ds.tick()  # KILL_REQUESTED, its process recorded (not a namespace's init)
    assert _reserve_state(ds, receipt) == "KILL_REQUESTED"
    cg.vanish(target, alive=False)  # the recorded one ended; others may not have
    boot.ms += CONFIRM_MS
    ds.tick()
    assert _reserve_state(ds, receipt) == "KILL_UNCONFIRMED"


def test_8_an_incomplete_member_list_is_never_recorded(tmp_path: Path) -> None:
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt, target = _confirmed(ds, sandbox)
    sandbox.start_created(receipt)
    cg.fail_members.add(target)
    ds.tick()
    assert not any(e.get("kind") == "members" for e in ds.record_entries())
    cg.vanish(target, alive=False)
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED  # nothing shows its end


# ---------------------------------------- 9, 10: restart; the legitimate end


def test_9_an_unknown_state_survives_a_restart(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _confirmed(ds, sandbox)
    cg.parents.pop(target)
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    ds.close()
    again = _reopen(tmp_path, cg, boot)  # a new invocation, but the loss came first
    again.tick()
    assert again.view(receipt).state is S.KILL_UNCONFIRMED
    assert again.status().health is DsHealth.UNCONFIRMED_STOP


def test_10_systemds_stop_of_the_unit_ends_what_the_earlier_invocation_had(
    tmp_path: Path,
) -> None:
    """D38's case: the start not yet reported when the supervisor crashed;
    systemd killed the whole unit cgroup and removed the parents."""
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _confirmed(ds, sandbox)
    stopping, stop_target = _attached(ds, sandbox)
    cg.resist.add(stop_target)
    boot.ms += 7_000
    ds.tick()  # the second one's stop is requested
    ds.close()
    cg.vanish(target, alive=False)
    cg.vanish(stop_target, alive=False)
    cg.parents.clear()
    again = _reopen(tmp_path, cg, boot)
    again.tick()
    assert again.view(stopping).state is S.KILLED
    assert again.view(receipt).state is S.EXPIRED_UNSEEN  # past its deadline: closed
    assert again.status().health is DsHealth.OK


def test_10_without_systemds_invocation_the_restart_proves_nothing(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, _target = _confirmed(ds, sandbox)
    ds.close()
    cg.parents.clear()
    again = _reopen(tmp_path, cg, boot, invocation=None)
    again.tick()
    assert again.view(receipt).state is S.KILL_UNCONFIRMED


def test_10_a_loss_this_invocation_saw_is_never_the_units_stop(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _confirmed(ds, sandbox)
    ds.close()
    again = _reopen(tmp_path, cg, boot)
    again.tick()  # this invocation sees the parent
    cg.parents.pop(target)  # then it is removed while this invocation runs
    again.tick()
    assert again.view(receipt).state is S.KILL_UNCONFIRMED


def test_10_a_reserved_container_with_its_init_recorded_ends_cleanly(tmp_path: Path) -> None:
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    sandbox.start_created(receipt)  # a container in a reserved parent: its init recorded
    cg.resist.add(parent_name(receipt))
    ds.tick()
    cg.vanish(parent_name(receipt), alive=False)
    ds.tick()
    assert _reserve_state(ds, receipt) == "KILLED"


def test_10_a_new_boot_ends_any_unknown_start(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _confirmed(ds, sandbox)
    cg.parents.pop(target)
    ds.tick()
    ds.close()
    boot.boot_id = "boot-b"
    again = _reopen(tmp_path, cg, boot)
    again.tick()
    assert again.view(receipt).state is S.KILLED


# ---------------------------------------------------------------- 11: holds


def test_11_an_unknown_start_is_never_a_confirmed_stop(tmp_path: Path) -> None:
    """The supervisor never releases a hold; what it reports stays "not
    confirmed", so P2 and the runtime keep the outcome unknown with its hold
    and never re-run it (``test_wp2_02_sandbox_gate``, ``test_wp15_scenarios``)."""
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt, target = _confirmed(ds, sandbox)
    cg.parents.pop(target)
    ds.tick()
    view = ds.view(receipt)
    assert view.stop_confirmed is False
    assert ds.status().unconfirmed == 1


# ---------------------------------------------------------------- the real port (files)


def _port(tmp_path: Path, **kw: Any) -> tuple[dsw.DirCgroups, cgm.CgroupV2]:
    files = dsw.DirCgroups(tmp_path / "cg")
    return files, cgm.CgroupV2(files.root, is_cgroup2=lambda _p: True, **kw)


def test_the_real_kill_is_written_only_to_the_identified_cgroup(tmp_path: Path) -> None:
    files, port = _port(tmp_path)
    target = "a" * 64
    made = files.make(target)
    ino = os.lstat(made).st_ino
    port.kill_checked(target, ino)
    assert files.killed(target)
    (made / "cgroup.kill").write_text("")
    with pytest.raises(cgm.CgroupError):
        port.kill_checked(target, ino + 1)  # another identity: nothing written
    assert not files.killed(target)
    other = "b" * 64
    os.symlink(made, files.root / other)
    with pytest.raises(cgm.CgroupError):
        port.kill_checked(other, ino)  # a link is never followed
    assert not files.killed(target)


def test_the_real_kill_needs_the_owner_in_a1(tmp_path: Path) -> None:
    files, port = _port(tmp_path)
    target = "a" * 64
    made = files.make(target)
    if os.geteuid() == 0:
        os.chown(made, 65534, 65534)
        with pytest.raises(cgm.CgroupError):
            port.kill_checked(target, os.lstat(made).st_ino)
        loose = cgm.CgroupV2(files.root, is_cgroup2=lambda _p: True, require_owner=False)
        loose.kill_checked(target, os.lstat(made).st_ino)  # the systemd layout: identity only
        assert files.killed(target)


def test_the_real_removal_removes_only_the_identified_empty_cgroup(tmp_path: Path) -> None:
    files, port = _port(tmp_path)
    target = "a" * 64
    made = files.make(target, populated=False)
    child = made / ("c" * 64)
    child.mkdir()
    old = os.lstat(made).st_ino
    removed: list[str] = []

    def rmdir(name: str, *, dir_fd: int) -> None:
        removed.append(name)
        for leaf in ("cgroup.events", "cgroup.kill", "cgroup.procs"):
            with contextlib.suppress(OSError):
                os.unlink(leaf, dir_fd=os.open(name, os.O_RDONLY, dir_fd=dir_fd))
        os.rmdir(name, dir_fd=dir_fd)

    for leaf in ("cgroup.events", "cgroup.kill", "cgroup.procs"):
        (made / leaf).unlink()
    port.remove_checked(target, old, rmdir=rmdir)
    assert removed == ["c" * 64, target]
    assert not made.exists()
    again = files.make(target, populated=False)  # the same name, another cgroup
    with pytest.raises(cgm.CgroupError):
        port.remove_checked(target, old, rmdir=rmdir)
    assert again.exists()


def test_the_real_member_list_is_of_the_identified_cgroup_only(tmp_path: Path) -> None:
    starts = {11: 500}
    files, port = _port(tmp_path, start_of=starts.get)
    target = "a" * 64
    made = files.make(target)
    (made / "cgroup.procs").write_text("11\n")
    assert port.members(target, os.lstat(made).st_ino) == ((11, 500),)
    with pytest.raises(cgm.CgroupError):
        port.members(target, os.lstat(made).st_ino + 1)


def test_a_pid_namespace_init_is_told_from_nspid(tmp_path: Path) -> None:
    proc = tmp_path / "proc"
    for pid, nspid in ((7, "7\t1"), (8, "8\t3"), (9, "9")):
        (proc / str(pid)).mkdir(parents=True)
        (proc / str(pid) / "status").write_text(f"Name:\tx\nNSpid:\t{nspid}\n")
    (proc / "10").mkdir()
    (proc / "10" / "status").write_text("Name:\tx\n")
    assert cgm.process_is_ns_init(7, proc) is True  # PID 1 of its own namespace
    assert cgm.process_is_ns_init(8, proc) is False
    assert cgm.process_is_ns_init(9, proc) is False  # the host's namespace, not 1
    assert cgm.process_is_ns_init(10, proc) is None  # no NSpid: cannot tell
    assert cgm.process_is_ns_init(11, proc) is None  # gone
