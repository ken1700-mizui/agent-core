"""W11 (provisional): the evidence export of a (synthetic) E-6 run.

Connects the export manifest (``e6_export``, W5) to the coordinator's
report (``e6_coordinator``, W10):

- ``inventory``: the APPROVED artifacts, derived from the spec -- the main
  record and its head, the diagnostic record and its head (when the spec
  requires a diagnostic inventory), per required trace window its raw text
  and its revalidation inputs, the clock relations, the linkage, the
  qualification facts and the run report;
- ``export_run``: copies each artifact into a NEW directory and builds the
  manifest bound to the run, the spec digest, the execution code E, the
  approval commit V and the collection;
- ``assess_export``: integrity, completeness, authenticity and the run's
  own verdict, kept apart (``verify_export``: the problems only).

D67 (D66-07): every id, name and inventory entry is validated BEFORE any
side effect at the destination. All I/O is bound to directory file
descriptors opened component by component without following links
(``O_NOFOLLOW``), from ``/``: an ancestor link, a special file (opened
non-blocking, never read), a multiply linked file, a file over its bound or
over the remaining total, or a source changed while it was copied is
refused. Each file is written to a temporary name, fully, synced, then
moved into place; an interrupted write leaves no partial file under the
final name. An incomplete export says so in its envelope and can never be
formal evidence.

D67 (D66-08): the manifest's own digest is integrity only. AUTHENTICITY
needs the expected export digest from a separately trusted source (the
launcher or the owner's record; synthetic in the tests): a self-recomputed
digest never establishes it. A manifest that lists a path twice is
refused before anything is keyed by path.

Nothing is uploaded anywhere. Keys and secret-bearing files are refused
by ``e6_export``.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from agent_core_supervisor.diagnostic import diag_head_path, diag_path
from agent_core_supervisor.record import head_path
from support.e6_coordinator import RunReport
from support.e6_evidence import RunSpec
from support.e6_export import ExportError, build_manifest, canonical, verify_manifest

REPORT = "report.json"
FACTS = "facts.json"
EXPORT = "export.json"
LINKAGE = "linkage.json"
CLOCKS = "clock.json"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


@dataclass(frozen=True)
class Artifact:
    name: str  # path inside the export
    kind: str  # main_record, main_head, diagnostic, diagnostic_head, trace, facts, report
    max_bytes: int


@dataclass(frozen=True)
class ExportResult:
    status: str  # "complete" or "incomplete"
    directory: Path
    problems: tuple[str, ...]
    manifest: Mapping[str, Any] | None = None


def safe_id(value: str) -> str:
    """D66-07: an id that may name a file: letters, digits, ``._-``, not
    starting with a dot, at most 128 characters (``ExportError``)."""
    candidate: object = value
    if not isinstance(candidate, str) or not _ID.fullmatch(candidate):
        raise ExportError(f"not a safe id: {value!r}")
    return value


def inventory(spec: RunSpec, *, max_bytes: int = 16 << 20) -> tuple[Artifact, ...]:
    """The approved artifacts (``ExportError`` when an id cannot name a file:
    nothing is exported then)."""
    items = [
        Artifact("record/deadline-supervisor.log", "main_record", max_bytes),
        Artifact("record/deadline-supervisor.head", "main_head", 64 << 10),
        Artifact(FACTS, "facts", 1 << 20),
        Artifact(REPORT, "report", 1 << 20),
        Artifact(LINKAGE, "linkage", 1 << 20),
        Artifact(CLOCKS, "clock", 1 << 20),
    ]
    if spec.diag_required:
        items += [
            Artifact("record/diagnostic.log", "diagnostic", max_bytes),
            Artifact("record/diagnostic.head", "diagnostic_head", 64 << 10),
        ]
    for w in sorted(spec.traces_required):
        safe_id(w)
        items += [
            Artifact(f"trace/{w}.txt", "trace", max_bytes),
            Artifact(f"trace/{w}.json", "trace_meta", 1 << 20),
        ]
    names = [a.name for a in items]
    if len(set(names)) != len(names):
        raise ExportError("the inventory names one artifact twice")
    for name in names:
        _safe_path(name)
    return tuple(items)


def _safe_path(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if path.is_absolute() or str(path) != name or not 1 <= len(path.parts) <= 2:
        raise ExportError(f"not a safe artifact path: {name!r}")
    for part in path.parts:
        safe_id(part)
    return path


def sources_of(record_path: Path) -> dict[str, Path]:
    """Where each record artifact is on the host (the trace files come from
    the report)."""
    return {
        "main_record": record_path,
        "main_head": head_path(record_path),
        "diagnostic": diag_path(record_path),
        "diagnostic_head": diag_head_path(record_path),
    }


@contextmanager
def _dir_fd(path: Path) -> Iterator[int]:
    """The directory ``path``, opened component by component from ``/``,
    never through a link (``ExportError`` on a link or a non-directory)."""
    parts = Path(os.path.abspath(path)).parts
    fd = os.open("/", _DIR_FLAGS)
    try:
        for part in parts[1:]:
            try:
                nxt = os.open(part, _DIR_FLAGS, dir_fd=fd)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise ExportError(f"{part}: a link or not a directory on the path") from exc
                raise ExportError(f"{part}: cannot be opened: {type(exc).__name__}") from exc
            os.close(fd)
            fd = nxt
        yield fd
    finally:
        os.close(fd)


def _same(a: os.stat_result, b: os.stat_result) -> bool:
    keys = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns", "st_nlink")
    return all(getattr(a, k) == getattr(b, k) for k in keys)


def read_source(source: Path, limit: int) -> bytes:
    """D66-07: one regular, singly linked file, never through a link (any
    ancestor included), never blocking on a special file, within ``limit``,
    unchanged while it was read."""
    with _dir_fd(source.parent) as parent:
        try:
            fd = os.open(
                source.name,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                dir_fd=parent,
            )
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise ExportError(f"{source.name}: a link") from exc
            raise ExportError(f"{source.name}: cannot be read: {type(exc).__name__}") from exc
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise ExportError(f"{source.name}: not a regular file")
        if before.st_nlink != 1:
            raise ExportError(f"{source.name}: multiply linked")
        if before.st_size > limit:
            raise ExportError(f"{source.name}: larger than its bound")
        chunks: list[bytes] = []
        size = 0
        while chunk := os.read(fd, 1 << 20):
            size += len(chunk)
            if size > limit:
                raise ExportError(f"{source.name}: larger than its bound")
            chunks.append(chunk)
        after = os.fstat(fd)
    finally:
        os.close(fd)
    if not _same(before, after) or size != before.st_size:
        raise ExportError(f"{source.name}: changed while it was copied")
    return b"".join(chunks)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise ExportError("the write made no progress")
        view = view[written:]


def write_new(root: int, name: str, data: bytes) -> None:
    """D66-07: write ``data`` under ``root`` (a directory fd) at ``name``,
    never over an existing file, never through a link: to a temporary name
    first, fully, synced, then moved into place."""
    path = _safe_path(name)
    fd = root
    opened: list[int] = []
    try:
        for part in path.parts[:-1]:
            with suppress(FileExistsError):
                os.mkdir(part, 0o700, dir_fd=fd)
            nxt = os.open(part, _DIR_FLAGS, dir_fd=fd)
            opened.append(nxt)
            fd = nxt
        final = path.parts[-1]
        try:
            os.stat(final, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise ExportError(f"{name}: already exists")
        temporary = f".partial-{final}"
        out = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
            dir_fd=fd,
        )
        try:
            try:
                _write_all(out, data)
                os.fsync(out)
            finally:
                os.close(out)
            os.rename(temporary, final, src_dir_fd=fd, dst_dir_fd=fd)
        except BaseException:
            with suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=fd)
            raise
    finally:
        for o in reversed(opened):
            os.close(o)


def _raw_traces(report: RunReport) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for o in report.outcomes:
        if o.collection is not None:
            for window_id, raw in o.collection.raw_traces.items():
                found[window_id] = (raw, o.collection.request)
    return found


def _trace_meta(raw: Any, request: Any) -> dict[str, Any]:
    """D66-08: the ORIGINAL inputs to re-derive a window's evidence."""
    return {
        "window": list(raw.window),
        "stats": {str(cpu): block for cpu, block in sorted(raw.stats.items())},
        "online_before": raw.online_before,
        "online_after": raw.online_after,
        "run_id": request.run_id,
        "case_id": request.case_id,
        "receipt": request.receipt,
        "boot_id": request.boot_id,
        "cgroup_id": request.cgroup_id,
        "expected_cpus": sorted(request.expected_cpus),
        "members_at_start": sorted(list(m) for m in request.members_at_start),
        "supervisor_members": sorted(list(m) for m in request.supervisor_members),
        "known_at_start": {k: [v.tgid, v.start_time] for k, v in request.known_at_start.items()},
        "known_at_end": {k: [v.tgid, v.start_time] for k, v in request.known_at_end.items()},
        "signal_results": {str(k): v for k, v in sorted(request.signal_results.items())},
    }


def _approved(spec: RunSpec, key: str) -> Any:
    source = spec.source.get(key)
    return None if source is None else json.loads(json.dumps(_plain(source)))


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _linkage(
    spec: RunSpec, report: RunReport, facts: Mapping[str, Any], execution_sha: str, approval: str
) -> dict[str, Any]:
    """D66-08: primary, diagnostic, case and qualification linkage, bound
    to the run, E, V, the spec and the collection."""
    return {
        "run_id": spec.run_id,
        "spec_digest": spec.digest,
        "execution_sha": execution_sha,
        "approval_commit": approval,
        "collection_id": spec.evidence["collection_id"],
        "primary_record_id": spec.manifest.record_id,
        "diagnostic_scope": spec.diag_scope,
        "qualification_facts_sha256": hashlib.sha256(canonical(dict(facts))).hexdigest(),
        # D68: the approved population and run bounds, as approved (the
        # spec's own source), for re-validation
        "population": _approved(spec, "population"),
        "run_bounds": _approved(spec, "run_bounds"),
        "cases": [
            {
                "case_id": o.case_id,
                "receipt": o.receipt,
                "status": o.status,
                "disposition": o.disposition,
                "windows": sorted(o.collection.raw_traces) if o.collection is not None else [],
            }
            for o in report.outcomes
        ],
    }


def export_run(
    spec: RunSpec,
    report: RunReport,
    *,
    record_path: Path,
    facts: Mapping[str, Any],
    directory: Path,
    execution_sha: str,
    approval_commit: str,
    clock_relations: Mapping[str, Any] | None = None,
    total_max_bytes: int = 64 << 20,
) -> ExportResult:
    """Export a finished run into ``directory`` (which must not exist).
    Every name is validated before anything is created there."""
    try:
        items = inventory(spec)
        safe_id(directory.name)
    except ExportError as exc:
        return ExportResult("incomplete", directory, (f"refused before writing: {exc}",))
    try:
        with _dir_fd(directory.parent) as parent:
            try:
                os.mkdir(directory.name, 0o700, dir_fd=parent)
            except FileExistsError:
                return ExportResult(
                    "incomplete", directory, ("the export directory already exists",)
                )
            root = os.open(directory.name, _DIR_FLAGS, dir_fd=parent)
    except (OSError, ExportError) as exc:
        return ExportResult("incomplete", directory, (f"the export directory: {exc}",))
    try:
        return _fill(
            spec,
            report,
            items,
            root,
            directory,
            record_path,
            facts,
            execution_sha,
            approval_commit,
            clock_relations,
            total_max_bytes,
        )
    finally:
        os.close(root)


def _fill(
    spec: RunSpec,
    report: RunReport,
    items: tuple[Artifact, ...],
    root: int,
    directory: Path,
    record_path: Path,
    facts: Mapping[str, Any],
    execution_sha: str,
    approval_commit: str,
    clock_relations: Mapping[str, Any] | None,
    total_max_bytes: int,
) -> ExportResult:
    problems: list[str] = []
    sources = sources_of(record_path)
    traces = _raw_traces(report)
    remaining = total_max_bytes
    exported: list[str] = []
    for item in items:
        try:
            limit = min(item.max_bytes, remaining)
            if item.kind == "report":
                data = json.dumps(report.as_dict(), sort_keys=True).encode()
            elif item.kind == "facts":
                data = json.dumps(dict(facts), sort_keys=True).encode()
            elif item.kind == "linkage":
                data = json.dumps(
                    _linkage(spec, report, facts, execution_sha, approval_commit), sort_keys=True
                ).encode()
            elif item.kind == "clock":
                if not clock_relations:
                    raise ExportError("no clock relations were recorded")
                data = json.dumps(dict(clock_relations), sort_keys=True).encode()
            elif item.kind in ("trace", "trace_meta"):
                window_id = PurePosixPath(item.name).stem
                if window_id not in traces:
                    raise ExportError("the run collected no such window")
                raw, request = traces[window_id]
                data = (
                    raw.text.encode()
                    if item.kind == "trace"
                    else json.dumps(_trace_meta(raw, request), sort_keys=True).encode()
                )
            else:
                data = read_source(sources[item.kind], limit)
            if len(data) > item.max_bytes:
                raise ExportError("larger than its bound")
            if len(data) > remaining:
                raise ExportError("over the export's total bound")
            write_new(root, item.name, data)
            remaining -= len(data)
            exported.append(item.name)
        except (OSError, ExportError) as exc:
            problems.append(f"{item.name}: {exc}"[:200])
    manifest: dict[str, Any] | None = None
    try:
        manifest = build_manifest(
            directory,
            exported,
            run_id=spec.run_id,
            spec_digest=spec.digest,
            execution_sha=execution_sha,
            collection_id=spec.evidence["collection_id"],
        )
    except ExportError as exc:
        problems.append(f"manifest: {exc}")
    status = "complete" if not problems and manifest is not None else "incomplete"
    envelope = {
        "status": status,
        "problems": problems,
        "manifest": manifest,
        "approval_commit": approval_commit,
    }
    try:
        write_new(root, EXPORT, json.dumps(envelope, sort_keys=True).encode())
    except (OSError, ExportError) as exc:
        problems.append(f"{EXPORT}: {exc}"[:200])
        status = "incomplete"
    return ExportResult(status, directory, tuple(problems), manifest)


@dataclass(frozen=True)
class ExportAssessment:
    """D66-08: four separate answers. Only an intact, complete and
    authentic export is formal evidence; the run's own verdict is reported
    as it is, never raised by the export."""

    integrity: bool
    completeness: bool
    authenticity: bool
    execution_verdict: str | None
    problems: tuple[str, ...]

    @property
    def formal(self) -> bool:
        return self.integrity and self.completeness and self.authenticity


def assess_export(
    spec: RunSpec,
    directory: Path,
    *,
    execution_sha: str,
    approval_commit: str,
    expected_digest: str | None,
) -> ExportAssessment:
    """``expected_digest``: the export digest from a separately TRUSTED
    source (never the export itself); ``None``: authenticity unknown."""
    integrity_p: list[str] = []
    complete_p: list[str] = []
    auth_p: list[str] = []
    try:
        envelope = json.loads(read_source(directory / EXPORT, 1 << 20))
    except (OSError, ValueError, ExportError):
        return ExportAssessment(False, False, False, None, ("no readable export envelope",))
    manifest = envelope.get("manifest") if isinstance(envelope, dict) else None
    if not isinstance(manifest, dict):
        return ExportAssessment(False, False, False, None, ("the envelope holds no manifest",))
    files = manifest.get("files")
    paths = [e.get("path") for e in files if isinstance(e, dict)] if isinstance(files, list) else []
    if not isinstance(files, list) or len(paths) != len(files):
        integrity_p.append("the manifest's file list is malformed")
    doubled = sorted({str(p) for p in paths if paths.count(p) > 1})
    integrity_p.extend(f"listed more than once: {p}" for p in doubled)
    if not doubled:
        integrity_p.extend(verify_manifest(directory, manifest, exact=False))
    listed = {str(p) for p in paths}
    present = {
        p.relative_to(directory).as_posix()
        for p in directory.rglob("*")
        if (p.is_file() or p.is_symlink()) and p.relative_to(directory).as_posix() != EXPORT
    }
    integrity_p.extend(f"a file outside the manifest: {n}" for n in sorted(present - listed))
    if envelope.get("status") != "complete":
        complete_p.append("the export says it is incomplete")
    try:
        approved = {a.name for a in inventory(spec)}
    except ExportError as exc:
        approved = set()
        complete_p.append(f"the inventory: {exc}")
    complete_p.extend(f"missing artifact {n}" for n in sorted(approved - listed))
    complete_p.extend(f"unexpected artifact {n}" for n in sorted(listed - approved))
    if envelope.get("approval_commit") != approval_commit:
        auth_p.append("the export names another approval commit")
    for key, expected in (
        ("run_id", spec.run_id),
        ("spec_digest", spec.digest),
        ("execution_sha", execution_sha),
        ("collection_id", spec.evidence["collection_id"]),
    ):
        if manifest.get(key) != expected:
            auth_p.append(f"the manifest's {key} is not the run's")
    if expected_digest is None:
        auth_p.append("no trusted expected export digest: authenticity unknown")
    elif manifest.get("manifest_sha256") != expected_digest:
        auth_p.append("the export digest is not the trusted one")
    verdict: str | None = None
    try:
        report = json.loads(read_source(directory / REPORT, 1 << 20))
        if report.get("run_id") != spec.run_id or report.get("spec_digest") != spec.digest:
            auth_p.append("the report is of another run or spec")
        verdict = str(report.get("verdict"))
    except (OSError, ValueError, ExportError):
        complete_p.append("the report is unreadable")
    return ExportAssessment(
        not integrity_p,
        not complete_p,
        not auth_p,
        verdict,
        tuple(integrity_p + complete_p + auth_p),
    )


def verify_export(
    spec: RunSpec, directory: Path, *, execution_sha: str, approval_commit: str
) -> list[str]:
    """Every integrity, completeness and binding problem of an export (empty:
    intact, complete and bound). Authenticity needs ``assess_export`` with
    the trusted expected digest."""
    a = assess_export(
        spec,
        directory,
        execution_sha=execution_sha,
        approval_commit=approval_commit,
        expected_digest=None,
    )
    return [p for p in a.problems if not p.startswith("no trusted expected export digest")]
