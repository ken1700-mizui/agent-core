"""D67-B (D66-07 secure bounded export, D66-08 export authenticity):
permanent regressions. Temporary directories only; nothing is uploaded."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor.record import head_path
from support import e6_artifacts as art
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import supervisor_world as dsw
from support.e6_adapters import RawTrace
from support.e6_collect import CollectionResult
from support.e6_coordinator import CaseOutcome, RunReport, run_e6
from support.e6_export import canonical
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


def _assess(c: fk.CoordinatedRun, out: Path, digest: str | None) -> art.ExportAssessment:
    return art.assess_export(
        c.spec, out, execution_sha=E_SHA, approval_commit=V_SHA, expected_digest=digest
    )


def _with_window(report: RunReport, window_id: str) -> RunReport:
    first = report.outcomes[0]
    assert first.collection is not None
    raw = RawTrace("# tracer: nop\n", {}, "0", "0", (0, 1))
    collection = CollectionResult(first.collection.request, None, raw_traces={window_id: raw})
    replaced = CaseOutcome(first.case_id, first.receipt, first.status, first.reasons, collection)
    return dataclasses.replace(report, outcomes=(replaced, *report.outcomes[1:]))


def _everything(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*")}


# ---------------------------------------------------------------- D66-07


@pytest.mark.parametrize(
    "window_id", ["../../escaped", "a/b", ".hidden", "x" * 200, "w x", "..", "w\nx"]
)
def test_d66_07_an_unsafe_window_id_writes_nothing_anywhere(tmp_path: Path, window_id: str) -> None:
    """The D66 counterexample: a window id with ``../`` created a file
    outside the export. Every id is validated before ANY side effect."""

    def need(doc: dict[str, Any]) -> None:
        doc["traces_required"] = [window_id]

    c, report = _finished(tmp_path / "run", change_doc=need)
    before = _everything(tmp_path)
    out = tmp_path / "exp" / "out"
    (tmp_path / "exp").mkdir()
    result = _export(c, _with_window(report, window_id), out)
    assert result.status == "incomplete"
    assert any("refused before writing" in p for p in result.problems)
    assert not out.exists()
    assert _everything(tmp_path) - before == {"exp"}  # nothing created anywhere


def test_d66_07_an_empty_window_id_is_refused_with_the_spec(tmp_path: Path) -> None:
    def need(doc: dict[str, Any]) -> None:
        doc["traces_required"] = [""]

    with pytest.raises(e6.BoundsError):
        fk.coordinated_run(tmp_path / "ds", change_doc=need)


def test_d66_07_an_unsafe_export_directory_name_is_refused(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    result = _export(c, report, tmp_path / ".hidden")
    assert result.status == "incomplete"
    assert not (tmp_path / ".hidden").exists()


def test_d66_07_an_ancestor_link_of_the_export_is_refused(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "via").symlink_to(real)
    result = _export(c, report, tmp_path / "via" / "out")
    assert result.status == "incomplete"
    assert list(real.iterdir()) == []  # nothing written through the link


def test_d66_07_an_ancestor_link_of_a_source_is_refused(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    linked = tmp_path / "linked-ds"
    linked.symlink_to(c.world.path.parent)
    c.world.where = linked
    result = art.export_run(
        c.spec,
        report,
        record_path=linked / c.world.path.name,
        facts=c.facts,
        directory=tmp_path / "out",
        execution_sha=E_SHA,
        approval_commit=V_SHA,
        clock_relations=fk.CLOCK_RELATIONS,
    )
    assert result.status == "incomplete"
    assert any("link" in p for p in result.problems)


def test_d66_07_a_multiply_linked_source_is_refused(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    os.link(head_path(c.world.path), tmp_path / "second-name")
    result = _export(c, report, tmp_path / "out")
    assert result.status == "incomplete"
    assert any("multiply linked" in p for p in result.problems)


def test_d66_07_a_special_file_is_refused_without_blocking(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    head = head_path(c.world.path)
    head.unlink()
    os.mkfifo(head)  # opening it for reading would block without O_NONBLOCK
    result = _export(c, report, tmp_path / "out")
    assert result.status == "incomplete"
    assert any("not a regular file" in p for p in result.problems)


def test_d66_07_the_total_budget_holds_before_and_during_copying(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    limit = 2_000
    result = _export(c, report, tmp_path / "out", total_max_bytes=limit)
    assert result.status == "incomplete"
    written = sum(
        p.stat().st_size
        for p in (tmp_path / "out").rglob("*")
        if p.is_file() and p.name != art.EXPORT
    )
    assert written <= limit


def test_d66_07_a_source_changed_while_copied_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c, report = _finished(tmp_path)
    real_read = os.read
    record = c.world.path
    touched: list[int] = []

    def read(fd: int, n: int) -> bytes:
        data = real_read(fd, n)
        if not touched and data:
            touched.append(1)
            with record.open("ab") as f:
                f.write(b"appended while copied\n")
        return data

    monkeypatch.setattr(os, "read", read)
    result = _export(c, report, tmp_path / "out")
    assert result.status == "incomplete"
    assert any("changed while it was copied" in p for p in result.problems)


def test_d66_07_an_interrupted_write_leaves_no_partial_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c, report = _finished(tmp_path)
    real_write = os.write
    calls: list[int] = []

    def write(fd: int, data: Any) -> int:
        calls.append(1)
        if len(calls) == 3:
            raise OSError(28, "synthetic: no space left")
        return real_write(fd, data)

    monkeypatch.setattr(os, "write", write)
    result = _export(c, report, tmp_path / "out")
    assert result.status == "incomplete"
    names = _everything(tmp_path / "out")
    assert not any(".partial-" in n for n in names)


def test_d66_07_short_writes_are_completed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, report = _finished(tmp_path)
    real_write = os.write

    def one_byte(fd: int, data: Any) -> int:
        return real_write(fd, bytes(data[:1]))

    monkeypatch.setattr(os, "write", one_byte)
    result = _export(c, report, tmp_path / "out")
    assert result.status == "complete", result.problems
    assert (
        art.verify_export(c.spec, tmp_path / "out", execution_sha=E_SHA, approval_commit=V_SHA)
        == []
    )


# ---------------------------------------------------------------- D66-08


def _forge_report(out: Path, *, duplicate: bool) -> None:
    """The D66 counterexample: the report changed, its hash recomputed, the
    manifest's own digest recomputed, (optionally) a row duplicated."""
    report = json.loads((out / art.REPORT).read_text())
    report["verdict"] = "PASS"
    report["reasons"] = []
    data = json.dumps(report).encode()
    (out / art.REPORT).write_bytes(data)
    envelope = json.loads((out / art.EXPORT).read_text())
    manifest = envelope["manifest"]
    for entry in manifest["files"]:
        if entry["path"] == art.REPORT:
            entry.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
    if duplicate:
        manifest["files"].append(dict(manifest["files"][0]))
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    manifest["manifest_sha256"] = hashlib.sha256(canonical(body)).hexdigest()
    (out / art.EXPORT).write_text(json.dumps(envelope))


def test_d66_08_a_genuine_export_with_its_trusted_digest_is_formal(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    result = _export(c, report, tmp_path / "out")
    assert result.status == "complete", result.problems
    assert result.manifest is not None
    trusted = str(result.manifest["manifest_sha256"])  # handed over out of band
    a = _assess(c, tmp_path / "out", trusted)
    assert (a.integrity, a.completeness, a.authenticity) == (True, True, True), a.problems
    assert a.formal
    assert a.execution_verdict == report.verdict


def test_d66_08_a_forged_report_with_recomputed_hashes_is_not_authentic(
    tmp_path: Path,
) -> None:
    c, report = _finished(tmp_path, run_fail="limits")  # a run that FAILED
    result = _export(c, report, tmp_path / "out")
    assert result.manifest is not None
    trusted = str(result.manifest["manifest_sha256"])
    _forge_report(tmp_path / "out", duplicate=False)
    a = _assess(c, tmp_path / "out", trusted)
    assert a.integrity  # self-consistent: recomputed hashes prove nothing
    assert not a.authenticity
    assert not a.formal
    assert any("not the trusted one" in p for p in a.problems)


def test_d66_08_duplicated_manifest_rows_are_refused(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    result = _export(c, report, tmp_path / "out")
    assert result.manifest is not None
    _forge_report(tmp_path / "out", duplicate=True)
    a = _assess(c, tmp_path / "out", str(result.manifest["manifest_sha256"]))
    assert not a.integrity
    assert any("listed more than once" in p for p in a.problems)
    problems = art.verify_export(
        c.spec, tmp_path / "out", execution_sha=E_SHA, approval_commit=V_SHA
    )
    assert any("listed more than once" in p for p in problems)


def test_d66_08_without_a_trusted_digest_authenticity_is_unknown(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    _export(c, report, tmp_path / "out")
    a = _assess(c, tmp_path / "out", None)
    assert a.integrity
    assert a.completeness
    assert not a.authenticity
    assert not a.formal


def test_d66_08_an_incomplete_export_is_never_formal(tmp_path: Path) -> None:
    c, report = _finished(tmp_path)
    result = _export(c, report, tmp_path / "out", clock_relations={})
    assert result.status == "incomplete"
    assert any("clock relations" in p for p in result.problems)
    assert result.manifest is not None
    a = _assess(c, tmp_path / "out", str(result.manifest["manifest_sha256"]))
    assert a.authenticity
    assert not a.completeness
    assert not a.formal


def test_d66_08_the_linkage_and_revalidation_inputs_are_exported(tmp_path: Path) -> None:
    c, report = _finished(tmp_path, sv03=True)
    result = _export(c, report, tmp_path / "out")
    assert result.status == "complete", result.problems
    linkage = json.loads((tmp_path / "out" / art.LINKAGE).read_text())
    assert (linkage["run_id"], linkage["execution_sha"], linkage["approval_commit"]) == (
        c.spec.run_id,
        E_SHA,
        V_SHA,
    )
    assert linkage["spec_digest"] == c.spec.digest
    assert linkage["primary_record_id"] == c.spec.manifest.record_id
    assert {x["case_id"] for x in linkage["cases"]} == {"FC-05", "J-01", "C-01", "SV-03"}
    (window,) = sorted(c.spec.traces_required)
    meta = json.loads((tmp_path / "out" / "trace" / f"{window}.json").read_text())
    for key in (
        "stats",
        "online_before",
        "online_after",
        "window",
        "members_at_start",
        "known_at_start",
        "signal_results",
        "boot_id",
        "cgroup_id",
    ):
        assert key in meta
    clocks = json.loads((tmp_path / "out" / art.CLOCKS).read_text())
    assert clocks["synthetic"] is True
