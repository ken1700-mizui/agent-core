"""D117 (C02 T18-F1, C5-N1, C5-N2): the trace fields are read by position,
following the tracepoint's print format, never by scanning ``key=value``.

Before D117 ``e6_tracefs`` took every ``\\w+=\\S+`` of a line into a dict, the
last one winning. ``comm`` (and ``child_comm``) are chosen by the workload and
printed by the kernel after the fields that matter, so a comm of
``a dst_id=7`` turned a member's move out of the workload cgroup into a move
in (termination PASS), a ``child_comm`` of ``a pid=1`` hid a child, and a comm
of ``a sig=15`` replaced the signal number. The default fork fields named
keys the kernel does not print (``parent_pid``), so no fork line was read.

Since D117 a line is parsed by its event's print format (the ``print fmt``
of ``events/<subsystem>/<event>/format``, saved by PF; ``print_fmt`` takes it
from the saved text). Each conversion is named by the label printed before it
(``dst_id=%llu`` -> ``dst_id``). The line must match the whole format, and
must match it in only one way (the lazy and the greedy reading agree): an
ambiguous line, a line of another format, an event without a usable format
is not read and the window is incomplete. The defaults (``DEFAULT_FORMATS``)
are the formats as commonly published (unverified on the E-6 kernel).

Synthetic trace text only; no tracefs is read.
"""

from __future__ import annotations

from typing import Any

import pytest

from support import e6_evidence as e6
from support.e6_adapters import RawTrace
from support.e6_evidence import termination_from_trace
from support.e6_trace import KERNEL_SOURCE_SIGNAL_RESULTS
from support.e6_tracefs import DEFAULT_FORMATS, FIELDS, parse_raw, print_fmt

CG = 7  # the workload cgroup
OTHER = 99  # another cgroup
WINDOW = (1_000_000_000, 9_000_000_000)
STATS = "entries: {n}\noverrun: 0\ncommit overrun: 0\ndropped events: 0\nread events: {n}\n"
ATTACH = "cgroup:cgroup_attach_task"
FORK = "sched:sched_process_fork"
EXIT = "sched:sched_process_exit"
SIGNAL = "signal:signal_generate"


def _attach(comm: str, pid: int, ts: str, dst: int) -> str:
    return (
        f"{comm}-{pid} ({pid}) [000] ..... {ts}: cgroup_attach_task: "
        f"dst_root=0 dst_id={dst} dst_level=1 dst_path=/other pid={pid} comm={comm}"
    )


def _exit(comm: str, pid: int, ts: str) -> str:
    return (
        f"{comm}-{pid} ({pid}) [000] ..... {ts}: sched_process_exit: comm={comm} pid={pid} prio=120"
    )


def _fork(comm: str, pid: int, child_comm: str, child: int, ts: str) -> str:
    return (
        f"{comm}-{pid} ({pid}) [000] ..... {ts}: sched_process_fork: "
        f"comm={comm} pid={pid} child_comm={child_comm} child_pid={child}"
    )


def _signal(comm: str, sig: int = 17) -> str:
    return (
        f"broker-77 (77) [000] ..... 2.000000000: signal_generate: sig={sig} errno=0 code=1 "
        f"comm={comm} pid=500 grp=1 res=0"
    )


def _parse(lines: list[str], **kw: Any) -> Any:
    raw = RawTrace("\n".join(lines) + "\n", {0: STATS.format(n=len(lines))}, "0", "0", WINDOW)
    return parse_raw(raw, expected_cpus=frozenset({0}), max_events=100, **kw)


def _termination(lines: list[str], **kw: Any) -> e6.Verdict:
    collector, _ = _parse(lines, **kw)
    tl = collector.timeline(CG, {(500, 0)})
    return termination_from_trace(
        window_complete=collector.complete().result == e6.PASS,
        members_at_start={(500, 0)},
        created=set(tl.created),
        exits=dict(tl.exits),
        consistent=tl.consistent,
        moved_out=set(tl.moved_out),
    )


# ------------------------------------------------------- the C02 findings


@pytest.mark.parametrize("comm", ["worker", "a dst_id=7"])
def test_t18_f1_a_comm_does_not_turn_a_move_out_into_a_move_in(comm: str) -> None:
    """The member moves to another cgroup alive, then exits: the workload's end
    is not shown. Before D117 the comm ``a dst_id=7`` gave PASS."""
    lines = [_attach(comm, 500, "2.000000000", OTHER), _exit(comm, 500, "3.000000000")]
    collector, report = _parse(lines)
    assert report.problems == ()
    assert [e.fields for e in collector.events if e.name == ATTACH] == [
        {"pid": 500, "dst_id": OTHER}
    ]
    verdict = _termination(lines)
    assert verdict.result != e6.PASS
    assert verdict.result == e6.UNCONFIRMED


@pytest.mark.parametrize("comm", ["worker", "a pid=1"])
def test_c5_n1_a_child_comm_does_not_hide_the_child(comm: str) -> None:
    """The member forks a child that never exits: no PASS. Before D117 the
    default fork fields read nothing, and with the kernel's names the
    ``child_comm`` ``a pid=1`` made the parent pid 1 (the child never a
    member: termination PASS)."""
    lines = [_fork(comm, 500, comm, 501, "2.000000000"), _exit(comm, 500, "3.000000000")]
    collector, report = _parse(lines)
    assert report.problems == ()
    assert [e.fields for e in collector.events if e.name == FORK] == [
        {"parent_pid": 500, "child_pid": 501}
    ]
    assert collector.complete().result == e6.PASS
    verdict = _termination(lines)
    assert verdict.result == e6.UNCONFIRMED
    assert "no exit for 1 member(s)" in verdict.reasons


def test_c5_n1_the_default_fork_fields_name_printed_labels() -> None:
    assert FIELDS[FORK] == {"parent_pid": "pid", "child_pid": "child_pid"}


@pytest.mark.parametrize("comm", ["worker", "a sig=15", "a sig=9 pid=1 res=0"])
def test_c5_n2_a_comm_does_not_replace_the_signal(comm: str) -> None:
    collector, report = _parse([_signal(comm)], signal_results=KERNEL_SOURCE_SIGNAL_RESULTS)
    assert report.problems == ()
    [obs] = collector.signal_observations()
    assert (obs.sig, obs.target_pid, obs.code, obs.grp, obs.res) == (17, 500, 1, 1, 0)


def test_a_fake_sigkill_in_the_comm_shows_no_stop() -> None:
    """A SIGCHLD to the member whose comm claims ``sig=9``: no SIGKILL is
    observed (before D117 it read as a delivered SIGKILL)."""
    collector, _ = _parse([_signal("x sig=9")], signal_results=KERNEL_SOURCE_SIGNAL_RESULTS)
    assert [o.sig for o in collector.signal_observations()] == [17]


# ------------------------------------------------------- reading by position


def test_a_line_read_two_ways_is_not_read() -> None:
    """Two parses fit the fork format (the comms hold the next labels): the
    line is ambiguous, not read, and the window is incomplete."""
    line = (
        "x-500 (500) [000] ..... 2.000000000: sched_process_fork: "
        "comm=x pid=1 child_comm=y pid=500 child_comm=z child_pid=501"
    )
    collector, report = _parse([line])
    assert collector.events == []
    assert report.malformed == 1
    assert any("ambiguous" in p for p in report.problems)
    assert collector.complete().result == e6.UNCONFIRMED


def test_a_line_prefix_read_two_ways_is_not_read() -> None:
    """The workload's comm (printed in the fields) repeats the prefix form:
    the prefix fits two ways (lazy and greedy disagree), so it is not read."""
    line = _fork("w", 500, "-9 [000] 1.0: x:", 501, "2.000000000")
    collector, report = _parse([line])
    assert collector.events == []
    assert any("ambiguous" in p for p in report.problems)
    assert collector.complete().result == e6.UNCONFIRMED


def test_a_line_of_another_format_is_not_read() -> None:
    """The kernel prints one more field than the format given: not read (the
    whole format must match), never read by its labels."""
    line = _exit("w", 500, "2.000000000") + " group_dead=1"
    collector, report = _parse([line])
    assert collector.events == []
    assert collector.complete().result == e6.UNCONFIRMED
    exit_fmt = '"comm=%s pid=%d prio=%d group_dead=%d", REC->comm, REC->pid, REC->prio, REC->x'
    formats = {
        **DEFAULT_FORMATS,
        EXIT: print_fmt(f"name: sched_process_exit\nprint fmt: {exit_fmt}\n"),
    }
    collector, report = _parse([line], formats=formats)
    assert report.problems == ()
    assert collector.events[0].fields == {"pid": 500}


def test_print_fmt_reads_the_saved_format_text() -> None:
    text = (
        "name: cgroup_attach_task\nID: 123\nformat:\n\tfield:int dst_root;\toffset:8;\n\n"
        'print fmt: "dst_root=%d dst_id=%llu dst_level=%d dst_path=%s pid=%d comm=%s", '
        "REC->dst_root, REC->dst_id, REC->dst_level, __get_str(dst_path), REC->pid, "
        "__get_str(comm)\n"
    )
    assert print_fmt(text) == DEFAULT_FORMATS[ATTACH]
    assert print_fmt('print fmt: "a=%d \\"q\\"", REC->a\n') == 'a=%d "q"'
    for broken in ("", "name: x\n", 'print fmt: "unterminated\n', "print fmt: a=%d\n"):
        assert print_fmt(broken) is None


@pytest.mark.parametrize(
    "fmt",
    [
        "dst_root=%d dst_id=%x dst_level=%d dst_path=%s pid=%d comm=%s",  # unsupported conversion
        "dst_root=%d dst_id=%llu %d dst_path=%s pid=%d comm=%s",  # a conversion without a label
        "dst_root=%d dst_id=%llu dst_id=%d dst_path=%s pid=%d comm=%s",  # a label twice
        "dst_root=%d dst_id=%llu dst_level=%d dst_path=%s comm=%s",  # no ``pid`` label
        "dst_root=%d dst_id=%llu dst_level=%-3d dst_path=%s pid=%d comm=%s",  # a flag
        "",
    ],
)
def test_an_unusable_format_reads_nothing_of_its_event(fmt: str) -> None:
    lines = [_attach("w", 500, "2.000000000", OTHER), _exit("w", 500, "3.000000000")]
    collector, report = _parse(lines, formats={**DEFAULT_FORMATS, ATTACH: fmt})
    assert [e.name for e in collector.events] == [EXIT]
    assert any(p.startswith(f"{ATTACH}: no usable print format") for p in report.problems)
    assert collector.complete().result == e6.UNCONFIRMED


def test_an_event_without_a_format_is_not_read() -> None:
    formats = {k: v for k, v in DEFAULT_FORMATS.items() if k != SIGNAL}
    collector, report = _parse([_signal("w")], formats=formats)
    assert collector.events == []
    assert any(SIGNAL in p for p in report.problems)
    assert collector.complete().result == e6.UNCONFIRMED


def test_a_numeric_field_must_be_a_number() -> None:
    line = _attach("w", 500, "2.000000000", OTHER).replace(f"dst_id={OTHER}", "dst_id=-1")
    collector, _ = _parse([line])  # %llu: no sign
    assert collector.events == []
    assert collector.complete().result == e6.UNCONFIRMED


def test_the_default_formats_cover_every_event_with_fields() -> None:
    assert set(DEFAULT_FORMATS) == set(FIELDS)
