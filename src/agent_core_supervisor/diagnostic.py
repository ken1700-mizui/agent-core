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

D89-C (C4): acquisition is separated from validation. ``_load`` reads the
files and hands the bytes to the pure ``_parse_lines``/``_parse_head``; the
verdict is the pure ``_judge``. ``verify_diagnostic_bytes`` runs the same
validation over bytes the caller already holds, with injected input bounds,
and touches no file. ``verify_diagnostic`` is unchanged in results,
exceptions and (absent) locking.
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
import time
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


SUPPLEMENTARY = frozenset({"persisted"})  # rows a collection may hold beyond its inventory


@dataclass(frozen=True)
class RequiredObservation:
    """D63 (D62-06): one required operation: its kind, target and episode
    (the receipt, or None for an operation outside any episode), the site
    that performs it, how many separate operations are expected, and the
    supporting fields each must carry (present, not null)."""

    kind: str
    target: str
    episode: str | None
    site: str | None = None
    count: int = 1
    fields: tuple[str, ...] = ()

    def doc(self) -> list[Any]:
        return [self.kind, self.target, self.episode, self.site, self.count, sorted(self.fields)]

    def matches(self, row: dict[str, Any]) -> bool:
        return (
            row.get("kind") == self.kind
            and row.get("target") == self.target
            and row.get("receipt_id", row.get("episode")) == self.episode
            and (self.site is None or row.get("site") == self.site)
        )


_STATES = frozenset({"absent", "empty", "populated", "unreadable", "foreign", "replaced"})
_RESULTS = frozenset({"removed_by_ds", "absent_before", "failed"})
_MANDATORY: dict[str, tuple[str, ...]] = {
    "removal": ("site", "target", "result", "start_ns", "return_ns"),
    "kill_attempt_failed": ("target", "start_ns", "return_ns"),
    "persisted": ("receipt_id", "main_seq", "persisted_ns"),
}


def _marker(value: Any) -> bool:
    """``{"not_applicable": "<why>"}`` or ``{"not_observed": "<why>"}``."""
    return (
        isinstance(value, dict)
        and len(value) == 1
        and next(iter(value)) in ("not_applicable", "not_observed")
        and isinstance(next(iter(value.values())), str)
        and bool(next(iter(value.values())))
    )


def _count_ok(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _text_ok(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def _field_ok(kind: str, name: str, value: Any) -> bool:
    """D64-05: a field's type and meaning, not only its presence."""
    if name.endswith("_ns"):
        return _count_ok(value)
    if name in ("ino", "expected_ino", "observed_ino", "main_seq"):
        return _count_ok(value) or _marker(value) or (name == "ino" and value is None)
    if name in ("receipt_id", "boot_id", "invocation"):
        return _text_ok(value) or _marker(value)
    if name in ("seen_before", "seen_after"):
        return isinstance(value, str) and value in _STATES
    if name == "result" and kind == "removal":
        return isinstance(value, str) and (
            value in _RESULTS or (value.startswith("left:") and value[5:] in _STATES)
        )
    if name == "main_ref":
        return _marker(value) or _count_ok(value)
    if name in ("site", "target", "result", "error"):
        return _text_ok(value)
    if isinstance(value, bool) or _count_ok(value) or _text_ok(value):
        return True
    return _marker(value)  # never an empty object, a list or a negative number


def observation_problems(row: dict[str, Any], extra_fields: Iterable[str] = ()) -> list[str]:
    """Every problem of one observation row: its kind's mandatory fields and
    the required ones present and valid, every present field valid, and its
    chronology (start before return)."""
    kind = str(row.get("kind"))
    problems: list[str] = []
    for name in (*_MANDATORY.get(kind, ()), *extra_fields):
        if name not in row or row[name] is None:
            problems.append(f"{kind} lacks {name}")
    for name, value in row.items():
        if name in ("kind", "n", "v") or value is None:
            continue
        if not _field_ok(kind, name, value):
            problems.append(f"{kind} has an invalid {name}")
    start, end = row.get("start_ns"), row.get("return_ns")
    if isinstance(start, int) and isinstance(end, int) and start > end:
        problems.append(f"{kind} returns before it starts")
    if kind == "removal" and row.get("result") == "failed" and not _text_ok(row.get("error")):
        problems.append("a failed removal without its error")
    return problems


def inventory_digest(required: Iterable[RequiredObservation], run_id: str) -> str:
    """The digest a collection's ``begin`` carries: its run and its inventory."""
    items = sorted(json.dumps(r.doc(), sort_keys=True) for r in required)
    return _hash(json.dumps({"run_id": run_id, "required": items}).encode())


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

    def begin(
        self,
        scope: str,
        required: Iterable[RequiredObservation] | None = None,
        *,
        run_id: str = "",
    ) -> int:
        """The start of collection ``scope``, bound to its run and inventory."""
        if required is None:
            return self.submit("begin", scope=scope, inventory={"not_observed": "none_given"})
        items = list(required)
        return self.submit(
            "begin",
            scope=scope,
            run_id=run_id,
            inventory=inventory_digest(items, run_id),
            required=sum(r.count for r in items),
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
        """True when everything queued was handled within ``timeout`` -- one
        absolute deadline for the whole call (D62-07). D64-06: the caller
        never performs the writes itself (a slow fsync would hold it past its
        timeout): without the writer's thread there is nothing that can write
        within a finite timeout, so a non-empty queue is reported as not
        flushed, at once, and the rows stay queued (incomplete evidence until
        ``run_pending`` -- synchronous and NOT time-bounded -- writes them)."""
        deadline = time.monotonic() + timeout
        if self._thread is None:
            return self._queue.empty() and not self._seals
        done = threading.Event()
        try:
            self._queue.put(done, timeout=max(0.0, deadline - time.monotonic()))
        except queue.Full:
            return False
        return done.wait(max(0.0, deadline - time.monotonic()))

    def close(self, timeout: float = 2.0) -> bool:
        """Stop the writer and close the file; True when both happened within
        ``timeout`` (else the writer is marked failed and the file is left to
        the writer, never closed under it)."""
        deadline = time.monotonic() + timeout
        with self._lock:
            self._closed = True
        self._stopping.set()
        if self._thread is not None:
            self._thread.join(max(0.0, deadline - time.monotonic()))
            if self._thread.is_alive():
                # D62-07: the writer closes its own file when it stops
                self.failed = self.failed or "close: the writer did not stop in time"
                return False
        if not self._io.acquire(timeout=max(0.0, deadline - time.monotonic())):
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

    def run_pending(self, deadline: float | None = None) -> bool:
        """Handle what is queued now, IN THE CALLER (the thread's last pass,
        and tests without a thread). D64-06: synchronous and excluded from
        every finite-timeout guarantee -- ``deadline`` (monotonic) only stops
        it before the NEXT row; a row being written (its fsync) is never
        interrupted. False when ``deadline`` passed first."""
        while True:
            if deadline is not None and time.monotonic() > deadline:
                return False
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                self._write_seals(None)
                return True
            self._handle(item)

    def _run(self) -> None:
        try:
            while not self._stopping.is_set():
                try:
                    item = self._queue.get(timeout=0.05)
                except queue.Empty:
                    self._write_seals(None)
                    continue
                self._handle(item)
            self.run_pending()  # what was queued before the stop
        finally:
            with self._io:  # D62-07: the writer always gives back its file
                if self._fd >= 0:
                    os.close(self._fd)
                    self._fd = -1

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


def _parse_lines(data: bytes, key: bytes) -> tuple[list[dict[str, Any]], bool]:
    """D89-C: every complete line of ``data`` (structure, chain and MAC
    checked) and whether a cut last line follows. Pure: no I/O."""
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
    return lines, partial


def _parse_head(head_raw: bytes | None, key: bytes) -> dict[str, Any] | None:
    """D89-C: the head (None when absent, malformed or forged). Pure."""
    if head_raw is None:
        return None
    head: dict[str, Any] | None = None
    try:
        doc = json.loads(head_raw)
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
    return head


def _load(
    record_path: Path, key: bytes
) -> tuple[list[dict[str, Any]], dict[str, Any] | None, bool]:
    """Every complete line (structure, chain and MAC checked), the head (None
    when missing, malformed or forged) and whether a cut last line follows.
    D89-C: acquisition (``_read``) is separated from validation
    (``_parse_lines``/``_parse_head``); the order -- the file, its lines, then
    the head -- and every result and exception are unchanged."""
    lines, partial = _parse_lines(_read(diag_path(record_path)), key)
    head_raw: bytes | None
    try:
        head_raw = _read(diag_head_path(record_path))
    except (OSError, ValueError, DiagnosticError):
        head_raw = None
    return lines, _parse_head(head_raw, key), partial


@dataclass(frozen=True)
class DiagnosticVerdict:
    complete: bool
    problems: tuple[str, ...]
    rows: tuple[dict[str, Any], ...]


def verify_diagnostic(
    record_path: Path,
    key: bytes,
    record_id: str,
    scope: str,
    *,
    required: Iterable[RequiredObservation] | None = None,
    approved_empty: bool = False,
    run_id: str = "",
) -> DiagnosticVerdict:
    """L3: the rows of collection ``scope`` and whether they are COMPLETE
    (D58-05, D60-R07). ``required``: the predetermined inventory of
    (kind, target) observations the collection must hold. Anything that
    cannot be proven is incomplete; this never raises."""
    try:
        return _verify(record_path, key, record_id, scope, required, approved_empty, run_id)
    except Exception as exc:  # noqa: BLE001 -- D60-R02: malformed evidence is incomplete
        return DiagnosticVerdict(False, (f"unreadable: {type(exc).__name__}: {exc}"[:300],), ())


def _positive(value: Any) -> bool:
    return type(value) is int and value >= 1


def verify_diagnostic_bytes(
    data: bytes,
    head_raw: bytes | None,
    key: bytes,
    record_id: str,
    scope: str,
    *,
    max_diagnostic_bytes: int,
    max_head_bytes: int,
    max_lines: int,
    max_required: int,
    required: list[RequiredObservation] | tuple[RequiredObservation, ...] | None = None,
    approved_empty: bool = False,
    run_id: str = "",
) -> DiagnosticVerdict:
    """D89-C (C4, OD-87-6): ``verify_diagnostic`` over bytes the caller
    already holds -- the diagnostic file's ``data`` and its head's
    ``head_raw`` (``None``: the caller holds no head, so there is no valid
    head). The same validation and the same ``DiagnosticVerdict``: line
    structure, chain and MACs, genesis, the head's structure and MAC,
    record identity, the cut last line, the head naming the last line, the
    scope's single begin and seal, the run and inventory binding, required
    observations and coverage, approved-empty semantics. Like
    ``verify_diagnostic``, it never raises: anything unproven is incomplete.

    Pure: it opens no path, takes no lock, writes, repairs or continues
    nothing and holds no authority. A verdict says only that THESE bytes are
    (in)complete evidence; that they are the bytes of a particular file at a
    particular time is the acquirer's responsibility (not checked here).

    Input contract (checked BEFORE any parsing; a failure is an incomplete
    verdict whose single problem starts with ``rejected:``):
    - ``data`` is ``bytes``; ``head_raw`` is ``bytes`` or ``None``; ``key`` is
      ``bytes`` (other types are rejected, unlike ``verify_diagnostic``,
      which reports them as unreadable);
    - each limit is an ``int`` (not ``bool``) of at least 1, injected by the
      caller: none has a default and none is an approved production
      threshold;
    - ``len(data) <= max_diagnostic_bytes``, ``len(head_raw) <=
      max_head_bytes`` and ``data.count(b"\\n") <= max_lines`` (complete
      lines; a cut last line is bounded by the byte limit only).

    The limits bound what this function parses. They do not bound how the
    caller acquired or allocated ``data`` and ``head_raw``: those bytes are
    already in memory when it is called. A parser resource failure (JSON
    nesting beyond the parser's recursion bound) is an incomplete verdict,
    exactly as in ``verify_diagnostic``.

    D91-C: the query and its population are typed and bounded too (also
    ``rejected:``, before any parsing and before any iteration beyond the
    bound):
    - ``record_id``, ``scope`` and ``run_id`` are ``str``; ``approved_empty``
      is an actual ``bool``;
    - ``required`` is ``None``, a ``list`` or a ``tuple`` (no other iterable
      is iterated) of at most ``max_required`` items (``max_required``: an
      ``int`` of at least 1, injected, no default, not an approved
      threshold); the items are copied once and only the copy is used;
    - D93-A: that copy is ONE slice of at most ``max_required + 1``
      references, taken inside the argument check; more than
      ``max_required`` acquired items is ``rejected:``; the element checks
      and the judgment use only that immutable tuple, so later changes to
      the caller's list do not reach the verdict. This bounds the copy; it
      is not an atomic snapshot against arbitrary concurrent modification
      (a concurrent change is either in the copy or not). A caller that
      needs a coherent population identity passes a ``tuple`` of the frozen
      ``RequiredObservation`` elements and does not mutate them;
    - each item is exactly a ``RequiredObservation`` whose ``kind`` and
      ``target`` are ``str``, ``episode`` and ``site`` ``str`` or ``None``,
      ``count`` an ``int`` (not ``bool``) and ``fields`` a ``tuple`` of
      ``str``. Wrong VALUES (a count below one, ambiguous identities) remain
      verdict problems, as in ``verify_diagnostic``.
    Not bounded here (documented limits): the JSON parser's own work and
    memory per line within ``max_diagnostic_bytes``, and the matching cost,
    which grows with ``max_required`` times the rows of the scope."""
    try:
        rejected, items = _rejected(
            data,
            head_raw,
            key,
            {
                "max_diagnostic_bytes": max_diagnostic_bytes,
                "max_head_bytes": max_head_bytes,
                "max_lines": max_lines,
                "max_required": max_required,
            },
            {"record_id": record_id, "scope": scope, "run_id": run_id},
            approved_empty,
            required,
        )
        if rejected is not None:
            return DiagnosticVerdict(False, (f"rejected: {rejected}",), ())
        # D93-A: the acquired snapshot, nothing else
        rejected = _rejected_items(items) or _rejected_sizes(
            data, head_raw, max_diagnostic_bytes, max_head_bytes, max_lines
        )
        if rejected is not None:
            return DiagnosticVerdict(False, (f"rejected: {rejected}",), ())
        try:
            lines, partial = _parse_lines(data, key)
            head = _parse_head(head_raw, key)
        except (OSError, DiagnosticError) as exc:
            return DiagnosticVerdict(False, (f"unreadable: {exc}",), ())
        return _judge(lines, head, partial, record_id, scope, items, approved_empty, run_id)
    except Exception as exc:  # noqa: BLE001 -- as verify_diagnostic: unproven is incomplete
        return DiagnosticVerdict(False, (f"unreadable: {type(exc).__name__}: {exc}"[:300],), ())


def _rejected(
    data: Any,
    head_raw: Any,
    key: Any,
    limits: dict[str, Any],
    query: dict[str, Any],
    approved_empty: Any,
    required: Any,
) -> tuple[str | None, tuple[Any, ...] | None]:
    """D89-C/D91-C: the argument contract of ``verify_diagnostic_bytes``
    (types and bounds; no parsing), and D93-A: the ONE bounded snapshot of
    ``required`` that is validated and judged (``None`` stays ``None``)."""
    if type(data) is not bytes:
        return "data must be bytes", None
    if head_raw is not None and type(head_raw) is not bytes:
        return "head_raw must be bytes or None", None
    if type(key) is not bytes:
        return "key must be bytes", None
    for name, value in limits.items():
        if not _positive(value):
            return f"{name} must be a positive int", None
    for name, value in query.items():
        if type(value) is not str:
            return f"{name} must be a str", None
    if type(approved_empty) is not bool:
        return "approved_empty must be a bool", None
    if required is None:
        return None, None
    if type(required) not in (list, tuple):
        return "required must be None, a list or a tuple", None
    bound: int = limits["max_required"]
    # D93-A (D92-01): one slice of at most ``bound + 1`` references from the
    # exact list or tuple (no Python code of the caller runs in it), so the
    # bound is enforced on what is acquired and the copy is the population.
    snapshot = tuple(required[: bound + 1])
    if len(snapshot) > bound:
        return f"the required inventory exceeds {bound} observations", None
    return None, snapshot


def _rejected_items(items: tuple[Any, ...] | None) -> str | None:
    """D91-C: every required item is a ``RequiredObservation`` with typed
    identity fields (the values are judged by ``_judge``, as before)."""
    for i, item in enumerate(items or ()):
        if type(item) is not RequiredObservation:
            return f"required[{i}] must be a RequiredObservation"
        for name in ("kind", "target"):
            if type(getattr(item, name)) is not str:
                return f"required[{i}].{name} must be a str"
        for name in ("episode", "site"):
            value = getattr(item, name)
            if value is not None and type(value) is not str:
                return f"required[{i}].{name} must be a str or None"
        if type(item.count) is not int:
            return f"required[{i}].count must be an int"
        if type(item.fields) is not tuple or any(type(f) is not str for f in item.fields):
            return f"required[{i}].fields must be a tuple of str"
    return None


def _rejected_sizes(
    data: bytes,
    head_raw: bytes | None,
    max_diagnostic_bytes: int,
    max_head_bytes: int,
    max_lines: int,
) -> str | None:
    """D89-C: the size bounds, checked before any parsing."""
    if len(data) > max_diagnostic_bytes:
        return f"the diagnostic exceeds {max_diagnostic_bytes} bytes"
    if head_raw is not None and len(head_raw) > max_head_bytes:
        return f"the head exceeds {max_head_bytes} bytes"
    if data.count(b"\n") > max_lines:
        return f"the diagnostic exceeds {max_lines} lines"
    return None


def _verify(
    record_path: Path,
    key: bytes,
    record_id: str,
    scope: str,
    required: Iterable[RequiredObservation] | None,
    approved_empty: bool,
    run_id: str,
) -> DiagnosticVerdict:
    try:
        lines, head, partial = _load(record_path, key)
    except (OSError, DiagnosticError) as exc:
        return DiagnosticVerdict(False, (f"unreadable: {exc}",), ())
    return _judge(lines, head, partial, record_id, scope, required, approved_empty, run_id)


def _judge(
    lines: list[dict[str, Any]],
    head: dict[str, Any] | None,
    partial: bool,
    record_id: str,
    scope: str,
    required: Iterable[RequiredObservation] | None,
    approved_empty: bool,
    run_id: str,
) -> DiagnosticVerdict:
    """D89-C: the verdict over already-validated lines and head (record
    identity, cut line, head correspondence, scope, inventory, coverage).
    Pure; shared by ``verify_diagnostic`` and ``verify_diagnostic_bytes``."""
    problems: list[str] = []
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
    wanted = list(required)
    first, last = begins[0], seals[0]
    if last < first:
        return DiagnosticVerdict(False, ("the seal comes before the begin",), tuple(rows))
    begin, seal = rows[first], rows[last]
    if begin.get("inventory") != inventory_digest(wanted, run_id) or begin.get("run_id") != run_id:
        problems.append("the collection was not bound to this required inventory")
    if not wanted and not approved_empty:
        problems.append("an empty inventory that is not approved to be empty")
    n_from, n_to = begin.get("n"), seal.get("submitted")
    inside = rows[first : last + 1]
    numbers = [r["n"] for r in inside if "n" in r and r.get("kind") != "seal"]
    if not isinstance(n_from, int) or not isinstance(n_to, int):
        problems.append("the begin or seal is malformed")
    elif not _contiguous(numbers, n_from, n_to):
        problems.append("rows are missing or repeated between the begin and the seal")
    for name in ("dropped", "oversize", "seal_overflow"):
        if seal.get(name):
            problems.append(f"{name}: {seal[name]}")
    if seal.get("exhausted"):
        problems.append("the diagnostic file was exhausted")
    if any(r.get("kind") in ("overflow", "oversize", "exhausted") for r in inside):
        problems.append("an overflow, oversize or exhausted row inside the scope")
    observations = [r for r in inside[1:-1] if r.get("kind") not in ("seal",)]
    problems.extend(_inventory_problems(wanted))
    claimed: dict[int, int] = {}
    for need in wanted:
        found = [i for i, r in enumerate(observations) if need.matches(r)]
        for i in found:
            claimed[i] = claimed.get(i, 0) + 1
        if len(found) < need.count:
            problems.append(f"missing {need.kind} of {need.target}: {len(found)}/{need.count}")
        elif len(found) > need.count:
            problems.append(f"unexplained duplicate {need.kind} of {need.target}")
        for i in found:
            for problem in observation_problems(observations[i], need.fields):
                problems.append(f"{need.target}: {problem}")
    if any(n > 1 for n in claimed.values()):
        problems.append("an observation satisfies more than one required operation")
    extras = []
    for i, r in enumerate(observations):
        if i in claimed:
            continue
        if r.get("kind") in SUPPLEMENTARY:
            problems.extend(f"supplementary: {p}" for p in observation_problems(r))
        else:
            extras.append(r)
    if extras:
        problems.append(f"{len(extras)} observation(s) outside the approved inventory")
    return DiagnosticVerdict(not problems, tuple(problems), tuple(inside))


def _contiguous(numbers: list[Any], n_from: int, n_to: int) -> bool:
    """D91-C: ``sorted(numbers) == list(range(n_from, n_to + 1))`` -- the
    D89 test, with the same sort (and the same errors from it) and the same
    element comparisons -- without building the range, whose length comes
    from authenticated but unbounded fields (``seal.submitted``)."""
    ordered = sorted(numbers)
    if len(ordered) != max(0, n_to - n_from + 1):
        return False
    return all(value == n_from + i for i, value in enumerate(ordered))


def _inventory_problems(wanted: list[RequiredObservation]) -> list[str]:
    """D64-05: each required operation has ONE identity -- kind, target,
    episode, site -- and a positive count; two requirements of one identity,
    or a site-less one beside a site-specific one of the same kind, target
    and episode, would let one observation count twice."""
    problems: list[str] = []
    seen: dict[tuple[str, str, str | None], list[str | None]] = {}
    for need in wanted:
        if need.count < 1:
            problems.append(f"a required count below one for {need.kind} of {need.target}")
        sites = seen.setdefault((need.kind, need.target, need.episode), [])
        if need.site in sites or (sites and (need.site is None or None in sites)):
            problems.append(f"ambiguous required operations: {need.kind} of {need.target}")
        sites.append(need.site)
    return problems
