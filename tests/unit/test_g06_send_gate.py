"""G06 (pre-3a): the Egress Gateway's send gate.

docs/reviews/G06_SEND_GATE.md. E 3.2, 3.4, 30.1, 30.3 and 35: the read-write
gate, the one-time Receipt CAS, the checks inside the gate (pep_instance_id,
revocation_gen, deadline on the monotonic clock with a margin, stop state, send
Lease), DISPATCH_STARTED at the first call and REQUEST_SENT_POSSIBLY at the first
byte the OS accepts, closing unsent connections on revocation, the re-check on
every write, FAILED_DEFINITE against OUTCOME_UNKNOWN, and no automatic retry.
Fake transport and clock; threads are ordered by events, never by waiting for time.
"""

from __future__ import annotations

import random
import threading
from typing import Any

import pytest
from pydantic import ValidationError

from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.gate import (
    MAX_LEASE_TTL,
    AttemptState,
    Receipt,
    ReceiptState,
    SendGate,
    may_retry_automatically,
)
from pre3a_support.egress_fakes import FakeClock, FakePepInstances, FakeTransport
from pre3a_support.gate_requests import KEY, SEALED, WIRE, registry

PEP = "pep-1"
DEST = "fake-model"
MARGIN = 0.5
WAIT = 10.0  # a safety bound on event waits only; no test logic depends on time

S = AttemptState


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
        "key": KEY,  # G06c: a fresh PEP instance registry per gate
    }
    args.update(kw)
    gate = SendGate(**args)
    gate.grant_lease(3.0)
    return gate, transport, clock


def _opens(transport: FakeTransport) -> int:
    return sum(1 for e in transport.events if e[0] == "open")


# ------------------------------------------------------------------ the Receipt CAS


def test_a_receipt_is_used_once() -> None:
    gate, transport, _ = _gate()
    gate.accept_receipt(_receipt(1))
    first = gate.send("rcpt-1", SEALED)
    assert first.state is S.REQUEST_SENT_POSSIBLY
    assert first.written
    assert gate.receipt_state("rcpt-1") is ReceiptState.USED
    again = gate.send("rcpt-1", SEALED)
    assert (again.state, again.reason) == (S.ABORTED_BEFORE_DISPATCH, "RECEIPT_NOT_ISSUED")
    assert _opens(transport) == 1
    assert bytes(transport.connections[0].received) == WIRE


def test_unknown_and_duplicate_receipts() -> None:
    gate, transport, _ = _gate()
    d = gate.begin("rcpt-x", SEALED)
    assert (d.state, d.reason) == (S.ABORTED_BEFORE_DISPATCH, "UNKNOWN_RECEIPT")
    gate.accept_receipt(_receipt(1))
    with pytest.raises(EgressRefusedError) as exc:
        gate.accept_receipt(_receipt(1))
    assert exc.value.reason == "RECEIPT_EXISTS"
    assert transport.events == []


def test_receipts_are_well_formed() -> None:
    for bad in ({"revocation_gen": -1}, {"receipt_id": ""}, {"expires_mono": float("nan")}):
        with pytest.raises(ValidationError):
            _receipt(1, **bad)


# ------------------------------------------------------------------ the checks inside the gate


def _aborted(gate: SendGate, transport: FakeTransport, receipt: Receipt) -> str:
    gate.accept_receipt(receipt)
    d = gate.begin(receipt.receipt_id, SEALED)
    assert d.state is S.ABORTED_BEFORE_DISPATCH
    assert gate.receipt_state(receipt.receipt_id) is ReceiptState.NOT_DISPATCHED
    assert transport.events == []
    assert d.reason is not None
    return d.reason


def test_a_receipt_of_another_pep_instance_is_not_sent() -> None:
    gate, transport, _ = _gate()
    assert _aborted(gate, transport, _receipt(1, pep_instance_id="pep-0")) == "PEP_MISMATCH"


def test_a_receipt_of_an_older_revocation_generation_is_not_sent() -> None:
    gate, transport, _ = _gate()
    gate.revoke(8)
    assert _aborted(gate, transport, _receipt(1)) == "REVOKED_GEN"


@pytest.mark.parametrize(
    ("expires", "approval", "reason"),
    [
        (1000.6, 1200.0, None),
        (1000.5, 1200.0, "EXPIRED"),
        (1000.4, 1200.0, "EXPIRED"),
        (1200.0, 1000.5, "EXPIRED"),
        (1200.0, 1000.6, None),
    ],
)
def test_the_deadline_needs_the_margin_on_both_expiries(
    expires: float, approval: float, reason: str | None
) -> None:
    gate, transport, _ = _gate()
    r = _receipt(1, expires_mono=expires, approval_expires_mono=approval)
    if reason is None:
        gate.accept_receipt(r)
        assert gate.begin("rcpt-1", SEALED).state is S.DISPATCH_STARTED
    else:
        assert _aborted(gate, transport, r) == reason


def test_a_stopped_gate_sends_nothing() -> None:
    gate, transport, _ = _gate()
    gate.stop()  # G06d: stop() and resume() replace set_stopped(bool)
    assert _aborted(gate, transport, _receipt(1)) == "STOPPED"
    gate.resume()
    gate.accept_receipt(_receipt(2))
    assert gate.begin("rcpt-2", SEALED).state is S.DISPATCH_STARTED


def test_without_a_valid_lease_nothing_is_sent() -> None:
    transport = FakeTransport()
    clock = FakeClock()
    gate = SendGate(
        pep_instance_id=PEP,
        revocation_gen=7,
        clock=clock,
        transport=transport,
        margin=MARGIN,
        instances=FakePepInstances(),
        registry=registry(),
        key=KEY,
    )
    assert _aborted(gate, transport, _receipt(1)) == "LEASE_EXPIRED"
    gate.grant_lease(3.0)
    clock.advance(3.0)
    assert _aborted(gate, transport, _receipt(2)) == "LEASE_EXPIRED"
    gate.grant_lease(3.0)
    clock.advance(2.9)
    gate.accept_receipt(_receipt(3))
    assert gate.begin("rcpt-3", SEALED).state is S.DISPATCH_STARTED


def test_the_lease_ttl_is_bounded() -> None:
    gate, _, _ = _gate()
    assert MAX_LEASE_TTL == 3.0
    with pytest.raises(ValueError, match="LEASE_TTL"):
        gate.grant_lease(3.01)
    with pytest.raises(ValueError, match="LEASE_TTL"):
        gate.grant_lease(0.0)


def test_a_restarted_gate_refuses_the_receipts_of_the_old_instance() -> None:
    gate2, transport2, _ = _gate(pep_instance_id="pep-2")
    assert _aborted(gate2, transport2, _receipt(1)) == "PEP_MISMATCH"


# ------------------------------------------------------------------ dispatch and the write states


def test_dispatch_started_is_recorded_before_the_first_call() -> None:
    gate, transport, _ = _gate()
    seen: list[AttemptState] = []
    transport.on_open = lambda _d: seen.append(gate.dispatch("att-1").state)
    transport.open_faults.append("fail")
    gate.accept_receipt(_receipt(1))
    d = gate.send("rcpt-1", SEALED)
    assert seen == [S.DISPATCH_STARTED]
    assert (d.state, d.bytes_sent, d.reason) == (S.FAILED_DEFINITE, 0, "OPEN_FAILED")
    assert gate.receipt_state("rcpt-1") is ReceiptState.USED


def test_zero_bytes_and_would_block_are_not_sent_yet() -> None:
    gate, transport, _ = _gate()
    transport.write_scripts.append([0, "block", 0])
    gate.accept_receipt(_receipt(1))
    d = gate.begin("rcpt-1", SEALED)
    for _ in range(3):
        assert d.step() is False
        assert (d.state, d.bytes_sent) == (S.DISPATCH_STARTED, 0)
    assert d.step() is True
    assert (d.state, d.bytes_sent, d.written) == (S.REQUEST_SENT_POSSIBLY, len(WIRE), True)


def test_the_first_accepted_byte_makes_the_request_possibly_sent() -> None:
    gate, transport, _ = _gate()
    transport.write_scripts.append([4, "block", 3])
    gate.accept_receipt(_receipt(1))
    d = gate.begin("rcpt-1", SEALED)
    assert d.step() is False
    assert (d.state, d.bytes_sent) == (S.REQUEST_SENT_POSSIBLY, 4)
    assert d.step() is False
    assert d.step() is False
    assert d.bytes_sent == 7
    assert d.step() is True
    assert bytes(transport.connections[0].received) == WIRE


def test_a_failure_after_a_byte_is_unknown_and_before_any_byte_definite() -> None:
    gate, transport, _ = _gate()
    transport.write_scripts.extend([[5, "fail"], ["fail"]])
    gate.accept_receipt(_receipt(1))
    gate.accept_receipt(_receipt(2))
    a = gate.send("rcpt-1", SEALED)
    b = gate.send("rcpt-2", SEALED)
    assert (a.state, a.bytes_sent, a.reason) == (S.OUTCOME_UNKNOWN, 5, "WRITE_FAILED")
    assert (b.state, b.bytes_sent, b.reason) == (S.FAILED_DEFINITE, 0, "WRITE_FAILED")
    assert all(c.closed for c in transport.connections)


def test_the_write_calls_are_bounded() -> None:
    gate, transport, _ = _gate(max_write_calls=5)
    transport.write_scripts.append(["block"] * 10)
    gate.accept_receipt(_receipt(1))
    d = gate.send("rcpt-1", SEALED)
    assert (d.state, d.reason) == (S.FAILED_DEFINITE, "WRITE_LIMIT")
    assert sum(1 for e in transport.events if e[0] == "write") == 5
    assert transport.connections[0].closed


def test_a_written_request_completes_or_becomes_unknown() -> None:
    gate, _, _ = _gate()
    gate.accept_receipt(_receipt(1))
    gate.accept_receipt(_receipt(2))
    a = gate.send("rcpt-1", SEALED)
    a.complete()
    assert a.state is S.COMPLETED
    b = gate.send("rcpt-2", SEALED)
    b.receive_failed()
    assert b.state is S.OUTCOME_UNKNOWN


# ------------------------------------------------------------------ re-check on every write (35.4)


def _partial(gate: SendGate, transport: FakeTransport, n: int = 1) -> Any:
    transport.write_scripts.append([3])
    gate.accept_receipt(_receipt(n))
    d = gate.begin(f"rcpt-{n}", SEALED)
    assert d.step() is False
    assert d.bytes_sent == 3
    return d


def test_a_lost_lease_stops_the_writes() -> None:
    gate, transport, clock = _gate()
    d = _partial(gate, transport)
    clock.advance(3.0)
    assert d.step() is True
    assert (d.state, d.reason) == (S.OUTCOME_UNKNOWN, "LEASE_EXPIRED")
    assert transport.connections[0].closed
    assert sum(1 for e in transport.events if e[0] == "write") == 1


def test_a_stop_stops_the_writes() -> None:
    gate, transport, _ = _gate()
    d = _partial(gate, transport)
    gate.stop()
    assert d.step() is True
    assert (d.state, d.reason) == (S.OUTCOME_UNKNOWN, "STOPPED")
    assert transport.connections[0].closed


def test_a_passed_deadline_stops_the_writes() -> None:
    gate, transport, clock = _gate()
    gate.grant_lease(3.0)
    d = _partial(gate, transport)
    for _ in range(40):
        clock.advance(2.5)
        gate.grant_lease(3.0)
    assert d.step() is True
    assert (d.state, d.reason) == (S.OUTCOME_UNKNOWN, "EXPIRED")


def test_a_check_failing_before_any_byte_is_definite() -> None:
    gate, transport, clock = _gate()
    transport.write_scripts.append(["block"])
    gate.accept_receipt(_receipt(1))
    d = gate.begin("rcpt-1", SEALED)
    assert d.step() is False
    clock.advance(3.0)
    assert d.step() is True
    assert (d.state, d.bytes_sent, d.reason) == (S.FAILED_DEFINITE, 0, "LEASE_EXPIRED")


# ------------------------------------------------------------------ revocation (3.2, 35.3)


def test_revocation_revokes_the_issued_receipts() -> None:
    gate, transport, _ = _gate()
    gate.accept_receipt(_receipt(1))
    gate.accept_receipt(_receipt(2, revocation_gen=8))
    ack = gate.revoke(8)
    assert ack.revocation_gen == 8
    assert gate.receipt_state("rcpt-1") is ReceiptState.REVOKED
    assert gate.receipt_state("rcpt-2") is ReceiptState.REVOKED
    d = gate.begin("rcpt-2", SEALED)
    assert (d.state, d.reason) == (S.ABORTED_BEFORE_DISPATCH, "RECEIPT_NOT_ISSUED")
    assert transport.events == []


def test_revocation_needs_a_newer_generation() -> None:
    gate, _, _ = _gate()
    for stale in (7, 6):
        with pytest.raises(EgressRefusedError) as exc:
            gate.revoke(stale)
        assert exc.value.reason == "STALE_REVOCATION"
    assert gate.revocation_gen == 7


def test_revocation_closes_unsent_connections_and_lists_what_had_started() -> None:
    gate, transport, _ = _gate()
    transport.write_scripts.extend([["block"], [3], []])
    for n in (1, 2, 3):
        gate.accept_receipt(_receipt(n))
    nothing = gate.begin("rcpt-1", SEALED)
    nothing.step()
    partial = gate.begin("rcpt-2", SEALED)
    partial.step()
    done = gate.send("rcpt-3", SEALED)
    assert done.written
    ack = gate.revoke(8)
    assert (nothing.state, nothing.reason) == (S.FAILED_DEFINITE, "REVOKED")
    assert (partial.state, partial.reason) == (S.OUTCOME_UNKNOWN, "REVOKED")
    assert done.state is S.REQUEST_SENT_POSSIBLY
    conns = transport.connections
    assert (conns[0].closed, conns[1].closed, conns[2].closed) == (True, True, False)
    assert set(ack.started_before) == {"att-1", "att-2", "att-3"}
    writes_before = len(transport.events)
    assert nothing.step() is True
    assert partial.step() is True
    assert len(transport.events) == writes_before
    assert transport.writes_after_close == 0


def test_a_failed_close_still_revokes_and_is_reported() -> None:
    from agent_core_egress.transport import TransportFailedError

    gate, transport, _ = _gate()
    transport.write_scripts.append([2])
    gate.accept_receipt(_receipt(1))
    gate.accept_receipt(_receipt(2))
    d = gate.begin("rcpt-1", SEALED)
    d.step()

    def broken_close(_conn: Any) -> None:
        raise TransportFailedError("FAKE_CLOSE_FAILURE")

    transport.on_close = broken_close
    ack = gate.revoke(8)
    assert ack.close_failed == ("att-1",)
    assert (d.state, d.reason) == (S.OUTCOME_UNKNOWN, "REVOKED")
    assert gate.revocation_gen == 8
    assert gate.receipt_state("rcpt-2") is ReceiptState.REVOKED
    assert d.step() is True
    assert sum(1 for e in transport.events if e[0] == "write") == 1


# ------------------------------------------------------------------ no automatic retry (30.3)


def test_a_failed_open_is_not_retried() -> None:
    gate, transport, _ = _gate()
    transport.open_faults.append("fail")
    gate.accept_receipt(_receipt(1))
    d = gate.send("rcpt-1", SEALED)
    assert d.state is S.FAILED_DEFINITE
    assert _opens(transport) == 1
    assert gate.send("rcpt-1", SEALED).reason == "RECEIPT_NOT_ISSUED"
    assert _opens(transport) == 1


def test_automatic_retry_needs_all_three_conditions_and_no_model_call() -> None:
    good: dict[str, Any] = {
        "declares_no_billing_or_side_effects": True,
        "external_guarantee": "verified_retry_safe",
        "budget_reservable": True,
        "is_model_call": False,
    }
    assert may_retry_automatically(**good)
    for change in (
        {"declares_no_billing_or_side_effects": False},
        {"external_guarantee": "none"},
        {"external_guarantee": "READ_ONLY"},
        {"budget_reservable": False},
        {"is_model_call": True},
    ):
        assert not may_retry_automatically(**{**good, **change})


# ------------------------------------------------------------------ threads, ordered by events


def test_revocation_waits_for_a_send_inside_the_gate_and_nothing_starts_after_the_ack() -> None:
    writer_waiting = threading.Event()
    gate, transport, _ = _gate(on_write_wait=writer_waiting.set)
    gate.accept_receipt(_receipt(1))
    gate.accept_receipt(_receipt(2))
    acked = threading.Event()
    acks: list[Any] = []
    observed: list[bool] = []

    def revoke() -> None:
        acks.append(gate.revoke(8))
        acked.set()

    def inside_open(_dest: str) -> None:
        if transport.context == "att-1":
            t = threading.Thread(target=revoke)
            t.start()
            assert writer_waiting.wait(WAIT)
            observed.append(acked.is_set())

    transport.on_open = inside_open
    transport.write_scripts.append(["block"])
    transport.context = "att-1"
    d1 = gate.begin("rcpt-1", SEALED)
    assert acked.wait(WAIT)
    assert observed == [False]
    assert acks[0].started_before == ("att-1",)
    events_at_ack = len(transport.events)
    assert d1.step() is True
    assert (d1.state, d1.reason) == (S.FAILED_DEFINITE, "REVOKED")
    transport.context = "att-2"
    d2 = gate.begin("rcpt-2", SEALED)
    assert d2.state is S.ABORTED_BEFORE_DISPATCH
    assert len(transport.events) == events_at_ack
    assert transport.writes_after_close == 0


def test_a_new_send_waits_while_revocation_holds_the_gate() -> None:
    reader_waiting = threading.Event()
    progress = threading.Event()
    in_close = threading.Event()
    release_close = threading.Event()

    def read_wait() -> None:
        reader_waiting.set()
        progress.set()

    gate, transport, _ = _gate(on_read_wait=read_wait)
    transport.write_scripts.append(["block"])
    gate.accept_receipt(_receipt(1))
    gate.accept_receipt(_receipt(2))
    d1 = gate.begin("rcpt-1", SEALED)
    d1.step()
    opened_by_b = threading.Event()

    def on_close(_conn: Any) -> None:
        in_close.set()
        assert release_close.wait(WAIT)

    def on_open(_dest: str) -> None:
        opened_by_b.set()
        progress.set()

    transport.on_close = on_close
    transport.on_open = on_open
    revoker = threading.Thread(target=gate.revoke, args=(8,))
    revoker.start()
    assert in_close.wait(WAIT)
    results: list[Any] = []
    sender = threading.Thread(target=lambda: results.append(gate.begin("rcpt-2", SEALED)))
    sender.start()
    assert progress.wait(WAIT)
    assert reader_waiting.is_set()
    assert not opened_by_b.is_set()
    release_close.set()
    revoker.join(WAIT)
    sender.join(WAIT)
    assert not opened_by_b.is_set()
    assert results[0].state is S.ABORTED_BEFORE_DISPATCH


# ------------------------------------------------------------------ property: random interleavings


@pytest.mark.parametrize("seed", range(30))
def test_random_interleavings_never_send_after_an_ack_or_reuse_a_receipt(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - a reproducible test sequence, not a secret
    gate, transport, clock = _gate()
    gens: dict[str, int] = {}  # attempt id -> revocation_gen of its receipt
    receipts: list[str] = []
    dispatches: list[Any] = []
    acked_gen = 7
    after_ack: list[tuple[str, object]] = []
    last_seen = 0
    next_id = 0
    for _ in range(120):
        op = rng.choice(
            ("receipt", "begin", "begin", "step", "step", "step", "revoke", "clock", "stop")
        )
        if op == "receipt":
            next_id += 1
            gen = gate.revocation_gen - rng.choice((0, 0, 0, 1))
            gens[f"att-{next_id}"] = gen
            receipts.append(f"rcpt-{next_id}")
            gate.accept_receipt(_receipt(next_id, revocation_gen=gen))
        elif op == "begin" and receipts:
            rid = rng.choice(receipts)
            transport.context = rid.replace("rcpt", "att")
            transport.write_scripts.append(
                [
                    rng.choice((0, 1, 5, "block", "block", "fail", 60))
                    for _ in range(rng.randrange(0, 5))
                ]
            )
            if rng.random() < 0.1:
                transport.open_faults.append("fail")
            dispatches.append(gate.begin(rid, SEALED))
        elif op == "step" and dispatches:
            d = rng.choice(dispatches)
            transport.context = d.attempt_id
            d.step()
        elif op == "revoke":
            ack = gate.revoke(gate.revocation_gen + 1)
            acked_gen = ack.revocation_gen
        elif op == "clock":
            clock.advance(rng.choice((0.5, 1.0, 3.5)))
            if rng.random() < 0.7:
                gate.grant_lease(3.0)
        else:
            if rng.random() < 0.3:
                gate.stop()
            else:
                gate.resume()
        for kind, ctx, _n in transport.events[last_seen:]:
            if kind in ("open", "write") and gens[str(ctx)] < acked_gen:
                after_ack.append((kind, ctx))
        last_seen = len(transport.events)
    opened = [ctx for kind, ctx, _n in transport.events if kind == "open"]
    assert after_ack == []
    assert len(opened) == len(set(opened))
    assert transport.writes_after_close == 0
    for d in dispatches:
        if d.bytes_sent > 0:
            assert d.state in (S.REQUEST_SENT_POSSIBLY, S.OUTCOME_UNKNOWN, S.COMPLETED)
        if d.state is S.OUTCOME_UNKNOWN:
            assert d.bytes_sent > 0
