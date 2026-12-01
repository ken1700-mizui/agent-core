"""Weekend W3 (provisional): tracefs text -> ``e6_trace.TraceCollector``.

Parses what a ``TraceSource`` (``e6_adapters``) hands over: the buffer's
lines (with ``options/record-tgid``: ``comm-tid (tgid) [cpu] flags ts:
subsystem_event: fields``), each CPU's ``stats`` block and the online CPU
lists. The per-CPU statistics and the CPU list format reuse the E-5 trace
code (``e5_signal_trace``), not repeated here.

Anything the parser cannot read makes the window INCOMPLETE (never
dropped silently): a lost-events mark, a line that is not an event, an
event without its fields, a CPU without its statistics.

UNVERIFIED: the field names of each tracepoint on the E-6 kernel. The
defaults (``FIELDS``) follow the tracepoint format files as commonly
published; the real names must be read from
``events/<subsystem>/<event>/format`` on the approved kernel and passed as
``fields``.

D67 (D66-04): a signal keeps its code, generation type (``grp``) and result
(``res``); their meaning is named only through a GIVEN ``signal_results``
(none by default: no signal is effective until the environment qualification
confirms the mapping). TID -> TGID relations go through
``TraceCollector.note_tgid`` (a contradiction makes the window incomplete).
The input is bounded: the text, each line and the number of statistics
blocks; anything beyond a bound makes the window incomplete, unread.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from support.e5_signal_trace import _stats_block, cpu_list
from support.e6_adapters import RawTrace
from support.e6_trace import CpuStats, TraceCollector, TraceEvent

# canonical field -> the tracepoint's field name (unverified defaults)
FIELDS: dict[str, dict[str, str]] = {
    "sched:sched_process_fork": {"parent_pid": "parent_pid", "child_pid": "child_pid"},
    "sched:sched_process_exit": {"pid": "pid"},
    "cgroup:cgroup_rmdir": {"id": "id"},
    "cgroup:cgroup_attach_task": {"pid": "pid", "dst_id": "dst_id"},
    "signal:signal_generate": {
        "sig": "sig",
        "pid": "pid",
        "code": "code",
        "grp": "grp",
        "res": "res",
    },
}
MAX_INPUT_BYTES = 64 * 1024 * 1024
MAX_LINE_BYTES = 4096
MAX_STATS_BLOCKS = 1024

_LINE = re.compile(
    r"^\s*(?P<comm>.+?)-(?P<tid>\d+)\s+(?:\(\s*(?P<tgid>[\d-]+)\)\s+)?\[(?P<cpu>\d+)\]\s+"
    r"(?:\S{4,6}\s+)?(?P<sec>\d+)\.(?P<frac>\d{1,9}):\s+(?P<event>\w+):\s+(?P<rest>.*)$"
)
_FIELD = re.compile(r"(\w+)=(\S+)")
_LOST = re.compile(r"\[LOST \d+ EVENTS\]")
_SUBSYSTEM = {
    "sched_process_fork": "sched",
    "sched_process_exit": "sched",
    "cgroup_rmdir": "cgroup",
    "cgroup_attach_task": "cgroup",
    "signal_generate": "signal",
}


@dataclass(frozen=True)
class ParseReport:
    lines: int
    events: int
    lost_marks: int
    malformed: int
    problems: tuple[str, ...]


def _ns(sec: str, frac: str) -> int:
    """Seconds.fraction to integer nanoseconds, exactly (no float)."""
    return int(sec) * 1_000_000_000 + int(frac.ljust(9, "0"))


def _int(value: str) -> int | None:
    return int(value) if re.fullmatch(r"-?\d+", value) else None


def parse_raw(
    raw: RawTrace,
    *,
    expected_cpus: frozenset[int],
    max_events: int,
    fields: Mapping[str, Mapping[str, str]] = FIELDS,
    signal_results: Mapping[int, str] | None = None,
    max_input_bytes: int = MAX_INPUT_BYTES,
    max_line_bytes: int = MAX_LINE_BYTES,
    max_tgids: int = 4096,
) -> tuple[TraceCollector, ParseReport]:
    """The collector of one window and a report of what could not be read.
    The collector's own ``complete()`` decides completeness; every problem
    here is reflected in it (an overflow or an unknown count)."""
    collector = TraceCollector(
        expected_cpus=expected_cpus,
        max_events=max_events,
        window=raw.window,
        signal_results=dict(signal_results or {}),
        max_tgids=max_tgids,
    )
    problems: list[str] = []
    lines = events = lost = malformed = 0
    text = raw.text
    if len(text.encode("utf-8", "surrogatepass")) > max_input_bytes:
        collector.overflow += 1  # never complete; nothing beyond the bound is read
        problems.append(f"the trace text exceeds {max_input_bytes} bytes: not read")
        text = ""
    for line in text.splitlines():
        if len(line.encode("utf-8", "surrogatepass")) > max_line_bytes:
            lines += 1
            malformed += 1
            collector.unknown += 1
            continue
        if not line.strip() or line.startswith("#"):
            continue
        lines += 1
        if _LOST.search(line):
            lost += 1
            collector.overflow += 1  # lost events: never complete
            continue
        m = _LINE.match(line)
        if m is None:
            malformed += 1
            collector.unknown += 1
            continue
        event = m.group("event")
        name = f"{_SUBSYSTEM.get(event, '?')}:{event}"
        found = dict(_FIELD.findall(m.group("rest")))
        wanted = fields.get(name)
        if wanted is None:
            collector.unknown += 1  # an event the window was not set up for
            continue
        values: dict[str, int] = {}
        for canonical, field_name in wanted.items():
            value = _int(found.get(field_name, ""))
            if value is None:
                break
            values[canonical] = value
        else:
            tid, cpu = int(m.group("tid")), int(m.group("cpu"))
            tgid = m.group("tgid")
            if tgid is not None and tgid.isdigit():
                collector.note_tgid(tid, int(tgid))
            collector.add(TraceEvent(cpu, _ns(m.group("sec"), m.group("frac")), tid, name, values))
            events += 1
            continue
        malformed += 1
        collector.unknown += 1
        problems.append(f"{name} without its fields")
    blocks = list(raw.stats.items())
    if len(blocks) > MAX_STATS_BLOCKS:
        problems.append(f"{len(blocks)} statistics blocks: more than {MAX_STATS_BLOCKS}")
        collector.overflow += 1
        blocks = blocks[:MAX_STATS_BLOCKS]
    for cpu, block in blocks:
        stats = _stats_block(block)
        if stats is None:
            problems.append(f"CPU {cpu}: unreadable statistics")
            continue
        collector.stats[cpu] = CpuStats(
            entries=stats["entries"],
            overrun=stats["overrun"] + stats["commit overrun"],
            dropped=stats["dropped events"],
            read_events=stats["read events"],
        )
    before, after = cpu_list(raw.online_before), cpu_list(raw.online_after)
    if before is None or after is None:
        problems.append("the online CPU lists are unreadable")
    collector.online_before = before or frozenset()
    collector.online_after = after or frozenset()
    if lost:
        problems.append(f"{lost} lost-events mark(s)")
    if malformed:
        problems.append(f"{malformed} line(s) not read")
    return collector, ParseReport(lines, events, lost, malformed, tuple(problems))
