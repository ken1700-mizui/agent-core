"""D70-B (D69-08, D69-09): the export carries every piece of original
evidence acceptance needs and no key; a LOCAL INDEPENDENT replay re-derives
the verdict from it (never from the report); tampering, omission and
substitution are never replayed as valid; integrity, completeness,
authenticity and correctness stay apart; and every byte the export writes
-- artifacts, manifest and envelope -- is inside its budget.

Temporary directories only; nothing is uploaded. Synthetic trust sources:
the authority's retained digest is a test ledger (``e6_trust``)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from support import e6_artifacts as art
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_coordinator import RunReport, run_e6
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_judged import PlannedJudgment
from support.e6_observations import CollectorTrust
from support.e6_replay import Replay, replay_export

V_SHA = "f" * 40  # the approval commit (synthetic)


def _iso(doc: dict[str, Any]) -> None:
    doc["cases"]["ISO-NNP"] = dict(doc["cases"]["J-01"])
    doc["population"]["instances"].append(
        {"instance_id": "i-ISO-NNP", "case_id": "ISO-NNP", "category": "independent"}
    )


def _finished(tmp_path: Path) -> tuple[fk.CoordinatedRun, RunReport]:
    c = fk.coordinated_run(tmp_path / "ds", change_doc=_iso)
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
        trust=SYNTHETIC_TRUST,
        judged=[PlannedJudgment("i-ISO-NNP", lambda: {"NoNewPrivs": "1"})],
    )
    return c, report


def _export(c: fk.CoordinatedRun, report: RunReport, out: Path, **kw: Any) -> art.ExportResult:
    return art.export_run(
        c.spec,
        report,
        record_path=c.world.path,
        facts=c.facts,
        directory=out,
        execution_sha=c.spec.execution_sha,  # E: the code the approved spec names
        approval_commit=V_SHA,
        **{"clock_relations": fk.CLOCK_RELATIONS, **kw},
    )


@pytest.fixture
def exported(tmp_path: Path) -> tuple[fk.CoordinatedRun, RunReport, Path, trust.ExportLedger]:
    c, report = _finished(tmp_path)
    assert report.verdict == e6.PASS, report.as_dict()
    out = tmp_path / "out"
    result = _export(c, report, out)
    assert result.status == "complete", result.problems
    assert result.manifest is not None
    ledger = trust.ExportLedger()  # the AUTHORITY retains the digest
    ledger.retain(c.spec.run_id, str(result.manifest["manifest_sha256"]))
    return c, report, out, ledger


def _replay(c: fk.CoordinatedRun, out: Path, ledger: trust.ExportLedger, **kw: Any) -> Replay:
    digest = ledger._digests.get(c.spec.run_id)
    return replay_export(
        out,
        approved_spec_digest=kw.pop("approved_spec_digest", c.spec.digest),
        execution_sha=c.spec.execution_sha,
        approval_commit=V_SHA,
        expected_digest=kw.pop("expected_digest", digest),
        key=kw.pop("key", dsw.DS_KEY),
        trust=kw.pop("trust", SYNTHETIC_TRUST),
        preflight_ledger=kw.pop("preflight_ledger", c.ledger),  # D121 (D-13): the authority's
    )


# ---------------------------------------------------------------- D69-08


def test_d69_08_the_export_carries_the_original_evidence(exported: Any) -> None:
    _, _, out, _ = exported
    names = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    for needed in (
        "runspec.json",
        "observations.json",
        "executions.json",
        "independents.json",
        "record/deadline-supervisor.log",
        "record/deadline-supervisor.head",
        "record/diagnostic.log",
        "record/diagnostic.head",
        "linkage.json",
        "facts.json",
        "clock.json",
    ):
        assert needed in names
    stream = json.loads((out / "observations.json").read_text())
    assert {o["kind"] for o in stream} >= {"operation", "independent", "seal"}


def test_d69_08_no_key_is_ever_exported(exported: Any) -> None:
    _, _, out, _ = exported
    for path in out.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert dsw.DS_KEY not in data
            assert SYNTHETIC_TRUST.key not in data


def test_d69_08_the_replay_re_derives_the_verdict(exported: Any) -> None:
    c, report, out, ledger = exported
    replay = _replay(c, out, ledger)
    assert replay.assessment.formal
    assert replay.verdict is not None
    assert replay.verdict.result == e6.PASS, replay.verdict.reasons
    assert replay.reported == report.acceptance.result  # compared, not used
    assert replay.problems == ()


def test_d69_08_the_replay_never_trusts_the_report(exported: Any) -> None:
    """The authority's trust source is another collector's: the replay
    FAILS although the report says PASS."""
    c, _, out, ledger = exported
    other = CollectorTrust(
        SYNTHETIC_TRUST.collector_id,
        b"another-synthetic-key-d70",
        "synthetic",
        SYNTHETIC_TRUST.session_id,
    )
    replay = _replay(c, out, ledger, trust=other)
    assert replay.verdict is not None
    assert replay.verdict.result == e6.FAIL
    assert replay.reported == e6.PASS
    assert any("the report says PASS" in p for p in replay.problems)


@pytest.mark.parametrize(
    "name",
    ["observations.json", "executions.json", "independents.json", "record/deadline-supervisor.log"],
)
def test_d69_08_tampering_is_never_replayed(exported: Any, name: str) -> None:
    c, _, out, ledger = exported
    target = out / name
    data = bytearray(target.read_bytes())
    data[len(data) // 2] ^= 0x01
    os.chmod(target, 0o600)
    target.write_bytes(bytes(data))
    replay = _replay(c, out, ledger)
    assert replay.verdict is None
    assert not replay.assessment.integrity


@pytest.mark.parametrize("name", ["observations.json", "executions.json", "record/diagnostic.log"])
def test_d69_08_omission_is_never_replayed(exported: Any, name: str) -> None:
    c, _, out, ledger = exported
    (out / name).unlink()
    replay = _replay(c, out, ledger)
    assert replay.verdict is None
    assert not (replay.assessment.integrity and replay.assessment.completeness)


def test_d69_08_a_rebuilt_manifest_is_not_authentic(exported: Any) -> None:
    """Substitution: the evidence changed AND the manifest and envelope
    rebuilt to match -- the authority's retained digest still differs."""
    c, _, out, ledger = exported
    target = out / "executions.json"
    docs = json.loads(target.read_text())
    docs = docs[:-1]  # one execution removed
    os.chmod(target, 0o600)
    target.write_text(json.dumps(docs))
    envelope = json.loads((out / "export.json").read_text())
    from support.e6_export import build_manifest

    names = [e["path"] for e in envelope["manifest"]["files"]]
    envelope["manifest"] = build_manifest(
        out,
        names,
        run_id=c.spec.run_id,
        spec_digest=c.spec.digest,
        execution_sha=c.spec.execution_sha,
        collection_id=c.spec.evidence["collection_id"],
    )
    os.chmod(out / "export.json", 0o600)
    (out / "export.json").write_text(json.dumps(envelope, sort_keys=True))
    replay = _replay(c, out, ledger)
    assert replay.assessment.integrity  # self-consistent ...
    assert not replay.assessment.authenticity  # ... but not the retained digest
    assert replay.verdict is None
    # with an authority that wrongly trusts the rebuilt digest, the replay
    # itself still refuses the evidence (correctness, apart)
    replay = _replay(c, out, ledger, expected_digest=envelope["manifest"]["manifest_sha256"])
    assert replay.verdict is not None
    assert replay.verdict.result != e6.PASS


def test_d69_08_a_spec_not_approved_by_the_authority_is_never_replayed(exported: Any) -> None:
    c, _, out, ledger = exported
    replay = _replay(c, out, ledger, approved_spec_digest="0" * 64)
    assert replay.verdict is None


def test_d69_08_a_run_without_evidence_exports_incomplete(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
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
        trust=None,  # refused before anything ran: no evidence
    )
    result = _export(c, report, tmp_path / "out")
    assert result.status == "incomplete"
    assert any("no evidence" in p for p in result.problems)


# ---------------------------------------------------------------- D69-09


def _on_disk(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def test_d69_09_every_written_byte_counts(exported: Any, tmp_path: Path) -> None:
    """Before: the envelope was written outside the budget (21,196 bytes
    approved, 22,598 written, reported complete)."""
    c, report, out, _ = exported
    total = _on_disk(out)
    again = _export(c, report, tmp_path / "exact", total_max_bytes=total)
    assert again.status == "complete"
    assert again.bytes_written == total == _on_disk(tmp_path / "exact")
    over = _export(c, report, tmp_path / "short", total_max_bytes=total - 1)
    assert over.status == "incomplete"
    assert any("total bound" in p for p in over.problems)
    assert _on_disk(tmp_path / "short") <= total - 1
    assert over.bytes_written == _on_disk(tmp_path / "short")


def test_d69_09_a_budget_below_the_minimal_envelope_writes_nothing(
    exported: Any, tmp_path: Path
) -> None:
    c, report, _, _ = exported
    result = _export(c, report, tmp_path / "tiny", total_max_bytes=10)
    assert result.status == "incomplete"
    assert _on_disk(tmp_path / "tiny") == 0
    assert result.bytes_written == 0


def test_d69_09_a_partial_write_stays_inside_the_budget(
    exported: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c, report, out, _ = exported
    total = _on_disk(out)
    real = art.write_new
    calls = {"n": 0}

    def failing(root: int, name: str, data: bytes) -> None:
        calls["n"] += 1
        if calls["n"] == 3:
            raise OSError("synthetic: the disk refused the write")
        real(root, name, data)

    monkeypatch.setattr(art, "write_new", failing)
    result = _export(c, report, tmp_path / "partial", total_max_bytes=total)
    assert result.status == "incomplete"
    written = tmp_path / "partial"
    assert _on_disk(written) <= total
    assert not any(p.name.startswith(".partial-") for p in written.rglob("*"))
    envelope = json.loads((written / "export.json").read_text())
    assert envelope["status"] == "incomplete"


def test_d69_09_envelope_growth_is_inside_the_budget(exported: Any, tmp_path: Path) -> None:
    """More problems make a larger envelope: it is still counted."""
    c, report, _, _ = exported
    result = _export(c, report, tmp_path / "noclock", clock_relations=None)
    assert result.status == "incomplete"
    written = _on_disk(tmp_path / "noclock")
    assert result.bytes_written == written
    tight = _export(
        c, report, tmp_path / "noclock-tight", clock_relations=None, total_max_bytes=written - 1
    )
    assert tight.status == "incomplete"
    assert _on_disk(tmp_path / "noclock-tight") <= written - 1
