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
    window is incomplete. D62-08: a non-empty expected CPU set, events only
    from those CPUs and inside the window, every buffered entry consumed and
    parsed, and process identities bound to their lifetimes."""

    expected_cpus: frozenset[int]
    max_events: int
    window: tuple[int, int] = (0, 0)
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
        reasons = []
        start, end = self.window
        if not self.expected_cpus:
            reasons.append("no expected CPU: nothing can be complete")
        if end <= start:
            reasons.append("no collection window")
        if self.online_before != self.expected_cpus or self.online_after != self.expected_cpus:
            reasons.append("the online CPUs changed or differ from the expected set")
        if set(self.stats) != set(self.expected_cpus):
            reasons.append("not every expected CPU was read, or another was")
        for e in self.events:
            if e.cpu not in self.expected_cpus:
                reasons.append(f"an event from unexpected CPU {e.cpu}")
                break
            if not start <= e.ts_ns <= end:
                reasons.append("an event outside the window")
                break
        for cpu, st in self.stats.items():
            if st.overrun or st.dropped:
                reasons.append(f"CPU {cpu} lost events")
            seen = sum(1 for e in self.events if e.cpu == cpu)
            if not st.entries == st.read_events == seen:
                reasons.append(
                    f"CPU {cpu}: {st.entries} buffered, {st.read_events} read, {seen} parsed"
                )
        if self.overflow:
            reasons.append("more events than the bound")
        if self.unknown:
            reasons.append("events of an unexpected kind")
        return Verdict(UNCONFIRMED, tuple(reasons)) if reasons else Verdict(PASS)

    def lifetimes(
        self, start: set[tuple[int, int]]
    ) -> tuple[set[tuple[int, int]], dict[tuple[int, int], int], bool]:
        """From the members at the start -- (pid, start time) -- follow forks
        and exits in time order: each fork creates a NEW identity (pid,
        fork time), each exit ends the live identity of its pid. A fork of a
        pid that is still alive, or an exit of a pid with no live identity,
        is inconsistent."""
        live: dict[int, tuple[int, int]] = {pid: (pid, st) for pid, st in start}
        created: set[tuple[int, int]] = set()
        exits: dict[tuple[int, int], int] = {}
        consistent = True
        members = set(start)
        for e in sorted(self.events, key=lambda x: x.ts_ns):
            if e.name == "sched:sched_process_fork":
                parent = e.fields.get("parent_pid")
                if parent not in live:
                    continue
                child = int(e.fields["child_pid"])
                if child in live:
                    consistent = False
                identity = (child, e.ts_ns)
                live[child] = identity
                created.add(identity)
                members.add(identity)
            elif e.name == "sched:sched_process_exit":
                ended = live.pop(e.tid, None)
                if ended is None:
                    if any(m[0] == e.tid for m in members):
                        consistent = False  # an exit with no live identity
                    continue
                exits[ended] = e.ts_ns
        return created, exits, consistent

    def membership(
        self, cgroup_id: int, start: set[tuple[int, int]]
    ) -> tuple[set[tuple[int, int]], dict[tuple[int, int], int], set[tuple[int, int]], bool]:
        """D64-07: the workload's members over the window -- ``lifetimes``
        plus the cgroup moves: a process attached INTO ``cgroup_id`` becomes
        a member (a new identity), a member attached to ANOTHER cgroup left
        the workload alive (``moved_out``): no exit of it can end the
        workload, so its termination cannot be shown."""
        created, exits, consistent = self.lifetimes(start)
        live = {pid: ident for ident in (start | created) for pid in [ident[0]]}
        for ident in exits:
            if live.get(ident[0]) == ident:
                live.pop(ident[0])
        moved_out: set[tuple[int, int]] = set()
        joined: set[tuple[int, int]] = set()
        for e in sorted(self.events, key=lambda x: x.ts_ns):
            if e.name != "cgroup:cgroup_attach_task":
                continue
            pid, dst = e.fields.get("pid"), e.fields.get("dst_id")
            if not isinstance(pid, int) or not isinstance(dst, int):
                consistent = False
                continue
            if dst == cgroup_id and pid not in live:
                ident = (pid, e.ts_ns)
                joined.add(ident)
                live[pid] = ident
            elif dst != cgroup_id and pid in live:
                moved_out.add(live.pop(pid))
        return created | joined, exits, moved_out, consistent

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
        """The signal events, kept for the A/B stop-sender evidence (judged
        by ``e5_signal_trace`` and required as ``stop_sender`` by SV-02/03)."""
        return [e for e in self.events if e.name == "signal:signal_generate"]
