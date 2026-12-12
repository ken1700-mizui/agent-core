"""G06c (pre-3a): the fixes of P121's findings.

docs/reviews/G06C_P121_FIXES.md. MEDIUM 1 (G04b): one next-month hold per call.
MEDIUM 2 (G06): an attempt_id is unique in the gate; revocation closes every open
connection and lists every attempt. LOW (G05): the strict path grammar, the
credential header allow list and value bound, the normalised inspector, the body
rules (application/json only, identity only, no body on GET/HEAD/DELETE) and the
egress import allow list. INFO (G06): every transport exception ends the attempt,
a failure after bytes may have gone is OUTCOME_UNKNOWN, a PEP instance id is used
once. P121's probes are here with their claims as asserts. Fakes only; no socket.
"""

from __future__ import annotations

import ast
import json
import random
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from agent_core.spend.errors import SpendConflictError, SpendRefusedError, SpendStoreError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.month import next_month_holds
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.types import Allocate, HoldNextMonth, SignedEntry, idempotency_key
from agent_core_egress.destination import (
    DataLabel,
    DataPolicy,
    Deployment,
    Destination,
    PolicyStatus,
    Purpose,
)
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.gate import AttemptState, Receipt, ReceiptState, SendGate
from agent_core_egress.inspector import FinalEgressInspector
from agent_core_egress.request import CanonicalRequest, Credential, build_http11, canonicalize
from agent_core_egress.transport import TransportFailedError
from pre3a_support.egress_fakes import FakeClock, FakeConnection, FakePepInstances, FakeTransport
from pre3a_support.gate_requests import KEY as SEAL_KEY
from pre3a_support.gate_requests import SEALED, registry, sealed
from pre3a_support.spend_fakes import FakeSpendStore

REPO_ROOT = Path(__file__).resolve().parents[2]
S = AttemptState

# ------------------------------------------------------------------ helpers (as in G04b, G05, G06)

DEC = "2026-12"
JAN = "2027-01"
FEB = "2027-02"


def _ledger() -> tuple[SpendLedger, FakeSpendStore]:
    store = FakeSpendStore()
    return SpendLedger(
        store=store,
        signer=HmacSha256Signer(key=b"k" * 32, key_id="spend-1"),
        start=LedgerStart.first(),
    ), store


def _open(ledger: SpendLedger, month: str, amount: int = 1000, cap: int = 1000) -> None:
    ledger.open_envelope(
        envelope_id=f"env-a-{month}", env_id="env-a", month=month, amount=amount, monthly_cap=cap
    )


def _alloc(ledger: SpendLedger, n: int, amount_max: int, month: str = DEC) -> None:
    ledger.allocate(
        alloc_id=f"alloc-{n}",
        run_plan_id=f"plan-{n}",
        run_id=f"run-{n}",
        env_id="env-a",
        month=month,
        amount_max=amount_max,
    )


def _hold(
    ledger: SpendLedger, hold_id: str, alloc: str, month: str, amount: int, call_id: str
) -> SignedEntry:
    return ledger.hold_next_month(
        hold_id=hold_id, alloc_id=alloc, month=month, call_id=call_id, amount=amount
    )


def _base() -> SpendLedger:
    ledger, _ = _ledger()
    _open(ledger, DEC)
    _alloc(ledger, 1, 300)
    return ledger


KEY = b"k" * 32
CANARY = "CANARY-7f3a91c2"
JSON = "application/json"
T0 = datetime(2026, 12, 1, tzinfo=UTC)


def _dest(**kw: Any) -> Destination:
    base: dict[str, Any] = {
        "destination_id": "fake-model",
        "purpose": Purpose.MODEL,
        "deployment": Deployment.LOCAL,
        "scheme": "https",
        "host": "fake.local.test",
        "port": 8443,
        "allowed_methods": frozenset({"POST", "GET"}),
        "allowed_paths": ("/v1/messages", "/v1/files/*"),
        "allowed_headers": frozenset({"accept", "x-request-tag", "anthropic-version"}),
        "allowed_labels": frozenset({DataLabel.PUBLIC, DataLabel.INTERNAL}),
        "credential_header": "x-api-key",
        "data_policy": DataPolicy(
            status=PolicyStatus.VERIFIED,
            verified_at=T0,
            expires_at=T0 + timedelta(days=90),
            evidence_ref="doc://policy-review-1",
            reviewer="owner",
        ),
        "max_request_bytes": 4096,
        "max_header_count": 8,
        "max_header_bytes": 256,
        "max_query_bytes": 128,
    }
    base.update(kw)
    return Destination(**base)


def _loose() -> Destination:
    return _dest(max_header_bytes=4096, max_query_bytes=4096)


def _jbody(text: str) -> bytes:
    return json.dumps({"t": text}).encode()


def _raw(dest: Destination, **kw: Any) -> CanonicalRequest:
    """A CanonicalRequest made directly, without the structural checks."""
    base: dict[str, Any] = {
        "destination_id": dest.destination_id,
        "scheme": dest.scheme,
        "host": dest.host,
        "port": dest.port,
        "method": "GET",
        "path": "/v1/messages",
    }
    base.update(kw)
    return CanonicalRequest(**base)


PEP = "pep-1"
DEST = "fake-model"
MARGIN = 0.5


def _receipt(n: int, **kw: Any) -> Receipt:
    base: dict[str, Any] = {
        "receipt_id": f"rcpt-{n}",
        "permit_id": f"permit-{n}",
        "attempt_id": f"att-{n}",
        "pep_instance_id": PEP,
        "revocation_gen": 7,
        "expires_mono": 1100.0,
        "approval_expires_mono": 1200.0,
        "request_hash": SEALED.request_hash,  # G12: the Receipt names its request
        "destination_id": SEALED.request.destination_id,
    }
    base.update(kw)
    return Receipt(**base)


def _gate(**kw: Any) -> tuple[SendGate, FakeTransport, FakeClock]:
    transport = FakeTransport()
    clock = FakeClock()
    args: dict[str, Any] = {
        "pep_instance_id": PEP,
        "revocation_gen": 7,
        "clock": clock,
        "transport": transport,
        "margin": MARGIN,
        "instances": FakePepInstances(),
        "registry": registry(),  # G12: the gate builds the bytes itself
        "key": SEAL_KEY,
    }
    args.update(kw)
    gate = SendGate(**args)
    gate.grant_lease(3.0)
    return gate, transport, clock


def _alloc_body(ledger: Any, alloc_id: str) -> Allocate:
    a = ledger.state().allocation(alloc_id)
    return Allocate(
        alloc_id=a.alloc_id,
        run_plan_id=a.run_plan_id,
        run_id=a.run_id,
        env_id=a.env_id,
        month=a.month,
        amount_max=a.amount_max,
    )


def _write(ledger: Any, b: HoldNextMonth) -> Any:
    return ledger.hold_next_month(
        hold_id=b.hold_id, alloc_id=b.alloc_id, month=b.month, call_id=b.call_id, amount=b.amount
    )


# ================================================================== MEDIUM 1 (G04b)


def test_two_calls_of_one_allocation_each_hold_the_next_month() -> None:
    """P121 item 6: the second call of the same ALLOCATE writes its own hold."""
    ledger = _base()
    alloc = _alloc_body(ledger, "alloc-1")
    for call in ("call-1", "call-2"):
        for b in next_month_holds(alloc, call_id=call, months=(DEC, JAN), max_cost=100):
            _write(ledger, b)
    st = ledger.state()
    assert st.month_usage(JAN) == 200
    assert sorted(h.hold_id for h in st.holds()) == [f"hold-call-1-{JAN}", f"hold-call-2-{JAN}"]
    ledger.settle_hold(hold_id=f"hold-call-1-{JAN}", settle_id="s-1", kept=0)
    assert ledger.state().month_usage(JAN) == 100  # only call-1's hold was released
    (b3,) = next_month_holds(alloc, call_id="call-3", months=(DEC, JAN), max_cost=100)
    _write(ledger, b3)
    assert ledger.state().month_usage(JAN) == 200


def test_the_hold_key_is_allocation_month_and_call() -> None:
    b = HoldNextMonth(hold_id="h-1", alloc_id="alloc:1", month=JAN, call_id="c.1_x-2", amount=1)
    assert idempotency_key(b) == "hold:alloc:1:2027-01:c.1_x-2"
    longest = HoldNextMonth(
        hold_id="h-1", alloc_id="a" * 128, month=JAN, call_id="c" * 56, amount=1
    )
    assert len(idempotency_key(longest)) == 198


@pytest.mark.parametrize("call_id", ["c:1", "c" * 57, "", "-c", "c/1", "c 1"])
def test_a_call_id_cannot_make_the_key_ambiguous(call_id: str) -> None:
    with pytest.raises(ValidationError):
        HoldNextMonth(hold_id="h-1", alloc_id="alloc-1", month=JAN, call_id=call_id, amount=1)


def test_one_hold_id_is_one_hold() -> None:
    """P121 one-to-one edges: a hold id names one hold, whatever the allocation."""
    ledger, _ = _ledger()
    _open(ledger, DEC)
    _alloc(ledger, 1, 300)
    _alloc(ledger, 2, 300)
    _hold(ledger, "h-1", "alloc-1", JAN, 100, call_id="call-1")
    for alloc, month, call in (("alloc-2", JAN, "call-2"), ("alloc-1", FEB, "call-1")):
        with pytest.raises(SpendRefusedError) as exc:
            _hold(ledger, "h-1", alloc, month, 100, call_id=call)
        assert exc.value.reason == "HOLD_ID_EXISTS"
    st = ledger.state()
    assert [(h.hold_id, h.alloc_id, h.month, h.usage) for h in st.holds()] == [
        ("h-1", "alloc-1", JAN, 100)
    ]


def test_the_state_refuses_a_second_hold_of_the_same_call() -> None:
    ledger = _base()
    _hold(ledger, "h-1", "alloc-1", JAN, 10, call_id="call-1")
    again = HoldNextMonth(hold_id="h-2", alloc_id="alloc-1", month=JAN, call_id="call-1", amount=10)
    with pytest.raises(SpendRefusedError) as exc:
        ledger.state().check(again)
    assert exc.value.reason == "HOLD_EXISTS"
    with pytest.raises(SpendConflictError):
        _write(ledger, again)


def test_the_ledger_writes_the_call_it_was_given() -> None:
    ledger = _base()
    entry = _hold(ledger, "h-1", "alloc-1", JAN, 10, call_id="call-9")
    assert isinstance(entry.body, HoldNextMonth)
    assert entry.body.call_id == "call-9"
    assert entry.idempotency_key == "hold:alloc-1:2027-01:call-9"


def test_a_hold_that_cannot_be_written_raises_so_nothing_is_sent() -> None:
    ledger, store = _ledger()
    _open(ledger, DEC)
    _alloc(ledger, 1, 300)
    store.append_faults.append("fail")
    with pytest.raises(SpendStoreError):
        _hold(ledger, "h-1", "alloc-1", JAN, 10, call_id="call-1")
    assert list(ledger.state().holds()) == []


# ================================================================== MEDIUM 2 (G06)


def _writes_after(transport: FakeTransport, mark: int) -> int:
    return sum(1 for e in transport.events[mark:] if e[0] == "write")


def _opens(transport: FakeTransport) -> int:
    return sum(1 for e in transport.events if e[0] == "open")


def test_a_second_receipt_with_the_same_attempt_id_is_refused() -> None:
    """P121 item 3: the probe's second Receipt is now refused at the gate's door."""
    gate, transport, _ = _gate()
    gate.accept_receipt(_receipt(1, attempt_id="att-X", permit_id="permit-X"))
    with pytest.raises(EgressRefusedError) as exc:
        gate.accept_receipt(_receipt(2, attempt_id="att-X", permit_id="permit-X"))
    assert exc.value.reason == "ATTEMPT_EXISTS"
    with pytest.raises(KeyError):
        gate.receipt_state("rcpt-2")
    refused = gate.begin("rcpt-2", SEALED)
    assert (refused.state, refused.reason) == (S.ABORTED_BEFORE_DISPATCH, "UNKNOWN_RECEIPT")
    gate.accept_receipt(_receipt(2))  # the refused Receipt left nothing behind
    assert gate.begin("rcpt-1", SEALED).state is S.DISPATCH_STARTED
    assert _opens(transport) == 1
    assert gate.dispatch("att-X").receipt_id == "rcpt-1"


def _two_with_one_attempt() -> tuple[SendGate, FakeTransport, Any, Any]:
    """White box: a duplicate attempt_id gets past the door (as if the door's check
    were missing), so the revocation side is tested on its own."""
    gate, transport, _ = _gate()
    gate.accept_receipt(_receipt(1, attempt_id="att-X"))
    gate._attempts.clear()  # white box: simulate a missed door check
    gate.accept_receipt(_receipt(2, attempt_id="att-X"))
    transport.write_scripts.extend([[3], [3]])
    d1 = gate.begin("rcpt-1", SEALED)
    assert d1.step() is False
    d2 = gate.begin("rcpt-2", SEALED)
    assert d2.step() is False
    return gate, transport, d1, d2


def test_revocation_closes_every_open_connection_even_with_one_attempt_id() -> None:
    gate, transport, d1, d2 = _two_with_one_attempt()
    ack = gate.revoke(8)
    assert all(c.closed for c in transport.connections)
    assert ack.started_before == ("att-X", "att-X")
    assert (d1.state, d2.state) == (S.OUTCOME_UNKNOWN, S.OUTCOME_UNKNOWN)
    mark = len(transport.events)
    assert d1.step() is True
    assert d2.step() is True
    assert _writes_after(transport, mark) == 0


def test_every_failed_close_is_in_the_ack() -> None:
    gate, transport, d1, d2 = _two_with_one_attempt()

    def fail_close(conn: Any) -> None:
        raise TransportFailedError("FAKE_CLOSE")

    transport.on_close = fail_close
    ack = gate.revoke(8)
    assert ack.close_failed == ("att-X", "att-X")
    assert d1.close_failed
    assert d2.close_failed


def test_a_close_that_raises_any_error_is_reported() -> None:
    gate, transport, _ = _gate()
    gate.accept_receipt(_receipt(1))
    transport.write_scripts.append([3])
    d = gate.begin("rcpt-1", SEALED)
    d.step()

    def os_error(conn: Any) -> None:
        raise OSError("fake close error")

    transport.on_close = os_error
    ack = gate.revoke(8)
    assert ack.close_failed == ("att-1",)
    assert d.state is S.OUTCOME_UNKNOWN
    assert isinstance(d.close_error, OSError)


def test_a_dispatch_the_revocation_missed_writes_nothing_after_the_ack() -> None:
    """The S16 kill route (white box): if a started dispatch were missing from the
    gate's list, revocation could not close it; the re-check on every write must
    still stop it, so no byte goes out after the acknowledgement."""
    gate, transport, _ = _gate()
    gate.accept_receipt(_receipt(1))
    transport.write_scripts.append([3, 3, 3])
    d = gate.begin("rcpt-1", SEALED)
    assert d.step() is False
    gate._started.clear()  # white box: simulate a dispatch the revocation misses
    ack = gate.revoke(8)
    assert ack.started_before == ()
    assert not transport.connections[0].closed
    mark = len(transport.events)
    assert d.step() is True
    assert _writes_after(transport, mark) == 0
    assert (d.state, d.reason) == (S.OUTCOME_UNKNOWN, "REVOKED_GEN")
    assert transport.connections[0].closed


OPS = (
    *("accept", "accept", "begin", "begin", "step", "step", "step"),
    *("revoke", "clock", "lease", "stop"),
)


def _tag(d: Any, label: object) -> None:
    """Mark the dispatch's connection with its Receipt's generation."""
    conn = d.connection
    assert isinstance(conn, FakeConnection)
    assert d.receipt is not None
    conn.context = (label, d.receipt.revocation_gen)


def _old_writes(transport: FakeTransport, mark: int, gen: int) -> int:
    """Writes since ``mark`` by connections of a generation older than ``gen``."""
    return sum(
        1
        for kind, ctx, _n in transport.events[mark:]
        if kind == "write" and isinstance(ctx, tuple) and ctx[1] < gen
    )


def _random_run(seed: int, collide: bool) -> tuple[int, int, int, int, int]:
    """P121's random single-thread orders of accept/begin/step/revoke/clock/lease/stop.
    Returns (writes after an ack by older-generation dispatches, receipts opened twice,
    begins accepted on a non-ISSUED receipt, started attempts missing from every ack,
    Receipts refused for a repeated attempt_id)."""
    rnd = random.Random(seed)  # noqa: S311 - a reproducible test sequence, not a secret
    gate, transport, clock = _gate()
    gen = 7
    n = 0
    live: list[Any] = []
    reuse_accepted = late_writes = refused = 0
    acked: list[str] = []
    started: list[str] = []
    reasons: set[str] = set()
    for _ in range(200):
        op = rnd.choice(OPS)
        if op == "accept":
            n += 1
            att = f"att-{rnd.randint(1, 3)}" if collide else f"att-{n}"
            receipt = _receipt(n, revocation_gen=rnd.choice([gen, gen, gen - 1]), attempt_id=att)
            try:
                gate.accept_receipt(receipt)
            except EgressRefusedError as exc:
                reasons.add(exc.reason)
                refused += 1
                continue
            transport.write_scripts.append(
                [rnd.choice([0, 1, 3, "block", 1000]) for _ in range(rnd.randint(0, 4))]
            )
        elif op == "begin" and n:
            rid = f"rcpt-{rnd.randint(1, n)}"
            try:
                st = gate.receipt_state(rid)
            except KeyError:
                st = None
            d = gate.begin(rid, SEALED)
            if st is not ReceiptState.ISSUED and d.state is not S.ABORTED_BEFORE_DISPATCH:
                reuse_accepted += 1
            if d.connection is not None:
                _tag(d, id(d))
                started.append(d.attempt_id)
                live.append(d)
        elif op == "step" and live:
            d = rnd.choice(live)
            mark = len(transport.events)
            d.step()
            late_writes += _old_writes(transport, mark, gen)
        elif op == "revoke":
            gen += 1
            acked.extend(gate.revoke(gen).started_before)
        elif op == "clock":
            clock.advance(rnd.choice([0.1, 0.5, 1.0]))
        elif op == "lease":
            gate.grant_lease(3.0)
        elif op == "stop":
            if rnd.random() < 0.2:
                gate.stop()
            else:
                gate.resume()
    opened: dict[str, int] = {}
    for d in live:
        opened[d.receipt_id] = opened.get(d.receipt_id, 0) + 1
    twice = sum(1 for v in opened.values() if v > 1)
    acked.extend(gate.revoke(gen + 1).started_before)
    missing = len(set(started) - set(acked))
    assert reasons <= {"ATTEMPT_EXISTS"}
    return late_writes, twice, reuse_accepted, missing, refused


def test_random_orders_keep_the_gate_claims() -> None:
    """P121 item 3 (random orders): no write after an ack by an older generation, no
    receipt opened twice, no reuse; every started attempt is in an ack; with colliding
    attempt ids, the repeats are refused at the door."""
    for collide in (False, True):
        tot = [0, 0, 0, 0, 0]
        for seed in range(150):
            tot = [a + b for a, b in zip(tot, _random_run(seed, collide), strict=True)]
        assert tot[:4] == [0, 0, 0, 0]
        assert (tot[4] > 0) is collide


def test_threads_send_against_revocation() -> None:
    """P121 item 3 (threads): after each ack, no write by an older generation."""
    late = reuse = 0
    long_request = sealed("x" * 2400)  # G12: a request of about 2.5 kB, as WIRE * 40 was
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for r in range(20):
            rnd = random.Random(r)  # noqa: S311 - a reproducible test sequence, not a secret
            gate, transport, _ = _gate(max_write_calls=10_000)
            gen_box = [7]
            lock = threading.Lock()
            acks: list[tuple[int, int]] = []
            start = threading.Barrier(9)
            for i in range(1, 9):
                gate.accept_receipt(_receipt(i, request_hash=long_request.request_hash))
                transport.write_scripts.append([rnd.choice([1, 2, "block"]) for _ in range(4000)])

            def sender(
                i: int,
                gate: SendGate = gate,
                start: threading.Barrier = start,
                lock: threading.Lock = lock,
            ) -> None:
                nonlocal reuse
                start.wait()
                d = gate.begin(f"rcpt-{i}", long_request)
                if d.connection is not None:
                    _tag(d, "s")
                    while not d.step():
                        pass
                if gate.begin(f"rcpt-{i}", long_request).state is not S.ABORTED_BEFORE_DISPATCH:
                    with lock:
                        reuse += 1

            def revoker(
                gate: SendGate = gate,
                transport: FakeTransport = transport,
                gen_box: list[int] = gen_box,
                acks: list[tuple[int, int]] = acks,
                start: threading.Barrier = start,
                rnd: random.Random = rnd,
                lock: threading.Lock = lock,
            ) -> None:
                start.wait()
                for _ in range(3):
                    for _ in range(rnd.randint(0, 20000)):
                        pass
                    with lock:
                        gen_box[0] += 1
                        g = gen_box[0]
                    gate.revoke(g)
                    acks.append((len(transport.events), g))

            ts = [threading.Thread(target=sender, args=(i,)) for i in range(1, 9)]
            ts.append(threading.Thread(target=revoker))
            for t in ts:
                t.start()
            for t in ts:
                t.join(30)
            assert not any(t.is_alive() for t in ts)
            for idx, g in acks:
                late += _old_writes(transport, idx, g)
    finally:
        sys.setswitchinterval(old)
    assert (late, reuse) == (0, 0)


# ================================================================== INFO (G06)


class _OneShot:
    def __init__(self, conn: Any = None, exc: BaseException | None = None) -> None:
        self.conn, self.exc = conn, exc

    def open(self, destination_id: str) -> Any:
        if self.exc is not None:
            raise self.exc
        return self.conn


class _Conn:
    """A connection whose write accepts ``first`` bytes once, then raises ``exc``."""

    def __init__(self, exc: BaseException, first: int = 0) -> None:
        self.exc, self.first = exc, first
        self.calls = 0
        self.closed = False

    def write(self, data: bytes) -> int:
        self.calls += 1
        if self.calls == 1 and self.first:
            return self.first
        raise self.exc

    def close(self) -> None:
        self.closed = True


def _one_shot_gate(transport: Any) -> SendGate:
    gate = SendGate(
        pep_instance_id=PEP,
        revocation_gen=7,
        clock=FakeClock(),
        transport=transport,
        margin=MARGIN,
        instances=FakePepInstances(),
        registry=registry(),
        key=SEAL_KEY,
    )
    gate.grant_lease(3.0)
    gate.accept_receipt(_receipt(1))
    return gate


def test_an_open_that_raises_another_error_is_outcome_unknown() -> None:
    err = OSError("fake open error")
    gate = _one_shot_gate(_OneShot(exc=err))
    d = gate.begin("rcpt-1", SEALED)
    assert (d.state, d.reason, d.error) == (S.OUTCOME_UNKNOWN, "TRANSPORT_ERROR", err)
    assert gate.receipt_state("rcpt-1") is ReceiptState.USED
    assert d.step() is True
    assert gate.revoke(8).started_before == ("att-1",)


@pytest.mark.parametrize("first", [0, 3])
def test_a_write_that_raises_another_error_is_outcome_unknown_and_closed(first: int) -> None:
    err = BrokenPipeError()
    conn = _Conn(err, first)
    gate = _one_shot_gate(_OneShot(conn))
    d = gate.send("rcpt-1", SEALED)
    assert (d.state, d.reason, d.error, d.bytes_sent) == (
        S.OUTCOME_UNKNOWN,
        "TRANSPORT_ERROR",
        err,
        first,
    )
    assert conn.closed
    assert gate.revoke(8).close_failed == ()


def test_an_interrupt_during_a_write_ends_the_attempt_and_is_raised_again() -> None:
    conn = _Conn(KeyboardInterrupt(), 0)
    gate = _one_shot_gate(_OneShot(conn))
    d = gate.begin("rcpt-1", SEALED)
    with pytest.raises(KeyboardInterrupt):
        d.step()
    assert (d.state, d.reason) == (S.OUTCOME_UNKNOWN, "TRANSPORT_ERROR")
    assert isinstance(d.error, KeyboardInterrupt)
    assert conn.closed


@pytest.mark.parametrize(
    ("script", "state", "sent"),
    [
        (["fail"], S.FAILED_DEFINITE, 0),  # nothing accepted and the adapter says so
        (["fail_after_send"], S.OUTCOME_UNKNOWN, 0),  # the adapter does not say so
        ([3, "fail"], S.OUTCOME_UNKNOWN, 3),  # bytes were accepted before
        (["block", "fail"], S.FAILED_DEFINITE, 0),
        ([0, "fail_after_send"], S.OUTCOME_UNKNOWN, 0),
    ],
)
def test_a_failed_write_is_definite_only_when_nothing_was_sent(
    script: list[Any], state: AttemptState, sent: int
) -> None:
    gate, transport, _ = _gate()
    transport.write_scripts.append(script)
    gate.accept_receipt(_receipt(1))
    d = gate.send("rcpt-1", SEALED)
    assert (d.state, d.reason, d.bytes_sent) == (state, "WRITE_FAILED", sent)


def test_an_adapter_that_wrote_and_then_failed_is_outcome_unknown() -> None:
    """P121 item 4: an adapter wrote 5 bytes and then raised TransportFailedError."""

    class _Lying:
        def __init__(self) -> None:
            self.received = bytearray()
            self.closed = False

        def write(self, data: bytes) -> int:
            self.received += data[:5]
            raise TransportFailedError("AFTER_SEND")

        def close(self) -> None:
            self.closed = True

    lying = _Lying()
    gate = _one_shot_gate(_OneShot(lying))
    d = gate.send("rcpt-1", SEALED)
    assert (d.state, d.reason, d.bytes_sent) == (S.OUTCOME_UNKNOWN, "WRITE_FAILED", 0)
    assert len(lying.received) == 5
    assert TransportFailedError("x").nothing_sent is False


def test_an_open_failure_is_still_definite() -> None:
    gate, transport, _ = _gate()
    transport.open_faults.append("fail")
    gate.accept_receipt(_receipt(1))
    d = gate.send("rcpt-1", SEALED)
    assert (d.state, d.reason) == (S.FAILED_DEFINITE, "OPEN_FAILED")


def test_a_pep_instance_id_is_used_once() -> None:
    """P121 item 3 (restart): a new gate with the same pep_instance_id is refused, so an
    old Receipt cannot be sent twice."""
    instances = FakePepInstances()
    transport = FakeTransport()
    old = _receipt(1)
    gate, _, _ = _gate(transport=transport, instances=instances)
    gate.accept_receipt(old)
    assert gate.send("rcpt-1", SEALED).state is S.REQUEST_SENT_POSSIBLY
    for start in (0.0, 1000.0):
        with pytest.raises(EgressRefusedError) as exc:
            SendGate(
                pep_instance_id=PEP,
                revocation_gen=7,
                clock=FakeClock(start),
                transport=transport,
                margin=MARGIN,
                instances=instances,
                registry=registry(),
                key=SEAL_KEY,
            )
        assert exc.value.reason == "PEP_INSTANCE_REUSED"
    other, _, _ = _gate(pep_instance_id="pep-2", transport=transport, instances=instances)
    other.accept_receipt(old)
    d = other.begin("rcpt-1", SEALED)
    assert (d.state, d.reason) == (S.ABORTED_BEFORE_DISPATCH, "PEP_MISMATCH")
    assert _opens(transport) == 1
    assert instances.calls == [PEP, PEP, PEP, "pep-2"]


def test_a_registry_answer_other_than_true_refuses() -> None:
    class _Odd:
        def claim(self, pep_instance_id: str) -> object:
            return "yes"

    with pytest.raises(EgressRefusedError) as exc:
        _gate(instances=_Odd())
    assert exc.value.reason == "PEP_INSTANCE_REUSED"


# ================================================================== LOW: the path grammar


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("/v1/files/a;b", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/..;/b", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/a=b", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/a,b", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/a!b", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/a$b", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/a'b", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/a(b)", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/a*b", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/a+b", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/a&b", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/a@b", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/a:b", "PATH_CHAR_NOT_ALLOWED"),
        ("/v1/files/a%00", "AMBIGUOUS_PATH"),
        ("/v1/files/a%0D%0Ab", "AMBIGUOUS_PATH"),
        ("/v1/files/a%3Fb", "AMBIGUOUS_PATH"),
        ("/v1/files/a%23b", "AMBIGUOUS_PATH"),
        ("/v1/files/%C0%AE%C0%AE/b", "AMBIGUOUS_PATH"),
        ("/v1/files/a%E2%82%AC", "AMBIGUOUS_PATH"),
        ("/v1/files/...", "AMBIGUOUS_PATH"),
        ("/v1/files/a/....", "AMBIGUOUS_PATH"),
        ("/v1/files/", "AMBIGUOUS_PATH"),
        ("/v1/files/a/", "AMBIGUOUS_PATH"),
        ("/v1/files/\uff0e\uff0e/b", "BAD_PATH"),
        ("/v1/files/a\x00b", "BAD_PATH"),
    ],
)
def test_the_strict_path_grammar(path: str, reason: str) -> None:
    with pytest.raises(EgressRefusedError) as exc:
        canonicalize(_dest(), method="GET", path=path)
    assert exc.value.reason == reason
    with pytest.raises(EgressRefusedError):
        build_http11(_dest(), _raw(_dest(), path=path), None)


def test_paths_in_the_grammar_pass() -> None:
    for path in ("/v1/messages", "/v1/files/abc", "/v1/files/a-b.c_d~e", "/v1/files/x/y.json"):
        assert canonicalize(_dest(), method="GET", path=path).path == path


@pytest.mark.parametrize(
    "entry",
    ["/v1/a;b", "/v1/../x", "/v1/%41", "/v1//*", "/v1/x/", "/v1/...", "v1/x", "/v1/*x", "/"],
)
def test_allowed_paths_follow_the_grammar(entry: str) -> None:
    with pytest.raises(ValidationError, match="BAD_PATH"):
        _dest(allowed_paths=("/v1/messages", entry))


def test_good_allowed_path_entries_register() -> None:
    d = _dest(allowed_paths=("/v1/messages", "/v1/files/*", "/a.b/c-d_e~f/*"))
    assert d.allowed_paths[-1] == "/a.b/c-d_e~f/*"


def test_ambiguous_paths_cannot_be_allowed() -> None:
    with pytest.raises(ValidationError, match="AMBIGUOUS_PATH_NOT_ALLOWED"):
        _dest(allow_ambiguous_path=True)


# ================================================================== LOW: the credential header


@pytest.mark.parametrize("name", ["authorization", "x-api-key", "api-key", "x-goog-api-key"])
def test_credential_header_names_from_the_allow_list_register(name: str) -> None:
    d = _dest(credential_header=name)
    wire = build_http11(
        d, canonicalize(d, method="GET", path="/v1/messages"), Credential("fake-model", "v")
    )
    assert f"\r\n{name}: v\r\n".encode() in wire


@pytest.mark.parametrize(
    "name",
    [
        "host",
        "content-length",
        "transfer-encoding",
        "connection",
        "content-type",
        "content-encoding",
        "te",
        "upgrade",
        "cookie",
        "expect",
        "proxy-authorization",
    ],
)
def test_frame_headers_cannot_carry_the_credential(name: str) -> None:
    with pytest.raises(ValidationError, match="CREDENTIAL_HEADER_RESERVED"):
        _dest(credential_header=name)


@pytest.mark.parametrize("name", ["x-other-key", "accept", "user-agent", "x-forwarded-for"])
def test_other_credential_header_names_are_refused(name: str) -> None:
    with pytest.raises(ValidationError, match="CREDENTIAL_HEADER_NOT_ALLOWED"):
        _dest(credential_header=name, allowed_headers=frozenset({"x-request-tag"}))


def test_the_credential_value_is_bounded() -> None:
    d = _dest(max_request_bytes=100_000)
    req = canonicalize(d, method="GET", path="/v1/messages")
    assert build_http11(d, req, Credential("fake-model", "v" * 512))
    with pytest.raises(EgressRefusedError) as exc:
        build_http11(d, req, Credential("fake-model", "v" * 513))
    assert exc.value.reason == "BAD_CREDENTIAL_VALUE"


def test_the_request_size_counts_the_credential() -> None:
    plain = _dest()
    req = canonicalize(plain, method="GET", path="/v1/messages")
    size = len(build_http11(plain, req, None))
    d = _dest(max_request_bytes=size + 20)
    req = canonicalize(d, method="GET", path="/v1/messages")
    with pytest.raises(EgressRefusedError) as exc:
        build_http11(d, req, Credential("fake-model", "v" * 100))
    assert exc.value.reason == "REQUEST_TOO_LARGE"
    assert build_http11(d, req, Credential("fake-model", "v"))


# ================================================================== LOW: the inspector


def _ins(*canaries: str) -> FinalEgressInspector:
    return FinalEgressInspector(
        canaries=canaries or (CANARY,), fingerprint_key=KEY, fingerprints=frozenset()
    )


def _reason_of(req: CanonicalRequest, ins: FinalEgressInspector | None = None) -> str | None:
    try:
        (ins or _ins()).inspect(req)
    except EgressRefusedError as exc:
        return exc.reason
    return None


def _fullwidth(text: str) -> str:
    return "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in text)


def _body(text: str) -> CanonicalRequest:
    return canonicalize(_loose(), method="POST", path="/v1/messages", body=_jbody(text),
                        content_type=JSON)  # fmt: skip


def _header(value: str) -> CanonicalRequest:
    return canonicalize(
        _loose(), method="GET", path="/v1/messages", headers=(("x-request-tag", value),)
    )


def test_canaries_are_found_in_another_case() -> None:
    assert _reason_of(_body(CANARY.lower())) == "INSPECT:CANARY:body"
    assert _reason_of(_header(CANARY.lower())) == "INSPECT:CANARY:header"


def test_canaries_are_found_in_their_nfkc_form() -> None:
    assert _reason_of(_body(_fullwidth(CANARY))) == "INSPECT:CANARY:body"


@pytest.mark.parametrize(
    "zw", ["\u200b", "\u200c", "\u200d", "\u2060", "\ufeff", "\u180e", "\u00ad"]
)
def test_canaries_are_found_through_zero_width_characters(zw: str) -> None:
    assert _reason_of(_body(CANARY[:5] + zw + CANARY[5:])) == "INSPECT:CANARY:body"


def test_canaries_are_found_through_html_character_references() -> None:
    dec = "".join(f"&#{ord(c)};" for c in CANARY)
    hexa = "&#x43;" + CANARY[1:]
    assert _reason_of(_body(dec)) == "INSPECT:CANARY:body"
    assert _reason_of(_body(hexa)) == "INSPECT:CANARY:body"
    assert _reason_of(_header(hexa)) == "INSPECT:CANARY:header"


def test_canaries_are_found_through_backslash_u_escapes_outside_json() -> None:
    esc = "".join(f"\\u{ord(c):04x}" for c in CANARY)
    assert _reason_of(_header(esc)) == "INSPECT:CANARY:header"
    q = canonicalize(_loose(), method="GET", path="/v1/messages", query=(("q", esc),))
    assert _reason_of(q) == "INSPECT:CANARY:query"


def test_canaries_are_found_through_percent_escapes_in_values() -> None:
    pct = "".join(f"%{b:02X}" for b in CANARY.encode())
    assert _reason_of(_header(pct)) == "INSPECT:CANARY:header"
    q = canonicalize(_loose(), method="GET", path="/v1/messages", query=(("q", pct),))
    assert _reason_of(q) == "INSPECT:CANARY:query"
    assert _reason_of(_body(pct)) == "INSPECT:CANARY:body"


def test_every_value_of_a_repeated_json_key_is_inspected() -> None:
    canary = "CANARY/7f3a91c2"
    body = ('{"t": "' + canary.replace("/", "\\/") + '", "t": "x"}').encode()
    assert canary.encode() not in body
    req = canonicalize(_loose(), method="POST", path="/v1/messages", body=body, content_type=JSON)
    assert _reason_of(req, _ins(canary)) == "INSPECT:CANARY:body"


def test_a_canary_registered_in_another_case_or_form_is_found() -> None:
    assert _reason_of(_body(CANARY), _ins(CANARY.lower())) == "INSPECT:CANARY:body"
    assert _reason_of(_body(CANARY), _ins(_fullwidth(CANARY))) == "INSPECT:CANARY:body"


def test_credential_shapes_are_found_in_their_nfkc_form() -> None:
    shape = "AK" + "IA" + "B" * 16
    assert _reason_of(_body(_fullwidth(shape))) == "INSPECT:CREDENTIAL_PATTERN:body"
    assert _reason_of(_body(shape[:4] + "\u200b" + shape[4:])) == "INSPECT:CREDENTIAL_PATTERN:body"


def test_the_inspector_finds_the_p121_encodings() -> None:
    """P121 item 1 (canary encodings): each case is now found or refused before."""
    esc = "".join(f"\\u{ord(c):04x}" for c in CANARY)
    for body in (
        CANARY.lower(),
        _fullwidth(CANARY),
        CANARY[:5] + "\u200b" + CANARY[5:],
        "".join(f"&#{ord(c)};" for c in CANARY),
    ):
        assert _reason_of(_body(body)) == "INSPECT:CANARY:body"
    dup = ('{"a":"' + esc + '","a":"x"}').encode()
    req = canonicalize(_loose(), method="POST", path="/v1/messages", body=dup, content_type=JSON)
    assert _reason_of(req) == "INSPECT:CANARY:body"


def test_a_clean_json_request_still_passes() -> None:
    body = json.dumps({"messages": [{"role": "user", "content": "Ünïcode café, «quotes»."}]})
    req = canonicalize(
        _loose(), method="POST", path="/v1/messages", body=body.encode(), content_type=JSON
    )
    _ins().inspect(req)


# ================================================================== LOW: the body rules


def _body_refused(dest: Any = None, **kw: Any) -> str:
    base: dict[str, Any] = {"method": "POST", "path": "/v1/messages"}
    base.update(kw)
    d = dest or _dest(allowed_methods=frozenset({"POST", "GET", "HEAD", "DELETE", "PUT"}))
    with pytest.raises(EgressRefusedError) as exc:
        canonicalize(d, **base)
    with pytest.raises(EgressRefusedError) as again:
        build_http11(d, _raw(d, **base), None)
    assert again.value.reason == exc.value.reason
    return exc.value.reason


def test_only_identity_content_encoding_is_allowed() -> None:
    for enc in ("gzip", "br", "deflate", "IDENTITY", "identity, gzip"):
        r = _body_refused(body=b"{}", content_type=JSON, content_encoding=enc)
        assert r == "CONTENT_ENCODING_NOT_ALLOWED"
    assert canonicalize(
        _dest(), method="POST", path="/v1/messages", body=b"{}", content_type=JSON,
        content_encoding="identity",
    ).content_encoding == "identity"  # fmt: skip


@pytest.mark.parametrize(
    "ctype",
    [
        "text/plain",
        "application/x-www-form-urlencoded",
        "multipart/form-data; boundary=abcdefghijklmnopqrstuvwxyz0123",
        "application/json; charset=utf-8",
        "APPLICATION/JSON",
        "application/vnd.example.v1+json",
    ],
)
def test_only_application_json_is_allowed(ctype: str) -> None:
    assert _body_refused(body=b"a=1", content_type=ctype) == "CONTENT_TYPE_NOT_ALLOWED"


def test_a_body_needs_a_content_type() -> None:
    assert _body_refused(body=b"{}") == "CONTENT_TYPE_REQUIRED"


@pytest.mark.parametrize(
    "body", [b"a=1", b"", b"{", b"\xff\xfe{}", b'{"a": NaN}', b"[Infinity]", b"-Infinity"]
)
def test_a_json_body_must_be_json(body: bytes) -> None:
    assert _body_refused(body=body, content_type=JSON) == "BODY_NOT_JSON"


@pytest.mark.parametrize("method", ["GET", "HEAD", "DELETE"])
def test_get_head_and_delete_carry_no_body(method: str) -> None:
    assert _body_refused(method=method, body=b"{}", content_type=JSON) == "BODY_NOT_ALLOWED"
    assert _body_refused(method=method, content_type=JSON) == "BODY_NOT_ALLOWED"
    assert _body_refused(method=method, content_encoding="identity") == "BODY_NOT_ALLOWED"


def test_a_put_with_a_json_body_passes() -> None:
    d = _dest(allowed_methods=frozenset({"PUT"}))
    req = canonicalize(d, method="PUT", path="/v1/messages", body=b'{"a": 1}', content_type=JSON)
    assert build_http11(d, req, None).endswith(b'{"a": 1}')


# ================================================================== LOW: egress import allow list


ALLOWED_FOR_EGRESS = frozenset(
    {
        "__future__",
        "pydantic",
        "typing",
        "dataclasses",
        "enum",
        "collections",
        "collections.abc",
        "contextlib",
        "threading",
        "json",
        "hashlib",
        "hmac",
        "math",
        "re",
        "datetime",
        "unicodedata",
        "html",
        "base64",  # G08c: agent_core_textscan.text reads base64 runs (no I/O)
    }
)
# Names that reach other modules or run code without an import statement.
REFUSED_NAMES = frozenset({"__import__", "importlib", "builtins", "eval", "exec", "compile"})
REFUSED_ATTRS = frozenset({"__import__", "import_module"})
REFUSED_STRINGS = frozenset({"__import__", "importlib", "builtins", "import_module"})


def _allowed(module: str) -> bool:
    return (
        module in ALLOWED_FOR_EGRESS
        or module == "agent_core_egress"
        or module.startswith("agent_core_egress.")
        or module == "agent_core_textscan.text"  # G08c: the shared pure text rules
    )


def _import_problems(source: str) -> list[str]:
    problems = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            problems += [a.name for a in node.names if not _allowed(a.name)]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                problems.append("relative import")
            elif node.module is None or not _allowed(node.module):
                problems.append(str(node.module))
        elif isinstance(node, ast.Name) and node.id in REFUSED_NAMES:
            problems.append(node.id)
        elif isinstance(node, ast.Attribute) and node.attr in REFUSED_ATTRS:
            problems.append(node.attr)
        elif isinstance(node, ast.Constant) and node.value in REFUSED_STRINGS:
            problems.append(str(node.value))
    return problems


def test_the_egress_package_imports_only_what_is_allowed() -> None:
    files = sorted((REPO_ROOT / "src" / "agent_core_egress").rglob("*.py"))
    assert any(f.name == "ledger_admin.py" for f in files)
    # G08c: the shared text rules the egress package imports are held to the same list.
    shared = sorted((REPO_ROOT / "src" / "agent_core_textscan").rglob("*.py"))
    assert any(f.name == "text.py" for f in shared)
    files += shared
    found = {str(f.relative_to(REPO_ROOT)): _import_problems(f.read_text()) for f in files}
    assert {k: v for k, v in found.items() if v} == {}


@pytest.mark.parametrize(
    "planted",
    [
        "import _ssl",
        "import select",
        "def f():\n    import smtplib\n",
        "x = __import__('socket')",
        "import importlib",
        "from importlib import import_module",
        "from . import transport",
        "import os",
        "from http import client",
        "y = getattr(object, '__import__')",
    ],
)
def test_a_planted_import_is_found(planted: str) -> None:
    source = (REPO_ROOT / "src" / "agent_core_egress" / "inspector.py").read_text()
    assert _import_problems(source) == []
    assert _import_problems(source + "\n" + planted + "\n") != []
