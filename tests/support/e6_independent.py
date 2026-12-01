"""D68 (owner decision, Type C): receipt-independent executions and their
judges -- inbox, isolation, resource, diagnostic and DQ-8 cases that create
no Supervisor receipt. Each execution names its APPROVED case instance and
carries its ORIGINAL evidence; a ``Verdict`` is never evidence.

RES-3 (``judge_cpu``, D68-A4) checks the CPU evidence contract: the
configured quota and period, the approved workload, the approved finite
measurement window, before-and-after counters of usage and throttling per
trial, run and environment linkage, provenance and a conservative
uncertainty. The approved tolerance, workload and trial count come from the
instance's approved ``criteria``; without them the case is UNCONFIRMED
(blocked). Criteria marked ``synthetic`` are for synthetic tests only:
``accept_e6`` never lets them qualify (UNCONFIRMED). Configured restriction
and observed enforcement are reported apart. Nothing here claims an actual
CPU enforcement.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from support.e6_cases import DiagnosticSource, InboxFacts, judge_inbox, judge_isolation
from support.e6_evidence import (
    FAIL,
    PASS,
    UNCONFIRMED,
    Verdict,
    judge_noexec,
    judge_tmpfs_limit,
)

ISOLATION = frozenset(
    {
        "ISO-CAP",
        "ISO-NNP",
        "ISO-SECCOMP",
        "ISO-SOCKET",
        "ISO-NET",
        "ISO-HOST",
        "RES-PIDS",
        "RES-MEM",
    }
)


@dataclass(frozen=True)
class IndependentExecution:
    """One receipt-independent execution: its run, its approved case
    instance and case, and its original evidence."""

    run_id: str
    instance_id: str
    case_id: str
    evidence: Any


@dataclass(frozen=True)
class CpuCounters:
    usage_usec: int
    nr_periods: int
    nr_throttled: int
    throttled_usec: int


@dataclass(frozen=True)
class CpuTrial:
    workload_id: str
    window_start_ns: int
    window_end_ns: int
    before: CpuCounters
    after: CpuCounters


@dataclass(frozen=True)
class CpuEvidence:
    run_id: str
    environment_id: str
    provenance: str  # where the counters were read (e.g. the cgroup's cpu.stat)
    quota_us: int | None  # cpu.max quota ("max": None)
    period_us: int | None
    uncertainty_ns: int
    trials: tuple[CpuTrial, ...]


def _whole(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def judge_cpu(e: Any, criteria: Mapping[str, Any], *, run_id: str, environment_id: str) -> Verdict:
    """RES-3 (see the module). ``values``: ``configured`` (the restriction
    matches the approved limit), ``enforcement_observed`` and ``synthetic``."""
    if not isinstance(e, CpuEvidence):
        return Verdict(UNCONFIRMED, ("no CPU evidence",))
    if e.run_id != run_id or e.environment_id != environment_id:
        return Verdict(FAIL, ("the CPU evidence is of another run or environment",))
    provenance: object = e.provenance
    if not (isinstance(provenance, str) and provenance):
        return Verdict(UNCONFIRMED, ("the CPU evidence has no provenance",))
    if not _whole(e.uncertainty_ns) or e.uncertainty_ns < 0:
        return Verdict(FAIL, ("the uncertainty is not a non-negative integer",))
    needed = ("cpus", "workload_id", "window_ns", "tolerance", "trials")
    absent = [k for k in needed if k not in criteria]
    if absent:
        return Verdict(UNCONFIRMED, (f"blocked: no approved {', '.join(absent)}",))
    cpus, tolerance = criteria["cpus"], criteria["tolerance"]
    window, trials = criteria["window_ns"], criteria["trials"]
    if not (
        _number(cpus)
        and cpus > 0
        and _number(tolerance)
        and tolerance >= 0
        and _whole(window)
        and window > 0
        and _whole(trials)
        and trials >= 1
    ):
        return Verdict(FAIL, ("the approved CPU criteria are invalid",))
    quota, period = e.quota_us, e.period_us
    if not (_whole(quota) and _whole(period)):
        return Verdict(UNCONFIRMED, ("no configured CPU limit was observed",))
    if not (isinstance(quota, int) and isinstance(period, int)):  # for the type checker
        return Verdict(UNCONFIRMED, ("no configured CPU limit was observed",))
    if quota <= 0 or period <= 0:
        return Verdict(FAIL, ("the configured CPU limit is not a positive quota and period",))
    if quota * 1_000_000 != round(float(cpus) * 1_000_000) * period:
        return Verdict(FAIL, ("the configured restriction is not the approved limit",))
    if len(e.trials) < trials:
        return Verdict(UNCONFIRMED, (f"{len(e.trials)} trial(s), {trials} approved",))
    throttled_everywhere = True
    for i, t in enumerate(e.trials):
        counters = (t.before, t.after)
        if not all(isinstance(c, CpuCounters) for c in counters):
            return Verdict(FAIL, (f"trial {i}: no before-and-after counters",))
        values = [
            t.window_start_ns,
            t.window_end_ns,
            *(getattr(c, f) for c in counters for f in CpuCounters.__dataclass_fields__),
        ]
        if not all(_whole(v) and v >= 0 for v in values):
            return Verdict(FAIL, (f"trial {i}: a value is not a count",))
        if t.workload_id != criteria["workload_id"]:
            return Verdict(FAIL, (f"trial {i}: not the approved workload",))
        duration = t.window_end_ns - t.window_start_ns
        if duration <= 0 or abs(duration - window) > e.uncertainty_ns:
            return Verdict(FAIL, (f"trial {i}: not the approved finite window",))
        d = {
            f: getattr(t.after, f) - getattr(t.before, f) for f in CpuCounters.__dataclass_fields__
        }
        if any(v < 0 for v in d.values()):
            return Verdict(FAIL, (f"trial {i}: a counter went backwards",))
        if d["nr_throttled"] > d["nr_periods"]:
            return Verdict(FAIL, (f"trial {i}: more throttled periods than periods",))
        if d["throttled_usec"] * 1_000 > duration + e.uncertainty_ns:
            return Verdict(FAIL, (f"trial {i}: throttled longer than the window",))
        allowed_ns = float(cpus) * (duration + e.uncertainty_ns) * (1 + float(tolerance))
        if d["usage_usec"] * 1_000 > allowed_ns:
            return Verdict(FAIL, (f"trial {i}: usage above the approved limit and tolerance",))
        throttled_everywhere = throttled_everywhere and d["nr_throttled"] > 0
    values_out = {
        "configured": True,
        "enforcement_observed": throttled_everywhere,
        "synthetic": criteria.get("synthetic") is True,
    }
    if not throttled_everywhere:
        return Verdict(
            UNCONFIRMED, ("no throttling observed: the enforcement is not shown",), values_out
        )
    return Verdict(PASS, (), values_out)


def judge_independent(
    x: IndependentExecution,
    criteria: Mapping[str, Any],
    *,
    run_id: str,
    environment_id: str,
    diagnostic_binding: tuple[str, str] | None = None,
) -> Verdict:
    """The verdict of one receipt-independent execution from its ORIGINAL
    evidence; a supplied ``Verdict`` FAILS (it is a claim, not evidence)."""
    e = x.evidence
    if isinstance(e, Verdict):
        return Verdict(FAIL, ("a verdict is not original evidence",))
    if x.case_id == "IB-01":
        return (
            judge_inbox(e)
            if isinstance(e, InboxFacts)
            else Verdict(UNCONFIRMED, ("no inbox facts",))
        )
    if x.case_id in ISOLATION:
        if not isinstance(e, Mapping) or not all(isinstance(k, str) for k in e):
            return Verdict(UNCONFIRMED, ("no isolation facts",))
        return judge_isolation(x.case_id, {k: str(v) for k, v in e.items()})
    if x.case_id == "RES-CPU":
        return judge_cpu(e, criteria, run_id=run_id, environment_id=environment_id)
    if x.case_id == "DIAG-01":
        if not isinstance(e, DiagnosticSource):
            return Verdict(UNCONFIRMED, ("no diagnostic source",))
        if diagnostic_binding is not None and (e.record_id, e.scope) != diagnostic_binding:
            return Verdict(FAIL, ("the diagnostic source is not the approved collection",))
        if e.run_id != run_id:
            return Verdict(FAIL, ("the diagnostic source is of another run",))
        verdict = e.verify()
        if verdict.complete:
            return Verdict(PASS)
        return Verdict(UNCONFIRMED, tuple(verdict.problems[:5]) or ("incomplete",))
    if x.case_id in ("DQ-8-TMPFS", "DQ-8-NOEXEC"):
        if not isinstance(e, str):
            return Verdict(UNCONFIRMED, ("no diagnostic output",))
        if x.case_id == "DQ-8-NOEXEC":
            return judge_noexec(e)
        limit = criteria.get("limit_mib")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
            return Verdict(UNCONFIRMED, ("blocked: no approved tmpfs limit",))
        return judge_tmpfs_limit(e, limit_mib=limit)
    return Verdict(UNCONFIRMED, (f"no judge for {x.case_id}",))
