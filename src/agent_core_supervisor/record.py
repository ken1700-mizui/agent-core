"""The Deadline Supervisor's record (DS-01, DS-02; D21). Same durability model
as P2's execution record (the broker package's record module).

Files (one directory, owned by the supervisor's user, 0700):
- ``<record>``: append-only JSON lines ``{seq, prev, event, mac}``; line 0 is the
  genesis with a random ``record_id``, written only by ``SupervisorRecord.create``
  (the explicit initialisation). ``open`` never creates anything.
- ``<record>.head``: the last line's ``seq`` and hash with the ``record_id`` and a
  MAC, replaced atomically (write, fsync, rename, fsync of the directory).
- ``<record>.lock``: an exclusive ``flock`` taken before anything is read.

``open`` refuses (``SupervisorRecordError``; the supervisor then goes FAIL_SAFE):
a missing record or head (a lost record is not a fresh one), an empty record or
one without its genesis (replaced by an empty file), a file that is not a regular
file, is a link, is not owned by this user or is readable by others, a changed or
reordered line, complete lines lost at the end (the head names a later line), a
record put in another's place (``record_id``). A head exactly one line behind
(a crash between a line and its head) is moved forward. A partial last line (a
write that was never acknowledged) is cut off and reported.

A failed write or fsync marks the record ``broken``: nothing more is written,
and the caller keeps enforcing what it already holds in memory.
Not detected, and not claimed: a consistent roll-back of the record and its
head to an older genuine copy, or changes by someone who holds the key (root).
"""

from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import secrets
import stat
from pathlib import Path
from typing import Any

_DOMAIN = b"agent-core/deadline-supervisor-record/v2\x00"
_HEAD_DOMAIN = b"agent-core/deadline-supervisor-head/v2\x00"


class SupervisorRecordError(Exception):
    pass


class SupervisorRecordBusyError(SupervisorRecordError):
    pass


class SupervisorRecordLimitError(SupervisorRecordError):
    """D89-B (C1): bytes given to ``SupervisorRecord.verify_bytes`` exceed
    a bound the caller injected; nothing of them was parsed."""


def _bound(name: str, value: object) -> int:
    if type(value) is not int:
        raise TypeError(f"{name} is an int")
    if value < 1:
        raise ValueError(f"{name} is at least 1")
    return value


def _complete_lines(data: bytes) -> int:
    """D91-A (D90-01): the number of lines ``SupervisorRecord._load`` will
    parse in ``data``, counted without copying or splitting it. ``_load``
    parses ``data[:good_end]`` (``good_end`` = one past the last LF; the
    rest is a partial tail it never parses) split by ``bytes.splitlines``,
    which ends a line at LF, CR or CRLF (and at nothing else for bytes).
    That slice ends with LF, so every line in it is terminated: the count
    is its LFs plus its CRs minus its CRLF pairs (each pair ends one line)."""
    good_end = data.rfind(b"\n") + 1
    return (
        data.count(b"\n", 0, good_end)
        + data.count(b"\r", 0, good_end)
        - data.count(b"\r\n", 0, good_end)
    )


def head_path(path: Path) -> Path:
    return path.with_name(path.name + ".head")


def lock_path(path: Path) -> Path:
    return path.with_name(path.name + ".lock")


def _sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def acquire_lock(path: Path) -> int:
    """D61 (D60-R01): the record lock for a holder other than a record (a
    transition lease); ``SupervisorRecordBusyError`` when someone holds it."""
    return _lock(path)


def _lock(path: Path) -> int:
    fd = os.open(lock_path(path), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        os.close(fd)
        raise SupervisorRecordBusyError("another supervisor holds the record") from exc
    return fd


def _check_file(fd: int, what: str) -> None:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        raise SupervisorRecordError(f"the {what} is not a regular file")
    if info.st_uid != os.geteuid():
        raise SupervisorRecordError(f"the {what} is not owned by this user")
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise SupervisorRecordError(f"the {what} is readable by group or others")


def _read(path: Path, what: str) -> bytes:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError as exc:
        raise SupervisorRecordError(f"the {what} is missing") from exc
    except OSError as exc:
        raise SupervisorRecordError(f"the {what} cannot be opened (a link?)") from exc
    try:
        _check_file(fd, what)
        chunks = []
        while chunk := os.read(fd, 1 << 20):
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


class SupervisorRecord:
    def __init__(
        self, path: Path, key: bytes, lock: int, fd: int, lines: list[dict[str, Any]]
    ) -> None:
        self._path = path
        self._key = key
        self._lock = lock
        self._fd = fd
        self._lines = lines
        self.broken: str | None = None
        self.repaired_partial_tail = False

    # ------------------------------------------------------------ MACs

    def _mac(self, line: dict[str, Any]) -> str:
        body = json.dumps({k: line[k] for k in ("seq", "prev", "event")}, sort_keys=True)
        return hmac.new(self._key, _DOMAIN + body.encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def _hash(raw: bytes) -> str:
        return hashlib.sha256(raw).hexdigest()

    def _head_doc(self, seq: int, digest: str) -> dict[str, Any]:
        doc: dict[str, Any] = {"record_id": self.record_id, "seq": seq, "hash": digest}
        body = json.dumps(doc, sort_keys=True).encode()
        doc["mac"] = hmac.new(self._key, _HEAD_DOMAIN + body, hashlib.sha256).hexdigest()
        return doc

    @property
    def record_id(self) -> str:
        return str(self._lines[0]["event"]["record_id"])

    @property
    def entries(self) -> list[dict[str, Any]]:
        """The events after the genesis."""
        return [line["event"] for line in self._lines[1:]]

    # ------------------------------------------------------------ create and open

    @classmethod
    def create(cls, path: Path, key: bytes) -> SupervisorRecord:
        """The explicit initialisation: refused when a record or head exists."""
        if len(key) < 16:
            raise ValueError("the record key is at least 16 bytes")
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = _lock(path)
        try:
            if path.exists() or head_path(path).exists():
                raise SupervisorRecordError("a record already exists: it is opened, never created")
            fd = os.open(
                path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_APPEND | os.O_NOFOLLOW, 0o600
            )
            record = cls(path, key, lock, fd, [])
            genesis = {"kind": "genesis", "record_id": secrets.token_hex(16)}
            record._append_line(genesis, seq=0, prev="0" * 64)
            _sync_dir(path.parent)
            return record
        except BaseException:
            os.close(lock)
            raise

    @classmethod
    def open(cls, path: Path, key: bytes) -> SupervisorRecord:
        if len(key) < 16:
            raise ValueError("the record key is at least 16 bytes")
        lock = _lock(path)
        try:
            data = _read(path, "record")
            head = _read(head_path(path), "head")
            record = cls(path, key, lock, -1, [])
            record._load(data, head)
            record._fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW)
            _check_file(record._fd, "record")
            if record.repaired_partial_tail:
                os.ftruncate(record._fd, len(record._good))
                os.fsync(record._fd)
            if record._head_behind:
                record._write_head()
            return record
        except BaseException:
            os.close(lock)
            raise

    @classmethod
    def inspect(cls, path: Path, key: bytes) -> tuple[str, list[dict[str, Any]], bool]:
        """D59 (D58-04): read and verify the record WITHOUT changing anything
        (no partial tail cut, no head moved): its id, its events and whether a
        partial last line is present. Takes the lock for the read only, so it
        fails (``SupervisorRecordBusyError``) while a supervisor holds it."""
        if len(key) < 16:
            raise ValueError("the record key is at least 16 bytes")
        lock = _lock(path)
        try:
            record = cls(path, key, lock, -1, [])
            record._load(_read(path, "record"), _read(head_path(path), "head"))
            return record.record_id, record.entries, record.repaired_partial_tail
        finally:
            os.close(lock)

    @classmethod
    def inspect_locked(cls, path: Path, key: bytes) -> tuple[str, list[dict[str, Any]], bool]:
        """D61 (D60-R01): like ``inspect`` but for a caller that ALREADY holds
        the record lock (a transition lease) and keeps it afterwards."""
        if len(key) < 16:
            raise ValueError("the record key is at least 16 bytes")
        record = cls(path, key, -1, -1, [])
        record._load(_read(path, "record"), _read(head_path(path), "head"))
        return record.record_id, record.entries, record.repaired_partial_tail

    @classmethod
    def verify_bytes(
        cls,
        data: bytes,
        head_raw: bytes,
        key: bytes,
        *,
        max_record_bytes: int,
        max_head_bytes: int,
        max_lines: int,
    ) -> tuple[str, list[dict[str, Any]], bool]:
        """D89-B (C1, OD-87-6): verify a record and its head that the caller
        ALREADY holds as bytes -- the same validation as ``inspect``
        (``_load``: structure, chain, MACs, genesis, head MAC, record id,
        head correspondence, a head one line behind, a partial last line)
        and the same result ``(record_id, events, partial)``.

        Pure: it opens no path, takes no lock, writes or repairs nothing
        (a partial last line is reported, never cut; a head one line behind
        is accepted, never moved) and holds no operational authority.

        Input contract (checked BEFORE any parsing):
        - ``data``, ``head_raw`` and ``key`` are ``bytes``; otherwise
          ``TypeError``. A key shorter than 16 bytes is ``ValueError``.
        - The bounds are injected by the caller (no default is an approved
          production threshold): each is an ``int`` of at least 1
          (``TypeError``/``ValueError``). ``len(data) > max_record_bytes``,
          ``len(head_raw) > max_head_bytes`` or more than ``max_lines``
          complete lines is ``SupervisorRecordLimitError``. D91-A: a
          complete line is one the parser parses -- ended by LF, CR or CRLF
          before the last LF (``_complete_lines``); bytes after the last LF
          are a partial tail, bounded by ``max_record_bytes`` only. The count
          is taken before any JSON parsing and before any line list exists.
        - The bounds limit what is parsed here. They do NOT limit how the
          caller acquired or allocated the bytes: that is the caller's
          bound.

        Results: verified bytes return as ``inspect`` does; anything that is
        not a verified record raises ``SupervisorRecordError`` with the same
        message as ``inspect`` for the same bytes. One deliberate difference
        for this interface only: a parser resource failure (JSON nesting
        beyond the parser's recursion bound) is ``SupervisorRecordError``,
        where ``inspect`` lets ``RecursionError`` through (unchanged)."""
        if type(data) is not bytes or type(head_raw) is not bytes:
            raise TypeError("the record and its head are bytes")
        if type(key) is not bytes:
            raise TypeError("the record key is bytes")
        if len(key) < 16:
            raise ValueError("the record key is at least 16 bytes")
        max_record_bytes = _bound("max_record_bytes", max_record_bytes)
        max_head_bytes = _bound("max_head_bytes", max_head_bytes)
        max_lines = _bound("max_lines", max_lines)
        if len(data) > max_record_bytes:
            raise SupervisorRecordLimitError(f"the record exceeds {max_record_bytes} bytes")
        if len(head_raw) > max_head_bytes:
            raise SupervisorRecordLimitError(f"the head exceeds {max_head_bytes} bytes")
        if _complete_lines(data) > max_lines:  # D91-A: the lines the parser parses
            raise SupervisorRecordLimitError(f"the record exceeds {max_lines} lines")
        record = cls(Path(), key, -1, -1, [])
        try:
            record._load(data, head_raw)
        except RecursionError as exc:
            raise SupervisorRecordError("a line nesting exceeds the parser's bound") from exc
        return record.record_id, record.entries, record.repaired_partial_tail

    def _load(self, data: bytes, head_raw: bytes) -> None:
        if not data:
            raise SupervisorRecordError("the record is empty (no genesis): replaced or lost")
        good_end = data.rfind(b"\n") + 1
        self.repaired_partial_tail = good_end != len(data)
        self._good = data[:good_end]
        prev = "0" * 64
        hashes: list[str] = []
        for n, raw in enumerate(self._good.splitlines()):
            try:
                line = json.loads(raw)
            except ValueError as exc:
                raise SupervisorRecordError(f"line {n} does not parse") from exc
            if not isinstance(line, dict) or line.get("seq") != n or line.get("prev") != prev:
                raise SupervisorRecordError(f"line {n} breaks the chain")
            if not hmac.compare_digest(str(line.get("mac")), self._mac(line)):
                raise SupervisorRecordError(f"line {n} fails its MAC")
            if n == 0 and (line["event"].get("kind") != "genesis"):
                raise SupervisorRecordError("the first line is not the genesis")
            self._lines.append(line)
            prev = self._hash(raw)
            hashes.append(prev)
        if not self._lines:
            raise SupervisorRecordError("the record has no genesis")
        try:
            head = json.loads(head_raw)
            mac = head.pop("mac")
            body = json.dumps(head, sort_keys=True).encode()
            good = hmac.compare_digest(
                mac, hmac.new(self._key, _HEAD_DOMAIN + body, hashlib.sha256).hexdigest()
            )
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise SupervisorRecordError("the head does not parse") from exc
        if not good or head.get("record_id") != self.record_id:
            raise SupervisorRecordError("the head belongs to another record or is forged")
        last = len(self._lines) - 1
        seq = head.get("seq")
        if not isinstance(seq, int) or seq > last:
            raise SupervisorRecordError("complete lines are missing at the end")
        if hashes[seq] != head.get("hash"):
            raise SupervisorRecordError("the head names another line")
        if seq < last - 1:
            raise SupervisorRecordError("the head is more than one line behind")
        self._head_behind = seq == last - 1

    # ------------------------------------------------------------ writes

    def _append_line(self, event: dict[str, Any], *, seq: int, prev: str) -> None:
        line: dict[str, Any] = {"seq": seq, "prev": prev, "event": event}
        line["mac"] = self._mac(line)
        raw = json.dumps(line, sort_keys=True).encode()
        data = raw + b"\n"
        try:
            if os.write(self._fd, data) != len(data):
                raise OSError("a partial write")
            os.fsync(self._fd)
        except OSError as exc:
            self.broken = f"write failed: {exc}"
            raise
        self._lines.append(line)
        self._last_hash = self._hash(raw)
        self._write_head()

    def _write_head(self) -> None:
        last = len(self._lines) - 1
        raw = json.dumps(self._lines[last], sort_keys=True).encode()
        doc = self._head_doc(last, self._hash(raw))
        tmp = head_path(self._path).with_suffix(".tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            try:
                data = json.dumps(doc, sort_keys=True).encode()
                if os.write(fd, data) != len(data):
                    raise OSError("a partial head write")
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, head_path(self._path))
            _sync_dir(self._path.parent)
        except OSError as exc:
            self.broken = f"head write failed: {exc}"
            raise

    def append(self, event: dict[str, Any]) -> None:
        if self.broken is not None:
            raise OSError(f"the record is broken: {self.broken}")
        last = self._lines[-1]
        prev = self._hash(json.dumps(last, sort_keys=True).encode())
        self._append_line(event, seq=len(self._lines), prev=prev)

    def close(self) -> None:
        if self._fd >= 0:
            os.close(self._fd)
            self._fd = -1
        os.close(self._lock)
