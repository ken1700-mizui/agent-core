"""D61 I-2: a bounded trace collector over parsed tracefs events.

It does not open tracefs (a real reader needs the E-6 VM: root, its kernel,
``options/record-tgid``, the ``cgroup:`` and ``sched:`` tracepoints -- see
the D61 report). It takes parsed events from any reader (a fake in the
tests) and decides completeness, membership and attribution conservatively.
The existing ``signal:signal_generate`` evidence of crash cases A and B
(``e5_signal_trace``) is not replaced: those events are kept as they are.
"""

from __future__ import annotations

from collections.abc import Mapping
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


STOP_SIGNALS = frozenset({9, 15})
SIGNAL_FIELDS = ("sig", "pid", "code", "grp", "res")
# D66-04: the result values of ``signal:signal_generate`` as the upstream
# kernel source declares them (``TRACE_SIGNAL_*`` in
# include/trace/events/signal.h). UNVERIFIED for the E-6 kernel: a collector
# classifies a result only through the mapping it was GIVEN
# (``signal_results``, to be confirmed by the environment qualification);
# with none, every result is unknown and no signal is effective.
KERNEL_SOURCE_SIGNAL_RESULTS: Mapping[int, str] = {
    0: "delivered",
    1: "ignored",
    2: "already_pending",
    3: "overflow_fail",
    4: "lose_info",
}
EFFECTIVE_RESULTS = frozenset({"delivered"})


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


@dataclass(frozen=True)
class SignalObservation:
    """D66-04: one generated signal with what decides its effect, kept as
    recorded: code, generation type (``grp``) and result."""

    ts_ns: int
    cpu: int
    sender_tid: int
    target_pid: int | None
    sig: int | None
    code: int | None
    grp: int | None
    res: int | None
    result: str  # a mapped name, "unknown" or "malformed"

    @property
    def effective(self) -> bool:
        return self.result in EFFECTIVE_RESULTS


@dataclass(frozen=True)
class Timeline:
    """D66-04: the workload over the window in ONE timeline of forks, exits
    and cgroup moves. ``members``: every identity that was ever inside;
    ``intervals``: when each was inside; ``moved_out``: left alive, kept
    even if an exit follows; ``problems``: contradictions (an unresolved
    PID reuse, an exit without a live identity, a malformed event)."""

    members: frozenset[tuple[int, int]]
    created: frozenset[tuple[int, int]]
    exits: Mapping[tuple[int, int], int]
    moved_out: frozenset[tuple[int, int]]
    intervals: Mapping[tuple[int, int], tuple[tuple[int, int | None], ...]]
    problems: tuple[str, ...]

    @property
    def consistent(self) -> bool:
        return not self.problems

    def member_at(self, pid: int, ts_ns: int) -> tuple[int, int] | None:
        """The identity holding ``pid`` inside the cgroup at ``ts_ns``."""
        for ident, spans in self.intervals.items():
            if ident[0] != pid:
                continue
            end = self.exits.get(ident)
            if end is not None and ts_ns > end:
                continue
            if any(lo <= ts_ns and (hi is None or ts_ns < hi) for lo, hi in spans):
                return ident
        return None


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
    signal_results: Mapping[int, str] = field(default_factory=dict)  # D66-04: given, never assumed
    max_tgids: int = 4096
    tgid_conflicts: int = 0
    tgid_overflow: int = 0

    def note_tgid(self, tid: int, tgid: int) -> None:
        """D66-04: one TID -> TGID relation from the trace. A TID seen with
        two TGIDs (an unresolved reuse or a corrupt record) and more
        relations than the bound make the window incomplete."""
        known = self.tgid_of.get(tid)
        if known is not None:
            if known != tgid:
                self.tgid_conflicts += 1
            return
        if len(self.tgid_of) >= self.max_tgids:
            self.tgid_overflow += 1
            return
        self.tgid_of[tid] = tgid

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
        if self.tgid_conflicts:
            reasons.append(f"{self.tgid_conflicts} contradictory TID to TGID relation(s)")
        if self.tgid_overflow:
            reasons.append("more TID to TGID relations than the bound")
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

    def timeline(self, cgroup_id: int, start: set[tuple[int, int]]) -> Timeline:
        """D66-04: forks, exits and cgroup moves of the workload in ONE pass
        in time order (stable: events of equal time keep their read order).

        - a fork of a known process creates a NEW identity (pid, fork time),
          inside the cgroup when its parent is; a fork onto a pid that is
          still alive is an unresolved reuse;
        - an exit ends the live identity of its TID; an exit of a TID with
          no live identity that was a member, or whose TGID is a live
          member's, is a contradiction (a missed fork or exit);
        - an attach INTO the cgroup makes the process a member (a new
          identity when it was unknown); an attach of a member to ANOTHER
          cgroup is a move-out, kept even if its exit follows."""
        live: dict[int, tuple[int, int]] = {pid: (pid, st) for pid, st in start}
        inside: set[tuple[int, int]] = set(start)
        spans: dict[tuple[int, int], list[list[int | None]]] = {
            ident: [[self.window[0], None]] for ident in start
        }
        created: set[tuple[int, int]] = set()
        exits: dict[tuple[int, int], int] = {}
        moved_out: set[tuple[int, int]] = set()
        ended: set[int] = set()
        problems: list[str] = []

        def leave(ident: tuple[int, int], ts: int) -> None:
            inside.discard(ident)
            spans[ident][-1][1] = ts

        for e in sorted(self.events, key=lambda x: x.ts_ns):
            if e.name == "sched:sched_process_fork":
                parent, child = e.fields.get("parent_pid"), e.fields.get("child_pid")
                if not isinstance(parent, int) or not isinstance(child, int):
                    problems.append("a fork without its pids")
                    continue
                parent_ident = live.get(parent)
                if parent_ident is None:
                    continue  # not a process this window follows
                if child in live:
                    problems.append(f"pid {child} forked while still alive (unresolved reuse)")
                ident = (child, e.ts_ns)
                live[child] = ident
                if parent_ident in inside:
                    inside.add(ident)
                    created.add(ident)
                    spans[ident] = [[e.ts_ns, None]]
            elif e.name == "sched:sched_process_exit":
                gone = live.pop(e.tid, None)
                if gone is None:
                    owner = self.tgid_of.get(e.tid)
                    of_member = owner is not None and owner in live and live[owner] in inside
                    if e.tid in ended or of_member:
                        problems.append(f"an exit of {e.tid} with no live identity")
                    continue
                exits[gone] = e.ts_ns
                ended.add(e.tid)
                if gone in inside:
                    leave(gone, e.ts_ns)
            elif e.name == "cgroup:cgroup_attach_task":
                pid, dst = e.fields.get("pid"), e.fields.get("dst_id")
                if not isinstance(pid, int) or not isinstance(dst, int):
                    problems.append("a cgroup move without its pid or destination")
                    continue
                known = live.get(pid)
                if dst == cgroup_id:
                    joined = known if known is not None else (pid, e.ts_ns)
                    live[pid] = joined
                    if joined not in inside:
                        inside.add(joined)
                        if joined not in start:
                            created.add(joined)
                        spans.setdefault(joined, []).append([e.ts_ns, None])
                elif known is not None and known in inside:
                    leave(known, e.ts_ns)
                    moved_out.add(known)
        return Timeline(
            members=frozenset(spans),
            created=frozenset(created),
            exits=dict(exits),
            moved_out=frozenset(moved_out),
            intervals={k: tuple((lo or 0, hi) for lo, hi in v) for k, v in spans.items()},
            problems=tuple(problems),
        )

    def membership(
        self, cgroup_id: int, start: set[tuple[int, int]]
    ) -> tuple[set[tuple[int, int]], dict[tuple[int, int], int], set[tuple[int, int]], bool]:
        """D64-07 (kept for its callers): ``timeline`` as (members created or
        joined in the window, exits, moved out, consistent)."""
        tl = self.timeline(cgroup_id, start)
        return set(tl.created), dict(tl.exits), set(tl.moved_out), tl.consistent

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

    def signal_observations(self) -> list[SignalObservation]:
        """D66-04: every generated signal in time order, with its code,
        generation type and result; the result named only through the GIVEN
        ``signal_results`` ("unknown" otherwise; "malformed" when a field is
        missing)."""
        out = []
        for e in sorted(self.signals(), key=lambda x: x.ts_ns):
            values = {k: e.fields.get(k) for k in SIGNAL_FIELDS}
            well_formed = all(
                isinstance(v, int) and not isinstance(v, bool) for v in values.values()
            )
            res = values["res"]
            if not well_formed:
                result = "malformed"
            else:
                result = self.signal_results.get(int(res or 0), "unknown")
            out.append(
                SignalObservation(
                    ts_ns=e.ts_ns,
                    cpu=e.cpu,
                    sender_tid=e.tid,
                    target_pid=values["pid"] if isinstance(values["pid"], int) else None,
                    sig=values["sig"] if isinstance(values["sig"], int) else None,
                    code=values["code"] if isinstance(values["code"], int) else None,
                    grp=values["grp"] if isinstance(values["grp"], int) else None,
                    res=res if isinstance(res, int) else None,
                    result=result,
                )
            )
        return out

    def signals(self) -> list[TraceEvent]:
        """The signal events, kept for the A/B stop-sender evidence (judged
        by ``e5_signal_trace`` and required as ``stop_sender`` by SV-02/03)."""
        return [e for e in self.events if e.name == "signal:signal_generate"]
