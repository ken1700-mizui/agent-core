"""Weekend W3 (provisional): tracefs text -> ``e6_trace.TraceCollector``.

Parses what a ``TraceSource`` (``e6_adapters``) hands over: the buffer's
lines (with ``options/record-tgid``: ``comm-tid (tgid) [cpu] flags ts:
subsystem_event: fields``), each CPU's ``stats`` block and the online CPU
lists. The per-CPU statistics and the CPU list format reuse the E-5 trace
code (``e5_signal_trace``), not repeated here.

Anything the parser cannot read makes the window INCOMPLETE (never
dropped silently): a lost-events mark, a line that is not an event, an
event without its fields, a CPU without its statistics.

D117 (C02 T18-F1, C5-N1, C5-N2): the fields are read BY POSITION, following
the event's print format (the ``print fmt`` of
``events/<subsystem>/<event>/format``; PF saves the whole text and
``print_fmt`` takes the format from it), never by scanning ``key=value``
(the workload chooses ``comm``, printed after the fields that matter: a comm
of ``a dst_id=7`` used to win). Each conversion is named by the label
printed before it (``dst_id=%llu`` -> ``dst_id``); ``fields`` maps the
canonical names to those labels. A line must match its whole format, in one
way only (the lazy and the greedy reading agree; the line prefix likewise);
an ambiguous line, a line of another format, an event without a usable
format are not read, and the window is incomplete.

UNVERIFIED: the print formats of the E-6 kernel. The defaults
(``DEFAULT_FORMATS``, ``FIELDS``) follow the tracepoint definitions as
commonly published; the real formats come from the approved kernel (PF) and
are passed as ``formats``.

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
from typing import Any

from support.e5_signal_trace import _stats_block, cpu_list
from support.e6_adapters import RawTrace
from support.e6_trace import CpuStats, TraceCollector, TraceEvent

# canonical field -> the label the print format gives it (unverified defaults)
FIELDS: dict[str, dict[str, str]] = {
    # D117 (C02 T18-F1): the kernel prints the parent as ``pid=``
    "sched:sched_process_fork": {"parent_pid": "pid", "child_pid": "child_pid"},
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
# event -> its print format (unverified defaults; the real ones come from PF)
DEFAULT_FORMATS: dict[str, str] = {
    "sched:sched_process_fork": "comm=%s pid=%d child_comm=%s child_pid=%d",
    "sched:sched_process_exit": "comm=%s pid=%d prio=%d",
    "cgroup:cgroup_rmdir": "root=%d id=%llu level=%d path=%s",
    "cgroup:cgroup_attach_task": (
        "dst_root=%d dst_id=%llu dst_level=%d dst_path=%s pid=%d comm=%s"
    ),
    "signal:signal_generate": "sig=%d errno=%d code=%d comm=%s pid=%d grp=%d res=%d",
}
MAX_INPUT_BYTES = 64 * 1024 * 1024
MAX_LINE_BYTES = 4096
MAX_STATS_BLOCKS = 1024

_PREFIX = (
    r"^\s*(?P<comm>.+{q})-(?P<tid>\d+)\s+(?:\(\s*(?P<tgid>[\d-]+)\)\s+)?\[(?P<cpu>\d+)\]\s+"
    r"(?:\S{{4,6}}\s+)?(?P<sec>\d+)\.(?P<frac>\d{{1,9}}):\s+(?P<event>\w+):\s+(?P<rest>.*)$"
)
_LINE = re.compile(_PREFIX.format(q="?"))
# D117: the same prefix read greedily; a line where the two disagree is ambiguous
_LINE_GREEDY = re.compile(_PREFIX.format(q=""))
# a conversion of a print format (only these are read; anything else -> unusable)
_CONVERSION = re.compile(r"%(?P<spec>lld|llu|ld|lu|d|i|u|s|%)")
_SIGNED = r"-?\d+"
_UNSIGNED = r"\d+"
_LABEL = re.compile(r"(?:^|\s)(\w+)=$")
_PRINT_FMT = re.compile(r'^print fmt: "((?:[^"\\]|\\.)*)"', re.MULTILINE)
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


def print_fmt(format_text: str) -> str | None:
    """The print format of a saved tracepoint ``format`` text (the quoted
    string of its ``print fmt:`` line), or None when there is none. Only
    ``\\"`` and ``\\\\`` are unescaped; any other escape makes it unusable
    (None)."""
    m = _PRINT_FMT.search(format_text)
    if m is None:
        return None
    body = m.group(1)
    if re.search(r'\\[^"\\]', body):
        return None
    return re.sub(r'\\(["\\])', r"\1", body)


@dataclass(frozen=True)
class _Format:
    """A print format compiled to two whole-line readings (lazy, greedy)."""

    lazy: re.Pattern[str]
    greedy: re.Pattern[str]
    labels: tuple[str, ...]


def _compile(fmt: str, wanted: Mapping[str, str]) -> _Format | str:
    """The compiled format, or why it is unusable (fail closed)."""
    if not fmt:
        return "an empty format"
    lazy: list[str] = []
    greedy: list[str] = []
    labels: list[str] = []
    numeric: set[str] = set()
    literal = ""
    pos = 0
    while (at := fmt.find("%", pos)) != -1:
        literal += fmt[pos:at]
        m = _CONVERSION.match(fmt, at)
        if m is None:
            return f"an unsupported conversion at {at}"
        pos = m.end()
        spec = m.group("spec")
        if spec == "%":
            literal += "%"
            continue
        label = _LABEL.search(literal)
        if label is None:
            return f"a conversion without a label at {at}"
        name = label.group(1)
        if name in labels:
            return f"the label {name} twice"
        labels.append(name)
        if spec == "s":
            lazy.append(re.escape(literal) + "(.*?)")
            greedy.append(re.escape(literal) + "(.*)")
        else:
            digits = _UNSIGNED if "u" in spec else _SIGNED
            lazy.append(re.escape(literal) + f"({digits}?)")
            greedy.append(re.escape(literal) + f"({digits})")
            numeric.add(name)
        literal = ""
    literal += fmt[pos:]
    if not labels:
        return "no conversion"
    for canonical, label_name in wanted.items():
        if label_name not in numeric:
            return f"no numeric {label_name} (for {canonical})"
    tail = re.escape(literal)
    return _Format(
        re.compile("".join(lazy) + tail, re.DOTALL),
        re.compile("".join(greedy) + tail, re.DOTALL),
        tuple(labels),
    )


def formats_of(facts: Mapping[str, Any]) -> dict[str, str]:
    """D121 (D117 9 judgment 2): the print formats PF-01 saved
    (``facts["items"]["PF-01"]["formats"]``: event -> its print format, as
    ``e6_capabilities.pf01`` reads them from the approved kernel). The
    collection and the replay both read a window with them. Saved formats
    that are not a mapping of names to strings give no format at all: every
    window is then unusable (UNCONFIRMED), never read with a guessed format.

    D122 (D122-1 decision 1): a run whose PF-01 saved no formats (the facts
    before D121, or no PF-01) gets no format either: UNCONFIRMED, the closed
    side (before D122: read with ``DEFAULT_FORMATS``, unverified on the E-6
    kernel, D117 8). The judge is unchanged; this wrapper decides. Every new
    run saves them (``e6_capabilities.pf01``)."""
    items = facts.get("items")
    pf01 = items.get("PF-01") if isinstance(items, Mapping) else None
    if not isinstance(pf01, Mapping) or "formats" not in pf01:
        return {}
    saved = pf01["formats"]
    if not isinstance(saved, Mapping) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in saved.items()
    ):
        return {}
    return dict(saved)


def parse_raw(
    raw: RawTrace,
    *,
    expected_cpus: frozenset[int],
    max_events: int,
    fields: Mapping[str, Mapping[str, str]] = FIELDS,
    formats: Mapping[str, str] = DEFAULT_FORMATS,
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
    compiled: dict[str, _Format | str] = {
        name: _compile(formats[name], wanted) if name in formats else "no print format"
        for name, wanted in fields.items()
    }
    reported: set[str] = set()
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
        g = _LINE_GREEDY.match(line)
        if g is None or g.groupdict() != m.groupdict():
            malformed += 1  # D117: the prefix fits two ways
            collector.unknown += 1
            problems.append("a line prefix read two ways (ambiguous)")
            continue
        event = m.group("event")
        name = f"{_SUBSYSTEM.get(event, '?')}:{event}"
        wanted = fields.get(name)
        if wanted is None:
            collector.unknown += 1  # an event the window was not set up for
            continue
        fmt = compiled[name]
        if isinstance(fmt, str):
            malformed += 1  # D117: no usable print format: nothing of it is read
            collector.unknown += 1
            if name not in reported:
                reported.add(name)
                problems.append(f"{name}: no usable print format ({fmt})")
            continue
        rest = m.group("rest")
        first, second = fmt.lazy.fullmatch(rest), fmt.greedy.fullmatch(rest)
        if first is not None and second is not None and first.groups() != second.groups():
            malformed += 1  # D117: the fields fit the format two ways
            collector.unknown += 1
            problems.append(f"{name}: a line read two ways (ambiguous fields)")
            continue
        found = dict(zip(fmt.labels, first.groups(), strict=True)) if first is not None else {}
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
