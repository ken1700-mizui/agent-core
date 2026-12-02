"""D70 (D69-02, D69-03, D69-05, D69-06, D69-10): the common TRUSTED
observation contract of E-6 acceptance.

An observation is what the collection path itself saw of one operation,
journal reading, receipt-independent execution or measurement: the run,
environment, configuration and approved RunSpec it belongs to, the main
record it was taken against, the approved case instance and slot, a unique
invocation, the ACTUAL operation and its status, its start and completion,
the main record's positions before and after it, and a payload of the facts
it collected. Each observation is authenticated (HMAC-SHA256) by the
collector's key and numbered in ONE sealed stream per collector, kept apart
from the primary record (whose format does not change).

The key is handed to acceptance by the trust source (``CollectorTrust``),
never taken from the evidence: the subject that produced the evidence does
not choose its authority. Observations are never built from approved labels;
a missing, duplicated, reordered, reused or unauthenticated observation is
never evidence. The trust source here is SYNTHETIC (tests and the synthetic
launcher fixture): ``provenance`` says so, and acceptance never lets a
synthetic source qualify (``e6_trust.formal_acceptance``).

Everything this module verifies is bounded: canonical forms have a depth,
an item, a scalar-size and a total-size budget, and anything cyclic, too
deep, too large or of an unsupported type is refused (``ObservationError``),
never serialized without limit (D72, D71-03: ``Limits``).

D72 (D71-01): a stream belongs to ONE authority-approved collection session
(``CollectorTrust.session_id``); every observation carries it, and the seal
authenticates the EXACT ordered stream (a running digest over every
observation's MAC, the count and the session). Rows or a seal of another
session, and a removed, added, substituted, reordered or duplicated row, are
never the sealed stream.

D72 (D71-02): ``TrustedCollector.call`` checks everything it can BEFORE the
action runs (session active and unsealed, invocation named and unused --
then reserved --, the expected operation a controlled one, the caller's
authorization, the stream's capacity); a refused call never executes its
action. The operation an observation names is the one the CONTROLLED
dispatch boundary saw (``DispatchMonitor``), never the caller's label.
"""

from __future__ import annotations

import enum
import hashlib
import hmac
import itertools
import json
import math
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import PurePath
from types import MappingProxyType
from typing import Any

KINDS = frozenset(
    # D72 (D71-04/05): "lifecycle" -- a protected lifecycle (the run's bounds
    # and clock relation, a case, the final reading, the finalization) as
    # the collection path saw it, for the whole-run verdict
    {"operation", "cleanup", "p1_outcome", "independent", "cpu_trial", "seal", "lifecycle"}
)
STATUSES = frozenset({"not_started", "interrupted", "unknown", "refused", "admitted", "completed"})
PROVENANCES = frozenset({"synthetic", "real"})
MAX_DEPTH = 24
MAX_ITEMS = 20_000
_DOMAIN = b"agent-core/e6-observation/v2\n"  # D74: canonical version 2
_CHAIN_DOMAIN = b"agent-core/e6-observation-chain/v1\n"


@dataclass(frozen=True)
class Limits:
    """D72 (D71-03): the bounds of collection and verification. These are
    SYNTHETIC local bounds for the fixtures and tests; they are not the
    E-6 resource thresholds, which are not established."""

    max_depth: int = MAX_DEPTH
    max_items: int = MAX_ITEMS
    max_scalar_bytes: int = 1 << 20  # one text, or the bytes of one hashed value: 1 MiB
    max_int_bits: int = 128
    max_total_bytes: int = 16 << 20  # one canonical form, all scalars and keys
    max_observation_bytes: int = 256 << 10  # one encoded observation
    max_stream_observations: int = 100_000
    max_stream_bytes: int = 64 << 20


LIMITS = Limits()


class ObservationError(Exception):
    """A value that cannot be an observation (unsupported, cyclic, too deep
    or too large), or a misuse of the collector."""


# ---------------------------------------------------------------- canonical, bounded


# D74 (D73-06): the canonical form is TYPED and versioned. A reserved key
# "\x00t" tags every non-JSON value (bytes, path, evidence identity,
# dataclass, set); a text key that begins with "\x00" is escaped as
# "\x00s:<key>" and an integer key is "\x00i:<n>", so no plain mapping can
# produce a tag, an integer key or another type's form (version 2; version 1
# forms are not reinterpreted -- the MAC domain changed with it).
#
# D76 (D75-C 06): the SUPPORTED types and their semantics are explicit
# (``CANONICAL_TYPES``). Exactly these are accepted; anything else --
# including an enum, a subclass of a scalar type and any object that is not
# one of these -- is refused. Two DECLARED equivalences are deliberate:
# list and tuple are one JSON sequence, set and frozenset one unordered set
# (the evidence is exported and replayed as JSON, which has neither
# distinction; its digest must not change across that round trip). A
# dataclass and an evidence identity are tagged with their MODULE-QUALIFIED
# type name. Tagged forms are built here, never from a value of the input:
# no internal value type exists that an input could carry.
CANONICAL_VERSION = 2
_TAG = "\x00t"
CANONICAL_TYPES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "null": ("None",),
        "boolean": ("bool",),
        "integer": ("int",),  # exactly int: bool is its own type, enums are refused
        "number": ("float",),  # finite only
        "text": ("str",),  # exactly str
        "sequence": ("list", "tuple"),  # DECLARED equivalent: one JSON array
        "mapping": ("Mapping",),  # string or integer keys, escaped
        "set": ("set", "frozenset"),  # DECLARED equivalent: one unordered set
        "bytes": ("bytes", "bytearray"),  # only their length and SHA-256
        "path": ("PurePath",),
        "identity": ("evidence_identity",),  # module-qualified type name
        "dataclass": ("dataclass instance",),  # module-qualified type name
    }
)


def _qualified(t: type) -> str:
    return f"{t.__module__}.{t.__qualname__}"


def _key(k: Any, limits: Limits) -> str:
    if type(k) is int:
        if k.bit_length() > limits.max_int_bits:  # before any conversion
            raise ObservationError("an integer key larger than its bound")
        return f"\x00i:{k}"
    if type(k) is str:
        if len(k) > limits.max_scalar_bytes:
            raise ObservationError("a text key larger than its bound")
        return f"\x00s:{k}" if k.startswith("\x00") else k
    raise ObservationError("a mapping key is not a string or an integer")


def canonical(
    value: Any,
    *,
    max_items: int | None = None,
    max_depth: int | None = None,
    limits: Limits = LIMITS,
) -> Any:
    """A deterministic, TYPED JSON form of ``value``, bounded in depth,
    items, each scalar's size and the total ENCODED size (D72, D71-03; D74,
    D73-02: a scalar's size is checked before it is converted, and the total
    counts its JSON escaping and the structure's brackets, separators and
    keys, so the encoding never exceeds ``max_total_bytes``). Bytes are never
    copied (only their SHA-256), so keys never leave. D76: only the types of
    ``CANONICAL_TYPES`` are supported."""
    items_left = [limits.max_items if max_items is None else max_items]
    depth_limit = limits.max_depth if max_depth is None else max_depth
    size_left = [limits.max_total_bytes]

    def spend(n: int) -> None:
        size_left[0] -= n
        if size_left[0] < 0:
            raise ObservationError("larger than its total bound")

    def text(v: str) -> str:
        if len(v) > limits.max_scalar_bytes:  # a character is at least one byte
            raise ObservationError("a text larger than its bound")
        if len(v.encode("utf-8", "surrogatepass")) > limits.max_scalar_bytes:
            raise ObservationError("a text larger than its bound")
        spend(len(json.dumps(v)))  # bounded by the check above; escapes included
        return v

    def mapping(entries: list[tuple[str, Any]], depth: int) -> dict[str, Any]:
        spend(2)  # {}
        out: dict[str, Any] = {}
        for name, item in entries:
            if name in out:
                raise ObservationError("two mapping keys have one canonical form")
            text(name)
            spend(2)  # : and ,
            out[name] = walk(item, depth + 1)
        return dict(sorted(out.items()))

    def tagged(tag: str, made: dict[str, Any]) -> dict[str, Any]:
        """A tagged form from entries THIS function already made canonical
        (their sizes spent); the fixed entry names and the tag are counted."""
        spend(2)
        for name in (*made, _TAG):
            text(name)
            spend(2)
        text(tag)
        return dict(sorted({**made, _TAG: tag}.items()))

    def walk(v: Any, depth: int) -> Any:
        if depth > depth_limit:
            raise ObservationError("too deep (or cyclic)")
        items_left[0] -= 1
        if items_left[0] < 0:
            raise ObservationError("too many items")
        t = type(v)
        if v is None or t is bool:
            spend(5)
            return v
        if t is str:
            return text(v)
        if t is int:
            if v.bit_length() > limits.max_int_bits:
                raise ObservationError("an integer larger than its bound")
            spend(len(str(v)))
            return v
        if t is float:
            if not math.isfinite(v):
                raise ObservationError("a non-finite number")
            spend(len(json.dumps(v)))
            return v
        if isinstance(v, (enum.Enum, str, int, float)):  # an enum or a scalar subclass
            raise ObservationError(f"an unsupported type {_qualified(t)}")
        if t in (bytes, bytearray):
            if len(v) > limits.max_scalar_bytes:
                raise ObservationError("bytes larger than their bound")
            sha = hashlib.sha256(bytes(v)).hexdigest()
            spend(len(str(len(v))) + len(sha) + 2)  # fixed-size facts, not a caller's scalar
            return tagged("bytes", {"len": len(v), "sha256": sha})
        if isinstance(v, PurePath):
            return tagged("path", {"value": text(str(v))})
        identity = getattr(t, "evidence_identity", None)
        if callable(identity):
            # W13 (8494cd0): evidence whose LOCATION is not part of what it is
            # (a diagnostic source, a journal snapshot): its stable identity;
            # where it is, and the key that reads it, are checked by acceptance
            made = {"type": text(_qualified(t)), "value": walk(identity(v), depth + 1)}
            return tagged("identity", made)
        if is_dataclass(v) and not isinstance(v, type):
            inner = [(_key(f.name, limits), getattr(v, f.name)) for f in fields(v)]
            made = {"type": text(_qualified(t)), "fields": mapping(inner, depth + 1)}
            return tagged("dataclass", made)
        if isinstance(v, Mapping):
            return mapping([(_key(k, limits), v[k]) for k in v], depth)
        if t in (list, tuple):
            spend(2 + len(v))
            return [walk(item, depth + 1) for item in v]
        if t in (set, frozenset):
            spend(2 + len(v))
            items = [walk(item, depth + 1) for item in v]
            ordered = sorted(items, key=lambda i: json.dumps(i, sort_keys=True))
            return tagged("set", {"items": ordered})
        raise ObservationError(f"an unsupported type {_qualified(t)}")

    return walk(value, 0)


def encode(value: Any, *, max_items: int | None = None, limits: Limits = LIMITS) -> bytes:
    out = json.dumps(
        canonical(value, max_items=max_items, limits=limits), sort_keys=True, separators=(",", ":")
    ).encode()
    if len(out) > limits.max_total_bytes:  # the accounting above is an upper bound
        raise ObservationError("larger than its total bound")
    return out


def digest(value: Any) -> str:
    """The SHA-256 of the canonical form (bounded)."""
    return hashlib.sha256(encode(value)).hexdigest()


# ---------------------------------------------------------------- trust and observations


@dataclass(frozen=True)
class CollectorTrust:
    """The trust source of one collector: handed to acceptance by the
    launcher (``e6_trust``), never read from the evidence."""

    collector_id: str
    key: bytes = field(repr=False)
    provenance: str
    # D72 (D71-01): the ONE collection session the authority approved for
    # this collector in this run; a stream of any other session is not it
    session_id: str

    def __post_init__(self) -> None:
        cid: object = self.collector_id
        if not (isinstance(cid, str) and cid):
            raise ObservationError("the collector is not named")
        sid: object = self.session_id
        if not (isinstance(sid, str) and sid):
            raise ObservationError("no approved collection session")
        key: object = self.key
        if not (isinstance(key, bytes) and len(key) >= 16):
            raise ObservationError("the collector key is too short")
        if self.provenance not in PROVENANCES:
            raise ObservationError("an unknown provenance")


@dataclass(frozen=True)
class Observation:
    collector_id: str
    session_id: str  # D72 (D71-01)
    seq: int
    run_id: str
    environment_id: str
    config_digest: str  # the approved environment configuration
    spec_digest: str  # the approved RunSpec
    record_id: str  # the main record it was taken against
    kind: str
    invocation_id: str
    instance_id: str
    slot_id: str
    operation: str
    status: str
    started_ns: int
    completed_ns: int
    record_before: int
    record_after: int
    payload: Mapping[str, Any]
    mac: str

    def body(self, limits: Limits = LIMITS) -> bytes:
        out = encode(
            {f.name: getattr(self, f.name) for f in fields(self) if f.name != "mac"},
            limits=limits,
        )
        if len(out) > limits.max_observation_bytes:
            raise ObservationError("an observation larger than its bound")
        return out


def _mac(key: bytes, body: bytes) -> str:
    return hmac.new(key, _DOMAIN + body, hashlib.sha256).hexdigest()


def authentic(o: Any, trust: CollectorTrust, limits: Limits = LIMITS) -> bool:
    if not isinstance(o, Observation) or o.collector_id != trust.collector_id:
        return False
    try:
        body = o.body(limits)
    except ObservationError:
        return False
    mac: object = o.mac
    return isinstance(mac, str) and hmac.compare_digest(mac, _mac(trust.key, body))


def chain_start(session_id: str) -> str:
    return hashlib.sha256(_CHAIN_DOMAIN + session_id.encode()).hexdigest()


def chain_next(head: str, mac: str) -> str:
    """D72 (D71-01): the running digest of the exact ordered stream."""
    return hashlib.sha256(_CHAIN_DOMAIN + head.encode() + b"\n" + mac.encode()).hexdigest()


class DispatchRefusedError(Exception):
    """D74 (D73-01): a dispatch refused AT the controlled boundary, before
    the real method ran (no side effect)."""


class _Use:
    """D76 (D75C-03): the consumption state of ONE authorization, kept by
    the monitor that opened it (never part of what was authorized)."""

    __slots__ = ("events", "opened", "refused")

    def __init__(self) -> None:
        self.opened = False
        self.events: list[tuple[str, str | None]] = []
        self.refused: list[tuple[str, str | None, str]] = []


@dataclass(frozen=True)
class DispatchAuthorization:
    """D74 (D73-01): what ONE invocation may dispatch, consumed at the
    boundary: ``plan`` is the authorized operations IN ORDER, with their
    multiplicity (a legitimate nested dispatch is listed explicitly);
    ``targets`` (position -> identity) the required target of a dispatch
    where it is known in advance; ``phase`` the approved phase, checked
    against the phase derived from the authenticated record (``phase_now``)
    at every dispatch, before it happens.

    D76 (D75C-03): IMMUTABLE once made (a frozen plan and a read-only copy
    of the targets), opened at most ONCE -- whatever its invocation then
    does (nothing, a refusal, a failure, an abandonment) -- and its
    invocation id is owned by one authorization per monitor. ``events`` and
    ``refused`` are read-only views of what the boundary recorded."""

    invocation_id: str
    operation: str  # the approved operation this plan realizes
    plan: tuple[str, ...]
    phase: str | None = None
    phase_now: Callable[[], str | None] | None = None
    targets: Mapping[int, str] = field(default_factory=dict)
    _use: _Use = field(default_factory=_Use, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        plan = tuple(self.plan)
        object.__setattr__(self, "plan", plan)
        targets = dict(self.targets)
        object.__setattr__(self, "targets", MappingProxyType(targets))
        if not self.invocation_id or not plan or self.operation not in plan:
            raise ObservationError("an authorization names its invocation and its plan")
        if (self.phase is None) != (self.phase_now is None):
            raise ObservationError("an approved phase needs the record-derived phase")
        if not all(type(k) is int and 0 <= k < len(plan) for k in targets):
            raise ObservationError("a target names a position outside the plan")

    @property
    def events(self) -> tuple[tuple[str, str | None], ...]:
        return tuple(self._use.events)

    @property
    def refused(self) -> tuple[tuple[str, str | None, str], ...]:
        return tuple(self._use.refused)

    @property
    def opened(self) -> bool:
        return self._use.opened


@dataclass(frozen=True)
class _Open:
    """The monitor's own snapshot of the open authorization."""

    authorization: DispatchAuthorization
    plan: tuple[str, ...]
    targets: Mapping[int, str]
    phase: str | None
    phase_now: Callable[[], str | None] | None


class DispatchMonitor:
    """D72 (D71-02), D74 (D73-01): the CONTROLLED dispatch boundary. The
    trusted setup installs it once on the methods that actually perform an
    operation; every call through them is checked BEFORE the real method
    runs against the ONE open authorization: the next operation of its
    plan (order and multiplicity kept -- nothing is collapsed or
    subsumed), the target where it is fixed, the record-derived phase. The
    authorization is consumed atomically at that point; anything else is
    refused (``DispatchRefusedError``) without a side effect.

    D76 (D75C-03): the monitor dispatches from its OWN snapshot of the
    authorization taken when it was opened; an authorization is opened at
    most once (anywhere), and an invocation id at most once per monitor."""

    def __init__(self) -> None:
        self._installed: set[tuple[int, str]] = set()
        self._operations: set[str] = set()
        self._active: _Open | None = None
        self._used: set[str] = set()  # invocation ids ever opened here
        self.refused: list[tuple[str, str | None, str]] = []  # (operation, target, why)
        self._plans: dict[str, tuple[str, ...]] = {}

    @property
    def operations(self) -> frozenset[str]:
        return frozenset(self._operations)

    @property
    def active(self) -> DispatchAuthorization | None:
        return None if self._active is None else self._active.authorization

    def install(
        self,
        target: Any,
        method: str,
        operation: str,
        *,
        target_of: Callable[..., str | None] | None = None,
    ) -> None:
        where = (id(target), method)
        if where in self._installed:
            raise ObservationError(f"{method} is already a monitored boundary")
        if not operation:
            raise ObservationError("a boundary names its operation")
        real = getattr(target, method)
        monitor = self

        def boundary(*args: Any, **kwargs: Any) -> Any:
            identity = None if target_of is None else target_of(*args, **kwargs)
            monitor._consume(operation, identity)  # raises before any side effect
            return real(*args, **kwargs)

        setattr(target, method, boundary)
        self._installed.add(where)
        self._operations.add(operation)

    def define_plan(self, operation: str, plan: tuple[str, ...]) -> None:
        """The trusted setup's explicit nested plan of an operation (e.g. a
        sandbox run reserves first): its dispatches in order, with counts."""
        if operation not in plan or not set(plan) <= self._operations:
            raise ObservationError("a plan names controlled operations, its own included")
        self._plans[operation] = tuple(plan)

    def plan_for(self, operation: str) -> tuple[str, ...]:
        return self._plans.get(operation, (operation,))

    def _consume(self, operation: str, identity: str | None) -> None:
        o = self._active
        why = ""
        if o is None:
            why = "no open authorization"
        else:
            pos = len(o.authorization._use.events)
            if pos >= len(o.plan):
                why = "the authorization is exhausted"
            elif o.plan[pos] != operation:
                why = f"{operation} is not the authorized {o.plan[pos]}"
            elif pos in o.targets and identity != o.targets[pos]:
                why = "not the authorized target"
            elif o.phase_now is not None and o.phase_now() != o.phase:
                why = f"not in the authorized phase {o.phase}"
        if why:
            self.refused.append((operation, identity, why))
            if o is not None:
                o.authorization._use.refused.append((operation, identity, why))
            raise DispatchRefusedError(why)
        assert o is not None
        o.authorization._use.events.append((operation, identity))  # consumed before the call

    def open(self, authorization: DispatchAuthorization) -> None:
        if not isinstance(authorization, DispatchAuthorization):
            raise ObservationError("not a dispatch authorization")
        if self._active is not None:
            raise ObservationError("another authorization is open")
        if authorization._use.opened or authorization.invocation_id in self._used:
            raise ObservationError(
                f"the authorization of {authorization.invocation_id!r} was already opened"
            )
        unknown = set(authorization.plan) - self._operations
        if unknown:
            raise ObservationError(f"{sorted(unknown)} are not controlled operations")
        authorization._use.opened = True
        self._used.add(authorization.invocation_id)
        self._active = _Open(
            authorization,
            tuple(authorization.plan),
            MappingProxyType(dict(authorization.targets)),
            authorization.phase,
            authorization.phase_now,
        )

    def close(self) -> DispatchAuthorization:
        o = self._active
        if o is None:
            raise ObservationError("no authorization is open")
        self._active = None
        return o.authorization

    @contextmanager
    def authorized(self, authorization: DispatchAuthorization) -> Iterator[DispatchAuthorization]:
        """An explicitly authorized dispatch outside a collected operation
        (fixture setup, a probe recorded as its own evidence). Closed on
        every exit path; never re-opened."""
        self.open(authorization)
        try:
            yield authorization
        finally:
            if self.active is authorization:
                self.close()


def identify(a: DispatchAuthorization) -> str:
    """The operation an authorization actually realized: its approved
    operation when exactly the plan was dispatched, else the dispatched
    sequence (order and multiplicity kept), "" when nothing was."""
    done = tuple(op for op, _ in a.events)
    if done == a.plan:
        return a.operation
    return "+".join(done)


@dataclass(frozen=True)
class Binding:
    """What every observation of one run must be bound to."""

    run_id: str
    environment_id: str
    config_digest: str
    spec_digest: str
    record_id: str


class TrustedCollector:
    """The SYNTHETIC collection path: it numbers, binds and signs what it
    observes, refuses a reused invocation and anything after its seal. In a
    real run this is the trusted launcher's collector (not built:
    ``E6_NO_TRUSTED_LAUNCHER``).

    D76 (D75C-04): capacity is CUMULATIVE. Every admitted invocation holds a
    reservation -- one observation at its largest encoded size -- until its
    observation is appended; the seal's room is always kept. A new
    invocation is admitted only when the stream, every outstanding
    reservation, it and the seal fit both the observation count and the
    byte bounds. Only the invocation's own observation releases its
    reservation (a failed attempt keeps it held and counted); one still
    outstanding at the seal is recorded in the seal (``unobserved``)."""

    def __init__(
        self,
        trust: CollectorTrust,
        binding: Binding,
        clock: Callable[[], int],
        limits: Limits = LIMITS,
    ) -> None:
        self._trust, self._binding, self._clock, self._limits = trust, binding, clock, limits
        self._seq = 0
        self._invocations: set[str] = set()
        self._sealed = False
        self._chain = chain_start(trust.session_id)
        self._reserved: set[str] = set()
        self._bytes = 0  # D74 (D73-02): the encoded bytes of the stream so far
        self._last_ns = 0  # D76 (D75C-06): the latest recording time appended
        self.stream: list[Observation] = []

    @property
    def outstanding(self) -> frozenset[str]:
        """The admitted invocations whose observation is not yet appended."""
        return frozenset(self._reserved)

    def _admit(self, invocation_id: str) -> None:
        """D72 (D71-02), D76 (D75C-04): what must hold before anything is
        observed or executed: the session is active (not sealed), the
        invocation is named and unused, and the stream has room for it, for
        every outstanding reservation and for the seal; the invocation is
        then reserved."""
        if self._sealed:
            raise ObservationError("the stream is sealed")
        if not invocation_id or invocation_id in self._invocations:
            raise ObservationError(f"invocation {invocation_id!r} is reused or unnamed")
        pending = len(self._reserved) + 1  # this one included
        if len(self.stream) + pending + 1 > self._limits.max_stream_observations:
            raise ObservationError("the stream has no room for another observation")
        largest = self._limits.max_observation_bytes
        if self._bytes + (pending + 1) * largest > self._limits.max_stream_bytes:
            raise ObservationError("the stream has no byte capacity for another observation")
        self._invocations.add(invocation_id)
        self._reserved.add(invocation_id)

    def reserve(self, invocation_id: str) -> None:
        """D72 (D71-02): reserve an invocation BEFORE its operation is
        dispatched (session active and unsealed, unused, room in the
        stream); its observation is then made with ``reserved=True``."""
        self._admit(invocation_id)

    @property
    def sealed(self) -> bool:
        return self._sealed

    def observe(
        self,
        kind: str,
        *,
        invocation_id: str,
        status: str,
        instance_id: str = "",
        slot_id: str = "",
        operation: str = "",
        record_before: int = 0,
        record_after: int = 0,
        payload: Mapping[str, Any] | None = None,
        started_ns: int | None = None,
        completed_ns: int | None = None,
        reserved: bool = False,
    ) -> Observation:
        """D76 (D75C-06): ``completed_ns`` is when the observation is
        RECORDED -- the collector's now unless given, never in the future
        and never before an earlier recording; ``started_ns`` (the
        collector's now unless given) may lie in the past (a lifecycle's
        original start), never after its completion."""
        if kind not in KINDS or kind == "seal" or status not in STATUSES:
            raise ObservationError("an unknown kind or status")
        if reserved:  # reserved before the dispatch: observed exactly once
            if self._sealed or invocation_id not in self._reserved:
                raise ObservationError(f"invocation {invocation_id!r} was not reserved")
        else:
            self._admit(invocation_id)
        now = self._clock()
        done = now if completed_ns is None else completed_ns
        began = now if started_ns is None else started_ns
        if not (_count(began) and _count(done) and began <= done <= now):
            if not reserved:
                self._reserved.discard(invocation_id)  # never dispatched: nothing to observe
            raise ObservationError("an impossible time: after its recording or out of order")
        return self._append_reserved(
            kind, invocation_id, instance_id, slot_id, operation, status, began, done,
            record_before, record_after, dict(payload or {}),
        )  # fmt: skip

    def call(
        self,
        *,
        authorization: DispatchAuthorization,
        monitor: DispatchMonitor,
        instance_id: str,
        slot_id: str,
        record_len: Callable[[], int],
        action: Callable[[], Mapping[str, Any]],
        refusals: tuple[type[BaseException], ...],
    ) -> Observation:
        """Observe ONE actual operation from the collection path.

        BEFORE the action (D72, D71-02; D74, D73-01/02; D76, D75C-03/04):
        the session active and unsealed, the invocation named, unused and
        reserved (with every outstanding reservation and the seal still
        fitting), and the authorization never opened before and its plan
        made of controlled operations -- a refusal raises
        ``ObservationError`` and the action never runs. The authorization is
        then OPEN on the boundary for the action only and closed on EVERY
        exit path: every dispatch is checked and consumed there before its
        side effect (operation, order, multiplicity, target, record-derived
        phase).

        The observation records what the boundary dispatched, in order
        (``dispatched``), any dispatch it refused, and the status as it
        happened: refused (by the boundary or an expected refusal), admitted
        with the facts the action returns, interrupted by anything that is
        not an ``Exception``, unknown on any other exception -- recorded and
        then raised, never swallowed. Facts that cannot be collected within
        the bounds leave the outcome recorded with ``evidence_error``."""
        if not isinstance(authorization, DispatchAuthorization):
            raise ObservationError("an operation needs its dispatch authorization")
        invocation_id = authorization.invocation_id
        if not set(authorization.plan) <= monitor.operations:
            raise ObservationError("the plan names an operation the boundary does not control")
        if authorization.opened:
            raise ObservationError(f"the authorization of {invocation_id!r} was already opened")
        self._admit(invocation_id)
        try:
            monitor.open(authorization)
        except ObservationError:
            self._reserved.discard(invocation_id)  # refused before anything ran
            raise
        before, started = record_len(), self._clock()

        def finish(status: str, payload: Mapping[str, Any]) -> Observation:
            a = authorization
            operation = identify(a)
            extra: dict[str, Any] = {"dispatched": [list(e) for e in a.events]}
            if a.refused:
                extra["refused_at_boundary"] = [list(r) for r in a.refused]
            if operation != a.operation:
                extra["expected"] = a.operation
            try:
                body = dict(canonical({**payload, **extra}, limits=self._limits))
            except ObservationError as exc:
                body = {"evidence_error": str(exc), **extra}
            now = self._clock()
            args = ("operation", invocation_id, instance_id, slot_id, operation, status, started)
            try:
                return self._append_reserved(*args, now, before, record_len(), body)
            except ObservationError as exc:  # the full facts do not fit: the outcome still does
                small = {"evidence_error": f"not collected: {exc}"[:200]}
                return self._append_reserved(*args, now, before, record_len(), small)

        def end() -> None:
            if monitor.active is authorization:
                monitor.close()
                return
            if monitor.active is not None:
                monitor.close()  # no authorization outlives this invocation
            raise ObservationError("the invocation's authorization was closed before its end")

        try:
            try:
                facts = action()
            finally:
                end()
        except DispatchRefusedError as exc:
            return finish("refused", {"refusal": "DispatchRefusedError", "reason": str(exc)})
        except refusals as exc:
            return finish("refused", {"refusal": type(exc).__name__})
        except Exception as exc:
            finish("unknown", {"error": type(exc).__name__})
            raise
        except BaseException as exc:
            finish("interrupted", {"error": type(exc).__name__})
            raise
        try:
            collected: Mapping[str, Any] = dict(facts)
        except Exception as exc:  # noqa: BLE001 -- recorded as incomplete evidence
            collected = {"evidence_error": f"the facts are not a mapping: {type(exc).__name__}"}
        return finish("admitted", collected)

    def seal(self) -> Observation:
        """D72 (D71-01): the seal authenticates the exact ordered stream: its
        count, its session and the running digest over every observation's
        MAC (``chain``). D76 (D75C-04): an invocation still reserved is
        recorded as ``unobserved`` (its count and up to 20 of its ids); such
        a stream is never clean."""
        if self._sealed:
            raise ObservationError("the stream is already sealed")
        count = len(self.stream)
        now = max(self._clock(), self._last_ns)
        payload: dict[str, Any] = {
            "count": count,
            "chain": self._chain,
            "session_id": self._trust.session_id,
        }
        if self._reserved:
            lost = sorted(self._reserved)
            payload["unobserved"] = [i[:200] for i in lost[:20]]
            payload["unobserved_count"] = len(lost)
        obs = self._append(
            "seal", f"seal:{self._trust.collector_id}:{self._trust.session_id}", "", "", "",
            "completed", now, now, 0, 0, payload,
        )  # fmt: skip
        self._sealed = True
        return obs

    def _append_reserved(self, kind: str, invocation_id: str, *rest: Any) -> Observation:
        """Append the observation of a RESERVED invocation; its reservation
        is released only when the observation is appended."""
        if invocation_id not in self._reserved:
            raise ObservationError(f"invocation {invocation_id!r} was not reserved")
        self._reserved.discard(invocation_id)
        try:
            return self._append(kind, invocation_id, *rest)
        except BaseException:
            self._reserved.add(invocation_id)  # still held, still counted
            raise

    def _append(
        self,
        kind: str,
        invocation_id: str,
        instance_id: str,
        slot_id: str,
        operation: str,
        status: str,
        started_ns: int,
        completed_ns: int,
        record_before: int,
        record_after: int,
        payload: dict[str, Any],
    ) -> Observation:
        b = self._binding
        if completed_ns < self._last_ns:
            raise ObservationError("an impossible time: recorded before an earlier recording")
        fields_: dict[str, Any] = {
            "collector_id": self._trust.collector_id,
            "session_id": self._trust.session_id,
            "seq": self._seq,
            "run_id": b.run_id,
            "environment_id": b.environment_id,
            "config_digest": b.config_digest,
            "spec_digest": b.spec_digest,
            "record_id": b.record_id,
            "kind": kind,
            "invocation_id": invocation_id,
            "instance_id": instance_id,
            "slot_id": slot_id,
            "operation": operation,
            "status": status,
            "started_ns": started_ns,
            "completed_ns": completed_ns,
            "record_before": record_before,
            "record_after": record_after,
            "payload": MappingProxyType(canonical(payload, limits=self._limits)),
            "mac": "",
        }
        unsigned = Observation(**fields_)
        body = unsigned.body(self._limits)  # bounded: raises when over max_observation_bytes
        largest = self._limits.max_observation_bytes
        held = 0 if kind == "seal" else (len(self._reserved) + 1) * largest  # others + the seal
        if self._bytes + len(body) + held > self._limits.max_stream_bytes:
            raise ObservationError("the stream has no byte capacity for this observation")
        obs = Observation(**{**fields_, "mac": _mac(self._trust.key, body)})
        self._bytes += len(body)
        self._seq += 1
        self._last_ns = completed_ns
        if kind != "seal":
            self._chain = chain_next(self._chain, obs.mac)
        self.stream.append(obs)
        return obs


def resign(o: Observation, trust: CollectorTrust, **changes: Any) -> Observation:
    """TEST ONLY: an observation changed and signed again with the collector
    key -- what a compromised collector could produce; used to show that the
    CONTRACT (not only the MAC) refuses the change."""
    fields_ = {f.name: getattr(o, f.name) for f in fields(o)}
    fields_.update(changes, mac="")
    if "payload" in changes:
        fields_["payload"] = MappingProxyType(canonical(changes["payload"]))
    unsigned = Observation(**fields_)
    return Observation(**{**fields_, "mac": _mac(trust.key, unsigned.body())})


# ---------------------------------------------------------------- verification


@dataclass(frozen=True)
class StreamCheck:
    contrary: tuple[str, ...]  # FAIL
    missing: tuple[str, ...]  # UNCONFIRMED
    valid: tuple[Observation, ...]  # authentic, bound, unique, in stream order


def _count(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def verify_stream(
    observations: Iterable[Any],
    trust: CollectorTrust | None,
    binding: Binding,
    record_len: int,
    limits: Limits = LIMITS,
) -> StreamCheck:
    """The collector's stream checked BEFORE any observation is used:
    every observation authentic, of the APPROVED collection session (D72,
    D71-01) and bound to this run, environment, configuration, approved
    spec and record; seq numbers unique and contiguous up to ONE final seal
    of the same session that authenticates the exact ordered stream (count
    and running MAC digest): a removed, added, substituted, reordered,
    duplicated or mixed-in observation, or a seal of another population,
    is detected. Invocations never reused; start times in stream order;
    record positions within the record.

    D72 (D71-03): the stream is consumed incrementally and never beyond
    ``limits`` (observation count, each observation's and the whole
    stream's encoded bytes); duplicates are found in linear time."""
    contrary: list[str] = []
    missing: list[str] = []
    if trust is None:
        return StreamCheck((), ("no trusted collector: the observations cannot be verified",), ())
    good: list[Observation] = []
    chain = chain_start(trust.session_id)
    chained = 0  # this session's authentic rows, in the order received, before any seal
    seals: list[tuple[Observation, str, int]] = []  # (seal, chain before it, rows before it)
    after_seal = False
    total = 0
    for i, o in enumerate(observations):
        if i >= limits.max_stream_observations:
            contrary.append("the stream has more observations than its bound")
            break
        if not isinstance(o, Observation):
            contrary.append(f"item {i} is not an observation")
            continue
        try:
            total += len(o.body(limits))
        except ObservationError as exc:
            contrary.append(f"item {i}: {exc}")
            continue
        if total > limits.max_stream_bytes:
            contrary.append("the stream is larger than its bound")
            break
        if not authentic(o, trust, limits):
            contrary.append(f"observation {o.seq!r}: not authenticated by the trusted collector")
            continue
        if o.session_id != trust.session_id:
            contrary.append(f"observation {o.seq}: of another collection session")
            continue
        if o.kind == "seal":
            seals.append((o, chain, chained))
        else:
            if seals:
                after_seal = True
            chain = chain_next(chain, o.mac)
            chained += 1
        bound = (o.run_id, o.environment_id, o.config_digest, o.spec_digest, o.record_id)
        if bound != (
            binding.run_id,
            binding.environment_id,
            binding.config_digest,
            binding.spec_digest,
            binding.record_id,
        ):
            contrary.append(f"observation {o.seq}: of another run, environment, spec or record")
            continue
        if o.kind not in KINDS or o.status not in STATUSES:
            contrary.append(f"observation {o.seq}: an unknown kind or status")
            continue
        invocation: object = o.invocation_id
        if not (isinstance(invocation, str) and invocation):
            contrary.append(f"observation {o.seq}: no invocation")
            continue
        if not all(
            _count(v)
            for v in (o.seq, o.started_ns, o.completed_ns, o.record_before, o.record_after)
        ):
            contrary.append(f"observation {o.seq}: a position or time is not a count")
            continue
        if o.completed_ns < o.started_ns or not (o.record_before <= o.record_after <= record_len):
            contrary.append(f"observation {o.seq}: times or record positions are inconsistent")
            continue
        good.append(o)
    seq_count = Counter(o.seq for o in good)
    doubled = {s for s, n in seq_count.items() if n > 1}
    contrary.extend(f"observation seq {s} is present more than once" for s in sorted(doubled))
    good = [o for o in good if o.seq not in doubled]
    use = Counter(o.invocation_id for o in good)
    reused = {i for i, n in use.items() if n > 1}
    contrary.extend(f"invocation {i} is reused" for i in sorted(reused))
    good = sorted((o for o in good if o.invocation_id not in reused), key=lambda o: o.seq)
    body = [o for o in good if o.kind != "seal"]
    if len(seals) != 1:
        missing.append("the observation stream is not sealed exactly once")
    else:
        ((seal, sealed_chain, sealed_rows),) = seals
        if after_seal:
            contrary.append("observations follow the seal")
        payload = seal.payload
        counted: object = payload.get("count")
        if payload.get("session_id") != trust.session_id:
            contrary.append("the seal is of another collection session")
        elif not _count(counted):
            contrary.append("the seal does not count the stream")
        elif sealed_rows > counted:  # type: ignore[operator]
            contrary.append("the stream has observations its seal does not count")
        elif sealed_rows == counted and payload.get("chain") != sealed_chain:
            # as many rows as sealed, but not the sealed ones in the sealed order
            contrary.append("the seal does not authenticate this stream (another order or content)")
        lost: object = payload.get("unobserved_count", 0)
        if payload.get("unobserved") or lost != 0:  # D76 (D75C-04)
            contrary.append(f"{lost!r} reserved invocations were never observed")
        if counted != sealed_rows or seal.seq != sealed_rows or counted != len(body):
            missing.append("the observation stream is incomplete (its seal does not count it)")
    if [o.seq for o in good] != list(range(len(good))):
        missing.append("the observation stream has a gap")
    # D76 (D75C-06): the stream's chronological order is its RECORDING order
    # (completed_ns, the seal included); a start may lie before an earlier
    # recording (a lifecycle's original start) -- its interval is checked by
    # the lifecycle contract, never assumed
    ordered = [*body, *(s for s, _, _ in seals)]
    for a, b in itertools.pairwise(ordered):
        if b.completed_ns < a.completed_ns:
            contrary.append(f"observation {b.seq} was recorded before observation {a.seq}")
    return StreamCheck(tuple(contrary), tuple(dict.fromkeys(missing)), tuple(body))


# ---------------------------------------------------------------- phase from the record

STOPPING = frozenset({"KILL_REQUESTED", "KILL_UNCONFIRMED"})
STOP_CONFIRMED = frozenset({"KILLED", "RELEASED"})


def phase_at(events: list[dict[str, Any]], position: int, receipts: Iterable[str]) -> str | None:
    """The phase of an operation, derived from the AUTHENTICATED record
    before ``position`` for the instance's ``receipts``: ``during_stop``
    while a stop of one is unconfirmed; ``after_confirmation`` once every
    stopped one is confirmed; ``execution`` before any stop. Anything else
    (e.g. ``after_restart``, which the record cannot show) is None: never
    assumed."""
    mine = set(receipts)
    last: dict[str, str] = {}
    stopped: set[str] = set()
    for e in events[:position]:
        r = e.get("receipt_id")
        if r in mine and e.get("kind") in ("state", "reserve_state"):
            state = str(e.get("state"))
            last[str(r)] = state
            if state in STOPPING:
                stopped.add(str(r))
    if any(s in STOPPING for s in last.values()):
        return "during_stop"
    if stopped:
        return "after_confirmation" if all(last[r] in STOP_CONFIRMED for r in stopped) else None
    return "execution"


def reseal(observations: Iterable[Observation], trust: CollectorTrust) -> tuple[Observation, ...]:
    """TEST ONLY: ``observations`` (their seal dropped) renumbered in the
    given order, re-chained and sealed again with the collector key -- the
    stream a compromised collector could produce; used to show that the
    CONTRACT, not only the stream's integrity, refuses removed, added or
    reordered evidence."""
    items = list(observations)
    seals = [o for o in items if o.kind == "seal"]
    if not seals:
        raise ObservationError("no seal to reuse")
    body = [o for o in items if o.kind != "seal"]
    out = [resign(o, trust, seq=n) for n, o in enumerate(body)]
    chain = chain_start(trust.session_id)
    for o in out:
        chain = chain_next(chain, o.mac)
    payload = {"count": len(body), "chain": chain, "session_id": trust.session_id}
    out.append(resign(seals[-1], trust, seq=len(body), payload=payload))
    return tuple(out)
