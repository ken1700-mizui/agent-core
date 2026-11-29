"""D36 (D35-R01): the sender of the SIGKILL that ended the container, from the
kernel's ``signal_generate`` tracepoint, as ADDITIONAL evidence for the D33
crash judgement (``e5_judge.judge_crash``; the 14 conditions are unchanged).

Run 46272039292 (D35): case A's container stopped about 3 ms after the main
process, but systemd journals no line for its first kill, so the cause was
unknown and the case failed. That stays a failure on its own record (test 13);
only a usable observation naming the sender can make the cause known.

The trace here is synthetic text in the tracepoint's own format; the tracer's
file handling runs against a fake tracefs directory (nothing of the host's
tracing is touched). Whether a GitHub-hosted runner allows the observation is
checked only there (not here).
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from support import e5_judge as j
from support import e5_signal_trace as st
from support import e5_trace_samples as ts

CPID, MAIN, NEW_DS_THREAD = 7211, 7152, 7268
PARENT = "/system.slice/agentcore-deadline-supervisor.service/sandboxes/r-bd32"
CID = "5" * 64
# D37: the identities the test measures, bound to the Receipt, container and
# PID judged; the new instance's threads with their start (100 ticks/s, the
# record's CLOCK_BOOTTIME equal to the trace's CLOCK_MONOTONIC here)
IDS: dict[str, Any] = {
    "receipt": "rcp_d35",
    "container_id": CID,
    "container_cgroup": f"0::{PARENT}/{CID}",
    "container_pid": CPID,
    "container_comm": "docker-init",
    "container_starttime": 13_300,
    "starttime_at_start": 13_300,
    "container_init_threads": [{"tid": CPID, "comm": "docker-init"}],
    "systemd_tids": [1],
    "old_ds_main": MAIN,
    "old_ds_tids": [MAIN, 7153],
    "new_ds_main": 7267,
    "new_ds_threads": [
        {"tid": 7267, "start_ticks": 13_656},
        {"tid": NEW_DS_THREAD, "start_ticks": 13_657},
    ],
    "container_tids": [CPID, 7220, 7221],
    "docker_comms": ["runc", "containerd-shim-runc-v2", "dockerd"],
    "clk_tck": 100,
    "boot_minus_mono_ns": 0,
    "crash_mono_ns": 133_468_000_000,
}
HEADER = "# tracer: nop\n#\n# entries-in-buffer/entries-written: {n}/{w}   #P:2\n#\n"


def _stats(entries: int, **loss: int) -> str:
    """One CPU's ``stats`` file as tracing_stats_read writes it."""
    counters = {"overrun": 0, "commit overrun": 0, "dropped events": 0, "read events": 0}
    counters.update({k.replace("_", " "): v for k, v in loss.items()})
    return (
        f"entries: {entries}\noverrun: {counters['overrun']}\n"
        f"commit overrun: {counters['commit overrun']}\nbytes: 0\n"
        "oldest event ts:   133.000000\nnow ts:   150.000000\n"
        f"dropped events: {counters['dropped events']}\nread events: {counters['read events']}\n"
    )


def _sig(
    sender: str,
    tid: int,
    pid: int,
    *,
    sig: int = 9,
    code: int = 0,
    comm: str = "docker-init",
    ts: float = 133.4715,
    res: int = 0,
) -> str:
    return (
        f"       {sender}-{tid}       [001] d..2.   {ts:.6f}: signal_generate: sig={sig} "
        f"errno=0 code={code} comm={comm} pid={pid} grp=1 res={res}"
    )


def _exit(ts: float = 133.4720, pid: int = CPID, comm: str = "docker-init") -> str:
    return (
        f"   {comm}-{pid}    [000] .....   {ts:.6f}: sched_process_exit: "
        f"comm={comm} pid={pid} prio=120"
    )


MAIN_KILL = _sig("systemd", 1, MAIN, comm="python", ts=133.4686)
MAIN_EXIT = _exit(133.4700, MAIN, "python")  # the old main process ends first


def _trace(*lines: str, written: int | None = None, **loss: int) -> dict[str, Any]:
    """A complete record (header, both online CPUs' statistics) unless told."""
    n = len(lines)
    text = HEADER.format(n=n, w=n if written is None else written) + "\n".join(lines) + "\n"
    found = st.parse(text, ts.stats_for(lines, **loss), ts.CPUS)  # D39-R01: numbered
    found["cleaned_up"] = True
    return found


SYSTEMD_KILL = _trace(MAIN_KILL, MAIN_EXIT, _sig("systemd", 1, CPID), _exit())

# ---------------------------------------------------------------- the D35 case A, as facts

D35_JOURNAL = [
    "[  133.468597] systemd[1]: agentcore-deadline-supervisor.service: Sent signal SIGKILL to "
    "main process 7152 (python) on client request.",
    "[  133.471394] systemd[1]: agentcore-deadline-supervisor.service: Main process exited, "
    "code=killed, status=9/KILL",
    "[  133.473823] systemd[1]: agentcore-deadline-supervisor.service: Failed with result "
    "'signal'.",
    "[  136.562995] systemd[1]: agentcore-deadline-supervisor.service: Scheduled restart job, "
    "restart counter is at 3.",
]
CLIENT_KILL_CONTAINER = (
    "[  133.468700] systemd[1]: agentcore-deadline-supervisor.service: Sending signal SIGKILL to "
    f"process {CPID} (docker-init) on client request."
)
REGISTER = {
    "_seq": 33,
    "kind": "register",
    "receipt_id": "rcp_d35",
    "container_id": CID,
    "target": "r-bd32",
    "at_boot_ms": 133_114,
    "deadline_boot_ms": 147_114,
}
CLOSED = {"_seq": 38, "kind": "state", "state": "EXPIRED_UNSEEN", "closed_at_ms": 147_794}


def _facts(**override: Any) -> dict[str, Any]:
    """Run 46272039292's case A (the values of its checked evidence)."""
    facts: dict[str, Any] = {
        "mode": "main",
        "journal": D35_JOURNAL,
        "old_main_pid": MAIN,
        "container_pid": CPID,
        "probe": {"receipt": "rcp_d35", "container": CID, "pid": CPID, "cgroup_parent": PARENT},
        "running_before": True,
        "docker_before": {"Running": True, "Pid": CPID},
        "cgroup_before": {
            "exists": True,
            "owner_uid": 995,
            "populated": True,
            "container_process_cgroup": f"0::{PARENT}/{CID}",
        },
        "cgroup_after": {"exists": False, "owner_uid": None, "populated": None},
        "ds_uid": 995,
        "events": [REGISTER, {"_seq": 35, "kind": "state", "state": "ATTACHED"}, CLOSED],
        "seq_before_kill": 35,
        "deadline_before_ms": 147_114,
        "new_instance_start_boot_ms": 136_567,
        "docker": {"Running": False, "ExitCode": 137, "OOMKilled": False},
        "finished_boot_ms": 133_474,
        "down_status": {"unavailable": "FileNotFoundError"},
        "down_new_work": {"refused": "unavailable"},
        "before": {"instance_id": "ds-7152", "health": "OK"},
        "after": {"instance_id": "ds-7267", "health": "OK"},
        "shown_before": {"MainPID": "7152", "InvocationID": "a", "NRestarts": "2"},
        "shown_after": {"MainPID": "7267", "InvocationID": "b", "NRestarts": "3"},
        "trace_ids": IDS,
    }
    facts.update(override)
    return facts


# ---------------------------------------------------------------- 1, 2, 3


def test_1_a_systemd_sigkill_to_the_container_is_shown_and_case_a_passes() -> None:
    sender = st.sender_of(SYSTEMD_KILL, IDS)
    assert (sender["status"], sender["kind"]) == ("ok", "systemd")
    verdict = j.judge_crash(_facts(signal_trace=SYSTEMD_KILL))
    assert verdict["cause"] == "systemd control-group kill"
    assert verdict["failed_checks"] == []
    assert verdict["passed"] is True


def test_2_a_stop_by_the_supervisor_is_shown() -> None:
    trace = _trace(MAIN_KILL, _sig("python3", NEW_DS_THREAD, CPID, ts=147.9), _exit(148.0))
    assert st.sender_of(trace, IDS)["kind"] == "new-supervisor"
    events = [
        REGISTER,
        {"_seq": 35, "kind": "state", "state": "ATTACHED"},
        {"_seq": 38, "kind": "state", "state": "KILL_REQUESTED", "kill_at_ms": 147_900},
        {"_seq": 39, "kind": "state", "state": "KILLED", "closed_at_ms": 148_900},
    ]
    verdict = j.judge_crash(_facts(signal_trace=trace, events=events, finished_boot_ms=148_000))
    assert verdict["cause"] == "restarted supervisor"
    assert verdict["passed"] is True
    old = _trace(_sig("python3", 7153, CPID, ts=133.0), _exit(133.1))
    assert st.sender_of(old, IDS)["kind"] == "old-supervisor"
    assert j.judge_crash(_facts(signal_trace=old))["cause"] == "unknown"  # not an accepted cause


def test_3_an_explicit_unit_wide_request_is_told_apart() -> None:
    journal = [D35_JOURNAL[0], CLIENT_KILL_CONTAINER, *D35_JOURNAL[1:]]
    unit = j.judge_crash(_facts(mode="unit", journal=journal, signal_trace=SYSTEMD_KILL))
    assert unit["cause"] == "explicit unit-wide kill request"
    assert unit["passed"] is True
    as_main = j.judge_crash(_facts(journal=journal, signal_trace=SYSTEMD_KILL))
    assert as_main["kill_was_main_only"] is False
    assert as_main["passed"] is False  # a unit-wide request is never case A


# ---------------------------------------------------------------- 4 to 12


@pytest.mark.parametrize(
    ("sender", "tid", "kind"),
    [("runc", 999, "docker"), ("timeout", 7220, "in-container"), ("bash", 4242, "other")],
)
def test_4_another_sender_is_recorded_and_never_an_accepted_cause(
    sender: str, tid: int, kind: str
) -> None:
    trace = _trace(MAIN_KILL, _sig(sender, tid, CPID), _exit())
    assert st.sender_of(trace, IDS)["kind"] == kind
    verdict = j.judge_crash(_facts(signal_trace=trace))
    assert verdict["cause"] == "unknown"
    assert verdict["passed"] is False


def test_5_a_kill_of_another_pid_is_not_the_containers() -> None:
    trace = _trace(MAIN_KILL, _sig("systemd", 1, 9999, comm="sleep"), _exit())
    assert st.sender_of(trace, IDS)["status"] == "unusable"
    assert j.judge_crash(_facts(signal_trace=trace))["passed"] is False


def test_6_a_reused_pid_is_never_trusted() -> None:
    reuse = (
        f"   runc-555    [001] .....   133.4700: task_newtask: pid={CPID} comm=x "
        "clone_flags=0 oom_score_adj=0"
    )
    trace = _trace(MAIN_KILL, reuse, _sig("systemd", 1, CPID), _exit())
    assert st.sender_of(trace, IDS)["reason"] == "the PID was reused"
    other_start = {**IDS, "starttime_at_start": 99}
    assert st.sender_of(SYSTEMD_KILL, other_start)["status"] == "unusable"
    assert j.judge_crash(_facts(signal_trace=trace))["passed"] is False


def test_7_a_receipt_cgroup_or_target_mismatch_fails() -> None:
    other_target = _trace(MAIN_KILL, _sig("systemd", 1, CPID, comm="sleep"), _exit())
    assert st.sender_of(other_target, IDS)["status"] == "unusable"
    wrong_receipt = _facts(
        signal_trace=SYSTEMD_KILL,
        probe={"receipt": "rcp_other", "container": CID, "pid": CPID, "cgroup_parent": PARENT},
    )
    assert j.judge_crash(wrong_receipt)["passed"] is False
    wrong_cgroup = _facts(
        signal_trace=SYSTEMD_KILL,
        cgroup_before={
            "exists": True,
            "owner_uid": 995,
            "populated": True,
            "container_process_cgroup": f"0::/elsewhere/{CID}",
        },
    )
    assert j.judge_crash(wrong_cgroup)["passed"] is False


@pytest.mark.parametrize(
    "trace",
    [
        _trace(MAIN_KILL, _sig("systemd", 1, CPID)),  # the exit is missing
        {"available": True, "read": False, "error": "OSError", "cleaned_up": True},
        {"available": True, "read": True, "parsed": False, "events": [], "lost": None},
    ],
)
def test_8_a_missing_or_unread_record_is_unusable(trace: dict[str, Any]) -> None:
    assert st.sender_of(trace, IDS)["status"] == "unusable"
    verdict = j.judge_crash(_facts(signal_trace=trace))
    assert verdict["cause"] == "unknown"
    assert verdict["passed"] is False


def test_9_an_unavailable_observation_leaves_case_a_unknown() -> None:
    trace = {"available": False, "reason": "no tracefs instances directory"}
    assert st.sender_of(trace, IDS)["status"] == "unavailable"
    verdict = j.judge_crash(_facts(signal_trace=trace))
    assert verdict["cause"] == "unknown"
    assert verdict["passed"] is False


@pytest.mark.parametrize(
    "trace",
    [
        _trace(MAIN_KILL, _sig("systemd", 1, CPID), _exit(), written=5),  # 3 of 5 kept
        _trace(MAIN_KILL, _sig("systemd", 1, CPID), _exit(), overrun=2),
        _trace(MAIN_KILL, _sig("systemd", 1, CPID), _exit(), dropped_events=1),
    ],
)
def test_10_lost_events_make_it_unusable(trace: dict[str, Any]) -> None:
    assert trace["lost"] > 0
    assert st.sender_of(trace, IDS)["reason"] == "events were lost"
    assert j.judge_crash(_facts(signal_trace=trace))["passed"] is False


def test_11_conflicting_evidence_is_unknown() -> None:
    two = _trace(
        MAIN_KILL,
        _sig("systemd", 1, CPID),
        _sig("python3", NEW_DS_THREAD, CPID, ts=133.4716, res=2),
        _exit(),
    )
    assert st.sender_of(two, IDS)["reason"] == "conflicting senders"
    assert j.judge_crash(_facts(signal_trace=two))["passed"] is False
    # the trace names systemd, the record a stop by the new instance
    events = [
        REGISTER,
        {"_seq": 35, "kind": "state", "state": "ATTACHED"},
        {"_seq": 38, "kind": "state", "state": "KILL_REQUESTED", "kill_at_ms": 147_900},
        {"_seq": 39, "kind": "state", "state": "KILLED", "closed_at_ms": 148_900},
    ]
    disagree = j.judge_crash(_facts(signal_trace=SYSTEMD_KILL, events=events))
    assert len(set(disagree["signatures"])) == 2
    assert disagree["cause"] == "unknown"
    kernel = _trace(MAIN_KILL, _sig("kworker/0:1", 77, CPID, code=128), _exit())
    assert st.sender_of(kernel, IDS)["reason"] == "a kernel-generated signal"


def test_12_closeness_of_times_alone_is_never_a_cause() -> None:
    """An exit right after the crash, exit code 137 and a vanished cgroup, but
    no SIGKILL to the container in the trace: unknown."""
    trace = _trace(MAIN_KILL, _exit(133.4720))
    assert st.sender_of(trace, IDS)["reason"] == "no SIGKILL to it was seen"
    verdict = j.judge_crash(_facts(signal_trace=trace))
    assert verdict["cause"] == "unknown"
    assert verdict["passed"] is False


def test_13_the_d35_record_alone_still_fails() -> None:
    """Run 46272039292's case A without any signal observation: as judged then."""
    verdict = j.judge_crash(_facts())  # no signal_trace at all
    assert verdict["cause"] == "unknown"
    assert set(verdict["failed_checks"]) == {"cause_known", "exit_code_matches_the_cause"}
    assert verdict["passed"] is False


# ---------------------------------------------------------------- the tracer's files


class FakeTrace(st.SignalTrace):
    """A tracefs instance emulated in a directory: what the kernel would create."""

    trace_text = (
        HEADER.format(n=3, w=3) + "\n".join([MAIN_KILL, _sig("systemd", 1, CPID), _exit()]) + "\n"
    )
    fail_remove = False

    def __init__(self, root: Path) -> None:
        super().__init__(root, ts.write_cpu_files(root.parent / "cpu"))

    def _create_instance(self) -> None:
        self.dir.mkdir()
        for event in st.EVENTS:
            (self.dir / "events" / event).mkdir(parents=True)
        lines = self.trace_text.splitlines()
        for cpu, entries in ts.entries_by_cpu(lines).items():  # both online CPUs (#P:2)
            (self.dir / "per_cpu" / f"cpu{cpu}").mkdir(parents=True)
            (self.dir / "per_cpu" / f"cpu{cpu}" / "stats").write_text(_stats(entries))
        (self.dir / "tracing_cpumask").write_text("3\n")  # D39-R01: CPUs 0 and 1
        (self.dir / "trace").write_text(self.trace_text)

    def _remove_instance(self) -> None:
        if self.fail_remove:
            raise OSError("busy")
        shutil.rmtree(self.dir)


def _fake_root(tmp_path: Path) -> Path:
    root = tmp_path / "tracing"
    (root / "instances").mkdir(parents=True)
    for event in st.EVENTS:
        (root / "events" / event).mkdir(parents=True)
    return root


def test_the_tracer_filters_its_own_instance_and_removes_it(tmp_path: Path) -> None:
    root = _fake_root(tmp_path)
    tracer = FakeTrace(root)
    tracer.start(signal_targets=[CPID, MAIN], process=CPID)
    assert tracer.dir.parent == root / "instances"  # never the global buffer
    signal_filter = (tracer.dir / "events/signal/signal_generate/filter").read_text()
    assert signal_filter.strip() == f"pid == {CPID} || pid == {MAIN}"
    assert (tracer.dir / "events/task/task_newtask/filter").read_text().strip() == f"pid == {CPID}"
    assert (tracer.dir / "trace_clock").read_text().strip() == "mono"
    found = tracer.finish()
    assert found["cleaned_up"] is True
    assert not tracer.dir.exists()
    assert tracer.finish() is found  # once
    assert st.sender_of(found, IDS)["kind"] == "systemd"
    assert not (root / "events/signal/signal_generate/enable").exists()  # global untouched


def test_an_instance_that_cannot_be_removed_is_reported_and_unusable(tmp_path: Path) -> None:
    tracer = FakeTrace(_fake_root(tmp_path))
    tracer.fail_remove = True
    tracer.start(signal_targets=[CPID], process=CPID)
    found = tracer.finish()
    assert found["cleaned_up"] is False
    assert found["cleanup_errors"] == ["rmdir: OSError"]
    assert st.sender_of(found, IDS)["reason"] == "the instance was not removed"


def test_no_tracefs_is_unavailable(tmp_path: Path) -> None:
    with pytest.raises(st.TraceUnavailableError):
        st.SignalTrace(tmp_path / "none").start(signal_targets=[CPID], process=CPID)
    root = tmp_path / "tracing"
    (root / "instances").mkdir(parents=True)  # no tracepoints
    with pytest.raises(st.TraceUnavailableError, match="tracepoint"):
        st.SignalTrace(root).start(signal_targets=[CPID], process=CPID)


def test_only_parsed_events_of_the_traced_pids_are_published() -> None:
    public = st.public(SYSTEMD_KILL)
    assert set(public) == {"available", "read", "parsed", "lost", "cleaned_up", "events"}
    assert all(
        set(e)
        <= {"event", "ts", "current_comm", "current_tid", "sig", "code", "pid", "res", "comm"}
        for e in public["events"]
    )
    assert {e["pid"] for e in public["events"]} <= {CPID, MAIN}
    assert st.public(None)["available"] is False


# ---------------------------------------------------------------- the evidence


def test_the_effective_stop_and_restart_settings_are_collected_and_required() -> None:
    from e5 import stage_artifacts as sa

    root = Path(__file__).resolve().parents[2]
    collect = (root / "tools" / "e5" / "collect_evidence.sh").read_text()
    show = collect[
        collect.index("unit_show() {") : collect.index("}", collect.index("unit_show() {"))
    ]
    for prop in sa.UNIT_STOP_RESTART:
        assert f"-p {prop}" in show, prop
    full = (
        "MainPID=1\nUser=agentcore-ds\nKillMode=control-group\nKillSignal=9\n"
        "TimeoutStopUSec=2s\nSendSIGKILL=yes\nFinalKillSignal=9\nRestartUSec=3s\nWatchdogUSec=5s\n"
    )
    check = sa.VALIDATORS["evidence/supervisor-unit.txt"]
    assert check(full.encode())
    for prop in ("RestartUSec", "WatchdogUSec", "FinalKillSignal"):
        assert not check("\n".join(x for x in full.splitlines() if not x.startswith(prop)).encode())


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (["signal_trace", "lost"], "0"),
        (["signal_trace", "events"], "raw text"),
        (["signal_trace", "cleaned_up"], None),
        (["verdict", "stop_sender", "status"], None),
        (["trace_ids", "container_pid"], "7211"),
        (["trace_ids", "old_ds_tids"], ["7152"]),
    ],
)
def test_the_signal_evidence_has_its_types(path: list[str], value: Any) -> None:
    import json

    from e5 import stage_artifacts as sa
    from support import e5_evidence_samples as samples

    check = sa.VALIDATORS["evidence/supervisor_crash_main.json"]
    good = json.loads(json.dumps(samples.CRASH_CASE))
    assert check(json.dumps(good).encode())
    node = good
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    assert not check(json.dumps(good).encode())
