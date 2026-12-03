"""D85-C on B: DR-2, DIAG-01 relocation through the export codec.

The export never carries a diagnostic source's path or key
(``e6_artifacts._encode``); the replay rebinds it to the record it
reconstructed and the authority's key (``e6_replay._decode``). Since
D71-07 (W13) the source's evidence identity is path-free and acceptance
verifies its authenticated content (``content_identity``).

Authorized relocation through that codec keeps the path-free identity, the
authenticated content and the PASS; changed content, a substituted
exported identity or collection, or another key never PASS. (The shared
formal-path cases, and the refusal of a source outside the retained
record, are in ``test_d85_a_diag.py``.)
"""

from __future__ import annotations

import dataclasses
import importlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from support import e6_artifacts as art
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_replay as replay
from support import supervisor_world as dsw
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_observations import digest

_d72: Any = importlib.import_module("test_d72_a_diag")


def _flip(path: Path) -> None:
    os.chmod(path, 0o600)
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0x01
    path.write_bytes(bytes(data))
    os.chmod(path, 0o400)


def test_d85_c_b_the_effective_uid_is_recorded() -> None:
    print(f"\nD85-C B euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


@pytest.fixture
def diag_run(tmp_path: Path) -> dict[str, Any]:
    spec, evidence = _d72._diag_run(tmp_path / "ds")
    return {"spec": spec, "evidence": evidence, "tmp": tmp_path}


def _source(evidence: Any) -> Any:
    return next(i for i in evidence.independents if i.case_id == "DIAG-01").evidence


def _exported(evidence: Any) -> Any:
    """The diagnostic source as the export writes it (JSON, no path or key)."""
    doc = json.loads(json.dumps(art._encode(_source(evidence))))
    assert "record_path" not in doc
    assert "key" not in doc
    return doc


def _replayed(d: dict[str, Any], doc: Any, *, key: bytes = dsw.DS_KEY) -> Any:
    """The run relocated (as the replay copies the exported records) with
    its diagnostic source decoded by the replay at the new place."""
    moved = _d72._relocated(d["evidence"], d["tmp"] / "ds", d["tmp"] / "relocated")
    source = replay._decode(doc, Path(moved.record_path), key)
    ix = next(i for i in moved.independents if i.case_id == "DIAG-01")
    return dataclasses.replace(
        moved,
        independents=tuple(
            dataclasses.replace(i, evidence=source) if i is ix else i for i in moved.independents
        ),
    )


def _accept(d: dict[str, Any], evidence: Any) -> e6.Verdict:
    return cases.accept_e6(d["spec"], evidence, trust=SYNTHETIC_TRUST)


def test_d85_c_b_the_codec_relocation_keeps_identity_content_and_pass(diag_run: Any) -> None:
    d = diag_run
    assert _accept(d, d["evidence"]).result == e6.PASS
    relocated = _replayed(d, _exported(d["evidence"]))
    source, original = _source(relocated), _source(d["evidence"])
    assert source.record_path == relocated.record_path != original.record_path
    assert digest(source) == digest(original)
    assert source.content_identity() is not None
    assert source.content_identity() == original.content_identity()
    assert _accept(d, relocated).result == e6.PASS


def test_d85_c_b_changed_diagnostic_content_after_relocation_is_never_pass(
    diag_run: Any,
) -> None:
    d = diag_run
    relocated = _replayed(d, _exported(d["evidence"]))
    _flip(Path(d["tmp"], "relocated", "deadline-supervisor.log.diag"))
    assert _accept(d, relocated).result != e6.PASS


@pytest.mark.parametrize("field", ["scope", "run_id", "record_id"])
def test_d85_c_b_a_substituted_exported_identity_is_never_pass(diag_run: Any, field: str) -> None:
    d = diag_run
    doc = _exported(d["evidence"])
    doc[field] = f"another-{field}"
    assert _accept(d, _replayed(d, doc)).result != e6.PASS


def test_d85_c_b_another_key_is_never_pass(diag_run: Any) -> None:
    d = diag_run
    other = bytes(b ^ 0x01 for b in dsw.DS_KEY)
    assert _accept(d, _replayed(d, _exported(d["evidence"]), key=other)).result != e6.PASS


def test_d85_c_b_another_collection_of_the_same_identity_is_never_pass(diag_run: Any) -> None:
    """Substituted evidence: the records of ANOTHER run of the same approved
    spec in the place of this run's, with this run's exported source."""
    d = diag_run
    _d72._diag_run(d["tmp"] / "other")
    relocated = _replayed(d, _exported(d["evidence"]))
    for name in ("deadline-supervisor.log.diag", "deadline-supervisor.log.diag.head"):
        target = Path(d["tmp"], "relocated", name)
        os.chmod(target, 0o600)
        shutil.copyfile(d["tmp"] / "other" / name, target)
    assert _accept(d, relocated).result != e6.PASS
