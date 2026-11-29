"""D36 (D35-R01): who sent the SIGKILL that ended a container, from the
kernel's own signal tracepoint -- for the E-5 crash cases only, inside the
disposable GitHub-hosted runner, as root (the test, never the supervisor).

The observation is bounded: a dedicated tracefs INSTANCE (its own buffer,
never the global one) with three events, each filtered to the few PIDs of the
case -- ``signal/signal_generate`` (the container's init and the supervisor's
main process as TARGETS), ``sched/sched_process_exit`` and
``task/task_newtask`` (the container's init only, to see its end and any reuse
of its PID). It runs only around the crash and is removed afterwards. Nothing
host-wide is enabled, no other process is recorded, the raw trace is never
saved or published: only the parsed events of those PIDs.

What a ``signal_generate`` line says: the task that was CURRENT when the
signal was generated (``comm-TID`` at the start of the line), the target
(``comm=``, ``pid=``), the signal, its ``code`` and the ``res``ult. The current
task is the sender only when the signal came from a task's own request --
``kill(2)`` (``code`` SI_USER 0, also used by ``cgroup.kill``: the writer of
the file is current) or ``tgkill(2)`` (SI_TKILL -6). A kernel-generated
signal (SI_KERNEL 128, e.g. the OOM killer, or any other code) names no
sender: the current task is incidental there, so it is never attributed.

``sender_of`` decides only from the trace and the identities measured
beforehand; ``unknown`` whenever the observation is missing, lost, reused, or
the evidence disagrees.
"""

from __future__ import annotations

import re
import secrets
from pathlib import Path
from typing import Any

TRACEFS = Path("/sys/kernel/tracing")
SIGKILL = 9
SI_USER, SI_TKILL = 0, -6
RES_DELIVERED, RES_ALREADY_PENDING = 0, 2
EVENTS = ("signal/signal_generate", "sched/sched_process_exit", "task/task_newtask")
BUFFER_KB = 256

_LINE = re.compile(
    r"^\s*(?P<comm>.+?)-(?P<tid>\d+)\s+(?:\(\s*[\d-]+\)\s+)?\[(?P<cpu>\d+)\]\s+"
    r"(?:\S{4,6}\s+)?(?P<ts>\d+\.\d+):\s+(?P<event>\w+):\s+(?P<rest>.*)$"
)
_FIELD = re.compile(r"(\w+)=(\S+)")
_ENTRIES = re.compile(r"entries-in-buffer/entries-written:\s*(\d+)/(\d+)")


class TraceUnavailableError(Exception):
    pass


def proc_starttime(pid: int) -> int | None:
    """The process's start time (clock ticks since boot), to tell a PID reused."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    return int(stat[stat.rindex(")") + 2 :].split()[19])


class SignalTrace:
    """One bounded observation. ``start`` creates and arms the instance;
    ``finish`` stops it, reads it, and removes it (always)."""

    def __init__(self, root: Path = TRACEFS) -> None:
        self.root = root
        self.name = f"agentcore-e5-{secrets.token_hex(4)}"
        self.dir = root / "instances" / self.name
        self.created = False
        self.cleanup_errors: list[str] = []
        self.result: dict[str, Any] | None = None  # finish() once, then the same

    def _write(self, rel: str, value: str) -> None:
        (self.dir / rel).write_text(value + "\n")

    def start(self, *, signal_targets: list[int], process: int) -> None:
        if not (self.root / "instances").is_dir():
            raise TraceUnavailableError("no tracefs instances directory")
        for event in EVENTS:
            if not (self.root / "events" / event).is_dir():
                raise TraceUnavailableError(f"no tracepoint {event}")
        try:
            self._create_instance()
            self.created = True
            self._write("buffer_size_kb", str(BUFFER_KB))
            self._write("trace_clock", "mono")
            targets = " || ".join(f"pid == {p}" for p in signal_targets)
            self._write("events/signal/signal_generate/filter", targets)
            self._write("events/sched/sched_process_exit/filter", f"pid == {process}")
            self._write("events/task/task_newtask/filter", f"pid == {process}")
            for event in EVENTS:
                self._write(f"events/{event}/enable", "1")
            self._write("tracing_on", "1")
        except OSError as exc:
            self.remove()
            raise TraceUnavailableError(f"{type(exc).__name__}: {exc}") from exc

    def finish(self) -> dict[str, Any]:
        """Stop, read and remove (once; a later call returns the same result).
        The raw text is parsed here and dropped."""
        if self.result is not None:
            return self.result
        self.result = self._finish()
        return self.result

    def _finish(self) -> dict[str, Any]:
        try:
            self._write("tracing_on", "0")
            text = (self.dir / "trace").read_text()
            stats = [
                (cpu / "stats").read_text()
                for cpu in sorted((self.dir / "per_cpu").glob("cpu*"))
                if (cpu / "stats").is_file()
            ]
        except OSError as exc:
            gone = self.remove()
            return {
                "available": True,
                "read": False,
                "error": type(exc).__name__,
                "cleaned_up": gone,
                "cleanup_errors": list(self.cleanup_errors),
            }
        found = parse(text, stats)
        found["cleaned_up"] = self.remove()
        found["cleanup_errors"] = list(self.cleanup_errors)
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
        return not self.dir.exists()

    def _create_instance(self) -> None:
        self.dir.mkdir()  # tracefs fills a new instance with its own files

    def _remove_instance(self) -> None:
        self.dir.rmdir()  # tracefs removes an instance by its directory


def parse(text: str, stats: list[str]) -> dict[str, Any]:
    """The events of the trace, and whether any were lost."""
    events: list[dict[str, Any]] = []
    for line in text.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        m = _LINE.match(line)
        if m is None:
            return {"available": True, "read": True, "parsed": False, "events": [], "lost": None}
        fields = dict(_FIELD.findall(m.group("rest")))
        event: dict[str, Any] = {
            "event": m.group("event"),
            "ts": float(m.group("ts")),
            "current_comm": m.group("comm").strip(),
            "current_tid": int(m.group("tid")),
        }
        for key in ("sig", "code", "pid", "res", "errno", "grp"):
            if key in fields:
                event[key] = int(fields[key])
        if "comm" in fields:
            event["comm"] = fields["comm"]
        events.append(event)
    lost = 0
    entries = _ENTRIES.search(text)
    if entries is not None:
        lost += int(entries.group(2)) - int(entries.group(1))
    for block in stats:
        for key in ("overrun", "dropped events"):
            m = re.search(rf"^{key}:\s*(\d+)", block, re.MULTILINE)
            if m is not None:
                lost += int(m.group(1))
    return {"available": True, "read": True, "parsed": True, "events": events, "lost": lost}


def sender_of(trace: dict[str, Any] | None, ids: dict[str, Any]) -> dict[str, Any]:
    """Who sent the SIGKILL that ended the container's init, or why it cannot
    be told. ``ids``: ``container_pid``, ``container_comm`` and
    ``container_starttime`` (read before the crash), ``starttime_at_start``
    (read right after the observation started), ``systemd_tids`` ({1}),
    ``old_ds_tids``, ``new_ds_tids``, ``container_tids`` (the container's own
    processes' TIDs), ``docker_comms``.

    ``status``: ``unavailable`` (no observation at all), ``unusable`` (it ran
    but cannot be trusted: lost, unparsed, reused PID, identity mismatch, no
    exit seen, conflicting senders, a kernel-generated signal) or ``ok``.
    ``kind``: systemd, old-supervisor, new-supervisor, in-container, docker,
    other -- only when ``ok``."""
    if not trace or not trace.get("available"):
        return {"status": "unavailable", "kind": None, "reason": "no observation"}
    if not trace.get("read") or not trace.get("parsed"):
        return {"status": "unusable", "kind": None, "reason": "the trace was not read"}
    if trace.get("lost") != 0:
        return {"status": "unusable", "kind": None, "reason": "events were lost"}
    if trace.get("cleaned_up") is False:
        return {"status": "unusable", "kind": None, "reason": "the instance was not removed"}
    pid = ids.get("container_pid")
    start = ids.get("container_starttime")
    if pid is None or start is None or ids.get("starttime_at_start") != start:
        return {"status": "unusable", "kind": None, "reason": "the PID's identity is not shown"}
    events = trace.get("events") or []
    exits = [e for e in events if e["event"] == "sched_process_exit" and e.get("pid") == pid]
    if len(exits) != 1:
        return {"status": "unusable", "kind": None, "reason": "the exit was not seen once"}
    exit_ts = exits[0]["ts"]
    if any(e["event"] == "task_newtask" and e.get("pid") == pid for e in events):
        return {"status": "unusable", "kind": None, "reason": "the PID was reused"}
    kills = [
        e
        for e in events
        if e["event"] == "signal_generate"
        and e.get("pid") == pid
        and e.get("sig") == SIGKILL
        and e.get("res") in (RES_DELIVERED, RES_ALREADY_PENDING)
        and e["ts"] <= exit_ts
    ]
    if not kills:
        return {"status": "unusable", "kind": None, "reason": "no SIGKILL to it was seen"}
    if any(e.get("comm") != ids.get("container_comm") for e in kills):
        return {"status": "unusable", "kind": None, "reason": "the target is another process"}
    if any(e.get("code") not in (SI_USER, SI_TKILL) for e in kills):
        return {"status": "unusable", "kind": None, "reason": "a kernel-generated signal"}
    kinds = {_kind(e["current_tid"], e["current_comm"], ids) for e in kills}
    if len(kinds) != 1:
        return {"status": "unusable", "kind": None, "reason": "conflicting senders"}
    first = min(kills, key=lambda e: e["ts"])
    return {
        "status": "ok",
        "kind": kinds.pop(),
        "reason": None,
        "sender_tid": first["current_tid"],
        "sender_comm": first["current_comm"],
        "code": first["code"],
        "ts": first["ts"],
        "exit_ts": exit_ts,
    }


def _kind(tid: int, comm: str, ids: dict[str, Any]) -> str:
    if tid in set(ids.get("systemd_tids", ())) and comm == "systemd":
        return "systemd"
    if tid in set(ids.get("new_ds_tids", ())):
        return "new-supervisor"
    if tid in set(ids.get("old_ds_tids", ())):
        return "old-supervisor"
    if tid in set(ids.get("container_tids", ())):
        return "in-container"
    if comm in set(ids.get("docker_comms", ())):
        return "docker"
    return "other"


def public(trace: dict[str, Any] | None) -> dict[str, Any]:
    """What may be published: the observation's state and the parsed events
    of the traced PIDs (never the raw text)."""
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
    return {
        "available": bool(trace.get("available")),
        "read": bool(trace.get("read")),
        "parsed": bool(trace.get("parsed")),
        "lost": trace.get("lost"),
        "cleaned_up": bool(trace.get("cleaned_up", True)),
        "events": [{k: e[k] for k in keep if k in e} for e in trace.get("events") or []],
    }
