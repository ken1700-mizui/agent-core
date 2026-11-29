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
from pathlib import Path
from typing import Any

TRACEFS = Path("/sys/kernel/tracing")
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

    def __init__(self, root: Path = TRACEFS) -> None:
        self.root = root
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
                stats = [
                    (cpu / "stats").read_text()
                    for cpu in sorted((self.dir / "per_cpu").glob("cpu*"))
                ]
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
        found = parse(text, stats)
        found["started"] = True
        return found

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


def parse(text: str, stats: list[str]) -> dict[str, Any]:
    """The events of the trace and how many were lost. ``lost`` is an integer
    only when the record's completeness is SHOWN: the header's counts, every
    online CPU's statistics with every loss counter, and the number of events
    all agree. Anything missing, malformed or contradictory is a problem, and
    then ``lost`` is None (never 0)."""
    problems: list[str] = []
    events: list[dict[str, Any]] = []
    parsed = True
    for line in text.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        if _LOST_MARK.search(line):
            problems.append("the trace marks lost events")
            continue
        m = _LINE.match(line)
        if m is None:
            parsed = False
            problems.append("a line is not a trace event")
            break
        name = m.group("event")
        if name not in REQUIRED_FIELDS:
            problems.append(f"an unexpected event: {name}")
            continue
        fields = dict(_FIELD.findall(m.group("rest")))
        missing = [k for k in REQUIRED_FIELDS[name] if k not in fields]
        if missing:
            parsed = False
            problems.append(f"{name} without {missing}")
            break
        bad = [k for k in _INTS if k in fields and not _INT.fullmatch(fields[k])]
        if bad:
            parsed = False
            problems.append(f"{name} with a non-numeric {bad}")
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
    lost: int | None = None
    header = _ENTRIES.findall(text)
    blocks = [_stats_block(b) for b in stats]
    if len(header) != 1:
        problems.append("no single entries header")
    elif not blocks:
        problems.append("no per-CPU statistics")
    elif any(b is None for b in blocks):
        problems.append("per-CPU statistics without every counter")
    else:
        in_buffer, written, online = (int(x) for x in header[0])
        counted = [b for b in blocks if b is not None]
        overrun = sum(b["overrun"] for b in counted)
        if len(counted) < online:
            problems.append("fewer per-CPU statistics than online CPUs")
        if written < in_buffer:
            problems.append("more entries in the buffer than written")
        elif written - in_buffer != overrun:
            problems.append("entries written disagree with the overruns")
        if sum(b["entries"] for b in counted) != in_buffer:
            problems.append("per-CPU entries disagree with the buffer")
        if parsed and len(events) != in_buffer:
            problems.append("the events disagree with the entries in the buffer")
        lost = max(written - in_buffer, overrun) + sum(
            b[k] for b in counted for k in LOSS_COUNTERS if k != "overrun"
        )
        if lost == 0 and problems:
            lost = None  # completeness not shown
    return {
        "available": True,
        "read": True,
        "parsed": parsed,
        "events": events if parsed else [],
        "lost": lost,
        "problems": problems,
    }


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
