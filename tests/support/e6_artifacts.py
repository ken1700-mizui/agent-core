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
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path, PurePath, PurePosixPath
from typing import Any

from agent_core_supervisor.diagnostic import diag_head_path, diag_path
from agent_core_supervisor.record import head_path
from support.e6_cases import CaseExecution, DiagnosticSource
from support.e6_coordinator import RunReport
from support.e6_evidence import RunSpec
from support.e6_export import (
    MANIFEST_VERSION,
    ExportError,
    build_manifest,
    canonical,
    verify_manifest,
)
from support.e6_trust import preflight_fingerprint

REPORT = "report.json"
FACTS = "facts.json"
EXPORT = "export.json"
LINKAGE = "linkage.json"
CLOCKS = "clock.json"
P1_SNAPSHOT = "p1/journal-final.json"  # D74 (D73-04): structured data
# D70 (D69-08): the original evidence acceptance needs, so that a replay
# re-derives the verdict from it (never from the report)
RUNSPEC = "runspec.json"
OBSERVATIONS = "observations.json"
EXECUTIONS = "executions.json"
INDEPENDENTS = "independents.json"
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
    # D70 (D69-09): every byte written (artifacts, manifest, envelope); the
    # peak use is the same (each temporary file becomes its final file)
    bytes_written: int = 0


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
        # D70 (D69-08): the approved spec, the trusted observation stream and
        # every execution's original evidence; the diagnostic collection is
        # mandatory evidence even when its inventory is approved empty
        Artifact(RUNSPEC, "runspec", 1 << 20),
        Artifact(OBSERVATIONS, "observations", 4 << 20),
        Artifact(EXECUTIONS, "executions", 4 << 20),
        Artifact(INDEPENDENTS, "independents", 4 << 20),
        Artifact("record/diagnostic.log", "diagnostic", max_bytes),
        Artifact("record/diagnostic.head", "diagnostic_head", 64 << 10),
    ]
    pop = spec.population
    if pop is not None and any(a.cleanup == "cost_retained" for a in pop.allocations.values()):
        # D72 (D71-06): P1's journal snapshot of the final reading
        items.append(Artifact(P1_SNAPSHOT, "p1_snapshot", 64 << 20))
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
        "max_events": request.max_events,  # D70: needed to re-derive the window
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


def _preflight_ledger(report: RunReport) -> Mapping[str, Any]:
    """The out-of-VM record the run's evidence was judged with (none: an
    empty one)."""
    ledger = getattr(report.evidence, "preflight_ledger", None)
    return ledger if isinstance(ledger, Mapping) else {}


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
        # D121 (W62 D-13): ONLY the fingerprint of the out-of-VM preflight
        # record the run was judged with; the record itself is handed to the
        # replay by the authority
        "preflight_ledger_sha256": preflight_fingerprint(_preflight_ledger(report)),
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


def _encode(value: Any) -> Any:
    """D70 (D69-08): original evidence as tagged JSON, for the replay. A
    key (bytes) is never exported: a diagnostic source is exported without
    its path and key (the replay binds them to the exported record and the
    authority's key)."""
    if isinstance(value, DiagnosticSource):
        return {
            "__type__": "DiagnosticSource",
            "record_id": value.record_id,
            "scope": value.scope,
            "run_id": value.run_id,
            "required": [_encode(r) for r in value.required],
            "approved_empty": value.approved_empty,
            "collection_id": value.collection_id,  # D125b-1 2: part of its identity
        }
    if isinstance(value, (bytes, bytearray)):
        raise ExportError("bytes are never exported (a key?)")
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, PurePath):
        return {"__path__": str(value)}
    if is_dataclass(value) and not isinstance(value, type):
        return {
            "__type__": type(value).__name__,
            **{f.name: _encode(getattr(value, f.name)) for f in fields(value)},
        }
    if isinstance(value, Mapping):
        return {"__map__": [[_encode(k), _encode(v)] for k, v in value.items()]}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [_encode(v) for v in value]
        tag = "__set__" if isinstance(value, (set, frozenset)) else "__seq__"
        return {tag: sorted(items, key=json.dumps) if tag == "__set__" else items}
    raise ExportError(f"an unexportable value of type {type(value).__name__}")


def _observation_doc(o: Any) -> dict[str, Any]:
    return {f.name: _plain(getattr(o, f.name)) for f in fields(o)}


def _execution_doc(x: CaseExecution) -> dict[str, Any]:
    return {
        "run_id": x.run_id,
        "case_id": x.case_id,
        "receipt": x.receipt,
        "state": x.state,
        "instance_id": x.instance_id,
        "probes": _encode(x.probes),
        "kills": _encode(x.kills),
        "p1": _encode(dict(x.p1)),
        "unit_results": _encode(dict(x.unit_results)),
        "diagnostic": _encode(x.diagnostic),
        "windows": [w.window_id for w in x.traces],
    }


def _blob(
    item: Artifact,
    spec: RunSpec,
    report: RunReport,
    facts: Mapping[str, Any],
    execution_sha: str,
    approval_commit: str,
    clock_relations: Mapping[str, Any] | None,
    traces: Mapping[str, Any],
    sources: Mapping[str, Path],
    limit: int,
) -> bytes:
    evidence = report.evidence
    if item.kind in ("observations", "executions", "independents") and evidence is None:
        raise ExportError("the run produced no evidence to export")
    if item.kind == "report":
        return json.dumps(report.as_dict(), sort_keys=True).encode()
    if item.kind == "facts":
        return json.dumps(dict(facts), sort_keys=True).encode()
    if item.kind == "linkage":
        return json.dumps(
            _linkage(spec, report, facts, execution_sha, approval_commit), sort_keys=True
        ).encode()
    if item.kind == "clock":
        if not clock_relations:
            raise ExportError("no clock relations were recorded")
        # D72 (D71-05): the clock relation the trusted collector OBSERVED
        # (the replay validates it); the caller's declaration is kept beside it
        observed = [
            o.payload
            for o in (evidence.observations if evidence is not None else ())
            if o.kind == "lifecycle" and o.payload.get("phase") == "run"
        ]
        if len(observed) != 1:
            raise ExportError("the run's clock relation was not observed once")
        doc = {**dict(clock_relations), "observed": dict(observed[0])}
        return json.dumps(doc, sort_keys=True).encode()
    if item.kind == "p1_snapshot":
        snaps: tuple[Any, ...] = evidence.p1_snapshots if evidence is not None else ()
        if not snaps:  # e.g. a halted run: explicitly empty, the replay says it is missing
            return b""
        if len(snaps) != 1:
            raise ExportError("the run has more than one snapshot of P1's journal")
        from support.e6_p1_journal import dump  # text: the export never holds a binary file

        text = dump(snaps[0].path)
        if len(text) > limit:
            raise ExportError("the snapshot of P1's journal is larger than its bound")
        return text
    if item.kind == "runspec":
        return json.dumps(_plain(spec.source), sort_keys=True).encode()
    if item.kind == "observations":
        return json.dumps([_observation_doc(o) for o in evidence.observations]).encode()
    if item.kind == "executions":
        return json.dumps([_execution_doc(x) for x in evidence.executions]).encode()
    if item.kind == "independents":
        return json.dumps(
            [
                {
                    "run_id": ix.run_id,
                    "instance_id": ix.instance_id,
                    "case_id": ix.case_id,
                    "evidence": _encode(ix.evidence),
                }
                for ix in evidence.independents
            ]
        ).encode()
    if item.kind in ("trace", "trace_meta"):
        window_id = PurePosixPath(item.name).stem
        if window_id not in traces:
            raise ExportError("the run collected no such window")
        raw, request = traces[window_id]
        if item.kind == "trace":
            return str(raw.text).encode()
        return json.dumps(_trace_meta(raw, request), sort_keys=True).encode()
    return read_source(sources[item.kind], limit)


def _envelope(
    status: str, problems: list[str], manifest: Mapping[str, Any] | None, approval: str
) -> bytes:
    doc = {
        "status": status,
        "problems": problems,
        "manifest": manifest,
        "approval_commit": approval,
    }
    return json.dumps(doc, sort_keys=True).encode()


def _predicted_manifest(
    spec: RunSpec, blobs: Mapping[str, bytes], execution_sha: str
) -> dict[str, Any]:
    """The manifest the written files will have (same form as
    ``build_manifest``), computed BEFORE anything is written."""
    doc: dict[str, Any] = {
        "v": MANIFEST_VERSION,
        "run_id": spec.run_id,
        "spec_digest": spec.digest,
        "execution_sha": execution_sha,
        "collection_id": spec.evidence["collection_id"],
        "files": sorted(
            (
                {"path": n, "size": len(d), "sha256": hashlib.sha256(d).hexdigest()}
                for n, d in blobs.items()
            ),
            key=lambda e: str(e["path"]),
        ),
    }
    doc["manifest_sha256"] = hashlib.sha256(canonical(doc)).hexdigest()
    return doc


# the envelope written when nothing else fits: its size is fixed and small
_MINIMAL = _envelope("incomplete", ["the export did not fit its byte budget"], None, "")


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
    """D70 (D69-09): EVERY byte the export writes counts -- the artifacts,
    the manifest inside the envelope and the envelope itself; a temporary
    file is renamed into place, so the peak use is the final size. The
    whole export is prepared and its envelope predicted BEFORE anything is
    written; when it cannot fit, nothing but a fixed minimal 'incomplete'
    envelope is written (and not even that when the budget is below it)."""
    problems: list[str] = []
    sources = sources_of(record_path)
    traces = _raw_traces(report)
    blobs: dict[str, bytes] = {}
    for item in items:
        try:
            data = _blob(
                item, spec, report, facts, execution_sha, approval_commit,
                clock_relations, traces, sources, item.max_bytes,
            )  # fmt: skip
            if len(data) > item.max_bytes:
                raise ExportError("larger than its bound")
            blobs[item.name] = data
        except (OSError, ExportError) as exc:
            problems.append(f"{item.name}: {exc}"[:200])
    manifest = _predicted_manifest(spec, blobs, execution_sha) if blobs else None
    status = "complete" if not problems and manifest is not None else "incomplete"
    envelope = _envelope(status, problems, manifest, approval_commit)
    planned = sum(len(d) for d in blobs.values()) + len(envelope)
    if planned > total_max_bytes:
        problems.append(
            f"over the export's total bound: it needs {planned} bytes, "
            f"its budget is {total_max_bytes}"
        )
        if len(_MINIMAL) <= total_max_bytes:
            write_new(root, EXPORT, _MINIMAL)
            return ExportResult("incomplete", directory, tuple(problems), None, len(_MINIMAL))
        return ExportResult("incomplete", directory, tuple(problems), None, 0)
    written = 0
    for name, data in blobs.items():
        try:
            write_new(root, name, data)
            written += len(data)
        except (OSError, ExportError) as exc:
            problems.append(f"{name}: {exc}"[:200])
    try:
        built = build_manifest(
            directory,
            list(blobs),
            run_id=spec.run_id,
            spec_digest=spec.digest,
            execution_sha=execution_sha,
            collection_id=spec.evidence["collection_id"],
        )
        if built != manifest:
            problems.append("the written files are not the prepared ones")
        manifest = built
    except ExportError as exc:
        problems.append(f"manifest: {exc}")
        manifest = None
    status = "complete" if not problems and manifest is not None else "incomplete"
    final = _envelope(status, problems, manifest, approval_commit)
    if written + len(final) > total_max_bytes:  # only when a write failed after planning
        final = _MINIMAL
        status = "incomplete"
    try:
        write_new(root, EXPORT, final)
        written += len(final)
    except (OSError, ExportError) as exc:
        problems.append(f"{EXPORT}: {exc}"[:200])
        status = "incomplete"
    return ExportResult(status, directory, tuple(problems), manifest, written)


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


@dataclass(frozen=True)
class ComputedExport:
    """D124 (W-C3b, W62 4.2, T17-F7): the export digest the AUTHORITY
    computed from the bytes it read (``digest``), and what the writer's
    manifest names as its digest (``claimed``: recorded, never used)."""

    digest: str
    claimed: object
    files: int
    size: int


_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def _read_tree(
    fd: int, prefix: PurePosixPath, out: dict[str, bytes], left: list[int], depth: int
) -> None:
    """Every file under the directory ``fd``, read once through descriptors
    (each name opened relative to its directory, never through a link, a
    special file never read), within the bounds ``left`` = [files, bytes]."""
    if depth > 8:
        raise ExportError(f"{prefix}: the export is nested too deeply")
    for name in sorted(os.listdir(fd)):
        rel = prefix / name
        try:
            child = os.open(name, _FILE_FLAGS, dir_fd=fd)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise ExportError(f"{rel}: a link") from exc
            raise ExportError(f"{rel}: cannot be opened: {type(exc).__name__}") from exc
        try:
            before = os.fstat(child)
            if stat.S_ISDIR(before.st_mode):
                _read_tree(child, rel, out, left, depth + 1)
                continue
            if not stat.S_ISREG(before.st_mode):
                raise ExportError(f"{rel}: not a regular file")
            if before.st_nlink != 1:
                raise ExportError(f"{rel}: multiply linked")
            left[0] -= 1
            if left[0] < 0:
                raise ExportError("the export holds more files than its bound")
            chunks: list[bytes] = []
            size = 0
            while chunk := os.read(child, 1 << 20):
                size += len(chunk)
                if size > left[1]:
                    raise ExportError("the export is larger than its bound")
                chunks.append(chunk)
            left[1] -= size
            if not _same(before, os.fstat(child)) or size != before.st_size:
                raise ExportError(f"{rel}: changed while it was read")
            out[rel.as_posix()] = b"".join(chunks)
        finally:
            os.close(child)


def compute_export_digest(
    directory: Path, *, max_bytes: int = 256 << 20, max_files: int = 256
) -> ComputedExport:
    """D124 (W-C3b, W62 4.2, T17-F7): the export digest computed by the
    AUTHORITY itself. The export directory is opened component by component
    without following links and every file under it is read ONCE through
    descriptors, bounded (``max_files``, ``max_bytes`` in all); the envelope's
    manifest must list exactly the files read, each with the size and SHA-256
    of the bytes read (the rules of ``build_manifest``), and the digest is
    computed over that manifest (``sha256(canonical(manifest without
    manifest_sha256))``). The digest the writer names in the manifest is
    returned apart (``claimed``) and never used. Raises ``ExportError``."""
    read: dict[str, bytes] = {}
    with _dir_fd(directory) as root:
        _read_tree(root, PurePosixPath(), read, [max_files, max_bytes], 0)
    envelope_bytes = read.pop(EXPORT, None)
    if envelope_bytes is None:
        raise ExportError("the export holds no envelope")
    try:
        envelope = json.loads(envelope_bytes)
    except ValueError as exc:
        raise ExportError("the export envelope is not JSON") from exc
    manifest = envelope.get("manifest") if isinstance(envelope, dict) else None
    if not isinstance(manifest, dict):
        raise ExportError("the export envelope holds no manifest")
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    if body.get("v") != MANIFEST_VERSION:
        raise ExportError("the manifest is of another version")
    files = [
        {"path": n, "size": len(d), "sha256": hashlib.sha256(d).hexdigest()}
        for n, d in sorted(read.items())
    ]
    if body.get("files") != files:
        raise ExportError("the manifest does not list exactly the bytes the export holds")
    digest = hashlib.sha256(canonical(body)).hexdigest()
    total = len(envelope_bytes) + sum(len(d) for d in read.values())
    return ComputedExport(digest, manifest.get("manifest_sha256"), len(files), total)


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
