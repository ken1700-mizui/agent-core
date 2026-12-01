"""D59 (D58-04): the read-only check before the timing semantics change.

The new timing (D57 6, ``supervisor.TIMING_VERSION``) is used by new
registrations only once nothing of the historical timing can still run. This
check says READY only when all of these are shown, and NOT READY (with every
reason) otherwise -- including when any of them cannot be established:

1. Exclusion: no supervisor holds the record (its lock is free). The
   supervisor is the only way to admit work (``reserve``, ``register`` and
   ``confirm_start`` are its calls), so no request -- in flight or new -- can be
   admitted while this check holds the lock; a running supervisor is NOT READY.
2. The record verifies (chain, MACs, head) and replays; a partial last line
   (an unacknowledged write) is NOT READY: the supervisor settles it first.
3. No historical-timing registration or reservation may still run
   (``Supervisor._old_format_open``: not only the state label -- an
   EXPIRED_UNSEEN before its stored deadline counts as open).
4. The cgroups themselves: every recorded target and reservation reads
   ABSENT or EMPTY as its own (same identity), and no sandbox cgroup under the
   delegated root holds a process. A read that fails is NOT READY.

It writes nothing: the record is opened read-only (``SupervisorRecord.inspect``)
and replayed into an instance whose record refuses every write. The new
supervisor keeps refusing new-timing work while (3) holds
(``Supervisor._refuse_while_draining``), so the exclusion lasts through the
switch. Stored deadlines are never rewritten.
"""

from __future__ import annotations

import os
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from agent_core.types.supervisor import TargetState as S
from agent_core_supervisor.cgroups import ABSENT, EMPTY, CgroupError, CgroupPort
from agent_core_supervisor.record import (
    SupervisorRecord,
    SupervisorRecordBusyError,
    SupervisorRecordError,
    acquire_lock,
)
from agent_core_supervisor.supervisor import Supervisor

T = TypeVar("T")

# A1 parents that a running supervisor would still remove (cleanup pending)
_CLEANUP_STATES = (S.RELEASED, S.KILLED)


class _ReadOnlyRecord:
    def __init__(self, entries: list[dict[str, Any]]) -> None:
        self.entries = entries

    def append(self, event: dict[str, Any]) -> None:
        raise OSError("the transition check never writes")

    def close(self) -> None:
        pass


@dataclass(frozen=True)
class TransitionReport:
    """``ready``: the inspection found nothing open AND it ran under a lease
    that still excludes every supervisor. A standalone check (whose exclusion
    ends when it returns) is never ``ready``; its ``clear`` is a snapshot only."""

    ready: bool
    reasons: tuple[str, ...]
    open_entries: tuple[str, ...] = ()
    clear: bool = False
    lease_id: str | None = None


@dataclass(frozen=True)
class TransitionAuthorization:
    lease_id: str
    record_id: str
    nonce: str


class TransitionError(Exception):
    pass


class TransitionLease:
    """D61 (D60-R01), D63 (D62-02): exclusion established BEFORE the
    inspection and kept until ``release``. ``inspect``, ``authorize``,
    ``consume`` and ``release`` are serialized by one mutex: an authorization
    is a one-time nonce of THIS lease, given only while it is held after a
    clear inspection; ``consume`` runs the permitted operation while still
    holding both the mutex and the lease, so a release waits for it and a
    stale, replayed, released or foreign authorization permits nothing.
    This is the local contract only: a real deployment procedure (stopping
    the service, installing, starting) is not implemented or authorized."""

    def __init__(self, record_path: Path, key: bytes) -> None:
        self._path, self._key = record_path, key
        self._mutex = threading.Lock()
        self._fd: int | None = acquire_lock(record_path)  # raises when held
        self.lease_id = secrets.token_hex(8)
        self._last: TransitionReport | None = None
        self._record_id: str | None = None
        self._issued: set[str] = set()

    @property
    def held(self) -> bool:
        return self._fd is not None

    def inspect(
        self, cgroups: CgroupPort, *, layout: str, boot: Callable[[], tuple[str, int]]
    ) -> TransitionReport:
        with self._mutex:
            if self._fd is None:
                return TransitionReport(False, ("the lease was released: no exclusion",))
            self._issued.clear()  # a new inspection voids earlier authorizations
            try:
                record_id, entries, partial = SupervisorRecord.inspect_locked(self._path, self._key)
            except (SupervisorRecordError, OSError, ValueError) as exc:
                self._last = TransitionReport(False, (f"the record does not verify: {exc}",))
                return self._last
            self._record_id = record_id
            report = _inspect(entries, partial, cgroups, layout=layout, boot=boot)
            self._last = TransitionReport(
                report.clear,
                report.reasons,
                report.open_entries,
                clear=report.clear,
                lease_id=self.lease_id,
            )
            return self._last

    def authorize(self) -> TransitionAuthorization | None:
        with self._mutex:
            last = self._last
            if self._fd is None or last is None or not last.ready or self._record_id is None:
                return None
            nonce = secrets.token_hex(16)
            self._issued.add(nonce)
            return TransitionAuthorization(self.lease_id, self._record_id, nonce)

    def consume(self, authorization: TransitionAuthorization, operation: Callable[[], T]) -> T:
        """Run ``operation`` under this held lease, once per authorization."""
        with self._mutex:
            if self._fd is None:
                raise TransitionError("the lease was released")
            if (
                authorization.lease_id != self.lease_id
                or authorization.record_id != self._record_id
            ):
                raise TransitionError("an authorization of another lease or record")
            if authorization.nonce not in self._issued:
                raise TransitionError("a stale, replayed or unknown authorization")
            self._issued.discard(authorization.nonce)
            return operation()

    def release(self) -> None:
        with self._mutex:
            self._issued.clear()
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None

    def __enter__(self) -> TransitionLease:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()


def check_transition(
    record_path: Path,
    key: bytes,
    cgroups: CgroupPort,
    *,
    layout: str,
    boot: Callable[[], tuple[str, int]],
) -> TransitionReport:
    """A standalone SNAPSHOT (the ``check-transition`` command): inspected
    under a lease, but the lease ends when this returns, so it is never
    ``ready`` -- a switch needs a ``TransitionLease`` held throughout."""
    try:
        lease = TransitionLease(record_path, key)
    except SupervisorRecordBusyError:
        return TransitionReport(False, ("a supervisor holds the record: no exclusion",))
    except (SupervisorRecordError, OSError, ValueError) as exc:
        return TransitionReport(False, (f"the record cannot be locked: {exc}",))
    with lease:
        report = lease.inspect(cgroups, layout=layout, boot=boot)
    return TransitionReport(
        False,
        (*report.reasons, "snapshot only: the exclusion ended when the check returned"),
        report.open_entries,
        clear=report.clear,
    )


def _inspect(
    entries: list[dict[str, Any]],
    partial: bool,
    cgroups: CgroupPort,
    *,
    layout: str,
    boot: Callable[[], tuple[str, int]],
) -> TransitionReport:
    reasons: list[str] = []
    if partial:
        reasons.append("the record ends with an unacknowledged partial line")
    ds = Supervisor(
        record=_ReadOnlyRecord(entries),  # type: ignore[arg-type]
        record_error=None,
        cgroups=cgroups,
        instance_id="transition-check",
        boot=boot,
        layout=layout,
    )
    if ds.record_error is not None:
        return TransitionReport(False, (f"the record does not replay: {ds.record_error}",))
    try:
        now = boot()
    except (OSError, ValueError):
        return TransitionReport(False, ("no boot clock",))
    still = ds._old_format_open(now)
    if still:
        reasons.append(f"{len(still)} historical-timing entries may still run")
    entries_by_target = {
        **{t["target"]: (r, t) for r, t in ds._targets.items()},
        **{t["target"]: (r, t) for r, t in ds._reserved.items()},
    }
    try:
        for target, (receipt, entry) in sorted(entries_by_target.items()):
            seen = ds._look(target, entry.get("cg_ino"))
            if seen not in (ABSENT, EMPTY):
                reasons.append(f"{receipt}: its cgroup reads {seen}")
            elif seen == EMPTY and S(entry.get("state", S.RELEASED.value)) in _CLEANUP_STATES:
                reasons.append(f"{receipt}: its parent cgroup is still to be removed")
        for target in cgroups.targets():
            if cgroups.populated(target):
                reasons.append(f"sandbox cgroup {target} holds a process")
    except (CgroupError, OSError) as exc:
        reasons.append(f"a cgroup cannot be read: {type(exc).__name__}: {exc}")
    return TransitionReport(False, tuple(reasons), tuple(still), clear=not reasons)
