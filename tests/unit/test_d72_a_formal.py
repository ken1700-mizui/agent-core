"""D72 (D71-08), D74 (D73-05): formal acceptance evaluates ONE verified
bundle that the AUTHORITY made from what it verified itself -- the granted
input bytes it read, the export digest it retained, and the fixed
independent replay run on that export. No caller digest map, replay
callback or verdict can stand in for it.

Shared tests: they run on both branches. The replay implementation lives
with the export code (B); here it is made unavailable explicitly
(``REPLAY_MODULE``) to show the refusal, and the positive path is tested on
B with the real replay (``test_d74_b_formal.py``). The anchor is SYNTHETIC;
``E6_NO_TRUSTED_LAUNCHER`` still ends every formal acceptance."""

from __future__ import annotations

import dataclasses
import inspect
import os
from pathlib import Path
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_harness as harness
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_identity import TrustAnchor
from support.e6_observations import CollectorTrust

TRUST = harness.SYNTHETIC_TRUST
ANCHOR = trust.OwnerAnchor("anchor-synthetic", b"synthetic-owner-anchor-key-d72")
DIGEST = "d" * 64


def _launcher(w: dict[str, Any]) -> tuple[trust.SyntheticLauncher, trust.LaunchGrant]:
    """D76 (D75-C 05a): the authority owns its ledger, record key, granted
    collector and evidence store; a new authority starts with none retained."""
    root = w["tmp"] / f"authority-{len(list(w['tmp'].glob('authority-*')))}"
    root.mkdir(mode=0o700)
    launcher = trust.SyntheticLauncher(ANCHOR, record_key=dsw.DS_KEY, evidence_root=root)
    identity = TrustAnchor("f" * 40, w["spec"].execution_sha, w["spec"].digest)
    return launcher, launcher.grant(identity, TRUST, {trust.RUNSPEC_INPUT: w["data"]})


@pytest.fixture
def world(tmp_path: Path) -> dict[str, Any]:
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    data = trust.runspec_input(spec)  # D76 (D75-C 05b): the granted input IS the approved spec
    (inputs / trust.RUNSPEC_INPUT).write_bytes(data)
    os.chmod(inputs / trust.RUNSPEC_INPUT, 0o444)
    w: dict[str, Any] = {"spec": spec, "evidence": evidence, "inputs": inputs, "data": data,
                         "export": tmp_path / "export", "tmp": tmp_path}  # fmt: skip
    w["launcher"], w["grant"] = _launcher(w)
    w["launcher"].ledger.retain(spec.run_id, DIGEST)
    w["ledger"] = w["launcher"].ledger
    return w


def _verify(w: dict[str, Any], **change: Any) -> trust.VerifiedRun:
    launcher = change.pop("launcher", w["launcher"])
    kw: dict[str, Any] = {
        "run_id": w["spec"].run_id,
        "input_root": w["inputs"],
        "export_dir": w["export"],
    }
    kw.update(change)
    bundle: trust.VerifiedRun = launcher.verify_run(kw.pop("grant", w["grant"]), **kw)
    return bundle


def test_d73_05_no_caller_digests_callbacks_or_verdicts_are_accepted() -> None:
    """The D73 counterexample: a caller passed ``dict(grant.inputs)`` and a
    replay callback returning existing evidence and PASS."""
    params = set(inspect.signature(trust.SyntheticLauncher.verify_run).parameters)
    assert not params & {"verified_inputs", "replay", "export_digest", "verdict"}


def test_d73_05_without_the_replay_implementation_no_bundle_is_made(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trust, "REPLAY_MODULE", "support.e6_no_such_replay")
    launcher, grant = _launcher(world)  # D76: the replay is fixed when the authority is made
    launcher.ledger.retain(world["spec"].run_id, DIGEST)
    with pytest.raises(trust.TrustError, match="no independent replay implementation"):
        _verify(world, launcher=launcher, grant=grant)


def test_d73_05_the_authority_reads_the_inputs_itself(world: Any) -> None:
    target = world["inputs"] / trust.RUNSPEC_INPUT
    os.chmod(target, 0o644)
    target.write_bytes(world["data"].replace(b"{", b"{ ", 1))  # other bytes, same document
    os.chmod(target, 0o444)
    with pytest.raises(trust.TrustError, match="not the granted input"):
        _verify(world)  # refused before any replay
    os.remove(target)
    with pytest.raises(trust.TrustError, match="cannot be opened"):
        _verify(world)


def test_d73_05_no_retained_digest_no_bundle(world: Any) -> None:
    launcher, grant = _launcher(world)  # an authority that retained nothing for this run
    with pytest.raises(trust.TrustError, match="retained no export digest"):
        _verify(world, launcher=launcher, grant=grant)


def test_d73_05_the_collector_and_its_session_are_the_granted_ones(world: Any) -> None:
    """D76 (D75-C 05a): no collector is handed in; a grant this authority
    did not make (another authority, the same anchor) names no collector it
    granted, and a grant changed to another session is not authenticated."""
    other_session = dataclasses.replace(TRUST, session_id="session-synthetic-other")
    elsewhere, _ = _launcher(world)
    identity = TrustAnchor("f" * 40, world["spec"].execution_sha, world["spec"].digest)
    foreign = elsewhere.grant(identity, other_session, {trust.RUNSPEC_INPUT: world["data"]})
    with pytest.raises(trust.TrustError, match="not the granted one"):
        _verify(world, grant=foreign)  # anchor-authentic, but not granted by THIS authority
    other = dataclasses.replace(world["grant"], collector_session="session-synthetic-other")
    with pytest.raises(trust.TrustError, match="not authenticated"):
        _verify(world, grant=other)


def test_d71_08_a_caller_built_bundle_or_bare_evidence_is_refused(world: Any) -> None:
    forged = trust.VerifiedRun(
        world["grant"], world["spec"].run_id, DIGEST, "0" * 64, world["evidence"],
        e6.Verdict(e6.PASS, ()), dict(world["grant"].inputs), "0" * 64,
    )  # fmt: skip
    kw: dict[str, Any] = {"anchor": ANCHOR, "collector": TRUST, "ledger": world["ledger"]}
    verdict = trust.formal_acceptance(world["spec"], forged, **kw)
    assert verdict.result == e6.FAIL
    assert "not authenticated by the anchor" in verdict.reasons[0]
    bare = trust.formal_acceptance(world["spec"], world["evidence"], **kw)
    assert bare.result == e6.FAIL
    assert "not a verified run bundle" in bare.reasons[0]


def test_d71_08_the_real_entry_point_still_refuses() -> None:
    with pytest.raises(trust.TrustError, match="E6_NO_TRUSTED_LAUNCHER"):
        trust.OwnerAnchor("anchor-real", b"x" * 32, synthetic=False)
    real = CollectorTrust(TRUST.collector_id, TRUST.key, "real", TRUST.session_id)
    assert real.provenance == "real"  # a real-provenance collector alone grants nothing
