"""D125b (D125b-1 2, W49 3.3 N2-7) on B: the diagnostic source's identity
(domain, record, scope, run, collection id, approved inventory) survives the
export codec and the real replay; the formal use matches it with the
collection C4 verified.

Kinds (as D123): "new" fails on B a9a3dd7 and passes after. Synthetic only
(form (d) of ``support.e6_real_world``: the C-01 execution carries the
run's diagnostic source through the coordinator, the export and the
replay).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_real_world as rw
from support import e6_replay as replay
from support.e6_artifacts import _encode
from support.e6_observations import digest

CLEAN = (e6.UNCONFIRMED, rw.SYNTHETIC)


def _genesis_id(record: Path) -> str:
    first = Path(str(record) + ".diag").read_bytes().split(b"\n", 1)[0]
    found: str = json.loads(first)["row"]["diag_id"]
    return found


def _sources(ev: Any) -> list[cases.DiagnosticSource]:
    return [x.diagnostic for x in ev.executions if isinstance(x.diagnostic, cases.DiagnosticSource)]


def test_n2_7_the_codec_keeps_the_identity() -> None:
    """N2-7 (new): a source through the export codec (``_encode``, the
    replay's ``_decode``) bound to another record and key keeps its identity
    -- the collection id included -- and its evidence digest."""
    source = cases.DiagnosticSource(
        record_path=Path("/nonexistent/a/x.log"), key=b"k" * 32, record_id="r", scope="s",
        run_id="run", required=(), collection_id="c" * 32,
    )  # fmt: skip
    exported = json.loads(json.dumps(_encode(source)))
    assert exported["collection_id"] == "c" * 32
    assert "record_path" not in exported
    assert "key" not in exported
    back = replay._decode(exported, Path("/nonexistent/b/y.log"), b"o" * 32)
    assert back.evidence_identity() == source.evidence_identity()
    assert digest(back) == digest(source)


def test_n2_7_relocation_through_the_export_keeps_identity_content_and_the_clean_end(
    tmp_path: Path,
) -> None:
    """N2-7 (new): form (d) -- the run's source names the run's collection
    (its ``.diag`` genesis); the real replay's source, at the authority's
    copy, has the same identity and content; the formal acceptance ends
    clean (DIAG matched through the C4-verified bytes)."""
    w = rw.make_real_world(tmp_path, form="d")
    # D125b (D125-1 1): form (d) has two executions with the run's one
    # diagnostic source (C-01 and the FC-01 fault case): the same source
    original, again = _sources(w.report.evidence)
    assert again == original
    assert original.collection_id == _genesis_id(original.record_path)
    bundle = w.verify()
    moved, again = _sources(bundle.evidence)
    assert again == moved
    assert moved.record_path != original.record_path
    # compared as the judgement compares them (the digest: the codec gives a
    # RequiredObservation's fields back as a list)
    assert digest(moved.evidence_identity()) == digest(original.evidence_identity())
    assert moved.collection_id == original.collection_id
    assert moved.content_identity() == original.content_identity()
    v = w.formal(bundle)
    assert (v.result, tuple(v.reasons)) == CLEAN
