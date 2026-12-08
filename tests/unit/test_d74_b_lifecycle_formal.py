"""D74 (D73-03, D73-05) on the B side: the whole-run lifecycle judged from
original evidence (exact lifecycle population, protection, emergency,
clean-up before disarm, clock pairs, absolute deadline, phase budgets), and
the authority's verified bundle made with the REAL export and replay.

FC-08 runs over fakes, synthetic trust, temporary directories; no Docker,
systemd, tracefs or network. Real-environment timing thresholds are not
invented: only the approved synthetic bounds are used."""

from __future__ import annotations

import dataclasses
import inspect
import os
from pathlib import Path
from typing import Any

import pytest

from support import e6_artifacts as art
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_fc08 as f08
from support import e6_real_world as rw
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_coordinator import RunReport, run_e6
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_identity import TrustAnchor
from support.e6_lifecycle import lifecycle_verdict
from support.e6_observations import reseal, resign

V_SHA = "f" * 40
NS = 1_000_000_000
ANCHOR = trust.OwnerAnchor("anchor-synthetic", b"synthetic-owner-anchor-key-d74-b")


def _run(run: f08.FC08Run, **kw: Any) -> RunReport:
    return run_e6(
        run.spec, run.plan, adapters=run.adapters, record_path=run.record_path,
        key=dsw.DS_KEY, facts=run.facts, preflight_ledger=run.ledger, clock=run.clock,
        finish=kw.pop("finish", run.finish), trust=SYNTHETIC_TRUST, **kw,
    )  # fmt: skip


@pytest.fixture
def passed(tmp_path: Path) -> tuple[f08.FC08Run, RunReport]:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    report = _run(run)
    assert report.verdict == e6.PASS, report.as_dict()
    assert lifecycle_verdict(run.spec, report.evidence.observations).result == e6.PASS
    return run, report


def _life(report: RunReport, change: Any) -> e6.Verdict:
    stream = reseal(change(list(report.evidence.observations)), SYNTHETIC_TRUST)
    return lifecycle_verdict(report_spec(report), [o for o in stream if o.kind != "seal"])


_SPECS: dict[str, Any] = {}


def report_spec(report: RunReport) -> Any:
    return _SPECS[report.spec_digest]


def _edit(phase: str, **payload: Any) -> Any:
    def change(obs: list[Any]) -> list[Any]:
        return [
            resign(o, SYNTHETIC_TRUST, payload={**o.payload, **payload})
            if o.kind == "lifecycle" and o.payload.get("phase") == phase
            else o
            for o in obs
        ]

    return change


@pytest.fixture(autouse=True)
def _register(request: pytest.FixtureRequest) -> None:
    if "passed" in request.fixturenames:
        run, report = request.getfixturevalue("passed")
        _SPECS[report.spec_digest] = run.spec


# ---------------------------------------------------------------- D73-03


def test_d73_03_a_removed_case_lifecycle_is_never_pass(passed: Any) -> None:
    """The D73 counterexample: the FC-08 case lifecycle removed and the
    stream re-sealed still replayed as PASS."""
    _, report = passed

    def drop(obs: list[Any]) -> list[Any]:
        return [o for o in obs if not (o.kind == "lifecycle" and o.payload.get("phase") == "case")]

    verdict = _life(report, drop)
    assert verdict.result != e6.PASS
    assert any("not observed" in r for r in verdict.reasons)


def test_d73_03_unknown_token_or_emergency_is_never_pass(passed: Any) -> None:
    """The D73 counterexample: token and emergency replaced by None."""
    _, report = passed
    verdict = _life(report, _edit("case", token=None, emergency=None))
    assert verdict.result != e6.PASS
    assert any("no protection token" in r for r in verdict.reasons)
    assert any("emergency state is unknown" in r for r in verdict.reasons)


def test_d73_03_a_failed_cleanup_or_disarm_before_cleanup_is_never_pass(passed: Any) -> None:
    _, report = passed
    case = next(o for o in report.evidence.observations if o.payload.get("phase") == "case")
    prot = dict(case.payload["protection"])
    verdict = _life(report, _edit("case", protection={**prot, "cleanup_ok": False}))
    assert verdict.result != e6.PASS
    early = {**prot, "disarmed_ns": prot["cleanup_ns"] - 1}
    verdict = _life(report, _edit("case", protection=early))
    assert verdict.result == e6.FAIL
    assert any("clean-up before its disarm" in r for r in verdict.reasons)
    verdict = _life(report, _edit("case", protection={}))
    assert verdict.result != e6.PASS  # missing protection evidence, successful case result


def test_d73_03_the_original_start_fixes_the_deadline(passed: Any) -> None:
    """The D73 counterexample: start at 0 s, the first observation at 10 s,
    a 30 s limit and a completion at 31 s passed (the deadline was counted
    from the delayed observation). The run observation now pairs both
    clocks at one point and keeps the original start."""
    run, report = passed
    total = run.spec.run_bounds.total_s

    def shift(obs: list[Any]) -> list[Any]:
        out = []
        for o in obs:
            if o.kind == "lifecycle" and o.payload.get("phase") == "run":
                payload = {**o.payload, "run_start_ns": 0, "run_clock_now_ns": 10 * NS,
                           "collector_now_ns": 10 * NS}  # fmt: skip
                o = resign(o, SYNTHETIC_TRUST, payload=payload, started_ns=10 * NS,
                           completed_ns=10 * NS)  # fmt: skip
            elif o.kind == "lifecycle" and o.payload.get("phase") == "finalization":
                late = round((total + 1) * NS)
                o = resign(o, SYNTHETIC_TRUST, started_ns=late - NS, completed_ns=late)
            out.append(o)
        return out

    verdict = _life(report, shift)
    assert verdict.result == e6.FAIL
    assert any("deadline" in r or "absolute end" in r for r in verdict.reasons)


def test_d73_03_a_constant_clock_offset_is_accepted(passed: Any) -> None:
    _, report = passed
    offset = 7 * NS

    def move(obs: list[Any]) -> list[Any]:
        out = []
        for o in obs:
            extra: dict[str, Any] = {}
            if o.kind == "lifecycle":
                payload = dict(o.payload)
                if payload.get("phase") == "run":
                    payload["collector_now_ns"] += offset
                prot = payload.get("protection")
                if isinstance(prot, dict) and prot:
                    payload["protection"] = {
                        k: (v + offset if k.endswith("_ns") and isinstance(v, int) else v)
                        for k, v in prot.items()
                    }
                extra["payload"] = payload
            out.append(
                resign(o, SYNTHETIC_TRUST, started_ns=o.started_ns + offset,
                       completed_ns=o.completed_ns + offset, **extra)
            )  # fmt: skip
        return out

    verdict = _life(report, move)
    assert verdict.result == e6.PASS, verdict.reasons
    assert verdict.values["clock_offset_ns"] == offset


def test_d73_03_delayed_clock_plus_failed_finalization(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)

    def finish() -> None:
        run.finish()
        raise RuntimeError("not confirmed")

    report = _run(run, finish=finish)
    _SPECS[report.spec_digest] = run.spec
    verdict = _life(
        report, _edit("run", run_start_ns=0, run_clock_now_ns=10 * NS, collector_now_ns=10 * NS)
    )
    assert verdict.result != e6.PASS


# ---------------------------------------------------------------- D73-05


def _export(run: f08.FC08Run, report: RunReport, out: Path) -> str:
    result = art.export_run(
        run.spec, report, record_path=run.record_path, facts=run.facts, directory=out,
        execution_sha=run.spec.execution_sha, approval_commit=V_SHA,
        clock_relations=fk.CLOCK_RELATIONS,
    )  # fmt: skip
    assert result.status == "complete", result.problems
    assert result.manifest is not None
    return str(result.manifest["manifest_sha256"])


@pytest.fixture
def authority(tmp_path: Path, passed: Any) -> dict[str, Any]:
    run, report = passed
    digest = _export(run, report, tmp_path / "export")
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    # D76 (D75-C 05b): the granted input IS the approved RunSpec
    data = trust.runspec_input(run.spec)
    (inputs / trust.RUNSPEC_INPUT).write_bytes(data)
    os.chmod(inputs / trust.RUNSPEC_INPUT, 0o444)
    root = tmp_path / "authority"
    root.mkdir(mode=0o700)
    # D76 (D75-C 05a, D75C-02): the authority owns its ledger, record key
    # and evidence store; verified evidence is retained there
    launcher = trust.SyntheticLauncher(ANCHOR, record_key=dsw.DS_KEY, evidence_root=root)
    grant = launcher.grant(
        TrustAnchor(V_SHA, run.spec.execution_sha, run.spec.digest), SYNTHETIC_TRUST,
        {trust.RUNSPEC_INPUT: data},
    )  # fmt: skip
    launcher.ledger.retain(run.spec.run_id, digest)
    launcher.preflight.record(run.spec.run_id, run.ledger)  # D121 (D-13): out of the VM
    return {"run": run, "report": report, "launcher": launcher, "grant": grant,
            "ledger": launcher.ledger, "inputs": inputs, "export": tmp_path / "export",
            "data": data}  # fmt: skip


def _verify(a: dict[str, Any], **change: Any) -> trust.VerifiedRun:
    kw: dict[str, Any] = {
        "run_id": a["run"].spec.run_id, "input_root": a["inputs"], "export_dir": a["export"],
    }  # fmt: skip
    kw.update(change)
    bundle: trust.VerifiedRun = a["launcher"].verify_run(kw.pop("grant", a["grant"]), **kw)
    return bundle


def test_d73_05_the_bundle_comes_from_the_real_replay(tmp_path: Path) -> None:
    """D124 (W-C3b, D-1): the formal acceptance runs under the TRUSTED
    LAUNCHER (``e6_real_world``; a synthetic ``OwnerAnchor`` ends at
    ``E6_NO_TRUSTED_LAUNCHER`` before the use since W-C3). The property is
    unchanged: the bundle's evidence is the real replay's reconstruction, not
    the run's report handed over, and synthetic provenance never qualifies."""
    w = rw.make_real_world(tmp_path)
    bundle = w.verify()
    assert bundle.replay.result == e6.PASS
    assert bundle.evidence is not w.report.evidence  # reconstructed, not handed over
    verdict = w.formal(bundle)
    assert verdict.result == e6.UNCONFIRMED
    assert "synthetic provenance never qualifies" in verdict.reasons


def test_d73_05_substituted_export_plus_fabricated_replay(tmp_path: Path, authority: Any) -> None:
    other = f08.fc08_run(tmp_path / "other", standalone=True)
    _export(other, _run(other), tmp_path / "other-export")
    with pytest.raises(trust.TrustError):
        _verify(authority, export_dir=tmp_path / "other-export")
    params = inspect.signature(trust.SyntheticLauncher.verify_run).parameters
    assert "replay" not in params  # no fabricated replay can be handed in


def test_d73_05_a_tampered_export_is_an_incomplete_replay(authority: Any) -> None:
    target = authority["export"] / art.OBSERVATIONS
    os.chmod(target, 0o600)
    data = bytearray(target.read_bytes())
    data[len(data) // 2] ^= 0x01
    target.write_bytes(bytes(data))
    with pytest.raises(trust.TrustError, match="not the retained, intact"):
        _verify(authority)


def test_d73_05_mismatched_spec_session_or_inputs_are_refused(authority: Any) -> None:
    bundle = _verify(authority)
    kw: dict[str, Any] = {"anchor": ANCHOR, "ledger": authority["ledger"]}
    other_session = dataclasses.replace(SYNTHETIC_TRUST, session_id="session-other")
    # D76 (D75-C 05a): no collector is handed in; a grant for another
    # session, made by another authority, is not the granted one
    elsewhere = trust.SyntheticLauncher(ANCHOR, record_key=dsw.DS_KEY,
                                        evidence_root=authority["export"].parent)  # fmt: skip
    foreign = elsewhere.grant(
        TrustAnchor(V_SHA, authority["run"].spec.execution_sha, authority["run"].spec.digest),
        other_session, {trust.RUNSPEC_INPUT: authority["data"]},
    )  # fmt: skip
    with pytest.raises(trust.TrustError, match="not the granted one"):
        _verify(authority, grant=foreign)
    assert (
        trust.formal_acceptance(authority["run"].spec, bundle, collector=other_session, **kw).result
        == e6.FAIL
    )
    other_e = dataclasses.replace(authority["run"].spec, execution_sha="1" * 40)
    assert trust.formal_acceptance(other_e, bundle, collector=SYNTHETIC_TRUST, **kw).result == (
        e6.FAIL
    )
    swapped = dataclasses.replace(bundle, inputs={"runspec.json": "0" * 64})
    assert (
        trust.formal_acceptance(
            authority["run"].spec, swapped, collector=SYNTHETIC_TRUST, **kw
        ).result
        == e6.FAIL
    )
