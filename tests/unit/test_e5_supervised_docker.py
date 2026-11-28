"""E-5 (D24): the product's A1 path with the real Deadline Supervisor and real
containers (``e5``; never run in the development environment).

P2 here is the real Broker run as ``agentcore-p2`` by ``e5_probe.py
p2-broker`` with the real supervisor client (no dev diagnostics mode): it
reserves the parent, creates the container with ``HostConfig.CgroupParent``,
registers, confirms, starts and reports the pid. The root test reads the
kernel's and Docker's view and the supervisor's record (its events only).

Four ways a container ends are told apart (D24): a natural exit, the
in-container timeout, P2's own deadline, and the supervisor's independent
stop. The independent stop passes only with the supervisor's own evidence: its
record holds KILL_REQUESTED (``kill_at_ms``) and then KILLED (``closed_at_ms``)
for that Receipt, the stop came before the in-container timeout could, and P2
was gone. A container that is merely stopped at the end is not enough.

P-5 items 3, 8, H and A (``DEADLINE_SUPERVISOR_DESIGN.md`` 13.3) are the
independent stop of a program that ignores SIGTERM with P1 and P2 gone.
"""

from __future__ import annotations

import json
import os
import pwd
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.supervisor import parent_name
from support import docker_world as dw
from support import e5_host as h

pytestmark = pytest.mark.e5
IN_CONTAINER_MARGIN_S = 5.0  # docker_backend.SUPERVISOR_MARGIN_MS
DS_MARGIN_MS = 1_000  # Supervisor(margin_ms=1_000), the service's default


def _events(receipt: str) -> list[dict[str, Any]]:
    out = []
    for line in Path(h.env("DS_RECORD")).read_text().splitlines():
        event = json.loads(line).get("event") or {}
        if event.get("receipt_id") == receipt:
            out.append(event)
    return out


def _states(receipt: str) -> list[str]:
    return [e["state"] for e in _events(receipt) if e.get("kind") == "state"]


def _p2(program: str, deadline_ms: int, grace_ms: int, mode: str) -> dict[str, Any]:
    directory = h.workdir(f"p2-{time.time_ns()}")
    p2 = pwd.getpwnam(h.P2)
    os.chown(directory, p2.pw_uid, p2.pw_gid)
    return h.probe_json(
        h.P2, "p2-broker", str(directory), program, str(deadline_ms), str(grace_ms), mode
    )


def _docker_state(cid: str) -> dict[str, Any]:
    api = dw.sandbox(h.workdir("check"), diagnose=False).api
    state: dict[str, Any] = api.call("GET", f"/containers/{cid}/json")["State"]
    return state


def _seconds(text: str) -> float:
    return datetime.fromisoformat(text[:26].rstrip("Z") + "+00:00").timestamp()


def _wait_stopped(cid: str, limit_s: float) -> dict[str, Any]:
    end = time.monotonic() + limit_s
    state = _docker_state(cid)
    while state.get("Running") and time.monotonic() < end:
        time.sleep(0.2)
        state = _docker_state(cid)
    return state


def _evidence(name: str, data: dict[str, Any]) -> None:
    (h.workdir("evidence") / f"{name}.json").write_text(json.dumps(data, indent=2, default=str))


def _unit_cgroup() -> str:
    return h.systemctl_show(h.env("DS_UNIT"), "ControlGroup")["ControlGroup"]


def test_supervised_docker_the_container_runs_under_its_reserved_parent() -> None:
    dw.remove_managed_containers()
    found = _p2("diag.sleep", 30_000, 1_000, "exit")
    parent = f"{_unit_cgroup()}/sandboxes/{parent_name(found['receipt'])}"
    try:
        assert found["status"] == "STARTED"
        assert found["cgroup_parent"] == parent
        assert found["proc_cgroup"] == f"0::{parent}/{found['container']}"
        directory = Path("/sys/fs/cgroup" + parent)
        assert directory.stat().st_uid == pwd.getpwnam(h.DS).pw_uid  # the supervisor's own
        child = directory / found["container"]
        assert child.stat().st_uid != pwd.getpwnam(h.DS).pw_uid  # Docker's (root's)
        assert "ATTACHED" in _states(found["receipt"])
        _evidence("placement", {**found, "parent_dir": str(directory)})
    finally:
        dw.remove_managed_containers()


def test_supervised_docker_the_supervisor_stops_it_alone_p1_and_p2_gone() -> None:
    """P-5 items 3, 8, H, A: a program ignoring SIGTERM, nobody but the supervisor."""
    dw.remove_managed_containers()
    deadline_ms, grace_ms = 3_000, 1_000
    found = _p2("diag.ignore_term", deadline_ms, grace_ms, "exit")  # P2 exits after the start
    state = _wait_stopped(found["container"], 15)
    events = _events(found["receipt"])
    states = _states(found["receipt"])
    _evidence("independent_stop", {"probe": found, "state": state, "events": events})
    assert not state["Running"], "the container still runs"
    assert "KILL_REQUESTED" in states, states  # the supervisor's own request
    assert states.index("KILLED") > states.index("KILL_REQUESTED")  # then its confirmation
    register = next(e for e in events if e["kind"] == "register")
    requested = next(e for e in events if e.get("state") == "KILL_REQUESTED")
    killed = next(e for e in events if e.get("state") == "KILLED")
    due = deadline_ms + grace_ms + DS_MARGIN_MS
    assert due <= requested["kill_at_ms"] - register["at_boot_ms"] <= due + 3_000
    assert killed["closed_at_ms"] >= requested["kill_at_ms"]
    ran = _seconds(state["FinishedAt"]) - _seconds(state["StartedAt"])
    assert ran < deadline_ms / 1000 + IN_CONTAINER_MARGIN_S  # before the in-container timeout
    assert state["ExitCode"] == 137  # SIGKILL
    dw.remove_managed_containers()


def test_supervised_docker_a_natural_exit_is_not_a_stop() -> None:
    dw.remove_managed_containers()
    found = _p2("diag.exit0", 10_000, 1_000, "exit")
    state = _wait_stopped(found["container"], 10)
    time.sleep(2)
    _evidence("natural_exit", {"probe": found, "state": state, "states": _states(found["receipt"])})
    assert state["ExitCode"] == 0
    assert "KILL_REQUESTED" not in _states(found["receipt"])
    dw.remove_managed_containers()


def test_supervised_docker_the_in_container_timeout_is_told_apart() -> None:
    dw.remove_managed_containers()
    deadline_ms, grace_ms = 2_000, 30_000  # the supervisor's stop would come after 33 s
    found = _p2("diag.ignore_term", deadline_ms, grace_ms, "exit")
    state = _wait_stopped(found["container"], 15)
    _evidence("in_container_timeout", {"probe": found, "state": state})
    ran = _seconds(state["FinishedAt"]) - _seconds(state["StartedAt"])
    assert not state["Running"]
    assert deadline_ms / 1000 + IN_CONTAINER_MARGIN_S - 1 <= ran <= deadline_ms / 1000 + 9
    assert "KILL_REQUESTED" not in _states(found["receipt"])  # not the supervisor
    dw.remove_managed_containers()


def test_supervised_docker_p2_stops_it_at_its_own_deadline_when_alive() -> None:
    dw.remove_managed_containers()
    deadline_ms, grace_ms = 3_000, 1_000
    found = _p2("diag.ignore_term", deadline_ms, grace_ms, "tick")  # P2 stays and ticks
    state = _docker_state(found["container"])
    _evidence("p2_stop", {"probe": found, "state": state, "states": _states(found["receipt"])})
    assert not state["Running"]
    assert (found.get("p2_record") or {}).get("state") == "STOPPED"  # P2's own record
    assert "KILL_REQUESTED" not in _states(found["receipt"])  # P2 came first
    dw.remove_managed_containers()


def test_supervised_docker_a_supervisor_crash_never_leaves_it_unsupervised() -> None:
    """What systemd does at the supervisor's SIGKILL is recorded; either way the
    container must not outlive its deadline and the supervisor must come back
    healthy (or refuse new work if it cannot enforce)."""
    dw.remove_managed_containers()
    deadline_ms, grace_ms = 12_000, 1_000
    found = _p2("diag.ignore_term", deadline_ms, grace_ms, "exit")
    parent = Path(f"/sys/fs/cgroup{_unit_cgroup()}/sandboxes/{parent_name(found['receipt'])}")
    unit = h.env("DS_UNIT")
    subprocess.run(["systemctl", "kill", "--signal=KILL", unit], check=True)
    time.sleep(1)
    right_after = {
        "container_running": bool(_docker_state(found["container"]).get("Running")),
        "parent_exists": parent.exists(),
    }
    status: dict[str, Any] = {}
    for _ in range(100):
        status = h.probe_json(h.P2, "ds-status")
        if status.get("health"):
            break
        time.sleep(0.2)
    after_restart = {
        "container_running": bool(_docker_state(found["container"]).get("Running")),
        "parent_exists": parent.exists(),
        "parent_owner": parent.stat().st_uid if parent.exists() else None,
        "status": status,
    }
    state = _wait_stopped(found["container"], (deadline_ms + grace_ms) / 1000 + 8)
    states = _states(found["receipt"])
    _evidence(
        "supervisor_crash",
        {
            "probe": found,
            "right_after": right_after,
            "after_restart": after_restart,
            "final_state": state,
            "states": states,
        },
    )
    assert not state["Running"], "the container outlived its deadline"
    if right_after["container_running"] or after_restart["container_running"]:
        assert "KILL_REQUESTED" in states  # the restarted supervisor stopped it
    final = h.probe_json(h.P2, "ds-status")
    assert final.get("health") in ("OK", "UNCONFIRMED_STOP"), final
    dw.remove_managed_containers()
