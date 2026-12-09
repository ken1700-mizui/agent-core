"""D85-C: DR-2, DIAG-01 evidence relocation (target A first; shared).

DR-2 (D78, 6): DIAG-01 evidence must verify when it is reconstructed or
used at another location, and must not when its content or identity is
changed. D71-07 (W13) made the DIAG-01 evidence identity path-free (record,
collection, run, approved inventory) and bound the completed collection's
authenticated CONTENT; the location is checked by acceptance
(``contained_diagnostic``: the run's own record, read with the run's key).

Here the DIAG-01 run goes through the WHOLE formal path, relocated twice:
by the replay into the authority's retained evidence, and by D85-B into
acceptance's private copy (D123: by the C6 pipeline into the verified bytes
of the lease; the evidence the use is given names no file -- its paths are
unopenable -- and the source's rows are the ones C4 verified). Authorized
relocation keeps the verdict;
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
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_formal_authority as fa
from support import e6_formal_world as fw
from support import e6_harness as harness
from support import e6_trust as trust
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
    real replay does (it binds the source to the exported record).

    D123 (W-C3a, W62 D-1): over the trusted launcher (``e6_formal_world``;
    the D76 dict shape of ``e6_formal_authority``). ``state["files"]`` is
    where the replay's record files come from and ``state["source"]`` a
    change of the relocated source, as before."""
    spec, evidence = _d72._diag_run(tmp_path / "ds")
    state: dict[str, Any] = {"source": {}}

    def change(ev: Any) -> Any:
        return _with_source(ev, **state["source"]) if state["source"] else ev

    w = fw.make_world(
        tmp_path, monkeypatch, spec, evidence, max_retained=2, replay=fa.REPLAY,
        state=stub_replay,
    )  # fmt: skip
    stub_replay["change"] = change
    state["files"] = stub_replay["files"]

    def set_files(where: Path) -> None:
        stub_replay["files"] = where

    return {"spec": spec, "launcher": w.launcher._authority, "grant": w.launch.grant,
            "inputs": w.inputs, "export": w.export, "root": w.root, "evidence": evidence,
            "state": state, "tmp": tmp_path, "world": w, "set_files": set_files}  # fmt: skip


def _verify(a: dict[str, Any]) -> trust.VerifiedRun:
    return fa.verify(a)


def _formal(a: dict[str, Any], bundle: Any) -> e6.Verdict:
    return fa.formal(a, bundle)


def _inner(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, e6.Verdict, str | None]]:
    """Record what the use was given and what it decided, with the
    diagnostic content read DURING the use. D123: the use is
    ``e6_cases._accept_verified`` on the C6 lease (it was ``_accept`` on the
    private copy); the content is the digest of the rows C4 verified."""
    seen: list[tuple[Any, e6.Verdict, str | None]] = []
    judged: list[Any] = []
    real: Callable[..., Any] = cases._accept_verified
    real_judge: Callable[..., Any] = cases._judge

    def judge(spec: Any, evidence: Any, *args: Any, **kw: Any) -> Any:
        judged.append(evidence)  # the evidence the judgement was given
        return real_judge(spec, evidence, *args, **kw)

    def wrapped(spec: Any, evidence: Any, lease: Any, collector: Any, **kw: Any) -> Any:
        verdict = real(spec, evidence, lease, collector, **kw)
        # D125b: a replay that differs from the verified values ends the use
        # before any judgement (FAIL): nothing was judged then
        seen.append((judged[-1] if judged else None, verdict,
                     digest(list(lease.diagnostic_rows()))))  # fmt: skip
        judged.clear()
        return verdict

    monkeypatch.setattr(cases, "_judge", judge)
    monkeypatch.setattr(cases, "_accept_verified", wrapped)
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
    with bounded():
        verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    # D123 (W62 D-8): a bundle is accepted once (the second acceptance was
    # clean again and used the evidence again)
    with bounded():
        again = _formal(a, bundle)
    assert (again.result, again.reasons) == (e6.FAIL, fa.ACCEPTED_ONCE)
    assert len(seen) == 1
    original = _diag_of(a["evidence"]).evidence
    for used, inner, content in seen:
        assert inner.result == e6.PASS, inner.reasons  # DIAG-01 judged and passed
        source = _diag_of(used).evidence
        # D123: moved again, with the record -- to paths that name no file
        # (it was: into the private copy, the source with the record)
        for path in (source.record_path, used.record_path):
            assert Path(bundle.evidence_dir) not in Path(path).parents
            assert not Path(path).exists()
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


def test_d85_c_a_source_moved_out_of_the_bundle_does_not_change_the_verdict(
    diag_authority: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D123 (W62 B-3, K: "B-3 の期待を直す"): changed expectation -- the
    source's path in the bundle's evidence moved outside the bundle (the
    identity, and so the bundle's MAC, unchanged) was refused at
    verification. The formal use reads no path now: the source is the
    approved collection, read from the verified bytes, wherever its path
    points; the verdict is the clean one and the moved path is never read."""
    a = diag_authority
    bundle = _verify(a)
    outside = _with_source(bundle.evidence, record_path=a["evidence"].record_path)
    seen = _inner(monkeypatch)
    with bounded():
        verdict = _formal(a, dataclasses.replace(bundle, evidence=outside))
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert len(seen) == 1
    used = _diag_of(seen[0][0]).evidence
    assert not Path(used.record_path).exists()  # the moved path was not given to the use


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
    a["set_files"](a["tmp"] / "other")
    bundle = _verify(a)
    seen = _inner(monkeypatch)
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.reasons != SYNTHETIC
    # D123 (W62 2.4, D-6): C4 refuses the collection at C6 stage 8, before
    # the use (it was the use's DIAG-01 verdict): UNCONFIRMED, never PASS
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons[0].startswith("the retained evidence: E6_C6_VERIFY: C4: ")
    assert seen == []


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
    # D123 (W-C3a): the content is C6's (stage 5), so the reason is C6's code
    assert verdict.reasons == (fa.c6_digest("deadline-supervisor.log.diag"),)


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
    a["set_files"](changed)
    bundle = _verify(a)
    seen = _inner(monkeypatch)
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.reasons != SYNTHETIC
    # D123 (W62 2.4, D-6): C4 refuses the collection at C6 stage 8, before
    # the use (it was the use's DIAG-01 verdict): UNCONFIRMED, never PASS
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons[0].startswith("the retained evidence: E6_C6_VERIFY: C4: ")
    assert seen == []


def test_d85_c_relocation_leaves_nothing_behind(diag_authority: Any, tmp_path: Path) -> None:
    a = diag_authority
    before = _fds()
    bundle = _verify(a)
    with bounded():
        assert _formal(a, bundle).reasons == SYNTHETIC
    assert a["launcher"].release(bundle) is True
    assert _fds() == before
    assert list(a["root"].iterdir()) == []
