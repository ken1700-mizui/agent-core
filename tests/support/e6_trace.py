"""D61 I-2: a bounded trace collector over parsed tracefs events.

It does not open tracefs (a real reader needs the E-6 VM: root, its kernel,
``options/record-tgid``, the ``cgroup:`` and ``sched:`` tracepoints -- see
the D61 report). It takes parsed events from any reader (a fake in the
tests) and decides completeness, membership and attribution conservatively.
The existing ``signal:signal_generate`` evidence of crash cases A and B
(``e5_signal_trace``) is not replaced: those events are kept as they are.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from support.e6_evidence import PASS, UNCONFIRMED, Identity, Verdict, attribute

KNOWN = frozenset(
    {
        "cgroup:cgroup_rmdir",
        "cgroup:cgroup_attach_task",
        "sched:sched_process_fork",
        "sched:sched_process_exit",
        "signal:signal_generate",
    }
)


@dataclass(frozen=True)
class TraceEvent:
    cpu: int
    ts_ns: int
    tid: int
    name: str
    fields: dict[str, Any]


@dataclass(frozen=True)
class CpuStats:
    entries: int
    overrun: int
    dropped: int
    read_events: int


@dataclass
class TraceCollector:
    """Bounded: at most ``max_events``; one more is an overflow and the
    window is incomplete."""

    expected_cpus: frozenset[int]
    max_events: int
    events: list[TraceEvent] = field(default_factory=list)
    tgid_of: dict[int, int] = field(default_factory=dict)  # record-tgid
    overflow: int = 0
    unknown: int = 0
    stats: dict[int, CpuStats] = field(default_factory=dict)
    online_before: frozenset[int] = frozenset()
    online_after: frozenset[int] = frozenset()

    def add(self, event: TraceEvent) -> None:
        if event.name not in KNOWN:
            self.unknown += 1
            return
        if len(self.events) >= self.max_events:
            self.overflow += 1
            return
        self.events.append(event)

    def complete(self) -> Verdict:
        """Every expected CPU online before and after and read, nothing lost
        on any CPU, per-CPU counts matching, no overflow, no unknown event."""
        reasons = []
        if self.online_before != self.expected_cpus or self.online_after != self.expected_cpus:
            reasons.append("the online CPUs changed or differ from the expected set")
        if set(self.stats) != set(self.expected_cpus):
            reasons.append("not every expected CPU was read")
        for cpu, st in self.stats.items():
            if st.overrun or st.dropped:
                reasons.append(f"CPU {cpu} lost events")
            seen = sum(1 for e in self.events if e.cpu == cpu)
            if st.read_events != seen:
                reasons.append(f"CPU {cpu}: {st.read_events} read, {seen} parsed")
        if self.overflow:
            reasons.append("more events than the bound")
        if self.unknown:
            reasons.append("events of an unexpected kind")
        return Verdict(UNCONFIRMED, tuple(reasons)) if reasons else Verdict(PASS)

    def members(self, start: set[int]) -> tuple[set[int], dict[int, int]]:
        """Processes created during the window (from ``start`` down, via
        forks) and the exit time of each member, threads included."""
        everyone = set(start)
        created: set[int] = set()
        exits: dict[int, int] = {}
        for e in sorted(self.events, key=lambda x: x.ts_ns):
            if e.name == "sched:sched_process_fork" and e.fields.get("parent_pid") in everyone:
                child = int(e.fields["child_pid"])
                everyone.add(child)
                created.add(child)
            elif e.name == "sched:sched_process_exit" and e.tid in everyone:
                exits[e.tid] = e.ts_ns
        return created, exits

    def removal_actor(
        self,
        cgroup_id: int,
        *,
        expected_ino: int | None,
        known_at_start: dict[str, Identity],
        known_at_end: dict[str, Identity],
    ) -> str:
        """The actor of the one removal of ``cgroup_id`` in the window, or
        ``actor_unknown`` (none, several, or an incomplete window)."""
        found = [
            e
            for e in self.events
            if e.name == "cgroup:cgroup_rmdir" and e.fields.get("id") == cgroup_id
        ]
        if len(found) != 1:
            return "actor_unknown"
        return attribute(
            tid=found[0].tid,
            tgid_of=self.tgid_of,
            known_at_start=known_at_start,
            known_at_end=known_at_end,
            event_cgroup_id=cgroup_id,
            expected_ino=expected_ino,
            window_complete=self.complete().result == PASS,
        )

    def signals(self) -> list[TraceEvent]:
        """The signal events, kept for the A/B stop-sender evidence."""
        return [e for e in self.events if e.name == "signal:signal_generate"]
