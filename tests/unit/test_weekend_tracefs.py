"""Weekend W3 (provisional): tracefs text into the E-6 trace collector.
Synthetic trace text only (the format of the kernel's trace output with
``record-tgid``); no tracefs is read."""

from __future__ import annotations

from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support.e6_adapters import RawTrace
from support.e6_trace import KERNEL_SOURCE_SIGNAL_RESULTS
from support.e6_tracefs import DEFAULT_FORMATS, FIELDS, parse_raw

STATS = (
    "entries: {n}\noverrun: 0\ncommit overrun: 0\nbytes: 100\noldest event ts: 1.0\n"
    "now ts: 2.0\ndropped events: 0\nread events: {n}\n"
)
LINES = [
    "# tracer: nop",
    "     systemd-501   (  500) [000] ..... 1.000000010: signal_generate: sig=9 errno=0 "
    "code=0 comm=sleep pid=100 grp=1 res=0",
    "       sleep-100   (  100) [000] ..... 1.000000020: sched_process_exit: comm=sleep "
    "pid=100 prio=120",
    "       sleep-101   (  100) [001] ..... 1.000000030: cgroup_attach_task: dst_root=0 "
    "dst_id=99 dst_level=1 dst_path=/elsewhere pid=101 comm=sleep",
]


def _raw(lines: list[str], stats: dict[int, str] | None = None, **kw: Any) -> RawTrace:
    counts = {0: 2, 1: 1}
    return RawTrace(
        text="\n".join(lines),
        stats=stats if stats is not None else {c: STATS.format(n=n) for c, n in counts.items()},
        online_before=kw.pop("online_before", "0-1"),
        online_after=kw.pop("online_after", "0-1"),
        window=kw.pop("window", (1_000_000_000, 2_000_000_000)),
    )


def _parse(raw: RawTrace, **kw: Any) -> Any:
    return parse_raw(raw, expected_cpus=frozenset({0, 1}), max_events=16, **kw)


def test_a_clean_window_parses_complete() -> None:
    collector, report = _parse(_raw(LINES))
    assert report.events == 3
    assert report.problems == ()
    assert collector.complete().result == e6.PASS
    first = collector.events[0]
    assert first.name == "signal:signal_generate"
    assert first.ts_ns == 1_000_000_010  # exact: no float
    # D67 (D66-04): code, generation type and result are kept
    assert first.fields == {"sig": 9, "pid": 100, "code": 0, "grp": 1, "res": 0}
    assert collector.tgid_of[501] == 500


# D67 (D66-04): the old Supervisor (200) exits first; systemd stops the
# workload; the member exits. On CPU 0 only.
SV02 = [
    "# tracer: nop",
    "        dsup-200   (  200) [000] ..... 1.000000005: sched_process_exit: comm=dsup "
    "pid=200 prio=120",
    "     systemd-501   (  500) [000] ..... 1.000000010: signal_generate: sig=9 errno=0 "
    "code=0 comm=sleep pid=100 grp=1 res=0",
    "       sleep-100   (  100) [000] ..... 1.000000020: sched_process_exit: comm=sleep "
    "pid=100 prio=120",
]
SV_EVENTS: list[dict[str, Any]] = [
    {"kind": "register", "receipt_id": "r", "invocation": "inv-1", "boot_id": "boot-a"},
    {"kind": "state", "receipt_id": "r", "state": "ATTACHED", "basis": {"invocation": "inv-2"}},
]


def _sv02(
    lines: list[str],
    counts: dict[int, int],
    members: frozenset[tuple[int, int]],
    *,
    results: Any = KERNEL_SOURCE_SIGNAL_RESULTS,
) -> e6.Verdict:
    raw = _raw(lines, {c: STATS.format(n=n) for c, n in counts.items()})
    collector, _ = _parse(raw, signal_results=results)
    who = {"systemd": e6.Identity(500, 1)}
    window = cases.TraceWindow(
        "w1",
        "run-1",
        "r",
        "boot-a",
        7,
        collector,
        members,
        who,
        who,
        supervisor_members=frozenset({(200, 0)}),
    )
    x = cases.CaseExecution("run-1", "SV-02", "r", "ATTACHED", traces=(window,))
    sv02 = next(c for c in cases.CASES if c.case_id == "SV-02")
    return cases.evaluate_case(sv02, x, SV_EVENTS)


def test_the_parsed_window_feeds_the_case_evidence() -> None:
    """End to end on synthetic text (D67, D66-04): systemd's delivered
    SIGKILL after the old Supervisor's exit, and the member's exit, show
    SV-02's stop. Before D67 the harness was taken as the sender and the
    workload's end was not required."""
    assert _sv02(SV02, {0: 3, 1: 0}, frozenset({(100, 0)})).result == e6.PASS
    # the mapping of ``res`` is never assumed: without it, no effective stop
    assert _sv02(SV02, {0: 3, 1: 0}, frozenset({(100, 0)}), results={}).result == e6.UNCONFIRMED
    # res=2 (already pending) is not an effective stop
    pending = [line.replace("res=0", "res=2") for line in SV02]
    assert _sv02(pending, {0: 3, 1: 0}, frozenset({(100, 0)})).result == e6.UNCONFIRMED


def test_a_member_moved_out_keeps_the_workload_unended() -> None:
    """The member 101 moved to another cgroup alive: even with its later
    exit, the workload's end is not shown (D66-04: the move-out is kept)."""
    moved = [
        *SV02,
        "       sleep-101   (  100) [001] ..... 1.000000030: cgroup_attach_task: dst_root=0 "
        "dst_id=99 dst_level=1 dst_path=/elsewhere pid=101 comm=sleep",
        "       sleep-101   (  100) [001] ..... 1.000000040: sched_process_exit: comm=sleep "
        "pid=101 prio=120",
    ]
    members = frozenset({(100, 0), (101, 0)})
    assert _sv02(moved, {0: 3, 1: 2}, members).result == e6.UNCONFIRMED
    collector, _ = _parse(_raw(moved, {0: STATS.format(n=3), 1: STATS.format(n=2)}))
    tl = collector.timeline(7, set(members))
    assert (101, 0) in tl.moved_out
    assert (101, 0) in tl.exits


def test_contradictory_record_tgid_makes_the_window_incomplete() -> None:
    lines = [
        *LINES,
        "     systemd-501   (  777) [000] ..... 1.000000040: sched_process_exit: "
        "comm=x pid=501 prio=120",
    ]
    collector, _ = _parse(_raw(lines, {0: STATS.format(n=3), 1: STATS.format(n=1)}))
    assert collector.tgid_conflicts == 1
    assert collector.complete().result == e6.UNCONFIRMED


def test_the_input_is_bounded() -> None:
    big = _raw(LINES)
    collector, report = _parse(big, max_input_bytes=10)
    assert collector.events == []
    assert collector.complete().result == e6.UNCONFIRMED
    assert any("exceeds" in p for p in report.problems)
    long_line = LINES[1] + " pad=" + "x" * 5000
    collector, report = _parse(_raw([long_line, LINES[2], LINES[3]]))
    assert report.malformed == 1
    assert collector.complete().result == e6.UNCONFIRMED
    collector, _ = _parse(_raw(LINES), max_tgids=1)
    assert collector.tgid_overflow >= 1
    assert collector.complete().result == e6.UNCONFIRMED


@pytest.mark.parametrize(
    "change",
    [
        "lost",
        "malformed",
        "unknown_event",
        "missing_field",
        "no_stats",
        "bad_stats",
        "offline_cpu",
        "unconsumed",
    ],
)
def test_anything_unread_makes_the_window_incomplete(change: str) -> None:
    lines = list(LINES)
    stats = None
    kw: dict[str, Any] = {}
    if change == "lost":
        lines.append("CPU:0 [LOST 3 EVENTS]")
    elif change == "malformed":
        lines.append("this is not a trace line")
    elif change == "unknown_event":
        lines.append("   x-1 (1) [000] ..... 1.5: sched_switch: prev_comm=x")
    elif change == "missing_field":
        lines.append("   x-1 (1) [000] ..... 1.5: signal_generate: errno=0")
    elif change == "no_stats":
        stats = {0: STATS.format(n=2)}
    elif change == "bad_stats":
        stats = {0: STATS.format(n=2), 1: "entries: one\n"}
    elif change == "offline_cpu":
        kw["online_after"] = "0"
    else:
        stats = {0: STATS.format(n=3), 1: STATS.format(n=1)}
    collector, _ = _parse(_raw(lines, stats, **kw))
    assert collector.complete().result == e6.UNCONFIRMED


def test_the_field_names_are_configurable() -> None:
    """The real names come from the approved kernel's format files. D117: the
    format (with its labels) is given too; the fields are read by position."""
    renamed = {**FIELDS, "cgroup:cgroup_attach_task": {"pid": "pid", "dst_id": "dst_cgrp_id"}}
    formats = {
        **DEFAULT_FORMATS,
        "cgroup:cgroup_attach_task": DEFAULT_FORMATS["cgroup:cgroup_attach_task"].replace(
            "dst_id=", "dst_cgrp_id="
        ),
    }
    line = LINES[3].replace("dst_id=99", "dst_cgrp_id=99")
    collector, report = _parse(_raw([LINES[1], LINES[2], line]), fields=renamed, formats=formats)
    assert report.malformed == 0
    assert collector.events[-1].fields == {"pid": 101, "dst_id": 99}
    _, default = _parse(_raw([LINES[1], LINES[2], line]))
    assert default.malformed == 1  # with the default names it is not read


def test_lines_without_record_tgid_leave_the_actor_unknown() -> None:
    line = LINES[1].replace("   (  500)", "")
    collector, _ = _parse(_raw([line, LINES[2], LINES[3]]))
    assert 501 not in collector.tgid_of
