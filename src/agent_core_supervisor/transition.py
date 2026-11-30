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

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_core_supervisor.cgroups import ABSENT, EMPTY, CgroupError, CgroupPort
from agent_core_supervisor.record import (
    SupervisorRecord,
    SupervisorRecordBusyError,
    SupervisorRecordError,
)
from agent_core_supervisor.supervisor import Supervisor


class _ReadOnlyRecord:
    def __init__(self, entries: list[dict[str, Any]]) -> None:
        self.entries = entries

    def append(self, event: dict[str, Any]) -> None:
        raise OSError("the transition check never writes")

    def close(self) -> None:
        pass


@dataclass(frozen=True)
class TransitionReport:
    ready: bool
    reasons: tuple[str, ...]
    open_entries: tuple[str, ...] = ()


def check_transition(
    record_path: Path,
    key: bytes,
    cgroups: CgroupPort,
    *,
    layout: str,
    boot: Callable[[], tuple[str, int]],
) -> TransitionReport:
    try:
        _, entries, partial = SupervisorRecord.inspect(record_path, key)
    except SupervisorRecordBusyError:
        return TransitionReport(False, ("a supervisor holds the record: no exclusion",))
    except (SupervisorRecordError, OSError, ValueError) as exc:
        return TransitionReport(False, (f"the record does not verify: {exc}",))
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
        for target in cgroups.targets():
            if cgroups.populated(target):
                reasons.append(f"sandbox cgroup {target} holds a process")
    except (CgroupError, OSError) as exc:
        reasons.append(f"a cgroup cannot be read: {type(exc).__name__}: {exc}")
    return TransitionReport(not reasons, tuple(reasons), tuple(still))
