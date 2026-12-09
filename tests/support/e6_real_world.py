"""D124 (W-C3b, W62 5.2 form (c)): the formal acceptance world over the REAL
replay (FC-08 over fakes, the real export and ``e6_replay``), made by the
TRUSTED LAUNCHER -- the B counterpart of ``e6_formal_world`` (whose replay
is a stand-in).

- a key store, an owner authority and a ``TrustedLauncher`` with the layout
  of the P1 homes and a probe of the run's units (not deployed: the harness
  UID is not a real account, so nothing ever qualifies);
- a permit and one launch; the run is driven with THAT launch's collector
  (the collector the launcher issued signs every trusted observation);
- when the run has ended, P1's journal is placed in the launcher's layout of
  the P1 homes (``<homes>/<launch id>/p1-journal-final.db``) and its head is
  confirmed by the authority (``confirm_journal_head``);
- the export written by the run's exporter (``export_run``), retained ONCE by
  the authority from the export directory itself (W62 4.2: the authority
  computes the export digest; nothing is taken from the writer);
- the out-of-VM preflight record kept by the authority (D121, D-13);
- ``verify()`` is ``TrustedLauncher.verify`` (the real replay into the
  authority's directory); ``formal(bundle)`` the formal acceptance with the
  launcher's anchor and the launch's collector.

A clean run ends at ``synthetic provenance never qualifies`` (the permit's
provenance) or, with ``provenance="real"``, at ``E6_LAUNCHER_NOT_DEPLOYED``.
Synthetic only: temporary directories, fakes, no Docker, systemd, tracefs or
network.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

from support import builders as b
from support import e6_artifacts as art
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_fc08 as f08
from support import e6_launcher as lm
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_coordinator import RunReport, run_e6
from support.e6_identity import TrustAnchor

JOURNAL = "p1-journal-final.db"  # the name the real replay gives P1's snapshot
OWNER_KEY = bytes(range(96, 128))  # synthetic owner key (W50 K-2)
NOW = 1_000_000_000_000
HOUR = 3600 * 10**9
V_SHA = "f" * 40
HARNESS = 65534 if os.geteuid() != 65534 else 65533  # never our own UID
SYNTHETIC = ("synthetic provenance never qualifies",)
COLLECTOR_ID = "collector-d124"


def _key_store(where: Path) -> Path:
    where.mkdir(mode=0o700)
    path = where / "owner.key"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, OWNER_KEY)
    finally:
        os.close(fd)
    os.chmod(path, 0o400)
    return path


def drive(run: f08.FC08Run, collector: Any, **kw: Any) -> RunReport:
    """The FC-08 run, its observations signed by ``collector``."""
    return run_e6(
        run.spec, run.plan, adapters=kw.pop("adapters", run.adapters),
        record_path=run.record_path, key=dsw.DS_KEY, facts=run.facts,
        preflight_ledger=kw.pop("preflight_ledger", run.ledger), clock=run.clock,
        finish=run.finish, trust=collector, **kw,
    )  # fmt: skip


def export(run: f08.FC08Run, report: RunReport, directory: Path) -> str:
    """The run's export (the exporter's own claim of its digest returned)."""
    result = art.export_run(
        run.spec, report, record_path=run.record_path, facts=run.facts, directory=directory,
        execution_sha=run.spec.execution_sha, approval_commit=V_SHA,
        clock_relations=fk.CLOCK_RELATIONS,
    )  # fmt: skip
    assert result.status == "complete", result.problems
    assert result.manifest is not None
    return str(result.manifest["manifest_sha256"])


def place_journal(run: f08.FC08Run, homes: Path, launch_id: str, name: str = JOURNAL) -> None:
    """P1's journal (and its WAL, if P1 left one) in the launcher's layout."""
    home = homes / launch_id
    home.mkdir(mode=0o700)
    source = Path(run.world.st.path)
    shutil.copyfile(source, home / name)
    wal = source.with_name(source.name + "-wal")
    if wal.exists():
        shutil.copyfile(wal, home / (name + "-wal"))


def run_of(where: Path, form: str) -> f08.FC08Run:
    """The run of an evidence form (W62 5.2): (c) FC-08 alone (the real
    replay, a P1 journal, an explicitly empty diagnostic inventory); (d) the
    coordinated run of the C-01 closure and FC-08, whose diagnostic
    collection holds the approved removal observations of the closure, the
    C-01 execution carrying the run's diagnostic source as its removal
    evidence (``PlannedCase.diagnostic``: an execution WITH a diagnostic,
    through the coordinator, the export codec and the replay).

    D125b (D125-1 1): (d) also runs a FIXED FC-01 (``fc08_run``
    ``fault_case``) whose approved evidence has ``removal``; its execution
    carries the run's diagnostic too, so the judgement's removal reader
    (W62 U5, ``e6_cases`` ``removal``) is reached by (d). (D124: C-01 alone
    has no ``removal`` item.)"""
    if form == "c":
        return f08.fc08_run(where, standalone=True)
    if form != "d":
        raise ValueError(f"no evidence form {form!r}")
    run = f08.fc08_run(where, fault_case=True)
    run.plan[:2] = [dataclasses.replace(p, diagnostic=True) for p in run.plan[:2]]
    return run


def make_real_world(
    tmp: Path,
    *,
    provenance: str = "synthetic",
    max_retained: int = 4,
    confirm: bool = True,
    retain: bool = True,
    preflight: bool = True,
    before_confirm: Callable[[types.SimpleNamespace], None] | None = None,
    run_kw: dict[str, Any] | None = None,
    expect: str = e6.PASS,
    form: str = "c",
) -> types.SimpleNamespace:
    """The world over one FC-08 run (see the module). ``confirm``,
    ``retain`` and ``preflight`` leave the authority's step out when false;
    ``before_confirm(w)`` runs after the run ended and was exported, before
    the journal head is confirmed (a test changes P1's journal there).
    ``run_kw`` is given to the run (``drive``), whose verdict is ``expect``.
    ``form`` is the evidence form (``run_of``)."""
    run = run_of(tmp / "run", form)
    inputs = tmp / "inputs"
    inputs.mkdir()
    data = trust.runspec_input(run.spec)
    (inputs / trust.RUNSPEC_INPUT).write_bytes(data)
    os.chmod(inputs / trust.RUNSPEC_INPUT, 0o444)
    root = tmp / "authority"
    root.mkdir(mode=0o700)
    homes = tmp / "p1-homes"
    homes.mkdir(mode=0o700)
    owner = lm.OwnerAuthority("anchor-d124", OWNER_KEY)
    launcher = lm.TrustedLauncher.open(
        _key_store(tmp / "authority-store"), anchor_id="anchor-d124", harness_uid=HARNESS,
        identity=lambda anchor: None, is_revoked=owner.is_revoked, clock_ns=lambda: NOW,
        record_key=dsw.DS_KEY, evidence_root=root, p1_root=homes,
        run_units=lambda launch_id: {"p1": "inactive", "p2": "inactive"},
    )  # fmt: skip
    launcher._authority._max = max_retained
    permit = owner.authorize(
        launch_id="launch-d124", issued_ns=NOW - 10, not_after_ns=NOW + HOUR,
        identity=TrustAnchor(V_SHA, run.spec.execution_sha, run.spec.digest),
        collector_id=COLLECTOR_ID, provenance=provenance, inputs={trust.RUNSPEC_INPUT: data},
    )  # fmt: skip
    launch = launcher.launch(permit, inputs)
    report = drive(run, launch.collector, **dict(run_kw or {}))
    assert report.verdict == expect, report.as_dict()
    w = types.SimpleNamespace(
        tmp=tmp, run=run, spec=run.spec, report=report, launcher=launcher, launch=launch,
        owner=owner, inputs=inputs, root=root, homes=homes, export=tmp / "export",
        tenant=None, image=None, claimed=None,
    )  # fmt: skip
    w.claimed = export(run, report, w.export)
    if before_confirm is not None:
        before_confirm(w)
    if confirm:
        place_journal(run, homes, launch.launch_id)
        tenant = str(b.TENANT)  # P1's one tenant (``JournalP1.snapshot``)
        launcher.confirm_journal_head(launch, journal=JOURNAL, tenant=tenant)
        w.tenant, w.image = tenant, lm.journal_head_image(launcher.anchor, launch)
    if retain:
        launcher.retain_export(launch, w.export)
    if preflight:
        launcher.record_preflight(launch, run.ledger)  # D121 (D-13): out of the VM

    def verify() -> trust.VerifiedRun:
        bundle: trust.VerifiedRun = launcher.verify(launch, w.export)
        return bundle

    def formal(bundle: Any, **kw: Any) -> e6.Verdict:
        return trust.formal_acceptance(
            kw.pop("spec", run.spec), bundle, anchor=kw.pop("anchor", launcher.anchor),
            collector=kw.pop("collector", launch.collector), ledger=launcher.ledger,
        )  # fmt: skip

    w.verify, w.formal = verify, formal
    return w
