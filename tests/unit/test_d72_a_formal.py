"""D72 (D71-08): formal acceptance evaluates ONE verified bundle -- the
evidence the independent replay reconstructed from the export the authority
retained, bound under the owner anchor to the verified grant (E, V, spec,
collector and session, inputs), the export digest and the complete replay.

Before: ``formal_acceptance(spec, evidence, ..., export_digest=...)``
accepted any RunEvidence beside a retained digest string. The anchor is
SYNTHETIC; nothing here establishes real authority or provenance, and
``E6_NO_TRUSTED_LAUNCHER`` still ends every formal acceptance."""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support import e6_trust as trust
from support.e6_identity import TrustAnchor
from support.e6_observations import CollectorTrust

TRUST = harness.SYNTHETIC_TRUST
ANCHOR = trust.OwnerAnchor("anchor-synthetic", b"synthetic-owner-anchor-key-d72")
DIGEST = "d" * 64


def _identity(spec: e6.RunSpec, approval: str = "f" * 40) -> TrustAnchor:
    return TrustAnchor(approval, spec.execution_sha, spec.digest)


@pytest.fixture
def world(tmp_path: Path) -> dict[str, Any]:
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    other_spec, other_evidence, _ = harness.population_run(tmp_path / "other")
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    data = b'{"spec": "synthetic"}'
    (inputs / "runspec.json").write_bytes(data)
    os.chmod(inputs / "runspec.json", 0o444)
    launcher = trust.SyntheticLauncher(ANCHOR)
    grant = launcher.grant(_identity(spec), TRUST, {"runspec.json": data})
    verified = trust.read_verified(inputs, "runspec.json", grant)
    ledger = trust.ExportLedger()
    ledger.retain(spec.run_id, DIGEST)
    return {
        "spec": spec,
        "evidence": evidence,
        "other": other_evidence,
        "other_spec": other_spec,
        "launcher": launcher,
        "grant": grant,
        "inputs": {"runspec.json": trust._sha(verified)},
        "ledger": ledger,
    }


def _replay(spec: e6.RunSpec, evidence: cases.RunEvidence) -> Any:
    return lambda _digest: (evidence, cases.accept_e6(spec, evidence, trust=TRUST))


def _verify(w: dict[str, Any], **change: Any) -> trust.VerifiedRun:
    kw: dict[str, Any] = {
        "ledger": w["ledger"],
        "run_id": w["spec"].run_id,
        "export_digest": DIGEST,
        "verified_inputs": w["inputs"],
        "replay": _replay(w["spec"], w["evidence"]),
    }
    kw.update(change)
    grant = kw.pop("grant", w["grant"])
    bundle: trust.VerifiedRun = w["launcher"].verify_run(grant, **kw)
    return bundle


def _formal(w: dict[str, Any], bundle: Any, **change: Any) -> e6.Verdict:
    spec = change.pop("spec", w["spec"])
    kw: dict[str, Any] = {"anchor": ANCHOR, "collector": TRUST, "ledger": w["ledger"]}
    kw.update(change)
    return trust.formal_acceptance(spec, bundle, **kw)


def test_d71_08_the_verified_bundle_reaches_only_the_launcher_blocker(world: Any) -> None:
    verdict = _formal(world, _verify(world))
    assert verdict.result == e6.UNCONFIRMED
    assert "synthetic provenance never qualifies" in verdict.reasons


def test_d71_08_an_approved_digest_with_another_runs_evidence(world: Any) -> None:
    """The D71 counterexample: an unrelated RunEvidence beside the approved
    digest. The replay of the retained export yields this run's evidence;
    another run's evidence is never bound (the session is the same synthetic
    one here, so the binding is the evidence digest and the run's acceptance)."""
    bundle = _verify(world)
    swapped = dataclasses.replace(bundle, evidence=world["other"])  # not re-sealed
    assert _formal(world, swapped).result == e6.FAIL
    replayed_other = _verify(world, replay=_replay(world["other_spec"], world["other"]))
    assert _formal(world, replayed_other).result != e6.PASS


def test_d71_08_a_correct_grant_with_unverified_inputs(world: Any) -> None:
    with pytest.raises(trust.TrustError, match="verified inputs"):
        _verify(world, verified_inputs={"runspec.json": "0" * 64})
    with pytest.raises(trust.TrustError, match="verified inputs"):
        _verify(world, verified_inputs={})


def test_d71_08_collector_session_substitution(world: Any) -> None:
    other_session = dataclasses.replace(TRUST, session_id="session-synthetic-other")
    grant = world["launcher"].grant(
        _identity(world["spec"]), other_session, {"runspec.json": b'{"spec": "synthetic"}'}
    )
    with pytest.raises(trust.TrustError, match="collection session"):
        _verify(world, grant=grant)
    bundle = _verify(world)
    assert _formal(world, bundle, collector=other_session).result == e6.FAIL


def test_d71_08_export_substitution(world: Any) -> None:
    with pytest.raises(trust.TrustError, match="retained"):
        _verify(world, export_digest="e" * 64)
    bundle = _verify(world)
    assert _formal(world, dataclasses.replace(bundle, export_digest="e" * 64)).result == e6.FAIL


def test_d71_08_an_incomplete_replay_is_never_accepted(world: Any) -> None:
    incomplete = e6.Verdict(e6.UNCONFIRMED, ("the replay could not verify the export",))
    bundle = _verify(world, replay=lambda _d: (world["evidence"], incomplete))
    verdict = _formal(world, bundle)
    assert verdict.result == e6.UNCONFIRMED
    assert "the independent replay is not complete" in verdict.reasons


def test_d71_08_mismatched_execution_approval_or_spec(world: Any) -> None:
    bundle = _verify(world)
    other_e = dataclasses.replace(world["spec"], execution_sha="1" * 40)
    assert _formal(world, bundle, spec=other_e).result == e6.FAIL
    assert _formal(world, bundle, spec=world["other_spec"]).result == e6.FAIL
    changed = dataclasses.replace(bundle.grant, approval_commit="0" * 40)  # V altered
    assert _formal(world, dataclasses.replace(bundle, grant=changed)).result == e6.FAIL


def test_d71_08_a_caller_built_bundle_is_not_authenticated(world: Any) -> None:
    bundle = _verify(world)
    forged = trust.VerifiedRun(
        bundle.grant, bundle.run_id, DIGEST, bundle.evidence_digest, bundle.evidence,
        bundle.replay, "0" * 64,
    )  # fmt: skip
    verdict = _formal(world, forged)
    assert verdict.result == e6.FAIL
    assert "not authenticated by the anchor" in verdict.reasons[0]
    assert _formal(world, world["evidence"]).result == e6.FAIL  # a bare RunEvidence


def test_d71_08_the_real_entry_point_still_refuses() -> None:
    with pytest.raises(trust.TrustError, match="E6_NO_TRUSTED_LAUNCHER"):
        trust.OwnerAnchor("anchor-real", b"x" * 32, synthetic=False)
    real = CollectorTrust(TRUST.collector_id, TRUST.key, "real", TRUST.session_id)
    assert real.provenance == "real"  # a real-provenance collector alone grants nothing
