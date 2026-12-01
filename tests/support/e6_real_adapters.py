"""W16 (provisional): environment-INDEPENDENT parts of the real E-6
adapters -- bounded parsing, strict schemas, rejection of missing data, and
explicit unavailability -- built over the existing parsers and interfaces
(``e6_adapters``, ``e6_capabilities``, ``e6_tracefs``, ``e6_artifacts``).

What is here works on TEXT and FILES handed to it; how that text is
obtained in the E-6 VM (running ``systemctl``, ``docker``, reading the real
cgroup tree, reaching the stop service) is environment-dependent and stays
blocked (``AdapterMissingError``). Only formats documented by their
projects are parsed (systemd ``systemctl show`` ``Key=Value`` lines, the
cgroup v2 interface files ``cpu.stat``, ``cpu.max``, ``memory.max``,
``pids.max``, ``memory.events``, ``cgroup.procs``, and the ``docker
inspect`` JSON keys named below); nothing about the target kernel or host
is assumed. Every unknown, duplicated, malformed or missing value is a
refusal (``AdapterDataError``), never a default.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from support.e6_adapters import AdapterMissingError
from support.e6_artifacts import safe_id, write_new
from support.e6_capabilities import _open_beneath
from support.e6_export import ExportError
from support.e6_independent import CpuCounters

MAX_INPUT_BYTES = 64 << 10
MAX_LINES = 4096
_HEX32 = re.compile(r"[0-9a-f]{32}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_COUNT = re.compile(r"(0|[1-9][0-9]{0,18})")


class AdapterDataError(Exception):
    """Adapter input that is missing, malformed, duplicated or over bound."""


def _bounded_text(text: str, what: str) -> list[str]:
    if not isinstance(text, str):
        raise AdapterDataError(f"{what}: not text")
    if len(text.encode("utf-8", "surrogatepass")) > MAX_INPUT_BYTES:
        raise AdapterDataError(f"{what}: over its bound")
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        raise AdapterDataError(f"{what}: too many lines")
    return lines


def _count(value: str, what: str) -> int:
    if not _COUNT.fullmatch(value):
        raise AdapterDataError(f"{what}: {value!r} is not a count")
    return int(value)


# ---------------------------------------------------------------- systemd

# ``Result=`` values documented for services (systemd.service); anything
# else is refused rather than guessed
UNIT_RESULTS = frozenset(
    {
        "success",
        "protocol",
        "timeout",
        "exit-code",
        "signal",
        "core-dump",
        "watchdog",
        "start-limit-hit",
        "resources",
        "oom-kill",
    }
)
UNIT_PROPERTIES = ("InvocationID", "Result", "ActiveState", "MainPID", "NRestarts")
ACTIVE_STATES = frozenset(
    {"active", "reloading", "inactive", "failed", "activating", "deactivating"}
)


@dataclass(frozen=True)
class UnitState:
    invocation_id: str  # "" before the first start
    result: str
    active_state: str
    main_pid: int
    restarts: int


def parse_unit_show(text: str) -> UnitState:
    """``systemctl show -p InvocationID,Result,ActiveState,MainPID,NRestarts``."""
    pairs = [line.split("=", 1) for line in _bounded_text(text, "unit") if line]
    if any(len(p) != 2 for p in pairs):
        raise AdapterDataError("unit: a line that is not Key=Value")
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise AdapterDataError("unit: a property given twice")
    shown = dict(pairs)
    absent = [k for k in UNIT_PROPERTIES if k not in shown]
    if absent:
        raise AdapterDataError(f"unit: missing {absent}")
    invocation = shown["InvocationID"]
    if invocation and not _HEX32.fullmatch(invocation):
        raise AdapterDataError("unit: the InvocationID is not 32 hex digits")
    if shown["Result"] not in UNIT_RESULTS:
        raise AdapterDataError(f"unit: an unknown Result {shown['Result']!r}")
    if shown["ActiveState"] not in ACTIVE_STATES:
        raise AdapterDataError(f"unit: an unknown ActiveState {shown['ActiveState']!r}")
    return UnitState(
        invocation,
        shown["Result"],
        shown["ActiveState"],
        _count(shown["MainPID"], "unit MainPID"),
        _count(shown["NRestarts"], "unit NRestarts"),
    )


@dataclass
class UnitPropertiesInspector:
    """``e6_adapters.UnitInspector`` over the text of ``systemctl show``
    (``read``: environment-dependent). The Result of an invocation is known
    only while it is the unit's CURRENT invocation and the unit has ended;
    an older invocation's result is not in this text (None: unknown)."""

    read: Callable[[], str]

    def invocation_id(self) -> str:
        state = parse_unit_show(self.read())
        if not state.invocation_id:
            raise AdapterDataError("unit: no invocation yet")
        return state.invocation_id

    def result_of(self, invocation: str) -> str | None:
        state = parse_unit_show(self.read())
        if state.invocation_id != invocation or state.active_state not in ("inactive", "failed"):
            return None
        return state.result


# ---------------------------------------------------------------- cgroup v2

CPU_STAT_KEYS = ("usage_usec", "nr_periods", "nr_throttled", "throttled_usec")


def _kv_counts(text: str, what: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for line in _bounded_text(text, what):
        parts = line.split()
        if len(parts) != 2:
            raise AdapterDataError(f"{what}: a line that is not 'key value'")
        key, value = parts
        if key in out:
            raise AdapterDataError(f"{what}: {key} given twice")
        out[key] = _count(value, f"{what} {key}")
    return out


def parse_cpu_stat(text: str) -> CpuCounters:
    """``cpu.stat``: the four counters RES-3 uses must all be present
    (other keys are allowed and ignored; none is invented)."""
    values = _kv_counts(text, "cpu.stat")
    absent = [k for k in CPU_STAT_KEYS if k not in values]
    if absent:
        raise AdapterDataError(f"cpu.stat: missing {absent}")
    return CpuCounters(*(values[k] for k in CPU_STAT_KEYS))


def parse_cpu_max(text: str) -> tuple[int | None, int]:
    """``cpu.max``: '<quota> <period>' or 'max <period>' (quota None)."""
    lines = [line for line in _bounded_text(text, "cpu.max") if line.strip()]
    if len(lines) != 1 or len(lines[0].split()) != 2:
        raise AdapterDataError("cpu.max: not one 'quota period' line")
    quota, period = lines[0].split()
    p = _count(period, "cpu.max period")
    if p == 0:
        raise AdapterDataError("cpu.max: a zero period")
    return (None if quota == "max" else _count(quota, "cpu.max quota")), p


def parse_limit(text: str, what: str) -> int | None:
    """``memory.max`` / ``pids.max``: a count, or 'max' (None)."""
    lines = [line for line in _bounded_text(text, what) if line.strip()]
    if len(lines) != 1:
        raise AdapterDataError(f"{what}: not one value")
    value = lines[0].strip()
    return None if value == "max" else _count(value, what)


def parse_procs(text: str) -> tuple[int, ...]:
    pids = [_count(line.strip(), "cgroup.procs") for line in _bounded_text(text, "cgroup.procs")]
    if len(set(pids)) != len(pids):
        raise AdapterDataError("cgroup.procs: a pid twice")
    return tuple(pids)


@dataclass(frozen=True)
class CgroupSnapshot:
    path: str  # relative to the cgroup root
    inode: int  # the cgroup's identity (the directory's inode)
    cpu: CpuCounters
    cpu_quota_us: int | None
    cpu_period_us: int
    memory_max: int | None
    pids_max: int | None
    oom_kills: int
    procs: tuple[int, ...]


def _read_contained(root: Path, relative: str) -> str:
    fd = _open_beneath(root, relative, directory=False)
    if fd is None:
        raise AdapterDataError(f"{relative}: missing, a link or not contained")
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise AdapterDataError(f"{relative}: not a regular file")
        data = os.read(fd, MAX_INPUT_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > MAX_INPUT_BYTES:
        raise AdapterDataError(f"{relative}: over its bound")
    try:
        return data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise AdapterDataError(f"{relative}: not UTF-8") from exc


def cgroup_snapshot(root: Path, relative: str) -> CgroupSnapshot:
    """One cgroup's identity and resource observations, every file read
    beneath ``root`` without following a link. ``root`` is the cgroup v2
    mount in the E-6 VM (environment-dependent); here any directory."""
    fd = _open_beneath(root, relative, directory=True)
    if fd is None:
        raise AdapterDataError(f"{relative}: no such cgroup (or a link)")
    try:
        inode = os.fstat(fd).st_ino
    finally:
        os.close(fd)
    quota, period = parse_cpu_max(_read_contained(root, f"{relative}/cpu.max"))
    events = _kv_counts(_read_contained(root, f"{relative}/memory.events"), "memory.events")
    if "oom_kill" not in events:
        raise AdapterDataError("memory.events: missing oom_kill")
    return CgroupSnapshot(
        relative,
        inode,
        parse_cpu_stat(_read_contained(root, f"{relative}/cpu.stat")),
        quota,
        period,
        parse_limit(_read_contained(root, f"{relative}/memory.max"), "memory.max"),
        parse_limit(_read_contained(root, f"{relative}/pids.max"), "pids.max"),
        events["oom_kill"],
        parse_procs(_read_contained(root, f"{relative}/cgroup.procs")),
    )


# ---------------------------------------------------------------- Docker


@dataclass(frozen=True)
class ContainerFacts:
    container_id: str
    status: str
    pid: int
    cgroup_parent: str
    memory: int
    pids_limit: int
    nano_cpus: int
    readonly_rootfs: bool
    network_mode: str
    cap_drop: tuple[str, ...]
    security_opt: tuple[str, ...]
    userns_mode: str


_STATUSES = frozenset({"created", "running", "paused", "restarting", "removing", "exited", "dead"})


def _field(doc: Mapping[str, Any], path: str, kind: type | tuple[type, ...]) -> Any:
    value: Any = doc
    for part in path.split("."):
        if not isinstance(value, Mapping) or part not in value:
            raise AdapterDataError(f"docker inspect: missing {path}")
        value = value[part]
    if isinstance(value, bool) and kind is int:
        raise AdapterDataError(f"docker inspect: {path} is not an integer")
    if not isinstance(value, kind):
        raise AdapterDataError(f"docker inspect: {path} has the wrong type")
    return value


def parse_container_inspect(text: str) -> ContainerFacts:
    """``docker inspect <container>``: a list of exactly ONE object."""
    _bounded_text(text, "docker inspect")
    try:
        docs = json.loads(text)
    except ValueError as exc:
        raise AdapterDataError("docker inspect: not JSON") from exc
    if not isinstance(docs, list) or len(docs) != 1 or not isinstance(docs[0], dict):
        raise AdapterDataError("docker inspect: not exactly one container")
    doc = docs[0]
    cid = _field(doc, "Id", str)
    if not _HEX64.fullmatch(cid):
        raise AdapterDataError("docker inspect: the Id is not 64 hex digits")
    status = _field(doc, "State.Status", str)
    if status not in _STATUSES:
        raise AdapterDataError(f"docker inspect: an unknown State.Status {status!r}")
    pid = _field(doc, "State.Pid", int)
    if pid < 0:
        raise AdapterDataError("docker inspect: a negative State.Pid")
    cap_drop = _field(doc, "HostConfig.CapDrop", (list, type(None))) or []
    security = _field(doc, "HostConfig.SecurityOpt", (list, type(None))) or []
    if not all(isinstance(c, str) for c in [*cap_drop, *security]):
        raise AdapterDataError("docker inspect: a capability or option is not text")
    return ContainerFacts(
        cid,
        status,
        pid,
        _field(doc, "HostConfig.CgroupParent", str),
        _field(doc, "HostConfig.Memory", int),
        _field(doc, "HostConfig.PidsLimit", int),
        _field(doc, "HostConfig.NanoCpus", int),
        _field(doc, "HostConfig.ReadonlyRootfs", bool),
        _field(doc, "HostConfig.NetworkMode", str),
        tuple(cap_drop),
        tuple(security),
        _field(doc, "HostConfig.UsernsMode", str),
    )


# ---------------------------------------------------------------- P1 journal file


@dataclass
class JournalFileP1Reader:
    """``P1JournalReader`` (with positioned ``readings``) over P1's journal
    FILE, opened read-only by the product (``SqliteJournal.open_read_only``:
    no ownership taken, verified, nothing written). ``load_state`` rebuilds
    the runtime state from the opened journal (deployment configuration:
    tenant, engine, policy -- injected). The journal's location and user in
    the E-6 VM are environment-dependent."""

    path: Path
    open_read_only: Callable[[Path], Any]
    load_state: Callable[[Any], Any]

    def readings(self, attempt_ids: Sequence[str]) -> list[dict[str, Any]]:
        journal = self.open_read_only(self.path)
        try:
            state = self.load_state(journal)
            out: list[dict[str, Any]] = []
            for wanted in attempt_ids:
                attempt = next((a for k, a in state.attempts.items() if str(k) == wanted), None)
                if attempt is None or attempt.reservation_id is None:
                    continue
                entries = journal.ledger_entries(attempt.reservation_id)
                view = journal.reservation(attempt.reservation_id)
                seq = max((int(e.entry_seq) for e in entries), default=0)
                out.append(
                    {
                        "attempt_id": wanted,
                        "journal_seq": seq,
                        "attempt_head": seq,
                        "attempt_state": attempt.state.value,
                        "reservation_state": None if view is None else view.state.value,
                    }
                )
            return out
        finally:
            journal.close()


# ---------------------------------------------------------------- external emergency stop

STOP_STATES = frozenset({"armed", "released", "fired"})
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{7,127}")


@dataclass(frozen=True)
class StopStatus:
    token: str
    state: str
    armed_until: float


def parse_stop_status(doc: Any) -> StopStatus:
    if not isinstance(doc, Mapping) or set(doc) != {"token", "state", "armed_until"}:
        raise AdapterDataError("stop service: not exactly token, state, armed_until")
    token, state, until = doc["token"], doc["state"], doc["armed_until"]
    if not (isinstance(token, str) and _TOKEN.fullmatch(token)):
        raise AdapterDataError("stop service: a malformed token")
    if state not in STOP_STATES:
        raise AdapterDataError(f"stop service: an unknown state {state!r}")
    if isinstance(until, bool) or not isinstance(until, (int, float)) or until < 0:
        raise AdapterDataError("stop service: a malformed armed_until")
    return StopStatus(token, state, float(until))


@dataclass
class EmergencyStopClient:
    """The caller's side of the EXTERNAL emergency stop (outside the VM)
    over a request/response ``transport`` (environment-dependent). Every
    response is validated; an arm whose answer is invalid is of UNKNOWN
    outcome (raised, so the bounded lifecycle reports it unsafe); the state
    of a token is answered only by the service."""

    transport: Callable[[Mapping[str, Any]], Any]

    def arm_emergency_stop(self, until: float) -> str:
        status = parse_stop_status(self.transport({"op": "arm", "until": until}))
        if status.state != "armed" or status.armed_until < until:
            raise AdapterDataError("stop service: the arm was not confirmed as asked")
        return status.token

    def disarm_emergency_stop(self, token: str) -> bool:
        status = parse_stop_status(self.transport({"op": "disarm", "token": token}))
        if status.token != token:
            raise AdapterDataError("stop service: the answer is for another token")
        return status.state == "released"

    def emergency_fired(self, token: str) -> bool:
        status = parse_stop_status(self.transport({"op": "status", "token": token}))
        if status.token != token:
            raise AdapterDataError("stop service: the answer is for another token")
        return status.state == "fired"


# ---------------------------------------------------------------- verified clean-up

CLEANUP_RESOURCES = ("container", "cgroup", "unit", "trace_instance")


def cleanup_verdict(absence: Mapping[str, bool | None]) -> tuple[bool, list[str]]:
    """Clean-up is VERIFIED only when every resource class has an explicit
    proof of absence (True); a missing, unknown (None) or present (False)
    one keeps the protection. (verified, problems)."""
    problems = [
        f"{r}: absence {'not shown' if absence.get(r) is None else 'disproved'}"
        for r in CLEANUP_RESOURCES
        if absence.get(r) is not True
    ]
    unknown = sorted(set(absence) - set(CLEANUP_RESOURCES))
    problems.extend(f"{r}: not a known resource class" for r in unknown)
    return not problems, problems


# ---------------------------------------------------------------- evidence storage


@dataclass
class LocalEvidenceStore:
    """Write-once, content-addressed evidence storage in a LOCAL directory
    (fd-bound, no overwrite, bounded). The approved off-VM store and its
    retention are environment-dependent (``UnavailableEvidenceStore``)."""

    root: Path
    max_bytes: int = 64 << 20

    def put(self, run_id: str, data: bytes) -> str:
        safe_id(run_id)
        if len(data) > self.max_bytes:
            raise AdapterDataError("evidence over the store's bound")
        digest = hashlib.sha256(data).hexdigest()
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            try:
                write_new(fd, f"{run_id}/{digest}", data)
            except ExportError as exc:
                if "already exists" not in str(exc):
                    raise
        finally:
            os.close(fd)
        return digest

    def get(self, run_id: str, digest: str) -> bytes:
        safe_id(run_id)
        if not _HEX64.fullmatch(digest):
            raise AdapterDataError("not a SHA-256 digest")
        text_free = _open_beneath(self.root, f"{run_id}/{digest}", directory=False)
        if text_free is None:
            raise AdapterDataError("no such evidence (or a link)")
        try:
            data = os.read(text_free, self.max_bytes + 1)
        finally:
            os.close(text_free)
        if hashlib.sha256(data).hexdigest() != digest:
            raise AdapterDataError("the stored evidence does not match its digest")
        return data


class UnavailableEmergencyStop:
    name = "emergency_stop"

    def arm_emergency_stop(self, until: float) -> str:
        raise AdapterMissingError(self.name, "the external stop service outside the E-6 VM")


class UnavailableEvidenceStore:
    name = "evidence_store"

    def put(self, run_id: str, data: bytes) -> str:
        raise AdapterMissingError(self.name, "the approved off-VM evidence store and retention")
