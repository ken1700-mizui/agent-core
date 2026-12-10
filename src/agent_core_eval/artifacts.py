"""U21: the trial artifact store (the evaluation side only).

A content-addressed store of a trial's final worktree: the files (relative
path -> bytes) are written in one canonical form and named by its SHA-256
digest. Every read computes the digest again and refuses bytes that are not
the named ones (``ArtifactMismatchError``). The Controller binds a trial to its
artifact once (``bind``); a re-grading reads the bound artifact, checked, and
grades it again (U18 2.3: a score lost across processes).

The store belongs to the evaluation side: it lives in ``agent_core_eval``,
which no agent path module may import (import contract
``evaluation-side-off-the-agent-path``). Files are 0600 under a 0700
directory; links are refused; writes are atomic (a temporary file, fsync,
rename).

U27 (Q13 1-3, 1-5, 1-6): every directory of the store (the root, ``blobs/``,
``bound/``) and every file read must be this user's and private (no group or
other bits); a link, a directory or file of another user, or a loose file is
refused. Each use opens the root with ``O_NOFOLLOW`` and the rest relative to
its parent's descriptor. A file is opened without blocking and read only when
it is a regular file (a FIFO is refused, not waited on). A temporary file's
name holds the process id and a random part, so one left by a crashed process
never blocks a write.

U29 (P130 #2, #3, #5):

- A worktree the store cannot keep by the worktree's own fault is refused with
  ``ArtifactRefusedError``: beyond ``MAX_ARTIFACT_BYTES``, or a name that has no
  canonical form (a backslash, a NUL, a ``..`` part, an absolute or unnormalised
  path, a name that is not UTF-8 text). The loop executor records the agent's
  FAIL for it; every other failure stays the evaluation side's.
- Every ancestor of the root (the real path of its parent, up to ``/``) is
  root's or this user's, and writable by its group or others only when it is
  sticky (as ``/tmp``): no other user can put another directory in the path.
  Checked when the store is made.
- U30 (P134 #2, #4): so is every part of the path as it was given: each
  directory passed on the way, each link (root's or this user's, in a directory
  that passes the check, leading through directories that pass it). A link in
  a directory another user can change is refused: a store made again on the
  same path would be another store. The path is checked before anything is
  made, so a refusal leaves no directory.
- The root's identity (``st_dev``, ``st_ino``) is kept when the store is made
  and compared at every use: a root replaced later (a renamed parent, a link put
  in its place, by this user too) is refused, never used as the store.
- A file is read only while it has one name (``st_nlink`` 1): a hard link from
  outside the store is refused. A process that dies between a write's link and
  the removal of its temporary name leaves two names; that file is refused
  until the temporary name is removed by hand (closed side). For the same
  reason a second process reading the store during another's write is refused
  for that moment (P134 #3): the store is used by one process, in turn.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import stat
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from pathlib import Path, PurePosixPath
from typing import Final

_FORMAT: Final = b"agent-core/trial-artifact/v1\x00"
_HEX: Final = frozenset("0123456789abcdef")
MAX_ARTIFACT_BYTES: Final = 64 * 1024 * 1024
_MAX_LINKS: Final = 40  # as the system: a path of more links is a loop


class ArtifactError(Exception):
    """The store cannot give a checked artifact."""


class ArtifactMismatchError(ArtifactError):
    """The stored bytes are not the named artifact, or a trial is bound twice."""


class ArtifactMissingError(ArtifactError):
    """No such artifact or binding."""


class ArtifactRefusedError(ArtifactError):
    """U29 (P130 #2): the worktree cannot be kept by its own fault (too large, a
    name without a canonical form). Nothing is stored; the trial is the agent's
    FAIL (not gradable), never an invalid trial."""


def _path_ok(path: str) -> bool:
    if not path or path.startswith("/") or "\x00" in path or "\\" in path:
        return False
    parts = PurePosixPath(path).parts
    return all(p not in ("", ".", "..") for p in parts) and "/".join(parts) == path


def canonical(files: Mapping[str, bytes]) -> bytes:
    """The one serialized form of a worktree: the format, then each file in
    path order as its length-prefixed UTF-8 path and length-prefixed bytes."""
    out = bytearray(_FORMAT)
    for path in sorted(files):
        data = files[path]
        if type(data) is not bytes:
            raise ArtifactError("an artifact holds relative paths and bytes only")
        if not _path_ok(path):
            raise ArtifactRefusedError("a name of the worktree has no canonical form")
        try:
            name = path.encode("utf-8")
        except UnicodeEncodeError:  # a lone surrogate (a name that was not UTF-8)
            raise ArtifactRefusedError("a name of the worktree is not UTF-8 text") from None
        out += len(name).to_bytes(4, "big") + name + len(data).to_bytes(8, "big") + data
    return bytes(out)


def parse(blob: bytes) -> dict[str, bytes]:
    try:
        return _parse(blob)
    except (ValueError, IndexError, ArtifactError) as exc:
        if isinstance(exc, ArtifactMismatchError):
            raise
        raise ArtifactMismatchError("not a trial artifact") from None


def _parse(blob: bytes) -> dict[str, bytes]:
    if not blob.startswith(_FORMAT):
        raise ArtifactMismatchError("not a trial artifact")
    files: dict[str, bytes] = {}
    i = len(_FORMAT)
    while i < len(blob):
        n = int.from_bytes(blob[i : i + 4], "big")
        name = blob[i + 4 : i + 4 + n].decode("utf-8")
        i += 4 + n
        m = int.from_bytes(blob[i : i + 8], "big")
        files[name] = blob[i + 8 : i + 8 + m]
        i += 8 + m
    if canonical(files) != blob:
        raise ArtifactMismatchError("not the canonical form")
    return files


def artifact_digest(files: Mapping[str, bytes]) -> str:
    return "sha256:" + hashlib.sha256(canonical(files)).hexdigest()


def _hex_of(digest: str) -> str:
    if not digest.startswith("sha256:"):
        raise ArtifactMissingError("not an artifact digest")
    hexpart = digest[len("sha256:") :]
    if len(hexpart) != 64 or not set(hexpart) <= _HEX:
        raise ArtifactMissingError("not an artifact digest")
    return hexpart


_DIR_FLAGS: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_SUBS: Final = ("blobs", "bound")


def _me() -> int:
    """This process's user (a seam for the tests)."""
    return os.geteuid()


def _private(info: os.stat_result) -> bool:
    """This user's, with no group or other permission bits."""
    return info.st_uid == _me() and stat.S_IMODE(info.st_mode) & 0o077 == 0


def _ancestor_safe(info: os.stat_result, me: int) -> bool:
    """U29 (P130 #3): a directory above the store that no user other than ``me``
    (and root) can change: root's or ``me``'s, and writable by its group or
    others only when sticky."""
    if info.st_uid not in (0, me):
        return False
    return not info.st_mode & 0o022 or bool(info.st_mode & stat.S_ISVTX)


def _link_safe(info: os.stat_result, me: int) -> bool:
    """U30 (P134 #2): a link in the store's path that no user other than ``me``
    (and root) can point elsewhere: root's or ``me``'s. (The directory it sits
    in is checked as every directory of the path is.)"""
    return info.st_uid in (0, me)


def _checked_parent(root: Path) -> Path:
    """U29 (P130 #3), U30 (P134 #2, #4): the real path of the root's parent,
    made when missing. The path given is walked part by part from ``/`` as the
    system resolves it; every part met is checked before anything is made:

    - a directory passed (also one a link leads through, and the parents of a
      link's destination) is ``_ancestor_safe``;
    - a link is ``_link_safe`` and leads to something that exists;
    - anything else is refused.

    The parts that do not exist yet are made last, 0755 at most (never writable
    by the group or others, whatever the umask). A refusal leaves nothing."""
    me = os.geteuid()  # the process itself (``_me`` is the seam of the store's own files)
    given = root.parent if root.parent.is_absolute() else Path.cwd() / root.parent
    pending = list(reversed(given.parts[1:]))
    real = Path("/")
    missing: list[str] = []
    links = 0

    def passed(directory: Path) -> None:
        info = os.lstat(directory)
        if not stat.S_ISDIR(info.st_mode) or not _ancestor_safe(info, me):
            raise ArtifactError("an ancestor of the artifact store can be changed by another user")

    passed(real)
    while pending:
        part = pending.pop()
        if missing:
            if part == "..":
                raise ArtifactError("the artifact store's path leaves a directory not made yet")
            missing.append(part)
            continue
        if part == "..":
            real = real.parent  # ``real`` holds no link: its parent was passed on the way down
            continue
        try:
            info = os.lstat(real / part)
        except FileNotFoundError:
            missing.append(part)
            continue
        if stat.S_ISLNK(info.st_mode):
            links += 1
            if links > _MAX_LINKS or not os.path.exists(real / part):
                raise ArtifactError("a link in the artifact store's path leads nowhere")
            if not _link_safe(info, me):
                raise ArtifactError(
                    "a link in the artifact store's path can be changed by another user"
                )
            target = PurePosixPath(os.readlink(real / part))
            if target.is_absolute():
                real = Path("/")
            pending.extend(reversed(target.parts[1:] if target.is_absolute() else target.parts))
            continue
        if not stat.S_ISDIR(info.st_mode):
            raise ArtifactError("a part of the artifact store's path is not a directory")
        real = real / part
        passed(real)
    for part in missing:  # U30 (P134 #4): only now, the whole path checked
        real = real / part
        with suppress(FileExistsError):
            os.mkdir(real, 0o755)
        passed(real)
    return real


def _open_dir(name: str | Path, dir_fd: int | None = None) -> int:
    try:
        fd = os.open(name, _DIR_FLAGS, dir_fd=dir_fd)
    except FileNotFoundError:
        raise ArtifactError("the artifact store is incomplete") from None
    except OSError as exc:  # a link (ELOOP) or not a directory (ENOTDIR)
        raise ArtifactError(f"not a directory of the store: {type(exc).__name__}") from None
    if not _private(os.fstat(fd)):
        os.close(fd)
        raise ArtifactError("a directory of the store is not this user's and private")
    return fd


class FileArtifactStore:
    """``ArtifactStorePort`` over a private directory."""

    def __init__(self, root: Path) -> None:
        root = _checked_parent(root) / root.name  # U29: no link above the root
        root.mkdir(mode=0o700, exist_ok=True)
        info = os.lstat(root)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != _me():
            raise ArtifactError("the artifact store is not a directory of this user")
        os.chmod(root, 0o700)
        self._root = root
        rfd = _open_dir(root)
        try:
            made = os.fstat(rfd)
            # U29 (P130 #3): the directory this store is; compared at every use
            self._identity = (made.st_dev, made.st_ino)
            for sub in _SUBS:
                with suppress(FileExistsError):
                    os.mkdir(sub, 0o700, dir_fd=rfd)
                info = os.stat(sub, dir_fd=rfd, follow_symlinks=False)
                if not stat.S_ISDIR(info.st_mode) or info.st_uid != _me():
                    raise ArtifactError(f"the artifact store's {sub} is not this user's")
                sfd = os.open(sub, _DIR_FLAGS, dir_fd=rfd)
                try:
                    os.fchmod(sfd, 0o700)  # this user's: made private
                finally:
                    os.close(sfd)
        finally:
            os.close(rfd)

    @contextmanager
    def _dir(self, sub: str) -> Iterator[int]:
        """The descriptor of ``sub``, opened from the root's, both checked. U29
        (P130 #3): the root is the directory the store was made on."""
        rfd = _open_dir(self._root)
        try:
            now = os.fstat(rfd)
            if (now.st_dev, now.st_ino) != self._identity:
                raise ArtifactError("the artifact store's root is not the directory it was made on")
            sfd = _open_dir(sub, rfd)
        finally:
            os.close(rfd)
        try:
            yield sfd
        finally:
            os.close(sfd)

    # ------------------------------------------------------------ files

    def _write_once(self, sub: str, name: str, data: bytes) -> bool:
        """Write ``data`` as ``sub/name`` unless it exists; True when written."""
        with self._dir(sub) as dfd:
            try:
                os.stat(name, dir_fd=dfd, follow_symlinks=False)
                return False
            except FileNotFoundError:
                pass
            tmp = f".{name}.{os.getpid()}.{secrets.token_hex(8)}.tmp"
            fd = os.open(
                tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dfd
            )
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                # never replaces an existing name
                os.link(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd, follow_symlinks=False)
            except FileExistsError:
                return False
            finally:
                with suppress(FileNotFoundError):
                    os.unlink(tmp, dir_fd=dfd)
            return True

    def _read(self, sub: str, name: str) -> bytes:
        with self._dir(sub) as dfd:
            try:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
            except FileNotFoundError:
                raise ArtifactMissingError(name) from None
            except OSError as exc:
                raise ArtifactMismatchError(f"unreadable: {type(exc).__name__}") from None
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            os.close(fd)
            raise ArtifactMismatchError("not a regular file")
        if not _private(info):
            os.close(fd)
            raise ArtifactMismatchError("a file of the store is not this user's and private")
        if info.st_nlink != 1:  # U29 (P130 #5): a hard link from outside the store
            os.close(fd)
            raise ArtifactMismatchError("a file of the store has a second name")
        with os.fdopen(fd, "rb") as f:
            data = f.read(MAX_ARTIFACT_BYTES + 1)
        if len(data) > MAX_ARTIFACT_BYTES:
            raise ArtifactMismatchError("too large")
        return data

    # ------------------------------------------------------------ the port

    def put(self, files: Mapping[str, bytes]) -> str:
        """Store a worktree's files; their digest (the same files, the same digest)."""
        blob = canonical(files)
        if len(blob) > MAX_ARTIFACT_BYTES:  # U29 (P130 #2): the worktree's own fault
            raise ArtifactRefusedError("too large")
        digest = "sha256:" + hashlib.sha256(blob).hexdigest()
        if not self._write_once("blobs", _hex_of(digest), blob):
            self.get(digest)  # an existing one must be the same artifact
        return digest

    def get(self, digest: str) -> dict[str, bytes]:
        """The artifact's files, after its digest is computed again and matches."""
        blob = self._read("blobs", _hex_of(digest))
        if "sha256:" + hashlib.sha256(blob).hexdigest() != digest:
            raise ArtifactMismatchError("the stored bytes are not the named artifact")
        return parse(blob)

    def has(self, digest: str) -> bool:
        try:
            self.get(digest)
        except ArtifactMissingError:
            return False
        return True

    def bind(self, trial_id: str, digest: str) -> None:
        """The trial's artifact, written once (the same binding again is a no-op;
        another digest is refused). The artifact must be stored and intact."""
        self.get(digest)
        key = hashlib.sha256(trial_id.encode("utf-8")).hexdigest()
        body = json.dumps({"trial_id": trial_id, "artifact": digest}, sort_keys=True).encode()
        written = self._write_once("bound", key, body)
        if not written and self.bound(trial_id) != digest:
            raise ArtifactMismatchError("the trial is bound to another artifact")

    def bound(self, trial_id: str) -> str | None:
        key = hashlib.sha256(trial_id.encode("utf-8")).hexdigest()
        try:
            raw = self._read("bound", key)
        except ArtifactMissingError:
            return None
        try:
            entry = json.loads(raw)
        except ValueError:
            raise ArtifactMismatchError("a binding is not readable") from None
        if not isinstance(entry, dict) or entry.get("trial_id") != trial_id:
            raise ArtifactMismatchError("a binding names another trial")
        digest = entry.get("artifact")
        if not isinstance(digest, str):
            raise ArtifactMismatchError("a binding names no artifact")
        _hex_of(digest)
        return digest


__all__ = [
    "MAX_ARTIFACT_BYTES",
    "ArtifactError",
    "ArtifactMismatchError",
    "ArtifactMissingError",
    "ArtifactRefusedError",
    "FileArtifactStore",
    "artifact_digest",
    "canonical",
    "parse",
]
