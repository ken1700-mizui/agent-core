"""D95-F / D97 / D99: isolated SYNTHETIC C6-A foundation -- budget and ownership.

This is a test-side prototype (OD-87-6 for D95/D97/D99 only). It is not a
production module, nothing under ``src/`` imports it, and it enforces
nothing real: no memory, disk, process or time limit. "Bytes", "scans",
"ticks" are counters that the synthetic fixtures report; a real component
would have to measure them. Cumulative byte accounting is NOT peak memory
or disk occupancy, and nothing here is allocator or OS enforcement. It
issues no ``VerifiedEvidence`` and no authority, and holds no real
descriptor, lock, memfd or key. Process-local object identity (the handles,
tokens and owners below) is NOT cryptographic authentication and NOT OS
isolation: it only makes the supported API unable to confuse two budgets,
two reservations or two owners. Code that bypasses the API (for example
``object.__new__`` plus ``object.__setattr__`` on private slots) is out of
scope, as is anything after process termination.

Policy (D97-C). ``AcquisitionPolicy`` validates and copies a COMPLETE
declaration: every ``Resource`` has an explicit limit and cleanup reserve
(``0 <= reserve <= limit``; a ceiling has reserve 0) and an absolute
deadline in synthetic ticks. The numbers are injected by the caller; none
is an approved production threshold.

Accounting (D99-B, D98-01). The ``Budget`` holds ONE authoritative value:
an immutable ``_Ledger`` of frozen reservation records. The balances
(``consumed`` = sum of ``actual`` over SETTLED, ``held`` = sum of ``amount``
over RESERVED/IN_PROGRESS, ``unresolved`` = sum of ``amount`` over
UNRESOLVED, per resource) are DERIVED from the records when a ledger is
built, so records and aggregates cannot disagree and no balance is ever
negative. Every mutating operation, under the budget's lock, (1) validates
its inputs and the current ledger, (2) prepares the next ledger without
touching the current one, and (3) commits it with ONE assignment in
``_commit`` (the ``# commit point``). Consequences:

- An interruption before the commit point leaves the previous ledger
  intact (nothing happened); one after it leaves the new ledger (the whole
  operation happened). There is no intermediate state, so interruption
  cannot create capacity and incurred consumption cannot disappear.
- A refusal raises before the commit: the committed state is unchanged.
- An interruption after the commit but before the caller receives the
  result is recoverable for every handle-based operation: the caller reads
  ``state_of(handle)`` and learns whether it committed; terminal
  transitions are refused when repeated, so nothing is applied twice.
- ``prepare`` issues a handle and records a PREPARED request that holds no
  capacity; ``commit_reservation`` (RESERVED) or ``consume`` (SETTLED in one
  step) commits it. A caller that must survive an interruption between the
  commit and the delivery of a handle obtains the handle first with
  ``prepare``. ``reserve`` and ``spend`` are one-call conveniences: if their
  return is interrupted, the committed record stays held (``reserve``) or
  consumed (``spend``) -- conservative, never released, and it keeps
  ``outstanding()``/``unresolved_total()`` visible.
- Lifecycle: PREPARED -> RESERVED -> IN_PROGRESS -> SETTLED | UNRESOLVED;
  PREPARED | RESERVED -> RELEASED; PREPARED -> SETTLED (``consume``).
  ``abandon(handle, known_actual=None)`` is the conservative recovery:
  PREPARED/RESERVED are released (no work began), IN_PROGRESS is settled
  with the known actual or held UNRESOLVED when it is unknown, and a closed
  record is left alone. It returns the resulting state. There is no
  reconciliation: an UNRESOLVED hold is never released here.
- WORK may use ``limit - reserve``, CLEANUP up to ``limit``; WORK is refused
  at or after the deadline (``commit_reservation``, ``reserve``, ``begin``,
  ``spend``, ``consume``); settlement is allowed after it. Cumulative
  consumption and concurrent capacity are distinct: ``consumed`` never
  decreases; ``held`` returns to the pool when settled or released.
- A Budget cannot be copied, deep-copied or pickled, and has no instance
  dictionary (``__slots__``); aliases are the same object, and one Budget
  may be shared explicitly by several owners.

Recovery is process-local. Nothing is durable: after process termination
or an uncatchable failure, the in-memory ledger and claims are gone, and
their reconstruction needs the external supervision of OD-87-11.

Ownership (D99-C/D, D98-02/03). ``OwnershipRegistry`` also commits one
immutable state per operation. A claim has an owner-bound token issued by
``prepare_claim`` BEFORE the registration commit: UNCOMMITTED -> HELD
(``commit_claim``; a conflict is refused at once with DuplicateOwnership)
-> DISPOSING (``begin_disposal``: the exclusive disposal authority) ->
RELEASED (``release``, from HELD or DISPOSING). ``status(token, owner)``
answers which of these the exact claim is in, so an owner interrupted after
the registration commit but before receiving the result still knows that
it holds the claim. An identifier with a HELD or DISPOSING claim cannot be
claimed by anyone else. Every registry operation checks the exact token
(issued by this registry, the very object issued, fields matching the
registered claim) and the exact owner object BEFORE changing anything.

Lifecycle (D99-D/F/G). States UNACQUIRED, ACQUIRING, RETAINED,
VERIFICATION_PENDING, FAILED, DISPOSING, DISPOSED, CLEANUP_INCOMPLETE. The
owner stores its claim token before committing it; a failure of the commit
is recovered by querying ``status``: a committed claim makes the owner
FAILED with cleanup responsibility, an uncommitted one owns nothing, and a
refused one (DuplicateOwnership) leaves it UNACQUIRED. Every accounted step
is authorized before its operation: the whole copy (WRITE_COPY_BYTES) is
reserved before the first read and begun immediately before assembly; each
read is reserved and begun before the source is called; the known actual
is settled after; an uncertain outcome stays an unresolved hold. Failures
of the conservative recovery itself are recorded separately and never
replace the primary exception. ``dispose`` is exclusive (one call per
owner; a concurrent or repeated call is refused at once) and, before any
side effect, takes the registry's disposal authority for the exact claim:
a stale or foreign owner is refused there, and while DISPOSING nobody can
acquire the identifier. Only a CONFIRMED reclamation (``dispose()`` returns
``True``) releases the claim. An attempted but unconfirmed reclamation, or
an interruption at any point, leaves CLEANUP_INCOMPLETE with the claim
still HELD or DISPOSING (explicit, unresolved responsibility, no blind
retry) -- except an interruption after the release committed, which is
DISPOSED with the interruption recorded. Owners cannot be copied or pickled.

``completion()`` reports separately: operation success, verification,
disposal, the claim status, the source disposal (NOT_ATTEMPTED, UNCONFIRMED,
CONFIRMED), unresolved ownership, unresolved accounting, deadline expiry
(``None`` when the clock fails with an ``Exception``; a ``BaseException``
propagates), and ``eligible_for_success`` (all good and no recorded
failure). Eligibility is NOT verification, evidence or acceptance.
"""

from __future__ import annotations

import enum
import itertools
import threading
import types
from collections.abc import Callable, Generator, Hashable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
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
    PREPARED = "prepared"  # issued; holds nothing until committed
    RESERVED = "reserved"
    IN_PROGRESS = "in_progress"
    SETTLED = "settled"
    RELEASED = "released"
    UNRESOLVED = "unresolved"


_OPEN: Final = frozenset({ReservationState.RESERVED, ReservationState.IN_PROGRESS})


class ReservationHandle(_Immutable):
    """An opaque handle issued by one Budget for one reservation. It carries
    no balance: the Budget's ledger is the only source of truth."""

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


@dataclass(frozen=True)
class _Record:  # internal and immutable. Accounting reads only these fields,
    handle: ReservationHandle  # never the caller-held handle's.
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


class _Ledger(_Immutable):
    """The single authoritative accounting value. The balances are derived
    from the records here and nowhere else."""

    __slots__ = ("balances", "records")
    records: Mapping[int, _Record]
    balances: Mapping[Resource, ResourceBalance]

    def __init__(self, records: dict[int, _Record]) -> None:
        consumed = dict.fromkeys(Resource, 0)
        held = dict.fromkeys(Resource, 0)
        unresolved = dict.fromkeys(Resource, 0)
        for record in records.values():
            if not 0 <= record.actual <= record.amount:
                raise AssertionError(f"record #{record.handle.serial} is inconsistent")
            if record.state is ReservationState.SETTLED:
                consumed[record.resource] += record.actual
            elif record.state in _OPEN:
                held[record.resource] += record.amount
            elif record.state is ReservationState.UNRESOLVED:
                unresolved[record.resource] += record.amount
        object.__setattr__(self, "records", types.MappingProxyType(records))
        object.__setattr__(
            self,
            "balances",
            types.MappingProxyType(
                {r: ResourceBalance(consumed[r], held[r], unresolved[r]) for r in Resource}
            ),
        )

    def used(self, resource: Resource) -> int:
        balance = self.balances[resource]
        return balance.consumed + balance.held + balance.unresolved

    def with_record(self, record: _Record) -> _Ledger:
        records = dict(self.records)
        records[record.handle.serial] = record
        return _Ledger(records)


class Budget:
    __slots__ = ("_clock", "_identity", "_ledger", "_lock", "_policy", "_serials")
    _clock: Clock
    _identity: object
    _ledger: _Ledger
    _lock: threading.Lock
    _policy: AcquisitionPolicy
    _serials: Iterator[int]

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
        self._ledger = _Ledger({})

    def __copy__(self) -> NoReturn:
        raise TypeError("a Budget cannot be copied: share the object instead")

    def __deepcopy__(self, _memo: object) -> NoReturn:
        raise TypeError("a Budget cannot be copied: share the object instead")

    def __reduce_ex__(self, _protocol: object) -> NoReturn:
        raise TypeError("a Budget cannot be pickled")

    @property
    def policy(self) -> AcquisitionPolicy:
        return self._policy

    # ---------------------------------------------------------------- commit

    def _commit(self, nxt: _Ledger) -> None:
        """The only place the accounting changes. Called with the lock held,
        after every validation, with a fully prepared next ledger."""
        self._ledger = nxt  # commit point
        return  # after commit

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

    def _admit(self, resource: Resource, purpose: Purpose, amount: int) -> None:
        """Refuse new work after the deadline and anything over the bound."""
        if purpose is Purpose.WORK and self._expired_now():
            raise DeadlineExpired("the deadline has passed: no new work")
        bound = self._bound(resource, purpose)
        used = self._ledger.used(resource)
        if used + amount > bound:
            raise BudgetExceeded(
                f"{resource.value}: {amount} requested, {max(bound - used, 0)} available"
            )

    def _record(self, handle: object, *allowed: ReservationState) -> _Record:
        if type(handle) is not ReservationHandle:
            raise ForeignReservation("not a reservation handle")
        if handle._issuer is not self._identity:
            raise ForeignReservation("the reservation was issued by another budget")
        record = self._ledger.records.get(handle._serial)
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

    def _request(
        self, resource: object, amount: object, purpose: object
    ) -> tuple[Resource, int, Purpose]:
        kind, why = self._kinds(resource, purpose)
        if kind in CEILING:
            raise InvalidAmount(f"{kind.value} is a ceiling: use check_ceiling")
        return kind, _count(amount, "amount", minimum=1), why

    def _new(
        self, resource: Resource, purpose: Purpose, amount: int, state: ReservationState
    ) -> _Record:
        handle = ReservationHandle(_ISSUER, self._identity, next(self._serials), resource, purpose)
        actual = amount if state is ReservationState.SETTLED else 0
        return _Record(handle, resource, purpose, amount, state, actual)

    # ------------------------------------------------------------ operations

    def prepare(
        self, resource: Resource, amount: object, purpose: Purpose = Purpose.WORK
    ) -> ReservationHandle:
        """Issue a handle for a request that holds nothing yet. Commit it with
        ``commit_reservation`` or ``consume``; close it with ``abandon``."""
        kind, value, why = self._request(resource, amount, purpose)
        with self._lock:
            record = self._new(kind, why, value, ReservationState.PREPARED)
            self._commit(self._ledger.with_record(record))
            return record.handle

    def commit_reservation(self, handle: ReservationHandle) -> None:
        with self._lock:
            record = self._record(handle, ReservationState.PREPARED)
            self._admit(record.resource, record.purpose, record.amount)
            nxt = self._ledger.with_record(replace(record, state=ReservationState.RESERVED))
            self._commit(nxt)

    def reserve(
        self, resource: Resource, amount: object, purpose: Purpose = Purpose.WORK
    ) -> ReservationHandle:
        """``prepare`` + ``commit_reservation`` as ONE commit. A refusal leaves
        no record; an interrupted return leaves the reservation held."""
        kind, value, why = self._request(resource, amount, purpose)
        with self._lock:
            self._admit(kind, why, value)
            record = self._new(kind, why, value, ReservationState.RESERVED)
            self._commit(self._ledger.with_record(record))
            return record.handle

    def begin(self, handle: ReservationHandle) -> None:
        with self._lock:
            record = self._record(handle, ReservationState.RESERVED)
            if record.purpose is Purpose.WORK and self._expired_now():
                raise DeadlineExpired("the deadline has passed: no new work")
            nxt = self._ledger.with_record(replace(record, state=ReservationState.IN_PROGRESS))
            self._commit(nxt)

    def _settled(self, record: _Record, actual: object) -> _Record:
        value = _count(actual, "actual", minimum=0)
        if value > record.amount:
            raise BudgetExceeded(
                f"{record.resource.value}: {value} settled, {record.amount} reserved"
            )
        return replace(record, state=ReservationState.SETTLED, actual=value)

    def settle(self, handle: ReservationHandle, actual: object) -> None:
        value = _count(actual, "actual", minimum=0)
        with self._lock:
            record = self._record(handle, ReservationState.IN_PROGRESS)
            nxt = self._ledger.with_record(self._settled(record, value))
            self._commit(nxt)

    def hold_unresolved(self, handle: ReservationHandle) -> None:
        with self._lock:
            record = self._record(handle, ReservationState.IN_PROGRESS)
            nxt = self._ledger.with_record(replace(record, state=ReservationState.UNRESOLVED))
            self._commit(nxt)

    def release(self, handle: ReservationHandle) -> None:
        with self._lock:
            record = self._record(handle, ReservationState.PREPARED, ReservationState.RESERVED)
            nxt = self._ledger.with_record(replace(record, state=ReservationState.RELEASED))
            self._commit(nxt)

    def abandon(
        self, handle: ReservationHandle, known_actual: int | None = None
    ) -> ReservationState:
        """Conservative recovery: release what never began, settle a begun
        one with its known actual or hold it unresolved, leave a closed one
        alone. Returns the resulting state; idempotent."""
        with self._lock:
            record = self._record(handle, *ReservationState)
            if record.state in (ReservationState.PREPARED, ReservationState.RESERVED):
                closed = replace(record, state=ReservationState.RELEASED)
            elif record.state is ReservationState.IN_PROGRESS:
                if known_actual is None:
                    closed = replace(record, state=ReservationState.UNRESOLVED)
                else:
                    closed = self._settled(record, known_actual)
            else:
                return record.state
            self._commit(self._ledger.with_record(closed))
            return closed.state

    def consume(self, handle: ReservationHandle) -> None:
        """PREPARED -> SETTLED for the full amount in ONE commit: the
        recoverable form of ``spend``."""
        with self._lock:
            record = self._record(handle, ReservationState.PREPARED)
            self._admit(record.resource, record.purpose, record.amount)
            nxt = self._ledger.with_record(
                replace(record, state=ReservationState.SETTLED, actual=record.amount)
            )
            self._commit(nxt)

    def spend(
        self, resource: Resource, amount: object, purpose: Purpose = Purpose.WORK
    ) -> ReservationHandle:
        """Account the full amount as consumed in ONE commit. A refusal leaves
        no record; an interrupted return leaves the consumption recorded."""
        kind, value, why = self._request(resource, amount, purpose)
        with self._lock:
            self._admit(kind, why, value)
            record = self._new(kind, why, value, ReservationState.SETTLED)
            self._commit(self._ledger.with_record(record))
            return record.handle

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
            return max(bound - self._ledger.used(resource), 0)

    def consumed(self, resource: Resource) -> int:
        return self._ledger.balances[resource].consumed

    def held(self, resource: Resource) -> int:
        return self._ledger.balances[resource].held

    def unresolved(self, resource: Resource) -> int:
        return self._ledger.balances[resource].unresolved

    def outstanding(self) -> int:
        """Committed reservations not yet closed (RESERVED or IN_PROGRESS)."""
        return sum(1 for r in self._ledger.records.values() if r.state in _OPEN)

    def unresolved_total(self) -> int:
        return sum(b.unresolved for b in self._ledger.balances.values())

    def state_of(self, handle: ReservationHandle) -> ReservationState:
        with self._lock:
            return self._record(handle, *ReservationState).state

    def expired(self) -> bool:
        with self._lock:
            return self._expired_now()

    def snapshot(self) -> BudgetState:
        ledger = self._ledger  # one consistent committed value
        balances = tuple((r, ledger.balances[r]) for r in Resource)
        reservations = tuple(
            (s, rec.resource, rec.purpose, rec.amount, rec.state, rec.actual)
            for s, rec in sorted(ledger.records.items())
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


class ClaimStatus(enum.Enum):
    UNCOMMITTED = "uncommitted"  # prepared; registers nothing
    HELD = "held"
    DISPOSING = "disposing"  # the owner holds the exclusive disposal authority
    RELEASED = "released"


_ACTIVE: Final = frozenset({ClaimStatus.HELD, ClaimStatus.DISPOSING})


@dataclass(frozen=True)
class _Claim:
    token: OwnershipToken
    resource_id: str
    owner: object
    status: ClaimStatus


class _Claims(_Immutable):
    """The registry's single authoritative value; ``active`` is derived."""

    __slots__ = ("active", "claims")
    claims: Mapping[int, _Claim]
    active: Mapping[str, int]

    def __init__(self, claims: dict[int, _Claim]) -> None:
        active: dict[str, int] = {}
        for serial, claim in claims.items():
            if claim.status in _ACTIVE:
                if claim.resource_id in active:
                    raise AssertionError(f"{claim.resource_id} would have two owners")
                active[claim.resource_id] = serial
        object.__setattr__(self, "claims", types.MappingProxyType(claims))
        object.__setattr__(self, "active", types.MappingProxyType(active))

    def with_claim(self, claim: _Claim) -> _Claims:
        claims = dict(self.claims)
        claims[claim.token._serial] = claim
        return _Claims(claims)


class OwnershipRegistry:
    """One owner per resource identifier; a conflicting claim is refused at
    once (no waiting)."""

    __slots__ = ("_identity", "_lock", "_serials", "_state")
    _identity: object
    _lock: threading.Lock
    _serials: Iterator[int]
    _state: _Claims

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._identity = object()
        self._serials = itertools.count(1)
        self._state = _Claims({})

    def __copy__(self) -> NoReturn:
        raise TypeError("a registry cannot be copied")

    def __deepcopy__(self, _memo: object) -> NoReturn:
        raise TypeError("a registry cannot be copied")

    def __reduce_ex__(self, _protocol: object) -> NoReturn:
        raise TypeError("a registry cannot be pickled")

    def _commit(self, nxt: _Claims) -> None:
        self._state = nxt  # commit point
        return  # after commit

    def _claim(self, token: object, owner: object) -> _Claim:
        """The exact registered claim of ``token`` for ``owner``, or a refusal."""
        if type(token) is not OwnershipToken:
            raise ForeignOwnership("not an ownership token")
        if token._registry is not self._identity:
            raise ForeignOwnership("the token belongs to another registry")
        claim = self._state.claims.get(token._serial)
        if (
            claim is None
            or claim.token is not token
            or claim.resource_id != token._resource_id
            or claim.owner is not token._owner
        ):
            raise ForeignOwnership("the token is stale or already released")
        if claim.owner is not owner:
            raise ForeignOwnership("the token belongs to another owner")
        return claim

    def prepare_claim(self, resource_id: object, owner: object) -> OwnershipToken:
        """Issue the owner-bound token of a claim that registers nothing yet."""
        rid = _resource_id(resource_id)
        if owner is None:
            raise InvalidSource("an owner is required")
        with self._lock:
            token = OwnershipToken(_ISSUER, self._identity, rid, owner, next(self._serials))
            self._commit(self._state.with_claim(_Claim(token, rid, owner, ClaimStatus.UNCOMMITTED)))
            return token

    def commit_claim(self, token: OwnershipToken, owner: object) -> None:
        with self._lock:
            claim = self._claim(token, owner)
            if claim.status is not ClaimStatus.UNCOMMITTED:
                raise InvalidTransition(f"the claim is already {claim.status.value}")
            if claim.resource_id in self._state.active:
                raise DuplicateOwnership(f"{claim.resource_id} already has an owner")
            self._commit(self._state.with_claim(replace(claim, status=ClaimStatus.HELD)))

    def claim(self, resource_id: object, owner: object) -> OwnershipToken:
        """``prepare_claim`` + ``commit_claim`` (a refused claim stays inert)."""
        token = self.prepare_claim(resource_id, owner)
        self.commit_claim(token, owner)
        return token

    def begin_disposal(self, token: OwnershipToken, owner: object) -> None:
        """HELD -> DISPOSING: the exclusive authority to run the side effect."""
        with self._lock:
            claim = self._claim(token, owner)
            if claim.status is ClaimStatus.RELEASED:
                raise ForeignOwnership("the token is stale or already released")
            if claim.status is not ClaimStatus.HELD:
                raise InvalidTransition(f"disposal from {claim.status.value}")
            self._commit(self._state.with_claim(replace(claim, status=ClaimStatus.DISPOSING)))

    def release(self, token: object, owner: object) -> None:
        with self._lock:
            claim = self._claim(token, owner)
            if claim.status is ClaimStatus.RELEASED:
                raise ForeignOwnership("the token is stale or already released")
            if claim.status is ClaimStatus.UNCOMMITTED:
                raise InvalidTransition("the claim was never committed")
            self._commit(self._state.with_claim(replace(claim, status=ClaimStatus.RELEASED)))

    def status(self, token: OwnershipToken, owner: object) -> ClaimStatus:
        with self._lock:
            return self._claim(token, owner).status

    def holds(self, resource_id: str) -> bool:
        return resource_id in self._state.active

    def current(self, token: OwnershipToken) -> bool:
        claim = self._state.claims.get(token._serial)
        return claim is not None and claim.token is token and claim.status in _ACTIVE

    def held(self) -> tuple[str, ...]:
        return tuple(sorted(self._state.active))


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


class SourceDisposal(enum.Enum):
    NOT_ATTEMPTED = "not_attempted"
    UNCONFIRMED = "unconfirmed"  # attempted; reclamation not confirmed
    CONFIRMED = "confirmed"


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
    claim: ClaimStatus | None  # None: no claim token was ever obtained
    source_disposal: SourceDisposal
    ownership_unresolved: bool
    acquisition_unresolved: bool  # an acquisition attempt needs recovery (D108, D106A-02)
    accounting_unresolved: bool
    deadline_expired: bool | None  # None: the clock could not be read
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
    OwnerState.CLEANUP_INCOMPLETE: frozenset({OwnerState.DISPOSING}),  # D101: recovery
}


def _no_tick() -> None:
    return None


def _join(parts: Sequence[bytes]) -> object:
    return b"".join(parts)


# the disposal has taken over an unfinished acquisition (D108, D106A-02)
_RECOVERING = frozenset({OwnerState.DISPOSING, OwnerState.DISPOSED, OwnerState.CLEANUP_INCOMPLETE})


@dataclass(frozen=True)
class _Life:
    """The owner's lifecycle record (D101). It is replaced as a whole at ONE
    commit point, so a transition that changes several facts (the state, the
    retained copy, the acquisition result) is never half applied."""

    state: OwnerState = OwnerState.UNACQUIRED
    attempted: bool = False  # an acquisition started; one attempt per owner
    acquired: bool = False  # RETAINED was committed
    identity: SourceIdentity | None = None
    claim: OwnershipToken | None = None  # kept BEFORE the registration commit
    retained: bytes | None = None
    verification: Verification = Verification.NOT_RUN
    source_disposal: SourceDisposal = SourceDisposal.NOT_ATTEMPTED
    rescans: frozenset[Hashable] = frozenset()  # completed rescan requests (D108, P107-02)
    # reservations whose closing step was interrupted, with the actual known
    # when it ran; ``dispose`` closes them from this record (D110, C6F-N1)
    unclosed: tuple[tuple[ReservationHandle, int | None], ...] = ()

    @property
    def acquisition_unresolved(self) -> bool:
        """An acquisition attempt whose effects may be partial needs recovery
        (D108, D106A-02). Derived from this one record, so the assignment that
        records the attempt sets it, and the assignment that records the
        completion (RETAINED), a refused claim (attempt withdrawn) or the
        disposal that recovers the attempt clears it: never a separate step."""
        return self.attempted and not self.acquired and self.state not in _RECOVERING


def _running(invocation: Generator[None, None, None]) -> bool:
    """The interpreter's own record: a claimed invocation is running until
    the interpreter closes it (return or any exception)."""
    if not isinstance(invocation, types.GeneratorType):
        return True  # never expected: fail closed (the gate stays held)
    return invocation.gi_frame is not None  # None once closed


class _Gate:
    """The owner's exclusive gate (D103, D102-01).

    The gate is held by an *invocation*: a generator that runs exactly one
    owner operation and then finishes. Holding is defined by the
    interpreter's own record of that generator, never by a flag the owner
    must clear: the gate is held while the generator has a frame (it is
    running) and free once the interpreter has finished it, which happens
    however the invocation ends (return or any exception). There is
    therefore no release step that an interruption could skip.

    Claiming is lock free. Slot ``epoch`` is claimed with one atomic
    ``dict.setdefault`` (one C call under the GIL), so of any racers exactly
    one wins each slot. A slot is passed only when its holder has finished,
    and a finished generator never runs again, so the claimed slots form a
    contiguous run in which only the last can be active: at most one
    invocation holds the gate. ``_tip`` is only a hint (a stale value just
    makes the walk longer). Finished holders stay in ``_slots`` (one small
    object per call of this short-lived synthetic owner).

    Not claimed: protection against a second interruption, interpreter
    compromise, a generator resumed by foreign code, or process
    termination.
    """

    __slots__ = ("_slots", "_tip")

    def __init__(self) -> None:
        self._slots: dict[int, Generator[None, None, None]] = {}
        self._tip = 0

    def enter(self, invocation: Generator[None, None, None]) -> None:
        """Claim the gate for ``invocation``, which must be running."""
        epoch = self._tip
        while True:
            holder = self._slots.setdefault(epoch, invocation)  # the claim
            if holder is invocation:
                self._tip = epoch
                return
            if _running(holder):  # an active call
                raise InvalidTransition("the owner is busy: another operation is in progress")
            epoch += 1  # that call has ended: it holds nothing

    def active(self) -> bool:
        epoch = self._tip
        while epoch + 1 in self._slots:
            epoch += 1
        holder = self._slots.get(epoch)
        return holder is not None and _running(holder)


class SyntheticOwner:
    """One synthetic acquisition, verification and disposal.

    D101: the lifecycle is one immutable record (``_Life``) replaced at one
    commit point. D103: every public operation runs as one invocation that
    holds the exclusive gate (``_Gate``) exactly while it is running, so a
    call that is still running is distinguished from one that has ended
    (however it ended), and ``dispose``
    recovers an interrupted acquisition or disposal from the recorded facts
    and the exact claim's registry status: it never repeats a completed or
    possibly completed side effect. Process-local only; nothing survives
    process termination.
    """

    def __init__(
        self,
        source: SyntheticSource,
        budget: Budget,
        registry: OwnershipRegistry,
        chunk: object,
        on_tick: Callable[[], None] = _no_tick,
        assembler: Callable[[Sequence[bytes]], object] = _join,
    ) -> None:
        if type(budget) is not Budget or type(registry) is not OwnershipRegistry:
            raise TypeError("a Budget and an OwnershipRegistry are required")
        self._chunk = _count(chunk, "chunk", minimum=1)
        self._source = source
        self._budget = budget
        self._registry = registry
        self._on_tick = on_tick
        self._assembler = assembler
        self._life = _Life()
        self._gate = _Gate()  # held by the running invocation only (D103)
        self._work_failures: list[str] = []
        self._verification_failures: list[str] = []
        self._cleanup_failures: list[str] = []
        self._recovery_failures: list[str] = []

    def __copy__(self) -> NoReturn:
        raise TypeError("an owner cannot be copied: its cleanup authority is exclusive")

    def __deepcopy__(self, _memo: object) -> NoReturn:
        raise TypeError("an owner cannot be copied: its cleanup authority is exclusive")

    def __reduce_ex__(self, _protocol: object) -> NoReturn:
        raise TypeError("an owner cannot be pickled")

    # ---------------------------------------------------------------- reads

    @property
    def state(self) -> OwnerState:
        return self._life.state

    @property
    def source(self) -> Any:
        return self._source

    @property
    def budget(self) -> Budget:
        return self._budget

    @property
    def identity(self) -> SourceIdentity | None:
        return self._life.identity

    @property
    def retained(self) -> bytes | None:
        return self._life.retained

    @property
    def verification(self) -> Verification:
        return self._life.verification

    @property
    def failures(self) -> tuple[str, ...]:
        return (
            *self._work_failures,
            *self._verification_failures,
            *self._cleanup_failures,
            *self._recovery_failures,
        )

    # ---------------------------------------------------------- transitions

    def _commit(self, **changes: Any) -> None:
        """Replace the lifecycle record. Everything before the assignment
        changes nothing; the assignment applies every change at once."""
        nxt = replace(self._life, **changes)
        self._life = nxt  # owner commit point
        return  # after owner commit

    def _transition(self, target: OwnerState, **changes: Any) -> None:
        state = self._life.state
        if target not in _ALLOWED[state]:
            raise InvalidTransition(f"{state.value} -> {target.value}")
        self._commit(state=target, **changes)

    def _exclusive(self, operation: Callable[[], None]) -> None:
        """Run one owner operation at a time (D103). The operation runs
        inside one invocation generator that claims the gate itself, while
        it is running; nothing releases it. An interruption before the
        generator starts leaves nothing claimed; any interruption after it
        started finishes the generator, which frees the gate. A
        StopIteration raised by the operation is carried out of the
        finished generator and re-raised unchanged (D105): inside the
        generator PEP 479 would replace it with a RuntimeError.

        The carried instance is thrown into the finished invocation, which
        has no frame left to run, so the interpreter restores it as it is
        and it propagates from here (D107, P106-01). An explicit ``raise``
        would chain it implicitly: it would replace its ``__context__``
        with the exception the caller is handling (and could cut that
        exception's own chain), so the caller would not receive the chain
        the operation raised (frozen D101 delivered it untouched)."""
        cell: list[Generator[None, None, None]] = []
        stopped: list[StopIteration] = []
        invocation = self._invocation(cell, operation, stopped)
        cell.append(invocation)
        for _ in invocation:  # runs to completion: the invocation never yields
            raise AssertionError("an owner invocation yielded")
        if stopped:
            # the operation's own instance, chain untouched; no frame keeps it (no cycle)
            invocation.throw(stopped.pop())
            raise AssertionError("a finished owner invocation resumed")

    def _invocation(
        self,
        cell: list[Generator[None, None, None]],
        operation: Callable[[], None],
        stopped: list[StopIteration],
    ) -> Generator[None, None, None]:
        self._gate.enter(cell[0])  # cell[0] is this running generator
        try:
            operation()
        except StopIteration as stop:  # only the operation's own; nothing else is caught
            stopped.append(stop)
        yield from ()  # a generator: the interpreter ends the invocation

    def _gate_active(self) -> bool:
        """True while an owner invocation is running (observation only)."""
        return self._gate.active()

    def _fail_work(self, reason: str) -> None:
        self._work_failures.append(reason)
        self._transition(OwnerState.FAILED)

    def _fail_verification(self, reason: str) -> None:
        self._verification_failures.append(reason)
        self._transition(OwnerState.FAILED, verification=Verification.FAILED)

    def _keep_unclosed(
        self,
        handle: ReservationHandle,
        actual: int | None,
        primary: BaseException,
        secondary: BaseException,
    ) -> None:
        """A failure handler's closing step was interrupted (D110, C6F-N1):
        keep the reservation and the actual known when the step ran in the
        lifecycle record (ONE assignment), so ``dispose`` closes it from the
        record. The close is idempotent: a reservation the interrupted step
        did close is left as it is. Then record the interruption with the
        natural failure the handler was handling. The caller re-raises the
        interruption itself (D111, H01): it is never swallowed, and the
        natural failure stays reachable from its ``__context__``."""
        self._commit(unclosed=(*self._life.unclosed, (handle, actual)))
        self._recovery_failures.append(
            f"accounting recovery: {secondary!r} while handling {primary!r}"
        )

    def _interrupted_record(self, primary: BaseException, secondary: BaseException) -> None:
        """A failure record was interrupted while it was written (D110,
        C6F-N1): record the natural failure it was handling with the
        interruption, so the natural failure is never lost. The caller
        re-raises the interruption."""
        self._recovery_failures.append(f"while recording {primary!r}: {secondary!r}")

    def _verification_failed(self) -> None:
        """A verification failure record was interrupted (D111-N1): the
        failure is recorded with the interruption; commit FAILED (unless the
        interrupted step already did), so a retry is refused and consumes
        nothing, as after an uninterrupted failure. The caller re-raises."""
        if self._life.state is not OwnerState.FAILED:
            self._transition(OwnerState.FAILED, verification=Verification.FAILED)

    def _close_unclosed(self) -> None:
        """Close every kept reservation from the record, with its recorded
        actual: settled when known (0 when the record proves nothing was
        consumed), released if it never began, held UNRESOLVED only when
        the outcome is unknown. Accounting only: no side effect is repeated.
        The record is cleared with ONE assignment after all of them closed;
        an interrupted close keeps them all for the next ``dispose``."""
        budget = self._budget
        try:
            for handle, actual in self._life.unclosed:
                budget.abandon(handle, actual)  # idempotent
            self._commit(unclosed=())
        except BaseException as exc:
            self._cleanup_failures.append(f"accounting closure: {exc!r}")
            raise

    def _claim_status(self, what: str, primary: BaseException) -> ClaimStatus | None:
        """The exact claim's status, queried by the handler of ``primary``;
        None if unknown. A failed query is recorded. The registry's own
        refusal (a ``FoundationError``, e.g. a forged owner) is its answer:
        unknown. Any other failure of the query (an interruption) propagates
        when the handled failure is an ordinary one (D111, H01: never
        swallowed; the caller commits its fail-closed state first, in a
        ``finally``). When the handled failure is itself an interruption,
        that one is kept and the query reports unknown (an interruption is
        never replaced by another exception)."""
        claim = self._life.claim
        if claim is None:
            return None
        try:
            return self._registry.status(claim, self)
        except BaseException as secondary:
            self._recovery_failures.append(f"{what}: {secondary!r}")
            if isinstance(primary, Exception) and not isinstance(secondary, FoundationError):
                raise
            return None

    # ----------------------------------------------------------- acquisition

    def acquire(self) -> None:
        """UNACQUIRED -> ACQUIRING -> RETAINED, or FAILED. One attempt per
        owner: a repeated call is refused before it touches ownership, and
        an interrupted attempt is recovered by ``dispose``. A refused claim
        registers nothing, owns nothing and may be retried."""
        self._exclusive(self._acquire)

    def _acquire(self) -> None:
        life = self._life
        if life.state is not OwnerState.UNACQUIRED:
            raise InvalidTransition(f"acquire from {life.state.value}")
        if life.attempted:
            raise InvalidTransition("an acquisition was already attempted: dispose to recover")
        self._commit(attempted=True)
        try:
            identity = capture_source(self._source)
        except BaseException as exc:
            try:
                self._fail_work(f"invalid source: {exc!r}")
            except BaseException as interruption:
                self._interrupted_record(exc, interruption)
                raise
            raise
        try:
            claim = self._registry.prepare_claim(identity.resource_id, self)
        except BaseException as exc:
            try:
                self._fail_work(f"claim preparation: {exc!r}")
            except BaseException as interruption:
                self._interrupted_record(exc, interruption)
                raise
            raise
        self._commit(claim=claim)  # owner-bound, recorded before the commit
        try:
            self._registry.commit_claim(claim, self)
        except DuplicateOwnership:
            self._commit(attempted=False, claim=None)  # refused: nothing registered
            raise
        except BaseException as exc:
            try:
                self._work_failures.append(f"during claim: {exc!r}")
            except BaseException as interruption:
                self._interrupted_record(exc, interruption)
                raise
            status: ClaimStatus | None = None
            try:
                status = self._claim_status("claim recovery", exc)
            finally:  # unknown keeps the claim as ours (fail closed); a query failure propagates
                mine = None if status is ClaimStatus.UNCOMMITTED else identity
                self._transition(OwnerState.FAILED, identity=mine)
            raise
        self._transition(OwnerState.ACQUIRING, identity=identity)
        try:
            data = self._acquire_claimed(identity)
            self._transition(OwnerState.RETAINED, acquired=True, retained=data)
        except BaseException as exc:
            try:
                self._work_failures.append(f"during acquisition: {exc!r}")
            except BaseException as interruption:
                self._interrupted_record(exc, interruption)
                raise
            if self._life.state is OwnerState.ACQUIRING:
                self._transition(OwnerState.FAILED)
            raise

    def _spend(self, resource: Resource, amount: int, purpose: Purpose = Purpose.WORK) -> None:
        """A pure counter, consumed in one commit with a handle kept first."""
        budget = self._budget
        handle = budget.prepare(resource, amount, purpose)
        try:
            budget.consume(handle)
        except BaseException as primary:
            try:
                budget.abandon(handle)
            except BaseException as secondary:
                self._keep_unclosed(handle, None, primary, secondary)
                if isinstance(primary, Exception):
                    raise  # the interruption itself (D111, H01); dispose closes the kept one
            raise

    def _accounted(
        self, resource: Resource, op: Callable[[int, int], bytes], offset: int, amount: int
    ) -> bytes:
        """Reserve and begin BEFORE the operation, settle its known actual
        after it; an operation whose outcome is unknown stays unresolved."""
        budget = self._budget
        handle = budget.prepare(resource, amount)
        known: int | None = None
        try:
            budget.commit_reservation(handle)
            budget.begin(handle)
            result = op(offset, amount)
            known = amount
            budget.settle(handle, amount)
        except BaseException as primary:
            try:
                budget.abandon(handle, known)
            except BaseException as secondary:
                self._keep_unclosed(handle, known, primary, secondary)
                if isinstance(primary, Exception):
                    raise  # the interruption itself (D111, H01); dispose closes the kept one
            raise
        return result

    def _read(self, offset: int, length: int) -> bytes:
        self._on_tick()
        part = self._source.read_chunk(offset, length)
        if type(part) is not bytes or len(part) != length:
            raise InvalidSource(
                f"read_chunk returned {type(part).__name__}, expected {length} bytes"
            )
        return part

    def _acquire_claimed(self, identity: SourceIdentity) -> bytes:
        budget = self._budget
        self._spend(Resource.INPUT_BYTES, identity.size)
        self._spend(Resource.INVENTORY_ENTRIES, len(identity.entries))
        for depth in identity.entries:
            budget.check_ceiling(Resource.TRAVERSAL_DEPTH, depth)
        self._spend(Resource.SCANS, 1)
        copy = budget.prepare(Resource.WRITE_COPY_BYTES, identity.size)
        copied: int | None = None
        try:
            budget.commit_reservation(copy)  # the whole copy, before any read
            parts: list[bytes] = []
            offset = 0
            while offset < identity.size:
                length = min(self._chunk, identity.size - offset)
                parts.append(self._accounted(Resource.READ_BYTES, self._read, offset, length))
                offset += length
            budget.begin(copy)  # immediately before the assembly allocates
            data = self._assembler(tuple(parts))
            if type(data) is not bytes or len(data) != identity.size:
                raise InvalidSource("the assembled copy has the wrong size")
            copied = len(data)
            budget.settle(copy, copied)
        except BaseException as primary:
            try:
                budget.abandon(copy, copied)
            except BaseException as secondary:
                self._keep_unclosed(copy, copied, primary, secondary)
                if isinstance(primary, Exception):
                    raise  # the interruption itself (D111, H01); dispose closes the kept one
            raise
        return data

    # ---------------------------------------------------------- verification

    def can_rescan(self) -> bool:
        """Optional preflight inquiry: would a rescan fit? Changes nothing."""
        life = self._life
        if life.state not in (OwnerState.RETAINED, OwnerState.VERIFICATION_PENDING):
            return False
        assert life.retained is not None
        return self._budget.remaining(Resource.SCANS) >= 1 and self._budget.remaining(
            Resource.READ_BYTES
        ) >= len(life.retained)

    def rescan(self, request: Hashable) -> None:
        """A MANDATORY verification rescan of the retained copy. Its failure
        is a verification failure (FAILED), never forgotten.

        ``request`` is the caller's key for this rescan (D108, P107-02). The
        completed key is committed with ONE assignment after both
        consumptions, inside the same try, so a recorded key means both
        consumptions settled. A retry with the same key (after an
        interruption the caller could not attribute) is answered from the
        record and consumes nothing; a different key is a new rescan."""
        self._exclusive(lambda: self._rescan(request))

    def _rescan(self, request: Hashable) -> None:
        if request is None:
            raise TypeError("a rescan needs the caller's request key")
        life = self._life
        if life.state not in (OwnerState.RETAINED, OwnerState.VERIFICATION_PENDING):
            raise InvalidTransition(f"rescan from {life.state.value}")
        assert life.retained is not None
        if request in life.rescans:  # unhashable: TypeError here, before any change
            return  # this request's rescan is accounted: answered from the record
        try:
            self._spend(Resource.SCANS, 1)
            self._spend(Resource.READ_BYTES, len(life.retained))
            self._commit(rescans=life.rescans | {request})  # completed: one commit
        except BaseException as exc:
            try:
                self._fail_verification(f"mandatory rescan: {exc!r}")
            except BaseException as interruption:
                self._interrupted_record(exc, interruption)
                self._verification_failed()
                raise
            raise

    def submit_for_verification(self, sqlite_units: object, temp_bytes: object) -> None:
        """RETAINED -> VERIFICATION_PENDING after accounting the verification
        allowances (mandatory). No verification happens here."""
        self._exclusive(lambda: self._submit(sqlite_units, temp_bytes))

    def _submit(self, sqlite_units: object, temp_bytes: object) -> None:
        """The allowances are consumed at most once (D107, C4-N1): the
        pending transition is inside the failure handler, so an interruption
        after a consumption can never leave RETAINED without a record (a
        retry would consume again). Whatever was consumed, an interrupted
        submission is a recorded verification failure (FAILED, even when the
        pending record was already committed: the caller never learnt it
        succeeded); the retry is refused and ``dispose`` recovers."""
        if self._life.state is not OwnerState.RETAINED:
            raise InvalidTransition(f"submit from {self._life.state.value}")
        try:
            units = _count(sqlite_units, "sqlite_units", minimum=1)
            temp = _count(temp_bytes, "temp_bytes", minimum=1)
            self._spend(Resource.SQLITE_UNITS, units)
            self._spend(Resource.TEMP_STORAGE_BYTES, temp)
            self._transition(OwnerState.VERIFICATION_PENDING)
        except BaseException as exc:
            try:
                self._fail_verification(f"verification allowance: {exc!r}")
            except BaseException as interruption:
                self._interrupted_record(exc, interruption)
                self._verification_failed()
                raise
            raise

    def pass_verification(self) -> None:
        """Synthetic stand-in for a verifier's positive result (tests only)."""
        self._exclusive(self._pass)

    def _pass(self) -> None:
        life = self._life
        if life.state is not OwnerState.VERIFICATION_PENDING:
            raise InvalidTransition(f"pass_verification from {life.state.value}")
        if life.verification is not Verification.NOT_RUN:
            raise InvalidTransition(f"verification is already {life.verification.value}")
        self._commit(verification=Verification.PASSED)

    def fail_verification(self, reason: str) -> None:
        self._exclusive(lambda: self._fail(reason))

    def _fail(self, reason: str) -> None:
        if self._life.state is not OwnerState.VERIFICATION_PENDING:
            raise InvalidTransition(f"fail_verification from {self._life.state.value}")
        self._fail_verification(f"verification: {reason}")

    # -------------------------------------------------------------- disposal

    def dispose(self) -> None:
        """-> DISPOSING -> DISPOSED or CLEANUP_INCOMPLETE, and the recovery
        of any interrupted earlier call. What runs is decided from the
        recorded facts and the exact claim's status, never from a guess:

        - claim HELD: take the registry's exclusive disposal authority, then
          dispose the source and release the claim;
        - claim DISPOSING, source disposal NOT_ATTEMPTED: the authority is
          ours and the side effect never started (the attempt is recorded
          BEFORE the source is called): dispose the source now;
        - claim DISPOSING, source disposal CONFIRMED: release only;
        - claim DISPOSING, source disposal UNCONFIRMED: never repeated;
        - claim RELEASED with a confirmed disposal: report DISPOSED;
        - no claim, or an UNCOMMITTED one: nothing to reclaim.

        A disposal that reached DISPOSED, or one whose source disposal was
        attempted and is unconfirmed, is refused before any change. An
        interruption is recorded first, then propagates; an ordinary failure
        is recorded and leaves CLEANUP_INCOMPLETE (recoverable unless the
        source disposal is unconfirmed)."""
        self._exclusive(self._dispose)

    def _dispose(self) -> None:
        if self._life.unclosed:  # kept by an interrupted failure handler (D110, C6F-N1)
            self._close_unclosed()
        life = self._life
        if life.state is OwnerState.DISPOSED:
            raise InvalidTransition("disposal already completed")
        if (
            life.state is OwnerState.CLEANUP_INCOMPLETE
            and life.source_disposal is SourceDisposal.UNCONFIRMED
        ):
            raise InvalidTransition(
                "the source disposal was attempted and is unconfirmed: it is never repeated"
            )
        budget = self._budget
        handle: ReservationHandle | None = None
        returned = False
        try:
            self._enter_disposal()
            life = self._life
            claim = life.claim
            status = None if claim is None else self._registry.status(claim, self)
            fresh = status is ClaimStatus.HELD
            resumed = status is ClaimStatus.DISPOSING
            if fresh or (resumed and life.source_disposal is SourceDisposal.NOT_ATTEMPTED):
                assert claim is not None
                handle = budget.prepare(Resource.SCANS, 1, Purpose.CLEANUP)
                budget.commit_reservation(handle)
                if fresh:
                    self._registry.begin_disposal(claim, self)  # exclusive authority
                budget.begin(handle)
                self._commit(source_disposal=SourceDisposal.UNCONFIRMED)  # attempted
                confirmed = self._source.dispose()
                returned = True
                budget.settle(handle, 1)
                if confirmed is not True:
                    raise UnconfirmedReclamation(
                        f"the source did not confirm reclamation (returned {confirmed!r})"
                    )
                self._commit(source_disposal=SourceDisposal.CONFIRMED)
                self._registry.release(claim, self)
            elif resumed and life.source_disposal is SourceDisposal.CONFIRMED:
                assert claim is not None
                self._registry.release(claim, self)  # the side effect is not repeated
            elif resumed:
                raise UnconfirmedReclamation(
                    "the source disposal was attempted and is unconfirmed: it is never repeated"
                )
            elif status is ClaimStatus.RELEASED:
                if life.source_disposal is not SourceDisposal.CONFIRMED:
                    raise ForeignOwnership("the claim was released without a confirmed disposal")
            elif status is not None and status is not ClaimStatus.UNCOMMITTED:
                raise ForeignOwnership(f"the claim is {status.value}: no disposal authority")
            self._transition(OwnerState.DISPOSED, retained=None)
        except BaseException as exc:
            # close the reservation first, then record (D110, C6F-N1): an
            # interruption of the record can no longer leave it open
            try:
                if handle is not None:
                    # the actual from the record (D108, P107-01): the attempt is recorded
                    # BEFORE the source is called, so NOT_ATTEMPTED proves it never ran
                    if returned:
                        actual: int | None = 1
                    elif self._life.source_disposal is SourceDisposal.NOT_ATTEMPTED:
                        actual = 0
                    else:
                        actual = None  # attempted, outcome unknown: held unresolved
                    try:
                        budget.abandon(handle, actual)
                    except BaseException as secondary:
                        self._keep_unclosed(handle, actual, exc, secondary)
                        if isinstance(exc, Exception):
                            raise  # after the record below: the interruption itself (D111, H01)
            finally:
                # the failure is recorded and settled on both paths. An interrupted
                # record keeps the failure with the interruption and propagates it;
                # the settling then does not run (DISPOSING stays) and the next
                # dispose settles it (D111, H03)
                try:
                    self._cleanup_failures.append(f"cleanup: {exc!r}")
                except BaseException as interruption:
                    self._interrupted_record(exc, interruption)
                    raise
                self._settle_failed_disposal(exc)
            if not isinstance(exc, Exception):
                raise

    def _enter_disposal(self) -> None:
        """Record an acquisition that was interrupted before it committed
        RETAINED or FAILED, then commit DISPOSING (if not already there)."""
        life = self._life
        if life.state is OwnerState.UNACQUIRED and not life.attempted:
            self._fail_work("disposed before acquisition")
        elif life.state in (OwnerState.UNACQUIRED, OwnerState.ACQUIRING):
            self._fail_work(f"the acquisition was interrupted: {life.state.value}")
        if self._life.state is not OwnerState.DISPOSING:
            self._transition(OwnerState.DISPOSING)

    def _settle_failed_disposal(self, exc: BaseException) -> None:
        """After a failed or interrupted disposal (``exc``): derive the
        truthful state. Before DISPOSING nothing started (the owner stays as
        it was); after a terminal commit nothing changes; otherwise DISPOSED
        only if the source disposal was confirmed AND the release committed.
        The state is committed even when the status query fails; the query's
        failure then propagates (D111, H01)."""
        if self._life.state is not OwnerState.DISPOSING:
            return
        after: ClaimStatus | None = None
        try:
            after = self._claim_status("cleanup recovery", exc)
        finally:
            confirmed = self._life.source_disposal is SourceDisposal.CONFIRMED
            if after is ClaimStatus.RELEASED and confirmed:
                self._transition(OwnerState.DISPOSED, retained=None)
            else:
                self._transition(OwnerState.CLEANUP_INCOMPLETE)

    # ------------------------------------------------------------ completion

    def completion(self) -> Outcome:
        life = self._life  # one consistent record
        reasons = list(self.failures)
        if life.state is OwnerState.DISPOSED:
            disposal = Disposal.DISPOSED
        elif life.state is OwnerState.CLEANUP_INCOMPLETE:
            disposal = Disposal.CLEANUP_INCOMPLETE
        else:
            disposal = Disposal.NOT_DISPOSED
            reasons.append(f"not disposed: {life.state.value}")
        operation_ok = life.acquired and not self._work_failures
        if not life.acquired:
            reasons.append("the acquisition did not complete")
        if life.verification is Verification.NOT_RUN:
            reasons.append("verification did not run")
        claim: ClaimStatus | None = None
        ownership = False
        if life.claim is not None:
            try:
                claim = self._registry.status(life.claim, self)
            except Exception as exc:  # noqa: BLE001 -- reported as unknown, fail closed
                reasons.append(f"ownership status unknown: {exc!r}")
                ownership = True
            else:
                ownership = claim in _ACTIVE
        if ownership:
            reasons.append("ownership is unresolved")
        if life.acquisition_unresolved:
            reasons.append("the acquisition is unresolved: dispose to recover")
        accounting = (
            bool(life.unclosed)
            or self._budget.outstanding() > 0
            or self._budget.unresolved_total() > 0
        )
        if accounting:
            reasons.append("accounting is unresolved")
        expired: bool | None
        try:
            expired = self._budget.expired()
        except Exception as exc:  # noqa: BLE001 -- reported as unknown, fail closed
            expired = None
            reasons.append(f"deadline status unknown: {exc!r}")
        if expired:
            reasons.append("the deadline passed")
        eligible = (
            operation_ok
            and life.verification is Verification.PASSED
            and disposal is Disposal.DISPOSED
            and life.source_disposal is SourceDisposal.CONFIRMED
            and not ownership
            and not life.acquisition_unresolved
            and not accounting
            and expired is False
            and not self.failures
        )
        return Outcome(
            state=life.state,
            operation_succeeded=operation_ok,
            verification=life.verification,
            disposal=disposal,
            claim=claim,
            source_disposal=life.source_disposal,
            ownership_unresolved=ownership,
            acquisition_unresolved=life.acquisition_unresolved,
            accounting_unresolved=accounting,
            deadline_expired=expired,
            eligible_for_success=eligible,
            reasons=tuple(dict.fromkeys(reasons)),
        )
