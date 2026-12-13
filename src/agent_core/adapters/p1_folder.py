"""P1's own folder: what outlives a crash of P1 (pre-3a G17; G11-plan B; G18).

``P1Folder`` keeps, in one folder that only P1 may use, the three things P1 must find
again after its process is made anew:

- the Spend Ledger (every G02 record and later ones): ``ledger.jsonl``, one record per
  line (the ``SignedEntry`` as canonical JSON; its ``prev_hash`` is the hash of the
  record before it), with the head mark ``ledger.head``; ``ledger_store`` is a
  ``agent_core.spend.store.SpendLedgerStore``;
- the binding book (G03): ``bindings.jsonl``, one change per line (``register``,
  ``start`` of a new Run, ``consume``, ``allocation_refused``, ``void_approval``,
  ``advance_epoch`` with their arguments; each line names the hash of the line before
  it), with the head mark ``bindings.head``; ``binding_book`` is a ``BindingBook`` that
  writes each change before it takes effect and replays the lines when opened;
- P1's mark of the ledger it has verified (G06e, the checkpoint with P1's MAC):
  ``checkpoint.json``; ``checkpoint`` is a ``SpendCheckpointStore``.

P1's own mark of the witness head (G10) is not in this folder (G18): put back with it
from an older copy, it would agree with the older ledger. ``WitnessFolder`` keeps it,
``witness_head.json`` only ever raised, in another folder with the same checks. Where it
is kept in production (another machine, outside the host) waits for the owner's
decision: ``WitnessMarkStore`` is the port.

S3 (P140 note 3): the head of the ``uses`` chain is marked the same way, in the witness
folder (``chain_marks.json``, a ``ChainMarkStore``): a use is held there with its line
first, appended, then let go (``settle``). Opening meets the chain with its mark: the
same record opens; one record short with the held line following the chain appends it
again (as G23); fewer records is ``ROLLED_BACK``; anything else ``MARK_MISMATCH``; no
mark while the witness folder holds a witness mark is ``MARK_MISSING``. A witness mark
store that keeps no chain marks (a test double) gets them in memory only. The ledger
and the binding book are not marked here: the ledger is held by the witness and P1's
checkpoint; the witness folder taken away as a whole stays outside (G18's premise).

The folder (``open``):

- the path is absolute, has no ``..`` part and no symlink on the way (``BAD_PATH``,
  ``SYMLINK_IN_PATH``); the folder is opened without following a symlink, and must be a
  folder of the current effective UID with mode 0700 (``DIR_NOT_PRIVATE``);
- the folder that really holds it (``..`` of the opened folder, whatever the path says)
  must belong to P1 or root, sticky or not, and let no group or other user write in it
  unless it is sticky (``PARENT_NOT_PRIVATE``; the check of G06g-add1);
- one ``P1Folder`` (``WitnessFolder``) at a time holds the folder: an exclusive lock on
  the folder itself, through the descriptor it was opened with (``FOLDER_IN_USE``; G19:
  no ``.lock`` file anyone of the same UID could remove); ``close`` lets it go, as the
  end of the process does;
- it holds only the names above and their temporary files (``UNKNOWN_ENTRY``);
  ``folder.json`` names the ledger (``OTHER_LEDGER``) and is written last when an empty
  folder is first opened, after both head marks (seq 0).

Every file is opened without following a symlink and without waiting, and must be a
regular file of the current effective UID with no bit of ``0o077`` and one link
(``NOT_A_FILE``, ``NOT_PRIVATE``, ``LINKED``), at most ``max_bytes`` long
(``TOO_LARGE``).

The two chains (``ledger.jsonl``, ``bindings.jsonl``): a record is appended, the file
fsynced (and the folder too when the file was made), then the head mark is replaced
(below). Opening reads each chain from the first line: every line must be canonical
JSON of its form, numbered from 1 without gaps, joined to the line before it (the
ledger also refuses a key used twice): else ``CHAIN_BROKEN``. Only a last line that
was cut off (no line end) is dropped (the file is cut back to the last line end). The
head mark must then name the last line, or the line before it (a crash after the
record and before the mark: the mark is raised); anything else is ``HEAD_MISMATCH``.
So a line taken out, put in another order or changed, a file put back from an older
copy or from another ledger, and a file whose head mark is gone, are refused.

The marks (``ledger.head``, ``bindings.head``, ``checkpoint.json``, and the witness
mark in its own folder): written under a temporary name (``O_EXCL``, 0600), fsynced,
renamed over the old one, and the folder fsynced. The checkpoint keeps P1's MAC as
before; the others carry no MAC: only P1 may write the folder.

``start`` (G18): ``LedgerStart.first()`` only when the folder held no file at all when it
was opened (no record line, no head mark, no checkpoint, no ``folder.json``; a temporary
file is not one) and the witness mark store holds no mark; otherwise
``LedgerStart.restart()``: a ledger read back from the folder is always opened in a
restart, and goes through the restore gate and ``RESTORE_APPLIED`` (G16). A folder whose
making was cut short (a head mark without ``folder.json``) is made to the end and opened
in a restart.

A folder kept elsewhere (EXT) is not built: ``copy_to`` hands a ``FolderCopy`` of every
file to an ``ExternalCopyPort``; where such a copy is kept waits for the owner's
decision.

Anything else is a ``P1FolderError``. The ledger store answers with the store's errors
(``StoreWriteError`` when nothing was written, ``StoreOutcomeUnknownError`` when a
record may have been written, ``StoreReadError``).

A write that fails (G18): the folder stops. Every later read or write of it -- the
ledger store, the binding book, the checkpoint -- is refused (``STOPPED``) until the
folder is let go and opened again, which reads every file from the start. What failed to
be written takes effect nowhere in memory meanwhile. A record refused before anything
was written (``NOT_NEXT``, a head that moved, a key already used, a refused binding
change, a checkpoint above the limit, a witness mark lowered) does not stop the folder.
The witness folder stops the same way.
"""

from __future__ import annotations

import contextlib
import copy
import fcntl
import hashlib
import json
import os
import stat
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

from pydantic import ValidationError

from agent_core.ports.witness import WitnessRecord, witness_hash
from agent_core.spend.approval import RunRequest, SpendApproval
from agent_core.spend.binding import BindingBook, RunPlanBinding, StartDecision, StartKind
from agent_core.spend.chain import GENESIS_HASH, entry_hash
from agent_core.spend.errors import SpendRefusedError
from agent_core.spend.ledger import LedgerStart
from agent_core.spend.store import (
    AppendResult,
    AppendStatus,
    StoreOutcomeUnknownError,
    StoreReadError,
    StoreWriteError,
)
from agent_core.spend.types import SignedEntry

MAX_FILE_BYTES = 256 * 1024 * 1024  # PROVISIONAL (G17)
MAX_MARK_BYTES = 64 * 1024  # PROVISIONAL (G17)

LEDGER = "ledger.jsonl"
LEDGER_HEAD = "ledger.head"
BINDINGS = "bindings.jsonl"
BINDINGS_HEAD = "bindings.head"
USES = "uses.jsonl"  # G23 (P139 #20)
USES_HEAD = "uses.head"
WITNESS_HEAD = "witness_head.json"
CHAIN_MARKS = "chain_marks.json"  # S3 (P140 note 3): in the witness folder
CHECKPOINT = "checkpoint.json"
FOLDER = "folder.json"
_FILES = (LEDGER, LEDGER_HEAD, BINDINGS, BINDINGS_HEAD, USES, USES_HEAD, CHECKPOINT, FOLDER)
_HEADS = (("ledger", LEDGER_HEAD), ("bindings", BINDINGS_HEAD), ("uses", USES_HEAD))
_WITNESS_FILES = (WITNESS_HEAD, CHAIN_MARKS)
_CHAIN_KINDS = frozenset({"uses"})
_BINDINGS_DOMAIN = b"agent-core/v1/p1-folder/bindings\x00"
_USES_DOMAIN = b"agent-core/v1/p1-folder/uses\x00"
_MARK_FIELDS = frozenset({"v", "kind", "ledger_id", "seq", "record_hash"})
_PRIVATE = 0o077
_OTHERS_WRITE = 0o022


class P1FolderError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class FileOps:
    """The calls that change the folder, one method each. Tests pass a subclass that
    stops at a chosen call (a crash) or fails it."""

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


@dataclass(frozen=True)
class HeadMark:
    """P1's own mark of the witness head: the seq and the hash of the newest witness
    record P1 knows (``agent_core.runtime.restore_gate.WitnessHeadMark`` by content)."""

    seq: int
    record_hash: str


@dataclass(frozen=True)
class FolderCopy:
    """Every file of the folder (temporary files left out), as bytes."""

    ledger_id: str
    files: Mapping[str, bytes]


class MarkFields(Protocol):
    """G20: what a mark of the witness head is read for (``HeadMark``, and the restore
    gate's ``WitnessHeadMark`` the send entrance's witness writer hands over)."""

    @property
    def seq(self) -> int: ...

    @property
    def record_hash(self) -> str: ...


class WitnessMarkStore(Protocol):
    """Where P1's own mark of the witness head is kept, apart from P1's folder (G18).
    ``WitnessFolder`` is one; the production place (another machine, outside the host)
    waits for the owner's decision."""

    def mark(self) -> HeadMark | None: ...

    def raise_mark(self, mark: HeadMark) -> None: ...


# S3: seq, line hash, the held line or None, the ledger's head seq when it was marked
ChainMark = tuple[int, str, bytes | None, int]


@runtime_checkable
class ChainMarkStore(Protocol):
    """S3: where the head of a chain of P1's folder is marked (``WitnessFolder``)."""

    def chain_mark(self, kind: str) -> ChainMark | None: ...

    def start_chain(self, kind: str, seq: int, record_hash: str, ledger_seq: int) -> None: ...

    def hold_chain(
        self, kind: str, seq: int, record_hash: str, line: bytes, ledger_seq: int
    ) -> None: ...

    def settle_chain(self, kind: str, seq: int, record_hash: str) -> None: ...

    def rebase_chain(self, kind: str, seq: int, record_hash: str, ledger_seq: int) -> None: ...


class MemoryChainMarks:
    """S3: chain marks in memory, for a witness mark store that keeps none (a test
    double): they do not outlive the process."""

    def __init__(self) -> None:
        self._marks: dict[str, ChainMark] = {}

    def chain_mark(self, kind: str) -> ChainMark | None:
        return self._marks.get(kind)

    def start_chain(self, kind: str, seq: int, record_hash: str, ledger_seq: int) -> None:
        self._marks = _next_marks(self._marks, kind, "start", (seq, record_hash, None, ledger_seq))

    def hold_chain(
        self, kind: str, seq: int, record_hash: str, line: bytes, ledger_seq: int
    ) -> None:
        self._marks = _next_marks(self._marks, kind, "hold", (seq, record_hash, line, ledger_seq))

    def settle_chain(self, kind: str, seq: int, record_hash: str) -> None:
        self._marks = _next_marks(self._marks, kind, "settle", (seq, record_hash, None, 0))

    def rebase_chain(self, kind: str, seq: int, record_hash: str, ledger_seq: int) -> None:
        self._marks = _next_marks(self._marks, kind, "rebase", (seq, record_hash, None, ledger_seq))


def _next_marks(
    marks: Mapping[str, ChainMark], kind: str, step: str, new: ChainMark
) -> dict[str, ChainMark]:
    """S3: the chain marks after ``step``: ``start`` (no mark yet), ``hold`` (the next
    record with its line), ``settle`` (the held line let go; the rest kept), ``rebase``
    (the restore gate's case only: see ``DurableApprovalUses._meet``)."""
    seq, record_hash, _line, ledger_seq = new
    if kind not in _CHAIN_KINDS or type(seq) is not int or type(record_hash) is not str:
        raise P1FolderError("BAD_MARK")
    if type(ledger_seq) is not int:
        raise P1FolderError("BAD_MARK")
    old = marks.get(kind)
    if step == "start":
        if old is not None:
            raise P1FolderError("MARK_MISMATCH")
    elif old is None:
        raise P1FolderError("MARK_MISSING")
    elif step == "hold":
        if seq != old[0] + 1 or old[2] is not None:
            raise P1FolderError("MARK_MISMATCH")
    elif step == "settle":
        if old[:2] != (seq, record_hash):
            raise P1FolderError("MARK_MISMATCH")
        new = (seq, record_hash, None, old[3])
    return {**marks, kind: new}


class ExternalCopyPort(Protocol):
    """Where a copy of P1's folder would be kept outside the host (EXT). Not built:
    where it is kept waits for the owner's decision."""

    def keep(self, folder_copy: FolderCopy) -> None: ...


def canonical(document: object) -> bytes:
    text = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return text.encode("ascii")


def _no_twice(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document = dict(pairs)
    if len(document) != len(pairs):
        raise ValueError("a key twice")
    return document


def _no_constant(name: str) -> object:
    raise ValueError(name)


def _parse(data: bytes) -> dict[str, Any]:
    """Canonical JSON of an object, or ``ValueError``."""
    document = json.loads(data, object_pairs_hook=_no_twice, parse_constant=_no_constant)
    if not isinstance(document, dict) or canonical(document) != data:
        raise ValueError("not canonical")
    return document


def _is_int(value: object) -> bool:
    return type(value) is int


def _bindings_hash(line: bytes) -> str:
    return "sha256:" + hashlib.sha256(_BINDINGS_DOMAIN + line).hexdigest()


def _split(data: bytes) -> tuple[list[bytes], int]:
    """The complete lines and the length they take; a last line without its end is
    left out (it was cut off)."""
    end = data.rfind(b"\n") + 1
    lines = data[:end].split(b"\n")[:-1]
    return lines, end


class _PrivateFolder:
    """A folder only P1 may use, held by one opener at a time (see the module text);
    ``names`` are the files it may hold. It stops after a write fails."""

    names: tuple[str, ...] = ()

    def __init__(self, path: Path, *, ops: FileOps | None, max_bytes: int) -> None:
        self.path = Path(path)
        self._ops = ops or FileOps()
        self._max = max_bytes
        self._stopped: str | None = None
        self._dir = -1
        self._dir = _open_folder(self.path)
        try:
            self._take_lock()
            found = set(os.listdir(self._dir)) - _temporary(self.names)
            if found - set(self.names):
                raise P1FolderError("UNKNOWN_ENTRY")
        except BaseException:
            self.close()
            raise
        self._found = found

    @property
    def stopped(self) -> str | None:
        """Why a write failed, once one did: the folder refuses everything until it is
        opened again."""
        return self._stopped

    def close(self) -> None:
        if self._dir >= 0:
            os.close(self._dir)  # lets the lock go
        self._dir = -1

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _fd(self) -> int:
        if self._dir < 0:
            raise P1FolderError("CLOSED")
        return self._dir

    def _live(self) -> None:
        """Open and not stopped (``CLOSED``, ``STOPPED``)."""
        self._fd()
        if self._stopped is not None:
            raise P1FolderError("STOPPED")

    def _stop(self, reason: str) -> None:
        if self._stopped is None:
            self._stopped = reason

    def _take_lock(self) -> None:
        """G19: the lock is on the folder's own descriptor (``O_DIRECTORY``)."""
        try:
            fcntl.flock(self._dir, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise P1FolderError("FOLDER_IN_USE") from exc
        except OSError as exc:
            raise P1FolderError("LOCK_UNAVAILABLE") from exc

    # ---------------------------------------------------------------- files

    def _read(self, name: str, limit: int) -> bytes | None:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        try:
            fd = os.open(name, flags, dir_fd=self._fd())
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise P1FolderError("OPEN_FAILED") from exc
        try:
            _check_file(fd, limit)
            chunks: list[bytes] = []
            while chunk := os.read(fd, 1024 * 1024):  # no one else writes: the lock
                chunks.append(chunk)
            return b"".join(chunks)
        except OSError as exc:
            raise P1FolderError("READ_FAILED") from exc
        finally:
            os.close(fd)

    def _replace(self, name: str, data: bytes) -> None:
        """Write ``data`` under a temporary name, fsync it, rename it over ``name`` and
        fsync the folder."""
        directory = self._fd()
        temporary = f".{name}.tmp"
        ops = self._ops
        try:
            with contextlib.suppress(FileNotFoundError):  # left by a save that failed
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
            raise P1FolderError("WRITE_FAILED") from exc


class P1Folder(_PrivateFolder):
    """P1's folder (see the module text). ``witness`` is where P1's mark of the witness
    head is kept: the start is a first start only when it holds no mark either."""

    names = _FILES

    def __init__(
        self,
        path: Path,
        *,
        ledger_id: str,
        witness: WitnessMarkStore,
        ops: FileOps | None = None,
        max_bytes: int = MAX_FILE_BYTES,
    ) -> None:
        self.ledger_id = ledger_id
        self._spending_stopped: str | None = None
        self._witness = witness
        self.uses_rolled_back: tuple[int, int] | None = None  # S3: (the folder's, the mark's)
        self._marks_kept = isinstance(witness, ChainMarkStore)
        self._chain_marks: ChainMarkStore = (
            witness if isinstance(witness, ChainMarkStore) else MemoryChainMarks()
        )
        super().__init__(path, ops=ops, max_bytes=max_bytes)
        try:
            empty = not self._found
            self._prepare(self._found)
            self.ledger_store = LedgerFileStore(self)
            self.binding_book = DurableBindingBook(self)
            self.approval_uses = DurableApprovalUses(self)  # G23 (P139 #20)
            self.checkpoint = CheckpointFile(self)
            self.checkpoint.load()  # every file is checked when the folder is opened
            seen = witness.mark()
        except BaseException:
            self.close()
            raise
        self.was_empty = empty
        self.start = LedgerStart.first() if empty and seen is None else LedgerStart.restart()

    def __enter__(self) -> P1Folder:
        return self

    @property
    def spending_stopped(self) -> str | None:
        """G19: why no handle of this folder gives new spending any more, or None: the
        folder stopped (a write failed), or someone stopped its spending. Only a new
        ``P1Folder`` (a new process, the way of a restart) starts without it."""
        return self._stopped or self._spending_stopped

    def stop_spending(self, reason: str) -> None:
        """G19: no handle of this folder gives new spending from now on (the first reason
        is kept). Its files still answer: the records of what already happened."""
        if not reason:
            raise ValueError("reason")
        if self._spending_stopped is None:
            self._spending_stopped = reason

    def _prepare(self, names: set[str]) -> None:
        """Write the head marks and ``folder.json`` into a folder that was not made, or
        whose making was cut short (head marks only); check ``folder.json``."""
        folder = self._read(FOLDER, MAX_MARK_BYTES)
        if folder is None:
            if names - {name for _, name in _HEADS}:
                raise P1FolderError("NOT_MADE")  # records without the folder's own file
            for kind, name in _HEADS:
                if name not in names:
                    self._replace(name, self._mark(kind, 0, GENESIS_HASH))
            self._replace(
                FOLDER, canonical({"v": 1, "kind": "p1-folder", "ledger_id": self.ledger_id})
            )
            return
        try:
            document = _parse(folder)
        except ValueError:
            raise P1FolderError("FOLDER_BROKEN") from None
        if set(document) != {"v", "kind", "ledger_id"} or document["v"] != 1:
            raise P1FolderError("FOLDER_BROKEN")
        if document["kind"] != "p1-folder":
            raise P1FolderError("FOLDER_BROKEN")
        if document["ledger_id"] != self.ledger_id:
            raise P1FolderError("OTHER_LEDGER")

    def _mark(self, kind: str, seq: int, record_hash: str) -> bytes:
        return canonical(
            {"v": 1, "kind": kind, "ledger_id": self.ledger_id, "seq": seq, "hash": record_hash}
        )

    def _read_mark(self, kind: str, name: str) -> tuple[int, str]:
        data = self._read(name, MAX_MARK_BYTES)
        if data is None:
            raise P1FolderError("HEAD_MISSING")
        try:
            document = _parse(data)
        except ValueError:
            raise P1FolderError("HEAD_BROKEN") from None
        if set(document) != {"v", "kind", "ledger_id", "seq", "hash"} or document["v"] != 1:
            raise P1FolderError("HEAD_BROKEN")
        if document["kind"] != kind or not _is_int(document["seq"]) or document["seq"] < 0:
            raise P1FolderError("HEAD_BROKEN")
        if not isinstance(document["hash"], str):
            raise P1FolderError("HEAD_BROKEN")
        if document["ledger_id"] != self.ledger_id:
            raise P1FolderError("OTHER_LEDGER")
        return document["seq"], document["hash"]

    def _load_chain(
        self, kind: str, name: str, head: str, check: Callable[[int, bytes, str], str]
    ) -> list[bytes]:
        """The complete lines of a chain, checked from the first one by ``check``
        (``(seq, line, previous hash) -> hash``), against its head mark."""
        data = self._read(name, self._max) or b""
        lines, end = _split(data)
        hashes = [GENESIS_HASH]
        for seq, line in enumerate(lines, start=1):
            hashes.append(check(seq, line, hashes[-1]))
        mark_seq, mark_hash = self._read_mark(kind, head)
        if mark_seq > len(lines) or hashes[mark_seq] != mark_hash:
            raise P1FolderError("HEAD_MISMATCH")
        if len(lines) > mark_seq + 1:
            raise P1FolderError("HEAD_MISMATCH")
        if end < len(data):  # a last line cut off: drop it
            self._cut(name, end)
        if len(lines) == mark_seq + 1:  # the record was written, its mark not yet
            self._replace(head, self._mark(kind, len(lines), hashes[-1]))
        return lines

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
            raise P1FolderError("WRITE_FAILED") from exc

    def _append(
        self, kind: str, name: str, head: str, line: bytes, seq: int, record_hash: str, size: int
    ) -> None:
        """Append ``line`` (the record ``seq``) to a chain whose file is ``size`` bytes
        long, then raise its head mark. ``StoreWriteError`` when nothing was written,
        ``StoreOutcomeUnknownError`` when the line may have been. Either stops the
        folder (G18)."""
        try:
            self._append_line(kind, name, head, line, seq, record_hash, size)
        except (StoreWriteError, StoreOutcomeUnknownError) as exc:
            self._stop(str(exc))
            raise

    def _append_line(
        self, kind: str, name: str, head: str, line: bytes, seq: int, record_hash: str, size: int
    ) -> None:
        directory = self._fd()
        ops = self._ops
        made = size == 0
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            fd = ops.open(name, flags, directory)
        except OSError as exc:
            raise StoreWriteError("OPEN_FAILED") from exc
        started = False
        try:
            try:
                try:
                    info = _check_file(fd, self._max)
                except P1FolderError as exc:
                    raise StoreWriteError(exc.reason) from None
                if info.st_size != size:
                    raise StoreWriteError("CHANGED")  # not the file that was read
                started = True
                _write_all(ops, fd, line + b"\n")
                ops.fsync(fd)
                if made:
                    ops.fsync_dir(directory)
            finally:
                ops.close(fd)  # G19: a close that fails is a write that failed
        except OSError as exc:
            if started:
                raise StoreOutcomeUnknownError("WRITE_FAILED") from exc
            raise StoreWriteError("WRITE_FAILED") from exc
        try:
            self._replace(head, self._mark(kind, seq, record_hash))
        except P1FolderError as exc:
            raise StoreOutcomeUnknownError("HEAD_NOT_RAISED") from exc

    # ---------------------------------------------------------------- EXT

    def copy(self) -> FolderCopy:
        self._live()
        files = {}
        for name in _FILES:
            data = self._read(name, self._max)
            if data is not None:
                files[name] = data
        return FolderCopy(ledger_id=self.ledger_id, files=MappingProxyType(files))

    def copy_to(self, external: ExternalCopyPort) -> FolderCopy:
        """Hand a copy of every file to ``external`` (EXT: not built here)."""
        folder_copy = self.copy()
        external.keep(folder_copy)
        return folder_copy


class WitnessFolder(_PrivateFolder):
    """P1's own mark of the witness head in a folder of its own (G18), with the checks
    of P1's folder. A ``WitnessMarkStore``."""

    names = _WITNESS_FILES

    def __init__(self, path: Path, *, ledger_id: str, ops: FileOps | None = None) -> None:
        self.ledger_id = ledger_id
        super().__init__(path, ops=ops, max_bytes=MAX_MARK_BYTES)
        try:
            self.mark()  # checked when the folder is opened
            self._chain_marks()
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> WitnessFolder:
        return self

    def mark(self) -> HeadMark | None:
        return self._load()[0]

    def pending(self) -> WitnessRecord | None:
        """G23: the record kept with the mark that is not known to be in the witness yet
        (``hold``), or None."""
        return self._load()[1]

    def _load(self) -> tuple[HeadMark | None, WitnessRecord | None]:
        self._live()
        data = self._read(WITNESS_HEAD, MAX_MARK_BYTES)
        if data is None:
            return None, None
        try:
            document = _parse(data)
        except ValueError:
            raise P1FolderError("WITNESS_MARK_BROKEN") from None
        if set(document) not in (_MARK_FIELDS, _MARK_FIELDS | {"pending"}):
            raise P1FolderError("WITNESS_MARK_BROKEN")
        if document["v"] != 1 or document["kind"] != "witness-head":
            raise P1FolderError("WITNESS_MARK_BROKEN")
        seq, record_hash = document["seq"], document["record_hash"]
        if not _is_int(seq) or seq < 1 or not isinstance(record_hash, str):
            raise P1FolderError("WITNESS_MARK_BROKEN")
        if document["ledger_id"] != self.ledger_id:
            raise P1FolderError("OTHER_LEDGER")
        mark = HeadMark(seq=seq, record_hash=record_hash)
        if "pending" not in document:
            return mark, None
        return mark, _waiting(document["pending"], mark)

    def raise_mark(self, mark: MarkFields) -> None:
        """Keep ``mark`` as P1's mark of the witness head. It is only ever raised:
        ``MARK_LOWERED`` for a smaller seq, ``MARK_FORKED`` for the same seq with
        another hash (nothing is written then; the same mark again writes nothing).
        G20: any mark of that form is taken (its two values are copied first)."""
        self._keep(mark, None)

    def hold(self, mark: MarkFields, record: WitnessRecord) -> None:
        """G23: raise the mark to ``record`` and keep the record with it, in the same
        write (``record`` must be the one the mark names: its seq, its hash). It waits
        there until ``settle``: added to the witness, or found there."""
        self._keep(mark, record)

    def settle(self, mark: MarkFields) -> None:
        """G23: the record kept with ``mark`` is in the witness. Nothing to do when the
        mark was raised past it, or no record waits."""
        held, record = self._load()
        if record is None or held is None:
            return
        if (held.seq, held.record_hash) != (mark.seq, mark.record_hash):
            return
        self._replace(WITNESS_HEAD, canonical(self._document(held, None)))

    def _keep(self, mark: MarkFields, record: WitnessRecord | None) -> None:
        mark = HeadMark(seq=mark.seq, record_hash=mark.record_hash)
        if type(mark.seq) is not int or type(mark.record_hash) is not str:
            raise P1FolderError("BAD_MARK")
        if record is not None:
            _waiting(record.model_dump(mode="json"), mark)  # the record the mark names
        old, waiting = self._load()
        if old is not None:
            if mark.seq < old.seq:
                raise P1FolderError("MARK_LOWERED")
            if mark.seq == old.seq:
                if mark.record_hash != old.record_hash:
                    raise P1FolderError("MARK_FORKED")
                if record is None or waiting is not None:
                    return
        data = canonical(self._document(mark, record))
        if len(data) > MAX_MARK_BYTES:
            raise P1FolderError("MARK_TOO_BIG")  # G23: written only if it can be read back
        self._replace(WITNESS_HEAD, data)

    def _document(self, mark: HeadMark, record: WitnessRecord | None) -> dict[str, object]:
        document: dict[str, object] = {
            "v": 1,
            "kind": "witness-head",
            "ledger_id": self.ledger_id,
            "seq": mark.seq,
            "record_hash": mark.record_hash,
        }
        if record is not None:
            document["pending"] = record.model_dump(mode="json")
        return document

    # ---------------------------------------------------------------- S3: chain marks

    def chain_mark(self, kind: str) -> ChainMark | None:
        """The mark of P1's chain ``kind`` (seq, line hash, the held line or None), or
        None when none was written."""
        marks = self._chain_marks()
        return None if marks is None else marks.get(kind)

    def start_chain(self, kind: str, seq: int, record_hash: str, ledger_seq: int) -> None:
        new = (seq, record_hash, None, ledger_seq)
        self._write_chains(_next_marks(self._chain_marks() or {}, kind, "start", new))

    def hold_chain(
        self, kind: str, seq: int, record_hash: str, line: bytes, ledger_seq: int
    ) -> None:
        new = (seq, record_hash, line, ledger_seq)
        self._write_chains(_next_marks(self._chain_marks() or {}, kind, "hold", new))

    def settle_chain(self, kind: str, seq: int, record_hash: str) -> None:
        marks = self._chain_marks() or {}
        before = marks.get(kind)
        after = _next_marks(marks, kind, "settle", (seq, record_hash, None, 0))
        if before is not None and before[2] is not None:
            self._write_chains(after)

    def rebase_chain(self, kind: str, seq: int, record_hash: str, ledger_seq: int) -> None:
        new = (seq, record_hash, None, ledger_seq)
        self._write_chains(_next_marks(self._chain_marks() or {}, kind, "rebase", new))

    def _chain_marks(self) -> dict[str, ChainMark] | None:
        self._live()
        data = self._read(CHAIN_MARKS, MAX_MARK_BYTES)
        if data is None:
            return None
        try:
            document = _parse(data)
        except ValueError:
            raise P1FolderError("CHAIN_MARK_BROKEN") from None
        if set(document) != {"v", "kind", "ledger_id", "chains"} or document["v"] != 1:
            raise P1FolderError("CHAIN_MARK_BROKEN")
        chains = document["chains"]
        if document["kind"] != "chain-marks" or not isinstance(chains, dict):
            raise P1FolderError("CHAIN_MARK_BROKEN")
        if document["ledger_id"] != self.ledger_id:
            raise P1FolderError("OTHER_LEDGER")
        if not set(chains) <= _CHAIN_KINDS:
            raise P1FolderError("CHAIN_MARK_BROKEN")
        marks: dict[str, ChainMark] = {}
        for kind, mark in chains.items():
            fields = {"seq", "hash", "ledger_seq"}
            if not isinstance(mark, dict) or set(mark) - {"line"} != fields:
                raise P1FolderError("CHAIN_MARK_BROKEN")
            seq, record_hash, line = mark["seq"], mark["hash"], mark.get("line")
            ledger_seq = mark["ledger_seq"]
            if not _is_int(seq) or seq < 0 or not isinstance(record_hash, str):
                raise P1FolderError("CHAIN_MARK_BROKEN")
            if not _is_int(ledger_seq) or ledger_seq < 0:
                raise P1FolderError("CHAIN_MARK_BROKEN")
            if line is not None and (not isinstance(line, str) or not line.isascii()):
                raise P1FolderError("CHAIN_MARK_BROKEN")
            held = None if line is None else line.encode("ascii")
            marks[kind] = (seq, record_hash, held, ledger_seq)
        return marks

    def _write_chains(self, marks: Mapping[str, ChainMark]) -> None:
        chains: dict[str, dict[str, object]] = {}
        for kind, (seq, record_hash, line, ledger_seq) in marks.items():
            chains[kind] = {"seq": seq, "hash": record_hash, "ledger_seq": ledger_seq}
            if line is not None:
                chains[kind]["line"] = line.decode("ascii")
        document = {"v": 1, "kind": "chain-marks", "ledger_id": self.ledger_id, "chains": chains}
        data = canonical(document)
        if len(data) > MAX_MARK_BYTES:
            raise P1FolderError("MARK_TOO_BIG")
        self._replace(CHAIN_MARKS, data)


def _waiting(document: object, mark: HeadMark) -> WitnessRecord:
    """G23: the waiting record as kept: a ``WitnessRecord`` whose canonical form is the
    one kept, at the mark's seq, whose hash is the mark's (``WITNESS_MARK_BROKEN``
    otherwise)."""
    try:
        kept = canonical(document)
        record = WitnessRecord.model_validate_json(kept)  # strict, as JSON
        if canonical(record.model_dump(mode="json")) != kept:
            raise ValueError("not as kept")
    except (ValueError, ValidationError):
        raise P1FolderError("WITNESS_MARK_BROKEN") from None
    if record.seq != mark.seq or witness_hash(record) != mark.record_hash:
        raise P1FolderError("WITNESS_MARK_BROKEN")
    return record


def _temporary(names: tuple[str, ...]) -> frozenset[str]:
    return frozenset(f".{name}.tmp" for name in names)


def _open_folder(path: Path) -> int:
    if not path.is_absolute() or ".." in path.parts:
        raise P1FolderError("BAD_PATH")
    if os.path.realpath(path) != os.path.normpath(path):
        raise P1FolderError("SYMLINK_IN_PATH")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        directory = os.open(path, flags)
    except OSError as exc:
        raise P1FolderError("DIR_UNAVAILABLE") from exc
    try:
        info = os.fstat(directory)
        parent = os.stat("..", dir_fd=directory)
        uid = os.geteuid()
        if info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700:
            raise P1FolderError("DIR_NOT_PRIVATE")
        if parent.st_uid not in (uid, 0):
            raise P1FolderError("PARENT_NOT_PRIVATE")
        if not parent.st_mode & stat.S_ISVTX and parent.st_mode & _OTHERS_WRITE:
            raise P1FolderError("PARENT_NOT_PRIVATE")
    except OSError as exc:
        os.close(directory)
        raise P1FolderError("DIR_UNAVAILABLE") from exc
    except BaseException:
        os.close(directory)
        raise
    return directory


def _check_file(fd: int, limit: int) -> os.stat_result:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        raise P1FolderError("NOT_A_FILE")
    if info.st_uid != os.geteuid() or info.st_mode & _PRIVATE:
        raise P1FolderError("NOT_PRIVATE")
    if info.st_nlink != 1:
        raise P1FolderError("LINKED")
    if info.st_size > limit:
        raise P1FolderError("TOO_LARGE")
    return info


def _write_all(ops: FileOps, fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[ops.write(fd, view.tobytes()) :]


# -------------------------------------------------------------------- the ledger


class LedgerFileStore:
    """The Spend Ledger's store in P1's folder (``SpendLedgerStore`` by shape). It keeps
    the spending stop of the folder (G19, ``SpendingStopStore`` by shape): every ledger
    handle on it shares it."""

    def __init__(self, folder: P1Folder) -> None:
        self._folder = folder
        self._load()

    @property
    def spending_stopped(self) -> str | None:
        return self._folder.spending_stopped

    def stop_spending(self, reason: str) -> None:
        self._folder.stop_spending(reason)

    @property
    def head_seq(self) -> int:
        return len(self._entries)

    def _load(self) -> None:
        self._entries: list[SignedEntry] = []
        self._keys: dict[str, SignedEntry] = {}
        lines = self._folder._load_chain("ledger", LEDGER, LEDGER_HEAD, self._check)
        self._size = sum(len(line) + 1 for line in lines)

    def _check(self, seq: int, line: bytes, previous: str) -> str:
        try:
            entry = SignedEntry.model_validate_json(line)
            if canonical(entry.model_dump(mode="json")) != line:
                raise ValueError("not canonical")
        except (ValueError, ValidationError):
            raise P1FolderError("CHAIN_BROKEN") from None
        if entry.seq != seq or entry.prev_hash != previous:
            raise P1FolderError("CHAIN_BROKEN")
        if entry.idempotency_key in self._keys:
            raise P1FolderError("CHAIN_BROKEN")
        self._entries.append(entry)
        self._keys[entry.idempotency_key] = entry
        return entry_hash(entry)

    def append_conditional(self, entry: SignedEntry, expected_head_seq: int) -> AppendResult:
        try:
            self._folder._live()
        except P1FolderError as exc:
            raise StoreWriteError(exc.reason) from exc
        head = len(self._entries)
        existing = self._keys.get(entry.idempotency_key)
        if existing is not None:
            return AppendResult(status=AppendStatus.DUPLICATE, head_seq=head, existing=existing)
        if expected_head_seq != head:
            return AppendResult(status=AppendStatus.HEAD_MOVED, head_seq=head, existing=None)
        previous = entry_hash(self._entries[-1]) if self._entries else GENESIS_HASH
        if entry.seq != head + 1 or entry.prev_hash != previous:
            raise StoreWriteError("NOT_NEXT")
        line = canonical(entry.model_dump(mode="json"))
        record_hash = entry_hash(entry)
        self._folder._append(  # a failure stops the folder: nothing more is answered
            "ledger", LEDGER, LEDGER_HEAD, line, entry.seq, record_hash, self._size
        )
        self._entries.append(entry)
        self._keys[entry.idempotency_key] = entry
        self._size += len(line) + 1
        return AppendResult(status=AppendStatus.APPENDED, head_seq=head + 1, existing=None)

    def read(self, from_seq: int) -> tuple[SignedEntry, ...]:
        try:
            self._folder._live()
        except P1FolderError as exc:
            raise StoreReadError(exc.reason) from exc
        return tuple(self._entries[from_seq - 1 :])


# -------------------------------------------------------------------- the checkpoint


class CheckpointFile:
    """P1's checkpoint in its folder (``SpendCheckpointStore`` by shape)."""

    def __init__(self, folder: P1Folder) -> None:
        self._folder = folder

    def load(self) -> bytes | None:
        self._folder._live()
        return self._folder._read(CHECKPOINT, MAX_FILE_BYTES)

    def save(self, data: bytes) -> None:
        self._folder._live()
        if len(data) > MAX_FILE_BYTES:
            raise P1FolderError("TOO_LARGE")
        self._folder._replace(CHECKPOINT, data)


# -------------------------------------------------------------------- the binding book


def _approval(value: object) -> SpendApproval:
    return SpendApproval.model_validate_json(canonical(value))


def _request(value: object) -> RunRequest:
    return RunRequest.model_validate_json(canonical(value))


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("not a string")
    return value


def _number(value: object) -> int:
    if type(value) is not int:
        raise ValueError("not an int")
    return value


def _time(value: object) -> datetime:
    now = datetime.fromisoformat(_text(value))
    if now.isoformat() != value:  # a time without its offset the book refuses itself
        raise ValueError("not a time in its own form")
    return now


def _flag(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError("not a bool")
    return value


_ARGUMENTS = {
    "register": {"approval"},
    "start": {"request", "now", "current_epoch", "run_recovering"},
    "consume": {"run_id"},
    "allocation_refused": {"run_id"},
    "void_approval": {"approval_id"},
    "advance_epoch": {"new_epoch"},
}


def _replay(book: BindingBook, op: str, args: Mapping[str, object]) -> object:
    if set(args) != _ARGUMENTS[op]:
        raise ValueError("other arguments")
    if op == "register":
        return book.register(_approval(args["approval"]))
    if op == "start":
        return book.start(
            _request(args["request"]),
            now=_time(args["now"]),
            current_epoch=_number(args["current_epoch"]),
            run_recovering=_flag(args["run_recovering"]),
        )
    if op == "consume":
        return book.consume(_text(args["run_id"]))
    if op == "allocation_refused":
        return book.allocation_refused(_text(args["run_id"]))
    if op == "void_approval":
        return book.void_approval(_text(args["approval_id"]))
    return book.advance_epoch(_number(args["new_epoch"]))


def _uses_hash(line: bytes) -> str:
    return "sha256:" + hashlib.sha256(_USES_DOMAIN + line).hexdigest()


class DurableApprovalUses:
    """G23 (P139 #20): how often each ExactApproval was used, and which are withdrawn,
    kept in P1's folder (``uses.jsonl``), so a restart still counts them. Each change is
    written (and fsynced) before it counts; a write that failed counts nothing and stops
    the folder, as for the binding book (``WRITE_FAILED`` / ``WRITE_OUTCOME_UNKNOWN``).
    Same answers as the entrance's ``ApprovalUses``; opening replays the lines."""

    _OPS = frozenset({"use", "revoke"})

    def __init__(self, folder: P1Folder) -> None:
        self._folder = folder
        self._lock = threading.Lock()
        self._uses: dict[str, int] = {}
        self._revoked: set[str] = set()
        self._seq = 0
        self._last = GENESIS_HASH
        lines = folder._load_chain("uses", USES, USES_HEAD, self._check)
        self._size = sum(len(line) + 1 for line in lines)
        self._meet()

    def _meet(self) -> None:
        """S3: the chain's head against its mark (see the module text)."""
        folder = self._folder
        marks = folder._chain_marks
        mark = marks.chain_mark("uses")
        ledger_seq = folder.ledger_store.head_seq
        if mark is None:
            if folder._marks_kept and folder._witness.mark() is not None:
                raise P1FolderError("MARK_MISSING")  # the chain's mark was taken away
            marks.start_chain("uses", self._seq, self._last, ledger_seq)
            return
        seq, record_hash, line, marked_ledger = mark
        if (self._seq, self._last) == (seq, record_hash):
            if line is not None:
                marks.settle_chain("uses", seq, record_hash)
            return
        if line is not None and self._seq == seq - 1:
            if _uses_hash(line) != record_hash:
                raise P1FolderError("MARK_MISMATCH")
            previous = self._last
            try:
                self._check(seq, line, previous)  # checks it, then counts it
            except P1FolderError:
                raise P1FolderError("MARK_MISMATCH") from None
            folder._append("uses", USES, USES_HEAD, line, seq, record_hash, self._size)
            self._size += len(line) + 1
            marks.settle_chain("uses", seq, record_hash)
            return
        if self._seq < seq and ledger_seq < marked_ledger:
            # the whole folder from an older copy, its ledger too: the restore gate's case
            # (G17/G18): it finds the ledger behind the witness and stops P1 until the
            # owner resumes, and a restart's epoch refuses the approvals signed before.
            # The mark follows the folder (``uses_rolled_back`` reports it).
            folder.uses_rolled_back = (self._seq, seq)
            marks.rebase_chain("uses", self._seq, self._last, ledger_seq)
            return
        raise P1FolderError("ROLLED_BACK" if self._seq < seq else "MARK_MISMATCH")

    @property
    def head_seq(self) -> int:
        return self._seq

    def _check(self, seq: int, line: bytes, previous: str) -> str:
        try:
            document = _parse(line)
            if set(document) != {"v", "seq", "prev", "op", "approval_id"} or document["v"] != 1:
                raise ValueError("other fields")
            if not _is_int(document["seq"]) or document["seq"] != seq:
                raise ValueError("seq")
            if document["prev"] != previous or document["op"] not in self._OPS:
                raise ValueError("chain")
            approval_id = document["approval_id"]
            if not isinstance(approval_id, str) or not approval_id:
                raise ValueError("approval_id")
        except ValueError:
            raise P1FolderError("CHAIN_BROKEN") from None
        self._apply(document["op"], approval_id)
        self._seq = seq
        self._last = _uses_hash(line)
        return self._last

    def _apply(self, op: str, approval_id: str) -> None:
        if op == "use":
            self._uses[approval_id] = self._uses.get(approval_id, 0) + 1
        else:
            self._revoked.add(approval_id)

    def _write(self, op: str, approval_id: str) -> None:
        seq = self._seq + 1
        document = {"v": 1, "seq": seq, "prev": self._last, "op": op, "approval_id": approval_id}
        line = canonical(document)
        record_hash = _uses_hash(line)
        folder = self._folder
        try:
            ledger_seq = folder.ledger_store.head_seq
            folder._chain_marks.hold_chain("uses", seq, record_hash, line, ledger_seq)
        except P1FolderError as exc:
            folder._stop(exc.reason)
            raise P1FolderError("WRITE_FAILED") from exc
        try:
            folder._append("uses", USES, USES_HEAD, line, seq, record_hash, self._size)
        except StoreWriteError as exc:
            raise P1FolderError("WRITE_FAILED") from exc
        except StoreOutcomeUnknownError as exc:
            raise P1FolderError("WRITE_OUTCOME_UNKNOWN") from exc
        self._apply(op, approval_id)
        self._seq, self._last = seq, record_hash
        self._size += len(line) + 1
        try:
            folder._chain_marks.settle_chain("uses", seq, record_hash)
        except P1FolderError as exc:
            folder._stop(exc.reason)
            raise P1FolderError("WRITE_OUTCOME_UNKNOWN") from exc

    def uses(self, approval_id: str) -> int:
        with self._lock:
            self._folder._live()
            return self._uses.get(approval_id, 0)

    def revoked(self, approval_id: str) -> bool:
        with self._lock:
            self._folder._live()
            return approval_id in self._revoked

    def revoke(self, approval_id: str) -> None:
        with self._lock:
            self._folder._live()
            if approval_id not in self._revoked:
                self._write("revoke", approval_id)

    def claim(self, approval_id: str, max_uses: int) -> bool:
        with self._lock:
            self._folder._live()
            used = self._uses.get(approval_id, 0)
            if used >= max_uses or approval_id in self._revoked:
                return False
            self._write("use", approval_id)
            return True

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            self._folder._live()
            return dict(self._uses)


class DurableBindingBook(BindingBook):
    """The binding book in P1's folder: each change is checked on a copy, written to
    ``bindings.jsonl`` (and fsynced), and only then takes effect. Opening replays the
    lines. A write that failed (``P1FolderError``: ``WRITE_FAILED`` when nothing was
    written, ``WRITE_OUTCOME_UNKNOWN`` when the line may have been) changes nothing in
    memory and stops the folder (G18): the book answers nothing more until the folder is
    opened again."""

    def __init__(self, folder: P1Folder) -> None:
        super().__init__()
        self._folder = folder
        self._load()

    @property
    def head_seq(self) -> int:
        return self._seq

    def _load(self) -> None:
        self._book = BindingBook()
        self._seq = 0
        self._size = 0
        self._last = GENESIS_HASH
        lines = self._folder._load_chain("bindings", BINDINGS, BINDINGS_HEAD, self._check)
        self._size = sum(len(line) + 1 for line in lines)

    def _check(self, seq: int, line: bytes, previous: str) -> str:
        try:
            document = _parse(line)
            if set(document) != {"v", "seq", "prev", "op", "args"} or document["v"] != 1:
                raise ValueError("other fields")
            if document["seq"] != seq or not _is_int(document["seq"]):
                raise ValueError("seq")
            if document["prev"] != previous or document["op"] not in _ARGUMENTS:
                raise ValueError("chain")
            if not isinstance(document["args"], dict):
                raise ValueError("args")
            _replay(self._book, document["op"], document["args"])
        except (ValueError, ValidationError, SpendRefusedError):
            raise P1FolderError("CHAIN_BROKEN") from None
        self._seq = seq
        self._last = _bindings_hash(line)
        return self._last

    def _fresh(self) -> None:
        self._folder._live()  # CLOSED once the folder was let go, STOPPED after a failure

    def _change(self, op: str, args: dict[str, object], apply: Callable[[BindingBook], Any]) -> Any:
        self._fresh()
        trial = copy.deepcopy(self._book)
        result = apply(trial)  # a refusal writes nothing
        if isinstance(result, StartDecision) and result.kind is StartKind.RESUME:
            return result  # a resume changes nothing
        seq = self._seq + 1
        document = {"v": 1, "seq": seq, "prev": self._last, "op": op, "args": args}
        line = canonical(document)
        record_hash = _bindings_hash(line)
        try:
            self._folder._append(
                "bindings", BINDINGS, BINDINGS_HEAD, line, seq, record_hash, self._size
            )
        except StoreWriteError as exc:
            raise P1FolderError("WRITE_FAILED") from exc
        except StoreOutcomeUnknownError as exc:
            raise P1FolderError("WRITE_OUTCOME_UNKNOWN") from exc
        self._book, self._seq, self._last = trial, seq, record_hash
        self._size += len(line) + 1
        return result

    # reads

    def approval(self, approval_id: str) -> SpendApproval | None:
        self._fresh()
        return self._book.approval(approval_id)

    def binding_for_plan(self, run_plan_id: str) -> RunPlanBinding | None:
        self._fresh()
        return self._book.binding_for_plan(run_plan_id)

    def binding_for_run(self, run_id: str) -> RunPlanBinding | None:
        self._fresh()
        return self._book.binding_for_run(run_id)

    def bindings(self) -> tuple[RunPlanBinding, ...]:
        self._fresh()
        return self._book.bindings()

    def retry(self, run_id: str, *, now: datetime, current_epoch: int) -> RunPlanBinding:
        self._fresh()
        return self._book.retry(run_id, now=now, current_epoch=current_epoch)

    def check_call(self, run_id: str, *, current_epoch: int, now: datetime) -> RunPlanBinding:
        self._fresh()
        return self._book.check_call(run_id, current_epoch=current_epoch, now=now)

    # changes

    def register(self, approval: SpendApproval) -> tuple[RunPlanBinding, ...]:
        args: dict[str, object] = {"approval": approval.model_dump(mode="json")}
        result: tuple[RunPlanBinding, ...] = self._change(
            "register", args, lambda book: book.register(approval)
        )
        return result

    def start(
        self, request: RunRequest, *, now: datetime, current_epoch: int, run_recovering: bool
    ) -> StartDecision:
        args: dict[str, object] = {
            "request": request.model_dump(mode="json"),
            "now": now.isoformat(),
            "current_epoch": current_epoch,
            "run_recovering": run_recovering,
        }
        result: StartDecision = self._change(
            "start",
            args,
            lambda book: book.start(
                request,
                now=now,
                current_epoch=current_epoch,
                run_recovering=run_recovering,
            ),
        )
        return result

    def consume(self, run_id: str) -> RunPlanBinding:
        result: RunPlanBinding = self._change(
            "consume", {"run_id": run_id}, lambda book: book.consume(run_id)
        )
        return result

    def allocation_refused(self, run_id: str) -> RunPlanBinding:
        result: RunPlanBinding = self._change(
            "allocation_refused",
            {"run_id": run_id},
            lambda book: book.allocation_refused(run_id),
        )
        return result

    def void_approval(self, approval_id: str) -> tuple[RunPlanBinding, ...]:
        result: tuple[RunPlanBinding, ...] = self._change(
            "void_approval",
            {"approval_id": approval_id},
            lambda book: book.void_approval(approval_id),
        )
        return result

    def advance_epoch(self, new_epoch: int) -> tuple[RunPlanBinding, ...]:
        result: tuple[RunPlanBinding, ...] = self._change(
            "advance_epoch",
            {"new_epoch": new_epoch},
            lambda book: book.advance_epoch(new_epoch),
        )
        return result
