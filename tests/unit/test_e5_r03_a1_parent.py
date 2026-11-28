"""E5-R03 (D24): A1 in the product, the layout E-5 found feasible.

The supervisor (not root, no capabilities) owns a systemd-delegated subtree.
Per registration it reserves a parent cgroup ``r-<receipt hash>`` before the
container exists; P2 creates the container with ``HostConfig.CgroupParent``
set to it; the supervisor enforces the deadline on the parent (``cgroup.kill``
of the parent stops the whole subtree, including Docker's root-owned child).

Checked here (Fake cgroups over the FakeSandbox, and the real ``CgroupV2``
files in a temporary directory; nothing of the host's systemd or cgroups):
the Receipt and its parent are bound one to one; supervision is established
before the start; the process must be in ``<parent>/<container id>``; only
reserved parents are touched; the deadline holds with P1 and P2 gone; a stop
request is not a stop confirmation; an unconfirmed stop or a parent that is
not the supervisor's own refuses new work; reserved parents are removed after
use and a failed removal is counted and retried; a restart restores the
record, and a parent that is gone or reappears foreign is never trusted.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.supervisor import DsHealth, DsRefusal, Registration, parent_name
from agent_core.types.supervisor import TargetState as S
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor.cgroups import CgroupV2, prepare_a1_subtree
from agent_core_supervisor.supervisor import DsRefusedError, Supervisor
from support import broker_world as bw
from support import builders as b
from support import supervisor_world as dsw

LOC = dsw.ParentCgroups.LOCATION


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


def _world(tmp_path: Path) -> tuple[Supervisor, dsw.ParentCgroups, FakeSandbox, Boot]:
    sandbox = FakeSandbox()
    cgroups = dsw.ParentCgroups(sandbox)
    boot = Boot()
    ds = dsw.supervisor(tmp_path / "ds", cgroups, boot=boot, layout="a1-parent")
    return ds, cgroups, sandbox, boot


def _reg(receipt: ReceiptId, *, deadline_ms: int = 5_000) -> Registration:
    return Registration(
        receipt_id=receipt,
        attempt_id=b.new_id(AttemptId),
        container_id=container_id_of(receipt),
        deadline_ms=deadline_ms,
        grace_ms=1_000,
        p2_instance=b.new_id(BrokerInstanceId),
    )


def _supervised(tmp_path: Path, program: str = "hang") -> tuple[Any, ...]:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref(program), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(receipt))
    ds.confirm_start(receipt)
    sandbox.start_created(receipt)
    assert ds.started(receipt, fake_pid(receipt)).state is S.ATTACHED
    return ds, cg, sandbox, boot, receipt


# ---------------------------------------------------------------- reservation and binding


def test_the_parent_is_reserved_before_the_container_and_bound_to_its_receipt(
    tmp_path: Path,
) -> None:
    ds, cg, _, _ = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    assert reserved.target == parent_name(receipt)
    assert reserved.cgroup_parent == f"{LOC}/{parent_name(receipt)}"
    assert cg.exists(reserved.target)
    with pytest.raises(DsRefusedError) as again:
        ds.reserve(receipt)
    assert again.value.code is DsRefusal.DUPLICATE


def test_registration_needs_its_reservation_and_an_empty_parent(tmp_path: Path) -> None:
    ds, _, sandbox, _ = _world(tmp_path)
    loose = b.new_id(ReceiptId)
    with pytest.raises(DsRefusedError) as unreserved:
        ds.register(_reg(loose))
    assert unreserved.value.code is DsRefusal.STATE_MISMATCH
    busy = b.new_id(ReceiptId)
    reserved = ds.reserve(busy)
    sandbox.create(busy, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    sandbox.start_created(busy)  # something runs there before the registration
    with pytest.raises(DsRefusedError) as populated:
        ds.register(_reg(busy))
    assert populated.value.code is DsRefusal.STATE_MISMATCH


def test_the_process_must_be_in_its_parent_under_its_container_id(tmp_path: Path) -> None:
    ds, _, sandbox, _ = _world(tmp_path)
    receipt, other = b.new_id(ReceiptId), b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    ds.reserve(other)
    # created under the OTHER receipt's parent: not this registration's
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=f"{LOC}/{parent_name(other)}")
    ds.register(_reg(receipt))
    ds.confirm_start(receipt)
    sandbox.start_created(receipt)
    with pytest.raises(DsRefusedError) as wrong:
        ds.started(receipt, fake_pid(receipt))
    assert wrong.value.code is DsRefusal.NOT_A_MEMBER
    assert reserved.cgroup_parent != sandbox.cgroup_parents[receipt]


# ---------------------------------------------------------------- the deadline on the parent


def test_with_p1_and_p2_gone_the_supervisor_stops_the_parent_and_confirms(
    tmp_path: Path,
) -> None:
    ds, cg, sandbox, boot, receipt = _supervised(tmp_path, "stubborn")
    boot.ms += 7_001  # past deadline + grace + margin; nobody else acts
    ds.tick()
    view = ds.view(receipt)
    assert view.state is S.KILL_REQUESTED  # requested, not yet confirmed
    assert view.stop_requested
    assert not view.stop_confirmed
    assert cg.kills == [parent_name(receipt)]  # the parent, not the container alone
    ds.tick()
    assert ds.view(receipt).stop_confirmed
    assert sandbox.containers[receipt].state.value == "STOPPED"
    events = [e for e in ds.record_entries() if e.get("receipt_id") == str(receipt)]
    assert [e.get("state") for e in events if e["kind"] == "state"][-2:] == [
        "KILL_REQUESTED",
        "KILLED",
    ]
    assert all("kill_at_ms" in e for e in events if e.get("state") == "KILL_REQUESTED")


def test_an_unconfirmed_stop_refuses_new_work(tmp_path: Path) -> None:
    ds, cg, _, boot, receipt = _supervised(tmp_path)
    cg.resist.add(parent_name(receipt))
    boot.ms += 7_001
    ds.tick()
    boot.ms += 2_001
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP
    with pytest.raises(DsRefusedError):
        ds.reserve(b.new_id(ReceiptId))


def test_a_parent_that_is_not_the_supervisors_own_is_never_trusted(tmp_path: Path) -> None:
    ds, cg, _, _, receipt = _supervised(tmp_path)
    cg.foreign.add(parent_name(receipt))  # e.g. recreated by root
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP


# ---------------------------------------------------------------- clean-up


def test_a_released_parent_is_removed_and_a_failed_removal_is_retried(tmp_path: Path) -> None:
    ds, cg, sandbox, _, receipt = _supervised(tmp_path)
    sandbox.containers[receipt].state = sandbox.containers[receipt].state.__class__.FINISHED
    cg.fail_remove = 1
    assert ds.release(receipt).state is S.RELEASED
    assert cg.exists(parent_name(receipt))
    assert ds.status().cleanup_pending == 1  # counted, not hidden
    ds.tick()
    assert not cg.exists(parent_name(receipt))
    assert ds.status().cleanup_pending == 0


def test_a_reservation_never_registered_is_removed_and_any_process_in_it_killed(
    tmp_path: Path,
) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    idle, rogue = b.new_id(ReceiptId), b.new_id(ReceiptId)
    ds.reserve(idle)
    reserved = ds.reserve(rogue)
    sandbox.create(rogue, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    sandbox.start_created(rogue)  # started without any registration
    ds.tick()
    assert parent_name(rogue) in cg.kills
    boot.ms += 10_001  # the start window passed
    ds.tick()
    ds.tick()
    assert not cg.exists(parent_name(idle))
    assert not cg.exists(parent_name(rogue))


# ---------------------------------------------------------------- the supervisor's restart


def test_a_restart_restores_the_record_but_trusts_only_what_the_cgroups_show(
    tmp_path: Path,
) -> None:
    ds, cg, sandbox, boot, receipt = _supervised(tmp_path)
    unseen = b.new_id(ReceiptId)
    reserved = ds.reserve(unseen)
    sandbox.create(unseen, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(unseen))
    ds.confirm_start(unseen)  # P2's start request is still on its way
    ds.close()
    # systemd stops the unit (KillMode=control-group): the running container
    # is killed and the delegated parents may be removed.
    sandbox.containers[receipt].state = sandbox.containers[receipt].state.__class__.STOPPED
    cg.parents.clear()
    again = dsw.supervisor(tmp_path / "ds", cg, boot=boot, layout="a1-parent", init=False)
    assert again.view(receipt).state is S.ATTACHED  # the record, not the truth
    again.tick()
    assert again.status().health is DsHealth.OK
    # The delayed start completes now: Docker recreates the parent as root.
    cg.parents[parent_name(unseen)] = set()
    cg.foreign.add(parent_name(unseen))
    sandbox.start_created(unseen)
    again.tick()
    assert again.view(unseen).state is S.KILL_UNCONFIRMED  # cannot stop it: refuse new work
    assert again.status().health is DsHealth.UNCONFIRMED_STOP


# ---------------------------------------------------------------- the broker's path


def test_the_broker_reserves_creates_with_the_parent_registers_and_starts(
    tmp_path: Path,
) -> None:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    ds = dsw.supervisor(tmp_path / "ds", cg, boot=Boot(), layout="a1-parent")
    broker = bw.make_broker(tmp_path / "p2", sandbox=sandbox, supervisor=ds)
    start = bw.start_request(program="hang")
    bw.make_client(broker).start(start)
    assert sandbox.cgroup_parents[start.receipt_id] == f"{LOC}/{parent_name(start.receipt_id)}"
    assert ds.view(start.receipt_id).state is S.ATTACHED
    broker.close()


def test_the_broker_refuses_when_the_reservation_is_refused(tmp_path: Path) -> None:
    from agent_core.types.errors import SandboxUnavailableError

    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    ds = dsw.supervisor(tmp_path / "ds", cg, boot=Boot(), layout="a1-parent")
    broker = bw.make_broker(tmp_path / "p2", sandbox=sandbox, supervisor=ds)
    start = bw.start_request(program="hang")
    ds.reserve(start.receipt_id)  # taken: the broker's reservation is a duplicate
    with pytest.raises(SandboxUnavailableError) as refused:
        bw.make_client(broker).start(start)
    assert refused.value.refusal == "DEADLINE_UNAVAILABLE"
    assert start.receipt_id not in sandbox.created
    assert start.receipt_id not in sandbox.runs
    broker.close()


# ---------------------------------------------------------------- the real files (CgroupV2)


def _cgroup_dir(path: Path, controllers: str = "cpu memory pids") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    for name, text in (
        ("cgroup.controllers", controllers + "\n"),
        ("cgroup.subtree_control", ""),
        ("cgroup.procs", ""),
        ("cgroup.events", "populated 0\nfrozen 0\n"),
        ("cgroup.kill", ""),
    ):
        (path / name).write_text(text)
    return path


def test_cgroup_v2_creates_owns_lists_and_removes_parents(tmp_path: Path) -> None:
    root = _cgroup_dir(tmp_path / "sandboxes")
    port = CgroupV2(
        root,
        is_cgroup2=lambda _: True,
        mountinfo=lambda: f"30 1 0:26 / {tmp_path} rw - cgroup2 cgroup2 rw\n",
        make_cgroup=_cgroup_dir,
    )
    target = parent_name(b.new_id(ReceiptId))
    port.create(target)
    assert port.owned(target)
    assert (root / target / "cgroup.subtree_control").read_text() == "+cpu +memory +pids"
    _cgroup_dir(root / target / ("c" * 64))
    assert port.children(target) == ("c" * 64,)
    port.remove(target, rmdir=lambda p: _remove_tree(p))
    assert not port.exists(target)
    assert port.location() == "/sandboxes"


def _remove_tree(path: Path) -> None:
    for item in path.iterdir():
        item.unlink()
    path.rmdir()


def test_prepare_a1_subtree_moves_the_supervisor_into_a_leaf(tmp_path: Path) -> None:
    unit = _cgroup_dir(tmp_path / "agentcore-deadline-supervisor.service")
    sandboxes = prepare_a1_subtree(unit, pid=4242, make_cgroup=_cgroup_dir)
    assert (unit / "supervisor" / "cgroup.procs").read_text() == "4242"
    assert (unit / "cgroup.subtree_control").read_text() == "+cpu +memory +pids"
    assert sandboxes == unit / "sandboxes"
    assert (sandboxes / "cgroup.subtree_control").read_text() == "+cpu +memory +pids"


def test_the_a1_service_refuses_outside_systemd_and_outside_its_own_cgroup(
    tmp_path: Path,
) -> None:
    import os
    import subprocess
    import sys

    from agent_core_supervisor.__main__ import a1_root

    if "INVOCATION_ID" not in os.environ:  # this environment: no systemd service
        assert a1_root(tmp_path) == "not started by systemd"
    key = tmp_path / "k"
    key.write_text("00" * 32)
    key.chmod(0o600)
    env = {k: v for k, v in os.environ.items() if k != "INVOCATION_ID"}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    base = [sys.executable, "-m", "agent_core_supervisor"]
    subprocess.run(
        [*base, "init", "--record", str(tmp_path / "ds.log"), "--key-file", str(key)],
        env=env,
        capture_output=True,
        timeout=30,
        check=True,
    )
    done = subprocess.run(
        [
            *base,
            "serve",
            "--socket",
            str(tmp_path / "ds.sock"),
            "--record",
            str(tmp_path / "ds.log"),
            "--key-file",
            str(key),
            "--cgroup-root",
            str(tmp_path),
            "--p2-uid",
            str(os.getuid()),
            "--cgroup-layout",
            "a1-parent",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 2
    assert "refused: not started by systemd" in done.stderr
