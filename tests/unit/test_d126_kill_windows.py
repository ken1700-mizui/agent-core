"""D126 (P132 #1): every kill of the run is read by a case, or fails the run.

D125b narrowed the fake kill observer (``e6_fc08.CgKills``) to the window it
is asked for. P132 found what that left open: a case's window began after
its preparation, so the supervisor's stop of FC-01 (made in FC-01's
preparation) was in NO case's window; and a stray kill between two cases was
read by nobody -- the run ended clean where the frozen tree before D125b
failed.

Now (``e6_coordinator``, ``e6_collect``, the judge's ``kill_problems``):

- a case's window begins BEFORE its preparation and ends with its
  collection;
- a kill outside every case's window is recorded in the execution of the
  case that follows (the last collected one, for the end of the run) as a
  kill outside every window, and FAILS whatever its target;
- the kills in the window of a population case (C-01) are classified too.

- W-1: in form (d) the run's one kill is FC-01's stop and FC-01 sees it.
- W-2: in (c) and (d) each kill is in exactly one execution; the clean end.
- W-3: a stray kill fails, inside a window (preparation, drive) and outside
  every window (between two cases, after the last one).
- W-4: outside every window even a kill of an approved target fails.
- W-5: the collection's two spans (the window, the span outside before it).
- W-6: an observer that cannot answer at the run's end: UNCONFIRMED.

Synthetic only: temporary directories and fakes."""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_collect as collect_mod
from support import e6_coordinator as coord
from support import e6_evidence as e6
from support import e6_real_world as rw

CLEAN = (e6.UNCONFIRMED, rw.SYNTHETIC)
STRAY = "r-d126-stray"
OTHER = "a cgroup other than the recorded one was killed"
OUTSIDE = "a kill outside every case's window"


def _stray(run: Any) -> None:
    """A cgroup of no approved receipt is created and killed."""
    cg = run.world.cg
    cg.create(STRAY)
    cg.kill_checked(STRAY, cg.inos[STRAY])


def _world(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    form: str,
    at: str,
    where: str,
    act: Any = _stray,
    expect: str = e6.FAIL,
) -> Any:
    """The real world of ``form`` in which ``act(run)`` happens once at
    ``where`` of the case ``at``: in its ``prepare``, in its ``drive``, or
    ``after`` its collection ended (before the next case's preparation; for
    the last case, before the run's final reading)."""
    holder: dict[str, Any] = {"done": 0}
    real_run_of = rw.run_of

    def acted() -> None:
        holder["done"] += 1
        act(holder["run"])

    def run_of(place: Path, form_: str) -> Any:
        run = real_run_of(place, form_)
        holder["run"] = run
        for i, p in enumerate(run.plan):
            if p.request.case_id != at:
                continue
            if where == "prepare":

                def prepare(inner: Any = p.prepare) -> None:
                    if inner is not None:
                        inner()
                    acted()

                run.plan[i] = dataclasses.replace(p, prepare=prepare)
            elif where == "drive":

                def drive(probe: Any, inner: Any = p.drive) -> None:
                    acted()
                    inner(probe)

                run.plan[i] = dataclasses.replace(p, drive=drive)
        return run

    monkeypatch.setattr(rw, "run_of", run_of)
    if where == "after":
        real = collect_mod.collect_case_execution  # the name the coordinator calls

        def collect(case: Any, request: Any, adapters: Any, **kw: Any) -> Any:
            result = real(case, request, adapters, **kw)
            if case.case_id == at:
                acted()
            return result

        monkeypatch.setattr(coord, "collect_case_execution", collect)
    w = rw.make_real_world(tmp_path, form=form, expect=expect)
    assert holder["done"] == 1  # the scene happened, once
    return w


def _fails(w: Any, reason: str) -> None:
    """The run FAILED for ``reason``, three times over: the run's own
    acceptance (the report), the authority's independent replay of the
    export, and the formal judgement -- which never accepts a replay that is
    not PASS: UNCONFIRMED "the independent replay is not complete" WITH the
    replay's FAIL reasons, never the clean end."""
    assert w.report.verdict == e6.FAIL
    assert w.report.acceptance.result == e6.FAIL
    assert any(reason in r for r in w.report.acceptance.reasons), w.report.acceptance.reasons
    bundle = w.verify()
    assert bundle.replay.result == e6.FAIL, bundle.replay
    assert any(reason in r for r in bundle.replay.reasons), bundle.replay.reasons
    v = w.formal(bundle)
    assert (v.result, tuple(v.reasons)) != CLEAN
    assert v.result == e6.UNCONFIRMED
    assert v.reasons[0] == "the independent replay is not complete"
    assert any(reason in r for r in v.reasons[1:]), v.reasons


def _targets(kills: Any) -> list[str]:
    return [k if isinstance(k, str) else k.target for k in kills]


def test_w_1_fc01_sees_its_own_stop(tmp_path: Path) -> None:
    """W-1 (new; P132 #1 (a), kills P132's K1 through the coordinator): the
    one kill of form (d) is the supervisor's stop of FC-01's receipt, made
    in FC-01's preparation; FC-01's execution holds it (as its own recorded
    target: accepted), the other cases hold none, and the end is clean."""
    w = rw.make_real_world(tmp_path, form="d")
    fc01 = next(p.request for p in w.run.plan if p.request.case_id == "FC-01")
    stamped = [t for _, t in w.run.adapters.kill_observer.stamped]
    assert stamped == [fc01.target]
    bundle = w.verify()
    held = {x.case_id: tuple(x.kills) for x in bundle.evidence.executions}
    assert held == {"C-01": (), "FC-01": (fc01.target,), "FC-08": ()}
    v = w.formal(bundle)
    assert (v.result, tuple(v.reasons)) == CLEAN


@pytest.mark.parametrize("form", ["c", "d"])
def test_w_2_each_kill_is_in_exactly_one_execution(tmp_path: Path, form: str) -> None:
    """W-2 (new): no kill of the run is lost and none is read twice; none
    is outside every window; the end is clean (held)."""
    w = rw.make_real_world(tmp_path, form=form)
    bundle = w.verify()
    read = [k for x in bundle.evidence.executions for k in x.kills]
    assert all(isinstance(k, str) for k in read)  # none marked as outside
    assert sorted(read) == sorted(t for _, t in w.run.adapters.kill_observer.stamped)
    v = w.formal(bundle)
    assert (v.result, tuple(v.reasons)) == CLEAN


@pytest.mark.parametrize(
    ("form", "at", "where", "reason"),
    [
        # inside a case's window: the D66-03 classification of that case
        ("d", "C-01", "prepare", f"case C-01: {OTHER}"),
        ("d", "C-01", "drive", f"case C-01: {OTHER}"),
        ("d", "FC-01", "prepare", f"case FC-01: {OTHER}"),
        ("d", "FC-01", "drive", f"case FC-01: {OTHER}"),
        ("d", "FC-08", "prepare", f"case FC-08: {OTHER}"),
        ("d", "FC-08", "drive", f"case FC-08: {OTHER}"),
        ("c", "FC-08", "drive", f"case FC-08: {OTHER}"),
        # outside every window: between two cases (read by the next one) ...
        ("d", "C-01", "after", f"case FC-01: {OUTSIDE} ({STRAY})"),
        ("d", "FC-01", "after", f"case FC-08: {OUTSIDE} ({STRAY})"),
        # ... and after the last case (read at the run's final reading)
        ("d", "FC-08", "after", f"case FC-08: {OUTSIDE} ({STRAY})"),
        ("c", "FC-08", "after", f"case FC-08: {OUTSIDE} ({STRAY})"),
    ],
)
def test_w_3_a_stray_kill_fails_inside_and_outside_the_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str, at: str, where: str, reason: str
) -> None:
    """W-3 (new; P132 #1 (b)): wherever a cgroup of no approved receipt is
    killed during the run, the run FAILS (``_fails``) and the reason names
    the case that read it."""
    w = _world(tmp_path, monkeypatch, form, at, where)
    _fails(w, reason)
    bundle = w.verify()
    assert STRAY in [t for x in bundle.evidence.executions for t in _targets(x.kills)]


def test_w_4_outside_every_window_an_approved_target_fails_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W-4 (new): FC-01's own target seen killed again AFTER FC-01's window
    (the observer answers it: stamped here) is accepted by no case: inside
    FC-01's window the same target is its own stop (W-1), outside it FAILS."""

    def again(run: Any) -> None:
        own = next(p.request.target for p in run.plan if p.request.case_id == "FC-01")
        run.adapters.kill_observer.stamped.append((time.monotonic_ns(), own))

    w = _world(tmp_path, monkeypatch, "d", "FC-01", "after", again)
    own = next(p.request.target for p in w.run.plan if p.request.case_id == "FC-01")
    _fails(w, f"case FC-08: {OUTSIDE} ({own})")


def test_w_6_an_observer_that_cannot_answer_at_the_end_is_never_a_clean_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W-6 (new): when the kills after the last case cannot be read (the
    observer fails at the run's final reading), the run finishes and is
    UNCONFIRMED for that reason -- the acceptance of what was read is not
    its verdict."""

    def gone(run: Any) -> None:
        def kills(since_ns: int, until_ns: int) -> tuple[str, ...]:
            raise RuntimeError("synthetic: the observer is gone")

        run.adapters.kill_observer.kills = kills

    w = _world(tmp_path, monkeypatch, "d", "FC-08", "after", gone, expect=e6.UNCONFIRMED)
    why = "the kills after the last case's window were not read"
    verdict = w.report.acceptance  # the finalization's verdict, in the acceptance's place
    assert verdict.result == e6.UNCONFIRMED
    # D127: the kills are read once more after ``finish``; the observer that
    # is gone fails that reading too, and both are named (before D127: one)
    assert len(verdict.reasons) == 2
    assert why in verdict.reasons[0]
    assert "the kills until the end of the run's finish were not read" in verdict.reasons[1]
    assert all("the observer is gone" in r for r in verdict.reasons)


class _Log:
    """A kill observer over a fixed log that records what it was asked."""

    def __init__(self, log: list[tuple[int, str]]) -> None:
        self.log = log
        self.asked: list[tuple[int, int]] = []

    def kills(self, since_ns: int, until_ns: int) -> tuple[str, ...]:
        self.asked.append((since_ns, until_ns))
        return tuple(t for at, t in self.log if since_ns <= at <= until_ns)


def test_w_5_the_two_spans_of_a_collection() -> None:
    """W-5 (new): ``outside_kills`` reads ``[since, until]`` and marks each
    kill as outside every window (no attribution invented: no receipt,
    episode, actor or identity); an empty span is not asked."""
    obs = _Log([(10, "t-a"), (20, "t-b"), (30, "t-c")])
    found = collect_mod.outside_kills(obs, "run-1", 10, 20)
    assert obs.asked == [(10, 20)]
    assert [(k.run_id, k.target, k.operation) for k in found] == [
        ("run-1", "t-a", cases.KILL_OUTSIDE_EVERY_WINDOW),
        ("run-1", "t-b", cases.KILL_OUTSIDE_EVERY_WINDOW),
    ]
    assert all(
        (k.ino, k.receipt, k.episode, k.actor, k.record_seq) == (None, None, None, None, 0)
        for k in found
    )
    assert collect_mod.outside_kills(obs, "run-1", 21, 20) == ()
    assert obs.asked == [(10, 20)]
