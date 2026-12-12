"""G12 (pre-3a): the five safety gaps the G11 chain found, closed in the parts.

docs/reviews/G12_GAP_FIXES.md.

1. The send gate (G11 gaps 4 and 6): a Receipt names the request's keyed hash and its
   destination; the gate takes the sealed request, computes the hash again from the
   request it is about to send (before the credential goes in, C1 9.2 (1)), builds the
   bytes itself and sends them to the Receipt's destination. Nothing else leaves.
2. The Spend Ledger (gap 5): ``CALL_HOLD`` reserves a call's largest cost; the ledger
   refuses it in a stopped month, above the allocation's rest or above the month's cap.
3. The Spend Ledger (gap 9): ``USAGE_FLOOR`` records the usage a restore found above
   the restored ledger's, tied to a witness record; it only raises.
4. RunPlanBinding (gap 19): a Run whose ``ALLOCATE`` was refused ends ``VOID``; its
   plan can be bound again under a new approval.
5. The SAG (decision point 6): a request record is shown with its head (method, path,
   query, headers), so a secret there is found before an approval is used.
"""

from __future__ import annotations

import base64
import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from agent_core.safety.sag_checks import (
    CredentialScanner,
    Form,
    Label,
    Profile,
    SagLimits,
    SagRefusedError,
    StoreRequest,
    Target,
    check_store,
    fingerprint,
    request_head,
)
from agent_core.spend.admin_client import LedgerAdminStore
from agent_core.spend.approval import RunPlan, RunRequest, SpendApproval
from agent_core.spend.binding import BindingBook, BindingState, allocation_for
from agent_core.spend.chain import entry_hash, month_resume_message, seal
from agent_core.spend.errors import (
    SpendConflictError,
    SpendIntegrityError,
    SpendRefusedError,
    SpendStoreError,
)
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.state import SpendLedgerState, fold, fold_more
from agent_core.spend.types import CallHold, MonthStop, SignedEntry, UsageFloor
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.gate import AttemptState, Receipt, ReceiptState, SendGate
from agent_core_egress.ledger_admin import LedgerAdminService
from agent_core_egress.request import Credential, SealedRequest
from pre3a_support.admin_fakes import FakeAudit, FakeBackend, SocketPairLink
from pre3a_support.egress_fakes import FakeClock, FakePepInstances, FakeTransport
from pre3a_support.gate_requests import DEST, KEY, OTHER_DEST, SEALED, WIRE, registry, sealed, wire
from pre3a_support.spend_fakes import FakeSpendStore

S = AttemptState
PEP = "pep-1"
DEC = "2026-12"
JAN = "2027-01"
ENV = "env-a"
LEDGER_ID = "ledger-g12-1"
WITNESS_HASH = "sha256:" + "7" * 64
OTHER_WITNESS_HASH = "sha256:" + "8" * 64

# ============================================================== 1. the send gate


def _receipt(n: int = 1, request: SealedRequest = SEALED, **kw: Any) -> Receipt:
    base: dict[str, Any] = {
        "receipt_id": f"rcpt-{n}",
        "permit_id": f"permit-{n}",
        "attempt_id": f"att-{n}",
        "pep_instance_id": PEP,
        "revocation_gen": 7,
        "expires_mono": 1100.0,
        "approval_expires_mono": 1200.0,
        "request_hash": request.request_hash,
        "destination_id": request.request.destination_id,
    }
    base.update(kw)
    return Receipt(**base)


def _gate(**kw: Any) -> tuple[SendGate, FakeTransport]:
    transport = FakeTransport()
    args: dict[str, Any] = {
        "pep_instance_id": PEP,
        "revocation_gen": 7,
        "clock": FakeClock(),
        "transport": transport,
        "margin": 0.5,
        "instances": FakePepInstances(),
        "registry": registry(),
        "key": KEY,
    }
    args.update(kw)
    gate = SendGate(**args)
    gate.grant_lease(3.0)
    return gate, transport


def _opens(transport: FakeTransport) -> list[str]:
    return [c.destination_id for c in transport.connections]


def test_a_receipt_names_its_request_and_its_destination() -> None:
    whole = _receipt().model_dump()
    for field in ("request_hash", "destination_id"):
        with pytest.raises(ValidationError):
            Receipt(**{k: v for k, v in whole.items() if k != field})
    with pytest.raises(ValidationError):
        _receipt(request_hash="sha256:" + "0" * 64)  # the bare 64 hex of the seal only


def test_the_gate_sends_the_bytes_it_builds_from_the_receipts_request() -> None:
    gate, transport = _gate()
    gate.accept_receipt(_receipt())
    d = gate.send("rcpt-1", SEALED)
    assert (d.state, d.written) == (S.REQUEST_SENT_POSSIBLY, True)
    assert _opens(transport) == [DEST]
    assert bytes(transport.connections[0].received) == WIRE
    assert WIRE.startswith(b"POST /v1/messages HTTP/1.1\r\n")
    assert WIRE.endswith(b'{"t": "hello"}')


@pytest.mark.parametrize(
    ("other", "reason"),
    [
        (sealed("hellp"), "REQUEST_MISMATCH"),  # one character of the body
        (sealed("hello", path="/v1/files/x"), "REQUEST_MISMATCH"),  # another path
        (sealed("hello", destination_id=OTHER_DEST), "DESTINATION_MISMATCH"),
        # the receipt's hash written on another request: the gate computes it again
        (
            sealed("other").model_copy(update={"request_hash": SEALED.request_hash}),
            "REQUEST_MISMATCH",
        ),
        (sealed("hello", key=b"x" * 32), "REQUEST_MISMATCH"),  # sealed under another key
    ],
    ids=["body", "path", "destination", "copied-hash", "other-key"],
)
def test_the_gate_sends_nothing_but_the_receipts_request(other: SealedRequest, reason: str) -> None:
    gate, transport = _gate()
    gate.accept_receipt(_receipt())
    d = gate.send("rcpt-1", other)
    assert (d.state, d.reason, d.bytes_sent) == (S.ABORTED_BEFORE_DISPATCH, reason, 0)
    assert transport.events == []  # not even opened
    assert gate.receipt_state("rcpt-1") is ReceiptState.NOT_DISPATCHED
    # The Receipt is spent: the right request does not pass with it afterwards.
    assert gate.send("rcpt-1", SEALED).reason == "RECEIPT_NOT_ISSUED"
    assert transport.events == []


def test_a_receipt_for_another_destination_does_not_move_the_request_there() -> None:
    gate, transport = _gate()
    gate.accept_receipt(_receipt(destination_id=OTHER_DEST))  # the hash is SEALED's
    d = gate.send("rcpt-1", SEALED)
    assert (d.state, d.reason) == (S.ABORTED_BEFORE_DISPATCH, "DESTINATION_MISMATCH")
    assert transport.events == []


@pytest.mark.parametrize("raw", [WIRE, "fake-model", None, {"request": SEALED.request}])
def test_the_gate_takes_no_bytes_from_its_caller(raw: object) -> None:
    gate, transport = _gate()
    gate.accept_receipt(_receipt())
    with pytest.raises(EgressRefusedError, match="BAD_REQUEST"):
        gate.send("rcpt-1", raw)  # type: ignore[arg-type]
    with pytest.raises(EgressRefusedError, match="BAD_REQUEST"):
        gate.begin("rcpt-1", raw)  # type: ignore[arg-type]
    assert transport.events == []
    assert gate.receipt_state("rcpt-1") is ReceiptState.ISSUED  # refused before the claim


@pytest.mark.parametrize("credential", ["fake-credential-value", b"x-api-key: v", {"value": "v"}])
def test_the_gate_takes_a_credential_object_only(credential: object) -> None:
    """Added after mutant G7 (the type check removed) survived: anything that is not a
    ``Credential`` is refused before the claim, so the Receipt is not lost to an error
    in the middle of the build."""
    gate, transport = _gate()
    gate.accept_receipt(_receipt())
    with pytest.raises(EgressRefusedError, match="BAD_REQUEST"):
        gate.send("rcpt-1", SEALED, credential)  # type: ignore[arg-type]
    with pytest.raises(EgressRefusedError, match="BAD_REQUEST"):
        gate.begin("rcpt-1", SEALED, credential)  # type: ignore[arg-type]
    assert transport.events == []
    assert gate.receipt_state("rcpt-1") is ReceiptState.ISSUED  # refused before the claim
    assert gate.send("rcpt-1", SEALED).written


def test_the_old_call_with_a_destination_and_bytes_sends_nothing() -> None:
    gate, transport = _gate()
    gate.accept_receipt(_receipt())
    with pytest.raises((EgressRefusedError, TypeError)):
        gate.send("rcpt-1", DEST, WIRE)  # type: ignore[arg-type]
    assert transport.events == []


def test_a_subclass_of_a_sealed_request_is_not_a_sealed_request() -> None:
    class Loose(SealedRequest):
        pass

    gate, transport = _gate()
    gate.accept_receipt(_receipt())
    loose = Loose(**{name: getattr(SEALED, name) for name in SealedRequest.model_fields})
    with pytest.raises(EgressRefusedError, match="BAD_REQUEST"):
        gate.send("rcpt-1", loose)
    assert transport.events == []


def test_one_receipt_sends_once_also_with_the_same_request() -> None:
    gate, transport = _gate()
    gate.accept_receipt(_receipt())
    assert gate.send("rcpt-1", SEALED).written
    again = gate.send("rcpt-1", SEALED)
    assert (again.state, again.reason) == (S.ABORTED_BEFORE_DISPATCH, "RECEIPT_NOT_ISSUED")
    assert _opens(transport) == [DEST]
    assert bytes(transport.connections[0].received) == WIRE


def test_the_credential_goes_in_at_its_place_and_only_for_its_destination() -> None:
    gate, transport = _gate()
    gate.accept_receipt(_receipt(1))
    gate.accept_receipt(_receipt(2))
    credential = Credential(destination_id=DEST, value="fake-credential-value")
    d = gate.send("rcpt-1", SEALED, credential)
    assert d.written
    sent = bytes(transport.connections[0].received)
    assert sent == wire(SEALED, credential)
    assert b"x-api-key: fake-credential-value\r\n" in sent
    other = Credential(destination_id=OTHER_DEST, value="fake-credential-value")
    refused = gate.send("rcpt-2", SEALED, other)
    assert (refused.state, refused.reason) == (S.ABORTED_BEFORE_DISPATCH, "CREDENTIAL_MISMATCH")
    assert _opens(transport) == [DEST]


def test_a_destination_the_gate_does_not_know_gets_nothing() -> None:
    from agent_core_egress.destination import DestinationRegistry

    gate, transport = _gate(registry=DestinationRegistry())
    gate.accept_receipt(_receipt())
    d = gate.send("rcpt-1", SEALED)
    assert (d.state, d.reason) == (S.ABORTED_BEFORE_DISPATCH, "UNKNOWN_DESTINATION")
    assert transport.events == []


def test_a_request_the_destination_does_not_allow_is_not_built() -> None:
    # A Receipt that names it does not make a request allowed: the gate builds the
    # bytes under the destination's own rules (C2 5.6).
    bad = SEALED.request.model_copy(update={"method": "DELETE"})
    from agent_core_egress.request import request_hash

    forged = SEALED.model_copy(update={"request": bad, "request_hash": request_hash(bad, KEY)})
    gate, transport = _gate()
    gate.accept_receipt(_receipt(request=forged))
    d = gate.send("rcpt-1", forged)
    assert d.state is S.ABORTED_BEFORE_DISPATCH
    assert d.reason == "METHOD_NOT_ALLOWED"
    assert transport.events == []


def test_the_gate_needs_a_seal_key_of_full_length() -> None:
    with pytest.raises(ValueError, match="KEY_TOO_SHORT"):
        _gate(key=b"k" * 31)


# ============================================================== 2 and 3. the Spend Ledger


def _p1() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"p" * 32, key_id="p1-spend-1")


def _owner() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"w" * 32, key_id="owner-spend-1")


def _ledger(store: Any = None) -> tuple[SpendLedger, FakeSpendStore]:
    raw = FakeSpendStore()
    ledger = SpendLedger(
        store=store if store is not None else raw,
        signer=_p1(),
        owner_verifier=_owner(),
        ledger_id=LEDGER_ID,
        start=LedgerStart.first(),
    )
    return ledger, raw


def _open(ledger: SpendLedger, *, amount: int = 200, cap: int = 300, month: str = DEC) -> None:
    ledger.open_envelope(
        envelope_id=f"env-{month}", env_id=ENV, month=month, amount=amount, monthly_cap=cap
    )


def _alloc(ledger: SpendLedger, n: int, amount: int, month: str = DEC) -> str:
    ledger.allocate(
        alloc_id=f"alloc-{n}",
        run_plan_id=f"plan-{n}",
        run_id=f"run-{n}",
        env_id=ENV,
        month=month,
        amount_max=amount,
    )
    return f"alloc-{n}"


def _hold(ledger: SpendLedger, alloc: str, hold: str, amount: int, month: str = DEC) -> SignedEntry:
    return ledger.hold_call(alloc_id=alloc, hold_id=hold, month=month, amount=amount)


def _refused(reason: str) -> Any:
    return pytest.raises(SpendRefusedError, match=f"^{reason}$")


def _resume(ledger: SpendLedger, raw: FakeSpendStore, month: str = DEC) -> None:
    stop = next(e for e in reversed(raw.entries) if isinstance(e.body, MonthStop))
    assert isinstance(stop.body, MonthStop)
    message = month_resume_message(
        ledger_id=LEDGER_ID, month=month, stop_no=stop.body.stop_no, stop_hash=entry_hash(stop)
    )
    ledger.resume_month(
        month=month,
        stop_no=stop.body.stop_no,
        stop_hash=entry_hash(stop),
        owner_signature=_owner().sign(message),
    )


def test_a_call_hold_is_the_allocations_pending_cost_from_the_start() -> None:
    ledger, raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    entry = _hold(ledger, a, "hold-1", 40)
    assert isinstance(entry.body, CallHold)
    assert entry.idempotency_key == "call_hold:hold-1"
    view = ledger.state().allocation(a)
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown, view.usage) == (0, 40, 100)
    assert ledger.state().month_usage(DEC) == 100  # inside the allocation: nothing more
    # The answer came: the hold becomes the real cost (the CHARGE is the totals).
    ledger.charge(alloc_id=a, charge_id="c-1", actual_confirmed=25, pending_unknown=0)
    # The unused rest can be released; a hold that is still there cannot.
    _hold(ledger, a, "hold-2", 30)
    with _refused("RELEASE_TOO_LARGE"):
        ledger.release(alloc_id=a, release_id="r-1", release_amount=75)
    ledger.release(alloc_id=a, release_id="r-1", release_amount=45)
    assert ledger.state().month_usage(DEC) == 55
    assert [e.body.kind for e in raw.entries] == [
        "ENVELOPE_OPEN", "ALLOCATE", "CALL_HOLD", "CHARGE", "CALL_HOLD", "RELEASE",
    ]  # fmt: skip


def test_the_ledger_refuses_a_hold_in_a_stopped_month_and_still_records_what_happened() -> None:
    ledger, raw = _ledger()
    _open(ledger)
    a, b = _alloc(ledger, 1, 50), _alloc(ledger, 2, 50)
    ledger.charge(alloc_id=a, charge_id="c-1", actual_confirmed=60, pending_unknown=0)  # overrun
    assert ledger.state().month_stopped(DEC)
    before = len(raw.entries)
    with _refused("MONTH_STOPPED"):
        _hold(ledger, b, "hold-b", 10)
    with _refused("MONTH_STOPPED"):
        _hold(ledger, b, "hold-zero", 0)  # a call that costs nothing is a call
    assert len(raw.entries) == before
    # A CHARGE is a record of what has happened: a stop never refuses it.
    ledger.charge(alloc_id=b, charge_id="c-2", actual_confirmed=5, pending_unknown=0)
    # The owner lifts the stop: the hold is taken.
    _resume(ledger, raw)
    assert isinstance(_hold(ledger, b, "hold-b", 10).body, CallHold)


def test_the_ledger_refuses_a_hold_above_what_its_allocation_has_left() -> None:
    ledger, _ = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    ledger.charge(alloc_id=a, charge_id="c-1", actual_confirmed=30, pending_unknown=0)
    _hold(ledger, a, "hold-1", 40)  # 30 + 40
    with _refused("ABOVE_ALLOCATION"):
        _hold(ledger, a, "hold-2", 31)  # 30 + 40 + 31 = 101
    _hold(ledger, a, "hold-2", 30)  # exactly the rest
    with _refused("ABOVE_ALLOCATION"):
        _hold(ledger, a, "hold-3", 1)
    view = ledger.state().allocation(a)
    assert view is not None
    assert (view.pending_unknown, view.overrun) == (70, False)
    assert not ledger.state().month_stopped(DEC)


def test_the_ledger_refuses_a_hold_without_its_allocation_month_or_after_the_release() -> None:
    ledger, _ = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    with _refused("UNKNOWN_ALLOCATION"):
        _hold(ledger, "alloc-9", "hold-1", 1)
    with _refused("HOLD_MONTH_MISMATCH"):
        _hold(ledger, a, "hold-1", 1, month=JAN)  # a later month takes HOLD_NEXT_MONTH
    ledger.release(alloc_id=a, release_id="r-1", release_amount=100)
    with _refused("ALLOCATION_RELEASED"):
        _hold(ledger, a, "hold-1", 0)


def test_the_ledger_refuses_a_hold_that_would_put_the_month_above_its_cap() -> None:
    ledger, raw = _ledger()
    _open(ledger, amount=100, cap=100)
    a, b = _alloc(ledger, 1, 50), _alloc(ledger, 2, 50)
    ledger.charge(alloc_id=a, charge_id="c-1", actual_confirmed=80, pending_unknown=0)
    _resume(ledger, raw)  # 80 is inside the cap of 100: the owner may lift the stop
    with _refused("OVER_MONTH_CAP"):
        _hold(ledger, b, "hold-1", 21)  # 80 + 21: inside b's 50, above the month's 100
    _hold(ledger, b, "hold-1", 20)
    assert ledger.state().month_total(DEC) == 100
    assert not ledger.state().month_stopped(DEC)


def test_the_same_hold_twice_is_one_hold_and_another_amount_is_a_conflict() -> None:
    ledger, raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    first = _hold(ledger, a, "hold-1", 40)
    assert _hold(ledger, a, "hold-1", 40) == first
    view = ledger.state().allocation(a)
    assert view is not None
    assert view.pending_unknown == 40
    assert sum(1 for e in raw.entries if isinstance(e.body, CallHold)) == 1
    with pytest.raises(SpendConflictError):
        _hold(ledger, a, "hold-1", 41)


def test_a_stored_hold_that_breaks_the_rules_fails_the_ledgers_reading() -> None:
    ledger, raw = _ledger()
    _open(ledger)
    a = _alloc(ledger, 1, 50)
    ledger.charge(alloc_id=a, charge_id="c-1", actual_confirmed=60, pending_unknown=0)
    state = ledger.state()
    forged = seal(
        seq=state.head_seq + 1,
        prev_hash=state.head_hash,
        body=CallHold(alloc_id=a, hold_id="hold-1", month=DEC, amount=0),
        signer=_p1(),
    )
    raw.raw_append(forged)
    with pytest.raises(SpendIntegrityError, match="RULE:MONTH_STOPPED"):
        fold(raw.entries, _p1(), owner_verifier=_owner(), ledger_id=LEDGER_ID)


def _admin_ledger(stopped: list[bool]) -> tuple[SpendLedger, FakeSpendStore]:
    raw = FakeSpendStore()
    service = LedgerAdminService(
        backend=FakeBackend(raw),
        audit=FakeAudit(),
        clock=FakeClock(),
        p1_uid=os.getuid(),
        is_stopped=lambda: stopped[0],
    )
    ledger, _ = _ledger(LedgerAdminStore(SocketPairLink(service)))
    return ledger, raw


def test_the_admin_channel_carries_both_records_and_only_the_floor_while_stopped() -> None:
    stopped = [False]
    ledger, raw = _admin_ledger(stopped)
    _open(ledger)
    a = _alloc(ledger, 1, 100)
    _hold(ledger, a, "hold-1", 10)
    stopped[0] = True
    with pytest.raises(SpendStoreError):
        _hold(ledger, a, "hold-2", 10)  # no new call while the system is stopped
    # A restore runs while stopped: its correction is on the safe side and is written.
    ledger.record_usage_floor(month=DEC, floor=150, witness_seq=4, witness_hash=WITNESS_HASH)
    assert [e.body.kind for e in raw.entries][-2:] == ["CALL_HOLD", "USAGE_FLOOR"]


def _floor(ledger: SpendLedger, floor: int, seq: int = 4, month: str = DEC) -> SignedEntry:
    return ledger.record_usage_floor(
        month=month, floor=floor, witness_seq=seq, witness_hash=WITNESS_HASH
    )


def _restored() -> tuple[SpendLedger, FakeSpendStore]:
    """A ledger that kept one run of 25 of a month the witness saw at 85 (cap 100)."""
    ledger, raw = _ledger()
    _open(ledger, amount=100, cap=100)
    a = _alloc(ledger, 1, 40)
    ledger.charge(alloc_id=a, charge_id="c-1", actual_confirmed=25, pending_unknown=0)
    ledger.release(alloc_id=a, release_id="r-1", release_amount=15)
    assert ledger.state().month_usage(DEC) == 25
    return ledger, raw


def test_a_usage_floor_raises_the_month_and_the_ledger_counts_from_there() -> None:
    ledger, raw = _restored()
    entry = _floor(ledger, 85)
    assert isinstance(entry.body, UsageFloor)
    assert entry.idempotency_key == "usage_floor:2026-12:4"
    assert (entry.body.witness_seq, entry.body.witness_hash) == (4, WITNESS_HASH)
    assert ledger.state().month_usage(DEC) == 85
    # The restored ledger alone would take 60 more (25 + 60 <= 100); with the floor only 15.
    with _refused("OVER_MONTH_CAP"):
        _alloc(ledger, 2, 16)
    _alloc(ledger, 2, 15)
    assert ledger.state().month_usage(DEC) == 100  # counted on top of the floor
    # Read again from the stored records alone: the same count.
    again = fold(raw.entries, _p1(), owner_verifier=_owner(), ledger_id=LEDGER_ID)
    assert again.month_usage(DEC) == 100
    other, _ = _ledger(raw)
    assert other.state().month_usage(DEC) == 100


def test_a_usage_floor_twice_is_not_counted_twice_and_never_lowers() -> None:
    ledger, raw = _restored()
    first = _floor(ledger, 85)
    assert _floor(ledger, 85) == first  # the same correction again: the same record
    assert sum(1 for e in raw.entries if isinstance(e.body, UsageFloor)) == 1
    assert ledger.state().month_usage(DEC) == 85
    _floor(ledger, 85, seq=6)  # the same floor from a later witness record: nothing more
    assert ledger.state().month_usage(DEC) == 85
    _floor(ledger, 50, seq=7)  # a lower one: it does not lower
    assert ledger.state().month_usage(DEC) == 85
    _floor(ledger, 0, seq=8)
    assert ledger.state().month_usage(DEC) == 85
    _floor(ledger, 90, seq=9)  # a higher one: raised to it, not by it
    assert ledger.state().month_usage(DEC) == 90
    with pytest.raises(SpendConflictError):
        _floor(ledger, 95, seq=9)  # one witness record gives a month one floor
    with pytest.raises(SpendConflictError):
        ledger.record_usage_floor(
            month=DEC, floor=90, witness_seq=9, witness_hash=OTHER_WITNESS_HASH
        )
    assert ledger.state().month_usage(DEC) == 90


def test_a_usage_floor_below_what_the_ledger_already_counts_changes_nothing() -> None:
    ledger, _ = _restored()
    _floor(ledger, 25)
    _floor(ledger, 10, seq=5)
    assert ledger.state().month_usage(DEC) == 25
    _alloc(ledger, 2, 75)  # the whole rest is still there
    assert ledger.state().month_usage(DEC) == 100


def test_a_usage_floor_counts_for_a_new_envelope_a_hold_and_a_resume() -> None:
    ledger, raw = _ledger()
    # The restored ledger has nothing of January; the witness saw 85 of it.
    _floor(ledger, 85, month=JAN)
    assert ledger.state().month_usage(JAN) == 85
    with _refused("OVER_MONTH_CAP"):
        _open(ledger, amount=16, cap=100, month=JAN)
    _open(ledger, amount=15, cap=100, month=JAN)
    a = _alloc(ledger, 1, 15, month=JAN)
    assert ledger.state().month_total(JAN) == 85  # what may be billed: the floor counts in full
    _hold(ledger, a, "hold-1", 15, month=JAN)
    assert ledger.state().month_total(JAN) == 100
    # An overrun stops the month; while the total is above the cap the owner cannot lift it.
    ledger.charge(alloc_id=a, charge_id="c-1", actual_confirmed=16, pending_unknown=0)
    assert ledger.state().month_stopped(JAN)
    with _refused("STILL_OVER"):
        _resume(ledger, raw, JAN)


def test_a_usage_floor_that_puts_the_month_above_its_cap_stops_the_month() -> None:
    ledger, raw = _restored()
    _floor(ledger, 101)
    state = ledger.state()
    assert state.month_total(DEC) == 101
    assert state.month_stopped(DEC)
    stop = raw.entries[-1].body
    assert isinstance(stop, MonthStop)
    assert stop.reason == "OVER_MONTH_CAP"


def test_the_checkpoint_keeps_the_floor() -> None:
    ledger, raw = _restored()
    _floor(ledger, 85)
    state = ledger.state()
    body = state.to_checkpoint_body()
    back = SpendLedgerState.from_checkpoint_body(body, verifier=_p1(), owner_verifier=_owner())
    assert back.month_usage(DEC) == 85
    _alloc(ledger, 2, 15)
    more = fold_more(back, raw.entries[back.head_seq :], _p1())
    assert more.month_usage(DEC) == 100
    broken = {**body, "floors": [[DEC, -1]]}
    with pytest.raises(ValueError, match="CHECKPOINT_FORM"):
        SpendLedgerState.from_checkpoint_body(broken, verifier=_p1(), owner_verifier=_owner())


def test_a_usage_floor_names_a_witness_record() -> None:
    for bad in (
        {"witness_seq": 0},
        {"witness_hash": "7" * 64},
        {"floor": -1},
        {"month": "2026-13"},
    ):
        base: dict[str, Any] = {
            "month": DEC, "floor": 1, "witness_seq": 1, "witness_hash": WITNESS_HASH
        }  # fmt: skip
        with pytest.raises(ValidationError):
            UsageFloor(**{**base, **bad})


# ============================================================== 4. the binding

T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
CONFIG_HASH = "sha256:" + "1" * 64


def _approval(approval_id: str, *plans: str, epoch: int = 5) -> SpendApproval:
    return SpendApproval(
        approval_id=approval_id,
        approver="owner",
        approval_epoch=epoch,
        valid_from=T0 - timedelta(hours=1),
        expires_at=T0 + timedelta(days=40),
        monthly_cap=1000,
        model_ids=("model-a",),
        environment_id=ENV,
        site_id="site-1",
        run_plans=tuple(
            RunPlan(
                run_plan_id=p,
                task_id=f"task-{p}",
                config_id="cfg-1",
                config_hash=CONFIG_HASH,
                model_id="model-a",
                estimate=50,
                max_cost=50,
            )
            for p in plans
        ),
    )


def _run(plan: str, run: str, approval_id: str = "appr-1") -> RunRequest:
    return RunRequest(
        run_id=run,
        run_plan_id=plan,
        approval_id=approval_id,
        approval_epoch=5,
        task_id=f"task-{plan}",
        config_id="cfg-1",
        config_hash=CONFIG_HASH,
        model_id="model-a",
        environment_id=ENV,
        site_id="site-1",
        max_cost=50,
    )


def _start(book: BindingBook, plan: str, run: str, approval_id: str = "appr-1") -> Any:
    return book.start(
        _run(plan, run, approval_id), now=T0, current_epoch=5, run_recovering=False
    ).binding


def test_a_run_whose_allocate_was_refused_ends_void_and_cannot_be_used() -> None:
    book = BindingBook()
    book.register(_approval("appr-1", "plan-1", "plan-2"))
    bound = _start(book, "plan-1", "run-1")
    voided = book.allocation_refused("run-1")
    assert voided.state is BindingState.VOID
    assert voided.run_id == "run-1"
    assert book.binding_for_plan("plan-1") == voided
    with _refused("BINDING_VOID"):
        _start(book, "plan-1", "run-1")
    with _refused("BINDING_VOID"):
        _start(book, "plan-1", "run-9")
    with _refused("BINDING_VOID"):
        book.retry("run-1", now=T0, current_epoch=5)
    with _refused("BINDING_VOID"):
        book.consume("run-1")
    with _refused("NOT_BOUND"):
        allocation_for(book, bound, alloc_id="alloc-1", month=DEC)
    with _refused("NOT_BOUND"):
        allocation_for(book, voided, alloc_id="alloc-1", month=DEC)
    with _refused("BINDING_VOID"):
        book.allocation_refused("run-1")
    # The approval's other plan is untouched.
    assert _start(book, "plan-2", "run-2").state is BindingState.BOUND


def test_the_plan_of_a_refused_allocate_is_bound_again_only_under_a_new_approval() -> None:
    book = BindingBook()
    book.register(_approval("appr-1", "plan-1"))
    _start(book, "plan-1", "run-1")
    book.allocation_refused("run-1")
    # The old approval does not bind it again.
    with _refused("BINDING_VOID"):
        _start(book, "plan-1", "run-2")
    with _refused("APPROVAL_EXISTS"):
        book.register(_approval("appr-1", "plan-1"))
    (fresh,) = book.register(_approval("appr-2", "plan-1"))
    assert (fresh.state, fresh.approval_id, fresh.run_id) == (
        BindingState.AVAILABLE, "appr-2", None,
    )  # fmt: skip
    # The old approval still does not reach the plan; the refused Run's id is spent.
    with _refused("BINDING_OF_ANOTHER_APPROVAL"):
        _start(book, "plan-1", "run-2", "appr-1")
    with _refused("RUN_ALREADY_BOUND"):
        _start(book, "plan-1", "run-1", "appr-2")
    bound = _start(book, "plan-1", "run-2", "appr-2")
    assert (bound.state, bound.run_id, bound.approval_id) == (BindingState.BOUND, "run-2", "appr-2")
    assert allocation_for(book, bound, alloc_id="alloc-2", month=DEC).run_id == "run-2"
    assert book.binding_for_run("run-1") is None
    # Bound again, it is a plan like any other: one Run, no second approval.
    with _refused("RUN_PLAN_EXISTS"):
        book.register(_approval("appr-3", "plan-1"))


def test_only_a_refused_allocate_frees_a_plan_for_a_new_approval() -> None:
    book = BindingBook()
    book.register(_approval("appr-1", "plan-1", "plan-2", "plan-3"))
    _start(book, "plan-2", "run-2")
    _start(book, "plan-3", "run-3")
    book.consume("run-3")
    for plan in ("plan-1", "plan-2", "plan-3"):  # AVAILABLE, BOUND, CONSUMED
        with _refused("RUN_PLAN_EXISTS"):
            book.register(_approval(f"appr-x-{plan}", plan))
    book.void_approval("appr-1")  # a withdrawn approval's plans stay taken
    for plan in ("plan-1", "plan-2"):
        with _refused("RUN_PLAN_EXISTS"):
            book.register(_approval(f"appr-y-{plan}", plan))


def test_allocation_refused_takes_a_bound_run_only() -> None:
    book = BindingBook()
    book.register(_approval("appr-1", "plan-1", "plan-2"))
    with _refused("NOT_BOUND"):
        book.allocation_refused("run-1")
    _start(book, "plan-1", "run-1")
    book.consume("run-1")
    with _refused("BINDING_CONSUMED"):
        book.allocation_refused("run-1")
    assert book.binding_for_plan("plan-1").state is BindingState.CONSUMED  # type: ignore[union-attr]


def test_the_ledger_refuses_and_the_binding_ends_then_a_new_approval_runs() -> None:
    """The two parts together: the ledger's refusal is what ends the binding."""
    ledger, _ = _ledger()
    _open(ledger, amount=60, cap=60)
    book = BindingBook()
    book.register(_approval("appr-1", "plan-1", "plan-2"))
    first = _start(book, "plan-1", "run-1")
    ledger.allocate(
        **allocation_for(book, first, alloc_id="a-1", month=DEC).model_dump(exclude={"kind"})
    )
    second = _start(book, "plan-2", "run-2")
    body = allocation_for(book, second, alloc_id="a-2", month=DEC)
    with _refused("OVER_MONTH_CAP"):
        ledger.allocate(**body.model_dump(exclude={"kind"}))
    assert book.allocation_refused("run-2").state is BindingState.VOID
    # January has room: the owner approves the plan again and it runs.
    _open(ledger, amount=60, cap=60, month=JAN)
    book.register(_approval("appr-2", "plan-2"))
    again = _start(book, "plan-2", "run-2b", "appr-2")
    ledger.allocate(
        **allocation_for(book, again, alloc_id="a-2b", month=JAN).model_dump(exclude={"kind"})
    )
    assert ledger.state().month_usage(JAN) == 50


# ============================================================== 5. the SAG

SECRET = "my-registered-secret-value-0001"  # noqa: S105 - a fake registered secret
CANARY = "canary-g12-do-not-send"
SCAN_KEY = b"s" * 32
AUDIT_KEY = b"a" * 32
LIMITS = SagLimits(
    max_bytes={t: 4096 for t in Target},
    max_retention_days={t: 30 for t in Target},
    record_keys=frozenset({"run_id", "event"}),
    max_record_bytes=4096,
)
BODY = b'{"t": "hello"}'


def _scanner() -> CredentialScanner:
    return CredentialScanner(
        scan_key=SCAN_KEY,
        fingerprints=frozenset({fingerprint(SECRET, SCAN_KEY)}),
        canaries=(CANARY,),
    )


def _record(head: bytes, *, body: bytes = BODY, target: Target = Target.REQUEST_RECORD) -> Any:
    request = StoreRequest(
        target=target,
        form=Form.BODY,
        data=body,
        labels=frozenset({Label.INTERNAL}),
        encryption_key_id="run-key-1",
        lineage_ref="lineage-1",
        retention_days=7,
        profile=Profile.STANDARD,
        head=head,
    )
    return check_store(request, scanner=_scanner(), limits=LIMITS, audit_key=AUDIT_KEY)


def _head(path: str = "/v1/messages", **kw: Any) -> bytes:
    args: dict[str, Any] = {"method": "POST", "path": path, "query": (), "headers": ()}
    args.update(kw)
    return request_head(**args)


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    ("head", "rule"),
    [
        (_head(f"/v1/files/{SECRET}"), "FINGERPRINT"),
        (_head(f"/v1/files/{CANARY}"), "CANARY"),
        (_head(f"/v1/files/{_b64(SECRET)}"), "FINGERPRINT"),
        (_head(query=(("q", SECRET),)), "FINGERPRINT"),
        (_head(query=((CANARY, "1"),)), "CANARY"),
        (_head(headers=(("accept", SECRET),)), "FINGERPRINT"),
    ],
    ids=["path", "path-canary", "path-base64", "query", "query-name", "header"],
)
def test_the_sag_finds_a_secret_in_the_head_of_a_request_record(head: bytes, rule: str) -> None:
    facts = _record(head)
    assert facts.decision == "DENIED"
    assert "CREDENTIAL_FOUND" in facts.reasons
    assert any(f.rule == rule and f.view.startswith("head_") for f in facts.findings)
    record = repr(facts.to_record())
    assert SECRET not in record
    assert CANARY not in record


def test_a_clean_head_passes_and_is_part_of_what_was_audited() -> None:
    near = SECRET[:-1] + "2"  # one character off the registered secret
    facts = _record(_head(f"/v1/files/{near}"))
    assert facts.allowed
    assert facts.findings == ()
    head = _head()
    plain = _record(head)
    assert plain.allowed
    assert plain.size == len(head) + len(BODY)
    other = _record(_head("/v1/files/a"))
    assert other.data_hash != plain.data_hash
    assert other.action_hash != plain.action_hash
    # The body is read as before: a secret there is found, in the body's own view.
    in_body = _record(head, body=json.dumps({"t": SECRET}).encode())
    assert not in_body.allowed
    assert all(not f.view.startswith("head_") for f in in_body.findings)


def test_a_request_record_without_its_head_is_refused() -> None:
    facts = _record(b"")
    assert facts.decision == "DENIED"
    assert "REQUEST_HEAD_REQUIRED" in facts.reasons


def test_only_a_request_record_has_a_head() -> None:
    with pytest.raises(SagRefusedError, match="BAD_REQUEST"):
        _record(_head(), target=Target.TOOL_OUTPUT)
    with pytest.raises(SagRefusedError, match="BAD_REQUEST"):
        StoreRequest(
            target=Target.REQUEST_RECORD,
            form=Form.BODY,
            data=BODY,
            labels=frozenset({Label.INTERNAL}),
            encryption_key_id="run-key-1",
            lineage_ref="lineage-1",
            retention_days=7,
            profile=Profile.STANDARD,
            head="POST /v1/messages",  # type: ignore[arg-type]
        )


def test_the_head_counts_for_the_size_and_for_the_encoding_rules() -> None:
    long = _head("/v1/files/" + "a" * 4090)
    assert _record(long).reasons == ("TOO_LARGE",)
    twice = _head("/v1/files/%2541%2542")  # still encoded after one decoding
    assert "DOUBLE_ENCODING" in _record(twice).reasons


def test_the_head_is_one_form_for_one_request() -> None:
    a = request_head(
        method="POST", path="/v1/messages", query=(("a", "1"),), headers=(("accept", "x"),)
    )
    assert a == b"POST /v1/messages\na=1\naccept: x\n"
    assert a != request_head(
        method="POST", path="/v1/messages", query=(), headers=(("a", "1"), ("accept", "x"))
    )
    for bad in ("/v1/a\nb", "/v1/a\rb"):
        with pytest.raises(SagRefusedError, match="BAD_REQUEST"):
            request_head(method="POST", path=bad, query=(), headers=())
