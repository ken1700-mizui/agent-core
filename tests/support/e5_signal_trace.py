"""D36 (D35-R01), D37: who sent the SIGKILL that ended a container, from the
kernel's own signal tracepoint -- for the E-5 crash cases only, inside the
disposable GitHub-hosted runner, as root (the test, never the supervisor).

The observation is bounded: a dedicated tracefs INSTANCE (its own buffer,
never the global one) with three events, each filtered to the few TIDs of the
case -- ``signal/signal_generate`` (the container init's threads and the
supervisor's main process as TARGETS), ``sched/sched_process_exit`` and
``task/task_newtask`` (the container init's threads and the old supervisor's
threads, to see their end and any reuse of their TIDs). It runs only around
the crash and is removed afterwards, on every path. Nothing host-wide is
enabled, no other process is recorded, the raw trace is never saved or
published: only the parsed events of those TIDs.

What a ``signal_generate`` event means (checked against the kernel's source,
``kernel/signal.c`` and ``include/trace/events/signal.h``, mainline; the
runner's own kernel build is not checked here): it is emitted when a signal is
GENERATED for a target, in the context of the task that generated it
(``comm-TID`` at the start of the line), with the target (``comm=``, ``pid=``
-- a TID), the signal, its ``code`` and the ``res``ult of generation:

- ``res`` 0 (DELIVERED): queued or set pending -- for SIGKILL the one that
  starts the group exit. ``res`` 1 (IGNORED): dropped, e.g. because the group
  is already exiting -- later SIGKILLs. ``res`` 2 (ALREADY_PENDING): one was
  pending already. Only a ``res`` 0 SIGKILL is the FIRST one; a 1 or a 2 never
  names who sent first. Generation is not delivery and not the exit: the exit
  is ``sched_process_exit``, seen separately.
- ``code`` SI_USER (0): ``kill(2)``, ``pidfd_send_signal(2)`` without info,
  and ``cgroup.kill`` (``send_sig(SIGKILL, task, 0)``: SEND_SIG_NOINFO, the
  WRITER of the file is current). SI_TKILL (-6): ``tgkill(2)``. In these the
  current task is the sender. Any other code (SI_KERNEL 128 for
  SEND_SIG_PRIV, e.g. the OOM killer) is kernel-generated: the current task is
  incidental and is never attributed.

``sender_of`` decides only from the trace and the identities measured
beforehand; ``unusable`` whenever the record's completeness is not shown, any
TID's identity is not shown, or the evidence disagrees.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TRACEFS = Path("/sys/kernel/tracing")
CPU_ROOT = Path("/sys/devices/system/cpu")
PROC = Path("/proc")
SIGKILL = 9
SI_USER, SI_TKILL = 0, -6
RES_DELIVERED, RES_IGNORED, RES_ALREADY_PENDING = 0, 1, 2
EVENTS = ("signal/signal_generate", "sched/sched_process_exit", "task/task_newtask")
BUFFER_KB = 256
# the fields each event must carry (its TP_printk format)
REQUIRED_FIELDS = {
    "signal_generate": ("sig", "errno", "code", "comm", "pid", "grp", "res"),
    "sched_process_exit": ("comm", "pid"),
    "task_newtask": ("pid", "comm"),
}
_INTS = ("sig", "errno", "code", "pid", "grp", "res")
# per-CPU ``stats`` (kernel/trace/trace.c, tracing_stats_read): every loss
# counter must be present, as a non-negative integer, and zero
LOSS_COUNTERS = ("overrun", "commit overrun", "dropped events", "read events")
STAT_KEYS = ("entries", *LOSS_COUNTERS)

_LINE = re.compile(
    r"^\s*(?P<comm>.+?)-(?P<tid>\d+)\s+(?:\(\s*[\d-]+\)\s+)?\[(?P<cpu>\d+)\]\s+"
    r"(?:\S{4,6}\s+)?(?P<ts>\d+\.\d+):\s+(?P<event>\w+):\s+(?P<rest>.*)$"
)
_FIELD = re.compile(r"(\w+)=(\S+)")
_INT = re.compile(r"-?\d+")
_ENTRIES = re.compile(r"^# entries-in-buffer/entries-written:\s*(\d+)/(\d+)\s+#P:(\d+)\s*$", re.M)
_LOST_MARK = re.compile(r"\[LOST \d+ EVENTS\]")


class TraceUnavailableError(Exception):
    """The observation could not be started. ``created`` tells whether an
    instance was made; when it was, ``cleaned_up``/``cleanup_errors`` say
    whether it was removed again."""

    def __init__(
        self,
        message: str,
        *,
        created: bool = False,
        cleaned_up: bool = True,
        cleanup_errors: Sequence[str] = (),
    ) -> None:
        super().__init__(message)
        self.created = created
        self.cleaned_up = cleaned_up
        self.cleanup_errors = list(cleanup_errors)

    def record(self) -> dict[str, Any]:
        """What the evidence keeps of a failed start. Nothing left behind:
        ``unavailable``; an instance that could not be removed: unusable."""
        return {
            "available": not self.cleaned_up,
            "started": False,
            "read": False,
            "parsed": False,
            "lost": None,
            "events": [],
            "problems": [f"start: {self}"],
            "cleaned_up": self.cleaned_up,
            "cleanup_errors": list(self.cleanup_errors),
            "reason": str(self),
        }


def starttime_from_stat(stat: str) -> int | None:
    """Field 22 of a ``/proc/.../stat`` line (clock ticks since boot, from
    CLOCK_BOOTTIME); None when the line is not in that form."""
    try:
        value = stat[stat.rindex(")") + 2 :].split()[19]
    except (ValueError, IndexError):
        return None
    return int(value) if value.isdigit() else None


def proc_starttime(pid: int, proc: Path = PROC) -> int | None:
    """The process's start time, to tell a PID reused; None when unreadable."""
    try:
        return starttime_from_stat((proc / str(pid) / "stat").read_text())
    except (OSError, UnicodeError):
        return None


def thread_starttimes(pid: int, proc: Path = PROC) -> list[dict[str, Any]]:
    """Each thread of ``pid`` with its own start time (``start_ticks`` None
    when unreadable: that thread is then not identified)."""
    try:
        tids = sorted(int(t) for t in (p.name for p in (proc / str(pid) / "task").iterdir()))
    except (OSError, ValueError):
        return []
    out = []
    for tid in tids:
        try:
            ticks = starttime_from_stat((proc / str(pid) / "task" / str(tid) / "stat").read_text())
        except (OSError, UnicodeError):
            ticks = None
        out.append({"tid": tid, "start_ticks": ticks})
    return out


def _any_of(field: str, values: Iterable[int]) -> str:
    return " || ".join(f"{field} == {int(v)}" for v in dict.fromkeys(values))


class SignalTrace:
    """One bounded observation. ``start`` creates and arms the instance (and
    removes it again when arming fails); ``finish`` stops it, reads it, and
    removes it (always)."""

    def __init__(self, root: Path = TRACEFS, cpu_root: Path = CPU_ROOT) -> None:
        self.root = root
        self.cpu_root = cpu_root
        self.online_before: frozenset[int] | None = None  # D39-R01
        self.name = f"agentcore-e5-{secrets.token_hex(4)}"
        self.dir = root / "instances" / self.name
        self.created = False
        self.cleanup_errors: list[str] = []
        self.result: dict[str, Any] | None = None  # finish() once, then the same

    def _write(self, rel: str, value: str) -> None:
        (self.dir / rel).write_text(value + "\n")

    def start(
        self, *, signal_targets: Sequence[int], process: int, watched: Sequence[int] = ()
    ) -> None:
        """``signal_targets``: the TIDs whose received signals are recorded;
        ``process`` and ``watched``: the TIDs whose exit and reuse are."""
        if not signal_targets:  # an empty filter would record every signal
            raise TraceUnavailableError("no signal targets")
        if not (self.root / "instances").is_dir():
            raise TraceUnavailableError("no tracefs instances directory")
        for event in EVENTS:
            if not (self.root / "events" / event).is_dir():
                raise TraceUnavailableError(f"no tracepoint {event}")
        try:
            self._create_instance()
        except OSError as exc:
            raise TraceUnavailableError(f"create: {type(exc).__name__}: {exc}") from exc
        self.created = True
        self.online_before = self._online()  # D39-R01: the CPUs at the start
        try:
            self._write("buffer_size_kb", str(BUFFER_KB))
            self._write("trace_clock", "mono")
            self._write("events/signal/signal_generate/filter", _any_of("pid", signal_targets))
            lifetimes = _any_of("pid", [process, *watched])
            self._write("events/sched/sched_process_exit/filter", lifetimes)
            self._write("events/task/task_newtask/filter", lifetimes)
            for event in EVENTS:
                self._write(f"events/{event}/enable", "1")
            self._write("tracing_on", "1")
        except OSError as exc:
            cleaned = self.remove()
            raise TraceUnavailableError(
                f"arm: {type(exc).__name__}: {exc}",
                created=True,
                cleaned_up=cleaned,
                cleanup_errors=self.cleanup_errors,
            ) from exc

    def finish(self) -> dict[str, Any]:
        """Stop, read and remove (once; a later call returns the same result).
        The raw text is parsed here and dropped. The instance is removed even
        when stopping, reading or parsing fails."""
        if self.result is not None:
            return self.result
        try:
            found = self._read()
        finally:
            cleaned = self.remove()  # also when _read raised (then it propagates)
        found["cleaned_up"] = cleaned
        found["cleanup_errors"] = list(self.cleanup_errors)
        self.result = found
        return found

    def _read(self) -> dict[str, Any]:
        failed = None
        try:
            self._write("tracing_on", "0")
        except OSError as exc:
            failed = f"stop: {type(exc).__name__}"
        if failed is None:
            try:
                text = (self.dir / "trace").read_text()
                stats: list[tuple[int | None, str]] = []
                for cpu in sorted((self.dir / "per_cpu").iterdir()):
                    number = re.fullmatch(r"cpu(\d+)", cpu.name)
                    stats.append(
                        (
                            None if number is None else int(number.group(1)),
                            (cpu / "stats").read_text(),
                        )
                    )
            except (OSError, UnicodeError) as exc:
                failed = f"read: {type(exc).__name__}"
        if failed is not None:
            return {
                "available": True,
                "started": True,
                "read": False,
                "parsed": False,
                "lost": None,
                "events": [],
                "problems": [failed],
            }
        found = parse(text, stats, self._cpus())
        found["started"] = True
        return found

    def _online(self) -> frozenset[int] | None:
        try:
            return cpu_list((self.cpu_root / "online").read_text())
        except (OSError, UnicodeError):
            return None

    def _cpus(self) -> CpuSets | None:
        """D39-R01: the CPUs at the end, the traced ones and the possible ones
        (None when any cannot be read: then completeness is not shown)."""
        after = self._online()
        try:
            traced = cpu_mask((self.dir / "tracing_cpumask").read_text())
            possible = cpu_list((self.cpu_root / "possible").read_text())
        except (OSError, UnicodeError):
            return None
        before = self.online_before
        if before is None or after is None or traced is None or possible is None:
            return None
        return CpuSets(before, after, traced, possible)

    def remove(self) -> bool:
        """Disable the events and remove the instance; True when it is gone.
        Every failure is kept in ``cleanup_errors`` (and reported)."""
        if not self.created:
            return True
        for event in EVENTS:
            try:
                self._write(f"events/{event}/enable", "0")
            except OSError as exc:
                self.cleanup_errors.append(f"disable {event}: {type(exc).__name__}")
        try:
            self._remove_instance()
        except OSError as exc:
            self.cleanup_errors.append(f"rmdir: {type(exc).__name__}")
        try:
            return not self.dir.exists()
        except OSError as exc:
            self.cleanup_errors.append(f"check: {type(exc).__name__}")
            return False

    def _create_instance(self) -> None:
        self.dir.mkdir()  # tracefs fills a new instance with its own files

    def _remove_instance(self) -> None:
        self.dir.rmdir()  # tracefs removes an instance by its directory


def finish_all(tracers: Sequence[SignalTrace]) -> None:
    """For the test's ``finally``: finish (and so remove) every started
    observation; an instance left behind is an error, never a normal end."""
    left = []
    for tracer in tracers:
        result = tracer.finish()
        if result.get("cleaned_up") is not True:
            left.append(f"{tracer.name}: {result.get('cleanup_errors')}")
    if left:
        raise RuntimeError(f"signal trace instance not removed: {left}")


def _stats_block(block: str) -> dict[str, int] | None:
    values: dict[str, int] = {}
    for key in STAT_KEYS:
        m = re.search(rf"^{key}:\s*(\S+)\s*$", block, re.MULTILINE)
        if m is None or not m.group(1).isdigit():
            return None
        values[key] = int(m.group(1))
    return values


@dataclass(frozen=True)
class CpuSets:
    """D39-R01: the CPUs of the observation. ``online_before`` and
    ``online_after`` (``/sys/devices/system/cpu/online`` at its start and its
    end), ``traced`` (the instance's ``tracing_cpumask``) and ``possible``
    (``/sys/devices/system/cpu/possible``)."""

    online_before: frozenset[int]
    online_after: frozenset[int]
    traced: frozenset[int]
    possible: frozenset[int]


def cpu_list(text: str) -> frozenset[int] | None:
    """A kernel CPU list ("0-3,5"); None when it is not one."""
    found: set[int] = set()
    for part in text.strip().split(","):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part.strip())
        if m is None:
            return None
        low, high = int(m.group(1)), int(m.group(2) or m.group(1))
        if high < low:
            return None
        found.update(range(low, high + 1))
    return frozenset(found)


def cpu_mask(text: str) -> frozenset[int] | None:
    """A kernel CPU mask in hex, 32-bit words split by commas ("ff,ffffffff")."""
    words = text.strip().split(",")
    if not all(re.fullmatch(r"[0-9a-fA-F]{1,8}", w) for w in words):
        return None
    value = int("".join(w.rjust(8, "0") for w in words), 16)
    return frozenset(i for i in range(value.bit_length()) if value >> i & 1)


def parse(
    text: str,
    stats: Sequence[tuple[int | None, str]] | Sequence[str],
    cpus: CpuSets | None = None,
) -> dict[str, Any]:
    """The events of the trace, and the FACTS its completeness is judged on
    (``completeness``; D39-R01), judged by ``judge_completeness`` -- the same
    function a reviewer runs on the published facts. ``stats``: each per-CPU
    ``stats`` file with its CPU number (``per_cpu/cpu<N>``); a block without
    its number cannot be matched to a CPU and leaves completeness unshown."""
    line_problems: list[str] = []
    events: list[dict[str, Any]] = []
    parsed = True
    for line in text.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        if _LOST_MARK.search(line):
            line_problems.append("the trace marks lost events")
            continue
        m = _LINE.match(line)
        if m is None:
            parsed = False
            line_problems.append("a line is not a trace event")
            break
        name = m.group("event")
        if name not in REQUIRED_FIELDS:
            line_problems.append(f"an unexpected event: {name}")
            continue
        fields = dict(_FIELD.findall(m.group("rest")))
        missing = [k for k in REQUIRED_FIELDS[name] if k not in fields]
        if missing:
            parsed = False
            line_problems.append(f"{name} without {missing}")
            break
        bad = [k for k in _INTS if k in fields and not _INT.fullmatch(fields[k])]
        if bad:
            parsed = False
            line_problems.append(f"{name} with a non-numeric {bad}")
            break
        event: dict[str, Any] = {
            "event": name,
            "ts": float(m.group("ts")),
            "current_comm": m.group("comm").strip(),
            "current_tid": int(m.group("tid")),
            "cpu": int(m.group("cpu")),
        }
        for key in _INTS:
            if key in fields:
                event[key] = int(fields[key])
        event["comm"] = fields["comm"]
        events.append(event)
    header = _ENTRIES.findall(text)
    numbered = all(isinstance(s, tuple) for s in stats)
    per_cpu: list[dict[str, Any]] = []
    for item in stats:
        cpu, block = item if isinstance(item, tuple) else (None, item)
        values = _stats_block(block)
        per_cpu.append(
            {
                "cpu": cpu,
                **{k.replace(" ", "_"): (None if values is None else values[k]) for k in STAT_KEYS},
            }
        )
    by_cpu: dict[int, int] = {}
    for e in events:
        by_cpu[e["cpu"]] = by_cpu.get(e["cpu"], 0) + 1
    facts: dict[str, Any] = {
        "cpus": None
        if cpus is None
        else {
            "online_before": sorted(cpus.online_before),
            "online_after": sorted(cpus.online_after),
            "traced": sorted(cpus.traced),
            "possible": sorted(cpus.possible),
        },
        "header": None
        if len(header) != 1
        else dict(
            zip(("in_buffer", "written", "online"), (int(x) for x in header[0]), strict=True)
        ),
        "headers_found": len(header),
        "stats_numbered": numbered,
        "per_cpu": per_cpu,
        "events_parsed": len(events) if parsed else None,
        "events_by_cpu": [{"cpu": c, "events": n} for c, n in sorted(by_cpu.items())],
        "line_problems": line_problems,
    }
    judged = judge_completeness(facts)
    return {
        "available": True,
        "read": True,
        "parsed": parsed,
        "events": events if parsed else [],
        "lost": judged["lost"],
        "problems": judged["problems"],
        "completeness": {**facts, **judged},
    }


def judge_completeness(facts: dict[str, Any]) -> dict[str, Any]:
    """D39-R01: whether the record is complete, from the published facts only
    (pure: an independent reviewer recomputes it from the evidence). ``lost``
    is an integer only when every count is present; it is None (never 0) when
    anything is missing or contradictory. ``complete`` only with no problem
    and ``lost`` 0.

    The CPUs: the online set must not change during the observation; every
    online CPU must be traced and have its statistics, under its own number,
    once; no statistics for a CPU that is not possible; each CPU's ``entries``
    must equal the events parsed on that CPU; every event on an online, traced
    CPU; the header's online count equal to the online set."""
    problems = list(facts.get("line_problems") or [])
    cpus, header, per_cpu = facts.get("cpus"), facts.get("header"), facts.get("per_cpu") or []
    events_parsed = facts.get("events_parsed")
    by_events = {r["cpu"]: r["events"] for r in facts.get("events_by_cpu") or []}
    if facts.get("headers_found") != 1 or header is None:
        problems.append("no single entries header")
    if not per_cpu:
        problems.append("no per-CPU statistics")
    elif any(r.get(k.replace(" ", "_")) is None for r in per_cpu for k in STAT_KEYS):
        problems.append("per-CPU statistics without every counter")
    if not facts.get("stats_numbered") or any(r.get("cpu") is None for r in per_cpu):
        problems.append("per-CPU statistics without their CPU numbers")
    numbers = [r["cpu"] for r in per_cpu if r.get("cpu") is not None]
    if len(numbers) != len(set(numbers)):
        problems.append("statistics for one CPU more than once")
    if cpus is None:
        problems.append("the observed CPU set is not known")
    else:
        before, after = set(cpus["online_before"]), set(cpus["online_after"])
        traced, possible = set(cpus["traced"]), set(cpus["possible"])
        if not before or before != after:
            problems.append("the online CPUs changed during the observation")
        required = before | after
        if not required <= traced:
            problems.append("an online CPU is not traced")
        if not required <= set(numbers):
            problems.append("an online CPU has no statistics")
        if not set(numbers) <= possible:
            problems.append("statistics for a CPU that is not possible")
        if not set(by_events) <= (required & traced):
            problems.append("an event on a CPU that is not online and traced")
        if header is not None and header["online"] != len(before):
            problems.append("the header's online CPUs disagree with the online set")
    lost: int | None = None
    counted = [r for r in per_cpu if all(r.get(k.replace(" ", "_")) is not None for k in STAT_KEYS)]
    if header is not None and per_cpu and len(counted) == len(per_cpu):
        in_buffer, written = header["in_buffer"], header["written"]
        overrun = sum(r["overrun"] for r in counted)
        if len(counted) < header["online"]:
            problems.append("fewer per-CPU statistics than online CPUs")
        if written < in_buffer:
            problems.append("more entries in the buffer than written")
        elif written - in_buffer != overrun:
            problems.append("entries written disagree with the overruns")
        if sum(r["entries"] for r in counted) != in_buffer:
            problems.append("per-CPU entries disagree with the buffer")
        if events_parsed is not None and events_parsed != in_buffer:
            problems.append("the events disagree with the entries in the buffer")
        if events_parsed is not None and any(
            r.get("cpu") is not None and r["entries"] != by_events.get(r["cpu"], 0) for r in counted
        ):
            problems.append("a CPU's entries disagree with its events")
        lost = max(written - in_buffer, overrun) + sum(
            r[k.replace(" ", "_")] for r in counted for k in LOSS_COUNTERS if k != "overrun"
        )
        if lost == 0 and problems:
            lost = None  # completeness not shown
    return {"lost": lost, "problems": problems, "complete": lost == 0 and not problems}


def completeness_public(trace: dict[str, Any] | None) -> dict[str, Any]:
    """D39-R01: the facts and the verdict, for the evidence (counts and CPU
    numbers only: no raw trace, nothing else about the host)."""
    found = (trace or {}).get("completeness")
    if not isinstance(found, dict):
        return {
            "facts_recorded": False,
            "complete": False,
            "lost": None,
            "problems": ["no completeness facts were recorded"],
            "cpus": None,
            "header": None,
            "per_cpu": [],
            "events_parsed": None,
            "events_by_cpu": [],
        }
    return {"facts_recorded": True, **found}


def _unusable(reason: str, problems: Sequence[str] = ()) -> dict[str, Any]:
    return {"status": "unusable", "kind": None, "reason": reason, "problems": list(problems)}


def _tidset(values: Any) -> set[int]:
    return {v for v in values or () if isinstance(v, int) and not isinstance(v, bool)}


def sender_of(trace: dict[str, Any] | None, ids: dict[str, Any]) -> dict[str, Any]:
    """Who generated the FIRST SIGKILL that ended the container's init, or
    why it cannot be told. ``ids`` (measured by the test):

    - ``container_pid``, ``container_comm``, ``container_starttime`` (before
      the crash), ``starttime_at_start`` (right after the observation began),
      ``container_init_threads`` ([{tid, comm}], the init's threads, traced as
      targets);
    - ``systemd_tids`` ([1]); ``old_ds_main`` and ``old_ds_tids`` (traced for
      their exit and reuse); ``new_ds_main`` and ``new_ds_threads``
      ([{tid, start_ticks}], read after the window); ``container_tids`` (the
      container's processes); ``docker_comms``;
    - ``clk_tck`` and ``boot_minus_mono_ns`` (to place a thread's start,
      CLOCK_BOOTTIME ticks, against the trace's CLOCK_MONOTONIC);
      ``crash_mono_ns`` (the kill of the supervisor).

    ``status``: ``unavailable`` (no observation, nothing left behind),
    ``unusable`` (it ran or was tried but cannot be trusted) or ``ok``.
    ``kind``: systemd, old-supervisor, new-supervisor, in-container, docker,
    other -- only when ``ok``; ``sender_tid`` and ``sender_comm`` name the
    actual sender."""
    if trace and trace.get("cleaned_up") is False:
        return _unusable("the instance was not removed", trace.get("cleanup_errors") or ())
    if not trace or not trace.get("available"):
        return {"status": "unavailable", "kind": None, "reason": "no observation", "problems": []}
    problems = list(trace.get("problems") or ())
    if trace.get("cleaned_up") is not True:
        return _unusable("the instance's removal is not shown", problems)
    if not trace.get("read") or not trace.get("parsed"):
        return _unusable("the trace was not read", problems)
    lost = trace.get("lost")
    if isinstance(lost, int) and not isinstance(lost, bool) and lost > 0:
        return _unusable("events were lost", problems)
    if problems or lost != 0:
        return _unusable("the record's completeness is not shown", problems)

    pid = ids.get("container_pid")
    start = ids.get("container_starttime")
    if not isinstance(pid, int) or start is None or ids.get("starttime_at_start") != start:
        return _unusable("the PID's identity is not shown")
    init = {
        t.get("tid"): t.get("comm")
        for t in ids.get("container_init_threads") or ()
        if isinstance(t, dict)
    }
    if init.get(pid) != ids.get("container_comm") or ids.get("container_comm") is None:
        return _unusable("the init's threads are not identified")
    events = trace.get("events") or []
    watched_lives = set(init) | _tidset(ids.get("old_ds_tids"))
    if any(e["event"] == "task_newtask" and e.get("pid") in set(init) for e in events):
        return _unusable("the PID was reused")
    if any(e["event"] == "task_newtask" and e.get("pid") in watched_lives for e in events):
        return _unusable("a traced TID was reused")
    exits = [e for e in events if e["event"] == "sched_process_exit" and e.get("pid") == pid]
    if len(exits) != 1:
        return _unusable("the exit was not seen once")
    exit_ts = exits[0]["ts"]
    kills = [
        e
        for e in events
        if e["event"] == "signal_generate"
        and e.get("pid") in init
        and e.get("sig") == SIGKILL
        and e["ts"] <= exit_ts
    ]
    if not kills:
        return _unusable("no SIGKILL to it was seen")
    if any(e.get("comm") != init[e["pid"]] for e in kills):
        return _unusable("the target is another process")
    if any(e.get("code") not in (SI_USER, SI_TKILL) for e in kills):
        return _unusable("a kernel-generated signal")
    first = [e for e in kills if e.get("res") == RES_DELIVERED]
    if not first:
        return _unusable("only an already pending or ignored SIGKILL was seen")
    if len(first) > 1:
        return _unusable("more than one first SIGKILL")
    identities = {(e["current_tid"], e["current_comm"]) for e in kills}
    if len(identities) != 1:
        return _unusable("conflicting senders")
    decisive = first[0]
    tid, comm = decisive["current_tid"], decisive["current_comm"]
    boot_ms = _boot_ms(decisive["ts"], ids)
    kind, why = _kind(tid, comm, decisive["ts"], boot_ms, ids, events)
    if kind is None:
        return _unusable(why or "the sender is not identified")
    old_main = ids.get("old_ds_main")
    old_exit = [
        e["ts"] for e in events if e["event"] == "sched_process_exit" and e.get("pid") == old_main
    ]
    return {
        "status": "ok",
        "kind": kind,
        "reason": None,
        "problems": [],
        "sender_tid": tid,
        "sender_comm": comm,
        "code": decisive["code"],
        "target_tid": decisive["pid"],
        "ts": decisive["ts"],
        "boot_ms": boot_ms,
        "exit_ts": exit_ts,
        "old_main_exit_ts": old_exit[0] if len(old_exit) == 1 else None,
    }


def _boot_ms(ts: float, ids: dict[str, Any]) -> float | None:
    offset = ids.get("boot_minus_mono_ns")
    if not isinstance(offset, int) or isinstance(offset, bool):
        return None
    return ts * 1000 + offset / 1e6


def _kind(
    tid: int,
    comm: str,
    ts: float,
    boot_ms: float | None,
    ids: dict[str, Any],
    events: list[dict[str, Any]],
) -> tuple[str | None, str | None]:
    """The sender's kind, from its ACTUAL identity; (None, why) when its TID
    belongs to more than one candidate or its identity is not shown."""
    new_threads = {
        t.get("tid"): t.get("start_ticks")
        for t in ids.get("new_ds_threads") or ()
        if isinstance(t, dict)
    }
    sets = {
        "systemd": _tidset(ids.get("systemd_tids")),
        "new-supervisor": _tidset(new_threads),
        "old-supervisor": _tidset(ids.get("old_ds_tids")),
        "in-container": _tidset(ids.get("container_tids")),
    }
    member = [k for k, s in sets.items() if tid in s]
    if len(member) > 1:
        return None, "the sender's TID belongs to more than one process"
    if member == ["systemd"] or tid == 1:
        if tid == 1 and comm == "systemd" and sets["systemd"] == {1}:
            return "systemd", None
        return None, "the sender is not shown to be systemd (PID 1)"
    if member == ["new-supervisor"]:
        return _new_supervisor(tid, new_threads.get(tid), boot_ms, ids)
    if member == ["old-supervisor"]:
        died = [e["ts"] for e in events if e["event"] == "sched_process_exit" and e["pid"] == tid]
        if died and min(died) < ts:
            return None, "the sender's TID was reused after it ended"
        return "old-supervisor", None
    if member == ["in-container"]:
        return "in-container", None
    if comm in set(ids.get("docker_comms") or ()):
        return "docker", None
    return "other", None


def _new_supervisor(
    tid: int, ticks: Any, boot_ms: float | None, ids: dict[str, Any]
) -> tuple[str | None, str | None]:
    """A thread of the NEW instance sent it only if that thread was already
    running when the signal was generated (its start, rounded up to a tick,
    before the signal) and started after the crash: then it held the TID
    throughout, and no earlier holder of the TID can have sent it."""
    hz, crash = _int(ids.get("clk_tck")), _int(ids.get("crash_mono_ns"))
    offset, start = _int(ids.get("boot_minus_mono_ns")), _int(ticks)
    new_main, old_main = ids.get("new_ds_main"), ids.get("old_ds_main")
    if start is None or hz is None or hz <= 0 or crash is None or offset is None:
        return None, "the new supervisor's thread is not identified"
    if boot_ms is None or not isinstance(new_main, int) or new_main == old_main:
        return None, "the new supervisor is not identified"
    ticks = start
    started_at_most_ms = (ticks + 1) * 1000 / hz
    started_at_least_ms = ticks * 1000 / hz
    if started_at_most_ms > boot_ms:
        return None, "the sender's thread started after the signal (TID reused)"
    if started_at_least_ms + 1000 / hz < (crash + offset) / 1e6:
        return None, "the sender's thread is older than the crash"
    return "new-supervisor", None


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def public(trace: dict[str, Any] | None) -> dict[str, Any]:
    """What may be published: the observation's state and the parsed events
    of the traced TIDs (never the raw text). Problems and cleanup errors are
    in the verdict's ``stop_sender``."""
    if not trace:
        return {
            "available": False,
            "read": False,
            "parsed": False,
            "lost": None,
            "cleaned_up": True,
            "events": [],
        }
    keep = ("event", "ts", "current_comm", "current_tid", "sig", "code", "pid", "res", "comm")
    lost = trace.get("lost")
    return {
        "available": bool(trace.get("available")),
        "read": bool(trace.get("read")),
        "parsed": bool(trace.get("parsed")),
        "lost": lost if isinstance(lost, int) and not isinstance(lost, bool) else None,
        # shown only when said: an observation that ran and does not say so
        # was not removed
        "cleaned_up": trace.get("cleaned_up", not trace.get("available")) is True,
        "events": [{k: e[k] for k in keep if k in e} for e in trace.get("events") or []],
    }
