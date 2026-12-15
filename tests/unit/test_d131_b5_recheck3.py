"""D131 (B5-recheck3).

1. A call's thread is registered for its target before it starts (D130).
   When ``thread.start()`` raised (a ``KeyboardInterrupt`` that arrives
   while it waits for the new thread, for example), the registration was
   removed at once, even if the thread had already begun and was asking the
   target: a second call could then overlap it. Now the caller removes it
   only when the thread is known not to have begun (no ``ident``, not
   alive, and the thread did not mark its beginning); a thread judged not
   begun that runs later does not ask the target. Otherwise (begun, or not
   known) the registration stays, and the thread removes it when it ends
   (one that never ends keeps the target BUSY: the safe side). The other
   adapters' calls (``_call_open``) keep a call whose start raised and that
   may be out the same way (as a call past its limit).
2. ``_TimeLimitedCalls``: a listed name the adapter makes on demand
   (``__getattr__``) was looked up on the CALLER's thread, outside the
   limit. Now that first lookup runs inside the limit too, on its own
   thread (as D129 did for the kill observer's attribute): a lookup that
   does not return ends for its caller at the limit
   (``AdapterCallTimeoutError``), one that raises passes its failure
   unchanged, and an absent name stays absent.

- K-1..K-6: an interrupted start (the kill readings and the other calls).
- A-1..A-4: the lookup of a listed name (the wrapper itself).
- R-1..R-2: a lookup that does not return or raises in a case: the run ends
  in a bounded time and does not pass.

Synthetic only: temporary directories and fakes."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import test_d127_kill_run_span as d127  # type: ignore[import-not-found]
import test_d128_kill_read_limit as d128  # type: ignore[import-not-found]

from support import e6_coordinator as coord
from support import e6_evidence as e6

LIMIT_S, HOLD_S = d128.LIMIT_S, d128.HOLD_S
CALL_TIMEOUT = "the adapter's call passed its time limit"
ORIGINAL_START = threading.Thread.start


class _Interrupt:
    """``threading.Thread.start`` of the threads whose name starts with
    ``prefix`` (the first ``times`` of them): it raises
    ``KeyboardInterrupt``, ``before`` starting the thread, ``after`` starting
    it, or with the thread's ``ident`` set and not started (``unknown``: as
    if it may have begun). Every other thread starts as usual."""

    def __init__(self, prefix: str, mode: str, times: int = 1) -> None:
        self.prefix, self.mode, self.times = prefix, mode, times
        self.seen: list[threading.Thread] = []

    def start(self, thread: threading.Thread) -> None:
        if not thread.name.startswith(self.prefix) or len(self.seen) >= self.times:
            ORIGINAL_START(thread)
            return
        self.seen.append(thread)
        if self.mode == "after":
            ORIGINAL_START(thread)
        elif self.mode == "unknown":
            thread._ident = 1  # type: ignore[attr-defined]  # not started; not known
        raise KeyboardInterrupt


def _interrupt(monkeypatch: pytest.MonkeyPatch, prefix: str, mode: str) -> _Interrupt:
    it = _Interrupt(prefix, mode)
    monkeypatch.setattr(threading.Thread, "start", lambda self: it.start(self))
    return it


class _Held:
    """A kill observer (and an adapter with a real ``head``) whose calls
    wait for ``gate`` (``HOLD_S`` at the latest); ``entered`` counts them."""

    def __init__(self) -> None:
        self.gate = threading.Event()
        self.entered = 0

    def kills(self, since_ns: int, until_ns: int) -> tuple[str, ...]:
        self.entered += 1
        self.gate.wait(HOLD_S)
        return ()

    def head(self) -> int:
        self.entered += 1
        self.gate.wait(HOLD_S)
        return 7


@pytest.fixture
def held() -> Iterator[_Held]:
    h = _Held()
    try:
        yield h
    finally:
        h.gate.set()


def _ended(thread: threading.Thread) -> None:
    thread.join(5.0)
    assert not thread.is_alive()


def _until(check: Callable[[], bool]) -> bool:
    for _ in range(500):
        if check():
            return True
        time.sleep(0.01)
    return check()


def _forget_open(target: Any, thread: threading.Thread) -> None:
    """The test's own clean-up of a call that never ran (``unknown``)."""
    with coord._PAST_LIMIT_LOCK:
        out = coord._PAST_LIMIT.get(id(target))
        if out is not None:
            out.discard(thread)
            if not out:
                del coord._PAST_LIMIT[id(target)]


# ---------------------------------------------------------------- K: an interrupted start


def test_k_1_a_reading_not_begun_is_released_and_never_asks(
    monkeypatch: pytest.MonkeyPatch, held: _Held
) -> None:
    """K-1 (new): ``start`` raised before the reading's thread began: the
    registration is removed (the observer is free), and if that thread runs
    later after all, it does not ask the observer."""
    held.gate.set()
    it = _interrupt(monkeypatch, "e6-kill-reading", "before")
    with pytest.raises(KeyboardInterrupt):
        coord._TimeLimitedKills(held).kills(1, 2)
    assert not coord._reading_out(held)
    ORIGINAL_START(it.seen[0])  # the thread begins late
    _ended(it.seen[0])
    assert held.entered == 0
    assert not coord._reading_out(held)


def test_k_2_a_reading_that_began_keeps_the_observer_busy_until_it_ends(
    monkeypatch: pytest.MonkeyPatch, held: _Held
) -> None:
    """K-2 (new): ``start`` raised after the reading's thread began (it is
    asking the observer): the registration stays, a second reading is
    refused at once, and the reading's own thread removes it when it ends."""
    it = _interrupt(monkeypatch, "e6-kill-reading", "after")
    with pytest.raises(KeyboardInterrupt):
        coord._TimeLimitedKills(held).kills(1, 2)
    assert _until(lambda: held.entered == 1)
    assert coord._reading_out(held)
    with pytest.raises(coord.KillReadTimeoutError, match=coord.READING_OUT):
        coord._TimeLimitedKills(held).kills(3, 4)
    assert held.entered == 1
    held.gate.set()
    _ended(it.seen[0])
    assert not coord._reading_out(held)


def test_k_3_a_reading_not_known_to_have_begun_stays_busy(
    monkeypatch: pytest.MonkeyPatch, held: _Held
) -> None:
    """K-3 (new): ``start`` raised and the thread has an ``ident`` (it may
    have begun; not known): the registration stays (BUSY, the safe side)."""
    it = _interrupt(monkeypatch, "e6-kill-reading", "unknown")
    try:
        with pytest.raises(KeyboardInterrupt):
            coord._TimeLimitedKills(held).kills(1, 2)
        assert coord._reading_out(held)
        with pytest.raises(coord.KillReadTimeoutError, match=coord.READING_OUT):
            coord._TimeLimitedKills(held).kills(3, 4)
        assert held.entered == 0
    finally:
        coord._release(held, it.seen[0])
    assert not coord._reading_out(held)


LIMITED_HEAD = frozenset({"head"})


def test_k_4_a_call_not_begun_is_not_kept_and_never_asks(
    monkeypatch: pytest.MonkeyPatch, held: _Held
) -> None:
    """K-4 (new): another adapter's call (``_call_open``) whose ``start``
    raised before its thread began: the adapter is not kept from being
    asked, and the thread, if it runs later, does not ask it."""
    held.gate.set()
    it = _interrupt(monkeypatch, "e6-call-", "before")
    with pytest.raises(KeyboardInterrupt):
        coord._TimeLimitedCalls(held, "admission_prober", LIMITED_HEAD).head()
    assert not coord._past_limit(held)
    ORIGINAL_START(it.seen[0])
    _ended(it.seen[0])
    assert held.entered == 0
    assert not coord._past_limit(held)


def test_k_5_a_call_that_began_keeps_the_adapter_until_it_returns(
    monkeypatch: pytest.MonkeyPatch, held: _Held
) -> None:
    """K-5 (new): another adapter's call whose ``start`` raised after its
    thread began: it is kept like a call past its limit (the next call is
    refused at once) until it returns."""
    it = _interrupt(monkeypatch, "e6-call-", "after")
    w = coord._TimeLimitedCalls(held, "admission_prober", LIMITED_HEAD)
    with pytest.raises(KeyboardInterrupt):
        w.head()
    assert _until(lambda: held.entered == 1)
    assert coord._past_limit(held)
    with pytest.raises(coord.AdapterCallTimeoutError, match=coord.CALL_OUT):
        w.head()
    assert held.entered == 1
    held.gate.set()
    _ended(it.seen[0])
    assert not coord._past_limit(held)
    assert w.head() == 7


def test_k_6_a_call_not_known_to_have_begun_keeps_the_adapter(
    monkeypatch: pytest.MonkeyPatch, held: _Held
) -> None:
    """K-6 (new): another adapter's call whose ``start`` raised with an
    ``ident`` set (not known): the adapter is kept (BUSY, the safe side)."""
    it = _interrupt(monkeypatch, "e6-call-", "unknown")
    try:
        with pytest.raises(KeyboardInterrupt):
            coord._TimeLimitedCalls(held, "admission_prober", LIMITED_HEAD).head()
        assert coord._past_limit(held)
        assert held.entered == 0
    finally:
        _forget_open(held, it.seen[0])
    assert not coord._past_limit(held)


# ---------------------------------------------------------------- A: the lookup of a listed name


class _Lookup:
    """An adapter that makes every listed name on demand (``__getattr__``):
    ``hang`` waits for ``release`` (``HOLD_S`` at the latest), ``fail``
    raises, ``absent`` has none, ``made`` gives a method. ``where`` records
    the thread each lookup ran on."""

    def __init__(self, how: str) -> None:
        self.how = how
        self.release = threading.Event()
        self.where: list[str] = []

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_") or name in ("how", "release", "where"):
            raise AttributeError(name)
        self.where.append(threading.current_thread().name)
        if self.how == "hang":
            self.release.wait(HOLD_S)
            raise RuntimeError("synthetic: returned after the test")
        if self.how == "fail":
            raise RuntimeError("synthetic: the lookup failed")
        if self.how == "absent":
            raise AttributeError(name)
        return lambda *args, **kwargs: f"made {name}"


@pytest.fixture
def short(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coord, "ADAPTER_CALL_LIMIT_S", LIMIT_S)


def test_a_1_a_lookup_that_does_not_return_ends_at_the_limit(short: None) -> None:
    """A-1 (new): the lookup of a listed name the adapter makes on demand
    does not return: it ends for its caller at the limit with
    ``AdapterCallTimeoutError`` naming the adapter, the call and the lookup,
    and the adapter is not asked again until the lookup returns (refused at
    once)."""
    s = _Lookup("hang")
    w = coord._TimeLimitedCalls(s, "admission_prober", frozenset({"head", "window"}))
    try:
        began = time.monotonic()
        named = f"{CALL_TIMEOUT}: admission_prober.head \\(lookup"
        with pytest.raises(coord.AdapterCallTimeoutError, match=named):
            w.head  # noqa: B018 -- the lookup itself is what is limited
        assert time.monotonic() - began < LIMIT_S + 2.0
        assert coord._past_limit(s)
        began = time.monotonic()
        with pytest.raises(coord.AdapterCallTimeoutError, match=coord.CALL_OUT):
            w.window  # noqa: B018
        assert time.monotonic() - began < 1.0
        assert s.where == ["e6-lookup-admission_prober.head"]
    finally:
        s.release.set()
    assert _until(lambda: not coord._past_limit(s))


def test_a_2_a_lookup_that_raises_passes_its_failure_from_its_own_thread(short: None) -> None:
    """A-2 (new): a lookup that raises (not ``AttributeError``): its
    failure passes unchanged, and it ran on its own thread (inside the
    limit), not the caller's."""
    s = _Lookup("fail")
    w = coord._TimeLimitedCalls(s, "fault_adapter", frozenset({"restore"}))
    with pytest.raises(RuntimeError, match="synthetic: the lookup failed"):
        w.restore  # noqa: B018
    assert s.where == ["e6-lookup-fault_adapter.restore"]
    assert not coord._past_limit(s)


def test_a_3_an_absent_name_stays_absent(short: None) -> None:
    """A-3 (held from D130): a listed name the adapter does not have stays
    absent (``getattr(..., None)`` finds nothing); its lookup ran inside the
    limit too."""
    s = _Lookup("absent")
    w = coord._TimeLimitedCalls(s, "trace_source", frozenset({"is_active"}))
    assert getattr(w, "is_active", None) is None
    assert s.where == ["e6-lookup-trace_source.is_active"]


def test_a_4_a_name_made_on_demand_is_called(short: None) -> None:
    """A-4 (held from D130): a listed name made on demand is found and its
    call answers (the call looks it up again on the call's thread)."""
    s = _Lookup("made")
    w = coord._TimeLimitedCalls(s, "unit_inspector", frozenset({"result_of"}))
    assert w.result_of("i") == "made result_of"
    assert s.where == ["e6-lookup-unit_inspector.result_of", "e6-call-unit_inspector.result_of"]


# ---------------------------------------------------------------- R: in a run


def _made_on_demand(
    monkeypatch: pytest.MonkeyPatch, obj: Any, method: str, lookup: Callable[[], Any]
) -> None:
    """``obj``'s class no longer has ``method``; its ``__getattr__`` makes it
    on demand by ``lookup()`` (every other name as before)."""
    cls = type(obj)
    for klass in cls.__mro__[:-1]:
        if method in vars(klass):
            monkeypatch.delattr(klass, method)
    before = getattr(cls, "__getattr__", None)

    def dynamic(self: Any, name: str) -> Any:
        if name == method:
            return lookup()
        if before is None:
            raise AttributeError(name)
        return before(self, name)

    monkeypatch.setattr(cls, "__getattr__", dynamic, raising=False)


CASES = [
    ("FC-08", "admission_prober", "head", f"{CALL_TIMEOUT}: admission_prober.head (lookup"),
    ("FC-08", "admission_prober", "window", f"{CALL_TIMEOUT}: admission_prober.window (lookup"),
    ("FC-01", "fault_adapter", "restore", f"{CALL_TIMEOUT}: fault_adapter.restore (lookup"),
]


@pytest.mark.parametrize(("case", "adapter", "method", "named"), CASES)
def test_r_1_a_lookup_that_does_not_return_in_a_case_ends_the_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    adapter: str,
    method: str,
    named: str,
) -> None:
    """R-1 (new): in a case's collection the adapter makes the method on
    demand and that lookup does not return: the run ends without waiting
    for it (bounded time), the case is not collected for the time limit
    (named), and the run FAILS."""
    release = threading.Event()
    entered: list[int] = []

    def lookup() -> Any:
        entered.append(1)
        release.wait(HOLD_S)
        raise RuntimeError("synthetic: returned after the test")

    def act(run: Any) -> None:
        _made_on_demand(monkeypatch, getattr(run.adapters, adapter), method, lookup)
        monkeypatch.setattr(coord, "ADAPTER_CALL_LIMIT_S", LIMIT_S)

    try:
        began = time.monotonic()
        h = d127._scene(tmp_path, monkeypatch, "d", "drive", at=case, act=act, make=False)
        report = d127._report_of(tmp_path, h, "d")
        assert time.monotonic() - began < HOLD_S - 2.0
    finally:
        release.set()
    assert entered
    said = d128._case_reasons(report, case)
    assert any(named in r for r in said), said
    assert report.verdict == e6.FAIL


@pytest.mark.parametrize(("case", "adapter", "method", "named"), CASES)
def test_r_2_a_lookup_that_raises_in_a_case_fails_the_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    adapter: str,
    method: str,
    named: str,
) -> None:
    """R-2 (new): the lookup raises: the run ends in a bounded time, the
    case is not collected (the failure is named), and the run FAILS (never
    a pass)."""
    entered: list[int] = []

    def lookup() -> Any:
        entered.append(1)
        raise RuntimeError("synthetic: the lookup failed")

    def act(run: Any) -> None:
        _made_on_demand(monkeypatch, getattr(run.adapters, adapter), method, lookup)
        monkeypatch.setattr(coord, "ADAPTER_CALL_LIMIT_S", LIMIT_S)

    began = time.monotonic()
    h = d127._scene(tmp_path, monkeypatch, "d", "drive", at=case, act=act, make=False)
    report = d127._report_of(tmp_path, h, "d")
    assert time.monotonic() - began < HOLD_S - 2.0
    assert entered
    said = d128._case_reasons(report, case)
    assert any("synthetic: the lookup failed" in r for r in said), said
    assert report.verdict == e6.FAIL
