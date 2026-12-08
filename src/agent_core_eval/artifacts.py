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
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Final

_FORMAT: Final = b"agent-core/trial-artifact/v1\x00"
_HEX: Final = frozenset("0123456789abcdef")
MAX_ARTIFACT_BYTES: Final = 64 * 1024 * 1024


class ArtifactError(Exception):
    """The store cannot give a checked artifact."""


class ArtifactMismatchError(ArtifactError):
    """The stored bytes are not the named artifact, or a trial is bound twice."""


class ArtifactMissingError(ArtifactError):
    """No such artifact or binding."""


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
        if not _path_ok(path) or type(data) is not bytes:
            raise ArtifactError("an artifact holds relative paths and bytes only")
        name = path.encode("utf-8")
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


class FileArtifactStore:
    """``ArtifactStorePort`` over a private directory."""

    def __init__(self, root: Path) -> None:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = os.lstat(root)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
            raise ArtifactError("the artifact store is not a directory of this user")
        os.chmod(root, 0o700)
        self._root = root
        for sub in ("blobs", "bound"):
            (root / sub).mkdir(mode=0o700, exist_ok=True)

    # ------------------------------------------------------------ files

    def _write_once(self, target: Path, data: bytes) -> bool:
        """Write ``data`` at ``target`` unless it exists; True when written."""
        if os.path.lexists(target):
            return False
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.link(tmp, target)  # never replaces an existing name
        except FileExistsError:
            return False
        finally:
            tmp.unlink(missing_ok=True)
        return True

    def _read(self, target: Path) -> bytes:
        try:
            fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            raise ArtifactMissingError(target.name) from None
        except OSError as exc:
            raise ArtifactMismatchError(f"unreadable: {type(exc).__name__}") from None
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise ArtifactMismatchError("not a regular file")
            data = f.read(MAX_ARTIFACT_BYTES + 1)
        if len(data) > MAX_ARTIFACT_BYTES:
            raise ArtifactMismatchError("too large")
        return data

    # ------------------------------------------------------------ the port

    def put(self, files: Mapping[str, bytes]) -> str:
        """Store a worktree's files; their digest (the same files, the same digest)."""
        blob = canonical(files)
        if len(blob) > MAX_ARTIFACT_BYTES:
            raise ArtifactError("too large")
        digest = "sha256:" + hashlib.sha256(blob).hexdigest()
        target = self._root / "blobs" / _hex_of(digest)
        if not self._write_once(target, blob):
            self.get(digest)  # an existing one must be the same artifact
        return digest

    def get(self, digest: str) -> dict[str, bytes]:
        """The artifact's files, after its digest is computed again and matches."""
        blob = self._read(self._root / "blobs" / _hex_of(digest))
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
        written = self._write_once(self._root / "bound" / key, body)
        if not written and self.bound(trial_id) != digest:
            raise ArtifactMismatchError("the trial is bound to another artifact")

    def bound(self, trial_id: str) -> str | None:
        key = hashlib.sha256(trial_id.encode("utf-8")).hexdigest()
        try:
            raw = self._read(self._root / "bound" / key)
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
    "FileArtifactStore",
    "artifact_digest",
    "canonical",
    "parse",
]
