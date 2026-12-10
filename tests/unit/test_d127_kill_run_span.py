"""D127 (P133 #1): the kills of the WHOLE run are read -- from the run's
start to the end of its ``finish``.

D126 read every kill from the instant the coordinator began to count (after
the run's own preparation) to the run's final reading (before ``finish``).
P133 found the two spans that left open: a kill inside ``run_e6`` before the
count began (the frozen B ``a9a3dd7`` failed it), and a kill inside
``finish`` (read by nobody in any tree), both ending clean.

Now (``e6_coordinator``):

- the count begins at the first statement of ``run_e6`` (``_Progress``);
- the kills are read once more after ``finish`` returned, inside the same
  step of the protected finalization; a kill found there is outside every
  case's window: recorded in the last collected execution, it FAILS;
- a kill that no execution can carry (no case was collected), or one found
  while the finalization's verdict stands in the acceptance's place, fails
  the run directly;
- a case that was not collected has read nothing: the next collected case
  (or the final reading) reads its span.

- S-1: a stray kill before the first case fails (two places).
- S-2: a stray kill inside ``finish`` fails (before and after the release).
- S-3: the spans the observer is asked cover the run without a gap; the
  fake world's ``finish`` kills nothing of its own.
- S-4: a case that was not collected is not counted as read.
- S-5: an observer that cannot answer after ``finish``: UNCONFIRMED.
- S-6: a kill that no execution can carry fails the run.
- S-7: a kill in a late ``finish`` fails the run.
- S-8: a kill found while the finalization's verdict stands: FAIL.
- S-9, S-10: nothing is read in a halted run (it is FAIL already).
- S-11: a run without a kill observer (no receipt case ran) is not asked
  (D128: and says that its kills were not read).

Synthetic only: temporary directories and fakes."""

from __future__ import annotations

import dataclasses
import itertools
import time
from pathlib import Path
from typing import Any

import pytest
import test_d68_b_integration as d68  # type: ignore[import-not-found]
import test_d126_kill_windows as d126  # type: ignore[import-not-found]

from support import e6_collect as collect_mod
from support import e6_coordinator as coord
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_lifecycle as lifecycle
from support import e6_real_world as rw
from support.e6_adapters import UnavailableKillObserver
from support.e6_judged import PlannedJudgment

STRAY, OUTSIDE = d126.STRAY, d126.OUTSIDE
FIRST = {"c": "FC-08", "d": "C-01"}  # the first case of each form


def _scene(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    form: str,
    where: str,
    *,
    at: str = "-",
    act: Any = d126._stray,
    expect: str = e6.FAIL,
    uncollected: tuple[str, ...] = (),
    unsafe: tuple[str, ...] = (),
    make: bool = True,
) -> dict[str, Any]:
    """The real world of ``form`` in which ``act(run)`` happens once at
    ``where``: ``run_start`` (inside ``run_e6``, in the run's own
    preparation), ``before_first`` (before the first case's lifecycle),
    ``drive`` (of the case ``at``), ``after`` (the collection of ``at``),
    ``finish_begin`` / ``finish_end`` (inside the run's ``finish``, before /
    after the world is released). The cases named in ``uncollected`` are run
    but their collection is returned without an execution; the collection of
    a case named in ``unsafe`` fails as an unverified clean-up. What the
    kill observer was asked and the instants of the run are kept
    (``asked``, ``marks``)."""
    holder: dict[str, Any] = {"done": 0, "asked": [], "marks": {}, "report": None}
    real_run_of = rw.run_of

    def acted() -> None:
        holder["done"] += 1
        act(holder["run"])

    def run_of(place: Path, form_: str) -> Any:
        run = real_run_of(place, form_)
        holder["run"] = run
        observer = run.adapters.kill_observer
        real_kills = observer.kills

        def kills(since_ns: int, until_ns: int) -> tuple[str, ...]:
            holder["asked"].append((since_ns, until_ns))
            return tuple(real_kills(since_ns, until_ns))

        monkeypatch.setattr(observer, "kills", kills)
        for i, p in enumerate(run.plan):
            if where == "drive" and p.request.case_id == at:

                def drive(probe: Any, inner: Any = p.drive) -> None:
                    acted()
                    inner(probe)

                run.plan[i] = dataclasses.replace(p, drive=drive)
        inner_finish = run.finish

        def finish() -> None:
            holder["marks"]["stamped_before_finish"] = len(observer.stamped)
            if where == "finish_begin":
                acted()
            inner_finish()
            if where == "finish_end":
                acted()
            holder["marks"]["stamped_after_finish"] = len(observer.stamped)
            holder["marks"]["finished_ns"] = time.monotonic_ns()

        monkeypatch.setattr(run, "finish", finish)
        return run

    monkeypatch.setattr(rw, "run_of", run_of)
    real_observe = lifecycle.observe_run  # the name the coordinator calls

    def observe_run(*a: Any, **kw: Any) -> Any:
        holder["marks"]["run_start_ns"] = time.monotonic_ns()
        if where == "run_start":
            acted()
        return real_observe(*a, **kw)

    monkeypatch.setattr(coord, "observe_run", observe_run)
    real_one = coord._run_one

    def run_one(*a: Any, **kw: Any) -> Any:
        if where == "before_first" and not holder["done"]:
            acted()
        return real_one(*a, **kw)

    monkeypatch.setattr(coord, "_run_one", run_one)
    real_collect = collect_mod.collect_case_execution

    def collect(case: Any, request: Any, adapters: Any, **kw: Any) -> Any:
        if case.case_id in unsafe:
            raise e6.CleanupIncompleteError("synthetic: the clean-up was not verified")
        result = real_collect(case, request, adapters, **kw)
        if where == "after" and case.case_id == at:
            acted()
        if case.case_id in uncollected:
            return dataclasses.replace(
                result, execution=None, problems=(*result.problems, "synthetic: not collected")
            )
        return result

    monkeypatch.setattr(coord, "collect_case_execution", collect)
    real_drive = rw.drive

    def drive_(run: Any, collector: Any, **kw: Any) -> Any:
        holder["report"] = report = real_drive(run, collector, **kw)
        return report

    monkeypatch.setattr(rw, "drive", drive_)
    if make:
        holder["w"] = rw.make_real_world(tmp_path, form=form, expect=expect)
        assert holder["done"] == (0 if where == "none" else 1)  # the scene happened, once
    return holder


@pytest.mark.parametrize("form", ["c", "d"])
@pytest.mark.parametrize("where", ["run_start", "before_first"])
def test_s_1_a_stray_kill_before_the_first_case_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str, where: str
) -> None:
    """S-1 (new; P133 #1 (a), kills P133's B13): a cgroup of no approved
    receipt killed inside ``run_e6`` before the first case -- in the run's
    own preparation (where the frozen ``a9a3dd7`` failed and D126 ended
    clean) or just before the first case's lifecycle -- is read by the first
    collected case as a kill outside every window: the run FAILS."""
    h = _scene(tmp_path, monkeypatch, form, where)
    d126._fails(h["w"], f"case {FIRST[form]}: {OUTSIDE} ({STRAY})")


@pytest.mark.parametrize("form", ["c", "d"])
@pytest.mark.parametrize("where", ["finish_begin", "finish_end"])
def test_s_2_a_stray_kill_inside_finish_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str, where: str
) -> None:
    """S-2 (new; P133 #1 (b)): a cgroup of no approved receipt killed
    inside the run's ``finish`` (before the world is released, or after it)
    is read after ``finish`` and recorded in the last collected execution:
    the run FAILS, and so does the authority's replay of the export."""
    h = _scene(tmp_path, monkeypatch, form, where)
    d126._fails(h["w"], f"case FC-08: {OUTSIDE} ({STRAY})")


@pytest.mark.parametrize("form", ["c", "d"])
def test_s_3_the_observer_is_asked_the_whole_run_without_a_gap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """S-3 (new): in the clean run the spans the kill observer is asked are
    disjoint and adjacent (no instant unasked, none asked twice); the first
    begins before the run's own preparation and the last ends after
    ``finish`` returned. The fake world's ``finish`` makes no kill of its
    own (the count of stamped kills is the same before and after it), and
    the end is clean (held)."""
    h = _scene(tmp_path, monkeypatch, form, "none", expect=e6.PASS)
    spans = sorted(h["asked"])
    assert len(spans) >= 3
    assert all(since <= until for since, until in spans)
    assert all(b[0] == a[1] + 1 for a, b in itertools.pairwise(spans)), spans
    marks = h["marks"]
    assert spans[0][0] <= marks["run_start_ns"]
    assert spans[-1][1] >= marks["finished_ns"]
    assert marks["stamped_before_finish"] == marks["stamped_after_finish"]
    w = h["w"]
    v = w.formal(w.verify())
    assert (v.result, tuple(v.reasons)) == d126.CLEAN


def test_s_4_a_case_that_was_not_collected_is_not_counted_as_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S-4 (new; P133 #3, kills P133's B1): C-01 runs but is not collected
    (its collection returns no execution), and a stray kill happens in its
    drive. No execution carries C-01's window, so its span stays unread and
    the next collected case (FC-01) reads it as outside every window: the
    acceptance FAILS for that kill."""
    h = _scene(tmp_path, monkeypatch, "d", "drive", at="C-01", uncollected=("C-01",), make=False)
    report = _report_of(tmp_path, h, "d")
    assert h["done"] == 1
    assert [o.status for o in report.outcomes if o.case_id == "C-01"] == ["failed"]
    assert report.acceptance.result == e6.FAIL
    why = f"case FC-01: {OUTSIDE} ({STRAY})"
    assert any(why in r for r in report.acceptance.reasons), report.acceptance.reasons
    held = {x.case_id: d126._targets(x.kills) for x in report.evidence.executions}
    assert STRAY in held["FC-01"]
    assert "C-01" not in held


def _report_of(tmp_path: Path, h: dict[str, Any], form: str) -> Any:
    """The report of a run that is not exported (a case was not collected,
    or the run did not finish): the world is made as far as the run."""
    try:
        rw.make_real_world(tmp_path, form=form, expect=e6.FAIL)
    except AssertionError:
        assert h["report"] is not None
    assert h["report"].verdict == e6.FAIL
    return h["report"]


def test_s_5_an_observer_that_cannot_answer_after_finish_is_never_a_clean_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S-5 (new): when the kills until the end of ``finish`` cannot be read
    (the observer fails after the final reading), the run is finished and
    UNCONFIRMED for that reason -- never the acceptance of what was read."""

    def gone(run: Any) -> None:
        def kills(since_ns: int, until_ns: int) -> tuple[str, ...]:
            raise RuntimeError("synthetic: the observer is gone")

        run.adapters.kill_observer.kills = kills

    h = _scene(tmp_path, monkeypatch, "d", "finish_begin", act=gone, expect=e6.UNCONFIRMED)
    verdict = h["w"].report.acceptance  # the finalization's verdict, in the acceptance's place
    assert verdict.result == e6.UNCONFIRMED
    assert len(verdict.reasons) == 1
    assert "the kills until the end of the run's finish were not read" in verdict.reasons[0]
    assert "the observer is gone" in verdict.reasons[0]


def test_s_6_a_kill_that_no_execution_can_carry_fails_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S-6 (new): in form (c) the only case is not collected, so no
    execution exists to carry the stray kill of its drive. The final reading
    finds it and the run's verdict is FAIL for that kill (not the
    acceptance's judgement of an evidence without it)."""
    h = _scene(tmp_path, monkeypatch, "c", "drive", at="FC-08", uncollected=("FC-08",), make=False)
    report = _report_of(tmp_path, h, "c")
    assert h["done"] == 1
    assert report.evidence.executions == ()
    assert report.acceptance.result == e6.FAIL
    assert report.acceptance.reasons[0] == f"{OUTSIDE} ({STRAY})"


def test_s_6_control_without_the_kill_the_uncollected_run_is_not_failed_for_a_kill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S-6 control (held): the same run without the stray kill names no
    kill."""
    h = _scene(tmp_path, monkeypatch, "c", "none", uncollected=("FC-08",), make=False)
    report = _report_of(tmp_path, h, "c")
    assert h["done"] == 0
    assert not any(OUTSIDE in r for r in (*report.reasons, *report.acceptance.reasons))


def _one_operation(monkeypatch: pytest.MonkeyPatch) -> None:
    """The finalization is given ONE operation: its reading takes it and the
    gate refuses its ``finish`` step (an ordinary failure; the clean-up is
    verified), so ``run_e6`` calls ``finish`` late."""
    real = coord._finalize

    def narrowed(finish: Any, bounds: Any, *a: Any, **kw: Any) -> Any:
        return real(finish, dataclasses.replace(bounds, max_operations=1), *a, **kw)

    monkeypatch.setattr(coord, "_finalize", narrowed)


def test_s_7_a_stray_kill_in_a_late_finish_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S-7 (new): the finalization did not call ``finish`` (its step was
    refused) and the run is UNCONFIRMED; ``run_e6`` calls ``finish`` late. A
    stray kill inside that late ``finish`` is in no execution (the evidence
    is sealed): the run FAILS and names it. Control: without the kill the
    same run stays UNCONFIRMED."""
    _one_operation(monkeypatch)
    control = _scene(tmp_path / "control", monkeypatch, "d", "none", make=False)
    (tmp_path / "control").mkdir()
    with pytest.raises(AssertionError):
        rw.make_real_world(tmp_path / "control", form="d", expect=e6.FAIL)
    report = control["report"]
    assert report.verdict == e6.UNCONFIRMED, report.reasons
    assert coord.LATE_FINISH in report.reasons
    assert not any(OUTSIDE in r for r in report.reasons)

    h = _scene(tmp_path / "stray", monkeypatch, "d", "finish_begin", make=False)
    (tmp_path / "stray").mkdir()
    report = _report_of(tmp_path / "stray", h, "d")
    assert h["done"] == 1
    assert coord.LATE_FINISH in report.reasons
    assert report.reasons[-1] == f"{OUTSIDE} ({STRAY})"


def test_s_8_a_kill_found_while_the_finalizations_verdict_stands_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S-8 (new): after the last case a stray kill happens and the observer
    fails ONCE: the final reading before ``finish`` is not read (the run
    would be UNCONFIRMED for it) and leaves its span unread; the reading
    after ``finish`` asks the span again and finds the kill. The
    finalization's verdict stands in the acceptance's place, so the kill
    fails the run there: FAIL, naming the kill first and the failed reading
    with it."""

    def stray_and_one_failure(run: Any) -> None:
        d126._stray(run)
        observer = run.adapters.kill_observer
        answering = observer.kills
        failed: list[int] = []

        def kills(since_ns: int, until_ns: int) -> tuple[str, ...]:
            if not failed:
                failed.append(1)
                raise RuntimeError("synthetic: the observer did not answer")
            return tuple(answering(since_ns, until_ns))

        observer.kills = kills

    h = _scene(tmp_path, monkeypatch, "d", "after", at="FC-08", act=stray_and_one_failure)
    verdict = h["w"].report.acceptance
    assert verdict.result == e6.FAIL
    assert verdict.reasons[0] == f"{OUTSIDE} ({STRAY})"
    assert "the kills after the last case's window were not read" in verdict.reasons[1]
    held = h["w"].report.evidence.executions[-1]
    assert d126._targets(held.kills).count(STRAY) == 1  # recorded once, in the last execution


def test_s_9_nothing_is_read_in_a_halted_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S-9 (new): the first case's clean-up is not verified: the run halts
    (UNSAFE: FAIL), the other cases are not executed and ``finish`` is
    called -- the kill observer is asked nothing, before or after it."""
    h = _scene(tmp_path, monkeypatch, "d", "none", unsafe=("C-01",), make=False)
    report = _report_of(tmp_path, h, "d")
    assert report.disposition == coord.UNSAFE
    assert "finished_ns" in h["marks"]
    assert h["asked"] == []


def test_s_10_a_halted_runs_late_finish_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S-10 (new): the finalization cannot start (unsafe: FAIL) and
    ``finish`` is called late. The run is halted: the kill observer is not
    asked after that ``finish`` (the stray kill inside it is named by
    nobody; the run is FAIL already)."""

    def not_started(finish: Any, bounds: Any, *a: Any, **kw: Any) -> Any:
        return (
            e6.Verdict(e6.FAIL, ("synthetic: the finalization was not started",)),
            coord.UNSAFE,
            (),
        )

    monkeypatch.setattr(coord, "_finalize", not_started)
    h = _scene(tmp_path, monkeypatch, "d", "finish_begin", make=False)
    report = _report_of(tmp_path, h, "d")
    assert h["done"] == 1
    assert coord.LATE_FINISH in report.reasons
    assert report.disposition == coord.UNSAFE
    assert all(until < h["marks"]["finished_ns"] for _, until in h["asked"])
    assert not any(OUTSIDE in r for r in report.reasons)


def test_s_11_a_run_without_a_kill_observer_is_not_asked(tmp_path: Path) -> None:
    """S-11 (new): a run whose plan has no receipt case needs no kill
    observer (every receipt case needs one) and may have none. Its final
    readings do not ask the missing adapter: the judge's verdict has no
    failed reading. D128 (B5; the expectation changed: D127 expected no
    reason at all, so a run whose kills nobody read ended without a word of
    it): the run's report says once that its kills were not read
    (``KILLS_NOT_OBSERVED``). Control: with an observer that fails, the
    same run says so in the verdict (UNCONFIRMED)."""
    judged = [PlannedJudgment("i-ISO-NNP", lambda: {"NoNewPrivs": "1"})]

    def run(place: Path, observer: Any) -> Any:
        c = fk.coordinated_run(place, change_doc=d68._with_independent("ISO-NNP"))
        adapters = dataclasses.replace(c.adapters, kill_observer=observer)
        return d68._coord(c, plan=[], adapters=adapters, judged=judged)

    report = run(tmp_path / "none", UnavailableKillObserver())
    assert report.acceptance is not None
    assert not any("were not read" in r for r in report.acceptance.reasons), report.acceptance
    assert [r for r in report.reasons if "were not read" in r] == [coord.KILLS_NOT_OBSERVED]

    class Failing:
        def kills(self, since_ns: int, until_ns: int) -> tuple[str, ...]:
            raise RuntimeError("synthetic: the observer did not answer")

    control = run(tmp_path / "failing", Failing())
    assert control.acceptance is not None
    assert control.acceptance.result == e6.UNCONFIRMED
    assert any("were not read" in r for r in control.acceptance.reasons), control.acceptance
