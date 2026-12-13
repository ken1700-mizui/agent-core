"""G14: the send entrance (docs/reviews/G14_SEND_ENTRANCE.md).

What the caller had to do by hand is a part now: ``SendEntrance`` (P1) runs the stages of
one call in a fixed order and ends every path with the hold and the approval's use in a
defined state; ``PepEntrance`` (the Gateway) keeps EgressCheck, the last look and the
gate behind two calls; an entrance opens only on a start mark. Fakes only.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import inspect
import itertools
import secrets
import textwrap
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

import pre3a_support.chain as chain_module
from agent_core.ports.witness import PolicyVersionBody
from agent_core.runtime import restore_gate, send_entrance
from agent_core.runtime.restore_gate import (
    FirstStart,
    RestoreApplication,
    RestoreRefusedError,
    WitnessHeadMark,
    first_start,
)
from agent_core.runtime.send_entrance import (
    ApprovalUses,
    CallOutcome,
    EntranceRefusedError,
    SendEntrance,
    call_action,
    egress_scope,
)
from agent_core.safety.revocation import RevocationCause
from agent_core.safety.sag_checks import Label, RequestStep
from agent_core.spend.errors import SpendRefusedError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.types import CallHold, Charge
from agent_core_egress import entry
from agent_core_egress.destination import DataLabel
from agent_core_egress.entry import (
    BuiltRequest,
    Checked,
    HmacReceiptVerifier,
    PepEntrance,
    RequestSealer,
)
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.gate import AttemptState, Dispatch, Receipt, ReceiptState, SendGate
from agent_core_egress.inspector import FinalEgressInspector
from agent_core_egress.request import SealedRequest, request_hash, seal
from pre3a_support.chain import (
    CANARY,
    DEC,
    DEST,
    JSON_TYPE,
    LEDGER_ID,
    OTHER_DEST,
    PATH,
    POLICY_HASH,
    SEAL_KEY,
    SECRET,
    ApprovedCall,
    Backup,
    CallResult,
    Chain,
    action_digest,
    bare,
    body_of,
    owner_resumes_restore,
    witness_writer_for,
)
from pre3a_support.egress_fakes import FakePepInstances, FakeTransport
from pre3a_support.spend_fakes import FakeSpendStore
from pre3a_support.witness_fakes import FakeWitness

BODY = body_of("the draft the owner read and approved")
SCOPE = f"egress:{DEST}"
P3_ONLY = "ONLY-P3-KNOWS-7"  # a canary the Gateway's inspector knows and P1's SAG does not
INTERNAL = frozenset({Label.INTERNAL})


# ---------------------------------------------------------------- helpers


def _running(*, canaries: tuple[str, ...] = (CANARY,)) -> Chain:
    """A started P1 with run-1 (plan of 100) under way, December open. ``canaries`` are
    the ones the Gateway's inspector knows."""
    chain = Chain(with_pep=False)
    chain.start_pep(canaries=canaries)
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100), ("plan-3", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    chain.start_run("plan-1", "run-1")
    return chain


def _kinds(chain: Chain) -> list[str]:
    return [entry.body.kind for entry in chain.raw_store.entries]


def _last_charge(chain: Chain) -> str:
    """The id of the ledger's last record, which is a CHARGE."""
    body = chain.raw_store.entries[-1].body
    assert isinstance(body, Charge)
    return body.charge_id


def _hold_ids(chain: Chain) -> list[str]:
    return [e.body.hold_id for e in chain.raw_store.entries if isinstance(e.body, CallHold)]


def _sums(chain: Chain, alloc_id: str = "alloc-run-1") -> tuple[int, int]:
    view = chain.state().allocation(alloc_id)
    assert view is not None
    return view.actual_confirmed, view.pending_unknown


def _nothing_left(chain: Chain) -> bool:
    return chain.p3.transport.events == []


def _entrance(chain: Chain) -> SendEntrance:
    assert chain.entrance is not None
    return chain.entrance


def _direct(
    chain: Chain,
    approved: ApprovedCall,
    *,
    run_id: str = "run-1",
    alloc_id: str = "alloc-run-1",
    body: bytes = BODY,
) -> CallOutcome:
    """A call of the entrance itself, with every argument named."""
    return _entrance(chain).call(
        run_id,
        approved.signed,
        alloc_id=alloc_id,
        destination_id=DEST,
        method="POST",
        path=PATH,
        body=body,
        content_type=JSON_TYPE,
        labels=INTERNAL,
        max_cost=approved.max_cost,
    )


def _sealed(chain: Chain, body: bytes = BODY, *, dest: str = DEST) -> SealedRequest:
    request = chain.build(body, PATH, dest)
    action = bare(action_digest(dest, request_hash(request, SEAL_KEY), 10))
    return seal(request, labels=frozenset({DataLabel.INTERNAL}), action_hash=action, key=SEAL_KEY)


def _receipt(chain: Chain, receipt_id: str, sealed: SealedRequest) -> Receipt:
    return Receipt(
        receipt_id=receipt_id,
        permit_id=f"permit-{receipt_id}",
        attempt_id=f"att-{receipt_id}",
        pep_instance_id=chain.p3.pep_instance_id,
        revocation_gen=chain.p3.revocation_gen,
        expires_mono=chain.mono.now() + 60,
        approval_expires_mono=chain.mono.now() + 60,
        request_hash=sealed.request_hash,
        destination_id=sealed.request.destination_id,
    )


_NONCES = itertools.count(1)


def _marked(
    chain: Chain, receipt_id: str, sealed: SealedRequest, **change: object
) -> dict[str, object]:
    """G15: the door takes a Receipt with P1's mark only. The tests of the door's other
    rules sign one with the chain's test signer, outside the entrance (a new one-time
    number each time, so that the rule under test is the one that answers)."""
    fields: dict[str, object] = {
        **_receipt(chain, receipt_id, sealed).model_dump(),
        "hold_id": f"call-{receipt_id}",
        "approval_id": f"apv-{receipt_id}",
        "owner_epoch": chain.approval_epoch,
        "ledger_id": LEDGER_ID,
        "nonce": f"nonce-{next(_NONCES)}",
    }
    fields.update(change)
    return chain.marked_receipt(**fields)


def _mark(chain: Chain, sealed: SealedRequest) -> object:
    answer = chain.p3.entrance.check(
        sealed, action_hash=sealed.action_hash, request_hash=sealed.request_hash, access_epoch=6
    )
    assert answer.refused is None
    assert type(answer.mark) is Checked
    return answer.mark


def _door(chain: Chain) -> PepEntrance:
    chain.p3.entrance.grant_lease(3.0)
    return chain.p3.entrance


def _history() -> tuple[Chain, Backup]:
    """Run 1 has one call answered (10); the backup; then a second call of 60."""
    chain = _running()
    one = body_of("one")
    chain.answer(chain.call("run-1", chain.owner_approves(one, max_cost=10), body=one), actual=10)
    backup = chain.backup()
    two = body_of("two")
    chain.answer(chain.call("run-1", chain.owner_approves(two, max_cost=60), body=two), actual=60)
    return chain, backup


def _spy(
    monkeypatch: pytest.MonkeyPatch, events: list[str], obj: object, name: str, label: str
) -> None:
    real = getattr(obj, name)

    def spied(*args: object, **kwargs: object) -> object:
        events.append(label)
        return real(*args, **kwargs)

    monkeypatch.setattr(obj, name, spied)


def _boom(*args: object, **kwargs: object) -> object:
    raise RuntimeError("a part broke")


# ---------------------------------------------------------------- 1. one order


def test_one_call_runs_the_stages_in_the_one_order(monkeypatch: pytest.MonkeyPatch) -> None:
    chain = _running()
    events: list[str] = []
    _spy(monkeypatch, events, chain.book, "check_call", "binding")
    _spy(monkeypatch, events, chain.call_gate, "check", "month")
    _spy(monkeypatch, events, chain.sealer, "build", "build")
    _spy(monkeypatch, events, chain.sag_audit, "record", "sag")
    _spy(monkeypatch, events, send_entrance, "check_approval", "approval")
    _spy(monkeypatch, events, chain.ledger, "hold_call", "hold")
    _spy(monkeypatch, events, chain.p3, "check", "egress")
    _spy(monkeypatch, events, chain.records, "store", "record")
    _spy(monkeypatch, events, chain.revocations, "check_issue", "permit")
    _spy(monkeypatch, events, chain.p3, "send", "send")
    _spy(monkeypatch, events, chain.ledger, "charge", "charge")
    approved = chain.owner_approves(BODY, max_cost=40)
    result = chain.call("run-1", approved, body=BODY)
    assert result.sent
    assert events == [
        "binding",
        "month",
        "build",
        "sag",
        "approval",
        "hold",  # the hold is taken before the Gateway is asked and before the permit
        "egress",
        "record",
        "permit",
        "approval",  # checked again where its use is counted
        "send",
    ]
    chain.answer(result, actual=30)
    assert events[-1] == "charge"
    assert _sums(chain) == (30, 0)


def test_the_hold_ids_are_the_entrances_own_and_numbered_under_its_start() -> None:
    chain = _running()
    first = chain.call("run-1", chain.owner_approves(BODY, max_cost=10), body=BODY)
    other = body_of("another")
    second = chain.call("run-1", chain.owner_approves(other, max_cost=10), body=other)
    assert (first.call_id, second.call_id) == ("call-w0-1", "call-w0-2")
    assert first.receipt_id == "rcpt-call-w0-1"
    holds = _hold_ids(chain)
    assert holds == ["call-w0-1", "call-w0-2"]


def test_what_an_approval_approves_is_the_parts_rule() -> None:
    chain = _running()
    hash_hex = request_hash(chain.build(BODY), SEAL_KEY)
    action = call_action(DEST, hash_hex, 40)
    assert action == action_digest(DEST, hash_hex, 40)
    assert action.startswith("sha256:")
    # each of the three changes the action
    others = {call_action(OTHER_DEST, hash_hex, 40), call_action(DEST, "0" * 64, 40)}
    others.add(call_action(DEST, hash_hex, 41))
    assert action not in others
    assert len(others) == 3
    assert _entrance(chain).approved_action(DEST, hash_hex, 40) == chain.approved_action(
        DEST, hash_hex, 40
    )
    assert _entrance(chain).approved_action(DEST, hash_hex, 40) != action  # bound to the epoch
    assert egress_scope(DEST) == SCOPE


# ---------------------------------------------------------------- 2. a refusal at each stage


def _refused_before_the_hold(chain: Chain, result: CallResult, stage: str, reason: str) -> None:
    assert (result.stage, result.reason) == (stage, reason)
    assert "CALL_HOLD" not in _kinds(chain)
    assert chain.exact_uses == {}
    assert _nothing_left(chain)


def test_no_pep_no_call() -> None:
    chain = Chain(with_pep=False)
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100))
    chain.owner_opens_envelope("envl-1", amount=100, monthly_cap=300)
    chain.start_run("plan-1", "run-1")
    result = chain.call("run-1", chain.owner_approves(BODY, max_cost=10), body=BODY)
    assert (result.stage, result.reason) == ("PEP", "NO_PEP")
    assert "CALL_HOLD" not in _kinds(chain)
    assert chain.exact_uses == {}


def test_a_call_of_an_unknown_run_or_on_another_runs_allocation_stops_at_the_binding() -> None:
    chain = _running()
    chain.start_run("plan-2", "run-2")
    approved = chain.owner_approves(BODY, max_cost=10)
    unknown = chain.call("run-9", approved, body=BODY)
    _refused_before_the_hold(chain, unknown, "BINDING", "NOT_BOUND")
    # run-1 names run-2's allocation: the ledger's allocation says whose it is
    outcome = _direct(chain, approved, run_id="run-1", alloc_id="alloc-run-2")
    assert (outcome.stage, outcome.reason) == ("BINDING", "ALLOCATION_OF_ANOTHER_RUN")
    assert "CALL_HOLD" not in _kinds(chain)
    assert _direct(chain, approved).sent  # its own allocation passes


def test_refusals_before_the_hold_leave_no_hold_and_no_use() -> None:
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    # BUILD: a path the destination does not allow
    built = chain.call("run-1", approved, body=BODY, path="/v2/other")
    assert built.stage == "BUILD"
    assert built.order is None
    # SAG: a registered secret in the body
    secret = body_of("the key is " + SECRET)
    sag = chain.call("run-1", approved, body=secret)
    assert (sag.stage, sag.order) == ("SAG", RequestStep.REFUSED)
    # APPROVAL: the approval is for another body
    other = body_of("not what the owner read")
    wrong = chain.call("run-1", approved, body=other)
    _refused_before_the_hold(chain, wrong, "APPROVAL", "WRONG_ACTION")
    assert wrong.order is RequestStep.SAG_ADMITTED
    # HOLD: above what the allocation has left
    big = chain.owner_approves(BODY, max_cost=101)
    held = chain.call("run-1", big, body=BODY)
    _refused_before_the_hold(chain, held, "HOLD", "ABOVE_ALLOCATION")
    # MONTH: too close to the boundary
    chain.wall.t = datetime(2026, 12, 31, 23, 40, tzinfo=UTC)
    late = chain.owner_approves(BODY, max_cost=40)
    month = chain.call("run-1", late, body=BODY)
    _refused_before_the_hold(chain, month, "MONTH", "NEAR_MONTH_BOUNDARY")


def _hold_given_back(chain: Chain, result: CallResult, *, used: bool) -> None:
    """The call took a hold and gave it back; nothing was sent."""
    assert result.call_id
    assert _kinds(chain)[-2:] == ["CALL_HOLD", "CHARGE"]
    assert _last_charge(chain) == f"charge-{result.call_id}-not-sent"
    assert _sums(chain) == (0, 0)
    assert chain.state().call_hold_settled(result.call_id) is True
    assert chain.exact_uses == ({result_id(chain): 1} if used else {})
    assert _nothing_left(chain)


def result_id(chain: Chain) -> str:
    (only,) = chain.uses.snapshot() or {"": 0}
    return only


def test_the_gateways_refusal_gives_the_hold_back_and_does_not_use_the_approval() -> None:
    chain = _running()
    chain.p3.entrance.raise_access_epoch(7)  # the Gateway has a newer access epoch than P1
    approved = chain.owner_approves(BODY, max_cost=40)
    result = chain.call("run-1", approved, body=BODY)
    assert (result.stage, result.reason) == ("EGRESS", "STALE_ACCESS_EPOCH")
    assert result.order is RequestStep.SAG_ADMITTED
    _hold_given_back(chain, result, used=False)
    assert chain.request_records == []


def test_a_permit_refusal_gives_the_hold_back_and_does_not_use_the_approval() -> None:
    chain = _running()
    chain.record_revocation(RevocationCause.PERMISSION_REVOKED, SCOPE)
    approved = chain.owner_approves(BODY, max_cost=40)
    result = chain.call("run-1", approved, body=BODY)
    assert (result.stage, result.reason) == ("PERMIT", "REVOCATION_NOT_ENFORCED")
    _hold_given_back(chain, result, used=False)


def test_an_approval_withdrawn_during_the_call_stops_at_the_permit_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The approval is checked again where its use is counted: a withdrawal that arrives
    after the first check (here: while the record is stored) is seen."""
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    real = chain.records.store

    def store_and_withdraw(record: send_entrance.RequestRecord) -> None:
        real(record)
        chain.uses.revoke(approved.approval_id)

    monkeypatch.setattr(chain.records, "store", store_and_withdraw)
    result = chain.call("run-1", approved, body=BODY)
    assert (result.stage, result.reason) == ("APPROVAL", "REVOKED")
    assert result.order is RequestStep.RECORD_STORED
    _hold_given_back(chain, result, used=False)


def test_a_use_the_book_does_not_give_stops_the_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """The count of uses is the book's to give (one atomic step): when it gives none --
    another holder of the same book took the last use between the check and the count --
    nothing is sent and the hold goes back."""
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    monkeypatch.setattr(chain.uses, "claim", lambda approval_id, max_uses: False)
    result = chain.call("run-1", approved, body=BODY)
    assert (result.stage, result.reason) == ("APPROVAL", "USED")
    assert chain.p3.transport.connections == []
    _hold_given_back(chain, result, used=False)


def test_the_last_look_inside_the_gate_gives_the_hold_back_and_the_approval_stays_used() -> None:
    chain = _running(canaries=(CANARY, P3_ONLY))
    body = body_of("a text with " + P3_ONLY)
    approved = chain.owner_approves(body, max_cost=40)
    result = chain.call("run-1", approved, body=body)
    assert (result.stage, result.reason) == ("INSPECT", "INSPECT:CANARY:body")
    assert result.order is RequestStep.PERMIT_CONSUMED  # never INSPECTED, never SENT
    assert result.dispatch is not None
    assert result.dispatch.state is AttemptState.ABORTED_BEFORE_DISPATCH
    # the Receipt is spent: it cannot be sent later without the look
    assert chain.p3.entrance.receipt_state(result.receipt_id) is ReceiptState.NOT_DISPATCHED
    _hold_given_back(chain, result, used=True)
    assert (chain.call("run-1", approved, body=body).reason) == "USED"


def test_an_attempt_that_ends_unknown_is_recorded_unknown_at_once_and_keeps_the_hold() -> None:
    chain = _running()
    chain.p3.transport.write_scripts.append(["fail_after_send"])
    approved = chain.owner_approves(BODY, max_cost=40)
    result = chain.call("run-1", approved, body=BODY)
    assert result.dispatch is not None
    assert (result.stage, result.dispatch.state) == ("GATE", AttemptState.OUTCOME_UNKNOWN)
    # no later call of the caller is needed: the entrance wrote it
    assert _kinds(chain)[-2:] == ["CALL_HOLD", "CHARGE"]
    assert _last_charge(chain) == f"charge-{result.call_id}-unknown"
    assert _sums(chain) == (0, 40)
    entries = len(chain.raw_store.entries)
    chain.answer_lost(result)  # asking again changes nothing
    assert len(chain.raw_store.entries) == entries
    chain.reconcile(result, actual=35)
    assert _sums(chain) == (35, 0)


def test_a_definite_failure_gives_the_hold_back() -> None:
    chain = _running()
    chain.p3.transport.open_faults.append("fail")
    approved = chain.owner_approves(BODY, max_cost=40)
    result = chain.call("run-1", approved, body=BODY)
    assert (result.stage, result.reason) == ("GATE", "OPEN_FAILED")
    assert result.dispatch is not None
    assert result.dispatch.nothing_sent
    assert _sums(chain) == (0, 0)
    assert chain.exact_uses == {approved.approval_id: 1}
    assert chain.state().call_hold_settled(result.call_id) is True


# ---------------------------------------------------------------- 3. a fault in the middle


@pytest.mark.parametrize(
    "target",
    ["egress", "record", "permit"],
)
def test_a_fault_before_the_send_gives_the_hold_back_and_is_raised(
    monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    obj, name = {
        "egress": (chain.p3, "check"),
        "record": (chain.records, "store"),
        "permit": (chain.revocations, "check_issue"),
    }[target]
    monkeypatch.setattr(obj, name, _boom)
    with pytest.raises(RuntimeError, match="a part broke"):
        chain.call("run-1", approved, body=BODY)
    assert _kinds(chain)[-2:] == ["CALL_HOLD", "CHARGE"]
    assert _sums(chain) == (0, 0)
    assert chain.exact_uses == {}  # the approval's use was not counted yet
    assert _nothing_left(chain)
    monkeypatch.undo()
    assert chain.call("run-1", approved, body=BODY).sent  # and the approval is still good


def test_a_fault_out_of_the_send_keeps_the_hold_and_the_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Whether anything left the host cannot be known: the hold is not given back."""
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    monkeypatch.setattr(chain.p3, "send", _boom)
    with pytest.raises(RuntimeError, match="a part broke"):
        chain.call("run-1", approved, body=BODY)
    assert _kinds(chain)[-1] == "CALL_HOLD"  # no give-back
    assert _sums(chain) == (0, 40)
    assert chain.exact_uses == {approved.approval_id: 1}
    monkeypatch.undo()
    assert chain.call("run-1", approved, body=BODY).reason == "USED"
    # the Run ends with the 40 still counted
    chain.finish_run("run-1")
    assert chain.state().month_usage(DEC) == 40


def test_a_give_back_that_fails_leaves_the_hold_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    chain = _running()
    chain.p3.entrance.raise_access_epoch(7)
    approved = chain.owner_approves(BODY, max_cost=40)
    monkeypatch.setattr(chain.ledger, "charge", _boom)
    with pytest.raises(RuntimeError, match="a part broke"):
        chain.call("run-1", approved, body=BODY)
    assert _kinds(chain)[-1] == "CALL_HOLD"
    assert _sums(chain) == (0, 40)  # fail closed: counted until someone settles it
    assert _nothing_left(chain)


def test_a_fault_while_the_hold_is_taken_is_raised_and_nothing_follows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    events: list[str] = []
    _spy(monkeypatch, events, chain.p3, "check", "egress")
    monkeypatch.setattr(chain.ledger, "hold_call", _boom)
    with pytest.raises(RuntimeError, match="a part broke"):
        chain.call("run-1", approved, body=BODY)
    assert events == []
    assert chain.exact_uses == {}
    assert _nothing_left(chain)


class _SentUnseen:
    """An attempt of a PEP that wrote the request without the last look."""

    written = True
    unfinished = False
    nothing_sent = False
    inspected = False
    refused_at = None
    reason = None

    def complete(self) -> None:
        raise AssertionError("not reached")

    def receive_failed(self) -> None:
        raise AssertionError("not reached")


def test_a_pep_that_sends_without_the_last_look_is_an_error_and_the_hold_stays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    monkeypatch.setattr(chain.p3, "send", lambda *a, **k: _SentUnseen())
    with pytest.raises(EntranceRefusedError) as exc:
        chain.call("run-1", approved, body=BODY)
    assert exc.value.reason == "NOT_INSPECTED"
    assert _sums(chain) == (0, 40)
    assert chain.exact_uses == {approved.approval_id: 1}


# ---------------------------------------------------------------- 4. around the entrance


def test_the_gate_is_not_reachable_from_the_pep_or_the_glue() -> None:
    chain = _running()
    assert not hasattr(chain.p3, "gate")
    public = {name for name in dir(chain.p3.entrance) if not name.startswith("_")}
    assert public == {
        "access_epoch",
        "check",
        "dispatch",
        "grant_lease",
        "owner_epoch",  # G15
        "pep_instance_id",
        "raise_access_epoch",
        "raise_owner_epoch",  # G15
        "receipt_state",
        "resume",
        "revocation_gen",
        "revoke",
        "send",
        "stop",
    }


def test_the_door_sends_only_with_its_own_unused_mark() -> None:
    chain = _running()
    sealed = _sealed(chain)
    door = _door(chain)
    # no mark, or something that is not one
    for index, mark in enumerate([None, object(), "CHECKED", True]):
        refused = door.send(_marked(chain, f"rcpt-n{index}", sealed), mark, sealed)
        assert (refused.state, refused.reason, refused.refused_at) == (
            AttemptState.ABORTED_BEFORE_DISPATCH,
            "NOT_CHECKED",
            "EGRESS",
        )
        with pytest.raises(KeyError):  # the gate never saw the Receipt
            door.receipt_state(f"rcpt-n{index}")
    # a mark cannot be made outside the door
    with pytest.raises(TypeError):
        Checked(
            object(),
            request_hash=sealed.request_hash,
            action_hash=sealed.action_hash,
            access_epoch=6,
            content_refs=frozenset(),
        )
    # another PEP's mark
    other = Chain()
    foreign = _mark(other, _sealed(other))
    assert door.send(_marked(chain, "rcpt-f", sealed), foreign, sealed).reason == "NOT_CHECKED"
    assert _nothing_left(chain)
    # its own mark: once
    mark = _mark(chain, sealed)
    assert door.send(_marked(chain, "rcpt-1", sealed), mark, sealed).written
    again = door.send(_marked(chain, "rcpt-2", sealed), mark, sealed)
    assert again.reason == "NOT_CHECKED"
    assert len(chain.p3.transport.connections) == 1


def test_the_door_ties_the_mark_the_receipt_and_the_request_together() -> None:
    chain = _running()
    door = _door(chain)
    one, two = _sealed(chain), _sealed(chain, body_of("another body"))
    # the Receipt is for another request than the mark
    refused = door.send(_marked(chain, "rcpt-1", two), _mark(chain, one), one)
    assert (refused.reason, refused.refused_at) == ("RECEIPT_MISMATCH", "EGRESS")
    # the request handed over is not the one that was checked
    refused = door.send(_marked(chain, "rcpt-2", one), _mark(chain, one), two)
    assert (refused.reason, refused.refused_at) == ("APPROVAL_MISMATCH", "EGRESS")
    # neither Receipt reached the gate
    for receipt_id in ("rcpt-1", "rcpt-2"):
        with pytest.raises(KeyError):
            door.receipt_state(receipt_id)
    # things that are not a Receipt or a sealed request
    assert door.send({"receipt_id": "x"}, _mark(chain, one), one).reason == "BAD_RECEIPT"
    assert door.send(_marked(chain, "rcpt-3", one), _mark(chain, one), b"raw").reason == (
        "BAD_REQUEST"
    )
    assert door.check(b"raw", action_hash="a", request_hash="b", access_epoch=6).refused == (
        "BAD_REQUEST"
    )
    assert _nothing_left(chain)
    # a Receipt is plain fields with P1's mark (as it crosses the process boundary)
    fields = _marked(chain, "rcpt-4", one)
    assert all(type(value) in (str, int, float) for value in fields.values())
    assert door.send(fields, _mark(chain, one), one).written


def test_the_door_checks_again_when_it_sends() -> None:
    """Between the check and the send the world may move: the data policy runs out, the
    access epoch is raised."""
    chain = _running()
    sealed = _sealed(chain)
    door = _door(chain)
    mark = _mark(chain, sealed)
    chain.wall.t = chain.wall.t + timedelta(days=100)
    late = door.send(_marked(chain, "rcpt-1", sealed), mark, sealed)
    assert (late.reason, late.refused_at) == ("DATA_POLICY_EXPIRED", "EGRESS")
    chain.wall.t = chain.wall.t - timedelta(days=100)
    mark = _mark(chain, sealed)
    door.raise_access_epoch(7)
    stale = door.send(_marked(chain, "rcpt-2", sealed), mark, sealed)
    assert (stale.reason, stale.refused_at) == ("STALE_ACCESS_EPOCH", "EGRESS")
    with pytest.raises(EgressRefusedError):
        door.raise_access_epoch(6)  # never down
    assert _nothing_left(chain)


def test_the_door_runs_the_last_look_inside_the_gate_and_spends_the_receipt() -> None:
    chain = _running(canaries=(CANARY, P3_ONLY))
    door = _door(chain)
    sealed = _sealed(chain, body_of("with " + P3_ONLY))
    seen = door.send(_marked(chain, "rcpt-1", sealed), _mark(chain, sealed), sealed)
    assert (seen.state, seen.reason, seen.refused_at, seen.inspected) == (
        AttemptState.ABORTED_BEFORE_DISPATCH,
        "INSPECT:CANARY:body",
        "INSPECT",
        False,
    )
    assert door.receipt_state("rcpt-1") is ReceiptState.NOT_DISPATCHED
    # the same Receipt again: the door has it already
    again = door.send(_marked(chain, "rcpt-1", sealed), _mark(chain, sealed), sealed)
    assert again.reason == "RECEIPT_EXISTS"
    assert _nothing_left(chain)
    clean = _sealed(chain)
    passed = door.send(_marked(chain, "rcpt-2", clean), _mark(chain, clean), clean)
    assert (passed.written, passed.inspected, passed.refused_at) == (True, True, None)


def _gate(chain: Chain, **more: object) -> tuple[SendGate, FakeTransport]:
    transport = FakeTransport()
    gate = SendGate(
        pep_instance_id="pep-alone",
        revocation_gen=1,
        clock=chain.mono,
        transport=transport,
        margin=0.5,
        instances=FakePepInstances(),
        registry=chain.registry,
        key=SEAL_KEY,
        **more,  # type: ignore[arg-type]
    )
    gate.grant_lease(3.0)
    return gate, transport


def _gate_receipt(chain: Chain, receipt_id: str, sealed: SealedRequest) -> Receipt:
    return _receipt(chain, receipt_id, sealed).model_copy(
        update={"pep_instance_id": "pep-alone", "revocation_gen": 1}
    )


def test_a_gate_built_with_the_inspector_looks_at_its_own_copy_before_it_builds() -> None:
    chain = _running()
    seen: list[object] = []
    inspector = FinalEgressInspector(
        canaries=(P3_ONLY,), fingerprint_key=b"i" * 32, fingerprints=frozenset()
    )

    def look(request: object) -> None:
        seen.append(request)
        inspector.inspect(request)  # type: ignore[arg-type]

    gate, transport = _gate(chain, inspect=look)
    bad = _sealed(chain, body_of("with " + P3_ONLY))
    gate.accept_receipt(_gate_receipt(chain, "rcpt-1", bad))
    refused = gate.send("rcpt-1", bad)
    assert (refused.reason, refused.refused_at, refused.nothing_sent) == (
        "INSPECT:CANARY:body",
        "INSPECT",
        True,
    )
    assert gate.receipt_state("rcpt-1") is ReceiptState.NOT_DISPATCHED
    assert seen[0] is not bad.request  # the gate's own copy, the one it would send
    assert seen[0] == bad.request
    assert transport.events == []
    # a request that does not match its Receipt is refused by the gate before the look
    good = _sealed(chain)
    gate.accept_receipt(_gate_receipt(chain, "rcpt-2", good))
    mismatch = gate.send("rcpt-2", bad)
    assert (mismatch.reason, mismatch.refused_at) == ("REQUEST_MISMATCH", "GATE")
    assert len(seen) == 1
    gate.accept_receipt(_gate_receipt(chain, "rcpt-3", good))
    sent = gate.send("rcpt-3", good)
    assert (sent.written, sent.inspected, sent.nothing_sent, sent.refused_at) == (
        True,
        True,
        False,
        None,
    )
    assert gate.send("rcpt-9", good).refused_at == "GATE"  # an unknown Receipt


def test_a_gate_without_an_inspector_says_it_did_not_look() -> None:
    chain = _running()
    gate, _ = _gate(chain)
    good = _sealed(chain)
    gate.accept_receipt(_gate_receipt(chain, "rcpt-1", good))
    sent = gate.send("rcpt-1", good)
    assert (sent.written, sent.inspected) == (True, False)


@pytest.mark.parametrize(
    ("state", "nothing"),
    [
        (AttemptState.ABORTED_BEFORE_DISPATCH, True),
        (AttemptState.FAILED_DEFINITE, True),
        (AttemptState.OUTCOME_UNKNOWN, False),
        (AttemptState.DISPATCH_STARTED, False),
        (AttemptState.REQUEST_SENT_POSSIBLY, False),
        (AttemptState.COMPLETED, False),
        (AttemptState.DISPATCH_AUTHORIZED, False),
    ],
)
def test_nothing_sent_is_said_only_of_the_two_definite_ends(
    state: AttemptState, nothing: bool
) -> None:
    chain = _running()
    gate, _ = _gate(chain)
    d = Dispatch(gate, None, "r", b"")
    d.state = state
    assert d.nothing_sent is nothing


def test_the_sealer_builds_and_seals_and_refuses_what_it_does_not_know() -> None:
    chain = _running()
    sealer = RequestSealer(registry=chain.registry, key=SEAL_KEY)
    built = sealer.build(
        destination_id=DEST, method="POST", path=PATH, body=BODY, content_type=JSON_TYPE
    )
    assert built.refused is None
    assert built.request_hash == request_hash(chain.build(BODY), SEAL_KEY)
    assert (built.method, built.path, built.body, built.destination_id) == (
        "POST",
        PATH,
        BODY,
        DEST,
    )
    assert (built.query, built.headers) == ((), ())
    sealed = sealer.seal(built, labels=frozenset({"internal"}), action_hash="a" * 64)
    assert sealed == seal(
        chain.build(BODY),
        labels=frozenset({DataLabel.INTERNAL}),
        action_hash="a" * 64,
        key=SEAL_KEY,
    )
    unknown = sealer.build(
        destination_id="nowhere", method="POST", path=PATH, body=BODY, content_type=JSON_TYPE
    )
    assert (unknown.request, unknown.refused) == (None, "UNKNOWN_DESTINATION")
    with pytest.raises(EgressRefusedError, match="UNKNOWN_DESTINATION"):
        _ = unknown.body
    for bad in (unknown, object(), BuiltRequest(None, "", None)):
        with pytest.raises(EgressRefusedError, match="NOT_BUILT"):
            sealer.seal(bad, labels=frozenset({"internal"}), action_hash="a" * 64)
    with pytest.raises(EgressRefusedError, match="UNKNOWN_LABEL"):
        sealer.seal(built, labels=frozenset({"secret-ish"}), action_hash="a" * 64)


# ---------------------------------------------------------------- 5. the start mark


def test_a_first_start_is_one_the_witness_knows_nothing_of() -> None:
    witness = FakeWitness()
    assert type(first_start(witness=witness, seen_head=None)) is FirstStart
    mark = WitnessHeadMark(seq=1, record_hash="sha256:" + "0" * 64)
    with pytest.raises(RestoreRefusedError) as exc:
        first_start(witness=witness, seen_head=mark)
    assert exc.value.reason == "NOT_FIRST_START"
    witness.add(
        PolicyVersionBody(
            kind="POLICY_VERSION", version_seq=1, policy_version="p-1", policy_hash=POLICY_HASH
        )
    )
    with pytest.raises(RestoreRefusedError) as exc:
        first_start(witness=witness, seen_head=None)
    assert exc.value.reason == "NOT_FIRST_START"
    witness.reachable = False
    with pytest.raises(RestoreRefusedError) as exc:
        first_start(witness=witness, seen_head=None)
    assert exc.value.reason == "WITNESS_UNREACHABLE"
    with pytest.raises(TypeError):
        FirstStart(object())  # only first_start makes one


def _open(chain: Chain, start: object, **change: object) -> SendEntrance:
    """Open another entrance on ``chain``'s parts with ``start``."""
    parts: dict[str, object] = {
        "ledger": chain.ledger,
        "receipt_signer": chain.receipt_signer,
        "bindings": chain.book,
        "call_gate": chain.call_gate,
        "revocations": chain.revocations,
        "uses": chain.uses,
        "approval_key": chain.owner_channel._key,
        "tenant_id": "t",
        "max_approval_ttl_ms": 1,
        "owner_epoch": 1,
        "access_epoch": 1,
        "sealer": chain.sealer,
        "sag": _entrance(Chain())._sag,
        "records": chain.records,
        "wall": chain.wall,
        "mono": chain.mono,
        "call_seconds": 60.0,
    }
    parts.update(change)
    # G20: the entrance writes to the witness itself (a writer of its own here)
    if isinstance(parts["ledger"], SpendLedger):
        parts.setdefault("witness", witness_writer_for(parts["ledger"]))
    parts.setdefault("worker_gen", 0)
    return SendEntrance(start=start, **parts)  # type: ignore[arg-type]


def _untaken_ledger() -> SpendLedger:
    """G16: a handle of a first start on a ledger without records."""
    return SpendLedger(
        store=FakeSpendStore(),
        signer=chain_module.p1_signer(),
        owner_verifier=chain_module.owner_signer(),
        ledger_id=LEDGER_ID,
        start=LedgerStart.first(),
    )


def _opening(chain: Chain, start: object, **change: object) -> str:
    try:
        _open(chain, start, **change)
    except (EntranceRefusedError, RestoreRefusedError) as exc:
        return exc.reason
    raise AssertionError("the entrance opened")


def test_an_entrance_opens_only_on_a_start_mark() -> None:
    chain = _running()
    for nothing in (None, object(), "FIRST", True):
        assert _opening(chain, nothing) == "START_MARK_REQUIRED"
    # a first start does not fit a ledger that has records
    mark = first_start(witness=FakeWitness(), seen_head=None)
    assert _opening(chain, mark) == "LEDGER_NOT_EMPTY"
    # one mark, one entrance. G16 (review P136, low 2) changed the set-up: before, a
    # second first-start mark opened a second entrance on the chain's own ledger, which
    # was the hole. That ledger now holds its first start's record, so the second mark
    # is refused there; the mark's own rule is shown on ledgers no start has taken.
    fresh = Chain()
    another = first_start(witness=FakeWitness(), seen_head=None)
    assert _opening(fresh, another) == "FIRST_START_RECORDED"
    mark = first_start(witness=FakeWitness(), seen_head=None)
    _open(fresh, mark, ledger=_untaken_ledger())
    assert _opening(fresh, mark, ledger=_untaken_ledger()) == "START_MARK_USED"
    assert _opening(fresh, mark, ledger=_untaken_ledger(), call_seconds=60.0) == "START_MARK_USED"
    with pytest.raises(ValueError, match="BAD_CALL_SECONDS"):
        _open(
            Chain(),
            first_start(witness=FakeWitness(), seen_head=None),
            ledger=_untaken_ledger(),
            call_seconds=0,
        )


def test_a_restored_ledger_opens_no_entrance_without_its_restores_application() -> None:
    """Review P135, the ledger-only form: a P1 that comes back from a backup and skips
    the restore gate. Before G14 nothing but the caller's care stood in the way."""
    chain, backup = _history()
    # 1. the caller builds a new P1 on the restored records and says "first start"
    skipped = Chain(durable=chain.durable, entries=backup.entries, wall=chain.wall)
    assert skipped.entrance is None
    assert skipped.entrance_refused == "NOT_FIRST_START"
    result = skipped.call("run-1", skipped.owner_approves(BODY, max_cost=10), body=BODY)
    assert (result.stage, result.reason) == ("ENTRANCE", "NOT_FIRST_START")
    with pytest.raises(SpendRefusedError, match="NOT_FIRST_START"):
        skipped.start_run("plan-2", "run-2")  # no Run starts on it either
    assert skipped.raw_store.entries == list(backup.entries)
    assert _nothing_left(skipped)
    # 2. with a first-start mark got elsewhere: the ledger is not empty
    elsewhere = first_start(witness=FakeWitness(), seen_head=None)
    assert _opening(skipped, elsewhere) == "LEDGER_NOT_EMPTY"
    # 3. with the application of a restore that was never applied, or applied elsewhere
    decision, restored = chain.restore(backup)
    assert decision.open
    assert restored.restore_app is not None
    # (G15: a ledger handle that was not built as "after a restart" opens no entrance on
    # a restore's mark at all; before G15 the two answers below came for ``skipped``)
    assert _opening(skipped, RestoreApplication(decision)) == "LEDGER_NOT_AFTER_RESTART"
    assert _opening(skipped, restored.restore_app) == "LEDGER_NOT_AFTER_RESTART"
    told = Chain(
        durable=chain.durable,
        entries=backup.entries,
        wall=chain.wall,
        restored=True,
        with_pep=False,
    )
    assert _opening(told, RestoreApplication(decision)) == "RESTORE_NOT_APPLIED"
    assert _opening(told, restored.restore_app) == "RESTORE_OTHER_LEDGER"
    assert _opening(restored, restored.restore_app, bindings=skipped.book) == (
        "RESTORE_OTHER_LEDGER"
    )
    # 4. the restore's own entrance is the one that opened; its mark is used
    assert restored.entrance is not None
    assert _opening(restored, restored.restore_app) == "START_MARK_USED"


def test_after_a_restore_the_entrance_passes_nothing_until_the_owner_resumes() -> None:
    chain, backup = _history()
    _decision, restored = chain.restore(backup)
    approved = restored.owner_approves(BODY, max_cost=10)
    stopped = restored.call("run-1", approved, body=BODY)
    assert (stopped.stage, stopped.reason) == ("RESTORE", "STOPPED")
    restored.owner_resumes_after_restore()
    old = restored.call("run-1", approved, body=BODY)
    assert (old.stage, old.reason) == ("BINDING", "NOT_BOUND")  # the old Run stays shut
    assert _nothing_left(restored)


def test_hold_ids_do_not_come_again_over_a_restore() -> None:
    chain, backup = _history()
    before = set(_hold_ids(chain))
    assert before == {"call-w0-1", "call-w0-2"}
    decision, restored = chain.restore(backup)
    restored.owner_resumes_after_restore()
    restored.owner_opens_envelope("envl-2", amount=100, monthly_cap=300)
    restored.owner_spend_approval(("plan-9", 50), approval_id="appr-2")
    restored.start_run("plan-9", "run-9", approval_id="appr-2")
    new = restored.call("run-9", restored.owner_approves(BODY, max_cost=20), body=BODY)
    assert new.sent
    # the id is numbered under the witness head of the restore, which no earlier start had
    assert decision.witness_head > 0
    assert new.call_id == f"call-w{decision.witness_head}-1"
    assert new.call_id not in before
    # the PEP that outlived P1 holds the old ids' Receipts; the new one differs
    assert new.receipt_id not in {f"rcpt-{old}" for old in before}
    # a second application of the same decision would number the same ids: refused.
    # G16 (review P136, low 2) changed where: before, the second application went
    # through and only the entrance refused it (CALL_IDS_TAKEN); now the ledger takes a
    # restore once at a witness head, so the second application is never applied.
    again = RestoreApplication(decision)
    with pytest.raises(SpendRefusedError, match=r"^RESTORE_ALREADY_APPLIED$"):
        again.apply(ledger=restored.ledger, bindings=restored.book, witness=restored.witness_writer)
    assert not again.applied
    assert _opening(restored, again) == "RESTORE_NOT_APPLIED"
    # the first application, asked for a second entrance: its ids are taken
    assert _opening(restored, restored.restore_app) == "CALL_IDS_TAKEN"


def test_the_application_knows_the_ledger_it_was_applied_to() -> None:
    chain, backup = _history()
    decision, restored = chain.restore(backup)
    app = restored.restore_app
    assert app is not None
    assert app.witness_head == decision.witness_head
    app.bound_to(ledger=restored.ledger, bindings=restored.book)
    with pytest.raises(RestoreRefusedError, match="STOPPED"):
        app.admits(ledger=restored.ledger, bindings=restored.book)
    # G21 changed this expectation: the owner's signed resume goes into the ledger first
    with pytest.raises(RestoreRefusedError, match="OWNER_RESUME_NOT_RECORDED"):
        app.owner_resume()
    owner_resumes_restore(restored.ledger, decision.witness_head)
    app.owner_resume()
    app.admits(ledger=restored.ledger, bindings=restored.book)
    with pytest.raises(RestoreRefusedError, match="RESTORE_OTHER_LEDGER"):
        app.admits(ledger=chain.ledger, bindings=restored.book)
    with pytest.raises(RestoreRefusedError, match="RESTORE_OTHER_LEDGER"):
        app.bound_to(ledger=restored.ledger, bindings=chain.book)
    fresh = RestoreApplication(decision)
    with pytest.raises(RestoreRefusedError, match="RESTORE_NOT_APPLIED"):
        fresh.bound_to(ledger=restored.ledger, bindings=restored.book)
    # a blocked decision binds too (its entrance opens and passes nothing). G16: a copy
    # of a decision with other values is not the gate's and is refused; the test stands
    # in for the gate to get a blocked decision of this shape (its private seal).
    changed = dataclasses.replace(decision, blocked=("WITNESS_ROLLED_BACK",))
    with pytest.raises(RestoreRefusedError, match=r"^DECISION_NOT_FROM_GATE$"):
        RestoreApplication(changed)
    blocked = RestoreApplication(restore_gate._sealed(changed))
    blocked.apply(ledger=restored.ledger, bindings=restored.book)
    blocked.bound_to(ledger=restored.ledger, bindings=restored.book)
    with pytest.raises(RestoreRefusedError, match="WITNESS_ROLLED_BACK"):
        blocked.admits(ledger=restored.ledger, bindings=restored.book)
    assert not blocked.applied


# ---------------------------------------------------------------- 6. two calls at once


def _together(calls: list[Callable[[], CallResult]]) -> list[CallResult]:
    results: list[CallResult | None] = [None] * len(calls)
    errors: list[BaseException] = []

    def run(index: int) -> None:
        try:
            results[index] = calls[index]()
        except BaseException as exc:  # noqa: BLE001 - shown by the assert below
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(calls))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    assert errors == []
    assert all(not thread.is_alive() for thread in threads)
    return [r for r in results if r is not None]


def _meet_at_the_gateway(monkeypatch: pytest.MonkeyPatch, chain: Chain, parties: int) -> None:
    """Every call waits in the Gateway's check until all are there: each has passed its
    own approval check and holds its hold before any reaches the permit step."""
    barrier = threading.Barrier(parties)
    real = chain.p3.check

    def check(*args: object, **kwargs: object) -> object:
        with contextlib.suppress(threading.BrokenBarrierError):
            barrier.wait(timeout=5)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(chain.p3, "check", check)


def test_two_calls_at_once_with_one_approval_send_once(monkeypatch: pytest.MonkeyPatch) -> None:
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    _meet_at_the_gateway(monkeypatch, chain, 2)
    results = _together([lambda: chain.call("run-1", approved, body=BODY)] * 2)
    assert sorted((r.stage, r.reason) for r in results) == [("APPROVAL", "USED"), ("SENT", "")]
    assert chain.exact_uses == {approved.approval_id: 1}
    assert len(chain.p3.transport.connections) == 1
    # both held 40 of the 100; the one that was not sent gave its hold back
    assert _kinds(chain).count("CALL_HOLD") == 2
    assert _sums(chain) == (0, 40)
    (sent,) = [r for r in results if r.sent]
    (lost,) = [r for r in results if not r.sent]
    assert _last_charge(chain) == f"charge-{lost.call_id}-not-sent"
    # (a CHARGE carries the allocation's sums, so the ledger counts every call hold of the
    # allocation as settled by it, G13; the sums above are what tells the two apart)
    assert chain.state().call_hold_settled(lost.call_id) is True
    chain.answer(sent, actual=33)
    assert _sums(chain) == (33, 0)


def test_two_calls_at_once_do_not_hold_more_than_the_allocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chain = _running()
    bodies = [body_of("first of two"), body_of("second of two")]
    approvals = [chain.owner_approves(body, max_cost=60) for body in bodies]
    results = _together(
        [
            lambda: chain.call("run-1", approvals[0], body=bodies[0]),
            lambda: chain.call("run-1", approvals[1], body=bodies[1]),
        ]
    )
    assert sorted((r.stage, r.reason) for r in results) == [
        ("HOLD", "ABOVE_ALLOCATION"),
        ("SENT", ""),
    ]
    assert _kinds(chain).count("CALL_HOLD") == 1
    assert _sums(chain) == (0, 60)
    assert len(chain.exact_uses) == 1
    assert len(chain.p3.transport.connections) == 1


def test_many_calls_at_once_keep_the_allocations_sums(monkeypatch: pytest.MonkeyPatch) -> None:
    chain = _running()
    bodies = [body_of(f"draft {n}") for n in range(8)]
    approvals = [chain.owner_approves(body, max_cost=10) for body in bodies]
    _meet_at_the_gateway(monkeypatch, chain, 8)

    def one(n: int) -> Callable[[], CallResult]:
        return lambda: chain.call("run-1", approvals[n], body=bodies[n])

    results = _together([one(n) for n in range(8)])
    assert all(r.sent for r in results)
    assert len({r.call_id for r in results}) == 8
    assert _sums(chain) == (0, 80)
    assert len(chain.p3.transport.connections) == 8

    def settle(n: int) -> Callable[[], CallResult]:
        def run() -> CallResult:
            chain.answer(results[n], actual=n)
            return results[n]

        return run

    _together([settle(n) for n in range(8)])
    assert _sums(chain) == (sum(range(8)), 0)
    assert chain.state().month_usage(DEC) == 100  # the allocation, not more


def test_the_uses_book_counts_a_use_once_whoever_asks() -> None:
    uses = ApprovalUses()
    wins: list[bool] = []
    barrier = threading.Barrier(16)

    def claim() -> None:
        barrier.wait(timeout=5)
        wins.append(uses.claim("appr-x", 1))

    threads = [threading.Thread(target=claim) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert wins.count(True) == 1
    assert uses.uses("appr-x") == 1
    assert uses.snapshot() == {"appr-x": 1}
    uses.revoke("appr-y")
    assert uses.revoked("appr-y")
    assert not uses.claim("appr-y", 1)
    assert uses.uses("appr-y") == 0
    assert uses.claim("appr-z", 2)
    assert uses.claim("appr-z", 2)
    assert not uses.claim("appr-z", 2)


# ---------------------------------------------------------------- 7. settling a call


def test_a_call_is_settled_once_and_only_by_its_own_entrance() -> None:
    chain = _running()
    result = chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY)
    assert result.outcome is not None
    entrance = _entrance(chain)
    with pytest.raises(EntranceRefusedError, match="CALL_NOT_UNKNOWN"):
        entrance.reconcile(result.outcome, actual=5)
    for bad in (-1, True, 1.5):
        with pytest.raises(EntranceRefusedError, match="BAD_COST"):
            entrance.answer(result.outcome, actual=bad)  # type: ignore[arg-type]
        with pytest.raises(EntranceRefusedError, match="BAD_COST"):
            entrance.reconcile(result.outcome, actual=bad)  # type: ignore[arg-type]
    entrance.answer(result.outcome, actual=30)
    assert _sums(chain) == (30, 0)
    entries = len(chain.raw_store.entries)
    with pytest.raises(EntranceRefusedError, match="CALL_NOT_OPEN"):
        entrance.answer(result.outcome, actual=30)
    with pytest.raises(EntranceRefusedError, match="CALL_NOT_OPEN"):
        entrance.answer_lost(result.outcome)
    assert len(chain.raw_store.entries) == entries
    # a call the entrance does not know: a refused one, a made-up one, another entrance's
    refused = chain.call("run-9", chain.owner_approves(BODY, max_cost=1), body=BODY)
    assert refused.outcome is not None
    forged = dataclasses.replace(result.outcome, call_id="call-w0-77")
    other = _running()
    theirs = other.call("run-1", other.owner_approves(BODY, max_cost=40), body=BODY)
    assert theirs.outcome is not None
    assert theirs.call_id == result.call_id  # the same name in another world
    for outcome in (refused.outcome, forged):
        with pytest.raises(EntranceRefusedError, match="UNKNOWN_CALL"):
            entrance.answer(outcome, actual=1)
        with pytest.raises(EntranceRefusedError, match="UNKNOWN_CALL"):
            entrance.answer_lost(outcome)
    # the other world's outcome names a call of this entrance that is settled already
    with pytest.raises(EntranceRefusedError, match="CALL_NOT_OPEN"):
        entrance.answer(theirs.outcome, actual=1)
    assert _sums(chain) == (30, 0)


def test_a_begun_call_that_ends_with_nothing_sent_gets_its_hold_back() -> None:
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    started = chain.call("run-1", approved, body=BODY, begin_only=True)
    assert (started.stage, started.order) == ("STARTED", RequestStep.INSPECTED)
    assert _sums(chain) == (0, 40)
    # the Gateway is stopped before the first write: the attempt ends, nothing left
    chain.p3.entrance.stop()
    assert started.dispatch is not None
    assert started.dispatch.nothing_sent
    chain.answer_lost(started)
    assert _sums(chain) == (0, 0)
    assert _last_charge(chain) == f"charge-{started.call_id}-not-sent"
    chain.answer_lost(started)  # again: nothing more
    assert _kinds(chain).count("CHARGE") == 1


def test_a_begun_call_that_was_partly_written_stays_held() -> None:
    chain = _running()
    chain.p3.transport.write_scripts.append([3])
    approved = chain.owner_approves(BODY, max_cost=40)
    started = chain.call("run-1", approved, body=BODY, begin_only=True)
    assert started.dispatch is not None
    started.dispatch.step()  # three bytes go out
    assert started.dispatch.bytes_sent == 3
    chain.p3.entrance.stop()
    assert not started.dispatch.nothing_sent
    chain.answer_lost(started)
    assert _sums(chain) == (0, 40)
    assert _last_charge(chain) == f"charge-{started.call_id}-unknown"


# ---------------------------------------------------------------- 8. the glue decides no stage


def test_the_glue_calls_the_entrance_and_none_of_the_stages_itself() -> None:
    """The chain tests' seven scenes and review P135's three go through ``Chain.call``,
    which is one call of the entrance: the glue no longer names a stage's part."""
    source = inspect.getsource(chain_module)
    for name in (
        "check_approval",
        "admit(",
        "egress_check",
        "hold_call",
        "check_issue",
        "check_call",
        "accept_receipt",
        "SendGate",
        "RequestRecordOrder",
        ".charge(",
        "restore_app.check",
    ):
        assert name not in source, name
    call = inspect.getsource(Chain.call)
    assert call.count("self.entrance.call(") == 1
    tree = ast.parse(textwrap.dedent(call))
    calls = {ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    assert calls == {
        "CallResult",
        "CallResult.of",
        "self.entrance.call",
        "egress_labels",
        "frozenset",  # the default label set
    }


def test_the_receipt_ends_with_the_calls_time_and_with_the_approval() -> None:
    """The entrance puts both ends on the Receipt (on the PEP's clock): the call's longest
    time, and what is left of the approval."""
    chain = _running()
    started = chain.call(
        "run-1", chain.owner_approves(BODY, max_cost=40), body=BODY, begin_only=True
    )
    assert started.dispatch is not None
    assert started.dispatch.receipt is not None
    now = chain.mono.now()
    assert started.dispatch.receipt.expires_mono == now + 60.0
    assert started.dispatch.receipt.approval_expires_mono == now + 600.0
    chain.mono.advance(60.0)  # the call's time is over before the first write
    while not started.dispatch.step():
        pass
    assert (started.dispatch.reason, started.dispatch.bytes_sent) == ("EXPIRED", 0)
    # an approval with ten seconds left: the Receipt ends with it
    other = body_of("signed long ago")
    approved = chain.owner_approves(other, max_cost=10)
    chain.wall.t = chain.wall.t + timedelta(seconds=590)
    late = chain.call("run-1", approved, body=other, begin_only=True)
    assert late.dispatch is not None
    assert late.dispatch.receipt is not None
    assert late.dispatch.receipt.approval_expires_mono == chain.mono.now() + 10.0
    chain.mono.advance(10.0)
    while not late.dispatch.step():
        pass
    assert (late.dispatch.reason, late.dispatch.bytes_sent) == ("EXPIRED", 0)
    assert late.dispatch.nothing_sent
    chain.answer_lost(late)
    assert chain.state().call_hold_settled(late.call_id) is True


# ---------------------------------------------------------------- 9. from the mutants


def test_the_allocation_is_of_this_run_and_of_this_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both are compared with the ledger's allocation: the run's id, and the plan the
    run's binding names."""
    chain = _running()
    chain.start_run("plan-2", "run-2")
    approved = chain.owner_approves(BODY, max_cost=10)
    real = chain.book.check_call

    def of_plan(plan: str) -> None:
        monkeypatch.setattr(
            chain.book,
            "check_call",
            lambda run_id, *, current_epoch, now: dataclasses.replace(
                real(run_id, current_epoch=current_epoch, now=now), run_plan_id=plan
            ),
        )

    # another run under the same plan as the allocation's
    of_plan("plan-1")
    other_run = _direct(chain, approved, run_id="run-2", alloc_id="alloc-run-1")
    assert (other_run.stage, other_run.reason) == ("BINDING", "ALLOCATION_OF_ANOTHER_RUN")
    # the same run, bound to another plan than the allocation's
    of_plan("plan-2")
    other_plan = _direct(chain, approved, run_id="run-1", alloc_id="alloc-run-1")
    assert (other_plan.stage, other_plan.reason) == ("BINDING", "ALLOCATION_OF_ANOTHER_RUN")
    assert "CALL_HOLD" not in _kinds(chain)
    assert chain.exact_uses == {}


def test_a_pep_answer_without_a_mark_is_a_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    """No mark, no send: an answer that carries neither a mark nor a reason ends the call
    at EGRESS, and the PEP's send is not reached."""
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    events: list[str] = []
    _spy(monkeypatch, events, chain.p3, "send", "send")
    monkeypatch.setattr(chain.p3, "check", lambda *a, **k: entry.CheckAnswer(None, None))
    result = chain.call("run-1", approved, body=BODY)
    assert (result.stage, result.reason) == ("EGRESS", "NO_MARK")
    assert events == []
    _hold_given_back(chain, result, used=False)


def test_a_fault_after_the_hold_went_back_does_not_give_it_back_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hold is given back once. A fault that arrives after it went back (here: while
    the outcome is made) is raised as it is; no second CHARGE is tried."""
    chain = _running()
    body = body_of("to an unknown epoch")
    approved = chain.owner_approves(body, max_cost=40)

    class Faulty(CallOutcome):
        def __init__(self, stage: str, *rest: object, **more: object) -> None:
            if stage == "EGRESS":
                raise RuntimeError("a part broke")
            super().__init__(stage, *rest, **more)  # type: ignore[arg-type]

    monkeypatch.setattr(chain.p3, "check", lambda *a, **k: entry.CheckAnswer(None, "REFUSED"))
    monkeypatch.setattr(send_entrance, "CallOutcome", Faulty)
    events: list[str] = []
    _spy(monkeypatch, events, chain.ledger, "charge", "charge")
    with pytest.raises(RuntimeError, match="a part broke"):
        chain.call("run-1", approved, body=body)
    # (the ledger would take the same CHARGE again as a repeat; the entrance does not ask)
    assert events == ["charge"]
    assert _kinds(chain)[-2:] == ["CALL_HOLD", "CHARGE"]
    assert _kinds(chain).count("CHARGE") == 1
    assert _sums(chain) == (0, 0)
    assert _nothing_left(chain)


def test_the_door_takes_the_final_inspector_only_and_no_mark_of_another_kind() -> None:
    chain = _running()
    with pytest.raises(TypeError, match="FinalEgressInspector"):
        PepEntrance(
            pep_instance_id="pep-x",
            revocation_gen=1,
            access_epoch=6,
            clock=chain.mono,
            wall=chain.wall.now,
            transport=FakeTransport(),
            margin=0.5,
            instances=FakePepInstances(),
            registry=chain.registry,
            key=SEAL_KEY,
            inspector=object(),  # type: ignore[arg-type]
            credentials=lambda destination_id: None,
            receipt_verifier=HmacReceiptVerifier(secrets.token_bytes(32), key_generation=1),
            ledger_id=LEDGER_ID,
            owner_epoch=5,
        )
    # a mark of another kind is answered, not raised (also one that cannot be looked up)
    door = _door(chain)
    sealed = _sealed(chain)
    for index, mark in enumerate(([], {}, object(), None, "mark")):
        refused = door.send(_marked(chain, f"rcpt-k{index}", sealed), mark, sealed)
        assert (refused.reason, refused.refused_at) == ("NOT_CHECKED", "EGRESS")
        assert refused.nothing_sent
    assert _nothing_left(chain)
