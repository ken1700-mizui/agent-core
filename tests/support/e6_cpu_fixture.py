"""D70 (D69-05): the synthetic CPU evidence fixture shared by the D68 and
D70 tests -- DISTINCT measurements: each trial its own measurement id,
window and counter readings on one counter series, in chronological order.
Synthetic numbers only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support.e6_independent import CpuCounters, CpuEvidence, CpuTrial, IndependentExecution

CRITERIA: dict[str, Any] = {
    "cpus": 1,
    "workload_id": "synthetic-cpu-hog",
    "window_ns": 1_000_000_000,
    "tolerance": 0.05,
    "trials": 2,
    "synthetic": True,
    "max_uncertainty_ns": 2_000_000,
}
SERIES = "synthetic-cgroup-1@boot-a"


def trial(i: int = 0, usage_s: float = 0.95, throttled: int = 5, **kw: Any) -> CpuTrial:
    start = i * 2_000_000_000
    usage0, periods0, throttled0, t_usec0 = 1_000 + i * 2_000_000, 100 + 20 * i, 10 + 20 * i, 1_000
    base: dict[str, Any] = {
        "workload_id": "synthetic-cpu-hog",
        "window_start_ns": start,
        "window_end_ns": start + 1_000_000_000,
        "before": CpuCounters(usage0, periods0, throttled0, t_usec0 + i * 100_000),
        "after": CpuCounters(
            usage0 + int(usage_s * 1e6), periods0 + 10, throttled0 + throttled, 51_000 + i * 100_000
        ),
        "measurement_id": f"m-{i}",
        "counter_series": SERIES,
    }
    return CpuTrial(**{**base, **kw})


def cpu(**kw: Any) -> CpuEvidence:
    base: dict[str, Any] = {
        "run_id": "run-1",
        "environment_id": "env-synthetic",
        "provenance": "synthetic cpu.stat of the sandbox cgroup",
        "quota_us": 100_000,
        "period_us": 100_000,
        "uncertainty_ns": 1_000_000,
        "trials": (trial(0), trial(1)),
        "counter_series": SERIES,
    }
    return CpuEvidence(**{**base, **kw})


def with_cpu(doc: dict[str, Any], criteria: dict[str, Any] | None) -> None:
    doc["cases"]["RES-CPU"] = doc["cases"]["ISO-NNP"]
    instance: dict[str, Any] = {
        "instance_id": "i-cpu",
        "case_id": "RES-CPU",
        "category": "independent",
    }
    if criteria is not None:
        instance["criteria"] = criteria
    doc["population"]["instances"].append(instance)


def cpu_run(
    where: Path, criteria: dict[str, Any] | None, **evidence: Any
) -> tuple[e6.RunSpec, cases.RunEvidence]:
    """The synthetic population run with a RES-CPU instance whose evidence
    (and each trial) the synthetic trusted collector observed."""

    def observe(col: Any, spec: e6.RunSpec) -> tuple[IndependentExecution, ...]:
        execution = IndependentExecution(
            spec.run_id,
            "i-cpu",
            "RES-CPU",
            cpu(run_id=spec.run_id, environment_id=spec.qualification.environment_id, **evidence),
        )
        harness.observe_independent(col, execution)
        return (execution,)

    spec, run_evidence, _ = harness.population_run(
        where, change_doc=lambda d: with_cpu(d, criteria), observe=observe
    )
    return spec, run_evidence
