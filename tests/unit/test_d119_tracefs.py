"""D119 (P117 F5: the survivors Y03, Y10, Y11 of the trace fields, D117).

- Y03: a line whose two readings (lazy, greedy) agree on every number but
  not on a text field (the path or the comm holds the next labels) is
  ambiguous: not read.
- Y10: ``print_fmt`` unescapes only ``\\"`` and ``\\\\``; a format with any
  other escape (``\\n``) is unusable.
- Y11: a field the reading needs must be a NUMERIC conversion; a ``%s`` of
  that label makes the whole format unusable (never read as a number).

Synthetic trace text only; no tracefs is read.
"""

from __future__ import annotations

from typing import Any

import pytest

from support import e6_evidence as e6
from support.e6_adapters import RawTrace
from support.e6_tracefs import DEFAULT_FORMATS, parse_raw, print_fmt

WINDOW = (1_000_000_000, 9_000_000_000)
STATS = "entries: {n}\noverrun: 0\ncommit overrun: 0\ndropped events: 0\nread events: {n}\n"
ATTACH = "cgroup:cgroup_attach_task"
PREFIX = "w-500 (500) [000] ..... 2.000000000: cgroup_attach_task: "


def _parse(lines: list[str], **kw: Any) -> Any:
    raw = RawTrace("\n".join(lines) + "\n", {0: STATS.format(n=len(lines))}, "0", "0", WINDOW)
    return parse_raw(raw, expected_cpus=frozenset({0}), max_events=100, **kw)


@pytest.mark.parametrize(
    "fields",
    [
        # the path holds the labels after it: the comm or the path, two ways
        "dst_root=0 dst_id=99 dst_level=1 dst_path=/other pid=500 comm=w pid=500 comm=w",
        # the comm repeats the path's form: the numbers agree, the texts do not
        "dst_root=0 dst_id=7 dst_level=1 dst_path=/a pid=500 comm=x dst_path=/b pid=500 comm=x",
    ],
)
def test_y03_a_line_whose_texts_read_two_ways_is_not_read(fields: str) -> None:
    collector, report = _parse([PREFIX + fields])
    assert collector.events == []
    assert any("ambiguous" in p for p in report.problems)
    assert collector.complete().result == e6.UNCONFIRMED


def test_y03_the_same_fields_read_one_way_are_read() -> None:
    line = PREFIX + "dst_root=0 dst_id=99 dst_level=1 dst_path=/other pid=500 comm=w"
    collector, report = _parse([line])
    assert report.problems == ()
    assert collector.events[0].fields == {"pid": 500, "dst_id": 99}


@pytest.mark.parametrize("escape", ["\\n", "\\t", "\\x41", "\\101"])
def test_y10_a_print_format_with_another_escape_is_unusable(escape: str) -> None:
    assert print_fmt(f'print fmt: "a=%d{escape}", REC->a\n') is None
    assert print_fmt('print fmt: "a=%d q\\\\", REC->a\n') == "a=%d q\\"  # the two kept


@pytest.mark.parametrize("label", ["pid", "dst_id"])
def test_y11_a_needed_field_printed_as_text_makes_the_format_unusable(label: str) -> None:
    fmt = (
        DEFAULT_FORMATS[ATTACH]
        .replace(f"{label}=%d", f"{label}=%s")
        .replace(f"{label}=%llu", f"{label}=%s")
    )
    assert fmt != DEFAULT_FORMATS[ATTACH]
    line = PREFIX + "dst_root=0 dst_id=99 dst_level=1 dst_path=/other pid=500 comm=w"
    collector, report = _parse([line], formats={**DEFAULT_FORMATS, ATTACH: fmt})
    assert collector.events == []  # never read as a number
    assert f"{ATTACH}: no usable print format (no numeric {label} (for {label}))" in report.problems
    assert collector.complete().result == e6.UNCONFIRMED
