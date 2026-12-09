"""P1's Spend Ledger checkpoint as one private file, replaced atomically (pre-3a G06e).

``SpendCheckpointFile`` is a ``agent_core.spend.checkpoint.SpendCheckpointStore`` by
shape (it does not import ``agent_core.spend``, which does no file I/O): ``load``
gives the bytes or ``None`` when there is no file; ``save`` replaces them whole.

Only P1 may read or write the checkpoint (it holds the folded ledger and is trusted on
P1's MAC):

- a path with a ``..`` part is refused before anything is opened (G06g, Q15 2-2);
- the folder is opened (``O_DIRECTORY | O_NOFOLLOW``: not a symlink) and, on that
  descriptor, must be a folder of the current effective UID that no other user may
  enter, read or write (no bit of ``0o077``); P1's deployment makes it;
- the folder that really holds it (``..`` of the opened folder, whatever the path
  says: G06g, Q15 2-2) must let no group or other user write in it (no bit of
  ``0o022``), or be sticky and belong to P1 or root (G06g, Q15 2-3), so no other user
  can rename P1's folder away (G06f, Q14 2-6). The owner of a parent that is not
  sticky, and the folders above it, are not checked: P1's deployment keeps them
  closed, and the preflight checks it (Q15 2-4);
- the file is opened without following a symlink and without waiting (``O_NONBLOCK``:
  a FIFO in its place does not hang the load; G06f, Q14 2-5), must be a regular file
  of the current effective UID with no bit of ``0o077`` and one link (``st_nlink`` 1;
  G06f, Q14 2-6), and at most ``max_bytes`` long;
- a save writes a new temporary file (``O_CREAT | O_EXCL | O_NOFOLLOW``, 0600),
  fsyncs it, renames it over the file and fsyncs the folder; a temporary file left
  by a failed save is removed first.

Anything else is a ``CheckpointFileError`` (the ledger answers
``CHECKPOINT_UNAVAILABLE`` and the Run does not start).
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

MAX_CHECKPOINT_BYTES = 256 * 1024 * 1024  # PROVISIONAL (G06e)
_PRIVATE = 0o077
_OTHERS_WRITE = 0o022


class CheckpointFileError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SpendCheckpointFile:
    def __init__(self, path: Path, *, max_bytes: int = MAX_CHECKPOINT_BYTES) -> None:
        self.path = Path(path)
        self._max = max_bytes
        self._temporary = self.path.with_name(self.path.name + ".tmp")

    def _check_dir(self) -> None:
        if ".." in self.path.parts:
            raise CheckpointFileError("BAD_PATH")
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            directory = os.open(self.path.parent, flags)
        except OSError as exc:
            raise CheckpointFileError("DIR_UNAVAILABLE") from exc
        try:
            info = os.fstat(directory)
            parent = os.stat("..", dir_fd=directory)
        except OSError as exc:
            raise CheckpointFileError("DIR_UNAVAILABLE") from exc
        finally:
            os.close(directory)
        uid = os.geteuid()
        if info.st_uid != uid or info.st_mode & _PRIVATE:
            raise CheckpointFileError("DIR_NOT_PRIVATE")
        if parent.st_mode & stat.S_ISVTX:
            if parent.st_uid not in (uid, 0):
                raise CheckpointFileError("PARENT_NOT_PRIVATE")
        elif parent.st_mode & _OTHERS_WRITE:
            raise CheckpointFileError("PARENT_NOT_PRIVATE")

    def load(self) -> bytes | None:
        self._check_dir()
        try:
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
            fd = os.open(self.path, flags)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise CheckpointFileError("OPEN_FAILED") from exc
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise CheckpointFileError("NOT_A_FILE")
            if info.st_uid != os.geteuid() or info.st_mode & _PRIVATE:
                raise CheckpointFileError("NOT_PRIVATE")
            if info.st_nlink != 1:
                raise CheckpointFileError("LINKED")
            if info.st_size > self._max:
                raise CheckpointFileError("TOO_LARGE")
            chunks: list[bytes] = []
            size = 0
            while chunk := os.read(fd, 1024 * 1024):
                size += len(chunk)
                if size > self._max:
                    raise CheckpointFileError("TOO_LARGE")
                chunks.append(chunk)
            return b"".join(chunks)
        except OSError as exc:
            raise CheckpointFileError("READ_FAILED") from exc
        finally:
            os.close(fd)

    def save(self, data: bytes) -> None:
        if len(data) > self._max:
            raise CheckpointFileError("TOO_LARGE")
        self._check_dir()
        try:
            os.unlink(self._temporary)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise CheckpointFileError("WRITE_FAILED") from exc
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            fd = os.open(self._temporary, flags, 0o600)
        except OSError as exc:
            raise CheckpointFileError("WRITE_FAILED") from exc
        try:
            view = memoryview(data)
            while view:
                written = os.write(fd, view)
                view = view[written:]
            os.fsync(fd)
        except OSError as exc:
            raise CheckpointFileError("WRITE_FAILED") from exc
        finally:
            os.close(fd)
        try:
            os.replace(self._temporary, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError as exc:
            raise CheckpointFileError("WRITE_FAILED") from exc


__all__ = ["MAX_CHECKPOINT_BYTES", "CheckpointFileError", "SpendCheckpointFile"]
