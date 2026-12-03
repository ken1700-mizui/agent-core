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

from collections.abc import Iterable, Mapping
from typing import Any

from support.e6_evidence import FAIL, PASS, UNCONFIRMED, RunSpec, Verdict
from support.e6_observations import Observation, TrustedCollector

NS = 1_000_000_000
DISPOSITIONS = frozenset(
    {"clean", "ordinary_failure", "unsafe", "emergency", "incomplete_recovery"}
)


def observe_run(
    collector: TrustedCollector,
    *,
    start_s: float,
    now_s: float,
    total_s: float,
    finalization_s: float,
) -> Observation:
    """The run's approved bounds and the clock relation. D74 (D73-03): the
    run clock and the collector clock are read at ONE measurement point
    (``now_s`` and the collector's now), and the run's ORIGINAL start is
    recorded separately: the absolute deadline is start + total on the run
    clock, whenever this observation is made."""
    now = collector_ns(collector)
    return collector.observe(
        "lifecycle",
        invocation_id="lifecycle:run",
        status="completed",
        payload={
            "phase": "run",
            "run_start_ns": round(start_s * NS),
            "run_clock_now_ns": round(now_s * NS),
            "collector_now_ns": now,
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
    protection: dict[str, Any] | None = None,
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
            # D74 (D73-03): the protection as observed (arm, clean-up, disarm)
            "protection": dict(protection or {}),
            "reasons": [r[:200] for r in reasons][:20],
        },
        started_ns=started_ns,
        completed_ns=collector_ns(collector),
    )


def _int(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def expected_lifecycles(spec: RunSpec) -> set[str]:
    """D74 (D73-03): every protected lifecycle the APPROVED population
    requires (each fixed receipt, each receipt-creating attempt of a dynamic
    instance, each receipt-independent instance)."""
    assert spec.population is not None
    pop = spec.population
    out: set[str] = set()
    for inst in pop.instances.values():
        if inst.category == "fixed":
            out |= {f"case:{inst.case_id}/{r}" for r in inst.receipts}
        elif inst.category == "dynamic":
            out |= {
                f"case:{inst.case_id}/{a.bind_value}"
                for a in pop.slots_of(inst.instance_id)
                if a.side_effects == "receipt"
            }
        else:
            out.add(f"judged:{inst.instance_id}")
    return out


PHASES = frozenset({"case", "judged", "final_reading", "finalization"})


def _of_phase(name: str, phase: str) -> bool:
    """D76 (D75C-01): a lifecycle's name belongs to its phase."""
    if phase in ("case", "judged"):
        return name.startswith(f"{phase}:") and len(name) > len(phase) + 1
    return name == phase


def _finalization_order(
    fin: Observation, life: list[Observation], obs: list[Observation]
) -> list[str]:
    """D76 (D75C-05): the finalization follows EVERY case and judged
    execution, and the final reading of P1's journal -- its lifecycle and
    every final outcome it read -- lies within the finalization.

    D78 (D77-01): timestamps alone do not order records that a frozen or
    coarse clock stamps EQUAL. The authenticated record order (``seq``,
    numbered and signed by the collector) is checked as well: every final
    reading and final P1 outcome is recorded AFTER every case and judged
    lifecycle record and BEFORE the finalization's completion record; each
    final P1 outcome is recorded before its final reading's completion
    record (the reading reads it). Both checks hold, never either."""
    out: list[str] = []
    lo, hi = fin.started_ns, fin.completed_ns
    executions = [o for o in life if o.payload.get("phase") in ("case", "judged")]
    if any(o.completed_ns > lo for o in executions):
        out.append("the finalization started before every case and judged execution ended")
    readings = [o for o in life if o.payload.get("phase") == "final_reading"]
    outcomes = [o for o in obs if o.kind == "p1_outcome" and o.payload.get("final") is True]
    reads = readings + outcomes
    for o in reads:
        if not (lo <= o.started_ns <= o.completed_ns <= hi):
            out.append(
                f"observation {o.seq}: the final reading lies outside the finalization [{lo}, {hi}]"
            )
            break
    last_execution = max((o.seq for o in executions), default=None)
    for o in sorted(reads, key=lambda x: x.seq):
        if last_execution is not None and o.seq < last_execution:
            out.append(
                f"observation {o.seq}: the final reading is recorded before a case or judged "
                f"lifecycle record (observation {last_execution})"
            )
            break
    for o in sorted(reads, key=lambda x: x.seq):
        if o.seq > fin.seq:
            out.append(
                f"observation {o.seq}: the final reading is recorded after the finalization's "
                f"completion record (observation {fin.seq})"
            )
            break
    first_reading = min((o.seq for o in readings), default=None)
    for o in sorted(outcomes, key=lambda x: x.seq):
        if first_reading is not None and o.seq > first_reading:
            out.append(
                f"observation {o.seq}: the final P1 outcome is recorded after its final "
                f"reading's completion record (observation {first_reading})"
            )
            break
    return out


def _protection(o: Observation, contrary: list[str], missing: list[str]) -> None:
    """The lifecycle's protection from the ORIGINAL observation: a token,
    a known emergency state, armed within the lifecycle, cleaned up
    successfully BEFORE it was disarmed, disarmed within the lifecycle."""
    p = o.payload
    name = p.get("name")
    token, emergency = p.get("token"), p.get("emergency")
    if not (isinstance(token, str) and token):
        missing.append(f"lifecycle {name}: no protection token")
    if emergency is True:
        contrary.append(f"lifecycle {name}: the external stop fired")
    elif emergency is not False:
        missing.append(f"lifecycle {name}: the emergency state is unknown")
    prot = p.get("protection")
    prot = prot if isinstance(prot, Mapping) else {}
    if prot.get("token") != token:
        missing.append(f"lifecycle {name}: the protection is not the token's")
    armed, cleaned, disarmed = (
        _int(prot.get(k)) for k in ("armed_ns", "cleanup_ns", "disarmed_ns")
    )
    if armed is None or cleaned is None or disarmed is None:
        missing.append(f"lifecycle {name}: the protection interval is not observed")
        return
    if prot.get("cleanup_ok") is not True:
        missing.append(f"lifecycle {name}: the clean-up was not verified")
    if not (o.started_ns <= armed <= cleaned <= disarmed <= o.completed_ns):
        contrary.append(
            f"lifecycle {name}: the protection does not cover the clean-up before its disarm"
        )


def lifecycle_verdict(spec: RunSpec, observations: Iterable[Observation]) -> Verdict:
    """The run's lifecycle verdict from the trusted lifecycle observations
    (already verified as one sealed stream) and the approved spec. D74
    (D73-03): every lifecycle the approved population requires is observed
    exactly once, with its protection, token, emergency state and verified
    clean-up; the clock relation is read at one point and the ORIGINAL
    start fixes the absolute deadline; case lifecycles end by the work
    limit (the finalization reserve kept), the finalization by the
    deadline. Unknown or missing mandatory evidence is never PASS."""
    contrary: list[str] = []
    missing: list[str] = []
    obs = list(observations)
    life = [o for o in obs if o.kind == "lifecycle"]
    runs = [o for o in life if o.payload.get("phase") == "run"]
    values: dict[str, Any] = {"clock": "invalid"}
    if spec.run_bounds is None or spec.population is None:
        return Verdict(FAIL, ("no approved run bounds: the lifecycle cannot be judged",), values)
    if len(runs) != 1:
        return Verdict(FAIL, ("the run's bounds and clock relation are not observed once",), values)
    p = runs[0].payload
    keys = ("run_start_ns", "run_clock_now_ns", "collector_now_ns", "total_ns", "finalization_ns")
    start, run_now, coll_now, total, final = (_int(p.get(k)) for k in keys)
    if start is None or run_now is None or coll_now is None or total is None or final is None:
        return Verdict(FAIL, ("invalid clock evidence: the relation is not complete",), values)
    if min(start, run_now, coll_now, total, final) < 0 or run_now < start:
        return Verdict(FAIL, ("invalid clock evidence: incoherent times",), values)
    bounds = spec.run_bounds
    if total != round(bounds.total_s * NS) or final != round(
        bounds.finalization.max_duration_s * NS
    ):
        return Verdict(FAIL, ("the observed run bounds are not the approved ones",), values)
    if not 0 < final < total:
        return Verdict(FAIL, ("invalid clock evidence: incoherent bounds",), values)
    offset = coll_now - run_now  # collector clock = run clock + offset
    begin, deadline = start + offset, start + offset + total  # on the collector's clock
    work_limit = deadline - final
    for o in obs:
        if o.kind != "seal" and (o.started_ns < begin or o.completed_ns > deadline):
            contrary.append(
                f"invalid clock evidence or deadline overrun: observation {o.seq} lies "
                f"outside the run [{begin}, {deadline}]"
            )
            break
    values["clock"] = "validated" if not contrary else "invalid"
    values["clock_offset_ns"] = offset
    expected = expected_lifecycles(spec)
    seen: dict[str, int] = {}
    tokens: dict[str, str] = {}
    for o in life:
        phase = o.payload.get("phase")
        if phase == "run":
            continue
        name = str(o.payload.get("name"))
        # D76 (D75C-01): only the approved phases, each name of its phase,
        # and a coherent interval -- an unknown or relabelled lifecycle is
        # never PASS (it would otherwise escape every phase-bound check)
        if phase not in PHASES:
            contrary.append(f"lifecycle {name}: {phase!r} is not an approved lifecycle phase")
        elif not _of_phase(name, phase):
            contrary.append(f"lifecycle {name}: the name is not of its phase {phase!r}")
        if o.started_ns > o.completed_ns:
            contrary.append(f"lifecycle {name}: an inverted interval")
        d = o.payload.get("disposition")
        seen[name] = seen.get(name, 0) + 1
        if d not in DISPOSITIONS:
            contrary.append(f"lifecycle {name}: no known disposition")
        elif d == "emergency":
            contrary.append(f"lifecycle {name}: the external stop fired")
        elif d != "clean":
            missing.append(f"lifecycle {name}: {d}")
        if o.status != "completed" and d == "clean":
            missing.append(f"lifecycle {name}: not completed ({o.status})")
        if phase in ("case", "judged", "finalization"):
            _protection(o, contrary, missing)
            token = o.payload.get("token")
            if isinstance(token, str) and token:
                if token in tokens:
                    contrary.append(f"lifecycle {name}: token shared with {tokens[token]}")
                tokens[token] = name
        if phase in ("case", "judged") and o.completed_ns > work_limit:
            contrary.append(f"lifecycle {name}: ended after the work limit (the reserve)")
        if phase == "finalization" and o.started_ns + final > deadline:
            contrary.append("the finalization started too late to end by the deadline")
        if phase in ("case", "judged") and name not in expected:
            contrary.append(f"lifecycle {name}: not of the approved population")
    for name in sorted(expected):
        if seen.get(name, 0) == 0:
            missing.append(f"lifecycle {name}: not observed")
    contrary.extend(f"lifecycle {n}: observed {c} times" for n, c in sorted(seen.items()) if c > 1)
    finals = [o for o in life if o.payload.get("phase") == "finalization"]
    readings = [o for o in life if o.payload.get("phase") == "final_reading"]
    if len(finals) != 1:
        missing.append("the finalization is not observed started and completed once")
    elif finals[0].completed_ns > deadline:
        contrary.append("the finalization ended after the run's absolute end")
    if len(readings) != 1:
        missing.append("the final reading of P1's journal is not observed once")
    elif readings[0].status != "completed" and readings[0].payload.get("disposition") == "clean":
        missing.append("the final reading of P1's journal did not complete")
    if len(finals) == 1:
        contrary.extend(_finalization_order(finals[0], life, obs))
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
