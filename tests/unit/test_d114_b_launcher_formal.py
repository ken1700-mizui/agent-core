"""D114 (W-C5) on the B side: formal acceptance over a REAL verified bundle
(FC-08 over fakes, the real export and replay), made by the trusted launcher.

1. T17-F4 (C02), the end-to-end counterexample: over the same synthetic run,
   a duck-typed anchor, or the frozen ``OwnerAnchor`` with its ``synthetic``
   flag flipped, with a collector LABELLED "real", gave PASS, qualifying.
   Now both are refused before anything else (``E6_ANCHOR_REFUSED``).
2. The pinned behaviour: a synthetic owner anchor still ends at
   ``E6_NO_TRUSTED_LAUNCHER``.
3. The launcher's own path: a permit, a launch (fresh collector key), the run,
   the export, the export digest retained once, the authority's verified
   bundle. Outside the deployed separation (accounts ``e6-authority`` and
   ``e6-harness``, stage 3) it never qualifies (``E6_LAUNCHER_NOT_DEPLOYED``);
   only the collector the launcher issued for that launch is accepted.

Synthetic: fakes, temporary directories, no Docker, systemd, tracefs or
network; nothing real is run."""

from __future__ import annotations

import dataclasses
import importlib
import os
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from support import e6_artifacts as art
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_fc08 as f08
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_coordinator import run_e6
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_identity import TrustAnchor
from support.e6_observations import CollectorTrust

V_SHA = "f" * 40
NOW = 1_000_000_000_000
HOUR = 3600 * 10**9
OWNER_KEY = bytes(range(64, 96))
HARNESS = 65534 if os.geteuid() != 65534 else 65533
REAL = dataclasses.replace(SYNTHETIC_TRUST, provenance="real")  # a label, nothing more
SYNTH = trust.OwnerAnchor("anchor-synthetic", b"synthetic-owner-anchor-key-d114-b")


@pytest.fixture
def lm() -> ModuleType:
    """The launcher module (absent before D114: the tests using it fail)."""
    return importlib.import_module("support.e6_launcher")


def _export(tmp: Path, run: f08.FC08Run, collector: CollectorTrust) -> tuple[Any, str]:
    report = run_e6(
        run.spec, run.plan, adapters=run.adapters, record_path=run.record_path,
        key=dsw.DS_KEY, facts=run.facts,
        preflight_ledger=run.ledger, clock=run.clock, finish=run.finish, trust=collector,
    )  # fmt: skip
    assert report.verdict == e6.PASS, report.as_dict()
    result = art.export_run(
        run.spec, report, record_path=run.record_path, facts=run.facts,
        directory=tmp / "export", execution_sha=run.spec.execution_sha,
        approval_commit=V_SHA, clock_relations=fk.CLOCK_RELATIONS,
    )  # fmt: skip
    assert result.manifest is not None
    return report, str(result.manifest["manifest_sha256"])


def _inputs(tmp: Path, spec: e6.RunSpec) -> Path:
    inputs = tmp / "inputs"
    inputs.mkdir()
    (inputs / trust.RUNSPEC_INPUT).write_bytes(trust.runspec_input(spec))
    os.chmod(inputs / trust.RUNSPEC_INPUT, 0o444)
    return inputs


# ---------------------------------------------------------------- T17-F4, end to end


@pytest.fixture
def labelled(tmp_path: Path) -> Iterator[SimpleNamespace]:
    """The C02 repro: a synthetic run, a collector labelled 'real', the
    synthetic authority's genuine verified bundle."""
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    _, digest = _export(tmp_path, run, REAL)
    inputs = _inputs(tmp_path, run.spec)
    root = tmp_path / "authority"
    root.mkdir(mode=0o700)
    authority = trust.SyntheticLauncher(SYNTH, record_key=dsw.DS_KEY, evidence_root=root)
    identity = TrustAnchor(V_SHA, run.spec.execution_sha, run.spec.digest)
    grant = authority.grant(identity, REAL, {trust.RUNSPEC_INPUT: trust.runspec_input(run.spec)})
    authority.ledger.retain(run.spec.run_id, digest)
    authority.preflight.record(run.spec.run_id, run.ledger)  # D121 (D-13): out of the VM
    bundle = authority.verify_run(
        grant, run_id=run.spec.run_id, input_root=inputs, export_dir=tmp_path / "export"
    )
    assert bundle.replay.result == e6.PASS
    yield SimpleNamespace(run=run, bundle=bundle, authority=authority)
    authority.close()


def _formal(s: SimpleNamespace, anchor: Any, collector: CollectorTrust = REAL) -> e6.Verdict:
    return trust.formal_acceptance(
        s.run.spec, s.bundle, anchor=anchor, collector=collector, ledger=s.authority.ledger
    )


def test_t17_f4_a_duck_typed_anchor_no_longer_passes(labelled: Any) -> None:
    duck = SimpleNamespace(anchor_id=SYNTH.anchor_id, key=SYNTH.key, synthetic=False)
    verdict = _formal(labelled, duck)
    assert (verdict.result, verdict.values["qualifying"]) == (e6.FAIL, False)
    assert verdict.reasons[0].startswith("E6_ANCHOR_REFUSED")


def test_t17_f4_a_flipped_owner_anchor_no_longer_passes(labelled: Any) -> None:
    flipped = trust.OwnerAnchor(SYNTH.anchor_id, SYNTH.key)
    object.__setattr__(flipped, "synthetic", False)
    verdict = _formal(labelled, flipped)
    assert (verdict.result, verdict.values["qualifying"]) == (e6.FAIL, False)
    assert verdict.reasons[0].startswith("E6_ANCHOR_REFUSED")


def test_pin_a_synthetic_owner_anchor_ends_at_no_trusted_launcher(labelled: Any) -> None:
    verdict = _formal(labelled, SYNTH)
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == (trust.E6_NO_TRUSTED_LAUNCHER,)
    assert verdict.values["qualifying"] is False


# ---------------------------------------------------------------- the launcher's path


def _store(root: Path) -> Path:
    root.mkdir(mode=0o700)
    path = root / "owner.key"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, OWNER_KEY)
    finally:
        os.close(fd)
    os.chmod(path, 0o400)
    return path


def _launched(tmp: Path, mod: ModuleType) -> SimpleNamespace:
    run = f08.fc08_run(tmp / "run", standalone=True)
    inputs = _inputs(tmp, run.spec)
    owner = mod.OwnerAuthority("anchor-d114-b", OWNER_KEY)
    evidence = tmp / "evidence"
    evidence.mkdir(mode=0o700)
    launcher = mod.TrustedLauncher.open(
        _store(tmp / "store"), anchor_id="anchor-d114-b", harness_uid=HARNESS,
        identity=lambda anchor: None, is_revoked=owner.is_revoked, clock_ns=lambda: NOW,
        record_key=dsw.DS_KEY, evidence_root=evidence,
    )  # fmt: skip
    permit = owner.authorize(
        launch_id="launch-b-1", issued_ns=NOW - 10, not_after_ns=NOW + HOUR,
        identity=TrustAnchor(V_SHA, run.spec.execution_sha, run.spec.digest),
        collector_id=REAL.collector_id, provenance="real",
        inputs={trust.RUNSPEC_INPUT: trust.runspec_input(run.spec)},
    )  # fmt: skip
    launch = launcher.launch(permit, inputs)
    _, digest = _export(tmp, run, launch.collector)  # the collector the launcher issued
    launcher.retain_export(launch, digest)
    launcher.record_preflight(launch, run.ledger)  # D121 (D-13): out of the VM
    bundle = launcher.verify(launch, tmp / "export")
    assert bundle.replay.result == e6.PASS
    return SimpleNamespace(run=run, launcher=launcher, launch=launch, bundle=bundle)


def _accept(s: SimpleNamespace, **change: Any) -> e6.Verdict:
    kw: dict[str, Any] = {
        "anchor": s.launcher.anchor, "collector": s.launch.collector, "ledger": s.launcher.ledger,
    }  # fmt: skip
    kw.update(change)
    return trust.formal_acceptance(s.run.spec, s.bundle, **kw)


def test_outside_its_deployed_separation_the_launcher_never_qualifies(
    tmp_path: Path, lm: ModuleType
) -> None:
    s = _launched(tmp_path, lm)
    try:
        assert s.launcher.deployed is False  # no e6-authority / e6-harness accounts here
        verdict = _accept(s)
        assert verdict.result == e6.UNCONFIRMED
        assert verdict.reasons == (lm.E6_LAUNCHER_NOT_DEPLOYED,)
        assert verdict.values["qualifying"] is False
    finally:
        s.launcher.close()


def test_in_its_deployed_separation_the_whole_path_qualifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lm: ModuleType
) -> None:
    """Every check before the deployment gate passes on the launcher's own
    path; the gate alone decides (the accounts are simulated here)."""
    monkeypatch.setattr(lm, "deployment_matches", lambda euid, harness_uid: True)
    s = _launched(tmp_path, lm)
    try:
        assert s.launcher.deployed is True
        verdict = _accept(s)
        assert (verdict.result, verdict.reasons) == (e6.PASS, ())
        assert verdict.values["qualifying"] is True
        ops = [
            e["op"] for e in lm.verify_record(s.launcher.record.export(), OWNER_KEY, sealed=False)
        ]
        # D121 (D-13): the out-of-VM preflight record is kept by the launcher too
        assert ops == ["open", "launched", "retained", "preflight_recorded", "verified"]
    finally:
        s.launcher.close()


def test_only_the_collector_issued_for_the_launch_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lm: ModuleType
) -> None:
    monkeypatch.setattr(lm, "deployment_matches", lambda euid, harness_uid: True)
    s = _launched(tmp_path, lm)
    try:
        twin = dataclasses.replace(s.launch.collector)  # equal fields, not the issued object
        verdict = _accept(s, collector=twin)
        assert verdict.result == e6.FAIL
        assert "issued" in verdict.reasons[0]
        s.launcher.close()
        closed = _accept(s)
        assert closed.result == e6.FAIL
        assert closed.reasons[0].startswith("E6_ANCHOR_REFUSED")
    finally:
        s.launcher.close()
