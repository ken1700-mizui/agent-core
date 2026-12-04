"""D95-F: isolated SYNTHETIC C6-A foundation -- acquisition budget and ownership.

This is a test-side prototype (OD-87-6 for D95 only). It is not a
production module, nothing under ``src/`` imports it, and it enforces
nothing real: no memory, disk, process or time limit. "Bytes", "scans",
"ticks" are counters that the synthetic fixtures report honestly; a real
component would have to measure them. It issues no ``VerifiedEvidence`` and
no authority, and holds no real descriptor, lock, memfd or key.

Contract (candidate, not a production decision):

Policy: ``AcquisitionPolicy`` names an explicit limit for EVERY resource
kind, a protected cleanup reserve per resource (``0 <= reserve <= limit``)
and an absolute deadline in synthetic ticks. There are no defaults: the
caller injects every number (no production threshold is approved).

Accounting (``Budget``):
- ``reserve(resource, amount, purpose)`` checks, then records an
  outstanding reservation. A CUMULATIVE resource counts reserved plus
  consumed against its limit; ordinary work (``Purpose.WORK``) may use at
  most ``limit - cleanup_reserve``; cleanup (``Purpose.CLEANUP``) may use
  up to ``limit``. A CEILING resource (traversal depth) checks one value
  against the same bound and accumulates nothing.
- ``consume(reservation, amount)`` moves at most the reservation's
  remaining amount from reserved to consumed.
- ``release(reservation)`` returns the unconsumed part; once only.
- A rejection (``BudgetExceeded``, ``DeadlineExpired``, ``InvalidAmount``,
  ``ReservationClosed``) changes no state.
- Work is refused once ``clock.now() >= deadline``; cleanup is still
  allowed (from what is left, the reserve included), but a lifecycle that
  passed its deadline never completes cleanly.
- All state changes happen under one lock: concurrent reservations never
  exceed a limit.

Ownership (``SyntheticOwner``): states UNACQUIRED, ACQUIRING, RETAINED,
VERIFICATION_PENDING, FAILED, DISPOSING, DISPOSED, CLEANUP_INCOMPLETE. The
input bytes are reserved BEFORE any synthetic read. One owner per source:
a second claim is rejected immediately (the isolated policy proposed
under OD-87-9; no waiting). ``completion()`` is clean only when the owner
reached DISPOSED with no failure, no expired deadline and no outstanding
reservation; CLEANUP_INCOMPLETE is terminal here (no blind retry).
A clean completion is NOT verification, evidence or acceptance.
"""

from __future__ import annotations

import enum
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Protocol


class Resource(enum.Enum):
    INPUT_BYTES = "input_bytes"
    READ_BYTES = "read_bytes"  # cumulative
    WRITE_COPY_BYTES = "write_copy_bytes"  # cumulative
    INVENTORY_ENTRIES = "inventory_entries"  # cumulative
    TRAVERSAL_DEPTH = "traversal_depth"  # ceiling
    SCANS = "scans"  # cumulative (repeated scans count each time)
    SQLITE_UNITS = "sqlite_units"  # cumulative abstract processing allowance
    TEMP_STORAGE_BYTES = "temp_storage_bytes"  # cumulative


CEILING: frozenset[Resource] = frozenset({Resource.TRAVERSAL_DEPTH})


class Purpose(enum.Enum):
    WORK = "work"
    CLEANUP = "cleanup"


class FoundationError(Exception):
    """A refusal of the synthetic foundation (the state is unchanged)."""


class InvalidAmount(FoundationError):  # noqa: N818 -- domain name
    pass


class InvalidPolicy(FoundationError):  # noqa: N818 -- domain name
    pass


class BudgetExceeded(FoundationError):  # noqa: N818 -- domain name
    pass


class DeadlineExpired(FoundationError):  # noqa: N818 -- domain name
    pass


class ReservationClosed(FoundationError):  # noqa: N818 -- domain name
    pass


class DuplicateOwnership(FoundationError):  # noqa: N818 -- domain name
    pass


class InvalidTransition(FoundationError):  # noqa: N818 -- domain name
    pass


def _count(value: object, what: str, *, minimum: int) -> int:
    if type(value) is not int:
        raise InvalidAmount(f"{what} must be an int, not {type(value).__name__}")
    if value < minimum:
        raise InvalidAmount(f"{what} must be at least {minimum}")
    return value


class Clock(Protocol):
    def now(self) -> int: ...


@dataclass(frozen=True)
class AcquisitionPolicy:
    limits: Mapping[Resource, int]
    cleanup_reserve: Mapping[Resource, int]
    deadline: int

    def __post_init__(self) -> None:
        if set(self.limits) != set(Resource):
            raise InvalidPolicy("a limit is required for every resource")
        if not set(self.cleanup_reserve) <= set(Resource):
            raise InvalidPolicy("unknown resource in the cleanup reserve")
        for resource, limit in self.limits.items():
            try:
                _count(limit, f"limit {resource.value}", minimum=0)
                reserve = _count(
                    self.cleanup_reserve.get(resource, 0),
                    f"reserve {resource.value}",
                    minimum=0,
                )
            except InvalidAmount as exc:
                raise InvalidPolicy(str(exc)) from exc
            if reserve > limit:
                raise InvalidPolicy(f"the cleanup reserve of {resource.value} exceeds its limit")
        try:
            _count(self.deadline, "deadline", minimum=0)
        except InvalidAmount as exc:
            raise InvalidPolicy(str(exc)) from exc


@dataclass
class Reservation:
    resource: Resource
    amount: int
    purpose: Purpose
    consumed: int = 0
    closed: bool = False

    @property
    def remaining(self) -> int:
        return self.amount - self.consumed


class Budget:
    def __init__(self, policy: AcquisitionPolicy, clock: Clock) -> None:
        if type(policy) is not AcquisitionPolicy:
            raise InvalidPolicy("policy must be an AcquisitionPolicy")
        self._policy = policy
        self._clock = clock
        self._lock = threading.Lock()
        self._reserved = dict.fromkeys(Resource, 0)
        self._consumed = dict.fromkeys(Resource, 0)
        self._open: list[Reservation] = []
        self.deadline_passed = False

    def _bound(self, resource: Resource, purpose: Purpose) -> int:
        limit = self._policy.limits[resource]
        if purpose is Purpose.CLEANUP:
            return limit
        return limit - self._policy.cleanup_reserve.get(resource, 0)

    def _check_time(self, purpose: Purpose) -> None:
        if self._clock.now() >= self._policy.deadline:
            self.deadline_passed = True
            if purpose is Purpose.WORK:
                raise DeadlineExpired("the deadline has passed")

    def expired(self) -> bool:
        """The deadline has passed now, or was observed passed earlier."""
        with self._lock:
            if self._clock.now() >= self._policy.deadline:
                self.deadline_passed = True
            return self.deadline_passed

    def remaining(self, resource: Resource, purpose: Purpose = Purpose.WORK) -> int:
        with self._lock:
            if resource in CEILING:
                return self._bound(resource, purpose)
            used = self._reserved[resource] + self._consumed[resource]
            return max(self._bound(resource, purpose) - used, 0)

    def consumed(self, resource: Resource) -> int:
        with self._lock:
            return self._consumed[resource]

    def outstanding(self) -> int:
        with self._lock:
            return len(self._open)

    def reserve(
        self, resource: Resource, amount: object, purpose: Purpose = Purpose.WORK
    ) -> Reservation:
        if type(resource) is not Resource or type(purpose) is not Purpose:
            raise InvalidAmount("resource and purpose must be the foundation's enums")
        value = _count(amount, "amount", minimum=1)
        with self._lock:
            self._check_time(purpose)
            bound = self._bound(resource, purpose)
            if resource in CEILING:
                if value > bound:
                    raise BudgetExceeded(f"{resource.value} {value} exceeds {bound}")
                return Reservation(resource, value, purpose, consumed=value, closed=True)
            used = self._reserved[resource] + self._consumed[resource]
            if used + value > bound:
                raise BudgetExceeded(
                    f"{resource.value}: {value} requested, {max(bound - used, 0)} available"
                )
            self._reserved[resource] += value
            reservation = Reservation(resource, value, purpose)
            self._open.append(reservation)
            return reservation

    def consume(self, reservation: Reservation, amount: object) -> None:
        value = _count(amount, "amount", minimum=0)
        with self._lock:
            if reservation.closed or reservation not in self._open:
                raise ReservationClosed("the reservation is closed")
            self._check_time(reservation.purpose)
            if value > reservation.remaining:
                raise BudgetExceeded(
                    f"{reservation.resource.value}: {value} consumed, "
                    f"{reservation.remaining} reserved"
                )
            reservation.consumed += value
            self._reserved[reservation.resource] -= value
            self._consumed[reservation.resource] += value

    def release(self, reservation: Reservation) -> None:
        with self._lock:
            if reservation.closed or reservation not in self._open:
                raise ReservationClosed("the reservation is closed")
            self._reserved[reservation.resource] -= reservation.remaining
            reservation.closed = True
            self._open.remove(reservation)

    def spend(self, resource: Resource, amount: int, purpose: Purpose = Purpose.WORK) -> None:
        """Reserve, consume all, release: one accounted operation."""
        reservation = self.reserve(resource, amount, purpose)
        if reservation.closed:  # a ceiling check
            return
        try:
            self.consume(reservation, amount)
        finally:
            self.release(reservation)


class OwnerState(enum.Enum):
    UNACQUIRED = "unacquired"
    ACQUIRING = "acquiring"
    RETAINED = "retained"
    VERIFICATION_PENDING = "verification_pending"
    FAILED = "failed"
    DISPOSING = "disposing"
    DISPOSED = "disposed"
    CLEANUP_INCOMPLETE = "cleanup_incomplete"


class SyntheticSource(Protocol):
    """What a synthetic source reports; nothing here touches the OS."""

    source_id: str
    size: int
    entries: tuple[int, ...]  # the depth of each inventory entry

    def read_chunk(self, offset: int, length: int) -> bytes: ...

    def dispose(self) -> None: ...


class OwnerSlots:
    """One owner per source id; a second claim is rejected immediately."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: set[str] = set()

    def claim(self, source_id: str) -> None:
        with self._lock:
            if source_id in self._held:
                raise DuplicateOwnership(f"{source_id} already has an owner")
            self._held.add(source_id)

    def free(self, source_id: str) -> None:
        with self._lock:
            self._held.discard(source_id)

    def held(self, source_id: str) -> bool:
        with self._lock:
            return source_id in self._held


@dataclass(frozen=True)
class Completion:
    clean: bool
    state: OwnerState
    reasons: tuple[str, ...]


_ALLOWED: dict[OwnerState, frozenset[OwnerState]] = {
    OwnerState.UNACQUIRED: frozenset({OwnerState.ACQUIRING, OwnerState.FAILED}),
    OwnerState.ACQUIRING: frozenset({OwnerState.RETAINED, OwnerState.FAILED}),
    OwnerState.RETAINED: frozenset(
        {OwnerState.VERIFICATION_PENDING, OwnerState.FAILED, OwnerState.DISPOSING}
    ),
    OwnerState.VERIFICATION_PENDING: frozenset({OwnerState.FAILED, OwnerState.DISPOSING}),
    OwnerState.FAILED: frozenset({OwnerState.DISPOSING}),
    OwnerState.DISPOSING: frozenset({OwnerState.DISPOSED, OwnerState.CLEANUP_INCOMPLETE}),
    OwnerState.DISPOSED: frozenset(),
    OwnerState.CLEANUP_INCOMPLETE: frozenset(),
}


@dataclass
class SyntheticOwner:
    source: SyntheticSource
    budget: Budget
    slots: OwnerSlots
    chunk: int
    on_tick: Callable[[], None] = lambda: None
    state: OwnerState = OwnerState.UNACQUIRED
    retained: bytes | None = None
    failures: list[str] = field(default_factory=list)
    _claimed: bool = False

    def _move(self, target: OwnerState) -> None:
        if target not in _ALLOWED[self.state]:
            raise InvalidTransition(f"{self.state.value} -> {target.value}")
        self.state = target

    def _fail(self, reason: str) -> None:
        self.failures.append(reason)
        self._move(OwnerState.FAILED)

    def acquire(self) -> None:
        """UNACQUIRED -> ACQUIRING -> RETAINED, or FAILED. The input bytes are
        accounted before the first synthetic read."""
        if self.state is not OwnerState.UNACQUIRED:
            raise InvalidTransition(f"acquire from {self.state.value}")
        _count(self.chunk, "chunk", minimum=1)
        # A duplicate claim raises here and changes nothing: this owner never
        # owned the source.
        self.slots.claim(self.source.source_id)
        self._claimed = True
        try:
            self.budget.spend(Resource.INPUT_BYTES, max(self.source.size, 1))
            self.budget.spend(Resource.INVENTORY_ENTRIES, max(len(self.source.entries), 1))
            for depth in self.source.entries:
                self.budget.spend(Resource.TRAVERSAL_DEPTH, max(depth, 1))
        except FoundationError as exc:
            self._fail(f"before acquisition: {exc}")
            raise
        self._move(OwnerState.ACQUIRING)
        parts: list[bytes] = []
        try:
            self.budget.spend(Resource.SCANS, 1)
            offset = 0
            while offset < self.source.size:
                length = min(self.chunk, self.source.size - offset)
                self.budget.spend(Resource.READ_BYTES, length)
                self.on_tick()
                part = self.source.read_chunk(offset, length)
                if len(part) != length:
                    raise FoundationError("the synthetic source returned a short read")
                parts.append(part)
                offset += length
            self.budget.spend(Resource.WRITE_COPY_BYTES, max(self.source.size, 1))
        except BaseException as exc:
            self._fail(f"during acquisition: {exc!r}")
            raise
        self.retained = b"".join(parts)
        self._move(OwnerState.RETAINED)

    def rescan(self) -> None:
        """A repeated scan of the retained copy: it costs a scan and its reads."""
        if self.state not in (OwnerState.RETAINED, OwnerState.VERIFICATION_PENDING):
            raise InvalidTransition(f"rescan from {self.state.value}")
        assert self.retained is not None
        self.budget.spend(Resource.SCANS, 1)
        self.budget.spend(Resource.READ_BYTES, max(len(self.retained), 1))

    def submit_for_verification(self, sqlite_units: int, temp_bytes: int) -> None:
        """RETAINED -> VERIFICATION_PENDING after accounting the SQLite and
        temporary-storage allowances. No verification happens here."""
        if self.state is not OwnerState.RETAINED:
            raise InvalidTransition(f"submit from {self.state.value}")
        try:
            self.budget.spend(Resource.SQLITE_UNITS, sqlite_units)
            self.budget.spend(Resource.TEMP_STORAGE_BYTES, temp_bytes)
        except FoundationError as exc:
            self._fail(f"verification allowance: {exc}")
            raise
        self._move(OwnerState.VERIFICATION_PENDING)

    def fail_verification(self, reason: str) -> None:
        if self.state is not OwnerState.VERIFICATION_PENDING:
            raise InvalidTransition(f"fail_verification from {self.state.value}")
        self._fail(f"verification: {reason}")

    def dispose(self) -> None:
        """-> DISPOSING -> DISPOSED or CLEANUP_INCOMPLETE. One attempt; the
        confirmation scan comes from the cleanup reserve. A failure is
        recorded, never retried."""
        if self.state is OwnerState.UNACQUIRED:
            self._fail("disposed before acquisition")
        self._move(OwnerState.DISPOSING)
        try:
            if self.retained is not None or self.failures:
                self.budget.spend(Resource.SCANS, 1, Purpose.CLEANUP)
            if self._claimed:
                self.source.dispose()
        except BaseException as exc:  # recorded as CLEANUP_INCOMPLETE, then re-raised if fatal
            self.failures.append(f"cleanup: {exc!r}")
            self._move(OwnerState.CLEANUP_INCOMPLETE)
            if not isinstance(exc, Exception):
                raise  # an interruption still propagates, after the record
            return  # the source stays claimed: its state is uncertain
        self.retained = None
        if self._claimed:
            self.slots.free(self.source.source_id)
            self._claimed = False
        self._move(OwnerState.DISPOSED)

    def completion(self) -> Completion:
        reasons = list(self.failures)
        if self.state is not OwnerState.DISPOSED:
            reasons.append(f"not disposed: {self.state.value}")
        if self.budget.expired():
            reasons.append("the deadline passed")
        if self.budget.outstanding():
            reasons.append("outstanding reservations")
        return Completion(clean=not reasons, state=self.state, reasons=tuple(reasons))
