"""D125b (D125-1 1, D124 11 ch. point 1): form (d) reaches the judgement's
removal reader (W62 U5).

Before, form (d) was the coordinated run of the C-01 closure and FC-08; C-01's
approved evidence has no ``removal`` item, so the formal acceptance never read
a ``removal`` row (D124 3.5). Now (d) also runs a FIXED FC-01 through the
coordinator's fault adapter (``e6_fc08.fc08_run(fault_case=True)``): its
receipt is stopped by the supervisor after its parent is removed, the
supervisor writes the ``removal`` row of that receipt and target, and the
FC-01 execution carries the run's diagnostic (through the export codec, the
real replay and the verified copy).

- F-1: the run holds the three executions; FC-01's carries the diagnostic.
- F-2: the formal acceptance reads ``removal`` for FC-01 (the U5 reader is
  called with the verified source and finds the row): the clean end.
- F-3: the reader decides: without FC-01's removal row the formal judgement
  is UNCONFIRMED with "no removal observation of the case's target".
- F-4: the fake kill observer answers only the case's window (before, a case
  saw the kills of the cases run before it).

Synthetic only: temporary directories and fakes.
"""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_fc08 as f08
from support import e6_real_world as rw

CLEAN = (e6.UNCONFIRMED, rw.SYNTHETIC)
NO_ROW = "no removal observation of the case's target"


def _spy(monkeypatch: pytest.MonkeyPatch, drop: str | None = None) -> list[tuple[str, Any]]:
    """Record each ``removal`` evidence read of the judgement: (case, problem).
    ``drop``: the receipt whose removal rows the reader's verdict loses."""
    real = cases._evidence_problem_of
    seen: list[tuple[str, Any]] = []

    def spy(name: str, mine: Any, x: Any, events: Any, diagnostic: Any) -> Any:
        if name != "removal":
            return real(name, mine, x, events, diagnostic)

        def reader(source: Any) -> Any:
            verdict = diagnostic(source)
            if drop is None:
                return verdict
            rows = tuple(r for r in verdict.rows if r.get("receipt_id") != drop)
            return dataclasses.replace(verdict, rows=rows)

        problem = real(name, mine, x, events, reader)
        seen.append((x.case_id, problem))
        return problem

    monkeypatch.setattr(cases, "_evidence_problem_of", spy)
    return seen


def test_f_1_form_d_runs_fc01_with_the_diagnostic(tmp_path: Path) -> None:
    w = rw.make_real_world(tmp_path, form="d")
    bundle = w.verify()
    runs = [(x.case_id, x.state, x.diagnostic is not None) for x in bundle.evidence.executions]
    assert runs == [
        ("C-01", "CONFIRMED", True),
        ("FC-01", "KILL_REQUESTED", True),
        ("FC-08", "CONFIRMED", False),
    ]
    assert "removal" in next(c for c in cases.CASES if c.case_id == "FC-01").evidence


def test_f_2_the_formal_acceptance_reads_fc01s_removal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = rw.make_real_world(tmp_path, form="d")
    bundle = w.verify()
    seen = _spy(monkeypatch)
    v = w.formal(bundle)
    assert (v.result, tuple(v.reasons)) == CLEAN
    assert seen == [("FC-01", None)], seen


def test_f_3_without_fc01s_removal_row_the_judgement_is_unconfirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = rw.make_real_world(tmp_path, form="d")
    bundle = w.verify()
    fc01 = next(x.receipt for x in bundle.evidence.executions if x.case_id == "FC-01")
    seen = _spy(monkeypatch, drop=fc01)
    v = w.formal(bundle)
    assert seen == [("FC-01", NO_ROW)], seen
    assert v.result == e6.UNCONFIRMED
    assert any(NO_ROW in r for r in v.reasons), v.reasons


def test_f_4_the_kill_observer_answers_the_cases_window_only(tmp_path: Path) -> None:
    run = f08.fc08_run(tmp_path / "run", fault_case=True)
    try:
        kills = run.adapters.kill_observer
        cg = run.world.cg
        target = "r-d125b-window"
        cg.create(target)  # a synthetic parent of this test only
        before = time.monotonic_ns()
        cg.kill_checked(target, cg.inos[target])
        after = time.monotonic_ns()
        assert kills.kills(before, after) == (target,)
        assert kills.kills(after + 1, after + 10**9) == ()
        assert kills.kills(before - 10**9, before - 1) == ()
        with pytest.raises(Exception, match="is not the cgroup it was"):
            cg.kill_checked(target, -1)  # a refused kill: nothing stamped
        assert kills.kills(before, time.monotonic_ns()) == (target,)
    finally:
        run.close()
