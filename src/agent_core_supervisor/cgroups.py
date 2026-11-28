"""The only thing the Deadline Supervisor acts on: cgroups directly under its
delegated root (A1: a cgroup v2 subtree delegated to the DS user; no root, no
CAP_KILL). A target is one path component derived from a Docker container ID
(``docker-<id>.scope`` or ``<id>``); links, other names and anything outside
the root are refused. ``contains`` checks, from /proc (the kernel's view, not
Docker's), that a process is a member of the target cgroup."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from agent_core.types.supervisor import TARGET_PATTERN

_TARGET = re.compile(TARGET_PATTERN)


class CgroupError(OSError):
    pass


class CgroupPort(Protocol):
    def unavailable(self) -> str | None:
        """None when usable; otherwise why not (then nothing may start)."""
        ...

    def exists(self, target: str) -> bool: ...

    def populated(self, target: str) -> bool: ...

    def kill(self, target: str) -> None: ...

    def targets(self) -> tuple[str, ...]: ...

    def contains(self, target: str, pid: int) -> bool | None:
        """True: a member; False: alive in another cgroup; None: the process is gone."""
        ...


def _mount_of(path: Path) -> tuple[str, str]:
    """(mount point, filesystem type) of the mount holding ``path``."""
    real = os.path.realpath(path)
    best, fstype = "", ""
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as f:
            for line in f:
                left, _, right = line.partition(" - ")
                point = left.split()[4]
                inside = real == point or real.startswith(point.rstrip("/") + "/")
                if inside and len(point) > len(best):
                    best, fstype = point, right.split()[0]
    except (OSError, IndexError):
        return "", ""
    return best, fstype


def mounted_cgroup2(path: Path) -> bool:
    """Whether ``path`` lies on a cgroup2 mount (from /proc/self/mountinfo)."""
    return _mount_of(path)[1] == "cgroup2"


def cgroup_of_pid(pid: int, proc: Path = Path("/proc")) -> str | None:
    """The process's cgroup v2 path (the "0::" line), or None."""
    try:
        text = (proc / str(pid) / "cgroup").read_text()
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith("0::"):
            return line[3:]
    return None


class CgroupV2:
    """``cgroup.kill`` (Linux 5.14+) kills every process of the cgroup and its
    children; ``cgroup.events`` tells whether any is left (``populated 0``)."""

    def __init__(
        self,
        root: Path,
        *,
        is_cgroup2: Callable[[Path], bool] = mounted_cgroup2,
        cgroup_of: Callable[[int], str | None] = cgroup_of_pid,
        mount_point: Callable[[Path], str] = lambda p: _mount_of(p)[0],
    ) -> None:
        self._root = root
        self._is_cgroup2 = is_cgroup2
        self._cgroup_of = cgroup_of
        self._mount_point = mount_point

    def unavailable(self) -> str | None:
        try:
            st = os.lstat(self._root)
        except OSError:
            return "the delegated root does not exist"
        import stat

        if not stat.S_ISDIR(st.st_mode):
            return "the delegated root is not a directory"
        if not self._is_cgroup2(self._root):
            return "the delegated root is not on cgroup v2"
        return None

    def _dir(self, target: str) -> Path:
        if not _TARGET.fullmatch(target):
            raise CgroupError(f"not a sandbox target name: {target!r}")
        return self._root / target

    def exists(self, target: str) -> bool:
        import stat

        try:
            st = os.lstat(self._dir(target))
        except FileNotFoundError:
            return False
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise CgroupError(f"{target} is not a cgroup directory")
        return True

    def populated(self, target: str) -> bool:
        if not self.exists(target):
            return False
        fd = os.open(self._dir(target) / "cgroup.events", os.O_RDONLY | os.O_NOFOLLOW)
        try:
            text = os.read(fd, 4096).decode()
        finally:
            os.close(fd)
        for line in text.splitlines():
            key, _, value = line.partition(" ")
            if key == "populated":
                return value.strip() != "0"
        raise CgroupError("cgroup.events has no populated line")

    def kill(self, target: str) -> None:
        if not self.exists(target):
            return
        fd = os.open(self._dir(target) / "cgroup.kill", os.O_WRONLY | os.O_NOFOLLOW)
        try:
            if os.write(fd, b"1") != 1:
                raise CgroupError("cgroup.kill was not written")
        finally:
            os.close(fd)

    def targets(self) -> tuple[str, ...]:
        import stat

        found = []
        for name in sorted(os.listdir(self._root)):
            if _TARGET.fullmatch(name):
                st = os.lstat(self._root / name)
                if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode):
                    found.append(name)
        return tuple(found)

    def contains(self, target: str, pid: int) -> bool | None:
        """The kernel's cgroup of ``pid`` is exactly ``<root>/<target>``
        (None: the process is gone, e.g. it already finished)."""
        expected = os.path.realpath(self._dir(target))
        found = self._cgroup_of(pid)
        if found is None:
            return None
        mount = self._mount_point(self._root)
        return bool(mount) and os.path.normpath(mount + "/" + found.lstrip("/")) == expected
