"""D59 I-1 (G1, G2, G4): DL-1 option A timing and the shutdown evidence.

Synthetic only: fake cgroups (``supervisor_world``), a fake boot clock, a
fake BOOTTIME stamp and a fake monotonic clock. These tests show the RULES
(when enforcement may start, what is recorded, what stays refused); they do
not measure operating-system timing -- the 1 000 ms budget of D57 6.3 is an
environment qualification that no test here demonstrates.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.supervisor import DsHealth, DsRefusal, Registration, parent_name
from agent_core.types.supervisor import TargetState as S
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor.record import SupervisorRecord
from agent_core_supervisor.supervisor import (
    FINAL_BOUND_MS,
    TIMING_VERSION,
    DsRefusedError,
    Supervisor,
)
from support import builders as b
from support import supervisor_world as dsw

DEADLINE_MS, GRACE_MS = 5_000, 1_000


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


class Stamp:
    """A BOOTTIME stamp in ns that moves 1 us per call (strictly increasing)."""

    def __init__(self) -> None:
        self.ns = 5_000_000_000

    def __call__(self) -> int:
        self.ns += 1_000
        return self.ns


class Mono:
    def __init__(self) -> None:
        self.s = 100.0

    def __call__(self) -> float:
        return self.s


class Diag:
    def __init__(self) -> None:
        self.rows: list[tuple[str, dict[str, Any]]] = []

    def submit(self, kind: str, **fields: Any) -> int:
        self.rows.append((kind, fields))
        return len(self.rows)


def _world(
    tmp_path: Path, **kw: Any
) -> tuple[Supervisor, dsw.ParentCgroups, FakeSandbox, Boot, Diag]:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot, diag = Boot(), Diag()
    kw.setdefault("stamp", Stamp())
    ds = dsw.supervisor(tmp_path / "ds", cg, boot=boot, layout="a1-parent", diagnostic=diag, **kw)
    return ds, cg, sandbox, boot, diag


def _reopen(tmp_path: Path, cg: dsw.ParentCgroups, boot: Boot, **kw: Any) -> Supervisor:
    return dsw.supervisor(
        tmp_path / "ds", cg, boot=boot, layout="a1-parent", init=False, instance_id="ds-2", **kw
    )


def _reg(receipt: ReceiptId) -> Registration:
    return Registration(
        receipt_id=receipt,
        attempt_id=b.new_id(AttemptId),
        container_id=container_id_of(receipt),
        deadline_ms=DEADLINE_MS,
        grace_ms=GRACE_MS,
        p2_instance=b.new_id(BrokerInstanceId),
    )


def _attached(ds: Supervisor, sandbox: FakeSandbox, program: str = "hang") -> ReceiptId:
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref(program), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(receipt))
    ds.confirm_start(receipt)
    sandbox.start_created(receipt)
    ds.started(receipt, fake_pid(receipt))
    return receipt


def _events(ds: Supervisor, receipt: ReceiptId, **match: Any) -> list[tuple[int, dict[str, Any]]]:
    return [
        (i, e)
        for i, e in enumerate(ds.record_entries())
        if e.get("receipt_id") == str(receipt) and all(e.get(k) == v for k, v in match.items())
    ]


def _register_event(ds: Supervisor, receipt: ReceiptId) -> dict[str, Any]:
    return _events(ds, receipt, kind="register")[0][1]


# ---------------------------------------------------------------- B and H (D57 6.2)


def test_a_new_registration_is_enforced_from_b_with_no_margin(tmp_path: Path) -> None:
    ds, _, sandbox, boot, _ = _world(tmp_path)
    registered_at = boot.ms
    receipt = _attached(ds, sandbox)
    event = _register_event(ds, receipt)
    b_ms = registered_at + DEADLINE_MS + GRACE_MS
    assert event["timing"] == TIMING_VERSION
    assert event["deadline_boot_ms"] == b_ms
    assert event["final_bound_boot_ms"] == b_ms + FINAL_BOUND_MS
    boot.ms = b_ms - 1  # one ms before B: never a forced stop on the normal path
    ds.tick()
    assert ds.view(receipt).state is S.ATTACHED
    boot.ms = b_ms  # at B (the boot clock rounds down: never early in effect)
    ds.tick()
    assert ds.view(receipt).state is S.KILL_REQUESTED


def test_a_kill_write_is_never_a_confirmation_even_when_the_workload_ends_during_it(
    tmp_path: Path,
) -> None:
    ds, _, sandbox, boot, _ = _world(tmp_path)
    receipt = _attached(ds, sandbox)
    boot.ms += DEADLINE_MS + GRACE_MS
    ds.tick()  # the fake ends the process inside the kill write itself
    assert ds.view(receipt).state is S.KILL_REQUESTED  # not KILLED in the same cycle
    ds.tick()
    assert ds.view(receipt).state is S.KILLED
    basis = _events(ds, receipt, state="KILLED")[0][1]["basis"]
    assert basis["confirmation_basis"] == "same_cgroup_empty"
    assert basis["u_term_ns"] == basis["obs"]["end_ns"]  # a conservative upper bound


# ---------------------------------------------------------------- D58-01: the times


def test_the_request_records_the_actual_operation_times_in_order(tmp_path: Path) -> None:
    ds, _, sandbox, boot, _ = _world(tmp_path)
    receipt = _attached(ds, sandbox)
    boot.ms += DEADLINE_MS + GRACE_MS
    ds.tick(woke_ns=4_000_000_000)
    _, request = _events(ds, receipt, state="KILL_REQUESTED")[0]
    basis, kill = request["basis"], request["basis"]["kill"]
    assert basis["wake_ns"] == 4_000_000_000
    assert basis["obs"]["start_ns"] < basis["obs"]["end_ns"]
    assert kill["dispatch_ns"] <= basis["obs"]["start_ns"]
    assert basis["obs"]["end_ns"] < kill["start_ns"] < kill["return_ns"]
    assert kill["written"] is True
    assert request["kill_at_ms"] == boot.ms  # L1's kill_at_ms keeps its meaning (cycle time)
    assert basis["enforce_from_boot_ns"] == _register_event(ds, receipt)["deadline_boot_ns"]


# ---------------------------------------------------------------- D58-03: priority


class OrderedRecord(dsw.MemoryRecord):
    """Notes how many identity-bound kills were done before each event."""

    def __init__(self, cg: dsw.ParentCgroups) -> None:
        super().__init__()
        self.cg = cg
        self.kills_before: list[int] = []

    def append(self, event: dict[str, Any]) -> None:
        self.kills_before.append(len(self.cg.checked_kills))
        super().append(event)


def test_each_due_target_has_its_members_and_intent_durable_before_its_kill(
    tmp_path: Path,
) -> None:
    """D61 (D60-R04 corrects D59): D59 killed every due target before any
    record; a crash then could lose a newly seen member. Now each target's
    members and attempt intent are durable before ITS kill (slower, safer),
    and every due target is still handled in the same cycle."""
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    record = OrderedRecord(cg)
    ds = Supervisor(
        record=record,  # type: ignore[arg-type]
        record_error=None,
        cgroups=cg,
        instance_id="ds-order",
        boot=boot,
        layout="a1-parent",
        stamp=Stamp(),
    )
    ds.tick()
    receipts = [_attached(ds, sandbox) for _ in range(3)]
    boot.ms += DEADLINE_MS + GRACE_MS + 50
    written_before = len(record.entries)
    ds.tick()
    assert len(cg.checked_kills) == 3
    new = list(
        zip(record.entries[written_before:], record.kills_before[written_before:], strict=True)
    )
    intents = [kills for event, kills in new if "intent" in event]
    assert intents == [0, 1, 2]  # each intent precedes its own kill
    assert all(ds.view(r).state is S.KILL_REQUESTED for r in receipts)


def test_a_target_that_resists_never_starves_a_later_one(tmp_path: Path) -> None:
    ds, cg, sandbox, boot, _ = _world(tmp_path)
    first = _attached(ds, sandbox, "hang")
    cg.resist.add(parent_name(first))
    boot.ms += DEADLINE_MS + GRACE_MS
    for _ in range(4):  # it keeps needing a kill, cycle after cycle
        ds.tick()
        boot.ms += 1_000
    assert ds.view(first).state is S.KILL_UNCONFIRMED
    cg.resist.discard(parent_name(first))
    cg.resist.add(parent_name(first))
    # new work is refused while the first is unconfirmed: the second is one
    # registered before it (same boot, its own deadline)
    second_reg = b.new_id(ReceiptId)
    with pytest.raises(DsRefusedError) as refused:
        ds.reserve(second_reg)
    assert refused.value.code is DsRefusal.UNCONFIRMED_STOP


def test_two_targets_due_in_the_same_cycle_are_both_stopped(tmp_path: Path) -> None:
    ds, cg, sandbox, boot, _ = _world(tmp_path)
    slow = _attached(ds, sandbox)
    cg.resist.add(parent_name(slow))
    boot.ms += 300
    other = _attached(ds, sandbox)
    boot.ms += DEADLINE_MS + GRACE_MS
    ds.tick()
    assert ds.view(slow).state is S.KILL_REQUESTED
    assert ds.view(other).state is S.KILL_REQUESTED
    ds.tick()
    assert ds.view(other).state is S.KILLED  # the resisting one does not hold it back
    assert ds.view(slow).state is S.KILL_REQUESTED


def test_a_target_within_its_deadline_is_untouched_while_another_is_stopped(
    tmp_path: Path,
) -> None:
    ds, cg, sandbox, boot, _ = _world(tmp_path)
    early = _attached(ds, sandbox)
    boot.ms += DEADLINE_MS  # the second is registered later
    late = _attached(ds, sandbox)
    boot.ms += GRACE_MS
    ds.tick()
    assert ds.view(early).state is S.KILL_REQUESTED
    assert ds.view(late).state is S.ATTACHED
    assert all(target != parent_name(late) for target, _ in cg.checked_kills)


# ---------------------------------------------------------------- the wake-up


def test_the_next_wake_up_is_the_earliest_deadline_or_the_period(tmp_path: Path) -> None:
    mono = Mono()
    ds, _, sandbox, boot, _ = _world(tmp_path, mono=mono)
    ds.tick()
    mono.s += 0.3  # the period counts from the start of the cycle, not from its end
    assert ds.next_wait_s(1.0) == pytest.approx(0.7)
    receipt = _attached(ds, sandbox)
    b_ms = _register_event(ds, receipt)["deadline_boot_ms"]
    boot.ms = b_ms - 200
    assert ds.next_wait_s(1.0) == pytest.approx(0.201)
    boot.ms = b_ms
    assert ds.next_wait_s(1.0) == pytest.approx(0.001)


def test_a_registration_wakes_the_enforcement_thread(tmp_path: Path) -> None:
    ds, _, sandbox, _, _ = _world(tmp_path)
    ds._wake.clear()
    _attached(ds, sandbox)
    assert ds._wake.is_set()


# ---------------------------------------------------------------- D58-02: J2 reference


def test_failed_attempts_stay_in_the_evidence_and_the_reference_is_the_first(
    tmp_path: Path,
) -> None:
    ds, cg, sandbox, boot, diag = _world(tmp_path)
    receipt = _attached(ds, sandbox)
    target = parent_name(receipt)
    cg.fail_kill.add(target)
    boot.ms += DEADLINE_MS + GRACE_MS
    ds.tick()
    ds.tick()
    request_index, request = _events(ds, receipt, state="KILL_REQUESTED")[0]
    assert request["written"] is False
    failures = [r for k, r in diag.rows if k == "kill_attempt_failed"]
    assert len(failures) == 2
    cg.fail_kill.discard(target)
    boot.ms += 3_000  # past confirm_ms: a deadline violation of J2
    ds.tick()
    ds.tick()
    _, killed = _events(ds, receipt, state="KILLED")[0]
    basis = killed["basis"]
    assert basis["request_seq"] == request_index  # never reset by the retries
    assert basis["attempts"]["failed"] == 2
    assert basis["attempts"]["count"] >= 3
    assert basis["attempts"]["first_start_ns"] == request["basis"]["kill"]["start_ns"]


def test_a_late_valid_confirmation_is_killed_and_keeps_its_late_times(tmp_path: Path) -> None:
    ds, cg, sandbox, boot, _ = _world(tmp_path)
    receipt = _attached(ds, sandbox)
    cg.resist.add(parent_name(receipt))
    boot.ms += DEADLINE_MS + GRACE_MS
    ds.tick()
    boot.ms += 5_000  # way past confirm_ms
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP
    cg.resist.discard(parent_name(receipt))
    ds.tick()  # the kill finally works...
    ds.tick()  # ...and an EMPTY read confirms it
    assert ds.view(receipt).state is S.KILLED
    _, request = _events(ds, receipt, state="KILL_REQUESTED")[0]
    _, killed = _events(ds, receipt, state="KILLED")[0]
    # L3 sees a confirmation 5 s after the request: J2 fails although L1 is KILLED
    assert killed["closed_at_ms"] - request["kill_at_ms"] > 2_000
    assert killed["basis"]["obs"]["end_ns"] > request["basis"]["kill"]["start_ns"]
    assert ds.status().health is DsHealth.OK


def test_the_reference_survives_a_restart(tmp_path: Path) -> None:
    ds, cg, sandbox, boot, _ = _world(tmp_path)
    receipt = _attached(ds, sandbox)
    cg.resist.add(parent_name(receipt))
    boot.ms += DEADLINE_MS + GRACE_MS
    ds.tick()
    request_index = _events(ds, receipt, state="KILL_REQUESTED")[0][0]
    ds.close()
    again = _reopen(tmp_path, cg, boot, stamp=Stamp())
    assert again.status().health is DsHealth.UNCONFIRMED_STOP  # refusal across the restart
    cg.resist.discard(parent_name(receipt))
    again.tick()
    again.tick()
    killed = [e for e in again.record_entries() if e.get("state") == "KILLED"][-1]
    assert killed["basis"]["request_seq"] == request_index
    assert killed["basis"]["attempts"]["count"] >= 1  # this instance's attempts only


# ---------------------------------------------------------------- restart, boot


def test_a_restart_never_extends_a_stored_deadline(tmp_path: Path) -> None:
    ds, cg, sandbox, boot, _ = _world(tmp_path)
    receipt = _attached(ds, sandbox)
    stored = _register_event(ds, receipt)["deadline_boot_ms"]
    ds.close()
    boot.ms = stored  # the restart takes until B
    again = _reopen(tmp_path, cg, boot, stamp=Stamp())
    again.tick()
    assert again.view(receipt).state is S.KILL_REQUESTED
    assert _register_event(again, receipt)["deadline_boot_ms"] == stored


def test_a_new_boot_confirms_without_reading_processes(tmp_path: Path) -> None:
    ds, cg, sandbox, boot, _ = _world(tmp_path)
    receipt = _attached(ds, sandbox)
    cg.resist.add(parent_name(receipt))
    boot.ms += DEADLINE_MS + GRACE_MS
    ds.tick()
    cg.vanish(parent_name(receipt), alive=False)
    boot.boot_id, boot.ms = "boot-b", 10_000
    cg.fail_start = True  # a process read would fail: a new boot needs none
    ds.tick()
    assert ds.view(receipt).state is S.KILLED
    basis = _events(ds, receipt, state="KILLED")[0][1]["basis"]
    assert basis["confirmation_basis"] == "ended_new_boot"
    assert basis["supporting"]["processes"] == {"not_applicable": "new_boot_precedes_process_check"}
    assert basis["u_term_ns"] == {"not_observed": "no_same_identity_empty_observation"}


# ---------------------------------------------------------------- KILLED with no request


def test_a_killed_without_a_stop_request_names_where_its_episode_began(tmp_path: Path) -> None:
    ds, cg, sandbox, boot, _ = _world(tmp_path)
    receipt = _attached(ds, sandbox)
    target = parent_name(receipt)
    cg.recreate(target)  # another cgroup of the same name: REPLACED
    ds.tick()
    unconfirmed_index, unconfirmed = _events(ds, receipt, state="KILL_UNCONFIRMED")[0]
    assert unconfirmed["basis"]["site"] == "identity_lost"
    assert not _events(ds, receipt, state="KILL_REQUESTED")
    boot.boot_id = "boot-b"
    ds.tick()
    basis = _events(ds, receipt, state="KILLED")[0][1]["basis"]
    assert basis["site"] == "K5"
    assert basis["request"] == {"not_applicable": "no_stop_request"}
    assert basis["prior_state_seq"] == unconfirmed_index
    assert "request_seq" not in basis


def test_recorded_processes_alone_are_supporting_evidence_only(tmp_path: Path) -> None:
    ds, cg, sandbox, _boot, _ = _world(tmp_path)
    receipt = b.new_id(ReceiptId)
    reserved = ds.reserve(receipt)
    sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(receipt))
    ds.confirm_start(receipt)
    target = parent_name(receipt)
    cg.extra[target] = {9_100}  # a process that is no PID namespace's init
    ds.tick()  # running within its deadline: its members are kept (D41)
    cg.vanish(target, alive=False)  # every recorded process ended
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    lost = _events(ds, receipt, state="KILL_UNCONFIRMED")[0][1]["basis"]
    assert lost["ended"]["branch"] == "none"
    assert lost["ended"]["supporting"]["processes_count"] >= 1


# ---------------------------------------------------------------- closures (C1-C3)


def test_closures_record_their_basis_apart_from_confirmations(tmp_path: Path) -> None:
    ds, cg, sandbox, boot, _ = _world(tmp_path)
    expired = b.new_id(ReceiptId)
    reserved = ds.reserve(expired)
    sandbox.create(expired, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(expired))
    boot.ms += 11_000  # past the start window
    with pytest.raises(DsRefusedError):
        ds.confirm_start(expired)
    c2 = _events(ds, expired, state="EXPIRED_UNSEEN")[0][1]["basis"]
    assert c2["closure_basis"] == "confirm_start_expired"
    assert c2["obs"] == {"not_observed": "time_only_decision"}
    assert "confirmation_basis" not in c2
    ds.release(expired)
    c3 = _events(ds, expired, state="RELEASED")[0][1]["basis"]
    assert c3["closure_basis"] == "released_observed_empty"

    unseen = b.new_id(ReceiptId)
    reserved = ds.reserve(unseen)
    sandbox.create(unseen, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    ds.register(_reg(unseen))
    cg.vanish(parent_name(unseen), alive=False)  # REGISTERED: no process can have run
    boot.ms += 11_000
    ds.tick()
    c1 = _events(ds, unseen, state="EXPIRED_UNSEEN")[0][1]["basis"]
    assert c1["closure_basis"] == "absent_no_inference_required"
    assert c1["state_before"] == "REGISTERED"
    ds.release(unseen)
    c3b = _events(ds, unseen, state="RELEASED")[0][1]["basis"]
    assert c3b["closure_basis"] == "released_absent_no_inference_required"


# ---------------------------------------------------------------- persistence, crashes


class FailingRecord(dsw.MemoryRecord):
    def __init__(self) -> None:
        super().__init__()
        self.fail = False

    def append(self, event: dict[str, Any]) -> None:
        if self.fail:
            raise OSError("no space left on device")
        super().append(event)


def test_a_record_that_breaks_never_stops_enforcement_and_refuses_new_work(
    tmp_path: Path,
) -> None:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox)
    boot = Boot()
    record = FailingRecord()
    ds = Supervisor(
        record=record,  # type: ignore[arg-type]
        record_error=None,
        cgroups=cg,
        instance_id="ds-fail",
        boot=boot,
        layout="a1-parent",
        stamp=Stamp(),
    )
    ds.tick()
    receipt = _attached(ds, sandbox)
    record.fail = True
    boot.ms += DEADLINE_MS + GRACE_MS
    ds.tick()
    ds.tick()
    assert ds.view(receipt).state is S.KILLED  # in memory: enforcement went on
    assert sandbox.containers[receipt].state.value == "STOPPED"
    assert ds.status().health is DsHealth.FAIL_SAFE
    with pytest.raises(DsRefusedError):
        ds.reserve(b.new_id(ReceiptId))


def test_crash_after_the_dispatched_kill_before_any_record(tmp_path: Path) -> None:
    """Crash point CP-1 (D59 report F): the kill is done, nothing of it is
    recorded. The restart finds the target as it was recorded (ATTACHED),
    its cgroup EMPTY past its deadline: closed as observed empty, never
    claimed as a confirmed stop."""
    ds, cg, sandbox, boot, _ = _world(tmp_path)
    receipt = _attached(ds, sandbox)
    boot.ms += DEADLINE_MS + GRACE_MS
    ds._dispatch_due(boot())
    assert sandbox.containers[receipt].state.value == "STOPPED"
    ds.close()
    again = _reopen(tmp_path, cg, boot, stamp=Stamp())
    assert again.view(receipt).state is S.ATTACHED
    again.tick()
    assert again.view(receipt).state is S.EXPIRED_UNSEEN
    basis = _events(again, receipt, state="EXPIRED_UNSEEN")[0][1]["basis"]
    assert basis["closure_basis"] == "observed_empty"
    assert not _events(again, receipt, state="KILLED")


def test_crash_after_the_request_keeps_new_work_refused_until_confirmed(tmp_path: Path) -> None:
    """Crash point CP-2: KILL_REQUESTED is recorded, KILLED is not."""
    ds, cg, sandbox, boot, _ = _world(tmp_path)
    receipt = _attached(ds, sandbox)
    boot.ms += DEADLINE_MS + GRACE_MS
    ds.tick()
    ds.close()
    again = _reopen(tmp_path, cg, boot, stamp=Stamp())
    assert again.status().health is DsHealth.UNCONFIRMED_STOP
    with pytest.raises(DsRefusedError):
        again.reserve(b.new_id(ReceiptId))
    again.tick()
    assert again.view(receipt).state is S.KILLED
    assert again.status().health is DsHealth.OK


# ---------------------------------------------------------------- historical records


def _historical(tmp_path: Path, boot: Boot, *, state: str | None) -> str:
    """A record written before D59: a registration with the old margin in
    its stored deadline and no ``timing`` (systemd layout)."""
    path = tmp_path / "ds" / "deadline-supervisor.log"
    path.parent.mkdir(parents=True)
    record = SupervisorRecord.create(path, dsw.DS_KEY)
    receipt = str(b.new_id(ReceiptId))
    record.append(
        {
            "kind": "register",
            "receipt_id": receipt,
            "attempt_id": str(b.new_id(AttemptId)),
            "container_id": container_id_of(ReceiptId(receipt)),
            "target": f"docker-{container_id_of(ReceiptId(receipt))}.scope",
            "p2_instance": str(b.new_id(BrokerInstanceId)),
            "boot_id": boot.boot_id,
            "at_boot_ms": boot.ms,
            "start_by_boot_ms": boot.ms + 10_000,
            "deadline_boot_ms": boot.ms + DEADLINE_MS + GRACE_MS + 1_000,
        }
    )
    if state is not None:
        record.append({"kind": "state", "receipt_id": receipt, "state": state})
    record.close()
    return receipt


def test_a_historical_deadline_is_kept_and_new_timing_waits_for_the_drain(
    tmp_path: Path,
) -> None:
    boot = Boot()
    receipt = _historical(tmp_path, boot, state="CONFIRMED")
    cg = dsw.SandboxCgroups(FakeSandbox())
    ds = dsw.supervisor(tmp_path / "ds", cg, boot=boot, init=False, stamp=Stamp())
    stored = boot.ms + DEADLINE_MS + GRACE_MS + 1_000
    assert ds.draining() == [receipt]
    with pytest.raises(DsRefusedError) as refused:
        ds.register(_reg(b.new_id(ReceiptId)))
    assert refused.value.code is DsRefusal.UNAVAILABLE  # no mixed-format operation
    boot.ms = stored - 1  # B of the new rule has passed: the old one is NOT shortened
    ds.tick()
    assert ds.view(ReceiptId(receipt)).state is S.CONFIRMED
    boot.ms = stored + 11_000
    ds.tick()  # nothing ever started: closed, watched
    assert ds.view(ReceiptId(receipt)).state is S.EXPIRED_UNSEEN
    assert ds.draining() == []
    ds.register(_reg(b.new_id(ReceiptId)))  # the drain is over: new timing accepted


# ---------------------------------------------------------------- J3 (historical only)


def test_the_historical_margin_formula_applies_to_historical_records_only() -> None:
    from support import e5_judge as j

    assert j.ds_margin_ms({"kind": "register"}) == j.DS_MARGIN_MS  # written before D59
    assert j.ds_margin_ms({"kind": "register", "timing": TIMING_VERSION}) == 0
    assert j.ds_margin_ms(None) == j.DS_MARGIN_MS
