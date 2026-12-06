"""D99: interruption-safe accounting and exclusive ownership (D98-01..05).

Faults are injected through ``sys.monitoring`` LINE events at named source lines (the
``# commit point`` / ``# after commit`` markers and a few call sites): the
injector raises a catchable exception or ``KeyboardInterrupt`` exactly once,
on the line event BEFORE that line runs. Nothing corrupts internal state;
every scenario goes through the supported API. Expected balances are
literals worked out by hand from the tables below (synthetic numbers; no
production limit is implied). Developer-authored regression tests, not
independent acceptance.
"""

from __future__ import annotations

import copy
import inspect
import pickle
import sys
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import pytest

from prototypes.c6_foundation.foundation import (
    AcquisitionPolicy,
    Budget,
    BudgetExceeded,
    ClaimStatus,
    Disposal,
    DuplicateOwnership,
    ForeignOwnership,
    FoundationError,
    InvalidSource,
    InvalidTransition,
    OwnershipRegistry,
    OwnerState,
    ReservationClosed,
    ReservationHandle,
    ReservationState,
    Resource,
    ResourceBalance,
    SourceDisposal,
    SyntheticOwner,
    Verification,
    _Gate,
)

R = Resource
RS = ReservationState
ZERO = ResourceBalance(0, 0, 0)

LIMITS = {
    R.INPUT_BYTES: 32,
    R.READ_BYTES: 100,
    R.WRITE_COPY_BYTES: 64,
    R.INVENTORY_ENTRIES: 4,
    R.TRAVERSAL_DEPTH: 3,
    R.SCANS: 4,
    R.SQLITE_UNITS: 12,
    R.TEMP_STORAGE_BYTES: 24,
}
RESERVE = {
    R.INPUT_BYTES: 0,
    R.READ_BYTES: 10,
    R.WRITE_COPY_BYTES: 0,
    R.INVENTORY_ENTRIES: 0,
    R.TRAVERSAL_DEPTH: 0,
    R.SCANS: 1,
    R.SQLITE_UNITS: 0,
    R.TEMP_STORAGE_BYTES: 4,
}


class Clock:
    def __init__(self, now: int = 0) -> None:
        self.t = now

    def now(self) -> int:
        return self.t


def _policy(**changes: int) -> AcquisitionPolicy:
    limits, reserve = dict(LIMITS), dict(RESERVE)
    for key, value in changes.items():
        if key.startswith("reserve_"):
            reserve[Resource[key.removeprefix("reserve_")]] = value
        else:
            limits[Resource[key]] = value
    return AcquisitionPolicy(limits=limits, cleanup_reserve=reserve, deadline=1000)


def _budget(clock: Any = None, **changes: int) -> Budget:
    return Budget(_policy(**changes), clock or Clock())


def _small() -> Budget:
    """READ_BYTES limit 10, no cleanup reserve: the D98-01 budget."""
    return _budget(READ_BYTES=10, reserve_READ_BYTES=0)


def _balance(budget: Budget, resource: Resource = R.READ_BYTES) -> ResourceBalance:
    return dict(budget.snapshot().balances)[resource]


def _states(budget: Budget) -> list[tuple[ReservationState, int, int]]:
    """(state, amount, actual) of every READ_BYTES record, in serial order."""
    return [
        (s, amount, actual)
        for _, r, _, amount, s, actual in budget.snapshot().reservations
        if r is R.READ_BYTES
    ]


class Source:
    def __init__(
        self,
        source_id: str = "src-1",
        size: int = 30,
        entries: tuple[int, ...] = (1, 2, 3),
        confirm: object = True,
        chunks: Sequence[bytes] | None = None,
    ) -> None:
        self.source_id = source_id
        self.size = size
        self.entries = entries
        self.confirm = confirm
        self.chunks = chunks
        self.reads: list[tuple[int, int]] = []
        self.disposals = 0

    def read_chunk(self, offset: int, length: int) -> bytes:
        self.reads.append((offset, length))
        if self.chunks is not None:
            return self.chunks[len(self.reads) - 1]
        return bytes((offset + i) % 251 for i in range(length))

    def dispose(self) -> object:
        self.disposals += 1
        return self.confirm


def _owner(
    source: Any = None,
    budget: Budget | None = None,
    registry: OwnershipRegistry | None = None,
    chunk: int = 8,
    **kwargs: Any,
) -> SyntheticOwner:
    return SyntheticOwner(
        source=source or Source(),  # type: ignore[arg-type]
        budget=budget or _budget(),
        registry=registry or OwnershipRegistry(),
        chunk=chunk,
        **kwargs,
    )


def _state(owner: SyntheticOwner) -> OwnerState:
    return owner.state


# =====================================================================
# Controlled fault injection
# =====================================================================


def _line(func: Callable[..., object], marker: str) -> int:
    lines, start = inspect.getsourcelines(func)
    hits = [start + i for i, text in enumerate(lines) if marker in text]
    assert len(hits) == 1, (func.__qualname__, marker, hits)
    return hits[0]


@dataclass
class At:
    """Raise ``error`` (or only run ``hook``) once, before ``marker`` runs in
    ``func``; with ``caller``, only when ``func`` was called from it."""

    func: Callable[..., object]
    marker: str
    error: BaseException | None = None
    caller: Callable[..., object] | None = None
    hook: Callable[[], None] | None = None
    fired: int = 0


COMMIT = "# commit point"
AFTER = "# after commit"


_TOOL = 4  # a sys.monitoring tool id not used by pytest or coverage here


@contextmanager
def _inject(*points: At, repeat: bool = False) -> Iterator[tuple[At, ...]]:
    """Fire each point on the LINE event of its marker (before the line
    runs). ``sys.monitoring`` (unlike ``sys.settrace``) stays active after a
    callback raises, so several points can fire in one scenario."""
    table: dict[object, list[tuple[int, At]]] = {}
    for point in points:
        table.setdefault(point.func.__code__, []).append((_line(point.func, point.marker), point))
    monitoring = sys.monitoring

    def on_line(code: object, line: int) -> None:
        for at, point in table.get(code, ()):
            if line != at or (point.fired and not repeat):
                continue
            if point.caller is not None:
                back = sys._getframe(1).f_back  # the monitored frame's caller
                if back is None or back.f_code is not point.caller.__code__:
                    continue
            point.fired += 1
            if point.hook is not None:
                point.hook()
            if point.error is not None:
                raise point.error

    monitoring.use_tool_id(_TOOL, "d99-fault-injection")
    try:
        monitoring.register_callback(_TOOL, monitoring.events.LINE, on_line)
        for code in table:
            monitoring.set_local_events(_TOOL, code, monitoring.events.LINE)  # type: ignore[arg-type]
        yield points
    finally:
        for code in table:
            monitoring.set_local_events(_TOOL, code, 0)  # type: ignore[arg-type]
        monitoring.register_callback(_TOOL, monitoring.events.LINE, None)
        monitoring.free_tool_id(_TOOL)
    if not repeat:
        for point in points:
            assert point.fired == 1, f"{point.func.__qualname__} {point.marker!r} did not fire"


def _commit(op: Callable[..., object], where: str, error: BaseException) -> At:
    marker = COMMIT if where == "pre" else AFTER
    return At(Budget._commit, marker, error, caller=op)


ERRORS = pytest.mark.parametrize(
    "error", [RuntimeError("injected"), KeyboardInterrupt()], ids=["exc", "interrupt"]
)


# =====================================================================
# D98-01 / D99-B: one commit point per accounting operation
# =====================================================================


@ERRORS
def test_d98_01_settle_interrupted_before_its_commit_creates_no_capacity(
    error: BaseException,
) -> None:
    # D98-01 exactly: limit 10, reserve 10, begin, interrupt settle between
    # the held subtraction and the consumed addition (D97 lines 427-428).
    budget = _small()
    handle = budget.reserve(R.READ_BYTES, 10)
    budget.begin(handle)
    with _inject(_commit(Budget.settle, "pre", error)), pytest.raises(type(error)):
        budget.settle(handle, 10)
    assert budget.state_of(handle) is RS.IN_PROGRESS
    assert _balance(budget) == ResourceBalance(0, 10, 0)  # still held, not 0/0/0
    assert budget.remaining(R.READ_BYTES) == 0
    assert budget.abandon(handle) is RS.UNRESOLVED  # D97: held -10, remaining 10
    assert _balance(budget) == ResourceBalance(0, 0, 10)
    assert budget.remaining(R.READ_BYTES) == 0
    before = budget.snapshot()
    with pytest.raises(BudgetExceeded):  # D97 accepted this second spend of 10
        budget.spend(R.READ_BYTES, 10)
    assert budget.snapshot() == before


@ERRORS
def test_settle_interrupted_after_its_commit_keeps_the_consumption(error: BaseException) -> None:
    budget = _small()
    handle = budget.reserve(R.READ_BYTES, 10)
    budget.begin(handle)
    with _inject(_commit(Budget.settle, "post", error)), pytest.raises(type(error)):
        budget.settle(handle, 10)
    # the caller did not see the result, but can tell that it committed ...
    assert budget.state_of(handle) is RS.SETTLED
    assert _balance(budget) == ResourceBalance(10, 0, 0)
    # ... and cannot apply it twice
    with pytest.raises(ReservationClosed):
        budget.settle(handle, 10)
    assert budget.abandon(handle) is RS.SETTLED  # a closed record is left alone
    assert _balance(budget) == ResourceBalance(10, 0, 0)
    with pytest.raises(BudgetExceeded):
        budget.spend(R.READ_BYTES, 1)


def _prepared(b: Budget) -> ReservationHandle:
    return b.prepare(R.READ_BYTES, 10)


def _reserved(b: Budget) -> ReservationHandle:
    return b.reserve(R.READ_BYTES, 10)


def _begun(b: Budget) -> ReservationHandle:
    handle = b.reserve(R.READ_BYTES, 10)
    b.begin(handle)
    return handle


def _none(_b: Budget) -> None:
    return None


Op = Callable[[Budget, Any], object]
# (operation, the function that commits, setup, the READ records and balance
#  before the commit, and after it). Limit 10, no reserve; amounts by hand.
Case = tuple[Op, Callable[..., object], Callable[[Budget], Any], tuple[Any, ...], tuple[Any, ...]]
MATRIX: dict[str, Case] = {
    "prepare": (
        lambda b, _h: b.prepare(R.READ_BYTES, 10),
        Budget.prepare,
        _none,
        ([], ZERO, 10),
        ([(RS.PREPARED, 10, 0)], ZERO, 10),
    ),
    "commit_reservation": (
        lambda b, h: b.commit_reservation(h),
        Budget.commit_reservation,
        _prepared,
        ([(RS.PREPARED, 10, 0)], ZERO, 10),
        ([(RS.RESERVED, 10, 0)], ResourceBalance(0, 10, 0), 0),
    ),
    "reserve": (
        lambda b, _h: b.reserve(R.READ_BYTES, 10),
        Budget.reserve,
        _none,
        ([], ZERO, 10),
        ([(RS.RESERVED, 10, 0)], ResourceBalance(0, 10, 0), 0),
    ),
    "begin": (
        lambda b, h: b.begin(h),
        Budget.begin,
        _reserved,
        ([(RS.RESERVED, 10, 0)], ResourceBalance(0, 10, 0), 0),
        ([(RS.IN_PROGRESS, 10, 0)], ResourceBalance(0, 10, 0), 0),
    ),
    "settle": (
        lambda b, h: b.settle(h, 6),
        Budget.settle,
        _begun,
        ([(RS.IN_PROGRESS, 10, 0)], ResourceBalance(0, 10, 0), 0),
        ([(RS.SETTLED, 10, 6)], ResourceBalance(6, 0, 0), 4),
    ),
    "hold_unresolved": (
        lambda b, h: b.hold_unresolved(h),
        Budget.hold_unresolved,
        _begun,
        ([(RS.IN_PROGRESS, 10, 0)], ResourceBalance(0, 10, 0), 0),
        ([(RS.UNRESOLVED, 10, 0)], ResourceBalance(0, 0, 10), 0),
    ),
    "release": (
        lambda b, h: b.release(h),
        Budget.release,
        _reserved,
        ([(RS.RESERVED, 10, 0)], ResourceBalance(0, 10, 0), 0),
        ([(RS.RELEASED, 10, 0)], ZERO, 10),
    ),
    "abandon-reserved": (
        lambda b, h: b.abandon(h),
        Budget.abandon,
        _reserved,
        ([(RS.RESERVED, 10, 0)], ResourceBalance(0, 10, 0), 0),
        ([(RS.RELEASED, 10, 0)], ZERO, 10),
    ),
    "abandon-begun-unknown": (
        lambda b, h: b.abandon(h),
        Budget.abandon,
        _begun,
        ([(RS.IN_PROGRESS, 10, 0)], ResourceBalance(0, 10, 0), 0),
        ([(RS.UNRESOLVED, 10, 0)], ResourceBalance(0, 0, 10), 0),
    ),
    "abandon-begun-known": (
        lambda b, h: b.abandon(h, 6),
        Budget.abandon,
        _begun,
        ([(RS.IN_PROGRESS, 10, 0)], ResourceBalance(0, 10, 0), 0),
        ([(RS.SETTLED, 10, 6)], ResourceBalance(6, 0, 0), 4),
    ),
    "spend": (
        lambda b, _h: b.spend(R.READ_BYTES, 10),
        Budget.spend,
        _none,
        ([], ZERO, 10),
        ([(RS.SETTLED, 10, 10)], ResourceBalance(10, 0, 0), 0),
    ),
    "consume": (
        lambda b, h: b.consume(h),
        Budget.consume,
        _prepared,
        ([(RS.PREPARED, 10, 0)], ZERO, 10),
        ([(RS.SETTLED, 10, 10)], ResourceBalance(10, 0, 0), 0),
    ),
}


@ERRORS
@pytest.mark.parametrize("where", ["pre", "post"])
@pytest.mark.parametrize("name", sorted(MATRIX))
def test_every_mutating_operation_is_all_or_nothing(
    name: str, where: str, error: BaseException
) -> None:
    op, committer, setup, before, after = MATRIX[name]
    budget = _small()
    handle = setup(budget)
    with _inject(_commit(committer, where, error)), pytest.raises(type(error)):
        op(budget, handle)
    records, balance, remaining = before if where == "pre" else after
    assert _states(budget) == records
    assert _balance(budget) == balance
    assert budget.remaining(R.READ_BYTES) == remaining
    for resource in R:  # every other resource is untouched
        if resource is not R.READ_BYTES:
            assert _balance(budget, resource) == ZERO
    # The caller who holds a handle can read the committed state and close
    # it conservatively; recovery never adds capacity.
    if handle is not None:
        assert budget.state_of(handle) is records[0][0]
        prior = _balance(budget)
        budget.abandon(handle)
        closed = _balance(budget)
        # incurred consumption stays; what began stays held as unresolved;
        # only what never began is returned
        assert closed.consumed == prior.consumed
        assert closed.held == 0
        began = records[0][0] is RS.IN_PROGRESS
        assert closed.unresolved == prior.unresolved + (prior.held if began else 0)
        assert budget.remaining(R.READ_BYTES) == 10 - closed.consumed - closed.unresolved
        assert budget.outstanding() == 0


@pytest.mark.parametrize("name", sorted(MATRIX))
def test_a_completed_operation_cannot_be_applied_twice(name: str) -> None:
    op, _committer, setup, _before, after = MATRIX[name]
    budget = _small()
    handle = setup(budget)
    op(budget, handle)
    committed = budget.snapshot()
    if name.startswith("abandon"):
        assert budget.abandon(handle) is after[0][0][0]  # closed: left alone
    elif handle is not None:
        with pytest.raises(ReservationClosed):
            op(budget, handle)
    assert budget.snapshot() == committed
    assert _states(budget) == after[0]


def test_a_reservation_whose_handle_is_lost_stays_held() -> None:
    # reserve() commits and returns in one call: an interruption after the
    # commit loses the handle. The reservation stays held (no capacity is
    # created) and is reported as unresolved accounting.
    budget = _small()
    lost = _commit(Budget.reserve, "post", KeyboardInterrupt())
    with _inject(lost), pytest.raises(KeyboardInterrupt):
        budget.reserve(R.READ_BYTES, 10)
    assert _balance(budget) == ResourceBalance(0, 10, 0)
    assert budget.remaining(R.READ_BYTES) == 0
    assert budget.outstanding() == 1
    # The recoverable form keeps the handle from before the commit.
    recoverable = _budget(READ_BYTES=10, reserve_READ_BYTES=0)
    handle = recoverable.prepare(R.READ_BYTES, 10)
    kept = _commit(Budget.commit_reservation, "post", KeyboardInterrupt())
    with _inject(kept), pytest.raises(KeyboardInterrupt):
        recoverable.commit_reservation(handle)
    assert recoverable.state_of(handle) is RS.RESERVED
    with pytest.raises(ReservationClosed):  # not committed twice
        recoverable.commit_reservation(handle)
    assert recoverable.abandon(handle) is RS.RELEASED
    assert recoverable.remaining(R.READ_BYTES) == 10


def test_a_prepared_handle_holds_nothing_and_cannot_start_work() -> None:
    budget = _small()
    handle = budget.prepare(R.READ_BYTES, 10)
    assert budget.state_of(handle) is RS.PREPARED
    assert budget.outstanding() == 0
    operations: tuple[Callable[[], object], ...] = (
        lambda: budget.begin(handle),
        lambda: budget.settle(handle, 1),
        lambda: budget.hold_unresolved(handle),
    )
    for operation in operations:
        before = budget.snapshot()
        with pytest.raises(ReservationClosed):
            operation()
        assert budget.snapshot() == before
    taken = budget.reserve(R.READ_BYTES, 10)  # the prepared one reserved nothing
    before = budget.snapshot()
    with pytest.raises(BudgetExceeded):
        budget.commit_reservation(handle)
    assert budget.snapshot() == before  # a refusal changes nothing
    assert budget.state_of(handle) is RS.PREPARED
    budget.release(taken)
    budget.commit_reservation(handle)
    assert _balance(budget) == ResourceBalance(0, 10, 0)


def test_known_actual_on_abandon_is_validated_before_any_change() -> None:
    budget = _small()
    handle = _begun(budget)
    before = budget.snapshot()
    for bad in (11, -1, True, 1.0):
        with pytest.raises(FoundationError):
            budget.abandon(handle, bad)  # type: ignore[arg-type]
        assert budget.snapshot() == before


def test_a_paused_settlement_excludes_other_operations_until_it_commits() -> None:
    # Deterministic: the settling thread stops just before its commit (inside
    # the budget's lock); a concurrent abandon must wait and then find the
    # reservation SETTLED, never interleave with half an update.
    budget = _small()
    handle = _begun(budget)
    paused, resume = threading.Event(), threading.Event()
    seen: list[ReservationState] = []
    errors: list[BaseException] = []

    def pause() -> None:
        paused.set()
        assert resume.wait(timeout=10)

    def settle() -> None:
        try:
            with _inject(At(Budget._commit, COMMIT, caller=Budget.settle, hook=pause)):
                budget.settle(handle, 7)
        except BaseException as exc:  # noqa: BLE001 -- recorded and asserted below
            errors.append(exc)

    def abandon() -> None:
        seen.append(budget.abandon(handle))

    first = threading.Thread(target=settle)
    first.start()
    assert paused.wait(timeout=10)
    second = threading.Thread(target=abandon)
    second.start()
    second.join(timeout=0.2)
    assert second.is_alive()  # it waits on the lock (bounded check)
    resume.set()
    first.join(timeout=10)
    second.join(timeout=10)
    assert not first.is_alive()
    assert not second.is_alive()
    assert errors == []
    assert seen == [RS.SETTLED]
    assert _balance(budget) == ResourceBalance(7, 0, 0)


def test_racing_terminal_operations_close_a_reservation_once() -> None:
    budget = _small()
    handle = _begun(budget)
    gate = threading.Barrier(6)
    results: list[str] = []

    def run(index: int) -> None:
        gate.wait(timeout=10)
        try:
            if index % 3 == 0:
                budget.settle(handle, 4)
                results.append("settle-committed")
            elif index % 3 == 1:
                budget.hold_unresolved(handle)
                results.append("hold-committed")
            else:
                results.append(f"abandon-saw-{budget.abandon(handle).value}")
        except ReservationClosed:
            results.append("refused")

    threads = [threading.Thread(target=run, args=(i,)) for i in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not any(t.is_alive() for t in threads)
    assert len(results) == 6
    explicit = results.count("settle-committed") + results.count("hold-committed")
    assert explicit <= 1  # at most one explicit terminal commit
    final = budget.state_of(handle)
    expected = {RS.SETTLED: ResourceBalance(4, 0, 0), RS.UNRESOLVED: ResourceBalance(0, 0, 10)}
    assert final in expected
    assert _balance(budget) == expected[final]
    if "settle-committed" in results:
        assert final is RS.SETTLED


# =====================================================================
# D98-04 / D99-E: a Budget cannot be duplicated
# =====================================================================


def test_d98_04_a_budget_cannot_be_copied_pickled_or_cloned() -> None:
    budget = _budget()
    handle = budget.reserve(R.READ_BYTES, 5)
    before = budget.snapshot()
    for duplicate in (copy.copy, copy.deepcopy, pickle.dumps):
        with pytest.raises(TypeError):
            duplicate(budget)
    with pytest.raises(TypeError):
        vars(budget)  # no instance dictionary to clone
    assert budget.snapshot() == before
    alias = budget  # an alias is the same object, not a copy
    alias.begin(handle)
    alias.settle(handle, 5)
    assert _balance(budget) == ResourceBalance(5, 0, 0)


def test_an_explicitly_shared_budget_still_serves_two_owners() -> None:
    budget = _budget()
    registry = OwnershipRegistry()
    first = _owner(Source("a", size=10, entries=(1,)), budget=budget, registry=registry)
    second = _owner(Source("b", size=12, entries=(1,)), budget=budget, registry=registry)
    first.acquire()
    second.acquire()
    assert budget.consumed(R.READ_BYTES) == 22
    assert budget.consumed(R.WRITE_COPY_BYTES) == 22
    first.dispose()
    second.dispose()
    assert registry.held() == ()
    assert budget.consumed(R.SCANS) == 4  # 2 acquisitions + 2 cleanup scans


# =====================================================================
# D98-02 / D99-C: recoverable claim registration
# =====================================================================


def test_d98_02_a_committed_but_undelivered_claim_stays_with_its_owner() -> None:
    registry = OwnershipRegistry()
    source = Source("x")
    owner = _owner(source, registry=registry)
    commit = At(
        OwnershipRegistry._commit, AFTER, KeyboardInterrupt(), caller=OwnershipRegistry.commit_claim
    )
    with _inject(commit), pytest.raises(KeyboardInterrupt):
        owner.acquire()
    assert registry.held() == ("x",)
    assert _state(owner) is OwnerState.FAILED  # not UNACQUIRED: it owns x
    done = owner.completion()
    assert done.claim is ClaimStatus.HELD
    assert done.ownership_unresolved
    assert source.reads == []
    owner.dispose()
    assert source.disposals == 1  # D97: 0 disposals yet "DISPOSED"
    assert registry.held() == ()
    done = owner.completion()
    assert (done.disposal, done.claim, done.ownership_unresolved) == (
        Disposal.DISPOSED,
        ClaimStatus.RELEASED,
        False,
    )
    assert done.source_disposal is SourceDisposal.CONFIRMED
    assert not done.eligible_for_success
    assert done.reasons[0] == "during claim: KeyboardInterrupt()"


@pytest.mark.parametrize(
    ("func", "marker", "registered", "claim"),
    [
        (OwnershipRegistry.prepare_claim, COMMIT, (), None),
        (OwnershipRegistry.prepare_claim, AFTER, (), None),
        (OwnershipRegistry.commit_claim, COMMIT, (), ClaimStatus.UNCOMMITTED),
    ],
    ids=["before-registration", "prepared-undelivered", "commit-not-reached"],
)
@ERRORS
def test_an_interrupted_claim_that_did_not_commit_owns_nothing(
    func: Callable[..., object],
    marker: str,
    registered: tuple[str, ...],
    claim: ClaimStatus | None,
    error: BaseException,
) -> None:
    registry = OwnershipRegistry()
    source = Source("x")
    owner = _owner(source, registry=registry)
    point = At(OwnershipRegistry._commit, marker, error, caller=func)
    with _inject(point), pytest.raises(type(error)) as raised:
        owner.acquire()
    assert raised.value is error
    assert registry.held() == registered
    assert _state(owner) is OwnerState.FAILED
    done = owner.completion()
    assert done.claim is claim
    assert not done.ownership_unresolved
    owner.dispose()  # nothing was registered: nothing to reclaim
    assert source.disposals == 0
    done = owner.completion()
    assert done.disposal is Disposal.DISPOSED
    assert done.source_disposal is SourceDisposal.NOT_ATTEMPTED
    assert not done.eligible_for_success
    # the identifier is free for another owner
    _owner(Source("x"), registry=registry).acquire()
    assert registry.held() == ("x",)


def test_a_failed_recovery_query_is_recorded_and_the_primary_kept() -> None:
    registry = OwnershipRegistry()
    owner = _owner(Source("x"), registry=registry)
    primary, secondary = KeyboardInterrupt(), RuntimeError("status unavailable")
    points = (
        At(OwnershipRegistry._commit, AFTER, primary, caller=OwnershipRegistry.commit_claim),
        At(OwnershipRegistry.status, "with self._lock", secondary),
    )
    with _inject(*points), pytest.raises(KeyboardInterrupt) as raised:
        owner.acquire()
    assert raised.value is primary
    assert owner.failures == (
        "during claim: KeyboardInterrupt()",
        "claim recovery: RuntimeError('status unavailable')",
    )
    assert _state(owner) is OwnerState.FAILED
    # the exact claim was kept, so its status is still determinable
    assert owner.completion().claim is ClaimStatus.HELD
    owner.dispose()
    assert registry.held() == ()
    assert owner.source.disposals == 1


def test_a_duplicate_claim_is_refused_and_leaves_the_owner_unacquired() -> None:
    registry = OwnershipRegistry()
    _owner(Source("x"), registry=registry).acquire()
    late = _owner(Source("x"), registry=registry)
    with pytest.raises(DuplicateOwnership):
        late.acquire()
    assert _state(late) is OwnerState.UNACQUIRED
    assert late.completion().claim is None
    assert registry.held() == ("x",)


def test_claim_status_is_owner_bound_and_exact() -> None:
    registry = OwnershipRegistry()
    alice, bob = object(), object()
    token = registry.prepare_claim("r", alice)
    assert registry.status(token, alice) is ClaimStatus.UNCOMMITTED
    assert registry.held() == ()
    with pytest.raises(ForeignOwnership, match="another owner"):
        registry.status(token, bob)
    with pytest.raises(ForeignOwnership, match="another owner"):
        registry.commit_claim(token, bob)
    registry.commit_claim(token, alice)
    with pytest.raises(InvalidTransition):  # committed once only
        registry.commit_claim(token, alice)
    assert registry.status(token, alice) is ClaimStatus.HELD
    registry.begin_disposal(token, alice)
    assert registry.status(token, alice) is ClaimStatus.DISPOSING
    with pytest.raises(DuplicateOwnership):  # still owned while disposing
        registry.claim("r", bob)
    registry.release(token, alice)
    assert registry.status(token, alice) is ClaimStatus.RELEASED
    with pytest.raises(ForeignOwnership, match="stale"):
        registry.begin_disposal(token, alice)


# =====================================================================
# D98-03 / D99-D: exclusive disposal authority
# =====================================================================


def test_d98_03_an_owner_cannot_be_copied_or_pickled() -> None:
    registry = OwnershipRegistry()
    source = Source("x")
    owner = _owner(source, registry=registry)
    owner.acquire()
    for duplicate in (copy.copy, copy.deepcopy, pickle.dumps):
        with pytest.raises(TypeError):
            duplicate(owner)
    assert source.disposals == 0
    assert registry.held() == ("x",)
    owner.dispose()
    assert source.disposals == 1


@pytest.mark.parametrize("own_gate", [False, True], ids=["shared-gate", "own-gate"])
def test_a_forged_stale_owner_cannot_dispose_the_new_owners_source(own_gate: bool) -> None:
    # D98-03 with the copy forged around the API (object.__new__ and the
    # instance dictionary). D101: the per-call lock is released when a call
    # ends, so a shared lock no longer refuses the forgery by itself (in
    # D99 the gate stayed taken forever, which also stranded interrupted
    # disposals, D100-02). With either lock the forgery reaches the
    # registry, which binds the claim to the ORIGINAL owner object and
    # refuses it: before any side effect. D103: the gate is held by the
    # running invocation only; shared or not, it refuses nothing here.
    registry = OwnershipRegistry()
    source = Source("x")
    first = _owner(source, registry=registry)
    first.acquire()
    forged = object.__new__(SyntheticOwner)
    forged.__dict__.update(first.__dict__)
    if own_gate:
        forged.__dict__["_gate"] = _Gate()  # D103: the gate of its own
    first.dispose()
    assert source.disposals == 1
    second = _owner(source, registry=registry)
    second.acquire()
    forged.dispose()  # an ordinary refusal is recorded, not raised
    assert forged.state is OwnerState.CLEANUP_INCOMPLETE
    assert "cleanup: ForeignOwnership('the token belongs to another owner')" in (forged.failures)
    assert source.disposals == 1  # D97: 2 (the new owner's source)
    assert registry.held() == ("x",)
    assert _state(second) is OwnerState.RETAINED
    second.dispose()
    assert source.disposals == 2
    assert registry.held() == ()


def test_stale_and_foreign_tokens_are_refused_before_any_side_effect() -> None:
    registry = OwnershipRegistry()
    old = registry.claim("x", "owner-1")
    registry.begin_disposal(old, "owner-1")
    registry.release(old, "owner-1")
    new = registry.claim("x", "owner-2")
    for presented, by in ((old, "owner-1"), (new, "owner-1"), (old, "owner-2")):
        with pytest.raises(ForeignOwnership):
            registry.begin_disposal(presented, by)
        with pytest.raises(ForeignOwnership):
            registry.release(presented, by)
    assert registry.status(new, "owner-2") is ClaimStatus.HELD
    assert registry.held() == ("x",)


class Blocking(Source):
    def __init__(self) -> None:
        super().__init__("x")
        self.entered = threading.Event()
        self.proceed = threading.Event()

    def dispose(self) -> object:
        self.disposals += 1
        self.entered.set()
        assert self.proceed.wait(timeout=10)
        return True


def test_concurrent_disposal_and_acquisition_while_disposing() -> None:
    registry = OwnershipRegistry()
    source = Blocking()
    owner = _owner(source, registry=registry)
    owner.acquire()
    errors: list[BaseException] = []

    def dispose() -> None:
        try:
            owner.dispose()
        except BaseException as exc:  # noqa: BLE001 -- asserted below
            errors.append(exc)

    worker = threading.Thread(target=dispose)
    worker.start()
    assert source.entered.wait(timeout=10)
    with pytest.raises(InvalidTransition, match="busy"):
        owner.dispose()  # a simultaneous second disposal does nothing
    contender = _owner(Source("x"), registry=registry)
    with pytest.raises(DuplicateOwnership):  # no acquisition while disposing
        contender.acquire()
    assert owner.completion().claim is ClaimStatus.DISPOSING
    source.proceed.set()
    worker.join(timeout=10)
    assert not worker.is_alive()
    assert errors == []
    assert source.disposals == 1
    assert _state(owner) is OwnerState.DISPOSED
    _owner(Source("x"), registry=registry).acquire()


@pytest.mark.parametrize(
    ("point", "disposals", "claim", "source_state", "state"),
    [
        (
            At(
                OwnershipRegistry._commit,
                COMMIT,
                KeyboardInterrupt(),
                caller=OwnershipRegistry.begin_disposal,
            ),
            0,
            ClaimStatus.HELD,
            SourceDisposal.NOT_ATTEMPTED,
            OwnerState.CLEANUP_INCOMPLETE,
        ),
        (
            At(
                OwnershipRegistry._commit,
                AFTER,
                KeyboardInterrupt(),
                caller=OwnershipRegistry.begin_disposal,
            ),
            0,
            ClaimStatus.DISPOSING,
            SourceDisposal.NOT_ATTEMPTED,
            OwnerState.CLEANUP_INCOMPLETE,
        ),
        (
            At(Source.dispose, "self.disposals += 1", KeyboardInterrupt()),
            0,
            ClaimStatus.DISPOSING,
            SourceDisposal.UNCONFIRMED,
            OwnerState.CLEANUP_INCOMPLETE,
        ),
        (
            At(
                OwnershipRegistry._commit,
                COMMIT,
                KeyboardInterrupt(),
                caller=OwnershipRegistry.release,
            ),
            1,
            ClaimStatus.DISPOSING,
            SourceDisposal.CONFIRMED,
            OwnerState.CLEANUP_INCOMPLETE,
        ),
        (
            At(
                OwnershipRegistry._commit,
                AFTER,
                KeyboardInterrupt(),
                caller=OwnershipRegistry.release,
            ),
            1,
            ClaimStatus.RELEASED,
            SourceDisposal.CONFIRMED,
            OwnerState.DISPOSED,
        ),
    ],
    ids=["authority-pre", "authority-post", "side-effect", "release-pre", "release-post"],
)
def test_an_interruption_at_each_disposal_point(
    point: At,
    disposals: int,
    claim: ClaimStatus,
    source_state: SourceDisposal,
    state: OwnerState,
) -> None:
    point.fired = 0
    registry = OwnershipRegistry()
    source = Source("x")
    owner = _owner(source, registry=registry)
    owner.acquire()
    owner.submit_for_verification(1, 1)
    owner.pass_verification()
    with _inject(point), pytest.raises(KeyboardInterrupt):
        owner.dispose()
    assert source.disposals == disposals
    done = owner.completion()
    assert (done.state, done.claim, done.source_disposal) == (state, claim, source_state)
    assert done.ownership_unresolved is (claim is not ClaimStatus.RELEASED)
    assert not done.eligible_for_success  # the interruption is recorded
    assert "cleanup: KeyboardInterrupt()" in done.reasons
    if claim is ClaimStatus.RELEASED:
        assert done.disposal is Disposal.DISPOSED
        assert registry.held() == ()
    else:
        assert done.disposal is Disposal.CLEANUP_INCOMPLETE
        assert registry.held() == ("x",)
        with pytest.raises(DuplicateOwnership):  # responsibility stays explicit
            _owner(Source("x"), registry=registry).acquire()
    # D101 (D100-02): an interruption before the side effect started, or
    # after it was confirmed, is recoverable by calling dispose again; an
    # attempted-but-unconfirmed side effect and a committed release are
    # refused. Either way the source is disposed at most once.
    recoverable = (
        source_state is not SourceDisposal.UNCONFIRMED and claim is not ClaimStatus.RELEASED
    )
    if recoverable:
        owner.dispose()
        assert owner.completion().disposal is Disposal.DISPOSED
        assert registry.held() == ()
        assert source.disposals == 1
    else:
        with pytest.raises(InvalidTransition):  # never a blind repeat
            owner.dispose()
        assert source.disposals == disposals


@pytest.mark.parametrize(
    ("source", "budget", "expected"),
    [
        (Source(confirm=True), None, SourceDisposal.CONFIRMED),
        (Source(confirm=False), None, SourceDisposal.UNCONFIRMED),
        (Source(), "exhausted", SourceDisposal.NOT_ATTEMPTED),
    ],
    ids=["confirmed", "unconfirmed", "not-attempted"],
)
def test_attempted_confirmed_and_unattempted_disposal_are_distinct(
    source: Source, budget: str | None, expected: SourceDisposal
) -> None:
    b = _budget(SCANS=1, reserve_SCANS=0) if budget else _budget()
    owner = _owner(source, budget=b)
    owner.acquire()
    owner.dispose()
    done = owner.completion()
    assert done.source_disposal is expected
    assert source.disposals == (0 if expected is SourceDisposal.NOT_ATTEMPTED else 1)
    assert done.ownership_unresolved is (expected is not SourceDisposal.CONFIRMED)


# =====================================================================
# D98-05 / D99-F: authorization before the protected operation
# =====================================================================


class Assembler:
    def __init__(self, result: Callable[[Sequence[bytes]], object] | None = None) -> None:
        self.calls = 0
        self.result = result

    def __call__(self, parts: Sequence[bytes]) -> object:
        self.calls += 1
        return self.result(parts) if self.result else b"".join(parts)


@pytest.mark.parametrize("write_limit", [0, 3, 29])
def test_d98_05_an_insufficient_copy_budget_prevents_reading_and_assembly(
    write_limit: int,
) -> None:
    # D97 read b'ab' and b'cd' and assembled b'abcd' before refusing.
    assembler = Assembler()
    size = 4 if write_limit < 4 else 30
    chunks = [b"ab", b"cd"] if size == 4 else None
    source = Source(size=size, chunks=chunks)
    owner = _owner(
        source, budget=_budget(WRITE_COPY_BYTES=write_limit), chunk=2, assembler=assembler
    )
    with pytest.raises(BudgetExceeded):
        owner.acquire()
    assert assembler.calls == 0
    assert source.reads == []
    assert _balance(owner.budget, R.READ_BYTES) == ZERO
    assert _balance(owner.budget, R.WRITE_COPY_BYTES) == ZERO
    assert owner.retained is None
    assert _state(owner) is OwnerState.FAILED


def test_the_copy_is_reserved_before_reads_and_begun_before_assembly() -> None:
    observed: list[tuple[str, ResourceBalance]] = []
    budget = _budget()

    class Watching(Source):
        def read_chunk(self, offset: int, length: int) -> bytes:
            observed.append(("read", _balance(budget, R.WRITE_COPY_BYTES)))
            return super().read_chunk(offset, length)

    def assemble(parts: Sequence[bytes]) -> bytes:
        write = [
            s for _, r, _, _, s, _ in budget.snapshot().reservations if r is R.WRITE_COPY_BYTES
        ]
        assert write == [RS.IN_PROGRESS]
        observed.append(("assemble", _balance(budget, R.WRITE_COPY_BYTES)))
        return b"".join(parts)

    owner = _owner(Watching(), budget=budget, assembler=Assembler(assemble))
    owner.acquire()
    assert observed == [("read", ResourceBalance(0, 30, 0))] * 4 + [
        ("assemble", ResourceBalance(0, 30, 0))
    ]
    assert _balance(budget, R.WRITE_COPY_BYTES) == ResourceBalance(30, 0, 0)


def _exhausted(_parts: Sequence[bytes]) -> bytes:
    raise MemoryError("synthetic")


@pytest.mark.parametrize(
    ("result", "error"),
    [
        (_exhausted, MemoryError),
        (lambda parts: b"".join(parts) + b"!", InvalidSource),
        (lambda parts: bytearray(b"".join(parts)), InvalidSource),
    ],
    ids=["raises", "too-long", "not-bytes"],
)
def test_an_uncertain_assembly_keeps_a_conservative_hold(
    result: Callable[[Sequence[bytes]], object], error: type[BaseException]
) -> None:
    owner = _owner(assembler=Assembler(result))
    with pytest.raises(error):
        owner.acquire()
    # The copy began: its use is unknown and is never reported as zero.
    assert _balance(owner.budget, R.WRITE_COPY_BYTES) == ResourceBalance(0, 0, 30)
    assert owner.budget.remaining(R.WRITE_COPY_BYTES) == 34
    assert _balance(owner.budget, R.READ_BYTES) == ResourceBalance(30, 0, 0)
    owner.dispose()
    done = owner.completion()
    assert done.accounting_unresolved
    assert not done.eligible_for_success


def test_an_interrupted_copy_settlement_keeps_the_known_use() -> None:
    # Settlements during acquisition: 4 chunk reads, then the copy (5th).
    # Interrupt the 5th just before its commit: the copy's size was already
    # known, so the recovery settles it rather than holding it unresolved.
    owner = _owner()
    calls = {"n": 0}

    def fifth() -> None:
        calls["n"] += 1
        if calls["n"] == 5:
            raise KeyboardInterrupt

    point = At(Budget._commit, COMMIT, caller=Budget.settle, hook=fifth)
    with pytest.raises(KeyboardInterrupt), _inject(point, repeat=True):
        owner.acquire()
    assert calls["n"] == 5
    assert _balance(owner.budget, R.WRITE_COPY_BYTES) == ResourceBalance(30, 0, 0)
    assert _balance(owner.budget, R.READ_BYTES) == ResourceBalance(30, 0, 0)
    assert owner.budget.outstanding() == 0
    assert _state(owner) is OwnerState.FAILED
    assert owner.retained is None


# =====================================================================
# D99-G: completion stays observable and accurate
# =====================================================================


class FailingClock:
    def __init__(self, error: BaseException) -> None:
        self.error = error
        self.armed = False

    def now(self) -> int:
        if self.armed:
            raise self.error
        return 0


def test_a_failing_clock_leaves_the_deadline_unknown_not_eligible() -> None:
    clock = FailingClock(RuntimeError("clock down"))
    owner = _owner(budget=Budget(_policy(), clock))
    owner.acquire()
    owner.submit_for_verification(1, 1)
    owner.pass_verification()
    owner.dispose()
    clock.armed = True
    done = owner.completion()
    assert done.deadline_expired is None
    assert "deadline status unknown: RuntimeError('clock down')" in done.reasons
    assert (done.operation_succeeded, done.verification, done.disposal) == (
        True,
        Verification.PASSED,
        Disposal.DISPOSED,
    )
    assert (done.ownership_unresolved, done.accounting_unresolved) == (False, False)
    assert not done.eligible_for_success


def test_an_interrupting_clock_propagates_from_completion() -> None:
    clock = FailingClock(KeyboardInterrupt())
    owner = _owner(budget=Budget(_policy(), clock))
    owner.acquire()
    clock.armed = True
    with pytest.raises(KeyboardInterrupt):
        owner.completion()


def test_the_successful_outcome_reports_claim_and_source_disposal() -> None:
    owner = _owner()
    owner.acquire()
    owner.submit_for_verification(1, 1)
    owner.pass_verification()
    owner.dispose()
    done = owner.completion()
    assert (done.claim, done.source_disposal, done.eligible_for_success, done.reasons) == (
        ClaimStatus.RELEASED,
        SourceDisposal.CONFIRMED,
        True,
        (),
    )


def test_a_secondary_accounting_recovery_failure_is_recorded() -> None:
    # The read fails (primary); the conservative abandon of its reservation
    # is itself interrupted (secondary). The reservation stays IN_PROGRESS
    # -- held, never released. D111 (H01): the interruption itself
    # propagates (never swallowed), with the primary in its chain; both
    # are recorded. (Before D111 the primary propagated instead.)
    class Failing(Source):
        def read_chunk(self, offset: int, length: int) -> bytes:
            raise OSError("primary")

    owner = _owner(Failing())
    secondary = RuntimeError("secondary")
    point = At(Budget._commit, COMMIT, secondary, caller=Budget.abandon)
    with _inject(point), pytest.raises(RuntimeError, match="secondary") as caught:
        owner.acquire()
    assert caught.value is secondary
    assert isinstance(caught.value.__context__, OSError)
    assert owner.failures[0] == "during acquisition: RuntimeError('secondary')"
    assert (
        "accounting recovery: RuntimeError('secondary') while handling OSError('primary')"
        in owner.failures
    )
    assert _balance(owner.budget, R.READ_BYTES) == ResourceBalance(0, 8, 0)
    assert owner.completion().accounting_unresolved


# =====================================================================
# D99-B/C: every accounting commit of a real acquisition, interrupted
# =====================================================================

# Budget commits during a clean acquisition (size 30, chunk 8, 3 entries),
# by hand: INPUT prepare+consume 2, INVENTORY 2, SCANS 2, WRITE_COPY
# prepare+reservation 2, four chunks x (prepare, reservation, begin, settle)
# 16, WRITE_COPY begin+settle 2 = 26.
ACQUISITION_COMMITS = 26


def test_a_clean_acquisition_makes_exactly_26_accounting_commits() -> None:
    seen = {"n": 0}

    def count() -> None:
        seen["n"] += 1

    owner = _owner()
    with _inject(At(Budget._commit, COMMIT, hook=count), repeat=True):
        owner.acquire()
    assert seen["n"] == ACQUISITION_COMMITS


@pytest.mark.parametrize("where", [COMMIT, AFTER], ids=["pre", "post"])
@pytest.mark.parametrize("nth", range(1, ACQUISITION_COMMITS + 1))
def test_an_interruption_at_any_accounting_commit_is_conservative(nth: int, where: str) -> None:
    registry = OwnershipRegistry()
    source = Source()
    owner = _owner(source, registry=registry)
    seen = {"n": 0}

    def interrupt() -> None:
        seen["n"] += 1
        if seen["n"] == nth:
            raise KeyboardInterrupt

    with (
        pytest.raises(KeyboardInterrupt),
        _inject(At(Budget._commit, where, hook=interrupt), repeat=True),
    ):
        owner.acquire()
    budget = owner.budget
    assert _state(owner) is OwnerState.FAILED
    assert owner.retained is None
    assert registry.held() == ("src-1",)
    assert budget.outstanding() == 0  # every open record was closed
    read = sum(length for _, length in source.reads)
    balance = _balance(budget, R.READ_BYTES)
    # what was read is never reported as unconsumed; nothing is created
    assert balance.consumed <= read <= balance.consumed + balance.unresolved
    assert balance.held == 0
    for resource in R:
        b = _balance(budget, resource)
        assert min(b.consumed, b.held, b.unresolved) >= 0
        if resource not in (R.TRAVERSAL_DEPTH,):
            assert b.consumed + b.held + b.unresolved <= LIMITS[resource]
    owner.dispose()
    done = owner.completion()
    assert (done.disposal, done.claim, done.source_disposal) == (
        Disposal.DISPOSED,
        ClaimStatus.RELEASED,
        SourceDisposal.CONFIRMED,
    )
    assert source.disposals == 1
    assert registry.held() == ()
    assert not done.eligible_for_success
    assert done.reasons[0] == "during acquisition: KeyboardInterrupt()"
