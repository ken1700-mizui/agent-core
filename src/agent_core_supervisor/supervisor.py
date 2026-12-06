"""The Deadline Supervisor's rules (S-R01; ``DEADLINE_SUPERVISOR_DESIGN.md``).

Contract with P2 (each step refused unless the supervisor is healthy):
1. ``register`` after the container is CREATED and before it is started: by its
   container ID; the target cgroup must not exist yet; synced before the answer.
2. ``confirm_start`` just before the start request: refused when the start
   window (``start_window_ms``) or the deadline has passed, the boot changed, the
   target already exists, or the registration is not waiting for a start.
3. ``started(pid)`` after the start: the container's init process must be a
   member of the registered cgroup (/proc), so a name alone is never trusted.
4. ``release`` after P2 removed the container: refused while it has processes.

The deadline counts from the registration on the boot clock (boot ID and
CLOCK_BOOTTIME). At the deadline the supervisor writes ``cgroup.kill`` (a stop
REQUEST) and records a stop as KILLED only when the cgroup has no process left;
a kill not confirmed within ``confirm_ms`` is KILL_UNCONFIRMED, and new work is
refused until it is confirmed. A different boot ID: killed now.

DS-03 (D21): nothing that cannot be proven never to have started leaves the
watch. A registration past its start window or deadline with no process seen is
EXPIRED_UNSEEN, not "not running"; every registration (even RELEASED) stays
watched, and any process that appears where it is not allowed -- unconfirmed,
late, after a kill, after a release -- is killed at once.

Records (DS-01, DS-02): an untrusted record (missing, empty, cut, replaced,
changed; see ``record.py``) is FAIL_SAFE: nothing is known to be registered, so
every sandbox cgroup under the delegated root is killed and everything refused.
A record that BREAKS while running (a failed write or fsync) refuses new work but
keeps enforcing every deadline it already holds in memory.

A1 in the product (layout ``a1-parent``; E5-R03, D24): step 0 is ``reserve``:
the supervisor creates the Receipt's parent ``r-<hash>`` (its own, under its
delegated root), records it durably and returns its path for P2's
``HostConfig.CgroupParent``. ``register`` then needs that reservation and an
empty parent; ``started`` needs the process in ``<parent>/<container id>``;
the deadline is enforced on the parent. A parent that is not the supervisor's
own (e.g. recreated by root after a restart) cannot be enforced: it is
KILL_UNCONFIRMED and new work is refused. A reservation never registered is
removed after the start window (any process in it is killed first). Parents
are removed after release; a failed removal is counted (``cleanup_pending``)
and retried every tick.

Reserved parents (D30-01, D31): a process in a reserved parent (before its
registration) is stopped like a registered target's: the kill is recorded as a
request (``reserve_state`` KILL_REQUESTED with ``kill_at_ms`` and whether
``cgroup.kill`` was written -- a written kill is never a confirmation); it is
KILLED only when a successful read shows no process; still populated, or not
readable, ``confirm_ms`` after the request (or after a boot change) it is
KILL_UNCONFIRMED. From the first cycle that requests the stop (KILL_REQUESTED,
whether the kill was written or not, or the parent could not be read) until it
is confirmed, health is UNCONFIRMED_STOP and new work (reserve, register,
confirm_start) is refused (D32: ``confirm_ms`` is the confirmation deadline,
never a time in which new work is allowed; the same holds for a registered
target's KILL_REQUESTED). KILL_UNCONFIRMED ends ONLY by such a successful read
showing no process (then KILLED); a restart, a cleared error or a renamed
cgroup never ends it, and no request time is ever moved. A parent that held a
process is never registered; it is watched and removed after its start window
like any other. An EMPTY parent whose removal fails is clean-up only
(``cleanup_pending``), not an unconfirmed stop.

Start-up (D30-01): when it opens, an instance reads the state of every
restored target and reservation (read only). It accepts new work at once only
if every read succeeded and nothing runs where it may not; otherwise it
accepts nothing until an enforcement cycle has completed with every cgroup read
successful. A record that does not replay (an event for an
unknown target or reservation) is untrusted: FAIL_SAFE.

A lost cgroup is not a stopped one (D39-R02). cgroup v2 forbids rename(2),
and the kernel removes a cgroup only when no task and no live child cgroup is
left in it. So a path that is gone says only that the cgroup was EMPTY when it
was removed: its processes ended, or were MOVED to another cgroup (which needs
write access to a common ancestor: root or this user) -- the path alone never
tells which. Each read is one ``observe`` (the directory opened, its identity
-- the inode -- taken, ``cgroup.events`` read through that open directory):
``absent``, ``empty``, ``populated``, ``unreadable`` (also a change between
opening and reading), and, against the identity recorded at the reservation
(A1) or the start report, ``replaced`` (the same name, another cgroup) or
``foreign`` (not this user's). A stop, or the end of a target that may have
run, is confirmed only by:

1. an ``empty`` read of the SAME cgroup (its recorded identity, owned);
2. the end of every process recorded in it: its init process (pid and start
   time from the start report -- its PID namespace ends with it) and every
   process seen in it while its stop was requested (``members`` events); a
   pid that now holds another start time is another process; or
3. a new boot (no process of the old boot is left).

Without one of them a target known to have run (ATTACHED, or a requested or
unconfirmed kill) is KILL_UNCONFIRMED: new work is refused, across restarts,
and nothing about it is removed from the record. A CONFIRMED target (a start
not reported) keeps the earlier rule: a start that comes late finds no parent
of the supervisor's, and the one Docker recreates is ``foreign``. A
recreated cgroup of the same name is never the old one; it is not removed or
used by the supervisor.

Scope: normally only registered targets are touched. In FAIL_SAFE, every
sandbox-named cgroup directly under the delegated root (which holds Agent Core
sandboxes only). Nothing outside the delegated root, ever.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_core.types.ids import ReceiptId
from agent_core.types.supervisor import (
    DsHealth,
    DsRefusal,
    DsStatus,
    Registration,
    Reservation,
    TargetState,
    TargetView,
    parent_name,
    target_name,
)
from agent_core_supervisor.cgroups import (
    ABSENT,
    EMPTY,
    POPULATED,
    UNREADABLE,
    CgroupError,
    CgroupPort,
    Observation,
)
from agent_core_supervisor.record import SupervisorRecord, SupervisorRecordError

BootClock = Callable[[], tuple[str, int]]
S = TargetState
_RUN_ALLOWED = (S.CONFIRMED, S.ATTACHED)
_KILLING = (S.KILL_REQUESTED, S.KILL_UNCONFIRMED)
FOREIGN, REPLACED = "foreign", "replaced"  # D39-R02: the identity does not hold
_CLOSED = (S.KILLED, S.RELEASED, S.EXPIRED_UNSEEN)

# D59 (DL-1, option A; D57 6): a registration of this timing version is
# enforced from B = registration + deadline + grace (no positive margin), and
# its original final termination bound is H = B + FINAL_BOUND_MS. A record
# without ``timing`` keeps its stored ``deadline_boot_ms`` (B + the old margin):
# it is never rewritten.
TIMING_VERSION = 3  # D61 (D60-R05): B from the exact registration time (ns)
D59_TIMING = 2  # D59's records: B from the registration time truncated to ms
FINAL_BOUND_MS = 1_000
_MAX_LISTED = 64  # supporting facts: at most this many processes listed


def system_stamp_ns() -> int:
    """CLOCK_BOOTTIME in ns: the actual time of an operation (D58-01)."""
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


@dataclass
class _Dispatched:
    """D58-01, D58-03: a due target handled first in a cycle -- the observation
    the decision is based on, its times, and the identity-bound kill done then."""

    seen: str
    obs: Observation
    times: tuple[int, int]
    dispatch_ns: int
    members: tuple[list[list[int]], list[list[int]]] | None = None
    kill: dict[str, Any] | None = None


def system_boot_clock_ns() -> tuple[str, int]:
    """D61 (D60-R05): the boot clock without truncation (BOOTTIME ns)."""
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return boot_id, time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def system_boot_clock() -> tuple[str, int]:
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return boot_id, time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000


class DsRefusedError(Exception):
    def __init__(self, code: DsRefusal, detail: str = "") -> None:
        super().__init__(f"{code.value}{': ' + detail if detail else ''}")
        self.code = code


class Supervisor:
    def __init__(
        self,
        *,
        record: SupervisorRecord | None,
        record_error: str | None,
        cgroups: CgroupPort,
        instance_id: str,
        boot: BootClock = system_boot_clock,
        layout: str = "systemd",
        start_window_ms: int = 10_000,
        confirm_ms: int = 2_000,
        invocation: str | None = None,
        stamp: Callable[[], int] = system_stamp_ns,
        mono: Callable[[], float] = time.monotonic,
        diagnostic: Any = None,
        boot_ns: Callable[[], tuple[str, int]] | None = None,
    ) -> None:
        if layout != "a1-parent":
            target_name("0" * 64, layout)  # an unknown layout is refused at once
        self._record = record
        self.record_error = record_error  # set: untrusted (FAIL_SAFE)
        self.broken: str | None = None  # set: a write failed (no new work)
        self._cgroups = cgroups
        self._instance = instance_id
        self._boot = boot
        self._layout = layout
        self._start_window = start_window_ms
        self._confirm = confirm_ms
        self._stamp = stamp  # D58-01: actual operation times (BOOTTIME ns)
        # D61 (D60-R05): the registration time with full precision. Without
        # one, the boot clock's ms is exact by definition (test clocks).
        if boot_ns is None and boot is system_boot_clock:
            boot_ns = system_boot_clock_ns
        self._boot_ns = boot_ns
        self._mono = mono
        self._diag = diagnostic  # D59: the diagnostic record (L2 only; never read back)
        self._wake = threading.Event()  # D59: a registration re-plans the next wake-up
        self._period_started = mono()
        self._tick_wake_ns: int | None = None
        self._events = 0  # index of the next event in record_entries()
        self._attempts: dict[str, dict[str, Any]] = {}  # D58-02: kill attempts (this instance)
        self._removals: dict[str, str] = {}  # last reported removal outcome per target
        # D63 (D62-01): receipts this instance registered or reserved itself.
        # Only for them is this instance's memory a complete history of
        # what was seen and attempted: an earlier instance may have observed
        # members or attempted a kill it could not persist (its record broke).
        self._local: set[str] = set()
        # D41: systemd's id of this start of the unit ($INVOCATION_ID); a new
        # one only after the unit was stopped (its whole cgroup killed)
        self._invocation = invocation
        self._lock = threading.Lock()
        self._targets: dict[str, dict[str, Any]] = {}
        self._reserved: dict[str, dict[str, Any]] = {}  # A1: reserved, not yet registered
        # D112 (T07-F2): lookups without a walk over every registration. A
        # target name -> its receipt (registered or reserved), a container id
        # -> its receipt, and the registrations each cycle enforces: all but
        # the closed ones whose cgroup is gone (the same entry objects as in
        # ``_targets``). A retired one returns as soon as the delegated root
        # holds its name again (DS-03). Its state changes only by a release,
        # which ends with its parent absent (A1) or its scope gone: it stays
        # retired, as it would be retired again.
        self._by_target: dict[str, str] = {}
        self._by_container: dict[str, str] = {}
        self._live: dict[str, dict[str, Any]] = {}
        self.listing_error: str | None = None  # the last cycle's listing failure
        self._cleanup: dict[str, str] = {}  # A1: parent -> why its removal failed
        self._checked = False  # D30-01: a complete enforcement cycle has run
        self._cycle_errors = 0
        if record is not None:
            try:
                for index, event in enumerate(record.entries):
                    self._apply(event, index)
                self._events = len(record.entries)
            except (KeyError, TypeError, ValueError) as exc:
                self._targets.clear()
                self._reserved.clear()
                self._live.clear()
                self._by_target.clear()
                self._by_container.clear()
                self._record = None
                record.close()
                self.record_error = f"the record does not replay: {type(exc).__name__}"
        if self._record is None:
            self._fail_safe_kill()
        else:
            self._checked = self._startup_check()  # before anything can be served

    @staticmethod
    def initialize(record_path: Path, key: bytes) -> None:
        """The explicit first initialisation (``agent_core_supervisor init``)."""
        SupervisorRecord.create(record_path, key).close()

    @classmethod
    def open(
        cls,
        *,
        record_path: Path,
        key: bytes,
        cgroups: CgroupPort,
        instance_id: str,
        boot: BootClock = system_boot_clock,
        **kw: Any,
    ) -> Supervisor:
        """Never creates a record: a missing one is a lost one (FAIL_SAFE)."""
        try:
            record: SupervisorRecord | None = SupervisorRecord.open(record_path, key)
            error = None
        except (SupervisorRecordError, OSError, ValueError) as exc:
            record, error = None, f"{type(exc).__name__}: {exc}"
        return cls(
            record=record,
            record_error=error,
            cgroups=cgroups,
            instance_id=instance_id,
            boot=boot,
            **kw,
        )

    def close(self) -> None:
        with self._lock:
            if self._record is not None:
                self._record.close()
                self._record = None
                self.record_error = "closed"

    # ------------------------------------------------------------ state

    @property
    def _a1(self) -> bool:
        return self._layout == "a1-parent"

    @property
    def record_id(self) -> str | None:
        return getattr(self._record, "record_id", None)

    def attach_diagnostic(self, writer: Any) -> None:
        """D59: the diagnostic record (evidence only; never read back)."""
        with self._lock:
            self._diag = writer

    def record_entries(self) -> list[dict[str, Any]]:
        """The record's events (tests and E-5 evidence; no secrets in them)."""
        return [] if self._record is None else list(self._record.entries)

    @staticmethod
    def _episode(entry: dict[str, Any], before: str | None, after: str, index: int | None) -> None:
        """D58-02: the shutdown episode of an entry (in memory, rebuilt by the
        replay): it starts at the first KILL_REQUESTED, or at a KILL_UNCONFIRMED
        reached without one; ``index`` None: the event could not be recorded."""
        killing = (S.KILL_REQUESTED.value, S.KILL_UNCONFIRMED.value)
        intent = entry.get("_first_intent")
        if after == S.KILL_REQUESTED.value and before != after:
            entry["_episode"] = {"request_seq": index, "start_seq": index, "intent": intent}
        elif after == S.KILL_UNCONFIRMED.value and before not in killing:
            entry["_episode"] = {"request_seq": "none", "start_seq": index, "intent": intent}
        if after not in killing:
            entry.pop("_first_intent", None)  # a closed episode: the next starts afresh

    def _apply(self, event: dict[str, Any], index: int | None = None) -> None:
        if event["kind"] == "reserve":
            self._reserved[event["receipt_id"]] = dict(event)
            self._by_target[event["target"]] = event["receipt_id"]
        elif event["kind"] == "unreserve":
            self._reserved.pop(event["receipt_id"], None)
        elif event["kind"] == "reserve_state":  # D30-01
            r = self._reserved[event["receipt_id"]]
            before = r.get("kill_state")
            r.update(
                kill_state=S(event["state"]).value,
                **{k: v for k, v in event.items() if k.endswith("_ms") or k == "written"},
            )
            self._episode(r, before, r["kill_state"], index)
        elif event["kind"] == "register":
            self._reserved.pop(event["receipt_id"], None)
            entry = self._targets[event["receipt_id"]] = dict(event, state=S.REGISTERED.value)
            self._live[event["receipt_id"]] = entry
            self._by_target[event["target"]] = event["receipt_id"]
            self._by_container[event["container_id"]] = event["receipt_id"]
        elif event["kind"] == "members":  # D39-R02: processes seen in it
            entry = (self._reserved if event["reserved"] else self._targets)[event["receipt_id"]]
            entry.setdefault("members", []).extend([int(p), int(s)] for p, s in event["members"])
            if event.get("inits"):  # D41: a PID namespace's init among them
                entry["init_recorded"] = True
            if "intent" in event and "_first_intent" not in entry:
                # D61 (D60-R03): the first durable attempt intent of an episode
                entry["_first_intent"] = {
                    "seq": index,
                    "ns": event["intent"].get("intent_ns"),
                    "proven": event["intent"].get("first_attempt_proven") is True,
                }
        else:
            t = self._targets[event["receipt_id"]]
            before = t.get("state")
            t.update(
                state=event["state"],
                **{k: v for k, v in event.items() if k.endswith("_ms") or k == "cg_ino"},
            )
            if "init" in event:  # D39-R02: the init process's identity (start report)
                pid, start = event["init"]
                t.setdefault("members", []).append([int(pid), int(start)])
                t["init_recorded"] = True
            self._episode(t, before, str(t["state"]), index)

    def _write(self, event: dict[str, Any], *, durable: bool) -> int | None:
        """Apply in memory always (enforcement never loses what it holds); for
        a ``durable`` step (a registration, a start confirmation) a failed write
        is a refusal. Returns the event's index in ``record_entries()``, or None
        when it could not be recorded."""
        if self._record is None:
            raise DsRefusedError(DsRefusal.FAIL_SAFE, self.record_error or "")
        failed: str | None = self.broken
        index: int | None = None
        if failed is None:
            try:
                self._record.append(event)
                index, self._events = self._events, self._events + 1
            except OSError as exc:
                failed = self.broken = f"write failed: {exc}"
        self._apply(event, index)
        if failed is not None and durable:
            raise DsRefusedError(DsRefusal.RECORD_UNAVAILABLE, failed)
        return index

    def _set(
        self, receipt: str, state: TargetState, *, durable: bool = False, **extra: Any
    ) -> int | None:
        index = self._write(
            {"kind": "state", "receipt_id": receipt, "state": state.value, **extra}, durable=durable
        )
        if state is S.KILLED and "basis" in extra:
            # D58-01: when the confirmation's record became durable (its own
            # event cannot hold that time): the diagnostic record
            self._diagnose(
                "persisted",
                receipt_id=receipt,
                main_seq=index if index is not None else {"not_observed": "record_unavailable"},
                persisted_ns=self._stamp(),
            )
        return index

    def _boot_now(self) -> tuple[str, int] | None:
        try:
            return self._boot()
        except (OSError, ValueError):
            return None

    def _health(self) -> tuple[DsHealth, str | None]:
        if self._record is None:
            return DsHealth.FAIL_SAFE, self.record_error
        if self.broken is not None:
            return DsHealth.FAIL_SAFE, f"record broken: {self.broken}"
        reason = self._cgroups.unavailable()
        if reason is not None:
            return DsHealth.UNAVAILABLE, reason
        if self._boot_now() is None:
            return DsHealth.UNAVAILABLE, "no boot clock"
        if any(t["state"] == S.KILL_UNCONFIRMED.value for t in self._targets.values()):
            return DsHealth.UNCONFIRMED_STOP, "a kill is not confirmed"
        if self._reserved_unconfirmed():
            return DsHealth.UNCONFIRMED_STOP, "a kill in a reserved parent is not confirmed"
        # D32: a stop requested and not yet confirmed refuses new work from the
        # first cycle that found it; confirm_ms is the confirmation deadline,
        # never a time in which new work is allowed.
        if any(t["state"] == S.KILL_REQUESTED.value for t in self._targets.values()):
            return DsHealth.UNCONFIRMED_STOP, "a kill is requested and not yet confirmed"
        if any(r.get("kill_state") == S.KILL_REQUESTED.value for r in self._reserved.values()):
            return (
                DsHealth.UNCONFIRMED_STOP,
                "a kill in a reserved parent is requested and not yet confirmed",
            )
        if not self._checked:
            return DsHealth.UNAVAILABLE, "the first complete check has not run"
        return DsHealth.OK, None

    def _reserved_unconfirmed(self) -> int:
        return sum(r.get("kill_state") == S.KILL_UNCONFIRMED.value for r in self._reserved.values())

    def _require_ok(self) -> tuple[str, int]:
        health, reason = self._health()
        if health is not DsHealth.OK:
            raise DsRefusedError(DsRefusal(health.value), reason or "")
        boot = self._boot_now()
        assert boot is not None  # noqa: S101 (checked by _health)
        return boot

    def _view(self, receipt: str) -> TargetView:
        t = self._targets[receipt]
        state = S(t["state"])
        return TargetView(
            receipt_id=ReceiptId(receipt),
            container_id=t["container_id"],
            target=t["target"],
            state=state,
            stop_requested=state in (*_KILLING, S.KILLED),
            stop_confirmed=state is S.KILLED,
        )

    # ------------------------------------------------------------ the contract

    def status(self) -> DsStatus:
        with self._lock:
            health, reason = self._health()
            active = [t for t in self._targets.values() if S(t["state"]).active]
            return DsStatus(
                instance_id=self._instance,
                health=health,
                reason=reason,
                active=len(active),
                unconfirmed=sum(t["state"] == S.KILL_UNCONFIRMED.value for t in active)
                + self._reserved_unconfirmed(),
                cleanup_pending=len(self._cleanup),
            )

    def reserve(self, receipt_id: ReceiptId) -> Reservation:
        """A1 step 0: the Receipt's own parent cgroup, before its container exists."""
        receipt = str(receipt_id)
        if not self._a1:
            return Reservation(receipt_id=receipt_id, target=None, cgroup_parent=None)
        with self._lock:
            boot_id, now = self._require_ok()
            self._refuse_while_draining((boot_id, now))
            if receipt in self._targets or receipt in self._reserved:
                raise DsRefusedError(DsRefusal.DUPLICATE, "receipt already reserved")
            target = parent_name(receipt)
            location = self._cgroups.location()  # type: ignore[attr-defined]
            if location is None:
                raise DsRefusedError(DsRefusal.UNAVAILABLE, "the delegated root is not located")
            try:
                if self._cgroups.exists(target):
                    raise DsRefusedError(DsRefusal.STATE_MISMATCH, "the parent exists already")
                self._cgroups.create(target)  # type: ignore[attr-defined]
            except (CgroupError, OSError) as exc:
                raise DsRefusedError(DsRefusal.UNAVAILABLE, f"cannot reserve: {exc}") from exc
            made = self._cgroups.observe(target)  # D39-R02: its identity, from now on
            if made.status != EMPTY or made.owned is not True or made.ino is None:
                self._remove_parent(target, site="reserve_unidentified", receipt=receipt)
                raise DsRefusedError(DsRefusal.UNAVAILABLE, "the new parent cannot be identified")
            self._local.add(receipt)
            self._write(
                {
                    "kind": "reserve",
                    "receipt_id": receipt,
                    "target": target,
                    "cg_ino": made.ino,
                    **({"invocation": self._invocation} if self._invocation else {}),
                    "boot_id": boot_id,
                    "at_boot_ms": now,
                    "start_by_boot_ms": now + self._start_window,
                    "timing": TIMING_VERSION,
                },
                durable=True,
            )
            self._wake.set()
            return Reservation(
                receipt_id=receipt_id, target=target, cgroup_parent=f"{location}/{target}"
            )

    def _parent_empty(self, target: str, ino: int | None) -> bool:
        """D39-R02: the reserved cgroup itself (its identity), empty, no child."""
        return (
            self._look(target, ino) == EMPTY and not self._cgroups.children(target)  # type: ignore[attr-defined]
        )

    def _look(self, target: str, ino: int | None) -> str:
        return self._see(target, ino)[0]

    def _see(self, target: str, ino: int | None) -> tuple[str, Observation]:
        """D39-R02: one observation, checked against the recorded identity."""
        obs = self._cgroups.observe(target)
        if obs.status == ABSENT:
            return ABSENT, obs
        if self._a1 and obs.owned is False:
            return FOREIGN, obs
        if ino is not None and obs.ino is not None and obs.ino != ino:
            return REPLACED, obs
        return obs.status, obs

    def _may_have_run(self, state: TargetState) -> bool:
        """D39-R02, D41: a state in which a process may be or have been in the
        target. A1: from CONFIRMED (a start may be under way, its report not
        yet in), since the parent exists from the reservation on and only its
        removal by someone else makes it absent. The systemd layout: from
        ATTACHED (its scope exists only once Docker started it, so CONFIRMED
        and absent is its normal state before the start)."""
        if self._a1:
            return state in (S.CONFIRMED, S.ATTACHED, *_KILLING)
        return state in (S.ATTACHED, *_KILLING)

    def _ended(
        self, entry: dict[str, Any], boot: tuple[str, int] | None, *, absent: bool = False
    ) -> bool | None:
        """D39-R02, D41: True only with evidence that EVERY process that may
        have been in the cgroup has ended; False when a recorded one is alive;
        None when it cannot be told.

        1. A new boot: no process of the old boot is left.
        2. A recorded process still alive (same pid, same start time): not ended,
           whatever else holds.
        3. ``absent`` and the unit's stop in between: the cgroup was recorded
           by an EARLIER invocation of the unit, this invocation never saw it,
           and no loss of it was recorded before. A new invocation starts only
           after the unit was stopped, and the stop (KillMode=control-group)
           killed every process of its cgroup -- the delegated subtree
           included (D34, D38) -- before systemd removed it.
        4. Every recorded process ended, and among them a PID namespace's
           init (the container's, from the start report, or found in a list
           of its processes: ``NSpid`` ending in 1): the kernel ends every
           process of that namespace with its init (``zap_pid_ns_processes``),
           the children never recorded included. A list without an init
           proves only that the listed processes ended: not enough.

        The rest rests on A1 (``DEADLINE_SUPERVISOR_DESIGN.md`` 18): a cgroup
        is removed only when empty; a process leaves it only by its end or by a
        move that needs write access to a common ancestor's ``cgroup.procs``
        -- the container has none (enforced), root and this user make none
        (trusted, not enforced)."""
        return self._ended_why(entry, boot, absent=absent)[0]

    def _ended_why(
        self, entry: dict[str, Any], boot: tuple[str, int] | None, *, absent: bool = False
    ) -> tuple[bool | None, str, dict[str, Any]]:
        """``_ended`` with the branch that decided it and its supporting facts
        (D57 4.1; D59 G2). The order and every condition are ``_ended``'s:
        ``new_boot``, ``alive`` (False), ``read_error`` (None), ``unit_stop``,
        ``namespace_init``, ``none`` (None). The end of the recorded processes
        alone is only supporting evidence, never a branch of its own."""
        if boot is not None and boot[0] != entry["boot_id"]:
            return (
                True,
                "new_boot",
                {
                    "processes": {"not_applicable": "new_boot_precedes_process_check"},
                    "recorded_boot_id": entry["boot_id"],
                    "current_boot_id": boot[0],
                },
            )
        members = entry.get("members") or []
        checked: list[list[Any]] = []
        for pid, start in members:
            try:
                now_start = self._cgroups.start_of(pid)
            except (CgroupError, OSError):
                self._cycle_errors += 1
                return None, "read_error", {"processes": {"not_observed": "observation_error"}}
            if now_start == start:
                return False, "alive", {"alive": [pid, start]}
            checked.append([pid, start, now_start])
        support: dict[str, Any] = {
            "processes": checked[:_MAX_LISTED]
            if checked
            else {"not_applicable": "no_recorded_processes"},
            "processes_count": len(checked),
            "init_recorded": bool(entry.get("init_recorded")),
        }
        if (
            absent
            and self._invocation is not None
            and entry.get("invocation") not in (None, self._invocation)
            and not entry.get("_seen_here")
            and "lost_at_ms" not in entry
            and "foreign_at_ms" not in entry
        ):
            return (
                True,
                "unit_stop",
                {
                    **support,
                    "recorded_invocation": entry.get("invocation"),
                    "current_invocation": self._invocation,
                    "seen_by_this_invocation": False,
                    "prior_loss": False,
                },
            )
        if members and entry.get("init_recorded"):
            if entry.get("receipt_id") not in self._local:
                # D65 (D64-01): restored from the record. A member seen by an
                # earlier instance may never have been persisted (a failed
                # append, then a crash), and no later observation -- however
                # complete -- shows what was in the cgroup BEFORE it: a
                # complete CURRENT list is not a complete HISTORY. The
                # recorded init therefore never shows that every member
                # ended. Other confirmations (same-identity EMPTY, new boot,
                # unit stop) are unaffected; this one stays unconfirmed.
                return (
                    None,
                    "none",
                    {
                        **support,
                        "member_history": "continuity_unprovable_after_restart",
                        "current_list_complete": bool(entry.get("_listed_here")),
                    },
                )
            return True, "namespace_init", support
        return None, "none", support

    # ------------------------------------------------------------ D59: evidence (L2)

    def _diagnose(self, kind: str, **fields: Any) -> None:
        """A row for the diagnostic record: never blocks, never raises, never
        changes a decision (D58-05)."""
        if self._diag is None:
            return
        try:
            self._diag.submit(kind, **fields)
        except Exception:  # noqa: BLE001 -- evidence only: a failure is the writer's, counted there
            self._diag_failures = getattr(self, "_diag_failures", 0) + 1

    def _obs_doc(
        self, seen: str, obs: Observation, times: tuple[int, int] | None
    ) -> dict[str, Any]:
        """The observation a decision used (D57 4.1): what was seen and when."""
        doc: dict[str, Any] = {"state": seen}
        if times is None:
            doc["times"] = {"not_observed": "not_performed"}
        else:
            doc["start_ns"], doc["end_ns"] = times
        if seen == ABSENT:
            doc["ino"] = doc["owned"] = {"not_applicable": "absent_has_no_inode"}
        else:
            doc["ino"] = obs.ino if obs.ino is not None else {"not_observed": "observation_error"}
            if not self._a1:
                doc["owned"] = {"not_applicable": "layout_has_no_owner_check"}
            else:
                doc["owned"] = (
                    obs.owned if obs.owned is not None else {"not_observed": "observation_error"}
                )
        if obs.error:
            doc["error"] = str(obs.error)[:200]
        return doc

    def _basis(self, entry: dict[str, Any], site: str, **extra: Any) -> dict[str, Any]:
        boot = self._boot_now()
        return {
            "v": 1,
            "site": site,
            "target": entry.get("target"),
            "expected_ino": entry.get("cg_ino")
            if entry.get("cg_ino") is not None
            else {"not_applicable": "no_identity_recorded"},
            "boot_id": boot[0] if boot is not None else {"not_observed": "no_boot_clock"},
            "invocation": self._invocation or {"not_observed": "no_invocation"},
            **extra,
        }

    @staticmethod
    def _request_ref(entry: dict[str, Any]) -> dict[str, Any]:
        """D56-02, D58-02: the stop request of this shutdown episode, only when
        there is one; a KILLED without one names the event its episode began at."""
        episode = entry.get("_episode")
        if episode is None:
            return {"request": {"not_applicable": "no_stop_request"}}
        start = episode["start_seq"]
        start_ref = start if start is not None else {"not_observed": "record_unavailable"}
        intent = episode.get("intent")
        if intent is None or intent.get("seq") is None:
            first: dict[str, Any] = {"first_intent": {"not_observed": "no_durable_intent_recorded"}}
        elif not intent.get("proven"):
            # D63 (D62-01): an earlier, unrecorded attempt was possible
            first = {
                "first_intent": {"not_observed": "earlier_attempt_possible"},
                "earliest_recorded_intent_seq": intent["seq"],
            }
        else:
            first = {"first_intent_seq": intent["seq"], "first_intent_ns": intent["ns"]}
        if episode["request_seq"] == "none":
            return {
                "request": {"not_applicable": "no_stop_request"},
                "prior_state_seq": start_ref,
                **first,
            }
        return {"request_seq": start_ref, **first}

    def _timing_doc(self, entry: dict[str, Any]) -> dict[str, Any]:
        """B and H of a registration of the new timing (D57 6.2); the old ones
        have neither apart (D, G and the old margin are not recorded apart)."""
        if "deadline_boot_ms" not in entry:  # a reservation: its processes are never allowed
            return {"timing": {"not_applicable": "reservation_has_no_deadline"}}
        if entry.get("timing") == TIMING_VERSION:
            return {
                "timing": TIMING_VERSION,
                "enforce_from_boot_ns": entry["deadline_boot_ns"],
                "final_bound_boot_ns": entry["final_bound_boot_ns"],
            }
        if entry.get("timing") == D59_TIMING:  # D61: never given a precision it lacks
            return {"timing": {"not_applicable": "d59_ms_truncated_registration"}}
        return {"timing": {"not_applicable": "historical_timing"}}

    def _attempt_doc(self, receipt: str) -> dict[str, Any]:
        found = self._attempts.get(receipt)
        if found is None:
            return {"attempts": {"not_observed": "no_attempt_by_this_instance"}}
        return {"attempts": dict(found)}

    def _confirmed(
        self,
        receipt: str,
        entry: dict[str, Any],
        site: str,
        basis: str,
        obs: dict[str, Any],
        **extra: Any,
    ) -> dict[str, Any]:
        doc = self._basis(
            entry,
            site,
            confirmation_basis=basis,
            obs=obs,
            **self._request_ref(entry),
            **self._attempt_doc(receipt),
            **self._timing_doc(entry),
            **extra,
        )
        if basis == "same_cgroup_empty" and "end_ns" in obs:
            doc["u_term_ns"] = obs["end_ns"]  # D58-01: a conservative upper bound
        else:
            doc["u_term_ns"] = {"not_observed": "no_same_identity_empty_observation"}
        return doc

    def _see_timed(self, entry: dict[str, Any]) -> tuple[str, Observation, tuple[int, int]]:
        start = self._stamp()
        seen, obs = self._see_counted(entry["target"], entry)
        return seen, obs, (start, self._stamp())

    def _kill_timed(
        self, receipt: str, entry: dict[str, Any], obs: Observation, dispatch_ns: int
    ) -> dict[str, Any]:
        """D58-01, D58-02: the identity-bound kill with its own times; every
        attempt is counted (a failed one also goes to the diagnostic record)."""
        start = self._stamp()
        written = self._kill(entry, obs)
        done = self._stamp()
        found = self._attempts.setdefault(
            receipt, {"count": 0, "failed": 0, "first_start_ns": start}
        )
        found["count"] += 1
        found["last_return_ns"] = done
        if not written:
            found["failed"] += 1
            self._diagnose(
                "kill_attempt_failed",
                receipt_id=receipt,
                target=entry.get("target"),
                expected_ino=entry.get("cg_ino"),
                observed_ino=obs.ino,
                start_ns=start,
                return_ns=done,
            )
        return {
            "written": written,
            "dispatch_ns": dispatch_ns,
            "start_ns": start,
            "return_ns": done,
        }

    def _kill(self, entry: dict[str, Any], obs: Observation) -> bool:
        """D41: ``cgroup.kill`` only of the cgroup that was observed and is
        the recorded one (its identity; A1: owned) -- never by name alone."""
        ino = entry.get("cg_ino")
        if ino is None and (obs.owned is True or not self._a1):
            ino = obs.ino  # no identity recorded (an old record): the one just observed
        if ino is None:
            return False
        try:
            self._cgroups.kill_checked(entry["target"], int(ino))
        except (CgroupError, OSError):
            return False
        return True

    def _note_members(
        self, receipt: str, entry: dict[str, Any], obs: Observation, *, reserved: bool
    ) -> None:
        """D39-R02: keep the identity of every process seen in it (a complete
        list, or none). D41: and which of them is PID 1 of its own PID
        namespace (a container's init): only its end ends what was never seen."""
        found = self._read_members(entry, obs)
        if found is not None:
            self._record_members(receipt, found, reserved=reserved)

    def _read_members(
        self, entry: dict[str, Any], obs: Observation
    ) -> tuple[list[list[int]], list[list[int]]] | None:
        """The new members and the PID namespace inits among them, read (no
        write): D59 reads them before a dispatched kill and records them after
        it, so no fsync stands between a due target and its kill (D58-03)."""
        ino = entry.get("cg_ino")
        if ino is None and (obs.owned is True or not self._a1):
            ino = obs.ino
        if ino is None:
            return None  # D41: no identity, no list (it would be of a name, not of a cgroup)
        try:
            found = self._cgroups.members(entry["target"], int(ino))
        except (CgroupError, OSError):
            self._cycle_errors += 1
            return None
        # a complete CURRENT list read by this instance (D65: evidence of the
        # present membership only, never of the history before it)
        entry["_listed_here"] = True
        known = {(p, s) for p, s in entry.get("members") or []}
        new = [[p, s] for p, s in found if (p, s) not in known]
        inits = []
        for pid, start in new:
            try:
                if self._cgroups.pid_ns_init(pid) is True:
                    inits.append([pid, start])
            except (CgroupError, OSError):
                self._cycle_errors += 1
        return new, inits

    def _intent(
        self,
        receipt: str,
        found: tuple[list[list[int]], list[list[int]]] | None,
        *,
        reserved: bool,
        starts_episode: bool,
    ) -> None:
        """D61 (D60-R03, R04): BEFORE a kill, the members just seen are made
        durable, and -- when the kill starts a shutdown episode -- the intent
        to attempt it (a durable intent, not proof that the kill was made).
        An existing event kind with an additive field: older readers replay
        it unchanged. A crash after it and before the kill leaves the intent
        as the episode's earliest reference (a conservative J2 start)."""
        new, inits = found if found is not None else ([], [])
        if not starts_episode:
            if new:
                self._record_members(receipt, (new, inits), reserved=reserved)
            return
        self._write(
            {
                "kind": "members",
                "receipt_id": receipt,
                "reserved": reserved,
                "members": new,
                **({"inits": inits} if inits else {}),
                "intent": {
                    "intent_ns": self._stamp(),
                    "boot_id": (self._boot_now() or ("",))[0],
                    # D63 (D62-01): the first attempt of the episode only when
                    # this instance has watched the receipt from its start
                    "first_attempt_proven": receipt in self._local,
                },
            },
            durable=False,
        )

    def _record_members(
        self, receipt: str, found: tuple[list[list[int]], list[list[int]]], *, reserved: bool
    ) -> None:
        new, inits = found
        if not new:
            return
        self._write(
            {
                "kind": "members",
                "receipt_id": receipt,
                "reserved": reserved,
                "members": new,
                **({"inits": inits} if inits else {}),
            },
            durable=False,
        )

    def _entry_of(self, target: str) -> tuple[str, dict[str, Any]] | None:
        """D112 (T07-F2): the registration (else the reservation) that holds
        ``target``, from the index (a name belongs to one receipt: A1 derives
        it from the receipt, the systemd layout from a container id that is
        never registered twice)."""
        receipt = self._by_target.get(target)
        if receipt is None:
            return None
        entry = self._targets.get(receipt)
        if entry is None:
            entry = self._reserved.get(receipt)
        if entry is None or entry["target"] != target:
            return None
        return receipt, entry

    def _ino_of(self, target: str) -> int | None:
        found = self._entry_of(target)
        if found is None or found[1].get("cg_ino") is None:
            return None
        return int(found[1]["cg_ino"])

    def register(self, reg: Registration) -> TargetView:
        with self._lock:
            boot_id, now = self._require_ok()
            self._refuse_while_draining((boot_id, now))
            receipt = str(reg.receipt_id)
            if receipt in self._targets:
                raise DsRefusedError(DsRefusal.DUPLICATE, "receipt already registered")
            if reg.container_id in self._by_container:  # D112: the index
                raise DsRefusedError(DsRefusal.DUPLICATE, "container already registered")
            identity: dict[str, Any] = {}  # D39-R02: the reserved parent's identity
            if self._a1:
                reserved = self._reserved.get(receipt)
                if reserved is None or reserved["boot_id"] != boot_id:
                    raise DsRefusedError(DsRefusal.STATE_MISMATCH, "no reservation for it")
                if reserved.get("kill_state") is not None:  # D30-01
                    raise DsRefusedError(
                        DsRefusal.STATE_MISMATCH,
                        "the parent held a process before its registration",
                    )
                target = reserved["target"]
                try:
                    empty = self._parent_empty(target, reserved.get("cg_ino"))
                except (CgroupError, OSError):
                    empty = False
                if not empty:
                    raise DsRefusedError(DsRefusal.STATE_MISMATCH, "the parent is not empty")
                if "cg_ino" in reserved:
                    identity["cg_ino"] = reserved["cg_ino"]
            else:
                target = target_name(reg.container_id, self._layout)
                if self._cgroups.exists(target):
                    raise DsRefusedError(
                        DsRefusal.STATE_MISMATCH, "the target exists before its start"
                    )
            at_ns = self._registration_ns(boot_id, now)
            self._local.add(receipt)
            b_ns = at_ns + (reg.deadline_ms + reg.grace_ms) * 1_000_000
            self._write(
                {
                    "kind": "register",
                    "receipt_id": receipt,
                    "attempt_id": str(reg.attempt_id),
                    "container_id": reg.container_id,
                    "target": target,
                    "p2_instance": str(reg.p2_instance),
                    "boot_id": boot_id,
                    "at_boot_ms": now,
                    "start_by_boot_ms": now + self._start_window,
                    # D59/D61 (DL-1, option A): enforced from the EXACT B, no
                    # margin. The ms value is B rounded UP, so a cycle that
                    # sees now_ms (rounded down) >= it is never before B.
                    "at_boot_ns": at_ns,
                    "deadline_boot_ns": b_ns,
                    "final_bound_boot_ns": b_ns + FINAL_BOUND_MS * 1_000_000,
                    "deadline_boot_ms": -(-b_ns // 1_000_000),
                    "final_bound_boot_ms": -(-(b_ns + FINAL_BOUND_MS * 1_000_000) // 1_000_000),
                    "timing": TIMING_VERSION,
                    **identity,
                    **({"invocation": self._invocation} if self._invocation else {}),
                },
                durable=True,
            )
            self._wake.set()  # D59: the next wake-up may now be this one's B
            return self._view(receipt)

    def _known(self, receipt: ReceiptId) -> dict[str, Any]:
        t = self._targets.get(str(receipt))
        if t is None:
            raise DsRefusedError(DsRefusal.UNKNOWN_TARGET)
        return t

    def confirm_start(self, receipt: ReceiptId) -> TargetView:
        with self._lock:
            boot_id, now = self._require_ok()
            t = self._known(receipt)
            if t["state"] != S.REGISTERED.value or t["boot_id"] != boot_id:
                raise DsRefusedError(DsRefusal.STATE_MISMATCH, t["state"])
            if now > t["start_by_boot_ms"] or now >= t["deadline_boot_ms"]:
                self._set(
                    str(receipt),
                    S.EXPIRED_UNSEEN,
                    closed_at_ms=now,
                    basis=self._basis(
                        t,
                        "C2",
                        closure_basis="confirm_start_expired",
                        obs={"not_observed": "time_only_decision"},
                    ),
                )  # still watched
                raise DsRefusedError(DsRefusal.EXPIRED_BEFORE_START)
            if self._a1:
                try:
                    ready = self._parent_empty(t["target"], t.get("cg_ino"))
                except (CgroupError, OSError):
                    ready = False
                if not ready:
                    raise DsRefusedError(DsRefusal.STATE_MISMATCH, "the parent is not empty")
            elif self._cgroups.exists(t["target"]):
                raise DsRefusedError(DsRefusal.STATE_MISMATCH, "the target exists before its start")
            self._set(str(receipt), S.CONFIRMED, durable=True, confirmed_at_ms=now)
            # D112 (T07-F1): CONFIRMED may run, so its B now plans the next wake-up
            self._wake.set()
            return self._view(str(receipt))

    def started(self, receipt: ReceiptId, pid: int) -> TargetView:
        """After the start: the container's init process must be in the
        registered cgroup. Accepted even when unhealthy (a report)."""
        with self._lock:
            t = self._known(receipt)
            if t["state"] not in (S.CONFIRMED.value, S.ATTACHED.value):
                raise DsRefusedError(DsRefusal.STATE_MISMATCH, t["state"])
            try:
                if self._a1:
                    member = self._cgroups.contains(t["target"], pid, t["container_id"])
                else:
                    member = self._cgroups.contains(t["target"], pid)
            except (CgroupError, OSError):
                member = False
            if member is False:  # alive, in another cgroup: not supervised
                raise DsRefusedError(DsRefusal.NOT_A_MEMBER, "not the registered cgroup")
            if member and t["state"] == S.CONFIRMED.value:
                self._set(str(receipt), S.ATTACHED, **self._identity_at_start(t, pid))
                self._wake.set()  # D112 (T07-F1): re-plan the next wake-up
            # None: the process is already gone (finished); it stays CONFIRMED,
            # watched until released, like any start not seen.
            return self._view(str(receipt))

    def _identity_at_start(self, t: dict[str, Any], pid: int) -> dict[str, Any]:
        """D39-R02: the init process (pid, start time) and, when not yet known,
        the cgroup's identity. Unreadable: not recorded (then the end of the
        target can be shown only by a read of the cgroup itself, or a new boot)."""
        extra: dict[str, Any] = {}
        try:
            start = self._cgroups.start_of(pid)
        except (CgroupError, OSError):
            start = None
        if start is not None:
            extra["init"] = [pid, start]
        if t.get("cg_ino") is None:
            obs = self._cgroups.observe(t["target"])
            if obs.status in (EMPTY, POPULATED) and obs.ino is not None:
                extra["cg_ino"] = obs.ino
        return extra

    def release(self, receipt: ReceiptId) -> TargetView:
        with self._lock:
            t = self._known(receipt)
            state = S(t["state"])
            if state is not S.RELEASED:
                if state in _KILLING:  # D39-R02: only enforcement confirms a stop
                    raise DsRefusedError(DsRefusal.STILL_RUNNING, "its stop is not confirmed")
                started = self._stamp()
                seen, obs = self._see(t["target"], t.get("cg_ino"))
                times = (started, self._stamp())
                if seen in (POPULATED, UNREADABLE, FOREIGN, REPLACED):
                    raise DsRefusedError(DsRefusal.STILL_RUNNING, seen)
                closure: dict[str, Any] = {"closure_basis": "released_observed_empty"}
                if seen == ABSENT and self._may_have_run(state):
                    ended, branch, support = self._ended_why(t, self._boot_now(), absent=True)
                    if ended is not True:
                        raise DsRefusedError(DsRefusal.STILL_RUNNING, "its end is not shown")
                    closure = {
                        "closure_basis": "released_absent_ended",
                        "branch": branch,
                        "supporting": support,
                    }
                elif seen == ABSENT:  # D56-01: not able to have run; no inference needed
                    closure = {
                        "closure_basis": "released_absent_no_inference_required",
                        "state_before": state.value,
                    }
                self._set(
                    str(receipt),
                    S.RELEASED,
                    basis=self._basis(t, "C3", obs=self._obs_doc(seen, obs, times), **closure),
                )
            if self._a1:
                self._remove_parent(t["target"], site="release", receipt=str(receipt))
            return self._view(str(receipt))

    def _remove_parent(
        self, target: str, *, site: str = "cleanup_retry", receipt: str | None = None
    ) -> dict[str, Any]:
        """A1: remove a parent with nothing in it; a failure is kept (counted
        in the status) and retried by every tick, never dropped. D39-R02: only
        the supervisor's own cgroup (its recorded identity) is removed; one
        that replaced it is left alone (and stays counted)."""
        started = self._stamp()
        recorded = self._ino_of(target)
        outcome: dict[str, Any]
        try:
            seen, obs = self._see(target, recorded)
            ino = recorded if recorded is not None else (obs.ino if obs.owned else None)
            before = seen
            if seen == EMPTY and ino is not None:  # D41: only the identified one
                self._cgroups.remove_checked(target, ino)
                seen = self._look(target, recorded)
            if seen == ABSENT:
                self._cleanup.pop(target, None)
            elif seen in (FOREIGN, REPLACED):
                self._cleanup[target] = f"not the supervisor's cgroup ({seen}): left alone"
            if before == EMPTY and ino is not None and seen == ABSENT:
                result = "removed_by_ds"
            elif before == ABSENT:
                result = "absent_before"  # never evidence of who removed it (D56-03)
            else:
                result = f"left:{seen}"
            outcome = {"result": result, "seen_before": before, "seen_after": seen, "ino": ino}
        except (CgroupError, OSError) as exc:
            self._cleanup[target] = f"{type(exc).__name__}: {exc}"
            outcome = {"result": "failed", "error": f"{type(exc).__name__}: {exc}"[:200]}
        outcome.update(start_ns=started, return_ns=self._stamp())
        key = f"{outcome['result']}|{outcome.get('error', '')}"
        if site in ("release", "reserve_unidentified") or self._removals.get(target) != key:
            # D57 4.3 (R-a to R-d, R-e'): no main-record event carries these;
            # repeated identical outcomes of the retries are reported once
            self._removals[target] = key
            self._diagnose(
                "removal",
                site=site,
                target=target,
                receipt_id=receipt
                if receipt is not None
                else self._receipt_of(target) or {"not_applicable": "no_recorded_receipt"},
                expected_ino=recorded
                if recorded is not None
                else {"not_applicable": "no_identity_recorded"},
                boot_id=(self._boot_now() or ("", 0))[0] or {"not_observed": "no_boot_clock"},
                invocation=self._invocation or {"not_observed": "no_invocation"},
                main_ref={"not_applicable": "no_main_record_event"},
                **outcome,
            )
        return outcome

    def _receipt_of(self, target: str) -> str | None:
        found = self._entry_of(target)
        return None if found is None else found[0]

    # ------------------------------------------------------------ D59: drain (D58-04)

    def _old_format_open(self, boot: tuple[str, int] | None) -> list[str]:
        """Registrations and reservations of the historical timing that may
        still run under it (D57 6.7): any reservation without the new timing,
        and any registration without it that is not closed -- or closed as
        EXPIRED_UNSEEN before its stored deadline (a late start could still
        run until then). Entries of an earlier boot cannot run."""
        found = []
        for receipt, r in self._reserved.items():
            if r.get("timing") != TIMING_VERSION and (boot is None or r["boot_id"] == boot[0]):
                found.append(receipt)
        for receipt, t in self._targets.items():
            if t.get("timing") == TIMING_VERSION:
                continue
            if boot is not None and t["boot_id"] != boot[0]:
                continue
            state = S(t["state"])
            if state not in _CLOSED or (
                state is S.EXPIRED_UNSEEN and (boot is None or boot[1] < t["deadline_boot_ms"])
            ):
                found.append(receipt)
        return found

    def _registration_ns(self, boot_id: str, now_ms: int) -> int:
        """D61 (D60-R05): the registration time in ns. With the precise clock,
        never earlier than the ms the rest of the registration uses; with no
        precise clock, that ms is exact (test clocks only)."""
        if self._boot_ns is None:
            return now_ms * 1_000_000
        try:
            found_id, ns = self._boot_ns()
        except (OSError, ValueError) as exc:
            raise DsRefusedError(DsRefusal.UNAVAILABLE, "no precise boot clock") from exc
        if found_id != boot_id:
            raise DsRefusedError(DsRefusal.UNAVAILABLE, "the boot changed while registering")
        return max(ns, now_ms * 1_000_000)

    def _refuse_while_draining(self, boot: tuple[str, int]) -> None:
        """D58-04: no new-timing work while the historical one may still run
        (no mixed-format operation; the stored deadlines are never rewritten)."""
        if self._old_format_open(boot):
            raise DsRefusedError(
                DsRefusal.UNAVAILABLE, "historical-timing registrations are still draining"
            )

    def draining(self) -> list[str]:
        with self._lock:
            return self._old_format_open(self._boot_now())

    def view(self, receipt: ReceiptId) -> TargetView:
        with self._lock:
            self._known(receipt)
            return self._view(str(receipt))

    # ------------------------------------------------------------ enforcement

    def _fail_safe_kill(self) -> None:
        if self._cgroups.unavailable() is not None:
            return
        try:
            names = self._cgroups.targets()
        except (CgroupError, OSError):
            return
        for target in names:
            try:
                self._cgroups.kill(target)
            except (CgroupError, OSError):
                continue  # nothing is trusted; the next tick tries again

    def tick(self, woke_ns: int | None = None) -> None:
        """One enforcement cycle. D59: due targets first (``_dispatch_due``),
        then every target as before, each decided on the observation it was
        dispatched with; ``woke_ns``: when the enforcement thread woke."""
        self._period_started = self._mono()
        with self._lock:
            self._tick_wake_ns = woke_ns if woke_ns is not None else self._stamp()
            if self._record is None:
                self._fail_safe_kill()
                return
            self._cycle_errors = 0
            boot = self._boot_now()
            self._plan_cycle()
            dispatched = self._dispatch_due(boot)
            for receipt, t in list(self._live.items()):
                self._enforce(receipt, t, S(t["state"]), boot, dispatched.get(receipt))
            if self._a1:
                self._enforce_reservations(boot)
                for target in list(self._cleanup):
                    self._remove_parent(target, site="cleanup_retry")
                for t in list(self._live.values()):
                    if t["state"] in (S.RELEASED.value, S.KILLED.value):
                        self._remove_parent(t["target"], site="closed_target")
            if boot is not None and self._cycle_errors == 0 and self._cgroups.unavailable() is None:
                self._checked = True  # D30-01: every read of a complete cycle succeeded

    def _plan_cycle(self) -> None:
        """D112 (T07-F2): which registrations this cycle enforces, from ONE
        listing of the delegated root. A registration whose name is listed
        is enforced again (DS-03: a parent recreated by someone else, a
        container that runs again); a closed one (KILLED, RELEASED,
        EXPIRED_UNSEEN) whose name is not listed leaves the cycle (a failed
        removal is retried from ``_cleanup`` all the same). For such a one
        ``_enforce`` does nothing (absent, and no process can be in it:
        ``_may_have_run``), and on cgroup v2 a target can exist only as a
        directory of that root, which the listing shows. A listing that fails: every registration is
        enforced, as before D112 (closed side)."""
        try:
            names = self._cgroups.targets()
        except (CgroupError, OSError) as exc:
            self.listing_error = f"{type(exc).__name__}: {exc}"[:200]
            for receipt in self._targets:  # the fallback walks every registration
                self._live.setdefault(receipt, self._targets[receipt])
            return
        self.listing_error = None
        listed = set(names)
        for name in listed:
            found = self._entry_of(name)
            if found is not None and found[0] in self._targets:
                self._live.setdefault(found[0], found[1])
        for receipt, t in list(self._live.items()):
            if S(t["state"]) in _CLOSED and t["target"] not in listed and self._reported(t):
                del self._live[receipt]

    def _reported(self, t: dict[str, Any]) -> bool:
        """D112: a closed target leaves the cycle only once nothing more would
        be reported for it: A1 removes the parent of a KILLED or RELEASED one
        every cycle and reports a changed outcome (D57 4.3), so it stays until
        this instance has reported ``absent_before`` for it (later identical
        outcomes are not reported). The diagnostic record is unchanged."""
        if not self._a1 or t["state"] not in (S.RELEASED.value, S.KILLED.value):
            return True
        return self._removals.get(t["target"]) == "absent_before|"

    def _dispatch_due(self, boot: tuple[str, int] | None) -> dict[str, _Dispatched]:
        """D58-01, D58-03: every target whose deadline enforcement is due (a
        run state past its deadline, or a stop in progress), earliest deadline
        first, is observed and -- when a process is (or may be) there -- killed
        through its identity before any record is written in this cycle. Its
        members are read before the kill and recorded after it (D59: a crash
        in between loses only that list; the target stays unconfirmed or is
        read again). Nothing about the decision changes: ``_enforce`` decides
        on this same observation. Every due target is handled in every cycle,
        so one that keeps needing a kill never starves the others."""
        if boot is None:
            return {}
        due = []
        for receipt, t in self._live.items():
            state = S(t["state"])
            expired = boot[0] != t["boot_id"] or boot[1] >= t["deadline_boot_ms"]
            if state in _KILLING or (state in _RUN_ALLOWED and expired):
                due.append((t["deadline_boot_ms"], receipt))
        found: dict[str, _Dispatched] = {}
        for _, receipt in sorted(due):
            t = self._targets[receipt]
            state = S(t["state"])
            dispatch = self._stamp()
            seen, obs, times = self._see_timed(t)
            item = _Dispatched(seen, obs, times, dispatch)
            if seen in (POPULATED, UNREADABLE):  # unreadable: treated as running
                if seen == POPULATED:
                    item.members = self._read_members(t, obs)
                # D61 (D60-R03, R04): durable before the kill (safer, slower)
                self._intent(
                    receipt, item.members, reserved=False, starts_episode=state not in _KILLING
                )
                item.members = None  # recorded
                item.kill = self._kill_timed(receipt, t, obs, dispatch)
            found[receipt] = item
        return found

    def next_wait_s(self, period_s: float) -> float:
        """D59: how long the enforcement thread may sleep -- until the next
        period (counted from the start of the last cycle, not from its end) or
        the earliest B of a target that may run, whichever comes first. A
        boot clock in whole ms is rounded down, so a wake-up is never early in
        effect: a cycle that finds ``now < B`` does nothing to that target."""
        with self._lock:
            wait = period_s - (self._mono() - self._period_started)
            boot = self._boot_now()
            if boot is not None:
                for t in self._live.values():  # D112: run states are never retired
                    if S(t["state"]) in _RUN_ALLOWED and t["boot_id"] == boot[0]:
                        left = t["deadline_boot_ms"] - boot[1]
                        wait = min(wait, max(left, 0) / 1000 + 0.001)
            return max(0.0, wait)

    def wait_next(self, period_s: float) -> None:
        """Sleep until ``next_wait_s``, or until a registration re-plans it."""
        self._wake.clear()
        self._wake.wait(self.next_wait_s(period_s))

    def _startup_check(self) -> bool:
        """D30-01: True only when the restored state is known and needs nothing:
        every read succeeds, no reserved parent holds a process, and no target
        runs where it may not. Reads only; enforcement is the tick's."""
        if self._cgroups.unavailable() is not None:
            return False
        boot = self._boot_now()
        if boot is None:
            return False
        try:
            for r in self._reserved.values():
                if r.get("kill_state") not in (None, S.KILLED.value):
                    return False
                seen = self._look(r["target"], r.get("cg_ino"))
                if seen != ABSENT:
                    r["_seen_here"] = True
                if seen in (POPULATED, UNREADABLE):
                    return False
            for t in self._targets.values():
                state = S(t["state"])
                seen = self._look(t["target"], t.get("cg_ino"))
                if seen in (UNREADABLE, FOREIGN, REPLACED) or state in _KILLING:
                    return False
                expired = boot[0] != t["boot_id"] or boot[1] >= t["deadline_boot_ms"]
                if seen == POPULATED and (state not in _RUN_ALLOWED or expired):
                    return False
                if (
                    seen == ABSENT
                    and self._may_have_run(state)
                    and self._ended(t, boot, absent=True) is not True
                ):
                    return False  # D39-R02: gone, its end not shown
                if seen != ABSENT:
                    t["_seen_here"] = True
        except (CgroupError, OSError):
            return False
        return True

    def _enforce_reservations(self, boot: tuple[str, int] | None) -> None:
        """A reserved parent may hold nothing before its registration (D30-01):
        any process there is killed, the request recorded and confirmed by a
        read that shows it empty, else KILL_UNCONFIRMED after ``confirm_ms``.
        D39-R02: a parent that is gone, replaced or not its own while its stop
        is requested is confirmed only by the end of the processes seen in it
        (or a new boot). Only an empty parent of its own is removed after the
        start window, and only when nothing about it is unknown."""
        now = boot[1] if boot is not None else 0
        for receipt, r in list(self._reserved.items()):
            target = r["target"]
            same_boot = boot is not None and boot[0] == r["boot_id"]
            state = r.get("kill_state")
            stopping = state in (S.KILL_REQUESTED.value, S.KILL_UNCONFIRMED.value)
            seen, obs, times = self._see_timed(r)
            if seen in (ABSENT, FOREIGN, REPLACED):
                if stopping:
                    ended, branch, support = self._ended_why(r, boot, absent=seen == ABSENT)
                    if ended is True:
                        self._set_reserved(
                            receipt,
                            S.KILLED,
                            closed_at_ms=now,
                            confirmed_by="ended",
                            basis=self._confirmed(
                                receipt,
                                r,
                                "K6",
                                f"ended_{branch}",
                                self._obs_doc(seen, obs, times),
                                supporting=support,
                            ),
                        )
                    elif state == S.KILL_REQUESTED.value and (
                        now - r.get("kill_at_ms", now) >= self._confirm
                    ):
                        self._set_reserved(
                            receipt,
                            S.KILL_UNCONFIRMED,
                            unconfirmed_at_ms=now,
                            lost_at_ms=now,
                            identity=seen,
                            basis=self._basis(
                                r,
                                "reserved_lost",
                                obs=self._obs_doc(seen, obs, times),
                                ended={"result": ended, "branch": branch, "supporting": support},
                            ),
                        )
                    continue  # unknown: kept, refused, never removed
                if seen != ABSENT:  # not its own any more: never touched, watched to its window
                    if not same_boot or (boot is not None and boot[1] > r["start_by_boot_ms"]):
                        self._write(
                            {
                                "kind": "unreserve",
                                "receipt_id": receipt,
                                "removal": {"not_applicable": "not_own_cgroup", "seen": seen},
                            },
                            durable=False,
                        )
                    continue
            elif seen in (POPULATED, UNREADABLE):  # unreadable: cannot tell, treated as running
                found = self._read_members(r, obs) if seen == POPULATED else None
                self._intent(
                    receipt, found, reserved=True, starts_episode=state in (None, S.KILLED.value)
                )
                # D41: identity-bound, never by name alone
                kill = self._kill_timed(receipt, r, obs, self._stamp())
                written = kill["written"]
                if state in (None, S.KILLED.value):
                    self._attempts[receipt] = {
                        "count": 1,
                        "failed": 0 if written else 1,
                        "first_start_ns": kill["start_ns"],
                        "last_return_ns": kill["return_ns"],
                    }
                    self._set_reserved(
                        receipt,
                        S.KILL_REQUESTED,
                        kill_at_ms=now,
                        written=written,
                        basis=self._basis(
                            r, "reserved_request", obs=self._obs_doc(seen, obs, times), kill=kill
                        ),
                    )
                elif state == S.KILL_REQUESTED.value and (
                    not same_boot or now - r.get("kill_at_ms", now) >= self._confirm
                ):
                    self._set_reserved(
                        receipt,
                        S.KILL_UNCONFIRMED,
                        unconfirmed_at_ms=now,
                        basis=self._basis(
                            r,
                            "reserved_unconfirmed",
                            obs=self._obs_doc(seen, obs, times),
                            **self._attempt_doc(receipt),
                        ),
                    )
                continue
            elif stopping:  # EMPTY, its own: a read shows it empty
                self._set_reserved(
                    receipt,
                    S.KILLED,
                    closed_at_ms=now,
                    basis=self._confirmed(
                        receipt, r, "K7", "same_cgroup_empty", self._obs_doc(seen, obs, times)
                    ),
                )
            if not same_boot or (boot is not None and boot[1] > r["start_by_boot_ms"]):
                outcome = self._remove_parent(target, site="window_passed", receipt=receipt)
                if self._look(target, r.get("cg_ino")) == ABSENT:
                    self._write(
                        {"kind": "unreserve", "receipt_id": receipt, "removal": outcome},
                        durable=False,
                    )

    def _look_counted(self, target: str, ino: int | None) -> str:
        seen = self._look(target, ino)
        if seen == UNREADABLE:
            self._cycle_errors += 1
        return seen

    def _see_counted(self, target: str, entry: dict[str, Any]) -> tuple[str, Observation]:
        seen, obs = self._see(target, entry.get("cg_ino"))
        if seen == UNREADABLE:
            self._cycle_errors += 1
        if seen != ABSENT:
            entry["_seen_here"] = True  # D41: this invocation saw it
        return seen, obs

    def _set_reserved(self, receipt: str, state: TargetState, **extra: Any) -> None:
        index = self._write(
            {"kind": "reserve_state", "receipt_id": receipt, "state": state.value, **extra},
            durable=False,  # a failed write breaks the record (no new work); enforcement goes on
        )
        if state is S.KILLED and "basis" in extra:
            self._diagnose(
                "persisted",
                receipt_id=receipt,
                main_seq=index if index is not None else {"not_observed": "record_unavailable"},
                persisted_ns=self._stamp(),
            )

    def _enforce(
        self,
        receipt: str,
        t: dict[str, Any],
        state: TargetState,
        boot: tuple[str, int] | None,
        dispatched: _Dispatched | None = None,
    ) -> None:
        """The rules of each target (unchanged by D59, which adds what each
        decision was based on: D57 3-4). ``dispatched``: the observation and
        the kill of ``_dispatch_due`` in this cycle -- decided on as is, never
        observed or killed again."""
        same_boot = boot is not None and boot[0] == t["boot_id"]
        now = boot[1] if boot is not None else 0
        expired = not same_boot or now >= t["deadline_boot_ms"]
        if dispatched is None:
            dispatch_ns = self._stamp()
            seen, obs, times = self._see_timed(t)
        else:
            dispatch_ns = dispatched.dispatch_ns
            seen, obs, times = dispatched.seen, dispatched.obs, dispatched.times

        def seen_doc() -> dict[str, Any]:
            return self._obs_doc(seen, obs, times)

        if seen in (FOREIGN, REPLACED):
            # not the supervisor's own (e.g. recreated by root after a restart):
            # it cannot be enforced, and a read of it never confirms anything
            if state is not S.KILL_UNCONFIRMED:
                self._set(
                    receipt,
                    S.KILL_UNCONFIRMED,
                    foreign_at_ms=now,
                    identity=seen,
                    basis=self._basis(t, "identity_lost", obs=seen_doc()),
                )
            else:
                ended, branch, support = self._ended_why(t, boot)  # never the unit's stop
                if ended is True:
                    self._set(
                        receipt,
                        S.KILLED,
                        closed_at_ms=now,
                        confirmed_by="ended",
                        basis=self._confirmed(
                            receipt, t, "K5", f"ended_{branch}", seen_doc(), supporting=support
                        ),
                    )
                    self._attempts.pop(receipt, None)
            return
        inferred: tuple[str, dict[str, Any]] | None = None
        if seen == ABSENT and self._may_have_run(state):
            ended, branch, support = self._ended_why(t, boot, absent=True)
            if ended is not True:  # D39-R02: gone, and its end not shown
                if (
                    state is S.KILL_REQUESTED
                    and same_boot
                    and (now - t.get("kill_at_ms", now) < self._confirm)
                ):
                    return  # still within its confirmation time (new work is refused)
                if state is not S.KILL_UNCONFIRMED:
                    self._set(
                        receipt,
                        S.KILL_UNCONFIRMED,
                        lost_at_ms=now,
                        identity="alive-elsewhere"
                        if ended is False
                        else ("start-unknown" if state is S.CONFIRMED else "lost"),
                        basis=self._basis(
                            t,
                            "lost",
                            obs=seen_doc(),
                            ended={"result": ended, "branch": branch, "supporting": support},
                            **self._attempt_doc(receipt),
                        ),
                    )
                return
            inferred = (branch, support)
        populated = seen in (POPULATED, UNREADABLE)  # unreadable: treated as running
        allowed = state in _RUN_ALLOWED and not expired
        if not populated:
            if state in _KILLING and seen == ABSENT:
                assert inferred is not None  # noqa: S101 (_KILLING may have run)
                self._set(
                    receipt,
                    S.KILLED,
                    closed_at_ms=now,
                    confirmed_by="ended",
                    basis=self._confirmed(
                        receipt, t, "K2", f"ended_{inferred[0]}", seen_doc(), supporting=inferred[1]
                    ),
                )
                self._attempts.pop(receipt, None)
            elif state in _KILLING:
                self._set(
                    receipt,
                    S.KILLED,
                    closed_at_ms=now,
                    basis=self._confirmed(receipt, t, "K1", "same_cgroup_empty", seen_doc()),
                )
                self._attempts.pop(receipt, None)
            elif state in (S.REGISTERED, S.CONFIRMED, S.ATTACHED) and (
                expired or (state is not S.ATTACHED and now > t["start_by_boot_ms"])
            ):
                closure: dict[str, Any]
                if seen == EMPTY:
                    closure = {"closure_basis": "observed_empty"}
                elif inferred is not None:
                    closure = {
                        "closure_basis": "absent_ended",
                        "branch": inferred[0],
                        "supporting": inferred[1],
                    }
                else:  # D56-01: ABSENT where no process can have been
                    closure = {
                        "closure_basis": "absent_no_inference_required",
                        "state_before": state.value,
                    }
                self._set(
                    receipt,
                    S.EXPIRED_UNSEEN,
                    closed_at_ms=now,
                    basis=self._basis(t, "C1", obs=seen_doc(), **closure),
                )  # still watched
            return
        if allowed:
            if state is S.CONFIRMED and seen == POPULATED and not t.get("init_recorded"):
                # D41: running, its start not yet reported: keep who runs in it
                self._note_members(receipt, t, obs, reserved=False)
            return  # running within its deadline (CONFIRMED: the start is being reported)
        # A process where none may run: past the deadline, unconfirmed, late,
        # after a kill or a release. Kill it, then confirm.
        if dispatched is not None and dispatched.kill is not None:
            if dispatched.members is not None:
                self._record_members(receipt, dispatched.members, reserved=False)
            kill = dispatched.kill
        else:
            found = self._read_members(t, obs) if seen == POPULATED else None
            self._intent(receipt, found, reserved=False, starts_episode=state not in _KILLING)
            kill = self._kill_timed(receipt, t, obs, dispatch_ns)  # D41: identity-bound
        written = kill["written"]
        if state not in _KILLING:
            self._attempts[receipt] = {
                "count": 1,
                "failed": 0 if written else 1,
                "first_start_ns": kill["start_ns"],
                "last_return_ns": kill["return_ns"],
            }
            self._set(
                receipt,
                S.KILL_REQUESTED,
                kill_at_ms=now,
                written=written,
                basis=self._basis(
                    t,
                    "request",
                    obs=seen_doc(),
                    kill=kill,
                    wake_ns=self._tick_wake_ns,
                    **self._timing_doc(t),
                ),
            )
            return
        started = self._stamp()
        after, after_obs = self._see(t["target"], t.get("cg_ino"))
        if after == UNREADABLE:
            self._cycle_errors += 1
        after_doc = self._obs_doc(after, after_obs, (started, self._stamp()))
        if after == EMPTY:
            self._set(
                receipt,
                S.KILLED,
                closed_at_ms=now,
                basis=self._confirmed(receipt, t, "K3", "same_cgroup_empty", after_doc),
            )
            self._attempts.pop(receipt, None)
            return
        if after == ABSENT:
            ended, branch, support = self._ended_why(t, boot, absent=True)
            if ended is True:
                self._set(
                    receipt,
                    S.KILLED,
                    closed_at_ms=now,
                    basis=self._confirmed(
                        receipt, t, "K4", f"ended_{branch}", after_doc, supporting=support
                    ),
                )
                self._attempts.pop(receipt, None)
                return
        if state is S.KILL_REQUESTED and (
            not same_boot or now - t.get("kill_at_ms", now) >= self._confirm
        ):
            self._set(
                receipt,
                S.KILL_UNCONFIRMED,
                basis=self._basis(t, "unconfirmed", obs=after_doc, **self._attempt_doc(receipt)),
            )
