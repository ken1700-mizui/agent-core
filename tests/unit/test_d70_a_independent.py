"""D70-A (D69-05, D69-06, §15E): receipt-independent evidence bound to the
trusted collector, the CPU measurement contract, and the synthetic trusted
launcher / export trust source with ``formal_acceptance``.

Synthetic numbers only; nothing here claims an actual CPU enforcement or a
real launcher. ``E6_NO_TRUSTED_LAUNCHER`` stays."""

from __future__ import annotations

import dataclasses
import hashlib
import os
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support import e6_trust as trust
from support.e6_cpu_fixture import CRITERIA, cpu_run
from support.e6_cpu_fixture import cpu as _cpu
from support.e6_cpu_fixture import trial as _trial
from support.e6_identity import TrustAnchor
from support.e6_independent import CpuCounters, judge_cpu
from support.e6_observations import (
    CollectorTrust,
    ObservationError,
    canonical,
    reseal,
    resign,
)

TRUST = harness.SYNTHETIC_TRUST


def _judge(
    e: Any, criteria: dict[str, Any] = CRITERIA, provenance: str = "synthetic"
) -> e6.Verdict:
    return judge_cpu(
        e, criteria, run_id="run-1", environment_id="env-synthetic", provenance=provenance
    )


def _has(verdict: e6.Verdict, text: str) -> bool:
    return any(text in r for r in verdict.reasons)


# ---------------------------------------------------------------- D69-05 judge


@pytest.mark.parametrize(
    ("trials", "why"),
    [
        ((_trial(0), _trial(0)), "reported as several trials"),  # one measurement twice
        ((_trial(0), _trial(0, measurement_id="m-copy")), "overlaps"),  # a copy, renamed
        (
            (_trial(0), _trial(1, window_start_ns=500_000_000, window_end_ns=1_500_000_000)),
            "overlaps",
        ),
        ((_trial(0), _trial(1, counter_series="other-cgroup")), "counter series"),
        (
            (
                _trial(0),
                _trial(
                    1, before=CpuCounters(0, 0, 0, 0), after=CpuCounters(950_000, 10, 5, 50_000)
                ),
            ),
            "went backwards between trials",
        ),
        ((_trial(0), _trial(1), _trial(2)), "only 2 approved"),
        ((_trial(0), _trial(1, measurement_id="")), "not an identified measurement"),
    ],
)
def test_d69_05_trials_are_distinct_chronological_measurements(trials: Any, why: str) -> None:
    verdict = _judge(_cpu(trials=trials))
    assert verdict.result == e6.FAIL
    assert _has(verdict, why), verdict.reasons


def test_d69_05_excessive_uncertainty_no_longer_admits_impossible_usage() -> None:
    """Before: a 1 s uncertainty on a 1 s window let 1.9 CPU-seconds pass
    a 1-CPU limit."""
    heavy = (_trial(0, usage_s=1.9), _trial(1, usage_s=1.9))
    wide = _cpu(uncertainty_ns=1_000_000_000, trials=heavy)
    verdict = _judge(wide)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "exceeds the approved limit")


def test_d69_05_the_multi_cpu_throttling_assumption_is_not_applied() -> None:
    """``throttled_usec`` above the wall-clock window is possible on several
    CPUs; the kernel semantics are a qualification prerequisite."""
    many = (_trial(0), _trial(1, after=CpuCounters(2_951_000, 130, 35, 3_101_000)))
    verdict = _judge(_cpu(trials=many))
    assert verdict.result == e6.PASS
    assert verdict.values["kernel_semantics"] == "unqualified"


def test_d69_05_provenance_is_the_trust_sources_not_the_criteria_label() -> None:
    assert _judge(_cpu(), provenance="real").result == e6.FAIL  # synthetic criteria, real run
    real_criteria = {**CRITERIA, "synthetic": False}
    verdict = _judge(_cpu(), real_criteria, provenance="synthetic")
    assert verdict.result == e6.PASS
    assert verdict.values["provenance"] == "synthetic"


def test_d69_05_counter_series_must_be_identified() -> None:
    assert _judge(_cpu(counter_series="")).result == e6.UNCONFIRMED


# ---------------------------------------------------------------- D69-05/06 in accept_e6


def test_d69_05_cpu_needs_formal_acceptance_even_with_real_criteria(tmp_path: Path) -> None:
    spec, evidence = cpu_run(tmp_path / "ds", {**CRITERIA, "synthetic": False})
    verdict = cases.accept_e6(spec, evidence, trust=TRUST)
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "only under formal acceptance")


def _swap(evidence: cases.RunEvidence, old: Any, *new: Any) -> tuple[Any, ...]:
    out: list[Any] = []
    for o in evidence.observations:
        out.extend(new if o is old else (o,))
    return reseal(out, TRUST)


def test_d69_05_an_unobserved_or_hidden_measurement_fails(tmp_path: Path) -> None:
    spec, evidence = cpu_run(tmp_path / "ds", CRITERIA)
    first = next(o for o in evidence.observations if o.kind == "cpu_trial")
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, observations=_swap(evidence, first)), trust=TRUST
    )
    assert verdict.result == e6.FAIL
    assert _has(verdict, "is not a trusted measurement")
    hidden = resign(first, TRUST, invocation_id="m-hidden")  # a third, unreported measurement
    verdict = cases.accept_e6(
        spec,
        dataclasses.replace(evidence, observations=_swap(evidence, first, first, hidden)),
        trust=TRUST,
    )
    assert verdict.result == e6.FAIL
    assert _has(verdict, "measurement m-hidden is not reported")


def test_d69_05_a_trial_changed_after_its_measurement_fails(tmp_path: Path) -> None:
    spec, evidence = cpu_run(tmp_path / "ds", CRITERIA)
    cpu = next(ix for ix in evidence.independents if ix.case_id == "RES-CPU")
    changed = dataclasses.replace(
        cpu.evidence, trials=(cpu.evidence.trials[0], _trial(1, usage_s=0.5))
    )
    bad = dataclasses.replace(cpu, evidence=changed)
    independents = tuple(bad if ix is cpu else ix for ix in evidence.independents)
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, independents=independents), trust=TRUST
    )
    assert verdict.result == e6.FAIL
    assert _has(verdict, "not the observed evidence")


def _iso_obs(evidence: cases.RunEvidence) -> Any:
    return next(
        o for o in evidence.observations if o.kind == "independent" and o.instance_id == "i-iso-nnp"
    )


def _second_iso(doc: dict[str, Any]) -> None:
    doc["cases"]["ISO-CAP"] = doc["cases"]["ISO-NNP"]
    doc["population"]["instances"].append(
        {"instance_id": "i-iso-cap", "case_id": "ISO-CAP", "category": "independent"}
    )


def test_d69_06_a_changed_wrapper_never_validates_the_old_evidence(tmp_path: Path) -> None:
    spec, evidence, _ = harness.population_run(tmp_path / "ds", change_doc=_second_iso)
    (iso,) = evidence.independents
    moved = dataclasses.replace(iso, instance_id="i-iso-cap", case_id="ISO-CAP")
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, independents=(moved,)), trust=TRUST
    )
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "i-iso-cap: no trusted observation")
    assert _has(verdict, "ISO-NNP was not executed")
    rerun = dataclasses.replace(iso, run_id="run-other")
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, independents=(rerun,)), trust=TRUST
    )
    assert verdict.result == e6.FAIL


@pytest.mark.parametrize(
    ("change", "result", "why"),
    [
        ({"complete": False}, e6.UNCONFIRMED, "not complete"),
        ({"case_id": "ISO-CAP"}, e6.FAIL, "of another case"),
        ({"evidence_digest": "0" * 64}, e6.FAIL, "not the observed evidence"),
    ],
)
def test_d69_06_the_observation_binds_case_completeness_and_data(
    tmp_path: Path, change: dict[str, Any], result: str, why: str
) -> None:
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    seen = _iso_obs(evidence)
    bad = resign(seen, TRUST, payload={**seen.payload, **change})
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, observations=_swap(evidence, seen, bad)), trust=TRUST
    )
    assert verdict.result == result
    assert _has(verdict, why), verdict.reasons


def test_d69_06_duplicate_or_stray_observations_fail(tmp_path: Path) -> None:
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    seen = _iso_obs(evidence)
    again = resign(seen, TRUST, invocation_id="inv-again")
    verdict = cases.accept_e6(
        spec,
        dataclasses.replace(evidence, observations=_swap(evidence, seen, seen, again)),
        trust=TRUST,
    )
    assert verdict.result == e6.FAIL
    assert _has(verdict, "observed more than once")
    stray = resign(seen, TRUST, invocation_id="inv-stray", instance_id="i-none")
    verdict = cases.accept_e6(
        spec,
        dataclasses.replace(evidence, observations=_swap(evidence, seen, seen, stray)),
        trust=TRUST,
    )
    assert verdict.result == e6.FAIL
    assert _has(verdict, "no approved instance")


# ---------------------------------------------------------------- bounded canonical form


def test_d70_canonical_forms_are_bounded() -> None:
    deep: Any = []
    for _ in range(100):
        deep = [deep]
    with pytest.raises(ObservationError):
        canonical(deep)
    cyclic: list[Any] = []
    cyclic.append(cyclic)
    with pytest.raises(ObservationError):
        canonical(cyclic)
    with pytest.raises(ObservationError):
        canonical(list(range(30_000)))
    with pytest.raises(ObservationError):
        canonical(object())
    with pytest.raises(ObservationError):
        canonical(float("nan"))
    expected = {"bytes_sha256": hashlib.sha256(b"secret-key").hexdigest(), "len": 10}
    assert canonical(b"secret-key") == expected
    assert "secret" not in str(canonical(b"secret-key"))


def test_d70_a_collector_refuses_an_oversized_payload(tmp_path: Path) -> None:
    spec, _, _ = harness.population_run(tmp_path / "ds")
    col = harness.collector(spec, lambda: 0)
    with pytest.raises(ObservationError):
        col.observe(
            "independent", invocation_id="i", status="completed", payload={"x": list(range(30_000))}
        )


# ---------------------------------------------------------------- §15E trusted launcher fixture


ANCHOR = trust.OwnerAnchor("anchor-synthetic", b"synthetic-owner-anchor-key-d70")


def _identity(spec: e6.RunSpec) -> TrustAnchor:
    approval = "f" * 40 if spec.execution_sha != "f" * 40 else "e" * 40  # V is never E
    return TrustAnchor(approval, spec.execution_sha, spec.digest)


def _granted(tmp_path: Path) -> tuple[e6.RunSpec, cases.RunEvidence, trust.LaunchGrant, Path]:
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    data = b'{"spec": "synthetic"}'
    (inputs / "runspec.json").write_bytes(data)
    os.chmod(inputs / "runspec.json", 0o444)
    grant = trust.SyntheticLauncher(ANCHOR).grant(_identity(spec), TRUST, {"runspec.json": data})
    return spec, evidence, grant, inputs


def test_d70_15e_a_real_anchor_cannot_be_constructed() -> None:
    with pytest.raises(trust.TrustError, match="E6_NO_TRUSTED_LAUNCHER"):
        trust.OwnerAnchor("anchor-real", b"x" * 32, synthetic=False)


def test_d70_15e_the_grant_is_verified_before_use(tmp_path: Path) -> None:
    _, _, grant, _ = _granted(tmp_path)
    trust.verify_grant(grant, ANCHOR)
    for changed in (
        dataclasses.replace(grant, spec_digest="0" * 64),
        dataclasses.replace(grant, provenance="real"),
        dataclasses.replace(grant, collector_id="c-other"),
    ):
        with pytest.raises(trust.TrustError):
            trust.verify_grant(changed, ANCHOR)
    other = trust.OwnerAnchor("anchor-synthetic", b"another-owner-anchor-key-d70")
    with pytest.raises(trust.TrustError):
        trust.verify_grant(grant, other)


def test_d70_15e_inputs_are_read_only_and_used_as_verified(tmp_path: Path) -> None:
    _, _, grant, inputs = _granted(tmp_path)
    assert trust.read_verified(inputs, "runspec.json", grant) == b'{"spec": "synthetic"}'
    with pytest.raises(trust.TrustError, match="not a granted input"):
        trust.read_verified(inputs, "other.json", grant)
    target = inputs / "runspec.json"
    os.chmod(target, 0o644)
    with pytest.raises(trust.TrustError, match="writable"):
        trust.read_verified(inputs, "runspec.json", grant)
    target.write_bytes(b'{"spec": "changed"}')
    os.chmod(target, 0o444)
    with pytest.raises(trust.TrustError, match="not the granted input"):
        trust.read_verified(inputs, "runspec.json", grant)
    os.chmod(target, 0o644)
    target.unlink()
    (inputs / "elsewhere").write_bytes(b'{"spec": "synthetic"}')
    os.chmod(inputs / "elsewhere", 0o444)
    target.symlink_to(inputs / "elsewhere")
    with pytest.raises(trust.TrustError, match="cannot be opened safely"):
        trust.read_verified(inputs, "runspec.json", grant)


def test_d70_15e_the_export_digest_is_retained_by_the_authority() -> None:
    ledger = trust.ExportLedger()
    ledger.retain("run-1", "d" * 64)
    assert ledger.check("run-1", "d" * 64)
    assert not ledger.check("run-1", "e" * 64)
    assert not ledger.check("run-2", "d" * 64)
    with pytest.raises(trust.TrustError):
        ledger.retain("run-1", "e" * 64)  # never replaced


def _bundle(
    spec: e6.RunSpec,
    evidence: cases.RunEvidence,
    grant: trust.LaunchGrant,
    ledger: trust.ExportLedger,
) -> trust.VerifiedRun:
    """D72 (D71-08): the authority's verified bundle; the synthetic replay
    stand-in returns the run's evidence and its acceptance verdict."""
    return trust.SyntheticLauncher(ANCHOR).verify_run(
        grant,
        ledger=ledger,
        run_id=spec.run_id,
        export_digest="d" * 64,
        verified_inputs=dict(grant.inputs),
        replay=lambda _digest: (evidence, cases.accept_e6(spec, evidence, trust=TRUST)),
    )


def test_d69_10_formal_acceptance_is_unavailable_and_refuses_bypasses(tmp_path: Path) -> None:
    spec, evidence, grant, _ = _granted(tmp_path)
    ledger = trust.ExportLedger()
    ledger.retain(spec.run_id, "d" * 64)
    bundle = _bundle(spec, evidence, grant, ledger)
    kw: dict[str, Any] = {"anchor": ANCHOR, "collector": TRUST, "ledger": ledger}
    verdict = trust.formal_acceptance(spec, bundle, **kw)
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "synthetic provenance never qualifies")
    assert verdict.values["qualifying"] is False
    forged = CollectorTrust(
        TRUST.collector_id, TRUST.key, "real", TRUST.session_id
    )  # not the granted collector
    assert trust.formal_acceptance(spec, bundle, **{**kw, "collector": forged}).result == e6.FAIL
    other_ledger = trust.ExportLedger()
    other_ledger.retain(spec.run_id, "e" * 64)
    assert (
        trust.formal_acceptance(spec, bundle, **{**kw, "ledger": other_ledger}).result
        == e6.UNCONFIRMED
    )
    legacy, _, _ = harness.synthetic_run(tmp_path / "legacy")
    assert trust.formal_acceptance(legacy, bundle, **kw).result == e6.FAIL
    g_other = dataclasses.replace(grant, mac="0" * 64)
    assert (
        trust.formal_acceptance(spec, dataclasses.replace(bundle, grant=g_other), **kw).result
        == e6.FAIL
    )


def test_d70_15e_a_real_provenance_grant_still_ends_at_no_trusted_launcher(tmp_path: Path) -> None:
    spec, evidence, _, _ = _granted(tmp_path)
    real = CollectorTrust(TRUST.collector_id, TRUST.key, "real", TRUST.session_id)
    grant = trust.SyntheticLauncher(ANCHOR).grant(_identity(spec), real, {})
    ledger = trust.ExportLedger()
    ledger.retain(spec.run_id, "d" * 64)
    verdict = trust.formal_acceptance(
        spec, _bundle(spec, evidence, grant, ledger), anchor=ANCHOR, collector=real, ledger=ledger
    )
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "E6_NO_TRUSTED_LAUNCHER")
    assert verdict.values["qualifying"] is False


def test_d70_15e_identity_inputs_stay_outside_the_evidence(tmp_path: Path) -> None:
    """Subject and authority are separate: the evidence carries no trust
    source and no key; acceptance takes them from the authority."""
    _, evidence, _, _ = _granted(tmp_path)
    fields = {f.name for f in dataclasses.fields(evidence)}
    assert "trust" not in fields
    assert "grant" not in fields
    for o in evidence.observations:
        assert TRUST.key not in repr(o).encode()
