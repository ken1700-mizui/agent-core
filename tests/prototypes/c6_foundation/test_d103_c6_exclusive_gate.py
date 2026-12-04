"""D103: a recoverable exclusive gate (D102-01).

D102-01: an interruption delivered while an owner call released its
exclusive gate (after the call's work was done) left the gate taken after
the call had ended, so every later legitimate ``dispose`` was refused as
busy and the claim stayed held for ever.

The tests below are behavioural. The gate's head (every line event of a
call before its work starts) and tail (every line event after its work
returned) are discovered by running the call, not by naming lines, so the
same tests apply to any gate mechanism. The sweep at the end interrupts the
clean lifecycle at every executed line event of the owner (gate included)
and, separately, probes exclusion at every one of them: while an
invocation is active a reentrant or concurrent call must be refused without
any effect; once it has ended, nothing may block recovery.

The D103 challenge (a fresh read-only review) showed three ways a broken
gate could still pass: a module-level gate helper escaped the sweep (F1), a
non-atomic claim survived because no test interleaved two calls inside the
claim (F2), and an interruption between instructions of one line (after a
call has returned, before its result is stored) was never injected (F3).
The sweep now covers module-level functions, every instruction of the gate
is interrupted, and a second call is started at every instruction of a
first call's gate.
Developer-authored regression tests, not independent acceptance.
"""

from __future__ import annotations

import functools
import sys
import threading
import types
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import Any

import pytest

from prototypes.c6_foundation import foundation
from prototypes.c6_foundation.foundation import (
    Budget,
    ClaimStatus,
    Disposal,
    FoundationError,
    InvalidTransition,
    OwnershipRegistry,
    OwnerState,
    SourceDisposal,
    SyntheticOwner,
    Verification,
)
from prototypes.c6_foundation.test_d99_c6_interruption import Source, _owner
from prototypes.c6_foundation.test_d101_c6_owner_lifecycle import (
    _TOOL,
    READS,
    STEPS,
    Counting,
    World,
    _check,
    _line,
    _monitor,
    _run,
    _token,
    _world,
)

ERRORS = pytest.mark.parametrize(
    "error", [RuntimeError("injected"), KeyboardInterrupt()], ids=["exc", "interrupt"]
)
OPERATIONS = ("acquire", "submit_for_verification", "pass_verification", "dispose")
BODIES = {
    "acquire": SyntheticOwner._acquire,
    "submit_for_verification": SyntheticOwner._submit,
    "pass_verification": SyntheticOwner._pass,
    "dispose": SyntheticOwner._dispose,
}


def _codes(*owners: type | Callable[..., object]) -> list[types.CodeType]:
    """Every code object of the given classes' functions and of the given
    functions, nested code (lambdas, local functions) included."""
    found: list[types.CodeType] = []

    def walk(code: types.CodeType) -> None:
        found.append(code)
        for const in code.co_consts:
            if isinstance(const, types.CodeType):
                walk(const)

    for owner in owners:
        if isinstance(owner, types.FunctionType):
            walk(owner.__code__)
            continue
        if not isinstance(owner, type):
            raise TypeError(f"neither a class nor a function: {owner!r}")
        for value in vars(owner).values():
            if isinstance(value, types.FunctionType):
                walk(value.__code__)
    return found


# Every module-level function of the foundation (D103 challenge F1: a gate
# helper outside a class must not escape the sweep).
MODULE_FUNCTIONS = [
    value
    for value in vars(foundation).values()
    if isinstance(value, types.FunctionType) and value.__module__ == foundation.__name__
]
# Every owner class of the foundation (the gate included, whatever it is),
# and every module-level function.
OWNER_CODES = _codes(
    *(
        value
        for name, value in vars(foundation).items()
        if isinstance(value, type)
        and value.__module__ == foundation.__name__
        and name not in ("Budget", "OwnershipRegistry")
        and not issubclass(value, BaseException)
    ),
    *MODULE_FUNCTIONS,
)


def _on_stack(frame: types.FrameType | None, code: types.CodeType) -> bool:
    while frame is not None:
        if frame.f_code is code:
            return True
        frame = frame.f_back
    return False


def _in_work(frame: types.FrameType | None) -> bool:
    """True when an owner invocation has passed its gate claim (its frame is
    beyond the claim line): from then on its operation may run."""
    code = SyntheticOwner._invocation.__code__
    claim = _line(SyntheticOwner._invocation, "self._gate.enter(cell[0])")
    while frame is not None:
        if frame.f_code is code and frame.f_lineno > claim:
            return True
        frame = frame.f_back
    return False


def _step(w: World, operation: str) -> None:
    STEPS[OPERATIONS.index(operation)](w.owner)


def _before(operation: str) -> World:
    w = _world()
    for previous in OPERATIONS[: OPERATIONS.index(operation)]:
        _step(w, previous)
    return w


def _boundaries(operation: str) -> tuple[list[int], list[int]]:
    """Indices of the line events of one call before its work starts (the
    head) and after its work returned (the tail)."""
    w = _before(operation)
    body = BODIES[operation].__code__
    inside: list[bool] = []

    def on_line(code: Any, line: int) -> None:
        inside.append(_on_stack(sys._getframe(1), body))

    with _monitor(OWNER_CODES, on_line):
        _step(w, operation)
    first, last = inside.index(True), len(inside) - 1 - inside[::-1].index(True)
    return list(range(1, first + 1)), list(range(last + 2, len(inside) + 1))


def _interrupt_call(w: World, operation: str, index: int, error: BaseException) -> bool:
    """Raise ``error`` at the ``index``-th owner line event of one call."""
    count = 0
    fired = False

    def on_line(code: Any, line: int) -> None:
        nonlocal count, fired
        count += 1
        if count == index and not fired:
            fired = True
            raise error

    with _monitor(OWNER_CODES, on_line):
        outcome = _run(functools.partial(_step, w, operation))
    assert outcome is error or (outcome is None and not fired)
    return fired


def _discover() -> tuple[dict[str, tuple[list[int], list[int]]], Exception | None]:
    """Discover the boundaries at collection; a failure is kept and
    asserted by a test (never hidden behind a collection error)."""
    try:
        return {op: _boundaries(op) for op in OPERATIONS}, None
    except Exception as exc:  # noqa: BLE001 -- asserted in a test below
        return {op: ([], []) for op in OPERATIONS}, exc


BOUNDS, DISCOVERY_ERROR = _discover()
HEADS = {op: BOUNDS[op][0] for op in OPERATIONS}
TAILS = {op: BOUNDS[op][1] for op in OPERATIONS}
TAIL_CASES = [
    pytest.param(op, i, id=f"{op}-tail{n}")
    for op in OPERATIONS[:3]
    for n, i in enumerate(TAILS[op], 1)
]
HEAD_CASES = [
    pytest.param(op, i, id=f"{op}-head{n}") for op in OPERATIONS for n, i in enumerate(HEADS[op], 1)
]
TERMINAL_TAIL_CASES = [
    pytest.param(i, id=f"dispose-tail{n}") for n, i in enumerate(TAILS["dispose"], 1)
]


def _clean(w: World) -> None:
    done = w.owner.completion()
    assert done.state is OwnerState.DISPOSED
    assert done.disposal is Disposal.DISPOSED
    assert done.claim is ClaimStatus.RELEASED
    assert done.source_disposal is SourceDisposal.CONFIRMED
    assert not done.ownership_unresolved
    assert not done.accounting_unresolved
    assert w.source.disposals == 1
    assert w.registry.held() == ()
    assert (len(w.source.reads), w.assembler.calls) == (READS, 1)


# =====================================================================
# D102-01: an ended invocation never blocks recovery
# =====================================================================


def test_every_gated_call_has_a_tail_and_a_head() -> None:
    # The six D102-01 locations were the two release lines of acquire,
    # submit and pass; whatever the mechanism, each call has line events
    # after its work returned and before it starts.
    assert DISCOVERY_ERROR is None  # the clean lifecycle ran call after call
    for op in OPERATIONS:
        assert TAILS[op], op
        assert HEADS[op], op


@ERRORS
@pytest.mark.parametrize(("operation", "index"), TAIL_CASES)
def test_d102_01_an_interruption_after_the_work_never_blocks_disposal(
    operation: str, index: int, error: BaseException
) -> None:
    w = _before(operation)
    assert _interrupt_call(w, operation, index, error)
    token = _token(w.owner)
    held = w.registry.held()
    assert held == ("x",)
    assert w.source.disposals == 0
    w.owner.dispose()  # the call has ended: recovery is not refused as busy
    assert _token(w.owner) is token  # the original exact claim token
    _clean(w)
    # eligible exactly when verification had passed before the lost response
    assert w.owner.completion().eligible_for_success is (operation == "pass_verification")


@ERRORS
@pytest.mark.parametrize(("operation", "index"), TAIL_CASES)
def test_d102_01_the_lifecycle_continues_after_a_lost_response(
    operation: str, index: int, error: BaseException
) -> None:
    w = _before(operation)
    assert _interrupt_call(w, operation, index, error)
    for rest in OPERATIONS[OPERATIONS.index(operation) + 1 :]:
        _step(w, rest)
    _clean(w)
    done = w.owner.completion()
    assert done.verification is Verification.PASSED
    assert done.eligible_for_success  # only the response was lost
    assert w.owner.failures == ()


@ERRORS
@pytest.mark.parametrize("index", TERMINAL_TAIL_CASES)
def test_a_lost_response_after_disposal_is_terminal_not_unresolved(
    index: int, error: BaseException
) -> None:
    w = _before("dispose")
    assert _interrupt_call(w, "dispose", index, error)
    _clean(w)
    assert w.owner.completion().eligible_for_success
    with pytest.raises(InvalidTransition, match="disposal already completed"):
        w.owner.dispose()  # completed, not busy
    assert w.source.disposals == 1


@ERRORS
@pytest.mark.parametrize(("operation", "index"), HEAD_CASES)
def test_an_interruption_before_the_work_changes_nothing(
    operation: str, index: int, error: BaseException
) -> None:
    w = _before(operation)
    life, held = w.owner._life, w.registry.held()  # read-only observation
    assert _interrupt_call(w, operation, index, error)
    assert w.owner._life is life
    assert w.registry.held() == held
    assert w.owner.failures == ()
    for rest in OPERATIONS[OPERATIONS.index(operation) :]:
        _step(w, rest)  # the same call again, then the rest
    _clean(w)
    assert w.owner.completion().eligible_for_success


# =====================================================================
# Active invocations keep exclusion
# =====================================================================


class Reentrant(Counting):
    """An assembler that calls back into its owner while it is acquiring."""

    def __init__(self) -> None:
        super().__init__()
        self.owner: SyntheticOwner | None = None
        self.refused: list[BaseException | None] = []

    def __call__(self, parts: Any) -> object:
        assert self.owner is not None
        for call in (
            self.owner.dispose,
            self.owner.acquire,
            lambda: self.owner.submit_for_verification(1, 1),
            self.owner.pass_verification,
            self.owner.rescan,
        ):
            self.refused.append(_run(call))
        return super().__call__(parts)


def test_a_reentrant_call_is_refused_without_effect() -> None:
    registry, source, assembler = OwnershipRegistry(), Source("x"), Reentrant()
    owner = _owner(source, registry=registry, assembler=assembler)
    assembler.owner = owner
    owner.acquire()
    assert len(assembler.refused) == 5
    for refused in assembler.refused:
        assert isinstance(refused, InvalidTransition)
        assert "busy" in str(refused)
    assert owner.state is OwnerState.RETAINED
    assert owner.failures == ()
    assert source.disposals == 0
    assert registry.held() == ("x",)
    owner.dispose()
    assert source.disposals == 1


class BlockingDispose(Source):
    def __init__(self) -> None:
        super().__init__("x")
        self.entered = threading.Event()
        self.proceed = threading.Event()

    def dispose(self) -> object:
        self.entered.set()
        assert self.proceed.wait(timeout=10)
        return super().dispose()


def test_a_concurrent_call_is_refused_while_disposal_is_active() -> None:
    registry, source = OwnershipRegistry(), BlockingDispose()
    w = World(_owner(source, registry=registry, assembler=Counting()), source, registry, Counting())
    w.owner.acquire()
    errors: list[BaseException] = []

    def dispose() -> None:
        error = _run(w.owner.dispose)
        if error is not None:
            errors.append(error)

    worker = threading.Thread(target=dispose)
    worker.start()
    assert source.entered.wait(timeout=10)
    life = w.owner._life  # read-only observation
    for call in (w.owner.dispose, w.owner.acquire, w.owner.pass_verification):
        with pytest.raises(InvalidTransition, match="busy"):
            call()
    assert w.owner._life is life  # refused before any change
    assert source.disposals == 0
    source.proceed.set()
    worker.join(timeout=10)
    assert not worker.is_alive()
    assert errors == []
    assert w.owner.state is OwnerState.DISPOSED
    assert source.disposals == 1
    assert registry.held() == ()


def test_racing_calls_dispose_at_most_once() -> None:
    for _ in range(20):
        registry, source = OwnershipRegistry(), BlockingDispose()
        owner = _owner(source, registry=registry)
        owner.acquire()
        start = threading.Barrier(8)
        outcomes: list[BaseException | None] = []

        def race(
            own: SyntheticOwner = owner,
            barrier: threading.Barrier = start,
            out: list[BaseException | None] = outcomes,
        ) -> None:
            barrier.wait(timeout=10)
            out.append(_run(own.dispose))  # list.append is atomic

        workers = [threading.Thread(target=race) for _ in range(8)]
        for worker in workers:
            worker.start()
        assert source.entered.wait(timeout=10)
        source.proceed.set()
        for worker in workers:
            worker.join(timeout=10)
            assert not worker.is_alive()
        assert outcomes.count(None) == 1  # exactly one disposal ran
        for outcome in outcomes:
            if outcome is not None:
                assert isinstance(outcome, InvalidTransition)
                assert "busy" in str(outcome) or "already completed" in str(outcome)
        assert source.disposals == 1
        assert owner.state is OwnerState.DISPOSED


class StopSource(Source):
    def read_chunk(self, offset: int, length: int) -> bytes:
        raise StopIteration("source exhausted")


def test_a_stop_iteration_from_the_work_is_not_a_normal_finish() -> None:
    """D103 challenge F4 (a documented behaviour change): the invocation is
    a generator, so a StopIteration raised by the work reaches the caller as
    RuntimeError (PEP 479) instead of being taken for a normal end of the
    invocation. The failure is recorded and recovery is unaffected."""
    source = StopSource("x")
    owner = _owner(source)
    outcome = _run(owner.acquire)
    assert isinstance(outcome, RuntimeError)
    assert isinstance(outcome.__cause__, StopIteration)
    assert owner.completion().state is OwnerState.FAILED
    assert not owner._gate_active()
    assert _run(owner.dispose) is None
    assert owner.completion().state is OwnerState.DISPOSED
    assert source.disposals == 1


def test_an_ended_call_leaves_no_active_invocation() -> None:
    w = _world()
    for op in OPERATIONS:
        assert not w.owner._gate_active()
        _step(w, op)
        assert not w.owner._gate_active()
    error = _run(w.owner.dispose)
    assert isinstance(error, InvalidTransition)
    assert not w.owner._gate_active()


# =====================================================================
# The sweep, strengthened
# =====================================================================


SWEPT = [
    *OWNER_CODES,
    Budget._commit.__code__,
    OwnershipRegistry._commit.__code__,
    Source.read_chunk.__code__,
    Source.dispose.__code__,
    Counting.__call__.__code__,
]
LOCKED = {Budget._commit.__code__, OwnershipRegistry._commit.__code__}


@functools.cache
def _lifecycle_events() -> tuple[tuple[str, int, bool], ...]:
    """(function, line, inside an active invocation) for every event."""
    events: list[tuple[str, int, bool]] = []
    w = _world()

    def on_line(code: Any, line: int) -> None:
        events.append((code.co_qualname, line, _in_work(sys._getframe(1))))

    with _monitor(SWEPT, on_line):
        for step in STEPS:
            step(w.owner)
    assert w.owner.completion().eligible_for_success
    return tuple(events)


def test_the_sweep_covers_the_gate_and_the_work() -> None:
    names = {name for name, _, _ in _lifecycle_events()}
    for needed in (
        "SyntheticOwner._exclusive",
        "SyntheticOwner._invocation",
        "_Gate.enter",
        "SyntheticOwner._acquire",
        "SyntheticOwner._dispose",
        "Budget._commit",
        "OwnershipRegistry._commit",
        "Source.dispose",
        "_running",  # a module-level part of the gate (D103 challenge F1)
    ):
        assert needed in names, needed
    # no module-level function of the foundation escapes the sweep
    swept = set(SWEPT)
    for function in MODULE_FUNCTIONS:
        assert function.__code__ in swept, function.__qualname__
    # every event of the work runs inside an active invocation
    for name, line, inside in _lifecycle_events():
        if name.startswith(("Budget.", "OwnershipRegistry.", "Source.", "Counting.")):
            assert inside, (name, line)
        if name.startswith(("SyntheticOwner._acquire", "SyntheticOwner._dispose")):
            assert inside, (name, line)


Watch = Callable[[Callable[[Any, int], None]], AbstractContextManager[None]]


def _lines(callback: Callable[[Any, int], None]) -> AbstractContextManager[None]:
    return _monitor(SWEPT, callback)


@contextmanager
def _instructions(
    codes: Sequence[types.CodeType], callback: Callable[[Any, int], None]
) -> Iterator[None]:
    """Like ``_monitor`` but for every bytecode instruction (D103 F3): an
    interruption may arrive between the instructions of one line."""
    monitoring = sys.monitoring
    event = monitoring.events.INSTRUCTION
    monitoring.use_tool_id(_TOOL, "d103-instruction-injection")
    try:
        monitoring.register_callback(_TOOL, event, callback)
        for code in codes:
            monitoring.set_local_events(_TOOL, code, event)
        yield
    finally:
        for code in codes:
            monitoring.set_local_events(_TOOL, code, 0)
        monitoring.register_callback(_TOOL, event, None)
        monitoring.free_tool_id(_TOOL)


# The gate, whatever it is: the owner's call wrapper, the invocation, the
# gate class and the module-level gate helper.
GATE_CODES = _codes(
    SyntheticOwner._exclusive,
    SyntheticOwner._invocation,
    SyntheticOwner._gate_active,
    foundation._Gate,
    foundation._running,
)


def _gate_instructions(callback: Callable[[Any, int], None]) -> AbstractContextManager[None]:
    return _instructions(GATE_CODES, callback)


def _interrupt_lifecycle(
    index: int, error: BaseException, watch: Watch = _lines
) -> tuple[World, bool]:
    w = _world()
    count = 0
    fired = False

    def on_line(code: Any, line: int) -> None:
        nonlocal count, fired
        count += 1
        if count == index and not fired:
            fired = True
            raise error

    with watch(on_line):
        for step in STEPS:
            outcome = _run(functools.partial(step, w.owner))
            if outcome is not None:
                assert outcome is error, outcome
                break
    return w, fired


def _strict(w: World, label: str) -> list[str]:
    bad = _check(w, label)
    done = w.owner.completion()
    if done.state is OwnerState.DISPOSED:
        if done.claim not in (ClaimStatus.RELEASED, ClaimStatus.UNCOMMITTED, None):
            bad.append(f"{label}: DISPOSED with claim {done.claim}")
    elif done.state is OwnerState.CLEANUP_INCOMPLETE:
        if done.source_disposal is not SourceDisposal.UNCONFIRMED:
            bad.append(f"{label}: recoverable owner left CLEANUP_INCOMPLETE")
    else:  # no exemption: ownership_unresolved alone does not pass
        bad.append(f"{label}: stranded in {done.state.value}")
    if w.owner._gate_active():
        bad.append(f"{label}: an ended invocation still holds the gate")
    return bad


def _recover(w: World, label: str) -> list[str]:
    """After one interruption: the call has ended, so nothing may hold the
    gate; recovery (acquire if nothing was attempted, then dispose twice)
    must reach a terminal state without a stale busy refusal."""
    bad: list[str] = []
    if w.owner._gate_active():
        bad.append(f"{label}: the interrupted call ended holding the gate")
    if w.owner.state is OwnerState.UNACQUIRED:
        _run(w.owner.acquire)
    for _ in range(2):
        outcome = _run(w.owner.dispose)
        if outcome is not None and not isinstance(outcome, FoundationError):
            bad.append(f"{label}: recovery raised {outcome!r}")
        if isinstance(outcome, InvalidTransition) and "busy" in str(outcome):
            bad.append(f"{label}: recovery refused as busy after the call ended")
    bad.extend(_strict(w, label))
    return bad


@ERRORS
def test_an_interruption_at_any_line_never_strands_the_owner(error: BaseException) -> None:
    events = _lifecycle_events()
    assert len(events) > 150
    violations: list[str] = []
    for index in range(1, len(events) + 1):
        name, line, _ = events[index - 1]
        label = f"{index}:{name}:{line}"
        w, fired = _interrupt_lifecycle(index, error)
        if not fired:
            violations.append(f"{label}: the injection point was not executed")
            continue
        violations.extend(_recover(w, label))
    assert violations == []


@functools.cache
def _gate_instruction_events() -> tuple[tuple[str, int], ...]:
    """(function, instruction offset) of every gate instruction executed by
    the clean lifecycle."""
    events: list[tuple[str, int]] = []
    w = _world()

    def on_instruction(code: Any, offset: int) -> None:
        events.append((code.co_qualname, offset))

    with _gate_instructions(on_instruction):
        for step in STEPS:
            step(w.owner)
    assert w.owner.completion().eligible_for_success
    return tuple(events)


@ERRORS
def test_an_interruption_at_any_gate_instruction_never_strands_the_owner(
    error: BaseException,
) -> None:
    """D103 F3: between instructions of one line, e.g. after the claim call
    has returned and before its result is stored."""
    events = _gate_instruction_events()
    names = {name for name, _ in events}
    assert {"SyntheticOwner._exclusive", "SyntheticOwner._invocation", "_Gate.enter"} <= names
    assert "_running" in names  # later calls pass ended holders
    assert len(events) > len([e for e in _lifecycle_events() if e[0] in names])
    violations: list[str] = []
    for index in range(1, len(events) + 1):
        name, offset = events[index - 1]
        label = f"{index}:{name}:+{offset}"
        w, fired = _interrupt_lifecycle(index, error, _gate_instructions)
        if not fired:
            violations.append(f"{label}: the injection point was not executed")
            continue
        violations.extend(_recover(w, label))
    assert violations == []


def _interleave(prior: int, index: int) -> list[str]:
    """Start a second call at the ``index``-th gate instruction of a first
    call (after ``prior`` ended calls). The second call parks inside its
    operation if it gets in; the first call must then be refused. Two
    operations never run at the same time and at least one call runs."""
    w = _world()
    for _ in range(prior):
        w.owner._exclusive(lambda: None)
    first = threading.get_ident()
    count = 0
    inside = threading.Event()  # the second operation is running
    settled = threading.Event()  # the second call is running or has ended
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

    with _gate_instructions(on_instruction):
        outcome = _run(lambda: w.owner._exclusive(operation))
    release.set()
    for thread in started:
        thread.join(timeout=10)
    bad: list[str] = []
    label = f"prior={prior} index={index}"
    if not started:
        return [f"{label}: the instruction was not reached"]
    if started[0].is_alive() or not settled.is_set():
        bad.append(f"{label}: the second call did not finish")
    if overlaps == [True]:
        bad.append(f"{label}: two operations ran at the same time")
    refused = [
        o for o in (outcome, *second) if isinstance(o, InvalidTransition) and "busy" in str(o)
    ]
    others = [o for o in (outcome, *second) if o is not None and o not in refused]
    if others:
        bad.append(f"{label}: unexpected outcomes {others!r}")
    if len(refused) == 2:
        bad.append(f"{label}: both calls were refused (no call ran)")
    if outcome is None and overlaps != [False]:
        bad.append(f"{label}: the first operation ran {overlaps!r}")
    if w.owner._gate_active():
        bad.append(f"{label}: an ended call still holds the gate")
    return bad


@pytest.mark.parametrize("prior", [0, 2])
def test_a_call_started_at_any_gate_instruction_never_overlaps(prior: int) -> None:
    """D103 F2: the claim is atomic. A second call that starts at any
    instruction of a first call's gate (inside the claim included) either
    is refused or makes the first call refused; never both run at once."""
    w = _world()
    for _ in range(prior):
        w.owner._exclusive(lambda: None)
    count = 0

    def on_instruction(code: Any, offset: int) -> None:
        nonlocal count
        count += 1

    with _gate_instructions(on_instruction):
        w.owner._exclusive(lambda: None)
    assert count > 10
    violations: list[str] = []
    for index in range(1, count + 1):
        violations.extend(_interleave(prior, index))
    assert violations == []


def _probe(w: World, index: int) -> list[str]:
    """At the ``index``-th event (without raising) call into the owner from
    the same thread and from another thread; refused while active."""
    bad: list[str] = []
    count = 0
    probing = threading.local()

    def attempt(label: str, call: Callable[[], object]) -> None:
        life, disposals, reads = w.owner._life, w.source.disposals, len(w.source.reads)
        failures = w.owner.failures
        outcome = _run(call)
        if not (isinstance(outcome, InvalidTransition) and "busy" in str(outcome)):
            bad.append(f"{label}: an active invocation lost exclusion ({outcome!r})")
        if (w.owner._life, w.source.disposals, len(w.source.reads), w.owner.failures) != (
            life,
            disposals,
            reads,
            failures,
        ):
            bad.append(f"{label}: a refused call changed the owner")

    def on_line(code: Any, line: int) -> None:
        nonlocal count
        if getattr(probing, "on", False):
            return
        count += 1
        if count != index:
            return
        frame = sys._getframe(1)
        working, active = _in_work(frame), w.owner._gate_active()
        if working and not active:
            bad.append(f"{index}: an invocation is working without the gate")
        if not active:
            return  # no invocation holds the gate: a new call may start
        probing.on = True
        try:
            if code not in LOCKED:
                attempt(f"{index}: reentrant", w.owner.dispose)
            other: list[str] = []

            def concurrent() -> None:
                probing.on = True
                attempt(f"{index}: concurrent", w.owner.dispose)
                other.append("done")

            thread = threading.Thread(target=concurrent)
            thread.start()
            thread.join(timeout=10)
            if other != ["done"]:
                bad.append(f"{index}: a concurrent call was not refused promptly")
        finally:
            probing.on = False

    with _monitor(SWEPT, on_line):
        for step in STEPS:
            step(w.owner)
    _clean(w)
    return bad


def test_every_active_point_keeps_exclusion_and_every_ended_point_releases() -> None:
    violations: list[str] = []
    for index in range(1, len(_lifecycle_events()) + 1):
        violations.extend(_probe(_world(), index))
    assert violations == []
