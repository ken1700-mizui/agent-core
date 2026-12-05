"""D97: regressions for the D96 C6-A findings (D96-03..08).

Each test reproduces a D96 failure mode against the corrected synthetic
foundation. Expected values are literals derived by hand from the policy
table below (synthetic numbers; no production limit is implied). These are
developer-authored regression tests, not independent acceptance.
"""

from __future__ import annotations

import copy
import pickle
import threading
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import pytest

from prototypes.c6_foundation.foundation import (
    AcquisitionPolicy,
    Budget,
    BudgetExceeded,
    DeadlineExpired,
    Disposal,
    DuplicateOwnership,
    ForeignOwnership,
    ForeignReservation,
    InvalidAmount,
    InvalidPolicy,
    InvalidSource,
    InvalidTransition,
    OutstandingConsumption,
    OwnershipRegistry,
    OwnershipToken,
    OwnerState,
    Purpose,
    ReservationClosed,
    ReservationHandle,
    ReservationState,
    Resource,
    ResourceBalance,
    SyntheticOwner,
    Verification,
)

R = Resource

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
ZERO = ResourceBalance(0, 0, 0)


class Clock:
    def __init__(self, now: int = 0) -> None:
        self.t = now

    def now(self) -> int:
        return self.t


def _policy(deadline: int = 1000, **changes: int) -> AcquisitionPolicy:
    limits = dict(LIMITS)
    reserve = dict(RESERVE)
    for name, value in changes.items():
        if name.startswith("reserve_"):
            reserve[Resource[name[len("reserve_") :]]] = value
        else:
            limits[Resource[name]] = value
    return AcquisitionPolicy(limits=limits, cleanup_reserve=reserve, deadline=deadline)


def _budget(clock: Clock | None = None, deadline: int = 1000, **changes: int) -> Budget:
    return Budget(_policy(deadline, **changes), clock or Clock())


def _balance(budget: Budget, resource: Resource) -> ResourceBalance:
    return dict(budget.snapshot().balances)[resource]


class Source:
    def __init__(
        self,
        source_id: object = "src-1",
        size: object = 30,
        entries: object = (1, 2, 3),
        confirm: object = True,
    ) -> None:
        self.source_id = source_id
        self.size = size
        self.entries = entries
        self.confirm = confirm
        self.reads: list[tuple[int, int]] = []
        self.disposals = 0

    def read_chunk(self, offset: int, length: int) -> bytes:
        self.reads.append((offset, length))
        return bytes((offset + i) % 251 for i in range(length))

    def dispose(self) -> object:
        self.disposals += 1
        return self.confirm


def _owner(
    source: object | None = None,
    budget: Budget | None = None,
    registry: OwnershipRegistry | None = None,
    on_tick: Callable[[], None] | None = None,
) -> SyntheticOwner:
    kwargs: dict[str, Any] = {} if on_tick is None else {"on_tick": on_tick}
    return SyntheticOwner(
        source or Source(),  # type: ignore[arg-type]
        budget or _budget(),
        registry or OwnershipRegistry(),
        8,
        **kwargs,
    )


def _state(owner: SyntheticOwner) -> OwnerState:
    return owner.state


# =====================================================================
# D96-03 / D97-B: budget-bound reservation identity
# =====================================================================


def test_a_foreign_handle_from_an_identical_budget_is_refused_without_effect() -> None:
    # D96 R1: Budget B's equal-valued reservation was accepted by Budget A.
    a, b = _budget(), _budget()
    own = a.reserve(R.READ_BYTES, 5)
    foreign = b.reserve(R.READ_BYTES, 5)
    b.begin(foreign)
    before_a, before_b = a.snapshot(), b.snapshot()
    for operation in (
        lambda: a.begin(foreign),
        lambda: a.settle(foreign, 5),
        lambda: a.release(foreign),
        lambda: a.hold_unresolved(foreign),
        lambda: a.abandon(foreign),
        lambda: a.state_of(foreign),
    ):
        with pytest.raises(ForeignReservation, match="issued by another budget"):
            operation()
    assert a.snapshot() == before_a
    assert b.snapshot() == before_b
    assert _balance(a, R.READ_BYTES) == ResourceBalance(0, 5, 0)
    assert _balance(b, R.READ_BYTES) == ResourceBalance(0, 5, 0)
    assert a.state_of(own) is ReservationState.RESERVED


def test_handles_cannot_be_copied_pickled_mutated_or_constructed() -> None:
    budget = _budget()
    handle = budget.reserve(R.READ_BYTES, 5)
    before = budget.snapshot()
    with pytest.raises(TypeError):
        copy.copy(handle)
    with pytest.raises(TypeError):
        copy.deepcopy(handle)
    with pytest.raises(TypeError):
        pickle.dumps(handle)
    with pytest.raises(AttributeError):
        handle.amount = 0
    with pytest.raises(AttributeError):
        handle._serial = 2
    with pytest.raises(TypeError, match=r"issued by Budget\.reserve only"):
        ReservationHandle(object(), object(), 1, R.READ_BYTES, Purpose.WORK)
    assert budget.snapshot() == before


def test_a_forged_handle_matching_a_live_reservation_is_refused() -> None:
    # Bypassing the API (object.__new__ + object.__setattr__) to copy every
    # field of a live handle still does not produce THAT handle.
    budget = _budget()
    real = budget.reserve(R.READ_BYTES, 5)
    forged = object.__new__(ReservationHandle)
    for name in ("_issuer", "_serial", "_resource", "_purpose"):
        object.__setattr__(forged, name, getattr(real, name))
    before = budget.snapshot()
    with pytest.raises(ForeignReservation):
        budget.release(forged)
    with pytest.raises(ForeignReservation):
        budget.begin(forged)
    with pytest.raises(ForeignReservation):
        budget.release("1")  # type: ignore[arg-type]
    assert budget.snapshot() == before


def test_tampering_with_a_real_handle_cannot_redirect_accounting() -> None:
    # D96 R2b: caller-held reservation fields drove the accounting. Now the
    # Budget's own record decides the resource and the purpose.
    clock = Clock(0)
    budget = _budget(clock, deadline=10)
    handle = budget.reserve(R.READ_BYTES, 10)
    object.__setattr__(handle, "_resource", R.SCANS)
    object.__setattr__(handle, "_purpose", Purpose.CLEANUP)
    clock.t = 10
    with pytest.raises(DeadlineExpired):  # still a WORK reservation
        budget.begin(handle)
    clock.t = 0
    budget.begin(handle)
    budget.settle(handle, 7)
    assert _balance(budget, R.READ_BYTES) == ResourceBalance(7, 0, 0)
    assert _balance(budget, R.SCANS) == ZERO
    object.__setattr__(handle, "_serial", 99)
    with pytest.raises(ForeignReservation):
        budget.state_of(handle)


def test_repeated_and_out_of_order_operations_are_refused_without_effect() -> None:
    budget = _budget()
    handle = budget.reserve(R.READ_BYTES, 10)
    with pytest.raises(ReservationClosed):  # settle before begin
        budget.settle(handle, 1)
    with pytest.raises(ReservationClosed):
        budget.hold_unresolved(handle)
    budget.begin(handle)
    begun = budget.snapshot()
    with pytest.raises(OutstandingConsumption):
        budget.begin(handle)
    assert budget.snapshot() == begun
    with pytest.raises(OutstandingConsumption):
        budget.release(handle)
    assert budget.snapshot() == begun
    budget.settle(handle, 4)
    settled = budget.snapshot()
    closed: tuple[Callable[[], object], ...] = (
        lambda: budget.settle(handle, 4),
        lambda: budget.release(handle),
        lambda: budget.begin(handle),
        lambda: budget.hold_unresolved(handle),
    )
    for operation in closed:
        with pytest.raises(ReservationClosed):
            operation()
        assert budget.snapshot() == settled
    assert _balance(budget, R.READ_BYTES) == ResourceBalance(4, 0, 0)
    assert budget.remaining(R.READ_BYTES) == 86


def test_release_never_erases_cumulative_consumption() -> None:
    budget = _budget()
    used = budget.reserve(R.READ_BYTES, 10)
    budget.begin(used)
    budget.settle(used, 4)
    unused = budget.reserve(R.READ_BYTES, 20)
    assert _balance(budget, R.READ_BYTES) == ResourceBalance(4, 20, 0)
    assert budget.remaining(R.READ_BYTES) == 66
    budget.release(unused)
    assert _balance(budget, R.READ_BYTES) == ResourceBalance(4, 0, 0)
    assert budget.remaining(R.READ_BYTES) == 86
    assert budget.consumed(R.READ_BYTES) == 4


@pytest.mark.parametrize(
    "bad",
    [True, False, 1.0, "3", None, -1, 11],
    ids=["T", "F", "float", "str", "none", "neg", "over"],
)
def test_settlement_amounts_are_strict_and_checked_before_any_change(bad: object) -> None:
    budget = _budget()
    handle = budget.reserve(R.READ_BYTES, 10)
    budget.begin(handle)
    before = budget.snapshot()
    with pytest.raises((InvalidAmount, BudgetExceeded)):
        budget.settle(handle, bad)
    assert budget.snapshot() == before
    assert budget.state_of(handle) is ReservationState.IN_PROGRESS


@pytest.mark.parametrize(("actual", "consumed", "remaining"), [(0, 0, 90), (10, 10, 80)])
def test_settlement_boundaries(actual: int, consumed: int, remaining: int) -> None:
    budget = _budget()
    handle = budget.reserve(R.READ_BYTES, 10)
    budget.begin(handle)
    budget.settle(handle, actual)
    assert _balance(budget, R.READ_BYTES) == ResourceBalance(consumed, 0, 0)
    assert budget.remaining(R.READ_BYTES) == remaining


def test_multiple_dimensions_are_accounted_independently() -> None:
    budget = _budget()
    read = budget.reserve(R.READ_BYTES, 30)
    scan = budget.reserve(R.SCANS, 2)
    temp = budget.reserve(R.TEMP_STORAGE_BYTES, 5, Purpose.CLEANUP)
    budget.begin(read)
    budget.settle(read, 12)
    budget.begin(scan)
    budget.hold_unresolved(scan)
    assert _balance(budget, R.READ_BYTES) == ResourceBalance(12, 0, 0)
    assert _balance(budget, R.SCANS) == ResourceBalance(0, 0, 2)
    assert _balance(budget, R.TEMP_STORAGE_BYTES) == ResourceBalance(0, 5, 0)
    assert budget.remaining(R.SCANS) == 1  # work bound 3, 2 held unresolved
    assert budget.remaining(R.TEMP_STORAGE_BYTES) == 15  # work bound 20
    budget.release(temp)
    others = [r for r in R if r not in (R.READ_BYTES, R.SCANS)]
    assert all(_balance(budget, r) == ZERO for r in others)
    assert budget.outstanding() == 0
    assert budget.unresolved_total() == 2


def test_the_snapshot_lists_every_reservation_exactly() -> None:
    budget = _budget()
    a = budget.reserve(R.READ_BYTES, 10)
    b = budget.reserve(R.SCANS, 1, Purpose.CLEANUP)
    budget.begin(a)
    budget.settle(a, 3)
    budget.release(b)
    assert budget.snapshot().reservations == (
        (1, R.READ_BYTES, Purpose.WORK, 10, ReservationState.SETTLED, 3),
        (2, R.SCANS, Purpose.CLEANUP, 1, ReservationState.RELEASED, 0),
    )


def _run(threads: list[threading.Thread]) -> None:
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not any(thread.is_alive() for thread in threads)


def test_a_concurrent_settlement_of_one_reservation_happens_once() -> None:
    budget = _budget()
    handle = budget.reserve(R.READ_BYTES, 10)
    budget.begin(handle)
    gate = threading.Barrier(8)
    ok: list[int] = []
    refused: list[int] = []

    def settle(index: int) -> None:
        gate.wait()
        try:
            budget.settle(handle, 6)
        except ReservationClosed:
            refused.append(index)
        else:
            ok.append(index)

    _run([threading.Thread(target=settle, args=(i,)) for i in range(8)])
    assert (len(ok), len(refused)) == (1, 7)
    assert _balance(budget, R.READ_BYTES) == ResourceBalance(6, 0, 0)


def test_concurrent_full_lifecycles_preserve_the_limit() -> None:
    # 12 threads each reserve 10 READ_BYTES (work bound 90), settle 7 and
    # then try one more reservation of 10. Exactly 9 first reservations fit;
    # after the settlements, 90 - 63 = 27 remain, so 2 second ones fit.
    budget = _budget()
    gate = threading.Barrier(12)
    reserved = threading.Barrier(12)
    settled = threading.Barrier(12)
    first: list[int] = []
    second: list[int] = []

    def work(index: int) -> None:
        gate.wait()
        try:
            handle = budget.reserve(R.READ_BYTES, 10)
        except BudgetExceeded:
            handle = None
        else:
            first.append(index)
        reserved.wait()  # every first attempt is decided before any settles
        if handle is not None:
            budget.begin(handle)
            budget.settle(handle, 7)
        settled.wait()
        try:
            budget.reserve(R.READ_BYTES, 10)
        except BudgetExceeded:
            return
        second.append(index)

    _run([threading.Thread(target=work, args=(i,)) for i in range(12)])
    assert len(first) == 9
    assert len(second) == 2
    assert _balance(budget, R.READ_BYTES) == ResourceBalance(63, 20, 0)
    assert budget.remaining(R.READ_BYTES) == 7


# =====================================================================
# D96-04 / D97-C: immutable, complete policy
# =====================================================================


def test_the_policy_is_a_defensive_immutable_copy() -> None:
    limits, reserve = dict(LIMITS), dict(RESERVE)
    policy = AcquisitionPolicy(limits=limits, cleanup_reserve=reserve, deadline=5)
    budget = Budget(policy, Clock())
    limits[R.READ_BYTES] = 1_000_000  # D96 R3
    reserve[R.READ_BYTES] = 0
    assert policy.limits[R.READ_BYTES] == 100
    assert budget.remaining(R.READ_BYTES) == 90
    with pytest.raises(TypeError):
        policy.limits[R.READ_BYTES] = 1  # type: ignore[index]
    with pytest.raises(TypeError):
        policy.cleanup_reserve[R.SCANS] = 0  # type: ignore[index]
    with pytest.raises(AttributeError):
        policy.deadline = 99  # type: ignore[misc]
    with pytest.raises(AttributeError):
        policy._limits = {}
    assert dict(policy.limits) == LIMITS
    assert dict(policy.cleanup_reserve) == RESERVE
    assert policy.deadline == 5


def test_a_missing_reserve_dimension_is_refused_not_zero() -> None:
    reserve = dict(RESERVE)
    del reserve[R.SQLITE_UNITS]
    with pytest.raises(InvalidPolicy, match="sqlite_units"):
        AcquisitionPolicy(limits=dict(LIMITS), cleanup_reserve=reserve, deadline=1)


class _Pairs(Mapping[object, object]):
    """A mapping whose items() yields the given pairs verbatim."""

    def __init__(self, pairs: list[tuple[object, object]]) -> None:
        self._pairs = pairs

    def __getitem__(self, key: object) -> object:
        return dict(self._pairs)[key]

    def __iter__(self) -> Iterator[object]:
        return iter(k for k, _ in self._pairs)

    def __len__(self) -> int:
        return len(self._pairs)


def test_duplicate_and_unknown_dimensions_are_refused() -> None:
    pairs: list[tuple[object, object]] = [*LIMITS.items(), (R.SCANS, 1)]
    with pytest.raises(InvalidPolicy, match="duplicate"):
        AcquisitionPolicy(limits=_Pairs(pairs), cleanup_reserve=dict(RESERVE), deadline=1)
    for extra in ("scans", "wall_clock", 7, None):
        limits: dict[object, object] = {}
        limits.update(LIMITS.items())
        limits[extra] = 1
        with pytest.raises(InvalidPolicy, match="unknown"):
            AcquisitionPolicy(limits=limits, cleanup_reserve=dict(RESERVE), deadline=1)
    renamed: dict[object, object] = {k.value: v for k, v in LIMITS.items()}
    with pytest.raises(InvalidPolicy, match="unknown"):
        AcquisitionPolicy(limits=renamed, cleanup_reserve=dict(RESERVE), deadline=1)
    for table in (None, [(R.SCANS, 1)], "limits"):
        with pytest.raises(InvalidPolicy, match="mapping"):
            AcquisitionPolicy(limits=table, cleanup_reserve=dict(RESERVE), deadline=1)


@pytest.mark.parametrize(
    "bad", [True, 2.0, -1, None, "2"], ids=["bool", "float", "neg", "none", "str"]
)
def test_malformed_values_are_refused_in_both_tables(bad: object) -> None:
    for table in ("limits", "reserve"):
        limits: dict[Resource, object] = dict(LIMITS)
        reserve: dict[Resource, object] = dict(RESERVE)
        (limits if table == "limits" else reserve)[R.INVENTORY_ENTRIES] = bad
        with pytest.raises(InvalidPolicy, match="inventory_entries"):
            AcquisitionPolicy(limits=limits, cleanup_reserve=reserve, deadline=1)


def test_a_ceiling_has_no_cleanup_reserve_and_a_budget_needs_a_policy() -> None:
    with pytest.raises(InvalidPolicy, match="ceiling"):
        _policy(reserve_TRAVERSAL_DEPTH=1)
    policy = _policy()
    with pytest.raises(InvalidPolicy):
        Budget(dict(LIMITS), Clock())  # type: ignore[arg-type]
    with pytest.raises(InvalidPolicy):
        Budget(policy, object())  # type: ignore[arg-type]


# =====================================================================
# D96-05 / D97-D: acquisition-bound ownership tokens
# =====================================================================


def test_a_mutated_source_id_cannot_free_another_owners_resource() -> None:
    # D96 R4: owner 1 rewrote its source_id to "b" and freed owner 2's claim.
    registry = OwnershipRegistry()
    s1, s2 = Source("a"), Source("b")
    o1 = _owner(s1, registry=registry)
    o2 = _owner(s2, registry=registry)
    o1.acquire()
    o2.acquire()
    assert registry.held() == ("a", "b")
    s1.source_id = "b"
    o1.dispose()
    assert _state(o1) is OwnerState.DISPOSED
    assert registry.held() == ("b",)
    assert _state(o2) is OwnerState.RETAINED
    with pytest.raises(Exception, match="already has an owner"):
        _owner(Source("b"), registry=registry).acquire()
    o2.dispose()
    assert registry.held() == ()


def test_foreign_stale_duplicate_and_fabricated_tokens_are_refused() -> None:
    registry, other = OwnershipRegistry(), OwnershipRegistry()
    alice, bob = object(), object()
    token = registry.claim("r1", alice)
    elsewhere = other.claim("r1", alice)
    bobs = registry.claim("r2", bob)
    held = registry.held()
    for presented, by, match in (
        (elsewhere, alice, "another registry"),
        (token, bob, "another owner"),
        (bobs, alice, "another owner"),
        ("r1", alice, "not an ownership token"),
        (None, alice, "not an ownership token"),
    ):
        with pytest.raises(ForeignOwnership, match=match):
            registry.release(presented, by)
        assert registry.held() == held
    with pytest.raises(TypeError, match=r"issued by OwnershipRegistry\.claim only"):
        OwnershipToken(object(), object(), "r1", alice, 1)
    forged = object.__new__(OwnershipToken)
    for name in ("_registry", "_resource_id", "_owner", "_serial"):
        object.__setattr__(forged, name, getattr(token, name))
    with pytest.raises(ForeignOwnership, match="stale"):
        registry.release(forged, alice)
    with pytest.raises(TypeError):
        copy.copy(token)
    with pytest.raises(TypeError):
        pickle.dumps(token)
    assert registry.held() == held
    registry.release(token, alice)
    assert registry.held() == ("r2",)
    with pytest.raises(ForeignOwnership, match="stale"):  # duplicate release
        registry.release(token, alice)
    renewed = registry.claim("r1", alice)  # identifier reuse
    with pytest.raises(ForeignOwnership, match="stale"):  # the old token is stale
        registry.release(token, alice)
    assert registry.held() == ("r1", "r2")
    assert registry.current(renewed)
    assert not registry.current(token)


def test_a_tampered_token_cannot_release_a_different_identifier() -> None:
    registry = OwnershipRegistry()
    owner = object()
    a = registry.claim("a", owner)
    registry.claim("b", owner)
    object.__setattr__(a, "_resource_id", "b")
    with pytest.raises(ForeignOwnership, match="stale"):
        registry.release(a, owner)
    assert registry.held() == ("a", "b")


class _Id(str):
    pass


@pytest.mark.parametrize(
    "bad",
    ["", 7, None, b"a", _Id("a"), "a\nb", "x" * 257],
    ids=["empty", "int", "none", "bytes", "str-subclass", "control", "long"],
)
def test_identifiers_are_exact_printable_strings(bad: object) -> None:
    registry = OwnershipRegistry()
    with pytest.raises(InvalidSource):
        registry.claim(bad, object())
    with pytest.raises(InvalidSource):
        registry.claim("ok", None)
    assert registry.held() == ()


def test_concurrent_releases_of_one_token_happen_once() -> None:
    registry = OwnershipRegistry()
    owner = object()
    token = registry.claim("shared", owner)
    gate = threading.Barrier(8)
    ok: list[int] = []
    refused: list[int] = []

    def release(index: int) -> None:
        gate.wait()
        try:
            registry.release(token, owner)
        except ForeignOwnership:
            refused.append(index)
        else:
            ok.append(index)

    _run([threading.Thread(target=release, args=(i,)) for i in range(8)])
    assert (len(ok), len(refused)) == (1, 7)
    assert registry.held() == ()


def test_concurrent_owners_claim_one_identifier_once() -> None:
    registry = OwnershipRegistry()
    owners = [_owner(Source("shared"), registry=registry) for _ in range(6)]
    gate = threading.Barrier(6)
    errors: list[str] = []

    def acquire(owner: SyntheticOwner) -> None:
        gate.wait()
        try:
            owner.acquire()
        except DuplicateOwnership as exc:
            errors.append(type(exc).__name__)

    _run([threading.Thread(target=acquire, args=(o,)) for o in owners])
    states = sorted(o.state.value for o in owners)
    assert errors == ["DuplicateOwnership"] * 5
    assert states == ["retained"] + ["unacquired"] * 5
    assert registry.held() == ("shared",)


# =====================================================================
# D96-06 / D97-E: failure-safe acquisition and disposal
# =====================================================================


class FaultClock:
    """Raises on its n-th reading (1-based)."""

    def __init__(self, fail_at: int, error: BaseException) -> None:
        self.calls = 0
        self.fail_at = fail_at
        self.error = error

    def now(self) -> int:
        self.calls += 1
        if self.calls == self.fail_at:
            raise self.error
        return 0


# Hand-derived clock readings for size 30, chunk 8, entries (1, 2, 3).
# D99 changed the order (D99-F: the copy is authorized before any read) and
# made each pure counter one commit (one deadline reading): INPUT 1,
# INVENTORY 2, three depth checks 3-5, SCANS 6, WRITE_COPY reservation 7,
# chunk k (1..4) reservation/begin 8+2(k-1) and 9+2(k-1), WRITE_COPY begin
# (immediately before assembly) 16. A failure at reading n leaves this many
# reads done:
READS_BEFORE = {n: 0 for n in range(1, 10)} | {
    10: 1,
    11: 1,
    12: 2,
    13: 2,
    14: 3,
    15: 3,
    16: 4,
}
# ... and this many READ_BYTES settled (chunks of 8, 8, 8, 6):
READ_SETTLED = {0: 0, 1: 8, 2: 16, 3: 24, 4: 30}


@pytest.mark.parametrize(
    "error", [RuntimeError("clock"), KeyboardInterrupt()], ids=["exc", "interrupt"]
)
@pytest.mark.parametrize("fail_at", sorted(READS_BEFORE))
def test_a_failure_at_every_acquisition_stage_is_cleaned_up(
    fail_at: int, error: BaseException
) -> None:
    # D96 R5a: the claim was stranded when the clock failed after it.
    registry = OwnershipRegistry()
    source = Source()
    clock = FaultClock(fail_at, error)
    budget = Budget(_policy(), clock)
    owner = _owner(source, budget=budget, registry=registry)
    with pytest.raises(type(error)) as raised:
        owner.acquire()
    assert raised.value is error  # the primary failure, unmasked
    assert clock.calls == fail_at
    assert _state(owner) is OwnerState.FAILED
    assert len(source.reads) == READS_BEFORE[fail_at]
    assert owner.retained is None
    assert registry.held() == ("src-1",)  # cleanup responsibility is held
    assert budget.outstanding() == 0
    assert budget.unresolved_total() == 0  # every failed step had not begun
    assert budget.consumed(R.READ_BYTES) == READ_SETTLED[READS_BEFORE[fail_at]]
    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    assert registry.held() == ()
    done = owner.completion()
    assert not done.operation_succeeded
    assert not done.eligible_for_success
    assert done.reasons[0] == f"during acquisition: {error!r}"


def test_the_clean_acquisition_reads_the_clock_exactly_sixteen_times() -> None:
    # D99: pins the stage table above, so the failure cases cover every
    # clock reading (16) and no reading is left untested.
    clock = FaultClock(0, RuntimeError("never"))
    owner = _owner(budget=Budget(_policy(), clock))
    owner.acquire()
    assert clock.calls == 16 == max(READS_BEFORE)


@pytest.mark.parametrize(
    "returned",
    ["text", bytearray(8), b"short", b"x" * 9, None, memoryview(b"x" * 8)],
    ids=["str", "bytearray", "short", "long", "none", "memoryview"],
)
def test_a_malformed_read_is_refused_and_kept_as_unresolved(returned: object) -> None:
    # D96 R5b: a str chunk stranded the owner in ACQUIRING.
    class Bad(Source):
        def read_chunk(self, offset: int, length: int) -> bytes:
            good = super().read_chunk(offset, length)
            return returned if len(self.reads) == 2 else good  # type: ignore[return-value]

    registry = OwnershipRegistry()
    owner = _owner(Bad(), registry=registry)
    with pytest.raises(InvalidSource, match="expected 8 bytes"):
        owner.acquire()
    assert _state(owner) is OwnerState.FAILED
    assert _balance(owner.budget, R.READ_BYTES) == ResourceBalance(8, 0, 8)
    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    assert registry.held() == ()
    done = owner.completion()
    assert done.accounting_unresolved
    assert not done.eligible_for_success


def test_an_interruption_between_begin_and_read_is_an_unresolved_hold() -> None:
    ticks = {"n": 0}

    def tick() -> None:
        ticks["n"] += 1
        if ticks["n"] == 2:
            raise KeyboardInterrupt

    owner = _owner(on_tick=tick)
    with pytest.raises(KeyboardInterrupt):
        owner.acquire()
    assert _state(owner) is OwnerState.FAILED
    assert _balance(owner.budget, R.READ_BYTES) == ResourceBalance(8, 0, 8)
    assert owner.budget.remaining(R.READ_BYTES) == 74


def test_the_primary_failure_is_kept_and_a_cleanup_failure_is_added() -> None:
    primary = OSError("synthetic primary")

    class Failing(Source):
        def read_chunk(self, offset: int, length: int) -> bytes:
            raise primary

        def dispose(self) -> object:
            raise ValueError("synthetic secondary")

    registry = OwnershipRegistry()
    owner = _owner(Failing(), registry=registry)
    with pytest.raises(OSError, match="synthetic primary") as raised:
        owner.acquire()
    assert raised.value is primary
    owner.dispose()  # an ordinary cleanup failure is recorded, not raised
    assert _state(owner) is OwnerState.CLEANUP_INCOMPLETE
    assert owner.failures == (
        f"during acquisition: {primary!r}",
        "cleanup: ValueError('synthetic secondary')",
    )
    assert registry.held() == ("src-1",)
    # the cleanup scan began and its outcome is unknown: held, not erased
    assert _balance(owner.budget, R.SCANS) == ResourceBalance(1, 0, 1)


@pytest.mark.parametrize("confirm", [False, None, 1, "yes"], ids=["false", "none", "one", "str"])
def test_an_unconfirmed_disposal_keeps_cleanup_responsibility(confirm: object) -> None:
    registry = OwnershipRegistry()
    source = Source(confirm=confirm)
    owner = _owner(source, registry=registry)
    owner.acquire()
    owner.dispose()
    assert source.disposals == 1
    assert _state(owner) is OwnerState.CLEANUP_INCOMPLETE
    assert registry.held() == ("src-1",)
    done = owner.completion()
    assert done.disposal is Disposal.CLEANUP_INCOMPLETE
    assert done.ownership_unresolved
    assert done.operation_succeeded
    assert not done.eligible_for_success
    assert "the source did not confirm reclamation" in done.reasons[0]
    with pytest.raises(InvalidTransition):  # no blind retry
        owner.dispose()
    assert source.disposals == 1


def test_an_exhausted_cleanup_reserve_leaves_cleanup_incomplete() -> None:
    budget = _budget(SCANS=1, reserve_SCANS=0)
    owner = _owner(budget=budget)
    owner.acquire()  # the only scan
    owner.dispose()
    assert _state(owner) is OwnerState.CLEANUP_INCOMPLETE
    assert owner.completion().ownership_unresolved
    assert owner.source.disposals == 0  # nothing was attempted without accounting


# =====================================================================
# D96-07 / D97-F: validated metadata and separated completion semantics
# =====================================================================


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("size", -5),
        ("size", 0),
        ("size", True),
        ("size", 30.0),
        ("size", "30"),
        ("entries", ()),
        ("entries", (0, -3)),
        ("entries", (1, 0)),
        ("entries", [1, 2]),
        ("entries", (1, True)),
        ("entries", (1, 2.0)),
        ("source_id", ""),
        ("source_id", 5),
        ("source_id", "a\x00"),
    ],
)
def test_invalid_metadata_fails_before_claim_and_is_never_normalized(
    field: str, bad: object
) -> None:
    # D96 R6a: size -5 and entries (0, -3) completed "clean" with nothing.
    registry = OwnershipRegistry()
    source = Source()
    setattr(source, field, bad)
    owner = _owner(source, registry=registry)
    before = owner.budget.snapshot()
    with pytest.raises(InvalidSource):
        owner.acquire()
    assert _state(owner) is OwnerState.FAILED
    assert registry.held() == ()
    assert source.reads == []
    assert owner.budget.snapshot() == before
    assert owner.identity is None
    done = owner.completion()
    assert not done.operation_succeeded
    assert not done.eligible_for_success


def test_metadata_is_captured_once() -> None:
    class Shifting(Source):
        def read_chunk(self, offset: int, length: int) -> bytes:
            self.size = 3
            self.entries = (9, 9)
            return super().read_chunk(offset, length)

    owner = _owner(Shifting())
    owner.acquire()
    assert owner.retained == bytes(range(30))
    identity = owner.identity
    assert identity is not None
    assert (identity.resource_id, identity.size, identity.entries) == ("src-1", 30, (1, 2, 3))


def test_a_failed_mandatory_rescan_persists_after_a_good_disposal() -> None:
    # D96 R6b: SCANS limit 3, reserve 1 -> work bound 2.
    owner = _owner(budget=_budget(SCANS=3))
    owner.acquire()
    owner.rescan("rescan-1")
    assert not owner.can_rescan()
    before = owner.budget.snapshot()
    assert not owner.can_rescan()  # the inquiry changes nothing
    assert owner.budget.snapshot() == before
    with pytest.raises(BudgetExceeded):
        owner.rescan("rescan-2")
    assert _state(owner) is OwnerState.FAILED
    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    done = owner.completion()
    assert done.verification is Verification.FAILED
    assert done.disposal is Disposal.DISPOSED
    assert done.operation_succeeded
    assert not done.ownership_unresolved
    assert not done.accounting_unresolved
    assert not done.eligible_for_success
    assert any(reason.startswith("mandatory rescan: BudgetExceeded") for reason in done.reasons)


def test_cleanup_success_after_a_verification_failure_is_not_success() -> None:
    owner = _owner()
    owner.acquire()
    owner.submit_for_verification(1, 1)
    owner.fail_verification("synthetic mismatch")
    with pytest.raises(InvalidTransition):
        owner.pass_verification()
    owner.dispose()
    done = owner.completion()
    assert (done.verification, done.disposal) == (Verification.FAILED, Disposal.DISPOSED)
    assert not done.eligible_for_success
    assert done.reasons == ("verification: synthetic mismatch",)


def test_cleanup_failure_after_a_verification_pass_is_not_success() -> None:
    registry = OwnershipRegistry()
    owner = _owner(Source(confirm=False), registry=registry)
    owner.acquire()
    owner.submit_for_verification(1, 1)
    owner.pass_verification()
    owner.dispose()
    done = owner.completion()
    assert done.verification is Verification.PASSED
    assert done.disposal is Disposal.CLEANUP_INCOMPLETE
    assert done.operation_succeeded
    assert done.ownership_unresolved
    assert not done.eligible_for_success


def test_a_partial_acquisition_is_not_an_operation_success() -> None:
    owner = _owner(budget=_budget(READ_BYTES=26, reserve_READ_BYTES=0))
    with pytest.raises(BudgetExceeded):
        owner.acquire()  # reads 8+8+8, then 6 more do not fit 26
    assert owner.source.reads == [(0, 8), (8, 8), (16, 8)]
    assert owner.retained is None
    owner.dispose()
    done = owner.completion()
    assert not done.operation_succeeded
    assert done.verification is Verification.NOT_RUN
    assert done.disposal is Disposal.DISPOSED
    assert not done.eligible_for_success
    assert "verification did not run" in done.reasons


def test_the_successful_outcome_reports_every_field() -> None:
    owner = _owner()
    owner.acquire()
    owner.submit_for_verification(1, 1)
    owner.pass_verification()
    owner.dispose()
    done = owner.completion()
    assert (
        done.state,
        done.operation_succeeded,
        done.verification,
        done.disposal,
        done.ownership_unresolved,
        done.accounting_unresolved,
        done.deadline_expired,
        done.eligible_for_success,
        done.reasons,
    ) == (
        OwnerState.DISPOSED,
        True,
        Verification.PASSED,
        Disposal.DISPOSED,
        False,
        False,
        False,
        True,
        (),
    )


# =====================================================================
# D96-08 / D97-G: deadline-safe settlement
# =====================================================================


def test_reserve_operate_deadline_settle_keeps_the_consumption() -> None:
    # D96 R7: settlement after the deadline was refused and the release
    # then erased the incurred use.
    clock = Clock(0)
    budget = _budget(clock, deadline=5)
    handle = budget.reserve(R.READ_BYTES, 10)
    budget.begin(handle)  # the operation starts before the deadline
    clock.t = 5
    assert budget.expired()
    with pytest.raises(OutstandingConsumption):
        budget.release(handle)  # cannot be returned as unused
    budget.settle(handle, 6)  # allowed after the deadline
    assert _balance(budget, R.READ_BYTES) == ResourceBalance(6, 0, 0)
    assert budget.remaining(R.READ_BYTES) == 84
    with pytest.raises(ReservationClosed):
        budget.settle(handle, 6)
    with pytest.raises(DeadlineExpired):
        budget.reserve(R.READ_BYTES, 1)
    clock.t = 500
    assert budget.consumed(R.READ_BYTES) == 6


def test_an_unknown_outcome_after_the_deadline_is_held_conservatively() -> None:
    clock = Clock(0)
    budget = _budget(clock, deadline=5)
    unused = budget.reserve(R.READ_BYTES, 20)
    unknown = budget.reserve(R.READ_BYTES, 10)
    budget.begin(unknown)
    clock.t = 7
    budget.release(unused)  # never began: demonstrably unused
    budget.hold_unresolved(unknown)
    assert _balance(budget, R.READ_BYTES) == ResourceBalance(0, 0, 10)
    assert budget.remaining(R.READ_BYTES) == 80
    held = budget.snapshot()
    with pytest.raises(ReservationClosed):
        budget.settle(unknown, 0)
    with pytest.raises(ReservationClosed):
        budget.release(unknown)
    with pytest.raises(ReservationClosed):
        budget.hold_unresolved(unknown)
    budget.abandon(unknown)  # a closed record is left alone
    assert budget.snapshot() == held
    assert budget.state_of(unknown) is ReservationState.UNRESOLVED


def test_new_work_is_refused_after_the_deadline_but_cleanup_settles() -> None:
    clock = Clock(0)
    budget = _budget(clock, deadline=5)
    clock.t = 5
    with pytest.raises(DeadlineExpired):
        budget.reserve(R.SCANS, 1)
    with pytest.raises(DeadlineExpired):
        budget.check_ceiling(R.TRAVERSAL_DEPTH, 1)
    cleanup = budget.reserve(R.SCANS, 1, Purpose.CLEANUP)
    budget.begin(cleanup)
    budget.settle(cleanup, 1)
    assert _balance(budget, R.SCANS) == ResourceBalance(1, 0, 0)


def test_a_clock_reporting_a_non_int_fails_closed() -> None:
    class Odd:
        def now(self) -> object:
            return 1.5

    budget = Budget(_policy(), Odd())  # type: ignore[arg-type]
    before = budget.snapshot()
    with pytest.raises(InvalidAmount, match="clock"):
        budget.reserve(R.READ_BYTES, 1)
    assert budget.snapshot() == before
