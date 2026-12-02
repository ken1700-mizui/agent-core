"""D70-A (D69-01, D69-02, D69-03, D69-10, §15B): the current E-6 contract
in ``accept_e6`` itself -- per-receipt dynamic reconciliation, trusted
operation observations with the phase derived from the record, the P1
outcome from the journal whatever the order, the separated modes and the
approved-empty diagnostic inventory.

Synthetic only: the real supervisor over fake cgroups, the synthetic
trusted collector (``harness.SYNTHETIC_TRUST``). Every negative goes through
the acceptance entry point. ``resign``/``reseal`` stand for a collector that
signs what it is given: they show that the CONTRACT refuses the change, not
only the signature."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support.e6_cases import P1Outcome
from support.e6_observations import (
    CollectorTrust,
    Observation,
    ObservationError,
    reseal,
    resign,
)

TRUST = harness.SYNTHETIC_TRUST


def _accept(spec: e6.RunSpec, evidence: cases.RunEvidence, **changes: Any) -> e6.Verdict:
    return cases.accept_e6(spec, dataclasses.replace(evidence, **changes), trust=TRUST)


def _has(verdict: e6.Verdict, text: str) -> bool:
    return any(text in r for r in verdict.reasons)


@pytest.fixture
def dyn(tmp_path: Path) -> tuple[e6.RunSpec, cases.RunEvidence]:
    """Mixed fixed (J-01, C-01) and dynamic (FC-08, two receipts) run."""
    spec, evidence, _ = harness.population_run(tmp_path / "ds", dynamic=2)
    return spec, evidence


def _of(evidence: cases.RunEvidence, kind: str, slot: str = "") -> Observation:
    found: Observation = next(
        o for o in evidence.observations if o.kind == kind and (not slot or o.slot_id == slot)
    )
    return found


def _replace(evidence: cases.RunEvidence, old: Observation, *new: Observation) -> tuple[Any, ...]:
    """The stream with ``old`` replaced by ``new`` (none: removed), sealed again."""
    out: list[Observation] = []
    for o in evidence.observations:
        out.extend(new if o is old else (o,))
    return reseal(out, TRUST)


def _fc08(evidence: cases.RunEvidence) -> list[cases.CaseExecution]:
    return [x for x in evidence.executions if x.case_id == "FC-08"]


# ---------------------------------------------------------------- D69-01


def test_d70_mixed_fixed_and_dynamic_population_passes(dyn: Any) -> None:
    spec, evidence = dyn
    assert len(_fc08(evidence)) == 2
    verdict = _accept(spec, evidence)
    assert verdict.result == e6.PASS, verdict.reasons


def test_d69_01_every_dynamic_receipt_needs_its_own_execution(dyn: Any) -> None:
    """Before: one evaluated receipt counted the whole instance executed."""
    spec, evidence = dyn
    _, second = _fc08(evidence)
    kept = tuple(x for x in evidence.executions if x is not second)
    verdict = _accept(spec, evidence, executions=kept)
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, f"receipt {second.receipt} of instance i-fc08")


def test_d69_01_a_hidden_failure_of_an_unevaluated_receipt_fails(dyn: Any) -> None:
    """The second receipt's cost reservation was RELEASED (journal and
    report agree): it is judged, so the run FAILS."""
    spec, evidence = dyn
    _, second = _fc08(evidence)
    (attempt,) = second.p1
    reading = next(
        o for o in evidence.observations if o.kind == "p1_outcome"
        and o.payload.get("attempt_id") == attempt
    )  # fmt: skip
    released = resign(reading, TRUST, payload={**reading.payload, "reservation_state": "RELEASED"})
    outcome = P1Outcome(attempt, "OUTCOME_UNKNOWN", "RELEASED")
    executions = tuple(
        dataclasses.replace(x, p1={attempt: outcome}) if x is second else x
        for x in evidence.executions
    )
    verdict = _accept(
        spec,
        evidence,
        executions=executions,
        observations=_replace(evidence, reading, released),
    )
    assert verdict.result == e6.FAIL
    # D72 (D71-06): the claimed RELEASED is checked against P1's own journal
    assert _has(verdict, "is not P1's journal")


def test_d69_01_a_duplicate_evaluation_never_stands_for_another_receipt(dyn: Any) -> None:
    spec, evidence = dyn
    first, second = _fc08(evidence)
    doubled = tuple(first if x is second else x for x in evidence.executions)
    verdict = _accept(spec, evidence, executions=doubled)
    assert verdict.result == e6.FAIL
    assert _has(verdict, f"receipt {first.receipt} is executed more than once")
    assert _has(verdict, f"receipt {second.receipt} of instance i-fc08")


def test_d69_01_a_substituted_or_unexpected_dynamic_receipt_fails(dyn: Any) -> None:
    spec, evidence = dyn
    first, _ = _fc08(evidence)
    other = _of(evidence, "operation", "s-admitted").payload["receipt"]  # another slot's
    substitute = dataclasses.replace(first, receipt=other)
    executions = tuple(substitute if x is first else x for x in evidence.executions)
    verdict = _accept(spec, evidence, executions=executions)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "not the receipt its approved allocation created")


def test_d69_01_a_receipt_beyond_the_approved_slots_fails(tmp_path: Path) -> None:
    def one_slot(doc: dict[str, Any]) -> None:  # the second attempt is not approved
        doc["population"]["allocations"].pop()
        doc["population"]["instances"][-1]["max_allocations"] = 1

    spec, evidence, _ = harness.population_run(tmp_path / "ds", dynamic=2, change_doc=one_slot)
    verdict = _accept(spec, evidence)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "not an approved allocation")
    # D74 (D73-01): the unapproved dispatch is refused at the boundary, so no
    # receipt outside the manifest is created any more (prevented, not found)
    (op,) = [o for o in evidence.observations if o.slot_id == "s-fc08-1"]
    assert op.status == "refused"
    assert op.payload["dispatched"] == []
    assert op.payload["refused_at_boundary"]


def test_d69_01_a_reservation_only_allocation_is_not_a_case_execution(dyn: Any) -> None:
    """The admitted probe's reservation is judged by the population only;
    claiming it as a case execution fails."""
    spec, evidence = dyn
    reservation = _of(evidence, "operation", "s-admitted").payload["receipt"]
    claim = cases.CaseExecution(spec.run_id, "J-01", reservation, "RESERVED", instance_id="i-j01")
    verdict = _accept(spec, evidence, executions=(*evidence.executions, claim))
    assert verdict.result == e6.FAIL
    assert _has(verdict, "is not its receipt")


def test_d69_01_counterexample_reproduced_at_the_reconciliation(dyn: Any) -> None:
    spec, evidence = dyn
    from support.e6_evidence import load_record

    events = load_record(evidence.record_path, evidence.key, spec.manifest)
    _, second = _fc08(evidence)
    only_first = tuple(x for x in evidence.executions if x is not second)
    reasons, missing, *_ = cases.reconcile_instances(
        spec, dataclasses.replace(evidence, executions=only_first), events, TRUST
    )
    assert not reasons
    assert any(second.receipt in m for m in missing)


# ---------------------------------------------------------------- D69-02


def _approve(slot: str, **changes: Any) -> Any:
    def change(doc: dict[str, Any]) -> None:
        for a in doc["population"]["allocations"]:
            if a["slot_id"] == slot:
                a.update(changes)

    return change


def test_d69_02_an_operation_approved_as_another_fails(tmp_path: Path) -> None:
    """The D69 counterexample: FC-08 approved as reserve/after_confirmation
    while the collector saw sandbox_run."""
    spec, evidence, _ = harness.population_run(
        tmp_path / "ds",
        dynamic=1,
        change_doc=_approve("s-fc08-0", operation="reserve", phase="after_confirmation"),
    )
    verdict = _accept(spec, evidence)
    assert verdict.result == e6.FAIL
    # D74 (D73-01): the sandbox creation is refused AT the boundary, before it ran
    assert _has(verdict, "the boundary refused")


def test_d69_02_the_phase_is_derived_from_the_record(tmp_path: Path) -> None:
    spec, evidence, _ = harness.population_run(
        tmp_path / "ds", dynamic=1, change_doc=_approve("s-fc08-0", phase="during_stop")
    )
    verdict = _accept(spec, evidence)
    assert verdict.result == e6.FAIL
    # D74 (D73-01): the wrong phase is refused at the boundary, before dispatch
    assert _has(verdict, "not in the authorized phase during_stop")


def test_d69_02_after_restart_cannot_be_established_and_is_never_assumed(tmp_path: Path) -> None:
    spec, evidence, _ = harness.population_run(
        tmp_path / "ds", change_doc=_approve("s-refused", phase="after_restart")
    )
    verdict = _accept(spec, evidence)
    assert verdict.result == e6.FAIL  # derived during_stop, approved after_restart
    # D74 (D73-01): refused at the boundary, before the reservation was made
    assert _has(verdict, "not in the authorized phase after_restart")


def test_d69_02_an_invented_refusal_fails(dyn: Any) -> None:
    """A refusal claimed for an admission the record links."""
    spec, evidence = dyn
    op = _of(evidence, "operation", "s-fc08-0")
    lie = resign(op, TRUST, status="refused", payload={"refusal": "DsRefusedError"})
    verdict = _accept(spec, evidence, observations=_replace(evidence, op, lie))
    assert verdict.result == e6.FAIL
    assert _has(verdict, "refused, yet")


def test_d69_02_an_empty_window_alone_is_no_refusal(dyn: Any) -> None:
    spec, evidence = dyn
    refused = _of(evidence, "operation", "s-refused")
    verdict = _accept(spec, evidence, observations=_replace(evidence, refused))
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "no evidence of its refusal")


def test_d69_02_a_missing_or_reused_invocation_fails(dyn: Any) -> None:
    spec, evidence = dyn
    op = _of(evidence, "operation", "s-fc08-0")
    unnamed = resign(op, TRUST, invocation_id="")
    verdict = _accept(spec, evidence, observations=_replace(evidence, op, unnamed))
    assert verdict.result != e6.PASS
    assert _has(verdict, "no invocation")
    other = _of(evidence, "operation", "s-fc08-1")
    reused = resign(other, TRUST, invocation_id=op.invocation_id)
    verdict = _accept(spec, evidence, observations=_replace(evidence, other, reused))
    assert verdict.result == e6.FAIL
    assert _has(verdict, "is reused")


def test_d69_02_the_collector_refuses_reuse_and_late_observations(dyn: Any) -> None:
    spec, _ = dyn
    col = harness.collector(spec, lambda: 0)
    col.observe("operation", invocation_id="i", status="refused", slot_id="s-refused")
    with pytest.raises(ObservationError):
        col.observe("operation", invocation_id="i", status="refused", slot_id="s-refused")
    col.seal()
    with pytest.raises(ObservationError):
        col.observe("operation", invocation_id="j", status="refused", slot_id="s-refused")


@pytest.mark.parametrize(
    ("change", "result", "why"),
    [
        ({"side_effects": ["reservation", "receipt"]}, e6.FAIL, "beyond the approved"),
        ({"side_effects": []}, e6.FAIL, "did not report"),
        ({"receipt": "rcp-other"}, e6.FAIL, "not the linked one"),
        ({"episode": "rcp-other"}, e6.FAIL, "not the linked one"),
        ({"side_effects": "reservation"}, e6.FAIL, "malformed"),
    ],
)
def test_d69_02_the_admission_facts_must_match_the_record(
    dyn: Any, change: dict[str, Any], result: str, why: str
) -> None:
    spec, evidence = dyn
    op = _of(evidence, "operation", "s-admitted")
    bad = resign(op, TRUST, payload={**op.payload, **change})
    verdict = _accept(spec, evidence, observations=_replace(evidence, op, bad))
    assert verdict.result == result
    assert _has(verdict, why), verdict.reasons


def test_d69_02_cleanup_and_cost_obligations_need_their_evidence(dyn: Any) -> None:
    spec, evidence = dyn
    for slot in ("s-admitted", "s-fc08-1"):
        cleanup = _of(evidence, "cleanup", slot)
        verdict = _accept(spec, evidence, observations=_replace(evidence, cleanup))
        assert verdict.result == e6.UNCONFIRMED
        assert _has(verdict, f"slot {slot}: no cleanup evidence")
    cleanup = _of(evidence, "cleanup", "s-admitted")
    early = resign(cleanup, TRUST, record_before=0, record_after=0)
    verdict = _accept(spec, evidence, observations=_replace(evidence, cleanup, early))
    assert verdict.result == e6.FAIL
    assert _has(verdict, "before its operation")
    wrong = resign(cleanup, TRUST, payload={**cleanup.payload, "cleanup": "cost_retained"})
    verdict = _accept(spec, evidence, observations=_replace(evidence, cleanup, wrong))
    assert verdict.result == e6.FAIL
    absent = resign(cleanup, TRUST, record_before=cleanup.record_after)  # empty window
    verdict = _accept(spec, evidence, observations=_replace(evidence, cleanup, absent))
    assert verdict.result == e6.FAIL
    assert _has(verdict, "reservation end is not in the record")


@pytest.mark.parametrize("status", ["unknown", "interrupted"])
def test_d69_02_an_operation_of_unknown_outcome_is_never_pass(dyn: Any, status: str) -> None:
    spec, evidence = dyn
    op = _of(evidence, "operation", "s-refused")
    verdict = _accept(
        spec, evidence, observations=_replace(evidence, op, resign(op, TRUST, status=status))
    )
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, f"the operation is {status}")


def test_d69_02_not_started_yet_the_record_changed_fails(dyn: Any) -> None:
    spec, evidence = dyn
    op = _of(evidence, "operation", "s-fc08-0")
    verdict = _accept(
        spec,
        evidence,
        observations=_replace(evidence, op, resign(op, TRUST, status="not_started")),
    )
    assert verdict.result == e6.FAIL
    assert _has(verdict, "not started, yet")


@pytest.mark.parametrize(
    "change",
    [
        {"run_id": "run-other"},
        {"environment_id": "env-other"},
        {"config_digest": "c" * 64},
        {"spec_digest": "d" * 64},
        {"record_id": "record-other"},
        {"collector_id": "collector-other"},
    ],
)
def test_d69_02_an_observation_of_another_binding_fails(dyn: Any, change: dict[str, Any]) -> None:
    spec, evidence = dyn
    op = _of(evidence, "operation", "s-fc08-0")
    verdict = _accept(
        spec, evidence, observations=_replace(evidence, op, resign(op, TRUST, **change))
    )
    assert verdict.result == e6.FAIL


def test_d69_02_an_unsealed_or_miscounted_stream_is_incomplete(dyn: Any) -> None:
    spec, evidence = dyn
    *body, seal = evidence.observations
    verdict = _accept(spec, evidence, observations=tuple(body))
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "not sealed")
    miscount = resign(seal, TRUST, payload={**seal.payload, "count": len(body) + 1})
    verdict = _accept(spec, evidence, observations=(*body, miscount))
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "incomplete")
    other_key = CollectorTrust(
        "collector-synthetic", b"another-synthetic-key-d70", "synthetic", TRUST.session_id
    )
    verdict = cases.accept_e6(spec, evidence, trust=other_key)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "not authenticated")


# ---------------------------------------------------------------- D69-03


def _journal(evidence: cases.RunEvidence, attempt: str) -> Observation:
    found: Observation = next(
        o for o in evidence.observations if o.kind == "p1_outcome"
        and o.payload.get("attempt_id") == attempt
    )  # fmt: skip
    return found


def _readings(
    evidence: cases.RunEvidence, reading: Observation, states: list[tuple[int, int, str, bool]]
) -> list[Observation]:
    """Readings of ``reading``'s attempt: (journal_seq, attempt_head,
    reservation_state, final)."""
    return [
        resign(
            reading,
            TRUST,
            invocation_id=f"{reading.invocation_id}-{n}",
            payload={
                **reading.payload,
                "journal_seq": seq,
                "attempt_head": head,
                "reservation_state": state,
                "final": final,
            },
        )
        for n, (seq, head, state, final) in enumerate(states)
    ]


@pytest.fixture
def one(tmp_path: Path) -> tuple[e6.RunSpec, cases.RunEvidence, str]:
    spec, evidence, _ = harness.population_run(tmp_path / "ds", dynamic=1)
    (x,) = _fc08(evidence)
    (attempt,) = x.p1
    return spec, evidence, attempt


@pytest.mark.parametrize("reverse", [False, True])
def test_d69_03_contradictory_readings_fail_in_either_order(one: Any, reverse: bool) -> None:
    """Before: the first reading won (setdefault)."""
    spec, evidence, attempt = one
    reading = _journal(evidence, attempt)
    pair = _readings(evidence, reading, [(1, 1, "UNKNOWN", True), (1, 1, "RELEASED", True)])
    if reverse:
        pair.reverse()
    verdict = _accept(spec, evidence, observations=_replace(evidence, reading, *pair))
    assert verdict.result == e6.FAIL
    assert _has(verdict, "observed as both")


@pytest.mark.parametrize("reverse", [False, True])
def test_d69_03_a_later_release_is_never_hidden(one: Any, reverse: bool) -> None:
    spec, evidence, attempt = one
    reading = _journal(evidence, attempt)
    pair = _readings(evidence, reading, [(1, 1, "UNKNOWN", False), (2, 2, "RELEASED", True)])
    if reverse:
        pair.reverse()
    verdict = _accept(spec, evidence, observations=_replace(evidence, reading, *pair))
    assert verdict.result == e6.FAIL
    # D72 (D71-06): a release only in a reading is not P1's journal (a real
    # later release is test_d72_a_p1 ... later_cost_release)
    assert _has(verdict, "is not P1's journal")


def test_d69_03_a_release_followed_by_unknown_is_contradictory(one: Any) -> None:
    spec, evidence, attempt = one
    reading = _journal(evidence, attempt)
    pair = _readings(evidence, reading, [(1, 1, "RELEASED", False), (2, 2, "UNKNOWN", True)])
    verdict = _accept(spec, evidence, observations=_replace(evidence, reading, *pair))
    assert verdict.result == e6.FAIL
    assert _has(verdict, "after it was RELEASED")


@pytest.mark.parametrize(
    ("states", "why", "result"),
    [
        # D72 (D71-06): a final reading other than P1's journal is contrary
        ([(1, 2, "UNKNOWN", True)], "is not P1's journal", e6.FAIL),
        ([(1, 2, "UNKNOWN", False)], "no final reading", e6.UNCONFIRMED),
        ([(1, 1, "UNKNOWN", False)], "no final reading", e6.UNCONFIRMED),
    ],
)
def test_d69_03_a_stale_or_unfinished_journal_is_never_pass(
    one: Any, states: list[tuple[int, int, str, bool]], why: str, result: str
) -> None:
    spec, evidence, attempt = one
    reading = _journal(evidence, attempt)
    readings = _readings(evidence, reading, states)
    verdict = _accept(spec, evidence, observations=_replace(evidence, reading, *readings))
    assert verdict.result == result
    assert _has(verdict, why), verdict.reasons


def test_d69_03_a_final_reading_before_the_operation_is_not_final(one: Any) -> None:
    spec, evidence, attempt = one
    reading = _journal(evidence, attempt)
    body = [o for o in evidence.observations if o.kind != "seal" and o is not reading]
    seal = evidence.observations[-1]
    verdict = _accept(spec, evidence, observations=reseal([reading, *body, seal], TRUST))
    assert verdict.result != e6.PASS
    assert _has(verdict, "the final reading precedes an operation")


def test_d69_03_a_substituted_or_missing_journal_is_never_pass(one: Any) -> None:
    spec, evidence, attempt = one
    reading = _journal(evidence, attempt)
    other = resign(reading, TRUST, payload={**reading.payload, "attempt_id": "att-other"})
    verdict = _accept(spec, evidence, observations=_replace(evidence, reading, other))
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, f"attempt {attempt}: no observation of P1's journal")


def test_d69_03_a_supplied_outcome_never_replaces_or_contradicts_the_journal(one: Any) -> None:
    spec, evidence, attempt = one
    (x,) = _fc08(evidence)
    lie = dataclasses.replace(x, p1={attempt: P1Outcome(attempt, "OUTCOME_UNKNOWN", "RELEASED")})
    executions = tuple(lie if e is x else e for e in evidence.executions)
    verdict = _accept(spec, evidence, executions=executions)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "contradicts the journal")
    reading = _journal(evidence, attempt)
    verdict = _accept(spec, evidence, observations=_replace(evidence, reading))
    assert verdict.result == e6.UNCONFIRMED  # the execution's own P1Outcome is not enough


# ---------------------------------------------------------------- D69-10 modes


def test_d69_10_the_mode_is_derived_never_chosen(tmp_path: Path) -> None:
    spec, evidence, _ = harness.synthetic_run(tmp_path / "legacy")
    verdict = cases.accept_e6(spec, evidence, trust=TRUST)
    assert verdict.result == e6.PASS
    assert verdict.values == {
        "mode": "legacy_synthetic",
        "provenance": "synthetic",
        "qualifying": False,
    }
    spec2, evidence2, _ = harness.population_run(tmp_path / "current")
    stream = dataclasses.replace(evidence, observations=evidence2.observations)
    verdict = cases.accept_e6(spec, stream, trust=TRUST)
    assert verdict.result == e6.FAIL  # a legacy spec takes no current evidence
    verdict = cases.accept_e6(spec2, evidence2, trust=TRUST)
    assert verdict.values["mode"] == "current"
    assert verdict.values["qualifying"] is False


def test_d69_10_the_current_contract_needs_run_bounds_and_a_trust_source(tmp_path: Path) -> None:
    def no_bounds(doc: dict[str, Any]) -> None:
        del doc["run_bounds"]

    spec, evidence, _ = harness.population_run(tmp_path / "ds", change_doc=no_bounds)
    verdict = cases.accept_e6(spec, evidence, trust=TRUST)
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "needs approved run bounds")
    spec, evidence, _ = harness.population_run(tmp_path / "ds2")
    verdict = cases.accept_e6(spec, evidence)
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "no trusted collector")


def test_d69_10_a_self_declared_real_trust_qualifies_nothing(tmp_path: Path) -> None:
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    forged = CollectorTrust(TRUST.collector_id, TRUST.key, "real", TRUST.session_id)
    verdict = cases.accept_e6(spec, evidence, trust=forged)
    assert verdict.result == e6.PASS
    assert verdict.values["qualifying"] is False  # only formal acceptance qualifies


# ---------------------------------------------------------------- §15B approved-empty diagnostics


def test_d70_an_approved_empty_inventory_passes_only_when_approved(tmp_path: Path) -> None:
    spec, evidence, _ = harness.dynamic_only_run(tmp_path / "a", dynamic=2)
    assert spec.diag_approved_empty is True
    assert cases.accept_e6(spec, evidence, trust=TRUST).result == e6.PASS
    spec, evidence, _ = harness.dynamic_only_run(tmp_path / "b", approved_empty=False)
    verdict = cases.accept_e6(spec, evidence, trust=TRUST)
    assert verdict.result == e6.UNCONFIRMED
    assert _has(verdict, "not approved to be empty")


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(diag_approved_empty=False),  # only an explicit approval
        lambda d: d.update(diag_approved_empty="yes"),
        lambda d: d.update(
            diag_required=[{"kind": "removal", "target": "t", "episode": "e", "site": "release"}]
        ),
    ],
)
def test_d70_a_malformed_approved_empty_spec_is_refused(tmp_path: Path, change: Any) -> None:
    with pytest.raises(e6.BoundsError):
        harness.dynamic_only_run(tmp_path / "ds", change_doc=change)


def test_d70_an_empty_scope_never_overrides_mandatory_observations(tmp_path: Path) -> None:
    def empty(doc: dict[str, Any]) -> None:
        doc["diag_required"] = []
        doc["diag_approved_empty"] = True

    spec, evidence, _ = harness.population_run(tmp_path / "ds", change_doc=empty)
    verdict = cases.accept_e6(spec, evidence, trust=TRUST)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "cannot override the mandatory observations of C-01, J-01")


def test_d70_an_approved_empty_collection_of_another_run_or_unsealed_is_incomplete(
    tmp_path: Path,
) -> None:
    spec, evidence, _ = harness.dynamic_only_run(tmp_path / "ds")
    source = cases.DiagnosticSource(
        evidence.record_path,
        evidence.key,
        spec.manifest.record_id,
        spec.diag_scope,
        "run-other",
        (),
        True,
    )
    assert not source.verify().complete
    unsealed = cases.DiagnosticSource(
        evidence.record_path,
        evidence.key,
        spec.manifest.record_id,
        "scope-other",
        spec.run_id,
        (),
        True,
    )
    assert not unsealed.verify().complete  # no begin or seal of that scope
    absent = cases.DiagnosticSource(
        evidence.record_path,
        evidence.key,
        spec.manifest.record_id,
        spec.diag_scope,
        spec.run_id,
        (),
        False,
    )
    assert not absent.verify().complete  # not approved: never empty-complete
