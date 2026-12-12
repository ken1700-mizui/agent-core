"""Crashes and failures for P1's folder (G17).

``CrashOps`` is the folder's ``FileOps`` with a counter: once armed, it ends P1's
process (``Crash``, not an ``Exception``: nothing in ``src`` catches it) just before
the call ``stop_at``, or fails that call (``OSError``) with ``fail_at``. It keeps what
is surely on the disk: the bytes of each file at its last fsync, and the renames and
new files the folder has not fsynced yet. ``cut_power`` then puts the folder back as
a power cut would leave it (every write since the file's last fsync lost, every rename
and new name since the folder's last fsync undone). Without ``cut_power`` the folder is
as the process left it (the writes are in the page cache and survive).
"""

from __future__ import annotations

import errno
import os
from pathlib import Path

from agent_core.adapters.p1_folder import FileOps


class Crash(BaseException):
    """P1's process ends here."""


class CrashOps(FileOps):
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.calls: list[str] = []
        self.stop_at: int | None = None
        self.fail_at: int | None = None
        self.fail_on: str | None = None
        self._armed = False
        self._names: dict[int, str] = {}
        self._synced: dict[str, bytes | None] = {}  # None: the name is not on the disk
        self._renamed: list[tuple[str, bytes | None]] = []  # target, its bytes before
        self._made: set[str] = set()

    def arm(
        self,
        *,
        stop_at: int | None = None,
        fail_at: int | None = None,
        fail_on: str | None = None,
    ) -> None:
        """Count the calls from now on; end the process before call ``stop_at``, fail
        call ``fail_at``, or fail the first call whose label is ``fail_on`` (G18)."""
        self.calls.clear()
        self.stop_at, self.fail_at, self.fail_on = stop_at, fail_at, fail_on
        self._armed = True

    def _bytes(self, name: str) -> bytes | None:
        try:
            return (self.path / name).read_bytes()
        except FileNotFoundError:
            return None

    def _step(self, label: str) -> None:
        if not self._armed:
            return
        self.calls.append(label)
        if len(self.calls) == self.stop_at:
            raise Crash(label)
        if len(self.calls) == self.fail_at:
            raise OSError(errno.EIO, label)
        if label == self.fail_on:
            self.fail_on = None
            raise OSError(errno.EIO, label)

    # the calls

    def open(self, name: str, flags: int, dir_fd: int) -> int:
        self._step(f"open {name}")
        if name not in self._synced:
            self._synced[name] = self._bytes(name)
        existed = self._bytes(name) is not None
        fd = super().open(name, flags, dir_fd)
        if not existed:
            self._made.add(name)
        self._names[fd] = name
        return fd

    def write(self, fd: int, data: bytes) -> int:
        self._step(f"write {self._names[fd]}")
        return super().write(fd, data)

    def fsync(self, fd: int) -> None:
        self._step(f"fsync {self._names[fd]}")
        super().fsync(fd)
        self._synced[self._names[fd]] = self._bytes(self._names[fd])

    def fsync_dir(self, dir_fd: int) -> None:
        self._step("fsync_dir")
        super().fsync_dir(dir_fd)
        self._renamed.clear()
        self._made.clear()

    def replace(self, source: str, target: str, dir_fd: int) -> None:
        self._step(f"replace {source} {target}")
        before = self._bytes(target)
        super().replace(source, target, dir_fd)
        self._renamed.append((target, before))
        self._synced[target] = self._synced.get(source)
        self._synced[source] = None

    def truncate(self, fd: int, length: int) -> None:
        self._step(f"truncate {self._names[fd]}")
        super().truncate(fd, length)

    def unlink(self, name: str, dir_fd: int) -> None:
        self._step(f"unlink {name}")
        super().unlink(name, dir_fd)

    def close(self, fd: int) -> None:
        self._step(f"close {self._names[fd]}")
        super().close(fd)

    # the power cut

    def _put(self, name: str, data: bytes | None) -> None:
        target = self.path / name
        if data is None:
            target.unlink(missing_ok=True)
            return
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)

    def cut_power(self) -> None:
        for name, data in self._synced.items():
            if name in self._made:
                data = None  # a new name the folder never fsynced
            if self._bytes(name) != data:
                self._put(name, data)
        for target, before in reversed(self._renamed):
            self._put(target, before)
