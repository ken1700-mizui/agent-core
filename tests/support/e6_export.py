"""Weekend W5 (provisional): the E-6 evidence export manifest.

Builds and verifies the manifest of an evidence export (PF-10 names its
digest): every file by relative path, size and SHA-256, bound to the run,
its approved specification, the execution code and the collection. It never
uploads anything and never writes outside the directory it is given.

Refused: absolute or escaping paths, symbolic links and anything that is
not a regular file, files over the size bound, file names the repository
never allows (``tools/secret_scan.py``), any key file, and any content the
secret scanner finds a secret in. The supervisor's key is never exported;
a verifier needs it separately, under its own approval.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

import secret_scan

MANIFEST_VERSION = 1
KEY_NAME_MARKERS = ("key", "secret", "token", "credential")


class ExportError(Exception):
    pass


def _relative(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or ".." in path.parts or name != str(path):
        raise ExportError(f"not a plain relative path: {name!r}")
    return path


def _read_regular(root: Path, rel: PurePosixPath, max_bytes: int) -> bytes:
    path = root.joinpath(*rel.parts)
    for parent in [root.joinpath(*rel.parts[:i]) for i in range(1, len(rel.parts))]:
        if parent.is_symlink():
            raise ExportError(f"{rel}: a directory on its path is a link")
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise ExportError(f"{rel}: cannot be read: {type(exc).__name__}") from exc
    if not stat.S_ISREG(info.st_mode):
        raise ExportError(f"{rel}: not a regular file")
    if info.st_size > max_bytes:
        raise ExportError(f"{rel}: larger than the bound")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        data = b""
        while chunk := os.read(fd, 1 << 20):
            data += chunk
            if len(data) > max_bytes:
                raise ExportError(f"{rel}: larger than the bound")
    finally:
        os.close(fd)
    return data


def _entry(root: Path, name: str, max_bytes: int) -> dict[str, Any]:
    rel = _relative(name)
    lowered = rel.name.lower()
    if secret_scan.is_forbidden_file_name(rel.name) or any(m in lowered for m in KEY_NAME_MARKERS):
        raise ExportError(f"{rel}: a key or secret file is never exported")
    data = _read_regular(root, rel, max_bytes)
    if secret_scan.scan_content(str(rel), data):
        raise ExportError(f"{rel}: the secret scan found something")
    return {"path": str(rel), "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def canonical(doc: Mapping[str, Any]) -> bytes:
    return json.dumps(dict(doc), sort_keys=True, separators=(",", ":")).encode()


def build_manifest(
    root: Path,
    files: Sequence[str],
    *,
    run_id: str,
    spec_digest: str,
    execution_sha: str,
    collection_id: str,
    max_bytes: int = 64 << 20,
) -> dict[str, Any]:
    """The manifest of the files under ``root`` (``ExportError`` on any
    refusal: nothing partial). ``manifest_sha256`` is what PF-10 names."""
    if not all((run_id, spec_digest, execution_sha, collection_id)):
        raise ExportError("the export must name its run, spec, code and collection")
    if len(set(files)) != len(files) or not files:
        raise ExportError("no files, or a file named twice")
    root = root.resolve()
    entries = sorted((_entry(root, f, max_bytes) for f in files), key=lambda e: e["path"])
    doc: dict[str, Any] = {
        "v": MANIFEST_VERSION,
        "run_id": run_id,
        "spec_digest": spec_digest,
        "execution_sha": execution_sha,
        "collection_id": collection_id,
        "files": entries,
    }
    doc["manifest_sha256"] = hashlib.sha256(canonical(doc)).hexdigest()
    return doc


def verify_manifest(
    root: Path, manifest: Mapping[str, Any], *, exact: bool = True, max_bytes: int = 64 << 20
) -> list[str]:
    """Every problem of an export against its manifest (empty: it matches):
    the manifest's own digest, each file's size and digest, and with
    ``exact`` no file under ``root`` outside the manifest."""
    problems: list[str] = []
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    if hashlib.sha256(canonical(body)).hexdigest() != manifest.get("manifest_sha256"):
        problems.append("the manifest's own digest does not match")
    files = manifest.get("files")
    if not isinstance(files, list):
        return [*problems, "the manifest lists no files"]
    # D67 (D66-08): an entry listed twice is refused BEFORE anything is keyed
    names = [str(e.get("path")) if isinstance(e, Mapping) else "" for e in files]
    doubled = sorted({n for n in names if names.count(n) > 1})
    if doubled:
        return [*problems, *(f"listed more than once: {n}" for n in doubled)]
    root = root.resolve()
    listed: set[str] = set()
    for entry in files:
        name = str(entry.get("path")) if isinstance(entry, Mapping) else ""
        listed.add(name)
        try:
            found = _entry(root, name, max_bytes)
        except ExportError as exc:
            problems.append(str(exc))
            continue
        if found != dict(entry):
            problems.append(f"{name}: its size or digest differs")
    if exact:
        present = {
            str(PurePosixPath(*p.relative_to(root).parts))
            for p in root.rglob("*")
            if p.is_file() or p.is_symlink()
        }
        extra = sorted(present - listed)
        if extra:
            problems.append(f"{len(extra)} file(s) outside the manifest")
    return problems
