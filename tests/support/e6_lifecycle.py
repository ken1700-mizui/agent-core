"""D72 (D71-04, D71-05): the WHOLE-RUN lifecycle as original evidence.

The coordinator's protected lifecycles (each case, each receipt-independent
execution, the final reading of P1's journal, the finalization) and the
run's approved bounds with the relation between the run's clock and the
collector's clock are observed by the trusted collector ("lifecycle"
observations, sealed with the rest of the stream). ``lifecycle_verdict``
derives the run's lifecycle verdict from THOSE observations and the
approved spec alone -- never from a submitted report -- and
``whole_run_verdict`` combines it with the case acceptance:

- the bounds must be the approved ones and the clock relation coherent
  (start + total = end, end - finalization = work limit); every observed
  time must lie between the collector's start and the run's absolute end.
  Missing or incoherent clock evidence is invalid (FAIL), never assumed;
- every lifecycle must be observed with its disposition; an emergency is
  FAIL, an unsafe, unconfirmed or incomplete recovery is UNCONFIRMED, an
  ordinary failure is UNCONFIRMED;
- the finalization must be observed started and completed, clean; the
  final reading must be completed (or explicitly not applicable: no cost
  obligation).

Integrity, completeness and authenticity stay the export's and the stream's
checks; this is execution correctness only."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from support.e6_evidence import FAIL, PASS, UNCONFIRMED, RunSpec, Verdict
from support.e6_observations import Observation, TrustedCollector

NS = 1_000_000_000
DISPOSITIONS = frozenset(
    {"clean", "ordinary_failure", "unsafe", "emergency", "incomplete_recovery"}
)


def observe_run(
    collector: TrustedCollector, *, start_s: float, total_s: float, finalization_s: float
) -> Observation:
    """The run's approved bounds and the clock relation at its start."""
    now = collector_ns(collector)
    return collector.observe(
        "lifecycle",
        invocation_id="lifecycle:run",
        status="completed",
        payload={
            "phase": "run",
            "run_clock_start_ns": round(start_s * NS),
            "collector_start_ns": now,
            "total_ns": round(total_s * NS),
            "finalization_ns": round(finalization_s * NS),
        },
        started_ns=now,
        completed_ns=now,
    )


def collector_ns(collector: TrustedCollector) -> int:
    return int(collector._clock())  # the collector's own clock (the trusted side's)


def observe_lifecycle(
    collector: TrustedCollector,
    name: str,
    *,
    phase: str,
    disposition: str,
    token: str | None,
    emergency: bool | None,
    started_ns: int,
    reasons: Iterable[str] = (),
    status: str = "completed",
) -> Observation:
    return collector.observe(
        "lifecycle",
        invocation_id=f"lifecycle:{name}",
        status=status,
        payload={
            "phase": phase,
            "name": name,
            "disposition": disposition,
            "token": token,
            "emergency": emergency,
            "reasons": [r[:200] for r in reasons][:20],
        },
        started_ns=started_ns,
        completed_ns=collector_ns(collector),
    )


def _int(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def lifecycle_verdict(spec: RunSpec, observations: Iterable[Observation]) -> Verdict:
    """The run's lifecycle verdict from the trusted lifecycle observations
    (already verified as one sealed stream) and the approved spec."""
    contrary: list[str] = []
    missing: list[str] = []
    obs = list(observations)
    life = [o for o in obs if o.kind == "lifecycle"]
    runs = [o for o in life if o.payload.get("phase") == "run"]
    values: dict[str, Any] = {"clock": "invalid"}
    if spec.run_bounds is None:
        return Verdict(FAIL, ("no approved run bounds: the lifecycle cannot be judged",), values)
    if len(runs) != 1:
        return Verdict(FAIL, ("the run's bounds and clock relation are not observed once",), values)
    p = runs[0].payload
    start, cstart = _int(p.get("run_clock_start_ns")), _int(p.get("collector_start_ns"))
    total, final = _int(p.get("total_ns")), _int(p.get("finalization_ns"))
    bounds = spec.run_bounds
    if start is None or cstart is None or total is None or final is None:
        return Verdict(FAIL, ("invalid clock evidence: the relation is not complete",), values)
    if min(start, cstart, total, final) < 0:
        return Verdict(FAIL, ("invalid clock evidence: a negative time",), values)
    if total != round(bounds.total_s * NS) or final != round(
        bounds.finalization.max_duration_s * NS
    ):
        return Verdict(FAIL, ("the observed run bounds are not the approved ones",), values)
    if not 0 < final < total:
        return Verdict(FAIL, ("invalid clock evidence: incoherent bounds",), values)
    end = cstart + total  # the run's absolute end on the collector's clock
    for o in obs:
        if o.kind == "seal":
            continue
        if o.started_ns < cstart or o.completed_ns > end:
            contrary.append(
                f"invalid clock evidence: observation {o.seq} lies outside the run "
                f"[{cstart}, {end}]"
            )
            break
    values["clock"] = "validated" if not contrary else "invalid"
    values["clock_offset_ns"] = cstart - start
    finals = [o for o in life if o.payload.get("phase") == "finalization"]
    readings = [o for o in life if o.payload.get("phase") == "final_reading"]
    for o in life:
        if o.payload.get("phase") == "run":
            continue
        d = o.payload.get("disposition")
        name = o.payload.get("name")
        if d not in DISPOSITIONS:
            contrary.append(f"lifecycle {name}: no known disposition")
        elif d == "emergency" or o.payload.get("emergency") is True:
            contrary.append(f"lifecycle {name}: the external stop fired")
        elif d != "clean":
            missing.append(f"lifecycle {name}: {d}")
        if o.status != "completed" and d == "clean":
            missing.append(f"lifecycle {name}: not completed ({o.status})")
    if len(finals) != 1:
        missing.append("the finalization is not observed started and completed once")
    elif finals[0].completed_ns > end:
        contrary.append("the finalization ended after the run's absolute end")
    if len(readings) != 1:
        missing.append("the final reading of P1's journal is not observed once")
    elif readings[0].status != "completed" and readings[0].payload.get("disposition") == "clean":
        missing.append("the final reading of P1's journal did not complete")
    if contrary:
        return Verdict(FAIL, tuple(contrary + missing), values)
    if missing:
        return Verdict(UNCONFIRMED, tuple(missing), values)
    return Verdict(PASS, (), values)


def whole_run_verdict(case: Verdict, lifecycle: Verdict) -> Verdict:
    """FAIL when either is FAIL; PASS only when both are PASS."""
    values = {"case": case.result, "lifecycle": lifecycle.result, **dict(lifecycle.values)}
    reasons = (*case.reasons, *lifecycle.reasons)
    if FAIL in (case.result, lifecycle.result):
        return Verdict(FAIL, reasons, values)
    if case.result == PASS and lifecycle.result == PASS:
        return Verdict(PASS, (), values)
    return Verdict(UNCONFIRMED, reasons, values)
