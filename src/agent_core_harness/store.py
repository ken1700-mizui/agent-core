"""The SNS harness's own folder (S2): what outlives a restart of the harness.

The form is that of G17's P1 folder (``agent_core.adapters.p1_folder``), built here
again for the harness (the harness does not import P1's adapters):

- ``book.jsonl`` -- the account book's records (owner-signed: accounts, limits, stops),
  with the head mark ``book.head``;
- ``posts.jsonl`` -- the post log (a record before each send and one after it), with
  the head mark ``posts.head``;
- ``folder.json`` -- names the book, written last when an empty folder is first opened.

A line is the canonical JSON ``{"seq": n, "prev": <hash of the line before>, "record":
{...}}``; a line's hash is ``sha256:`` over a domain and the line. A record is appended,
the file fsynced (and the folder too when the file was made), then the head mark is
replaced: written under a temporary name (``O_EXCL``, 0600), fsynced, renamed over the
old one, the folder fsynced. Opening reads each chain from its first line: canonical,
numbered from 1, joined to the line before (``CHAIN_BROKEN``); only a last line cut off
(no line end) is dropped; the head mark must name the last line or the one before it (a
crash after the record and before its mark: the mark is raised), else
``HEAD_MISMATCH``; a missing mark is ``HEAD_MISSING``.

The folder: an absolute path without ``..`` or a symlink on the way, a folder of the
effective UID with mode 0700 whose parent no one else may write in (unless sticky), held
by one opener at a time (an exclusive lock on the folder's own descriptor), holding only
the names above and their temporary files. Every file: a regular file of the effective
UID, no bit of ``0o077``, one link, at most ``max_bytes``.

A write that fails stops the folder (G18): every later read or write is refused
(``STOPPED``) until the folder is let go and opened again; what failed to be written
takes effect nowhere in memory. Errors are ``SnsFolderError``.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Protocol

from agent_core_harness.errors import HarnessRefusedError

MAX_FILE_BYTES = 64 * 1024 * 1024  # PROVISIONAL (S2)
MAX_MARK_BYTES = 64 * 1024  # PROVISIONAL (S2)
BOOK = "book.jsonl"
BOOK_HEAD = "book.head"
POSTS = "posts.jsonl"
POSTS_HEAD = "posts.head"
FOLDER = "folder.json"
NAMES = (BOOK, BOOK_HEAD, POSTS, POSTS_HEAD, FOLDER)
MARKS = "sns_marks.json"  # S3: in the marks folder
MAX_MARKS_BYTES = 1024 * 1024  # PROVISIONAL (S3): a held line rides with the marks
CHAINS = ("book", "posts")
GENESIS = "sha256:" + "0" * 64
_DOMAIN = b"agent-core/v1/sns-folder/line\x00"
_PRIVATE = 0o077
_OTHERS_WRITE = 0o022


class SnsFolderError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Journal(Protocol):
    """One chain of records: read back in order, appended one at a time (the append
    raises when the record may not have been kept)."""

    def records(self) -> tuple[dict[str, Any], ...]: ...

    def append(self, record: dict[str, Any]) -> None: ...

    @property
    def stopped(self) -> str | None: ...


def keep(journal: Journal, record: dict[str, Any]) -> None:
    """Append ``record``; a folder that stopped, or a write that fails, is
    ``HarnessRefusedError`` (``STORE_STOPPED``, ``STORE_WRITE_FAILED``,
    ``STORE_OUTCOME_UNKNOWN``)."""
    if journal.stopped is not None:
        raise HarnessRefusedError("STORE_STOPPED")
    try:
        journal.append(record)
    except SnsFolderError as exc:
        reason = "STORE_STOPPED" if exc.reason == "STOPPED" else f"STORE_{exc.reason}"
        raise HarnessRefusedError(reason) from exc


class MemoryJournal:
    """A journal in memory only (tests of single runs; nothing outlives the process)."""

    def __init__(self) -> None:
        self._records: list[dict[str, Any]] = []

    @property
    def stopped(self) -> str | None:
        return None

    def records(self) -> tuple[dict[str, Any], ...]:
        return tuple(json.loads(canonical(r)) for r in self._records)

    def append(self, record: dict[str, Any]) -> None:
        canonical(record)  # the same form check as the folder's
        self._records.append(json.loads(canonical(record)))


class FileOps:
    """The calls that change the folder, one method each. Tests pass a subclass that
    fails a chosen call."""

    def open(self, name: str, flags: int, dir_fd: int) -> int:
        return os.open(name, flags, 0o600, dir_fd=dir_fd)

    def write(self, fd: int, data: bytes) -> int:
        return os.write(fd, data)

    def fsync(self, fd: int) -> None:
        os.fsync(fd)

    def fsync_dir(self, dir_fd: int) -> None:
        os.fsync(dir_fd)

    def replace(self, source: str, target: str, dir_fd: int) -> None:
        os.replace(source, target, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)

    def truncate(self, fd: int, length: int) -> None:
        os.ftruncate(fd, length)

    def unlink(self, name: str, dir_fd: int) -> None:
        os.unlink(name, dir_fd=dir_fd)

    def close(self, fd: int) -> None:
        os.close(fd)


def canonical(document: object) -> bytes:
    text = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return text.encode("ascii")


def line_hash(line: bytes) -> str:
    return "sha256:" + hashlib.sha256(_DOMAIN + line).hexdigest()


def _no_twice(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document = dict(pairs)
    if len(document) != len(pairs):
        raise ValueError("a key twice")
    return document


def _no_constant(name: str) -> object:
    raise ValueError(name)


def _parse(data: bytes) -> dict[str, Any]:
    document = json.loads(data, object_pairs_hook=_no_twice, parse_constant=_no_constant)
    if not isinstance(document, dict) or canonical(document) != data:
        raise ValueError("not canonical")
    return document


class _Private:
    """A private folder (see the module text): opened, locked, read and replaced."""

    names: tuple[str, ...] = ()

    def __init__(self, path: Path, *, ops: FileOps | None, max_bytes: int) -> None:
        self.path = Path(path)
        self._ops = ops or FileOps()
        self._max = max_bytes
        self._stopped: str | None = None
        self._dir = -1
        self._dir = _open_folder(self.path)
        try:
            _take_lock(self._dir)
            temporary = {f".{n}.tmp" for n in self.names}
            found = set(os.listdir(self._dir)) - temporary
            if found - set(self.names):
                raise SnsFolderError("UNKNOWN_ENTRY")
        except BaseException:
            self.close()
            raise
        self._found = found

    @property
    def stopped(self) -> str | None:
        """Why a write failed, once one did."""
        return self._stopped

    def close(self) -> None:
        if self._dir >= 0:
            os.close(self._dir)  # lets the lock go
        self._dir = -1

    def _fd(self) -> int:
        if self._dir < 0:
            raise SnsFolderError("CLOSED")
        return self._dir

    def _live(self) -> None:
        self._fd()
        if self._stopped is not None:
            raise SnsFolderError("STOPPED")

    def _stop(self, reason: str) -> None:
        if self._stopped is None:
            self._stopped = reason

    def _read(self, name: str, limit: int) -> bytes | None:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        try:
            fd = os.open(name, flags, dir_fd=self._fd())
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise SnsFolderError("OPEN_FAILED") from exc
        try:
            _check_file(fd, limit)
            chunks: list[bytes] = []
            while chunk := os.read(fd, 1024 * 1024):
                chunks.append(chunk)
            return b"".join(chunks)
        except OSError as exc:
            raise SnsFolderError("READ_FAILED") from exc
        finally:
            os.close(fd)

    def _replace(self, name: str, data: bytes) -> None:
        directory = self._fd()
        temporary = f".{name}.tmp"
        ops = self._ops
        try:
            with contextlib.suppress(FileNotFoundError):
                ops.unlink(temporary, directory)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
            fd = ops.open(temporary, flags, directory)
            try:
                _write_all(ops, fd, data)
                ops.fsync(fd)
            finally:
                ops.close(fd)
            ops.replace(temporary, name, directory)
            ops.fsync_dir(directory)
        except OSError as exc:
            self._stop("WRITE_FAILED")
            raise SnsFolderError("WRITE_FAILED") from exc


class SnsMarkFolder(_Private):
    """S3 (P140 low 3): the marks of the SNS folder's chain heads, in a folder of their
    own, as G18's mark of the witness head (see the module text). ``sns_marks.json`` holds
    each chain's last record (its seq and line hash) and, while one is being appended,
    that record's line (``hold``) until it is in its chain (``settle``)."""

    names = (MARKS,)

    def __init__(self, path: Path, *, book_id: str, ops: FileOps | None = None) -> None:
        self.book_id = book_id
        super().__init__(path, ops=ops, max_bytes=MAX_MARKS_BYTES)
        try:
            self._marks = self._load()
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> SnsMarkFolder:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def made(self) -> bool:
        return self._marks is not None

    def mark(self, kind: str) -> tuple[int, str, bytes | None] | None:
        """The mark of chain ``kind``: (seq, line hash, the held line or None); None
        while the marks were never written."""
        self._live()
        if self._marks is None:
            return None
        return self._marks[kind]

    def start(self, heads: dict[str, tuple[int, str]]) -> None:
        """Write the first marks (only into a folder that holds none)."""
        self._live()
        if self._marks is not None:
            raise SnsFolderError("MARKS_MADE")
        self._write({kind: (seq, record_hash, None) for kind, (seq, record_hash) in heads.items()})

    def hold(self, kind: str, seq: int, record_hash: str, line: bytes) -> None:
        """Raise the mark of ``kind`` to the record ``seq`` and keep its line with it."""
        self._live()
        marks = self._known()
        if seq != marks[kind][0] + 1 or marks[kind][2] is not None:
            raise SnsFolderError("MARK_MISMATCH")
        self._write({**marks, kind: (seq, record_hash, line)})

    def settle(self, kind: str, seq: int, record_hash: str) -> None:
        """The held record of ``kind`` is in its chain: its line is let go."""
        self._live()
        marks = self._known()
        if marks[kind][:2] != (seq, record_hash):
            raise SnsFolderError("MARK_MISMATCH")
        if marks[kind][2] is not None:
            self._write({**marks, kind: (seq, record_hash, None)})

    def _known(self) -> dict[str, tuple[int, str, bytes | None]]:
        if self._marks is None:
            raise SnsFolderError("MARK_MISSING")
        return self._marks

    def _write(self, marks: dict[str, tuple[int, str, bytes | None]]) -> None:
        chains: dict[str, dict[str, object]] = {}
        for kind, (seq, record_hash, line) in marks.items():
            chains[kind] = {"seq": seq, "hash": record_hash}
            if line is not None:
                chains[kind]["line"] = line.decode("ascii")
        document = {"v": 1, "kind": "sns-marks", "book_id": self.book_id, "chains": chains}
        data = canonical(document)
        if len(data) > self._max:
            raise SnsFolderError("MARK_TOO_BIG")  # written only if it can be read back
        self._replace(MARKS, data)
        self._marks = dict(marks)

    def _load(self) -> dict[str, tuple[int, str, bytes | None]] | None:
        data = self._read(MARKS, self._max)
        if data is None:
            return None
        try:
            document = _parse(data)
        except ValueError:
            raise SnsFolderError("MARK_BROKEN") from None
        if set(document) != {"v", "kind", "book_id", "chains"} or document["v"] != 1:
            raise SnsFolderError("MARK_BROKEN")
        if document["kind"] != "sns-marks" or not isinstance(document["chains"], dict):
            raise SnsFolderError("MARK_BROKEN")
        if document["book_id"] != self.book_id:
            raise SnsFolderError("OTHER_BOOK")
        if set(document["chains"]) != set(CHAINS):
            raise SnsFolderError("MARK_BROKEN")
        marks: dict[str, tuple[int, str, bytes | None]] = {}
        for kind, mark in document["chains"].items():
            if not isinstance(mark, dict) or set(mark) - {"line"} != {"seq", "hash"}:
                raise SnsFolderError("MARK_BROKEN")
            seq, record_hash, line = mark["seq"], mark["hash"], mark.get("line")
            if type(seq) is not int or seq < 0 or not isinstance(record_hash, str):
                raise SnsFolderError("MARK_BROKEN")
            if line is not None and (not isinstance(line, str) or not line.isascii()):
                raise SnsFolderError("MARK_BROKEN")
            marks[kind] = (seq, record_hash, None if line is None else line.encode("ascii"))
        return marks


class SnsFolder(_Private):
    """The harness's folder (see the module text). ``book`` and ``posts`` are its two
    journals; ``marks`` (S3) keeps their heads' marks in another folder."""

    names = NAMES

    def __init__(
        self,
        path: Path,
        *,
        book_id: str,
        marks: SnsMarkFolder,
        ops: FileOps | None = None,
        max_bytes: int = MAX_FILE_BYTES,
    ) -> None:
        self.book_id = book_id
        self.marks = marks
        try:
            super().__init__(path, ops=ops, max_bytes=max_bytes)
        except BaseException:
            marks.close()
            raise
        try:
            if marks.book_id != book_id:
                raise SnsFolderError("OTHER_BOOK")
            if not marks.made:
                if FOLDER in self._found:
                    raise SnsFolderError("MARK_MISSING")  # S3: the marks were taken away
                marks.start({kind: (0, GENESIS) for kind in CHAINS})
            self._prepare(self._found)
            self.book = _Chain(self, "book", BOOK, BOOK_HEAD)
            self.posts = _Chain(self, "posts", POSTS, POSTS_HEAD)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        super().close()
        self.marks.close()

    def __enter__(self) -> SnsFolder:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ---------------------------------------------------------------- inside

    def _prepare(self, names: set[str]) -> None:
        folder = self._read(FOLDER, MAX_MARK_BYTES)
        if folder is None:
            if names - {BOOK_HEAD, POSTS_HEAD}:
                raise SnsFolderError("NOT_MADE")
            for kind, name in (("book", BOOK_HEAD), ("posts", POSTS_HEAD)):
                if name not in names:
                    self._replace(name, self._mark(kind, 0, GENESIS))
            made = {"v": 1, "kind": "sns-folder", "book_id": self.book_id}
            self._replace(FOLDER, canonical(made))
            return
        try:
            document = _parse(folder)
        except ValueError:
            raise SnsFolderError("FOLDER_BROKEN") from None
        if document != {"v": 1, "kind": "sns-folder", "book_id": document.get("book_id")}:
            raise SnsFolderError("FOLDER_BROKEN")
        if document["book_id"] != self.book_id:
            raise SnsFolderError("OTHER_BOOK")

    def _mark(self, kind: str, seq: int, record_hash: str) -> bytes:
        return canonical(
            {"v": 1, "kind": kind, "book_id": self.book_id, "seq": seq, "hash": record_hash}
        )

    def _read_mark(self, kind: str, name: str) -> tuple[int, str]:
        data = self._read(name, MAX_MARK_BYTES)
        if data is None:
            raise SnsFolderError("HEAD_MISSING")
        try:
            document = _parse(data)
        except ValueError:
            raise SnsFolderError("HEAD_BROKEN") from None
        if set(document) != {"v", "kind", "book_id", "seq", "hash"} or document["v"] != 1:
            raise SnsFolderError("HEAD_BROKEN")
        seq = document["seq"]
        if document["kind"] != kind or type(seq) is not int or seq < 0:
            raise SnsFolderError("HEAD_BROKEN")
        if not isinstance(document["hash"], str):
            raise SnsFolderError("HEAD_BROKEN")
        if document["book_id"] != self.book_id:
            raise SnsFolderError("OTHER_BOOK")
        return seq, document["hash"]

    def _cut(self, name: str, length: int) -> None:
        ops = self._ops
        try:
            fd = ops.open(name, os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC, self._fd())
            try:
                ops.truncate(fd, length)
                ops.fsync(fd)
            finally:
                ops.close(fd)
        except OSError as exc:
            self._stop("WRITE_FAILED")
            raise SnsFolderError("WRITE_FAILED") from exc

    def _append_line(self, name: str, line: bytes, size: int) -> None:
        """Append ``line`` to a file that is ``size`` bytes long. ``WRITE_FAILED`` when
        nothing was written, ``OUTCOME_UNKNOWN`` when the line may have been; either
        stops the folder."""
        directory = self._fd()
        ops = self._ops
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
        started = False
        try:
            fd = ops.open(name, flags, directory)
            try:
                info = _check_file(fd, self._max)
                if info.st_size != size:
                    raise SnsFolderError("CHANGED")
                started = True
                _write_all(ops, fd, line + b"\n")
                ops.fsync(fd)
                if size == 0:
                    ops.fsync_dir(directory)
            finally:
                ops.close(fd)
        except SnsFolderError as exc:
            self._stop("WRITE_FAILED")
            raise SnsFolderError("WRITE_FAILED") from exc
        except OSError as exc:
            self._stop("WRITE_FAILED")
            raise SnsFolderError("OUTCOME_UNKNOWN" if started else "WRITE_FAILED") from exc


class _Chain:
    """One chain of the folder (a ``Journal``)."""

    def __init__(self, folder: SnsFolder, kind: str, name: str, head: str) -> None:
        self._folder, self._kind, self._name, self._head = folder, kind, name, head
        self._records: list[dict[str, Any]] = []
        self._hash = GENESIS
        self._size = 0
        self._load()
        self._meet(folder.marks.mark(kind))

    @property
    def stopped(self) -> str | None:
        return self._folder.stopped

    def _load(self) -> None:
        folder = self._folder
        data = folder._read(self._name, folder._max) or b""
        end = data.rfind(b"\n") + 1
        lines = data[:end].split(b"\n")[:-1]
        hashes = [GENESIS]
        for seq, line in enumerate(lines, start=1):
            self._records.append(_record(line, seq, hashes[-1]))
            hashes.append(line_hash(line))
        mark_seq, mark_hash = folder._read_mark(self._kind, self._head)
        if mark_seq > len(lines) or hashes[mark_seq] != mark_hash:
            raise SnsFolderError("HEAD_MISMATCH")
        if len(lines) > mark_seq + 1:
            raise SnsFolderError("HEAD_MISMATCH")
        if end < len(data):  # a last line cut off: drop it
            folder._cut(self._name, end)
        if len(lines) == mark_seq + 1:  # the record was written, its mark not yet
            folder._replace(self._head, folder._mark(self._kind, len(lines), hashes[-1]))
        self._hash = hashes[-1]
        self._size = end

    def _meet(self, mark: tuple[int, str, bytes | None] | None) -> None:
        """S3: the chain's head against its mark in the marks folder. The same record:
        it opens (a held line is let go). One record short, the held line following the
        chain: it is appended again (as G23). Fewer records: ``ROLLED_BACK``. Anything
        else: ``MARK_MISMATCH``."""
        if mark is None:
            raise SnsFolderError("MARK_MISSING")
        seq, record_hash, line = mark
        count = len(self._records)
        if (count, self._hash) == (seq, record_hash):
            if line is not None:
                self._folder.marks.settle(self._kind, seq, record_hash)
            return
        if line is not None and count == seq - 1:
            if line_hash(line) != record_hash:
                raise SnsFolderError("MARK_MISMATCH")
            try:
                record = _record(line, seq, self._hash)
            except SnsFolderError:
                raise SnsFolderError("MARK_MISMATCH") from None
            self._add(line, seq, record_hash, record)
            return
        raise SnsFolderError("ROLLED_BACK" if count < seq else "MARK_MISMATCH")

    def records(self) -> tuple[dict[str, Any], ...]:
        self._folder._live()
        return tuple(json.loads(canonical(r)) for r in self._records)

    def append(self, record: dict[str, Any]) -> None:
        folder = self._folder
        folder._live()
        seq = len(self._records) + 1
        line = canonical({"seq": seq, "prev": self._hash, "record": record})
        new_hash = line_hash(line)
        try:
            folder.marks.hold(self._kind, seq, new_hash, line)  # S3: the mark first
        except SnsFolderError as exc:
            folder._stop("WRITE_FAILED")
            raise SnsFolderError("WRITE_FAILED") from exc
        self._add(line, seq, new_hash, json.loads(line)["record"])

    def _add(self, line: bytes, seq: int, new_hash: str, record: dict[str, Any]) -> None:
        """Append a held line, raise its head, then let its mark's line go."""
        folder = self._folder
        folder._append_line(self._name, line, self._size)
        try:
            folder._replace(self._head, folder._mark(self._kind, seq, new_hash))
        except SnsFolderError as exc:
            raise SnsFolderError("OUTCOME_UNKNOWN") from exc
        self._records.append(record)
        self._hash = new_hash
        self._size += len(line) + 1
        try:
            folder.marks.settle(self._kind, seq, new_hash)
        except SnsFolderError as exc:
            folder._stop("WRITE_FAILED")
            raise SnsFolderError("OUTCOME_UNKNOWN") from exc


def _record(line: bytes, seq: int, previous: str) -> dict[str, Any]:
    """The record of chain line ``seq`` joined to ``previous`` (``CHAIN_BROKEN``)."""
    try:
        document = _parse(line)
    except ValueError:
        raise SnsFolderError("CHAIN_BROKEN") from None
    if set(document) != {"seq", "prev", "record"} or document["seq"] != seq:
        raise SnsFolderError("CHAIN_BROKEN")
    if document["prev"] != previous or not isinstance(document["record"], dict):
        raise SnsFolderError("CHAIN_BROKEN")
    record: dict[str, Any] = document["record"]
    return record


def _take_lock(directory: int) -> None:
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise SnsFolderError("FOLDER_IN_USE") from exc
    except OSError as exc:
        raise SnsFolderError("LOCK_UNAVAILABLE") from exc


def _open_folder(path: Path) -> int:
    if not path.is_absolute() or ".." in path.parts:
        raise SnsFolderError("BAD_PATH")
    if os.path.realpath(path) != os.path.normpath(path):
        raise SnsFolderError("SYMLINK_IN_PATH")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        directory = os.open(path, flags)
    except OSError as exc:
        raise SnsFolderError("DIR_UNAVAILABLE") from exc
    try:
        info = os.fstat(directory)
        parent = os.stat("..", dir_fd=directory)
        uid = os.geteuid()
        if info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700:
            raise SnsFolderError("DIR_NOT_PRIVATE")
        if parent.st_uid not in (uid, 0):
            raise SnsFolderError("PARENT_NOT_PRIVATE")
        if not parent.st_mode & stat.S_ISVTX and parent.st_mode & _OTHERS_WRITE:
            raise SnsFolderError("PARENT_NOT_PRIVATE")
    except OSError as exc:
        os.close(directory)
        raise SnsFolderError("DIR_UNAVAILABLE") from exc
    except BaseException:
        os.close(directory)
        raise
    return directory


def _check_file(fd: int, limit: int) -> os.stat_result:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        raise SnsFolderError("NOT_A_FILE")
    if info.st_uid != os.geteuid() or info.st_mode & _PRIVATE:
        raise SnsFolderError("NOT_PRIVATE")
    if info.st_nlink != 1:
        raise SnsFolderError("LINKED")
    if info.st_size > limit:
        raise SnsFolderError("TOO_LARGE")
    return info


def _write_all(ops: FileOps, fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[ops.write(fd, view.tobytes()) :]
