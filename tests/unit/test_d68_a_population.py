"""D68-A1/A2: the approved three-category population (fixed receipts,
bounded dynamic allocations, receipt-independent executions) in the
immutable RunSpec and in ``accept_e6`` itself. Synthetic records and the
real supervisor over fake cgroups only; every negative goes through the
direct acceptance entry point (the coordinator is not the only defence)."""

from __future__ import annotations

import copy
import dataclasses
import tempfile
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support.e6_cases import AllocationObservation, CaseExecution, P1Outcome
from support.e6_independent import IndependentExecution
from support.e6_observations import Observation, TrustedCollector, digest, reseal, resign
from support.e6_p1_journal import reading_of, reconstruct
from support.e6_spec_fixture import spec_doc

# D70: the D68 tests below run under the CURRENT contract: the observations
# are the synthetic trusted collector's (signed, sealed), never caller
# claims; each changed expectation is recorded in D70_D69_CORRECTIONS.md.
TRUST = harness.SYNTHETIC_TRUST


def _p1() -> harness.SyntheticP1:
    """D72 (D71-06): ONE real synthetic P1 journal (an attempt consumed and
    recovered: OUTCOME_UNKNOWN, UNKNOWN) shared by the unit tests below; its
    final snapshot is what acceptance rebuilds the outcome from."""
    found = _P1.get("p1")
    if found is None:
        where = Path(tempfile.mkdtemp(prefix="d68-p1-"))
        found = harness.SyntheticP1.make(where / "p1", 1)
        _P1["p1"] = found
        _P1["snap"] = found.snapshot(where / "p1-final.db")
        found.close()  # D76: only its attempts and snapshot are used after this
    return found


_P1: dict[str, Any] = {}
A_DYN = _p1().attempts[0]


def _accept(tmp_path: Path, change_doc: Any = None, **evidence_changes: Any) -> e6.Verdict:
    spec, evidence, _ = harness.population_run(tmp_path / "ds", change_doc=change_doc)
    return cases.accept_e6(spec, dataclasses.replace(evidence, **evidence_changes), trust=TRUST)


def _has(verdict: e6.Verdict, text: str) -> bool:
    return any(text in r for r in verdict.reasons)


# ---------------------------------------------------------------- the positive run


def test_d68_the_three_category_population_is_accepted(tmp_path: Path) -> None:
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    assert spec.population is not None
    assert {i.category for i in spec.population.instances.values()} == {"fixed", "independent"}
    verdict = cases.accept_e6(spec, evidence, trust=TRUST)
    assert verdict.result == e6.PASS
    assert verdict.values == {"mode": "current", "provenance": "synthetic", "qualifying": False}


def test_d68_a_spec_without_population_keeps_the_d67_behaviour(tmp_path: Path) -> None:
    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    assert spec.population is None
    assert cases.accept_e6(spec, evidence).result == e6.PASS
    obs = AllocationObservation(spec.run_id, "s", "reserve", "during_stop", True, 0, 0)
    verdict = cases.accept_e6(spec, dataclasses.replace(evidence, allocations=(obs,)))
    assert verdict.result == e6.FAIL  # no allocation without an approved population


# ---------------------------------------------------------------- the approved spec


def _pop_doc() -> dict[str, Any]:
    return {
        **spec_doc(
            cases={
                "J-01": dict(spec_doc()["cases"]["FC-01"], category="non_destructive"),
                "FC-08": spec_doc()["cases"]["FC-01"],
                "ISO-NNP": dict(spec_doc()["cases"]["FC-01"], category="non_destructive"),
            },
            manifest={
                "record_id": "rec-1",
                "receipts": {
                    "r1": {"attempt_id": "a1", "case_id": "J-01", "expect": "deadline_stop"}
                },
            },
        ),
        "population": {
            "instances": [
                {
                    "instance_id": "i-j01",
                    "case_id": "J-01",
                    "category": "fixed",
                    "receipts": ["r1"],
                    "max_allocations": 0,
                },
                {
                    "instance_id": "i-fc08",
                    "case_id": "FC-08",
                    "category": "dynamic",
                    "max_allocations": 1,
                },
                {"instance_id": "i-iso", "case_id": "ISO-NNP", "category": "independent"},
            ],
            "allocations": [copy.deepcopy(DYNAMIC_SLOT)],
        },
        "run_bounds": harness.run_bounds_doc(),
    }


DYNAMIC_SLOT: dict[str, Any] = {
    "slot_id": "s-fc08",
    "instance_id": "i-fc08",
    "bind": {"attempt_id": A_DYN},
    "operation": "sandbox_run",
    "phase": "execution",
    "expect": "admitted",
    "mode": "mandatory",
    "side_effects": "receipt",
    "population_expect": "fault_case",
    "cleanup": "cost_retained",
    "required_evidence": ["p1_outcome_unknown", "basis"],
}


def _load(doc: dict[str, Any]) -> e6.RunSpec:
    return e6.load_run_spec(
        doc, execution_sha=doc["execution_sha"], approved=frozenset({e6.spec_digest(doc)})
    )


def test_d68_a_valid_population_loads() -> None:
    spec = _load(_pop_doc())
    assert spec.population is not None
    assert spec.population.allocations["s-fc08"].bind_kind == "attempt_id"
    assert spec.run_bounds is not None


def _instances(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return doc["population"]["instances"]  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    "change",
    [
        lambda d: _instances(d)[0].update(category="independent"),  # J-01 is fixed
        lambda d: _instances(d)[1].update(category="fixed", receipts=["r1"]),  # FC-08 dynamic
        lambda d: _instances(d)[2].update(category="fixed"),  # ISO-NNP is independent
        lambda d: _instances(d).append(dict(_instances(d)[2])),  # duplicate instance id
        lambda d: d["population"]["allocations"].append(dict(DYNAMIC_SLOT)),  # duplicate slot
        lambda d: _instances(d)[0].update(receipts=[]),  # a fixed instance without receipt
        lambda d: _instances(d)[0].update(receipts=["r-unknown"]),
        lambda d: _instances(d)[1].update(max_allocations=2),  # not its slots
        lambda d: d["population"]["allocations"][0].update(bind={"attempt_id": "a1"}),
        lambda d: d["population"]["allocations"][0].update(bind={"receipt_id": "r1"}),
        lambda d: d["population"]["allocations"][0].update(bind={}),
        lambda d: d["population"]["allocations"][0].update(mode="conditional"),  # no mandatory
        lambda d: d["population"]["allocations"][0].update(expect="refused"),
        lambda d: d["population"]["allocations"][0].update(population_expect=None),
        lambda d: d["population"]["allocations"][0].update(phase="whenever"),
        lambda d: d["population"]["allocations"][0].update(extra=1),
        lambda d: d["population"]["allocations"][0].update(instance_id="i-iso"),
        lambda d: d["population"]["allocations"][0].update(instance_id="i-none"),
        lambda d: d["population"].update(extra=[]),
        lambda d: _instances(d)[2].update(criteria={"unknown": 1}),
        lambda d: _instances(d).pop(0),  # a manifest receipt in no instance
    ],
)
def test_d68_a_a_malformed_population_is_refused(change: Any) -> None:
    doc = _pop_doc()
    change(doc)
    with pytest.raises(e6.BoundsError):
        _load(doc)


def test_d68_a_a_changed_population_is_detected() -> None:
    spec = _load(_pop_doc())
    assert spec.population is not None
    object.__setattr__(spec, "population", dataclasses.replace(spec.population, allocations={}))
    with pytest.raises(e6.BoundsError):
        spec.verify_unchanged()


# ---------------------------------------------------------------- dynamic linkage


def _events(*extra: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"kind": "register", "receipt_id": "r1", "attempt_id": "a1"}, *extra]


DYN_REGISTER = {"kind": "register", "receipt_id": "r-dyn", "attempt_id": A_DYN}
OUTCOME = P1Outcome(A_DYN, "OUTCOME_UNKNOWN", "UNKNOWN")


def _stream(
    spec: e6.RunSpec,
    *,
    op: dict[str, Any] | None = None,
    journal: tuple[P1Outcome, ...] | None = (OUTCOME,),
    cleanup: bool = True,
) -> tuple[Observation, ...]:
    """The synthetic collector's stream of the unit population: the FC-08
    sandbox_run admission at record positions 1..2 (``op``: its changes;
    an empty dict omits it), its cost cleanup, the P1 journal readings of
    ``journal`` (one entry each, the last one final) and ISO-NNP."""
    col = TrustedCollector(TRUST, cases.binding_of(spec), iter(range(10**9)).__next__)
    if op != {}:
        fields: dict[str, Any] = {
            "invocation_id": "inv-fc08",
            "status": "admitted",
            "instance_id": "i-fc08",
            "slot_id": "s-fc08",
            "operation": "sandbox_run",
            "record_before": 1,
            "record_after": 2,
            "payload": {
                "receipt": "r-dyn",
                "episode": "r-dyn",
                "side_effects": ["receipt"],
                "evidence": ["record_positions"],
            },
        }
        fields.update(op or {})
        col.observe("operation", **fields)
    if cleanup and op != {}:  # no admission: nothing to clean up
        col.observe(
            "cleanup",
            invocation_id="inv-fc08-cleanup",
            status="completed",
            instance_id="i-fc08",
            slot_id="s-fc08",
            record_before=2,
            record_after=2,
            payload={"cleanup": "cost_retained", "receipt": "r-dyn"},
        )
    record = reconstruct(_P1["snap"], A_DYN)
    for n, outcome in enumerate(journal or ()):
        final = n == len(journal or ()) - 1
        payload = reading_of(record, final=final)  # D72: read from P1's journal ...
        payload.update(  # ... with the states this test claims
            attempt_id=outcome.attempt_id,
            attempt_state=outcome.attempt_state,
            reservation_state=outcome.reservation_state,
        )
        if not final:  # earlier readings: earlier positions
            payload.update(journal_seq=n, attempt_head=n)
        col.observe(
            "p1_outcome", invocation_id=f"inv-journal-{n}", status="completed", payload=payload
        )
    iso = IndependentExecution("run-1", "i-iso", "ISO-NNP", {"NoNewPrivs": "1"})
    harness.observe_independent(col, dataclasses.replace(iso, instance_id="i-iso"))
    col.seal()
    return tuple(col.stream)


def _reconcile(
    events: list[dict[str, Any]],
    *executions: CaseExecution,
    op: dict[str, Any] | None = None,
    journal: tuple[P1Outcome, ...] | None = None,
) -> tuple[list[str], list[str]]:
    spec = _load(_pop_doc())
    if journal is None:  # the journal holds what the executions report (or the default)
        journal = tuple(o for x in executions for o in x.p1.values())[:1] or (OUTCOME,)
    evidence = cases.RunEvidence(
        Path("/nonexistent"),
        b"",
        {},
        executions,
        independents=(IndependentExecution("run-1", "i-iso", "ISO-NNP", {"NoNewPrivs": "1"}),),
        observations=_stream(spec, op=op, journal=journal),
        p1_snapshots=(_P1["snap"],),
    )
    reasons, missing, _, _, _ = cases.reconcile_instances(spec, evidence, events, TRUST)
    return reasons, missing


J01 = CaseExecution("run-1", "J-01", "r1", "ATTACHED", instance_id="i-j01")
FC08 = CaseExecution(
    "run-1", "FC-08", "r-dyn", "CONFIRMED", p1={A_DYN: OUTCOME}, instance_id="i-fc08"
)


def test_d68_a_a_generated_receipt_is_linked_by_the_authenticated_record() -> None:
    links, problems = cases.link_allocations(_load(_pop_doc()), _events(DYN_REGISTER))
    assert (links, problems) == ({"s-fc08": "r-dyn"}, [])
    assert _reconcile(_events(DYN_REGISTER), J01, FC08) == ([], [])


def test_d68_a_a_missing_mandatory_dynamic_allocation_is_unconfirmed() -> None:
    reasons, missing = _reconcile(_events(), J01, op={})
    assert not reasons
    assert any("mandatory allocation was not made" in m for m in missing)
    assert any("FC-08 was not executed" in m for m in missing)


@pytest.mark.parametrize(
    ("events", "execution", "why"),
    [
        # the same attempt registered twice: the slot consumed twice
        (
            _events(DYN_REGISTER, {**DYN_REGISTER, "receipt_id": "r-dyn-2"}),
            FC08,
            "consumed more than once",
        ),
        # a receipt substituted: the execution names another receipt
        (_events(DYN_REGISTER), dataclasses.replace(FC08, receipt="r-other"), "not the receipt"),
        # an attempt substituted from another case: the fixed receipt's
        (
            _events({"kind": "register", "receipt_id": "r1", "attempt_id": A_DYN}),
            dataclasses.replace(FC08, receipt="r1"),
            "claims the fixed receipt",
        ),
        # the cost hold incorrectly released
        (
            _events(DYN_REGISTER),
            dataclasses.replace(FC08, p1={A_DYN: P1Outcome(A_DYN, "OUTCOME_UNKNOWN", "RELEASED")}),
            "is not P1's journal",  # D72 (D71-06): checked against P1's own journal
        ),
        # cross-run evidence
        (_events(DYN_REGISTER), dataclasses.replace(FC08, run_id="run-other"), "approved run"),
        # an execution of no approved instance
        (_events(DYN_REGISTER), dataclasses.replace(FC08, instance_id=None), "approved instance"),
    ],
)
def test_d68_a_contrary_dynamic_evidence_fails(
    events: list[dict[str, Any]], execution: CaseExecution, why: str
) -> None:
    reasons, _ = _reconcile(events, J01, execution)
    assert any(why in r for r in reasons), reasons


def test_d68_a_the_admission_must_be_observed_in_its_window() -> None:
    late = {"record_before": 0, "record_after": 1}
    reasons, _ = _reconcile(_events(DYN_REGISTER), J01, FC08, op=late)
    assert any("not created in the observed window" in r for r in reasons)
    reasons, missing = _reconcile(_events(DYN_REGISTER), J01, FC08, op={})
    assert not reasons
    assert any("no observation of the admission" in m for m in missing)


def test_d68_a_a_missing_p1_outcome_is_unconfirmed() -> None:
    # D70: the P1 outcome is read from the journal; without a reading it is
    # missing whatever an execution reports
    _, missing = _reconcile(
        _events(DYN_REGISTER), J01, dataclasses.replace(FC08, p1={}), journal=()
    )
    assert any("no P1 outcome" in m for m in missing)
    _, missing = _reconcile(_events(DYN_REGISTER), J01, FC08, journal=())
    assert any("no observation of P1's journal" in m for m in missing)


def test_d68_a_one_receipt_claimed_by_two_slots_fails() -> None:
    doc = _pop_doc()
    doc["population"]["allocations"].append(
        {
            **DYNAMIC_SLOT,
            "slot_id": "s-second",
            "bind": {"receipt_id": "r-dyn"},
            "mode": "conditional",
            "side_effects": "reservation",
            "population_expect": "reservation_only",
            "cleanup": "reservation_end",
        }
    )
    _instances(doc)[1]["max_allocations"] = 2
    links, problems = cases.link_allocations(_load(doc), _events(DYN_REGISTER))
    assert any("claimed by" in p for p in problems)
    assert len(links) == 1


# ---------------------------------------------------------------- slots in a real run


def _refused_to_admitted(doc: dict[str, Any]) -> None:
    """The admitted slot approved as a REFUSAL: its actual admission is then
    unexpected (an incorrectly accepted probe)."""
    slot = doc["population"]["allocations"][1]
    slot.update(expect="refused", side_effects="none", population_expect=None, cleanup="none")


def _drop_admitted(doc: dict[str, Any]) -> None:
    doc["population"]["allocations"].pop(1)
    doc["population"]["instances"][0]["max_allocations"] = 1


def test_d68_a_an_unexpected_admission_fails_even_when_cleaned_up(tmp_path: Path) -> None:
    verdict = _accept(tmp_path, change_doc=_refused_to_admitted)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "new work was admitted")


def test_d68_a_an_unapproved_allocation_fails(tmp_path: Path) -> None:
    verdict = _accept(tmp_path, change_doc=_drop_admitted)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "not an approved allocation")
    # D74 (D73-01): refused at the boundary: no receipt is generated any more,
    # so "outside the approved manifest" no longer arises (test_d74_a_boundary)


def _obs(tmp_path: Path) -> tuple[e6.RunSpec, cases.RunEvidence]:
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    return spec, evidence


def _op(evidence: cases.RunEvidence, slot: str) -> Observation:
    found: Observation = next(
        o for o in evidence.observations if o.slot_id == slot and o.kind == "operation"
    )
    return found


def _swap(evidence: cases.RunEvidence, old: Observation, new: Observation) -> cases.RunEvidence:
    """A compromised collector's stream: ``old`` replaced by ``new`` and the
    stream re-sealed (D72, D71-01: a single re-signed row is otherwise not
    the sealed stream at all), so the CONTRACT is what refuses it."""
    return dataclasses.replace(
        evidence,
        observations=reseal(tuple(new if o is old else o for o in evidence.observations), TRUST),
    )


def test_d68_a_a_refusal_needs_its_evidence(tmp_path: Path) -> None:
    spec, evidence = _obs(tmp_path)
    refused = _op(evidence, "s-refused")
    # the refusal observation removed and the stream re-sealed by the collector
    without = tuple(o for o in evidence.observations if o is not refused)
    renumbered = reseal(without, TRUST)  # D72: renumbered, re-chained and re-sealed
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, observations=renumbered), trust=TRUST
    )
    assert verdict.result == e6.UNCONFIRMED  # an unused slot never PASSES by itself
    assert _has(verdict, "no evidence of its refusal")
    # merely dropped: the sealed stream shows the gap
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, observations=without), trust=TRUST
    )
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "incomplete") or _has(verdict, "gap")


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"run_id": "run-other"}, "another run"),
        # D70: the phase is derived from the record at the observed position
        ({"record_before": 0, "record_after": 0}, "observed in phase"),
        ({"operation": "register"}, "the operation was register"),
        ({"record_before": 0, "record_after": 10_000}, "record positions are inconsistent"),
        ({"slot_id": "s-unknown"}, "not an approved allocation"),
    ],
)
def test_d68_a_contrary_allocation_observations_fail(
    tmp_path: Path, change: dict[str, Any], why: str
) -> None:
    spec, evidence = _obs(tmp_path)
    first = _op(evidence, "s-refused")
    bad = resign(first, TRUST, **change)
    verdict = cases.accept_e6(spec, _swap(evidence, first, bad), trust=TRUST)
    assert verdict.result == e6.FAIL
    assert _has(verdict, why), verdict.reasons


def test_d68_a_a_legacy_unauthenticated_claim_is_refused(tmp_path: Path) -> None:
    spec, evidence = _obs(tmp_path)
    claim = AllocationObservation(spec.run_id, "s-refused", "reserve", "during_stop", True, 10, 10)
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, allocations=(claim,)), trust=TRUST
    )
    assert verdict.result == e6.FAIL
    assert _has(verdict, "unauthenticated allocation claim")
    first = _op(evidence, "s-refused")
    forged = dataclasses.replace(first, status="admitted")  # not signed again
    raw = tuple(forged if o is first else o for o in evidence.observations)  # nor re-sealed
    verdict = cases.accept_e6(spec, dataclasses.replace(evidence, observations=raw), trust=TRUST)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "not authenticated")


def test_d68_a_a_claimed_refusal_with_a_new_receipt_fails(tmp_path: Path) -> None:
    spec, evidence = _obs(tmp_path)
    admitted = _op(evidence, "s-admitted")
    lie = resign(admitted, TRUST, status="refused", payload={"refusal": "DsRefusedError"})
    verdict = cases.accept_e6(spec, _swap(evidence, admitted, lie), trust=TRUST)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "refused, yet")


def test_d68_a_duplicate_observations_fail_before_any_keying(tmp_path: Path) -> None:
    spec, evidence = _obs(tmp_path)
    first = evidence.observations[0]
    doubled = (*evidence.observations, first)
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, observations=doubled), trust=TRUST
    )
    assert verdict.result == e6.FAIL
    assert _has(verdict, "present more than once")
    # a second, separately numbered observation of the same slot
    again = resign(first, TRUST, seq=len(evidence.observations), invocation_id="inv-again")
    verdict = cases.accept_e6(
        spec,
        dataclasses.replace(evidence, observations=(*evidence.observations, again)),
        trust=TRUST,
    )
    assert verdict.result == e6.FAIL
    assert _has(verdict, "observed more than once")


# ---------------------------------------------------------------- fixed and independent


def test_d68_a_a_missing_fixed_receipt_is_unconfirmed(tmp_path: Path) -> None:
    spec, evidence = _obs(tmp_path)
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, executions=evidence.executions[:1]), trust=TRUST
    )
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "C-01 was not executed")


def test_d68_a_an_execution_must_name_its_instance(tmp_path: Path) -> None:
    spec, evidence = _obs(tmp_path)
    first, second = evidence.executions
    for bad in (
        dataclasses.replace(first, instance_id=None),
        dataclasses.replace(first, instance_id="i-c01"),
    ):
        verdict = cases.accept_e6(
            spec, dataclasses.replace(evidence, executions=(bad, second)), trust=TRUST
        )
        assert verdict.result == e6.FAIL


def test_d68_a_a_missing_independent_case_is_unconfirmed(tmp_path: Path) -> None:
    spec, evidence = _obs(tmp_path)
    verdict = cases.accept_e6(spec, dataclasses.replace(evidence, independents=()), trust=TRUST)
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "ISO-NNP was not executed")


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"evidence": e6.Verdict(e6.PASS)}, "not original evidence"),  # a fabricated verdict
        ({"evidence": {"NoNewPrivs": "0"}}, "no_new_privs"),
        ({"run_id": "run-other"}, "another run"),
        ({"instance_id": "i-j01"}, "receipt-independent"),
        ({"case_id": "ISO-CAP"}, "approved case"),
    ],
)
def test_d68_a_contrary_independent_evidence_fails(
    tmp_path: Path, change: dict[str, Any], why: str
) -> None:
    spec, evidence = _obs(tmp_path)
    (ix,) = evidence.independents
    bad = dataclasses.replace(ix, **change)
    seen = next(o for o in evidence.observations if o.kind == "independent")
    if "evidence" in change:  # D70: the collector observed this evidence (data validation)
        payload = {**seen.payload, "evidence_digest": digest(bad.evidence)}
        evidence = _swap(evidence, seen, resign(seen, TRUST, payload=payload))
    verdict = cases.accept_e6(spec, dataclasses.replace(evidence, independents=(bad,)), trust=TRUST)
    assert verdict.result == e6.FAIL
    assert _has(verdict, why), verdict.reasons


def test_d68_a_a_duplicated_independent_execution_fails(tmp_path: Path) -> None:
    spec, evidence = _obs(tmp_path)
    doubled = evidence.independents * 2
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, independents=doubled), trust=TRUST
    )
    assert verdict.result == e6.FAIL
    assert _has(verdict, "executed more than once")


def test_d68_a_missing_independent_facts_are_never_pass(tmp_path: Path) -> None:
    spec, evidence = _obs(tmp_path)
    (ix,) = evidence.independents
    empty = dataclasses.replace(ix, evidence=None)
    seen = next(o for o in evidence.observations if o.kind == "independent")
    payload = {**seen.payload, "evidence_digest": digest(None)}
    evidence = _swap(evidence, seen, resign(seen, TRUST, payload=payload))
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, independents=(empty,)), trust=TRUST
    )
    assert verdict.result == e6.UNCONFIRMED


def test_d68_a_the_d67_rejections_hold_in_the_population_path(tmp_path: Path) -> None:
    spec, evidence = _obs(tmp_path)
    (w,) = evidence.traces
    substitute = dataclasses.replace(w, boot_id="boot-z")
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, traces=(substitute, w)), trust=TRUST
    )
    assert verdict.result == e6.FAIL
    doubled = (*evidence.executions, evidence.executions[0])
    verdict = cases.accept_e6(spec, dataclasses.replace(evidence, executions=doubled), trust=TRUST)
    assert verdict.result == e6.FAIL
    doc = e6._thaw(spec.source)
    assert doc["population"]  # the approved population is part of the digest
    assert e6.spec_digest(doc) == spec.digest
