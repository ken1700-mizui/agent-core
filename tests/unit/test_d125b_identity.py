"""D125b (D125b-1 2, W-C4; W49 3.2 2 and 3.3): the diagnostic source's
identity carries a domain and the id of its collection (the ``diag_id`` of
the ``.diag`` genesis), and the formal use compares it with the collection
it VERIFIED: the ``diag_id`` read from the C4-verified bytes of the lease
(the protected C4 is not changed). The source the formal use judges is the
one of the verified run values (``run-evidence.json``), never a path.

The N2 table (W49 3.3): N2-1..N2-6 here over A's world (form (b), DIAG-01),
N2-7 on B (the export codec), N2-8 is stage 3 only (no real collection).

Kinds (as D123): "new" fails on the trees before D125b (A 8f4b7ce, B
a9a3dd7) and passes after; "held" passes before and after. Synthetic only.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_d72_a_diag as d72  # type: ignore[import-not-found]
import test_d123_wc3a as d123  # type: ignore[import-not-found]

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_formal_world as fw
from support import e6_trust as trust
from support.e6_evidence import EvidenceError

DOMAIN = "agent-core/e6-diagnostic-source/v2"
NO_MATCH = "the diagnostic source is not the approved collection"


def _source(ev: cases.RunEvidence) -> Any:
    (ix,) = [i for i in ev.independents if isinstance(i.evidence, cases.DiagnosticSource)]
    return ix.evidence


def _genesis_id(record: Path) -> str:
    first = (Path(str(record) + ".diag")).read_bytes().split(b"\n", 1)[0]
    found: str = json.loads(first)["row"]["diag_id"]
    return found


# ---------------------------------------------------------------- identity


def test_i_1_the_identity_has_a_domain_and_the_collection() -> None:
    """I-1 (new): ``evidence_identity`` is the domain, the record, the
    scope, the run, the collection's id and the approved inventory -- no
    path and no key."""
    source = cases.DiagnosticSource(
        record_path=Path("/nonexistent/x.log"), key=b"k" * 32, record_id="r", scope="s",
        run_id="run", required=(), collection_id="c" * 32,
    )  # fmt: skip
    assert source.evidence_identity() == {
        "domain": DOMAIN, "record_id": "r", "scope": "s", "run_id": "run",
        "collection_id": "c" * 32, "required": [], "approved_empty": False,
    }  # fmt: skip
    moved = dataclasses.replace(source, record_path=Path("/elsewhere/y.log"), key=b"o" * 32)
    assert moved.evidence_identity() == source.evidence_identity()


def test_i_2_the_collection_id_is_read_from_the_genesis_bytes(tmp_path: Path) -> None:
    """I-2 (new): ``genesis_collection_id`` reads the ``diag_id`` of the
    genesis line of a ``.diag``'s bytes; anything that is not one genesis
    line with a 32-hex id is refused (``EvidenceError``)."""
    _, ev = d72._diag_run(tmp_path / "ds")
    data = Path(str(ev.record_path) + ".diag").read_bytes()
    got = cases.genesis_collection_id(data)
    assert got == _genesis_id(ev.record_path)
    assert len(got) == 32
    line = json.loads(data.split(b"\n", 1)[0])
    bad: list[bytes] = [b"", b"not json\n", b"[]\n"]
    for field, value in (("seq", 1), ("kind", "row"), ("diag_id", "X" * 32), ("diag_id", None)):
        copy = json.loads(json.dumps(line))
        if field == "seq":
            copy["seq"] = value
        elif value is None:
            copy["row"].pop(field)
        else:
            copy["row"][field] = value
        bad.append(json.dumps(copy).encode() + b"\n")
    for data_ in bad:
        with pytest.raises(EvidenceError):
            cases.genesis_collection_id(data_)


def test_i_3_the_producer_names_its_collection(tmp_path: Path) -> None:
    """I-3 (new): the DIAG-01 source the run produces names the collection
    of the run's ``.diag`` (its genesis id), and the path judgement keeps
    PASS."""
    spec, ev = d72._diag_run(tmp_path / "ds")
    assert _source(ev).collection_id == _genesis_id(ev.record_path)
    assert d72._accept(spec, ev).result == e6.PASS


def test_i_4_the_path_judgement_refuses_another_collection(tmp_path: Path) -> None:
    """I-4 (new): in the path judgement (``accept_e6``), a source naming
    another collection than the record's ``.diag`` is not complete: never
    PASS."""
    _, other = d72._diag_run(tmp_path / "other")
    spec, ev = d72._diag_run(tmp_path / "ds", collection_id=_genesis_id(other.record_path))
    verdict = d72._accept(spec, ev)
    assert verdict.result != e6.PASS, verdict


# ---------------------------------------------------------------- N2 (W49 3.3)


@pytest.fixture
def tmpfs() -> Iterator[Path]:
    shm = Path("/dev/shm")  # noqa: S108 -- the host's tmpfs; a private directory inside it
    if not os.access(shm, os.W_OK):  # pragma: no cover -- the host has one
        pytest.fail("no writable tmpfs at /dev/shm")
    where = shm / f"d125b-{uuid.uuid4().hex}"
    where.mkdir(mode=0o700)
    try:
        yield where
    finally:
        shutil.rmtree(where)


@pytest.mark.parametrize("place", ["deeper, other name", "tmpfs"])
def test_n2_1_another_directory_keeps_the_match(
    tmp_path: Path, tmpfs: Path, monkeypatch: pytest.MonkeyPatch, place: str
) -> None:
    """N2-1 (held): the same evidence replayed and retained in another
    directory (deeper, another name; tmpfs): DIAG-01 matches through the
    C4-verified bytes, the use judges a source of the verified collection,
    and the final verdict is the clean one (synthetic: UNCONFIRMED)."""
    base = tmp_path / "x" / "y" / "z" / "another-name" if place != "tmpfs" else tmpfs
    base.mkdir(parents=True, exist_ok=True)
    w = d123.world(base, monkeypatch, "b")
    judged: list[Any] = []
    real = cases._judge

    def judge(spec: Any, evidence: Any, *a: Any, **k: Any) -> Any:
        if k.get("formal"):
            judged.append(evidence)
        return real(spec, evidence, *a, **k)

    monkeypatch.setattr(cases, "_judge", judge)
    assert d123.verdict(w.formal(w.verify())) == d123.CLEAN
    (used,) = judged
    assert not Path(_source(used).record_path).exists()


def test_n2_2_one_byte_of_the_content_is_never_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N2-2 (held): one byte of the collection's content changed (the
    ``.diag`` the replay keeps): no match, never PASS (C4 does not verify
    it: UNCONFIRMED or FAIL)."""
    w = d123.world(tmp_path, monkeypatch, "b")

    def edit(where: Path) -> None:
        path = where / (fw.RECORD + ".diag")
        data = bytearray(path.read_bytes())
        at = data.rindex(b'"kind"')
        data[at + 1] = ord("K")
        path.write_bytes(bytes(data))

    d123._diag_changed(tmp_path, w, edit)
    v = w.formal(w.verify())
    assert v.result != e6.PASS, v
    assert d123.verdict(v) != d123.CLEAN


@pytest.mark.parametrize("field", ["scope", "run_id", "record_id", "collection_id"])
def test_n2_3_a_swapped_identity_field_does_not_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    """N2-3 (new for collection_id; held for the others): one identity
    field of the source swapped, even when the collector signs it: FAIL (not
    the approved collection)."""
    values = {"scope": "other-scope", "run_id": "other-run", "record_id": "f" * 32,
              "collection_id": "0" * 32}  # fmt: skip
    w = d123.world(
        tmp_path, monkeypatch, "b",
        evidence=lambda ev: d123._changed_source(ev, field, values[field]),
    )  # fmt: skip
    v = w.formal(w.verify())
    assert v.result == e6.FAIL, v


def test_n2_4_the_same_identity_of_another_collection_does_not_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N2-4 (new): the source names ANOTHER collection of the same record,
    scope and run (another run's ``.diag`` genesis), the retained ``.diag``
    being this run's: FAIL, not the approved collection. (Before D125b the
    identity held no collection and this matched.)"""
    _, other = d72._diag_run(tmp_path / "other")
    other_id = _genesis_id(other.record_path)
    w = d123.world(
        tmp_path / "w", monkeypatch, "b",
        evidence=lambda ev: d123._changed_source(ev, "collection_id", other_id),
    )  # fmt: skip
    v = w.formal(w.verify())
    assert v.result == e6.FAIL, v
    assert d123.has(v, NO_MATCH), v


def test_n2_4b_another_collections_files_in_place_are_never_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N2-4b (held): the record files of another run in this run's place:
    C4 refuses them at stage 8 (they are not this record's), never PASS."""
    _, other = d72._diag_run(tmp_path / "other")
    w = d123.world(tmp_path / "w", monkeypatch, "b")
    w.state["files"] = other.record_path.parent
    v = w.formal(w.verify())
    assert v.result != e6.PASS, v
    assert d123.verdict(v) != d123.CLEAN


def test_n2_5_another_key_does_not_match(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """N2-5 (held): the source names another key (the collector signs it):
    FAIL."""
    w = d123.world(
        tmp_path, monkeypatch, "b",
        evidence=lambda ev: d123._changed_source(ev, "key", b"\x01" * 32),
    )  # fmt: skip
    assert w.formal(w.verify()).result == e6.FAIL


def test_n2_6_a_source_outside_the_retained_record_is_refused_at_retention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N2-6 (held, D85-C): the replay names a source outside the retained
    directory: no bundle (the authority refuses it at retention)."""
    w = d123.world(tmp_path, monkeypatch, "b")
    outside = tmp_path / "elsewhere" / fw.RECORD

    def move(ev: cases.RunEvidence) -> cases.RunEvidence:
        return dataclasses.replace(
            ev,
            independents=tuple(
                dataclasses.replace(
                    i, evidence=dataclasses.replace(i.evidence, record_path=outside)
                )
                if isinstance(i.evidence, cases.DiagnosticSource)
                else i
                for i in ev.independents
            ),
        )

    w.state["change"] = move
    with pytest.raises(trust.TrustError):
        w.verify()
