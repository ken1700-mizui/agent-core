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

import pytest
import test_d67_a_population as d67  # type: ignore[import-not-found]

from support import e6_cases as cases
from support import e6_evidence as e6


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
