"""D32 (D30-01's remaining condition): from the first cycle that finds a stop
anomaly until the stop is confirmed, new work is refused -- ``confirm_ms``
(2 000 ms) is the deadline for the confirmation, never a time in which new
work is allowed.

Before D32 a reserved parent's KILL_REQUESTED left health OK until
KILL_UNCONFIRMED (``confirm_ms`` later). Now, for a reserved parent and for a
registered target alike: KILL_REQUESTED (the kill failed, or was written but
the process is still there, or populated could not be read) refuses
``reserve``, ``register`` and ``confirm_start`` at once, still at 1 999 ms,
after a restart and over normal cycles; only a confirmation (KILLED, a
successful read showing no process) gives new work back. The two states stay
distinct. An empty parent waiting for removal is not a stop and refuses
nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.supervisor import DsHealth, DsRefusal, Registration, parent_name
from agent_core.types.supervisor import TargetState as S
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor.supervisor import DsRefusedError, Supervisor
from support import builders as b
from support import supervisor_world as dsw

CONFIRM_MS = 2_000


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


def _reg(receipt: ReceiptId, deadline_ms: int = 5_000) -> Registration:
    return Registration(
        receipt_id=receipt,
        attempt_id=b.new_id(AttemptId),
        container_id=container_id_of(receipt),
        deadline_ms=deadline_ms,
        grace_ms=1_000,
        p2_instance=b.new_id(BrokerInstanceId),
    )


def _pending(ds: Supervisor, sandbox: FakeSandbox) -> tuple[ReceiptId, ReceiptId]:
    """New work in flight: one reservation waiting for its registration and one
    registration waiting for its start confirmation."""
    waiting = b.new_id(ReceiptId)
    reserved = ds.reserve(waiting)
    sandbox.create(waiting, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    registered = b.new_id(ReceiptId)
    reserved2 = ds.reserve(registered)
    sandbox.create(registered, program_ref("hang"), 5_000, cgroup_parent=reserved2.cgroup_parent)
    ds.register(_reg(registered))
    return waiting, registered


def _all_refused(ds: Supervisor, waiting: ReceiptId, registered: ReceiptId) -> None:
    for call in (
        lambda: ds.reserve(b.new_id(ReceiptId)),
        lambda: ds.register(_reg(waiting)),
        lambda: ds.confirm_start(registered),
    ):
        with pytest.raises(DsRefusedError) as caught:
            call()
        assert caught.value.code is DsRefusal.UNCONFIRMED_STOP


def _rogue(ds: Supervisor, sandbox: FakeSandbox) -> str:
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    sandbox.start_created(receipt)
    return parent_name(receipt)


def _reserve_states(ds: Supervisor) -> list[str]:
    return [e["state"] for e in ds.record_entries() if e.get("kind") == "reserve_state"]


@pytest.mark.parametrize("fault", ["kill fails", "kill has no effect", "populated unreadable"])
def test_new_work_is_refused_from_the_first_cycle_to_1999_ms(tmp_path: Path, fault: str) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    waiting, registered = _pending(ds, sandbox)
    target = _rogue(ds, sandbox)
    {
        "kill fails": cg.fail_kill,
        "kill has no effect": cg.resist,
        "populated unreadable": cg.fail_populated,
    }[fault].add(target)
    ds.tick()  # the first cycle that finds it
    assert _reserve_states(ds) == ["KILL_REQUESTED"]
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP
    _all_refused(ds, waiting, registered)
    boot.ms += CONFIRM_MS - 1  # 1 999 ms: still only requested, still refused
    ds.tick()
    assert _reserve_states(ds) == ["KILL_REQUESTED"]  # the states stay distinct
    _all_refused(ds, waiting, registered)
    boot.ms += 1
    ds.tick()
    assert _reserve_states(ds) == ["KILL_REQUESTED", "KILL_UNCONFIRMED"]
    _all_refused(ds, waiting, registered)


def test_only_a_confirmation_gives_new_work_back(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    waiting, registered = _pending(ds, sandbox)
    target = _rogue(ds, sandbox)
    cg.resist.add(target)
    ds.tick()
    for _ in range(3):  # normal cycles do not clear it
        boot.ms += 300
        ds.tick()
        _all_refused(ds, waiting, registered)
    cg.resist.clear()
    ds.tick()  # the kill now works
    ds.tick()  # a read shows it empty: confirmed
    assert _reserve_states(ds)[-1] == "KILLED"
    assert ds.status().health is DsHealth.OK
    ds.register(_reg(waiting))  # new work again
    ds.confirm_start(registered)


def test_a_restart_during_the_window_keeps_the_refusal(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    target = _rogue(ds, sandbox)
    cg.resist.add(target)
    ds.tick()
    ds.close()
    again = dsw.supervisor(tmp_path / "ds", cg, boot=boot, layout="a1-parent", init=False)
    assert again.status().health is DsHealth.UNCONFIRMED_STOP  # restored KILL_REQUESTED
    again.tick()
    with pytest.raises(DsRefusedError) as caught:
        again.reserve(b.new_id(ReceiptId))
    assert caught.value.code is DsRefusal.UNCONFIRMED_STOP


def test_a_registered_targets_requested_stop_refuses_new_work_until_confirmed(
    tmp_path: Path,
) -> None:
    """The same rule for a registered target at its deadline (consistency)."""
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(receipt))
    ds.confirm_start(receipt)
    sandbox.start_created(receipt)
    ds.started(receipt, fake_pid(receipt))
    cg.resist.add(parent_name(receipt))
    boot.ms += 7_000  # past deadline + grace + margin
    ds.tick()
    assert ds.view(receipt).state is S.KILL_REQUESTED
    status = ds.status()
    assert status.health is DsHealth.UNCONFIRMED_STOP
    assert status.unconfirmed == 0  # requested, not yet unconfirmed: told apart
    with pytest.raises(DsRefusedError):
        ds.reserve(b.new_id(ReceiptId))
    cg.resist.clear()
    ds.tick()
    ds.tick()
    assert ds.view(receipt).state is S.KILLED
    assert ds.status().health is DsHealth.OK
    ds.reserve(b.new_id(ReceiptId))


def test_an_empty_parent_waiting_for_removal_refuses_nothing(tmp_path: Path) -> None:
    ds, cg, _, boot = _world(tmp_path)
    ds.reserve(b.new_id(ReceiptId))
    cg.fail_remove = 2
    boot.ms += 10_001
    ds.tick()
    status: Any = ds.status()
    assert status.cleanup_pending == 1
    assert status.health is DsHealth.OK
    ds.reserve(b.new_id(ReceiptId))
