"""D30-01 (HIGH, D31): a process in a RESERVED parent (A1, before its
registration) is stopped with the same request / confirmation / deadline rules
as a registered target, and an unconfirmed stop there refuses new work.

Found by the independent review (D30): ``_enforce_reservations()`` wrote a
failed kill into the clean-up list, ``_health()`` looked at registered targets
only, so health stayed OK and new reservations were accepted.

The rules checked here (``supervisor.py``):

- a populated reserved parent is killed and the request recorded
  (``reserve_state`` KILL_REQUESTED, ``kill_at_ms``, ``written``); a written
  kill is a request, never a confirmation;
- it is KILLED only when a successful read shows no process; still populated
  ``confirm_ms`` after the request (or unreadable, or the boot changed) is
  KILL_UNCONFIRMED; from the request on (D32: not only after ``confirm_ms``)
  health is UNCONFIRMED_STOP and ``reserve``, ``register`` and
  ``confirm_start`` are refused (``test_d32_stop_window.py``);
- KILL_UNCONFIRMED ends only by that successful read (KILLED), never by a
  restart, a cleared error or a renamed cgroup; ``kill_at_ms`` is never moved;
- the states are in the record and restored by a restart; a new instance runs
  one full check before it accepts anything, and accepts nothing until a cycle
  completes with every read successful;
- a failed record write refuses new work but enforcement goes on;
- a parent that held a process is never registered; it is watched and removed
  after its start window like any other;
- an EMPTY parent whose removal fails is only clean-up (counted), not an
  unconfirmed stop.

Fake cgroups over the FakeSandbox (``supervisor_world.ParentCgroups``); nothing
of the host's systemd or cgroups.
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
START_WINDOW_MS = 10_000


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


def _reserve_states(ds: Supervisor, receipt: ReceiptId) -> list[dict[str, Any]]:
    return [
        e
        for e in ds.record_entries()
        if e.get("kind") == "reserve_state" and e.get("receipt_id") == str(receipt)
    ]


def _refused(call: Any, code: DsRefusal) -> None:
    with pytest.raises(DsRefusedError) as caught:
        call()
    assert caught.value.code is code


def _all_new_work_refused(ds: Supervisor, sandbox: FakeSandbox, code: DsRefusal) -> None:
    _refused(lambda: ds.reserve(b.new_id(ReceiptId)), code)


# ---------------------------------------------------------------- 1, 2, 3, 4


def test_1_a_kill_that_cannot_be_written_becomes_unconfirmed(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _rogue(ds, sandbox)
    cg.fail_kill.add(target)
    ds.tick()
    first = _reserve_states(ds, receipt)
    assert [(e["state"], e["written"]) for e in first] == [("KILL_REQUESTED", False)]
    # D32: refused from the first cycle on; confirm_ms is no window for new work
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP
    boot.ms += CONFIRM_MS
    ds.tick()
    assert _reserve_states(ds, receipt)[-1]["state"] == "KILL_UNCONFIRMED"
    status = ds.status()
    assert status.health is DsHealth.UNCONFIRMED_STOP
    assert status.unconfirmed == 1
    assert status.cleanup_pending == 0  # a running process is not a clean-up item


def test_2_a_written_kill_is_a_request_not_a_confirmation(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _rogue(ds, sandbox)
    cg.resist.add(target)  # cgroup.kill is written, the process stays
    ds.tick()
    assert [(e["state"], e["written"]) for e in _reserve_states(ds, receipt)] == [
        ("KILL_REQUESTED", True)
    ]
    boot.ms += CONFIRM_MS - 1
    ds.tick()
    assert [e["state"] for e in _reserve_states(ds, receipt)] == ["KILL_REQUESTED"]
    boot.ms += 1
    ds.tick()
    assert [e["state"] for e in _reserve_states(ds, receipt)] == [
        "KILL_REQUESTED",
        "KILL_UNCONFIRMED",
    ]
    assert "KILLED" not in [e["state"] for e in _reserve_states(ds, receipt)]
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP


def test_3_an_unreadable_populated_is_treated_as_running(tmp_path: Path) -> None:
    ds, cg, _, boot = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    ds.reserve(receipt)  # nothing in it, but it cannot be read
    cg.fail_populated.add(parent_name(receipt))
    ds.tick()
    assert parent_name(receipt) in cg.kills
    assert _reserve_states(ds, receipt)[0]["state"] == "KILL_REQUESTED"
    boot.ms += CONFIRM_MS
    ds.tick()
    assert _reserve_states(ds, receipt)[-1]["state"] == "KILL_UNCONFIRMED"
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP


def test_4_an_unconfirmed_stop_stays_over_many_cycles_and_is_never_removed(
    tmp_path: Path,
) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _rogue(ds, sandbox)
    cg.resist.add(target)
    ds.tick()
    boot.ms += CONFIRM_MS
    ds.tick()
    requested_at = _reserve_states(ds, receipt)[0]["kill_at_ms"]
    for _ in range(10):  # well past the start window as well
        boot.ms += 3_000
        ds.tick()
    states = _reserve_states(ds, receipt)
    assert [e["state"] for e in states] == ["KILL_REQUESTED", "KILL_UNCONFIRMED"]  # no reset
    assert states[0]["kill_at_ms"] == requested_at  # the request time is never moved
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP
    assert cg.exists(target)  # not removed while a process may be in it
    assert not any(
        e.get("kind") == "unreserve" and e.get("receipt_id") == str(receipt)
        for e in ds.record_entries()
    )


# ---------------------------------------------------------------- 5, 6, 7


def test_5_reserve_register_and_confirm_start_are_refused_while_unconfirmed(
    tmp_path: Path,
) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    waiting = b.new_id(ReceiptId)  # a reservation made before the trouble
    reserved = ds.reserve(waiting)
    sandbox.create(waiting, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    registered = b.new_id(ReceiptId)
    reserved2 = ds.reserve(registered)
    sandbox.create(registered, program_ref("hang"), 5_000, cgroup_parent=reserved2.cgroup_parent)
    ds.register(_reg(registered))
    _, target = _rogue(ds, sandbox)
    cg.resist.add(target)
    ds.tick()
    boot.ms += CONFIRM_MS
    ds.tick()
    code = DsRefusal.UNCONFIRMED_STOP
    _refused(lambda: ds.reserve(b.new_id(ReceiptId)), code)
    _refused(lambda: ds.register(_reg(waiting)), code)
    _refused(lambda: ds.confirm_start(registered), code)


def test_6_a_restart_keeps_the_unconfirmed_stop_and_its_times(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _rogue(ds, sandbox)
    cg.resist.add(target)
    ds.tick()
    boot.ms += CONFIRM_MS
    ds.tick()
    before = _reserve_states(ds, receipt)
    ds.close()
    again = _reopen(tmp_path, cg, boot)
    assert again.status().health is DsHealth.UNCONFIRMED_STOP  # restored, before any tick
    _all_new_work_refused(again, sandbox, DsRefusal.UNCONFIRMED_STOP)
    for _ in range(3):
        boot.ms += 1_000
        again.tick()
    assert again.status().health is DsHealth.UNCONFIRMED_STOP  # a restart clears nothing
    assert _reserve_states(again, receipt)[: len(before)] == before


def test_6b_a_renamed_or_vanished_cgroup_does_not_clear_it_but_a_read_does(
    tmp_path: Path,
) -> None:
    """Only a successful read showing no process ends KILL_UNCONFIRMED."""
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _rogue(ds, sandbox)
    cg.fail_populated.add(target)
    cg.resist.add(target)  # the process really stays
    ds.tick()
    boot.ms += CONFIRM_MS
    ds.tick()
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP
    ds.tick()  # the error persists: still unconfirmed
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP
    cg.fail_populated.clear()  # the read works again, but the process is still there
    ds.tick()
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP
    cg.resist.clear()  # now the kill works and a read shows it empty
    ds.tick()
    ds.tick()
    assert _reserve_states(ds, receipt)[-1]["state"] == "KILLED"
    assert ds.status().health is DsHealth.OK


def test_7_a_new_instance_accepts_nothing_before_a_complete_check(tmp_path: Path) -> None:
    ds, cg, _, boot = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    ds.reserve(receipt)
    ds.close()
    cg.fail_populated.add(parent_name(receipt))  # its state cannot be known at the start
    again = _reopen(tmp_path, cg, boot)
    status = again.status()
    assert status.health is DsHealth.UNAVAILABLE
    assert "check" in (status.reason or "")
    _refused(lambda: again.reserve(b.new_id(ReceiptId)), DsRefusal.UNAVAILABLE)
    cg.fail_populated.clear()
    again.tick()  # a complete cycle, every read successful
    assert again.status().health is DsHealth.OK
    again.reserve(b.new_id(ReceiptId))


def test_7b_a_process_found_at_the_start_is_stopped_before_new_work(tmp_path: Path) -> None:
    """While the supervisor was down a process appeared in a reserved parent:
    the new instance refuses new work until its first cycle has requested the
    kill (a pending request, not yet a confirmation)."""
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    ds.close()
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    sandbox.start_created(receipt)
    again = _reopen(tmp_path, cg, boot)
    assert again.status().health is DsHealth.UNAVAILABLE  # found at the start: not yet handled
    _refused(lambda: again.reserve(b.new_id(ReceiptId)), DsRefusal.UNAVAILABLE)
    assert parent_name(receipt) not in cg.kills  # opening only reads
    again.tick()
    assert parent_name(receipt) in cg.kills
    assert _reserve_states(again, receipt)[0]["state"] == "KILL_REQUESTED"


# ---------------------------------------------------------------- 8, 9, 10


class FailingRecord(dsw.MemoryRecord):
    def __init__(self) -> None:
        super().__init__()
        self.fail = False

    def append(self, event: dict[str, Any]) -> None:
        if self.fail:
            raise OSError("disk full")
        super().append(event)


def test_8_a_failed_record_write_refuses_new_work_but_enforcement_goes_on() -> None:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    record = FailingRecord()
    ds = Supervisor(
        record=record,  # type: ignore[arg-type]
        record_error=None,
        cgroups=cg,
        instance_id="ds-memory",
        boot=boot,
        layout="a1-parent",
    )
    _, target = _rogue(ds, sandbox)
    other = b.new_id(ReceiptId)
    reserved = ds.reserve(other)
    sandbox.create(other, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(other))
    ds.confirm_start(other)
    sandbox.start_created(other)
    ds.started(other, fake_pid(other))
    record.fail = True
    cg.resist.add(target)
    ds.tick()  # the write of the request fails
    assert ds.status().health is DsHealth.FAIL_SAFE
    _refused(lambda: ds.reserve(b.new_id(ReceiptId)), DsRefusal.FAIL_SAFE)
    boot.ms += CONFIRM_MS
    ds.tick()
    assert cg.kills.count(target) >= 2  # still enforced from memory
    boot.ms += 6_000  # the registered target's deadline
    ds.tick()
    assert parent_name(other) in cg.kills
    assert ds.view(other).state in (S.KILL_REQUESTED, S.KILLED)


def test_9_after_a_confirmed_stop_the_parent_is_watched_then_removed(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _world(tmp_path)
    receipt, target = _rogue(ds, sandbox)
    ds.tick()  # the kill works
    ds.tick()  # a read shows it empty: confirmed
    states = _reserve_states(ds, receipt)
    assert [e["state"] for e in states] == ["KILL_REQUESTED", "KILLED"]
    assert ds.status().health is DsHealth.OK
    _refused(lambda: ds.register(_reg(receipt)), DsRefusal.STATE_MISMATCH)  # never registered
    sandbox.containers[receipt].state = sandbox.containers[receipt].state.__class__.RUNNING
    ds.tick()  # a process again: a new request (the watch goes on)
    assert _reserve_states(ds, receipt)[-1]["state"] == "KILL_REQUESTED"
    ds.tick()
    boot.ms += START_WINDOW_MS + 1
    ds.tick()
    assert not cg.exists(target)
    assert any(
        e.get("kind") == "unreserve" and e.get("receipt_id") == str(receipt)
        for e in ds.record_entries()
    )


def test_10_a_failed_removal_of_an_empty_parent_is_clean_up_not_an_unconfirmed_stop(
    tmp_path: Path,
) -> None:
    ds, cg, _, boot = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    ds.reserve(receipt)
    cg.fail_remove = 2  # the removal and its retry in the same cycle both fail
    boot.ms += START_WINDOW_MS + 1
    ds.tick()
    status = ds.status()
    assert status.cleanup_pending == 1
    assert status.health is DsHealth.OK  # nothing is running: new work is fine
    assert status.unconfirmed == 0
    assert _reserve_states(ds, receipt) == []  # no stop was ever needed
    ds.tick()
    assert not cg.exists(parent_name(receipt))
    assert ds.status().cleanup_pending == 0


# ---------------------------------------------------------------- the record


def test_an_old_record_without_reservation_states_is_restored_unchanged(tmp_path: Path) -> None:
    ds, cg, _, boot = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    ds.reserve(receipt)
    ds.close()
    again = _reopen(tmp_path, cg, boot)
    assert again.status().health is DsHealth.OK
    assert _reserve_states(again, receipt) == []


def test_a_reservation_state_for_an_unknown_reservation_makes_the_record_untrusted() -> None:
    record = dsw.MemoryRecord()
    record.entries.append(
        {"kind": "reserve_state", "receipt_id": "rcp_x", "state": "KILL_REQUESTED"}
    )
    ds = Supervisor(
        record=record,  # type: ignore[arg-type]
        record_error=None,
        cgroups=dsw.ParentCgroups(FakeSandbox()),
        instance_id="ds-memory",
        boot=Boot(),
        layout="a1-parent",
    )
    assert ds.status().health is DsHealth.FAIL_SAFE
