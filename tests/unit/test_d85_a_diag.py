"""D85-C: DR-2, DIAG-01 evidence relocation (target A first; shared).

DR-2 (D78, 6): DIAG-01 evidence must verify when it is reconstructed or
used at another location, and must not when its content or identity is
changed. D71-07 (W13) made the DIAG-01 evidence identity path-free (record,
collection, run, approved inventory) and bound the completed collection's
authenticated CONTENT; the location is checked by acceptance
(``contained_diagnostic``: the run's own record, read with the run's key).

Here the DIAG-01 run goes through the WHOLE formal path, relocated twice:
by the replay into the authority's retained evidence, and by D85-B into
acceptance's private copy. Authorized relocation keeps the verdict;
changed content, a substituted collection or identity, or a diagnostic
source that is not the run's retained record does not.

D85-C correction (evidence ownership): a diagnostic source that does not
read the run's retained record was accepted INTO a bundle (and refused
only later, at acceptance); the authority now refuses it when it makes the
bundle, and at every verification, like the record and the P1 snapshots.
"""

from __future__ import annotations

import dataclasses
import importlib
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_observations import digest

_d76: Any = importlib.import_module("test_d76_a_shared")
_d72: Any = importlib.import_module("test_d72_a_diag")
_d83: Any = importlib.import_module("test_d83_a_shared")
stub_replay = _d76.stub_replay
RECORD_FILES: tuple[str, ...] = _d76.RECORD_FILES
bounded = _d83.bounded
_fds = _d83._fds

SYNTHETIC = ("synthetic provenance never qualifies",)


def _diag_of(evidence: Any) -> Any:
    return next(i for i in evidence.independents if i.case_id == "DIAG-01")


def _with_source(evidence: Any, **change: Any) -> Any:
    ix = _diag_of(evidence)
    moved = dataclasses.replace(ix, evidence=dataclasses.replace(ix.evidence, **change))
    return dataclasses.replace(
        evidence, independents=tuple(moved if i is ix else i for i in evidence.independents)
    )


@pytest.fixture
def diag_authority(
    tmp_path: Path, stub_replay: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> dict[str, Any]:
    """An authority over a run WITH a DIAG-01 independent execution. The
    stand-in replay relocates the diagnostic source with the record, as the
    real replay does (it binds the source to the exported record)."""
    spec, evidence = _d72._diag_run(tmp_path / "ds")
    stub_replay["evidence"] = evidence
    module = sys.modules["d76_stub_replay"]
    copy: Callable[..., Any] = module.replay_export
    state: dict[str, Any] = {"source": {}, "files": tmp_path / "ds"}

    def replay_export(directory: Path, *, workdir: Path, **kw: Any) -> Any:
        out = copy(directory, workdir=workdir, **kw)
        for name in RECORD_FILES:
            shutil.copyfile(Path(state["files"]) / name, workdir / name)
            os.chmod(workdir / name, 0o600)
        change = {"record_path": out.evidence.record_path, **state["source"]}
        out.evidence = _with_source(out.evidence, **change)
        return out

    monkeypatch.setattr(module, "replay_export", replay_export)
    export = tmp_path / "export"
    export.mkdir()
    for name in RECORD_FILES:
        shutil.copyfile(evidence.record_path.parent / name, export / name)
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    data = trust.runspec_input(spec)
    (inputs / trust.RUNSPEC_INPUT).write_bytes(data)
    os.chmod(inputs / trust.RUNSPEC_INPUT, 0o444)
    root = tmp_path / "authority"
    root.mkdir(mode=0o700)
    launcher = trust.SyntheticLauncher(
        _d76.ANCHOR, record_key=dsw.DS_KEY, evidence_root=root, max_retained=2
    )
    grant = launcher.grant(
        _d76._identity(spec), harness.SYNTHETIC_TRUST, {trust.RUNSPEC_INPUT: data}
    )
    launcher.ledger.retain(spec.run_id, "d" * 64)
    return {"spec": spec, "launcher": launcher, "grant": grant, "inputs": inputs,
            "export": export, "root": root, "evidence": evidence, "state": state,
            "tmp": tmp_path}  # fmt: skip


def _verify(a: dict[str, Any]) -> trust.VerifiedRun:
    bundle: trust.VerifiedRun = a["launcher"].verify_run(
        a["grant"], run_id=a["spec"].run_id, input_root=a["inputs"], export_dir=a["export"]
    )
    return bundle


def _formal(a: dict[str, Any], bundle: Any) -> e6.Verdict:
    return trust.formal_acceptance(
        a["spec"], bundle, anchor=_d76.ANCHOR, collector=harness.SYNTHETIC_TRUST,
        ledger=a["launcher"].ledger,
    )  # fmt: skip


def _inner(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, e6.Verdict, str | None]]:
    """Record what ``_accept`` was given and what it decided, with the
    diagnostic content identity read DURING the use (the private copy is
    removed afterwards)."""
    seen: list[tuple[Any, e6.Verdict, str | None]] = []
    real: Callable[..., Any] = getattr(trust, "_accept")  # noqa: B009

    def wrapped(spec: Any, evidence: Any, collector: Any, *, formal: bool) -> Any:
        verdict = real(spec, evidence, collector, formal=formal)
        seen.append((evidence, verdict, _diag_of(evidence).evidence.content_identity()))
        return verdict

    monkeypatch.setattr(trust, "_accept", wrapped)
    return seen


def test_d85_c_the_effective_uid_is_recorded() -> None:
    print(f"\nD85-C euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d85_c_diag_01_relocated_twice_keeps_its_verdict(
    diag_authority: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = diag_authority
    assert cases.accept_e6(a["spec"], a["evidence"], trust=harness.SYNTHETIC_TRUST).result == (
        e6.PASS
    )  # the original run, at its original place
    bundle = _verify(a)
    retained = _diag_of(bundle.evidence).evidence
    assert retained.record_path == bundle.evidence.record_path  # moved by the replay
    seen = _inner(monkeypatch)
    for _ in range(2):
        with bounded():
            verdict = _formal(a, bundle)
        assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert len(seen) == 2
    original = _diag_of(a["evidence"]).evidence
    for used, inner, content in seen:
        assert inner.result == e6.PASS, inner.reasons  # DIAG-01 judged and passed
        source = _diag_of(used).evidence
        assert source.record_path == used.record_path  # moved again, with the record
        assert Path(bundle.evidence_dir) not in Path(source.record_path).parents
        assert digest(source) == digest(original)  # identity: no location
        assert content is not None
        assert content == original.content_identity()  # the same authenticated content


def test_d85_c_a_source_outside_the_retained_record_is_refused_at_retention(
    diag_authority: Any,
) -> None:
    """Unauthorized location: the source still reads the ORIGINAL record,
    outside what the authority retained."""
    a = diag_authority
    a["state"]["source"] = {"record_path": a["evidence"].record_path}
    with bounded(), pytest.raises(trust.TrustError, match="diagnostic source"):
        _verify(a)
    assert list(a["root"].iterdir()) == []
    assert (a["launcher"].ledger._locks, a["launcher"].ledger._dirs) == ({}, {})


def test_d85_c_a_source_moved_out_of_the_bundle_is_refused_at_verification(
    diag_authority: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = diag_authority
    bundle = _verify(a)
    outside = _with_source(bundle.evidence, record_path=a["evidence"].record_path)
    seen = _inner(monkeypatch)
    with bounded():
        verdict = _formal(a, dataclasses.replace(bundle, evidence=outside))
    assert verdict.result == e6.FAIL
    assert seen == []  # never used


@pytest.mark.parametrize(
    ("field", "value"),
    [("scope", "another-scope"), ("run_id", "another-run"), ("record_id", "another-record")],
)
def test_d85_c_a_substituted_identity_is_never_pass(
    diag_authority: Any, monkeypatch: pytest.MonkeyPatch, field: str, value: str
) -> None:
    a = diag_authority
    a["state"]["source"] = {field: value}
    bundle = _verify(a)
    seen = _inner(monkeypatch)
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    assert seen[0][1].result == e6.FAIL


def test_d85_c_another_collection_with_the_same_identity_is_never_pass(
    diag_authority: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Substituted diagnostic evidence: the record files of ANOTHER run of
    the same approved spec, relocated in the place of this run's."""
    a = diag_authority
    _d72._diag_run(a["tmp"] / "other")
    a["state"]["files"] = a["tmp"] / "other"
    bundle = _verify(a)
    seen = _inner(monkeypatch)
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.reasons != SYNTHETIC
    assert seen[0][1].result != e6.PASS


def test_d85_c_changed_diagnostic_content_is_never_pass(
    diag_authority: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = diag_authority
    bundle = _verify(a)
    diag = Path(bundle.evidence_dir, "deadline-supervisor.log.diag")
    os.chmod(diag, 0o600)
    data = bytearray(diag.read_bytes())
    data[len(data) // 2] ^= 0x01
    diag.write_bytes(bytes(data))
    os.chmod(diag, 0o400)
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.reasons == ("the retained evidence: its content is not the verified content",)


def test_d85_c_diagnostic_content_changed_before_retention_is_never_pass(
    diag_authority: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Changed before the bundle binds it: the retention check cannot see
    it, the authenticated collection content does."""
    a = diag_authority
    changed = a["tmp"] / "changed"
    shutil.copytree(a["tmp"] / "ds", changed)
    diag = changed / "deadline-supervisor.log.diag"
    data = bytearray(diag.read_bytes())
    data[len(data) // 2] ^= 0x01
    diag.write_bytes(bytes(data))
    a["state"]["files"] = changed
    bundle = _verify(a)
    seen = _inner(monkeypatch)
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.reasons != SYNTHETIC
    assert seen[0][1].result != e6.PASS


def test_d85_c_relocation_leaves_nothing_behind(diag_authority: Any, tmp_path: Path) -> None:
    a = diag_authority
    before = _fds()
    bundle = _verify(a)
    with bounded():
        assert _formal(a, bundle).reasons == SYNTHETIC
    assert a["launcher"].release(bundle) is True
    assert _fds() == before
    assert list(a["root"].iterdir()) == []
