"""D30-05 (D31, D32): the supervisor's crash with a running container, as two
separate cases. Prepared as candidates in D31; in the fixed E-5 list since D32
(41 tests, ``tools/e5/expected_e5_tests.txt``), counted in the supervised
Docker verdict (``test_supervised_docker_*``).

A. ``systemctl kill --kill-whom=main --signal=KILL``: the supervisor's MAIN
   process alone exits abnormally; whatever then stops the container is
   systemd's own reaction or the restarted supervisor -- found from evidence.
B. ``systemctl kill --kill-whom=all --signal=KILL``: an explicit request to
   the whole unit (what D29's crash test did); systemd signals every process
   of the unit's cgroup, the container's included.

Each records the container's state, the supervisor's main PID, its start time
and InvocationID, the old and new instance, the parent cgroup (exists, owner,
membership, populated) before and right after, the refusals while it is down,
the record's stop request and confirmation, the journal, and the clocks (the
record's CLOCK_BOOTTIME ms, systemd's and the journal's CLOCK_MONOTONIC,
Docker's UTC times; their offsets measured at the kill), and the unit's stop
settings as systemd reports them (D34: KillSignal=SIGKILL, TimeoutStopSec=2s
with KillMode=control-group). The cause is decided
by ``e5_judge.judge_crash`` (never by the closeness of times alone; unknown
when it cannot be told). The product's deadline conditions are unchanged.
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
from support import e5_signal_trace as signal_trace

pytestmark = pytest.mark.e5
DEADLINE_MS, GRACE_MS = 12_000, 1_000
SHOWN = ("MainPID", "InvocationID", "NRestarts", "ExecMainStartTimestampMonotonic")
# D34 (D33-R01): the stop settings systemd actually uses for the unit
STOP_SETTINGS = (
    "KillMode",
    "KillSignal",
    "TimeoutStopUSec",
    "SendSIGKILL",
    "FinalKillSignal",  # D36
    "RestartUSec",  # D36: E-5's 3 s (the product template has 1 s)
    "WatchdogUSec",  # D36
)
APPROVED_STOP = {
    "KillMode": "control-group",
    "KillSignal": "9",
    "TimeoutStopUSec": "2s",
    "SendSIGKILL": "yes",
    "FinalKillSignal": "9",
    "RestartUSec": "3s",
    "WatchdogUSec": "5s",
}
DOCKER_COMMS = ("runc", "containerd-shim", "containerd-shim-runc-v2", "containerd", "dockerd")


def _tids(pid: int) -> list[int]:
    try:
        return sorted(int(t) for t in os.listdir(f"/proc/{pid}/task"))
    except OSError:
        return []


def _comm(pid: int, tid: int) -> str | None:
    try:
        return Path(f"/proc/{pid}/task/{tid}/comm").read_text().strip()
    except OSError:
        return None


def _proc_cgroup(pid: int) -> str | None:
    try:
        return Path(f"/proc/{pid}/cgroup").read_text().strip()
    except OSError:
        return None


def _cgroup_tids(path: Path) -> list[int]:
    try:
        return sorted(int(t) for t in (path / "cgroup.threads").read_text().split())
    except OSError:
        return []


def _p2(program: str) -> dict[str, Any]:
    directory = h.workdir(f"p2-{time.time_ns()}")
    p2 = pwd.getpwnam(h.P2)
    os.chown(directory, p2.pw_uid, p2.pw_gid)
    return h.probe_json(
        h.P2, "p2-broker", str(directory), program, str(DEADLINE_MS), str(GRACE_MS), "exit"
    )


def _docker_state(cid: str) -> dict[str, Any]:
    api = dw.sandbox(h.workdir("check"), diagnose=False).api
    state: dict[str, Any] = api.call("GET", f"/containers/{cid}/json")["State"]
    return state


def _record_lines() -> list[str]:
    return Path(h.env("DS_RECORD")).read_text().splitlines()


def _parent(receipt: str) -> Path:
    unit_cg = h.systemctl_show(h.env("DS_UNIT"), "ControlGroup")["ControlGroup"]
    return Path(f"/sys/fs/cgroup{unit_cg}/sandboxes/{parent_name(receipt)}")


def _cgroup(parent: Path, pid: int | None) -> dict[str, Any]:
    exists = parent.is_dir()
    events = (parent / "cgroup.events").read_text() if exists else ""
    try:
        member = None if pid is None else Path(f"/proc/{pid}/cgroup").read_text().strip()
    except FileNotFoundError:
        member = None
    return {
        "exists": exists,
        "owner_uid": parent.stat().st_uid if exists else None,
        "populated": "populated 1" in events if exists else None,
        "container_process_cgroup": member,
    }


def _clocks() -> dict[str, int]:
    return {
        "monotonic_ns": time.clock_gettime_ns(time.CLOCK_MONOTONIC),
        "boottime_ns": time.clock_gettime_ns(time.CLOCK_BOOTTIME),
        "realtime_ns": time.time_ns(),
    }


def _utc_ms(text: str) -> float:
    return datetime.fromisoformat(text[:26].rstrip("Z") + "+00:00").timestamp() * 1000


def _crash(mode: str) -> dict[str, Any]:
    """The case, with the observation always removed (even on a failure)."""
    tracers: list[signal_trace.SignalTrace] = []
    try:
        return _crash_case(mode, tracers)
    finally:
        signal_trace.finish_all(tracers)  # D37: an instance left behind is an error


def _crash_case(mode: str, tracers: list[signal_trace.SignalTrace]) -> dict[str, Any]:
    dw.remove_managed_containers()
    unit = h.env("DS_UNIT")
    found = _p2("diag.ignore_term")  # runs until stopped; P2 is gone after the start
    receipt, cid, pid = found["receipt"], found["container"], found["pid"]
    parent = _parent(receipt)
    before = h.probe_json(h.P2, "ds-status")
    stop_settings = h.systemctl_show(unit, *STOP_SETTINGS)
    shown_before = h.systemctl_show(unit, *SHOWN)
    seq_before = max(json.loads(line)["seq"] for line in _record_lines())
    registered = next(
        e for e in j.receipt_events(_record_lines(), receipt) if e.get("kind") == "register"
    )
    deadline_before = registered["deadline_boot_ms"]  # D33: read before the kill
    cgroup_before = _cgroup(parent, pid)
    docker_before = _docker_state(cid)
    running_before = bool(docker_before.get("Running"))
    # D36 (D35-R01): who sends the SIGKILL, from the kernel's signal tracepoint
    # (a dedicated, filtered, short-lived tracefs instance; removed below)
    old_main = int(shown_before["MainPID"])
    # D37: the init's own threads, each a traced target
    init_tids = _tids(pid)
    init_threads: list[dict[str, Any]] = [{"tid": t, "comm": _comm(pid, t)} for t in init_tids]
    trace_ids: dict[str, Any] = {
        "receipt": receipt,  # D37: bound to the Receipt, container and PID judged
        "container_id": cid,
        "container_pid": pid,
        "container_comm": Path(f"/proc/{pid}/comm").read_text().strip(),
        "container_starttime": signal_trace.proc_starttime(pid),
        "container_init_threads": init_threads,
        "systemd_tids": [1],
        "old_ds_main": old_main,
        "old_ds_tids": _tids(old_main),
        "container_tids": _cgroup_tids(Path(f"/sys/fs/cgroup{found['cgroup_parent']}/{cid}")),
        "docker_comms": list(DOCKER_COMMS),
        "clk_tck": os.sysconf("SC_CLK_TCK"),
    }
    tracer: signal_trace.SignalTrace | None = signal_trace.SignalTrace()
    trace: dict[str, Any] | None
    try:
        assert tracer is not None
        tracer.start(
            signal_targets=[*init_tids, old_main],
            process=pid,
            watched=[*init_tids, *trace_ids["old_ds_tids"]],
        )
        tracers.append(tracer)
        trace = None  # read after the stop
    except signal_trace.TraceUnavailableError as exc:
        tracer, trace = None, exc.record()  # D37: a failed start keeps its cleanup
    trace_ids["starttime_at_start"] = signal_trace.proc_starttime(pid)
    trace_ids["container_cgroup"] = _proc_cgroup(pid)
    clocks = _clocks()
    trace_ids["crash_mono_ns"] = clocks["monotonic_ns"]
    trace_ids["boot_minus_mono_ns"] = clocks["boottime_ns"] - clocks["monotonic_ns"]
    whom = "--kill-whom=main" if mode == "main" else "--kill-whom=all"
    subprocess.run(["systemctl", "kill", whom, "--signal=KILL", unit], check=True)
    down_status = h.probe_json(h.P2, "ds-status")
    down_new_work = h.probe_json(h.P2, "ds-reserve-new")
    time.sleep(0.5)
    right_after = {
        "container_running": bool(_docker_state(cid).get("Running")),
        "cgroup": _cgroup(parent, pid),
    }
    after: dict[str, Any] = {}
    for _ in range(100):
        after = h.probe_json(h.P2, "ds-status")
        if "instance_id" in after:
            break
        time.sleep(0.2)
    shown_after = h.systemctl_show(unit, *SHOWN)
    limit = (DEADLINE_MS + GRACE_MS + j.DS_MARGIN_MS + 3 * j.DS_TICK_MS + j.DS_CONFIRM_MS) / 1000
    end = time.monotonic() + limit + 5
    state = _docker_state(cid)
    while state.get("Running") and time.monotonic() < end:
        time.sleep(0.2)
        state = _docker_state(cid)
    cgroup_after = _cgroup(parent, pid)  # D33: the cgroup's state after the stop
    # D33: wait (bounded) past the deadline window, so the NEW instance's own
    # closure at the original deadline is in the record (not only "no new
    # registration"); a wait for the record, not the deadline condition.
    window_end_ms = deadline_before + 3 * j.DS_TICK_MS + j.DS_CONFIRM_MS + 1_000
    while time.clock_gettime_ns(time.CLOCK_BOOTTIME) / 1e6 < window_end_ms:
        time.sleep(0.5)
    events = j.receipt_events(_record_lines(), receipt)
    trace_ids["new_ds_main"] = int(shown_after["MainPID"])
    trace_ids["new_ds_threads"] = signal_trace.thread_starttimes(trace_ids["new_ds_main"])
    if tracer is not None:
        trace = tracer.finish()
    journal = subprocess.run(
        [
            "journalctl",
            "-u",
            unit,
            "--no-hostname",
            "--no-pager",
            "-o",
            "short-monotonic",
            f"--since=@{clocks['realtime_ns'] / 1e9 - 1:.0f}",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout.splitlines()
    boot_minus_mono_ms = (clocks["boottime_ns"] - clocks["monotonic_ns"]) / 1e6
    boot_minus_real_ms = (clocks["boottime_ns"] - clocks["realtime_ns"]) / 1e6
    start_us = int(shown_after.get("ExecMainStartTimestampMonotonic") or 0)
    finished = state.get("FinishedAt") if not state.get("Running") else None
    facts = {
        "mode": mode,
        "journal": journal,
        "old_main_pid": int(shown_before["MainPID"]),
        "container_pid": pid,
        "probe": found,
        "running_before": running_before,
        "docker_before": {"Running": docker_before.get("Running"), "Pid": docker_before.get("Pid")},
        "cgroup_before": cgroup_before,
        "cgroup_after": cgroup_after,
        "ds_uid": pwd.getpwnam(h.DS).pw_uid,
        "events": events,
        "seq_before_kill": seq_before,
        "deadline_before_ms": deadline_before,
        "new_instance_start_boot_ms": start_us / 1000 + boot_minus_mono_ms if start_us else None,
        "docker": state,
        "finished_boot_ms": None if not finished else _utc_ms(finished) + boot_minus_real_ms,
        "down_status": down_status,
        "down_new_work": down_new_work,
        "signal_trace": trace,
        "trace_ids": trace_ids,
        "before": before,
        "after": after,
        "shown_before": shown_before,
        "shown_after": shown_after,
    }
    verdict = {**j.judge_crash(facts), "unit_stop_settings": stop_settings}
    evidence = {
        **{k: v for k, v in facts.items() if k not in ("journal", "signal_trace")},
        "signal_trace": signal_trace.public(trace),  # parsed events of the traced PIDs only
        # D39-R01: the counts and CPU numbers the completeness is judged on
        # (recomputable with e5_signal_trace.judge_completeness)
        "trace_completeness": signal_trace.completeness_public(trace),
        "right_after": right_after,
        "clocks_at_kill": clocks,
        "clock_note": "record: CLOCK_BOOTTIME ms; systemd start and journal: CLOCK_MONOTONIC; "
        "Docker: UTC; converted by the offsets measured at the kill",
        "journal_unit_lines": [line for line in journal if unit.split(".")[0] in line],
        "verdict": verdict,
    }
    name = "supervisor_crash_main" if mode == "main" else "supervisor_crash_unit"
    (h.workdir("evidence") / f"{name}.json").write_text(json.dumps(evidence, indent=2, default=str))
    dw.remove_managed_containers()
    return verdict


def test_supervised_docker_the_main_process_alone_crashes_with_a_running_container() -> None:
    """D33: every check of ``e5_judge.CRASH_CHECKS["main"]`` must hold."""
    verdict = _crash("main")
    assert verdict["unit_stop_settings"] == APPROVED_STOP, verdict  # D34: as approved, in effect
    assert verdict["kill_was_main_only"], verdict
    assert verdict["cause"] != "unknown", verdict  # the cause is shown by evidence
    assert verdict["failed_checks"] == [], verdict
    assert verdict["passed"], verdict


def test_supervised_docker_an_explicit_kill_of_the_whole_unit_with_a_running_container() -> None:
    """D33: every check of ``e5_judge.CRASH_CHECKS["unit"]`` must hold."""
    verdict = _crash("unit")
    assert verdict["unit_stop_settings"] == APPROVED_STOP, verdict  # D34: as approved, in effect
    assert verdict["kill_was_unit_wide"], verdict
    assert verdict["cause"] == "explicit unit-wide kill request", verdict
    assert verdict["failed_checks"] == [], verdict
    assert verdict["passed"], verdict
