"""D39-R01: synthetic, complete signal-trace records for the unit tests (the
format of ``kernel/trace/trace.c``): per-CPU ``stats`` under their CPU numbers,
their ``entries`` counted from the events' own CPU column, and the observed CPU
sets (two online CPUs, both traced and possible). Only for tests."""

from __future__ import annotations

import re
from pathlib import Path

from support import e5_signal_trace as st

CPUS = st.CpuSets(
    online_before=frozenset({0, 1}),
    online_after=frozenset({0, 1}),
    traced=frozenset({0, 1}),
    possible=frozenset({0, 1}),
)
_CPU = re.compile(r"\[(\d+)\]")


def stats_text(entries: int, **loss: int) -> str:
    """One CPU's ``stats`` file as tracing_stats_read writes it."""
    counters = {"overrun": 0, "commit overrun": 0, "dropped events": 0, "read events": 0}
    counters.update({k.replace("_", " "): v for k, v in loss.items()})
    return (
        f"entries: {entries}\noverrun: {counters['overrun']}\n"
        f"commit overrun: {counters['commit overrun']}\nbytes: 0\n"
        "oldest event ts:   133.000000\nnow ts:   150.000000\n"
        f"dropped events: {counters['dropped events']}\nread events: {counters['read events']}\n"
    )


def entries_by_cpu(lines: list[str] | tuple[str, ...]) -> dict[int, int]:
    counts = {cpu: 0 for cpu in sorted(CPUS.online_before)}
    for line in lines:
        m = _CPU.search(line)
        if m is not None and not line.startswith("#"):
            counts[int(m.group(1))] = counts.get(int(m.group(1)), 0) + 1
    return counts


def stats_for(lines: list[str] | tuple[str, ...], **loss: int) -> list[tuple[int | None, str]]:
    """Each online CPU's stats, its entries counted from the lines; ``loss``
    on the last CPU (as a loss happens on one CPU)."""
    counts = entries_by_cpu(lines)
    last = max(counts)
    return [(cpu, stats_text(n, **(loss if cpu == last else {}))) for cpu, n in counts.items()]


def numbered(blocks: list[str]) -> list[tuple[int | None, str]]:
    """Positional blocks given their CPU numbers 0, 1, ..."""
    return list(enumerate(blocks))


def write_cpu_files(directory: Path) -> Path:
    """A fake ``/sys/devices/system/cpu`` for the tracer's own reads."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "online").write_text("0-1\n")
    (directory / "possible").write_text("0-1\n")
    return directory
