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
from support import e5_judge as j

pytestmark = pytest.mark.e5
IN_CONTAINER_MARGIN_S = 5.0  # docker_backend.SUPERVISOR_MARGIN_MS
DS_MARGIN_MS = 1_000  # Supervisor(margin_ms=1_000), the service's default
DS_CONFIRM_MS = 2_000  # Supervisor(confirm_ms=2_000): a kill not confirmed by then is UNCONFIRMED
DS_TICK_MS = 1_000  # the service's --tick-s default


def _events(receipt: str) -> list[dict[str, Any]]:
    out = []
    for line in Path(h.env("DS_RECORD")).read_text().splitlines():
        event = json.loads(line).get("event") or {}
        if event.get("receipt_id") == receipt:
            out.append(event)
    return out


def _record_lines() -> list[str]:
    return Path(h.env("DS_RECORD")).read_text().splitlines()


def _p2_gone() -> bool:
    """No process of P2's user is left (P2 exited after the start)."""
    done = subprocess.run(
        ["pgrep", "-u", h.P2], capture_output=True, text=True, timeout=10, check=False
    )
    if done.returncode not in (0, 1):
        raise AssertionError(f"pgrep failed: {done.returncode}")
    return done.returncode == 1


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
    """P-5 items 3, 8, H, A: a program ignoring SIGTERM, nobody but the supervisor.

    D28: after Docker shows the stop, the record is read until it holds the
    confirmation (KILLED after KILL_REQUESTED) or KILL_UNCONFIRMED, for at most
    a bounded wait. That wait is not the deadline condition: the request and
    the confirmation are judged from the record's own times against the
    existing conditions (``e5_judge.judge_independent_stop``)."""
    dw.remove_managed_containers()
    deadline_ms, grace_ms = 3_000, 1_000
    found = _p2("diag.ignore_term", deadline_ms, grace_ms, "exit")  # P2 exits after the start
    state = _wait_stopped(found["container"], 15)
    wait_s = (j.DS_CONFIRM_MS + 3 * j.DS_TICK_MS) / 1000 + 5
    outcome, events = j.wait_for_confirmation(_record_lines, found["receipt"], limit_s=wait_s)
    p2_gone = _p2_gone()
    verdict = j.judge_independent_stop(
        events,
        state,
        deadline_ms=deadline_ms,
        grace_ms=grace_ms,
        wait_outcome=outcome,
        p2_gone=p2_gone,
    )
    _evidence(
        "independent_stop",
        {
            "probe": found,
            "state": state,
            "events": events,
            "wait_for_record_s": wait_s,
            "deadline_check": verdict,
        },
    )
    assert not state["Running"], "the container still runs"
    assert outcome == "confirmed", verdict  # read until confirmed (or the wait ran out)
    assert verdict["same_receipt_registered"], verdict
    assert verdict["request_within_deadline_window"], verdict
    assert verdict["confirmation_within_confirm_ms"], verdict  # confirmed, not only requested
    assert verdict["no_kill_unconfirmed"], verdict
    assert verdict["p2_gone"], verdict
    assert verdict["docker_stopped"], verdict  # SIGKILL (137)
    assert verdict["before_in_container_timeout"], verdict
    assert verdict["docker_matches_supervisor"], verdict
    assert verdict["passed"], verdict
    dw.remove_managed_containers()


def test_supervised_docker_a_natural_exit_is_not_a_stop() -> None:
    """D28: decided by Docker's final state with the supervisor's record and
    P2's mode (``e5_judge.judge_natural_exit``); a missing /proc entry alone
    decides nothing, and an unknown final state is not a pass."""
    dw.remove_managed_containers()
    found = _p2("diag.exit0", 10_000, 1_000, "exit")
    state = _wait_stopped(found["container"], 10)
    time.sleep(2)  # past a supervisor tick: a stop request would be recorded by now
    events = j.receipt_events(_record_lines(), found["receipt"])
    verdict = j.judge_natural_exit(found, state, events)
    _evidence(
        "natural_exit",
        {"probe": found, "state": state, "events": events, "verdict": verdict},
    )
    assert verdict["outcome"] == "natural-exit", verdict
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
    seq_before = _last_seq()
    crashed_at = time.time()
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
            # D25: who ended it; "unconfirmed" when the evidence does not tell
            "stopped_by": _who_stopped_it(found, state, crashed_at, seq_before, deadline_ms),
        },
    )
    assert not state["Running"], "the container outlived its deadline"
    if right_after["container_running"] or after_restart["container_running"]:
        assert "KILL_REQUESTED" in states  # the restarted supervisor stopped it
    final = h.probe_json(h.P2, "ds-status")
    assert final.get("health") in ("OK", "UNCONFIRMED_STOP"), final
    dw.remove_managed_containers()


def _last_seq() -> int:
    lines = Path(h.env("DS_RECORD")).read_text().splitlines()
    return int(json.loads(lines[-1])["seq"]) if lines else -1


def _who_stopped_it(
    found: dict[str, Any],
    state: dict[str, Any],
    crashed_at: float,
    seq_before: int,
    deadline_ms: int,
) -> str:
    """D25: systemd, the in-container timeout or the restarted supervisor, from
    the evidence; "unconfirmed" when it does not tell them apart (never a guess)."""
    if state.get("Running"):
        return "not stopped"
    finished = _seconds(state["FinishedAt"])
    ran = finished - _seconds(state["StartedAt"])
    later = [
        json.loads(line).get("event") or {}
        for line in Path(h.env("DS_RECORD")).read_text().splitlines()
        if int(json.loads(line)["seq"]) > seq_before
    ]
    kill_after_restart = any(
        e.get("receipt_id") == found["receipt"] and e.get("state") == "KILL_REQUESTED"
        for e in later
    )
    if kill_after_restart and finished > crashed_at + 1:
        return "restarted supervisor"
    if not kill_after_restart and crashed_at <= finished <= crashed_at + 2:
        return "systemd (KillMode=control-group at the supervisor's crash)"
    in_container = deadline_ms / 1000 + IN_CONTAINER_MARGIN_S
    if not kill_after_restart and abs(ran - in_container) <= 1.5:
        return "in-container timeout"
    return "unconfirmed"
