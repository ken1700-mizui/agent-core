"""D121 (D119 decision 2): every return of ``run_e6`` and ``finish``.

The owner's decision (D121-1): a return after the run has started anything
(a permit used, a record opened, a container made: from the trusted
collector on) calls the run's ``finish`` exactly once; a return before it
calls nothing and reports why.

The returns of ``_run_e6`` (by line order):

- before anything starts (no ``finish``, a reason): the specification
  changed; no approved run bounds or population; no trusted collector; an
  adapter is missing (BLOCKED); the preparation exceeded its budget.
- after the run started: the finalization's verdict (``final``) and the
  acceptance.

Before D121 (B ``433b323``) the finalization's verdict could be returned
with ``finish`` never called: when the finalization could not end by the
run's deadline (not started), or when its gate refused the ``finish`` step
(no time left). Since D121 ``run_e6`` calls ``finish`` once after any
return of a started run that did not call it (the reason says so).
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import textwrap
from pathlib import Path
from typing import Any

import pytest

from support import e6_adapters as ad
from support import e6_coordinator as co
from support import e6_fakes as fk
from support import e6_lifecycle as lc
from support import supervisor_world as dsw
from support.e6_coordinator import BLOCKED, run_e6
from support.e6_evidence import FAIL, UNCONFIRMED, BoundsError
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_observations import TrustedCollector

LATE_FINISH = "the run's finish was called after the finalization did not call it"


@pytest.fixture
def collectors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every collector the coordinator makes (the run's start)."""
    made: list[Any] = []

    class Recording(TrustedCollector):
        def __init__(self, *a: Any, **k: Any) -> None:
            super().__init__(*a, **k)
            made.append(self)

    monkeypatch.setattr(co, "TrustedCollector", Recording)
    return made


def _counted(c: Any) -> list[int]:
    calls: list[int] = []
    real = c.finish

    def finish() -> None:
        calls.append(1)
        real()

    c.finish = finish
    return calls


def _go(c: Any, **change: Any) -> Any:
    kw: dict[str, Any] = {
        "adapters": c.adapters,
        "record_path": c.world.path,
        "key": dsw.DS_KEY,
        "facts": c.facts,
        "preflight_ledger": c.ledger,
        "clock": c.clock,
        "finish": c.finish,
        "trust": SYNTHETIC_TRUST,
    }
    kw.update(change)
    return run_e6(c.spec, c.plan, **kw)


# ------------------------------------------------------------------ the inventory


def _returns(function: Any) -> list[int]:
    """The line of every ``return`` of ``function`` itself (not of a nested
    function), counted from its ``def``."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    lines: list[int] = []

    def visit(node: ast.AST, top: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) and not top:
                continue
            if isinstance(child, ast.Return):
                lines.append(child.lineno)
            visit(child, False)

    visit(tree.body[0], True)
    return lines


def _line_of(function: Any, text: str) -> int:
    source = textwrap.dedent(inspect.getsource(function)).splitlines()
    found = [i + 1 for i, line in enumerate(source) if text in line]
    assert len(found) == 1, (text, found)
    return found[0]


def test_every_return_of_the_run_is_listed() -> None:
    """``_run_e6`` returns in exactly 5 places before the run starts (the
    trusted collector) and 2 after; ``run_e6`` in two (the report as it is,
    when the run never started or ``finish`` was called; the report after
    the late ``finish``). A new return fails this test until it is listed
    (and tested) here."""
    started = _line_of(co._run_e6, "collector = TrustedCollector(")
    lines = _returns(co._run_e6)
    assert len([n for n in lines if n < started]) == 5, lines
    assert len([n for n in lines if n > started]) == 2, lines
    assert len(_returns(co.run_e6)) == 2
    assert co.LATE_FINISH == LATE_FINISH


# ------------------------------------------------------------------ before the start


def _unchanged_fails(monkeypatch: pytest.MonkeyPatch, c: Any) -> dict[str, Any]:
    def changed(_self: Any) -> None:
        raise BoundsError("the specification changed after its approval")

    monkeypatch.setattr(type(c.spec), "verify_unchanged", changed)
    return {}


def _no_bounds(monkeypatch: pytest.MonkeyPatch, c: Any) -> dict[str, Any]:
    monkeypatch.setattr(type(c.spec), "verify_unchanged", lambda _self: None)
    c.spec = dataclasses.replace(c.spec, run_bounds=None)
    return {}


def _no_trust(_monkeypatch: pytest.MonkeyPatch, _c: Any) -> dict[str, Any]:
    return {"trust": None}


def _no_adapter(_monkeypatch: pytest.MonkeyPatch, c: Any) -> dict[str, Any]:
    return {"adapters": dataclasses.replace(c.adapters, run_adapter=ad.UnavailableRunAdapter())}


def _late_preparation(_monkeypatch: pytest.MonkeyPatch, c: Any) -> dict[str, Any]:
    calls = [0]

    def clock() -> float:
        calls[0] += 1
        if calls[0] > 1:  # after the start: the preparation took too long
            c.clock.t += c.spec.run_bounds.preparation_s + 1
        return float(c.clock())

    return {"clock": clock}


@pytest.mark.parametrize(
    ("make", "verdict", "reason"),
    [
        (_unchanged_fails, FAIL, "the specification changed"),
        (_no_bounds, FAIL, "no approved run bounds or population"),
        (_no_trust, FAIL, "no trusted collector was granted"),
        (_no_adapter, BLOCKED, "E6_ADAPTER_MISSING: run_adapter"),
        (_late_preparation, FAIL, "the run's preparation exceeded its budget"),
    ],
)
def test_a_return_before_the_start_reports_why_and_calls_nothing(
    tmp_path: Path,
    collectors: list[Any],
    monkeypatch: pytest.MonkeyPatch,
    make: Any,
    verdict: str,
    reason: str,
) -> None:
    c = fk.coordinated_run(tmp_path)
    finished = _counted(c)
    change = make(monkeypatch, c)
    report = _go(c, **change)
    assert report.verdict == verdict
    assert any(reason in r for r in report.reasons), report.reasons
    assert finished == []  # nothing started: nothing to finish
    assert collectors == []  # the run never started
    assert c.run_adapter.calls == []
    # the owner's clean-up of a run that never started (D78, D77-02)
    c.writer.close(1.0)
    c.world.ds.close()


# ------------------------------------------------------------------ after the start


def test_a_finished_run_calls_finish_once(tmp_path: Path, collectors: list[Any]) -> None:
    c = fk.coordinated_run(tmp_path)
    finished = _counted(c)
    report = _go(c)
    assert report.verdict != FAIL, report.reasons
    assert finished == [1]
    assert LATE_FINISH not in report.reasons
    assert collectors
    assert collectors[0].sealed


def test_a_finalization_that_cannot_start_still_finishes_the_run(
    tmp_path: Path, collectors: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cases took the run's time: the finalization cannot end by the
    deadline and is not started. The run started (its collector, its
    cases), so ``finish`` is called once (before D121: never)."""
    c = fk.coordinated_run(tmp_path)
    finished = _counted(c)
    real = co._finalize

    def late(finish: Any, bounds: Any, tracked: Any, clock: Any, run_end: float, **kw: Any) -> Any:
        c.clock.t = run_end - bounds.max_duration_s / 2  # not enough left
        return real(finish, bounds, tracked, clock, run_end, **kw)

    monkeypatch.setattr(co, "_finalize", late)
    report = _go(c)
    assert report.verdict == FAIL
    assert report.acceptance is not None
    why = report.acceptance.reasons
    assert any("cannot end by the run's deadline" in r for r in why), why
    assert finished == [1], report.reasons
    assert LATE_FINISH in report.reasons
    assert collectors
    assert collectors[0].sealed


def test_a_finish_step_the_gate_refuses_still_finishes_the_run(
    tmp_path: Path, collectors: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The finalization started, but its time ran out before its ``finish``
    step (here: while its reading was observed): the gate refuses the step.
    ``finish`` is still called once, after the finalization (before D121:
    never)."""
    c = fk.coordinated_run(tmp_path)
    finished = _counted(c)
    real = lc.observe_lifecycle

    def slow(collector: Any, name: str, **kw: Any) -> Any:
        if kw.get("phase") == "final_reading":
            c.clock.t += c.spec.run_bounds.total_s  # the finalization's time is spent
        return real(collector, name, **kw)

    monkeypatch.setattr(co, "observe_lifecycle", slow)
    report = _go(c)
    assert report.verdict in (FAIL, UNCONFIRMED), report.reasons
    assert report.acceptance is not None
    why = report.acceptance.reasons
    assert any("the run did not finish safely" in r for r in why), why
    assert finished == [1], report.reasons
    assert LATE_FINISH in report.reasons


def test_a_late_finish_that_fails_is_raised_with_the_report(
    tmp_path: Path, collectors: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The late ``finish`` fails: the failure is raised (never hidden) with
    the run's report attached, and ``finish`` is not called again."""
    c = fk.coordinated_run(tmp_path)
    calls: list[int] = []
    real_finish = c.finish

    def failing() -> None:
        calls.append(1)
        real_finish()
        raise OSError("synthetic: the release failed")

    c.finish = failing  # type: ignore[method-assign]
    real = co._finalize

    def late(finish: Any, bounds: Any, tracked: Any, clock: Any, run_end: float, **kw: Any) -> Any:
        c.clock.t = run_end - bounds.max_duration_s / 2
        return real(finish, bounds, tracked, clock, run_end, **kw)

    monkeypatch.setattr(co, "_finalize", late)
    with pytest.raises(OSError, match="the release failed") as raised:
        _go(c)
    report = raised.value.e6_report  # type: ignore[attr-defined]
    assert report.verdict == FAIL
    assert any("the run's finish failed" in r for r in report.reasons), report.reasons
    assert calls == [1]
