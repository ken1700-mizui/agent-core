"""D122 (P119 #2, #3, #4): C6 stage 13 under an interruption at every line event.

P119 found (A ``51b5fa9``, B ``433b323``; its own probe ``test_p119_c6_scan.py``):

- #2: a ``KeyboardInterrupt`` inside the disposal authority (``_authorize``,
  its ``_approve``) or inside ``_unlock`` left the lock taken: the
  interruption was read as a refused authority (the lock is then kept,
  C6-A) or the release was not tried again.
- #3: between ``_finish``'s move to ACCEPTED and its ``Outcome`` the state
  was ACCEPTED while the outcome ``_cut_short`` made said not accepted.
- #4: D120's scan interrupted only the first run of each line of four
  functions on the success path; 42 of its 91 cases never reached their
  line and passed without checking anything, and the functions they call
  (``step``, ``_authorize``, ``_approve``, ``_unlock``, ``_move``,
  ``_finish`` ...) were not scanned.

This module interrupts at every LINE event of every code object of
``tests/support/e6_c6.py`` while ``consume`` runs (a line run twice is two
events), in several scenarios, so the error branches run too. Every index
is reached by construction (the event count comes from the run without an
interruption, and each run checks that its interruption happened). A
coverage test names, for the stage 13 functions and those they call, every
line no scenario reaches, with its reason; the list must be exact.

Invariants after the interruption (a fresh source, launcher and registry
for each run):

- I1 the interruption goes on (``consume`` raises ``KeyboardInterrupt``);
- I2 there is an outcome, or the evidence was not consumed (ISSUED, and
  ``abandon()`` disposes it);
- I3 the lock is free, unless the scenario keeps it by design (the disposal
  authority refused, C6-A; the lock's own release fails): then the outcome
  is not cleanup-confirmed and says CLEANUP_INCOMPLETE;
- I4 an accepted outcome has its cleanup confirmed and the claim RELEASED;
- I5 a claim not RELEASED: the outcome is not cleanup-confirmed and says
  CLEANUP_INCOMPLETE;
- I6 the outcome and the pipeline agree: ``accepted`` exactly when the
  state is ACCEPTED, otherwise REJECTED; the outcome's state is the
  pipeline's;
- I7 the gate is free after ``consume``, except at the two lines D120 left
  as INFO (the gate's ``acquire`` and its ``release`` in ``consume``'s
  ``finally``: Python's own window, as in ``with lock:``).

Synthetic sources and launcher only.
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
from types import SimpleNamespace
from typing import Any

import pytest

from prototypes.c6_foundation.foundation import ClaimStatus, OwnershipRegistry, Resource
from support import e6_c6

m15 = importlib.import_module("test_d115_c6_minimal")

FILE = e6_c6.__file__
P = e6_c6.Pipeline


# ------------------------------------------------------------------ the world


class _Registry(OwnershipRegistry):
    def __init__(self, fail: str | None) -> None:
        super().__init__()
        self.fail = fail

    def begin_disposal(self, token: Any, owner: Any) -> Any:
        if self.fail == "begin_disposal":
            raise RuntimeError("synthetic: begin_disposal refused")
        return super().begin_disposal(token, owner)

    def release(self, token: Any, owner: Any) -> Any:
        if self.fail == "release":
            raise RuntimeError("synthetic: release fails")
        if self.fail == "release-silent":
            return None  # the status stays DISPOSING: not confirmed
        return super().release(token, owner)


class _Lock:
    """The pipeline's lock with a release that fails (``raise``) or does
    nothing (``silent``), or a check that fails (``verify``); otherwise the
    real lock."""

    def __init__(self, real: Any, mode: str) -> None:
        self.real, self.mode = real, mode

    @property
    def released(self) -> bool:
        return bool(self.real.released)

    def release(self) -> None:
        if self.mode == "raise":
            raise OSError("synthetic: the lock's release fails")
        if self.mode != "silent":
            self.real.release()

    def verify_named(self, *args: Any, **kwargs: Any) -> None:
        if self.mode == "verify":
            raise OSError("synthetic: the lock's check fails")
        self.real.verify_named(*args, **kwargs)


def _use_ok(lease: Any) -> str:
    return "r"


def _use_raise(lease: Any) -> str:
    raise RuntimeError("synthetic: the use fails")


def _journal(lease: Any) -> str:
    with lease.journal(m15.JOURNAL):
        return "r"


Prep = Callable[[Any, SimpleNamespace], tuple[Any, Callable[[Any], Any]]]


def _verified(use: Callable[[Any], Any]) -> Prep:
    return lambda p, s: (p.verify(), use)


def _changes(same_size: bool) -> Prep:
    """The use changes the record in place (the same inode): appended (stage
    12's read is refused: another size) or one byte rewritten (its digest)."""

    def prep(p: Any, s: SimpleNamespace) -> tuple[Any, Callable[[Any], Any]]:
        def use(lease: Any) -> str:
            with open(s.d / m15.RECORD, "r+b") as f:
                if same_size:
                    first = f.read(1)
                    f.seek(0)
                    f.write(bytes([first[0] ^ 1]))
                else:
                    f.seek(0, os.SEEK_END)
                    f.write(b"x")
            return "r"

        return p.verify(), use

    return prep


def _lock(mode: str) -> Prep:
    def prep(p: Any, s: SimpleNamespace) -> tuple[Any, Callable[[Any], Any]]:
        ev = p.verify()
        p._lock = _Lock(p._lock, mode)
        if mode == "released-early":  # stage 12 finds it released
            return ev, lambda lease: (p._lock.real.release(), "r")[1]
        return ev, _use_ok

    return prep


def _deadline(then: Callable[[Any], Any]) -> Prep:
    """The use reads the clock past the deadline, then ``then``."""

    def prep(p: Any, s: SimpleNamespace) -> tuple[Any, Callable[[Any], Any]]:
        def use(lease: Any) -> Any:
            s.clock.t = m15.DEADLINE
            return then(lease)

        return p.verify(), use

    return prep


def _closed(p: Any, s: SimpleNamespace) -> tuple[Any, Callable[[Any], Any]]:
    ev = p.verify()
    s.launcher.close()
    return ev, _use_ok


def _busy(p: Any, s: SimpleNamespace) -> tuple[Any, Callable[[Any], Any]]:
    ev = p.verify()
    p._gate.acquire()  # given back by ``run`` after ``consume``
    return ev, _use_ok


def _abandoned(p: Any, s: SimpleNamespace) -> tuple[Any, Callable[[Any], Any]]:
    ev = p.verify()
    p.abandon()
    return ev, _use_ok


def _foreign(p: Any, s: SimpleNamespace) -> tuple[Any, Callable[[Any], Any]]:
    p.verify()
    return object(), _use_ok


def _unverified(p: Any, s: SimpleNamespace) -> tuple[Any, Callable[[Any], Any]]:
    return object(), _use_ok


# reg: the registry's failure; keeps: the lock is kept by design (then the
# outcome must say CLEANUP_INCOMPLETE); over: the pipeline's config.
SCENARIOS: dict[str, dict[str, Any]] = {
    "ok": {},
    "use-raises": {"prep": _verified(_use_raise)},
    "use-journal": {"prep": _verified(_journal)},
    "post-size": {"prep": _changes(same_size=False)},
    "post-digest": {"prep": _changes(same_size=True)},
    "release-fails": {"reg": "release"},
    "release-unconfirmed": {"reg": "release-silent"},
    "authority-refused": {"reg": "begin_disposal", "keeps": True},
    "launcher-closed": {"prep": _closed},
    "lock-release-raises": {"prep": _lock("raise"), "keeps": True},
    "lock-not-released": {"prep": _lock("silent"), "keeps": True},
    "lock-released-early": {"prep": _lock("released-early")},
    "lock-verify-fails": {"prep": _lock("verify")},
    "use-past-deadline": {"prep": _deadline(_journal)},
    "use-over-budget": {"prep": _verified(_journal), "over": {"sqlite": 1}},
    "stage12-past-deadline": {"prep": _deadline(_use_ok)},
    "busy": {"prep": _busy, "gate": True},
    "abandoned": {"prep": _abandoned},
    "foreign-evidence": {"prep": _foreign},
    "unverified": {"prep": _unverified},
}


def _world(tmp: Path, name: str) -> SimpleNamespace:
    sc = SCENARIOS[name]
    launcher, launch, again = m15._launcher(tmp, "main")
    ns = SimpleNamespace(
        tmp=tmp, launcher=launcher, launch=launch, again=again, clock=m15.Ticks(),
        registry=_Registry(sc.get("reg")), fds=[], dirs={}, launches={},
    )  # fmt: skip
    ns.d = m15.build_source(tmp / "src")
    m15.confirm(ns, launch, m15._producer(tmp / "src"))
    ns.launches[ns.d] = launch
    ns.inv = m15.inventory(e6_c6, ns.d)
    return ns


def _pipeline(s: SimpleNamespace, name: str) -> Any:
    over = SCENARIOS[name].get("over", {})
    if "sqlite" in over:  # verify's unit is the last: the lease's journal is refused
        return m15.pipeline(
            e6_c6, s, acquisition=m15.policy(limits={Resource.SQLITE_UNITS: over["sqlite"]})
        )
    return m15.pipeline(e6_c6, s)


def _close(ns: SimpleNamespace) -> None:
    for fd in ns.fds:
        os.close(fd)
    ns.launcher.close()


Hit = Callable[[Any, int, int], bool]


def _at_event(at: int) -> Hit:
    """Interrupt at the ``at``-th line event."""
    return lambda c, ln, n: n == at


def _at_line(code: Any, line: int) -> Hit:
    """Interrupt at the first event of ``line`` in ``code``."""
    return lambda c, ln, n: c is code and ln == line


_EXITS: dict[Any, frozenset[int]] = {}


def _with_exits(code: Any) -> frozenset[int]:
    """The offsets of the LINE events that begin a ``with`` statement's
    normal exit (the line of the ``with`` again, before ``__exit__`` is
    called: ``LOAD_CONST None`` three times and ``CALL 2``). No interruption
    is delivered there: CPython 3.12 checks for one at ``CALL``,
    ``JUMP_BACKWARD`` and ``RESUME`` only, and at ``CALL`` once the call has
    returned -- after ``__exit__``. An exception raised from a LINE callback
    there would leave a lock taken that no real interruption can leave (the
    lease's guard: the scan then waits for ever)."""
    found = _EXITS.get(code)
    if found is not None:
        return found
    ins = list(dis.get_instructions(code))
    lines = [i.positions.lineno if i.positions else None for i in ins]
    exits = set()
    for k, i in enumerate(ins):
        if k and lines[k] == lines[k - 1]:
            continue
        for j, x in enumerate(ins[k:], start=k):
            if lines[j] not in (lines[k], None) or x.opname == "BEFORE_WITH":
                break
            if x.opname == "CALL" and x.arg == 2:
                loads = ins[j - 3 : j]
                if all(y.opname == "LOAD_CONST" and y.argval is None for y in loads):
                    exits.add(i.offset)
                break
    _EXITS[code] = frozenset(exits)
    return _EXITS[code]


_POP_EXCEPTS: dict[Any, frozenset[int]] = {}


def _pop_excepts(code: Any) -> frozenset[int]:
    """D125b-1 4: the offsets of the LINE events whose line begins with
    ``POP_EXCEPT`` (the end of a handler: in ``e6_c6.py`` one place,
    ``_dispose``'s ``step``, ``return False, None``). The exception table
    does not cover that instruction: an exception raised from a LINE
    callback there leaves the frame without ``POP_EXCEPT``, and the
    thread's handled exception is never restored (it stays for the later
    tests, D125 6.3). No interruption is injected there; the scan narrows
    by that one place. That a real signal is not delivered there either
    (``POP_EXCEPT`` checks no eval breaker) is inferred from CPython 3.12,
    not verified."""
    found = _POP_EXCEPTS.get(code)
    if found is not None:
        return found
    starts = {offset for offset, line in dis.findlinestarts(code) if line}
    _POP_EXCEPTS[code] = frozenset(
        i.offset for i in dis.get_instructions(code)
        if i.offset in starts and i.opname == "POP_EXCEPT"
    )  # fmt: skip
    return _POP_EXCEPTS[code]


class Inject:
    """LINE events of every code object of ``e6_c6.py`` in this thread,
    counted; ``hit(code, line, n)`` true raises ``KeyboardInterrupt`` there
    (once). ``seen`` keeps every (qualname, line) the run reached. The
    events that begin a ``with`` statement's normal exit are not counted and
    never interrupted (``_with_exits``; ``exits`` counts them); neither are
    those whose line begins with ``POP_EXCEPT`` (D125b-1 4,
    ``_pop_excepts``; ``pop_excepts`` counts them)."""

    def __init__(self, hit: Callable[[Any, int, int], bool] | None) -> None:
        self.hit, self.n, self.exits, self.pop_excepts = hit, 0, 0, 0
        self.where: str | None = None
        self.seen: set[tuple[str, int]] = set()
        self.thread = threading.current_thread()

    def __enter__(self) -> Inject:
        mon = sys.monitoring
        self.tool = next(i for i in range(6) if mon.get_tool(i) is None)
        mon.use_tool_id(self.tool, "d122")

        def on_line(code: Any, line: int) -> Any:
            if code.co_filename != FILE:
                return mon.DISABLE
            if threading.current_thread() is not self.thread:
                return None
            self.seen.add((code.co_qualname, line))
            lasti = sys._getframe(1).f_lasti
            if lasti in _with_exits(code):
                self.exits += 1
                return None  # not a delivery point (``_with_exits``)
            if lasti in _pop_excepts(code):
                self.pop_excepts += 1
                return None  # not interrupted (``_pop_excepts``, D125b-1 4)
            self.n += 1
            if self.where is None and self.hit is not None and self.hit(code, line, self.n):
                self.where = f"{code.co_qualname}:L{line}"
                raise KeyboardInterrupt
            return None

        mon.register_callback(self.tool, mon.events.LINE, on_line)
        mon.set_events(self.tool, mon.events.LINE)
        return self

    def __exit__(self, *exc: object) -> None:
        mon = sys.monitoring
        mon.set_events(self.tool, 0)
        mon.register_callback(self.tool, mon.events.LINE, None)
        mon.free_tool_id(self.tool)
        mon.restart_events()


GATE_LINES: set[str] | None = None


def _gate_lines() -> set[str]:
    """``consume``'s ``try:`` line (the gate is taken, the ``try`` not yet
    entered) and its ``finally``'s ``release`` line: D120's INFO window."""
    global GATE_LINES
    if GATE_LINES is None:
        source, start = inspect.getsourcelines(P.consume)
        tried = next(start + i for i, t in enumerate(source) if t.strip() == "try:")
        release = next(start + i for i, t in enumerate(source) if "self._gate.release()" in t)
        GATE_LINES = {f"Pipeline.consume:L{tried}", f"Pipeline.consume:L{release}"}
    return GATE_LINES


def run(
    tmp: Path, name: str, hit: Callable[[Any, int, int], bool] | None
) -> tuple[Inject, list[str], str]:
    """One run of ``consume`` in scenario ``name`` with the interruption
    ``hit``; returns the injector, the broken invariants and how it ended."""
    sc = SCENARIOS[name]
    s = _world(tmp, name)
    try:
        p = _pipeline(s, name)
        ev, use = sc.get("prep", _verified(_use_ok))(p, s)
        with Inject(hit) as inj:
            try:
                p.consume(ev, use)
                how = "returned"
            except KeyboardInterrupt:
                how = "KeyboardInterrupt"
            except e6_c6.C6RefusedError as exc:
                how = f"refused {exc.code}"
        if sc.get("gate"):
            p._gate.release()  # the test's own hold (``_busy``)
        bad: list[str] = []
        o = p.outcome
        if how == "returned" and o is not None:
            how = f"returned accepted={o.accepted} {o.reason.split(':')[0]}".rstrip()
        lock_free = m15._lock_is_free(s.d)
        status = s.registry.status(p._token, p) if p._token is not None else None
        gate_free = p._gate.acquire(blocking=False)
        if gate_free or inj.where in _gate_lines():
            p._gate.release()  # D120 INFO: given back here so that abandon() can be checked
        if inj.where is not None and how != "KeyboardInterrupt":
            bad.append(f"I1 {how}")
        if hit is not None and inj.where is None:
            bad.append("the interruption never happened")
        if o is None and p.state is None and not p._consumed:  # nothing was issued
            if not lock_free:
                bad.append("I2 nothing issued but the lock is taken")
        elif o is None:
            if not (p.state is e6_c6.State.ISSUED and not p._consumed):
                bad.append(f"I2 no outcome, state {p.state}, consumed {p._consumed}")
            else:
                if lock_free:
                    bad.append("I2 issued but the lock is free")
                gone = p.abandon()
                kept = not m15._lock_is_free(s.d)
                if gone.accepted or (kept and not (sc.get("keeps") and not gone.cleanup_confirmed)):
                    bad.append(f"I2 abandon() did not dispose it: {gone.reason!r}")
        else:
            incomplete = not o.cleanup_confirmed and "E6_C6_CLEANUP_INCOMPLETE" in o.reason
            if not lock_free and not (sc.get("keeps") and incomplete):
                bad.append(f"I3 lock held, outcome {o.reason!r}")
            if o.accepted and not (o.cleanup_confirmed and status is ClaimStatus.RELEASED):
                bad.append(f"I4 accepted, cleanup_confirmed={o.cleanup_confirmed}, claim {status}")
            if status is not ClaimStatus.RELEASED and not incomplete:
                bad.append(f"I5 claim {status}, cleanup_confirmed={o.cleanup_confirmed}")
            wanted = e6_c6.State.ACCEPTED if o.accepted else e6_c6.State.REJECTED
            if p.state is not wanted or o.state is not p.state:
                bad.append(f"I6 outcome accepted={o.accepted} state {o.state}, pipeline {p.state}")
        if not gate_free and inj.where not in _gate_lines():
            bad.append("I7 gate held")
        return inj, bad, how
    finally:
        _close(s)


# ------------------------------------------------------------------ the scan


def test_d122_every_scenario_ends_as_it_should_without_an_interruption(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """The scenarios themselves: each ends with its own outcome and keeps the
    invariants (the scan's baseline)."""
    ends = {}
    for name in SCENARIOS:
        _, bad, how = run(tmp_path_factory.mktemp(name), name, None)
        assert bad == [], (name, bad)
        ends[name] = how
    assert ends == {
        "ok": "returned accepted=True",
        "use-raises": "returned accepted=False E6_C6_USE",
        "use-journal": "returned accepted=True",
        "post-size": "returned accepted=False E6_C6_POST_DIGEST",
        "post-digest": "returned accepted=False E6_C6_POST_DIGEST",
        "release-fails": "returned accepted=False E6_C6_CLEANUP_INCOMPLETE",
        "release-unconfirmed": "returned accepted=False E6_C6_CLEANUP_INCOMPLETE",
        "authority-refused": "returned accepted=False E6_C6_CLEANUP_INCOMPLETE",
        "launcher-closed": "refused E6_C6_EVIDENCE",
        "lock-release-raises": "returned accepted=False E6_C6_CLEANUP_INCOMPLETE",
        "lock-not-released": "returned accepted=False E6_C6_CLEANUP_INCOMPLETE",
        "lock-released-early": "returned accepted=False E6_C6_POST_DIGEST",
        "lock-verify-fails": "returned accepted=False E6_C6_POST_DIGEST",
        "use-past-deadline": "returned accepted=False E6_C6_USE",
        "use-over-budget": "returned accepted=False E6_C6_USE",
        "stage12-past-deadline": "returned accepted=False E6_C6_DEADLINE",
        "busy": "refused E6_C6_BUSY",
        "abandoned": "refused E6_C6_CONSUMED",
        "foreign-evidence": "refused E6_C6_EVIDENCE",
        "unverified": "refused E6_C6_NOT_ISSUED",
    }


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_d122_p119_2_3_4_an_interruption_at_every_line_event(
    tmp_path_factory: pytest.TempPathFactory, name: str
) -> None:
    """P119 #2, #3, #4: a ``KeyboardInterrupt`` at each LINE event of
    ``e6_c6.py`` (event 1 .. n of the run without one) keeps I1-I7."""
    base, bad0, how0 = run(tmp_path_factory.mktemp("base"), name, None)
    assert bad0 == []
    # the scan has something to scan: a refusal before the gate has a few
    # events only (6 to 131 here); a consumption more than 50
    assert base.n >= (5 if how0.startswith("refused") else 50)
    fails = []
    for at in range(1, base.n + 1):
        inj, bad, _ = run(tmp_path_factory.mktemp(f"i{at}"), name, _at_event(at))
        if bad:
            fails.append(f"#{at} {inj.where}: {'; '.join(bad)}")
    assert fails == [], f"{name}: {len(fails)} of {base.n}\n" + "\n".join(fails)


def _module_codes() -> list[Any]:
    out, todo = [], [compile(Path(FILE).read_text(), FILE, "exec")]
    while todo:
        code = todo.pop()
        out.append(code)
        todo.extend(c for c in code.co_consts if hasattr(c, "co_code"))
    return out


def test_d125b_the_scan_skips_exactly_one_pop_except_line() -> None:
    """D125b-1 4 (new): the LINE events the scan does not interrupt because
    their line begins with ``POP_EXCEPT`` are exactly one place of
    ``e6_c6.py``: ``_dispose``'s ``step``, ``return False, None`` (the
    scan's range narrows by that one place)."""
    text = Path(FILE).read_text().splitlines()
    places = []
    for code in _module_codes():
        lines = dict(dis.findlinestarts(code))
        for offset in _pop_excepts(code):
            places.append((code.co_qualname, text[lines[offset] - 1].strip()))
    assert places == [("Pipeline._dispose.<locals>.step", "return False, None")]


def test_d125b_the_scan_leaves_no_handled_exception(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """D125b-1 4 (new): the scan of the scenario that reaches the
    ``POP_EXCEPT`` line (``release-fails``) leaves no handled exception in
    the thread after any of its runs (D125 6.3: before, the run at that line
    left ``RuntimeError('synthetic: release fails')``); the line is reached
    and counted, never interrupted."""
    base, bad0, _ = run(tmp_path_factory.mktemp("base"), "release-fails", None)
    assert bad0 == []
    left = []
    for at in range(1, base.n + 1):
        inj, bad, _ = run(tmp_path_factory.mktemp(f"i{at}"), "release-fails", _at_event(at))
        assert bad == [], (at, inj.where, bad)
        if sys.exception() is not None:
            left.append(f"#{at} {inj.where}: {sys.exception()!r}")
    assert (left, base.pop_excepts >= 1) == ([], True)


# ------------------------------------------------------------------ coverage

# The stage 13 functions and the pipeline's functions they call.
COVERED = (
    P.consume, P._use, P._stage12, P._fail, P._move, P._approve, P._dispose,
    P._end_lease, P._unlock, P._claim_held, P._cut_short, P._authorize,
    P._release_claim, P._finish,
)  # fmt: skip

# A line of those functions that no scenario reaches, by (qualname, its
# stripped text): why it is not reached. The list must be exact.
_NO_ISSUE = "consume needs ISSUED, and only verify issues"
NOT_REACHED: dict[tuple[str, str], str] = {
    ("Pipeline._approve", 'raise C6RefusedError("E6_C6_BUDGET", "no accounting was set up")'):
        f"{_NO_ISSUE}: its stage 2 sets the budget up before anything is issued",
    ("Pipeline._claim_held", "return False"):
        f"{_NO_ISSUE}: its stage 3 commits the claim (a token) before anything is issued",
    ("Pipeline._claim_held", 'self._trace.append("claim_status")'):
        f"{_NO_ISSUE}: an unnoted commit (recovered by status) fails verify (D115)",
    ("Pipeline._claim_held", "status = self._config.registry.status(token, self)"):
        f"{_NO_ISSUE}: an unnoted commit (recovered by status) fails verify (D115)",
    ("Pipeline._claim_held",
     "self._claim_committed = status in (ClaimStatus.HELD, ClaimStatus.DISPOSING)"):
        f"{_NO_ISSUE}: an unnoted commit (recovered by status) fails verify (D115)",
    ("Pipeline._claim_held", "return self._claim_committed"):
        f"{_NO_ISSUE}: an unnoted commit (recovered by status) fails verify (D115)",
    ("Pipeline._move",
     'raise C6RefusedError("E6_C6_STATE", f"{self._state} -> {target} is not in the table")'):
        "a guard: every move on the consume paths is in TRANSITIONS",
    ("Pipeline._move",
     'raise C6RefusedError("E6_C6_STATE", "ACCEPTED needs a successful stage 12")'):
        "a guard: _finish asks ACCEPTED only under the same conditions",
}  # fmt: skip


def _code_objects(func: Any) -> list[Any]:
    out, todo = [], [func.__code__]
    while todo:
        code = todo.pop()
        out.append(code)
        todo.extend(c for c in code.co_consts if hasattr(c, "co_code"))
    return out


def _all_lines() -> dict[tuple[str, int], str]:
    lines: dict[tuple[str, int], str] = {}
    text = Path(FILE).read_text().splitlines()
    for func in COVERED:
        for code in _code_objects(func):
            first = code.co_firstlineno
            for _, line in dis.findlinestarts(code):
                if line and (line > first or code.co_name == "<lambda>"):
                    lines[(code.co_qualname, line)] = text[line - 1].strip()
    return lines


_BASE: dict[str, set[tuple[str, int]]] = {}
_REACHED: list[set[tuple[str, int]]] = []


def reached(tmp_path_factory: pytest.TempPathFactory) -> set[tuple[str, int]]:
    """Every (qualname, line) some scenario reaches: without an interruption,
    and with one at the first event of each line of ``consume``, ``_use``,
    ``_stage12``, ``_dispose`` and its ``step``, and of the two disposal
    steps whose interruption D122 handles, ``_authorize`` and ``_unlock`` (so
    the paths an interruption opens -- ``step``'s interruption, ``_cut_short``
    and its branches, D122's ``authority = None`` and second release --
    count). Computed once."""
    if _REACHED:
        return _REACHED[0]
    seen: set[tuple[str, int]] = set()
    for name in SCENARIOS:
        base, _, _ = run(tmp_path_factory.mktemp(name), name, None)
        seen |= base.seen
    codes = [P.consume.__code__, P._use.__code__, P._stage12.__code__,
             *_code_objects(P._dispose), P._authorize.__code__, P._unlock.__code__]  # fmt: skip
    for name in ("ok", "lock-release-raises", "lock-not-released", "authority-refused"):
        for code in codes:
            for line in sorted({ln for _, ln in dis.findlinestarts(code) if ln}):
                if line <= code.co_firstlineno and code.co_name != "<lambda>":
                    continue
                inj, _, _ = run(
                    tmp_path_factory.mktemp("cut"), name,
                    _at_line(code, line),
                )  # fmt: skip
                seen |= inj.seen
    _REACHED.append(seen)
    return seen


def after_interruption(tmp_path_factory: pytest.TempPathFactory) -> set[tuple[str, int]]:
    """The lines reached only after a first interruption: an interruption
    there is a second one (P119 #6's class, recorded in the D122 document)."""
    scenario_reaching(tmp_path_factory, "", 0)  # no such line: runs (and keeps) every scenario
    base = set().union(*_BASE.values())
    return reached(tmp_path_factory) - base


def scenario_reaching(
    tmp_path_factory: pytest.TempPathFactory, qualname: str, line: int
) -> str | None:
    """The first scenario whose run without an interruption reaches the line
    (for D120's sweep, P119 #4)."""
    for name in SCENARIOS:
        if name not in _BASE:
            _BASE[name] = run(tmp_path_factory.mktemp(name), name, None)[0].seen
        if (qualname, line) in _BASE[name]:
            return name
    return None


def test_d122_p119_4_every_stage13_line_is_reached_or_named(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """P119 #4: the scan cannot pass without reaching a line. Every line of
    the stage 13 functions and their callees is reached by some scenario, or
    named in ``NOT_REACHED`` with its reason (and no stale name)."""
    lines = _all_lines()
    seen = reached(tmp_path_factory)
    missing = {key: text for key, text in lines.items() if key not in seen}
    named = {(q, t) for (q, _), t in missing.items()}
    assert named == set(NOT_REACHED), sorted(missing.items())
