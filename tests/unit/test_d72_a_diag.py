"""D72 (D71-07): DIAG-01 evidence that survives relocation without giving up
its binding. Adapted from W13 (``tests/unit/test_w13_diag_relocation.py``
at ``8494cd0`` on ``dev/parallel-infrastructure-development``), with the
completed collection's authenticated CONTENT bound as well.

Before: the digest binding the DIAG-01 execution to its trusted observation
covered the record's absolute path, so a relocated copy never matched. Now
the identity is the record, collection, run and approved inventory; the
content is the digest of the collection's authenticated rows, observed when
the collection is complete; the location must be the run's own evidence
record read with the run's key. Synthetic only; temporary directories."""

from __future__ import annotations

import dataclasses
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support import supervisor_world as dsw
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_independent import IndependentExecution
from support.e6_observations import digest, reseal, resign


def _diag_doc(doc: dict[str, Any]) -> None:
    doc["cases"]["DIAG-01"] = doc["cases"]["ISO-NNP"]
    doc["population"]["instances"].append(
        {"instance_id": "i-diag", "case_id": "DIAG-01", "category": "independent"}
    )


def _diag_run(where: Path, **source: Any) -> tuple[e6.RunSpec, cases.RunEvidence]:
    def observe(col: Any, spec: e6.RunSpec) -> tuple[IndependentExecution, ...]:
        fields: dict[str, Any] = {
            "record_path": where / "deadline-supervisor.log",
            "key": dsw.DS_KEY,
            "record_id": spec.manifest.record_id,
            "scope": spec.diag_scope,
            "run_id": spec.run_id,
            "required": spec.diag_required,
            # D125b-1 2: the collection the source is (its .diag's genesis id)
            "collection_id": cases.diagnostic_collection_id(where / "deadline-supervisor.log"),
        }
        fields.update(source)
        ix = IndependentExecution(
            spec.run_id, "i-diag", "DIAG-01", cases.DiagnosticSource(**fields)
        )
        harness.observe_independent(col, ix)  # after the collection was sealed
        return (ix,)

    spec, evidence, _ = harness.population_run(where, change_doc=_diag_doc, observe=observe)
    return spec, evidence


def _accept(spec: e6.RunSpec, evidence: cases.RunEvidence) -> e6.Verdict:
    return cases.accept_e6(spec, evidence, trust=SYNTHETIC_TRUST)


def _has(verdict: e6.Verdict, text: str) -> bool:
    return any(text in r for r in verdict.reasons)


def _relocated(evidence: cases.RunEvidence, src: Path, dst: Path) -> cases.RunEvidence:
    """The run's evidence directory copied to ``dst`` and every path moved."""
    shutil.copytree(src, dst)
    moved = dst / evidence.record_path.name

    def move(ix: Any) -> Any:
        if isinstance(ix.evidence, cases.DiagnosticSource):
            return dataclasses.replace(
                ix, evidence=dataclasses.replace(ix.evidence, record_path=moved)
            )
        return ix

    return dataclasses.replace(
        evidence, record_path=moved, independents=tuple(move(i) for i in evidence.independents)
    )


def _diag(evidence: cases.RunEvidence) -> Any:
    return next(i for i in evidence.independents if i.case_id == "DIAG-01")


def test_d71_07_relocation_to_two_directories_keeps_the_verdict(tmp_path: Path) -> None:
    """The D71 counterexample: the original run passed; a relocated copy
    failed because the evidence digest held the original path."""
    spec, evidence = _diag_run(tmp_path / "ds")
    assert _accept(spec, evidence).result == e6.PASS
    for name in ("one", "two"):
        moved = _relocated(evidence, tmp_path / "ds", tmp_path / name / "ds")
        assert _accept(spec, moved).result == e6.PASS, name
    original = _diag(evidence).evidence
    assert digest(original) == digest(_diag(moved).evidence)  # identity: no location, no key
    assert original.content_identity() == _diag(moved).evidence.content_identity()


def test_d71_07_a_copy_elsewhere_or_a_link_is_not_the_runs_record(tmp_path: Path) -> None:
    spec, evidence = _diag_run(tmp_path / "ds")
    copy = tmp_path / "elsewhere" / "deadline-supervisor.log"
    copy.parent.mkdir()
    shutil.copyfile(evidence.record_path, copy)
    os.chmod(copy, 0o600)
    link = tmp_path / "link.log"
    link.symlink_to(evidence.record_path)
    for path in (copy, link):
        ix = _diag(evidence)
        moved = dataclasses.replace(ix, evidence=dataclasses.replace(ix.evidence, record_path=path))
        verdict = _accept(
            spec,
            dataclasses.replace(
                evidence, independents=tuple(moved if i is ix else i for i in evidence.independents)
            ),
        )
        assert verdict.result == e6.FAIL
        assert _has(verdict, "not the run's evidence record")


def test_d71_07_another_key_or_collection_identity_is_refused(tmp_path: Path) -> None:
    spec, evidence = _diag_run(tmp_path / "ds", key=b"another-synthetic-record-key-d72")
    verdict = _accept(spec, evidence)
    assert verdict.result != e6.PASS
    assert _has(verdict, "not read with the run's record key")
    spec, evidence = _diag_run(tmp_path / "ds2", scope="another-scope")
    assert _accept(spec, evidence).result != e6.PASS


def test_d71_07_tampered_content_after_relocation_is_never_pass(tmp_path: Path) -> None:
    spec, evidence = _diag_run(tmp_path / "ds")
    moved = _relocated(evidence, tmp_path / "ds", tmp_path / "moved" / "ds")
    data = bytearray(moved.record_path.read_bytes())
    data[len(data) // 2] ^= 0x01
    moved.record_path.write_bytes(bytes(data))
    assert _accept(spec, moved).result != e6.PASS


def test_d71_07_content_observed_before_completion_is_not_final(tmp_path: Path) -> None:
    spec, evidence = _diag_run(tmp_path / "ds")
    seen = next(o for o in evidence.observations if o.instance_id == "i-diag")
    for content, why in ((None, "no completed collection content"), ("0" * 64, "not the observed")):
        payload = {k: v for k, v in seen.payload.items() if k != "content_digest"}
        if content is not None:
            payload["content_digest"] = content
        changed = resign(seen, harness.SYNTHETIC_TRUST, payload=payload)
        stream = reseal(
            [changed if o is seen else o for o in evidence.observations], harness.SYNTHETIC_TRUST
        )
        verdict = _accept(spec, dataclasses.replace(evidence, observations=stream))
        assert verdict.result != e6.PASS
        assert _has(verdict, why), verdict.reasons


@pytest.mark.parametrize("missing", ["observation", "record"])
def test_d71_07_missing_observations_or_records_are_never_pass(
    tmp_path: Path, missing: str
) -> None:
    spec, evidence = _diag_run(tmp_path / "ds")
    if missing == "observation":
        kept = [o for o in evidence.observations if o.instance_id != "i-diag"]
        evidence = dataclasses.replace(evidence, observations=reseal(kept, SYNTHETIC_TRUST))
    else:
        moved = _relocated(evidence, tmp_path / "ds", tmp_path / "moved" / "ds")
        moved.record_path.unlink()
        evidence = moved
    assert _accept(spec, evidence).result != e6.PASS
