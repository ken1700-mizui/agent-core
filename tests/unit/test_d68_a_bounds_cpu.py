"""D68-A3 (approved run and finalization bounds in the immutable RunSpec)
and D68-A4 (the RES-3 CPU evidence contract). Every number here is an
explicitly SYNTHETIC value; nothing establishes a real-environment value or
claims an actual CPU enforcement."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support.e6_independent import (
    CpuCounters,
    CpuEvidence,
    CpuTrial,
    IndependentExecution,
    judge_cpu,
)
from support.e6_spec_fixture import spec_doc

# ---------------------------------------------------------------- A3 run bounds


def _load(doc: dict[str, Any]) -> e6.RunSpec:
    return e6.load_run_spec(
        doc, execution_sha=doc["execution_sha"], approved=frozenset({e6.spec_digest(doc)})
    )


def _doc(**bounds: Any) -> dict[str, Any]:
    return spec_doc(run_bounds=harness.run_bounds_doc(**bounds))


def test_d68_a3_the_run_bounds_are_part_of_the_approved_spec() -> None:
    spec = _load(_doc())
    assert spec.run_bounds is not None
    assert spec.run_bounds.finalization.category == "non_destructive"
    assert spec.run_bounds.finalization.case_id == "finalization"
    assert spec.run_bounds.external_protection == "required"
    assert spec_doc().get("run_bounds") is None
    assert _load(spec_doc()).run_bounds is None  # loads; the coordinator then refuses


@pytest.mark.parametrize(
    "change",
    [
        {"total_s": 1.0},  # smaller than preparation + cases + finalization
        {"total_s": float("nan")},
        {"preparation_s": -1},
        {"preparation_s": True},
        {"external_protection": "optional"},
        {"extra": 1},
    ],
)
def test_d68_a3_invalid_run_bounds_are_refused(change: dict[str, Any]) -> None:
    with pytest.raises(e6.BoundsError):
        _load(_doc(**change))


@pytest.mark.parametrize(
    "final",
    [
        {"category": "fault_injection"},  # a finalization creates no workload
        {"max_duration_s": 0},
        {"cleanup_reserve_s": 20.0},  # leaves no time
        {"max_operations": True},
        {"unknown": 1},
    ],
)
def test_d68_a3_an_invalid_finalization_bound_is_refused(final: dict[str, Any]) -> None:
    base = harness.run_bounds_doc()
    base["finalization"] = {**base["finalization"], **final}
    with pytest.raises(e6.BoundsError):
        _load(spec_doc(run_bounds=base))


def test_d68_a3_missing_finalization_is_refused() -> None:
    base = harness.run_bounds_doc()
    del base["finalization"]
    with pytest.raises(e6.BoundsError):
        _load(spec_doc(run_bounds=base))


def test_d68_a3_the_total_counts_every_approved_case_execution(tmp_path: Path) -> None:
    spec, _, _ = harness.population_run(tmp_path / "ds")
    assert spec.population is not None
    executions = e6.case_executions(spec.cases, spec.manifest, spec.population)
    assert sorted(executions) == ["C-01", "ISO-NNP", "J-01"]

    def tight(doc: dict[str, Any]) -> None:
        doc["run_bounds"]["total_s"] = 49.0  # 10 + 3 x 10 + 10 = 50 needed

    with pytest.raises(e6.BoundsError, match="smaller than its parts"):
        harness.population_run(tmp_path / "ds2", change_doc=tight)


def test_d68_a3_changed_run_bounds_are_detected() -> None:
    spec = _load(_doc())
    assert spec.run_bounds is not None
    object.__setattr__(spec, "run_bounds", dataclasses.replace(spec.run_bounds, total_s=10_000.0))
    with pytest.raises(e6.BoundsError):
        spec.verify_unchanged()


# ---------------------------------------------------------------- A4 CPU evidence contract

CRITERIA: dict[str, Any] = {
    "cpus": 1,
    "workload_id": "synthetic-cpu-hog",
    "window_ns": 1_000_000_000,
    "tolerance": 0.05,
    "trials": 2,
    "synthetic": True,
}


def _trial(usage_s: float = 0.95, throttled: int = 5, **kw: Any) -> CpuTrial:
    base: dict[str, Any] = {
        "workload_id": "synthetic-cpu-hog",
        "window_start_ns": 0,
        "window_end_ns": 1_000_000_000,
        "before": CpuCounters(1_000, 100, 10, 1_000),
        "after": CpuCounters(1_000 + int(usage_s * 1e6), 110, 10 + throttled, 51_000),
    }
    return CpuTrial(**{**base, **kw})


def _cpu(**kw: Any) -> CpuEvidence:
    base: dict[str, Any] = {
        "run_id": "run-1",
        "environment_id": "env-synthetic",
        "provenance": "synthetic cpu.stat of the sandbox cgroup",
        "quota_us": 100_000,
        "period_us": 100_000,
        "uncertainty_ns": 1_000_000,
        "trials": (_trial(), _trial()),
    }
    return CpuEvidence(**{**base, **kw})


def _judge(e: Any, criteria: dict[str, Any] = CRITERIA) -> e6.Verdict:
    return judge_cpu(e, criteria, run_id="run-1", environment_id="env-synthetic")


def test_d68_a4_a_complete_contract_passes_only_as_synthetic() -> None:
    verdict = _judge(_cpu())
    assert verdict.result == e6.PASS
    assert verdict.values == {"configured": True, "enforcement_observed": True, "synthetic": True}


@pytest.mark.parametrize("absent", ["cpus", "workload_id", "window_ns", "tolerance", "trials"])
def test_d68_a4_without_approved_criteria_it_is_blocked(absent: str) -> None:
    criteria = {k: v for k, v in CRITERIA.items() if k != absent}
    verdict = _judge(_cpu(), criteria)
    assert verdict.result == e6.UNCONFIRMED
    assert any("blocked" in r for r in verdict.reasons)


@pytest.mark.parametrize(
    ("evidence", "result"),
    [
        (_cpu(run_id="run-other"), e6.FAIL),
        (_cpu(environment_id="env-other"), e6.FAIL),
        (_cpu(provenance=""), e6.UNCONFIRMED),
        (_cpu(uncertainty_ns=-1), e6.FAIL),
        (_cpu(quota_us=None), e6.UNCONFIRMED),  # no configured restriction observed
        (_cpu(quota_us=200_000), e6.FAIL),  # configured, not the approved limit
        (_cpu(trials=(_trial(),)), e6.UNCONFIRMED),  # fewer trials than approved
        (_cpu(trials=(_trial(), _trial(workload_id="other"))), e6.FAIL),
        (_cpu(trials=(_trial(), _trial(window_end_ns=2_000_000_000))), e6.FAIL),
        (_cpu(trials=(_trial(), _trial(usage_s=1.2))), e6.FAIL),  # above limit + tolerance
        (
            _cpu(trials=(_trial(), _trial(after=CpuCounters(0, 110, 15, 51_000)))),
            e6.FAIL,  # a counter went backwards
        ),
        (_cpu(trials=(_trial(), _trial(throttled=20))), e6.FAIL),  # more than periods
        (_cpu(trials=(_trial(), _trial(throttled=0))), e6.UNCONFIRMED),  # not shown
        (_cpu(trials=(_trial(), _trial(window_start_ns=True))), e6.FAIL),
        ("CPU 1", e6.UNCONFIRMED),
    ],
)
def test_d68_a4_invalid_or_incomplete_evidence(evidence: Any, result: str) -> None:
    assert _judge(evidence).result == result


def test_d68_a4_invalid_approved_criteria_fail() -> None:
    assert _judge(_cpu(), {**CRITERIA, "tolerance": -0.1}).result == e6.FAIL
    assert _judge(_cpu(), {**CRITERIA, "trials": 0}).result == e6.FAIL


def _with_cpu(doc: dict[str, Any], criteria: dict[str, Any] | None) -> None:
    doc["cases"]["RES-CPU"] = doc["cases"]["ISO-NNP"]
    instance: dict[str, Any] = {
        "instance_id": "i-cpu",
        "case_id": "RES-CPU",
        "category": "independent",
    }
    if criteria is not None:
        instance["criteria"] = criteria
    doc["population"]["instances"].append(instance)


@pytest.mark.parametrize("criteria", [CRITERIA, None])
def test_d68_a4_accept_never_qualifies_cpu_without_approved_real_criteria(
    tmp_path: Path, criteria: dict[str, Any] | None
) -> None:
    spec, evidence, _ = harness.population_run(
        tmp_path / "ds", change_doc=lambda d: _with_cpu(d, criteria)
    )
    cpu = IndependentExecution(
        spec.run_id,
        "i-cpu",
        "RES-CPU",
        _cpu(run_id=spec.run_id, environment_id=spec.qualification.environment_id),
    )
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, independents=(*evidence.independents, cpu))
    )
    assert verdict.result == e6.UNCONFIRMED
    expected = "synthetic criteria never qualify" if criteria else "blocked"
    assert any(expected in r for r in verdict.reasons), verdict.reasons
