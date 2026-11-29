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
        margin_ms: int = 1_000,
        confirm_ms: int = 2_000,
        invocation: str | None = None,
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
        self._margin = margin_ms
        self._confirm = confirm_ms
        # D41: systemd's id of this start of the unit ($INVOCATION_ID); a new
        # one only after the unit was stopped (its whole cgroup killed)
        self._invocation = invocation
        self._lock = threading.Lock()
        self._targets: dict[str, dict[str, Any]] = {}
        self._reserved: dict[str, dict[str, Any]] = {}  # A1: reserved, not yet registered
        self._cleanup: dict[str, str] = {}  # A1: parent -> why its removal failed
        self._checked = False  # D30-01: a complete enforcement cycle has run
        self._cycle_errors = 0
        if record is not None:
            try:
                for event in record.entries:
                    self._apply(event)
            except (KeyError, TypeError, ValueError) as exc:
                self._targets.clear()
                self._reserved.clear()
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

    def record_entries(self) -> list[dict[str, Any]]:
        """The record's events (tests and E-5 evidence; no secrets in them)."""
        return [] if self._record is None else list(self._record.entries)

    def _apply(self, event: dict[str, Any]) -> None:
        if event["kind"] == "reserve":
            self._reserved[event["receipt_id"]] = dict(event)
        elif event["kind"] == "unreserve":
            self._reserved.pop(event["receipt_id"], None)
        elif event["kind"] == "reserve_state":  # D30-01
            self._reserved[event["receipt_id"]].update(
                kill_state=S(event["state"]).value,
                **{k: v for k, v in event.items() if k.endswith("_ms") or k == "written"},
            )
        elif event["kind"] == "register":
            self._reserved.pop(event["receipt_id"], None)
            self._targets[event["receipt_id"]] = dict(event, state=S.REGISTERED.value)
        elif event["kind"] == "members":  # D39-R02: processes seen in it
            entry = (self._reserved if event["reserved"] else self._targets)[event["receipt_id"]]
            entry.setdefault("members", []).extend([int(p), int(s)] for p, s in event["members"])
            if event.get("inits"):  # D41: a PID namespace's init among them
                entry["init_recorded"] = True
        else:
            t = self._targets[event["receipt_id"]]
            t.update(
                state=event["state"],
                **{k: v for k, v in event.items() if k.endswith("_ms") or k == "cg_ino"},
            )
            if "init" in event:  # D39-R02: the init process's identity (start report)
                pid, start = event["init"]
                t.setdefault("members", []).append([int(pid), int(start)])
                t["init_recorded"] = True

    def _write(self, event: dict[str, Any], *, durable: bool) -> None:
        """Apply in memory always (enforcement never loses what it holds); for
        a ``durable`` step (a registration, a start confirmation) a failed write
        is a refusal."""
        if self._record is None:
            raise DsRefusedError(DsRefusal.FAIL_SAFE, self.record_error or "")
        failed: str | None = self.broken
        if failed is None:
            try:
                self._record.append(event)
            except OSError as exc:
                failed = self.broken = f"write failed: {exc}"
        self._apply(event)
        if failed is not None and durable:
            raise DsRefusedError(DsRefusal.RECORD_UNAVAILABLE, failed)

    def _set(
        self, receipt: str, state: TargetState, *, durable: bool = False, **extra: Any
    ) -> None:
        self._write(
            {"kind": "state", "receipt_id": receipt, "state": state.value, **extra}, durable=durable
        )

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
                self._remove_parent(target)
                raise DsRefusedError(DsRefusal.UNAVAILABLE, "the new parent cannot be identified")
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
                },
                durable=True,
            )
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
        if boot is not None and boot[0] != entry["boot_id"]:
            return True
        members = entry.get("members") or []
        for pid, start in members:
            try:
                now_start = self._cgroups.start_of(pid)
            except (CgroupError, OSError):
                self._cycle_errors += 1
                return None
            if now_start == start:
                return False
        if (
            absent
            and self._invocation is not None
            and entry.get("invocation") not in (None, self._invocation)
            and not entry.get("_seen_here")
            and "lost_at_ms" not in entry
            and "foreign_at_ms" not in entry
        ):
            return True
        if members and entry.get("init_recorded"):
            return True
        return None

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
        ino = entry.get("cg_ino")
        if ino is None and (obs.owned is True or not self._a1):
            ino = obs.ino
        if ino is None:
            return  # D41: no identity, no list (it would be of a name, not of a cgroup)
        try:
            found = self._cgroups.members(entry["target"], int(ino))
        except (CgroupError, OSError):
            self._cycle_errors += 1
            return
        known = {(p, s) for p, s in entry.get("members") or []}
        new = [[p, s] for p, s in found if (p, s) not in known]
        if not new:
            return
        inits = []
        for pid, start in new:
            try:
                if self._cgroups.pid_ns_init(pid) is True:
                    inits.append([pid, start])
            except (CgroupError, OSError):
                self._cycle_errors += 1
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

    def _ino_of(self, target: str) -> int | None:
        for entry in (*self._targets.values(), *self._reserved.values()):
            if entry["target"] == target and entry.get("cg_ino") is not None:
                return int(entry["cg_ino"])
        return None

    def register(self, reg: Registration) -> TargetView:
        with self._lock:
            boot_id, now = self._require_ok()
            receipt = str(reg.receipt_id)
            if receipt in self._targets:
                raise DsRefusedError(DsRefusal.DUPLICATE, "receipt already registered")
            if any(t["container_id"] == reg.container_id for t in self._targets.values()):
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
                    "deadline_boot_ms": now + reg.deadline_ms + reg.grace_ms + self._margin,
                    **identity,
                    **({"invocation": self._invocation} if self._invocation else {}),
                },
                durable=True,
            )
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
                self._set(str(receipt), S.EXPIRED_UNSEEN, closed_at_ms=now)  # still watched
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
                seen = self._look(t["target"], t.get("cg_ino"))
                if seen in (POPULATED, UNREADABLE, FOREIGN, REPLACED):
                    raise DsRefusedError(DsRefusal.STILL_RUNNING, seen)
                if (
                    seen == ABSENT
                    and self._may_have_run(state)
                    and self._ended(t, self._boot_now(), absent=True) is not True
                ):
                    raise DsRefusedError(DsRefusal.STILL_RUNNING, "its end is not shown")
                self._set(str(receipt), S.RELEASED)
            if self._a1:
                self._remove_parent(t["target"])
            return self._view(str(receipt))

    def _remove_parent(self, target: str) -> None:
        """A1: remove a parent with nothing in it; a failure is kept (counted
        in the status) and retried by every tick, never dropped. D39-R02: only
        the supervisor's own cgroup (its recorded identity) is removed; one
        that replaced it is left alone (and stays counted)."""
        try:
            recorded = self._ino_of(target)
            seen, obs = self._see(target, recorded)
            ino = recorded if recorded is not None else (obs.ino if obs.owned else None)
            if seen == EMPTY and ino is not None:  # D41: only the identified one
                self._cgroups.remove_checked(target, ino)
                seen = self._look(target, recorded)
            if seen == ABSENT:
                self._cleanup.pop(target, None)
            elif seen in (FOREIGN, REPLACED):
                self._cleanup[target] = f"not the supervisor's cgroup ({seen}): left alone"
        except (CgroupError, OSError) as exc:
            self._cleanup[target] = f"{type(exc).__name__}: {exc}"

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

    def tick(self) -> None:
        """One enforcement cycle (the service runs it every second)."""
        with self._lock:
            if self._record is None:
                self._fail_safe_kill()
                return
            self._cycle_errors = 0
            boot = self._boot_now()
            for receipt, t in list(self._targets.items()):
                self._enforce(receipt, t, S(t["state"]), boot)
            if self._a1:
                self._enforce_reservations(boot)
                for target in list(self._cleanup):
                    self._remove_parent(target)
                for t in self._targets.values():
                    if t["state"] in (S.RELEASED.value, S.KILLED.value):
                        self._remove_parent(t["target"])
            if boot is not None and self._cycle_errors == 0 and self._cgroups.unavailable() is None:
                self._checked = True  # D30-01: every read of a complete cycle succeeded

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
            seen, obs = self._see_counted(target, r)
            if seen in (ABSENT, FOREIGN, REPLACED):
                if stopping:
                    if self._ended(r, boot, absent=seen == ABSENT) is True:
                        self._set_reserved(
                            receipt, S.KILLED, closed_at_ms=now, confirmed_by="ended"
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
                        )
                    continue  # unknown: kept, refused, never removed
                if seen != ABSENT:  # not its own any more: never touched, watched to its window
                    if not same_boot or (boot is not None and boot[1] > r["start_by_boot_ms"]):
                        self._write({"kind": "unreserve", "receipt_id": receipt}, durable=False)
                    continue
            elif seen in (POPULATED, UNREADABLE):  # unreadable: cannot tell, treated as running
                if seen == POPULATED:
                    self._note_members(receipt, r, obs, reserved=True)
                written = self._kill(r, obs)  # D41: identity-bound, never by name alone
                if state in (None, S.KILLED.value):
                    self._set_reserved(receipt, S.KILL_REQUESTED, kill_at_ms=now, written=written)
                elif state == S.KILL_REQUESTED.value and (
                    not same_boot or now - r.get("kill_at_ms", now) >= self._confirm
                ):
                    self._set_reserved(receipt, S.KILL_UNCONFIRMED, unconfirmed_at_ms=now)
                continue
            elif stopping:  # EMPTY, its own: a read shows it empty
                self._set_reserved(receipt, S.KILLED, closed_at_ms=now)
            if not same_boot or (boot is not None and boot[1] > r["start_by_boot_ms"]):
                self._remove_parent(target)
                if self._look(target, r.get("cg_ino")) == ABSENT:
                    self._write({"kind": "unreserve", "receipt_id": receipt}, durable=False)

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
        self._write(
            {"kind": "reserve_state", "receipt_id": receipt, "state": state.value, **extra},
            durable=False,  # a failed write breaks the record (no new work); enforcement goes on
        )

    def _enforce(
        self, receipt: str, t: dict[str, Any], state: TargetState, boot: tuple[str, int] | None
    ) -> None:
        same_boot = boot is not None and boot[0] == t["boot_id"]
        now = boot[1] if boot is not None else 0
        expired = not same_boot or now >= t["deadline_boot_ms"]
        seen, obs = self._see_counted(t["target"], t)
        if seen in (FOREIGN, REPLACED):
            # not the supervisor's own (e.g. recreated by root after a restart):
            # it cannot be enforced, and a read of it never confirms anything
            if state is not S.KILL_UNCONFIRMED:
                self._set(receipt, S.KILL_UNCONFIRMED, foreign_at_ms=now, identity=seen)
            elif self._ended(t, boot) is True:  # never the unit's stop: it may be new
                self._set(receipt, S.KILLED, closed_at_ms=now, confirmed_by="ended")
            return
        if seen == ABSENT and self._may_have_run(state):
            ended = self._ended(t, boot, absent=True)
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
                    )
                return
        populated = seen in (POPULATED, UNREADABLE)  # unreadable: treated as running
        allowed = state in _RUN_ALLOWED and not expired
        if not populated:
            if state in _KILLING and seen == ABSENT:
                self._set(receipt, S.KILLED, closed_at_ms=now, confirmed_by="ended")
            elif state in _KILLING:
                self._set(receipt, S.KILLED, closed_at_ms=now)
            elif state in (S.REGISTERED, S.CONFIRMED, S.ATTACHED) and (
                expired or (state is not S.ATTACHED and now > t["start_by_boot_ms"])
            ):
                self._set(receipt, S.EXPIRED_UNSEEN, closed_at_ms=now)  # still watched
            return
        if allowed:
            if state is S.CONFIRMED and seen == POPULATED and not t.get("init_recorded"):
                # D41: running, its start not yet reported: keep who runs in it
                self._note_members(receipt, t, obs, reserved=False)
            return  # running within its deadline (CONFIRMED: the start is being reported)
        # A process where none may run: past the deadline, unconfirmed, late,
        # after a kill or a release. Kill it, then confirm.
        if seen == POPULATED:
            self._note_members(receipt, t, obs, reserved=False)
        written = self._kill(t, obs)  # D41: identity-bound, never by name alone
        if state not in _KILLING:
            self._set(receipt, S.KILL_REQUESTED, kill_at_ms=now, written=written)
            return
        after = self._look_counted(t["target"], t.get("cg_ino"))
        if after == EMPTY or (after == ABSENT and self._ended(t, boot, absent=True) is True):
            self._set(receipt, S.KILLED, closed_at_ms=now)
        elif state is S.KILL_REQUESTED and (
            not same_boot or now - t.get("kill_at_ms", now) >= self._confirm
        ):
            self._set(receipt, S.KILL_UNCONFIRMED)
