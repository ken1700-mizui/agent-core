"""D70-B (15A, 15C): integrated synthetic scenarios through the
coordinator, the final acceptance, the export and the independent replay.

- 15A: a legitimately ADMITTED probe -- an approved slot of J-01 used after
  its stop was confirmed: the collector observes the invocation, the slot
  consumed once, the reservation the record shows, its end (the clean-up)
  and the reconciliation; the export carries it and the replay re-derives
  the verdict.
- 15C: FC-08 ALONE (no C-01 closure) through the actual P1, broker and
  supervisor logic over fakes, with an explicitly approved EMPTY diagnostic
  inventory; P1's outcome read from its own journal with its position.

Synthetic only; nothing is forced to PASS."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from agent_core.types.sandbox import SandboxState
from support import e6_artifacts as art
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_fc08 as f08
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_coordinator import RunReport, run_e6
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_replay import replay_export

V_SHA = "f" * 40


def _coord(c: Any, plan: Any = None, record_path: Path | None = None, **kw: Any) -> RunReport:
    return run_e6(
        c.spec,
        c.plan if plan is None else plan,
        adapters=kw.pop("adapters", c.adapters),
        record_path=record_path if record_path is not None else c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,
        **kw,
    )


def _export_and_replay(
    spec: e6.RunSpec, report: RunReport, record: Path, facts: Any, out: Path, preflight: Any
) -> Any:
    result = art.export_run(
        spec,
        report,
        record_path=record,
        facts=facts,
        directory=out,
        execution_sha=spec.execution_sha,
        approval_commit=V_SHA,
        clock_relations=fk.CLOCK_RELATIONS,
    )
    assert result.status == "complete", result.problems
    assert result.manifest is not None
    ledger = trust.ExportLedger()
    ledger.retain(spec.run_id, str(result.manifest["manifest_sha256"]))
    return replay_export(
        out,
        approved_spec_digest=spec.digest,
        execution_sha=spec.execution_sha,
        approval_commit=V_SHA,
        expected_digest=str(result.manifest["manifest_sha256"]),
        key=dsw.DS_KEY,
        trust=SYNTHETIC_TRUST,
        preflight_ledger=preflight,  # D121 (D-13): the authority's out-of-VM record
    )


def _has(verdict: e6.Verdict | None, text: str) -> bool:
    return verdict is not None and any(text in r for r in verdict.reasons)


# ---------------------------------------------------------------- 15A admitted probe


def test_15a_a_legitimately_admitted_probe_passes_end_to_end(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds", admitted_probe=True)
    report = _coord(c)
    assert report.verdict == e6.PASS, report.as_dict()
    stream = report.evidence.observations
    admitted = [o for o in stream if o.slot_id == "s-j01-admitted"]
    assert [(o.kind, o.status) for o in admitted] == [
        ("operation", "admitted"),
        ("cleanup", "completed"),
    ]
    assert admitted[1].payload["cleanup"] == "reservation_end"
    replay = _export_and_replay(c.spec, report, c.world.path, c.facts, tmp_path / "out", c.ledger)
    assert replay.verdict is not None
    assert replay.verdict.result == e6.PASS, replay.verdict.reasons


def test_15a_the_same_admission_approved_as_a_refusal_fails(tmp_path: Path) -> None:
    def refusal(doc: dict[str, Any]) -> None:
        for slot in doc["population"]["allocations"]:
            if slot["slot_id"] == "s-j01-admitted":
                slot.update(
                    expect="refused", side_effects="none", population_expect=None, cleanup="none"
                )

    c = fk.coordinated_run(tmp_path / "ds", admitted_probe=True, change_doc=refusal)
    report = _coord(c)
    assert report.verdict == e6.FAIL
    assert _has(report.acceptance, "new work was admitted")


def _j01_without_window(c: fk.CoordinatedRun) -> Any:
    """J-01's drive with the admission but WITHOUT letting its start window
    pass: the reservation has not ended when the case ends."""
    w = c.world
    receipt = c.receipts["J-01"]

    def drive(probe: Any) -> None:
        from agent_core.types.ids import ReceiptId

        w.boot.ms += 6_000
        w.ds.tick()
        w.boot.ms += 100
        w.ds.tick()
        w.sandbox.containers[ReceiptId(receipt)].state = SandboxState.STOPPED
        w.ds.release(ReceiptId(receipt))
        probe()

    return drive


def test_15a_an_admission_without_its_cleanup_is_never_pass(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds", admitted_probe=True)
    plan = list(c.plan)
    plan[1] = dataclasses.replace(plan[1], drive=_j01_without_window(c))
    report = _coord(c, plan=plan)
    assert report.verdict != e6.PASS
    cleanup = [
        o
        for o in report.evidence.observations
        if o.kind == "cleanup" and o.slot_id == "s-j01-admitted"
    ]
    assert [o.status for o in cleanup] == ["unknown"]


def test_15a_a_slot_is_never_consumed_twice(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds", admitted_probe=True)
    plan = list(c.plan)
    original = plan[1].drive

    def twice(probe: Any) -> None:
        original(probe)
        probe()  # no approved slot left: never made

    plan[1] = dataclasses.replace(plan[1], drive=twice)
    report = _coord(c, plan=plan)
    j01 = next(o for o in report.outcomes if o.case_id == "J-01")
    assert j01.status == "failed"
    assert any("no approved reserve slot left" in r for r in j01.reasons)
    assert report.verdict != e6.PASS


# ---------------------------------------------------------------- 15C standalone FC-08


def _fc08(run: f08.FC08Run, **kw: Any) -> RunReport:
    return run_e6(
        run.spec,
        kw.pop("plan", run.plan),
        adapters=kw.pop("adapters", run.adapters),
        record_path=run.record_path,
        key=dsw.DS_KEY,
        facts=run.facts,
        preflight_ledger=run.ledger,
        clock=run.clock,
        finish=run.finish,
        trust=SYNTHETIC_TRUST,
        **kw,
    )


def test_15c_fc08_alone_passes_with_an_approved_empty_inventory(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    assert run.spec.diag_approved_empty
    assert not run.spec.manifest.receipts  # no fixed receipt, no C-01
    report = _fc08(run)
    assert report.verdict == e6.PASS, report.as_dict()
    readings = [o for o in report.evidence.observations if o.kind == "p1_outcome"]
    assert len(readings) == 1
    assert readings[0].payload["final"] is True
    # D72 (D71-06): two identities -- the attempt's journal head and the
    # cost ledger's position (D70 asserted they were equal: the defect)
    assert readings[0].payload["journal_seq"] > 0
    assert readings[0].payload["attempt_head"] > 0
    assert readings[0].payload["journal_seq"] != readings[0].payload["attempt_head"]
    assert len(report.evidence.p1_snapshots) == 1
    replay = _export_and_replay(
        run.spec, report, run.record_path, run.facts, tmp_path / "out", run.ledger
    )
    assert replay.verdict is not None
    assert replay.verdict.result == e6.PASS, replay.verdict.reasons


def test_15c_without_the_explicit_approval_an_empty_inventory_is_unconfirmed(
    tmp_path: Path,
) -> None:
    def unapproved(doc: dict[str, Any]) -> None:
        del doc["diag_approved_empty"]

    run = f08.fc08_run(tmp_path / "run", standalone=True, change_doc=unapproved)
    report = _fc08(run)
    assert report.verdict == e6.UNCONFIRMED
    assert _has(report.acceptance, "not approved to be empty")


def test_15c_a_released_cost_hold_fails_alone(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)

    class Released(f08.JournalP1):
        def outcomes(self, attempt_ids: Any) -> Any:
            return {
                a: dataclasses.replace(o, reservation_state="RELEASED")
                for a, o in super().outcomes(attempt_ids).items()
            }

        def readings(self, attempt_ids: Any) -> list[dict[str, Any]]:
            return [{**r, "reservation_state": "RELEASED"} for r in super().readings(attempt_ids)]

    adapters = dataclasses.replace(run.adapters, p1_journal_reader=Released(run.world.st))
    report = _fc08(run, adapters=adapters)
    assert report.verdict == e6.FAIL
    # D72 (D71-06): the final reading is P1's journal itself; a reader's
    # claim of RELEASED contradicts it (a real release: test_d72_a_p1)
    assert _has(report.acceptance, "contradicts the journal")


def test_15c_without_a_journal_reading_the_outcome_is_never_pass(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)

    class Unpositioned(f08.JournalP1):
        """D72 (D71-06): no snapshot of P1's journal can be taken."""

        snapshot = None  # type: ignore[assignment]

    adapters = dataclasses.replace(run.adapters, p1_journal_reader=Unpositioned(run.world.st))
    report = _fc08(run, adapters=adapters)
    assert report.verdict != e6.PASS
    assert _has(report.acceptance, "no observation of P1's journal")
