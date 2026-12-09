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
