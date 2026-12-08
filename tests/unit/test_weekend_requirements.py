"""W8 (provisional): the E-6 requirement inventory is complete against the
authoritative tables and every case it names exists."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from support import e6_cases as cases
from support import e6_requirements as req

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "e6" / "REQUIREMENT_TRACEABILITY.md"


def test_no_requirement_row_is_lost_against_the_source_tables() -> None:
    assert dict(Counter(r.group for r in req.REQUIREMENTS)) == req.SOURCE_COUNTS


def test_requirement_ids_are_unique() -> None:
    ids = [r.rid for r in req.REQUIREMENTS]
    assert len(ids) == len(set(ids))


def test_every_named_case_exists() -> None:
    defined = {c.case_id for c in cases.CASES} | req.JUDGE_CASES
    assert req.case_ids() <= defined, sorted(req.case_ids() - defined)


def test_every_defined_case_traces_to_a_requirement() -> None:
    for case in cases.CASES:
        assert req.rows_for(case.case_id), f"{case.case_id} traces to no requirement"


def test_every_row_says_what_it_needs() -> None:
    for r in req.REQUIREMENTS:
        assert r.kind in {"case", "judge", "rerun", "procedure", "local"}
        assert r.env in {"L", "V", "V+root", "I"}
        assert r.source, r.rid
        assert r.evidence, r.rid
        assert r.prerequisites, r.rid
        if r.kind == "case":
            assert r.cases, f"{r.rid}: a case row without its case"


def test_the_traceability_document_is_the_rendered_inventory() -> None:
    assert DOC.read_text() == req.render_markdown()


def test_diag_01_traces_to_the_requirement_it_evidences() -> None:
    """D125 (W-C4, T17-F6): DIAG-01, a receipt-independent case judged by
    accept_e6 (no CaseDef), traces to DR-2 (D78 6), and the rest of T17-F6
    is recorded as a known gap."""
    assert [r.rid for r in req.rows_for("DIAG-01")] == ["DR-2"]
    assert any(a.startswith("T17-F6") for a in req.KNOWN_AMBIGUITIES)
