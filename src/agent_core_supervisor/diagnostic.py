"""The Deadline Supervisor's diagnostic record (D57 4.4, option A; D58-05; D59).

An authenticated, append-only file next to the main record for observations
that no existing main-record event carries (removals of parent cgroups, failed
kill attempts, the persistence time of a confirmation). It is **evidence only**
(L2): the supervisor never reads it back, never replays it into its runtime
state (L1), and nothing that happens to it changes a safety decision or stops
enforcement.

Files (the main record's directory, this user's, 0600):
- ``<record>.diag``: JSON lines ``{seq, prev, row, mac}``; line 0 is the
  genesis, bound to the main record's ``record_id``. The MAC domain of a line
  is its own (``_ROW_DOMAIN``), different from the main record's and from the
  head's.
- ``<record>.diag.head``: the last line's ``seq`` and hash, MACed in its own
  domain (``_HEAD_DOMAIN``), replaced atomically.

The main record's files, its MAC domain (v2) and its replay are unchanged; a
reader of the main record never opens these files.

Bounds (none of them silent):
- a row larger than ``max_row_bytes`` is written as an ``oversize`` row;
- a full queue counts the row as ``dropped`` (its number ``n`` is then
  missing) and writes an ``overflow`` row when it can;
- a file that would grow past ``max_file_bytes`` gets one ``exhausted`` row and
  nothing more but the seal (room for both is reserved);
- a failed write, fsync or head update stops the writer (``failed``).

Every submitted row gets the next number ``n`` when it is submitted, before it
is queued, so a row that never reaches the disk leaves a gap. A collection is
complete only when its ``begin`` and ``seal`` rows are durable under a head that
names the last line, every ``n`` from the begin to the seal is present once,
and the seal reports nothing dropped, cut, exhausted or failed
(``verify_diagnostic``). A valid prefix alone is never complete; a writer that
could not record its own failure leaves no seal, and that is incomplete too.
A crash between an operation and its row leaves the row missing: the
collection is then incomplete -- never evidence that someone else acted.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import queue
import secrets
import stat
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_ROW_DOMAIN = b"agent-core/deadline-supervisor-diagnostic-row/v1\x00"
_HEAD_DOMAIN = b"agent-core/deadline-supervisor-diagnostic-head/v1\x00"

MAX_ROW_BYTES = 4_096
MAX_QUEUE = 1_024
MAX_FILE_BYTES = 8 * 1024 * 1024


def diag_path(record_path: Path) -> Path:
    return record_path.with_name(record_path.name + ".diag")


def diag_head_path(record_path: Path) -> Path:
    return record_path.with_name(record_path.name + ".diag.head")


def _mac(key: bytes, domain: bytes, doc: dict[str, Any]) -> str:
    body = json.dumps(doc, sort_keys=True).encode()
    return hmac.new(key, domain + body, hashlib.sha256).hexdigest()


def _line_mac(key: bytes, line: dict[str, Any]) -> str:
    return _mac(key, _ROW_DOMAIN, {k: line[k] for k in ("seq", "prev", "row")})


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


class DiagnosticError(Exception):
    pass


@dataclass
class DiagnosticWriter:
    """Writes rows from its own thread: ``submit`` never blocks and never does
    I/O, so it may be called under the supervisor's lock."""

    record_path: Path
    key: bytes
    record_id: str
    max_row_bytes: int = MAX_ROW_BYTES
    max_queue: int = MAX_QUEUE
    max_file_bytes: int = MAX_FILE_BYTES
    start_thread: bool = True
    fsync: Callable[[int], None] = os.fsync
    submitted: int = 0
    written: int = 0
    dropped: int = 0
    oversize: int = 0
    exhausted: bool = False
    failed: str | None = None
    _queue: queue.Queue[Any] = field(init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _pending_overflow: int = 0
    _seals: list[tuple[str, int]] = field(default_factory=list, repr=False)
    _thread: threading.Thread | None = None
    _fd: int = -1
    _size: int = 0
    _last: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.max_row_bytes < 256 or self.max_queue < 1:
            raise ValueError("diagnostic bounds are too small")
        if self.max_file_bytes < 8 * self.max_row_bytes:
            raise ValueError("the diagnostic file must hold several rows")
        self._queue = queue.Queue(maxsize=self.max_queue)
        try:
            self._open()
        except (OSError, ValueError, DiagnosticError) as exc:
            self.failed = f"open: {type(exc).__name__}: {exc}"
        if self.start_thread:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    # ------------------------------------------------------------ submit (no I/O)

    def submit(self, kind: str, **fields: Any) -> int:
        """Number the row and queue it; never blocks. A full queue counts it
        as dropped (its number stays missing: the collection is incomplete)."""
        with self._lock:
            self.submitted += 1
            n = self.submitted
            row = {"kind": kind, "n": n, **fields}
            try:
                self._queue.put_nowait(row)
            except queue.Full:
                self.dropped += 1
                self._pending_overflow += 1
            return n

    def begin(self, scope: str) -> int:
        return self.submit("begin", scope=scope)

    def seal(self, scope: str) -> None:
        """The completion boundary of ``scope``: written after every row
        submitted before it (by number), never dropped, never blocking -- it
        is kept apart from the bounded queue."""
        with self._lock:
            self._seals.append((scope, self.submitted))

    def flush(self, timeout: float = 5.0) -> bool:
        """For tests and orderly shutdown: True when everything queued was
        handled (written, or counted as lost)."""
        if self._thread is None:
            self.run_pending()
            return True
        done = threading.Event()
        self._queue.put(done)
        return done.wait(timeout)

    def close(self) -> None:
        if self._fd >= 0:
            os.close(self._fd)
            self._fd = -1

    # ------------------------------------------------------------ the writer

    def run_pending(self) -> None:
        """Handle what is queued now (the thread's loop; tests without a thread)."""
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                self._write_seals(None)
                return
            self._handle(item)

    def _run(self) -> None:
        while True:
            try:
                item = self._queue.get(timeout=0.05)
            except queue.Empty:
                self._write_seals(None)
                continue
            self._handle(item)

    def _write_seals(self, before_n: int | None) -> None:
        """Every seal whose rows (numbers up to its own) are all handled:
        those before ``before_n``, or all when the queue is empty."""
        while True:
            with self._lock:
                if not self._seals or (before_n is not None and self._seals[0][1] >= before_n):
                    return
                scope, upto = self._seals.pop(0)
                counts = {
                    "submitted": upto,
                    "written": self.written,
                    "dropped": self.dropped,
                    "oversize": self.oversize,
                    "exhausted": self.exhausted,
                }
            self._write({"kind": "seal", "scope": scope, **counts}, reserved=True)

    def _handle(self, item: Any) -> None:
        if isinstance(item, threading.Event):
            self._write_seals(None)
            item.set()
            return
        self._write_seals(item.get("n"))
        with self._lock:
            overflow, self._pending_overflow = self._pending_overflow, 0
        if overflow:
            self._write({"kind": "overflow", "dropped": overflow}, reserved=True, counted=False)
        raw = json.dumps(item, sort_keys=True).encode()
        if len(raw) > self.max_row_bytes:
            with self._lock:
                self.oversize += 1
            item = {"kind": "oversize", "n": item["n"], "of": item["kind"], "bytes": len(raw)}
        self._write(item)

    def _write(self, row: dict[str, Any], *, reserved: bool = False, counted: bool = True) -> None:
        if self.failed is not None or self._last is None:
            return  # nothing more is written; the missing rows make it incomplete
        line: dict[str, Any] = {
            "seq": self._last["seq"] + 1,
            "prev": _hash(json.dumps(self._last, sort_keys=True).encode()),
            "row": row,
        }
        line["mac"] = _line_mac(self.key, line)
        data = json.dumps(line, sort_keys=True).encode() + b"\n"
        room = self.max_file_bytes - (0 if reserved else 2 * self.max_row_bytes)
        if self._size + len(data) > room:
            if reserved or self.exhausted:
                return
            with self._lock:
                self.exhausted = True
            self._write({"kind": "exhausted", "at_n": row.get("n")}, reserved=True, counted=False)
            return
        try:
            if os.write(self._fd, data) != len(data):
                raise OSError("a partial diagnostic write")
            self.fsync(self._fd)
            self._last = line
            self._size += len(data)
            self._write_head()
        except OSError as exc:
            self.failed = f"write: {exc}"
            return
        if counted and "n" in row:
            with self._lock:
                self.written += 1

    def _write_head(self) -> None:
        assert self._last is not None  # noqa: S101
        doc: dict[str, Any] = {
            "record_id": self.record_id,
            "seq": self._last["seq"],
            "hash": _hash(json.dumps(self._last, sort_keys=True).encode()),
        }
        doc["mac"] = _mac(self.key, _HEAD_DOMAIN, doc)
        head = diag_head_path(self.record_path)
        tmp = head.with_name(head.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        try:
            body = json.dumps(doc, sort_keys=True).encode()
            if os.write(fd, body) != len(body):
                raise OSError("a partial diagnostic head write")
            self.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, head)
        dfd = os.open(head.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            self.fsync(dfd)
        finally:
            os.close(dfd)

    def _open(self) -> None:
        path = diag_path(self.record_path)
        if path.exists() or path.is_symlink():
            # an existing file is continued only when it verifies and is this
            # record's; anything else is left alone and the writer fails
            lines, _ = _load(self.record_path, self.key, require_head=True)
            if lines[0]["row"].get("record_id") != self.record_id:
                raise DiagnosticError("the diagnostic file belongs to another record")
            self._fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
            _check(self._fd)
            self._last = lines[-1]
            self._size = os.fstat(self._fd).st_size
            return
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND | os.O_NOFOLLOW
        self._fd = os.open(path, flags, 0o600)
        genesis: dict[str, Any] = {
            "seq": 0,
            "prev": "0" * 64,
            "row": {
                "kind": "genesis",
                "record_id": self.record_id,
                "diag_id": secrets.token_hex(16),
                "limits": {
                    "max_row_bytes": self.max_row_bytes,
                    "max_queue": self.max_queue,
                    "max_file_bytes": self.max_file_bytes,
                },
            },
        }
        genesis["mac"] = _line_mac(self.key, genesis)
        data = json.dumps(genesis, sort_keys=True).encode() + b"\n"
        if os.write(self._fd, data) != len(data):
            raise OSError("a partial diagnostic genesis")
        self.fsync(self._fd)
        self._last = genesis
        self._size = len(data)
        self._write_head()


def _check(fd: int) -> None:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise DiagnosticError("the diagnostic file is not one regular file")
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise DiagnosticError("the diagnostic file is not private to this user")


def _read(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        _check(fd)
        chunks = []
        while chunk := os.read(fd, 1 << 20):
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _load(
    record_path: Path, key: bytes, *, require_head: bool
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Every complete line, its chain and MACs checked; and the head (checked)."""
    data = _read(diag_path(record_path))
    lines: list[dict[str, Any]] = []
    prev = "0" * 64
    for n, raw in enumerate(data.split(b"\n")[:-1]):
        try:
            line = json.loads(raw)
        except ValueError as exc:
            raise DiagnosticError(f"diagnostic line {n} does not parse") from exc
        if not isinstance(line, dict) or line.get("seq") != n or line.get("prev") != prev:
            raise DiagnosticError(f"diagnostic line {n} breaks the chain")
        if not hmac.compare_digest(str(line.get("mac")), _line_mac(key, line)):
            raise DiagnosticError(f"diagnostic line {n} fails its MAC")
        lines.append(line)
        prev = _hash(json.dumps(line, sort_keys=True).encode())
    if not lines or lines[0]["row"].get("kind") != "genesis":
        raise DiagnosticError("the diagnostic file has no genesis")
    head: dict[str, Any] | None = None
    try:
        doc = json.loads(_read(diag_head_path(record_path)))
        mac = doc.pop("mac")
        if hmac.compare_digest(str(mac), _mac(key, _HEAD_DOMAIN, doc)):
            head = doc
    except (OSError, ValueError, KeyError, TypeError, AttributeError, DiagnosticError):
        head = None
    if require_head and head is None:
        raise DiagnosticError("the diagnostic head is missing or forged")
    return lines, head


@dataclass(frozen=True)
class DiagnosticVerdict:
    complete: bool
    problems: tuple[str, ...]
    rows: tuple[dict[str, Any], ...]


def verify_diagnostic(
    record_path: Path, key: bytes, record_id: str, scope: str
) -> DiagnosticVerdict:
    """L3: the rows of collection ``scope`` and whether they are COMPLETE
    (D58-05). Anything that cannot be proven is incomplete."""
    problems: list[str] = []
    try:
        lines, head = _load(record_path, key, require_head=False)
    except (OSError, DiagnosticError) as exc:
        return DiagnosticVerdict(False, (f"unreadable: {exc}",), ())
    if lines[0]["row"].get("record_id") != record_id:
        return DiagnosticVerdict(False, ("bound to another main record",), ())
    if head is None:
        problems.append("no valid head")
    elif head.get("record_id") != record_id:
        problems.append("the head belongs to another record")
    elif head.get("seq") != lines[-1]["seq"] or head.get("hash") != _hash(
        json.dumps(lines[-1], sort_keys=True).encode()
    ):
        problems.append("the head does not name the last line (a missing or unacknowledged suffix)")
    rows = [line["row"] for line in lines[1:]]
    begins = [i for i, r in enumerate(rows) if r.get("kind") == "begin" and r.get("scope") == scope]
    seals = [i for i, r in enumerate(rows) if r.get("kind") == "seal" and r.get("scope") == scope]
    if len(begins) != 1:
        problems.append("no single begin of the scope")
    if len(seals) != 1:
        problems.append("no single seal of the scope (collection not completed)")
    if problems:
        return DiagnosticVerdict(False, tuple(problems), tuple(rows))
    first, last = begins[0], seals[0]
    if last < first:
        return DiagnosticVerdict(False, ("the seal comes before the begin",), tuple(rows))
    seal = rows[last]
    n_from, n_to = rows[first]["n"], seal["submitted"]
    inside = rows[first : last + 1]
    numbers = [r["n"] for r in inside if "n" in r and r.get("kind") != "seal"]
    if sorted(numbers) != list(range(n_from, n_to + 1)):
        problems.append("rows are missing or repeated between the begin and the seal")
    for name in ("dropped", "oversize"):
        if seal.get(name):
            problems.append(f"{name}: {seal[name]}")
    if seal.get("exhausted"):
        problems.append("the diagnostic file was exhausted")
    if any(r.get("kind") in ("overflow", "oversize", "exhausted") for r in inside):
        problems.append("an overflow, oversize or exhausted row inside the scope")
    return DiagnosticVerdict(not problems, tuple(problems), tuple(inside))
