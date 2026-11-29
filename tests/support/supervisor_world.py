"""The Deadline Supervisor in tests (S-R01, D20): the real ``Supervisor`` with a
fake cgroup port. ``SandboxCgroups`` sees FakeSandbox's running containers as
populated cgroups and kills them as ``cgroup.kill`` would (even programs that
ignore signals), except targets marked ``resist`` (to test unconfirmed kills).
``DirCgroups`` emulates the cgroup v2 files in a temporary directory for the
real ``CgroupV2`` port (with its cgroup2 check replaced).

D39-R02: both fakes answer ``observe`` (one read: absent, empty, populated or
unreadable, with the cgroup's identity), ``members`` (the processes in it) and
``start_of`` (a process's start time). A fake process's start time is 1 while
it runs; ``moved`` containers left their cgroup alive (its path is gone, the
process is not); ``recreate`` makes another cgroup of the same name.

D41: ``kill_checked`` and ``remove_checked`` act only on the cgroup of the
given identity (``swap`` replaces a cgroup right between the check and the
act); ``pid_ns_init`` tells a container's init; ``extra`` holds other
processes in a parent (not namespace inits), ``outside`` the ones moved out."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_core.types.sandbox import SandboxState
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid
from agent_core_supervisor.cgroups import (
    ABSENT,
    EMPTY,
    POPULATED,
    UNREADABLE,
    CgroupError,
    Observation,
)
from agent_core_supervisor.supervisor import Supervisor

DS_KEY = b"synthetic deadline supervisor key, test only"


@dataclass
class SandboxCgroups:
    sandbox: FakeSandbox
    resist: set[str] = field(default_factory=set)
    extra: dict[str, bool] = field(default_factory=dict)  # target -> populated (not a sandbox)
    kills: list[str] = field(default_factory=list)
    reason: str | None = None
    foreign_pid: bool = False  # the container's process is in another cgroup
    unreadable: set[str] = field(default_factory=set)  # D39-R02: observe fails

    def _container(self, target: str) -> Any:
        for receipt, container in self.sandbox.containers.items():
            cid = container_id_of(receipt)
            if target in (cid, f"docker-{cid}.scope"):
                return container
        return None

    def unavailable(self) -> str | None:
        return self.reason

    def exists(self, target: str) -> bool:
        c = self._container(target)
        return target in self.extra or (c is not None and c.state is SandboxState.RUNNING)

    def populated(self, target: str) -> bool:
        if target in self.extra:
            return self.extra[target]
        return self.exists(target)

    def kill(self, target: str) -> None:
        self.kills.append(target)
        if target in self.resist:
            return
        if target in self.extra:
            self.extra[target] = False
            return
        c = self._container(target)
        if c is not None and c.state is SandboxState.RUNNING:
            c.state = SandboxState.STOPPED

    def observe(self, target: str) -> Observation:
        if target in self.unreadable:
            return Observation(UNREADABLE, error="unreadable")
        if not self.exists(target):
            return Observation(ABSENT)
        ino = sum(target.encode()) + 1  # one identity per name (Docker never reuses an id)
        return Observation(POPULATED if self.populated(target) else EMPTY, ino=ino, owned=True)

    def members(self, target: str, ino: int | None = None) -> tuple[tuple[int, int], ...]:
        if ino is not None and self.observe(target).ino != ino:
            raise CgroupError(f"{target} is not the cgroup it was")
        c = self._container(target)
        if c is None or c.state is not SandboxState.RUNNING:
            return ()
        receipt = next(r for r, x in self.sandbox.containers.items() if x is c)
        return ((fake_pid(receipt), 1),)

    def start_of(self, pid: int) -> int | None:
        for receipt, c in self.sandbox.containers.items():
            if fake_pid(receipt) == pid and c.state is SandboxState.RUNNING:
                return 1
        return None

    def pid_ns_init(self, pid: int) -> bool | None:
        return any(fake_pid(r) == pid for r in self.sandbox.containers)

    def kill_checked(self, target: str, ino: int) -> None:
        seen = self.observe(target)
        if seen.ino != ino:
            raise CgroupError(f"{target} is not the cgroup it was")
        self.kill(target)

    def targets(self) -> tuple[str, ...]:
        running = [
            f"docker-{container_id_of(r)}.scope"
            for r, c in self.sandbox.containers.items()
            if c.state is SandboxState.RUNNING
        ]
        return tuple(sorted({*running, *self.extra}))

    def contains(self, target: str, pid: int) -> bool | None:
        for receipt in self.sandbox.containers:
            cid = container_id_of(receipt)
            if pid == fake_pid(receipt):
                if not self.exists(f"docker-{cid}.scope"):
                    return None  # the process is gone (finished)
                if self.foreign_pid:
                    return False
                return target in (cid, f"docker-{cid}.scope")
        return False


class MemoryRecord:
    """An in-memory record (tests that inject I/O faults into P2's own record:
    the real supervisor logic, without the shared os.write and os.fsync)."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    def append(self, event: dict[str, Any]) -> None:
        self.entries.append(event)

    def close(self) -> None:
        pass


def memory_supervisor(cgroups: Any, **kw: Any) -> Supervisor:
    return Supervisor(
        record=MemoryRecord(),  # type: ignore[arg-type]
        record_error=None,
        cgroups=cgroups,
        instance_id=kw.pop("instance_id", "ds-memory"),
        **kw,
    )


def supervisor(directory: Path, cgroups: Any, *, init: bool = True, **kw: Any) -> Supervisor:
    """``init``: create the record first when there is none (the explicit
    initialisation, DS-01); ``init=False`` opens only. D41: each instance is a
    new start of the unit (its own ``invocation``, as systemd's INVOCATION_ID)."""
    kw.setdefault("invocation", f"inv-{secrets.token_hex(4)}")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "deadline-supervisor.log"
    if init and not path.exists():
        Supervisor.initialize(path, DS_KEY)
    return Supervisor.open(
        record_path=path,
        key=DS_KEY,
        cgroups=cgroups,
        instance_id=kw.pop("instance_id", "ds-test"),
        **kw,
    )


class DirCgroups:
    """cgroup v2 files emulated in a directory (for CgroupV2's file logic)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def make(self, target: str, *, populated: bool = True) -> Path:
        d = self.root / target
        d.mkdir()
        (d / "cgroup.events").write_text(f"populated {int(populated)}\nfrozen 0\n")
        (d / "cgroup.kill").write_text("")
        (d / "cgroup.procs").write_text("")
        return d

    def killed(self, target: str) -> bool:
        return (self.root / target / "cgroup.kill").read_text() == "1"


@dataclass
class ParentCgroups:
    """A1's product layout (E5-R03, D24) over FakeSandbox: the supervisor
    reserves a parent per registration under its delegated root
    (``LOCATION``); a container created with that ``cgroup_parent`` runs in
    ``<parent>/<container id>``. ``foreign`` parents are not the supervisor's
    own (e.g. recreated by root after a restart); ``resist`` ignores a kill;
    ``fail_remove`` makes removals fail (clean-up errors are counted)."""

    sandbox: FakeSandbox
    parents: dict[str, set[str]] = field(default_factory=dict)  # target -> children
    foreign: set[str] = field(default_factory=set)
    resist: set[str] = field(default_factory=set)
    fail_remove: int = 0
    kills: list[str] = field(default_factory=list)
    reason: str | None = None
    fail_kill: set[str] = field(default_factory=set)  # D30-01: cgroup.kill cannot be written
    fail_populated: set[str] = field(default_factory=set)  # D30-01: populated cannot be read
    inos: dict[str, int] = field(default_factory=dict)  # D39-R02: each cgroup's identity
    moved: set[str] = field(default_factory=set)  # receipts whose process left its cgroup alive
    fail_members: set[str] = field(default_factory=set)
    fail_start: bool = False
    next_ino: int = 1000
    swap: set[str] = field(default_factory=set)  # D41: replaced between check and act
    extra: dict[str, set[int]] = field(default_factory=dict)  # D41: other processes in it
    outside: set[int] = field(default_factory=set)  # D41: moved out, still alive
    checked_kills: list[tuple[str, int]] = field(default_factory=list)
    removed: list[tuple[str, int]] = field(default_factory=list)

    LOCATION = "/system.slice/agentcore-deadline-supervisor.service/sandboxes"

    def _in(self, target: str) -> list[Any]:
        found = []
        for receipt, container in self.sandbox.containers.items():
            if self.sandbox.cgroup_parents.get(receipt) == f"{self.LOCATION}/{target}":
                found.append((receipt, container))
        return found

    def unavailable(self) -> str | None:
        return self.reason

    def location(self) -> str | None:
        return self.LOCATION

    def exists(self, target: str) -> bool:
        return target in self.parents

    def create(self, target: str) -> None:
        if target in self.parents:
            raise CgroupError("exists")
        self.parents[target] = set()
        self.next_ino += 1
        self.inos[target] = self.next_ino

    def recreate(self, target: str) -> None:
        """D39-R02: another cgroup of the same name (a new identity)."""
        self.parents[target] = set()
        self.next_ino += 1
        self.inos[target] = self.next_ino

    def vanish(self, target: str, *, alive: bool) -> None:
        """D39-R02: the path is gone; ``alive``: its processes were moved out
        (still running elsewhere), else they ended."""
        for receipt, container in self._in(target):
            if container.state is SandboxState.RUNNING:
                if alive:
                    self.moved.add(receipt)
                else:
                    container.state = SandboxState.STOPPED
        if alive:
            self.outside |= self.extra.get(target, set())
        self.extra.pop(target, None)
        self.parents.pop(target, None)

    def observe(self, target: str) -> Observation:
        if target in self.fail_populated:
            return Observation(UNREADABLE, error="cgroup.events cannot be read")
        if target not in self.parents:
            return Observation(ABSENT)
        status = POPULATED if self.populated(target) else EMPTY
        return Observation(status, ino=self.inos.get(target), owned=target not in self.foreign)

    def members(self, target: str, ino: int | None = None) -> tuple[tuple[int, int], ...]:
        if target in self.fail_members:
            raise CgroupError("cgroup.procs cannot be read")
        if ino is not None and self.inos.get(target) != ino:
            raise CgroupError(f"{target} is not the cgroup it was")
        found = {
            (fake_pid(r), 1)
            for r, c in self._in(target)
            if c.state is SandboxState.RUNNING and r not in self.moved
        }
        found |= {(pid, 1) for pid in self.extra.get(target, set())}
        return tuple(sorted(found))

    def start_of(self, pid: int) -> int | None:
        if self.fail_start:
            raise CgroupError("/proc cannot be read")
        for receipt, c in self.sandbox.containers.items():
            if fake_pid(receipt) == pid and c.state is SandboxState.RUNNING:
                return 1
        if pid in self.outside or any(pid in s for s in self.extra.values()):
            return 1
        return None

    def pid_ns_init(self, pid: int) -> bool | None:
        return any(fake_pid(r) == pid for r in self.sandbox.containers)

    def _swapped(self, target: str) -> None:
        if target in self.swap:  # another cgroup of the same name, made right now
            self.swap.discard(target)
            self.extra.pop(target, None)
            self.recreate(target)

    def kill_checked(self, target: str, ino: int) -> None:
        self._swapped(target)
        if target not in self.parents or self.inos.get(target) != ino or target in self.foreign:
            raise CgroupError(f"{target} is not the cgroup it was")
        self.checked_kills.append((target, ino))
        self.kill(target)

    def remove_checked(self, target: str, ino: int) -> None:
        self._swapped(target)
        if target not in self.parents or self.inos.get(target) != ino or target in self.foreign:
            raise CgroupError(f"{target} is not the cgroup it was")
        if self.populated(target):
            raise CgroupError("busy")
        self.removed.append((target, ino))
        self.remove(target)

    def owned(self, target: str) -> bool:
        return target not in self.foreign

    def children(self, target: str) -> tuple[str, ...]:
        for receipt, container in self._in(target):
            if container.state is SandboxState.RUNNING:
                self.parents.setdefault(target, set()).add(container_id_of(receipt))
        return tuple(sorted(self.parents.get(target, set())))

    def populated(self, target: str) -> bool:
        if target in self.fail_populated:
            raise CgroupError("cgroup.events cannot be read")
        if target not in self.parents:
            return False
        return bool(self.extra.get(target)) or any(
            c.state is SandboxState.RUNNING and r not in self.moved for r, c in self._in(target)
        )

    def kill(self, target: str) -> None:
        self.kills.append(target)
        if target in self.fail_kill:
            raise CgroupError("cgroup.kill cannot be written")
        if target in self.resist:
            return
        if target not in self.parents:
            return  # nothing to write to (a moved process is out of reach)
        self.extra.pop(target, None)
        for receipt, container in self._in(target):
            if container.state is SandboxState.RUNNING and receipt not in self.moved:
                container.state = SandboxState.STOPPED

    def remove(self, target: str) -> None:
        if self.fail_remove:
            self.fail_remove -= 1
            raise CgroupError("busy")
        self.parents.pop(target, None)

    def targets(self) -> tuple[str, ...]:
        return tuple(sorted(self.parents))

    def contains(self, target: str, pid: int, child: str | None = None) -> bool | None:
        for receipt, container in self.sandbox.containers.items():
            if pid != fake_pid(receipt):
                continue
            if container.state is not SandboxState.RUNNING:
                return None
            parent = self.sandbox.cgroup_parents.get(receipt, "/elsewhere")
            actual = f"{parent}/{container_id_of(receipt)}"
            expected = f"{self.LOCATION}/{target}" + ("" if child is None else f"/{child}")
            return actual == expected or actual.startswith(expected + "/")
        return False
