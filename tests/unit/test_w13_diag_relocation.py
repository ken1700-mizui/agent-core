"""W13: DIAG-01 evidence that survives relocation, without giving up its
binding.

Before: the digest that binds a receipt-independent DIAG-01 execution to
its trusted observation covered the diagnostic record's absolute path (and
the key's hash), so an export replayed from any other directory could
never match its observation. Now the evidence has a stable IDENTITY (main
record, collection scope, run, approved inventory, approved-empty) and its
LOCATION is checked by acceptance: it must be the run's own evidence record
read with the run's key; its CONTENT is authenticated by the records' MAC
chains, heads and seal. Synthetic only; temporary directories."""

from __future__ import annotations

import dataclasses
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from support import e6_artifacts as art
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_harness as harness
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_coordinator import DEFERRED, run_e6
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_independent import IndependentExecution
from support.e6_judged import PlannedJudgment
from support.e6_observations import digest
from support.e6_replay import replay_export

V_SHA = "f" * 40


def _has(verdict: e6.Verdict, text: str) -> bool:
    return any(text in r for r in verdict.reasons)


def _diag_doc(doc: dict[str, Any]) -> None:
    doc["cases"]["DIAG-01"] = doc["cases"]["ISO-NNP"]
    doc["population"]["instances"].append(
        {"instance_id": "i-diag", "case_id": "DIAG-01", "category": "independent"}
    )


def _diag_run(where: Path, **source: Any) -> tuple[e6.RunSpec, cases.RunEvidence]:
    """The synthetic population run with a DIAG-01 instance whose evidence
    (a diagnostic source, ``source`` overriding its fields) the collector
    observed."""

    def observe(col: Any, spec: e6.RunSpec) -> tuple[IndependentExecution, ...]:
        fields: dict[str, Any] = {
            "record_path": where / "deadline-supervisor.log",
            "key": dsw.DS_KEY,
            "record_id": spec.manifest.record_id,
            "scope": spec.diag_scope,
            "run_id": spec.run_id,
            "required": spec.diag_required,
        }
        fields.update(source)
        ix = IndependentExecution(
            spec.run_id, "i-diag", "DIAG-01", cases.DiagnosticSource(**fields)
        )
        harness.observe_independent(col, ix)
        return (ix,)

    spec, evidence, _ = harness.population_run(where, change_doc=_diag_doc, observe=observe)
    return spec, evidence


def _accept(spec: e6.RunSpec, evidence: cases.RunEvidence) -> e6.Verdict:
    return cases.accept_e6(spec, evidence, trust=SYNTHETIC_TRUST)


def _private_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o600)


# ---------------------------------------------------------------- identity


def test_w13_the_identity_ignores_location_and_key_but_not_what_it_is(tmp_path: Path) -> None:
    base = cases.DiagnosticSource(tmp_path / "a.log", b"k" * 32, "rec", "scope", "run", (), False)
    moved = dataclasses.replace(base, record_path=tmp_path / "elsewhere" / "a.log")
    rekeyed = dataclasses.replace(base, key=b"j" * 32)
    assert digest(base) == digest(moved) == digest(rekeyed)
    for change in (
        {"record_id": "rec-2"},
        {"scope": "scope-2"},
        {"run_id": "run-2"},
        {"approved_empty": True},
    ):
        assert digest(dataclasses.replace(base, **change)) != digest(base)
    assert b"k" * 32 not in repr(cases.DiagnosticSource.evidence_identity(base)).encode()


# ---------------------------------------------------------------- acceptance


def test_w13_the_run_s_own_diagnostic_evidence_passes(tmp_path: Path) -> None:
    spec, evidence = _diag_run(tmp_path / "ds")
    assert _accept(spec, evidence).result == e6.PASS


def test_w13_a_copy_at_another_path_is_unauthorized(tmp_path: Path) -> None:
    """The identity no longer names the path: acceptance must refuse a copy
    of the same (authentic) record elsewhere."""
    elsewhere = tmp_path / "copy" / "deadline-supervisor.log"
    spec, evidence = _diag_run(tmp_path / "ds", record_path=elsewhere)
    for suffix in ("", ".head", ".diag", ".diag.head"):
        _private_copy(Path(f"{evidence.record_path}{suffix}"), Path(f"{elsewhere}{suffix}"))
    verdict = _accept(spec, evidence)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "unauthorized path")


def test_w13_a_link_to_the_run_s_record_is_unauthorized(tmp_path: Path) -> None:
    alias = tmp_path / "alias.log"
    spec, evidence = _diag_run(tmp_path / "ds", record_path=alias)
    alias.symlink_to(evidence.record_path)
    verdict = _accept(spec, evidence)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "unauthorized path")


def test_w13_another_key_is_refused(tmp_path: Path) -> None:
    spec, evidence = _diag_run(tmp_path / "ds", key=b"another-synthetic-record-key-w13")
    verdict = _accept(spec, evidence)
    assert verdict.result == e6.FAIL
    assert _has(verdict, "the run's record key")


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"scope": "scope-other"}, "not the approved collection"),
        ({"record_id": "record-other"}, "not the approved collection"),
        ({"run_id": "run-other"}, "another run"),
    ],
)
def test_w13_an_incorrect_collection_identity_fails(
    tmp_path: Path, change: dict[str, Any], why: str
) -> None:
    spec, evidence = _diag_run(tmp_path / "ds", **change)
    verdict = _accept(spec, evidence)
    assert verdict.result == e6.FAIL
    assert _has(verdict, why), verdict.reasons


def test_w13_substituted_diagnostic_content_is_never_pass(tmp_path: Path) -> None:
    spec, evidence = _diag_run(tmp_path / "ds")
    _, other = _diag_run(tmp_path / "other")  # another run's (authentic) collection
    target = Path(f"{evidence.record_path}.diag")
    shutil.copyfile(Path(f"{other.record_path}.diag"), target)
    shutil.copyfile(Path(f"{other.record_path}.diag.head"), Path(f"{target}.head"))
    verdict = _accept(spec, evidence)
    assert verdict.result != e6.PASS


def test_w13_tampered_or_missing_diagnostic_evidence_is_never_pass(tmp_path: Path) -> None:
    spec, evidence = _diag_run(tmp_path / "ds")
    target = Path(f"{evidence.record_path}.diag")
    data = bytearray(target.read_bytes())
    data[len(data) // 2] ^= 0x01
    target.write_bytes(bytes(data))
    assert _accept(spec, evidence).result != e6.PASS
    target.unlink()
    verdict = _accept(spec, evidence)
    assert verdict.result != e6.PASS


def test_w13_the_wrapper_cannot_rebind_an_observed_identity(tmp_path: Path) -> None:
    spec, evidence = _diag_run(tmp_path / "ds")
    (ix,) = [i for i in evidence.independents if i.case_id == "DIAG-01"]
    other_scope = dataclasses.replace(ix, evidence=dataclasses.replace(ix.evidence, scope="x"))
    rest = tuple(i for i in evidence.independents if i is not ix)
    verdict = _accept(spec, dataclasses.replace(evidence, independents=(*rest, other_scope)))
    assert verdict.result == e6.FAIL
    assert _has(verdict, "not the observed evidence")


def test_w13_an_execution_s_diagnostic_source_is_contained_too(tmp_path: Path) -> None:
    spec, evidence = _diag_run(tmp_path / "ds")
    first, *rest = evidence.executions
    foreign = cases.DiagnosticSource(
        tmp_path / "foreign.log", dsw.DS_KEY, "rec", spec.diag_scope, spec.run_id, ()
    )
    bad = dataclasses.replace(first, diagnostic=foreign)
    verdict = _accept(spec, dataclasses.replace(evidence, executions=(bad, *rest)))
    assert verdict.result == e6.FAIL
    assert _has(verdict, "unauthorized path")


# ---------------------------------------------------------------- coordinator, export, replay


def _coordinated_diag(tmp_path: Path) -> tuple[fk.CoordinatedRun, Any]:
    def diag(doc: dict[str, Any]) -> None:
        doc["cases"]["DIAG-01"] = dict(doc["cases"]["J-01"])
        doc["population"]["instances"].append(
            {"instance_id": "i-DIAG-01", "case_id": "DIAG-01", "category": "independent"}
        )

    c = fk.coordinated_run(tmp_path / "ds", change_doc=diag)

    def collect() -> cases.DiagnosticSource:
        return cases.DiagnosticSource(
            c.world.path,
            dsw.DS_KEY,
            c.spec.manifest.record_id,
            c.spec.diag_scope,
            c.spec.run_id,
            c.spec.diag_required,
        )

    report = run_e6(
        c.spec,
        c.plan,
        adapters=c.adapters,
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,
        judged=[PlannedJudgment("i-DIAG-01", collect)],
    )
    return c, report


def test_w13_diag01_runs_through_the_coordinator(tmp_path: Path) -> None:
    """The diagnostic collection is sealed by the finalization: DIAG-01's
    row is judged by the final acceptance only (before: UNCONFIRMED)."""
    _, report = _coordinated_diag(tmp_path)
    row = next(o for o in report.outcomes if o.case_id == "DIAG-01")
    assert row.verdict == DEFERRED
    assert report.acceptance is not None
    assert report.acceptance.result == e6.PASS
    assert report.verdict == e6.PASS, report.as_dict()


def test_w13_the_export_replays_from_different_directories(tmp_path: Path) -> None:
    """Before: the replay of a DIAG-01 export could never match its
    observation (the digest named the original path)."""
    c, report = _coordinated_diag(tmp_path)
    out = tmp_path / "out"
    result = art.export_run(
        c.spec,
        report,
        record_path=c.world.path,
        facts=c.facts,
        directory=out,
        execution_sha=c.spec.execution_sha,
        approval_commit=V_SHA,
        clock_relations=fk.CLOCK_RELATIONS,
    )
    assert result.status == "complete", result.problems
    assert result.manifest is not None
    ledger = trust.ExportLedger()
    ledger.retain(c.spec.run_id, str(result.manifest["manifest_sha256"]))
    for place in ("first", "second/deeper"):
        moved = tmp_path / "moved" / place
        shutil.copytree(out, moved)
        replay = replay_export(
            moved,
            approved_spec_digest=c.spec.digest,
            execution_sha=c.spec.execution_sha,
            approval_commit=V_SHA,
            expected_digest=str(result.manifest["manifest_sha256"]),
            key=dsw.DS_KEY,
            trust=SYNTHETIC_TRUST,
        )
        assert replay.verdict is not None, replay.problems
        assert replay.verdict.result == e6.PASS, replay.verdict.reasons
        assert replay.problems == ()
