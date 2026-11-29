"""D39-R02 (MEDIUM, D40): a cgroup that is gone is not a stopped one.

Found by the independent review (D39): ``_enforce_reservations()`` read
``exists(target)`` false as ``populated`` false and recorded the stop as
KILLED; ``_enforce()`` did the same for a registered target. The kernel
(cgroup v2) removes a cgroup only when it is EMPTY and forbids rename(2), so a
vanished path says the cgroup was empty when it went -- its processes ended,
or were MOVED out -- never which.

The rules checked here (``supervisor.py``, ``cgroups.py``):

- each read is one ``observe``: ``absent``, ``empty``, ``populated``,
  ``unreadable`` (also a change between opening and reading), checked against
  the identity (inode) recorded at the reservation or the start report:
  ``replaced`` (another cgroup of the same name) or ``foreign``;
- a stop -- or the end of a target known to have run (ATTACHED) -- is confirmed
  only by an ``empty`` read of the SAME cgroup, by the end of every recorded
  process (the init process from the start report; every process seen while
  its stop was requested), or by a new boot;
- otherwise it is KILL_UNCONFIRMED: new work (reserve, register,
  confirm_start) is refused, across restarts, nothing is removed from the
  record, the reservation is not dropped, a replaced cgroup is never removed;
- the legitimate end (systemd's stop of the unit: everything killed, the
  parents removed; D38) is still recognised from the recorded processes.

Synthetic: fake cgroups over the FakeSandbox (``supervisor_world``), and the
real ``CgroupV2`` port over files in a temporary directory. The kernel's
behaviour (kernfs after rmdir, the identity of a real cgroup) is checked only
in a real environment (E-5), not here.
"""

from __future__ import annotations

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


def _reopen(tmp_path: Path, cg: dsw.ParentCgroups, boot: Boot) -> Supervisor:
    return dsw.supervisor(
        tmp_path / "ds", cg, boot=boot, layout="a1-parent", init=False, instance_id="ds-new"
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


def _rogue(ds: Supervisor, sandbox: FakeSandbox) -> tuple[ReceiptId, str]:
    """A reserved parent with a running process and no registration."""
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    sandbox.start_created(receipt)
    return receipt, parent_name(receipt)


def _attached(ds: Supervisor, sandbox: FakeSandbox) -> tuple[ReceiptId, str]:
    """A registered, started target (its init process reported)."""
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(receipt))
    ds.confirm_start(receipt)
    sandbox.start_created(receipt)
    ds.started(receipt, fake_pid(receipt))
    assert ds.view(receipt).state is S.ATTACHED
    return receipt, parent_name(receipt)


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


def _new_work_refused(ds: Supervisor) -> None:
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP
    _refused(lambda: ds.reserve(b.new_id(ReceiptId)))


def _requested(ds: Supervisor, cg: dsw.ParentCgroups, sandbox: FakeSandbox) -> tuple[Any, str]:
    """A reserved parent whose stop is requested (the process resists)."""
    receipt, target = _rogue(ds, sandbox)
    cg.resist.add(target)
    ds.tick()
    assert _reserve_state(ds, receipt) == "KILL_REQUESTED"
    return receipt, target


# ---------------------------------------------- 1. lost while its stop is unconfirmed


@pytest.mark.parametrize("phase", ["KILL_REQUESTED", "KILL_UNCONFIRMED"])
def test_1_a_reserved_parent_that_vanishes_before_its_stop_is_confirmed_is_not_killed(
    tmp_path: Path, phase: str
) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _requested(ds, cg, sandbox)
    if phase == "KILL_UNCONFIRMED":
        boot.ms += CONFIRM_MS
        ds.tick()
        assert _reserve_state(ds, receipt) == "KILL_UNCONFIRMED"
    cg.vanish(target, alive=True)  # the process was moved out, alive; the path is gone
    for _ in range(3):
        boot.ms += CONFIRM_MS
        ds.tick()
    assert _reserve_state(ds, receipt) == "KILL_UNCONFIRMED"  # never KILLED from the path alone
    _new_work_refused(ds)


def test_1_a_registered_target_that_vanishes_while_its_stop_is_requested_is_not_killed(
    tmp_path: Path,
) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    cg.resist.add(target)
    boot.ms += 7_000  # past its deadline
    ds.tick()
    assert ds.view(receipt).state is S.KILL_REQUESTED
    cg.vanish(target, alive=True)
    ds.tick()
    assert ds.view(receipt).state is S.KILL_REQUESTED  # within its confirmation time
    _new_work_refused(ds)
    boot.ms += CONFIRM_MS
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    assert ds.view(receipt).stop_confirmed is False


# ---------------------------------------------------------------- 2. alive, its membership unknown


def test_2_a_running_target_whose_cgroup_vanishes_is_unenforceable(tmp_path: Path) -> None:
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    cg.vanish(target, alive=True)  # its init process lives on, outside any cgroup of ours
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    lost = [e for e in ds.record_entries() if e.get("state") == "KILL_UNCONFIRMED"]
    assert lost[-1]["identity"] == "alive-elsewhere"
    _new_work_refused(ds)


def test_2_unreadable_members_leave_the_end_unknown(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _rogue(ds, sandbox)
    cg.resist.add(target)
    cg.fail_members.add(target)  # no process identity could be recorded
    ds.tick()
    cg.vanish(target, alive=False)  # it did end -- but nothing shows it
    boot.ms += CONFIRM_MS
    ds.tick()
    assert _reserve_state(ds, receipt) == "KILL_UNCONFIRMED"


def test_2_an_unreadable_process_table_leaves_the_end_unknown(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _requested(ds, cg, sandbox)
    cg.vanish(target, alive=False)
    cg.fail_start = True
    boot.ms += CONFIRM_MS
    ds.tick()
    assert _reserve_state(ds, receipt) == "KILL_UNCONFIRMED"


# ---------------------------------------------------------------- 3. the same name, another cgroup


def test_3_a_recreated_cgroup_of_the_same_name_is_never_the_old_one(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _requested(ds, cg, sandbox)
    cg.vanish(target, alive=True)
    cg.recreate(target)  # empty, owned by the supervisor's user, another identity
    boot.ms += CONFIRM_MS
    ds.tick()
    assert _reserve_state(ds, receipt) == "KILL_UNCONFIRMED"  # its emptiness proves nothing
    boot.ms += START_WINDOW_MS
    ds.tick()
    assert cg.exists(target)  # not the supervisor's: never removed
    assert not any(e.get("kind") == "unreserve" for e in ds.record_entries())


def test_3_a_registered_parent_replaced_under_the_same_name_is_unconfirmed(tmp_path: Path) -> None:
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    cg.vanish(target, alive=False)
    cg.recreate(target)
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    unconfirmed = [e for e in ds.record_entries() if e.get("state") == "KILL_UNCONFIRMED"]
    assert unconfirmed[-1]["identity"] == "replaced"


def test_3_a_replaced_reservation_is_not_registered(tmp_path: Path) -> None:
    ds, cg, _sandbox, _boot = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    ds.reserve(receipt)
    cg.parents.pop(parent_name(receipt))
    cg.recreate(parent_name(receipt))
    _refused(lambda: ds.register(_reg(receipt)), DsRefusal.STATE_MISMATCH)


# ---------------------------------------------------------------- 4. a change between two reads


def test_4_the_real_port_reads_one_directory_once(tmp_path: Path) -> None:
    files = dsw.DirCgroups(tmp_path / "cg")
    port = cgm.CgroupV2(files.root, is_cgroup2=lambda _p: True)
    target = "a" * 64
    assert port.observe(target).status == cgm.ABSENT
    made = files.make(target, populated=False)
    seen = port.observe(target)
    assert (seen.status, seen.ino, seen.owned) == (cgm.EMPTY, os.lstat(made).st_ino, True)
    (made / "cgroup.events").unlink()  # the directory is there, its file gone (a removal)
    assert port.observe(target).status == cgm.UNREADABLE  # never "absent", never "empty"
    (made / "cgroup.events").write_text("frozen 0\n")
    assert port.observe(target).status == cgm.UNREADABLE  # no populated line
    other = "b" * 64
    os.symlink(made, files.root / other)
    assert port.observe(other).status == cgm.UNREADABLE  # a link is never followed


def test_4_the_real_port_lists_members_or_fails(tmp_path: Path) -> None:
    files = dsw.DirCgroups(tmp_path / "cg")
    starts = {11: 500, 12: 501}
    port = cgm.CgroupV2(files.root, is_cgroup2=lambda _p: True, start_of=starts.get)
    target = "a" * 64
    made = files.make(target)
    (made / "cgroup.procs").write_text("11\n")
    child = made / ("c" * 64)
    child.mkdir()
    (child / "cgroup.procs").write_text("12\n13\n")  # 13 ended between the two reads
    assert port.members(target) == ((11, 500), (12, 501))
    (child / "cgroup.procs").unlink()
    with pytest.raises(cgm.CgroupError):
        port.members(target)  # never a partial list


def test_4_an_unreadable_read_between_the_kill_and_its_check_is_no_confirmation(
    tmp_path: Path,
) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _requested(ds, cg, sandbox)
    cg.fail_populated.add(target)
    cg.resist.discard(target)
    boot.ms += CONFIRM_MS
    ds.tick()
    assert _reserve_state(ds, receipt) == "KILL_UNCONFIRMED"


def test_4_process_start_times_are_read_safely(tmp_path: Path) -> None:
    proc = tmp_path / "proc"
    (proc / "7").mkdir(parents=True)
    (proc / "7" / "stat").write_text("7 (a b) S " + " ".join(["1"] * 18) + " 4242 9")
    assert cgm.process_start(7, proc) == 4242
    assert cgm.process_start(8, proc) is None  # no such process
    (proc / "7" / "stat").write_text("garbage")
    with pytest.raises(cgm.CgroupError):
        cgm.process_start(7, proc)


# ---------------------------------------------------------------- 5. kept across a restart


def test_5_the_refusal_survives_a_restart_and_nothing_is_dropped(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _requested(ds, cg, sandbox)
    cg.vanish(target, alive=True)
    boot.ms += CONFIRM_MS
    ds.tick()
    _refused(lambda: ds.reserve(b.new_id(ReceiptId)))  # refused before the restart
    ds.close()
    again = _reopen(tmp_path, cg, boot)
    _new_work_refused(again)
    for _ in range(3):
        boot.ms += START_WINDOW_MS
        again.tick()
    _new_work_refused(again)
    assert _reserve_state(again, receipt) == "KILL_UNCONFIRMED"
    assert not any(e.get("kind") == "unreserve" for e in again.record_entries())


# ---------------------------------------------------------------- 6. the legitimate end


def test_6_a_reserved_parent_stopped_normally_is_killed_and_removed(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _rogue(ds, sandbox)
    ds.tick()  # killed (the fake honours cgroup.kill)
    ds.tick()  # an EMPTY read of its own cgroup
    assert _reserve_state(ds, receipt) == "KILLED"
    boot.ms += START_WINDOW_MS + 1
    ds.tick()
    assert not cg.exists(target)
    assert ds.status().health is DsHealth.OK


def test_6_a_path_gone_with_every_recorded_process_ended_is_a_confirmed_stop(
    tmp_path: Path,
) -> None:
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt, target = _requested(ds, cg, sandbox)
    cg.vanish(target, alive=False)  # it ended, and its cgroup was removed
    ds.tick()
    assert _reserve_state(ds, receipt) == "KILLED"
    killed = [e for e in ds.record_entries() if e.get("state") == "KILLED"]
    assert killed[-1]["confirmed_by"] == "ended"
    assert ds.status().health is DsHealth.OK


def test_6_systemds_stop_of_the_unit_is_still_recognised(tmp_path: Path) -> None:
    """D38: KillMode=control-group kills everything, systemd removes the
    parents, a new instance starts. The init process recorded at the start
    report is gone: the target ended; its deadline is closed as before."""
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    ds.close()
    cg.vanish(target, alive=False)
    cg.parents.clear()
    again = _reopen(tmp_path, cg, boot)
    assert again.status().health is DsHealth.OK  # the start-up check accepts it at once
    again.tick()
    assert again.view(receipt).state is S.ATTACHED
    boot.ms += 7_000
    again.tick()
    assert again.view(receipt).state is S.EXPIRED_UNSEEN  # the restored deadline, closed
    assert again.status().health is DsHealth.OK


def test_6_a_new_boot_ends_an_unconfirmed_loss(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    cg.vanish(target, alive=True)
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    ds.close()
    boot.boot_id = "boot-b"  # no process of the old boot is left
    again = _reopen(tmp_path, cg, boot)
    again.tick()
    assert again.view(receipt).state is S.KILLED


def test_6_a_moved_process_that_ends_later_ends_the_loss(tmp_path: Path) -> None:
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    cg.vanish(target, alive=True)
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED  # alive elsewhere: kept
    sandbox.containers[receipt].state = sandbox.containers[receipt].state.__class__.STOPPED
    ds.tick()  # its recorded init process is gone now: the end is shown
    assert ds.view(receipt).state is S.KILLED
    assert ds.status().health is DsHealth.OK


# ---------------------------------------------------------------- 7. registered targets


def test_7_a_registered_target_is_released_only_when_its_end_is_shown(tmp_path: Path) -> None:
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    cg.vanish(target, alive=True)
    _refused(lambda: ds.release(receipt), DsRefusal.STILL_RUNNING)  # gone, alive elsewhere
    ended, _ended_target = _attached(ds, sandbox)
    sandbox.containers[ended].state = sandbox.containers[ended].state.__class__.STOPPED
    assert ds.release(ended).state is S.RELEASED  # an empty read of its own parent


def test_7_a_stop_in_progress_is_never_ended_by_a_release(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    cg.resist.add(target)
    boot.ms += 7_000
    ds.tick()
    assert ds.view(receipt).state is S.KILL_REQUESTED
    _refused(lambda: ds.release(receipt), DsRefusal.STILL_RUNNING)


def test_7_a_start_not_reported_keeps_the_earlier_rule(tmp_path: Path) -> None:
    """D41 (section 3) replaces D40's rule here: CONFIRMED, no start report,
    and the parent vanishes while this instance runs -- whether it ran is not
    known, so it is never taken as "not run": KILL_UNCONFIRMED, new work
    refused. (The name is kept; ``test_d41_*`` has the other cases.)"""
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(receipt))
    ds.confirm_start(receipt)
    cg.parents.pop(parent_name(receipt))
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP


# ---------------------------------------------------------------- 8. holds and results


def test_8_an_unknown_end_is_never_reported_as_a_confirmed_stop(tmp_path: Path) -> None:
    """The supervisor never releases a cost hold itself; what P2 and the
    runtime read from it stays "not confirmed", so an unknown outcome keeps
    its hold (``test_wp2_02_sandbox_gate``: an unconfirmed stop is an unknown
    outcome)."""
    ds, cg, sandbox, _boot = _world(tmp_path)
    receipt, target = _attached(ds, sandbox)
    cg.vanish(target, alive=True)
    ds.tick()
    view = ds.view(receipt)
    assert (view.stop_requested, view.stop_confirmed) == (True, False)
    status = ds.status()
    assert status.unconfirmed == 1
    assert status.health is DsHealth.UNCONFIRMED_STOP
    _refused(lambda: ds.register(_reg(b.new_id(ReceiptId))))
    _refused(lambda: ds.confirm_start(receipt))


def test_nothing_outside_the_delegated_root_is_touched(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    _receipt, target = _requested(ds, cg, sandbox)
    cg.vanish(target, alive=True)
    for _ in range(3):
        boot.ms += CONFIRM_MS
        ds.tick()
    assert set(cg.kills) == {target}  # only its own target, by cgroup.kill
