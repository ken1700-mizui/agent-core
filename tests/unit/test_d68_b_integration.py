"""D68-B2..B6: the approved population through the W collector, the
coordinator, the final acceptance and the export. The actual P1, broker
and supervisor logic over the existing fakes; synthetic data only. Every
outcome is the run's own: nothing is forced to PASS."""

from __future__ import annotations

import dataclasses
import inspect
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import ReceiptId
from agent_core.types.supervisor import TargetState as S
from support import builders as b
from support import e6_artifacts as art
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_fc08 as f08
from support import supervisor_world as dsw
from support.e6_coordinator import RunReport, run_e6
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_judged import PlannedJudgment

E_SHA, V_SHA = "e" * 40, "f" * 40


def _fc08(run: f08.FC08Run, plan: Any = None, **kw: Any) -> RunReport:
    return run_e6(
        run.spec,
        run.plan if plan is None else plan,
        adapters=kw.pop("adapters", run.adapters),
        record_path=run.record_path,
        key=dsw.DS_KEY,
        facts=run.facts,
        preflight_ledger=run.ledger,
        clock=run.clock,
        finish=run.finish,
        trust=SYNTHETIC_TRUST,  # D70: the launcher's trust source
        **kw,
    )


def _coord(c: fk.CoordinatedRun, plan: Any = None, **kw: Any) -> RunReport:
    return run_e6(
        c.spec,
        c.plan if plan is None else plan,
        adapters=kw.pop("adapters", c.adapters),
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,  # D70: the launcher's trust source
        **kw,
    )


def _has(verdict: e6.Verdict | None, text: str) -> bool:
    assert verdict is not None
    return any(text in r for r in verdict.reasons)


# ---------------------------------------------------------------- B2 FC-08 integrated


def test_d68_b2_fc08_through_p1_broker_and_supervisor(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path)
    report = _fc08(run)
    assert report.verdict == e6.PASS, report.as_dict()
    w = run.world
    events = e6.load_record(run.record_path, dsw.DS_KEY, run.spec.manifest)
    attempt_id = str(w.attempt.attempt_id)
    (receipt,) = {  # the broker admitted, the supervisor registered the attempt
        str(e["receipt_id"])
        for e in events
        if e.get("kind") == "register" and e.get("attempt_id") == attempt_id
    }
    states = [e.get("state") for e in events if e.get("receipt_id") == receipt]
    assert states[-1] == S.KILL_UNCONFIRMED.value  # the lost target stays unconfirmed
    links, problems = cases.link_allocations(run.spec, events)
    assert (links, problems) == ({"s-fc08": receipt}, [])  # from the AUTHENTICATED record
    fc08 = next(o for o in report.outcomes if o.case_id == "FC-08")
    assert fc08.collection is not None
    assert fc08.collection.execution is not None
    execution = fc08.collection.execution
    assert execution.receipt == receipt
    assert execution.instance_id == "i-fc08"
    ((attempt, outcome),) = execution.p1.items()
    assert attempt == str(w.attempt.attempt_id)  # the same attempt on both sides
    assert (outcome.attempt_state, outcome.reservation_state) == ("OUTCOME_UNKNOWN", "UNKNOWN")
    assert all(p.refused for p in execution.probes)  # admission refused while unconfirmed


def test_d68_b2_a_released_cost_hold_fails(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path)

    class Released(f08.JournalP1):
        """P1's journal holds the cost reservation RELEASED (both views)."""

        def outcomes(self, attempt_ids: Any) -> dict[str, cases.P1Outcome]:
            return {
                a: dataclasses.replace(o, reservation_state="RELEASED")
                for a, o in super().outcomes(attempt_ids).items()
            }

        def readings(self, attempt_ids: Any) -> list[dict[str, Any]]:  # D70: positioned
            return [{**r, "reservation_state": "RELEASED"} for r in super().readings(attempt_ids)]

    adapters = dataclasses.replace(run.adapters, p1_journal_reader=Released(run.world.st))
    report = _fc08(run, adapters=adapters)
    assert report.verdict == e6.FAIL
    # D72 (D71-06): checked against P1's own journal snapshot
    assert _has(report.acceptance, "contradicts the journal")


def test_d68_b2_a_substituted_receipt_fails(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path)
    other = str(b.new_id(ReceiptId))
    plan = [run.plan[0], dataclasses.replace(run.plan[1], resolve=lambda a: other)]
    report = _fc08(run, plan=plan)
    assert report.verdict == e6.FAIL
    # D74: the substitution is caught where the observed receipt is linked to
    # the authenticated record (the same substitution, found first there)
    assert _has(report.acceptance, "is not the receipt its approved allocation created") or _has(
        report.acceptance, "the observed receipt or episode is not the linked one"
    )


def test_d68_b2_a_plan_for_another_attempt_never_runs(tmp_path: Path) -> None:
    def other(doc: dict[str, Any]) -> None:
        doc["population"]["allocations"][0]["bind"] = {"attempt_id": "att-other"}

    run = f08.fc08_run(tmp_path, change_doc=other)
    report = _fc08(run)
    assert report.verdict != e6.PASS
    assert any(o.case_id == "FC-08" and o.status == "unexpected" for o in report.outcomes)
    assert _has(report.acceptance, "mandatory allocation was not made")


def test_d68_b2_a_receipt_of_another_attempt_is_never_linked(tmp_path: Path) -> None:
    """P1 actually runs ANOTHER attempt than the approved one: its receipt
    is linked to no slot (cross-attempt evidence) and is still judged."""
    from support import sandbox_world as sw

    run = f08.fc08_run(tmp_path)
    run.world.attempt = sw.consumed(run.world.st, program="hang")  # not the approved one
    report = _fc08(run)
    assert report.verdict == e6.FAIL
    assert _has(report.acceptance, "outside the approved manifest")
    # D70: the approved attempt created nothing: the collector saw the
    # operation's outcome as unknown (never a refusal it did not observe)
    assert _has(report.acceptance, "slot s-fc08: the operation is unknown")


def test_d68_b2_a_missing_dynamic_execution_is_never_pass(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path)
    report = _fc08(run, plan=run.plan[:1])
    assert report.verdict != e6.PASS
    assert any(o.case_id == "FC-08" and o.status == "missing" for o in report.outcomes)
    assert _has(report.acceptance, "mandatory allocation was not made")


def test_d68_b2_an_unexpected_admission_fails(tmp_path: Path) -> None:
    """The probe made BEFORE the operation is admitted: an incorrectly
    accepted probe, FAIL even though its reservation is the approved slot's."""
    run = f08.fc08_run(tmp_path)
    real = run.plan[1].drive

    def early(probe: Any) -> None:
        probe()
        real(lambda: None)

    plan = [run.plan[0], dataclasses.replace(run.plan[1], drive=early)]
    report = _fc08(run, plan=plan)
    assert report.verdict == e6.FAIL
    # D74 (D73-01): the early probe is refused AT the boundary (its approved
    # phase is not the record's), so no new work is admitted at all
    assert _has(report.acceptance, "the boundary refused")


# ---------------------------------------------------------------- B3 admission probes


def _two_refusal_slots(doc: dict[str, Any]) -> None:
    (slot,) = doc["population"]["allocations"]
    doc["population"]["allocations"] = [
        {**slot, "slot_id": f"s-fc05-probe-{n}", "bind": {"receipt_id": str(b.new_id(ReceiptId))}}
        for n in range(2)
    ]
    for inst in doc["population"]["instances"]:
        if inst["case_id"] == "FC-05":
            inst["max_allocations"] = 2


def test_d68_b3_multiple_probes_within_their_approved_slots(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds", change_doc=_two_refusal_slots)
    first = c.plan[0]
    twice = dataclasses.replace(
        first, request=dataclasses.replace(first.request, probes=("reserve", "reserve"))
    )
    report = _coord(c, plan=[twice, *c.plan[1:]])
    assert report.verdict == e6.PASS, report.as_dict()


def test_d68_b3_an_unused_refusal_slot_needs_its_evidence(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds", change_doc=_two_refusal_slots)
    report = _coord(c)  # one probe made: the second slot has no evidence
    assert report.verdict == e6.UNCONFIRMED
    assert _has(report.acceptance, "no evidence of its refusal")


def test_d68_b3_a_probe_of_an_unapproved_operation_is_never_made(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    first = c.plan[0]
    other = dataclasses.replace(
        first, request=dataclasses.replace(first.request, probes=("release",))
    )
    report = _coord(c, plan=[other, *c.plan[1:]])
    assert report.verdict == e6.FAIL
    fc05 = next(o for o in report.outcomes if o.case_id == "FC-05")
    assert any("not authorized" in r for r in fc05.reasons)


def _j01_probe(doc: dict[str, Any]) -> None:
    for inst in doc["population"]["instances"]:
        if inst["case_id"] == "J-01":
            inst["max_allocations"] = 1
            j01 = inst["instance_id"]
    doc["population"]["allocations"].append(
        {
            **doc["population"]["allocations"][0],
            "slot_id": "s-j01-probe",
            "instance_id": j01,
            "bind": {"receipt_id": str(b.new_id(ReceiptId))},
        }
    )


@pytest.mark.parametrize("probed", [True, False])
def test_d68_b3_a_mandatory_j01_probe_is_never_omitted(tmp_path: Path, probed: bool) -> None:
    """J-01's approved refusal slot: probed during its stop the run passes;
    not probed, the refusal is unproven and the run is never PASS."""
    c = fk.coordinated_run(tmp_path / "ds", change_doc=_j01_probe)
    j01 = c.plan[1]
    real = j01.drive

    def drive(probe: Any) -> None:
        w = c.world
        w.boot.ms += 6_000
        w.ds.tick()  # the stop is requested
        if probed:
            probe()
        real_rest(probe)

    def real_rest(probe: Any) -> None:
        w = c.world
        w.boot.ms += 100
        w.ds.tick()
        from agent_core.types.sandbox import SandboxState

        rid = ReceiptId(c.receipts["J-01"])
        w.sandbox.containers[rid].state = SandboxState.STOPPED
        w.ds.release(rid)

    del real
    plan_j01 = dataclasses.replace(
        j01, drive=drive, request=dataclasses.replace(j01.request, probes=("reserve",))
    )
    report = _coord(c, plan=[c.plan[0], plan_j01, c.plan[2]])
    if probed:
        assert report.verdict == e6.PASS, report.as_dict()
    else:
        assert report.verdict != e6.PASS
        assert _has(report.acceptance, "s-j01-probe: no evidence of its refusal")


# ---------------------------------------------------------------- B4 receipt-independent


def _with_independent(case_id: str, criteria: dict[str, Any] | None = None) -> Any:
    def change(doc: dict[str, Any]) -> None:
        doc["cases"][case_id] = dict(doc["cases"]["J-01"])
        inst: dict[str, Any] = {
            "instance_id": f"i-{case_id}",
            "case_id": case_id,
            "category": "independent",
        }
        if criteria is not None:
            inst["criteria"] = criteria
        doc["population"]["instances"].append(inst)

    return change


def test_d68_b4_a_judged_case_passes_through_the_final_acceptance(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds", change_doc=_with_independent("ISO-NNP"))
    report = _coord(c, judged=[PlannedJudgment("i-ISO-NNP", lambda: {"NoNewPrivs": "1"})])
    assert report.verdict == e6.PASS, report.as_dict()


@pytest.mark.parametrize(
    ("collect", "result", "why"),
    [
        (lambda: e6.Verdict(e6.PASS), e6.FAIL, "not original evidence"),  # fabricated
        (lambda: {"NoNewPrivs": "0"}, e6.FAIL, "no_new_privs"),
        (lambda: None, e6.UNCONFIRMED, "no isolation facts"),
    ],
)
def test_d68_b4_the_final_acceptance_judges_the_original_evidence(
    tmp_path: Path, collect: Any, result: str, why: str
) -> None:
    c = fk.coordinated_run(tmp_path / "ds", change_doc=_with_independent("ISO-NNP"))
    report = _coord(c, judged=[PlannedJudgment("i-ISO-NNP", collect)])
    assert report.verdict == result
    assert _has(report.acceptance, why)


def test_d68_b4_an_approved_judged_case_never_run_is_missing(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds", change_doc=_with_independent("ISO-NNP"))
    report = _coord(c)
    assert report.verdict == e6.UNCONFIRMED
    assert _has(report.acceptance, "ISO-NNP was not executed")


def test_d68_b4_cpu_enforcement_stays_unqualified(tmp_path: Path) -> None:
    from support import e6_independent as ind

    criteria = {
        "cpus": 1,
        "workload_id": "synthetic-cpu-hog",
        "window_ns": 10**9,
        "tolerance": 0.05,
        "trials": 1,
        "synthetic": True,
        "max_uncertainty_ns": 2_000_000,  # D70: the approved uncertainty limit
    }
    c = fk.coordinated_run(tmp_path / "ds", change_doc=_with_independent("RES-CPU", criteria))
    evidence = ind.CpuEvidence(
        c.spec.run_id,
        c.spec.qualification.environment_id,
        "synthetic cpu.stat",
        100_000,
        100_000,
        1_000_000,
        (
            ind.CpuTrial(
                "synthetic-cpu-hog",
                0,
                10**9,
                ind.CpuCounters(0, 0, 0, 0),
                ind.CpuCounters(900_000, 10, 3, 50_000),
                measurement_id="m-0",  # D70: one identified measurement
                counter_series="synthetic-cgroup@boot-a",
            ),
        ),
        counter_series="synthetic-cgroup@boot-a",
    )
    report = _coord(c, judged=[PlannedJudgment("i-RES-CPU", lambda: evidence)])
    row = next(o for o in report.outcomes if o.case_id == "RES-CPU")
    assert row.verdict == e6.PASS  # the synthetic contract holds locally ...
    assert report.verdict == e6.UNCONFIRMED  # ... and never qualifies
    assert _has(report.acceptance, "only under formal acceptance")  # D70


# ---------------------------------------------------------------- B5 finalization


def test_d68_b5_the_coordinator_takes_no_finalization_bound_from_outside() -> None:
    assert "finalize" not in inspect.signature(run_e6).parameters


def test_d68_b5_a_spec_without_approved_run_bounds_is_refused(tmp_path: Path) -> None:
    def drop(doc: dict[str, Any]) -> None:
        del doc["run_bounds"]

    c = fk.coordinated_run(tmp_path / "ds", change_doc=drop)
    report = _coord(c)
    assert report.verdict == e6.FAIL
    assert report.outcomes == ()
    assert not any(e.get("kind") == "register" for e in c.world.ds.record_entries())


def test_d68_b5_a_finalization_past_its_approved_bound_is_never_judged(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    real = c.finish
    assert c.spec.run_bounds is not None
    limit = c.spec.run_bounds.finalization.max_duration_s

    def slow() -> None:
        real()
        c.clock.t += limit  # past the approved finalization bound

    c.finish = slow  # type: ignore[method-assign]
    report = _coord(c)
    assert report.verdict != e6.PASS
    assert report.acceptance is not None
    assert _has(report.acceptance, "did not finish")


def test_d68_b5_the_export_carries_the_approved_population_and_bounds(tmp_path: Path) -> None:
    import json

    c = fk.coordinated_run(tmp_path / "ds", change_doc=_with_independent("ISO-NNP"))
    report = _coord(c, judged=[PlannedJudgment("i-ISO-NNP", lambda: {"NoNewPrivs": "1"})])
    assert report.verdict == e6.PASS
    out = tmp_path / "out"
    result = art.export_run(
        c.spec,
        report,
        record_path=c.world.path,
        facts=c.facts,
        directory=out,
        execution_sha=E_SHA,
        approval_commit=V_SHA,
        clock_relations=fk.CLOCK_RELATIONS,
    )
    assert result.status == "complete", result.problems
    linkage = json.loads((out / art.LINKAGE).read_text())
    assert {i["category"] for i in linkage["population"]["instances"]} == {
        "fixed",
        "independent",
    }
    assert linkage["run_bounds"]["finalization"]["category"] == "non_destructive"
    assert result.manifest is not None
    trusted = str(result.manifest["manifest_sha256"])  # synthetic stand-in, out of band
    assessment = art.assess_export(
        c.spec, out, execution_sha=E_SHA, approval_commit=V_SHA, expected_digest=trusted
    )
    assert assessment.formal
    unauthenticated = art.assess_export(
        c.spec, out, execution_sha=E_SHA, approval_commit=V_SHA, expected_digest=None
    )
    assert not unauthenticated.formal


# ---------------------------------------------------------------- B6 integrated


def test_d68_b6_fc08_scenario_exports_formally(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run")
    report = _fc08(run)
    assert report.verdict == e6.PASS
    out = tmp_path / "out"
    result = art.export_run(
        run.spec,
        report,
        record_path=run.record_path,
        facts=run.facts,
        directory=out,
        execution_sha=E_SHA,
        approval_commit=V_SHA,
        clock_relations=fk.CLOCK_RELATIONS,
    )
    assert result.status == "complete", result.problems
    assert result.manifest is not None
    assessment = art.assess_export(
        run.spec,
        out,
        execution_sha=E_SHA,
        approval_commit=V_SHA,
        expected_digest=str(result.manifest["manifest_sha256"]),
    )
    assert assessment.formal
    assert assessment.execution_verdict == e6.PASS


@pytest.mark.parametrize("fail", ["cleanup", "emergency"])
def test_d68_b6_unsafe_states_still_halt_the_population_run(tmp_path: Path, fail: str) -> None:
    run = f08.fc08_run(tmp_path, run_fail=fail)
    report = _fc08(run)
    assert report.verdict == e6.FAIL
    statuses = {o.case_id: o.status for o in report.outcomes}
    assert statuses["FC-08"] == "unexecuted"  # never started after the unsafe state
    events = e6.load_record(run.record_path, dsw.DS_KEY, run.spec.manifest)
    attempt_id = str(run.world.attempt.attempt_id)
    assert not any(e.get("attempt_id") == attempt_id for e in events)
