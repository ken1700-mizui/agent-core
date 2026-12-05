"""D105: the original exception crosses the owner invocation boundary (D104-01).

D104-01: since D103 every owner operation runs inside an invocation
generator, so a ``StopIteration`` raised by the operation (a source, an
assembler, a tick or a clock) reached the caller as ``RuntimeError``
(PEP 479) instead of the original exception the D97 and D101 contracts
promise ("record the failure, keep the token, re-raise the original
exception unchanged").

The tests compare every supported operation boundary with the frozen D101
behaviour (exception identity and type, the recorded failure, the claim,
recovery and the source disposal count), check that a genuine
``RuntimeError`` caused by a ``StopIteration`` is never unwrapped, that the
gate still excludes running calls and never outlives an ended one, and
interrupt the failing call at every gate instruction (the new exception
transfer included) under the supported single-interruption model.
Developer-authored regression tests, not independent acceptance.
"""

from __future__ import annotations

import gc
import threading
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from prototypes.c6_foundation.foundation import (
    ClaimStatus,
    InvalidTransition,
    OwnershipRegistry,
    OwnerState,
    SourceDisposal,
    SyntheticOwner,
)
from prototypes.c6_foundation.test_d99_c6_interruption import (
    FailingClock,
    Source,
    _budget,
    _owner,
)
from prototypes.c6_foundation.test_d101_c6_owner_lifecycle import World, _run, _world
from prototypes.c6_foundation.test_d103_c6_exclusive_gate import (
    TAILS,
    Watch,
    _before,
    _clean,
    _gate_instructions,
    _interrupt_call,
    _lines,
    _recover,
)


class SourceExhausted(StopIteration):
    """A StopIteration subclass raised by a source."""


def _genuine() -> RuntimeError:
    """A RuntimeError of the operation's own whose cause is a StopIteration:
    it must reach the caller as itself, never unwrapped."""
    error = RuntimeError("genuine")
    error.__cause__ = StopIteration("inner")
    return error


ERRORS: dict[str, Callable[[], BaseException]] = {
    "stop": lambda: StopIteration("source"),
    "stop-subclass": lambda: SourceExhausted("source"),
    "runtime-caused-by-stop": _genuine,
    "runtime": lambda: RuntimeError("ordinary"),
    "interrupt": KeyboardInterrupt,
}
BOUNDARIES = (
    "acquire:read_chunk",
    "acquire:assembler",
    "acquire:on_tick",
    "submit:clock",
    "rescan:clock",
    "dispose:source.dispose",
)


@dataclass
class Case:
    owner: SyntheticOwner
    source: Source
    registry: OwnershipRegistry
    clock: FailingClock
    call: Callable[[], None]


def _case(boundary: str, error: BaseException) -> Case:
    registry, clock, source = OwnershipRegistry(), FailingClock(error), Source("x")
    extra: dict[str, Any] = {}

    def fail(*_: object) -> Any:
        raise error

    if boundary == "acquire:read_chunk":
        source.read_chunk = fail  # type: ignore[method-assign,assignment]
    elif boundary == "acquire:assembler":
        extra["assembler"] = fail
    elif boundary == "acquire:on_tick":
        extra["on_tick"] = fail
    elif boundary == "dispose:source.dispose":

        def dispose() -> object:
            source.disposals += 1
            raise error

        source.dispose = dispose  # type: ignore[method-assign]
    owner = _owner(source, budget=_budget(clock=clock), registry=registry, **extra)
    operation = boundary.split(":")[0]
    calls: dict[str, Callable[[], None]] = {
        "acquire": owner.acquire,
        "submit": lambda: owner.submit_for_verification(1, 1),
        "rescan": lambda: owner.rescan("rescan"),
        "dispose": owner.dispose,
    }
    if operation != "acquire":
        owner.acquire()
    if boundary.endswith(":clock"):
        clock.armed = True
    return Case(owner, source, registry, clock, calls[operation])


# =====================================================================
# D104-01: the original reproduction
# =====================================================================


def test_d104_01_the_original_stop_iteration_reaches_the_caller() -> None:
    e = StopIteration("source")

    class Raising(Source):
        def read_chunk(self, offset: int, length: int) -> bytes:
            raise e

    source, registry = Raising("x"), OwnershipRegistry()
    owner = _owner(source, registry=registry)
    with pytest.raises(StopIteration) as caught:
        owner.acquire()
    assert caught.value is e  # the same instance, not a RuntimeError wrapping it
    assert type(caught.value) is StopIteration
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None  # not chained to a wrapper
    done = owner.completion()
    assert done.state is OwnerState.FAILED
    assert done.claim is ClaimStatus.HELD  # the original claim stays recoverable
    assert registry.held() == ("x",)
    assert owner.failures == ("during acquisition: StopIteration('source')",)
    token = owner._life.claim
    assert not owner._gate_active()
    owner.dispose()
    done = owner.completion()
    assert done.state is OwnerState.DISPOSED
    assert done.claim is ClaimStatus.RELEASED
    assert owner._life.claim is token  # recovered with the original token
    assert source.disposals == 1
    assert registry.held() == ()
    with pytest.raises(InvalidTransition, match="disposal already completed"):
        owner.dispose()
    assert source.disposals == 1


# =====================================================================
# Compatibility matrix: every boundary x every exception kind
# =====================================================================


@pytest.mark.parametrize("kind", list(ERRORS))
@pytest.mark.parametrize("boundary", BOUNDARIES)
def test_every_boundary_propagates_the_original_exception(boundary: str, kind: str) -> None:
    """The D101 behaviour (measured on frozen D101 for all 30 cells): the
    original instance reaches the caller, the failure is recorded, the claim
    is kept and recovery disposes the source exactly once. A failing source
    disposal is recorded (CLEANUP_INCOMPLETE, unconfirmed, never retried)
    and only an interruption propagates from it."""
    error = ERRORS[kind]()
    cause = error.__cause__
    case = _case(boundary, error)
    outcome = _run(case.call)
    case.clock.armed = False
    disposal = boundary == "dispose:source.dispose"
    if disposal and not isinstance(error, KeyboardInterrupt):
        assert outcome is None  # recorded, not raised (unchanged)
    else:
        assert outcome is error  # identity, so type and arguments too
        assert type(outcome) is type(error)
        assert outcome.__cause__ is cause  # nothing re-wrapped or unwrapped
        assert outcome.__context__ is None  # not chained to a wrapper
    assert not case.owner._gate_active()
    done = case.owner.completion()
    if disposal:
        assert done.state is OwnerState.CLEANUP_INCOMPLETE
        assert done.source_disposal is SourceDisposal.UNCONFIRMED
        assert done.claim is ClaimStatus.DISPOSING
        # an unconfirmed disposal is never retried (captured, so that a
        # retried interrupting disposal fails this test, not the session)
        refused = _run(case.owner.dispose)
        assert isinstance(refused, InvalidTransition)
        assert "attempted" in str(refused)
        assert case.source.disposals == 1
        return
    assert done.state is OwnerState.FAILED
    assert done.claim is ClaimStatus.HELD
    assert case.registry.held() == ("x",)
    assert repr(error) in " ".join(case.owner.failures)
    token = case.owner._life.claim
    assert _run(case.owner.dispose) is None  # recovery after the failed invocation
    done = case.owner.completion()
    assert done.state is OwnerState.DISPOSED
    assert done.claim is ClaimStatus.RELEASED
    assert case.owner._life.claim is token
    assert case.source.disposals == 1
    assert case.registry.held() == ()


def test_the_context_of_the_original_exception_is_left_as_raised() -> None:
    """Raised while the caller handles another exception, the original
    carries that exception as its context (as on frozen D101), nothing else."""
    error = StopIteration("source")
    case = _case("acquire:read_chunk", error)
    handled = ValueError("handled by the caller")
    outcome: BaseException | None = None
    try:
        raise handled
    except ValueError:
        outcome = _run(case.call)
    assert outcome is error
    assert outcome.__context__ is handled
    assert outcome.__cause__ is None


class GenuineError(RuntimeError):
    """A weak-referenceable RuntimeError of the operation's own."""


class Interrupted(KeyboardInterrupt):
    """A weak-referenceable interruption."""


def _genuine_weak() -> BaseException:
    error = GenuineError("genuine")
    error.__cause__ = StopIteration("inner")
    return error


@pytest.mark.parametrize(
    "make",
    [lambda: SourceExhausted("source"), _genuine_weak, Interrupted],
    ids=["stop-subclass", "runtime-caused-by-stop", "interrupt"],
)
def test_the_original_exception_is_not_kept_alive_by_a_reference_cycle(
    make: Callable[[], BaseException],
) -> None:
    """Carrying the exception out of the invocation adds no reference cycle:
    once the caller drops it, reference counting frees it (as on frozen
    D101), without waiting for the cyclic garbage collector."""

    class Raising(Source):
        def read_chunk(self, offset: int, length: int) -> bytes:
            raise make()

    owner = _owner(Raising("x"))
    gc.collect()
    gc.disable()
    try:
        ref = None
        try:
            owner.acquire()
        except BaseException as caught:  # noqa: BLE001 -- observed, then dropped
            ref = weakref.ref(caught)
        assert ref is not None
        assert ref() is None
    finally:
        gc.enable()
    owner.dispose()
    assert owner.completion().state is OwnerState.DISPOSED


def test_a_genuine_runtime_error_is_never_unwrapped() -> None:
    error = _genuine()
    inner = error.__cause__
    case = _case("acquire:read_chunk", error)
    outcome = _run(case.call)
    assert outcome is error
    assert isinstance(outcome, RuntimeError)
    assert outcome.__cause__ is inner  # not replaced by its cause


def test_a_stop_iteration_subclass_keeps_its_class_and_instance() -> None:
    error = SourceExhausted("source", 7)
    case = _case("acquire:assembler", error)
    outcome = _run(case.call)
    assert outcome is error
    assert type(outcome) is SourceExhausted
    assert outcome.args == ("source", 7)


# =====================================================================
# Normal completion, no stale exception, exclusion
# =====================================================================


def test_a_clean_lifecycle_completes_normally() -> None:
    source, registry = Source("x"), OwnershipRegistry()
    owner = _owner(source, registry=registry)
    assert owner.acquire() is None  # type: ignore[func-returns-value]
    assert owner.submit_for_verification(1, 1) is None  # type: ignore[func-returns-value]
    assert owner.pass_verification() is None  # type: ignore[func-returns-value]
    assert owner.dispose() is None  # type: ignore[func-returns-value]
    assert owner.completion().eligible_for_success
    assert not owner._gate_active()
    assert source.disposals == 1


def test_a_propagated_exception_is_never_raised_again() -> None:
    """The original exception belongs to its call only: the next call of
    the same owner (and another owner) starts clean."""
    error = StopIteration("source")
    case = _case("acquire:read_chunk", error)
    assert _run(case.call) is error
    other = _owner(Source("y"))
    assert other.acquire() is None  # type: ignore[func-returns-value]
    assert case.owner.dispose() is None  # type: ignore[func-returns-value]
    with pytest.raises(InvalidTransition, match="disposal already completed"):
        case.owner.dispose()
    assert case.source.disposals == 1


def test_exclusion_holds_until_the_failing_call_has_ended() -> None:
    """While the operation that is about to raise StopIteration runs, a
    reentrant call and a concurrent call are refused without effect; once
    the original exception has reached the caller nothing holds the gate."""
    e = StopIteration("source")
    seen: list[object] = []
    owner: SyntheticOwner

    class Probing(Source):
        def read_chunk(self, offset: int, length: int) -> bytes:
            seen.append(_run(owner.dispose))  # reentrant
            thread = threading.Thread(target=lambda: seen.append(_run(owner.dispose)))
            thread.start()
            thread.join(timeout=10)
            seen.append(owner._gate_active())
            raise e

    source = Probing("x")
    owner = _owner(source)
    assert _run(owner.acquire) is e
    assert len(seen) == 3
    for refused in seen[:2]:
        assert isinstance(refused, InvalidTransition)
        assert "busy" in str(refused)
    assert seen[2] is True  # active while running
    assert not owner._gate_active()  # ended: released
    assert source.disposals == 0  # the refused calls changed nothing
    owner.dispose()
    assert owner.completion().state is OwnerState.DISPOSED
    assert source.disposals == 1


@pytest.mark.parametrize("index", range(len(TAILS["dispose"])))
def test_a_lost_response_after_disposal_is_still_terminal(index: int) -> None:
    """D103 terminal response loss, unchanged by D105."""
    w = _before("dispose")
    assert _interrupt_call(w, "dispose", TAILS["dispose"][index], KeyboardInterrupt())
    _clean(w)
    with pytest.raises(InvalidTransition, match="disposal already completed"):
        w.owner.dispose()
    assert w.source.disposals == 1


# =====================================================================
# The exception transfer under a single interruption
# =====================================================================


def _failing_world(kind: str) -> tuple[World, BaseException]:
    """The D101 world whose source raises ``kind`` on its first read."""
    error = ERRORS[kind]()
    cause = error.__cause__
    w = _world()

    def fail(offset: int, length: int) -> bytes:
        assert error.__cause__ is cause
        raise error

    w.source.read_chunk = fail  # type: ignore[method-assign]
    return w, error


def _failing_acquire(kind: str, index: int, injected: BaseException, watch: Watch) -> list[str]:
    """Acquire with a source raising ``kind``; inject ``injected`` at the
    ``index``-th watched event of that call. The caller receives the
    original exception (untouched) or the injected one; the call ends
    without the gate; the D103 recovery oracle (terminal state, accounting,
    no stale busy refusal) holds and the source is disposed at most once."""
    w, error = _failing_world(kind)
    cause = error.__cause__
    count = 0
    fired = False

    def on_event(code: Any, offset: int) -> None:
        nonlocal count, fired
        count += 1
        if count == index and not fired:
            fired = True
            raise injected

    with watch(on_event):
        outcome = _run(w.owner.acquire)
    label = f"{kind}:{index}:{type(injected).__name__}"
    if not fired:
        return [f"{label}: the injection point was not executed"]
    bad: list[str] = []
    if outcome is not error and outcome is not injected:
        bad.append(f"{label}: the caller received {outcome!r}")
    if outcome is error and (error.__cause__ is not cause or error.__context__ is not None):
        bad.append(f"{label}: the original exception was re-chained")
    bad.extend(_recover(w, label))
    if w.source.disposals > 1:
        bad.append(f"{label}: {w.source.disposals} source disposals")
    return bad


def _event_count(kind: str, watch: Watch) -> int:
    """The watched events of one uninterrupted failing acquire, which must
    itself deliver the original exception."""
    w, error = _failing_world(kind)
    count = 0

    def on_event(code: Any, offset: int) -> None:
        nonlocal count
        count += 1

    with watch(on_event):
        outcome = _run(w.owner.acquire)
    assert outcome is error
    return count


TRANSFER_KINDS = ["stop", "stop-subclass", "runtime-caused-by-stop"]
INJECTED = pytest.mark.parametrize(
    "injected", [RuntimeError("injected"), KeyboardInterrupt()], ids=["exc", "interrupt"]
)


@INJECTED
@pytest.mark.parametrize("kind", TRANSFER_KINDS)
def test_an_interruption_at_any_gate_instruction_of_the_transfer_never_strands(
    kind: str, injected: BaseException
) -> None:
    """Every bytecode instruction of the gate (the wrapper, the invocation
    and its new StopIteration hand-over included) during a failing call."""
    total = _event_count(kind, _gate_instructions)
    assert total > 20
    violations: list[str] = []
    for index in range(1, total + 1):
        violations.extend(_failing_acquire(kind, index, injected, _gate_instructions))
    assert violations == []


@INJECTED
@pytest.mark.parametrize("kind", TRANSFER_KINDS)
def test_an_interruption_at_any_line_of_the_failing_call_never_strands(
    kind: str, injected: BaseException
) -> None:
    """Every line of the owner, the ledger and the registry executed by a
    failing call (the failure handler of the operation included)."""
    total = _event_count(kind, _lines)
    assert total > 50
    violations: list[str] = []
    for index in range(1, total + 1):
        violations.extend(_failing_acquire(kind, index, injected, _lines))
    assert violations == []


def _compete(index: int) -> list[str]:
    """Start a second call at the ``index``-th gate instruction of a first
    call whose operation raises StopIteration. The second call parks inside
    its operation if it gets in. Never two operations at once, never both
    refused, the first caller gets the original StopIteration or a busy
    refusal, and nothing holds the gate once both have ended."""
    w = _world()
    error = StopIteration("work")
    first = threading.get_ident()
    count = 0
    inside = threading.Event()
    settled = threading.Event()
    release = threading.Event()
    second: list[BaseException | None] = []
    overlaps: list[bool] = []
    started: list[threading.Thread] = []

    def parked() -> None:
        inside.set()
        settled.set()
        release.wait(timeout=10)

    def run_second() -> None:
        try:
            second.append(_run(lambda: w.owner._exclusive(parked)))
        finally:
            settled.set()

    def on_instruction(code: Any, offset: int) -> None:
        nonlocal count
        if threading.get_ident() != first or started:
            return
        count += 1
        if count == index:
            thread = threading.Thread(target=run_second)
            started.append(thread)
            thread.start()
            settled.wait(timeout=10)

    def operation() -> None:
        overlaps.append(inside.is_set() and not release.is_set())
        raise error

    with _gate_instructions(on_instruction):
        outcome = _run(lambda: w.owner._exclusive(operation))
    release.set()
    for thread in started:
        thread.join(timeout=10)
    label = f"index={index}"
    if not started:
        return [f"{label}: the instruction was not reached"]
    bad: list[str] = []
    if started[0].is_alive() or not settled.is_set():
        bad.append(f"{label}: the second call did not finish")
    busy = [o for o in (outcome, *second) if isinstance(o, InvalidTransition) and "busy" in str(o)]
    if len(busy) == 2:
        bad.append(f"{label}: both calls were refused")
    if outcome is not error and outcome not in busy:
        bad.append(f"{label}: the first caller received {outcome!r}")
    if outcome is error and overlaps != [False]:
        bad.append(f"{label}: the first operation overlapped {overlaps!r}")
    if outcome in busy and overlaps:
        bad.append(f"{label}: a refused call ran its operation")
    if any(o is not None and o not in busy for o in second):
        bad.append(f"{label}: the second caller received {second!r}")
    if w.owner._gate_active():
        bad.append(f"{label}: an ended call still holds the gate")
    return bad


def test_a_call_started_during_the_exception_transfer_never_overlaps() -> None:
    w = _world()
    count = 0

    def on_instruction(code: Any, offset: int) -> None:
        nonlocal count
        count += 1

    def operation() -> None:
        raise StopIteration("work")

    with _gate_instructions(on_instruction):
        _run(lambda: w.owner._exclusive(operation))
    assert count > 20
    violations: list[str] = []
    for index in range(1, count + 1):
        violations.extend(_compete(index))
    assert violations == []
