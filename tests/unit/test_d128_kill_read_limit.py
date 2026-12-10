"""D128 (Codex B5): a reading of the kills that does not return, and a run
without a kill observer.

D127 read the kills once more after ``finish``. B5 found what that left
open: the kill observer is called directly, so one that never returns keeps
the run from ending (the gate of a protected step sees a late return, but
cannot end a call); and a run without a kill observer skipped its final
readings without saying so.

Now (``e6_coordinator``):

- every reading of the kills in ``run_e6`` -- a case's window, the span
  before it, the final readings before and after ``finish``, a late
  ``finish`` -- waits for the observer at most ``KILL_READ_LIMIT_S`` real
  seconds (``_TimeLimitedKills``, around the observer: the protected gate is
  unchanged). A reading that passed the limit is a failed reading that says
  so (``KILL_READ_TIMEOUT``): the case is not collected (FAIL), or the final
  reading is not read (UNCONFIRMED); while that call has not returned, the
  observer is not asked again;
- a failed final reading is named in the run's verdict also when the
  finalization's own verdict stands in the acceptance's place;
- a formal plan (the collector's provenance is ``real``) needs the kill
  observer whatever its cases are: without one the run is BLOCKED before it
  starts; any other run without one says that its kills were not read
  (``KILLS_NOT_OBSERVED``).

- L-1: the wrapper (value, the observer's own failure, the limit, the
  refusal while a call is out, the observer's other attributes).
- L-2: the reading after ``finish``: an observer that raises / one that
  does not return.
- L-3: a case's reading: an observer that raises / one that does not return.
- L-4: the final reading before ``finish`` does not return: the reading
  after ``finish`` does not ask the observer again.
- L-5: a late ``finish``'s reading does not return.
- L-6: a failed reading is named when the finalization's verdict stands.
- O-1: a formal plan without a kill observer is refused at the start.
- O-2: any other run without one says the kills were not read.
- O-3: ... once, also when its ``finish`` is called late.

Synthetic only: temporary directories and fakes."""

from __future__ import annotations

import dataclasses
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_d68_b_integration as d68  # type: ignore[import-not-found]
import test_d127_kill_run_span as d127  # type: ignore[import-not-found]

from support import e6_coordinator as coord
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import supervisor_world as dsw
from support.e6_adapters import AdapterSet, UnavailableKillObserver
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_judged import PlannedJudgment

TIMEOUT = "the reading of the kills passed its time limit"
NOT_OBSERVED = "the kills were not read: the run has no kill observer"
LIMIT_S = 0.5  # the short limit of these tests (real seconds)
HOLD_S = 12.0  # how long "an observer that does not return" holds a call
REAL = dataclasses.replace(SYNTHETIC_TRUST, provenance="real")  # a label, nothing more


class _Hang:
    """A ``kills`` that does not return (while the test lasts: it is let
    go at the teardown, and after ``HOLD_S`` at the latest). The limit of
    a reading is the tests' short one from the moment it is put on a run's
    observer (every reading before it has the real limit)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.monkeypatch = monkeypatch
        self.release = threading.Event()
        self.entered = 0
        self.returned = 0

    def __call__(self, since_ns: int, until_ns: int) -> tuple[str, ...]:
        self.entered += 1
        self.release.wait(HOLD_S)
        self.returned += 1
        return ()

    def on(self, run: Any) -> None:
        run.adapters.kill_observer.kills = self
        self.monkeypatch.setattr(coord, "KILL_READ_LIMIT_S", LIMIT_S, raising=False)


@pytest.fixture
def hang(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Hang]:
    h = _Hang(monkeypatch)
    yield h
    h.release.set()


def _gone(run: Any) -> None:
    def kills(since_ns: int, until_ns: int) -> tuple[str, ...]:
        raise RuntimeError("synthetic: the observer is gone")

    run.adapters.kill_observer.kills = kills


# ---------------------------------------------------------------- L-1 the wrapper


class _Observer:
    stamped = ("kept",)

    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.asked: list[tuple[int, int]] = []

    def kills(self, since_ns: int, until_ns: int) -> Any:
        self.asked.append((since_ns, until_ns))
        return self.answer(since_ns, until_ns)


def test_l_1_the_wrapper_returns_what_the_observer_returns() -> None:
    """L-1 (new): the observer's answer and its own failure pass through
    unchanged (the SAME exception); its other attributes are its own."""
    inner = _Observer(lambda s, u: ("k1", "k2"))
    limited = coord._TimeLimitedKills(inner)
    assert limited.kills(3, 9) == ("k1", "k2")
    assert inner.asked == [(3, 9)]
    assert limited.stamped == ("kept",)

    failure = RuntimeError("synthetic: the observer is gone")

    def fail(s: int, u: int) -> Any:
        raise failure

    with pytest.raises(RuntimeError) as caught:
        coord._TimeLimitedKills(_Observer(fail)).kills(1, 2)
    assert caught.value is failure


def test_l_1_the_wrapper_ends_a_reading_at_its_limit(
    hang: _Hang, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L-1 (new): a call that does not return is given up at the limit with
    an error that says so; while that call is still out the observer is not
    asked again (refused at once); once it returned, the observer is asked
    again."""
    monkeypatch.setattr(coord, "KILL_READ_LIMIT_S", LIMIT_S, raising=False)
    inner = _Observer(hang)
    limited = coord._TimeLimitedKills(inner)
    with pytest.raises(coord.KillReadTimeoutError, match=TIMEOUT):
        limited.kills(1, 2)
    assert (hang.entered, hang.returned) == (1, 0)
    out = [t for t in threading.enumerate() if t.name == "e6-kill-reading"]
    assert out
    assert all(t.daemon for t in out)  # the call that is out never keeps the process
    with pytest.raises(coord.KillReadTimeoutError, match=TIMEOUT) as again:
        limited.kills(3, 4)
    assert "an earlier reading has not returned" in str(again.value)
    assert inner.asked == [(1, 2)]  # not asked the second time
    hang.release.set()
    for _ in range(200):
        if hang.returned:
            break
        threading.Event().wait(0.01)
    assert hang.returned == 1
    monkeypatch.setattr(coord, "KILL_READ_LIMIT_S", 10.0)
    assert limited.kills(5, 6) == ()  # the late answer of (1, 2) was dropped; asked anew
    assert inner.asked == [(1, 2), (5, 6)]


def test_l_1_the_limit_is_ten_real_seconds() -> None:
    """L-1 (new): the limit of one reading as it is written (a change of it
    is a change of this test) and the words of a reading that passed it."""
    assert coord.KILL_READ_LIMIT_S == 10.0
    assert coord.KILL_READ_TIMEOUT == TIMEOUT
    assert coord.KILLS_NOT_OBSERVED == NOT_OBSERVED


def test_l_1_an_unavailable_observer_is_not_wrapped() -> None:
    """L-1 (new): a missing kill observer stays the missing adapter (it is
    still reported missing)."""
    c_missing = UnavailableKillObserver()
    assert coord._kills_time_limited(AdapterSet(kill_observer=c_missing)).kill_observer is (
        c_missing
    )
    inner = _Observer(lambda s, u: ())
    wrapped = coord._kills_time_limited(AdapterSet(kill_observer=inner)).kill_observer
    assert isinstance(wrapped, coord._TimeLimitedKills)


# ---------------------------------------------------------------- L-2 after finish


def test_l_2_an_observer_that_raises_after_finish_is_unconfirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L-2 (held; D127 S-5 with the limit in place): the observer raises in
    the reading after ``finish``: UNCONFIRMED, naming the observer's own
    failure (not a time limit)."""
    h = d127._scene(tmp_path, monkeypatch, "d", "finish_begin", act=_gone, expect=e6.UNCONFIRMED)
    verdict = h["w"].report.acceptance
    assert verdict.result == e6.UNCONFIRMED
    assert len(verdict.reasons) == 1
    assert "the kills until the end of the run's finish were not read" in verdict.reasons[0]
    assert "the observer is gone" in verdict.reasons[0]
    assert TIMEOUT not in verdict.reasons[0]


def test_l_2_an_observer_that_does_not_return_after_finish_ends_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hang: _Hang
) -> None:
    """L-2 (new; B5 medium): the observer does not return in the reading
    after ``finish``. The run ends without waiting for it (the call is still
    out when the report exists) and is UNCONFIRMED: the reason names the
    reading and its time limit."""
    h = d127._scene(tmp_path, monkeypatch, "d", "finish_begin", act=hang.on, expect=e6.UNCONFIRMED)
    assert (hang.entered, hang.returned) == (1, 0)  # the run did not wait for the observer
    verdict = h["w"].report.acceptance
    assert verdict.result == e6.UNCONFIRMED
    assert len(verdict.reasons) == 1
    assert "the kills until the end of the run's finish were not read" in verdict.reasons[0]
    assert TIMEOUT in verdict.reasons[0]


# ---------------------------------------------------------------- L-3 a case's reading


def _case_reasons(report: Any, case_id: str) -> tuple[str, ...]:
    return tuple(r for o in report.outcomes if o.case_id == case_id for r in o.reasons)


def test_l_3_an_observer_that_raises_in_a_case_fails_the_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L-3 (held): the observer raises in the reading of a case's window:
    the case is not collected and the run FAILS, naming the observer's own
    failure."""
    h = d127._scene(tmp_path, monkeypatch, "d", "drive", at="C-01", act=_gone, make=False)
    report = d127._report_of(tmp_path, h, "d")
    said = _case_reasons(report, "C-01")
    assert any("the observer is gone" in r for r in said), said
    assert not any(TIMEOUT in r for r in said)


def test_l_3_an_observer_that_does_not_return_in_a_case_ends_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hang: _Hang
) -> None:
    """L-3 (new; the same weakness between the cases): the observer does
    not return in the reading of a case's window. The case is not collected
    for the time limit, the run ends without waiting for the observer (which
    is asked once: every later reading is refused while the call is out) and
    FAILS."""
    h = d127._scene(tmp_path, monkeypatch, "d", "drive", at="C-01", act=hang.on, make=False)
    report = d127._report_of(tmp_path, h, "d")
    assert (hang.entered, hang.returned) == (1, 0)
    said = _case_reasons(report, "C-01")
    assert any(TIMEOUT in r for r in said), said


# ---------------------------------------------------------------- L-4 before finish


def test_l_4_a_final_reading_that_does_not_return_is_not_asked_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hang: _Hang
) -> None:
    """L-4 (new): the observer does not return in the final reading before
    ``finish`` (after the last case). That reading ends at its limit; the
    reading after ``finish`` does not ask the observer again while the call
    is out. Both are named: UNCONFIRMED."""
    h = d127._scene(
        tmp_path, monkeypatch, "d", "after", at="FC-08", act=hang.on, expect=e6.UNCONFIRMED
    )
    assert (hang.entered, hang.returned) == (1, 0)
    verdict = h["w"].report.acceptance
    assert verdict.result == e6.UNCONFIRMED
    assert len(verdict.reasons) == 2
    assert "the kills after the last case's window were not read" in verdict.reasons[0]
    assert "the kills until the end of the run's finish were not read" in verdict.reasons[1]
    assert all(TIMEOUT in r for r in verdict.reasons)
    assert "an earlier reading has not returned" in verdict.reasons[1]


# ---------------------------------------------------------------- L-5 a late finish


def test_l_5_a_late_finishs_reading_that_does_not_return_ends_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hang: _Hang
) -> None:
    """L-5 (new): the finalization did not call ``finish``; ``run_e6``
    calls it late and reads the kills after it. The observer does not
    return there: the run ends without waiting for it, stays not accepted
    (UNCONFIRMED) and names the time limit."""
    d127._one_operation(monkeypatch)
    h = d127._scene(tmp_path, monkeypatch, "d", "finish_begin", act=hang.on, make=False)
    with pytest.raises(AssertionError):
        d127.rw.make_real_world(tmp_path, form="d", expect=e6.FAIL)
    report = h["report"]
    assert (hang.entered, hang.returned) == (1, 0)
    assert report.verdict == e6.UNCONFIRMED, report.reasons
    assert coord.LATE_FINISH in report.reasons
    assert "the kills of the late finish were not read" in report.reasons[-1]
    assert TIMEOUT in report.reasons[-1]


# ---------------------------------------------------------------- L-6 the reason is kept


def test_l_6_a_failed_reading_is_named_when_the_finalizations_verdict_stands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L-6 (new): the reading after ``finish`` fails AND the finalization
    did not end well (its ``finish`` step returns after the finalization's
    time: the gate sees a late return, as it would after a reading that
    waited for its limit). The finalization's verdict stands in the
    acceptance's place and names the failed reading with its own reason."""
    real = coord._finish_and_read

    def late(finish: Any, last_kills: Any, **kw: Any) -> None:
        real(finish, last_kills, **kw)
        raise RuntimeError("synthetic: the finish step did not end well")

    monkeypatch.setattr(coord, "_finish_and_read", late)
    h = d127._scene(tmp_path, monkeypatch, "d", "finish_begin", act=_gone, make=False)
    with pytest.raises(AssertionError):
        d127.rw.make_real_world(tmp_path, form="d", expect=e6.PASS)
    verdict = h["report"].acceptance
    assert verdict.result != e6.PASS
    assert any("the finish step did not end well" in r for r in verdict.reasons), verdict
    assert any(
        "the kills until the end of the run's finish were not read" in r and "is gone" in r
        for r in verdict.reasons
    ), verdict


# ---------------------------------------------------------------- O-1, O-2 no observer


def _judged_run(place: Path, observer: Any, trust: Any) -> tuple[Any, list[int]]:
    """A run of one judged instance and no receipt case (it needs no kill
    observer for its cases), with ``observer`` and ``trust``."""
    c = fk.coordinated_run(place, change_doc=d68._with_independent("ISO-NNP"))
    finished: list[int] = []

    def finish() -> None:
        finished.append(1)
        c.finish()

    report = coord.run_e6(
        c.spec,
        [],
        adapters=dataclasses.replace(c.adapters, kill_observer=observer),
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=finish,
        trust=trust,
        judged=[PlannedJudgment("i-ISO-NNP", lambda: {"NoNewPrivs": "1"})],
    )
    return report, finished


class _Silent:
    def kills(self, since_ns: int, until_ns: int) -> tuple[str, ...]:
        return ()


def test_o_1_a_formal_plan_without_a_kill_observer_is_refused_at_the_start(
    tmp_path: Path,
) -> None:
    """O-1 (new; B5): a formal plan (the collector's provenance is
    ``real``) without a kill observer is BLOCKED before anything starts
    (``finish`` is not called), although none of its cases needs the
    observer. Control: with an observer the same plan is not blocked."""
    report, finished = _judged_run(tmp_path / "none", UnavailableKillObserver(), REAL)
    assert report.verdict == coord.BLOCKED
    assert report.reasons == ("E6_ADAPTER_MISSING: kill_observer",)
    assert report.missing_adapters == ("kill_observer",)
    assert finished == []

    control, finished = _judged_run(tmp_path / "with", _Silent(), REAL)
    assert control.verdict != coord.BLOCKED
    assert finished == [1]


def test_o_2_any_other_run_without_a_kill_observer_says_the_kills_were_not_read(
    tmp_path: Path,
) -> None:
    """O-2 (new; B5): a run that is not formal may have no kill observer;
    it is not refused, its final readings are skipped and its report says so
    once. Control: with an observer that answers, the same run has the same
    verdict and acceptance result and no such reason."""
    report, finished = _judged_run(tmp_path / "none", UnavailableKillObserver(), SYNTHETIC_TRUST)
    assert finished == [1]
    assert report.verdict != coord.BLOCKED
    assert report.reasons.count(NOT_OBSERVED) == 1, report.reasons

    control, _ = _judged_run(tmp_path / "with", _Silent(), SYNTHETIC_TRUST)
    assert NOT_OBSERVED not in control.reasons
    assert control.verdict == report.verdict
    assert control.acceptance.result == report.acceptance.result
    assert len(control.acceptance.reasons) == len(report.acceptance.reasons)
    assert NOT_OBSERVED not in report.acceptance.reasons  # the judge's verdict is its own
    assert len(report.reasons) == len(control.reasons) + 1  # that reason, nothing else


def test_o_3_a_late_finish_says_the_skipped_reading_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """O-3 (new): a run without a kill observer whose ``finish`` is called
    late. When the finalization's reading already said that the kills were
    not read, the late ``finish`` does not say it again; when the
    finalization read nothing, the late ``finish`` says it."""
    d127._one_operation(monkeypatch)  # the reading takes the operation; finish is refused
    report, finished = _judged_run(tmp_path / "said", UnavailableKillObserver(), SYNTHETIC_TRUST)
    assert finished == [1]
    assert coord.LATE_FINISH in report.reasons
    assert report.reasons.count(NOT_OBSERVED) == 1, report.reasons

    def nothing_read(finish: Any, bounds: Any, *a: Any, **kw: Any) -> Any:
        return (
            e6.Verdict(e6.UNCONFIRMED, ("synthetic: the run did not finish",)),
            coord.ORDINARY,
            (),
        )

    monkeypatch.setattr(coord, "_finalize", nothing_read)
    report, finished = _judged_run(tmp_path / "late", UnavailableKillObserver(), SYNTHETIC_TRUST)
    assert finished == [1]
    assert coord.LATE_FINISH in report.reasons
    assert report.reasons.count(NOT_OBSERVED) == 1, report.reasons
    assert report.reasons[-1] == NOT_OBSERVED
