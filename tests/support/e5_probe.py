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
- ``p2-supervised <dir> <deadline_ms>``: run as ``agentcore-p2``: creates the
  fixed ``diag.sleep`` container, registers it with the installed supervisor,
  confirms, starts it and reports the pid, then exits (P2 is gone).
- ``ds-status``: run as ``agentcore-p2``: the supervisor's status, or why it
  cannot be reached.
- ``ds-register-unseen``: run as ``agentcore-p2``: registers and confirms a
  target that never starts (stays watched), prints it.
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


def ds_register_unseen() -> dict[str, Any]:
    client = _client()
    reg = _registration(secrets.token_hex(32), 3_600_000)
    client.register(reg)
    view = client.confirm_start(reg.receipt_id)
    return {
        "receipt": str(reg.receipt_id),
        "attempt": str(reg.attempt_id),
        "container": reg.container_id,
        "state": view.state.value,
    }


def ds_register_again(receipt: str, attempt: str, container: str) -> dict[str, Any]:
    from agent_core_supervisor.supervisor import DsRefusedError

    try:
        _client().register(_registration(container, 3_600_000, receipt=receipt, attempt=attempt))
    except DsRefusedError as exc:
        return {"refused": exc.code.value}
    return {"refused": None}


def p2_supervised(directory: Path, deadline_ms: int) -> dict[str, Any]:
    from agent_core.types.ids import ReceiptId
    from agent_core_broker.docker_api import DockerAPI
    from agent_core_broker.docker_backend import DockerProfile, DockerSandbox, program_ref

    profile = DockerProfile(
        image_digest=os.environ["AGENTCORE_E5_IMAGE_DIGEST"],
        image_id=os.environ["AGENTCORE_E5_IMAGE_ID"],
    )
    staging = directory / "staging"
    staging.mkdir(parents=True, exist_ok=True)
    backend = DockerSandbox(DockerAPI(), profile, staging)
    diagnosis = backend.self_diagnose()
    receipt = _new(ReceiptId)
    cid = backend.create(receipt, program_ref("diag.sleep"), deadline_ms)
    client = _client()
    reg = _registration(cid, deadline_ms, receipt=str(receipt))
    client.register(reg)
    client.confirm_start(receipt)
    backend.start_created(receipt)
    pid = backend.pid_of(receipt)
    view = client.started(receipt, pid) if pid is not None else None
    return {
        "receipt": str(receipt),
        "container": cid,
        "pid": pid,
        "state_after_start": None if view is None else view.state.value,
        "target": None if view is None else view.target,
        "diagnosis": diagnosis.checks,
    }


def main(argv: list[str]) -> int:
    command = argv[0]
    if command == "a1-hold":
        return a1_hold(Path(argv[1]), Path(argv[2]))
    if command == "p2-supervised":
        found = p2_supervised(Path(argv[1]), int(argv[2]))
    elif command == "ds-status":
        found = ds_status()
    elif command == "ds-register-unseen":
        found = ds_register_unseen()
    elif command == "ds-register-again":
        found = ds_register_again(argv[1], argv[2], argv[3])
    else:
        print(json.dumps({"error": f"unknown command {command}"}))
        return 2
    print(json.dumps(found))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
