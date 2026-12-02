"""D70-A §16: systematic verification of the shared acceptance by bounded,
deterministic mutations of ONE valid baseline (the mixed fixed/dynamic
synthetic run: J-01, C-01, two FC-08 receipts, a refused and an admitted
probe, ISO-NNP), and combined failures.

Properties checked over every mutation of a family (never a sample):
removing evidence never PASSES; a duplicate never satisfies more (it FAILS,
except an identical re-reading of the same journal entry, which changes
nothing); a substituted identity or binding FAILS; reordering cannot select
a favourable result; an interrupted or unknown operation is never PASS;
nothing unauthenticated becomes authorized; reported completeness never
stands for missing evidence. No assertion is weakened to fit a result."""

from __future__ import annotations

import dataclasses
import itertools
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support.e6_observations import CollectorTrust, Observation, reseal, resign

TRUST = harness.SYNTHETIC_TRUST


@pytest.fixture(scope="module")
def base(tmp_path_factory: pytest.TempPathFactory) -> tuple[e6.RunSpec, cases.RunEvidence]:
    spec, evidence, _ = harness.population_run(tmp_path_factory.mktemp("d70") / "ds", dynamic=2)
    assert cases.accept_e6(spec, evidence, trust=TRUST).result == e6.PASS
    return spec, evidence


def _verdict(spec: e6.RunSpec, evidence: cases.RunEvidence, **changes: Any) -> e6.Verdict:
    return cases.accept_e6(spec, dataclasses.replace(evidence, **changes), trust=TRUST)


def _body(evidence: cases.RunEvidence) -> list[Observation]:
    return [o for o in evidence.observations if o.kind != "seal"]


def _check(results: list[tuple[str, e6.Verdict]], allowed: set[str]) -> None:
    bad = [(name, v.result, v.reasons[:2]) for name, v in results if v.result not in allowed]
    assert not bad, bad


# ---------------------------------------------------------------- removal


def test_d70_removing_any_observation_never_passes(base: Any) -> None:
    spec, evidence = base
    out = []
    for i, o in enumerate(evidence.observations):
        raw = evidence.observations[:i] + evidence.observations[i + 1 :]
        out.append((f"raw-{i}-{o.kind}", _verdict(spec, evidence, observations=raw)))
        if o.kind != "seal":
            sealed = reseal([p for p in evidence.observations if p is not o], TRUST)
            out.append((f"resealed-{i}-{o.kind}", _verdict(spec, evidence, observations=sealed)))
    assert len(out) == 2 * len(evidence.observations) - 1
    _check(out, {e6.FAIL, e6.UNCONFIRMED})


def test_d70_removing_any_execution_independent_or_trace_never_passes(base: Any) -> None:
    spec, evidence = base
    out = []
    for field in ("executions", "independents", "traces"):
        items = getattr(evidence, field)
        for i in range(len(items)):
            out.append(
                (f"{field}-{i}", _verdict(spec, evidence, **{field: items[:i] + items[i + 1 :]}))
            )
    assert len(out) == len(evidence.executions) + len(evidence.independents) + len(evidence.traces)
    _check(out, {e6.FAIL, e6.UNCONFIRMED})


# ---------------------------------------------------------------- duplication


def test_d70_a_duplicate_never_satisfies_more(base: Any) -> None:
    spec, evidence = base
    baseline = _verdict(spec, evidence).result
    out_fail: list[tuple[str, e6.Verdict]] = []
    out_same: list[tuple[str, e6.Verdict]] = []
    for i, o in enumerate(_body(evidence)):
        raw = (*evidence.observations, o)
        out_fail.append((f"raw-{i}", _verdict(spec, evidence, observations=raw)))
        again = resign(o, TRUST, invocation_id=f"{o.invocation_id}-again")
        sealed = reseal([*_body(evidence), again, evidence.observations[-1]], TRUST)
        v = _verdict(spec, evidence, observations=sealed)
        # an identical re-reading of one journal entry adds nothing
        (out_same if o.kind == "p1_outcome" else out_fail).append((f"again-{i}-{o.kind}", v))
    _check(out_fail, {e6.FAIL})
    assert all(v.result == baseline for _, v in out_same), out_same
    for field in ("executions", "independents"):
        for i, item in enumerate(getattr(evidence, field)):
            v = _verdict(spec, evidence, **{field: (*getattr(evidence, field), item)})
            assert v.result == e6.FAIL, (field, i, v.reasons[:2])


# ---------------------------------------------------------------- substitution


@pytest.mark.parametrize(
    "change",
    [
        {"run_id": "run-other"},
        {"environment_id": "env-other"},
        {"spec_digest": "0" * 64},
        {"record_id": "record-other"},
    ],
)
def test_d70_any_observation_of_another_binding_fails(base: Any, change: dict[str, Any]) -> None:
    spec, evidence = base
    out = []
    for i, o in enumerate(_body(evidence)):
        stream = reseal(
            [resign(p, TRUST, **change) if p is o else p for p in evidence.observations], TRUST
        )
        out.append((f"{i}-{o.kind}", _verdict(spec, evidence, observations=stream)))
    _check(out, {e6.FAIL})


def test_d70_any_changed_operation_or_reused_invocation_fails(base: Any) -> None:
    spec, evidence = base
    ops = [o for o in _body(evidence) if o.kind == "operation"]
    out = []
    for o in ops:
        other = "register" if o.operation != "register" else "reserve"
        stream = reseal(
            [resign(p, TRUST, operation=other) if p is o else p for p in evidence.observations],
            TRUST,
        )
        out.append((f"op-{o.slot_id}", _verdict(spec, evidence, observations=stream)))
    body = _body(evidence)
    for a, b in itertools.permutations(range(len(body)), 2):
        if a > b:
            continue
        reused = resign(body[b], TRUST, invocation_id=body[a].invocation_id)
        stream = reseal([reused if p is body[b] else p for p in evidence.observations], TRUST)
        out.append((f"reuse-{a}-{b}", _verdict(spec, evidence, observations=stream)))
    _check(out, {e6.FAIL})


def test_d70_any_substituted_execution_fails(base: Any) -> None:
    spec, evidence = base
    out = []
    for i, x in enumerate(evidence.executions):
        for change in ({"run_id": "run-other"}, {"instance_id": "i-none"}, {"receipt": "rcp-none"}):
            bad = dataclasses.replace(x, **change)
            executions = tuple(bad if e is x else e for e in evidence.executions)
            out.append((f"{i}-{change}", _verdict(spec, evidence, executions=executions)))
    _check(out, {e6.FAIL})


# ---------------------------------------------------------------- order, interruption, trust


def test_d70_reordering_never_selects_a_favourable_result(base: Any) -> None:
    spec, evidence = base
    body = _body(evidence)
    seal = evidence.observations[-1]
    reversed_stream = reseal([*reversed(body), seal], TRUST)
    assert _verdict(spec, evidence, observations=reversed_stream).result != e6.PASS
    # a contradiction in the journal FAILS whichever reading comes first
    reading = next(o for o in body if o.kind == "p1_outcome")
    released = resign(
        reading,
        TRUST,
        invocation_id="inv-conflict",
        payload={**reading.payload, "reservation_state": "RELEASED"},
    )
    results = set()
    for position in range(len(body) + 1):
        if any(o.kind == "operation" for o in body[position:]):
            continue  # a final reading must follow the operations
        order = [*body[:position], released, *body[position:]]
        results.add(_verdict(spec, evidence, observations=reseal([*order, seal], TRUST)).result)
    assert results == {e6.FAIL}


@pytest.mark.parametrize("status", ["interrupted", "unknown", "not_started"])
def test_d70_an_interrupted_operation_is_never_pass(base: Any, status: str) -> None:
    spec, evidence = base
    out = []
    for o in (p for p in _body(evidence) if p.kind == "operation"):
        stream = reseal(
            [resign(p, TRUST, status=status) if p is o else p for p in evidence.observations], TRUST
        )
        out.append((o.slot_id, _verdict(spec, evidence, observations=stream)))
    _check(out, {e6.FAIL, e6.UNCONFIRMED})


def test_d70_nothing_unauthenticated_becomes_authorized(base: Any) -> None:
    spec, evidence = base
    other = CollectorTrust(
        TRUST.collector_id, b"a-different-synthetic-key", "synthetic", TRUST.session_id
    )
    assert cases.accept_e6(spec, evidence, trust=other).result == e6.FAIL
    assert cases.accept_e6(spec, evidence).result == e6.UNCONFIRMED
    out = []
    for i, o in enumerate(_body(evidence)):
        forged = dataclasses.replace(o, status="admitted" if o.status != "admitted" else "refused")
        stream = tuple(forged if p is o else p for p in evidence.observations)
        out.append((f"{i}", _verdict(spec, evidence, observations=stream)))
    _check(out, {e6.FAIL})


# ---------------------------------------------------------------- combined failures


def test_d70_combined_failures_never_pass(base: Any, tmp_path: Path) -> None:
    spec, evidence = base
    body = _body(evidence)
    seal = evidence.observations[-1]
    reading = next(o for o in body if o.kind == "p1_outcome")
    conflict = resign(
        reading,
        TRUST,
        invocation_id="inv-c",
        payload={**reading.payload, "reservation_state": "RELEASED"},
    )
    duplicate_and_contradictory = reseal([*body, reading, conflict, seal], TRUST)
    v = _verdict(spec, evidence, observations=duplicate_and_contradictory)
    assert v.result == e6.FAIL
    cleanup = next(o for o in body if o.kind == "cleanup")
    op = next(o for o in body if o.kind == "operation" and o.slot_id == "s-fc08-0")
    interrupted = resign(op, TRUST, status="interrupted")
    partial_and_missing = reseal(
        [interrupted if p is op else p for p in body if p is not cleanup] + [seal], TRUST
    )
    assert _verdict(spec, evidence, observations=partial_and_missing).result != e6.PASS

    def admitted_refusal(doc: dict[str, Any]) -> None:
        slot = doc["population"]["allocations"][1]
        slot.update(expect="refused", side_effects="none", population_expect=None, cleanup="none")

    spec2, ev2, _ = harness.population_run(tmp_path / "ds", change_doc=admitted_refusal)
    without_cleanup = reseal([o for o in ev2.observations if o.kind != "cleanup"], TRUST)
    v = cases.accept_e6(spec2, dataclasses.replace(ev2, observations=without_cleanup), trust=TRUST)
    assert v.result == e6.FAIL  # unexpected admission + cleanup evidence missing


def test_d70_reported_completeness_never_stands_for_evidence(base: Any) -> None:
    spec, evidence = base
    seen = next(o for o in _body(evidence) if o.kind == "independent")
    (iso,) = evidence.independents
    changed = dataclasses.replace(iso, evidence={"NoNewPrivs": "1", "extra": "x"})
    v = _verdict(spec, evidence, independents=(changed,))
    assert v.result == e6.FAIL  # the observation said complete, of other data
    *body, seal = evidence.observations
    shortened = (
        *body[:-1],
        resign(seal, TRUST, seq=len(body) - 1, payload={"count": len(body) - 1}),
    )
    assert _verdict(spec, evidence, observations=shortened).result != e6.PASS
    assert seen.payload["complete"] is True
