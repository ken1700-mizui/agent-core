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

Everything this module verifies is bounded: canonical forms have a depth
and an item budget, and anything cyclic, too deep or of an unsupported type
is refused (``ObservationError``), never serialized without limit.
"""

from __future__ import annotations

import hashlib
import hmac
import itertools
import json
import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import PurePath
from types import MappingProxyType
from typing import Any

KINDS = frozenset({"operation", "cleanup", "p1_outcome", "independent", "cpu_trial", "seal"})
STATUSES = frozenset({"not_started", "interrupted", "unknown", "refused", "admitted", "completed"})
PROVENANCES = frozenset({"synthetic", "real"})
MAX_DEPTH = 24
MAX_ITEMS = 20_000
_DOMAIN = b"agent-core/e6-observation/v1\n"


class ObservationError(Exception):
    """A value that cannot be an observation (unsupported, cyclic, too deep
    or too large), or a misuse of the collector."""


# ---------------------------------------------------------------- canonical, bounded


def canonical(value: Any, *, max_items: int = MAX_ITEMS, max_depth: int = MAX_DEPTH) -> Any:
    """A deterministic JSON form of ``value``, bounded in depth and items.
    Bytes are never copied (only their SHA-256), so keys never leave."""
    budget = [max_items]

    def walk(v: Any, depth: int) -> Any:
        if depth > max_depth:
            raise ObservationError("too deep (or cyclic)")
        budget[0] -= 1
        if budget[0] < 0:
            raise ObservationError("too many items")
        if v is None or isinstance(v, (bool, str)):
            return v
        if isinstance(v, int):
            return v
        if isinstance(v, float):
            if not math.isfinite(v):
                raise ObservationError("a non-finite number")
            return v
        if isinstance(v, (bytes, bytearray)):
            return {"bytes_sha256": hashlib.sha256(bytes(v)).hexdigest(), "len": len(v)}
        if isinstance(v, PurePath):
            return {"path": str(v)}
        identity = getattr(type(v), "evidence_identity", None)
        if callable(identity):
            # W13: evidence whose LOCATION is not part of what it is (e.g. a
            # diagnostic source): its stable identity; where it is, and the
            # key that authenticates it, are checked by acceptance instead
            return {"type": type(v).__name__, "identity": walk(identity(v), depth + 1)}
        if is_dataclass(v) and not isinstance(v, type):
            return {
                "type": type(v).__name__,
                "fields": {f.name: walk(getattr(v, f.name), depth + 1) for f in fields(v)},
            }
        if isinstance(v, Mapping):
            out: dict[str, Any] = {}
            for k in v:
                if not isinstance(k, str):
                    raise ObservationError("a mapping key is not a string")
                out[k] = walk(v[k], depth + 1)
            return dict(sorted(out.items()))
        if isinstance(v, (list, tuple)):
            return [walk(item, depth + 1) for item in v]
        if isinstance(v, (set, frozenset)):
            items = [walk(item, depth + 1) for item in v]
            return sorted(items, key=lambda i: json.dumps(i, sort_keys=True))
        raise ObservationError(f"an unsupported type {type(v).__name__}")

    return walk(value, 0)


def encode(value: Any, *, max_items: int = MAX_ITEMS) -> bytes:
    return json.dumps(
        canonical(value, max_items=max_items), sort_keys=True, separators=(",", ":")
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

    def __post_init__(self) -> None:
        cid: object = self.collector_id
        if not (isinstance(cid, str) and cid):
            raise ObservationError("the collector is not named")
        key: object = self.key
        if not (isinstance(key, bytes) and len(key) >= 16):
            raise ObservationError("the collector key is too short")
        if self.provenance not in PROVENANCES:
            raise ObservationError("an unknown provenance")


@dataclass(frozen=True)
class Observation:
    collector_id: str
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

    def body(self) -> bytes:
        return encode({f.name: getattr(self, f.name) for f in fields(self) if f.name != "mac"})


def _mac(key: bytes, body: bytes) -> str:
    return hmac.new(key, _DOMAIN + body, hashlib.sha256).hexdigest()


def authentic(o: Any, trust: CollectorTrust) -> bool:
    if not isinstance(o, Observation) or o.collector_id != trust.collector_id:
        return False
    try:
        body = o.body()
    except ObservationError:
        return False
    mac: object = o.mac
    return isinstance(mac, str) and hmac.compare_digest(mac, _mac(trust.key, body))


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

    def __init__(self, trust: CollectorTrust, binding: Binding, clock: Callable[[], int]) -> None:
        self._trust, self._binding, self._clock = trust, binding, clock
        self._seq = 0
        self._invocations: set[str] = set()
        self._sealed = False
        self.stream: list[Observation] = []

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
    ) -> Observation:
        if self._sealed:
            raise ObservationError("the stream is sealed")
        if kind not in KINDS or kind == "seal" or status not in STATUSES:
            raise ObservationError("an unknown kind or status")
        if not invocation_id or invocation_id in self._invocations:
            raise ObservationError(f"invocation {invocation_id!r} is reused or unnamed")
        self._invocations.add(invocation_id)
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
        operation: str,
        record_len: Callable[[], int],
        action: Callable[[], Mapping[str, Any]],
        refusals: tuple[type[BaseException], ...],
    ) -> Observation:
        """Observe ONE actual operation from the collection path: the record
        positions around it, its start and completion, and its status as it
        happened (refused by an expected refusal, admitted with the facts
        the action returns, unknown on anything else -- which is recorded
        and then raised, never swallowed)."""
        before, started = record_len(), self._clock()
        try:
            facts = dict(action())
        except refusals as exc:
            return self.observe(
                "operation",
                invocation_id=invocation_id,
                status="refused",
                instance_id=instance_id,
                slot_id=slot_id,
                operation=operation,
                record_before=before,
                record_after=record_len(),
                payload={"refusal": type(exc).__name__},
                started_ns=started,
            )
        except Exception as exc:
            self.observe(
                "operation",
                invocation_id=invocation_id,
                status="unknown",
                instance_id=instance_id,
                slot_id=slot_id,
                operation=operation,
                record_before=before,
                record_after=record_len(),
                payload={"error": type(exc).__name__},
                started_ns=started,
            )
            raise
        return self.observe(
            "operation",
            invocation_id=invocation_id,
            status="admitted",
            instance_id=instance_id,
            slot_id=slot_id,
            operation=operation,
            record_before=before,
            record_after=record_len(),
            payload=facts,
            started_ns=started,
        )

    def seal(self) -> Observation:
        if self._sealed:
            raise ObservationError("the stream is already sealed")
        count = len(self.stream)
        now = self._clock()
        obs = self._append(
            "seal", f"seal:{self._trust.collector_id}", "", "", "", "completed",
            now, now, 0, 0, {"count": count},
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
            "payload": MappingProxyType(canonical(payload)),
            "mac": "",
        }
        unsigned = Observation(**fields_)
        obs = Observation(**{**fields_, "mac": _mac(self._trust.key, unsigned.body())})
        self._seq += 1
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
) -> StreamCheck:
    """The collector's stream checked BEFORE any observation is used:
    every observation authentic and bound to this run, environment,
    configuration, approved spec and record; seq numbers unique and
    contiguous up to ONE seal that counts them (a removed or added
    observation is detected); invocations never reused; start times in
    stream order; record positions within the record."""
    contrary: list[str] = []
    missing: list[str] = []
    if trust is None:
        return StreamCheck((), ("no trusted collector: the observations cannot be verified",), ())
    items = list(observations)
    good: list[Observation] = []
    for i, o in enumerate(items):
        if not isinstance(o, Observation):
            contrary.append(f"item {i} is not an observation")
            continue
        if not authentic(o, trust):
            contrary.append(f"observation {o.seq!r}: not authenticated by the trusted collector")
            continue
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
    seqs = [o.seq for o in good]
    doubled = {s for s in seqs if seqs.count(s) > 1}
    contrary.extend(f"observation seq {s} is present more than once" for s in sorted(doubled))
    good = [o for o in good if o.seq not in doubled]
    invocations = [o.invocation_id for o in good]
    reused = {i for i in invocations if invocations.count(i) > 1}
    contrary.extend(f"invocation {i} is reused" for i in sorted(reused))
    good = sorted((o for o in good if o.invocation_id not in reused), key=lambda o: o.seq)
    seals = [o for o in good if o.kind == "seal"]
    body = [o for o in good if o.kind != "seal"]
    if len(seals) != 1:
        missing.append("the observation stream is not sealed exactly once")
    else:
        (seal,) = seals
        if seal.payload.get("count") != len(body) or seal.seq != len(body):
            missing.append("the observation stream is incomplete (its seal does not count it)")
    if [o.seq for o in good] != list(range(len(good))):
        missing.append("the observation stream has a gap")
    for a, b in itertools.pairwise(body):
        if b.started_ns < a.started_ns:
            contrary.append(f"observation {b.seq} starts before observation {a.seq}")
    return StreamCheck(tuple(contrary), tuple(missing), tuple(body))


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
    given order and sealed again with the collector key -- the stream a
    compromised collector could produce; used to show that the CONTRACT,
    not only the stream's integrity, refuses removed, added or reordered
    evidence."""
    items = list(observations)
    seals = [o for o in items if o.kind == "seal"]
    if not seals:
        raise ObservationError("no seal to reuse")
    body = [o for o in items if o.kind != "seal"]
    out = [resign(o, trust, seq=n) for n, o in enumerate(body)]
    out.append(resign(seals[-1], trust, seq=len(body), payload={"count": len(body)}))
    return tuple(out)
