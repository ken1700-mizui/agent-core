"""D129 (Codex B5-recheck): what D128's time limit of the kill readings
left open.

- ``kill_observer=None`` was wrapped like an observer: it was not counted
  missing, so a formal plan with it was not refused at its start.
- The observer whose reading passed its limit was remembered by the wrapper
  of ONE run: the next ``run_e6`` handed the same observer wrapped it anew
  and asked it again while its earlier call was still out.
- The observer's ``kills`` attribute was looked up by the caller, outside
  the limit: a lookup that does not return kept the run from ending.

Now (``e6_coordinator``, ``e6_adapters``):

- ``None`` is a missing adapter (``e6_adapters.is_missing``,
  ``AdapterSet.missing``); the missing kill observer is decided before
  anything is wrapped (a formal plan is BLOCKED, any other run says its
  kills were not read);
- a reading that passed its limit is remembered by the OBSERVER
  (``_READINGS_OUT``, a module registry by the observer's identity that
  holds only the thread of the call and is emptied of the calls that
  returned). A ``run_e6`` handed an observer whose reading is
  still out refuses it at its start: a formal plan is BLOCKED
  (``KILL_OBSERVER_BUSY``); any other run does not ask it at all (every
  reading of the run fails with ``READING_OUT``, also after the call
  returned). The late answer of the call is dropped: no later reading and
  no evidence carries it;
- the ``kills`` attribute is looked up on the reading's thread, inside the
  limit.

- N-1..N-4: ``kill_observer=None``.
- X-1..X-7: the observer whose reading is out, across wrappers and runs.
- G-1..G-3: the attribute lookup that does not return, or raises.

Synthetic only: temporary directories and fakes."""

from __future__ import annotations

import dataclasses
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_d68_b_integration as d68  # type: ignore[import-not-found]
import test_d128_kill_read_limit as d128  # type: ignore[import-not-found]

from support import e6_adapters as ad
from support import e6_coordinator as coord
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import supervisor_world as dsw
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_judged import PlannedJudgment

TIMEOUT, NOT_OBSERVED, REAL = d128.TIMEOUT, d128.NOT_OBSERVED, d128.REAL
LIMIT_S, HOLD_S = d128.LIMIT_S, d128.HOLD_S
OUT = "an earlier reading has not returned"
BUSY = "E6_KILL_OBSERVER_BUSY: an earlier reading of the kill observer has not returned"
LATE = "late-answer-of-the-call-that-was-out"


class _Observer:
    """A kill observer whose FIRST call does not return (until it is let
    go; ``HOLD_S`` at the latest) and then answers ``LATE``; every later
    call answers at once that nothing was killed."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.entered = 0
        self.returned = 0

    def kills(self, since_ns: int, until_ns: int) -> tuple[str, ...]:
        self.entered += 1
        if self.entered > 1:
            return ()
        self.release.wait(HOLD_S)
        self.returned += 1
        return (LATE,)

    def let_go(self) -> None:
        self.release.set()
        for _ in range(500):
            if self.returned and not getattr(coord, "_reading_out", lambda _o: False)(self):
                return
            threading.Event().wait(0.01)
        raise AssertionError("the call that was out did not return")


@pytest.fixture
def observer(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Observer]:
    monkeypatch.setattr(coord, "KILL_READ_LIMIT_S", LIMIT_S)
    o = _Observer()
    yield o
    o.release.set()


def _stuck(o: Any) -> None:
    """One reading of ``o`` passes its limit and stays out."""
    with pytest.raises(coord.KillReadTimeoutError, match=TIMEOUT):
        coord._TimeLimitedKills(o).kills(1, 2)
    assert (o.entered, o.returned) == (1, 0)


def _run(
    place: Path, kill_observer: Any, trust: Any, in_finish: Any = None
) -> tuple[Any, list[int]]:
    """A run of one judged instance and no receipt case (D128's
    ``_judged_run``), with ``kill_observer`` and ``trust``; ``in_finish`` is
    called inside the run's ``finish``, after the world was released."""
    c = fk.coordinated_run(place, change_doc=d68._with_independent("ISO-NNP"))
    finished: list[int] = []

    def finish() -> None:
        finished.append(1)
        c.finish()
        if in_finish is not None:
            in_finish()

    report = coord.run_e6(
        c.spec,
        [],
        adapters=dataclasses.replace(c.adapters, kill_observer=kill_observer),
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


def _said(report: Any) -> str:
    return repr((report.as_dict(), report.evidence))


# ---------------------------------------------------------------- N: kill_observer=None


def test_n_1_none_is_a_missing_adapter() -> None:
    """N-1 (new; B5-recheck 1): ``None`` in an adapter's place is a missing
    adapter, like the unavailable placeholder; an adapter that is there is
    not."""
    assert ad.is_missing(None)
    assert ad.is_missing(ad.UnavailableKillObserver())
    assert not ad.is_missing(d128._Silent())
    assert "kill_observer" in ad.AdapterSet(kill_observer=None).missing()
    assert "kill_observer" not in ad.AdapterSet(kill_observer=d128._Silent()).missing()
    with pytest.raises(ad.AdapterMissingError, match="kill_observer"):
        ad.AdapterSet(kill_observer=None).require()


def test_n_1_none_is_not_wrapped() -> None:
    """N-1 (new): the missing kill observer is decided before anything is
    wrapped: ``None`` becomes the unavailable placeholder of the run (never a
    time-limited observer)."""
    made = coord._kills_time_limited(ad.AdapterSet(kill_observer=None)).kill_observer
    assert isinstance(made, ad.UnavailableKillObserver)


def test_n_2_a_formal_plan_with_none_is_refused_at_the_start(tmp_path: Path) -> None:
    """N-2 (new; B5-recheck 1): a formal plan (provenance ``real``) whose
    kill observer is ``None`` is BLOCKED before anything starts, exactly as
    with the unavailable placeholder (D128 O-1)."""
    report, finished = _run(tmp_path, None, REAL)
    assert report.verdict == coord.BLOCKED
    assert report.reasons == ("E6_ADAPTER_MISSING: kill_observer",)
    assert report.missing_adapters == ("kill_observer",)
    assert finished == []


def test_n_3_any_other_run_with_none_says_the_kills_were_not_read(tmp_path: Path) -> None:
    """N-3 (new): a run that is not formal and has ``None`` in the kill
    observer's place ends as with the unavailable placeholder (D128 O-2):
    not refused, the skipped readings said once, no failed reading."""
    report, finished = _run(tmp_path / "none", None, SYNTHETIC_TRUST)
    assert finished == [1]
    assert report.verdict != coord.BLOCKED
    assert report.reasons.count(NOT_OBSERVED) == 1, report.reasons
    assert not any("were not read" in r for r in report.acceptance.reasons), report.acceptance
    control, _ = _run(tmp_path / "unavailable", ad.UnavailableKillObserver(), SYNTHETIC_TRUST)
    assert control.verdict == report.verdict
    assert control.acceptance.result == report.acceptance.result
    assert len(control.reasons) == len(report.reasons)


def test_n_4_a_plan_of_receipt_cases_with_none_is_blocked(tmp_path: Path) -> None:
    """N-4 (new): every receipt case needs the kill observer; a plan of
    them with ``None`` is BLOCKED for the missing adapter (it was started
    and failed in its first collection before)."""
    c = fk.coordinated_run(tmp_path)
    report = d68._coord(c, adapters=dataclasses.replace(c.adapters, kill_observer=None))
    assert report.verdict == coord.BLOCKED
    assert report.reasons == ("E6_ADAPTER_MISSING: kill_observer",)
    assert {o.status for o in report.outcomes} == {"blocked"}


# ---------------------------------------------------------------- X: a reading that is out


def test_x_1_the_observer_is_remembered_not_the_wrapper(observer: _Observer) -> None:
    """X-1 (new; B5-recheck 2): a reading of the observer passed its limit
    through ONE wrapper; ANOTHER wrapper of the same observer does not ask
    it while that call is out. Once the call returned the observer is asked
    again, and the late answer of the first call is handed to nobody."""
    _stuck(observer)
    assert coord._reading_out(observer)
    other = coord._TimeLimitedKills(observer)
    with pytest.raises(coord.KillReadTimeoutError, match=TIMEOUT) as refused:
        other.kills(3, 4)
    assert OUT in str(refused.value)
    assert observer.entered == 1  # not asked through the other wrapper
    observer.let_go()
    assert not coord._reading_out(observer)
    assert id(observer) not in coord._READINGS_OUT  # the registry keeps no call that returned
    assert other.kills(5, 6) == ()  # asked anew: not the late answer
    assert coord._TimeLimitedKills(observer).kills(7, 8) == ()
    assert observer.entered == 3


def test_x_2_an_observer_that_cannot_be_weakly_referenced_is_remembered_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """X-2 (new): the registry does not depend on what the observer allows
    (an object with ``__slots__``: no weak reference, no new attribute)."""
    monkeypatch.setattr(coord, "KILL_READ_LIMIT_S", LIMIT_S)

    class Slotted:
        __slots__ = ("entered", "release")

        def __init__(self) -> None:
            self.release = threading.Event()
            self.entered = 0

        def kills(self, since_ns: int, until_ns: int) -> tuple[str, ...]:
            self.entered += 1
            self.release.wait(HOLD_S)
            return ()

    o = Slotted()
    try:
        with pytest.raises(coord.KillReadTimeoutError, match=TIMEOUT):
            coord._TimeLimitedKills(o).kills(1, 2)
        assert coord._reading_out(o)
        with pytest.raises(coord.KillReadTimeoutError, match=OUT):
            coord._TimeLimitedKills(o).kills(3, 4)
        assert o.entered == 1
    finally:
        o.release.set()


def test_x_3_a_run_handed_an_observer_whose_reading_is_out_does_not_ask_it(
    tmp_path: Path, observer: _Observer
) -> None:
    """X-3 (new; B5-recheck 2): a run that is not formal is handed an
    observer whose reading (of an earlier use) is still out. The run does
    not ask the observer at all -- not even after the call returned inside
    the run's ``finish``: both final readings fail with the reason
    (UNCONFIRMED). The late answer of the call is in no reading and in no
    evidence of the run. The next run, after the call returned, asks the
    observer again and does not get the late answer either."""
    _stuck(observer)
    report, finished = _run(
        tmp_path / "while-out", observer, SYNTHETIC_TRUST, in_finish=observer.let_go
    )
    assert finished == [1]
    assert (observer.entered, observer.returned) == (1, 1)  # asked by nobody in this run
    verdict = report.acceptance
    assert verdict.result == e6.UNCONFIRMED
    assert len(verdict.reasons) == 2
    assert "the kills after the last case's window were not read" in verdict.reasons[0]
    assert "the kills until the end of the run's finish were not read" in verdict.reasons[1]
    assert all(TIMEOUT in r and OUT in r for r in verdict.reasons), verdict.reasons
    assert LATE not in _said(report)

    after, _ = _run(tmp_path / "after", observer, SYNTHETIC_TRUST)
    assert observer.entered == 3  # asked again: the two final readings
    assert not any("were not read" in r for r in after.acceptance.reasons), after.acceptance
    assert LATE not in _said(after)


def test_x_4_a_formal_plan_handed_an_observer_whose_reading_is_out_is_blocked(
    tmp_path: Path, observer: _Observer
) -> None:
    """X-4 (new; B5-recheck 2): a formal plan handed such an observer is
    BLOCKED before anything starts (``finish`` is not called, the observer
    is not asked). Control: once the call returned, the same plan with the
    same observer is not blocked."""
    _stuck(observer)
    report, finished = _run(tmp_path / "while-out", observer, REAL)
    assert report.verdict == coord.BLOCKED
    assert report.reasons == (BUSY,)
    assert report.missing_adapters == ()
    assert finished == []
    assert observer.entered == 1

    observer.let_go()
    control, finished = _run(tmp_path / "after", observer, REAL)
    assert control.verdict != coord.BLOCKED
    assert finished == [1]
    assert LATE not in _said(control)


def test_x_5_a_reading_that_passed_its_limit_in_one_run_is_out_for_the_next(
    tmp_path: Path, observer: _Observer
) -> None:
    """X-5 (new; B5-recheck 2, the whole path): the observer's reading
    passes its limit inside a first ``run_e6`` (its final reading before
    ``finish``); a second ``run_e6`` handed the same observer while the call
    is out is refused: BLOCKED when formal."""
    first, _ = _run(tmp_path / "first", observer, SYNTHETIC_TRUST)
    assert (observer.entered, observer.returned) == (1, 0)
    assert first.acceptance.result == e6.UNCONFIRMED
    assert TIMEOUT in first.acceptance.reasons[0]
    second, finished = _run(tmp_path / "second", observer, REAL)
    assert second.verdict == coord.BLOCKED
    assert second.reasons == (BUSY,)
    assert finished == []
    assert observer.entered == 1


def test_x_7_the_cases_of_a_blocked_formal_plan_name_the_busy_observer(
    tmp_path: Path, observer: _Observer
) -> None:
    """X-7 (new): a formal plan of receipt cases handed an observer whose
    reading is out: BLOCKED, and each of its cases is blocked for that
    reason."""
    _stuck(observer)
    c = fk.coordinated_run(tmp_path)
    report = coord.run_e6(
        c.spec,
        c.plan,
        adapters=dataclasses.replace(c.adapters, kill_observer=observer),
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=REAL,
    )
    assert report.verdict == coord.BLOCKED
    assert report.reasons == (BUSY,)
    blocked = [o for o in report.outcomes if o.status == "blocked"]
    assert len(blocked) == len(c.plan)
    assert all(o.reasons == (BUSY,) for o in blocked)
    assert observer.entered == 1


# ---------------------------------------------------------------- G: the attribute lookup


class _LookupHangs:
    """An observer whose ``kills`` ATTRIBUTE does not return when looked
    up (until it is let go; ``HOLD_S`` at the latest)."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.looked_up: list[str] = []
        self.returned = 0

    @property
    def kills(self) -> Any:
        self.looked_up.append(threading.current_thread().name)
        self.release.wait(HOLD_S)
        self.returned += 1
        return lambda since_ns, until_ns: ()


class _LookupRaises:
    def __init__(self) -> None:
        self.failure = RuntimeError("synthetic: the observer has no kills to give")
        self.looked_up: list[str] = []

    @property
    def kills(self) -> Any:
        self.looked_up.append(threading.current_thread().name)
        raise self.failure


def test_g_1_the_attribute_is_looked_up_inside_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """G-1 (new; B5-recheck 3): the observer's ``kills`` attribute is
    looked up on the reading's thread. A lookup that does not return ends
    at the limit like a call that does not return, and the observer is
    remembered as out; a lookup that raises passes its own failure."""
    monkeypatch.setattr(coord, "KILL_READ_LIMIT_S", LIMIT_S)
    hangs = _LookupHangs()
    try:
        with pytest.raises(coord.KillReadTimeoutError, match=TIMEOUT):
            coord._TimeLimitedKills(hangs).kills(1, 2)
        assert hangs.looked_up == ["e6-kill-reading"]
        assert hangs.returned == 0
        assert coord._reading_out(hangs)
    finally:
        hangs.release.set()

    raises = _LookupRaises()
    with pytest.raises(RuntimeError) as caught:
        coord._TimeLimitedKills(raises).kills(1, 2)
    assert caught.value is raises.failure
    assert raises.looked_up == ["e6-kill-reading"]
    assert not coord._reading_out(raises)


def test_g_2_a_lookup_that_does_not_return_ends_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G-2 (new; B5-recheck 3): a run whose observer's ``kills`` lookup
    does not return ends without waiting for it: UNCONFIRMED, naming the
    time limit."""
    monkeypatch.setattr(coord, "KILL_READ_LIMIT_S", LIMIT_S)
    hangs = _LookupHangs()
    try:
        report, finished = _run(tmp_path, hangs, SYNTHETIC_TRUST)
        assert finished == [1]
        assert (len(hangs.looked_up), hangs.returned) == (1, 0)  # the run did not wait
        assert report.acceptance.result == e6.UNCONFIRMED
        assert len(report.acceptance.reasons) == 2
        assert all(TIMEOUT in r for r in report.acceptance.reasons)
    finally:
        hangs.release.set()


def test_g_3_a_lookup_that_raises_is_a_failed_reading(tmp_path: Path) -> None:
    """G-3 (new; B5-recheck 3): a run whose observer's ``kills`` lookup
    raises: each final reading is a failed reading that names the
    observer's own failure (UNCONFIRMED), looked up on the reading's
    thread."""
    raises = _LookupRaises()
    report, finished = _run(tmp_path, raises, SYNTHETIC_TRUST)
    assert finished == [1]
    assert report.acceptance.result == e6.UNCONFIRMED
    assert len(report.acceptance.reasons) == 2
    assert all("no kills to give" in r and TIMEOUT not in r for r in report.acceptance.reasons)
    assert raises.looked_up == ["e6-kill-reading", "e6-kill-reading"]


def test_x_6_the_cases_of_a_run_handed_such_an_observer_are_not_collected(
    tmp_path: Path, observer: _Observer
) -> None:
    """X-6 (new; B5-recheck 2): a run of receipt cases that is not formal
    and was handed an observer whose reading is out: no case's kills can be
    read, so no case is collected and the run FAILS, each case naming the
    reason. The observer is asked by nobody."""
    _stuck(observer)
    c = fk.coordinated_run(tmp_path)
    report = d68._coord(c, adapters=dataclasses.replace(c.adapters, kill_observer=observer))
    assert report.verdict == e6.FAIL
    assert observer.entered == 1
    assert report.evidence.executions == ()
    first = report.outcomes[0]
    assert first.status == "failed"
    assert any(TIMEOUT in r and OUT in r for r in first.reasons), first.reasons
    assert LATE not in _said(report)
