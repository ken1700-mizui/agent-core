"""G11 (pre-3a): the parts of G02-G10 joined into one chain, with Fakes only.

docs/reviews/G11_CHAIN.md. One owner-approved call goes: SpendApproval and
RunPlanBinding (G03) -> ALLOCATE (G02) -> the month boundary (G04) -> the SAG checks
(G08) -> the sealed request and EgressCheck (G05) -> the send gate (G06) -> the hold and
CHARGE (G02, G06b-g) -> revocation in two steps (G09, G10) -> the restore gate (G09,
G10). ``pre3a_support.chain`` carries values between the parts and decides nothing;
every refusal asserted here names the stage and the part's own reason.

The seven scenes of the instruction are ``test_s1_`` to ``test_s7_``. ``test_gap_``
tests fix today's behaviour where a mouth is missing between two parts (the document's
list), so the list is checked, not only written. G12 (docs/reviews/G12_GAP_FIXES.md)
closed GAP-4/6 at the gate, GAP-5, GAP-7, GAP-9 and GAP-19: their tests are now
``test_closed_`` and assert the opposite of what G11 found, by the part alone; the scenes
pass by the parts' own checks (stage ``HOLD`` is the Spend Ledger's refusal). No socket
leaves the process, no file is written, no real clock is read.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent_core.adapters.p1_folder import P1Folder, WitnessFolder
from agent_core.ports.witness import CostCheckpointBody, SpendReleaseBody, witness_hash
from agent_core.runtime.restore_gate import (
    RestoreRefusedError,
    WitnessHeadMark,
    epoch_bound_action,
)
from agent_core.safety.revocation import (
    Evidence,
    EvidenceKind,
    RevocationCause,
    RevocationState,
)
from agent_core.safety.sag_checks import Label, RequestStep
from agent_core.spend.binding import BindingState
from agent_core.spend.chain import entry_hash
from agent_core.spend.errors import SpendRefusedError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.types import Allocate, MonthStop, SignedEntry, UsageFloor
from agent_core.types.safety import SecretKey
from agent_core_egress.check import Approval
from agent_core_egress.destination import DataLabel
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.gate import (
    AttemptState,
    Receipt,
    ReceiptState,
    SendGate,
    may_retry_automatically,
)
from agent_core_egress.request import SealedRequest, request_hash, seal
from pre3a_support.chain import (
    CANARY,
    DEC,
    DEST,
    JAN,
    LEDGER_ID,
    OTHER_DEST,
    PATH,
    SEAL_KEY,
    SECRET,
    ApprovedCall,
    Backup,
    CallResult,
    Chain,
    FakeP3,
    action_digest,
    bare,
    body_of,
    owner_signer,
    p1_signer,
)
from pre3a_support.egress_fakes import FakeConnection, FakePepInstances, FakeTransport

TEXT = "the draft the owner read and approved"
BODY = body_of(TEXT)
SCOPE = f"egress:{DEST}"


def _world(*, via_admin: bool = False, cap: int = 300, envelope: int = 300) -> Chain:
    """A started P1: three run plans of 100 approved, one envelope for December."""
    chain = Chain(via_admin=via_admin)
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100), ("plan-3", 100))
    chain.owner_opens_envelope("envl-1", amount=envelope, monthly_cap=cap)
    return chain


def _running(**kw: object) -> Chain:
    chain = _world(**kw)  # type: ignore[arg-type]
    chain.start_run("plan-1", "run-1")
    return chain


def _kinds(chain: Chain) -> list[str]:
    return [entry.body.kind for entry in chain.raw_store.entries]


def _wire(chain: Chain) -> list[bytes]:
    return [bytes(conn.received) for conn in chain.p3.transport.connections]


def _nothing_left(chain: Chain) -> bool:
    """No call reached the transport: not one open, not one byte."""
    return chain.p3.transport.events == []


def _attempt(result: CallResult) -> AttemptState:
    """The attempt's state now (read through a call, so a type checker does not hold on
    to an earlier value)."""
    assert result.dispatch is not None
    return result.dispatch.state


def _sealed(
    chain: Chain, body: bytes, max_cost: int, *, path: str = PATH, dest: str = DEST
) -> SealedRequest:
    """The sealed request the chain makes of ``body`` (the same seal as ``Chain.call``)."""
    request = chain.build(body, path, dest)
    action = action_digest(dest, request_hash(request, SEAL_KEY), max_cost)
    return seal(
        request, labels=frozenset({DataLabel.INTERNAL}), action_hash=bare(action), key=SEAL_KEY
    )


def _reason(call: Callable[[], object]) -> str:
    with pytest.raises(SpendRefusedError) as exc:
        call()
    return exc.value.reason


# ---------------------------------------------------------------- scene 1: the good path


@pytest.mark.parametrize("via_admin", [False, True], ids=["store", "admin-channel"])
def test_s1_an_approved_call_passes_every_gate_and_its_charge_matches_the_ledger(
    via_admin: bool,
) -> None:
    chain = _running(via_admin=via_admin)
    approved = chain.owner_approves(BODY, max_cost=40)
    result = chain.call("run-1", approved, body=BODY)
    assert (result.stage, result.order) == ("SENT", RequestStep.SENT)
    assert _attempt(result) is AttemptState.REQUEST_SENT_POSSIBLY
    # exactly the approved body went out, once, to the approved destination
    (wire,) = _wire(chain)
    assert wire.endswith(b"\r\n\r\n" + BODY)
    assert chain.p3.transport.connections[0].destination_id == DEST
    assert chain.p3.entrance.receipt_state(result.receipt_id) is ReceiptState.USED
    assert chain.exact_uses == {approved.approval_id: 1}
    assert len(chain.sag_audit.records) == 1
    assert chain.sag_audit.records[0].allowed
    assert chain.request_records == [approved.request_hash]

    chain.answer(result, actual=25)
    assert _attempt(result) is AttemptState.COMPLETED
    chain.finish_run("run-1")
    # the ledger: one allocation, the call's hold (G12), one charge of the real cost
    # in the hold's place, the rest released
    assert _kinds(chain) == [
        "FIRST_START",
        "ENVELOPE_OPEN",
        "ALLOCATE",
        "CALL_HOLD",
        "CHARGE",
        "RELEASE",
    ]
    state = chain.state()
    view = state.allocation("alloc-run-1")
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown, view.released) == (25, 0, 75)
    assert (state.month_usage(DEC), state.month_total(DEC)) == (25, 25)
    assert not state.month_stopped(DEC)
    binding = chain.book.binding_for_run("run-1")
    assert binding is not None
    assert binding.state is BindingState.CONSUMED
    # the witness: the release with what was used, and a checkpoint of the ledger's head
    bodies = [record.body for record in chain.witness.records]
    assert SpendReleaseBody(kind="SPEND_RELEASE", allocation_id="alloc-run-1", amount_used=25) in (
        bodies
    )
    last = bodies[-1]
    assert isinstance(last, CostCheckpointBody)
    head = chain.raw_store.entries[-1]
    assert (last.ledger_seq, last.ledger_hash) == (head.seq, entry_hash(head))
    assert [(m.month, m.confirmed, m.held) for m in last.months] == [(DEC, 25, 0)]
    assert chain.durable.mark == WitnessHeadMark(
        seq=chain.witness.head_seq, record_hash=chain.witness.head_hash
    )
    if via_admin:  # G07: every ledger write went through the admin channel, as P1's uid
        outcomes = [r for r in chain.admin_audit.records if r.stage == "OUTCOME"]
        assert {r.kind for r in outcomes if r.kind} == set(_kinds(chain))
        assert all(r.answer != "REFUSED" for r in outcomes)


def test_s1_an_approval_passes_once() -> None:
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    assert chain.call("run-1", approved, body=BODY).sent
    again = chain.call("run-1", approved, body=BODY)
    assert (again.stage, again.reason) == ("APPROVAL", "USED")
    assert len(_wire(chain)) == 1


def test_s1_a_signature_that_is_not_the_owners_does_not_pass() -> None:
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    other = Chain()  # another world with the same fake owner key would sign the same
    other.owner_channel = type(chain.owner_channel)(SecretKey(b"x" * 32))
    forged = other.owner_approves(BODY, max_cost=40)
    result = chain.call(
        "run-1",
        ApprovedCall(forged.signed, approved.destination_id, approved.request_hash, 40),
        body=BODY,
    )
    assert (result.stage, result.reason) == ("APPROVAL", "FORGED")
    assert _nothing_left(chain)


def test_s1_two_runs_two_calls_and_the_ledger_adds_up() -> None:
    chain = _running()
    chain.start_run("plan-2", "run-2")
    costs = {"run-1": 30, "run-2": 55}
    for run_id, actual in costs.items():
        body = body_of(f"draft for {run_id}")
        result = chain.call(run_id, chain.owner_approves(body, max_cost=60), body=body)
        assert result.sent
        chain.answer(result, actual=actual)
        chain.finish_run(run_id)
    state = chain.state()
    assert state.month_usage(DEC) == 85
    assert state.envelope_remaining("envl-1") == 300 - 85
    assert [
        w.endswith(body_of(f"draft for {r}")) for w, r in zip(_wire(chain), costs, strict=True)
    ] == [
        True,
        True,
    ]


def test_s1_two_calls_of_one_run_are_charged_as_their_sum() -> None:
    chain = _running()
    for text, actual in (("the first draft", 30), ("the second draft", 20)):
        body = body_of(text)
        result = chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
        chain.answer(result, actual=actual)
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown) == (50, 0)
    chain.finish_run("run-1")
    assert chain.state().month_usage(DEC) == 50
    assert _kinds(chain).count("CHARGE") == 2


# ---------------------------------------------------------------- scene 2: not what was approved


@pytest.mark.parametrize(
    "change",
    [
        {"body": body_of(TEXT + "!")},
        {"body": body_of(TEXT.replace("draft", "drafT"))},
        {"destination_id": OTHER_DEST},
        {"path": "/v1/files/a"},
        {"max_cost": 41},
    ],
    ids=["one-more-letter", "one-letter-changed", "other-destination", "other-path", "more-cost"],
)
def test_s2_a_call_that_differs_from_the_approved_one_stops(change: dict[str, object]) -> None:
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    args: dict[str, object] = {"body": BODY}
    args.update(change)
    result = chain.call("run-1", approved, **args)  # type: ignore[arg-type]
    assert (result.stage, result.reason) == ("APPROVAL", "WRONG_ACTION")
    assert result.order is RequestStep.SAG_ADMITTED
    assert _nothing_left(chain)
    assert chain.exact_uses == {}
    assert _kinds(chain) == ["FIRST_START", "ENVELOPE_OPEN", "ALLOCATE"]
    # the approval is not burnt: the approved call itself still passes
    assert chain.call("run-1", approved, body=BODY).sent
    assert _wire(chain)[0].endswith(BODY)


def test_s2_the_gateway_refuses_on_its_own_when_p1_did_not() -> None:
    """Defence in depth: EgressCheck compares the sealed request with the approval, also
    when the caller never ran the P1 check."""
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    owner_saw = Approval(
        action_hash=bare(approved.signed.approval.action_hash),
        request_hash=approved.request_hash,
    )
    internal = frozenset({DataLabel.INTERNAL})
    for body, destination_id in ((body_of(TEXT + "!"), DEST), (BODY, OTHER_DEST)):
        request = chain.build(body, PATH, destination_id)
        # sealed under the approved action, and under the action of what is really sent
        actual = bare(action_digest(destination_id, request_hash(request, SEAL_KEY), 40))
        for action in (owner_saw.action_hash, actual):
            sealed = seal(request, labels=internal, action_hash=action, key=SEAL_KEY)
            # G14: the PEP's door answers with the reason and gives no mark to send with
            answer = chain.p3.check(
                sealed,
                action_hash=owner_saw.action_hash,
                request_hash=owner_saw.request_hash,
                access_epoch=6,
            )
            assert (answer.mark, answer.refused) == (None, "APPROVAL_MISMATCH")
    # the approved request itself passes the same check
    good = seal(chain.build(BODY), labels=internal, action_hash=owner_saw.action_hash, key=SEAL_KEY)
    passed = chain.p3.check(
        good, action_hash=owner_saw.action_hash, request_hash=owner_saw.request_hash, access_epoch=6
    )
    assert passed.mark is not None
    assert passed.refused is None
    assert _nothing_left(chain)


def test_s2_a_run_above_its_plan_and_a_call_above_its_allocation_stop() -> None:
    chain = _world()
    assert _reason(lambda: chain.start_run("plan-1", "run-1", max_cost=101)) == "COST_ABOVE_PLAN"
    assert _reason(lambda: chain.start_run("plan-9", "run-9")) == "NOT_IN_PLAN"
    assert _kinds(chain) == ["FIRST_START", "ENVELOPE_OPEN"]
    chain.start_run("plan-1", "run-1")
    assert _reason(lambda: chain.start_run("plan-1", "run-1b")) == "PLAN_ALREADY_BOUND"
    # a call approved for more than the allocation has left
    big = chain.owner_approves(BODY, max_cost=101)
    result = chain.call("run-1", big, body=BODY)
    # G12: the Spend Ledger itself refuses the hold (it was the glue's look in G11)
    assert (result.stage, result.reason) == ("HOLD", "ABOVE_ALLOCATION")
    assert chain.exact_uses == {}  # refused before the approval was used
    first = chain.call("run-1", chain.owner_approves(BODY, max_cost=70), body=BODY)
    chain.answer(first, actual=70)
    second_body = body_of("a second draft")
    second = chain.call("run-1", chain.owner_approves(second_body, max_cost=31), body=second_body)
    assert (second.stage, second.reason) == ("HOLD", "ABOVE_ALLOCATION")
    assert len(_wire(chain)) == 1
    assert _kinds(chain).count("CALL_HOLD") == 1  # a refused hold leaves no record


# ---------------------------------------------------------------- scene 3: the month's limits


def test_s3_an_allocation_above_the_month_cap_or_the_envelope_stops() -> None:
    chain = _world(cap=250, envelope=250)
    chain.start_run("plan-1", "run-1")
    chain.start_run("plan-2", "run-2")
    assert _reason(lambda: chain.start_run("plan-3", "run-3")) == "OVER_MONTH_CAP"
    assert _kinds(chain).count("ALLOCATE") == 2
    binding = chain.book.binding_for_plan("plan-3")
    assert binding is not None
    # G12 (was GAP-19, where the refused Run kept its plan BOUND for good): the binding
    # of a Run whose ALLOCATE was refused ends void
    assert binding.state is BindingState.VOID
    result = chain.call("run-3", chain.owner_approves(BODY, max_cost=10), body=BODY)
    # G13 changed this expectation: a call asks for its Run's live binding first (before:
    # the ledger's own ("HOLD", "UNKNOWN_ALLOCATION"), which still holds behind it)
    assert (result.stage, result.reason) == ("BINDING", "BINDING_VOID")
    with pytest.raises(SpendRefusedError, match=r"^UNKNOWN_ALLOCATION$"):
        chain.ledger.hold_call(alloc_id="alloc-run-3", hold_id="h-x", month=DEC, amount=10)
    assert _nothing_left(chain)
    # the void binding is of no use, under the old approval, for any run id
    assert _reason(lambda: chain.start_run("plan-3", "run-3")) == "BINDING_VOID"
    assert _reason(lambda: chain.start_run("plan-3", "run-3b")) == "BINDING_VOID"
    # the same plan is bound again only under a new approval of the owner
    chain.owner_spend_approval(("plan-3", 50), approval_id="appr-2")
    assert _reason(lambda: chain.start_run("plan-3", "run-3b")) == "BINDING_OF_ANOTHER_APPROVAL"
    assert (
        _reason(lambda: chain.start_run("plan-3", "run-3", approval_id="appr-2"))
        == "RUN_ALREADY_BOUND"
    )
    again = chain.start_run("plan-3", "run-3b", approval_id="appr-2")
    assert (again.approval_id, again.state) == ("appr-2", BindingState.BOUND)
    assert chain.state().month_usage(DEC) == 250
    assert chain.call("run-3b", chain.owner_approves(BODY, max_cost=10), body=BODY).sent


def _overrun(chain: Chain) -> SignedEntry:
    """Run 1's call costs 130 against an allocation of 100: the month stops."""
    result = chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY)
    chain.answer(result, actual=130)
    (stop,) = [e for e in chain.raw_store.entries if isinstance(e.body, MonthStop)]
    return stop


def test_s3_a_stopped_month_passes_nothing_until_the_owner_resumes_it() -> None:
    chain = _running()
    chain.start_run("plan-2", "run-2")
    stop = _overrun(chain)
    assert isinstance(stop.body, MonthStop)
    assert (stop.body.month, stop.body.reason) == (DEC, "ALLOCATION_OVERRUN")
    assert chain.state().month_stopped(DEC)
    sent_before = len(_wire(chain))
    # no new Run, and no call of a Run that already has its allocation
    assert _reason(lambda: chain.start_run("plan-3", "run-3")) == "MONTH_STOPPED"
    body = body_of("run 2's draft")
    approved = chain.owner_approves(body, max_cost=40)
    held = chain.call("run-2", approved, body=body)
    # G12 (was GAP-5): the ledger refuses the hold of a stopped month
    assert (held.stage, held.reason) == ("HOLD", "MONTH_STOPPED")
    assert len(_wire(chain)) == sent_before
    assert approved.approval_id not in chain.exact_uses  # and the approval is not used
    # a resume that the owner did not sign changes nothing
    forged = HmacSha256Signer(key=b"z" * 32, key_id="owner-spend-1")
    with pytest.raises(SpendRefusedError) as exc:
        chain.ledger.resume_month(
            month=DEC,
            stop_no=stop.body.stop_no,
            stop_hash=entry_hash(stop),
            owner_signature=forged.sign(b"anything"),
        )
    assert exc.value.reason == "OWNER_SIGNATURE"
    assert chain.call("run-2", approved, body=body).reason == "MONTH_STOPPED"
    # the owner's MONTH_RESUME lifts it
    chain.owner_resumes(stop)
    assert not chain.state().month_stopped(DEC)
    assert chain.call("run-2", approved, body=body).sent
    assert _kinds(chain)[-2:] == ["MONTH_RESUME", "CALL_HOLD"]


def test_s3_a_month_over_its_cap_stays_stopped_and_the_next_month_is_open() -> None:
    chain = _running(cap=120, envelope=120)
    stop = _overrun(chain)  # 130 against a cap of 120
    assert chain.state().month_total(DEC) == 130
    assert _reason(lambda: chain.owner_resumes(stop)) == "STILL_OVER"
    assert chain.state().month_stopped(DEC)
    assert _reason(lambda: chain.start_run("plan-2", "run-2")) == "MONTH_STOPPED"
    # the month changes: December stays stopped, January takes a new envelope and Run
    chain.wall.t = datetime(2027, 1, 2, 9, 0, tzinfo=UTC)
    chain.owner_opens_envelope("envl-2", month=JAN, amount=120, monthly_cap=120)
    chain.start_run("plan-3", "run-3")
    result = chain.call("run-3", chain.owner_approves(BODY, max_cost=40), body=BODY)
    assert result.sent
    state = chain.state()
    assert state.month_stopped(DEC)
    assert not state.month_stopped(JAN)
    assert state.allocation("alloc-run-3").month == JAN  # type: ignore[union-attr]
    # December's Run does not go on in January (E 39: a new Run, approval and ALLOCATE)
    old = chain.call("run-1", chain.owner_approves(BODY, max_cost=1), body=BODY)
    # the ledger names the month first: the hold is for January, the allocation December's
    assert (old.stage, old.reason) == ("HOLD", "HOLD_MONTH_MISMATCH")


def test_s3_no_call_starts_too_close_to_the_month_boundary() -> None:
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    chain.wall.t = datetime(2026, 12, 31, 23, 40, tzinfo=UTC)  # 60 s + the 30 min margin
    result = chain.call("run-1", approved, body=BODY)
    assert (result.stage, result.reason) == ("MONTH", "NEAR_MONTH_BOUNDARY")
    assert _nothing_left(chain)
    chain.wall.t = datetime(2026, 12, 31, 23, 20, tzinfo=UTC)
    assert chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY).sent


# ---------------------------------------------------------------- scene 4: outcome unknown


def test_s4_a_lost_answer_is_unknown_keeps_the_hold_and_is_not_sent_again() -> None:
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=40)
    result = chain.call("run-1", approved, body=BODY)
    assert result.sent
    chain.answer_lost(result)
    assert result.dispatch is not None
    assert result.dispatch.state is AttemptState.OUTCOME_UNKNOWN
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown, view.usage) == (0, 40, 100)
    # nothing sends it again: not the gate, not the approval, not the retry rule
    # (G14: the gate is behind the PEP's door, which takes the Receipt with every send;
    # the same Receipt a second time is refused at the door, before the gate's claim.
    # Before G14 the test called the gate itself and read RECEIPT_NOT_ISSUED.)
    # G15: the Receipt as P1 handed it over, with P1's mark, a second time: its one-time
    # number is spent (before G15 the door answered RECEIPT_EXISTS from the gate's
    # table). The gate's own form of it, without the mark, is not a Receipt to the door.
    assert result.dispatch.receipt is not None
    again = chain.p3.push(chain.p3.receipts[-1], _sealed(chain, BODY, 40))
    assert (again.state, again.reason) == (
        AttemptState.ABORTED_BEFORE_DISPATCH,
        "RECEIPT_REPLAYED",
    )
    bare = chain.p3.push(result.dispatch.receipt.model_dump(), _sealed(chain, BODY, 40))
    assert (bare.state, bare.reason) == (AttemptState.ABORTED_BEFORE_DISPATCH, "BAD_RECEIPT")
    retry = chain.call("run-1", approved, body=BODY)
    assert (retry.stage, retry.reason) == ("APPROVAL", "USED")
    assert not may_retry_automatically(
        declares_no_billing_or_side_effects=False,
        external_guarantee="none",
        budget_reservable=True,
        is_model_call=True,
    )
    assert len(_wire(chain)) == 1
    # the hold stays while it is unknown: the same charge again changes nothing
    entries = len(chain.raw_store.entries)
    chain.ledger.charge(
        alloc_id="alloc-run-1",
        charge_id=f"charge-{result.call_id}-unknown",
        actual_confirmed=0,
        pending_unknown=40,
    )
    assert len(chain.raw_store.entries) == entries
    assert chain.state().month_usage(DEC) == 100
    # the real cost is learned later: it replaces the pending amount, it is not added
    chain.reconcile(result, actual=30)
    chain.finish_run("run-1")
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown, view.released) == (30, 0, 70)
    assert chain.state().month_usage(DEC) == 30


def test_s4_a_write_that_fails_after_a_byte_is_unknown_and_held() -> None:
    chain = _running()
    chain.p3.transport.write_scripts.append(["fail_after_send"])
    result = chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY)
    assert result.dispatch is not None
    assert (result.stage, result.dispatch.state) == ("GATE", AttemptState.OUTCOME_UNKNOWN)
    assert result.order is RequestStep.INSPECTED  # never marked SENT
    chain.answer_lost(result)
    chain.finish_run("run-1")  # the Run ends with the outcome still unknown
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert (view.pending_unknown, view.released, view.usage) == (40, 60, 40)
    assert chain.state().month_usage(DEC) == 40
    assert len(chain.p3.transport.connections) == 1


def test_s4_an_unknown_cost_still_counts_when_another_call_runs_over() -> None:
    chain = _running()
    lost = chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY)
    chain.answer_lost(lost)
    body = body_of("a second draft")
    second = chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
    chain.answer(second, actual=70)  # 70 confirmed and 40 still unknown, against 100
    state = chain.state()
    view = state.allocation("alloc-run-1")
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown, view.usage, view.overrun) == (
        70,
        40,
        110,
        True,
    )
    assert state.month_usage(DEC) == 110
    assert state.month_stopped(DEC)
    assert _kinds(chain)[-1] == "MONTH_STOP"


def test_s4_a_send_that_definitely_failed_holds_nothing_but_uses_the_approval() -> None:
    chain = _running()
    chain.p3.transport.open_faults.append("fail")
    approved = chain.owner_approves(BODY, max_cost=40)
    result = chain.call("run-1", approved, body=BODY)
    assert result.dispatch is not None
    assert (result.stage, result.dispatch.state, result.dispatch.reason) == (
        "GATE",
        AttemptState.FAILED_DEFINITE,
        "OPEN_FAILED",
    )
    # the hold taken before the permit is given back: nothing left the host
    assert _kinds(chain) == ["FIRST_START", "ENVELOPE_OPEN", "ALLOCATE", "CALL_HOLD", "CHARGE"]
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown) == (0, 0)
    # no automatic second try: the owner approves again for a new attempt
    assert chain.call("run-1", approved, body=BODY).reason == "USED"
    assert chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY).sent


# ---------------------------------------------------------------- scene 5: revocation


def test_s5_after_a_revocation_no_permit_is_issued_until_it_is_enforced() -> None:
    chain = _running()
    before = chain.call("run-1", chain.owner_approves(BODY, max_cost=10), body=BODY)
    assert before.sent
    record = chain.record_revocation(RevocationCause.PERMISSION_REVOKED, SCOPE)
    assert chain.revocations.state(record.revocation_gen) is RevocationState.RECORDED
    approved = chain.owner_approves(BODY, max_cost=10)
    refused = chain.call("run-1", approved, body=BODY)
    assert (refused.stage, refused.reason) == ("PERMIT", "REVOCATION_NOT_ENFORCED")
    assert refused.order is RequestStep.RECORD_STORED
    assert chain.exact_uses.get(approved.approval_id, 0) == 0  # the approval is not spent
    assert len(_wire(chain)) == 1
    # the PEP takes the new generation and acknowledges: ENFORCED, permits again
    ack, confirmed = chain.revoke_at_pep(record)
    assert (ack.started_before, ack.close_failed) == ((f"att-{before.call_id}",), ())
    assert confirmed.enforced == (record.revocation_gen,)
    assert chain.revocations.state(record.revocation_gen) is RevocationState.ENFORCED
    assert chain.revocations.to_reconcile == (f"att-{before.call_id}",)
    assert chain.call("run-1", approved, body=BODY).sent
    # the witnessed floor was raised before the generation was
    assert chain.generations.revocation_gen == record.revocation_gen == chain.p3.revocation_gen


def test_s5_a_revocation_closes_a_request_that_is_partly_written() -> None:
    chain = _running()
    chain.p3.transport.write_scripts.append([5])
    result = chain.call(
        "run-1", chain.owner_approves(BODY, max_cost=10), body=BODY, begin_only=True
    )
    assert result.stage == "STARTED"
    assert result.dispatch is not None
    assert not result.dispatch.step()  # five bytes are out
    record = chain.record_revocation(RevocationCause.APPROVAL_WITHDRAWN, SCOPE)
    ack, confirmed = chain.revoke_at_pep(record)
    assert confirmed.counted
    assert ack.started_before == (f"att-{result.call_id}",)
    assert chain.p3.transport.connections[0].closed
    assert (result.dispatch.state, result.dispatch.reason) == (
        AttemptState.OUTCOME_UNKNOWN,
        "REVOKED",
    )
    assert result.dispatch.step()  # ended: no further byte
    assert len(bytes(chain.p3.transport.connections[0].received)) == 5
    chain.answer_lost(result)  # five bytes left: the cost stays held
    assert chain.state().allocation("alloc-run-1").pending_unknown == 10  # type: ignore[union-attr]


def test_s5_a_pep_whose_close_failed_is_trusted_only_after_it_is_stopped() -> None:
    chain = _running()
    old_pep = chain.p3
    old_pep.transport.write_scripts.append([5])
    result = chain.call(
        "run-1", chain.owner_approves(BODY, max_cost=10), body=BODY, begin_only=True
    )
    assert result.dispatch is not None
    assert not result.dispatch.step()

    def close_fails(_conn: FakeConnection) -> None:
        raise OSError("close failed")

    old_pep.transport.on_close = close_fails
    first = chain.record_revocation(RevocationCause.PERMISSION_REVOKED, SCOPE)
    ack, confirmed = chain.revoke_at_pep(first)
    assert ack.close_failed == (f"att-{result.call_id}",)
    assert (confirmed.counted, confirmed.reason) == (False, "ACK_CLOSE_FAILED")
    assert chain.revocations.state(first.revocation_gen) is RevocationState.RECORDED
    approved = chain.owner_approves(BODY, max_cost=10)
    assert chain.call("run-1", approved, body=BODY).reason == "REVOCATION_NOT_ENFORCED"
    # a later, clean acknowledgement of the same PEP does not make it trusted (G10 C-1)
    second = chain.record_revocation(RevocationCause.APPROVAL_WITHDRAWN, SCOPE)
    ack2, confirmed2 = chain.revoke_at_pep(second)
    assert ack2.close_failed == ()
    assert (confirmed2.counted, confirmed2.enforced) == (False, ())
    for gen in (first.revocation_gen, second.revocation_gen):
        assert chain.revocations.state(gen) is RevocationState.RECORDED
    assert chain.call("run-1", approved, body=BODY).reason == "REVOCATION_NOT_ENFORCED"
    assert chain.exact_uses.get(approved.approval_id, 0) == 0
    # the Supervisor confirms the PEP's process is stopped: both are enforced
    stopped = chain.revocations.confirm(
        Evidence(
            kind=EvidenceKind.PROCESS_STOPPED,
            pep_instance_id=old_pep.pep_instance_id,
            revocation_gen=second.revocation_gen,
        )
    )
    assert stopped.enforced == (first.revocation_gen, second.revocation_gen)
    # a new PEP instance carries the next calls; the stopped one sent nothing more
    new_pep = chain.start_pep()
    assert new_pep.pep_instance_id != old_pep.pep_instance_id
    assert chain.call("run-1", approved, body=BODY).sent
    assert len(old_pep.transport.connections) == 1
    assert len(bytes(old_pep.transport.connections[0].received)) == 5
    assert _wire(chain)[0].endswith(BODY)


# ---------------------------------------------------------------- scene 6: crash and restore


def _history() -> tuple[Chain, Backup]:
    """Run 1 ends (25 used), the backup is taken, then Run 2 ends (60 used): the backup
    does not know Run 2."""
    chain = _running()
    first = chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY)
    chain.answer(first, actual=25)
    chain.finish_run("run-1")
    backup = chain.backup()
    chain.start_run("plan-2", "run-2")
    body = body_of("run 2's draft")
    second = chain.call("run-2", chain.owner_approves(body, max_cost=70), body=body)
    chain.answer(second, actual=60)
    chain.finish_run("run-2")
    assert chain.state().month_usage(DEC) == 85
    return chain, backup


def _no_witness(chain: Chain) -> None:
    chain.witness.reachable = False


def _no_mark(chain: Chain) -> None:
    chain.durable.mark = None


def _stale_mark(chain: Chain) -> None:
    first = chain.witness.records[0]
    chain.durable.mark = WitnessHeadMark(seq=1, record_hash=witness_hash(first))


def _witness_back_to_the_backup(chain: Chain, backup: Backup) -> None:
    chain.witness.truncate(backup.witness_seq)


def _witness_older_than_the_backup(chain: Chain, backup: Backup) -> None:
    chain.witness.truncate(backup.witness_seq - 1)


@pytest.mark.parametrize(
    ("damage", "reasons"),
    [
        (lambda c, b: _no_witness(c), ("WITNESS_UNREACHABLE",)),
        (lambda c, b: _no_mark(c), ("WITNESS_HEAD_UNCONFIRMED",)),
        (lambda c, b: _stale_mark(c), ("WITNESS_HEAD_UNCONFIRMED",)),
        (_witness_back_to_the_backup, ("WITNESS_ROLLED_BACK",)),
        (_witness_older_than_the_backup, ("WITNESS_ROLLED_BACK",)),
    ],
    ids=["no-witness", "no-mark", "old-mark", "witness-rolled-back", "witness-behind-backup"],
)
def test_s6_a_restore_stops_when_the_witness_is_missing_old_or_rolled_back(
    damage: Callable[[Chain, Backup], None], reasons: tuple[str, ...]
) -> None:
    chain, backup = _history()
    damage(chain, backup)
    decision, restored = chain.restore(backup)
    assert decision.blocked == reasons
    assert not decision.open
    assert decision.void_approvals == frozenset({"appr-1"})  # R7 holds also when blocked
    assert decision.new_generations is None
    assert dict(decision.usage_floor) == {}
    # nothing runs, spends or sends
    assert _reason(lambda: restored.start_run("plan-3", "run-3")) == "RESTORE_BLOCKED"
    assert {b.state for b in restored.book.bindings()} == {BindingState.VOID}
    result = restored.call("run-1", restored.owner_approves(BODY, max_cost=1), body=BODY)
    assert (result.stage, result.reason) == ("RESTORE", reasons[0])
    assert restored.raw_store.entries == list(backup.entries)


def test_s6_after_a_restore_old_approvals_and_spent_budget_do_not_come_back() -> None:
    chain, backup = _history()
    old_pep, old_gens = chain.p3, chain.generations
    decision, restored = chain.restore(backup)
    assert decision.open
    assert decision.blocked == ()
    # R6: the restored ledger is behind; the month counts what the witness saw
    assert decision.ledger_rolled_back
    assert dict(decision.usage_floor) == {DEC: 85}
    # G12 (was GAP-9): the correction is a record of the ledger, tied to the witness head
    assert restored.state().month_usage(DEC) == 85
    floor = restored.raw_store.entries[len(backup.entries)].body
    assert isinstance(floor, UsageFloor)
    assert (floor.month, floor.floor) == (DEC, 85)
    assert (floor.witness_seq, floor.witness_hash) == (
        decision.witness_head,
        decision.witness_head_hash,
    )
    assert [(c.month, c.restored, c.corrected) for c in decision.ledger_corrections] == [
        (DEC, 25, 85)
    ]
    assert decision.lost_runs == ("run-2",)
    # R5: STOPPED until the owner resumes
    assert _reason(lambda: restored.start_run("plan-3", "run-3")) == "STOPPED"
    restored.owner_resumes_after_restore()
    # R7: the approval and the envelope from before the restore are void
    assert decision.void_approvals == frozenset({"appr-1"})
    assert not decision.accepts_approval("appr-1")
    assert _reason(lambda: restored.start_run("plan-3", "run-3")) == "EPOCH_STALE"
    assert {b.state for b in restored.book.bindings()} == {BindingState.VOID}
    assert restored.state().envelope_state("envl-1") == "CLOSED"
    # R11: every generation is past the witnessed floor; the old ones are dead
    new = decision.new_generations
    assert new is not None
    assert new.revocation_gen == old_gens.revocation_gen + 1
    assert new.owner_epoch == old_gens.owner_epoch + 1
    assert not decision.accepts_permit(old_gens.owner_epoch, old_gens.access_epoch)
    assert restored.p3.revocation_gen == new.revocation_gen
    old_request = _sealed(restored, BODY, 40)
    # G15: the door takes a Receipt with P1's mark only, so the stale ones are signed
    # here with the chain's test signer (a P1 that holds the key and skipped its stages)

    def stale(name: str, *, owner_epoch: int) -> dict[str, object]:
        return restored.marked_receipt(
            receipt_id=f"rcpt-{name}",
            permit_id=f"permit-{name}",
            attempt_id=f"att-{name}",
            pep_instance_id=restored.p3.pep_instance_id,
            revocation_gen=old_gens.revocation_gen,
            expires_mono=restored.mono.now() + 60,
            approval_expires_mono=restored.mono.now() + 60,
            request_hash=old_request.request_hash,
            destination_id=DEST,
            hold_id=f"call-{name}",
            approval_id=f"apv-{name}",
            owner_epoch=owner_epoch,
            ledger_id=LEDGER_ID,
            nonce=f"nonce-{name}",
        )

    # the old revocation generation is the gate's refusal, as before
    new_epoch = stale("old-gen", owner_epoch=new.owner_epoch)
    assert restored.p3.push(new_epoch, old_request).reason == "REVOKED_GEN"
    # and a Receipt of the owner epoch from before the restore does not reach the gate
    old_epoch = stale("old-epoch", owner_epoch=old_gens.owner_epoch)
    assert restored.p3.push(old_epoch, old_request).reason == "RECEIPT_STALE_EPOCH"
    with pytest.raises(EgressRefusedError) as exc:
        SendGate(
            pep_instance_id=chain.p3.pep_instance_id,  # the PEP id from before the crash
            revocation_gen=new.revocation_gen,
            clock=restored.mono,
            transport=FakeTransport(),
            margin=0.5,
            instances=restored.durable.instances,
            registry=restored.registry,
            key=SEAL_KEY,
        )
    assert exc.value.reason == "PEP_INSTANCE_REUSED"
    # G13 changed this expectation: the PEP that outlived P1 is told the new generation
    # by the restore (before: it stayed below, and its old receipts stayed good there)
    assert old_pep.revocation_gen == new.revocation_gen
    # an approval of the old epoch cannot be registered again
    with pytest.raises(SpendRefusedError) as stale_epoch:
        restored.book.register(
            backup.approvals[0].model_copy(update={"approval_id": "appr-1-again"})
        )
    assert stale_epoch.value.reason == "EPOCH_STALE"
    # the owner approves anew: a new envelope and a new approval in the new epoch
    # The ledger counts the lost Run 2 (60) itself now: the month is at 85, so an
    # envelope of 275 does not fit under the cap of 300 (in G11 the ledger took it and
    # only the glue's own sum refused the Run), 215 does.
    assert (
        _reason(lambda: restored.owner_opens_envelope("envl-2", amount=275, monthly_cap=300))
        == "OVER_MONTH_CAP"
    )
    restored.envelope_ids.discard("envl-2")
    restored.owner_opens_envelope("envl-2", amount=215, monthly_cap=300)
    restored.owner_spend_approval(
        ("plan-4", 100), ("plan-5", 100), ("plan-6", 60), ("plan-7", 15), approval_id="appr-2"
    )
    restored.start_run("plan-4", "run-4", approval_id="appr-2")
    restored.start_run("plan-5", "run-5", approval_id="appr-2")
    # 85 + 200 = 285: 60 more is refused by the ledger, 15 fits.
    assert restored.state().month_usage(DEC) == 285
    assert (
        _reason(lambda: restored.start_run("plan-6", "run-6", approval_id="appr-2"))
        == "OVER_MONTH_CAP"
    )
    assert restored.book.binding_for_plan("plan-6").state is BindingState.VOID  # type: ignore[union-attr]
    restored.start_run("plan-7", "run-7", approval_id="appr-2")
    assert restored.state().month_usage(DEC) == 300
    body = body_of("a draft after the restore")
    result = restored.call("run-4", restored.owner_approves(body, max_cost=40), body=body)
    assert result.sent
    assert _wire(restored)[0].endswith(body)
    assert len(_wire(restored)) == 1


def test_s6_after_a_restore_p1_recovers_until_the_owner_signs_and_a_new_approval_sends() -> None:
    """G21 (R9, R12): a call in flight at the backup is OUTCOME_UNKNOWN after the
    restore, counted in full and not sent again; P1 starts RECOVERING and passes no new
    Run until the owner's signed resume is in the ledger; then a new approval sends."""
    chain = _running()
    body = body_of("a call in flight at the backup")
    flying = chain.call("run-1", chain.owner_approves(body, max_cost=40), body=body)
    assert flying.sent
    backup = chain.backup()  # the call's hold is in the backup, its answer is not
    chain.answer(flying, actual=30)
    chain.finish_run("run-1")
    decision, restored = chain.restore(backup)
    assert decision.open
    run_1 = next(a for a in restored.state().allocations() if a.run_id == "run-1")
    unknown = [e.body for e in restored.raw_store.entries if e.body.kind == "OUTCOME_UNKNOWN"]
    assert [(u.subject, u.alloc_id, u.amount) for u in unknown] == [
        ("CALL_HOLD", run_1.alloc_id, 40)
    ]
    assert run_1.sealed
    assert run_1.usage == 100  # counted in full
    # R12: RECOVERING. The entrance says STOPPED, the ledger alone says RECOVERING.
    assert restored.state().recovering == decision.witness_head
    assert _reason(lambda: restored.start_run("plan-2", "run-2")) == "STOPPED"
    with pytest.raises(SpendRefusedError, match=r"^RECOVERING$"):
        restored.state().check(
            Allocate(
                alloc_id="alloc-x",
                run_plan_id="plan-x",
                run_id="run-x",
                env_id=run_1.env_id,
                month=DEC,
                amount_max=1,
            )
        )
    assert restored.restore_app is not None
    with pytest.raises(RestoreRefusedError, match=r"^OWNER_RESUME_NOT_RECORDED$"):
        restored.restore_app.owner_resume()
    # the Run that ran before the crash is not run again, nor its call sent again
    assert restored.entrance is not None
    assert restored.entrance.open_runs == ()
    assert _wire(restored) == []
    restored.owner_resumes_after_restore()  # the owner signs RESTORE_RESUME
    assert restored.raw_store.entries[-1].body.kind == "RESTORE_RESUME"
    assert restored.state().recovering is None
    assert _wire(restored) == []  # the resume sends nothing on its own
    # the old approval stays void; a new envelope and approval in the new epoch send
    assert _reason(lambda: restored.start_run("plan-2", "run-2")) == "EPOCH_STALE"
    restored.owner_opens_envelope("envl-2", amount=200, monthly_cap=300)
    restored.owner_spend_approval(("plan-4", 100), approval_id="appr-2")
    restored.start_run("plan-4", "run-4", approval_id="appr-2")
    new_body = body_of("a draft after the owner's resume")
    result = restored.call("run-4", restored.owner_approves(new_body, max_cost=40), body=new_body)
    assert result.sent
    assert len(_wire(restored)) == 1
    assert _wire(restored)[0].endswith(new_body)


def test_s6_an_exact_approval_from_before_the_crash_is_not_valid_again() -> None:
    """GAP-20: the use count of an ExactApproval lives in A's trusted ledger, which the
    chain does not have. What holds today without it: the Run it was for is void."""
    chain, backup = _history()
    used = chain.owner_approves(BODY, max_cost=40)
    _decision, restored = chain.restore(backup)
    restored.owner_resumes_after_restore()
    result = restored.call("run-1", used, body=BODY)
    # G13 changed this expectation: the restored P1 holds no live binding of the Run, and
    # a call asks for it first (before: the ledger's own ("HOLD", "ALLOCATION_RELEASED"),
    # which still holds behind it). The approval itself is dead too: see G13's tests.
    assert (result.stage, result.reason) == ("BINDING", "NOT_BOUND")
    with pytest.raises(SpendRefusedError, match=r"^ALLOCATION_RELEASED$"):
        restored.ledger.hold_call(alloc_id="alloc-run-1", hold_id="h-x", month=DEC, amount=10)
    assert _nothing_left(restored)


# ---------------------------------------------------------------- scene 7: secrets


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


SECRET_BODIES = {
    "plain": "note " + SECRET + " end",
    "base64": _b64(SECRET),
    "base64-after-a-prefix": "data:" + _b64("zz" + SECRET),
    "base64-with-a-line-break": _b64("id=" + SECRET)[:20] + "\n" + _b64("id=" + SECRET)[20:],
    "canary": "x " + CANARY + " y",
}
SECRET_PATHS = {
    "plain": ("/v1/files/" + SECRET, "INSPECT:FINGERPRINT:url"),
    "canary": ("/v1/files/" + CANARY, "INSPECT:CANARY:url"),
}


@pytest.mark.parametrize("name", sorted(SECRET_BODIES))
def test_s7_a_registered_secret_in_the_body_stops_at_the_sag(name: str) -> None:
    chain = _running()
    body = body_of(SECRET_BODIES[name])
    approved = chain.owner_approves(body, max_cost=10)  # the owner did not notice it
    result = chain.call("run-1", approved, body=body)
    assert (result.stage, result.reason, result.order) == (
        "SAG",
        "CREDENTIAL_FOUND",
        RequestStep.REFUSED,
    )
    assert _nothing_left(chain)
    assert chain.exact_uses == {}
    assert chain.request_records == []
    (facts,) = chain.sag_audit.records
    assert not facts.allowed
    record = repr(facts.to_record())
    assert SECRET not in record
    assert CANARY not in record
    # the Gateway's own inspector refuses the same request without the SAG
    sealed = seal(chain.build(body), labels=frozenset(), action_hash="0" * 64, key=SEAL_KEY)
    with pytest.raises(EgressRefusedError) as exc:
        chain.p3.inspect(sealed)
    assert exc.value.reason.startswith("INSPECT:")
    assert SECRET not in exc.value.reason


@pytest.mark.parametrize("name", sorted(SECRET_PATHS))
def test_s7_a_registered_secret_in_the_path_stops_at_the_sag(name: str) -> None:
    """G12, decision point 6 (was GAP-7 and GAP-21 for the path): in G11 the SAG saw the
    body only, so a secret in the path stopped at the inspector, after the one-time
    approval was used. The request record now carries its head: the SAG stops it first."""
    chain = _running()
    path, reason = SECRET_PATHS[name]
    approved = chain.owner_approves(BODY, max_cost=10, path=path)
    result = chain.call("run-1", approved, body=BODY, path=path)
    assert (result.stage, result.reason, result.order) == (
        "SAG",
        "CREDENTIAL_FOUND",
        RequestStep.REFUSED,
    )
    assert _nothing_left(chain)
    assert _kinds(chain) == ["FIRST_START", "ENVELOPE_OPEN", "ALLOCATE"]
    assert chain.exact_uses == {}  # the approval is not used
    assert chain.request_records == []
    (facts,) = chain.sag_audit.records
    assert not facts.allowed
    assert {f.view.startswith("head_") for f in facts.findings} == {True}
    record = repr(facts.to_record())
    assert SECRET not in record
    assert CANARY not in record
    # the Gateway's own inspector still refuses the same request without the SAG
    with pytest.raises(EgressRefusedError) as exc:
        chain.p3.inspect(_sealed(chain, BODY, 10, path=path))
    assert exc.value.reason == reason


def test_s7_a_base64_secret_in_the_path_stops() -> None:
    chain = _running()
    path = "/v1/files/" + base64.urlsafe_b64encode(SECRET.encode()).decode().rstrip("=")
    result = chain.call(
        "run-1", chain.owner_approves(BODY, max_cost=10, path=path), body=BODY, path=path
    )
    assert (result.stage, result.reason) == ("SAG", "CREDENTIAL_FOUND")
    assert chain.exact_uses == {}
    assert _nothing_left(chain)
    with pytest.raises(EgressRefusedError) as exc:
        chain.p3.inspect(_sealed(chain, BODY, 10, path=path))
    assert exc.value.reason.startswith("INSPECT:")


def test_s7_the_same_text_without_the_secret_passes() -> None:
    chain = _running()
    body = body_of("note " + "my-registered-secret-value-0002" + " end")  # not the registered one
    result = chain.call("run-1", chain.owner_approves(body, max_cost=10), body=body)
    assert result.sent


# ---------------------------------------------------------------- the missing mouths, as they are


def _lone_gate(chain: Chain) -> tuple[SendGate, FakeTransport]:
    """A send gate standing alone, as before G14 (now the chain's gate is inside the
    PEP's door and cannot be called): the chain's registry and key, its own PEP id."""
    transport = FakeTransport()
    gate = SendGate(
        pep_instance_id="pep-alone",
        revocation_gen=chain.p3.revocation_gen,
        clock=chain.mono,
        transport=transport,
        margin=0.5,
        instances=chain.durable.instances,
        registry=chain.registry,
        key=SEAL_KEY,
    )
    return gate, transport


def _free_receipt(chain: Chain, gate: SendGate, receipt_id: str, sealed: SealedRequest) -> None:
    """A valid Receipt for ``sealed``, handed to the gate without the chain's steps."""
    gate.accept_receipt(
        Receipt(
            receipt_id=receipt_id,
            permit_id=f"permit-{receipt_id}",
            attempt_id=f"att-{receipt_id}",
            pep_instance_id="pep-alone",
            revocation_gen=gate.revocation_gen,
            expires_mono=chain.mono.now() + 60,
            approval_expires_mono=chain.mono.now() + 60,
            request_hash=sealed.request_hash,
            destination_id=sealed.request.destination_id,
        )
    )
    gate.grant_lease(3.0)


def test_closed_the_gate_alone_sends_only_the_request_and_destination_of_its_receipt() -> None:
    """G12 closed GAP-4 (the gate's entrance) and GAP-6. G11 found: a Receipt named no
    request and no destination, and the gate sent ``b"never approved"`` to another
    destination for any valid Receipt. Now the gate, called directly, builds the bytes
    itself and sends only what its Receipt names, once."""
    chain = _running()
    gate, transport = _lone_gate(chain)
    approved = _sealed(chain, BODY, 10)
    # other bytes: refused, and the Receipt is spent
    _free_receipt(chain, gate, "rcpt-1", approved)
    other = gate.send("rcpt-1", _sealed(chain, body_of("never approved"), 10))
    assert (other.state, other.reason) == (AttemptState.ABORTED_BEFORE_DISPATCH, "REQUEST_MISMATCH")
    assert gate.receipt_state("rcpt-1") is ReceiptState.NOT_DISPATCHED
    assert gate.send("rcpt-1", approved).reason == "RECEIPT_NOT_ISSUED"
    # another destination, with the approved body
    _free_receipt(chain, gate, "rcpt-2", approved)
    elsewhere = gate.send("rcpt-2", _sealed(chain, BODY, 10, dest=OTHER_DEST))
    assert elsewhere.reason == "DESTINATION_MISMATCH"
    # raw bytes are not taken at all
    _free_receipt(chain, gate, "rcpt-3", approved)
    with pytest.raises(EgressRefusedError) as exc:
        gate.send("rcpt-3", b"never approved")  # type: ignore[arg-type]
    assert exc.value.reason == "BAD_REQUEST"
    assert transport.events == []
    # the Receipt's own request goes out, to its destination, and only once
    assert gate.send("rcpt-3", approved).written
    (connection,) = transport.connections
    assert bytes(connection.received).endswith(b"\r\n\r\n" + BODY)
    assert connection.destination_id == DEST
    assert gate.send("rcpt-3", approved).reason == "RECEIPT_NOT_ISSUED"
    assert len(transport.connections) == 1
    assert _nothing_left(chain)  # and nothing went through the chain's own PEP


def test_closed_the_ledger_alone_refuses_the_hold_of_a_stopped_month() -> None:
    """G12 closed GAP-5. G11 found: nothing under ``src`` refused a call of a stopped
    month; the glue looked itself. Now the Spend Ledger refuses the hold a call needs
    (CALL_HOLD). A CHARGE is a record of what happened and is still written."""
    chain = _running()
    chain.start_run("plan-2", "run-2")
    _overrun(chain)
    assert chain.state().month_stopped(DEC)
    entries = len(chain.raw_store.entries)
    hold = lambda: chain.ledger.hold_call(  # noqa: E731
        alloc_id="alloc-run-2", hold_id="hold-x", month=DEC, amount=1
    )
    assert _reason(hold) == "MONTH_STOPPED"
    assert len(chain.raw_store.entries) == entries
    chain.ledger.charge(
        alloc_id="alloc-run-2", charge_id="c-x", actual_confirmed=50, pending_unknown=0
    )
    assert chain.state().allocation("alloc-run-2").actual_confirmed == 50  # type: ignore[union-attr]


def test_closed_the_ledger_alone_keeps_what_the_restore_gate_corrected() -> None:
    """G12 closed GAP-9. G11 found: the ledger had no record for the restore gate's
    correction, and took 25 + 275 under a cap of 300 although 60 more were spent before
    the crash. Now the correction is a USAGE_FLOOR record: a ledger read again from the
    stored records alone has the corrected count and refuses."""
    chain, backup = _history()
    decision, restored = chain.restore(backup)
    restored.owner_resumes_after_restore()
    assert dict(decision.usage_floor) == {DEC: 85}
    alone = SpendLedger(
        store=restored.raw_store,
        signer=p1_signer(),
        owner_verifier=owner_signer(),
        ledger_id=LEDGER_ID,
        start=LedgerStart.first(),
    )
    assert alone.state().month_usage(DEC) == 85
    assert alone.state().usage_floor_extra(DEC) == 60
    open_275 = lambda: alone.open_envelope(  # noqa: E731
        envelope_id="envl-2", env_id="env-a", month=DEC, amount=275, monthly_cap=300
    )
    assert _reason(open_275) == "OVER_MONTH_CAP"
    # the same correction again is the same record: it does not count twice
    entries = len(restored.raw_store.entries)
    assert decision.witness_head_hash is not None
    alone.record_usage_floor(
        month=DEC,
        floor=85,
        witness_seq=decision.witness_head,
        witness_hash=decision.witness_head_hash,
    )
    assert len(restored.raw_store.entries) == entries
    assert alone.state().month_usage(DEC) == 85


def test_gap_a_permit_of_another_scope_is_issued_before_the_pep_has_the_generation() -> None:
    """GAP-22: while a revocation of one scope is RECORDED, the book issues for other
    scopes with the new generation, which the PEP does not have yet. The gate refuses
    (fail closed), after the one-time approval is used."""
    chain = _running()
    chain.record_revocation(RevocationCause.PERMISSION_REVOKED, SCOPE)
    approved = chain.owner_approves(BODY, max_cost=10, destination_id=OTHER_DEST)
    result = chain.call("run-1", approved, body=BODY, destination_id=OTHER_DEST)
    assert (result.stage, result.reason) == ("GATE", "REVOKED_GEN")
    assert chain.exact_uses == {approved.approval_id: 1}
    assert _nothing_left(chain)


def test_gap_two_hash_forms_and_two_label_enums() -> None:
    """GAP-2, GAP-3: the same value in two forms on the two sides."""
    chain = _running()
    approved = chain.owner_approves(BODY, max_cost=10)
    digest = approved.signed.approval.action_hash
    # G13 changed this expectation: the approved action is tied to the owner epoch
    assert digest == chain.approved_action(DEST, approved.request_hash, 10)
    assert digest == epoch_bound_action(
        action_digest(DEST, approved.request_hash, 10), chain.generations.owner_epoch
    )
    assert digest.startswith("sha256:")
    with pytest.raises(ValueError, match="action_hash"):
        seal(chain.build(BODY), labels=frozenset(), action_hash=digest, key=SEAL_KEY)
    assert Label is not DataLabel  # type: ignore[comparison-overlap]
    assert {label.value for label in Label} == {label.value for label in DataLabel}


def test_the_chain_uses_fakes_only() -> None:
    chain = _running()
    assert isinstance(chain.p3, FakeP3)
    assert isinstance(chain.p3.transport, FakeTransport)
    assert isinstance(chain.durable.instances, FakePepInstances)
    assert chain.mono.now() == 1000.0  # the fake clock, never a real one


# ---------------------------------------------------------------- scene 8: P1 made anew (G17)


def test_s8_p1_is_made_anew_and_reads_its_folder_back(tmp_path: Path) -> None:
    """G17 (G11-plan B): P1 keeps its ledger, binding book and marks in its own folder.
    Its process ends after a call; a new process reads the folder back, opens the ledger
    in a restart (the folder is not empty), and passes the restore gate and
    ``RESTORE_APPLIED`` like every restart (G16). Nothing it had is lost, nothing used
    goes down, and nothing granted before comes back."""
    path, witness_path = tmp_path / "p1", tmp_path / "witness"
    for folder_path in (path, witness_path):
        folder_path.mkdir()
        folder_path.chmod(0o700)
    # G18: P1's mark of the witness head in a folder of its own
    witness = WitnessFolder(witness_path, ledger_id=LEDGER_ID)
    chain = Chain(
        folder=P1Folder(path, ledger_id=LEDGER_ID, witness=witness), witness_folder=witness
    )
    assert chain.folder is not None
    assert chain.folder.start.kind == "FIRST"
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100), ("plan-3", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    chain.start_run("plan-1", "run-1")
    approved = chain.owner_approves(BODY, max_cost=40)
    result = chain.call("run-1", approved, body=BODY)
    assert result.sent
    chain.answer(result, actual=25)
    before = chain.folder.ledger_store.read(1)
    used = chain.state().month_usage(DEC)
    assert chain.seen_head() == WitnessHeadMark(
        seq=chain.witness.head_seq, record_hash=chain.witness.head_hash
    )

    decision, restarted = chain.restart_from_folder()

    folder = restarted.folder
    assert folder is not None
    assert folder is not chain.folder
    assert folder.start.kind == "RESTART"
    assert decision.open
    assert not decision.ledger_rolled_back
    after = folder.ledger_store.read(1)
    assert after[: len(before)] == before  # every record read back as it was
    assert [e.body.kind for e in after[len(before) :]] == [
        "ALLOCATION_SEAL",
        "ENVELOPE_CLOSE",
        "RESTORE_APPLIED",
    ]
    assert restarted.state().month_usage(DEC) >= used
    # the binding book was read back; the restore voided the approval of before
    binding = restarted.book.binding_for_run("run-1")
    assert binding is not None
    assert binding.state is BindingState.VOID
    # stopped until the owner resumes; the call approved before is not taken again
    blocked = restarted.call("run-1", approved, body=BODY)
    assert (blocked.stage, blocked.reason) == ("RESTORE", "STOPPED")
    restarted.owner_resumes_after_restore()
    again = restarted.call("run-1", approved, body=BODY)
    assert (again.stage, again.reason) == ("BINDING", "BINDING_VOID")
    # a new approval, a new envelope and a new run go on
    restarted.owner_opens_envelope("envl-2", amount=200, monthly_cap=300)
    restarted.owner_spend_approval(("plan-9", 50), approval_id="appr-9")
    restarted.start_run("plan-9", "run-9", approval_id="appr-9")
    body = body_of("after the restart")
    fresh = restarted.call("run-9", restarted.owner_approves(body, max_cost=10), body=body)
    assert fresh.sent
    restarted.answer(fresh, actual=10)

    # and once more: a third process reads the second one's folder back
    second = folder.ledger_store.read(1)
    used = restarted.state().month_usage(DEC)
    decision, third = restarted.restart_from_folder()
    assert decision.open
    assert third.folder is not None
    assert third.folder.ledger_store.read(1)[: len(second)] == second
    assert third.state().month_usage(DEC) >= used
    assert third.folder.ledger_store.read(1)[-1].body.kind == "RESTORE_APPLIED"
    third.let_folders_go()
