"""The only thing the Deadline Supervisor acts on: cgroups directly under its
delegated root (A1: a cgroup v2 subtree delegated to the DS user; no root, no
CAP_KILL). A target is one path component derived from a Docker container ID
(``docker-<id>.scope`` or ``<id>``); links, other names and anything outside
the root are refused. ``contains`` checks, from /proc (the kernel's view, not
Docker's), that a process is a member of the target cgroup."""

from __future__ import annotations

import os
import posixpath
import re
import signal
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from agent_core.types.supervisor import TARGET_PATTERN

_TARGET = re.compile(TARGET_PATTERN)


class CgroupError(OSError):
    pass


# D39-R02: one read of one cgroup directory, told apart in full. ``absent``
# (no such path), ``empty`` and ``populated`` (``cgroup.events`` read through
# the SAME open directory, so the answer belongs to the inode ``ino``), or
# ``unreadable`` (any failure, including a change between opening and reading:
# never a confirmation).
ABSENT, EMPTY, POPULATED, UNREADABLE = "absent", "empty", "populated", "unreadable"


@dataclass(frozen=True)
class Observation:
    status: str
    ino: int | None = None  # the cgroup's identity (its kernfs inode)
    owned: bool | None = None  # owned by this process's user
    error: str | None = None


class CgroupPort(Protocol):
    def unavailable(self) -> str | None:
        """None when usable; otherwise why not (then nothing may start)."""
        ...

    def exists(self, target: str) -> bool: ...

    def populated(self, target: str) -> bool: ...

    def kill(self, target: str) -> None: ...

    def targets(self) -> tuple[str, ...]: ...

    def contains(self, target: str, pid: int, child: str | None = None) -> bool | None:
        """True: a member; False: alive in another cgroup; None: the process is gone."""
        ...

    def observe(self, target: str) -> Observation:
        """D39-R02: the target's state from ONE read (see ``Observation``)."""
        ...

    def members(self, target: str, ino: int | None = None) -> tuple[tuple[int, int], ...]:
        """D39-R02: (pid, start time) of every process in the target and below
        it; CgroupError when any part cannot be read (never a partial list).
        D41: ``ino`` -- read through the open directory of that cgroup only."""
        ...

    def start_of(self, pid: int) -> int | None:
        """D39-R02: the start time (clock ticks since boot) of the process now
        holding ``pid``; None when there is none; CgroupError when unreadable."""
        ...

    def pid_ns_init(self, pid: int) -> bool | None:
        """D41: whether ``pid`` is PID 1 of its own PID namespace (the last
        ``NSpid`` of ``/proc/<pid>/status``); None when it cannot be told."""
        ...

    def kill_checked(self, target: str, ino: int) -> None:
        """D41: ``cgroup.kill`` of the cgroup whose identity is ``ino`` (and,
        A1, owned by this user) -- opened once, checked, written through that
        open directory; CgroupError (nothing written) when it is another one."""
        ...

    def remove_checked(self, target: str, ino: int) -> None:
        """D41: remove the EMPTY cgroup ``ino`` (and its empty children),
        checked through open directories; CgroupError when it is another one."""
        ...


@dataclass(frozen=True)
class MountEntry:
    mount_point: str
    root: str  # the path inside the mounted filesystem that this mount exposes
    fstype: str


def _unescape(field: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def parse_mountinfo(text: str) -> list[MountEntry]:
    """``/proc/self/mountinfo`` entries; ValueError for a malformed line."""
    entries = []
    for line in text.splitlines():
        if not line.strip():
            continue
        left, sep, right = line.partition(" - ")
        fields, tail = left.split(), right.split()
        if not sep or len(fields) < 6 or not tail:
            raise ValueError("malformed mountinfo line")
        entries.append(MountEntry(_unescape(fields[4]), _unescape(fields[3]), tail[0]))
    return entries


def _read_mountinfo() -> str:
    return Path("/proc/self/mountinfo").read_text(encoding="utf-8")


def _covering(path: str, mounts: list[MountEntry]) -> MountEntry | None:
    best: MountEntry | None = None
    for entry in mounts:  # a later mount at the same point hides the earlier one
        point = entry.mount_point
        inside = path == point or path.startswith(point.rstrip("/") + "/")
        if inside and (best is None or len(point) >= len(best.mount_point)):
            best = entry
    return best


def cgroup2_location(path: Path, mounts: list[MountEntry]) -> str | None:
    """The cgroup v2 hierarchy path of ``path`` (as /proc/<pid>/cgroup names
    cgroups): the covering mount's ``root`` field plus the path below its mount
    point. None when the covering mount is not cgroup2 or there is none (E5-R02)."""
    real = posixpath.normpath(str(path))
    entry = _covering(real, mounts)
    if entry is None or entry.fstype != "cgroup2":
        return None
    below = real[len(entry.mount_point) :].lstrip("/") if entry.mount_point != "/" else real
    return posixpath.normpath(posixpath.join(entry.root, below.lstrip("/")))


def mounted_cgroup2(path: Path) -> bool:
    """Whether ``path`` lies on a cgroup2 mount (from /proc/self/mountinfo)."""
    try:
        mounts = parse_mountinfo(_read_mountinfo())
    except (OSError, ValueError):
        return False
    return cgroup2_location(Path(os.path.realpath(path)), mounts) is not None


def read_pinned(pid: int, read: Callable[[], str]) -> str | None:
    """``read()`` about ``pid``, valid only if the same process is still alive
    afterwards: the process is pinned with a pidfd first, and checked after the
    read (a pid that died and was reused in between is reported gone, None)."""
    try:
        fd = os.pidfd_open(pid)
    except OSError:
        return None  # gone (or not pinnable): never attached
    try:
        try:
            text = read()
        except OSError:
            return None
        try:
            signal.pidfd_send_signal(fd, 0)
        except ProcessLookupError:
            return None
        except PermissionError:
            pass  # alive, owned by another user (a container's process)
        return text
    finally:
        os.close(fd)


CONTROLLERS = ("cpu", "memory", "pids")


def _plain_mkdir(path: Path) -> Path:
    path.mkdir(mode=0o755)
    return path


def enable_controllers(cgroup: Path) -> None:
    """Enable the wanted controllers that the cgroup offers, for its children."""
    offered = (cgroup / "cgroup.controllers").read_text().split()
    wanted = " ".join(f"+{c}" for c in CONTROLLERS if c in offered)
    if wanted:
        (cgroup / "cgroup.subtree_control").write_text(wanted)


def prepare_a1_subtree(
    unit: Path, *, pid: int, make_cgroup: Callable[[Path], Path] = _plain_mkdir
) -> Path:
    """A1 (E5-R03): inside the unit's delegated cgroup, move the supervisor into
    a leaf (cgroup v2 allows no processes next to enabled controllers), enable
    the controllers, and make ``sandboxes`` for the registrations' parents.
    Returns the ``sandboxes`` directory (the supervisor's root)."""
    leaf = unit / "supervisor"
    if not leaf.exists():
        make_cgroup(leaf)
    (leaf / "cgroup.procs").write_text(str(pid))
    enable_controllers(unit)
    sandboxes = unit / "sandboxes"
    if not sandboxes.exists():
        make_cgroup(sandboxes)
    enable_controllers(sandboxes)
    return sandboxes


def _raise(exc: OSError) -> None:
    raise exc  # os.walk would otherwise skip what it cannot read


def starttime_from_stat(stat: str) -> int | None:
    """Field 22 of a ``/proc/<pid>/stat`` line; None when not in that form."""
    try:
        value = stat[stat.rindex(")") + 2 :].split()[19]
    except (ValueError, IndexError):
        return None
    return int(value) if value.isdigit() else None


def process_start(pid: int, proc: Path = Path("/proc")) -> int | None:
    """The start time of the process holding ``pid`` now; None: no process."""
    try:
        text = (proc / str(pid) / "stat").read_text()
    except (FileNotFoundError, ProcessLookupError):
        return None
    except (OSError, UnicodeError) as exc:
        raise CgroupError(f"cannot read the start of {pid}: {exc}") from exc
    start = starttime_from_stat(text)
    if start is None:
        raise CgroupError(f"the stat of {pid} is not readable")
    return start


def process_is_ns_init(pid: int, proc: Path = Path("/proc")) -> bool | None:
    """D41: PID 1 of its innermost PID namespace (``NSpid:`` in
    ``/proc/<pid>/status``, Linux 4.1+); None when gone or not readable."""
    try:
        text = (proc / str(pid) / "status").read_text()
    except (OSError, UnicodeError):
        return None
    for line in text.splitlines():
        if line.startswith("NSpid:"):
            values = line.split()[1:]
            return bool(values) and values[-1] == "1"
    return None


def cgroup_of_pid(pid: int, proc: Path = Path("/proc")) -> str | None:
    """The process's cgroup v2 path (the "0::" line), or None (gone)."""
    text = read_pinned(pid, lambda: (proc / str(pid) / "cgroup").read_text())
    if text is None:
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
        mountinfo: Callable[[], str] = _read_mountinfo,
        make_cgroup: Callable[[Path], Path] = _plain_mkdir,
        start_of: Callable[[int], int | None] = process_start,
        ns_init: Callable[[int], bool | None] = process_is_ns_init,
        require_owner: bool = True,
    ) -> None:
        self._root = root
        self._is_cgroup2 = is_cgroup2
        self._cgroup_of = cgroup_of
        self._mountinfo = mountinfo
        self._make_cgroup = make_cgroup
        self._start_of = start_of
        self._ns_init = ns_init
        # D41: A1's parents are this user's own; the systemd layout's scopes
        # are made by Docker (their identity is still checked)
        self._require_owner = require_owner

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

    def observe(self, target: str) -> Observation:
        """D39-R02: open the directory (no links), take its identity, and read
        ``cgroup.events`` relative to that open directory. A path that goes
        away after it is opened fails the read (kernfs): ``unreadable``."""
        try:
            path = self._dir(target)
        except CgroupError as exc:
            return Observation(UNREADABLE, error=str(exc))
        try:
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return Observation(ABSENT)
        except OSError as exc:
            return Observation(UNREADABLE, error=f"{type(exc).__name__}: {exc}")
        try:
            try:
                st = os.fstat(fd)
            except OSError as exc:
                return Observation(UNREADABLE, error=f"{type(exc).__name__}: {exc}")
            owned = st.st_uid == os.geteuid()
            try:
                events = os.open("cgroup.events", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
                try:
                    text = os.read(events, 4096).decode()
                finally:
                    os.close(events)
            except (OSError, UnicodeError) as exc:
                # D41: its identity is known, its state is not
                return Observation(
                    UNREADABLE, ino=st.st_ino, owned=owned, error=f"{type(exc).__name__}: {exc}"
                )
        finally:
            os.close(fd)
        for line in text.splitlines():
            key, _, value = line.partition(" ")
            if key == "populated" and value.strip() in ("0", "1"):
                status = POPULATED if value.strip() == "1" else EMPTY
                return Observation(status, ino=st.st_ino, owned=owned)
        return Observation(UNREADABLE, ino=st.st_ino, owned=owned, error="no populated line")

    def members(self, target: str, ino: int | None = None) -> tuple[tuple[int, int], ...]:
        found: set[tuple[int, int]] = set()
        if ino is None:
            top = os.open(self._dir(target), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        else:
            top = self._open_checked(target, ino)  # D41: that cgroup, not its name
        try:
            for _d, _subdirs, _files, fd in os.fwalk(
                ".", dir_fd=top, onerror=_raise, follow_symlinks=False
            ):
                procs = os.open("cgroup.procs", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
                try:
                    text = b""
                    while chunk := os.read(procs, 65536):
                        text += chunk
                finally:
                    os.close(procs)
                for word in text.decode().split():
                    start = self._start_of(int(word))
                    if start is not None:  # None: it exited between the two reads
                        found.add((int(word), start))
        except (OSError, ValueError, UnicodeError) as exc:
            raise CgroupError(f"cannot read the members of {target}: {exc}") from exc
        finally:
            os.close(top)
        return tuple(sorted(found))

    def start_of(self, pid: int) -> int | None:
        return self._start_of(pid)

    def pid_ns_init(self, pid: int) -> bool | None:
        return self._ns_init(pid)

    def _open_checked(self, target: str, ino: int, *, dir_fd: int | None = None) -> int:
        """D41: the target's directory, opened (no links), when it is the
        cgroup ``ino`` owned by this user; CgroupError otherwise."""
        name = target if dir_fd is not None else self._dir(target)
        if dir_fd is not None:
            self._dir(target)  # a valid target name only
        try:
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
        except OSError as exc:
            raise CgroupError(f"{target} cannot be opened: {exc}") from exc
        try:
            st = os.fstat(fd)
        except OSError as exc:
            os.close(fd)
            raise CgroupError(f"{target} cannot be identified: {exc}") from exc
        if st.st_ino != ino or (self._require_owner and st.st_uid != os.geteuid()):
            os.close(fd)
            raise CgroupError(f"{target} is not the cgroup it was (identity or owner)")
        return fd

    def kill_checked(self, target: str, ino: int) -> None:
        fd = self._open_checked(target, ino)
        try:
            kill = os.open("cgroup.kill", os.O_WRONLY | os.O_NOFOLLOW, dir_fd=fd)
            try:
                if os.write(kill, b"1") != 1:
                    raise CgroupError("cgroup.kill was not written")
            finally:
                os.close(kill)
        except CgroupError:
            raise
        except OSError as exc:
            raise CgroupError(f"cgroup.kill of {target} was not written: {exc}") from exc
        finally:
            os.close(fd)

    def remove_checked(
        self,
        target: str,
        ino: int,
        *,
        rmdir: Callable[..., None] = os.rmdir,
    ) -> None:
        """The children are removed through the checked directory; the target
        itself by its name in the root, right after its identity is checked
        again. The kernel removes a cgroup only when it is empty, and cgroup v2
        has no rename: what a remaining race can remove is an EMPTY cgroup
        made in this root (by root or this user) in between."""
        import stat

        try:
            root = os.open(self._root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError as exc:
            raise CgroupError(f"the delegated root cannot be opened: {exc}") from exc
        try:
            fd = self._open_checked(target, ino, dir_fd=root)
            try:
                for entry in os.scandir(fd):
                    if entry.is_dir(follow_symlinks=False):
                        rmdir(entry.name, dir_fd=fd)
            finally:
                os.close(fd)
            st = os.stat(target, dir_fd=root, follow_symlinks=False)
            if not stat.S_ISDIR(st.st_mode) or st.st_ino != ino:
                raise CgroupError(f"{target} is not the cgroup it was")
            rmdir(target, dir_fd=root)
        except CgroupError:
            raise
        except OSError as exc:
            raise CgroupError(f"cannot remove {target}: {exc}") from exc
        finally:
            os.close(root)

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

    def location(self) -> str | None:
        """The delegated root's cgroup v2 hierarchy path, or None (unknown)."""
        try:
            mounts = parse_mountinfo(self._mountinfo())
        except (OSError, ValueError):
            return None
        return cgroup2_location(Path(os.path.realpath(self._root)), mounts)

    # ------------------------------------------------------------ A1 parents (E5-R03)

    def create(self, target: str) -> None:
        """Make a registration's parent (owned by this user) and enable the
        controllers for Docker's child cgroup."""
        path = self._dir(target)
        if os.path.lexists(path):
            raise CgroupError(f"{target} exists already")
        try:
            self._make_cgroup(path)
            enable_controllers(path)
        except OSError as exc:
            raise CgroupError(f"cannot prepare {target}: {exc}") from exc

    def owned(self, target: str) -> bool:
        try:
            return os.lstat(self._dir(target)).st_uid == os.geteuid()
        except FileNotFoundError:
            return True  # nothing there to distrust

    def children(self, target: str) -> tuple[str, ...]:
        import stat

        found = []
        path = self._dir(target)
        for name in sorted(os.listdir(path)):
            st = os.lstat(path / name)
            if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode):
                found.append(name)
        return tuple(found)

    def remove(self, target: str, *, rmdir: Callable[[Path], None] = os.rmdir) -> None:
        """Remove an empty parent and its empty (Docker's) children; the
        kernel refuses a cgroup that still has processes (CgroupError)."""
        path = self._dir(target)
        if not os.path.lexists(path):
            return
        try:
            for name in self.children(target):
                rmdir(path / name)
            rmdir(path)
        except OSError as exc:
            raise CgroupError(f"cannot remove {target}: {exc}") from exc

    def contains(self, target: str, pid: int, child: str | None = None) -> bool | None:
        """True: the kernel's cgroup of ``pid`` is ``<root>/<target>`` (or
        ``<root>/<target>/<child>``) or below it (A1: Docker's container cgroup
        under the registration's parent). None: the process is gone. False:
        anything else, including when the location cannot be established
        (E5-R02: never a wrong "yes")."""
        self._dir(target)  # a valid target name only
        if child is not None and not re.fullmatch(r"[0-9a-f]{64}", child):
            return False
        location = self.location()
        if location is None:
            return False
        found = self._cgroup_of(pid)
        if found is None:
            return None
        if not found.startswith("/") or "/.." in found or "//" in found:
            return False  # outside the reader's cgroup namespace or malformed
        expected = posixpath.join(location, target, *(() if child is None else (child,)))
        normal = posixpath.normpath(found)
        return normal == expected or normal.startswith(expected + "/")
