"""D123 (W-C3a, W62 D-1): a formal acceptance world over the TRUSTED LAUNCHER.

Since W-C3 the formal acceptance uses the retained evidence only through the
C6 pipeline, which takes a ``LauncherAnchor`` and the launch it admitted; a
synthetic ``OwnerAnchor`` ends at ``E6_NO_TRUSTED_LAUNCHER`` before the use
(W62 D-1). The formal tests therefore run over this world:

- a key store, an owner authority and a ``TrustedLauncher`` (not deployed:
  the harness UID is not a real account, so nothing ever qualifies);
- a permit and one launch (its own collector key and session); the run's
  trusted observations are signed again with THAT collector (the launch's
  collector is the granted one);
- the P1 journal of the launch in the launcher's layout of the P1 homes, and
  its head confirmed by the authority (``confirm_journal_head``; W62 D-2: a
  formal run has a P1 journal);
- the export (the DS record, its head, the diagnostic and its head, and the
  envelope with their manifest) and the export digest retained once for the
  launch (D124, W-C3b: computed by the authority from the directory);
- a STAND-IN for the independent replay (it lives on B): it copies the record
  files into the authority's directory, keeps the journal image the launcher
  computed the confirmed head on (on B, keeping that image is W-C3b, W62 3.3
  problem 1), and returns the evidence bound to its copies.

``verify()`` is the authority's bundle; ``formal(bundle)`` the formal
acceptance with the launcher's anchor and the launch's collector. A clean run
ends at ``synthetic provenance never qualifies`` (the permit's provenance).
Synthetic only: temporary directories, the real supervisor over fakes.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import sqlite3
import sys
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.sqlite_journal import SqliteJournal
from agent_core.adapters.system import OsRandomSource, SystemClock
from agent_core.types.ids import RunId
from support import builders as b
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_launcher as lm
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_export import build_manifest
from support.e6_identity import TrustAnchor
from support.e6_observations import chain_next, chain_start, resign
from support.fakes import append_next

RECORD = "deadline-supervisor.log"
RECORD_FILES = (RECORD, RECORD + ".head", RECORD + ".diag", RECORD + ".diag.head")
JOURNAL = "p1-journal.db"
OWNER_KEY = bytes(range(32))  # synthetic owner key (W50 K-2)
NOW = 1_000_000_000_000
HOUR = 3600 * 10**9
V_SHA = "f" * 40
HARNESS = 65534 if os.geteuid() != 65534 else 65533  # never our own UID
SYNTHETIC = ("synthetic provenance never qualifies",)
REPLAY = "d123_stub_replay"


class _Identity:
    def __call__(self, anchor: TrustAnchor) -> None:
        return None


def _write(path: Path, data: bytes, mode: int) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    os.chmod(path, mode)


def producer_journal(where: Path, events: int = 3) -> tuple[Path, str]:
    """A synthetic P1 journal (``events`` events of one tenant), closed."""
    where.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = where / "journal.db"
    journal = SqliteJournal.open(path, clock=SystemClock(), random=OsRandomSource())
    try:
        run = b.new_id(RunId)
        for n in range(events):
            append_next(
                journal, b.event_draft(owner_epoch=journal.owner_epoch, run_id=run if n else None)
            )
    finally:
        journal.close()
    return path, str(b.TENANT)


def _relocate(evidence: cases.RunEvidence, record: Path, journal: Path) -> cases.RunEvidence:
    """The evidence bound to the authority's copies (as the real replay
    binds it): the record, every diagnostic source that is the run's record,
    and the P1 snapshots (their identity is the digest and the tenant)."""
    own = os.path.abspath(evidence.record_path)

    def source(value: Any) -> Any:
        if (
            isinstance(value, cases.DiagnosticSource)
            and os.path.abspath(str(value.record_path)) == own
        ):
            return dataclasses.replace(value, record_path=record)
        return value

    return dataclasses.replace(
        evidence,
        record_path=record,
        executions=tuple(
            dataclasses.replace(x, diagnostic=source(x.diagnostic)) for x in evidence.executions
        ),
        independents=tuple(
            dataclasses.replace(ix, evidence=source(ix.evidence))
            if isinstance(getattr(ix, "evidence", None), cases.DiagnosticSource)
            else ix
            for ix in evidence.independents
        ),
        p1_snapshots=tuple(dataclasses.replace(s, path=journal) for s in evidence.p1_snapshots),
    )


def _resigned(evidence: cases.RunEvidence, collector: Any) -> cases.RunEvidence:
    """The run's trusted observations, as the launch's collector signs them:
    each row signed again with the launch's collector and session, and the
    seal's session and running digest (``chain``) recomputed over the rows
    signed again (as the launch's collector would have sealed them)."""
    out: list[Any] = []
    chain = chain_start(collector.session_id)
    for o in evidence.observations:
        changes: dict[str, Any] = {
            "collector_id": collector.collector_id, "session_id": collector.session_id,
        }  # fmt: skip
        if o.kind == "seal":
            payload = {**o.payload, "chain": chain, "session_id": collector.session_id}
            changes.update(
                payload=payload,
                invocation_id=f"seal:{collector.collector_id}:{collector.session_id}",
            )
        signed = resign(o, collector, **changes)
        if o.kind != "seal":
            chain = chain_next(chain, signed.mac)
        out.append(signed)
    return dataclasses.replace(evidence, observations=tuple(out))


def install_replay(
    monkeypatch: pytest.MonkeyPatch, state: dict[str, Any], module_name: str = REPLAY
) -> None:
    """The stand-in replay (see the module text), registered as
    ``module_name``. ``state`` holds the
    evidence (``evidence``), the record files' directory (``files``), the
    journal image to keep (``image``, or None for no journal), extra files to
    write into the retained directory (``extra``) and an optional change of
    the returned evidence (``change``). D125b-1 1: the module's fixed export
    decoder (``decode_export``) gives the run's values the authority writes
    (the state's evidence with the authority's preflight record), with an
    optional change of its own (``export_change``); the replay takes the
    authority's preflight record too, as B's real replay does."""

    def decode_export(directory: Path, **kw: Any) -> Any:
        state.setdefault("decoded", []).append(directory)
        evidence = dataclasses.replace(
            state["evidence"], preflight_ledger=dict(kw["preflight_ledger"])
        )
        change: Callable[[Any], Any] | None = state.get("export_change")
        return evidence if change is None else change(evidence)

    def replay_export(directory: Path, *, workdir: Path, **kw: Any) -> Any:
        state.update(kw, directory=directory, workdir=workdir)
        for name in RECORD_FILES:
            shutil.copyfile(Path(state["files"]) / name, workdir / name)
            os.chmod(workdir / name, 0o600)
        image = state.get("image")
        if image is not None:
            _write(workdir / state.get("journal", JOURNAL), image, 0o600)
        for name, data in dict(state.get("extra", {})).items():
            _write(workdir / name, data, 0o600)
        evidence = _relocate(state["evidence"], workdir / RECORD, workdir / JOURNAL)
        evidence = dataclasses.replace(evidence, preflight_ledger=dict(kw["preflight_ledger"]))
        change: Callable[[Any], Any] | None = state.get("change")
        if change is not None:
            evidence = change(evidence)
        ok = types.SimpleNamespace(integrity=True, completeness=True, authenticity=True)
        return types.SimpleNamespace(
            assessment=ok, verdict=e6.Verdict(e6.PASS, ()), evidence=evidence
        )

    module = types.ModuleType(module_name)
    module.replay_export = replay_export  # type: ignore[attr-defined]
    module.decode_export = decode_export  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, module_name, module)
    monkeypatch.setattr(trust, "REPLAY_MODULE", module_name)


def write_envelope(
    export: Path, spec: e6.RunSpec, files: tuple[str, ...] | list[str] = RECORD_FILES
) -> str:
    """D124 (W-C3b, W62 4.2): the export envelope over ``files`` (the record
    files by default; the form ``export_run`` writes), so that the authority computes the export
    digest from the directory itself; returns the manifest's digest."""
    manifest = build_manifest(
        export, list(files), run_id=spec.run_id, spec_digest=spec.digest,
        execution_sha=spec.execution_sha, collection_id=str(spec.evidence["collection_id"]),
    )  # fmt: skip
    envelope = {"status": "complete", "problems": [], "manifest": manifest,
                "approval_commit": V_SHA}  # fmt: skip
    (export / "export.json").write_bytes(json.dumps(envelope, sort_keys=True).encode())
    return str(manifest["manifest_sha256"])


def make_world(
    tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    spec: e6.RunSpec,
    evidence: cases.RunEvidence,
    *,
    journal: tuple[Path, str] | None = None,
    confirm: bool = True,
    max_retained: int = 4,
    replay: str = REPLAY,
    state: dict[str, Any] | None = None,
) -> types.SimpleNamespace:
    """The world over one run (``spec``, ``evidence``). ``journal`` is P1's
    journal and tenant (a synthetic producer journal when None); without
    ``confirm`` no head is confirmed and no journal is kept (W62 J-4).
    ``replay`` names the stand-in replay's module and ``state`` is its state
    (a caller's dict, filled here; the D81-D91 fixtures share it)."""
    state = {} if state is None else state
    state["files"] = evidence.record_path.parent
    install_replay(monkeypatch, state, replay)  # before the launcher: it fixes its replay
    inputs = tmp / "inputs"
    inputs.mkdir()
    files = {lm.RUNSPEC_INPUT: trust.runspec_input(spec)}
    for name, content in files.items():
        _write(inputs / name, content, 0o444)
    store = tmp / "authority-store"
    store.mkdir(mode=0o700)
    _write(store / "owner.key", OWNER_KEY, 0o400)
    root = tmp / "authority"
    root.mkdir(mode=0o700)
    homes = tmp / "p1-homes"
    homes.mkdir(mode=0o700)
    owner = lm.OwnerAuthority("anchor-d123", OWNER_KEY)
    launcher = lm.TrustedLauncher.open(
        store / "owner.key", anchor_id="anchor-d123", harness_uid=HARNESS,
        identity=_Identity(), is_revoked=owner.is_revoked, clock_ns=lambda: NOW,
        record_key=dsw.DS_KEY, evidence_root=root, p1_root=homes,
        run_units=lambda launch_id: {"p1": "inactive", "p2": "inactive"},
    )  # fmt: skip
    launcher._authority._max = max_retained
    permit = owner.authorize(
        launch_id="launch-d123", issued_ns=NOW - 10, not_after_ns=NOW + HOUR,
        identity=TrustAnchor(V_SHA, spec.execution_sha, spec.digest),
        collector_id="collector-d123", provenance="synthetic", inputs=files,
    )  # fmt: skip
    launch = launcher.launch(permit, inputs)
    export = tmp / "export"
    export.mkdir()
    for name in RECORD_FILES:
        shutil.copyfile(evidence.record_path.parent / name, export / name)
    image: bytes | None = None
    tenant = str(b.TENANT)
    if confirm:
        source, tenant = journal if journal is not None else producer_journal(tmp / "producer")
        home = homes / launch.launch_id
        home.mkdir(mode=0o700)
        shutil.copyfile(source, home / JOURNAL)
        launcher.confirm_journal_head(launch, journal=JOURNAL, tenant=tenant)
        image = lm.journal_head_image(launcher.anchor, launch)
    state.update(evidence=_resigned(evidence, launch.collector), image=image)
    write_envelope(export, spec)
    if evidence.preflight_ledger:  # the operator's record, kept by the authority (D121)
        launcher.record_preflight(launch, evidence.preflight_ledger)
    launcher.retain_export(launch, export)  # D124 (W-C3b): the authority computes the digest
    w = types.SimpleNamespace(
        tmp=tmp, spec=spec, launcher=launcher, launch=launch, export=export, inputs=inputs,
        root=root, homes=homes, state=state, tenant=tenant, image=image, owner=owner,
    )  # fmt: skip

    def verify() -> trust.VerifiedRun:
        bundle: trust.VerifiedRun = launcher.verify(launch, export)
        return bundle

    def formal(bundle: Any, **kw: Any) -> e6.Verdict:
        return trust.formal_acceptance(
            kw.pop("spec", spec), bundle, anchor=kw.pop("anchor", launcher.anchor),
            collector=kw.pop("collector", launch.collector), ledger=launcher.ledger,
        )  # fmt: skip

    w.verify, w.formal = verify, formal
    return w


def snapshot_journal(evidence: cases.RunEvidence) -> tuple[Path, str]:
    """A run's P1 snapshot as the journal P1 left (its final state)."""
    (snap,) = evidence.p1_snapshots
    return Path(snap.path), str(snap.tenant_id)


def sqlite_image(path: Path) -> bytes:
    """A WAL-free image of a database (``VACUUM INTO``), for comparisons."""
    dest = path.with_name(path.name + ".image")
    src = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)
    try:
        src.execute("VACUUM INTO ?", (str(dest),))
    finally:
        src.close()
    return dest.read_bytes()
