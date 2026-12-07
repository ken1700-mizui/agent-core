"""W12 (provisional): the integrated SYNTHETIC validation -- coordinator,
fake adapters, original evidence, trace processing, export and the final
acceptance, end to end.

Synthetic contract verification only: the supervisor logic is real; the
cgroups, sandbox, clocks, unit, trace text and the protected lifecycle are
fakes. Nothing here shows the operating system's enforcement, and the
real E-6 entry point stays fail closed (the last test)."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor.diagnostic import diag_path
from support import e6_approved_runs
from support import e6_artifacts as art
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import supervisor_world as dsw
from support.e6_adapters import AdapterSet
from support.e6_coordinator import BLOCKED, RunReport, run_e6
from support.e6_harness import SYNTHETIC_TRUST

E_SHA, V_SHA = "e" * 40, "f" * 40
ROOT = Path(__file__).resolve().parents[2]


@dataclasses.dataclass
class Outcome:
    report: RunReport
    export: art.ExportResult | None
    problems: list[str]
    assessment: art.ExportAssessment | None = None

    @property
    def accepted(self) -> bool:
        """The whole synthetic pipeline: run PASS, export complete, verified,
        and (D67, D66-08) FORMAL: intact, complete and authentic against the
        trusted digest."""
        return (
            self.report.verdict == e6.PASS
            and self.export is not None
            and self.export.status == "complete"
            and not self.problems
            and self.assessment is not None
            and self.assessment.formal
        )


def pipeline(
    tmp_path: Path,
    *,
    plan: Callable[[fk.CoordinatedRun], list[Any]] | None = None,
    adapters: Callable[[fk.CoordinatedRun], Any] | None = None,
    before_export: Callable[[fk.CoordinatedRun], None] | None = None,
    **kw: Any,
) -> tuple[fk.CoordinatedRun, Outcome]:
    kw.setdefault("sv03", True)
    c = fk.coordinated_run(tmp_path / "ds", **kw)
    report = run_e6(
        c.spec,
        c.plan if plan is None else plan(c),
        adapters=c.adapters if adapters is None else adapters(c),
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,  # D70: the launcher's trust source
    )
    if report.verdict == BLOCKED or not report.outcomes:
        return c, Outcome(report, None, ["nothing ran"])
    if before_export is not None:
        before_export(c)
    out = tmp_path / "export"
    export = art.export_run(
        c.spec,
        report,
        record_path=c.world.path,
        facts=c.facts,
        directory=out,
        execution_sha=E_SHA,
        approval_commit=V_SHA,
        clock_relations=fk.CLOCK_RELATIONS,
    )
    problems = art.verify_export(c.spec, out, execution_sha=E_SHA, approval_commit=V_SHA)
    # the digest the export produced, handed over OUT OF BAND (a synthetic
    # stand-in for the trusted record): tampering after this point is found
    trusted = None if export.manifest is None else str(export.manifest["manifest_sha256"])
    assessment = art.assess_export(
        c.spec, out, execution_sha=E_SHA, approval_commit=V_SHA, expected_digest=trusted
    )
    return c, Outcome(report, export, problems, assessment)


def _replace(c: fk.CoordinatedRun, case_id: str, **changes: Any) -> list[Any]:
    return [
        dataclasses.replace(p, **changes) if p.request.case_id == case_id else p for p in c.plan
    ]


def _prepare_then(c: fk.CoordinatedRun, case_id: str, after: Callable[[], None]) -> list[Any]:
    planned = next(p for p in c.plan if p.request.case_id == case_id)

    def prepare() -> None:
        assert planned.prepare is not None
        planned.prepare()
        after()

    return _replace(c, case_id, prepare=prepare)


def test_the_integrated_synthetic_run_is_accepted(tmp_path: Path) -> None:
    c, outcome = pipeline(tmp_path)
    assert outcome.accepted, (outcome.report.as_dict(), outcome.problems)
    assert {o.case_id for o in outcome.report.outcomes} == {"FC-05", "J-01", "C-01", "SV-03"}
    assert outcome.export is not None
    names = {e["path"] for e in (outcome.export.manifest or {})["files"]}
    assert f"trace/w-{c.receipts['SV-03']}.txt" in names


# ---------------------------------------------------------------- negatives


def test_missing_adapter(tmp_path: Path) -> None:
    def no_trace(c: fk.CoordinatedRun) -> Any:
        return dataclasses.replace(c.adapters, trace_source=AdapterSet().trace_source)

    _, outcome = pipeline(tmp_path, adapters=no_trace)
    assert outcome.report.verdict == BLOCKED
    assert "trace_source" in outcome.report.missing_adapters
    assert not outcome.accepted


def test_unapproved_run_spec_never_loads(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    doc = e6._thaw(c.spec.source)
    with pytest.raises(e6.BoundsError, match="not an approved one"):
        e6.load_run_spec(doc, execution_sha=doc["execution_sha"], approved=frozenset())
    with pytest.raises(e6.BoundsError):
        e6.load_run_spec(
            doc, execution_sha=doc["execution_sha"], approved=e6_approved_runs.APPROVED_RUN_SPECS
        )


def test_altered_run_spec(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds", sv03=True)
    object.__setattr__(c.spec, "diag_scope", "another")
    report = run_e6(
        c.spec,
        c.plan,
        adapters=c.adapters,
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,  # D70: the launcher's trust source
    )
    assert report.verdict == e6.FAIL
    assert report.outcomes == ()


def test_missing_required_case(tmp_path: Path) -> None:
    _, outcome = pipeline(
        tmp_path, plan=lambda c: [p for p in c.plan if p.request.case_id != "C-01"]
    )
    assert not outcome.accepted
    assert any(o.status == "missing" and o.case_id == "C-01" for o in outcome.report.outcomes)


def test_missing_receipt(tmp_path: Path) -> None:
    """The case runs but its approved receipt is never registered."""
    _, outcome = pipeline(tmp_path, plan=lambda c: _replace(c, "C-01", prepare=lambda: None))
    assert not outcome.accepted
    assert outcome.report.verdict != e6.PASS


def test_duplicate_case_and_evidence_identity(tmp_path: Path) -> None:
    _, outcome = pipeline(tmp_path, plan=lambda c: [*c.plan, c.plan[0]])
    assert outcome.report.verdict == e6.FAIL
    assert sum(o.status == "duplicate" for o in outcome.report.outcomes) == 2


def test_contradictory_evidence_a_kill_of_another_cgroup(tmp_path: Path) -> None:
    import time

    def foreign_kill(c: fk.CoordinatedRun) -> list[Any]:
        planned = next(p for p in c.plan if p.request.case_id == "FC-05")

        def drive(probe: Any) -> None:
            planned.drive(probe)
            c.world.kill_log.append((time.monotonic_ns(), "not-ours"))  # during the case

        return _replace(c, "FC-05", drive=drive)

    _, outcome = pipeline(tmp_path, plan=foreign_kill)
    assert outcome.report.verdict == e6.FAIL
    assert not outcome.accepted


def test_failed_case_new_work_admitted(tmp_path: Path) -> None:
    """FC-05 probes admission before its stop: the probe is admitted -- an
    unapproved reservation in the record and no refusal shown."""

    def early(probe: Any, c: fk.CoordinatedRun) -> None:
        probe()
        c.world.boot.ms += 6_000
        c.world.ds.tick()

    _, outcome = pipeline(
        tmp_path, plan=lambda c: _replace(c, "FC-05", drive=lambda p: early(p, c))
    )
    assert outcome.report.verdict == e6.FAIL


def test_unconfirmed_termination(tmp_path: Path) -> None:
    def never_killed(c: fk.CoordinatedRun) -> list[Any]:
        return _prepare_then(
            c, "J-01", lambda: c.world.cg.fail_kill.add(fk.target_of(c.receipts["J-01"]))
        )

    _, outcome = pipeline(tmp_path, plan=never_killed)
    assert outcome.report.verdict != e6.PASS
    assert not outcome.accepted


def test_interrupted_collection(tmp_path: Path) -> None:
    def interrupted(probe: Any) -> None:
        raise RuntimeError("synthetic: interrupted")

    _, outcome = pipeline(tmp_path, plan=lambda c: _replace(c, "J-01", drive=interrupted))
    statuses = {o.case_id: o.status for o in outcome.report.outcomes}
    assert statuses["J-01"] == "failed"
    assert statuses["FC-05"] == "collected"  # one success never hides the failure
    assert outcome.report.verdict == e6.FAIL


def test_trace_loss(tmp_path: Path) -> None:
    def lossy(c: fk.CoordinatedRun) -> list[Any]:
        c.world.lose_trace = True
        return c.plan

    _, outcome = pipeline(tmp_path, plan=lossy)
    statuses = {o.case_id: o.status for o in outcome.report.outcomes}
    assert statuses["SV-03"] == "failed"
    assert outcome.export is not None
    assert outcome.export.status == "incomplete"  # the window's trace was never collected
    assert not outcome.accepted


def test_partial_preparation(tmp_path: Path) -> None:
    def broken(c: fk.CoordinatedRun) -> list[Any]:
        def fail() -> None:
            raise OSError("synthetic: preparation failed half-way")

        return _prepare_then(c, "C-01", fail)

    _, outcome = pipeline(tmp_path, plan=broken)
    statuses = {o.case_id: o.status for o in outcome.report.outcomes}
    assert statuses["C-01"] == "failed"
    assert outcome.report.verdict == e6.FAIL


def test_exhausted_time_budget(tmp_path: Path) -> None:
    def slow(c: fk.CoordinatedRun) -> list[Any]:
        planned = next(p for p in c.plan if p.request.case_id == "J-01")

        def drive(probe: Any) -> None:
            planned.drive(probe)
            c.clock.t += 9.0  # past the work budget (10 s less the 2 s reserve)

        return _replace(c, "J-01", drive=drive)

    _, outcome = pipeline(tmp_path, plan=slow)
    j01 = next(o for o in outcome.report.outcomes if o.case_id == "J-01")
    assert j01.status == "failed"
    # D67 (D66-05): a late return is a contract violation DETECTED after it,
    # never presented as the enforcement (the external protection is)
    assert any("after its deadline" in r and "detected" in r for r in j01.reasons)


def test_cleanup_failure(tmp_path: Path) -> None:
    _, outcome = pipeline(tmp_path, run_fail="cleanup")
    assert outcome.report.verdict == e6.FAIL
    # D67 (D66-05): the first case's clean-up is unverified; nothing else ran
    first, *rest = outcome.report.outcomes
    assert first.cleanup_verified is False
    assert {o.status for o in rest} == {"unexecuted"}


def test_emergency_intervention_never_establishes_the_deadline(tmp_path: Path) -> None:
    _, outcome = pipeline(tmp_path, run_fail="emergency")
    assert outcome.report.verdict == e6.FAIL
    # D67 (D66-05): the first case's emergency halts the run
    assert {o.status for o in outcome.report.outcomes} == {"emergency", "unexecuted"}
    assert not outcome.accepted


def test_incomplete_export(tmp_path: Path) -> None:
    _, outcome = pipeline(tmp_path, before_export=lambda c: diag_path(c.world.path).unlink())
    assert outcome.report.verdict == e6.PASS  # the run itself passed ...
    assert outcome.export is not None
    assert outcome.export.status == "incomplete"  # ... its export did not
    assert not outcome.accepted


def test_the_real_entry_point_stays_fail_closed() -> None:
    assert frozenset() == e6_approved_runs.APPROVED_RUN_SPECS
    assert AdapterSet().missing()  # every real adapter is a blocker
    real = (ROOT / "tests" / "unit" / "test_e6_real_env.py").read_text()
    assert "E6_ADAPTER_MISSING" in real
    assert "pytest.fail(" in real
    assert "pytest.skip" not in real
