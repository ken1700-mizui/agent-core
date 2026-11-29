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
from agent_core_supervisor.cgroups import CgroupError, CgroupPort
from agent_core_supervisor.record import SupervisorRecord, SupervisorRecordError

BootClock = Callable[[], tuple[str, int]]
S = TargetState
_RUN_ALLOWED = (S.CONFIRMED, S.ATTACHED)
_KILLING = (S.KILL_REQUESTED, S.KILL_UNCONFIRMED)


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
        else:
            self._targets[event["receipt_id"]].update(
                state=event["state"], **{k: v for k, v in event.items() if k.endswith("_ms")}
            )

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
            self._write(
                {
                    "kind": "reserve",
                    "receipt_id": receipt,
                    "target": target,
                    "boot_id": boot_id,
                    "at_boot_ms": now,
                    "start_by_boot_ms": now + self._start_window,
                },
                durable=True,
            )
            return Reservation(
                receipt_id=receipt_id, target=target, cgroup_parent=f"{location}/{target}"
            )

    def _parent_empty(self, target: str) -> bool:
        return (
            self._cgroups.exists(target)
            and self._cgroups.owned(target)  # type: ignore[attr-defined]
            and not self._cgroups.children(target)  # type: ignore[attr-defined]
            and not self._cgroups.populated(target)
        )

    def register(self, reg: Registration) -> TargetView:
        with self._lock:
            boot_id, now = self._require_ok()
            receipt = str(reg.receipt_id)
            if receipt in self._targets:
                raise DsRefusedError(DsRefusal.DUPLICATE, "receipt already registered")
            if any(t["container_id"] == reg.container_id for t in self._targets.values()):
                raise DsRefusedError(DsRefusal.DUPLICATE, "container already registered")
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
                    empty = self._parent_empty(target)
                except (CgroupError, OSError):
                    empty = False
                if not empty:
                    raise DsRefusedError(DsRefusal.STATE_MISMATCH, "the parent is not empty")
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
                    ready = self._parent_empty(t["target"])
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
                self._set(str(receipt), S.ATTACHED)
            # None: the process is already gone (finished); it stays CONFIRMED,
            # watched until released, like any start not seen.
            return self._view(str(receipt))

    def release(self, receipt: ReceiptId) -> TargetView:
        with self._lock:
            t = self._known(receipt)
            if t["state"] != S.RELEASED.value:
                if self._cgroups.exists(t["target"]) and self._cgroups.populated(t["target"]):
                    raise DsRefusedError(DsRefusal.STILL_RUNNING)
                self._set(str(receipt), S.RELEASED)
            if self._a1:
                self._remove_parent(t["target"])
            return self._view(str(receipt))

    def _remove_parent(self, target: str) -> None:
        """A1: remove a parent with nothing in it; a failure is kept (counted
        in the status) and retried by every tick, never dropped."""
        try:
            if self._cgroups.exists(target) and not self._cgroups.populated(target):
                self._cgroups.remove(target)  # type: ignore[attr-defined]
            if not self._cgroups.exists(target):
                self._cleanup.pop(target, None)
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
                if self._cgroups.exists(r["target"]) and self._cgroups.populated(r["target"]):
                    return False
            for t in self._targets.values():
                state = S(t["state"])
                exists = self._cgroups.exists(t["target"])
                if self._a1 and exists and not self._cgroups.owned(t["target"]):  # type: ignore[attr-defined]
                    return False
                expired = boot[0] != t["boot_id"] or boot[1] >= t["deadline_boot_ms"]
                running = exists and self._cgroups.populated(t["target"])
                if running and (state not in _RUN_ALLOWED or expired):
                    return False
                if state in _KILLING:
                    return False
        except (CgroupError, OSError):
            return False
        return True

    def _enforce_reservations(self, boot: tuple[str, int] | None) -> None:
        """A reserved parent may hold nothing before its registration (D30-01):
        any process there is killed, the request recorded and confirmed by a
        read that shows it empty, else KILL_UNCONFIRMED after ``confirm_ms``.
        Only an empty parent is removed after the start window."""
        now = boot[1] if boot is not None else 0
        for receipt, r in list(self._reserved.items()):
            target = r["target"]
            same_boot = boot is not None and boot[0] == r["boot_id"]
            state = r.get("kill_state")
            try:
                populated = self._cgroups.exists(target) and self._cgroups.populated(target)
            except (CgroupError, OSError):
                self._cycle_errors += 1
                populated = True  # cannot tell: treated as running
            if populated:
                try:
                    self._cgroups.kill(target)
                    written = True
                except (CgroupError, OSError):
                    written = False
                if state in (None, S.KILLED.value):
                    self._set_reserved(receipt, S.KILL_REQUESTED, kill_at_ms=now, written=written)
                elif state == S.KILL_REQUESTED.value and (
                    not same_boot or now - r.get("kill_at_ms", now) >= self._confirm
                ):
                    self._set_reserved(receipt, S.KILL_UNCONFIRMED, unconfirmed_at_ms=now)
                continue
            if state in (S.KILL_REQUESTED.value, S.KILL_UNCONFIRMED.value):
                self._set_reserved(receipt, S.KILLED, closed_at_ms=now)  # a read shows it empty
            if not same_boot or (boot is not None and boot[1] > r["start_by_boot_ms"]):
                self._remove_parent(target)
                if not self._cgroups.exists(target):
                    self._write({"kind": "unreserve", "receipt_id": receipt}, durable=False)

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
        if self._a1 and state is not S.KILL_UNCONFIRMED:
            try:
                foreign = self._cgroups.exists(t["target"]) and not self._cgroups.owned(  # type: ignore[attr-defined]
                    t["target"]
                )
            except (CgroupError, OSError):
                self._cycle_errors += 1
                foreign = True
            if foreign:  # not the supervisor's own: it cannot be enforced
                self._set(receipt, S.KILL_UNCONFIRMED, foreign_at_ms=now)
                return
        try:
            populated = self._cgroups.exists(t["target"]) and self._cgroups.populated(t["target"])
        except (CgroupError, OSError):
            self._cycle_errors += 1
            populated = True  # cannot tell: treated as running
        allowed = state in _RUN_ALLOWED and not expired
        if not populated:
            if state in _KILLING:
                self._set(receipt, S.KILLED, closed_at_ms=now)
            elif state in (S.REGISTERED, S.CONFIRMED, S.ATTACHED) and (
                expired or (state is not S.ATTACHED and now > t["start_by_boot_ms"])
            ):
                self._set(receipt, S.EXPIRED_UNSEEN, closed_at_ms=now)  # still watched
            return
        if allowed:
            return  # running within its deadline (CONFIRMED: the start is being reported)
        # A process where none may run: past the deadline, unconfirmed, late,
        # after a kill or a release. Kill it, then confirm.
        try:
            self._cgroups.kill(t["target"])
            written = True
        except (CgroupError, OSError):
            written = False
        if state not in _KILLING:
            self._set(receipt, S.KILL_REQUESTED, kill_at_ms=now, written=written)
            return
        try:
            gone = not self._cgroups.populated(t["target"])
        except (CgroupError, OSError):
            self._cycle_errors += 1
            gone = False
        if gone:
            self._set(receipt, S.KILLED, closed_at_ms=now)
        elif state is S.KILL_REQUESTED and (
            not same_boot or now - t.get("kill_at_ms", now) >= self._confirm
        ):
            self._set(receipt, S.KILL_UNCONFIRMED)
