"""D120 (P118 #4, #5, #7, #9 M53): C6 stage 13 and the launcher's confirmation.

P118 found (A ``c15d399``, B ``1c0304a``):

- #5: an asynchronous interruption (``KeyboardInterrupt``) on a line of
  ``Pipeline._use`` or ``_dispose`` outside a ``step`` left no outcome; in
  four of the seven windows the lock and the claim (HELD) were left too.
  Since D120 the whole disposal is one ``try``/``finally`` (``_cut_short``
  leaves CLEANUP_INCOMPLETE and returns the lock), and ``consume`` disposes
  what an interruption left between the use and stage 13.
- #7 (M37): no test held that a refused disposal authority keeps the lock.
- #4 (M43): no test put a FIFO at the journal's names (a blocking ``open``
  would wait for ever).
- #9 (M53): no test gave a unit state of a ``str`` subclass.

The interruptions are injected with ``sys.monitoring`` LINE events (the
D114/D115 pattern). Synthetic sources and launcher only.
"""

from __future__ import annotations

import dis
import importlib
import inspect
import os
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from prototypes.c6_foundation.foundation import ClaimStatus, OwnershipRegistry
from support import e6_c6
from support import e6_launcher as lm

m15 = importlib.import_module("test_d115_c6_minimal")
m22 = importlib.import_module("test_d122_c6_interrupt")

# The D115 fixtures and helpers (pytest finds a fixture by its module-level name).
c6, s = m15.c6, m15.s
JOURNAL, TENANT, Monitor = m15.JOURNAL, m15.TENANT, m15.Monitor
_lock_is_free, _producer, _raise, pipeline = (
    m15._lock_is_free,
    m15._producer,
    m15._raise,
    m15.pipeline,
)


class LineMonitor:
    """``sys.monitoring`` LINE injection at one line number of one code
    object, on its first hit in this thread."""

    def __init__(self, code: Any, line: int, action: Callable[[], None]) -> None:
        self.code, self.line, self.action, self.calls = code, line, action, 0
        self.thread = threading.current_thread()

    def __enter__(self) -> LineMonitor:
        mon = sys.monitoring
        self.tool = next(i for i in range(6) if mon.get_tool(i) is None)
        mon.use_tool_id(self.tool, "d120")

        def on_line(code: Any, line: int) -> Any:
            if (
                code is self.code
                and line == self.line
                and self.calls == 0
                and threading.current_thread() is self.thread
            ):
                self.calls += 1
                self.action()
            return None

        mon.register_callback(self.tool, mon.events.LINE, on_line)
        mon.set_local_events(self.tool, self.code, mon.events.LINE)
        return self

    def __exit__(self, *exc: object) -> None:
        mon = sys.monitoring
        mon.set_local_events(self.tool, self.code, 0)
        mon.register_callback(self.tool, mon.events.LINE, None)
        mon.free_tool_id(self.tool)


def _lines(func: Any) -> list[int]:
    """Every line of ``func`` that starts code (not its nested functions).
    For ``consume``, from the first line inside its ``try``: before it (the
    gate's ``acquire`` and the ``try`` line itself) an interruption leaves
    the gate taken -- a window of Python's own (as in ``with lock:``), outside
    the pipeline's stage 13 (D120 document, INFO)."""
    code = func.__code__
    first = code.co_firstlineno
    lines = sorted({line for _, line in dis.findlinestarts(code) if line and line > first})
    if func is e6_c6.Pipeline.consume:
        source, start = inspect.getsourcelines(func)
        inside = next(start + i for i, text in enumerate(source) if text.strip() == "try:") + 1
        lines = [line for line in lines if line > inside - 1]
    return lines


# ``_cut_short`` exists since D120 (on the tree before it, the sweep covers the
# other three and ``test_p118_5_the_disposal_has_a_cut_short_path`` fails).
SWEPT = {
    name: func
    for name in ("consume", "_use", "_dispose", "_cut_short")
    if (func := getattr(e6_c6.Pipeline, name, None)) is not None
}
CASES = [(name, line) for name, func in SWEPT.items() for line in _lines(func)]


def test_p118_5_the_disposal_has_a_cut_short_path() -> None:
    assert set(SWEPT) == {"consume", "_use", "_dispose", "_cut_short"}


def _consume(p: Any) -> str:
    try:
        o = p.consume(p.verify(), lambda lease: "r")
        return f"returned accepted={o.accepted}"
    except KeyboardInterrupt:
        return "raised KeyboardInterrupt"


# ------------------------------------------------------------------ #5 every line


@pytest.mark.parametrize(("where", "line"), CASES, ids=[f"{n}-L{i}" for n, i in CASES])
def test_p118_5_an_interruption_on_any_line_leaves_an_outcome_and_no_lock(
    c6: ModuleType, s: Any, where: str, line: int, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """A ``KeyboardInterrupt`` on any line of ``consume``, ``_use``,
    ``_dispose`` or ``_cut_short`` (its first run on that line): the
    pipeline always has an outcome, the lock is returned, the interruption
    goes on, and an accepted outcome is only one whose cleanup is
    confirmed. ``consume``'s last lines (its own ``finally``) are outside
    any pipeline: there the outcome already exists.

    D122 (P119 #4): a line the success path does not reach no longer
    passes unchecked: it is interrupted in the first D122 scenario that
    reaches it (``test_d122_c6_interrupt``, the same invariants); a line no
    scenario reaches without an interruption is one reached only after a
    first interruption (``_cut_short``, ``consume``'s and ``_use``'s
    disposal of an interruption: an interruption there is a second one,
    P119 #6's class, recorded in the D122 document), or one D122 names with
    its reason."""
    p = pipeline(c6, s)
    with LineMonitor(SWEPT[where].__code__, line, _raise(KeyboardInterrupt())) as m:
        how = _consume(p)
    o = p.outcome
    if m.calls == 0:  # a line this run does not reach (an error branch)
        assert how == "returned accepted=True"
        code = SWEPT[where].__code__
        name = m22.scenario_reaching(tmp_path_factory, code.co_qualname, line)
        if name is None:
            text = Path(e6_c6.__file__).read_text().splitlines()[line - 1].strip()
            key = (code.co_qualname, line)
            assert (
                key in m22.after_interruption(tmp_path_factory)
                or (code.co_qualname, text) in m22.NOT_REACHED
            ), key
            return
        inj, bad, _ = m22.run(
            tmp_path_factory.mktemp("d122"), name, lambda c, ln, n: c is code and ln == line
        )
        assert inj.where == f"{code.co_qualname}:L{line}"
        assert bad == [], (name, bad)
        return
    if o is None:  # before the evidence was consumed: it can still be abandoned
        assert where == "consume"
        assert how == "raised KeyboardInterrupt"
        assert p.state is c6.State.ISSUED
        assert not _lock_is_free(s.d)  # the issued evidence still holds it
        assert not p.abandon().accepted
        assert _lock_is_free(s.d)
        return
    assert how == "raised KeyboardInterrupt", (how, o)
    assert _lock_is_free(s.d), (how, o)
    if o.accepted:
        assert o.cleanup_confirmed
        assert s.registry.status(p._token, p) is ClaimStatus.RELEASED
    else:
        assert p.state is c6.State.REJECTED
    if s.registry.status(p._token, p) is not ClaimStatus.RELEASED:
        assert not o.cleanup_confirmed
        assert "E6_C6_CLEANUP_INCOMPLETE" in o.reason


@pytest.mark.parametrize(
    ("func", "marker"),
    [
        ("_use", "self._result = result"),
        ("_use", "self._dispose()  # D118"),
        ("_dispose", "budget, copy = self._budget"),
        ("_dispose", "_, held = step("),
        ("_dispose", "self._move(State.CLEANUP_INCOMPLETE if problems"),
        ("_dispose", "self._finish(problems)"),
    ],
)
def test_p118_5_the_windows_p118_found(c6: ModuleType, s: Any, func: str, marker: str) -> None:
    """The six windows of P118 (W-interrupt-*): before D120 no outcome, and
    in four of them the lock and a HELD claim were left."""
    p = pipeline(c6, s)
    with Monitor(getattr(c6.Pipeline, func), marker) as m:
        m.action = _raise(KeyboardInterrupt())
        how = _consume(p)
    assert m.calls == 1
    assert how == "raised KeyboardInterrupt"
    assert p.outcome is not None
    assert not p.outcome.accepted
    assert _lock_is_free(s.d)


def test_p118_5_w_i1_a_closed_launcher_and_an_interruption(c6: ModuleType, s: Any) -> None:
    """P118's W-I1: the launcher closed (D118 I1 path), then an interruption
    between the disposal's steps: an outcome, the lock returned."""
    p = pipeline(c6, s)
    ev = p.verify()
    s.launcher.close()
    with Monitor(c6.Pipeline._dispose, "_, held = step(") as m:
        m.action = _raise(KeyboardInterrupt())
        with pytest.raises(KeyboardInterrupt):
            p.consume(ev, lambda lease: "r")
    assert p.outcome is not None
    assert not p.outcome.accepted
    assert "E6_C6_CLEANUP_INCOMPLETE" in p.outcome.reason
    assert _lock_is_free(s.d)


# ------------------------------------------------------------------ #7 M37


class _RefusingDisposal(OwnershipRegistry):
    exc: BaseException = RuntimeError("begin_disposal refused")

    def begin_disposal(self, token: object, owner: object) -> None:
        raise self.exc


def test_p118_7_a_refused_disposal_authority_keeps_the_lock(c6: ModuleType, s: Any) -> None:
    """C6-A: without the disposal authority the lock is kept (and the claim
    is not released): CLEANUP_INCOMPLETE."""
    s.registry = _RefusingDisposal()
    p = pipeline(c6, s)
    o = p.consume(p.verify(), lambda lease: "r")
    assert not o.accepted
    assert not o.cleanup_confirmed
    assert "the disposal is not authorized" in o.reason
    assert not _lock_is_free(s.d)
    assert s.registry.status(p._token, p) is not ClaimStatus.RELEASED


def test_p118_7_a_cut_short_disposal_without_authority_keeps_the_lock(
    c6: ModuleType, s: Any
) -> None:
    """D120: the authority was refused, then an interruption before the
    outcome; ``_cut_short`` still keeps the lock."""
    s.registry = _RefusingDisposal()
    p = pipeline(c6, s)
    with Monitor(c6.Pipeline._dispose, "self._move(State.CLEANUP_INCOMPLETE if problems") as m:
        m.action = _raise(KeyboardInterrupt())
        assert _consume(p) == "raised KeyboardInterrupt"
    assert p.outcome is not None
    assert not p.outcome.accepted
    assert not _lock_is_free(s.d)


# ------------------------------------------------------------------ #4 M43, #9 M53


def _confirm_in_thread(s: Any, launch: Any, fifos: list[Path]) -> tuple[bool, str]:
    """Run the confirmation in a thread; (finished within 5 s, its result).
    A confirmation still waiting is released by opening the FIFOs for
    writing (so the test ends)."""
    out: dict[str, str] = {}

    def go() -> None:
        try:
            s.launcher.confirm_journal_head(launch, journal=JOURNAL, tenant=TENANT)
            out["r"] = "confirmed"
        except lm.LaunchRefusedError as exc:
            out["r"] = f"refused: {exc}"
        except Exception as exc:  # noqa: BLE001 -- the result of this test
            out["r"] = f"raised {type(exc).__name__}: {exc}"

    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    thread.join(5)
    finished = not thread.is_alive()
    if not finished:
        for fifo in fifos:
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
        thread.join(5)
    return finished, out.get("r", "?")


@pytest.mark.parametrize("name", [JOURNAL, JOURNAL + "-wal", JOURNAL + "-journal"])
def test_p118_4_a_fifo_at_a_journal_name_is_refused_without_waiting(
    c6: ModuleType, s: Any, name: str
) -> None:
    """A FIFO at the journal's name, its WAL's or its hot journal's in P1's
    home: refused at once (never an ``open`` that waits for a writer)."""
    launch = s.again(f"launch-fifo-{len(name)}")
    home = s.launcher._p1_root / launch.launch_id
    home.mkdir(mode=0o700, exist_ok=True)
    if name != JOURNAL:
        (home / JOURNAL).write_bytes(_producer(s.tmp / "src").read_bytes())
    os.mkfifo(home / name)
    finished, result = _confirm_in_thread(s, launch, [home / name])
    assert finished, result
    assert result.startswith("refused"), result


def test_p118_9_m53_a_unit_state_of_a_str_subclass_is_refused(c6: ModuleType, s: Any) -> None:
    """The unit state must be exactly a ``str``: a subclass equal to
    ``inactive`` is refused (never taken for a stopped unit)."""

    class Inactive(str):
        __slots__ = ()

    launch = s.again("launch-strsub")
    home = s.launcher._p1_root / launch.launch_id
    home.mkdir(mode=0o700, exist_ok=True)
    (home / JOURNAL).write_bytes(_producer(s.tmp / "src").read_bytes())
    s.launcher._run_units = lambda launch_id: {"p1": Inactive("inactive"), "p2": "inactive"}
    with pytest.raises(lm.LaunchRefusedError):
        s.launcher.confirm_journal_head(launch, journal=JOURNAL, tenant=TENANT)
    s.launcher._run_units = lambda launch_id: {"p1": "inactive", "p2": "inactive"}
    s.launcher.confirm_journal_head(launch, journal=JOURNAL, tenant=TENANT)  # the control
