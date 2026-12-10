"""D126 (P132 #1), the judge's side: a kill observed OUTSIDE every case's
window FAILS, whatever its target.

D125b narrowed the fake kill observer to each case's window; a kill between
two cases (or before a case's window) was then seen by no case and the run
ended clean. The coordinator (B) now records such a kill in the next case's
execution as a ``KillObservation`` whose ``operation`` is
``KILL_OUTSIDE_EVERY_WINDOW``; this file fixes how the judge reads it. A kill
inside a window keeps the D66-03 classification.

Synthetic data only."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest
import test_d67_a_population as d67  # type: ignore[import-not-found]
import test_d70_a_population as d70  # type: ignore[import-not-found]

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness


def _outside(target: str) -> cases.KillObservation:
    return cases.KillObservation(
        "run-1", target, None, None, None, None, cases.KILL_OUTSIDE_EVERY_WINDOW, 0
    )


@pytest.mark.parametrize(
    ("target", "in_a_window"),
    [
        ("t-r", e6.PASS),  # the case's own target: accepted when seen in its window
        ("t-q", e6.UNCONFIRMED),  # another approved receipt's: attribution unknown
        ("t-stray", e6.FAIL),  # no approved receipt's target
    ],
)
def test_k_1_a_kill_outside_every_window_fails_whatever_its_target(
    target: str, in_a_window: str
) -> None:
    """K-1 (new): the control is the same target as a bare kill seen IN the
    case's window (own: accepted; approved: UNCONFIRMED; stray: FAIL); seen
    outside every window, each of them FAILS and the reason names it."""
    assert d67._fc03((target,)).result == in_a_window
    verdict = d67._fc03((_outside(target),))
    assert verdict.result == e6.FAIL, verdict
    assert any(f"a kill outside every case's window ({target})" in r for r in verdict.reasons)


def test_k_2_the_mark_is_read_before_any_attribution() -> None:
    """K-2 (new): a kill outside every window does not become acceptable by
    carrying an approved attribution (receipt, episode, actor, identity)."""
    kill = d67._kill(operation=cases.KILL_OUTSIDE_EVERY_WINDOW)
    assert d67._fc03((d67._kill(),)).result == e6.PASS  # control: the attributed kill
    verdict = d67._fc03((kill,))
    assert verdict.result == e6.FAIL
    assert any("a kill outside every case's window (t-q)" in r for r in verdict.reasons)


def test_k_3_the_mark_is_not_an_approved_operation() -> None:
    """K-3 (held): the mark can never be an approved kill operation."""
    assert cases.KILL_OUTSIDE_EVERY_WINDOW not in cases.APPROVED_KILL_OPERATIONS


@pytest.mark.parametrize("case_id", ["C-01", "J-01"])
def test_k_4_the_kills_of_a_population_cases_window_are_classified_too(
    tmp_path: Path, case_id: str
) -> None:
    """K-4 (new; P132 #1): the executions of the population's cases (groups
    J and C) are judged by the population, and their ``kills`` were read by
    nobody: with per-case windows a stray kill during C-01 was seen by no
    judged case. Every execution's kills are classified now (D66-03: never
    ignored): a cgroup of no approved receipt killed in the window FAILS."""
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    assert case_id in {x.case_id for x in evidence.executions}
    control = d70._accept(spec, evidence)
    assert not any("was killed" in r for r in control.reasons), control
    changed = dataclasses.replace(
        evidence,
        executions=tuple(
            dataclasses.replace(x, kills=("t-d126-stray",)) if x.case_id == case_id else x
            for x in evidence.executions
        ),
    )
    verdict = d70._accept(spec, changed)
    assert verdict.result == e6.FAIL, verdict
    why = f"case {case_id}: a cgroup other than the recorded one was killed"
    assert any(why in r for r in verdict.reasons), verdict.reasons


@pytest.mark.parametrize("case_id", ["C-01", "J-01"])
def test_k_5_an_unattributed_kill_of_an_approved_target_in_a_population_cases_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case_id: str
) -> None:
    """K-5 (D127; P133 #2, kills P133's Q1 and Q1b): the other branch of
    D66-03 in the window of a population case. A bare kill (no attribution)
    of ANOTHER approved receipt's recorded target is never accepted and is
    not a contradiction either: the run is UNCONFIRMED and the reason names
    the kill whose attribution is missing."""
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    others: dict[str, set[str]] = {}
    real = cases.kill_problems

    def kill_problems(x: Any, events: Any, approved: Any = None) -> Any:
        own, _ = cases._recorded_identity(events, x.receipt)
        seen = {cases._recorded_identity(events, r)[0] for r in dict(approved or {})}
        others[x.case_id] = {t for t in seen if t is not None and t != own}
        return real(x, events, approved)

    monkeypatch.setattr(cases, "kill_problems", kill_problems)
    control = d70._accept(spec, evidence)
    assert not any("the kill of" in r for r in control.reasons), control
    target = sorted(others[case_id])[0]  # an approved receipt's target, not the case's own
    changed = dataclasses.replace(
        evidence,
        executions=tuple(
            dataclasses.replace(x, kills=(target,)) if x.case_id == case_id else x
            for x in evidence.executions
        ),
    )
    verdict = d70._accept(spec, changed)
    assert verdict.result == e6.UNCONFIRMED, verdict
    why = f"case {case_id}: no attribution of the kill of {target}"
    assert any(why in r for r in verdict.reasons), verdict.reasons
