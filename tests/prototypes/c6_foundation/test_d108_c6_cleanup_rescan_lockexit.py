"""D108 (P107-01, P107-02, lock exit L1).

P107-01: an interrupted disposal whose source was never called held its
cleanup SCANS reservation UNRESOLVED (``abandon(handle, None)``). The
cleanup reserve counts unresolved amounts, so with a reserve of r the
(r)th such interruption made every later disposal fail BudgetExceeded and
the source was never reclaimed. The attempt is recorded BEFORE the source
is called, so NOT_ATTEMPTED proves the source never ran: the cleanup
reservation settles with actual 0. An attempted disposal whose outcome is
unknown stays UNRESOLVED and is never repeated.

P107-02: an interruption after a rescan completed (in the owner's call
tail) made the caller retry an accounted rescan: it was accounted twice,
or refused by the budget (FAILED) although it had completed. ``rescan``
takes the caller's request key; the completed key is committed into the
lifecycle record with ONE assignment inside the same try as the two
consumptions, so a recorded key implies both consumptions settled, and a
retry with the same key is answered from the record without consuming.

L1: the normal exit of every ``with self._lock:`` block is not covered by
the with-handler. These tests prove from the bytecode that, under CPython
3.12, no instruction that can run signal handlers or raise an asynchronous
exception lies in that exit window before the lock is released, and they
classify the window points the instrumentation reaches separately from
violations: they are reachable only by instrumentation.
"""

from __future__ import annotations

import dis
import inspect
import sys
import threading
import types
from collections import Counter
from collections.abc import Callable, Hashable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import pytest

from prototypes.c6_foundation import foundation
from prototypes.c6_foundation.foundation import (
    Budget,
    InvalidTransition,
    OwnershipRegistry,
    OwnerState,
    Purpose,
    ReservationState,
    Resource,
    ResourceBalance,
    SourceDisposal,
    SyntheticOwner,
    Verification,
)
from prototypes.c6_foundation.test_d99_c6_interruption import Source, _budget, _owner
from prototypes.c6_foundation.test_d101_c6_owner_lifecycle import _TOOL
from prototypes.c6_foundation.test_d103_c6_exclusive_gate import OWNER_CODES, SWEPT

R = Resource
RS = ReservationState
ERRORS: tuple[type[BaseException], ...] = (RuntimeError, KeyboardInterrupt)


# ---------------------------------------------------------------- helpers


@contextmanager
def _watch(
    codes: Sequence[types.CodeType], event_name: str, callback: Callable[[Any, int], None]
) -> Iterator[None]:
    """One sys.monitoring tool on the given code objects (LINE or INSTRUCTION)."""
    monitoring = sys.monitoring
    event = getattr(monitoring.events, event_name)
    monitoring.use_tool_id(_TOOL, "d108-injection")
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


def _call(operation: Callable[[], object]) -> BaseException | None:
    try:
        operation()
    except BaseException as exc:  # noqa: BLE001 - the caught exception is the observation
        return exc
    return None


def _line(func: Callable[..., object], text: str) -> int:
    lines, start = inspect.getsourcelines(func)
    hits = [start + i for i, line in enumerate(lines) if text in line]
    assert len(hits) == 1, (text, hits)
    return hits[0]


def _interrupt_at_line(
    code: types.CodeType,
    lineno: int,
    error: type[BaseException],
    operation: Callable[[], object],
) -> BaseException | None:
    """Raise ``error`` once, at the first LINE event of (code, lineno)."""
    fired: list[int] = []

    def on_line(where: Any, line: int) -> None:
        if where is code and line == lineno and not fired:
            fired.append(line)
            raise error("injected")

    with _watch([code], "LINE", on_line):
        outcome = _call(operation)
    assert fired, f"the injection at line {lineno} did not fire"
    return outcome


def _balance(budget: Budget, resource: Resource = R.SCANS) -> ResourceBalance:
    return dict(budget.snapshot().balances)[resource]


def _cleanup(budget: Budget) -> list[tuple[ReservationState, int, int]]:
    """(state, amount, actual) of every CLEANUP SCANS record, in serial order."""
    return [
        (state, amount, actual)
        for _, resource, purpose, amount, state, actual in budget.snapshot().reservations
        if resource is R.SCANS and purpose is Purpose.CLEANUP
    ]


def _state(owner: SyntheticOwner) -> OwnerState:
    return owner.state  # read through a call: no narrowing across operations


def _pending(owner: SyntheticOwner) -> None:
    owner.acquire()
    owner.submit_for_verification(1, 1)


def _rescan(owner: SyntheticOwner, key: Hashable) -> None:
    owner.rescan(key)  # D108: the caller's request key is required


DISPOSE = SyntheticOwner._dispose
ATTEMPT = _line(DISPOSE, "self._commit(source_disposal=SourceDisposal.UNCONFIRMED)")
SOURCE_CALL = _line(DISPOSE, "confirmed = self._source.dispose()")


# =================================================================== P107-01


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
def test_p107_01_an_interruption_before_the_attempt_record_still_disposes(
    error: type[BaseException],
) -> None:
    """The reported case: SCANS limit 2, cleanup reserve 1, one interruption
    at the line that records the attempt (before the source is called)."""
    source = Source()
    budget = _budget(SCANS=2, reserve_SCANS=1)
    owner = _owner(source, budget=budget)
    owner.acquire()
    outcome = _interrupt_at_line(DISPOSE.__code__, ATTEMPT, error, owner.dispose)
    if issubclass(error, Exception):
        assert outcome is None  # an ordinary failure is recorded
    else:
        assert isinstance(outcome, error)  # an interruption is recorded, then propagates
    assert owner.state is OwnerState.CLEANUP_INCOMPLETE
    assert owner._life.source_disposal is SourceDisposal.NOT_ATTEMPTED
    assert source.disposals == 0
    # the source never ran: the cleanup reservation settles with actual 0
    assert _cleanup(budget) == [(RS.SETTLED, 1, 0)]
    assert _balance(budget) == ResourceBalance(1, 0, 0)

    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    assert source.disposals == 1
    assert _cleanup(budget) == [(RS.SETTLED, 1, 0), (RS.SETTLED, 1, 1)]
    assert _balance(budget) == ResourceBalance(2, 0, 0)
    assert not [f for f in owner.failures if "BudgetExceeded" in f]


class RaisingDispose(Source):
    """The source is called and never returns: its outcome is unknown."""

    def __init__(self, error: type[BaseException]) -> None:
        super().__init__()
        self.error = error

    def dispose(self) -> object:
        self.disposals += 1
        raise self.error("source interrupted")


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("where", ["at-the-source-call", "inside-the-source"])
def test_an_attempted_disposal_with_an_unknown_outcome_stays_unresolved(
    where: str, error: type[BaseException]
) -> None:
    """After the attempt is recorded the owner cannot know whether the source
    ran: the reservation stays UNRESOLVED and the disposal is never repeated."""
    source: Source = RaisingDispose(error) if where == "inside-the-source" else Source()
    budget = _budget(SCANS=2, reserve_SCANS=1)
    owner = _owner(source, budget=budget)
    owner.acquire()
    if where == "inside-the-source":
        _call(owner.dispose)
    else:
        _interrupt_at_line(DISPOSE.__code__, SOURCE_CALL, error, owner.dispose)
    calls = source.disposals
    assert owner.state is OwnerState.CLEANUP_INCOMPLETE
    assert owner._life.source_disposal is SourceDisposal.UNCONFIRMED
    assert _cleanup(budget) == [(RS.UNRESOLVED, 1, 0)]
    assert _balance(budget) == ResourceBalance(1, 0, 1)
    before = budget.snapshot()
    with pytest.raises(InvalidTransition, match="never repeated"):
        owner.dispose()
    assert source.disposals == calls  # never repeated
    assert budget.snapshot() == before
    assert owner.state is OwnerState.CLEANUP_INCOMPLETE


def _exhaust_work(owner: SyntheticOwner) -> None:
    """Rescan (each with its own key) until the work bound is used up."""
    while owner.can_rescan():
        _rescan(owner, object())


BOUNDARY = [(limit, reserve) for limit in range(2, 7) for reserve in range(1, limit)]


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize(("limit", "reserve"), BOUNDARY, ids=lambda v: str(v))
def test_one_interruption_never_exhausts_the_cleanup_reserve(
    limit: int, reserve: int, error: type[BaseException]
) -> None:
    """Every SCANS limit 2..6 and cleanup reserve 1..limit-1, with the work
    bound (limit - reserve) used up: one interruption before the attempt
    record, then the disposal still completes."""
    source = Source()
    budget = _budget(SCANS=limit, reserve_SCANS=reserve, READ_BYTES=1000)
    owner = _owner(source, budget=budget)
    owner.acquire()
    _exhaust_work(owner)
    assert _balance(budget) == ResourceBalance(limit - reserve, 0, 0)
    _interrupt_at_line(DISPOSE.__code__, ATTEMPT, error, owner.dispose)
    owner.dispose()
    assert owner.state is OwnerState.DISPOSED
    assert source.disposals == 1
    assert _balance(budget) == ResourceBalance(limit - reserve + 1, 0, 0)


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
def test_repeated_interruptions_before_the_attempt_record_never_strand(
    error: type[BaseException],
) -> None:
    """More interruptions than the reserve (the old bound was reserve - 1)."""
    source = Source()
    budget = _budget(SCANS=2, reserve_SCANS=1)
    owner = _owner(source, budget=budget)
    owner.acquire()
    for _ in range(3):
        _interrupt_at_line(DISPOSE.__code__, ATTEMPT, error, owner.dispose)
        assert owner._life.source_disposal is SourceDisposal.NOT_ATTEMPTED
    owner.dispose()
    assert owner.state is OwnerState.DISPOSED
    assert source.disposals == 1
    assert _cleanup(budget) == [(RS.SETTLED, 1, 0)] * 3 + [(RS.SETTLED, 1, 1)]


# The six public operations: (work scans before cleanup, setup, operation).
Op = tuple[int, Callable[[SyntheticOwner], object], Callable[[SyntheticOwner], object]]
OPERATIONS: dict[str, Op] = {
    "acquire": (1, lambda o: None, lambda o: o.acquire()),
    "rescan": (2, lambda o: o.acquire(), lambda o: _rescan(o, "the-rescan")),
    "submit": (1, lambda o: o.acquire(), lambda o: o.submit_for_verification(1, 1)),
    "pass": (
        1,
        _pending,
        lambda o: o.pass_verification(),
    ),
    "fail": (
        1,
        _pending,
        lambda o: o.fail_verification("x"),
    ),
    "dispose": (1, lambda o: o.acquire(), lambda o: o.dispose()),
}
WATCHES: dict[str, tuple[Sequence[types.CodeType], str]] = {
    "line": (SWEPT, "LINE"),
    "instruction": (OWNER_CODES, "INSTRUCTION"),
}


def _tight(operation: str) -> tuple[Source, Budget, SyntheticOwner]:
    """The tightest budget the scenario fits: SCANS = work + 1, reserve 1."""
    work = OPERATIONS[operation][0]
    source = Source()
    budget = _budget(SCANS=work + 1, reserve_SCANS=1)
    return source, budget, _owner(source, budget=budget, registry=OwnershipRegistry())


def _count_events(operation: str, watch: str) -> int:
    _, setup, op = OPERATIONS[operation]
    _, _, owner = _tight(operation)
    setup(owner)
    seen: list[int] = []
    codes, event = WATCHES[watch]
    with _watch(codes, event, lambda where, at: seen.append(at)):
        op(owner)
    return len(seen)


def _strand_point(operation: str, watch: str, index: int, error: type[BaseException]) -> str:
    _, setup, op = OPERATIONS[operation]
    source, _, owner = _tight(operation)
    setup(owner)
    seen = [0]

    def on_event(where: Any, at: int) -> None:
        seen[0] += 1
        if seen[0] == index:
            raise error("injected")

    codes, event = WATCHES[watch]
    with _watch(codes, event, on_event):
        _call(lambda: op(owner))
    for _ in range(3):
        if owner.state is OwnerState.DISPOSED:
            break
        if owner._life.source_disposal is SourceDisposal.UNCONFIRMED:
            break  # attempted: never repeated by design
        _call(owner.dispose)
    disposal = owner._life.source_disposal
    if owner.state is OwnerState.DISPOSED:
        return "disposed"
    if owner.state is OwnerState.CLEANUP_INCOMPLETE and disposal is SourceDisposal.UNCONFIRMED:
        return "unconfirmed"
    if (
        owner.state is OwnerState.CLEANUP_INCOMPLETE
        and disposal is SourceDisposal.NOT_ATTEMPTED
        and source.disposals == 0
    ):
        return "STRANDED"
    return f"other:{owner.state.value}/{disposal.value}/{source.disposals}"


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("watch", list(WATCHES))
@pytest.mark.parametrize("operation", list(OPERATIONS))
def test_a_single_interruption_anywhere_never_strands_the_source(
    operation: str, watch: str, error: type[BaseException]
) -> None:
    """One interruption at every LINE (owner, ledger and claim commits, the
    source) or every owner INSTRUCTION of each public operation, on the
    tightest budget, then up to three plain disposals: the source is
    disposed, or its disposal was attempted (never repeated). Never stranded."""
    total = _count_events(operation, watch)
    assert total > 0
    outcomes = Counter(_strand_point(operation, watch, i, error) for i in range(1, total + 1))
    assert outcomes["STRANDED"] == 0, outcomes
    assert set(outcomes) <= {"disposed", "unconfirmed"}, outcomes


# =================================================================== P107-02


AMPLE = {"SCANS": 4, "reserve_SCANS": 1}  # two rescans fit
TIGHT = {"SCANS": 3, "reserve_SCANS": 1}  # the work bound fits one rescan
BUDGETS = {"ample": AMPLE, "tight": TIGHT}
RETAINED = 30  # Source() size: one rescan reads it once


def _retained(budget: str) -> tuple[Budget, SyntheticOwner]:
    owner_budget = _budget(**BUDGETS[budget])
    owner = _owner(Source(), budget=owner_budget, registry=OwnershipRegistry())
    owner.acquire()
    return owner_budget, owner


def _work(budget: Budget) -> tuple[ResourceBalance, ResourceBalance]:
    return _balance(budget, R.SCANS), _balance(budget, R.READ_BYTES)


def _accounted_once(base: tuple[ResourceBalance, ResourceBalance]) -> tuple[ResourceBalance, ...]:
    scans, reads = base
    return (
        ResourceBalance(scans.consumed + 1, scans.held, scans.unresolved),
        ResourceBalance(reads.consumed + RETAINED, reads.held, reads.unresolved),
    )


def _check_recorded_keys(
    owner: SyntheticOwner, budget: Budget, base: tuple[ResourceBalance, ResourceBalance]
) -> None:
    """The R1 invariant: if a key is recorded, both consumptions settled."""
    if owner._life.rescans:
        assert _work(budget) == _accounted_once(base), "a key is recorded before its consumptions"


TAIL_INSTRUCTION = max(
    i.offset
    for i in dis.get_instructions(SyntheticOwner._rescan)
    if i.opname in ("RETURN_CONST", "RETURN_VALUE")
)
EXCLUSIVE_TAIL = _line(SyntheticOwner._exclusive, "if stopped:")


def _interrupt_the_tail(
    owner: SyntheticOwner, key: Hashable, point: str, error: type[BaseException]
) -> BaseException | None:
    if point == "exclusive-line":
        return _interrupt_at_line(
            SyntheticOwner._exclusive.__code__, EXCLUSIVE_TAIL, error, lambda: _rescan(owner, key)
        )
    code = SyntheticOwner._rescan.__code__
    fired: list[int] = []

    def on_instruction(where: Any, offset: int) -> None:
        if where is code and offset == TAIL_INSTRUCTION and not fired:
            fired.append(offset)
            raise error("injected")

    with _watch([code], "INSTRUCTION", on_instruction):
        outcome = _call(lambda: _rescan(owner, key))
    assert fired
    return outcome


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("budget", list(BUDGETS))
@pytest.mark.parametrize("point", ["exclusive-line", "rescan-return-instruction"])
def test_p107_02_a_retry_after_the_tail_is_accounted_once(
    point: str, budget: str, error: type[BaseException]
) -> None:
    """The reported case: the rescan completed, the interruption arrives in
    the call tail, the caller retries with the same key."""
    owner_budget, owner = _retained(budget)
    base = _work(owner_budget)
    key = object()
    outcome = _interrupt_the_tail(owner, key, point, error)
    assert isinstance(outcome, error)
    assert owner.state is OwnerState.RETAINED
    assert _work(owner_budget) == _accounted_once(base)
    _rescan(owner, key)  # answered from the record
    assert _work(owner_budget) == _accounted_once(base)
    assert owner.state is OwnerState.RETAINED
    assert owner.verification is not Verification.FAILED


KEYED_WATCHES: dict[str, tuple[Sequence[types.CodeType], str]] = {
    "line": ([*OWNER_CODES, Budget._commit.__code__, OwnershipRegistry._commit.__code__], "LINE"),
    "instruction": (OWNER_CODES, "INSTRUCTION"),
}


def _keyed_point(watch: str, budget: str, index: int, error: type[BaseException]) -> str:
    owner_budget, owner = _retained(budget)
    base = _work(owner_budget)
    key = object()
    seen = [0]

    def on_event(where: Any, at: int) -> None:
        seen[0] += 1
        if seen[0] == index:
            raise error("injected")

    codes, event = KEYED_WATCHES[watch]
    with _watch(codes, event, on_event):
        _call(lambda: _rescan(owner, key))
    _check_recorded_keys(owner, owner_budget, base)
    if owner.state is OwnerState.FAILED:
        # the interrupted rescan recorded a verification failure: never forgotten
        assert owner.verification is Verification.FAILED
        before = owner_budget.snapshot()
        assert isinstance(_call(lambda: _rescan(owner, key)), InvalidTransition)
        assert owner_budget.snapshot() == before
        return "recorded"
    retry = _call(lambda: _rescan(owner, key))
    after = _work(owner_budget)
    if retry is None and after == _accounted_once(base):
        return "clean"
    if retry is None and after == _accounted_once(_accounted_once(base)):  # type: ignore[arg-type]
        return "DOUBLE"
    if retry is not None and type(retry).__name__ == "BudgetExceeded":
        return "REFUSED"
    return f"other:{type(retry).__name__}:{owner.state.value}:{after}"


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("budget", list(BUDGETS))
@pytest.mark.parametrize("watch", list(KEYED_WATCHES))
def test_a_keyed_retry_after_any_interruption_never_double_counts_or_refuses(
    watch: str, budget: str, error: type[BaseException]
) -> None:
    """One interruption at every point of a keyed rescan, then one retry with
    the same key: accounted exactly once, or the interrupted rescan recorded
    a verification failure. Never twice, never refused by the budget."""
    _, owner = _retained(budget)
    seen: list[int] = []
    codes, event = KEYED_WATCHES[watch]
    with _watch(codes, event, lambda where, at: seen.append(at)):
        _rescan(owner, object())
    assert seen
    outcomes = Counter(_keyed_point(watch, budget, i, error) for i in range(1, len(seen) + 1))
    assert outcomes["DOUBLE"] == 0, outcomes
    assert outcomes["REFUSED"] == 0, outcomes
    assert set(outcomes) <= {"clean", "recorded"}, outcomes
    assert outcomes["clean"] > 0


def _caller(owner: SyntheticOwner, key: Hashable, done: list[bool]) -> None:
    _rescan(owner, key)
    done.append(True)  # the caller's next line


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("budget", list(BUDGETS))
def test_an_interruption_in_the_caller_after_rescan_returned_is_answered_from_the_record(
    budget: str, error: type[BaseException]
) -> None:
    owner_budget, owner = _retained(budget)
    base = _work(owner_budget)
    key = object()
    done: list[bool] = []
    after_return = _line(_caller, "done.append(True)")
    outcome = _interrupt_at_line(
        _caller.__code__, after_return, error, lambda: _caller(owner, key, done)
    )
    assert isinstance(outcome, error)
    assert not done
    assert _work(owner_budget) == _accounted_once(base)
    _rescan(owner, key)
    assert _work(owner_budget) == _accounted_once(base)
    assert owner.state is OwnerState.RETAINED


def test_every_new_key_is_a_new_rescan() -> None:
    """Rescans stay unlimited: a different key is accounted again."""
    budget = _budget(SCANS=10, reserve_SCANS=1, READ_BYTES=1000)
    owner = _owner(Source(), budget=budget)
    owner.acquire()
    for n in range(1, 5):
        _rescan(owner, f"request-{n}")
        _rescan(owner, f"request-{n}")  # a retry
        assert _balance(budget, R.SCANS).consumed == 1 + n
        assert _balance(budget, R.READ_BYTES).consumed == RETAINED * (1 + n)


def test_the_request_key_is_required() -> None:
    budget = _budget()
    owner = _owner(Source(), budget=budget)
    owner.acquire()
    before = budget.snapshot()
    with pytest.raises(TypeError):
        owner.rescan()  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="request key"):
        owner.rescan(None)
    with pytest.raises(TypeError):
        owner.rescan([])  # type: ignore[arg-type]  # unhashable: refused before any consumption
    assert budget.snapshot() == before
    assert owner.state is OwnerState.RETAINED
    assert owner._life.rescans == frozenset()


def test_a_recorded_key_survives_verification_pending() -> None:
    budget = _budget(SCANS=4, reserve_SCANS=1)
    owner = _owner(Source(), budget=budget)
    owner.acquire()
    _rescan(owner, "r1")
    owner.submit_for_verification(1, 1)
    _rescan(owner, "r1")
    assert _balance(budget, R.SCANS).consumed == 2


# ======================================================================= L1

# CPython 3.12 runs pending signal handlers and raises asynchronous
# exceptions only where the eval breaker is checked (Python/bytecodes.c,
# v3.12.3): RESUME with oparg < 2, JUMP_BACKWARD, CALL and its non-Python
# specializations (after the callee returns), CALL_FUNCTION_EX, and the
# INSTRUMENTED_ variants. A Python-to-Python CALL is checked at the
# callee's RESUME. The exit window may therefore hold only instructions
# that run no code at all.
WINDOW_ALLOWED = frozenset({"NOP", "SWAP", "LOAD_CONST"})
LOCK_BLOCKS = 19


def _is_breaker(ins: dis.Instruction) -> bool:
    name = ins.opname
    return (
        (name == "RESUME" and (ins.arg or 0) < 2)
        or name == "JUMP_BACKWARD"
        or name.startswith("CALL")
        or name.startswith("INSTRUMENTED_")
    )


@dataclass(frozen=True)
class LockBlock:
    code: types.CodeType
    line: int
    gap: tuple[dis.Instruction, ...]  # after the lock is taken, before the handler covers
    exits: tuple[tuple[dis.Instruction, ...], ...]  # each ends with the __exit__ CALL


def _all_codes() -> list[types.CodeType]:
    found: list[types.CodeType] = []

    def walk(code: types.CodeType) -> None:
        found.append(code)
        for const in code.co_consts:
            if isinstance(const, types.CodeType):
                walk(const)

    for value in vars(foundation).values():
        if isinstance(value, type) and value.__module__ == foundation.__name__:
            for member in vars(value).values():
                func = getattr(member, "fget", member)
                if isinstance(func, types.FunctionType):
                    walk(func.__code__)
        elif isinstance(value, types.FunctionType) and value.__module__ == foundation.__name__:
            walk(value.__code__)
    return found


def _lock_blocks(code: types.CodeType) -> list[LockBlock]:
    """Every ``with self._lock:`` block of ``code``: the instructions after
    BEFORE_WITH that its with-handler does not cover, split into the entry
    gap and the normal exits (each up to and including the __exit__ CALL)."""
    ins = list(dis.get_instructions(code))
    entries = dis.Bytecode(code).exception_entries  # type: ignore[attr-defined]
    blocks = []
    for i, before in enumerate(ins):
        if before.opname != "BEFORE_WITH":
            continue
        if not (
            i >= 2
            and ins[i - 2].opname == "LOAD_FAST"
            and ins[i - 2].argval == "self"
            and ins[i - 1].opname == "LOAD_ATTR"
            and ins[i - 1].argval == "_lock"
        ):
            continue
        handlers = [
            e
            for e in entries
            if e.start > before.offset
            and "WITH_EXCEPT_START" in [y.opname for y in ins if y.offset >= e.target][:4]
        ]
        assert handlers, f"no with-handler after offset {before.offset} in {code.co_qualname}"
        target = min(handlers, key=lambda e: e.start).target
        ranges = [(e.start, e.end) for e in entries if e.target == target]
        span_end = max(end for _, end in ranges)

        def covered(offset: int, ranges: list[tuple[int, int]] = ranges) -> bool:
            return any(start <= offset < end for start, end in ranges)

        body = ins[i + 1 :]
        gap = tuple(y for y in body if y.offset < min(s for s, _ in ranges))
        exits: list[tuple[dis.Instruction, ...]] = []
        run: list[dis.Instruction] = []
        released = False  # after an exit's __exit__ CALL, until the body is covered again
        for y in body:
            if y.offset < min(s for s, _ in ranges):
                continue
            if covered(y.offset):
                assert not run, f"an exit without __exit__ in {code.co_qualname}"
                released = False
                continue
            if released:
                continue  # the lock is released: the rest of this exit path
            run.append(y)
            if y.opname == "CALL" and y.arg == 2:
                exits.append(tuple(run))
                run = []
                released = True
                if y.offset >= span_end:
                    break
        assert not run, f"an uncovered run without __exit__ in {code.co_qualname}"
        line = before.positions.lineno if before.positions else 0
        blocks.append(LockBlock(code, line or 0, gap, tuple(exits)))
    return blocks


def _window_violations(block: LockBlock) -> list[str]:
    where = f"{block.code.co_qualname} line {block.line}"
    found = []
    if block.gap:
        found.append(f"{where}: entry gap {[y.opname for y in block.gap]}")
    if not block.exits:
        found.append(f"{where}: no normal exit found")
    for window in block.exits:
        *held, exit_call = window
        shape = [(y.opname, y.argval) for y in held[-3:]]
        if exit_call.opname != "CALL" or exit_call.arg != 2 or shape != [("LOAD_CONST", None)] * 3:
            found.append(f"{where}: unexpected exit shape {[y.opname for y in window]}")
        for y in held:
            if _is_breaker(y):
                found.append(f"{where}: {y.opname} at {y.offset} before the lock is released")
            elif y.opname not in WINDOW_ALLOWED:
                found.append(f"{where}: {y.opname} at {y.offset} may run code with the lock held")
    return found


def _require_312() -> None:
    assert sys.version_info[:2] == (3, 12), (
        f"the lock-exit analysis (L1) was verified for CPython 3.12 only; this is "
        f"{sys.version.split()[0]}: re-verify the eval-breaker points of this version "
        f"(Python/bytecodes.c) and the with-statement code shape before trusting it"
    )
    assert sys.implementation.name == "cpython", "L1 covers CPython only"


def _foundation_blocks() -> list[LockBlock]:
    return [block for code in _all_codes() for block in _lock_blocks(code)]


def test_l1_the_analysis_is_for_cpython_3_12() -> None:
    """Fails (never skips) on another version: the claim must be re-verified."""
    _require_312()


def test_l1_every_lock_block_is_found() -> None:
    _require_312()
    blocks = _foundation_blocks()
    assert inspect.getsource(foundation).count("with self._lock:") == LOCK_BLOCKS
    assert len(blocks) == LOCK_BLOCKS
    assert all(len(block.exits) >= 1 for block in blocks)


def test_l1_no_lock_exit_window_can_run_a_signal_handler() -> None:
    """(a) the entry gap is 0; (b) the exit window holds no eval-breaker
    instruction (and no instruction that can run code) before __exit__."""
    _require_312()
    violations = [v for block in _foundation_blocks() for v in _window_violations(block)]
    assert violations == []


def _mutated(
    code: types.CodeType, offset: int, replacement: Sequence[tuple[str, int]]
) -> types.CodeType:
    """``code`` with the instructions at ``offset`` overwritten (same length)."""
    raw = bytearray(code.co_code)
    new = bytearray()
    for name, arg in replacement:
        new += bytes([dis.opmap[name], arg])
        new += bytes(2 * dis._inline_cache_entries[dis.opmap[name]])  # type: ignore[attr-defined]
    raw[offset : offset + len(new)] = new
    return code.replace(co_code=bytes(raw))


def _with_swap() -> LockBlock:
    for block in _foundation_blocks():
        if block.exits[0][0].opname == "SWAP":
            return block
    raise AssertionError("no exit window starts with SWAP")


@pytest.mark.parametrize(
    "replacement",
    [
        [("CALL", 0)],  # over SWAP + three LOAD_CONST (CALL carries 3 cache units)
        [("JUMP_BACKWARD", 0)],
        [("RESUME", 0)],
        [("CALL_FUNCTION_EX", 0)],
    ],
    ids=lambda r: r[0][0],
)
def test_l1_a_breaker_inserted_into_an_exit_window_is_detected(
    replacement: list[tuple[str, int]],
) -> None:
    """Mutation: the static test detects an eval-breaker instruction placed
    in an exit window before __exit__."""
    _require_312()
    block = _with_swap()
    assert _window_violations(block) == []
    first = block.exits[0][0].offset if replacement[0][0] == "CALL" else block.exits[0][1].offset
    mutant = _mutated(block.code, first, replacement)
    names = [y.opname for y in dis.get_instructions(mutant)]
    assert replacement[0][0] in names
    found = [v for b in _lock_blocks(mutant) for v in _window_violations(b)]
    assert any(f"{replacement[0][0]} at" in v for v in found), found


# The dynamic counterpart: inject at every instruction of the locked
# methods and classify where a lock stays held. Held locks are expected
# exactly at the exit-window points (instrumentation only: no signal can
# run there under CPython 3.12), never anywhere else.


class _ProbeLock:
    """A non-blocking stand-in for the instance lock, so a lock left held by
    an injected exception is observed instead of deadlocking the test."""

    def __init__(self) -> None:
        self.inner = threading.Lock()

    def __enter__(self) -> bool:
        if not self.inner.acquire(blocking=False):
            raise _WouldBlock()
        return True

    def __exit__(self, *exc: object) -> None:
        self.inner.release()

    def locked(self) -> bool:
        return self.inner.locked()


class _WouldBlock(BaseException):
    pass


LOCKED_CODES = sorted(
    {block.code for block in _foundation_blocks()}, key=lambda c: (c.co_qualname, c.co_firstlineno)
)


def _window_points() -> set[tuple[types.CodeType, int]]:
    return {
        (block.code, y.offset) for block in _foundation_blocks() for w in block.exits for y in w
    }


def _probed(operation: str) -> tuple[Budget, OwnershipRegistry, SyntheticOwner]:
    budget = _budget(SCANS=6, reserve_SCANS=1, READ_BYTES=1000)
    registry = OwnershipRegistry()
    budget._lock = _ProbeLock()  # type: ignore[assignment]
    registry._lock = _ProbeLock()  # type: ignore[assignment]
    owner = _owner(Source(), budget=budget, registry=registry)
    OPERATIONS[operation][1](owner)
    return budget, registry, owner


def _lock_point(operation: str, index: int) -> tuple[str, tuple[types.CodeType, int] | None]:
    budget, registry, owner = _probed(operation)
    seen = [0]
    where: list[tuple[types.CodeType, int]] = []

    def on_instruction(code: Any, offset: int) -> None:
        seen[0] += 1
        if seen[0] == index:
            where.append((code, offset))
            raise KeyboardInterrupt("injected")

    with _watch(LOCKED_CODES, "INSTRUCTION", on_instruction):
        outcome = _call(lambda: OPERATIONS[operation][2](owner))
    held = budget._lock.locked() or registry._lock.locked()
    blocked = isinstance(outcome, _WouldBlock) or any("_WouldBlock" in f for f in owner.failures)
    if not (held or blocked):
        return "released", where[0] if where else None
    return "held", where[0] if where else None


@pytest.mark.parametrize("operation", list(OPERATIONS))
def test_l1_held_locks_occur_only_at_exit_window_points(operation: str) -> None:
    _require_312()
    _, _, owner = _probed(operation)
    seen: list[int] = []
    with _watch(LOCKED_CODES, "INSTRUCTION", lambda code, offset: seen.append(offset)):
        OPERATIONS[operation][2](owner)
    windows = _window_points()
    columns: Counter[str] = Counter()
    for index in range(1, len(seen) + 1):
        result, where = _lock_point(operation, index)
        assert where is not None
        if result == "held" and where in windows:
            columns["instrumentation-only"] += 1
        elif result == "held":
            columns["VIOLATION"] += 1
        else:
            columns["released"] += 1
            assert where not in windows, f"a window point released the lock: {where}"
    assert columns["VIOLATION"] == 0, columns
    if seen:  # pass/fail never take a lock; the others reach the windows
        assert columns["released"] > 0, columns
        assert columns["instrumentation-only"] > 0, columns
