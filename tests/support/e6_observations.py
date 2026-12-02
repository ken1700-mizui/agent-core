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

import hashlib
import hmac
import itertools
import json
import math
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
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
_DOMAIN = b"agent-core/e6-observation/v1\n"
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


def canonical(
    value: Any,
    *,
    max_items: int | None = None,
    max_depth: int | None = None,
    limits: Limits = LIMITS,
) -> Any:
    """A deterministic JSON form of ``value``, bounded in depth, items,
    each scalar's size and the total size (D72, D71-03: every bound is
    checked BEFORE the value is converted, so an oversized value is refused
    without an unbounded serialization). Bytes are never copied (only their
    SHA-256), so keys never leave."""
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
        n = len(v.encode("utf-8", "surrogatepass"))
        if n > limits.max_scalar_bytes:
            raise ObservationError("a text larger than its bound")
        spend(n + 2)
        return v

    def walk(v: Any, depth: int) -> Any:
        if depth > depth_limit:
            raise ObservationError("too deep (or cyclic)")
        items_left[0] -= 1
        if items_left[0] < 0:
            raise ObservationError("too many items")
        if v is None or isinstance(v, bool):
            spend(5)
            return v
        if isinstance(v, str):
            return text(v)
        if isinstance(v, int):
            if v.bit_length() > limits.max_int_bits:
                raise ObservationError("an integer larger than its bound")
            spend(40)
            return v
        if isinstance(v, float):
            if not math.isfinite(v):
                raise ObservationError("a non-finite number")
            spend(32)
            return v
        if isinstance(v, (bytes, bytearray)):
            if len(v) > limits.max_scalar_bytes:
                raise ObservationError("bytes larger than their bound")
            spend(96)
            return {"bytes_sha256": hashlib.sha256(bytes(v)).hexdigest(), "len": len(v)}
        if isinstance(v, PurePath):
            return {"path": text(str(v))}
        identity = getattr(type(v), "evidence_identity", None)
        if callable(identity):
            # W13 (8494cd0): evidence whose LOCATION is not part of what it is
            # (a diagnostic source, a journal snapshot): its stable identity;
            # where it is, and the key that reads it, are checked by acceptance
            return {"type": type(v).__name__, "identity": walk(identity(v), depth + 1)}
        if is_dataclass(v) and not isinstance(v, type):
            return {
                "type": type(v).__name__,
                "fields": {f.name: walk(getattr(v, f.name), depth + 1) for f in fields(v)},
            }
        if isinstance(v, Mapping):
            out: dict[str, Any] = {}
            for k in v:
                if isinstance(k, int) and not isinstance(k, bool):
                    # D72: an integer key, tagged so it never equals a text key
                    name = text(f"\x00int:{k}")
                elif isinstance(k, str):
                    name = text(k)
                else:
                    raise ObservationError("a mapping key is not a string or an integer")
                if name in out:
                    raise ObservationError("two mapping keys have one canonical form")
                out[name] = walk(v[k], depth + 1)
            return dict(sorted(out.items()))
        if isinstance(v, (list, tuple)):
            return [walk(item, depth + 1) for item in v]
        if isinstance(v, (set, frozenset)):
            items = [walk(item, depth + 1) for item in v]
            return sorted(items, key=lambda i: json.dumps(i, sort_keys=True))
        raise ObservationError(f"an unsupported type {type(v).__name__}")

    return walk(value, 0)


def encode(value: Any, *, max_items: int | None = None, limits: Limits = LIMITS) -> bytes:
    return json.dumps(
        canonical(value, max_items=max_items, limits=limits), sort_keys=True, separators=(",", ":")
    ).encode()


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


class DispatchMonitor:
    """D72 (D71-02): the CONTROLLED dispatch boundary. The trusted setup
    installs it once on the methods that actually perform an operation (the
    supervisor's ``reserve``, the sandbox's container creation, ...); each
    call through them is recorded under the operation the boundary IS. What
    an observation names as its operation is what this boundary saw between
    the start and the end of the action -- never a caller's label. An
    operation that subsumes another (a sandbox run reserves first) names
    it in ``subsumes``."""

    def __init__(self) -> None:
        self._events: list[str] = []
        self._installed: set[tuple[int, str]] = set()
        self._subsumes: dict[str, frozenset[str]] = {}

    @property
    def operations(self) -> frozenset[str]:
        return frozenset(self._subsumes)

    def install(
        self, target: Any, method: str, operation: str, *, subsumes: tuple[str, ...] = ()
    ) -> None:
        where = (id(target), method)
        if where in self._installed:
            raise ObservationError(f"{method} is already a monitored boundary")
        if not operation:
            raise ObservationError("a boundary names its operation")
        real = getattr(target, method)
        events = self._events

        def boundary(*args: Any, **kwargs: Any) -> Any:
            events.append(operation)  # recorded BEFORE the call: it was dispatched
            return real(*args, **kwargs)

        setattr(target, method, boundary)
        self._installed.add(where)
        self._subsumes[operation] = self._subsumes.get(operation, frozenset()) | frozenset(subsumes)

    def mark(self) -> int:
        return len(self._events)

    def identify(self, since: int) -> str:
        """The operation dispatched since ``since``: "" when none was, the
        one operation (after subsumption), or the sorted ``+``-joined set
        when several were (never one approved operation)."""
        seen = set(self._events[since:])
        covered = (
            set().union(*(self._subsumes.get(op, frozenset()) for op in seen)) if seen else set()
        )
        left = sorted(seen - covered)
        return "+".join(left)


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
    ``E6_NO_TRUSTED_LAUNCHER``)."""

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
        self.stream: list[Observation] = []

    def _admit(self, invocation_id: str) -> None:
        """D72 (D71-02): what must hold before anything is observed or
        executed: the session is active (not sealed), the invocation is
        named and unused (then reserved), and the stream has room for it and
        its seal."""
        if self._sealed:
            raise ObservationError("the stream is sealed")
        if not invocation_id or invocation_id in self._invocations:
            raise ObservationError(f"invocation {invocation_id!r} is reused or unnamed")
        if len(self.stream) + 2 > self._limits.max_stream_observations:
            raise ObservationError("the stream has no room for another observation")
        self._invocations.add(invocation_id)

    def reserve(self, invocation_id: str) -> None:
        """D72 (D71-02): reserve an invocation BEFORE its operation is
        dispatched (session active and unsealed, unused, room in the
        stream); its observation is then made with ``reserved=True``."""
        self._admit(invocation_id)
        self._reserved.add(invocation_id)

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
        if kind not in KINDS or kind == "seal" or status not in STATUSES:
            raise ObservationError("an unknown kind or status")
        if reserved:  # reserved before the dispatch: observed exactly once
            if self._sealed or invocation_id not in self._reserved:
                raise ObservationError(f"invocation {invocation_id!r} was not reserved")
            self._reserved.discard(invocation_id)
        else:
            self._admit(invocation_id)
        now = self._clock()
        return self._append(
            kind,
            invocation_id,
            instance_id,
            slot_id,
            operation,
            status,
            now if started_ns is None else started_ns,
            now if completed_ns is None else completed_ns,
            record_before,
            record_after,
            dict(payload or {}),
        )

    def call(
        self,
        *,
        invocation_id: str,
        instance_id: str,
        slot_id: str,
        expected: str,
        monitor: DispatchMonitor,
        record_len: Callable[[], int],
        action: Callable[[], Mapping[str, Any]],
        refusals: tuple[type[BaseException], ...],
        authorize: Callable[[], None] | None = None,
    ) -> Observation:
        """Observe ONE actual operation from the collection path.

        D72 (D71-02): BEFORE the action -- the session active and unsealed,
        the invocation named, unused and reserved, the expected operation
        one the controlled boundary knows, the caller's authorization
        (``authorize`` raises to refuse), the stream's capacity. A refusal
        there raises ``ObservationError`` and the action never runs.

        Then the record positions around it, its start and completion, the
        operation the BOUNDARY saw (``monitor``; the expected one is kept in
        the payload when it differs) and its status as it happened: refused
        by an expected refusal, admitted with the facts the action returns,
        interrupted by anything that is not an ``Exception``, unknown on any
        other exception -- recorded and then raised, never swallowed. Facts
        that cannot be collected within the bounds leave the outcome
        recorded with ``evidence_error`` (the evidence is then incomplete)."""
        if expected not in monitor.operations:
            raise ObservationError(f"{expected!r} is not a controlled operation")
        self._admit(invocation_id)
        if authorize is not None:
            authorize()  # nothing has run; a refusal leaves the action unexecuted
        before, started, mark = record_len(), self._clock(), monitor.mark()

        def finish(status: str, payload: Mapping[str, Any]) -> Observation:
            operation = monitor.identify(mark)
            extra = {} if operation == expected else {"expected": expected}
            try:
                body = dict(canonical({**payload, **extra}, limits=self._limits))
            except ObservationError as exc:
                body = {"evidence_error": str(exc), **extra}
            now = self._clock()
            return self._append(
                "operation", invocation_id, instance_id, slot_id, operation, status,
                started, now, before, record_len(), body,
            )  # fmt: skip

        try:
            facts = action()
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
        MAC (``chain``)."""
        if self._sealed:
            raise ObservationError("the stream is already sealed")
        count = len(self.stream)
        now = self._clock()
        obs = self._append(
            "seal", f"seal:{self._trust.collector_id}:{self._trust.session_id}", "", "", "",
            "completed", now, now, 0, 0,
            {"count": count, "chain": self._chain, "session_id": self._trust.session_id},
        )  # fmt: skip
        self._sealed = True
        return obs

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
        obs = Observation(**{**fields_, "mac": _mac(self._trust.key, unsigned.body(self._limits))})
        self._seq += 1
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
        if counted != sealed_rows or seal.seq != sealed_rows or counted != len(body):
            missing.append("the observation stream is incomplete (its seal does not count it)")
    if [o.seq for o in good] != list(range(len(good))):
        missing.append("the observation stream has a gap")
    for a, b in itertools.pairwise(body):
        if b.started_ns < a.started_ns:
            contrary.append(f"observation {b.seq} starts before observation {a.seq}")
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
