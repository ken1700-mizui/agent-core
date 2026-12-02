"""D67 (D66-10 A, provisional): admission probes authorized BEFORE the run.

Every admission probe of an E-6 run is named in the APPROVED RunSpec, inside
the manifest entry of the receipt whose case makes it (``"probes"``): its id,
phase, operation, expected outcome (refused or admitted), maximum count, the
stop episode it targets, the side effects it may have and -- only when it
may create a reservation -- the finite allocation slots (approved receipt
ids, each listed in the manifest as ``reservation_only``) it may use.

``AuthorizedProber`` wraps the admission prober: a probe that is not
authorized, or over its count, is never made; an admission may only use an
approved, unused slot; the record position before and after each probe is
kept. ``judge_probes`` re-checks everything against the authenticated main
record: an unexpected admission FAILS, a reservation of an unapproved
receipt (a self-authorized expansion of the population) FAILS, a slot used
twice FAILS, a slot's attempt must be its approved one.

KNOWN LIMIT (fail closed): ``accept_e6`` (D67-A) still requires an execution
for every approved receipt; an allocation slot is not one, so a run that
approves slots stays UNCONFIRMED there until the shared reconciliation
recognises slots (an owner decision on the next shared correction).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from support.e6_cases import Probe
from support.e6_evidence import FAIL, PASS, UNCONFIRMED, Verdict

PHASES = frozenset({"during_stop", "after_restart", "after_confirmation"})
OPERATIONS = frozenset({"reserve", "register", "started", "release"})
EXPECTS = frozenset({"refused", "admitted"})
SIDE_EFFECTS = frozenset({"none", "reservation"})
_KEYS = frozenset(
    {
        "probe_id",
        "phase",
        "operation",
        "expect",
        "max_count",
        "target_episode",
        "side_effects",
        "slots",
    }
)


class ProbeAuthorizationError(Exception):
    pass


@dataclass(frozen=True)
class ProbeAuthorization:
    receipt: str  # the receipt whose case makes the probe
    probe_id: str
    phase: str
    operation: str
    expect: str
    max_count: int
    target_episode: str  # "stop": the receipt's unconfirmed stop episode
    side_effects: str
    slots: tuple[str, ...]


@dataclass(frozen=True)
class ProbeRecord:
    receipt: str
    probe_id: str
    operation: str
    before: int  # main-record events when the probe was made
    after: int  # ... and when it returned
    invocation: str
    refused: bool
    slot: str | None


def _str(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def authorizations(
    receipts: Mapping[str, Mapping[str, Any]],
) -> dict[str, tuple[ProbeAuthorization, ...]]:
    """Every probe authorization of the approved manifest, strictly read
    (``ProbeAuthorizationError`` on anything malformed)."""
    found: dict[str, tuple[ProbeAuthorization, ...]] = {}
    slot_owner: dict[str, str] = {}
    for receipt, entry in receipts.items():
        docs = entry.get("probes", ())
        if not isinstance(docs, (list, tuple)):
            raise ProbeAuthorizationError(f"{receipt}: probes is not a list")
        auths = []
        for doc in docs:
            if not isinstance(doc, Mapping) or set(doc) != _KEYS:
                raise ProbeAuthorizationError(f"{receipt}: a probe is not exactly {sorted(_KEYS)}")
            count = doc["max_count"]
            slots = doc["slots"]
            if not (
                _str(doc["probe_id"])
                and doc["phase"] in PHASES
                and doc["operation"] in OPERATIONS
                and doc["expect"] in EXPECTS
                and isinstance(count, int)
                and not isinstance(count, bool)
                and 1 <= count <= 64
                and doc["target_episode"] == "stop"
                and doc["side_effects"] in SIDE_EFFECTS
                and isinstance(slots, (list, tuple))
                and all(_str(s) for s in slots)
            ):
                raise ProbeAuthorizationError(
                    f"{receipt}: probe {doc.get('probe_id')!r} is malformed"
                )
            if doc["expect"] == "admitted" and doc["side_effects"] == "reservation":
                if len(slots) != count:
                    raise ProbeAuthorizationError(f"{receipt}: one approved slot per admission")
            elif slots:
                raise ProbeAuthorizationError(f"{receipt}: slots without an approved admission")
            for slot in slots:
                slot_entry = receipts.get(slot)
                if slot_entry is None or slot_entry.get("expect") != "reservation_only":
                    raise ProbeAuthorizationError(f"{slot}: not an approved reservation-only slot")
                if slot in slot_owner:
                    raise ProbeAuthorizationError(f"{slot}: a slot approved twice")
                slot_owner[slot] = receipt
            auths.append(
                ProbeAuthorization(
                    receipt,
                    str(doc["probe_id"]),
                    str(doc["phase"]),
                    str(doc["operation"]),
                    str(doc["expect"]),
                    int(count),
                    "stop",
                    str(doc["side_effects"]),
                    tuple(str(s) for s in slots),
                )
            )
        ids = [a.probe_id for a in auths]
        if len(set(ids)) != len(ids):
            raise ProbeAuthorizationError(f"{receipt}: a probe id twice")
        if auths:
            found[receipt] = tuple(auths)
    return found


@dataclass
class AuthorizedProber:
    """The admission prober as the approved plan allows it, and no more."""

    inner: Any
    receipt: str
    auths: tuple[ProbeAuthorization, ...]
    records: list[ProbeRecord]
    used_slots: set[str] = field(default_factory=set)
    counts: Counter[str] = field(default_factory=Counter)

    def probe(self, operation: str) -> Probe:
        auth = next(
            (
                a
                for a in self.auths
                if a.operation == operation and self.counts[a.probe_id] < a.max_count
            ),
            None,
        )
        if auth is None:
            raise ProbeAuthorizationError(
                f"a {operation} probe of {self.receipt} is not authorized"
            )
        slot = None
        if auth.side_effects == "reservation":
            slot = next((s for s in auth.slots if s not in self.used_slots), None)
            if slot is None:
                raise ProbeAuthorizationError(f"no approved slot left for {auth.probe_id}")
        self.counts[auth.probe_id] += 1
        before = int(self.inner.head())
        made: Probe = self.inner.probe(operation, slot=slot)
        after = int(self.inner.head())
        if slot is not None and not made.refused:
            self.used_slots.add(slot)
        self.records.append(
            ProbeRecord(
                self.receipt,
                auth.probe_id,
                operation,
                before,
                after,
                made.invocation,
                made.refused,
                slot if not made.refused else None,
            )
        )
        return made


def _new_receipts(events: Sequence[Mapping[str, Any]], lo: int, hi: int) -> set[str]:
    """Receipts that first appear in the record within [lo, hi)."""
    seen = {str(e.get("receipt_id")) for e in events[:lo] if e.get("receipt_id")}
    return {
        str(e.get("receipt_id"))
        for e in events[lo:hi]
        if e.get("receipt_id") and str(e.get("receipt_id")) not in seen
    }


def judge_probes(
    receipts: Mapping[str, Mapping[str, Any]],
    records: Sequence[ProbeRecord],
    events: Sequence[Mapping[str, Any]],
) -> Verdict:
    """Every probe against its prior authorization and the authenticated
    main record. Contrary evidence FAILS; an authorization that cannot be
    read FAILS (nothing is authorized then)."""
    try:
        by_receipt = authorizations(receipts)
    except ProbeAuthorizationError as exc:
        return Verdict(FAIL, (str(exc),))
    reasons: list[str] = []
    missing: list[str] = []
    counts: Counter[tuple[str, str]] = Counter()
    slots_used: Counter[str] = Counter()
    for r in records:
        auth = next((a for a in by_receipt.get(r.receipt, ()) if a.probe_id == r.probe_id), None)
        if auth is None or auth.operation != r.operation:
            reasons.append(f"{r.receipt}/{r.probe_id}: not an authorized probe")
            continue
        counts[(r.receipt, r.probe_id)] += 1
        if not 0 <= r.before <= r.after <= len(events):
            reasons.append(
                f"{r.probe_id}: record positions {r.before}..{r.after} are not of this record"
            )
            continue
        new = _new_receipts(events, r.before, r.after)
        if r.refused:
            if auth.expect == "admitted":
                reasons.append(f"{r.probe_id}: refused although its admission was expected")
            if new:
                reasons.append(f"{r.probe_id}: refused, yet {sorted(new)} appeared")
            continue
        if auth.expect == "refused":
            reasons.append(f"{r.probe_id}: new work was admitted")
        if r.slot is None or r.slot not in auth.slots:
            reasons.append(f"{r.probe_id}: an admission outside the approved slots")
            continue
        slots_used[r.slot] += 1
        if new != {r.slot}:
            reasons.append(f"{r.probe_id}: the admission is not exactly its slot in the record")
        approved_attempt = receipts[r.slot].get("attempt_id")
        reasons.extend(
            f"{r.slot}: not its approved attempt"
            for e in events
            if e.get("receipt_id") == r.slot
            and e.get("kind") == "register"
            and e.get("attempt_id") != approved_attempt
        )
    for (receipt, probe_id), n in counts.items():
        auth = next(a for a in by_receipt[receipt] if a.probe_id == probe_id)
        if n > auth.max_count:
            reasons.append(f"{probe_id}: {n} probes, more than the approved {auth.max_count}")
    reasons.extend(f"{s}: an approved slot used {n} times" for s, n in slots_used.items() if n > 1)
    if not records and by_receipt:
        missing.append("no authorized probe was made")
    if reasons:
        return Verdict(FAIL, tuple(reasons + missing))
    if missing:
        return Verdict(UNCONFIRMED, tuple(missing))
    return Verdict(PASS)


def record_window(entries: Sequence[Mapping[str, Any]], lo: int, hi: int) -> dict[str, list[str]]:
    """D70: what the main record shows in [lo, hi) -- the receipts that
    first appear there, the side effects they made (``reservation`` for a
    reserve, ``receipt`` for a registration) and the receipts whose
    reservation ended there. Read by the collection path itself, never
    taken from the approved slot."""
    seen = {str(e.get("receipt_id")) for e in entries[:lo] if e.get("receipt_id")}
    created: list[str] = []
    effects: set[str] = set()
    ended: list[str] = []
    for e in entries[lo:hi]:
        receipt = e.get("receipt_id")
        if not receipt:
            continue
        receipt = str(receipt)
        if receipt not in seen:
            seen.add(receipt)
            created.append(receipt)
        if receipt in created:
            if e.get("kind") == "reserve":
                effects.add("reservation")
            elif e.get("kind") == "register":
                effects.add("receipt")
        ending = e.get("kind") == "unreserve" or (
            e.get("kind") in ("state", "reserve_state")
            and e.get("state") in ("RELEASED", "EXPIRED_UNSEEN", "KILLED")
        )
        if ending and receipt not in ended:
            ended.append(receipt)
    return {"created": created, "effects": sorted(effects), "ended": ended}


@dataclass
class AllocationProber:
    """D68, D70 (D69-02): admission probes only through the APPROVED
    allocation slots of the probing instance. Each probe consumes the next
    unused slot of its operation and passes the slot's pre-approved receipt
    id; the TRUSTED collector observes the actual call -- the record
    positions around it, its status as it happened, the receipt and the
    side effects the record shows (``window`` of the inner prober). No slot
    left: the probe is never made. ``accept_e6`` re-derives every link from
    the authenticated record and the observation's phase from the record."""

    inner: Any
    run_id: str
    slots: tuple[Any, ...]  # e6_evidence.Allocation, receipt-bound, of this instance
    collector: Any  # e6_observations.TrustedCollector
    used: set[str] = field(default_factory=set)
    admitted: list[Any] = field(default_factory=list)  # the admitted observations
    # D74 (D73-01): the controlled boundary (when the world has one) and the
    # record-derived phase NOW; each probe is authorized there before it runs
    monitor: Any = None
    phase_now: Any = None

    def head(self) -> int:
        return int(self.inner.head())

    def window(self, lo: int, hi: int) -> dict[str, list[str]]:
        return dict(self.inner.window(lo, hi))

    def probe(self, operation: str, slot: str | None = None) -> Probe:
        alloc = next(
            (a for a in self.slots if a.operation == operation and a.slot_id not in self.used),
            None,
        )
        if alloc is None:
            raise ProbeAuthorizationError(
                f"not authorized: no approved {operation} slot left, not made"
            )
        if self.monitor is None:  # D76 (D75-C 01d): never an unmonitored dispatch
            raise ProbeAuthorizationError(
                f"not authorized: no controlled dispatch boundary for {operation}, not made"
            )
        from support.e6_observations import DispatchAuthorization

        auth = DispatchAuthorization(
            f"inv-{alloc.slot_id}", alloc.operation, self.monitor.plan_for(alloc.operation),
            alloc.phase, self.phase_now, {0: str(alloc.bind_value)},
        )  # fmt: skip
        # D76 (D75C-04): the observation's capacity is reserved BEFORE the
        # dispatch -- a full stream refuses here, before any side effect
        self.collector.reserve(f"inv-{alloc.slot_id}")
        self.used.add(alloc.slot_id)
        before = self.head()
        common = {
            "invocation_id": f"inv-{alloc.slot_id}",
            "instance_id": alloc.instance_id,
            "slot_id": alloc.slot_id,
            "operation": operation,
            "record_before": before,
        }
        try:
            with self.monitor.authorized(auth):
                made: Probe = self.inner.probe(operation, slot=alloc.bind_value)
        except Exception as exc:
            if auth.refused:  # refused AT the boundary: nothing ran
                self.collector.observe(
                    "operation",
                    status="refused",
                    record_after=self.head(),
                    payload={
                        "refusal": "DispatchRefusedError",
                        "dispatched": [list(e) for e in auth.events],
                        "refused_at_boundary": [list(r) for r in auth.refused],
                    },
                    reserved=True,
                    **common,
                )
                raise
            self.collector.observe(
                "operation",
                status="unknown",
                record_after=self.head(),
                payload={"error": type(exc).__name__},
                reserved=True,
                **common,
            )
            raise
        after = self.head()
        if made.refused:
            self.collector.observe(
                "operation",
                status="refused",
                record_after=after,
                payload={
                    "refusal": "refused",
                    "side_effects": self.window(before, after)["effects"],
                },
                reserved=True,
                **common,
            )
            return made
        seen = self.window(before, after)
        created = seen["created"][0] if len(seen["created"]) == 1 else None
        obs = self.collector.observe(
            "operation",
            status="admitted",
            record_after=after,
            payload={
                "receipt": created,
                "episode": created,
                "side_effects": seen["effects"],
                "evidence": ["record_positions"],
            },
            reserved=True,
            **common,
        )
        self.admitted.append(obs)
        return made
