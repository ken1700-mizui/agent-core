"""S-R01 (D20, D21): the Deadline Supervisor's contract, with fake cgroups.

Contract tests in this dev environment (no cgroup v2, no systemd): passing
them is NOT the safety condition. The six acceptance criteria hold only after
they are checked on a conforming host (E-5 as a dev check, E-6 for SG-1).
DS-01..DS-04 (D21): record loss and initialisation, durability and exclusion,
the start/deadline races, and registration by Docker container ID with a
/proc membership check.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId, RequestId
from agent_core.types.sandbox import ReapRequest
from agent_core.types.supervisor import DsHealth, DsRefusal, Registration, TargetState
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor.cgroups import CgroupError, CgroupV2, mounted_cgroup2
from agent_core_supervisor.client import DsUnavailableError, SupervisorClient
from agent_core_supervisor.record import SupervisorRecord, SupervisorRecordBusyError, head_path
from agent_core_supervisor.server import SupervisorServer
from agent_core_supervisor.supervisor import DsRefusedError, Supervisor
from support import broker_world as bw
from support import builders as b
from support import supervisor_world as dsw

S = TargetState


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms, self.broken = "boot-a", 1_000_000, False

    def __call__(self) -> tuple[str, int]:
        if self.broken:
            raise OSError("no boot clock")
        return self.boot_id, self.ms


def _reg(receipt: ReceiptId | None = None, *, deadline_ms: int = 5_000) -> Registration:
    receipt = receipt if receipt is not None else b.new_id(ReceiptId)
    return Registration(
        receipt_id=receipt,
        attempt_id=b.new_id(AttemptId),
        container_id=container_id_of(receipt),
        deadline_ms=deadline_ms,
        grace_ms=1_000,
        p2_instance=b.new_id(BrokerInstanceId),
    )


def _ds(tmp_path: Path, **kw: Any) -> tuple[Supervisor, dsw.SandboxCgroups, FakeSandbox, Boot]:
    sandbox = FakeSandbox()
    cgroups = dsw.SandboxCgroups(sandbox)
    boot = Boot()
    return dsw.supervisor(tmp_path / "ds", cgroups, boot=boot, **kw), cgroups, sandbox, boot


def _create(sandbox: FakeSandbox, reg: Registration, program: str = "hang") -> None:
    sandbox.create(reg.receipt_id, program_ref(program), reg.deadline_ms)


def _start(sandbox: FakeSandbox, reg: Registration) -> None:
    sandbox.start_created(reg.receipt_id)


def _started(tmp_path: Path, program: str = "hang") -> tuple[Any, ...]:
    ds, cg, sandbox, boot = _ds(tmp_path)
    reg = _reg()
    _create(sandbox, reg, program)
    ds.register(reg)
    ds.confirm_start(reg.receipt_id)
    _start(sandbox, reg)
    assert ds.started(reg.receipt_id, fake_pid(reg.receipt_id)).state is S.ATTACHED
    return ds, cg, sandbox, boot, reg


def _state(ds: Supervisor, reg: Registration) -> TargetState:
    return ds.view(reg.receipt_id).state


def _log(tmp_path: Path) -> Path:
    return tmp_path / "ds" / "deadline-supervisor.log"


# ---------------------------------------------------------------- criterion 1: P1 and P2 gone


@pytest.mark.parametrize("program", ["hang", "stubborn"])
def test_the_deadline_is_enforced_without_p1_or_p2(tmp_path: Path, program: str) -> None:
    ds, _, sandbox, boot, reg = _started(tmp_path, program)
    boot.ms += 5_000
    ds.tick()
    assert _state(ds, reg) is S.ATTACHED  # not yet (grace + margin)
    boot.ms += 2_001
    ds.tick()
    view = ds.view(reg.receipt_id)
    assert (view.stop_requested, view.stop_confirmed) == (True, False)  # a request is not a stop
    ds.tick()
    view = ds.view(reg.receipt_id)
    assert (view.state, view.stop_confirmed) == (S.KILLED, True)
    assert sandbox.containers[reg.receipt_id].state.value == "STOPPED"  # even "stubborn"


# ---------------------------------------------------------------- criterion 2: restart


def _confirmed_only_independently(ds: Any, boot: Any, reg: Registration) -> None:
    """D65 (D64-01): no namespace-init confirmation for a restored receipt;
    new work stays refused; an independent confirmation (a new boot) holds."""
    with pytest.raises(DsRefusedError):
        ds.register(_reg())
    assert not any(
        (e.get("basis") or {}).get("ended_branch") == "namespace_init"
        or (e.get("basis") or {}).get("confirmation_basis") == "ended_namespace_init"
        for e in ds.record_entries()
        if e.get("state") == "KILLED"
    )
    boot.boot_id = "boot-b"
    ds.tick()
    assert _state(ds, reg) is S.KILLED


def test_after_a_restart_the_deadlines_come_back_from_the_record(tmp_path: Path) -> None:
    ds, cg, _, boot, reg = _started(tmp_path)
    ds.close()
    boot.ms += 10_000
    again = dsw.supervisor(tmp_path / "ds", cg, boot=boot, init=False)
    assert _state(again, reg) is S.ATTACHED
    again.tick()
    again.tick()
    # D65 (D64-01): the restored deadline is enforced (the stop is made) ...
    assert _state(again, reg) in (S.KILL_REQUESTED, S.KILL_UNCONFIRMED)
    # ... but a restored receipt's history cannot be shown complete, so the
    # scope's disappearance with its init's end no longer confirms it
    _confirmed_only_independently(again, boot, reg)


def test_while_the_supervisor_is_down_p2_refuses_starts(tmp_path: Path) -> None:
    broker = bw.make_broker(tmp_path)
    bw.ds_of(broker).close()
    with pytest.raises(SandboxUnavailableError) as refused:
        bw.make_client(broker).start(bw.start_request())
    assert refused.value.refusal == "DEADLINE_UNAVAILABLE"
    assert broker.sandbox.runs == {}
    broker.close()


# ---------------------------------------------------------------- criterion 3: clocks


def test_the_wall_clock_does_not_matter_and_a_new_boot_stops_at_once(tmp_path: Path) -> None:
    ds, _, _, boot, reg = _started(tmp_path)
    boot.boot_id = "boot-b"
    ds.tick()
    ds.tick()
    assert _state(ds, reg) is S.KILLED


def test_without_a_boot_clock_nothing_registers_and_running_work_is_stopped(
    tmp_path: Path,
) -> None:
    ds, _, _, boot, reg = _started(tmp_path)
    boot.broken = True
    assert ds.status().health is DsHealth.UNAVAILABLE
    with pytest.raises(DsRefusedError) as refused:
        ds.register(_reg())
    assert refused.value.code is DsRefusal.UNAVAILABLE
    ds.tick()
    ds.tick()
    assert _state(ds, reg) is S.KILLED


# ---------------------------------------------------------------- criterion 4: scope


def test_unregistered_targets_are_never_touched_in_normal_operation(tmp_path: Path) -> None:
    ds, cg, _, boot, _ = _started(tmp_path)
    other = "docker-" + "a" * 64 + ".scope"
    cg.extra[other] = True
    boot.ms += 60_000
    ds.tick()
    ds.tick()
    assert other not in cg.kills


def test_a_target_cannot_name_anything_outside_the_delegated_root(tmp_path: Path) -> None:
    for bad in ("../x", "a" * 63, "A" * 64, "docker-x.scope", "/sys/fs/cgroup"):
        with pytest.raises(ValidationError):
            Registration(**{**_reg().model_dump(), "container_id": bad})
    port = CgroupV2(tmp_path, is_cgroup2=lambda _: True)
    for bad in ("../outside", "agentcore-x", "docker-" + "a" * 64 + ".scope/.."):
        with pytest.raises(CgroupError):
            port.kill(bad)


def test_the_supervisor_has_no_approval_permit_cost_or_retry_path() -> None:
    import importlib

    for name in ("supervisor", "server", "client", "cgroups", "record"):
        module = importlib.import_module(f"agent_core_supervisor.{name}")
        source = Path(module.__file__ or "").read_text()
        for forbidden in (
            "agent_core.runtime",
            "agent_core.adapters",
            "agent_core_broker",
            "ledger",
        ):
            assert forbidden not in source, (name, forbidden)


# ---------------------------------------------------------------- criterion 5 and DS-01: records


def test_a_record_is_created_only_by_the_explicit_initialisation(tmp_path: Path) -> None:
    path = tmp_path / "r.log"
    Supervisor.initialize(path, dsw.DS_KEY)
    with pytest.raises(Exception, match="already exists"):
        Supervisor.initialize(path, dsw.DS_KEY)
    assert (path.stat().st_mode & 0o777, head_path(path).stat().st_mode & 0o777) == (0o600, 0o600)


@pytest.mark.parametrize("damage", ["missing", "empty", "cut", "no-head", "changed", "other"])
def test_a_lost_or_damaged_record_is_fail_safe_and_kills_the_sandboxes(
    tmp_path: Path, damage: str
) -> None:
    ds, cg, _, _, reg = _started(tmp_path)
    ds.close()
    log = _log(tmp_path)
    if damage == "missing":
        log.unlink()
    elif damage == "empty":
        log.write_bytes(b"")
    elif damage == "cut":  # a complete line lost at the end
        lines = log.read_bytes().splitlines(keepends=True)
        log.write_bytes(b"".join(lines[:-2]))
    elif damage == "no-head":
        head_path(log).unlink()
    elif damage == "changed":
        log.write_bytes(
            log.read_bytes()
            .replace(b'"REGISTERED"', b'"RELEASED!"', 1)
            .replace(b"boot-a", b"boot-x", 1)
        )
    else:  # another genuine record in its place
        other = tmp_path / "other"
        other.mkdir()
        Supervisor.initialize(other / "r.log", dsw.DS_KEY)
        log.write_bytes((other / "r.log").read_bytes())
    cg.extra["docker-" + "b" * 64 + ".scope"] = True  # an unlisted sandbox cgroup
    broken = dsw.supervisor(tmp_path / "ds", cg, boot=Boot(), init=False)
    assert broken.status().health is DsHealth.FAIL_SAFE
    assert f"docker-{reg.container_id}.scope" in cg.kills
    assert "docker-" + "b" * 64 + ".scope" in cg.kills
    with pytest.raises(DsRefusedError) as refused:
        broken.register(_reg())
    assert refused.value.code is DsRefusal.FAIL_SAFE


def test_a_partial_last_line_never_acknowledged_is_cut_and_reported(tmp_path: Path) -> None:
    ds, cg, _, _, reg = _started(tmp_path)
    ds.close()
    with _log(tmp_path).open("ab") as f:
        f.write(b'{"seq": 99, "partial')
    again = dsw.supervisor(tmp_path / "ds", cg, boot=Boot(), init=False)
    assert again.status().health is DsHealth.OK
    assert _state(again, reg) is S.ATTACHED


def test_a_head_one_line_behind_after_a_crash_is_moved_forward(tmp_path: Path) -> None:
    ds, cg, _, _, reg = _started(tmp_path)
    ds.close()
    record = SupervisorRecord.open(_log(tmp_path), dsw.DS_KEY)
    saved = head_path(_log(tmp_path)).read_bytes()
    record.append({"kind": "state", "receipt_id": str(reg.receipt_id), "state": "ATTACHED"})
    record.close()
    head_path(_log(tmp_path)).write_bytes(saved)  # the crash: the head was not replaced
    assert (
        dsw.supervisor(tmp_path / "ds", cg, boot=Boot(), init=False).status().health is DsHealth.OK
    )


# ---------------------------------------------------------------- DS-02: durability and exclusion


def test_one_supervisor_holds_the_record(tmp_path: Path) -> None:
    ds, *_ = _ds(tmp_path)
    with pytest.raises(SupervisorRecordBusyError):
        SupervisorRecord.open(_log(tmp_path), dsw.DS_KEY)
    ds.close()
    SupervisorRecord.open(_log(tmp_path), dsw.DS_KEY).close()


@pytest.mark.parametrize("damage", ["mode", "link"])
def test_a_record_file_that_is_not_private_and_regular_is_refused(
    tmp_path: Path, damage: str
) -> None:
    ds, cg, *_ = _ds(tmp_path)
    ds.close()
    log = _log(tmp_path)
    if damage == "mode":
        log.chmod(0o644)
    else:
        real = log.with_name("real.log")
        log.rename(real)
        log.symlink_to(real)
    assert dsw.supervisor(tmp_path / "ds", cg, boot=Boot(), init=False).status().health is (
        DsHealth.FAIL_SAFE
    )


@pytest.mark.parametrize("failure", ["write", "fsync", "partial"])
def test_a_failed_write_refuses_new_work_but_keeps_enforcing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    ds, _, sandbox, boot, reg = _started(tmp_path)
    real_write = os.write
    if failure == "write":
        monkeypatch.setattr(os, "write", lambda *_: (_ for _ in ()).throw(OSError("disk")))
    elif failure == "fsync":
        monkeypatch.setattr(os, "fsync", lambda *_: (_ for _ in ()).throw(OSError("fsync")))
    else:
        monkeypatch.setattr(os, "write", lambda fd, data: real_write(fd, data[:3]))
    with pytest.raises(DsRefusedError) as refused:
        ds.register(_reg())
    assert refused.value.code is DsRefusal.RECORD_UNAVAILABLE
    assert ds.status().health is DsHealth.FAIL_SAFE  # no new work
    boot.ms += 7_001
    ds.tick()
    ds.tick()
    monkeypatch.undo()
    assert _state(ds, reg) is S.KILLED  # the deadline it already held is still enforced
    assert sandbox.containers[reg.receipt_id].state.value == "STOPPED"


# ---------------------------------------------------------------- DS-03: starts and deadlines


def test_an_unconfirmed_start_is_killed(tmp_path: Path) -> None:
    ds, _, sandbox, _ = _ds(tmp_path)
    reg = _reg()
    _create(sandbox, reg)
    ds.register(reg)
    _start(sandbox, reg)  # started without a confirmed start (a crash after registering)
    ds.tick()
    ds.tick()
    assert _state(ds, reg) is S.KILLED


def test_a_start_window_that_passed_is_refused_and_stays_watched(tmp_path: Path) -> None:
    ds, _, sandbox, boot = _ds(tmp_path)
    reg = _reg()
    _create(sandbox, reg)
    ds.register(reg)
    boot.ms += 10_001
    with pytest.raises(DsRefusedError) as refused:
        ds.confirm_start(reg.receipt_id)
    assert refused.value.code is DsRefusal.EXPIRED_BEFORE_START
    assert _state(ds, reg) is S.EXPIRED_UNSEEN  # not proven never started: watched
    _start(sandbox, reg)  # a delayed start after all
    ds.tick()
    ds.tick()
    assert _state(ds, reg) is S.KILLED


@pytest.mark.parametrize("late_ms", [11_000, 7_001, 60_000])
def test_a_confirmed_start_that_arrives_late_is_killed(tmp_path: Path, late_ms: int) -> None:
    """The start request was delayed or its answer lost: no process seen at the
    start window or the deadline. The registration stays watched (EXPIRED_UNSEEN),
    and when the container does start, it is killed at once."""
    ds, _, sandbox, boot = _ds(tmp_path)
    reg = _reg()
    _create(sandbox, reg)
    ds.register(reg)
    ds.confirm_start(reg.receipt_id)
    boot.ms += late_ms
    ds.tick()
    assert _state(ds, reg) is S.EXPIRED_UNSEEN
    _start(sandbox, reg)
    ds.tick()
    ds.tick()
    assert _state(ds, reg) is S.KILLED


def test_a_start_whose_report_was_lost_is_still_enforced(tmp_path: Path) -> None:
    ds, _, sandbox, boot = _ds(tmp_path)
    reg = _reg()
    _create(sandbox, reg)
    ds.register(reg)
    ds.confirm_start(reg.receipt_id)
    _start(sandbox, reg)  # P2 died before reporting the start
    boot.ms += 7_001
    ds.tick()
    ds.tick()
    assert _state(ds, reg) is S.KILLED


def test_an_unseen_registration_survives_a_restart(tmp_path: Path) -> None:
    ds, cg, sandbox, boot = _ds(tmp_path)
    reg = _reg()
    _create(sandbox, reg)
    ds.register(reg)
    ds.confirm_start(reg.receipt_id)
    boot.ms += 60_000
    ds.tick()
    ds.close()
    again = dsw.supervisor(tmp_path / "ds", cg, boot=boot, init=False)
    assert _state(again, reg) is S.EXPIRED_UNSEEN
    _start(sandbox, reg)
    again.tick()
    again.tick()
    assert _state(again, reg) in (S.KILL_REQUESTED, S.KILL_UNCONFIRMED)  # D65 (D64-01)
    _confirmed_only_independently(again, boot, reg)


def test_a_released_or_killed_container_that_reappears_is_killed(tmp_path: Path) -> None:
    ds, _, sandbox, _, reg = _started(tmp_path)
    sandbox.stop(reg.receipt_id, 0)
    assert ds.release(reg.receipt_id).state is S.RELEASED
    sandbox.containers[reg.receipt_id].state = sandbox.containers[
        reg.receipt_id
    ].state.__class__.RUNNING
    ds.tick()
    ds.tick()
    assert _state(ds, reg) is S.KILLED


def test_a_failed_registration_discards_the_created_container(tmp_path: Path) -> None:
    broker = bw.make_broker(tmp_path)
    bw.cgroups_of(broker).reason = None
    start = bw.start_request(program="hang")
    bw.ds_of(broker).register(  # the container ID is taken: the broker's registration fails
        Registration(**{**_reg().model_dump(), "container_id": container_id_of(start.receipt_id)})
    )
    with pytest.raises(SandboxUnavailableError) as refused:
        bw.make_client(broker).start(start)
    assert refused.value.refusal == "DEADLINE_UNAVAILABLE"
    assert start.receipt_id not in broker.sandbox.created
    assert start.receipt_id not in broker.sandbox.runs
    broker.close()


# ---------------------------------------------------------------- DS-04: the container's identity


def test_the_reported_process_must_be_in_the_registered_cgroup(tmp_path: Path) -> None:
    ds, _, sandbox, _ = _ds(tmp_path)
    reg = _reg()
    _create(sandbox, reg)
    ds.register(reg)
    ds.confirm_start(reg.receipt_id)
    _start(sandbox, reg)
    with pytest.raises(DsRefusedError) as refused:
        ds.started(reg.receipt_id, 4242)
    assert refused.value.code is DsRefusal.NOT_A_MEMBER
    assert ds.started(reg.receipt_id, fake_pid(reg.receipt_id)).state is S.ATTACHED


def test_a_container_outside_the_registered_cgroup_is_stopped_by_p2(tmp_path: Path) -> None:
    broker = bw.make_broker(tmp_path)
    bw.cgroups_of(broker).foreign_pid = True
    start = bw.start_request(program="hang")
    with pytest.raises(SandboxUnavailableError) as refused:
        bw.make_client(broker).start(start)
    assert refused.value.refusal == "SANDBOX_FAILURE"  # after the start: unknown, not "not run"
    assert broker.sandbox.containers[start.receipt_id].state.value == "STOPPED"
    broker.close()


def test_a_container_is_registered_once(tmp_path: Path) -> None:
    ds, _, _, _, reg = _started(tmp_path)
    again = _reg()
    with pytest.raises(DsRefusedError) as refused:
        ds.register(again.model_copy(update={"container_id": reg.container_id}))
    assert refused.value.code is DsRefusal.DUPLICATE


# ---------------------------------------------------------------- criterion 6: unconfirmed stops


def test_an_unconfirmed_kill_refuses_new_work_and_keeps_trying(tmp_path: Path) -> None:
    ds, cg, _, boot, reg = _started(tmp_path)
    cg.resist.add(f"docker-{reg.container_id}.scope")
    boot.ms += 7_001
    ds.tick()
    boot.ms += 2_000
    ds.tick()
    assert _state(ds, reg) is S.KILL_UNCONFIRMED
    assert ds.status().health is DsHealth.UNCONFIRMED_STOP
    with pytest.raises(DsRefusedError):
        ds.register(_reg())
    cg.resist.clear()
    ds.tick()
    assert _state(ds, reg) is S.KILLED
    assert ds.status().health is DsHealth.OK


def test_a_target_that_already_exists_is_a_mismatch(tmp_path: Path) -> None:
    ds, cg, _, _ = _ds(tmp_path)
    reg = _reg()
    cg.extra[f"docker-{reg.container_id}.scope"] = True
    with pytest.raises(DsRefusedError) as refused:
        ds.register(reg)
    assert refused.value.code is DsRefusal.STATE_MISMATCH


def test_release_needs_no_process(tmp_path: Path) -> None:
    ds, _, sandbox, _, reg = _started(tmp_path)
    with pytest.raises(DsRefusedError) as refused:
        ds.release(reg.receipt_id)
    assert refused.value.code is DsRefusal.STILL_RUNNING
    sandbox.stop(reg.receipt_id, 0)
    assert ds.release(reg.receipt_id).state is S.RELEASED


# ---------------------------------------------------------------- the broker path


def test_the_broker_creates_registers_starts_reports_and_releases(tmp_path: Path) -> None:
    broker = bw.make_broker(tmp_path)
    client = bw.make_client(broker)
    start = bw.start_request(program="hang")
    assert client.start(start).status.value == "STARTED"
    ds = bw.ds_of(broker)
    assert ds.view(start.receipt_id).state is S.ATTACHED
    assert ds.view(start.receipt_id).container_id == container_id_of(start.receipt_id)
    broker.sandbox.stop(start.receipt_id, 0)
    client.reap(
        ReapRequest(
            request_id=b.new_id(RequestId),
            attempt_id=start.attempt_id,
            receipt_id=start.receipt_id,
        )
    )
    assert ds.view(start.receipt_id).state is S.RELEASED
    broker.close()


def test_a_broker_without_a_supervisor_refuses_every_start(tmp_path: Path) -> None:
    broker = bw.make_broker(tmp_path, supervisor=None)
    with pytest.raises(SandboxUnavailableError) as refused:
        bw.make_client(broker).start(bw.start_request())
    assert refused.value.refusal == "DEADLINE_UNAVAILABLE"
    assert broker.sandbox.runs == {}
    broker.close()


def test_a_supervisor_refusal_is_not_run(tmp_path: Path) -> None:
    broker = bw.make_broker(tmp_path)
    bw.cgroups_of(broker).reason = "no cgroup v2"
    with pytest.raises(SandboxUnavailableError) as refused:
        bw.make_client(broker).start(bw.start_request())
    assert (refused.value.refusal, refused.value.sent) == ("DEADLINE_UNAVAILABLE", True)
    assert broker.sandbox.runs == {}
    broker.close()


# ---------------------------------------------------------------- the real cgroup v2 port


def test_cgroup_v2_files_and_membership(tmp_path: Path) -> None:
    root = dsw.DirCgroups(tmp_path / "root")
    a, c = "docker-" + "a" * 64 + ".scope", "c" * 64
    membership = {7: "/" + str((root.root / a).relative_to(tmp_path))}
    port = CgroupV2(
        root.root,
        is_cgroup2=lambda _: True,
        cgroup_of=membership.get,
        # E5-R02: the location comes from mountinfo (root field and mount point)
        mountinfo=lambda: f"30 1 0:26 / {tmp_path} rw - cgroup2 cgroup2 rw\n",
    )
    root.make(a, populated=True)
    root.make(c, populated=False)
    (root.root / "unrelated").mkdir()
    os.symlink(root.root / a, root.root / ("d" * 64))
    assert port.unavailable() is None
    assert port.targets() == (c, a) or set(port.targets()) == {a, c}
    assert (port.populated(a), port.populated(c)) == (True, False)
    port.kill(a)
    assert root.killed(a)
    assert port.contains(a, 7)
    assert not port.contains(c, 7)
    assert not port.contains(a, 8)
    with pytest.raises(CgroupError):
        port.exists("d" * 64)


def test_a_directory_that_is_not_cgroup_v2_is_unavailable(tmp_path: Path) -> None:
    assert not mounted_cgroup2(tmp_path)
    assert CgroupV2(tmp_path).unavailable() == "the delegated root is not on cgroup v2"


def test_the_service_refuses_to_run_without_systemd_and_cgroup_v2(tmp_path: Path) -> None:
    key = tmp_path / "k"
    key.write_text("00" * 32)
    key.chmod(0o600)
    env = {k: v for k, v in os.environ.items() if k != "INVOCATION_ID"}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    base = [sys.executable, "-m", "agent_core_supervisor"]
    init = subprocess.run(
        [*base, "init", "--record", str(tmp_path / "ds.log"), "--key-file", str(key)],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert init.returncode == 0, init.stderr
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
            "0",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert done.returncode == 2
    assert "refused" in done.stderr
    assert not (tmp_path / "ds.sock").exists()


# ---------------------------------------------------------------- the socket


def _pair(server: SupervisorServer) -> Any:
    def connect() -> socket.socket:
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        threading.Thread(target=server.serve_connection, args=(theirs,), daemon=True).start()
        return ours

    return connect


def test_the_socket_needs_p2_and_the_key(tmp_path: Path) -> None:
    ds, _, _, _ = _ds(tmp_path)
    me = os.getuid()

    def client(p2_uid: int, key: bytes = dsw.DS_KEY, ds_uid: int = me) -> SupervisorClient:
        server = SupervisorServer(ds, key=dsw.DS_KEY, p2_uid=p2_uid)
        return SupervisorClient(connector=_pair(server), key=key, ds_uid=ds_uid)

    assert client(me).status().health is DsHealth.OK
    assert client(me).register(_reg()).state is S.REGISTERED
    with pytest.raises(DsRefusedError) as refused:
        client(me + 1).status()
    assert refused.value.code is DsRefusal.PEER
    with pytest.raises((DsUnavailableError, DsRefusedError)):
        client(me, key=b"another key that is long enough!").status()
    with pytest.raises(DsUnavailableError):
        client(me, ds_uid=me + 1).status()
