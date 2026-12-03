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

import errno
import fcntl
import hashlib
import hmac
import json
import os
import secrets
import stat
import threading
from dataclasses import dataclass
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


# ---------------------------------------------------------------- D91-D (C2)

_READ_CHUNK = 1 << 16  # how much one read asks for (an implementation detail, not a bound)
_OPEN_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOCTTY


@dataclass(frozen=True)
class FileIdentity:
    """A file's identity on this host: ``(st_dev, st_ino)``."""

    dev: int
    ino: int

    def __post_init__(self) -> None:
        if type(self.dev) is not int or type(self.ino) is not int:
            raise TypeError("a file identity is two ints")

    @classmethod
    def of(cls, info: os.stat_result) -> FileIdentity:
        return cls(info.st_dev, info.st_ino)


@dataclass(frozen=True)
class OwnershipPolicy:
    """D91-D: who must own an acquired file and which permission bits must
    be clear. INJECTED by the caller: there is no default and no value here
    is an approved production assignment."""

    uid: int
    forbidden_mode: int

    def __post_init__(self) -> None:
        if type(self.uid) is not int or type(self.forbidden_mode) is not int:
            raise TypeError("an ownership policy is a uid and a mode mask (ints)")
        if self.uid < 0:
            raise ValueError("the uid is not negative")
        if not 0 <= self.forbidden_mode <= 0o7777:
            raise ValueError("the forbidden mode is a permission mask (0..0o7777)")


@dataclass(frozen=True)
class AcquiredBytes:
    """D91-D: the bytes ``read_at`` read and the file they came from (its
    identity, size and times when it was opened, unchanged after reading)."""

    data: bytes
    identity: FileIdentity
    size: int
    mtime_ns: int
    ctime_ns: int


def _component(name: object) -> str:
    """D91-D: exactly one path component."""
    if type(name) is not str:
        raise TypeError("the name is a str")
    if name in ("", ".", "..") or "/" in name or "\x00" in name:
        raise ValueError(f"the name is not one path component: {name!r}")
    return name


def _directory(dir_fd: object, dir_identity: FileIdentity | None) -> int:
    """D91-D: ``dir_fd`` is an open directory (the expected one when
    ``dir_identity`` is given). The descriptor is borrowed: never closed."""
    if type(dir_fd) is not int:
        raise TypeError("the directory descriptor is an int")
    if dir_identity is not None and type(dir_identity) is not FileIdentity:
        raise TypeError("the directory identity is a FileIdentity")
    try:
        info = os.fstat(dir_fd)
    except OSError as exc:
        raise SupervisorRecordError(f"the directory descriptor is not usable: {exc}") from exc
    if not stat.S_ISDIR(info.st_mode):
        raise SupervisorRecordError("the directory descriptor is not a directory")
    if dir_identity is not None and FileIdentity.of(info) != dir_identity:
        raise SupervisorRecordError("the directory descriptor is not the expected directory")
    return dir_fd


def _entry(dir_fd: int, name: str, what: str) -> os.stat_result:
    """D91-D: the directory entry, looked up without following a link."""
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError as exc:
        raise SupervisorRecordError(f"the {what} is missing") from exc
    except OSError as exc:
        raise SupervisorRecordError(f"the {what} cannot be looked up: {exc}") from exc
    if stat.S_ISLNK(info.st_mode):
        raise SupervisorRecordError(f"the {what} is a symbolic link")
    if not stat.S_ISREG(info.st_mode):
        raise SupervisorRecordError(f"the {what} is not a regular file")
    return info


def _open_entry(dir_fd: int, name: str, what: str, flags: int) -> int:
    try:
        return os.open(name, flags, dir_fd=dir_fd)
    except FileNotFoundError as exc:
        raise SupervisorRecordError(f"the {what} is missing") from exc
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise SupervisorRecordError(f"the {what} is a symbolic link") from exc
        raise SupervisorRecordError(f"the {what} cannot be opened: {exc}") from exc


def _check_opened(
    info: os.stat_result,
    looked_up: os.stat_result,
    what: str,
    policy: OwnershipPolicy,
    expected: FileIdentity | None,
) -> None:
    """D91-D/E: the opened file is the entry looked up, one regular file with
    one link, owned and permissioned as the policy says, and ``expected``."""
    if not stat.S_ISREG(info.st_mode):
        raise SupervisorRecordError(f"the {what} is not a regular file")
    if FileIdentity.of(info) != FileIdentity.of(looked_up):
        raise SupervisorRecordError(f"the {what} was replaced while it was opened")
    if info.st_nlink != 1:
        raise SupervisorRecordError(f"the {what} has more than one link")
    if info.st_uid != policy.uid:
        raise SupervisorRecordError(f"the {what} is not owned by the expected user")
    if stat.S_IMODE(info.st_mode) & policy.forbidden_mode:
        raise SupervisorRecordError(f"the {what} has a forbidden permission bit")
    if expected is not None and FileIdentity.of(info) != expected:
        raise SupervisorRecordError(f"the {what} is not the expected file")


def read_at(
    dir_fd: int,
    name: str,
    what: str,
    *,
    limit: int,
    policy: OwnershipPolicy,
    expected: FileIdentity | None = None,
    dir_identity: FileIdentity | None = None,
) -> AcquiredBytes:
    """D91-D (C2, OD-87-6): read the regular file ``name`` in the directory
    ``dir_fd`` -- relative to the descriptor, bounded, and checked before,
    during and after reading. Additive: no caller uses it yet.

    Arguments (``TypeError``/``ValueError`` when wrong):
    - ``dir_fd``: an open directory descriptor the caller holds and TRUSTS.
      It is BORROWED: never closed here. ``dir_identity``, when given, is
      the directory it must be.
    - ``name``: ONE path component -- not empty, ``.`` or ``..``, without
      ``/`` or NUL. ``what``: the file's name in messages.
    - ``limit``: at most this many bytes (an ``int`` of at least 1, injected;
      no default, not an approved threshold).
    - ``policy``: the required owner and the permission bits that must be
      clear (injected). ``expected``: the identity the file must have.

    Acquisition: the entry is looked up without following a link and must
    be a regular file (a link, directory, FIFO, socket or device is refused
    WITHOUT being opened); it is opened relative to ``dir_fd`` with
    ``O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC|O_NOCTTY`` (no create,
    truncate or append); the opened file must be the inode looked up, a
    regular file with one link, owned by ``policy.uid`` with no bit of
    ``policy.forbidden_mode``, and ``expected`` when given. A size above
    ``limit`` is refused before reading; reads ask for at most
    ``limit + 1`` bytes in all, are continued after short reads, and more
    than ``limit`` bytes is refused (growth). After reading, the directory
    entry must still name the same inode, and the opened file must have the
    same identity, one link, the size it had when opened (equal to the bytes
    read) and the same modification and change times.

    Errors: ``SupervisorRecordLimitError`` for the size bounds;
    ``SupervisorRecordError`` for everything else (an ``OSError`` is its
    cause). The descriptor opened here is closed on every exit, exactly
    once and never retried (D93-D): after a successful read, a close
    failure is ``SupervisorRecordError`` and no bytes are returned; after
    an acquisition error, that error is raised and the close failure is a
    note on it. ``dir_fd`` is never closed.

    Not guaranteed (the caller's prerequisites): the directory is trusted and
    the file's producer cooperates. An open descriptor does not stop a writer
    with access from changing the contents; equal metadata before and after
    does not prove that a same-UID writer did not change and restore them in
    between (or within the timestamps' resolution). ``O_NONBLOCK`` keeps the
    open of a FIFO from waiting but is not an I/O deadline: a read of a
    regular file on a slow or stalled filesystem can still block."""
    _directory(dir_fd, dir_identity)
    _component(name)
    if type(what) is not str:
        raise TypeError("what is a str")
    limit = _bound("limit", limit)
    if type(policy) is not OwnershipPolicy:
        raise TypeError("the policy is an OwnershipPolicy")
    if expected is not None and type(expected) is not FileIdentity:
        raise TypeError("the expected identity is a FileIdentity")
    looked_up = _entry(dir_fd, name, what)
    fd = _open_entry(dir_fd, name, what, _OPEN_FLAGS)
    try:
        acquired = _read_opened(fd, dir_fd, name, what, looked_up, limit, policy, expected)
    except BaseException as failure:
        # D93-D (D92-04): the acquisition error stays primary; a failed close
        # is a note on it, never a retry (the number may already be reused).
        try:
            os.close(fd)
        except OSError as close_failure:
            failure.add_note(
                f"closing the {what} descriptor also failed (not retried): {close_failure}"
            )
        raise
    try:
        os.close(fd)
    except OSError as exc:  # D93-D: no bytes without the required cleanup
        raise SupervisorRecordError(
            f"the {what} descriptor could not be closed (not retried): {exc}"
        ) from exc
    return acquired


def _read_opened(
    fd: int,
    dir_fd: int,
    name: str,
    what: str,
    looked_up: os.stat_result,
    limit: int,
    policy: OwnershipPolicy,
    expected: FileIdentity | None,
) -> AcquiredBytes:
    """D91-D: the checks and the bounded read of ``read_at``'s descriptor
    (owned and closed by ``read_at``, never here)."""
    try:
        info = os.fstat(fd)
        _check_opened(info, looked_up, what, policy, expected)
        if info.st_size > limit:
            raise SupervisorRecordLimitError(f"the {what} exceeds {limit} bytes")
        chunks: list[bytes] = []
        total = 0
        while True:
            try:
                chunk = os.read(fd, min(_READ_CHUNK, limit + 1 - total))
            except OSError as exc:
                raise SupervisorRecordError(f"the {what} cannot be read: {exc}") from exc
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > limit:
                raise SupervisorRecordLimitError(
                    f"the {what} grew past {limit} bytes while it was read"
                )
        try:
            now = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        except OSError as exc:
            raise SupervisorRecordError(f"the {what} was replaced while it was read") from exc
        if FileIdentity.of(now) != FileIdentity.of(info):
            raise SupervisorRecordError(f"the {what} was replaced while it was read")
        after = os.fstat(fd)
        if (
            FileIdentity.of(after) != FileIdentity.of(info)
            or after.st_nlink != 1
            or after.st_size != info.st_size
            or total != info.st_size
            or after.st_mtime_ns != info.st_mtime_ns
            or after.st_ctime_ns != info.st_ctime_ns
        ):
            raise SupervisorRecordError(f"the {what} changed while it was read")
        return AcquiredBytes(
            b"".join(chunks), FileIdentity.of(info), total, info.st_mtime_ns, info.st_ctime_ns
        )
    except OSError as exc:  # fstat of the opened descriptor
        raise SupervisorRecordError(f"the {what} cannot be checked: {exc}") from exc


_LOCK_WHAT = "record lock"


class RecordLock:
    """D91-E (C3): one held record lock, returned only by ``acquire_lock_at``.

    The handle alone owns its descriptor: the descriptor is not exposed, the
    handle cannot be copied or pickled, and there is no detach. ``release``
    closes it exactly once (idempotent and thread-safe; a close error is
    reported and never retried, because the number may already be reused).
    Releasing is the holder's responsibility: nothing closes it implicitly.

    D93-C ordering (by the internal mutex; no system call is made while it
    is held): ``release`` linearizes when it marks the handle released
    (the close follows outside the mutex); repeated releases are no-ops;
    ``__enter__`` refuses a handle released before its check;
    ``verify_named`` succeeds only if the entry named the locked inode and
    the handle was not released at its final check, made after the lookup.
    A successful ``verify_named`` does not keep the handle held afterwards:
    protecting an actual consumption against a concurrent release or
    disposal belongs to C6's lease, which ``RecordLock`` does not implement.
    """

    __slots__ = ("_fd", "_guard", "_identity", "_lock_name", "_released")
    _fd: int
    _guard: threading.Lock
    _identity: FileIdentity
    _lock_name: str
    _released: bool

    def __init__(self) -> None:
        raise TypeError("a RecordLock is returned by acquire_lock_at")

    @classmethod
    def _own(cls, fd: int, identity: FileIdentity, lock_name: str) -> RecordLock:
        held = object.__new__(cls)
        held._fd = fd
        held._identity = identity
        held._lock_name = lock_name
        held._released = False
        held._guard = threading.Lock()
        return held

    @property
    def identity(self) -> FileIdentity:
        """The locked inode: the identity to keep for the protected lifecycle."""
        return self._identity

    @property
    def released(self) -> bool:
        with self._guard:
            return self._released

    def release(self) -> None:
        with self._guard:
            if self._released:
                return
            self._released = True
            fd, self._fd = self._fd, -1
        try:
            os.close(fd)
        except OSError as exc:
            raise SupervisorRecordError(
                f"the {_LOCK_WHAT} descriptor could not be closed (not retried): {exc}"
            ) from exc

    def verify_named(self, dir_fd: int, *, dir_identity: FileIdentity | None = None) -> None:
        """The entry ``<record>.lock`` in ``dir_fd`` (the caller's directory,
        ``dir_identity`` when given) still names the locked inode; otherwise
        another inode with the same name no longer excludes this holder."""
        if self.released:
            raise SupervisorRecordError(f"the {_LOCK_WHAT} was released")
        directory = _directory(dir_fd, dir_identity)
        try:
            info: os.stat_result | None = os.stat(
                self._lock_name, dir_fd=directory, follow_symlinks=False
            )
        except FileNotFoundError:
            info = None
        except OSError as exc:
            raise SupervisorRecordError(f"the {_LOCK_WHAT} cannot be looked up: {exc}") from exc
        if info is None or stat.S_ISLNK(info.st_mode) or FileIdentity.of(info) != self._identity:
            raise SupervisorRecordError(f"the {_LOCK_WHAT} is no longer named by its entry")
        # D93-C (D92-03): the linearization point is this final check, after
        # the lookup: a release during the lookup makes the verification
        # fail. It says nothing about later (C6's lease protects a use).
        if self.released:
            raise SupervisorRecordError(f"the {_LOCK_WHAT} was released")

    def __enter__(self) -> RecordLock:
        """D93-C: a handle released before this point is refused."""
        if self.released:
            raise SupervisorRecordError(f"the {_LOCK_WHAT} was released")
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.release()

    def __copy__(self) -> RecordLock:
        raise TypeError("a RecordLock owns its descriptor and cannot be copied")

    def __deepcopy__(self, memo: object) -> RecordLock:
        raise TypeError("a RecordLock owns its descriptor and cannot be copied")

    def __reduce_ex__(self, protocol: object) -> Any:
        raise TypeError("a RecordLock owns its descriptor and cannot be pickled")


def acquire_lock_at(
    dir_fd: int,
    record_name: str,
    *,
    policy: OwnershipPolicy,
    expected: FileIdentity | None = None,
    dir_identity: FileIdentity | None = None,
) -> RecordLock:
    """D91-E (C3, OD-87-9): the record lock of ``record_name`` in ``dir_fd``,
    taken without blocking; ``SupervisorRecordBusyError`` when it is held.

    Contract:

    - Lock name: ``record_name + ".lock"`` (``lock_path``'s rule), so this
      is the SAME lock as ``acquire_lock``/``SupervisorRecord.open``/
      ``inspect`` when both name the same inode: an exclusive ``flock``, and
      the two exclude each other. ``record_name`` is one path component.
    - The lock file must already exist (the path API creates it). It is
      looked up without following a link and must be a regular file with one
      link, owned by ``policy.uid``, with no ``policy.forbidden_mode`` bit,
      and the ``expected`` inode when given. It is opened read-only with
      ``O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC|O_NOCTTY``: never created, truncated
      or written.
    - ``flock(LOCK_EX|LOCK_NB)``: contention fails at once, closing only this
      call's descriptor (another holder's lock is never touched). After
      locking, the entry must still name the locked inode.
    - Ownership: ``dir_fd`` is borrowed and never closed. This call owns
      the descriptor it opened until the ``RecordLock`` is constructed
      (D93-B): every failure up to and including the construction closes it
      exactly once (which releases this call's lock only), the original
      exception propagates and a failed close is a note, never retried.
      Once constructed, the returned ``RecordLock`` alone owns it until
      ``release``.

    Not guaranteed: a ``flock`` is cooperative and per inode. Two different
    inodes with the same name do not exclude each other, so the holder must
    keep the lock's identity (``expected``, ``RecordLock.identity`` and
    ``verify_named``) for the whole protected lifecycle; replacing the lock
    file needs write access to the trusted directory, which is a
    prerequisite, not something this function enforces. This is not a full
    production concurrency policy and grants no authority.
    """
    directory = _directory(dir_fd, dir_identity)
    lock_name = _component(_component(record_name) + ".lock")
    if type(policy) is not OwnershipPolicy:
        raise TypeError("the policy is an OwnershipPolicy")
    if expected is not None and type(expected) is not FileIdentity:
        raise TypeError("the expected identity is a FileIdentity")
    looked_up = _entry(directory, lock_name, _LOCK_WHAT)
    fd = _open_entry(directory, lock_name, _LOCK_WHAT, _OPEN_FLAGS)
    try:
        try:
            info = os.fstat(fd)
        except OSError as exc:
            raise SupervisorRecordError(f"the {_LOCK_WHAT} cannot be checked: {exc}") from exc
        _check_opened(info, looked_up, _LOCK_WHAT, policy, expected)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SupervisorRecordBusyError("another holder holds the record lock") from exc
        except OSError as exc:
            raise SupervisorRecordError(f"the {_LOCK_WHAT} cannot be locked: {exc}") from exc
        identity = FileIdentity.of(info)
        try:
            named: os.stat_result | None = os.stat(
                lock_name, dir_fd=directory, follow_symlinks=False
            )
        except FileNotFoundError:
            named = None
        except OSError as exc:
            raise SupervisorRecordError(f"the {_LOCK_WHAT} cannot be checked: {exc}") from exc
        if named is None or stat.S_ISLNK(named.st_mode) or FileIdentity.of(named) != identity:
            raise SupervisorRecordError(f"the {_LOCK_WHAT} was replaced while it was acquired")
        # D93-B (D92-02): this call owns the descriptor until the handle is
        # built; a failure while building it is cleaned up here, once.
        held = RecordLock._own(fd, identity, lock_name)
    except BaseException as failure:
        try:
            os.close(fd)  # this call's descriptor (and so its lock, if taken)
        except OSError as close_failure:
            failure.add_note(
                f"closing the {_LOCK_WHAT} descriptor also failed (not retried): {close_failure}"
            )
        raise
    return held  # the transfer: from here only the handle closes the descriptor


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
