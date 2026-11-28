"""E-5 probes (D22) run as another OS user, outside pytest.

Never run in the development environment: the e5 tests start these only on a
conforming host prepared by ``tools/e5/setup_host.sh`` inside a disposable
GitHub Actions runner. Each command prints one JSON object (or writes it to a
file) so the root test can assert facts without trusting a summary.

Commands:

- ``a1-hold <dir> <canary cgroup>``: run as ``agentcore-ds`` in a transient service with
  ``Delegate=yes`` (``systemd-run``). Records what systemd delegated (owner of
  the unit's cgroup and its files), builds its own subtree (moves itself into a
  leaf, makes ``sandboxes/r-e5``, enables controllers), tries writes outside
  its subtree, writes ``ready.json``, waits for ``go``, then writes
  ``sandboxes/r-e5/cgroup.kill`` and waits for ``populated 0``; ``result.json``.
- ``p2-broker <dir> <program> <deadline_ms> <grace_ms> exit|tick``: run as
  ``agentcore-p2``: the product's A1 path through P2's real Broker (D24).
- ``ds-status``: run as ``agentcore-p2``: the supervisor's status, or why it
  cannot be reached.
- ``ds-register-unseen <deadline_ms>``: run as ``agentcore-p2``: the product's
  A1 path (D28) -- reserves the parent, registers and confirms a target that
  never starts (stays watched until its deadline), prints it.
- ``ds-reserve-new``: run as ``agentcore-p2``: new work (a reservation) while
  the supervisor may be down: ``refused`` (why) or ``reserved``.
- ``ds-register-again <receipt> <attempt> <container>``: the same registration
  again: a supervisor that restored its record refuses it as DUPLICATE.
"""

from __future__ import annotations

import errno
import json
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Any

CGROUP_ROOT = Path("/sys/fs/cgroup")


def _own_cgroup() -> Path:
    line = Path("/proc/self/cgroup").read_text().strip().splitlines()[0]
    return CGROUP_ROOT / line.split("::", 1)[1].lstrip("/")


def _owner(path: Path) -> int | None:
    try:
        return os.stat(path).st_uid
    except OSError:
        return None


def _try_write(path: Path, data: str) -> str:
    try:
        path.write_text(data)
    except OSError as exc:
        return errno.errorcode.get(exc.errno or 0, str(exc))
    return "WRITTEN"


def _populated(path: Path) -> bool:
    for line in (path / "cgroup.events").read_text().splitlines():
        if line.startswith("populated "):
            return line.split()[1] == "1"
    raise RuntimeError("no populated line in cgroup.events")


def a1_hold(directory: Path, canary: Path) -> int:
    unit = _own_cgroup()
    uid = os.geteuid()
    facts: dict[str, Any] = {
        "uid": uid,
        "unit_cgroup": str(unit),
        "unit_owner": _owner(unit),
        "delegated_files": {
            name: _owner(unit / name) == uid
            for name in ("cgroup.procs", "cgroup.subtree_control", "cgroup.threads")
        },
        "unit_parent_owner": _owner(unit.parent),
        "status": Path("/proc/self/status").read_text(),
    }
    leaf = unit / "supervisor"
    leaf.mkdir(exist_ok=True)
    facts["move_self_into_leaf"] = _try_write(leaf / "cgroup.procs", str(os.getpid()))
    available = (unit / "cgroup.controllers").read_text().split()
    wanted = [c for c in ("cpu", "memory", "pids") if c in available]
    facts["controllers_available"] = available
    enable = " ".join(f"+{c}" for c in wanted)
    facts["enable_unit"] = _try_write(unit / "cgroup.subtree_control", enable)
    sandboxes = unit / "sandboxes"
    sandboxes.mkdir(exist_ok=True)
    facts["enable_sandboxes"] = _try_write(sandboxes / "cgroup.subtree_control", enable)
    parent = sandboxes / "r-e5"
    parent.mkdir(exist_ok=True)
    facts["enable_parent"] = _try_write(parent / "cgroup.subtree_control", enable)
    facts["parent"] = str(parent)
    facts["parent_owner"] = _owner(parent)
    # Outside the delegated subtree: every write must be refused.
    facts["outside"] = {
        "unit_parent_procs": _try_write(unit.parent / "cgroup.procs", str(os.getpid())),
        "root_subtree_control": _try_write(CGROUP_ROOT / "cgroup.subtree_control", "+pids"),
        # a root-owned canary cgroup with a sleeping process (made by the root test)
        "canary_kill": _try_write(canary / "cgroup.kill", "1"),
        "canary_procs": _try_write(canary / "cgroup.procs", str(os.getpid())),
        "foreign_process_into_subtree": _try_write(
            parent / "cgroup.procs", (canary / "cgroup.procs").read_text().split()[0]
        ),
    }
    (directory / "ready.json").write_text(json.dumps(facts))
    for _ in range(600):
        if (directory / "go").exists():
            break
        time.sleep(0.1)
    else:
        (directory / "result.json").write_text(json.dumps({"error": "no go"}))
        return 1
    children = sorted(p.name for p in parent.iterdir() if p.is_dir())
    result: dict[str, Any] = {
        "children": children,
        "children_owners": {c: _owner(parent / c) for c in children},
        "child_kill_direct": [
            _try_write(parent / c / "cgroup.kill", "1") for c in children
        ],  # a root-owned child: expected refused (informative)
        "populated_before": _populated(parent),
        "parent_kill": _try_write(parent / "cgroup.kill", "1"),
    }
    for _ in range(100):
        if not _populated(parent):
            break
        time.sleep(0.1)
    result["populated_after"] = _populated(parent)
    (directory / "result.json").write_text(json.dumps(result))
    return 0


# ---------------------------------------------------------------- as P2


def _client() -> Any:
    from agent_core_supervisor.client import SupervisorClient, unix_connector

    key = bytes.fromhex(Path(os.environ["AGENTCORE_E5_P2_DS_KEY"]).read_text().strip())
    socket_path = Path(os.environ["AGENTCORE_E5_DS_SOCKET"])
    import pwd

    ds_uid = pwd.getpwnam("agentcore-ds").pw_uid
    return SupervisorClient(connector=unix_connector(socket_path), key=key, ds_uid=ds_uid)


def _new(kind: type[Any]) -> Any:
    """A fresh ID of ``kind`` (random bits: probes in separate processes never collide)."""
    from agent_core.types.ids import RANDOM_BITS, SiteId

    return kind.compose(SiteId("dev01"), int(time.time() * 1000), secrets.randbits(RANDOM_BITS))


def _registration(container_id: str, deadline_ms: int, **ids: str) -> Any:
    from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
    from agent_core.types.supervisor import Registration

    receipt = ReceiptId(ids["receipt"]) if "receipt" in ids else _new(ReceiptId)
    attempt = AttemptId(ids["attempt"]) if "attempt" in ids else _new(AttemptId)
    return Registration(
        receipt_id=receipt,
        attempt_id=attempt,
        container_id=container_id,
        deadline_ms=deadline_ms,
        grace_ms=0,
        p2_instance=_new(BrokerInstanceId),
    )


def ds_status() -> dict[str, Any]:
    from agent_core_supervisor.client import DsUnavailableError

    try:
        found = _client().status()
    except DsUnavailableError as exc:
        return {"unavailable": str(exc)}
    return {"instance_id": found.instance_id, "health": found.health.value, "active": found.active}


def ds_register_unseen(deadline_ms: int) -> dict[str, Any]:
    """D28: the product's A1 path as P2 runs it -- reserve, register, confirm --
    for a container that never starts (its deadline must survive a restart)."""
    from agent_core.types.ids import ReceiptId

    client = _client()
    receipt = _new(ReceiptId)
    reserved = client.reserve(receipt)
    reg = _registration(secrets.token_hex(32), deadline_ms, receipt=str(receipt))
    registered = client.register(reg)
    view = client.confirm_start(reg.receipt_id)
    return {
        "receipt": str(reg.receipt_id),
        "attempt": str(reg.attempt_id),
        "container": reg.container_id,
        "target": reserved.target,
        "cgroup_parent": reserved.cgroup_parent,
        "reserved_receipt": str(reserved.receipt_id),
        "registered_state": registered.state.value,
        "deadline_ms": reg.deadline_ms,
        "grace_ms": reg.grace_ms,
        "state": view.state.value,
    }


def ds_reserve_new() -> dict[str, Any]:
    """D28: new work (a reservation, the first step of every start) while the
    supervisor may be down; told apart from a failing status call."""
    from agent_core.types.ids import ReceiptId
    from agent_core_supervisor.client import DsUnavailableError
    from agent_core_supervisor.supervisor import DsRefusedError

    try:
        reserved = _client().reserve(_new(ReceiptId))
    except DsUnavailableError as exc:
        return {"refused": "unavailable", "detail": str(exc)}
    except DsRefusedError as exc:
        return {"refused": exc.code.value}
    return {"reserved": reserved.target}


def ds_register_again(receipt: str, attempt: str, container: str) -> dict[str, Any]:
    from agent_core_supervisor.supervisor import DsRefusedError

    try:
        _client().register(_registration(container, 3_600_000, receipt=receipt, attempt=attempt))
    except DsRefusedError as exc:
        return {"refused": exc.code.value}
    return {"refused": None}


def read_proc_cgroup(pid: int) -> tuple[str | None, bool]:
    """D28: a short program may be gone before its /proc entry is read; that is
    recorded as gone (never by itself a natural exit: Docker's state decides)."""
    try:
        return Path(f"/proc/{pid}/cgroup").read_text().strip(), False
    except (FileNotFoundError, ProcessLookupError):
        return None, True


class _Monotonic:
    def monotonic_ms(self) -> int:
        return int(time.monotonic() * 1000)


def p2_broker(
    directory: Path, program: str, deadline_ms: int, grace_ms: int, mode: str
) -> dict[str, Any]:
    """D24: P2's real Broker with the real supervisor (``SupervisorClient``) and
    Docker, the product's A1 path: reserve, create with CgroupParent, register,
    confirm, start, report the pid. ``mode``: ``exit`` (P2 is gone right after
    the start) or ``tick`` (P2 stays and enforces its own deadline)."""
    from agent_core.types.ids import AttemptId, BrokerInstanceId, PermitId, RequestId
    from agent_core.types.ids import ReceiptId as Rid
    from agent_core.types.sandbox import StartRequest
    from agent_core_broker.docker_api import DockerAPI
    from agent_core_broker.docker_backend import DockerProfile, DockerSandbox, program_ref
    from agent_core_broker.record import ExecutionRecord
    from agent_core_broker.server import Broker
    from support import broker_world as bw

    profile = DockerProfile(
        image_digest=os.environ["AGENTCORE_E5_IMAGE_DIGEST"],
        image_id=os.environ["AGENTCORE_E5_IMAGE_ID"],
    )
    staging = directory / "staging"
    staging.mkdir(parents=True, exist_ok=True)
    backend = DockerSandbox(DockerAPI(), profile, staging)
    backend.self_diagnose()
    record = directory / "exec.log"
    if not record.exists():
        ExecutionRecord.create(record, bw.KEY).close()
    broker = Broker.open(
        record_path=record,
        sandbox=backend,
        key=bw.KEY,
        p1_uid=os.getuid(),
        instance_id=_new(BrokerInstanceId),
        clock=_Monotonic(),
        allowed_profiles=frozenset({profile.profile_hash()}),
        supervisor=_client(),  # the real supervisor: no dev diagnostics mode
    )
    start = StartRequest(
        request_id=_new(RequestId),
        attempt_id=_new(AttemptId),
        permit_id=_new(PermitId),
        receipt_id=_new(Rid),
        owner_epoch=1,
        sandbox_profile_hash=profile.profile_hash(),
        program_ref=program_ref(program),
        deadline_ms=deadline_ms,
        grace_ms=grace_ms,
    )
    started = bw.make_client(broker).start(start)
    cid = backend._container(start.receipt_id)
    pid = backend.pid_of(start.receipt_id)
    inspected = backend.api.call("GET", f"/containers/{cid}/json") if cid else {}
    proc_cgroup, gone = (None, False) if pid is None else read_proc_cgroup(pid)
    found: dict[str, Any] = {
        "receipt": str(start.receipt_id),
        "container": cid,
        "pid": pid,
        "status": started.status.value,
        "cgroup_parent": (inspected.get("HostConfig") or {}).get("CgroupParent"),
        "proc_cgroup": proc_cgroup,
        "process_gone_before_read": gone,
        "p2_mode": mode,
        "started_monotonic_s": time.monotonic(),
    }
    if mode == "tick":  # P2 stays and enforces its own deadline (real clock)
        for _ in range(int((deadline_ms + grace_ms) / 100) + 100):
            broker.tick()
            state = (backend.api.call("GET", f"/containers/{cid}/json").get("State")) or {}
            if not state.get("Running"):
                break
            time.sleep(0.1)
        found["p2_record"] = broker.record_latest(start.receipt_id)
    broker.close()
    return found


def main(argv: list[str]) -> int:
    command = argv[0]
    if command == "a1-hold":
        return a1_hold(Path(argv[1]), Path(argv[2]))
    if command == "p2-broker":
        found = p2_broker(Path(argv[1]), argv[2], int(argv[3]), int(argv[4]), argv[5])
    elif command == "ds-status":
        found = ds_status()
    elif command == "ds-register-unseen":
        found = ds_register_unseen(int(argv[1]))
    elif command == "ds-reserve-new":
        found = ds_reserve_new()
    elif command == "ds-register-again":
        found = ds_register_again(argv[1], argv[2], argv[3])
    else:
        print(json.dumps({"error": f"unknown command {command}"}))
        return 2
    print(json.dumps(found))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
