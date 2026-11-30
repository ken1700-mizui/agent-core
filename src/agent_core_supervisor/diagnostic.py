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

D61 (D60-R02, R07, R08):
- Every line and the head are checked for their STRUCTURE before any field
  is used; anything malformed is a ``DiagnosticError`` (the writer then
  fails, the verifier says incomplete) and never stops the supervisor.
- A file whose last line is cut (no final newline) is never continued and
  never complete.
- A collection is bound, at its ``begin``, to a predetermined inventory of
  REQUIRED observations (its digest); it is complete only when every
  required observation is present between the begin and the seal. With no
  inventory it is never complete; an empty inventory is complete only when
  the caller says the scope is approved to be empty.
- Rows are sized BEFORE they are queued; pending seals are bounded;
  ``flush`` never waits past its timeout; ``close`` stops the writer and
  closes the file under the writer's own lock, with a bounded wait.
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
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_ROW_DOMAIN = b"agent-core/deadline-supervisor-diagnostic-row/v1\x00"
_HEAD_DOMAIN = b"agent-core/deadline-supervisor-diagnostic-head/v1\x00"

MAX_ROW_BYTES = 4_096
MAX_QUEUE = 1_024
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_SEALS = 16
_LINE_KEYS = {"seq", "prev", "row", "mac"}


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


def inventory_digest(required: Iterable[tuple[str, str]]) -> str:
    """The digest a collection's ``begin`` carries for its required inventory."""
    items = sorted({(str(kind), str(key)) for kind, key in required})
    return _hash(json.dumps(items).encode())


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
    max_seals: int = MAX_SEALS
    start_thread: bool = True
    fsync: Callable[[int], None] = os.fsync
    submitted: int = 0
    written: int = 0
    dropped: int = 0
    oversize: int = 0
    seal_overflow: int = 0
    exhausted: bool = False
    failed: str | None = None
    _queue: queue.Queue[Any] = field(init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _io: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _pending_overflow: int = 0
    _seals: list[tuple[str, int]] = field(default_factory=list, repr=False)
    _stopping: threading.Event = field(default_factory=threading.Event, repr=False)
    _closed: bool = False
    _thread: threading.Thread | None = None
    _fd: int = -1
    _size: int = 0
    _last: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.max_row_bytes < 256 or self.max_queue < 1 or self.max_seals < 1:
            raise ValueError("diagnostic bounds are too small")
        if self.max_file_bytes < 8 * self.max_row_bytes:
            raise ValueError("the diagnostic file must hold several rows")
        self._queue = queue.Queue(maxsize=self.max_queue)
        try:
            self._open()
        except Exception as exc:  # noqa: BLE001 -- D60-R02: never stops the supervisor
            self.failed = f"open: {type(exc).__name__}: {exc}"[:300]
        if self.start_thread:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    # ------------------------------------------------------------ submit (no I/O)

    def submit(self, kind: str, **fields: Any) -> int:
        """Number the row, size it, and queue it; never blocks. A row too large
        is queued as an ``oversize`` marker; a full queue, a stopped or failed
        writer counts it as dropped (its number stays missing)."""
        with self._lock:
            self.submitted += 1
            n = self.submitted
            row: dict[str, Any] = {"kind": kind, "n": n, **fields}
            try:
                size = len(json.dumps(row, sort_keys=True).encode())
            except (TypeError, ValueError):
                size = self.max_row_bytes + 1
            if size > self.max_row_bytes:
                self.oversize += 1
                row = {"kind": "oversize", "n": n, "of": str(kind)[:64], "bytes": size}
            if self._closed or self.failed is not None:
                self.dropped += 1
                return n
            try:
                self._queue.put_nowait(row)
            except queue.Full:
                self.dropped += 1
                self._pending_overflow += 1
            return n

    def begin(self, scope: str, required: Iterable[tuple[str, str]] | None = None) -> int:
        """The start of collection ``scope``, bound to its required inventory."""
        if required is None:
            return self.submit("begin", scope=scope, inventory={"not_observed": "none_given"})
        items = list(required)
        return self.submit(
            "begin", scope=scope, inventory=inventory_digest(items), required=len(set(items))
        )

    def seal(self, scope: str) -> bool:
        """The completion boundary of ``scope``: written after every row
        submitted before it; never blocking; at most ``max_seals`` pending
        (beyond that it is counted and the collection stays incomplete)."""
        with self._lock:
            if len(self._seals) >= self.max_seals or self._closed:
                self.seal_overflow += 1
                return False
            self._seals.append((scope, self.submitted))
            return True

    def flush(self, timeout: float = 5.0) -> bool:
        """True when everything queued was handled within ``timeout``."""
        if self._thread is None:
            self.run_pending()
            return True
        done = threading.Event()
        try:
            self._queue.put(done, timeout=timeout)
        except queue.Full:
            return False
        return done.wait(timeout)

    def close(self, timeout: float = 2.0) -> bool:
        """Stop the writer and close the file; True when both happened within
        ``timeout`` (else the writer is marked failed and the file is left to
        the writer, never closed under it)."""
        with self._lock:
            self._closed = True
        self._stopping.set()
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():
                self.failed = self.failed or "close: the writer did not stop in time"
                return False
        if not self._io.acquire(timeout=timeout):
            self.failed = self.failed or "close: the writer holds the file"
            return False
        try:
            if self._fd >= 0:
                os.close(self._fd)
                self._fd = -1
        finally:
            self._io.release()
        return True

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
        while not self._stopping.is_set():
            try:
                item = self._queue.get(timeout=0.05)
            except queue.Empty:
                self._write_seals(None)
                continue
            self._handle(item)
        self.run_pending()  # what was queued before the stop

    def _write_seals(self, before_n: int | None) -> None:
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
                    "seal_overflow": self.seal_overflow,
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
        self._write(item)

    def _write(self, row: dict[str, Any], *, reserved: bool = False, counted: bool = True) -> None:
        with self._io:
            if self.failed is not None or self._last is None or self._fd < 0:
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
                self.exhausted = True
                exhausted = True
            else:
                exhausted = False
                try:
                    if os.write(self._fd, data) != len(data):
                        raise OSError("a partial diagnostic write")
                    self.fsync(self._fd)
                    self._last = line
                    self._size += len(data)
                    self._write_head()
                except OSError as exc:
                    self.failed = f"write: {exc}"[:300]
                    return
        if exhausted:
            self._write({"kind": "exhausted", "at_n": row.get("n")}, reserved=True, counted=False)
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
            # continued only when it verifies, ends cleanly and is this record's
            lines, head, partial = _load(self.record_path, self.key)
            if partial:
                raise DiagnosticError("the diagnostic file ends with a cut line")
            if head is None:
                raise DiagnosticError("the diagnostic head is missing or forged")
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
                    "max_seals": self.max_seals,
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


def _well_formed(line: Any) -> bool:
    return (
        isinstance(line, dict)
        and set(line) == _LINE_KEYS
        and isinstance(line["seq"], int)
        and isinstance(line["prev"], str)
        and isinstance(line["mac"], str)
        and isinstance(line["row"], dict)
        and isinstance(line["row"].get("kind"), str)
    )


def _load(
    record_path: Path, key: bytes
) -> tuple[list[dict[str, Any]], dict[str, Any] | None, bool]:
    """Every complete line (structure, chain and MAC checked), the head (None
    when missing, malformed or forged) and whether a cut last line follows."""
    data = _read(diag_path(record_path))
    partial = bool(data) and not data.endswith(b"\n")
    lines: list[dict[str, Any]] = []
    prev = "0" * 64
    for n, raw in enumerate(data.split(b"\n")[:-1]):
        try:
            line = json.loads(raw)
        except ValueError as exc:
            raise DiagnosticError(f"diagnostic line {n} does not parse") from exc
        if not _well_formed(line):
            raise DiagnosticError(f"diagnostic line {n} is malformed")
        if line["seq"] != n or line["prev"] != prev:
            raise DiagnosticError(f"diagnostic line {n} breaks the chain")
        if not hmac.compare_digest(line["mac"], _line_mac(key, line)):
            raise DiagnosticError(f"diagnostic line {n} fails its MAC")
        lines.append(line)
        prev = _hash(json.dumps(line, sort_keys=True).encode())
    if not lines or lines[0]["row"]["kind"] != "genesis":
        raise DiagnosticError("the diagnostic file has no genesis")
    head: dict[str, Any] | None = None
    try:
        doc = json.loads(_read(diag_head_path(record_path)))
        if (
            isinstance(doc, dict)
            and set(doc) == {"record_id", "seq", "hash", "mac"}
            and isinstance(doc["mac"], str)
        ):
            mac = doc.pop("mac")
            if hmac.compare_digest(mac, _mac(key, _HEAD_DOMAIN, doc)):
                head = doc
    except (OSError, ValueError, DiagnosticError):
        head = None
    return lines, head, partial


@dataclass(frozen=True)
class DiagnosticVerdict:
    complete: bool
    problems: tuple[str, ...]
    rows: tuple[dict[str, Any], ...]


def _key_of(row: dict[str, Any]) -> tuple[str, str]:
    return str(row.get("kind")), str(row.get("target", row.get("receipt_id", "")))


def verify_diagnostic(
    record_path: Path,
    key: bytes,
    record_id: str,
    scope: str,
    *,
    required: Iterable[tuple[str, str]] | None = None,
    approved_empty: bool = False,
) -> DiagnosticVerdict:
    """L3: the rows of collection ``scope`` and whether they are COMPLETE
    (D58-05, D60-R07). ``required``: the predetermined inventory of
    (kind, target) observations the collection must hold. Anything that
    cannot be proven is incomplete; this never raises."""
    try:
        return _verify(record_path, key, record_id, scope, required, approved_empty)
    except Exception as exc:  # noqa: BLE001 -- D60-R02: malformed evidence is incomplete
        return DiagnosticVerdict(False, (f"unreadable: {type(exc).__name__}: {exc}"[:300],), ())


def _verify(
    record_path: Path,
    key: bytes,
    record_id: str,
    scope: str,
    required: Iterable[tuple[str, str]] | None,
    approved_empty: bool,
) -> DiagnosticVerdict:
    problems: list[str] = []
    try:
        lines, head, partial = _load(record_path, key)
    except (OSError, DiagnosticError) as exc:
        return DiagnosticVerdict(False, (f"unreadable: {exc}",), ())
    if lines[0]["row"].get("record_id") != record_id:
        return DiagnosticVerdict(False, ("bound to another main record",), ())
    if partial:
        problems.append("a cut line follows the last complete line")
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
    if required is None:
        problems.append("no required inventory: completeness cannot be shown")
    if problems:
        return DiagnosticVerdict(False, tuple(problems), tuple(rows))
    assert required is not None  # noqa: S101 (checked above)
    wanted = {(str(k), str(v)) for k, v in required}
    first, last = begins[0], seals[0]
    if last < first:
        return DiagnosticVerdict(False, ("the seal comes before the begin",), tuple(rows))
    begin, seal = rows[first], rows[last]
    if begin.get("inventory") != inventory_digest(wanted):
        problems.append("the collection was not bound to this required inventory")
    if not wanted and not approved_empty:
        problems.append("an empty inventory that is not approved to be empty")
    n_from, n_to = begin.get("n"), seal.get("submitted")
    inside = rows[first : last + 1]
    numbers = [r["n"] for r in inside if "n" in r and r.get("kind") != "seal"]
    if not isinstance(n_from, int) or not isinstance(n_to, int):
        problems.append("the begin or seal is malformed")
    elif sorted(numbers) != list(range(n_from, n_to + 1)):
        problems.append("rows are missing or repeated between the begin and the seal")
    for name in ("dropped", "oversize", "seal_overflow"):
        if seal.get(name):
            problems.append(f"{name}: {seal[name]}")
    if seal.get("exhausted"):
        problems.append("the diagnostic file was exhausted")
    if any(r.get("kind") in ("overflow", "oversize", "exhausted") for r in inside):
        problems.append("an overflow, oversize or exhausted row inside the scope")
    present = {_key_of(r) for r in inside}
    missing = sorted(wanted - present)
    if missing:
        problems.append(f"{len(missing)} required observation(s) missing")
    return DiagnosticVerdict(not problems, tuple(problems), tuple(inside))
