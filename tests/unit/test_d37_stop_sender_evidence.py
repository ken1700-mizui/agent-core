"""D37: the reliability of the D36 stop-sender evidence
(``tests/support/e5_signal_trace.py``, ``e5_judge._traced_cause``).

- Completeness is SHOWN, never assumed: a record without its header, without
  every online CPU's statistics or any loss counter, or whose counts disagree
  with the events, has ``lost`` None and is unusable (never "0 lost").
- The sender is an ACTUAL identity (TID and comm), not a kind: two senders of
  the same kind conflict. A sender's TID is checked for reuse (old supervisor:
  its exit before the signal; new supervisor: its thread's start after the
  signal), and a TID in two candidate sets is never attributed.
- Only the first, ``res`` 0, SIGKILL names who sent first; an
  ALREADY_PENDING or IGNORED one never does.
- The traced process must be the Receipt's container, PID and cgroup; a
  systemd kill in case A must follow the main process's end; a kill by the
  new supervisor must match its own record.
- The instance is removed on every path; a removal that fails is kept and is
  never a normal end.

The D33 conditions are unchanged; the D35 record alone still fails. Traces
here are synthetic text in the kernel's formats; the tracer's files run
against a fake tracefs directory (nothing of the host's tracing is touched).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from support import e5_judge as j
from support import e5_signal_trace as st
from support import e5_trace_samples as ts

CPID, MAIN, NEW_MAIN, NEW_THREAD = 7211, 7152, 7267, 7268
PARENT = "/system.slice/agentcore-deadline-supervisor.service/sandboxes/r-bd32"
CID = "5" * 64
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
    "new_ds_main": NEW_MAIN,
    "new_ds_threads": [
        {"tid": NEW_MAIN, "start_ticks": 13_656},
        {"tid": NEW_THREAD, "start_ticks": 13_657},
    ],
    "container_tids": [CPID, 7220, 7221],
    "docker_comms": ["runc", "containerd-shim-runc-v2", "dockerd"],
    "clk_tck": 100,
    "boot_minus_mono_ns": 0,
    "crash_mono_ns": 133_468_000_000,
}


def _ids(**override: Any) -> dict[str, Any]:
    return {**IDS, **override}


def _stats(entries: int, **loss: int) -> str:
    counters = {"overrun": 0, "commit overrun": 0, "dropped events": 0, "read events": 0}
    counters.update({k.replace("_", " "): v for k, v in loss.items()})
    return (
        f"entries: {entries}\noverrun: {counters['overrun']}\n"
        f"commit overrun: {counters['commit overrun']}\nbytes: 0\n"
        "oldest event ts:   133.000000\nnow ts:   150.000000\n"
        f"dropped events: {counters['dropped events']}\nread events: {counters['read events']}\n"
    )


def _header(n: int, w: int | None = None, cpus: int = 2) -> str:
    return (
        "# tracer: nop\n#\n"
        f"# entries-in-buffer/entries-written: {n}/{n if w is None else w}   #P:{cpus}\n#\n"
    )


def _sig(
    sender: str,
    tid: int,
    pid: int = CPID,
    *,
    code: int = 0,
    comm: str = "docker-init",
    ts: float = 133.4715,
    res: int = 0,
) -> str:
    return (
        f"       {sender}-{tid}       [001] d..2.   {ts:.6f}: signal_generate: sig=9 "
        f"errno=0 code={code} comm={comm} pid={pid} grp=1 res={res}"
    )


def _exit(ts: float = 133.4720, pid: int = CPID, comm: str = "docker-init") -> str:
    return (
        f"   {comm}-{pid}    [000] .....   {ts:.6f}: sched_process_exit: "
        f"comm={comm} pid={pid} prio=120"
    )


def _newtask(pid: int, ts: float = 133.4710) -> str:
    return (
        f"   runc-555    [001] .....   {ts:.6f}: task_newtask: pid={pid} comm=x "
        "clone_flags=3d0f00 oom_score_adj=0"
    )


MAIN_KILL = _sig("systemd", 1, MAIN, comm="python", ts=133.4686)
MAIN_EXIT = _exit(133.4700, MAIN, "python")
SYSTEMD = [MAIN_KILL, MAIN_EXIT, _sig("systemd", 1), _exit()]


def _trace(
    lines: list[str], *, header: str | None = None, stats: list[str] | None = None
) -> dict[str, Any]:
    text = (_header(len(lines)) if header is None else header) + "\n".join(lines) + "\n"
    # D39-R01: numbered stats and the CPU sets (positional blocks: CPUs 0, 1, ...)
    blocks = ts.stats_for(lines) if stats is None else ts.numbered(stats)
    found = st.parse(text, blocks, ts.CPUS)
    found["cleaned_up"] = True
    return found


def _unusable(trace: dict[str, Any], ids: dict[str, Any] | None = None) -> str:
    sender = st.sender_of(trace, IDS if ids is None else ids)
    assert sender["status"] == "unusable", sender
    assert sender["kind"] is None
    return str(sender["reason"])


# ---------------------------------------------------------------- the D35 case A, as facts

D35_JOURNAL = [
    "[  133.468597] systemd[1]: agentcore-deadline-supervisor.service: Sent signal SIGKILL to "
    "main process 7152 (python) on client request.",
    "[  133.471394] systemd[1]: agentcore-deadline-supervisor.service: Main process exited, "
    "code=killed, status=9/KILL",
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
ATTACHED = {"_seq": 35, "kind": "state", "state": "ATTACHED"}
CLOSED = {"_seq": 38, "kind": "state", "state": "EXPIRED_UNSEEN", "closed_at_ms": 147_794}
NEW_STOP = [
    REGISTER,
    ATTACHED,
    {"_seq": 38, "kind": "state", "state": "KILL_REQUESTED", "kill_at_ms": 147_900},
    {"_seq": 39, "kind": "state", "state": "KILLED", "closed_at_ms": 148_900},
]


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
        "events": [REGISTER, ATTACHED, CLOSED],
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


def test_the_complete_record_is_still_accepted() -> None:
    """The positive case the checks below must not break."""
    trace = _trace(SYSTEMD)
    assert trace["lost"] == 0
    assert trace["problems"] == []
    sender = st.sender_of(trace, IDS)
    assert (sender["status"], sender["kind"], sender["sender_tid"]) == ("ok", "systemd", 1)
    verdict = j.judge_crash(_facts(signal_trace=trace))
    assert verdict["cause"] == "systemd control-group kill"
    assert verdict["passed"] is True


# ---------------------------------------------------------------- 1. missing statistics


@pytest.mark.parametrize(
    ("header", "stats", "problem"),
    [
        (None, [], "no per-CPU statistics"),
        (None, [_stats(4)], "fewer per-CPU statistics than online CPUs"),
        ("# tracer: nop\n#\n", None, "no single entries header"),
        (_header(4) + _header(4), None, "no single entries header"),
    ],
)
def test_1_missing_statistics_never_count_as_nothing_lost(
    header: str | None, stats: list[str] | None, problem: str
) -> None:
    trace = _trace(SYSTEMD, header=header, stats=stats)
    assert trace["lost"] is None
    assert problem in trace["problems"]
    assert _unusable(trace) == "the record's completeness is not shown"
    assert j.judge_crash(_facts(signal_trace=trace))["passed"] is False


@pytest.mark.parametrize("key", st.STAT_KEYS)
def test_1_a_cpu_without_any_counter_is_incomplete(key: str) -> None:
    block = "\n".join(x for x in _stats(0).splitlines() if not x.startswith(f"{key}:"))
    trace = _trace(SYSTEMD, stats=[_stats(4), block])
    assert trace["lost"] is None
    assert _unusable(trace) == "the record's completeness is not shown"


@pytest.mark.parametrize("value", ["-1", "x", "1.5", ""])
def test_1_a_malformed_counter_is_incomplete(value: str) -> None:
    block = _stats(0).replace("dropped events: 0", f"dropped events: {value}")
    trace = _trace(SYSTEMD, stats=[_stats(4), block])
    assert trace["lost"] is None
    assert st.sender_of(trace, IDS)["status"] == "unusable"


# ---------------------------------------------------------------- 2. lost or contradictory records


@pytest.mark.parametrize(
    "loss", [{"overrun": 1}, {"commit_overrun": 1}, {"dropped_events": 3}, {"read_events": 2}]
)
def test_2_every_loss_counter_makes_it_unusable(loss: dict[str, int]) -> None:
    trace = _trace(SYSTEMD, stats=[_stats(4), _stats(0, **loss)])
    assert trace["lost"] > 0
    assert _unusable(trace) == "events were lost"


@pytest.mark.parametrize(
    ("header", "stats", "problem"),
    [
        (_header(5), [_stats(5), _stats(0)], "the events disagree with the entries in the buffer"),
        (_header(4), [_stats(3), _stats(0)], "per-CPU entries disagree with the buffer"),
        (_header(4, 3), [_stats(4), _stats(0)], "more entries in the buffer than written"),
    ],
)
def test_2_counts_that_disagree_are_refused(header: str, stats: list[str], problem: str) -> None:
    trace = _trace(SYSTEMD, header=header, stats=stats)
    assert problem in trace["problems"]
    assert trace["lost"] is None or trace["lost"] > 0
    assert st.sender_of(trace, IDS)["status"] == "unusable"
    assert j.judge_crash(_facts(signal_trace=trace))["passed"] is False


@pytest.mark.parametrize(
    "line",
    [
        "CPU:1 [LOST 7 EVENTS]",
        _sig("systemd", 1).replace(" res=0", ""),  # an event without its fields
        _sig("systemd", 1).replace(f"pid={CPID}", "pid=x"),  # a non-numeric field
        "   bash-1    [000] .....   133.400000: sched_switch: prev_comm=a",  # not traced
        "garbage",
    ],
)
def test_2_a_marked_loss_or_a_malformed_line_is_unusable(line: str) -> None:
    lines = [*SYSTEMD, line]
    trace = _trace(lines, header=_header(len(lines)), stats=[_stats(len(lines)), _stats(0)])
    assert trace["problems"]
    assert trace["lost"] != 0
    assert st.sender_of(trace, IDS)["status"] == "unusable"


@pytest.mark.parametrize("lost", [None, "0", True, -1])
def test_2_a_lost_count_that_is_not_a_shown_zero_is_unusable(lost: Any) -> None:
    trace = {**_trace(SYSTEMD), "lost": lost}
    assert st.sender_of(trace, IDS)["status"] == "unusable"


# ---------------------------------------------------------------- 3. more than one sender


@pytest.mark.parametrize(
    "lines",
    [
        # same kind ("other"), two different processes: D36 took them as one
        [MAIN_KILL, _sig("bash", 4242), _sig("bash", 4243, res=1), _exit()],
        # systemd's PID 1 and another task named systemd
        [MAIN_KILL, MAIN_EXIT, _sig("systemd", 1), _sig("systemd", 9876, res=1), _exit()],
        # the same sender kind from two threads of the new supervisor
        [
            _sig("python3", NEW_MAIN, ts=147.9),
            _sig("python3", NEW_THREAD, ts=147.91, res=1),
            _exit(148.0),
        ],
    ],
)
def test_3_different_senders_conflict_even_of_one_kind(lines: list[str]) -> None:
    assert _unusable(_trace(lines)) == "conflicting senders"


def test_3_two_first_sigkills_are_a_contradiction() -> None:
    trace = _trace([MAIN_KILL, MAIN_EXIT, _sig("systemd", 1), _sig("systemd", 1), _exit()])
    assert _unusable(trace) == "more than one first SIGKILL"


def test_3_a_tid_in_two_candidate_sets_is_never_attributed() -> None:
    ids = _ids(container_tids=[CPID, NEW_THREAD])
    trace = _trace([_sig("python3", NEW_THREAD, ts=147.9), _exit(148.0)])
    assert _unusable(trace, ids) == "the sender's TID belongs to more than one process"
    not_pid1 = _ids(systemd_tids=[1, 2])
    assert "systemd" in _unusable(_trace(SYSTEMD), not_pid1)


# ---------------------------------------------------------------- 4. the same PID, another process


@pytest.mark.parametrize(
    "ids",
    [
        _ids(starttime_at_start=13_301),  # the PID was given to another process
        _ids(container_starttime=None, starttime_at_start=None),  # unreadable
        _ids(container_init_threads=[]),  # the init's threads are not known
        _ids(container_init_threads=[{"tid": CPID, "comm": "sh"}]),
    ],
)
def test_4_the_pid_alone_is_not_the_process(ids: dict[str, Any]) -> None:
    assert st.sender_of(_trace(SYSTEMD), ids)["status"] == "unusable"


def test_4_the_reuse_of_a_traced_tid_is_seen() -> None:
    assert _unusable(_trace([_newtask(CPID), *SYSTEMD])) == "the PID was reused"
    assert _unusable(_trace([_newtask(7153), *SYSTEMD])) == "a traced TID was reused"


def test_4_an_old_supervisor_tid_after_its_end_is_a_reused_tid() -> None:
    trace = _trace([_exit(133.40, 7153, "python"), _sig("python3", 7153, ts=133.47), _exit()])
    assert _unusable(trace) == "the sender's TID was reused after it ended"


@pytest.mark.parametrize(
    ("ticks", "reason"),
    [
        (14_790, "the sender's thread started after the signal (TID reused)"),  # 147.90-147.91
        (13_000, "the sender's thread is older than the crash"),  # 130.0 s, before 133.468
        (None, "the new supervisor's thread is not identified"),
    ],
)
def test_4_a_new_supervisor_thread_must_hold_its_tid_at_the_signal(
    ticks: int | None, reason: str
) -> None:
    ids = _ids(new_ds_threads=[{"tid": NEW_THREAD, "start_ticks": ticks}])
    trace = _trace([_sig("python3", NEW_THREAD, ts=147.9), _exit(148.0)])
    assert _unusable(trace, ids) == reason


def test_4_proc_start_times_are_read_safely(tmp_path: Path) -> None:
    good = "7211 (docker init) S 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 13300 9 9"
    assert st.starttime_from_stat(good) == 13_300
    for bad in ("", "7211 docker-init S", good.replace("13300", "x"), "1 (a) S 1"):
        assert st.starttime_from_stat(bad) is None
    proc = tmp_path / "proc"
    (proc / "7267" / "task" / "7267").mkdir(parents=True)
    (proc / "7267" / "task" / "7268").mkdir(parents=True)
    (proc / "7267" / "task" / "7267" / "stat").write_text(good.replace("13300", "13656"))
    (proc / "7267" / "task" / "7268" / "stat").write_text("broken")
    assert st.thread_starttimes(7267, proc) == [
        {"tid": 7267, "start_ticks": 13_656},
        {"tid": 7268, "start_ticks": None},
    ]
    assert st.thread_starttimes(1, proc) == []
    assert st.proc_starttime(1, proc) is None


# ---------------------------------------------------------------- 5. another target


def test_5_a_sigkill_to_another_target_is_not_the_containers() -> None:
    assert _unusable(_trace([MAIN_KILL, MAIN_EXIT, _exit()])) == "no SIGKILL to it was seen"
    renamed = _trace([MAIN_KILL, MAIN_EXIT, _sig("systemd", 1, comm="sleep"), _exit()])
    assert _unusable(renamed) == "the target is another process"


@pytest.mark.parametrize(
    "ids",
    [
        _ids(receipt="rcp_other"),
        _ids(container_id="6" * 64),
        _ids(container_cgroup=f"0::/elsewhere/{CID}"),
        _ids(old_ds_main=MAIN + 1),
        {k: v for k, v in IDS.items() if k != "receipt"},
    ],
)
def test_5_the_trace_must_be_of_the_receipts_container(ids: dict[str, Any]) -> None:
    trace = _trace(SYSTEMD)
    assert st.sender_of(trace, ids)["status"] == "ok"  # the trace alone names systemd
    verdict = j.judge_crash(_facts(signal_trace=trace, trace_ids=ids))
    assert verdict["stop_sender"]["status"] == "unusable"
    assert verdict["stop_sender"]["reason"] == "the traced process is not the Receipt's container"
    assert verdict["cause"] == "unknown"
    assert verdict["passed"] is False


def test_5_the_container_pid_judged_must_be_the_traced_one() -> None:
    other = 7300
    verdict = j.judge_crash(
        _facts(
            signal_trace=_trace(SYSTEMD),
            container_pid=other,
            docker_before={"Running": True, "Pid": other},
            probe={"receipt": "rcp_d35", "container": CID, "pid": other, "cgroup_parent": PARENT},
        )
    )
    assert verdict["stop_sender"]["status"] == "unusable"
    assert verdict["passed"] is False


# ---------------------------------------------------------------- 6. ALREADY_PENDING alone


@pytest.mark.parametrize("res", [st.RES_ALREADY_PENDING, st.RES_IGNORED])
def test_6_an_already_pending_or_ignored_sigkill_never_names_the_first_sender(res: int) -> None:
    trace = _trace([MAIN_KILL, MAIN_EXIT, _sig("systemd", 1, res=res), _exit()])
    assert _unusable(trace) == "only an already pending or ignored SIGKILL was seen"
    assert j.judge_crash(_facts(signal_trace=trace))["passed"] is False


def test_6_later_sigkills_of_the_same_sender_do_not_change_the_first() -> None:
    trace = _trace(
        [
            MAIN_KILL,
            MAIN_EXIT,
            _sig("systemd", 1),
            _sig("systemd", 1, ts=133.4716, res=1),
            _exit(),
        ]
    )
    sender = st.sender_of(trace, IDS)
    assert (sender["kind"], sender["ts"]) == ("systemd", 133.4715)


def test_6_a_kernel_generated_later_sigkill_is_still_a_contradiction() -> None:
    lines = [MAIN_KILL, MAIN_EXIT, _sig("systemd", 1), _sig("k", 2, code=128, res=1), _exit()]
    assert _unusable(_trace(lines)) == "a kernel-generated signal"


# ---------------------------------------------------------------- 7. cleanup on every path


class FakeTrace(st.SignalTrace):
    """A tracefs instance emulated in a directory: what the kernel would create."""

    lines = SYSTEMD
    fail_write: str | None = None
    fail_remove = False
    no_stats = False
    bad_bytes = False

    def _write(self, rel: str, value: str) -> None:
        if self.fail_write is not None and rel == self.fail_write:
            raise OSError("EINVAL")
        super()._write(rel, value)

    def __init__(self, root: Path) -> None:
        super().__init__(root, ts.write_cpu_files(root.parent / "cpu"))

    def _create_instance(self) -> None:
        self.dir.mkdir()
        for event in st.EVENTS:
            (self.dir / "events" / event).mkdir(parents=True)
        for cpu, entries in ts.entries_by_cpu(self.lines).items():  # D39-R01: numbered
            (self.dir / "per_cpu" / f"cpu{cpu}").mkdir(parents=True)
            if not self.no_stats:
                (self.dir / "per_cpu" / f"cpu{cpu}" / "stats").write_text(_stats(entries))
        (self.dir / "tracing_cpumask").write_text("3\n")
        text = _header(len(self.lines)) + "\n".join(self.lines) + "\n"
        if self.bad_bytes:
            (self.dir / "trace").write_bytes(b"\xff\xfe" + text.encode())
        else:
            (self.dir / "trace").write_text(text)

    def _remove_instance(self) -> None:
        if self.fail_remove:
            raise OSError("busy")
        shutil.rmtree(self.dir)


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "tracing"
    (root / "instances").mkdir(parents=True)
    for event in st.EVENTS:
        (root / "events" / event).mkdir(parents=True)
    return root


def test_7_a_failed_start_with_a_failed_cleanup_is_kept_and_unusable(tmp_path: Path) -> None:
    tracer = FakeTrace(_root(tmp_path))
    tracer.fail_write, tracer.fail_remove = "trace_clock", True
    with pytest.raises(st.TraceUnavailableError) as info:
        tracer.start(signal_targets=[CPID], process=CPID)
    assert (info.value.created, info.value.cleaned_up) == (True, False)
    record = info.value.record()
    assert record["cleanup_errors"] == ["rmdir: OSError"]
    sender = st.sender_of(record, IDS)
    assert (sender["status"], sender["reason"]) == ("unusable", "the instance was not removed")
    assert sender["problems"] == ["rmdir: OSError"]
    assert st.public(record)["cleaned_up"] is False
    # case B too: an instance left behind is never a normal end
    unit = j.judge_crash(
        _facts(mode="unit", journal=[D35_JOURNAL[0], CLIENT_KILL_CONTAINER], signal_trace=record)
    )
    assert unit["cause"] == "unknown"
    assert unit["passed"] is False


def test_7_a_failed_start_that_left_nothing_is_unavailable(tmp_path: Path) -> None:
    tracer = FakeTrace(_root(tmp_path))
    tracer.fail_write = "events/task/task_newtask/filter"
    with pytest.raises(st.TraceUnavailableError) as info:
        tracer.start(signal_targets=[CPID], process=CPID)
    assert not tracer.dir.exists()
    record = info.value.record()
    assert st.sender_of(record, IDS)["status"] == "unavailable"
    assert j.judge_crash(_facts(signal_trace=record))["cause"] == "unknown"  # A: as D35
    # B: decided by the journal as before (D33), not by the missing trace
    unit = j.judge_crash(
        _facts(mode="unit", journal=[D35_JOURNAL[0], CLIENT_KILL_CONTAINER], signal_trace=record)
    )
    assert unit["cause"] == "explicit unit-wide kill request"


def test_7_no_targets_never_arm_an_unfiltered_trace(tmp_path: Path) -> None:
    tracer = FakeTrace(_root(tmp_path))
    with pytest.raises(st.TraceUnavailableError, match="no signal targets"):
        tracer.start(signal_targets=[], process=CPID)
    assert not tracer.dir.exists()


@pytest.mark.parametrize("fault", ["fail_stop", "no_stats", "bad_bytes"])
def test_7_a_failed_read_still_removes_the_instance(tmp_path: Path, fault: str) -> None:
    tracer = FakeTrace(_root(tmp_path))
    tracer.start(signal_targets=[CPID, MAIN], process=CPID, watched=[MAIN])
    if fault == "fail_stop":
        tracer.fail_write = "tracing_on"
    else:
        setattr(tracer, fault, True)
        shutil.rmtree(tracer.dir)
        tracer._create_instance()
    found = tracer.finish()
    assert found["read"] is False
    assert found["cleaned_up"] is True
    assert not tracer.dir.exists()
    assert _unusable(found) == "the trace was not read"


def test_7_a_parse_failure_removes_the_instance_and_is_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracer = FakeTrace(_root(tmp_path))
    tracer.start(signal_targets=[CPID], process=CPID)

    def broken(text: str, stats: list[Any], cpus: Any = None) -> dict[str, Any]:
        raise RuntimeError("parser bug")

    monkeypatch.setattr(st, "parse", broken)
    with pytest.raises(RuntimeError, match="parser bug"):  # never swallowed
        tracer.finish()
    assert not tracer.dir.exists()


def test_7_an_instance_left_behind_fails_the_case_end(tmp_path: Path) -> None:
    kept = FakeTrace(_root(tmp_path))
    kept.start(signal_targets=[CPID], process=CPID)
    kept.fail_remove = True
    with pytest.raises(RuntimeError, match="not removed"):
        st.finish_all([kept])
    removed = FakeTrace(_root(tmp_path / "b"))
    removed.start(signal_targets=[CPID], process=CPID)
    st.finish_all([removed])  # removed: no error
    assert removed.result is not None
    assert removed.result["cleaned_up"] is True


def test_7_the_filters_name_only_the_traced_tids(tmp_path: Path) -> None:
    tracer = FakeTrace(_root(tmp_path))
    tracer.start(signal_targets=[CPID, 7212, MAIN], process=CPID, watched=[CPID, 7212, MAIN, 7153])
    read = (tracer.dir / "events" / "signal" / "signal_generate" / "filter").read_text().strip()
    assert read == f"pid == {CPID} || pid == 7212 || pid == {MAIN}"
    lives = f"pid == {CPID} || pid == 7212 || pid == {MAIN} || pid == 7153"
    for event in ("sched/sched_process_exit", "task/task_newtask"):
        assert (tracer.dir / "events" / event / "filter").read_text().strip() == lives
    assert st.sender_of(tracer.finish(), IDS)["kind"] == "systemd"


def test_7_a_trace_that_does_not_say_it_was_removed_is_not_removed() -> None:
    trace = {k: v for k, v in _trace(SYSTEMD).items() if k != "cleaned_up"}
    assert st.public(trace)["cleaned_up"] is False
    assert _unusable(trace) == "the instance's removal is not shown"
    assert st.public({**_trace(SYSTEMD), "lost": True})["lost"] is None
    assert set(st.public(_trace(SYSTEMD))) == {
        "available",
        "read",
        "parsed",
        "lost",
        "cleaned_up",
        "events",
    }  # problems stay in the verdict; nothing raw is published


# ---------------------------------------------------------------- ordering and the record


def test_a_systemd_kill_in_case_a_must_follow_the_main_process_end() -> None:
    for lines in (
        [MAIN_KILL, _sig("systemd", 1), _exit()],  # the main process's end not seen
        [MAIN_KILL, _sig("systemd", 1, ts=133.4690), MAIN_EXIT, _exit()],  # before it
    ):
        verdict = j.judge_crash(_facts(signal_trace=_trace(lines)))
        assert verdict["stop_sender"]["reason"] == (
            "systemd's SIGKILL is not after the main process ended"
        )
        assert verdict["cause"] == "unknown"
        assert verdict["passed"] is False


def test_a_new_supervisor_kill_must_match_its_own_record() -> None:
    trace = _trace([_sig("python3", NEW_THREAD, ts=147.9), _exit(148.0)])
    assert st.sender_of(trace, IDS)["kind"] == "new-supervisor"
    good = j.judge_crash(_facts(signal_trace=trace, events=NEW_STOP, finished_boot_ms=148_000))
    assert good["cause"] == "restarted supervisor"
    assert good["passed"] is True
    for override in (
        {"events": [REGISTER, ATTACHED, CLOSED]},  # no record of its request
        {"events": NEW_STOP, "shown_after": {**_facts()["shown_after"], "MainPID": "7999"}},
        {"events": NEW_STOP, "trace_ids": _ids(boot_minus_mono_ns=-2_000_000_000)},  # early
    ):
        verdict = j.judge_crash(
            _facts(**{"signal_trace": trace, "finished_boot_ms": 148_000, **override})
        )
        assert verdict["cause"] == "unknown", override
        assert verdict["passed"] is False


# ---------------------------------------------------------------- 8. D35 alone


@pytest.mark.parametrize(
    "trace",
    [
        None,
        {"available": False, "reason": "no tracefs instances directory", "cleaned_up": True},
        _trace([MAIN_KILL, _exit()]),  # the D35 timing, no SIGKILL to the container
    ],
)
def test_8_the_d35_evidence_alone_still_fails(trace: dict[str, Any] | None) -> None:
    facts = _facts() if trace is None else _facts(signal_trace=trace)
    verdict = j.judge_crash(facts)
    assert verdict["cause"] == "unknown"
    assert {"cause_known", "exit_code_matches_the_cause"} <= set(verdict["failed_checks"])
    assert verdict["passed"] is False


D33_COMMON = (
    "ran_before_the_crash",
    "receipt_container_pid_cgroup_correspond",
    "cause_known",
    "exit_code_matches_the_cause",
    "cgroup_known_after_the_stop",
    "status_unavailable_while_down",
    "new_work_refused_while_down",
    "new_instance",
    "deadline_kept",
    "deadline_enforced_after_the_restart",
    "supervisor_stop_within_its_conditions",
    "container_within_its_deadline",
)


def test_the_crash_checks_are_unchanged() -> None:
    """D33's conditions, as they were at D36's HEAD: none removed or relaxed."""
    assert j.CRASH_CHECKS["main"] == (*D33_COMMON, "kill_was_main_only")
    assert j.CRASH_CHECKS["unit"] == (
        *D33_COMMON,
        "kill_was_unit_wide",
        "cause_is_the_unit_wide_request",
    )


def test_the_evidence_types_of_d37() -> None:
    from e5 import stage_artifacts as sa
    from support import e5_evidence_samples as samples

    check = sa.VALIDATORS["evidence/supervisor_crash_main.json"]
    assert check(json.dumps(samples.CRASH_CASE).encode())
    for path, value in (
        (["trace_ids", "receipt"], None),
        (["trace_ids", "container_init_threads"], "7"),
        (["trace_ids", "old_ds_main"], "8"),
        (["trace_ids", "new_ds_threads"], [7]),
        (["verdict", "stop_sender", "problems"], "lost"),
    ):
        bad = json.loads(json.dumps(samples.CRASH_CASE))
        node = bad
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
        assert not check(json.dumps(bad).encode()), path
