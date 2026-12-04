"""D95-F / D97: isolated SYNTHETIC C6-A foundation -- acquisition budget and ownership.

This is a test-side prototype (OD-87-6 for D95/D97 only). It is not a
production module, nothing under ``src/`` imports it, and it enforces
nothing real: no memory, disk, process or time limit. "Bytes", "scans",
"ticks" are counters that the synthetic fixtures report; a real component
would have to measure them. It issues no ``VerifiedEvidence`` and no
authority, and holds no real descriptor, lock, memfd or key. Process-local
object identity (the handles and tokens below) is NOT cryptographic
authentication and NOT OS isolation: it only makes the supported API
unable to confuse two budgets, two reservations or two owners.

Policy (D97-C, D96-04). ``AcquisitionPolicy`` validates and copies a
COMPLETE declaration: every ``Resource`` has an explicit limit and an
explicit cleanup reserve (``0 <= reserve <= limit``; a ceiling has reserve
0), plus an absolute deadline in synthetic ticks. Keys must be ``Resource``
members (strings and unknown keys are refused; a mapping that yields a key
twice is refused); values must be exact ints (``bool`` and floats are
refused). Nothing omitted becomes zero. The stored policy is immutable and
what it publishes is read-only. The numbers are injected by the caller;
none is an approved production threshold.

Accounting (D97-B/G, D96-03/08). The ``Budget`` holds the only balances:
per resource, ``consumed`` (cumulative, never decreases), ``held``
(capacity reserved and not yet settled, i.e. held concurrently) and
``unresolved`` (conservative holds whose actual use is unknown). A
reservation's lifecycle lives in the Budget, keyed by a handle the Budget
issued: RESERVED -> (``release``) RELEASED, or RESERVED -> (``begin``)
IN_PROGRESS -> (``settle``) SETTLED or (``hold_unresolved``) UNRESOLVED.

- ``reserve`` authorizes new work: refused at or after the deadline for
  ``Purpose.WORK``; ``WORK`` may use ``limit - reserve``, ``CLEANUP`` up to
  ``limit``; ``consumed + held + unresolved`` never exceeds the bound.
- ``begin`` marks that irreversible work starts (deadline-checked for WORK).
  After it, the reservation can no longer be released as unused.
- ``settle`` records the actual use (``0 <= actual <= reserved``) ONCE. It is
  allowed after the deadline: it accounts for work already authorized. The
  unused part returns to the pool.
- ``hold_unresolved`` keeps the whole reservation as an unresolved hold when
  the actual use cannot be established. It is never released.
- ``release`` returns a reservation that never began. A begun one is refused.
- Every operation validates the handle (issued by THIS Budget, the very
  object issued, in the required state) and the amount BEFORE changing
  anything; a refusal leaves the state unchanged. All changes happen under
  one lock. Handles cannot be constructed, copied or pickled.
- Reservation exhaustion refuses new work; deadline exhaustion refuses new
  work; accounting uncertainty is kept as an unresolved hold. None of them
  erases consumption, and any of them prevents a successful outcome.

Ownership (D97-D, D96-05). ``OwnershipRegistry.claim(resource_id, owner)``
validates the identifier, refuses a conflicting claim immediately (no
waiting: the isolated policy proposed under OD-87-9, not a production
decision) and issues a token bound to the registry, the identifier and the
owner. ``release(token, owner)`` releases exactly that identifier and only
for the current token of the same owner; foreign, stale, duplicate or
fabricated tokens are refused before anything changes. The owner captures
the source's identity once, before claiming, and never reads the mutable
source attributes again.

Lifecycle (D97-E/F, D96-06/07). States UNACQUIRED, ACQUIRING, RETAINED,
VERIFICATION_PENDING, FAILED, DISPOSING, DISPOSED, CLEANUP_INCOMPLETE.
Source metadata (identifier, size >= 1, entries of depth >= 1) is validated
before it is used; invalid metadata fails, it is never normalized. From
the successful claim on, the owner is responsible for cleanup: any
``Exception`` or ``BaseException`` during acquisition moves it to FAILED
(still holding the token, so ``dispose`` can release it) and propagates.
Every read is accounted before it happens and its return value is checked
(exact ``bytes`` of the requested length). A failure of a MANDATORY
verification operation (``rescan``, the verification allowance,
``fail_verification``) is recorded as a verification failure and is never
erased by a later disposal; ``can_rescan`` is the optional inquiry and
changes nothing. ``dispose`` makes one attempt: the cleanup scan comes from
the cleanup reserve, the source must CONFIRM reclamation (``dispose()``
returns ``True``), and only then is the ownership token released. Anything
else leaves CLEANUP_INCOMPLETE with the token still registered (explicit,
unresolved responsibility); it is terminal here (no blind retry).
In-process handlers cannot recover anything after process termination or
an uncatchable failure; that needs the external supervision of OD-87-11.

``completion()`` reports separately: operation success, verification status,
disposal status, unresolved ownership, unresolved accounting, deadline
expiry, and ``eligible_for_success`` (all of them good). Eligibility is NOT
verification, evidence or acceptance.
"""

from __future__ import annotations

import enum
import itertools
import threading
import types
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final, NoReturn, Protocol


class Resource(enum.Enum):
    INPUT_BYTES = "input_bytes"
    READ_BYTES = "read_bytes"  # cumulative
    WRITE_COPY_BYTES = "write_copy_bytes"  # cumulative
    INVENTORY_ENTRIES = "inventory_entries"  # cumulative
    TRAVERSAL_DEPTH = "traversal_depth"  # ceiling
    SCANS = "scans"  # cumulative (repeated scans count each time)
    SQLITE_UNITS = "sqlite_units"  # cumulative abstract processing allowance
    TEMP_STORAGE_BYTES = "temp_storage_bytes"  # cumulative (bytes ever written)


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


class InvalidSource(FoundationError):  # noqa: N818 -- domain name
    pass


class BudgetExceeded(FoundationError):  # noqa: N818 -- domain name
    pass


class DeadlineExpired(FoundationError):  # noqa: N818 -- domain name
    pass


class ReservationClosed(FoundationError):  # noqa: N818 -- domain name
    """The reservation is not in a state that allows the operation."""


class OutstandingConsumption(ReservationClosed):
    """Work began: the reservation must be settled or held, not released."""


class ForeignReservation(FoundationError):  # noqa: N818 -- domain name
    pass


class DuplicateOwnership(FoundationError):  # noqa: N818 -- domain name
    pass


class ForeignOwnership(FoundationError):  # noqa: N818 -- domain name
    pass


class InvalidTransition(FoundationError):  # noqa: N818 -- domain name
    pass


class UnconfirmedReclamation(FoundationError):  # noqa: N818 -- domain name
    pass


_ISSUER: Final = object()  # handles and tokens are issued by this module only


def _count(value: object, what: str, *, minimum: int) -> int:
    if type(value) is not int:
        raise InvalidAmount(f"{what} must be an int, not {type(value).__name__}")
    if value < minimum:
        raise InvalidAmount(f"{what} must be at least {minimum}")
    return value


def _complete_table(mapping: object, what: str) -> dict[Resource, int]:
    if not isinstance(mapping, Mapping):
        raise InvalidPolicy(f"the {what} table must be a mapping")
    table: dict[Resource, int] = {}
    for key, value in mapping.items():
        if type(key) is not Resource:
            raise InvalidPolicy(f"unknown {what} dimension: {key!r}")
        if key in table:
            raise InvalidPolicy(f"duplicate {what} dimension: {key.value}")
        try:
            table[key] = _count(value, f"{what} {key.value}", minimum=0)
        except InvalidAmount as exc:
            raise InvalidPolicy(str(exc)) from exc
    missing = [r.value for r in Resource if r not in table]
    if missing:
        raise InvalidPolicy(f"the {what} table must declare every resource; missing: {missing}")
    return table


class _Immutable:
    __slots__ = ()

    def __setattr__(self, name: str, value: object) -> NoReturn:
        raise AttributeError(f"{type(self).__name__} is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        raise AttributeError(f"{type(self).__name__} is immutable")


class AcquisitionPolicy(_Immutable):
    """A validated, defensively copied, immutable budget policy."""

    __slots__ = ("_deadline", "_limits", "_reserve")
    _limits: Mapping[Resource, int]
    _reserve: Mapping[Resource, int]
    _deadline: int

    def __init__(self, *, limits: object, cleanup_reserve: object, deadline: object) -> None:
        lim = _complete_table(limits, "limit")
        res = _complete_table(cleanup_reserve, "cleanup reserve")
        for resource in Resource:
            if res[resource] > lim[resource]:
                raise InvalidPolicy(f"the cleanup reserve of {resource.value} exceeds its limit")
            if resource in CEILING and res[resource] != 0:
                raise InvalidPolicy(f"{resource.value} is a ceiling: its cleanup reserve is 0")
        try:
            when = _count(deadline, "deadline", minimum=0)
        except InvalidAmount as exc:
            raise InvalidPolicy(str(exc)) from exc
        object.__setattr__(self, "_limits", types.MappingProxyType(lim))
        object.__setattr__(self, "_reserve", types.MappingProxyType(res))
        object.__setattr__(self, "_deadline", when)

    @property
    def limits(self) -> Mapping[Resource, int]:
        return self._limits  # read-only view of a private copy

    @property
    def cleanup_reserve(self) -> Mapping[Resource, int]:
        return self._reserve

    @property
    def deadline(self) -> int:
        return self._deadline


class Clock(Protocol):
    def now(self) -> int: ...


class ReservationState(enum.Enum):
    RESERVED = "reserved"
    IN_PROGRESS = "in_progress"
    SETTLED = "settled"
    RELEASED = "released"
    UNRESOLVED = "unresolved"


class ReservationHandle(_Immutable):
    """An opaque handle issued by one Budget for one reservation. It carries
    no balance: the Budget is the only source of truth."""

    __slots__ = ("_issuer", "_purpose", "_resource", "_serial")
    _issuer: object
    _purpose: Purpose
    _resource: Resource
    _serial: int

    def __init__(
        self, token: object, issuer: object, serial: int, resource: Resource, purpose: Purpose
    ) -> None:
        if token is not _ISSUER:
            raise TypeError("a ReservationHandle is issued by Budget.reserve only")
        object.__setattr__(self, "_issuer", issuer)
        object.__setattr__(self, "_serial", serial)
        object.__setattr__(self, "_resource", resource)
        object.__setattr__(self, "_purpose", purpose)

    @property
    def serial(self) -> int:
        return self._serial

    @property
    def resource(self) -> Resource:
        return self._resource

    @property
    def purpose(self) -> Purpose:
        return self._purpose

    def __copy__(self) -> NoReturn:
        raise TypeError("a reservation handle cannot be copied")

    def __deepcopy__(self, _memo: object) -> NoReturn:
        raise TypeError("a reservation handle cannot be copied")

    def __reduce_ex__(self, _protocol: object) -> NoReturn:
        raise TypeError("a reservation handle cannot be pickled")

    def __repr__(self) -> str:
        return f"ReservationHandle(#{self._serial} {self._resource.value} {self._purpose.value})"


@dataclass
class _Record:  # internal; never handed out. Accounting reads only these
    handle: ReservationHandle  # fields, never the caller-held handle's.
    resource: Resource
    purpose: Purpose
    amount: int
    state: ReservationState
    actual: int = 0


@dataclass(frozen=True)
class ResourceBalance:
    consumed: int
    held: int
    unresolved: int


@dataclass(frozen=True)
class BudgetState:
    """An immutable copy of every balance and reservation (for comparison)."""

    balances: tuple[tuple[Resource, ResourceBalance], ...]
    reservations: tuple[tuple[int, Resource, Purpose, int, ReservationState, int], ...]


class Budget:
    def __init__(self, policy: AcquisitionPolicy, clock: Clock) -> None:
        if type(policy) is not AcquisitionPolicy:
            raise InvalidPolicy("policy must be an AcquisitionPolicy")
        if not callable(getattr(clock, "now", None)):
            raise InvalidPolicy("clock must provide now()")
        self._policy = policy
        self._clock = clock
        self._lock = threading.Lock()
        self._identity = object()  # what this Budget's handles are bound to
        self._serials = itertools.count(1)
        self._consumed = dict.fromkeys(Resource, 0)
        self._held = dict.fromkeys(Resource, 0)
        self._unresolved = dict.fromkeys(Resource, 0)
        self._records: dict[int, _Record] = {}

    @property
    def policy(self) -> AcquisitionPolicy:
        return self._policy

    # ---------------------------------------------------------------- checks

    def _expired_now(self) -> bool:
        now = self._clock.now()
        if type(now) is not int:
            raise InvalidAmount(f"the clock must report an int, not {type(now).__name__}")
        return now >= self._policy.deadline

    def _bound(self, resource: Resource, purpose: Purpose) -> int:
        limit = self._policy.limits[resource]
        if purpose is Purpose.CLEANUP:
            return limit
        return limit - self._policy.cleanup_reserve[resource]

    def _used(self, resource: Resource) -> int:
        return self._consumed[resource] + self._held[resource] + self._unresolved[resource]

    def _record(self, handle: object, *allowed: ReservationState) -> _Record:
        if type(handle) is not ReservationHandle:
            raise ForeignReservation("not a reservation handle")
        if handle._issuer is not self._identity:
            raise ForeignReservation("the reservation was issued by another budget")
        record = self._records.get(handle._serial)
        if record is None or record.handle is not handle:
            raise ForeignReservation("the reservation was not issued by this budget")
        if record.state not in allowed:
            if record.state is ReservationState.IN_PROGRESS:
                raise OutstandingConsumption(
                    f"reservation #{handle._serial} began: settle it or hold it unresolved"
                )
            raise ReservationClosed(f"reservation #{handle._serial} is {record.state.value}")
        return record

    @staticmethod
    def _kinds(resource: object, purpose: object) -> tuple[Resource, Purpose]:
        if type(resource) is not Resource or type(purpose) is not Purpose:
            raise InvalidAmount("resource and purpose must be the foundation's enums")
        return resource, purpose

    # ------------------------------------------------------------ operations

    def reserve(
        self, resource: Resource, amount: object, purpose: Purpose = Purpose.WORK
    ) -> ReservationHandle:
        resource, purpose = self._kinds(resource, purpose)
        if resource in CEILING:
            raise InvalidAmount(f"{resource.value} is a ceiling: use check_ceiling")
        value = _count(amount, "amount", minimum=1)
        with self._lock:
            if purpose is Purpose.WORK and self._expired_now():
                raise DeadlineExpired("the deadline has passed: no new work")
            bound = self._bound(resource, purpose)
            used = self._used(resource)
            if used + value > bound:
                raise BudgetExceeded(
                    f"{resource.value}: {value} requested, {max(bound - used, 0)} available"
                )
            serial = next(self._serials)
            handle = ReservationHandle(_ISSUER, self._identity, serial, resource, purpose)
            self._records[serial] = _Record(
                handle, resource, purpose, value, ReservationState.RESERVED
            )
            self._held[resource] += value
            return handle

    def begin(self, handle: ReservationHandle) -> None:
        with self._lock:
            record = self._record(handle, ReservationState.RESERVED)
            if record.purpose is Purpose.WORK and self._expired_now():
                raise DeadlineExpired("the deadline has passed: no new work")
            record.state = ReservationState.IN_PROGRESS

    def settle(self, handle: ReservationHandle, actual: object) -> None:
        value = _count(actual, "actual", minimum=0)
        with self._lock:
            record = self._record(handle, ReservationState.IN_PROGRESS)
            if value > record.amount:
                raise BudgetExceeded(
                    f"{record.resource.value}: {value} settled, {record.amount} reserved"
                )
            self._held[record.resource] -= record.amount
            self._consumed[record.resource] += value
            record.actual = value
            record.state = ReservationState.SETTLED

    def hold_unresolved(self, handle: ReservationHandle) -> None:
        with self._lock:
            record = self._record(handle, ReservationState.IN_PROGRESS)
            self._held[record.resource] -= record.amount
            self._unresolved[record.resource] += record.amount
            record.state = ReservationState.UNRESOLVED

    def release(self, handle: ReservationHandle) -> None:
        with self._lock:
            record = self._record(handle, ReservationState.RESERVED)
            self._held[record.resource] -= record.amount
            record.state = ReservationState.RELEASED

    def abandon(self, handle: ReservationHandle) -> None:
        """For failure paths: release a reservation that never began, keep a
        begun one as an unresolved hold, leave a closed one alone."""
        with self._lock:
            record = self._record(handle, *ReservationState)
            if record.state is ReservationState.RESERVED:
                self._held[record.resource] -= record.amount
                record.state = ReservationState.RELEASED
            elif record.state is ReservationState.IN_PROGRESS:
                self._held[record.resource] -= record.amount
                self._unresolved[record.resource] += record.amount
                record.state = ReservationState.UNRESOLVED

    def spend(self, resource: Resource, amount: int, purpose: Purpose = Purpose.WORK) -> None:
        """Reserve, begin and settle the full amount: one accounted operation
        whose work happens synchronously with the accounting."""
        handle = self.reserve(resource, amount, purpose)
        try:
            self.begin(handle)
        except BaseException:
            self.abandon(handle)
            raise
        self.settle(handle, amount)

    def check_ceiling(
        self, resource: Resource, value: object, purpose: Purpose = Purpose.WORK
    ) -> None:
        resource, purpose = self._kinds(resource, purpose)
        if resource not in CEILING:
            raise InvalidAmount(f"{resource.value} is cumulative: use reserve")
        checked = _count(value, "value", minimum=1)
        with self._lock:
            if purpose is Purpose.WORK and self._expired_now():
                raise DeadlineExpired("the deadline has passed: no new work")
            bound = self._bound(resource, purpose)
            if checked > bound:
                raise BudgetExceeded(f"{resource.value} {checked} exceeds {bound}")

    # ---------------------------------------------------------------- reads

    def remaining(self, resource: Resource, purpose: Purpose = Purpose.WORK) -> int:
        resource, purpose = self._kinds(resource, purpose)
        with self._lock:
            bound = self._bound(resource, purpose)
            if resource in CEILING:
                return bound
            return max(bound - self._used(resource), 0)

    def consumed(self, resource: Resource) -> int:
        with self._lock:
            return self._consumed[resource]

    def held(self, resource: Resource) -> int:
        with self._lock:
            return self._held[resource]

    def unresolved(self, resource: Resource) -> int:
        with self._lock:
            return self._unresolved[resource]

    def outstanding(self) -> int:
        """Reservations not yet closed (RESERVED or IN_PROGRESS)."""
        open_states = (ReservationState.RESERVED, ReservationState.IN_PROGRESS)
        with self._lock:
            return sum(1 for r in self._records.values() if r.state in open_states)

    def unresolved_total(self) -> int:
        with self._lock:
            return sum(self._unresolved.values())

    def state_of(self, handle: ReservationHandle) -> ReservationState:
        with self._lock:
            return self._record(handle, *ReservationState).state

    def expired(self) -> bool:
        with self._lock:
            return self._expired_now()

    def snapshot(self) -> BudgetState:
        with self._lock:
            balances = tuple(
                (r, ResourceBalance(self._consumed[r], self._held[r], self._unresolved[r]))
                for r in Resource
            )
            reservations = tuple(
                (s, rec.resource, rec.purpose, rec.amount, rec.state, rec.actual)
                for s, rec in sorted(self._records.items())
            )
            return BudgetState(balances, reservations)


# ---------------------------------------------------------------- ownership


class OwnershipToken(_Immutable):
    """Proof, within this process, of one claim: bound to the registry, the
    claimed identifier and the owner."""

    __slots__ = ("_owner", "_registry", "_resource_id", "_serial")
    _owner: object
    _registry: object
    _resource_id: str
    _serial: int

    def __init__(
        self, token: object, registry: object, resource_id: str, owner: object, serial: int
    ) -> None:
        if token is not _ISSUER:
            raise TypeError("an OwnershipToken is issued by OwnershipRegistry.claim only")
        object.__setattr__(self, "_registry", registry)
        object.__setattr__(self, "_resource_id", resource_id)
        object.__setattr__(self, "_owner", owner)
        object.__setattr__(self, "_serial", serial)

    @property
    def resource_id(self) -> str:
        return self._resource_id

    def __copy__(self) -> NoReturn:
        raise TypeError("an ownership token cannot be copied")

    def __deepcopy__(self, _memo: object) -> NoReturn:
        raise TypeError("an ownership token cannot be copied")

    def __reduce_ex__(self, _protocol: object) -> NoReturn:
        raise TypeError("an ownership token cannot be pickled")


def _resource_id(value: object) -> str:
    if type(value) is not str or not value or len(value) > 256 or not value.isprintable():
        raise InvalidSource("a resource identifier is a non-empty printable str (<= 256)")
    return value


class OwnershipRegistry:
    """One owner per resource identifier; a conflicting claim is refused at
    once (no waiting)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._identity = object()
        self._serials = itertools.count(1)
        self._held: dict[str, OwnershipToken] = {}

    def claim(self, resource_id: object, owner: object) -> OwnershipToken:
        rid = _resource_id(resource_id)
        if owner is None:
            raise InvalidSource("an owner is required")
        with self._lock:
            if rid in self._held:
                raise DuplicateOwnership(f"{rid} already has an owner")
            token = OwnershipToken(_ISSUER, self._identity, rid, owner, next(self._serials))
            self._held[rid] = token
            return token

    def release(self, token: object, owner: object) -> None:
        if type(token) is not OwnershipToken:
            raise ForeignOwnership("not an ownership token")
        with self._lock:
            if token._registry is not self._identity:
                raise ForeignOwnership("the token belongs to another registry")
            if token._owner is not owner:
                raise ForeignOwnership("the token belongs to another owner")
            if self._held.get(token._resource_id) is not token:
                raise ForeignOwnership("the token is stale or already released")
            del self._held[token._resource_id]

    def holds(self, resource_id: str) -> bool:
        with self._lock:
            return resource_id in self._held

    def current(self, token: OwnershipToken) -> bool:
        with self._lock:
            return self._held.get(token._resource_id) is token

    def held(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._held))


# ---------------------------------------------------------------- the owner


class OwnerState(enum.Enum):
    UNACQUIRED = "unacquired"
    ACQUIRING = "acquiring"
    RETAINED = "retained"
    VERIFICATION_PENDING = "verification_pending"
    FAILED = "failed"
    DISPOSING = "disposing"
    DISPOSED = "disposed"
    CLEANUP_INCOMPLETE = "cleanup_incomplete"


class Verification(enum.Enum):
    NOT_RUN = "not_run"
    PASSED = "passed"
    FAILED = "failed"


class Disposal(enum.Enum):
    NOT_DISPOSED = "not_disposed"
    DISPOSED = "disposed"
    CLEANUP_INCOMPLETE = "cleanup_incomplete"


class SyntheticSource(Protocol):
    """What a synthetic source reports; nothing here touches the OS."""

    source_id: str
    size: int
    entries: tuple[int, ...]  # the depth of each inventory entry

    def read_chunk(self, offset: int, length: int) -> bytes: ...

    def dispose(self) -> bool: ...  # True only when reclamation is confirmed


@dataclass(frozen=True)
class SourceIdentity:
    """The source metadata captured and validated once, before the claim."""

    resource_id: str
    size: int
    entries: tuple[int, ...]


def capture_source(source: object) -> SourceIdentity:
    rid = _resource_id(getattr(source, "source_id", None))
    size = getattr(source, "size", None)
    entries = getattr(source, "entries", None)
    if type(size) is not int or size < 1:
        raise InvalidSource(f"size must be an int >= 1, not {size!r}")
    if type(entries) is not tuple or not entries:
        raise InvalidSource("entries must be a non-empty tuple")
    for depth in entries:
        if type(depth) is not int or depth < 1:
            raise InvalidSource(f"an entry depth must be an int >= 1, not {depth!r}")
    return SourceIdentity(rid, size, entries)


@dataclass(frozen=True)
class Outcome:
    state: OwnerState
    operation_succeeded: bool
    verification: Verification
    disposal: Disposal
    ownership_unresolved: bool
    accounting_unresolved: bool
    deadline_expired: bool
    eligible_for_success: bool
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


def _no_tick() -> None:
    return None


class SyntheticOwner:
    def __init__(
        self,
        source: SyntheticSource,
        budget: Budget,
        registry: OwnershipRegistry,
        chunk: object,
        on_tick: Callable[[], None] = _no_tick,
    ) -> None:
        if type(budget) is not Budget or type(registry) is not OwnershipRegistry:
            raise TypeError("a Budget and an OwnershipRegistry are required")
        self._chunk = _count(chunk, "chunk", minimum=1)
        self._source = source
        self._budget = budget
        self._registry = registry
        self._on_tick = on_tick
        self._state = OwnerState.UNACQUIRED
        self._identity: SourceIdentity | None = None
        self._token: OwnershipToken | None = None
        self._retained: bytes | None = None
        self._acquired = False
        self._verification = Verification.NOT_RUN
        self._work_failures: list[str] = []
        self._verification_failures: list[str] = []
        self._cleanup_failures: list[str] = []

    # ---------------------------------------------------------------- reads

    @property
    def state(self) -> OwnerState:
        return self._state

    @property
    def source(self) -> Any:
        return self._source

    @property
    def budget(self) -> Budget:
        return self._budget

    @property
    def identity(self) -> SourceIdentity | None:
        return self._identity

    @property
    def retained(self) -> bytes | None:
        return self._retained

    @property
    def verification(self) -> Verification:
        return self._verification

    @property
    def failures(self) -> tuple[str, ...]:
        return (*self._work_failures, *self._verification_failures, *self._cleanup_failures)

    # ---------------------------------------------------------- transitions

    def _move(self, target: OwnerState) -> None:
        if target not in _ALLOWED[self._state]:
            raise InvalidTransition(f"{self._state.value} -> {target.value}")
        self._state = target

    def _fail_work(self, reason: str) -> None:
        self._work_failures.append(reason)
        self._move(OwnerState.FAILED)

    def _fail_verification(self, reason: str) -> None:
        self._verification = Verification.FAILED
        self._verification_failures.append(reason)
        self._move(OwnerState.FAILED)

    def acquire(self) -> None:
        """UNACQUIRED -> ACQUIRING -> RETAINED, or FAILED. A conflicting claim
        is refused immediately and leaves this owner UNACQUIRED (it owns
        nothing). From the claim on, every failure leaves FAILED with the
        token kept for ``dispose``."""
        if self._state is not OwnerState.UNACQUIRED:
            raise InvalidTransition(f"acquire from {self._state.value}")
        try:
            identity = capture_source(self._source)
        except BaseException as exc:
            self._fail_work(f"invalid source: {exc!r}")
            raise
        self._token = self._registry.claim(identity.resource_id, self)
        self._identity = identity
        self._state = OwnerState.ACQUIRING  # cleanup responsibility starts here
        try:
            self._retained = self._acquire_claimed(identity)
        except BaseException as exc:
            self._fail_work(f"during acquisition: {exc!r}")
            raise
        self._acquired = True
        self._move(OwnerState.RETAINED)

    def _acquire_claimed(self, identity: SourceIdentity) -> bytes:
        budget = self._budget
        budget.spend(Resource.INPUT_BYTES, identity.size)
        budget.spend(Resource.INVENTORY_ENTRIES, len(identity.entries))
        for depth in identity.entries:
            budget.check_ceiling(Resource.TRAVERSAL_DEPTH, depth)
        budget.spend(Resource.SCANS, 1)
        parts: list[bytes] = []
        offset = 0
        while offset < identity.size:
            length = min(self._chunk, identity.size - offset)
            handle = budget.reserve(Resource.READ_BYTES, length)
            try:
                budget.begin(handle)
                self._on_tick()
                part = self._source.read_chunk(offset, length)
            except BaseException:
                budget.abandon(handle)  # began: whether it read is unknown
                raise
            if type(part) is not bytes or len(part) != length:
                budget.abandon(handle)
                raise InvalidSource(
                    f"read_chunk returned {type(part).__name__}, expected {length} bytes"
                )
            budget.settle(handle, length)
            parts.append(part)
            offset += length
        data = b"".join(parts)
        if len(data) != identity.size:
            raise InvalidSource("the assembled copy has the wrong size")
        budget.spend(Resource.WRITE_COPY_BYTES, identity.size)
        return data

    def can_rescan(self) -> bool:
        """Optional preflight inquiry: would a rescan fit? Changes nothing."""
        if self._state not in (OwnerState.RETAINED, OwnerState.VERIFICATION_PENDING):
            return False
        assert self._retained is not None
        return self._budget.remaining(Resource.SCANS) >= 1 and self._budget.remaining(
            Resource.READ_BYTES
        ) >= len(self._retained)

    def rescan(self) -> None:
        """A MANDATORY verification rescan of the retained copy. Its failure
        is a verification failure (FAILED), never forgotten."""
        if self._state not in (OwnerState.RETAINED, OwnerState.VERIFICATION_PENDING):
            raise InvalidTransition(f"rescan from {self._state.value}")
        assert self._retained is not None
        try:
            self._budget.spend(Resource.SCANS, 1)
            self._budget.spend(Resource.READ_BYTES, len(self._retained))
        except BaseException as exc:
            self._fail_verification(f"mandatory rescan: {exc!r}")
            raise

    def submit_for_verification(self, sqlite_units: object, temp_bytes: object) -> None:
        """RETAINED -> VERIFICATION_PENDING after accounting the verification
        allowances (mandatory). No verification happens here."""
        if self._state is not OwnerState.RETAINED:
            raise InvalidTransition(f"submit from {self._state.value}")
        try:
            units = _count(sqlite_units, "sqlite_units", minimum=1)
            temp = _count(temp_bytes, "temp_bytes", minimum=1)
            self._budget.spend(Resource.SQLITE_UNITS, units)
            self._budget.spend(Resource.TEMP_STORAGE_BYTES, temp)
        except BaseException as exc:
            self._fail_verification(f"verification allowance: {exc!r}")
            raise
        self._move(OwnerState.VERIFICATION_PENDING)

    def pass_verification(self) -> None:
        """Synthetic stand-in for a verifier's positive result (tests only)."""
        if self._state is not OwnerState.VERIFICATION_PENDING:
            raise InvalidTransition(f"pass_verification from {self._state.value}")
        if self._verification is not Verification.NOT_RUN:
            raise InvalidTransition(f"verification is already {self._verification.value}")
        self._verification = Verification.PASSED

    def fail_verification(self, reason: str) -> None:
        if self._state is not OwnerState.VERIFICATION_PENDING:
            raise InvalidTransition(f"fail_verification from {self._state.value}")
        self._fail_verification(f"verification: {reason}")

    def dispose(self) -> None:
        """-> DISPOSING -> DISPOSED or CLEANUP_INCOMPLETE. One attempt. The
        token is released only after the source confirms reclamation; any
        other result keeps it registered (unresolved responsibility). An
        interruption is recorded first, then propagates."""
        if self._state is OwnerState.UNACQUIRED:
            self._fail_work("disposed before acquisition")
        self._move(OwnerState.DISPOSING)
        handle: ReservationHandle | None = None
        try:
            if self._token is not None:
                handle = self._budget.reserve(Resource.SCANS, 1, Purpose.CLEANUP)
                self._budget.begin(handle)
                confirmed = self._source.dispose()
                self._budget.settle(handle, 1)
                handle = None
                if confirmed is not True:
                    raise UnconfirmedReclamation(
                        f"the source did not confirm reclamation (returned {confirmed!r})"
                    )
                self._registry.release(self._token, self)
                self._token = None
        except BaseException as exc:
            if handle is not None:
                self._budget.abandon(handle)
            self._cleanup_failures.append(f"cleanup: {exc!r}")
            self._move(OwnerState.CLEANUP_INCOMPLETE)
            if not isinstance(exc, Exception):
                raise
            return
        self._retained = None
        self._move(OwnerState.DISPOSED)

    def completion(self) -> Outcome:
        reasons = list(self.failures)
        if self._state is OwnerState.DISPOSED:
            disposal = Disposal.DISPOSED
        elif self._state is OwnerState.CLEANUP_INCOMPLETE:
            disposal = Disposal.CLEANUP_INCOMPLETE
        else:
            disposal = Disposal.NOT_DISPOSED
            reasons.append(f"not disposed: {self._state.value}")
        operation_ok = self._acquired and not self._work_failures
        if not self._acquired:
            reasons.append("the acquisition did not complete")
        if self._verification is Verification.NOT_RUN:
            reasons.append("verification did not run")
        ownership = self._token is not None and self._registry.current(self._token)
        if ownership:
            reasons.append("ownership is unresolved")
        accounting = self._budget.outstanding() > 0 or self._budget.unresolved_total() > 0
        if accounting:
            reasons.append("accounting is unresolved")
        expired = self._budget.expired()
        if expired:
            reasons.append("the deadline passed")
        eligible = (
            operation_ok
            and self._verification is Verification.PASSED
            and disposal is Disposal.DISPOSED
            and not ownership
            and not accounting
            and not expired
        )
        return Outcome(
            state=self._state,
            operation_succeeded=operation_ok,
            verification=self._verification,
            disposal=disposal,
            ownership_unresolved=ownership,
            accounting_unresolved=accounting,
            deadline_expired=expired,
            eligible_for_success=eligible,
            reasons=tuple(dict.fromkeys(reasons)),
        )
