"""D70 (D69-08): an INDEPENDENT local replay of an exported E-6 run.

The replay never reads the run's verdict to decide: it rebuilds the
approved RunSpec (refused unless its digest is the one the authority
approved), the main and diagnostic records (copied out of the export under
their product names), the trusted observation stream, every case
execution with its probes, kills, P1 outcomes and re-derived trace windows,
the receipt-independent executions and the qualification facts -- and runs
``accept_e6`` again with the trust source the AUTHORITY hands over (never
one from the export). The report's own acceptance is only compared.

Integrity, completeness and authenticity (``assess_export``) are checked
first and kept apart from the replayed correctness: a tampered, incomplete
or unauthenticated export is not replayed.

DIAG-01 relocation (D71-07/W13; D85-C, DR-2): the export never carries a
diagnostic source's path or key; ``_decode`` binds it to the record the
replay reconstructed and the authority's key. Its evidence identity is
path-free (record, collection, run, approved inventory) and acceptance
verifies its authenticated content, so a replay at another path keeps the
verdict, while changed content, a substituted identity or collection, or
another key does not. (The earlier "known local gap" -- an identity that
covered the original path -- was corrected by D71-07.)
"""

from __future__ import annotations

import copy
import dataclasses
import json
import os
import shutil
import stat
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from agent_core_supervisor.diagnostic import RequiredObservation
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_independent as ind
from support import e6_lifecycle as lifecycle
from support.e6_adapters import RawTrace
from support.e6_artifacts import (
    CLOCKS,
    EXECUTIONS,
    FACTS,
    INDEPENDENTS,
    LINKAGE,
    OBSERVATIONS,
    P1_SNAPSHOT,
    REPORT,
    RUNSPEC,
    ExportAssessment,
    assess_export,
    read_source,
)
from support.e6_export import ExportError
from support.e6_observations import CollectorTrust, Observation, verify_stream
from support.e6_p1_journal import P1EvidenceError, from_dump
from support.e6_tracefs import formats_of, parse_raw
from support.e6_trust import preflight_fingerprint

_TYPES: dict[str, Any] = {
    "Probe": cases.Probe,
    "KillObservation": cases.KillObservation,
    "P1Outcome": cases.P1Outcome,
    "InboxFacts": cases.InboxFacts,
    "CpuEvidence": ind.CpuEvidence,
    "CpuTrial": ind.CpuTrial,
    "CpuCounters": ind.CpuCounters,
    "RequiredObservation": RequiredObservation,
    "Identity": e6.Identity,
}
_RECORD = {
    "record/deadline-supervisor.log": "deadline-supervisor.log",
    "record/deadline-supervisor.head": "deadline-supervisor.log.head",
    "record/diagnostic.log": "deadline-supervisor.log.diag",
    "record/diagnostic.head": "deadline-supervisor.log.diag.head",
}


class ReplayError(Exception):
    """An export that cannot be replayed."""


@dataclass(frozen=True)
class Replay:
    assessment: ExportAssessment
    verdict: e6.Verdict | None  # the REPLAYED acceptance (None: not replayed)
    reported: str | None  # the report's own acceptance result (compared only)
    problems: tuple[str, ...]
    # D74 (D73-05): the evidence the replay RECONSTRUCTED (None: not replayed)
    evidence: Any = None


def _decode(value: Any, record_path: Path, key: bytes) -> Any:
    if isinstance(value, list):
        return [_decode(v, record_path, key) for v in value]
    if not isinstance(value, dict):
        return value
    if "__seq__" in value:
        return tuple(_decode(v, record_path, key) for v in value["__seq__"])
    if "__set__" in value:
        return frozenset(_freeze(_decode(v, record_path, key)) for v in value["__set__"])
    if "__map__" in value:
        return {_freeze(_decode(k, record_path, key)): _decode(v, record_path, key)
                for k, v in value["__map__"]}  # fmt: skip
    if "__path__" in value:
        return Path(value["__path__"])
    kind = value.get("__type__")
    if kind == "DiagnosticSource":
        return cases.DiagnosticSource(
            record_path,
            key,
            value["record_id"],
            value["scope"],
            value["run_id"],
            tuple(_decode(r, record_path, key) for r in value["required"]),
            bool(value["approved_empty"]),
            str(value["collection_id"]),  # D125b-1 2
        )
    if kind in _TYPES:
        return _TYPES[kind](
            **{k: _decode(v, record_path, key) for k, v in value.items() if k != "__type__"}
        )
    raise ReplayError(f"an unknown exported value: {sorted(value)[:3]}")


def _private_copy(target: Path, data: bytes) -> None:
    """A new owner-only file (the record's own permission check)."""
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view) :]
    finally:
        os.close(fd)


def _check_workdir(work: Path) -> None:
    """D76 (D75C-02): the caller's work directory -- a real, empty,
    owner-only directory (never a link) the replay alone writes into."""
    try:
        st = os.lstat(work)
    except OSError as exc:
        raise ReplayError(f"the work directory is not available: {exc}") from exc
    if not stat.S_ISDIR(st.st_mode) or st.st_mode & 0o077:
        raise ReplayError("the work directory is not an owner-only directory")
    if any(work.iterdir()):
        raise ReplayError("the work directory is not empty")


def _freeze(value: Any) -> Any:
    return tuple(value) if isinstance(value, list) else value


def _json(directory: Path, name: str, limit: int = 8 << 20) -> Any:
    try:
        return json.loads(read_source(directory / name, limit))
    except (OSError, ValueError, ExportError) as exc:
        raise ReplayError(f"{name}: {exc}") from exc


def _window(directory: Path, window_id: str, formats: Mapping[str, str]) -> cases.TraceWindow:
    meta = _json(directory, f"trace/{window_id}.json")
    text = read_source(directory / f"trace/{window_id}.txt", 64 << 20).decode()
    raw = RawTrace(
        text,
        {int(k): v for k, v in meta["stats"].items()},
        meta["online_before"],
        meta["online_after"],
        (int(meta["window"][0]), int(meta["window"][1])),
    )
    collector, _ = parse_raw(
        raw,
        expected_cpus=frozenset(meta["expected_cpus"]),
        max_events=int(meta["max_events"]),
        signal_results={int(k): v for k, v in meta["signal_results"].items()},
        formats=formats,
    )
    return cases.TraceWindow(
        window_id,
        meta["run_id"],
        meta["receipt"],
        meta["boot_id"],
        int(meta["cgroup_id"] or 0),
        collector,
        frozenset(tuple(m) for m in meta["members_at_start"]),
        {k: e6.Identity(*v) for k, v in meta["known_at_start"].items()},
        {k: e6.Identity(*v) for k, v in meta["known_at_end"].items()},
        supervisor_members=frozenset(tuple(m) for m in meta["supervisor_members"]),
    )


def _snapshots(directory: Path, work: Path, observations: Any) -> tuple[Any, ...]:
    """D72 (D71-06): the exported snapshot of P1's journal, copied privately;
    its identity is its bytes and the tenant the final readings name."""
    source = directory / P1_SNAPSHOT
    if not source.exists():
        return ()
    text = read_source(source, 64 << 20)
    if not text:  # exported explicitly empty: no snapshot was taken
        return ()
    tenants = {
        o.payload.get("tenant_id")
        for o in observations
        if o.kind == "p1_outcome" and o.payload.get("final") is True
    }
    if len(tenants) != 1:
        raise ReplayError("the final readings do not name one tenant")
    return (from_dump(text, work / "p1-journal-final.db", str(next(iter(tenants)))),)


def _lifecycle(spec: Any, observations: Any, trust: CollectorTrust, clocks: Any) -> e6.Verdict:
    """The lifecycle verdict from AUTHENTICATED observations only, with the
    exported clock file required to be the observed relation."""
    stream = verify_stream(observations, trust, cases.binding_of(spec), 1 << 62)
    if stream.contrary:
        return e6.Verdict(e6.FAIL, ("the lifecycle evidence is not authentic", *stream.contrary))
    if stream.missing:
        return e6.Verdict(e6.UNCONFIRMED, stream.missing)
    run = [o for o in stream.valid if o.kind == "lifecycle" and o.payload.get("phase") == "run"]
    observed = clocks.get("observed") if isinstance(clocks, Mapping) else None
    if len(run) == 1 and observed != dict(run[0].payload):
        return e6.Verdict(e6.FAIL, ("the exported clock relation is not the observed one",))
    return lifecycle.lifecycle_verdict(spec, stream.valid)


class _RefusedError(Exception):
    """The export is not replayed: ``replay`` is the answer to give."""

    def __init__(self, replay: Replay) -> None:
        super().__init__(replay.problems[0] if replay.problems else "not replayed")
        self.replay = replay


def _checked(
    directory: Path,
    *,
    approved_spec_digest: str,
    execution_sha: str,
    approval_commit: str,
    expected_digest: str | None,
    preflight_ledger: Mapping[str, Any] | None,
) -> tuple[Any, ExportAssessment, dict[str, Any]]:
    """The approved spec, the export's assessment and the authority's
    preflight record, or ``_RefusedError`` (see ``replay_export``)."""
    try:
        runspec = _json(directory, RUNSPEC)
        spec = e6.load_run_spec(
            runspec, execution_sha=execution_sha, approved=frozenset({approved_spec_digest})
        )
    except (ReplayError, e6.BoundsError, TypeError, KeyError) as exc:
        a = ExportAssessment(False, False, False, None, (f"the approved spec: {exc}",))
        refused = Replay(a, None, None, (f"not replayed: the approved spec ({exc})",))
        raise _RefusedError(refused) from exc
    assessment = assess_export(
        spec,
        directory,
        execution_sha=execution_sha,
        approval_commit=approval_commit,
        expected_digest=expected_digest,
    )
    if not (assessment.integrity and assessment.completeness and assessment.authenticity):
        raise _RefusedError(Replay(
            assessment, None, assessment.execution_verdict,
            ("not replayed: the export is not intact, complete and authentic",),
        ))  # fmt: skip
    given_ledger: object = {} if preflight_ledger is None else preflight_ledger
    if not isinstance(given_ledger, Mapping):
        raise _RefusedError(Replay(
            assessment, None, assessment.execution_verdict,
            ("not replayed: the out-of-VM preflight record is not a mapping",),
        ))  # fmt: skip
    ledger = copy.deepcopy(dict(given_ledger))
    try:
        linkage = _json(directory, LINKAGE)
        named = linkage.get("preflight_ledger_sha256") if isinstance(linkage, Mapping) else None
        given = preflight_fingerprint(ledger)
    except (ReplayError, TypeError, ValueError) as exc:
        raise _RefusedError(
            Replay(assessment, None, assessment.execution_verdict, (f"not replayed: {exc}",))
        ) from exc
    if named != given:
        raise _RefusedError(Replay(
            assessment, None, assessment.execution_verdict,
            ("not replayed: the out-of-VM preflight record is not the one the run named",),
        ))  # fmt: skip
    return spec, assessment, ledger


def _evidence(
    directory: Path,
    record_path: Path,
    key: bytes,
    ledger: dict[str, Any],
    snapshot_dir: Path,
) -> tuple[cases.RunEvidence, Any]:
    """The run's evidence reconstructed from the export (its diagnostic
    sources bound to ``record_path`` and ``key``, P1's snapshot rebuilt in
    ``snapshot_dir``) and the exported clock relation."""
    observations = tuple(
        Observation(**{**d, "payload": MappingProxyType(d["payload"])})
        for d in _json(directory, OBSERVATIONS)
    )
    facts = _json(directory, FACTS)
    formats = formats_of(facts)
    windows: dict[str, cases.TraceWindow] = {}
    executions: list[cases.CaseExecution] = []
    for d in _json(directory, EXECUTIONS):
        own = tuple(windows.setdefault(w, _window(directory, w, formats)) for w in d["windows"])
        executions.append(
            cases.CaseExecution(
                d["run_id"],
                d["case_id"],
                d["receipt"],
                d["state"],
                probes=_decode(d["probes"], record_path, key),
                kills=_decode(d["kills"], record_path, key),
                diagnostic=_decode(d["diagnostic"], record_path, key),
                traces=own,
                p1=_decode(d["p1"], record_path, key),
                unit_results=_decode(d["unit_results"], record_path, key),
                instance_id=d["instance_id"],
            )
        )
    independents = tuple(
        ind.IndependentExecution(
            d["run_id"],
            d["instance_id"],
            d["case_id"],
            _decode(d["evidence"], record_path, key),
        )
        for d in _json(directory, INDEPENDENTS)
    )
    clocks = _json(directory, CLOCKS)
    snapshots = _snapshots(directory, snapshot_dir, observations)
    evidence = cases.RunEvidence(
        record_path,
        key,
        facts,
        tuple(executions),
        tuple(windows.values()),
        independents=independents,
        observations=observations,
        p1_snapshots=snapshots,
        preflight_ledger=ledger,
    )
    return evidence, clocks


# D125b-1 1: the decoder's evidence names no file (the material file holds
# no path; the use never opens one)
_NO_FILE = Path("/nonexistent/e6-decode")


def decode_export(
    directory: Path,
    *,
    approved_spec_digest: str,
    execution_sha: str,
    approval_commit: str,
    expected_digest: str | None,
    key: bytes,
    trust: CollectorTrust,
    preflight_ledger: Mapping[str, Any] | None = None,
) -> cases.RunEvidence:
    """D125b-1 1: the FIXED export decoder the authority writes the run's
    values with (``run-evidence.json``). It checks the export exactly as
    ``replay_export`` does (the approved spec, integrity, completeness,
    authenticity and the preflight record's fingerprint) and decodes the
    same files the same way, but judges nothing, copies no record and
    leaves no file: its path fields name no file and P1's snapshot is
    rebuilt (for its digest) in a private place removed before it returns.
    ``ReplayError`` when the export is not replayable. ``trust`` is taken
    for the same call shape as the replay (the decoder authenticates the
    export through ``assess_export``, not the stream)."""
    del trust  # the same keywords as replay_export; the stream is not judged here
    try:
        _, _, ledger = _checked(
            directory, approved_spec_digest=approved_spec_digest, execution_sha=execution_sha,
            approval_commit=approval_commit, expected_digest=expected_digest,
            preflight_ledger=preflight_ledger,
        )  # fmt: skip
    except _RefusedError as exc:
        raise ReplayError(str(exc)) from exc
    with tempfile.TemporaryDirectory(prefix="e6-decode-") as scratch:
        try:
            evidence, _ = _evidence(directory, _NO_FILE / "record", key, ledger, Path(scratch))
        except (ExportError, P1EvidenceError, KeyError, TypeError, ValueError) as exc:
            raise ReplayError(f"the export cannot be decoded: {exc}") from exc
    return dataclasses.replace(
        evidence,
        p1_snapshots=tuple(
            dataclasses.replace(snap, path=_NO_FILE / "p1") for snap in evidence.p1_snapshots
        ),
    )


def replay_export(
    directory: Path,
    *,
    approved_spec_digest: str,
    execution_sha: str,
    approval_commit: str,
    expected_digest: str | None,
    key: bytes,
    trust: CollectorTrust,
    workdir: Path | None = None,
    preflight_ledger: Mapping[str, Any] | None = None,
) -> Replay:
    """Replay ``directory`` (see the module). ``approved_spec_digest``,
    ``expected_digest``, ``key`` and ``trust`` come from the AUTHORITY.

    D76 (D75C-02): the replay's private copies of the records and of P1's
    snapshot are what its evidence points at. With ``workdir`` (an empty,
    owner-only directory the CALLER owns and later removes) they are kept
    there and the evidence is returned; without one they are removed when
    the replay ends, and NO evidence is returned -- never a reference to
    deleted files.

    D121 (W62 D-13): ``preflight_ledger`` is the out-of-VM operator's record
    (W53), handed in by the AUTHORITY from its own store, never read from
    the export; the export carries only its fingerprint (``linkage.json``),
    and a record whose fingerprint is not that one is not replayed. None
    given: an empty record (PF-10 and PF-11 UNCONFIRMED). D121 (D117 9
    judgment 2): the trace windows are read with the print formats the
    exported PF-01 saved (``formats_of``), as the collection read them."""
    problems: list[str] = []
    try:
        spec, assessment, ledger = _checked(
            directory, approved_spec_digest=approved_spec_digest, execution_sha=execution_sha,
            approval_commit=approval_commit, expected_digest=expected_digest,
            preflight_ledger=preflight_ledger,
        )  # fmt: skip
    except _RefusedError as refused:
        return refused.replay
    owned = workdir is None
    if workdir is not None:
        _check_workdir(workdir)
    work = Path(tempfile.mkdtemp(prefix="e6-replay-")) if workdir is None else workdir
    try:
        for exported, local in _RECORD.items():
            _private_copy(work / local, read_source(directory / exported, 256 << 20))
        record_path = work / "deadline-supervisor.log"
        evidence, clocks = _evidence(directory, record_path, key, ledger, work)
        case_verdict = cases.accept_e6(spec, evidence, trust=trust)
        # D72 (D71-05): the WHOLE-RUN verdict from the original evidence --
        # the authenticated lifecycle observations, the approved bounds and
        # the validated clock relation -- never from the submitted report
        verdict = lifecycle.whole_run_verdict(
            case_verdict, _lifecycle(spec, evidence.observations, trust, clocks)
        )
    except (ReplayError, ExportError, P1EvidenceError, KeyError, TypeError, ValueError) as exc:
        return Replay(assessment, None, assessment.execution_verdict, (f"not replayed: {exc}",))
    finally:
        if owned:
            shutil.rmtree(work)  # the replay's private copy of the records
    # its files are gone when the replay owned them: nothing may point at them
    kept: cases.RunEvidence | None = None if owned else evidence
    reported: str | None = None
    try:
        report = _json(directory, REPORT)
        acceptance = report.get("acceptance") if isinstance(report, Mapping) else None
        reported = acceptance.get("result") if isinstance(acceptance, Mapping) else None
    except ReplayError as exc:
        problems.append(str(exc))
    if reported != verdict.result:
        problems.append(f"the report says {reported}, the replay {verdict.result}")
    return Replay(assessment, verdict, reported, tuple(problems), kept)
