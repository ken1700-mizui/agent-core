"""W11 (provisional): the evidence export of a (synthetic) E-6 run.

Connects the export manifest (``e6_export``, W5) to the coordinator's
report (``e6_coordinator``, W10):

- ``inventory``: the APPROVED artifacts, derived from the spec -- the main
  record and its head, the diagnostic record and its head (when the spec
  requires a diagnostic inventory), one raw trace file per required trace
  window, the qualification facts and the run report;
- ``export_run``: copies each artifact (regular files only, never through a
  link, bounded per file and in total) into a NEW directory, writes the
  report and facts, builds the manifest bound to the run, the spec digest,
  the execution code E, the approval commit V and the collection;
- ``verify_export``: the manifest's digests, every approved artifact
  present, nothing unexpected, and the run, collection and approval
  linkage of the report.

Any missing, refused or oversized artifact makes the export INCOMPLETE: it
is never reported as complete, and nothing is uploaded anywhere. Keys and
secret-bearing files are refused by ``e6_export``.
"""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_core_supervisor.diagnostic import diag_head_path, diag_path
from agent_core_supervisor.record import head_path
from support.e6_coordinator import RunReport
from support.e6_evidence import RunSpec
from support.e6_export import ExportError, build_manifest, verify_manifest

REPORT = "report.json"
FACTS = "facts.json"
EXPORT = "export.json"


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


def inventory(spec: RunSpec, *, max_bytes: int = 16 << 20) -> tuple[Artifact, ...]:
    items = [
        Artifact("record/deadline-supervisor.log", "main_record", max_bytes),
        Artifact("record/deadline-supervisor.head", "main_head", 64 << 10),
        Artifact(FACTS, "facts", 1 << 20),
        Artifact(REPORT, "report", 1 << 20),
    ]
    if spec.diag_required:
        items += [
            Artifact("record/diagnostic.log", "diagnostic", max_bytes),
            Artifact("record/diagnostic.head", "diagnostic_head", 64 << 10),
        ]
    items += [Artifact(f"trace/{w}.txt", "trace", max_bytes) for w in sorted(spec.traces_required)]
    return tuple(items)


def sources_of(record_path: Path) -> dict[str, Path]:
    """Where each record artifact is on the host (the trace files come from
    the report)."""
    return {
        "main_record": record_path,
        "main_head": head_path(record_path),
        "diagnostic": diag_path(record_path),
        "diagnostic_head": diag_head_path(record_path),
    }


def _copy(source: Path, target: Path, limit: int) -> int:
    """A regular file, never through a link, into a NEW file; its size."""
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ExportError(f"{source.name}: not a regular file")
        if info.st_size > limit:
            raise ExportError(f"{source.name}: larger than its bound")
        data = b""
        while chunk := os.read(fd, 1 << 20):
            data += chunk
            if len(data) > limit:
                raise ExportError(f"{source.name}: larger than its bound")
    finally:
        os.close(fd)
    _write_new(target, data)
    return len(data)


def _write_new(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    out = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(out, data)
    finally:
        os.close(out)


def _raw_traces(report: RunReport) -> dict[str, str]:
    found: dict[str, str] = {}
    for o in report.outcomes:
        if o.collection is not None:
            for window_id, raw in o.collection.raw_traces.items():
                found[window_id] = raw.text
    return found


def export_run(
    spec: RunSpec,
    report: RunReport,
    *,
    record_path: Path,
    facts: Mapping[str, Any],
    directory: Path,
    execution_sha: str,
    approval_commit: str,
    total_max_bytes: int = 64 << 20,
) -> ExportResult:
    """Export a finished run into ``directory`` (which must not exist)."""
    problems: list[str] = []
    try:
        directory.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        return ExportResult("incomplete", directory, ("the export directory already exists",))
    sources = sources_of(record_path)
    traces = _raw_traces(report)
    total = 0
    exported: list[str] = []
    for item in inventory(spec):
        target = directory / item.name
        try:
            if item.kind == "report":
                data = json.dumps(report.as_dict(), sort_keys=True).encode()
            elif item.kind == "facts":
                data = json.dumps(dict(facts), sort_keys=True).encode()
            elif item.kind == "trace":
                window_id = item.name.removeprefix("trace/").removesuffix(".txt")
                if window_id not in traces:
                    raise ExportError(f"{item.name}: the run collected no such window")
                data = traces[window_id].encode()
            else:
                total += _copy(sources[item.kind], target, item.max_bytes)
                exported.append(item.name)
                continue
            if len(data) > item.max_bytes:
                raise ExportError(f"{item.name}: larger than its bound")
            _write_new(target, data)
            total += len(data)
            exported.append(item.name)
        except (OSError, ExportError) as exc:
            problems.append(f"{item.name}: {exc}"[:200])
    if total > total_max_bytes:
        problems.append("the export is larger than its total bound")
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
    if manifest is not None:
        envelope = {"manifest": manifest, "approval_commit": approval_commit}
        _write_new(directory / EXPORT, json.dumps(envelope, sort_keys=True).encode())
    status = "complete" if not problems and manifest is not None else "incomplete"
    return ExportResult(status, directory, tuple(problems), manifest)


def verify_export(
    spec: RunSpec, directory: Path, *, execution_sha: str, approval_commit: str
) -> list[str]:
    """Every problem of an export against the approved inventory (empty: it
    is complete and linked)."""
    try:
        envelope = json.loads((directory / EXPORT).read_text())
    except (OSError, ValueError):
        return ["no readable export envelope"]
    manifest = envelope.get("manifest") if isinstance(envelope, dict) else None
    if not isinstance(manifest, dict):
        return ["the envelope holds no manifest"]
    problems: list[str] = []
    if envelope.get("approval_commit") != approval_commit:
        problems.append("the export names another approval commit")
    for key, expected in (
        ("run_id", spec.run_id),
        ("spec_digest", spec.digest),
        ("execution_sha", execution_sha),
        ("collection_id", spec.evidence["collection_id"]),
    ):
        if manifest.get(key) != expected:
            problems.append(f"the manifest's {key} is not the run's")
    problems.extend(verify_manifest(directory, manifest, exact=False))
    listed = {str(e.get("path")) for e in manifest.get("files", []) if isinstance(e, dict)}
    present = {
        p.relative_to(directory).as_posix()
        for p in directory.rglob("*")
        if (p.is_file() or p.is_symlink()) and p.relative_to(directory).as_posix() != EXPORT
    }
    problems.extend(f"a file outside the manifest: {n}" for n in sorted(present - listed))
    approved = {a.name for a in inventory(spec)}
    problems.extend(f"missing artifact {n}" for n in sorted(approved - listed))
    problems.extend(f"unexpected artifact {n}" for n in sorted(listed - approved))
    try:
        report = json.loads((directory / REPORT).read_text())
        if report.get("run_id") != spec.run_id or report.get("spec_digest") != spec.digest:
            problems.append("the report is of another run or spec")
    except (OSError, ValueError):
        problems.append("the report is unreadable")
    return problems
