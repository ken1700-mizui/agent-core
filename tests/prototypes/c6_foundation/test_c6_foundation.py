"""D95-F: tests of the isolated synthetic C6-A foundation.

Every expected value below is a literal worked out by hand from the policy
table in this file (``LIMITS``/``RESERVE``), not recomputed with the
foundation's own arithmetic. Nothing here measures or enforces a real
resource; the sources are synthetic objects that count their own calls.
"""

from __future__ import annotations

import ast
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from prototypes.c6_foundation import foundation as f
from prototypes.c6_foundation.foundation import (
    AcquisitionPolicy,
    Budget,
    BudgetExceeded,
    DeadlineExpired,
    DuplicateOwnership,
    InvalidAmount,
    InvalidPolicy,
    InvalidTransition,
    OwnerSlots,
    OwnerState,
    Purpose,
    ReservationClosed,
    Resource,
    SyntheticOwner,
)

R = Resource

# The policy table (synthetic numbers; no production threshold is implied).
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
RESERVE = {R.SCANS: 1, R.TEMP_STORAGE_BYTES: 4, R.READ_BYTES: 10}
DEADLINE = 1000

# Hand-derived: the most ordinary work may take (limit - reserve), and the
# most cleanup may take (limit).
WORK_BOUND = {
    R.INPUT_BYTES: 32,
    R.READ_BYTES: 90,
    R.WRITE_COPY_BYTES: 64,
    R.INVENTORY_ENTRIES: 4,
    R.TRAVERSAL_DEPTH: 3,
    R.SCANS: 3,
    R.SQLITE_UNITS: 12,
    R.TEMP_STORAGE_BYTES: 20,
}


class Clock:
    def __init__(self, now: int = 0) -> None:
        self.t = now

    def now(self) -> int:
        return self.t


def _policy(deadline: int = DEADLINE, **changes: int) -> AcquisitionPolicy:
    limits = dict(LIMITS)
    for name, value in changes.items():
        limits[Resource[name]] = value
    return AcquisitionPolicy(limits=limits, cleanup_reserve=dict(RESERVE), deadline=deadline)


def _budget(clock: Clock | None = None, **changes: int) -> Budget:
    return Budget(_policy(**changes), clock or Clock())


class Source:
    def __init__(
        self,
        source_id: str = "src-1",
        size: int = 30,
        entries: tuple[int, ...] = (1, 2, 3),
        fail_on_read: int | None = None,
        fail_dispose: bool = False,
    ) -> None:
        self.source_id = source_id
        self.size = size
        self.entries = entries
        self.fail_on_read = fail_on_read
        self.fail_dispose = fail_dispose
        self.reads: list[tuple[int, int]] = []
        self.disposals = 0

    def read_chunk(self, offset: int, length: int) -> bytes:
        self.reads.append((offset, length))
        if self.fail_on_read == len(self.reads):
            raise OSError("synthetic read failure")
        return bytes((offset + i) % 251 for i in range(length))

    def dispose(self) -> None:
        self.disposals += 1
        if self.fail_dispose:
            raise OSError("synthetic dispose failure")


def _owner(
    source: Source | None = None,
    budget: Budget | None = None,
    slots: OwnerSlots | None = None,
    chunk: int = 8,
    **kwargs: object,
) -> SyntheticOwner:
    return SyntheticOwner(
        source=source or Source(),
        budget=budget or _budget(),
        slots=slots or OwnerSlots(),
        chunk=chunk,
        **kwargs,  # type: ignore[arg-type]
    )


def _state(owner: SyntheticOwner) -> OwnerState:
    # A call, so the type checker does not pin the state between steps.
    return owner.state


def _retained(owner: SyntheticOwner) -> bytes | None:
    return owner.retained


def _snapshot(budget: Budget) -> tuple[tuple[int, ...], tuple[int, ...], int]:
    return (
        tuple(budget.remaining(r) for r in R),
        tuple(budget.consumed(r) for r in R),
        budget.outstanding(),
    )


# --- policy -------------------------------------------------------------


def test_every_limit_is_explicit() -> None:
    limits = dict(LIMITS)
    del limits[R.SCANS]
    with pytest.raises(InvalidPolicy, match="every resource"):
        AcquisitionPolicy(limits=limits, cleanup_reserve={}, deadline=1)


@pytest.mark.parametrize(
    "bad",
    [True, 1.0, "4", None, -1],
    ids=["bool", "float", "str", "none", "negative"],
)
def test_policy_numbers_are_exact_non_negative_ints(bad: object) -> None:
    limits = dict(LIMITS)
    limits[R.SCANS] = bad  # type: ignore[assignment]
    with pytest.raises(InvalidPolicy):
        AcquisitionPolicy(limits=limits, cleanup_reserve={}, deadline=1)
    with pytest.raises(InvalidPolicy):
        AcquisitionPolicy(limits=dict(LIMITS), cleanup_reserve={R.SCANS: bad}, deadline=1)  # type: ignore[dict-item]
    with pytest.raises(InvalidPolicy):
        AcquisitionPolicy(limits=dict(LIMITS), cleanup_reserve={}, deadline=bad)  # type: ignore[arg-type]


def test_a_cleanup_reserve_above_its_limit_is_refused() -> None:
    with pytest.raises(InvalidPolicy, match="exceeds"):
        AcquisitionPolicy(limits=dict(LIMITS), cleanup_reserve={R.SCANS: 5}, deadline=1)


def test_the_policy_has_no_defaults() -> None:
    with pytest.raises(TypeError):
        AcquisitionPolicy()  # type: ignore[call-arg]
    with pytest.raises(InvalidPolicy):
        Budget({"limits": LIMITS}, Clock())  # type: ignore[arg-type]


# --- exact allowance, one-unit and cumulative overflow ------------------


@pytest.mark.parametrize("resource", list(R), ids=[r.value for r in R])
def test_exact_allowance_and_one_unit_overflow(resource: Resource) -> None:
    budget = _budget()
    exact = WORK_BOUND[resource]
    budget.reserve(resource, exact)
    before = _snapshot(budget)
    if resource is R.TRAVERSAL_DEPTH:
        with pytest.raises(BudgetExceeded):
            budget.reserve(resource, exact + 1)
    else:
        with pytest.raises(BudgetExceeded):
            budget.reserve(resource, 1)
    assert _snapshot(budget) == before


@pytest.mark.parametrize("resource", list(R), ids=[r.value for r in R])
def test_one_unit_over_the_allowance_is_refused_at_once(resource: Resource) -> None:
    budget = _budget()
    before = _snapshot(budget)
    with pytest.raises(BudgetExceeded):
        budget.reserve(resource, WORK_BOUND[resource] + 1)
    assert _snapshot(budget) == before


# (amount spent, READ_BYTES work remaining afterwards); None = refused.
CUMULATIVE_READS = [(30, 60), (30, 30), (29, 1), (2, None), (1, 0), (1, None)]


def test_cumulative_overflow_of_read_bytes() -> None:
    budget = _budget()
    remaining = 90
    for amount, expected in CUMULATIVE_READS:
        if expected is None:
            with pytest.raises(BudgetExceeded):
                budget.spend(R.READ_BYTES, amount)
            assert budget.remaining(R.READ_BYTES) == remaining
        else:
            budget.spend(R.READ_BYTES, amount)
            remaining = expected
            assert budget.remaining(R.READ_BYTES) == expected
    assert budget.consumed(R.READ_BYTES) == 90
    assert budget.outstanding() == 0


def test_the_traversal_depth_is_a_ceiling_not_a_sum() -> None:
    budget = _budget()
    for _ in range(5):
        budget.spend(R.TRAVERSAL_DEPTH, 3)
    assert budget.consumed(R.TRAVERSAL_DEPTH) == 0
    assert budget.outstanding() == 0
    with pytest.raises(BudgetExceeded):
        budget.spend(R.TRAVERSAL_DEPTH, 4)


# --- reservation semantics ----------------------------------------------


def test_reserve_consume_release() -> None:
    budget = _budget()
    held = budget.reserve(R.WRITE_COPY_BYTES, 40)
    assert budget.remaining(R.WRITE_COPY_BYTES) == 24
    budget.consume(held, 25)
    assert held.remaining == 15
    assert budget.consumed(R.WRITE_COPY_BYTES) == 25
    assert budget.remaining(R.WRITE_COPY_BYTES) == 24
    with pytest.raises(BudgetExceeded):
        budget.consume(held, 16)
    assert held.remaining == 15
    budget.release(held)
    assert budget.remaining(R.WRITE_COPY_BYTES) == 39
    assert budget.outstanding() == 0
    with pytest.raises(ReservationClosed):
        budget.release(held)
    with pytest.raises(ReservationClosed):
        budget.consume(held, 1)
    assert budget.remaining(R.WRITE_COPY_BYTES) == 39
    assert budget.consumed(R.WRITE_COPY_BYTES) == 25


@pytest.mark.parametrize(
    "bad",
    [True, False, 1.0, "1", None, 0, -1],
    ids=["true", "false", "float", "str", "none", "zero", "negative"],
)
def test_invalid_amounts_are_refused_without_effect(bad: object) -> None:
    budget = _budget()
    before = _snapshot(budget)
    with pytest.raises(InvalidAmount):
        budget.reserve(R.READ_BYTES, bad)
    assert _snapshot(budget) == before


@pytest.mark.parametrize("bad", [True, 1.0, -1], ids=["bool", "float", "negative"])
def test_invalid_consumption_is_refused_without_effect(bad: object) -> None:
    budget = _budget()
    held = budget.reserve(R.READ_BYTES, 5)
    before = _snapshot(budget)
    with pytest.raises(InvalidAmount):
        budget.consume(held, bad)
    assert _snapshot(budget) == before
    assert held.remaining == 5


def test_resource_and_purpose_must_be_the_enums() -> None:
    budget = _budget()
    with pytest.raises(InvalidAmount):
        budget.reserve("read_bytes", 1)  # type: ignore[arg-type]
    with pytest.raises(InvalidAmount):
        budget.reserve(R.READ_BYTES, 1, "cleanup")  # type: ignore[arg-type]


# --- the cleanup reserve ------------------------------------------------

# (purpose, amount, accepted?) applied in order to TEMP_STORAGE_BYTES
# (limit 24, reserve 4), with the work/cleanup remaining afterwards.
RESERVE_STEPS = [
    (Purpose.WORK, 20, True, 0, 4),
    (Purpose.WORK, 1, False, 0, 4),
    (Purpose.CLEANUP, 3, True, 0, 1),
    (Purpose.CLEANUP, 2, False, 0, 1),
    (Purpose.CLEANUP, 1, True, 0, 0),
    (Purpose.CLEANUP, 1, False, 0, 0),
]


def test_ordinary_work_cannot_take_the_cleanup_reserve() -> None:
    budget = _budget()
    for purpose, amount, accepted, work_left, cleanup_left in RESERVE_STEPS:
        if accepted:
            budget.spend(R.TEMP_STORAGE_BYTES, amount, purpose)
        else:
            with pytest.raises(BudgetExceeded):
                budget.spend(R.TEMP_STORAGE_BYTES, amount, purpose)
        assert budget.remaining(R.TEMP_STORAGE_BYTES) == work_left
        assert budget.remaining(R.TEMP_STORAGE_BYTES, Purpose.CLEANUP) == cleanup_left
    assert budget.consumed(R.TEMP_STORAGE_BYTES) == 24


def test_cleanup_use_shrinks_what_work_may_take() -> None:
    budget = _budget()
    budget.spend(R.SCANS, 2, Purpose.CLEANUP)
    # limit 4, reserve 1: work bound 3, 2 already used.
    assert budget.remaining(R.SCANS) == 1
    budget.spend(R.SCANS, 1)
    with pytest.raises(BudgetExceeded):
        budget.spend(R.SCANS, 1)
    budget.spend(R.SCANS, 1, Purpose.CLEANUP)
    assert budget.consumed(R.SCANS) == 4


# --- deadline -----------------------------------------------------------


def test_work_is_refused_at_and_after_the_deadline_but_cleanup_is_not() -> None:
    clock = Clock(999)
    budget = Budget(_policy(deadline=1000), clock)
    budget.spend(R.SCANS, 1)
    assert not budget.expired()
    clock.t = 1000
    before = _snapshot(budget)
    with pytest.raises(DeadlineExpired):
        budget.reserve(R.SCANS, 1)
    assert _snapshot(budget) == before
    budget.spend(R.SCANS, 1, Purpose.CLEANUP)
    assert budget.expired()


def test_consuming_a_work_reservation_after_the_deadline_is_refused() -> None:
    clock = Clock(0)
    budget = Budget(_policy(deadline=5), clock)
    held = budget.reserve(R.READ_BYTES, 10)
    clock.t = 5
    with pytest.raises(DeadlineExpired):
        budget.consume(held, 1)
    assert budget.consumed(R.READ_BYTES) == 0
    budget.release(held)
    assert budget.outstanding() == 0


# --- owner lifecycle ----------------------------------------------------

# Hand-derived consumption for the clean path: size 30 in chunks of 8
# (8+8+8+6), entries (1, 2, 3), one acquisition scan plus one cleanup scan,
# 12 SQLite units and 20 temp bytes submitted.
CLEAN_CONSUMED = {
    R.INPUT_BYTES: 30,
    R.READ_BYTES: 30,
    R.WRITE_COPY_BYTES: 30,
    R.INVENTORY_ENTRIES: 3,
    R.TRAVERSAL_DEPTH: 0,
    R.SCANS: 2,
    R.SQLITE_UNITS: 12,
    R.TEMP_STORAGE_BYTES: 20,
}


def test_the_clean_path_and_its_exact_accounting() -> None:
    source = Source()
    slots = OwnerSlots()
    owner = _owner(source, slots=slots)
    owner.acquire()
    assert _state(owner) is OwnerState.RETAINED
    assert source.reads == [(0, 8), (8, 8), (16, 8), (24, 6)]
    assert owner.retained == bytes(range(30))
    owner.submit_for_verification(sqlite_units=12, temp_bytes=20)
    assert _state(owner) is OwnerState.VERIFICATION_PENDING
    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    assert source.disposals == 1
    assert _retained(owner) is None
    assert not slots.held("src-1")
    assert {r: owner.budget.consumed(r) for r in R} == CLEAN_CONSUMED
    done = owner.completion()
    assert done.clean
    assert done.reasons == ()


def test_input_bytes_are_accounted_before_any_read() -> None:
    source = Source(size=33)  # limit 32
    owner = _owner(source)
    with pytest.raises(BudgetExceeded):
        owner.acquire()
    assert _state(owner) is OwnerState.FAILED
    assert source.reads == []
    assert owner.retained is None
    assert owner.budget.consumed(R.READ_BYTES) == 0
    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    assert not owner.completion().clean


def test_too_deep_an_inventory_fails_before_any_read() -> None:
    source = Source(entries=(1, 4))
    owner = _owner(source)
    with pytest.raises(BudgetExceeded):
        owner.acquire()
    assert _state(owner) is OwnerState.FAILED
    assert source.reads == []


def test_a_failure_during_acquisition() -> None:
    source = Source(fail_on_read=2)
    owner = _owner(source)
    with pytest.raises(OSError, match="synthetic read failure"):
        owner.acquire()
    assert _state(owner) is OwnerState.FAILED
    assert source.reads == [(0, 8), (8, 8)]
    assert owner.retained is None
    assert owner.budget.consumed(R.READ_BYTES) == 16
    assert owner.budget.outstanding() == 0
    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    done = owner.completion()
    assert not done.clean
    assert any("during acquisition" in reason for reason in done.reasons)


def test_an_interruption_during_acquisition_fails_closed() -> None:
    class Interrupting(Source):
        def read_chunk(self, offset: int, length: int) -> bytes:
            raise KeyboardInterrupt

    owner = _owner(Interrupting())
    with pytest.raises(KeyboardInterrupt):
        owner.acquire()
    assert _state(owner) is OwnerState.FAILED


def test_the_deadline_already_expired() -> None:
    source = Source()
    owner = _owner(source, budget=Budget(_policy(deadline=10), Clock(10)))
    with pytest.raises(DeadlineExpired):
        owner.acquire()
    assert _state(owner) is OwnerState.FAILED
    assert source.reads == []
    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    assert not owner.completion().clean


def test_the_deadline_expires_during_work() -> None:
    clock = Clock(0)
    source = Source()

    def tick() -> None:
        clock.t += 1

    # Each chunk is accounted, then the clock ticks, then it is read:
    # chunk 1 at t=0, chunk 2 at t=1, chunk 3 at t=2 = the deadline.
    owner = _owner(source, budget=Budget(_policy(deadline=2), clock), on_tick=tick)
    with pytest.raises(DeadlineExpired):
        owner.acquire()
    assert _state(owner) is OwnerState.FAILED
    assert source.reads == [(0, 8), (8, 8)]
    assert owner.budget.consumed(R.READ_BYTES) == 16
    owner.dispose()  # cleanup is still allowed after the deadline
    assert _state(owner) is OwnerState.DISPOSED
    done = owner.completion()
    assert not done.clean
    assert "the deadline passed" in done.reasons


def test_finishing_after_the_deadline_is_not_clean() -> None:
    clock = Clock(0)
    owner = _owner(budget=Budget(_policy(deadline=50), clock))
    owner.acquire()
    owner.submit_for_verification(sqlite_units=1, temp_bytes=1)
    clock.t = 50
    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    assert not owner.completion().clean


def test_repeated_scans_are_each_accounted() -> None:
    # SCANS: work bound 3. Acquisition takes 1, two rescans take 2.
    owner = _owner()
    owner.acquire()
    owner.rescan()
    owner.rescan()
    assert owner.budget.consumed(R.SCANS) == 3
    assert owner.budget.consumed(R.READ_BYTES) == 90
    with pytest.raises(BudgetExceeded):
        owner.rescan()
    assert owner.budget.consumed(R.SCANS) == 3
    owner.dispose()  # the cleanup scan comes from the reserve
    assert owner.budget.consumed(R.SCANS) == 4
    assert _state(owner) is OwnerState.DISPOSED


def test_a_verification_allowance_over_its_limit_fails() -> None:
    owner = _owner()
    owner.acquire()
    with pytest.raises(BudgetExceeded):
        owner.submit_for_verification(sqlite_units=13, temp_bytes=1)
    assert _state(owner) is OwnerState.FAILED


def test_a_failed_verification_never_completes_cleanly() -> None:
    owner = _owner()
    owner.acquire()
    owner.submit_for_verification(sqlite_units=1, temp_bytes=1)
    owner.fail_verification("synthetic mismatch")
    assert _state(owner) is OwnerState.FAILED
    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    assert not owner.completion().clean


def test_a_failed_disposal_leaves_cleanup_incomplete() -> None:
    source = Source(fail_dispose=True)
    slots = OwnerSlots()
    owner = _owner(source, slots=slots)
    owner.acquire()
    owner.dispose()
    assert _state(owner) is OwnerState.CLEANUP_INCOMPLETE
    assert source.disposals == 1
    done = owner.completion()
    assert not done.clean
    assert any(reason.startswith("cleanup:") for reason in done.reasons)
    # No blind retry, and the source stays claimed: its state is uncertain.
    with pytest.raises(InvalidTransition):
        owner.dispose()
    assert source.disposals == 1
    assert slots.held("src-1")
    with pytest.raises(DuplicateOwnership):
        _owner(Source(), slots=slots).acquire()


def test_an_outstanding_reservation_prevents_clean_completion() -> None:
    owner = _owner()
    owner.acquire()
    owner.budget.reserve(R.SQLITE_UNITS, 1)
    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    assert not owner.completion().clean


def test_completion_before_disposal_is_not_clean() -> None:
    owner = _owner()
    owner.acquire()
    done = owner.completion()
    assert not done.clean
    assert done.state is OwnerState.RETAINED


@pytest.mark.parametrize(
    ("setup", "action"),
    [
        ([], "submit"),
        ([], "rescan"),
        ([], "fail"),
        (["acquire"], "acquire"),
        (["acquire"], "fail"),
        (["acquire", "dispose"], "dispose"),
        (["acquire", "dispose"], "submit"),
    ],
)
def test_invalid_transitions_are_refused(setup: list[str], action: str) -> None:
    owner = _owner()
    calls: dict[str, Callable[[], object]] = {
        "acquire": owner.acquire,
        "dispose": owner.dispose,
        "submit": lambda: owner.submit_for_verification(1, 1),
        "rescan": owner.rescan,
        "fail": lambda: owner.fail_verification("x"),
    }
    for step in setup:
        calls[step]()
    state = owner.state
    with pytest.raises(InvalidTransition):
        calls[action]()
    assert _state(owner) is state


# --- ownership ----------------------------------------------------------


def test_a_duplicate_owner_is_rejected_immediately() -> None:
    slots = OwnerSlots()
    first = _owner(Source(), slots=slots)
    first.acquire()
    second_source = Source()
    second = _owner(second_source, slots=slots)
    with pytest.raises(DuplicateOwnership):
        second.acquire()
    assert _state(second) is OwnerState.UNACQUIRED
    assert second_source.reads == []
    assert _state(first) is OwnerState.RETAINED
    first.dispose()
    third = _owner(Source(), slots=slots)
    third.acquire()
    assert _state(third) is OwnerState.RETAINED


def test_concurrent_claims_have_exactly_one_winner() -> None:
    slots = OwnerSlots()
    gate = threading.Barrier(8)
    won: list[int] = []
    lost: list[int] = []

    def claim(index: int) -> None:
        gate.wait()
        try:
            slots.claim("shared")
        except DuplicateOwnership:
            lost.append(index)
        else:
            won.append(index)

    threads = [threading.Thread(target=claim, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert len(won) == 1
    assert len(lost) == 7


def test_concurrent_reservations_never_exceed_the_bound() -> None:
    # READ_BYTES work bound 90; 16 threads ask for 10 each: 9 fit.
    budget = _budget()
    gate = threading.Barrier(16)
    accepted: list[int] = []
    refused: list[int] = []

    def take(index: int) -> None:
        gate.wait()
        try:
            budget.reserve(R.READ_BYTES, 10)
        except BudgetExceeded:
            refused.append(index)
        else:
            accepted.append(index)

    threads = [threading.Thread(target=take, args=(i,)) for i in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert len(accepted) == 9
    assert len(refused) == 7
    assert budget.remaining(R.READ_BYTES) == 0
    assert budget.outstanding() == 9


# --- isolation ----------------------------------------------------------

ROOT = Path(__file__).resolve().parents[3]


def test_no_production_module_imports_the_prototype() -> None:
    offenders = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            offenders += [str(path) for name in names if name.split(".")[0] == "prototypes"]
    assert offenders == []


def test_the_prototype_imports_no_production_code_and_issues_no_authority() -> None:
    tree = ast.parse(Path(f.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {"__future__", "enum", "threading", "collections", "dataclasses", "typing"}
    public = {name for name in vars(f) if not name.startswith("_")}
    assert not {n for n in public if "Evidence" in n or "Authority" in n or "Lease" in n}


def test_an_interruption_during_disposal_is_recorded_then_propagates() -> None:
    class Interrupting(Source):
        def dispose(self) -> None:
            raise KeyboardInterrupt

    owner = _owner(Interrupting())
    owner.acquire()
    with pytest.raises(KeyboardInterrupt):
        owner.dispose()
    assert _state(owner) is OwnerState.CLEANUP_INCOMPLETE
    assert not owner.completion().clean
