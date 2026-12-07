"""W11 (provisional): the evidence export of a synthetic coordinated run,
into temporary directories only. Nothing is uploaded."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

from agent_core_supervisor.diagnostic import diag_path
from agent_core_supervisor.record import head_path
from support import e6_artifacts as art
from support import e6_fakes as fk
from support import supervisor_world as dsw
from support.e6_adapters import RawTrace
from support.e6_collect import CollectionResult
from support.e6_coordinator import CaseOutcome, RunReport, run_e6
from support.e6_harness import SYNTHETIC_TRUST

E_SHA, V_SHA = "e" * 40, "f" * 40


def _finished(tmp_path: Path, **kw: Any) -> tuple[fk.CoordinatedRun, RunReport]:
    c = fk.coordinated_run(tmp_path / "ds", **kw)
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
    return c, report


def _export(c: fk.CoordinatedRun, report: RunReport, out: Path, **kw: Any) -> art.ExportResult:
    return art.export_run(
        c.spec,
        report,
        record_path=c.world.path,
        facts=c.facts,
        directory=out,
        execution_sha=E_SHA,
        approval_commit=V_SHA,
        **{"clock_relations": fk.CLOCK_RELATIONS, **kw},
    )


def _verify(c: fk.CoordinatedRun, out: Path) -> list[str]:
    return art.verify_export(c.spec, out, execution_sha=E_SHA, approval_commit=V_SHA)


def test_a_finished_run_exports_completely_and_links(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    result = _export(c, report, tmp_path / "out")
    assert result.status == "complete", result.problems
    assert result.manifest is not None
    assert result.manifest["run_id"] == c.spec.run_id
    assert result.manifest["spec_digest"] == c.spec.digest
    assert result.manifest["execution_sha"] == E_SHA
    names = {e["path"] for e in result.manifest["files"]}
    assert names == {a.name for a in art.inventory(c.spec)}
    assert _verify(c, tmp_path / "out") == []
    envelope = json.loads((tmp_path / "out" / art.EXPORT).read_text())
    assert envelope["approval_commit"] == V_SHA


def test_an_existing_directory_is_never_written_into(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    (tmp_path / "out").mkdir()
    result = _export(c, report, tmp_path / "out")
    assert result.status == "incomplete"


def test_a_missing_diagnostic_record_makes_the_export_incomplete(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    diag_path(c.world.path).unlink()
    result = _export(c, report, tmp_path / "out")
    assert result.status == "incomplete"
    assert any("record/diagnostic.log" in p for p in result.problems)
    assert any("missing artifact record/diagnostic.log" in p for p in _verify(c, tmp_path / "out"))


def test_the_total_size_bound_holds(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    result = _export(c, report, tmp_path / "out", total_max_bytes=100)
    assert result.status == "incomplete"
    assert any("total bound" in p for p in result.problems)


def test_a_link_in_place_of_an_artifact_is_refused(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    head = head_path(c.world.path)
    elsewhere = tmp_path / "elsewhere.head"
    elsewhere.write_bytes(head.read_bytes())
    head.unlink()
    head.symlink_to(elsewhere)
    result = _export(c, report, tmp_path / "out")
    assert result.status == "incomplete"
    assert any("deadline-supervisor.head" in p for p in result.problems)


def test_tampering_after_the_export_is_found(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    out = tmp_path / "out"
    assert _export(c, report, out).status == "complete"
    (out / art.FACTS).write_text("{}")
    (out / "extra.txt").write_text("x\n")
    problems = _verify(c, out)
    assert any("differs" in p for p in problems)
    assert any("outside the manifest" in p for p in problems)


def test_an_export_is_bound_to_its_approval_and_code(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    out = tmp_path / "out"
    assert _export(c, report, out).status == "complete"
    assert art.verify_export(c.spec, out, execution_sha=E_SHA, approval_commit="0" * 40)
    assert art.verify_export(c.spec, out, execution_sha="0" * 40, approval_commit=V_SHA)
    envelope = json.loads((out / art.EXPORT).read_text())
    envelope["manifest"]["run_id"] = "run-other"
    (out / art.EXPORT).write_text(json.dumps(envelope))
    problems = _verify(c, out)
    assert any("run_id" in p for p in problems)
    assert any("own digest" in p for p in problems)


def test_trace_artifacts_are_linked_to_their_windows(tmp_path: Path) -> None:
    def need(doc: dict[str, Any]) -> None:
        doc["traces_required"] = ["w-x"]

    c, report = _finished(tmp_path, change_doc=need)
    missing = _export(c, report, tmp_path / "a")
    assert missing.status == "incomplete"
    assert any("trace/w-x.txt" in p for p in missing.problems)
    raw = RawTrace("# tracer: nop\n", {}, "0", "0", (0, 1))
    first = report.outcomes[0]
    assert first.collection is not None
    with_trace = dataclasses.replace(
        report,
        outcomes=(
            CaseOutcome(
                first.case_id,
                first.receipt,
                first.status,
                first.reasons,
                CollectionResult(first.collection.request, None, raw_traces={"w-x": raw}),
            ),
            *report.outcomes[1:],
        ),
    )
    present = _export(c, with_trace, tmp_path / "b")
    assert present.status == "complete", present.problems
    assert (tmp_path / "b" / "trace" / "w-x.txt").read_text() == raw.text
    # D67 (D66-08): the window's revalidation inputs are exported with it
    meta = json.loads((tmp_path / "b" / "trace" / "w-x.json").read_text())
    assert meta["window"] == [0, 1]
    assert meta["receipt"] == first.receipt
