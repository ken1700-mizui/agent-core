"""D112 (W-C6c): C02 findings T07-F1 and T07-F2 in the Deadline Supervisor,
corrected before E-6. Fake cgroups only (``supervisor_world``); nothing touches
``/sys/fs/cgroup``, Docker or a process.

- T07-F1: ``confirm_start`` and ``started`` did not wake the enforcement
  thread, and ``next_wait_s`` ignores a REGISTERED target, so the thread woken
  by the registration planned a whole period. With deadline + grace shorter
  than the period, the first kill came about 900 ms late (J1: 1 s). Now both
  wake the thread after their state change.
- T07-F2: closed registrations stayed in every cycle, and ``_ino_of`` scanned
  every registration for each of them: the cycle grew with the square of the
  lifetime registrations (about 10k exceeded the 5 s watchdog). Now the
  inode/receipt lookups are an index, and a closed target whose cgroup is gone
  leaves the per-cycle work. DS-03 is kept: every cycle lists the delegated
  root once, and a retired target whose cgroup reappears is enforced again in
  that same cycle. Nothing changes in the record, ``view()`` or ``status()``.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.supervisor import Registration
from agent_core.types.supervisor import TargetState as S
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor.cgroups import CgroupError
from agent_core_supervisor.supervisor import DsRefusedError, Supervisor, system_stamp_ns
from support import builders as b
from support import supervisor_world as dsw


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


def _reg(receipt: ReceiptId, *, deadline_ms: int = 60_000, grace_ms: int = 0) -> Registration:
    return Registration(
        receipt_id=receipt,
        attempt_id=b.new_id(AttemptId),
        container_id=container_id_of(receipt),
        deadline_ms=deadline_ms,
        grace_ms=grace_ms,
        p2_instance=b.new_id(BrokerInstanceId),
    )


def _a1(tmp_path: Path, **kw: Any) -> tuple[Supervisor, dsw.ParentCgroups, FakeSandbox]:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    return dsw.supervisor(tmp_path / "ds", cg, layout="a1-parent", **kw), cg, sandbox


def _registered(
    ds: Supervisor, sandbox: FakeSandbox, program: str = "hang", **kw: Any
) -> tuple[ReceiptId, Any]:
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref(program), 60_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(receipt, **kw))
    return receipt, reserved


def _released(ds: Supervisor, sandbox: FakeSandbox) -> ReceiptId:
    receipt, _ = _registered(ds, sandbox, program="exit0")
    ds.confirm_start(receipt)
    sandbox.discard(receipt)
    ds.release(receipt)
    return receipt


def _build(ds: Supervisor, sandbox: FakeSandbox, n: int, monkeypatch: Any) -> list[ReceiptId]:
    import os

    with monkeypatch.context() as m:
        m.setattr(os, "fsync", lambda fd: None)  # speed of the build only
        return [_released(ds, sandbox) for _ in range(n)]


class CountingDict(dict):  # type: ignore[type-arg]
    """Counts the walks over every registration (iteration, keys, values, items)."""

    walks = 0

    def __iter__(self) -> Any:
        CountingDict.walks += 1
        return super().__iter__()

    def keys(self) -> Any:
        CountingDict.walks += 1
        return super().keys()

    def values(self) -> Any:
        CountingDict.walks += 1
        return super().values()

    def items(self) -> Any:
        CountingDict.walks += 1
        return super().items()


def _count_observes(cg: dsw.ParentCgroups) -> dict[str, int]:
    counts = {"observe": 0}
    original = cg.observe

    def observe(target: str) -> Any:
        counts["observe"] += 1
        return original(target)

    cg.observe = observe  # type: ignore[method-assign]
    return counts


# ------------------------------------------------------------------ T07-F1


def test_t07_f1_confirm_start_wakes_the_enforcement_thread(tmp_path: Path) -> None:
    ds, _, sandbox = _a1(tmp_path, boot=Boot())
    receipt, _ = _registered(ds, sandbox, deadline_ms=50)
    assert ds.next_wait_s(1.0) > 0.5  # REGISTERED: its B is not planned for
    ds._wake.clear()  # the thread woken by the registration has cleared it
    ds.confirm_start(receipt)
    assert ds._wake.is_set()  # the thread re-plans now ...
    assert ds.next_wait_s(1.0) <= 0.06  # ... to this target's B (50 ms away)


def test_t07_f1_started_wakes_the_enforcement_thread(tmp_path: Path) -> None:
    ds, _, sandbox = _a1(tmp_path, boot=Boot())
    receipt, _ = _registered(ds, sandbox, deadline_ms=50)
    ds.confirm_start(receipt)
    sandbox.start_created(receipt)
    ds._wake.clear()
    assert ds.started(receipt, fake_pid(receipt)).state is S.ATTACHED
    assert ds._wake.is_set()


def test_t07_f1_the_first_kill_follows_b_not_the_next_period(tmp_path: Path) -> None:
    """The C02 case with the real enforcement loop and real clocks: period 1 s,
    deadline 50 ms, grace 0; registration at an arbitrary phase of the period.
    Before the fix the killing cycle began about 950 ms after B."""
    ds, _, sandbox = _a1(tmp_path)
    stop = threading.Event()

    def enforce() -> None:  # as agent_core_supervisor.__main__.enforce
        while not stop.is_set():
            ds.tick(woke_ns=system_stamp_ns())
            ds.wait_next(1.0)

    thread = threading.Thread(target=enforce, daemon=True)
    thread.start()
    try:
        time.sleep(0.3)
        receipt, _ = _registered(ds, sandbox, deadline_ms=50)
        time.sleep(0.01)  # P2: the register reply, then the confirm_start request
        ds.confirm_start(receipt)
        sandbox.start_created(receipt)
        ds.started(receipt, fake_pid(receipt))
        entry = next(
            e
            for e in ds.record_entries()
            if e.get("receipt_id") == str(receipt) and e.get("kind") == "register"
        )
        b_ns = entry["deadline_boot_ns"]
        while ds.view(receipt).state is not S.KILL_REQUESTED:
            assert system_stamp_ns() - b_ns < 3e9, "never killed"
            time.sleep(0.002)
        late_ms = (system_stamp_ns() - b_ns) / 1e6
        assert late_ms < 500, late_ms  # was ~950 ms
    finally:
        stop.set()
        ds._wake.set()
        thread.join(5)


# ------------------------------------------------------------------ T07-F2


def test_t07_f2_a_cycle_does_not_walk_every_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ds, cg, sandbox = _a1(tmp_path, boot=Boot())
    _build(ds, sandbox, 200, monkeypatch)
    ds.tick()
    ds.tick()
    fresh = _released(ds, sandbox)  # one closed target still in the cycle (removal path)
    counts = _count_observes(cg)
    ds._targets = CountingDict(ds._targets)
    CountingDict.walks = 0
    ds.tick()
    assert CountingDict.walks == 0  # no walk over the 201 registrations
    assert counts["observe"] <= 4  # was 2 per registration (402)
    counts["observe"] = 0
    ds.tick()
    assert CountingDict.walks == 0
    assert counts["observe"] == 0
    ds.next_wait_s(1.0)  # planned every loop of the enforcement thread
    assert CountingDict.walks == 0
    assert ds.view(fresh).state is S.RELEASED


@pytest.mark.parametrize("n", [50, 400])
def test_t07_f2_the_cycle_cost_does_not_grow_with_lifetime_registrations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, n: int
) -> None:
    ds, cg, sandbox = _a1(tmp_path, boot=Boot())
    _build(ds, sandbox, n, monkeypatch)
    live, _ = _registered(ds, sandbox)  # one running registration
    ds.confirm_start(live)
    sandbox.start_created(live)
    ds.started(live, fake_pid(live))
    ds.tick()
    ds.tick()
    counts = _count_observes(cg)
    ds.tick()
    assert counts["observe"] == 1  # the running one only, whatever n is


def test_t07_f2_lookups_by_target_match_a_full_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ds, _, sandbox = _a1(tmp_path, boot=Boot())
    _build(ds, sandbox, 20, monkeypatch)
    pending = b.new_id(ReceiptId)
    ds.reserve(pending)  # a reservation only
    _registered(ds, sandbox)
    ds.tick()
    entries = [*ds._targets.items(), *ds._reserved.items()]
    for receipt, entry in entries:
        target = entry["target"]
        expected_ino = next(
            (int(e["cg_ino"]) for _, e in entries if e["target"] == target and "cg_ino" in e),
            None,
        )
        assert ds._ino_of(target) == expected_ino
        assert ds._receipt_of(target) == receipt
    assert ds._ino_of("r-" + "0" * 32) is None
    assert ds._receipt_of("r-" + "0" * 32) is None


def test_t07_f2_view_status_and_duplicates_are_unchanged_for_retired_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ds, _, sandbox = _a1(tmp_path, boot=Boot())
    done = _build(ds, sandbox, 5, monkeypatch)
    before = ds.status()
    for _ in range(3):
        ds.tick()
    for receipt in done:
        view = ds.view(receipt)
        assert view.state is S.RELEASED
        assert view.stop_confirmed is False
        with pytest.raises(DsRefusedError):
            ds.register(_reg(receipt))  # still a known receipt
        with pytest.raises(DsRefusedError):
            ds.reserve(receipt)
        other = b.new_id(ReceiptId)
        ds.reserve(other)
        same_container = _reg(other).model_copy(update={"container_id": container_id_of(receipt)})
        with pytest.raises(DsRefusedError, match="container already registered"):
            ds.register(same_container)
    after = ds.status()
    assert (after.active, after.health) == (before.active, before.health)


def test_t07_f2_a_retired_parent_recreated_by_root_is_still_seen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DS-03 (a late Docker start into a parent recreated by root): the target
    leaves the cycle once its parent is gone, and is watched again as soon as
    the delegated root holds that name again."""
    ds, cg, sandbox = _a1(tmp_path, boot=Boot())
    done = _build(ds, sandbox, 30, monkeypatch)
    for _ in range(3):
        ds.tick()
    receipt = done[7]
    target = ds.view(receipt).target
    cg.recreate(target)
    cg.foreign.add(target)
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED  # as before D112
    assert all(ds.view(r).state is S.RELEASED for r in done if r != receipt)


def test_t07_f2_a_listing_failure_falls_back_to_watching_every_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ds, cg, sandbox = _a1(tmp_path, boot=Boot())
    done = _build(ds, sandbox, 10, monkeypatch)
    for _ in range(3):
        ds.tick()
    receipt = done[3]
    target = ds.view(receipt).target
    cg.recreate(target)
    cg.foreign.add(target)

    def unreadable() -> tuple[str, ...]:
        raise CgroupError("the delegated root cannot be listed")

    cg.targets = unreadable  # type: ignore[method-assign]
    ds.tick()  # fail closed: every target is observed as before D112
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED


def test_t07_f2_a_released_container_that_reappears_later_is_killed(tmp_path: Path) -> None:
    """The systemd layout (no A1 parent): a released target leaves the cycle
    once its scope is gone and is killed when the container runs again."""
    sandbox = FakeSandbox()
    cg = dsw.SandboxCgroups(sandbox)
    ds = dsw.supervisor(tmp_path / "ds", cg, boot=Boot())
    receipt = b.new_id(ReceiptId)
    reg = _reg(receipt, grace_ms=1_000)
    sandbox.create(receipt, program_ref("hang"), reg.deadline_ms)
    ds.register(reg)
    ds.confirm_start(receipt)
    sandbox.start_created(receipt)
    ds.started(receipt, fake_pid(receipt))
    sandbox.stop(receipt, 0)
    assert ds.release(receipt).state is S.RELEASED
    for _ in range(3):
        ds.tick()
    sandbox.containers[receipt].state = sandbox.containers[receipt].state.__class__.RUNNING
    ds.tick()
    assert ds.view(receipt).state is S.KILL_REQUESTED
    ds.tick()
    assert ds.view(receipt).state is S.KILLED


def test_t07_f2_after_a_restart_closed_targets_leave_the_cycle_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ds, cg, sandbox = _a1(tmp_path, boot=Boot())
    _build(ds, sandbox, 30, monkeypatch)
    ds.tick()
    ds.close()
    ds2 = dsw.supervisor(
        tmp_path / "ds", cg, layout="a1-parent", init=False, instance_id="ds-2", boot=Boot()
    )
    ds2.tick()  # the first cycle after the restart still sees every target once
    counts = _count_observes(cg)
    ds2.tick()
    assert counts["observe"] == 0
    ds2.close()


def test_t07_f2_a_new_registration_is_enforced_before_its_container_exists(tmp_path: Path) -> None:
    """The systemd layout: a confirmed registration whose scope does not exist
    yet is not listed, and is still enforced (closed when its start never came)."""
    sandbox = FakeSandbox()
    cg = dsw.SandboxCgroups(sandbox)
    boot = Boot()
    ds = dsw.supervisor(tmp_path / "ds", cg, boot=boot)
    receipt = b.new_id(ReceiptId)
    reg = _reg(receipt, deadline_ms=50)
    sandbox.create(receipt, program_ref("hang"), reg.deadline_ms)
    ds.register(reg)
    ds.confirm_start(receipt)
    assert ds.next_wait_s(10.0) <= 0.06  # its B plans the next wake-up
    boot.ms += 10_000
    ds.tick()
    assert ds.view(receipt).state is S.EXPIRED_UNSEEN


def test_t07_f2_the_removal_reports_are_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D57 4.3: a released parent is reported removed at the release and then
    absent once by the closed-target pass; a new instance reports each closed
    parent once. A retired target leaves the cycle only after that report."""
    ds, cg, sandbox = _a1(tmp_path, boot=Boot())
    reports: list[tuple[str, str, str]] = []

    def spy(owner: Supervisor) -> None:
        original = owner._diagnose

        def diagnose(kind: str, **fields: Any) -> None:
            if kind == "removal":
                reports.append((fields["target"], fields["site"], fields["result"]))
            original(kind, **fields)

        owner._diagnose = diagnose  # type: ignore[method-assign]

    spy(ds)
    receipt = _released(ds, sandbox)
    target = ds.view(receipt).target
    for _ in range(3):
        ds.tick()
    assert [r for r in reports if r[0] == target] == [
        (target, "release", "removed_by_ds"),
        (target, "closed_target", "absent_before"),
    ]
    ds.close()
    reports.clear()
    ds2 = dsw.supervisor(
        tmp_path / "ds", cg, layout="a1-parent", init=False, instance_id="ds-2", boot=Boot()
    )
    spy(ds2)
    for _ in range(3):
        ds2.tick()
    assert reports == [(target, "closed_target", "absent_before")]
    ds2.close()
