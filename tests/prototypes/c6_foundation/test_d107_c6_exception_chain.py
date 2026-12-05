"""D107 (P106-01, P106-02): the owner propagates an operation's exception
with exactly the chain it was raised with, whatever the caller is handling.

The reference is frozen D101, where the operation ran in the caller's own
call stack: the caller received the operation's own exception object and
nothing in between touched it. D105 carries a StopIteration out of the
invocation generator (PEP 479); P106-01 found that the explicit re-raise
replaced its ``__context__`` with the exception the caller was handling.
These tests compare every propagated exception with the same exception
raised directly in the same caller state (the transparency oracle) and
check its identity, type, args, ``__cause__``, ``__context__`` and
``__suppress_context__`` explicitly.
"""

from __future__ import annotations

import linecache
import traceback
from collections.abc import Callable
from typing import Any

import pytest

from prototypes.c6_foundation.foundation import OwnershipRegistry, SyntheticOwner
from prototypes.c6_foundation.test_d99_c6_interruption import (
    FailingClock,
    Source,
    _budget,
    _owner,
)


class SubStop(StopIteration):
    pass


class Case:
    """One error kind, raised fresh for each run, with its objects named."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.inner: BaseException | None = None
        self.cause: BaseException | None = None
        self.err = self._make()
        self.args = self.err.args

    def _make(self) -> BaseException:
        kind = self.kind
        if kind in (
            "stop-ctx",
            "substop-ctx",
            "rt-cause-stop-ctx",
            "rt-ctx",
            "stop-from",
            "stop-from-none",
        ):
            self.inner = ValueError("inner")
        if kind in ("stop-ctx", "stop-from", "stop-from-none", "stop"):
            return StopIteration("s")
        if kind == "substop-ctx":
            return SubStop("s")
        if kind == "rt-cause-stop-ctx":
            err = RuntimeError("genuine")
            self.cause = StopIteration("cause")
            err.__cause__ = self.cause  # a genuine RuntimeError caused by a StopIteration
            return err
        if kind in ("rt-ctx", "rt"):
            return RuntimeError("r")
        assert kind == "kbi"
        return KeyboardInterrupt()

    def raise_it(self) -> None:
        if self.inner is None:
            raise self.err
        try:
            raise self.inner
        except ValueError as inner:
            if self.kind == "stop-from":
                raise self.err from inner
            if self.kind == "stop-from-none":
                raise self.err from None
            raise self.err  # noqa: B904 -- the implicit __context__ (inner) is the case under test

    # expectations (frozen D101)
    def expected_cause(self) -> BaseException | None:
        if self.kind == "stop-from":
            return self.inner
        return self.cause

    def expected_context(self, sentinel: BaseException | None) -> BaseException | None:
        return self.inner if self.inner is not None else sentinel

    def expected_suppress(self) -> bool:
        return self.kind in ("stop-from", "stop-from-none", "rt-cause-stop-ctx")


KINDS = (
    "stop-ctx",
    "substop-ctx",
    "stop-from",
    "stop-from-none",
    "rt-cause-stop-ctx",
    "rt-ctx",
    "stop",
    "rt",
    "kbi",
)
BOUNDARIES = ("read_chunk", "assembler", "on_tick", "clock@submit", "clock@rescan")


def _armed_owner(
    boundary: str, raiser: Callable[[], None]
) -> tuple[SyntheticOwner, Callable[[], object]]:
    clock = FailingClock(RuntimeError("unused"))
    src = Source("x")
    kw: dict[str, Any] = {}
    if boundary == "read_chunk":

        def read_chunk(offset: int, length: int) -> bytes:
            raiser()
            raise AssertionError("the raiser returned")

        src.read_chunk = read_chunk  # type: ignore[method-assign]
    elif boundary == "assembler":
        kw["assembler"] = lambda parts: raiser()
    elif boundary == "on_tick":
        kw["on_tick"] = raiser
    else:

        def now() -> int:
            if clock.armed:
                raiser()
            return 0

        clock.now = now  # type: ignore[method-assign]
    owner = _owner(src, budget=_budget(clock=clock), registry=OwnershipRegistry(), **kw)
    if boundary.startswith("clock@"):
        owner.acquire()
        clock.armed = True
    call: Callable[[], object] = {
        "read_chunk": owner.acquire,
        "assembler": owner.acquire,
        "on_tick": owner.acquire,
        "clock@submit": lambda: owner.submit_for_verification(1, 1),
        "clock@rescan": lambda: owner.rescan("rescan"),
    }[boundary]
    return owner, call


def _capture(call: Callable[[], object], sentinel: BaseException | None) -> BaseException | None:
    """Run ``call`` with the caller either handling ``sentinel`` or not."""
    if sentinel is None:
        try:
            call()
        except BaseException as exc:  # noqa: BLE001 -- captured for comparison
            return exc
        return None
    try:
        raise sentinel
    except LookupError:
        try:
            call()
        except BaseException as exc:  # noqa: BLE001 -- captured for comparison
            return exc
    return None


def _shape(exc: BaseException | None, names: dict[int, str], depth: int = 0) -> object:
    """The chain as a comparable structure; known objects by name."""
    if exc is None:
        return None
    name = names.get(id(exc), f"other {type(exc).__name__}")
    if depth >= 4:
        return name
    return (
        name,
        type(exc).__name__,
        exc.args,
        _shape(exc.__cause__, names, depth + 1),
        _shape(exc.__context__, names, depth + 1),
        exc.__suppress_context__,
    )


def _names(case: Case, sentinel: BaseException | None) -> dict[int, str]:
    named = {"err": case.err, "inner": case.inner, "cause": case.cause, "sentinel": sentinel}
    return {id(o): n for n, o in named.items() if o is not None}


@pytest.mark.parametrize("handling", [False, True], ids=["plain", "handling"])
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("boundary", BOUNDARIES)
def test_the_propagated_chain_is_the_frozen_d101_chain(
    boundary: str, kind: str, handling: bool
) -> None:
    """P106-01/P106-02: identity, type, args, cause, context and suppression
    are exactly those of the raise, whatever the caller is handling."""
    case = Case(kind)
    sentinel: BaseException | None = LookupError("sentinel") if handling else None
    owner, call = _armed_owner(boundary, case.raise_it)

    got = _capture(call, sentinel)

    assert got is case.err
    assert type(got) is type(case.err)
    assert got.args is case.args
    assert got.__cause__ is case.expected_cause()
    assert got.__context__ is case.expected_context(sentinel)
    assert got.__suppress_context__ is case.expected_suppress()
    if case.inner is not None:
        assert case.inner.__cause__ is None
        assert case.inner.__context__ is sentinel
    if case.cause is not None:
        assert case.cause.__context__ is None
        assert case.cause.__cause__ is None
    if sentinel is not None:  # the caller's own exception is left as it was
        assert sentinel.__context__ is None
        assert sentinel.__cause__ is None
    assert not owner._gate_active()


@pytest.mark.parametrize("handling", [False, True], ids=["plain", "handling"])
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("boundary", BOUNDARIES)
def test_the_owner_is_transparent_to_the_chain(boundary: str, kind: str, handling: bool) -> None:
    """The transparency oracle: the chain received through the owner is the
    chain received when the same exception is raised directly in the same
    caller state (frozen D101 behaved so: nothing in between touched it)."""
    direct_case = Case(kind)
    direct_sentinel: BaseException | None = LookupError("sentinel") if handling else None
    direct = _capture(direct_case.raise_it, direct_sentinel)

    case = Case(kind)
    sentinel: BaseException | None = LookupError("sentinel") if handling else None
    _, call = _armed_owner(boundary, case.raise_it)
    got = _capture(call, sentinel)

    assert _shape(got, _names(case, sentinel)) == _shape(
        direct, _names(direct_case, direct_sentinel)
    )


def _owner_entry(exc: BaseException) -> tuple[str, str]:
    """The traceback entry of the owner's ``_exclusive`` frame: the source
    line where the exception left it, and the next frame's function."""
    entries = list(traceback.walk_tb(exc.__traceback__))
    names = [frame.f_code.co_name for frame, _ in entries]
    i = names.index("_exclusive")
    frame, lineno = entries[i]
    return linecache.getline(frame.f_code.co_filename, lineno).strip(), names[i + 1]


@pytest.mark.parametrize("handling", [False, True], ids=["plain", "handling"])
@pytest.mark.parametrize("kind", ["rt", "rt-ctx", "rt-cause-stop-ctx", "kbi"])
def test_only_a_stopiteration_is_carried_out_of_the_invocation(kind: str, handling: bool) -> None:
    """P106-02 (M5x): only a StopIteration is carried and re-thrown by the
    owner (PEP 479 would replace it inside the invocation). Any other
    exception leaves the running invocation itself: in the traceback the
    caller receives, the owner's entry is the line that runs the invocation
    and the next frame is the invocation. This pins the propagation path,
    not only the chain (the chain is the same either way once the re-throw
    is transparent)."""
    case = Case(kind)
    _, call = _armed_owner("read_chunk", case.raise_it)
    got = _capture(call, LookupError("sentinel") if handling else None)
    assert got is case.err
    line, below = _owner_entry(got)
    assert line.startswith("for _ in invocation"), line
    assert below == "_invocation"


@pytest.mark.parametrize("kind", ["stop", "stop-ctx", "substop-ctx", "stop-from"])
def test_a_stopiteration_is_rethrown_by_the_owner_after_the_invocation(kind: str) -> None:
    """The counterpart: a StopIteration is the one exception the owner
    carries; it is thrown into the finished invocation (D107, P106-01)."""
    case = Case(kind)
    owner, call = _armed_owner("read_chunk", case.raise_it)
    got = _capture(call, LookupError("sentinel"))
    assert got is case.err
    line, below = _owner_entry(got)
    assert line.startswith("invocation.throw("), line
    assert below == "_invocation"
    assert not owner._gate_active()
