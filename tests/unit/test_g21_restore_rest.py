"""G21: the rest of the restore checks (G11-plan option C).

1. R1 (E 21.3): the witness's ``COST_CHECKPOINT`` carries the Merkle root of the ledger's
   records 1..``ledger_seq`` (RFC 6962 form over the records' hashes); a restore whose
   backup records do not give that root stops (``LEDGER_ROOT_MISMATCH``). A witness
   that drops the root after it carried one is invalid. The root is signed with the
   witness record (the ``WitnessSigner`` port; an HMAC in tests until the key decision).
2. R9: a restore records every send whose outcome is not known as ``OUTCOME_UNKNOWN``
   (a ``CALL_HOLD`` without ``CHARGE`` or ``RELEASE``, a next-month hold without
   ``HOLD_SETTLE``, a ``CHARGE`` whose pending cost was never answered), counted at
   the largest amount, and none of them is sent again.
3. R12: after a restore the ledger is RECOVERING: no ``ALLOCATE``, ``CALL_HOLD`` or
   ``HOLD_NEXT_MONTH`` until the owner's signed ``RESTORE_RESUME`` (as strong as a
   ``MONTH_RESUME``); ``RestoreApplication.owner_resume`` needs that record.
4. E 21.4 ``envelope_state``: each ``COST_CHECKPOINT`` carries the state of every
   envelope (OPEN / CLOSED); the restore gate checks that the witness never reopens or
   forgets one, and that the restored ledger holds every envelope the witness saw at or
   before its head.

G22 added (P138 and the answers to G21's points): an envelope is not opened while
RECOVERING, the records of what happened still pass (point 1); ``RESTORE_RESUME`` lifts
RECOVERING only, not a month stop, the ledger's spending stop or the folder's (point 4);
the envelope check at the restored head's seq (P138's mutant O02).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.p1_folder import P1Folder, WitnessFolder
from agent_core.ports import witness as witness_port
from agent_core.ports.witness import CostCheckpointBody, witness_message
from agent_core.runtime.restore_gate import (
    LedgerRecords,
    RestoreDecision,
    RestoredState,
    RestoreRefusedError,
    decide_restore,
)
from agent_core.runtime.send_entrance import month_totals
from agent_core.spend import chain as spend_chain
from agent_core.spend import types as spend_types
from agent_core.spend.chain import GENESIS_HASH, entry_hash
from agent_core.spend.errors import SpendRefusedError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.state import SpendLedgerState
from agent_core.spend.types import (
    Allocate,
    CallHold,
    Charge,
    EnvelopeClose,
    EnvelopeOpen,
    HoldNextMonth,
    HoldSettle,
    OutcomeUnknown,
    Release,
    SignedEntry,
)
from agent_core_egress import ledger_admin
from pre3a_support.chain import (
    DEC,
    JAN,
    LEDGER_ID,
    Backup,
    Chain,
    body_of,
    owner_signer,
    p1_signer,
)
from pre3a_support.spend_fakes import FakeSpendStore

ENV = "env-a"
FEB = "2027-02"
WH = "sha256:" + "7" * 64
BODY = body_of("the draft the owner read and approved")


def _reason(call: Callable[[], object]) -> str:
    with pytest.raises(SpendRefusedError) as exc:
        call()
    return exc.value.reason


# ---------------------------------------------------------------- the Merkle root (R1)


def _leaf(h: str) -> bytes:
    return hashlib.sha256(b"\x00" + h.encode("ascii")).digest()


def _ref_tree(hashes: list[str]) -> bytes:
    if len(hashes) == 1:
        return _leaf(hashes[0])
    k = 1
    while k * 2 < len(hashes):
        k *= 2
    return hashlib.sha256(b"\x01" + _ref_tree(hashes[:k]) + _ref_tree(hashes[k:])).digest()


def _ref_root(hashes: list[str]) -> str:
    """RFC 6962 (2.1) over the records' hashes, written out here on its own."""
    digest = hashlib.sha256(b"").digest() if not hashes else _ref_tree(hashes)
    return "sha256:" + digest.hex()


def _h(n: int) -> str:
    return "sha256:" + hashlib.sha256(str(n).encode()).hexdigest()


def test_r1_the_root_is_the_rfc6962_tree_of_the_record_hashes() -> None:
    for n in range(10):
        hashes = [_h(i) for i in range(n)]
        assert spend_chain.merkle_root(hashes) == _ref_root(hashes)
    three = [_h(1), _h(2), _h(3)]
    assert spend_chain.merkle_root(three) != spend_chain.merkle_root([_h(2), _h(1), _h(3)])
    assert spend_chain.merkle_root(three) != spend_chain.merkle_root(three[:2])
    # a leaf is never a node: one record whose hash is a node's input gives another root
    assert spend_chain.merkle_root([_h(1)]) != spend_chain.merkle_root([_h(1), _h(1)])


@pytest.mark.parametrize(
    "bad",
    [
        "abc",
        "sha256:" + "0" * 63,
        "SHA256:" + "0" * 64,
        7,
        " sha256:" + "0" * 64,
        "sha256:" + "0" * 64 + "0",
    ],
)
def test_r1_the_root_takes_only_record_hashes(bad: object) -> None:
    with pytest.raises(ValueError, match="RECORD_HASH"):
        spend_chain.merkle_root([_h(1), bad])  # type: ignore[list-item]


def test_r1_the_owners_resume_message_is_its_own() -> None:
    applied = "sha256:" + "2" * 64
    text = json.dumps(
        {"v": 1, "ledger_id": LEDGER_ID, "witness_seq": 9, "applied_hash": applied},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    message = spend_chain.restore_resume_message(
        ledger_id=LEDGER_ID, witness_seq=9, applied_hash=applied
    )
    assert message == b"agent-core/v1/spend-ledger/restore-resume\x00" + text.encode("ascii")
    assert message != spend_chain.restore_resume_message(
        ledger_id=LEDGER_ID, witness_seq=10, applied_hash=applied
    )


def test_r9_and_r12_the_keys_of_the_new_records() -> None:
    def unknown(subject: Any) -> Any:
        return spend_types.OutcomeUnknown(
            subject=subject,
            ref_id="x-1",
            alloc_id="alloc-1",
            amount=5,
            witness_seq=9,
            witness_hash=WH,
        )

    keys = {spend_types.idempotency_key(unknown(s)) for s in ("CALL_HOLD", "CHARGE_PENDING")}
    assert keys == {"outcome_unknown:CALL_HOLD:x-1:9", "outcome_unknown:CHARGE_PENDING:x-1:9"}
    resume = spend_types.RestoreResume(
        ledger_id=LEDGER_ID,
        witness_seq=9,
        applied_hash=WH,
        owner_signature=owner_signer().sign(b"x"),
    )
    assert spend_types.idempotency_key(resume) == "restore_resume:9"


def _checkpoints(chain: Chain) -> list[CostCheckpointBody]:
    return [r.body for r in chain.witness.records if isinstance(r.body, CostCheckpointBody)]


def _root_of(chain: Chain, seq: int) -> str:
    return _ref_root([entry_hash(e) for e in chain.raw_store.entries[:seq]])


def _world() -> Chain:
    chain = Chain()
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100), ("plan-3", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    return chain


def test_r1_every_checkpoint_carries_the_root_of_the_ledger_records() -> None:
    chain = _world()
    chain.start_run("plan-1", "run-1")
    call = chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY)
    chain.answer(call, actual=25)
    bodies = _checkpoints(chain)
    assert len(bodies) >= 2
    for body in bodies:
        assert body.ledger_root == _root_of(chain, body.ledger_seq)


def test_r1_a_checkpoint_without_the_new_fields_signs_the_bytes_it_signed_before() -> None:
    ledger_hash = "sha256:" + "1" * 64
    body = CostCheckpointBody(
        kind="COST_CHECKPOINT", ledger_seq=3, ledger_hash=ledger_hash, months=()
    )
    document = {
        "v": 1,
        "seq": 2,
        "prev_hash": GENESIS_HASH,
        "body": {
            "kind": "COST_CHECKPOINT",
            "ledger_seq": 3,
            "ledger_hash": ledger_hash,
            "months": [],
        },
    }
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    expected = b"agent-core/v1/witness/record\x00" + text.encode("ascii")
    assert witness_message(seq=2, prev_hash=GENESIS_HASH, body=body) == expected
    # the root, once there, is signed with the record
    with_root = body.model_copy(update={"ledger_root": _h(9)})
    assert witness_message(seq=2, prev_hash=GENESIS_HASH, body=with_root) != expected
    assert _h(9).encode() in witness_message(seq=2, prev_hash=GENESIS_HASH, body=with_root)


def _history() -> tuple[Chain, Backup, tuple[Any, ...]]:
    """Run 1 ends (25 used), the backup is taken, then Run 2 ends (60 used)."""
    chain = _world()
    chain.start_run("plan-1", "run-1")
    first = chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY)
    chain.answer(first, actual=25)
    chain.finish_run("run-1")
    backup = chain.backup()
    months = month_totals(chain.state())
    chain.start_run("plan-2", "run-2")
    body = body_of("run 2's draft")
    second = chain.call("run-2", chain.owner_approves(body, max_cost=70), body=body)
    chain.answer(second, actual=60)
    chain.finish_run("run-2")
    return chain, backup, months


def _decide(
    chain: Chain,
    backup: Backup,
    months: tuple[Any, ...],
    *,
    entries: tuple[SignedEntry, ...] | None = None,
    envelope_ids: frozenset[str] | None = None,
) -> RestoreDecision:
    return decide_restore(
        RestoredState(
            witness_seq_at_backup=backup.witness_seq,
            witness_hash_at_backup=backup.witness_hash,
            policy_store=backup.policy,
            ledger=LedgerRecords(backup.entries if entries is None else entries),
            months=months,
            journal_run_ids=backup.run_ids,
            approval_ids=frozenset(a.approval_id for a in backup.approvals),
            envelope_ids=backup.envelope_ids if envelope_ids is None else envelope_ids,
            generations=backup.generations,
        ),
        witness=chain.witness,
        verifier=chain.witness.signer,
        seen_head=chain.seen_head(),
    )


def _tampered(entries: tuple[SignedEntry, ...], seq: int) -> tuple[SignedEntry, ...]:
    entry = entries[seq - 1]
    value = entry.signature.value
    other = ("0" if value[0] != "0" else "1") + value[1:]
    changed = entry.model_copy(
        update={"signature": entry.signature.model_copy(update={"value": other})}
    )
    return (*entries[: seq - 1], changed, *entries[seq:])


def test_r1_the_gate_stops_when_a_record_between_checkpoints_differs_from_the_root() -> None:
    chain, backup, months = _history()
    witnessed = {b.ledger_seq for b in _checkpoints(chain)}
    top = max(s for s in witnessed if s <= len(backup.entries))
    between = [s for s in range(1, top) if s not in witnessed]
    assert between  # a record no checkpoint names by its hash
    assert _decide(chain, backup, months).open  # the backup as it was
    decision = _decide(chain, backup, months, entries=_tampered(backup.entries, between[0]))
    # Before G21 the gate compared only the hashes at the checkpoint seqs: open.
    assert "LEDGER_ROOT_MISMATCH" in decision.blocked
    assert "LEDGER_FORKED" not in decision.blocked
    assert not decision.open


def test_r1_the_gate_checks_every_root_the_restored_ledger_reaches() -> None:
    chain, backup, months = _history()
    # the last record of the backup: only checkpoints at its seq or above reach it
    last = len(backup.entries)
    decision = _decide(chain, backup, months, entries=_tampered(backup.entries, last))
    assert not decision.open
    assert set(decision.blocked) & {"LEDGER_ROOT_MISMATCH", "LEDGER_FORKED"}


def _head_checkpoint(chain: Chain, **update: object) -> CostCheckpointBody:
    body = _checkpoints(chain)[-1]
    return body.model_copy(update=update)


def _crafted(chain: Chain, root: str) -> CostCheckpointBody:
    """A checkpoint of the ledger's head as it is, with ``root`` for its root, written
    after a record no checkpoint names (an envelope the owner opened)."""
    chain.owner_opens_envelope(
        f"envl-x{len(chain.envelope_ids)}", amount=1, monthly_cap=300, month=JAN
    )
    state = chain.state()
    head = state.head_entry
    assert head is not None
    assert head.seq not in {b.ledger_seq for b in _checkpoints(chain)}
    body = CostCheckpointBody(
        kind="COST_CHECKPOINT",
        ledger_seq=head.seq,
        ledger_hash=entry_hash(head),
        months=month_totals(state),
        ledger_root=root,
        envelopes=_envelopes(*state.envelope_states()),
    )
    chain.witness_writer.write(body)
    return body


def test_r1_an_earlier_root_that_differs_stops_even_when_the_last_one_agrees() -> None:
    chain = _world()
    chain.start_run("plan-1", "run-1")
    _crafted(chain, _h(5))  # a root that is not the records'
    chain.start_run("plan-2", "run-2")  # a later checkpoint with the right root
    backup = chain.backup()
    months = month_totals(chain.state())
    assert _checkpoints(chain)[-1].ledger_root == _root_of(chain, len(backup.entries))
    assert _decide(chain, backup, months).blocked == ("LEDGER_ROOT_MISMATCH",)


def test_r1_the_root_at_the_restored_head_is_checked() -> None:
    chain = _world()
    chain.start_run("plan-1", "run-1")
    crafted = _crafted(chain, _h(5))
    backup = chain.backup()  # the restored head is the crafted checkpoint's seq
    months = month_totals(chain.state())
    assert crafted.ledger_seq == len(backup.entries)
    chain.start_run("plan-2", "run-2")
    assert _decide(chain, backup, months).blocked == ("LEDGER_ROOT_MISMATCH",)


def test_r1_a_witness_that_drops_the_root_after_carrying_it_is_invalid() -> None:
    chain, backup, months = _history()
    chain.witness_writer.write(_head_checkpoint(chain, ledger_root=None))
    decision = _decide(chain, backup, months)
    assert decision.blocked == ("WITNESS_INVALID",)


def test_r1_a_witness_whose_root_disagrees_with_itself_is_invalid() -> None:
    chain, backup, months = _history()
    chain.witness_writer.write(_head_checkpoint(chain, ledger_root=_h(1)))
    assert _decide(chain, backup, months).blocked == ("WITNESS_INVALID",)


# ---------------------------------------------------------------- envelope_state (E 21.4)


def _marks(body: CostCheckpointBody) -> list[tuple[str, str]]:
    assert body.envelopes is not None
    return [(m.envelope_id, m.state) for m in body.envelopes]


def test_env_every_checkpoint_carries_the_state_of_every_envelope() -> None:
    chain = _world()
    chain.start_run("plan-1", "run-1")
    assert _marks(_checkpoints(chain)[-1]) == [("envl-1", "OPEN")]
    chain.owner_opens_envelope("envl-2", amount=100, monthly_cap=300, month=JAN)
    chain.ledger.close_envelope(envelope_id="envl-1")
    chain.witness_checkpoint()
    assert _marks(_checkpoints(chain)[-1]) == [("envl-1", "CLOSED"), ("envl-2", "OPEN")]


def _envelopes(*marks: tuple[str, Any]) -> tuple[Any, ...]:
    return tuple(witness_port.EnvelopeMark(envelope_id=e, state=s) for e, s in marks)


def test_env_a_witness_that_reopens_a_closed_envelope_is_invalid() -> None:
    chain, backup, months = _history()
    chain.witness_writer.write(_head_checkpoint(chain, envelopes=_envelopes(("envl-1", "CLOSED"))))
    assert _decide(chain, backup, months).open  # closed after the backup: allowed
    chain.witness_writer.write(_head_checkpoint(chain, envelopes=_envelopes(("envl-1", "OPEN"))))
    assert _decide(chain, backup, months).blocked == ("WITNESS_INVALID",)


def test_env_a_witness_that_forgets_an_envelope_or_drops_the_states_is_invalid() -> None:
    chain, backup, months = _history()
    chain.witness_writer.write(_head_checkpoint(chain, envelopes=()))
    assert _decide(chain, backup, months).blocked == ("WITNESS_INVALID",)
    chain, backup, months = _history()
    chain.witness_writer.write(_head_checkpoint(chain, envelopes=None))
    assert _decide(chain, backup, months).blocked == ("WITNESS_INVALID",)


def test_env_the_envelope_states_are_sorted_and_named_once() -> None:
    with pytest.raises(ValueError, match="envelopes"):
        CostCheckpointBody(
            kind="COST_CHECKPOINT",
            ledger_seq=1,
            ledger_hash=_h(1),
            months=(),
            envelopes=_envelopes(("envl-2", "OPEN"), ("envl-1", "OPEN")),
        )
    with pytest.raises(ValueError, match="envelopes"):
        CostCheckpointBody(
            kind="COST_CHECKPOINT",
            ledger_seq=1,
            ledger_hash=_h(1),
            months=(),
            envelopes=_envelopes(("envl-1", "OPEN"), ("envl-1", "CLOSED")),
        )


def test_env_the_restored_ledger_holds_every_envelope_the_witness_saw_by_its_head() -> None:
    chain, backup, months = _history()
    decision = _decide(chain, backup, months, envelope_ids=frozenset())
    assert "ENVELOPE_NOT_RESTORED" in decision.blocked
    assert not decision.open


def test_env_an_envelope_opened_after_the_backup_is_reported_and_does_not_stop() -> None:
    chain, backup, months = _history()
    chain.owner_opens_envelope("envl-9", amount=50, monthly_cap=300, month=JAN)
    chain.witness_checkpoint()
    decision = _decide(chain, backup, months)
    assert decision.open
    assert decision.envelopes_after_backup == ("envl-9",)
    assert decision.void_envelopes == backup.envelope_ids
    assert any("envl-9" in line for line in decision.report())


# ---------------------------------------------------------------- R9 and R12 on the ledger


def _ledger(store: FakeSpendStore, start: LedgerStart) -> SpendLedger:
    return SpendLedger(
        store=store,
        signer=p1_signer(),
        owner_verifier=owner_signer(),
        ledger_id=LEDGER_ID,
        start=start,
    )


def _alloc(ledger: SpendLedger, n: int, amount: int = 100) -> str:
    ledger.allocate(
        alloc_id=f"alloc-{n}",
        run_plan_id=f"plan-{n}",
        run_id=f"run-{n}",
        env_id=ENV,
        month=DEC,
        amount_max=amount,
    )
    return f"alloc-{n}"


def _before_the_crash() -> FakeSpendStore:
    """Four allocations: a call held and never answered (alloc-1), a call sent whose
    answer was lost (alloc-2: CHARGE with a pending cost), a call held in the next month
    (alloc-3), and one released (alloc-4)."""
    raw = FakeSpendStore()
    ledger = _ledger(raw, LedgerStart.first())
    ledger.open_envelope(envelope_id="envl-1", env_id=ENV, month=DEC, amount=400, monthly_cap=400)
    a1, a2, a3, a4 = (_alloc(ledger, n) for n in (1, 2, 3, 4))
    ledger.hold_call(alloc_id=a1, hold_id="h-1", month=DEC, amount=30)
    ledger.hold_call(alloc_id=a2, hold_id="h-2", month=DEC, amount=20)
    ledger.charge(alloc_id=a2, charge_id="c-2", actual_confirmed=10, pending_unknown=20)
    ledger.hold_next_month(hold_id="nm-1", alloc_id=a3, month=JAN, call_id="call-3", amount=15)
    ledger.charge(alloc_id=a4, charge_id="c-4", actual_confirmed=5, pending_unknown=0)
    ledger.release(alloc_id=a4, release_id="r-4", release_amount=95)
    return raw


def _restored() -> tuple[SpendLedger, FakeSpendStore, Any, SpendLedgerState]:
    raw = _before_the_crash()
    ledger = _ledger(raw, LedgerStart.restart())
    before = ledger.state()
    result = ledger.apply_restore(
        witness_seq=9, witness_hash=WH, usage_floor={}, void_envelopes=["envl-1"]
    )
    return ledger, raw, result, before


def _unknown(raw: FakeSpendStore) -> list[tuple[str, str, str, int]]:
    return [
        (e.body.subject, e.body.ref_id, e.body.alloc_id, e.body.amount)
        for e in raw.entries
        if e.body.kind == "OUTCOME_UNKNOWN"
    ]


def test_r9_every_send_without_a_known_outcome_is_recorded_at_its_largest_amount() -> None:
    ledger, raw, result, before = _restored()
    assert sorted(_unknown(raw)) == [
        ("CALL_HOLD", "h-1", "alloc-1", 30),
        ("CHARGE_PENDING", "c-2", "alloc-2", 20),
        ("NEXT_MONTH_HOLD", "nm-1", "alloc-3", 15),
    ]
    assert result.unknown == ("c-2", "h-1", "nm-1")
    kinds = [e.body.kind for e in raw.entries]
    first_unknown = kinds.index("OUTCOME_UNKNOWN")
    assert first_unknown < kinds.index("ALLOCATION_SEAL")  # recorded before the seals
    for e in raw.entries:
        if e.body.kind == "OUTCOME_UNKNOWN":
            assert (e.body.witness_seq, e.body.witness_hash) == (9, WH)
    state = ledger.state()
    # counted at the largest amount: nothing went down
    for month in (DEC, JAN):
        assert state.month_usage(month) >= before.month_usage(month)
    assert state.hold("nm-1").usage == 15  # type: ignore[union-attr]
    assert state.allocation("alloc-1").usage == 100  # type: ignore[union-attr]
    assert state.outcome_unknown("nm-1")
    assert state.outcome_unknown("h-1")
    assert not state.outcome_unknown("c-4")


def _resume(
    ledger: SpendLedger, *, signer: Any = None, ledger_id: str = LEDGER_ID, seq: int = 9
) -> Any:
    applied = ledger.state().entry_by_key(f"restore_applied:{seq}")
    applied_hash = entry_hash(applied) if applied is not None else WH
    message = spend_chain.restore_resume_message(
        ledger_id=ledger_id, witness_seq=seq, applied_hash=applied_hash
    )
    signature = (signer or owner_signer()).sign(message)
    return ledger.resume_after_restore(witness_seq=seq, owner_signature=signature)


def test_r9_a_send_whose_outcome_is_unknown_is_not_sent_again() -> None:
    ledger, _raw, _result, _before = _restored()
    _resume(ledger)
    # the same call hold again: over (its allocation is sealed)
    assert (
        _reason(lambda: ledger.hold_call(alloc_id="alloc-1", hold_id="h-1", month=DEC, amount=30))
        == "HOLD_SETTLED"
    )
    # the same next-month hold again does not say "send it" (before G21 it did)
    assert (
        _reason(
            lambda: ledger.hold_next_month(
                hold_id="nm-1", alloc_id="alloc-3", month=JAN, call_id="call-3", amount=15
            )
        )
        == "OUTCOME_UNKNOWN"
    )
    # an unknown hold is not lowered: not settled as unsent, nor below its amount
    assert _reason(lambda: ledger.settle_unsent_hold(hold_id="nm-1", settle_id="s-1")) == (
        "HOLD_MAY_HAVE_BEEN_SENT"
    )
    assert _reason(lambda: ledger.settle_hold(hold_id="nm-1", settle_id="s-2", kept=14)) == (
        "OUTCOME_UNKNOWN"
    )
    ledger.settle_hold(hold_id="nm-1", settle_id="s-3", kept=15)  # the real bill, in full
    assert ledger.state().hold("nm-1").usage == 15  # type: ignore[union-attr]


def test_r9_the_ledger_takes_an_outcome_unknown_only_for_an_open_send() -> None:
    raw = _before_the_crash()
    state = _ledger(raw, LedgerStart.restart()).state()

    def body(subject: Any, ref_id: str, alloc_id: str, amount: int) -> Any:
        return spend_types.OutcomeUnknown(
            subject=subject,
            ref_id=ref_id,
            alloc_id=alloc_id,
            amount=amount,
            witness_seq=9,
            witness_hash=WH,
        )

    for subject, ref, alloc, amount in [
        ("CALL_HOLD", "h-1", "alloc-1", 29),  # another amount
        ("CALL_HOLD", "h-1", "alloc-2", 30),  # another allocation
        ("CALL_HOLD", "h-2", "alloc-2", 20),  # charged since: over
        ("CALL_HOLD", "h-9", "alloc-1", 30),  # no such hold
        ("NEXT_MONTH_HOLD", "nm-1", "alloc-3", 16),
        ("NEXT_MONTH_HOLD", "h-1", "alloc-1", 30),  # a call hold is not a next-month hold
        ("CHARGE_PENDING", "c-4", "alloc-4", 1),  # answered: nothing pending
        ("CHARGE_PENDING", "c-2", "alloc-2", 19),
    ]:
        with pytest.raises(SpendRefusedError, match=r"^OUTCOME_UNKNOWN_MISMATCH$"):
            state.check(body(subject, ref, alloc, amount))
    for subject, ref, alloc, amount in [
        ("CALL_HOLD", "h-1", "alloc-1", 30),
        ("NEXT_MONTH_HOLD", "nm-1", "alloc-3", 15),
        ("CHARGE_PENDING", "c-2", "alloc-2", 20),
    ]:
        state.check(body(subject, ref, alloc, amount))


def test_r9_the_unknown_marks_and_recovering_survive_a_checkpoint() -> None:
    ledger, _raw, _result, _before = _restored()
    state = ledger.state()
    again = SpendLedgerState.from_checkpoint_body(
        state.to_checkpoint_body(), verifier=p1_signer(), owner_verifier=owner_signer()
    )
    assert again.outcome_unknown("nm-1")
    assert again.recovering == 9


def test_r9_the_open_sends_are_the_last_charge_and_the_open_holds_only() -> None:
    raw = FakeSpendStore()
    ledger = _ledger(raw, LedgerStart.first())
    ledger.open_envelope(envelope_id="envl-1", env_id=ENV, month=DEC, amount=200, monthly_cap=200)
    a1, a2 = _alloc(ledger, 1), _alloc(ledger, 2)
    # a1: the pending cost of the first CHARGE was answered by the second
    ledger.charge(alloc_id=a1, charge_id="c-1a", actual_confirmed=0, pending_unknown=20)
    ledger.charge(alloc_id=a1, charge_id="c-1b", actual_confirmed=20, pending_unknown=0)
    # a2: answered first, then a call whose answer was lost
    ledger.charge(alloc_id=a2, charge_id="c-2a", actual_confirmed=5, pending_unknown=0)
    ledger.charge(alloc_id=a2, charge_id="c-2b", actual_confirmed=5, pending_unknown=7)
    # a next-month hold settled, one not
    ledger.hold_next_month(hold_id="nm-1", alloc_id=a1, month=JAN, call_id="call-1", amount=4)
    ledger.settle_hold(hold_id="nm-1", settle_id="s-1", kept=3)
    ledger.hold_next_month(hold_id="nm-2", alloc_id=a1, month=JAN, call_id="call-2", amount=6)
    state = ledger.state()
    assert state.open_sends() == (
        ("CHARGE_PENDING", "c-2b", a2, 7),
        ("NEXT_MONTH_HOLD", "nm-2", a1, 6),
    )
    settled = spend_types.OutcomeUnknown(
        subject="NEXT_MONTH_HOLD",
        ref_id="nm-1",
        alloc_id=a1,
        amount=4,
        witness_seq=9,
        witness_hash=WH,
    )
    with pytest.raises(SpendRefusedError, match=r"^OUTCOME_UNKNOWN_MISMATCH$"):
        state.check(settled)


def test_r12_after_a_restore_the_ledger_is_recovering_and_refuses_new_spending() -> None:
    ledger, _raw, _result, _before = _restored()
    state = ledger.state()
    assert state.recovering == 9
    # G22 changed (G21 point 1): no envelope is opened while RECOVERING either (before:
    # the envelope was opened here, and only the ALLOCATE was refused)
    envelope: dict[str, Any] = {"env_id": ENV, "month": FEB, "amount": 50, "monthly_cap": 50}
    assert _reason(lambda: ledger.open_envelope(envelope_id="envl-2", **envelope)) == ("RECOVERING")
    new: dict[str, Any] = {"run_plan_id": "plan-9", "run_id": "run-9", "env_id": ENV, "month": FEB}
    assert _reason(lambda: ledger.allocate(alloc_id="alloc-9", amount_max=10, **new)) == (
        "RECOVERING"
    )
    state = ledger.state()
    for body in (
        Allocate(alloc_id="alloc-9", amount_max=10, **new),
        CallHold(alloc_id="alloc-1", hold_id="h-9", month=DEC, amount=1),
        HoldNextMonth(hold_id="nm-9", alloc_id="alloc-4", month=JAN, call_id="call-9", amount=1),
    ):
        with pytest.raises(SpendRefusedError, match=r"^RECOVERING$"):
            state.check(body)


def test_r12_only_the_owners_signed_resume_lifts_recovering() -> None:
    ledger, raw, _result, _before = _restored()
    assert _reason(lambda: _resume(ledger, signer=p1_signer())) == "OWNER_KEY_IS_P1"
    assert _reason(lambda: _resume(ledger, ledger_id="ledger-other")) == "OWNER_SIGNATURE"
    assert _reason(lambda: _resume(ledger, seq=8)) == "NOT_RECOVERING"
    assert ledger.state().recovering == 9
    entry = _resume(ledger)
    assert entry.body.kind == "RESTORE_RESUME"
    assert raw.entries[-1] == entry
    state = ledger.state()
    assert state.recovering is None
    ledger.open_envelope(envelope_id="envl-2", env_id=ENV, month=FEB, amount=50, monthly_cap=50)
    ledger.allocate(
        alloc_id="alloc-9",
        run_plan_id="plan-9",
        run_id="run-9",
        env_id=ENV,
        month=FEB,
        amount_max=10,
    )
    # the old Runs stay as they were: sealed, and not started again
    assert ledger.state().allocation("alloc-1").sealed  # type: ignore[union-attr]
    again: dict[str, Any] = {
        "run_plan_id": "plan-10",
        "env_id": ENV,
        "month": FEB,
        "amount_max": 10,
    }
    assert _reason(lambda: ledger.allocate(alloc_id="alloc-10", run_id="run-1", **again)) == (
        "RUN_USED"
    )


def test_r12_the_state_takes_a_resume_only_of_an_applied_restore_and_its_hash() -> None:
    ledger, _raw, _result, _before = _restored()
    state = ledger.state()
    applied = state.entry_by_key("restore_applied:9")
    assert applied is not None

    def resume(seq: int, applied_hash: str) -> Any:
        message = spend_chain.restore_resume_message(
            ledger_id=LEDGER_ID, witness_seq=seq, applied_hash=applied_hash
        )
        return spend_types.RestoreResume(
            ledger_id=LEDGER_ID,
            witness_seq=seq,
            applied_hash=applied_hash,
            owner_signature=owner_signer().sign(message),
        )

    with pytest.raises(SpendRefusedError, match=r"^NOT_RECOVERING$"):
        state.check(resume(8, entry_hash(applied)))
    with pytest.raises(SpendRefusedError, match=r"^APPLIED_MISMATCH$"):
        state.check(resume(9, WH))  # signed, but over another record's hash
    state.check(resume(9, entry_hash(applied)))


def test_r12_two_restores_stay_recovering_until_each_is_resumed() -> None:
    _first, raw, _result, _before = _restored()
    later = _ledger(raw, LedgerStart.restart())
    later.apply_restore(witness_seq=12, witness_hash=WH, usage_floor={}, void_envelopes=[])
    assert later.state().recovering == 12
    owner_resumes = _resume
    owner_resumes(later, seq=12)
    assert later.state().recovering == 9  # the first restore is still not resumed
    owner_resumes(later, seq=9)
    assert later.state().recovering is None


def test_r12_a_ledger_without_a_restore_takes_no_restore_resume() -> None:
    raw = FakeSpendStore()
    ledger = _ledger(raw, LedgerStart.first())
    ledger.open_envelope(envelope_id="envl-1", env_id=ENV, month=DEC, amount=100, monthly_cap=100)
    assert _reason(lambda: _resume(ledger)) == "NOT_RECOVERING"
    assert ledger.state().recovering is None


def test_r12_the_admin_channel_knows_the_new_records() -> None:
    assert {"OUTCOME_UNKNOWN", "RESTORE_RESUME"} <= ledger_admin.ENTRY_KINDS
    # a restore runs while stopped: its unknown marks are taken then; the owner's
    # resume is not (as MONTH_RESUME)
    assert "OUTCOME_UNKNOWN" in ledger_admin.STOPPED_ALLOWED
    assert "RESTORE_RESUME" not in ledger_admin.STOPPED_ALLOWED


# ---------------------------------------------------------------- R12 in the application


def test_r12_the_application_opens_only_on_the_owners_resume_in_the_ledger() -> None:
    chain, backup, _months = _history()
    decision, restored = chain.restore(backup)
    assert decision.open
    app = restored.restore_app
    assert app is not None
    with pytest.raises(RestoreRefusedError, match=r"^OWNER_RESUME_NOT_RECORDED$"):
        app.owner_resume()
    with pytest.raises(RestoreRefusedError, match=r"^STOPPED$"):
        app.check()
    _resume(restored.ledger, seq=decision.witness_head)
    app.owner_resume()
    app.check()


# ---------------------------------------------------------------- G22


def test_g22_no_envelope_is_opened_while_recovering() -> None:
    ledger, raw, _result, _before = _restored()
    envelope: dict[str, Any] = {"env_id": ENV, "month": FEB, "amount": 50, "monthly_cap": 50}
    count = len(raw.entries)
    assert _reason(lambda: ledger.open_envelope(envelope_id="envl-2", **envelope)) == ("RECOVERING")
    with pytest.raises(SpendRefusedError, match=r"^RECOVERING$"):
        ledger.state().check(EnvelopeOpen(envelope_id="envl-2", **envelope))
    assert len(raw.entries) == count
    _resume(ledger)
    ledger.open_envelope(envelope_id="envl-2", **envelope)
    assert ledger.state().envelope_state("envl-2") == "OPEN"


def test_g22_the_records_of_what_happened_pass_while_recovering() -> None:
    ledger, raw, _result, _before = _restored()
    assert ledger.state().recovering == 9
    # the lost answer of alloc-2's call comes late: its CHARGE
    ledger.charge(alloc_id="alloc-2", charge_id="c-2b", actual_confirmed=30, pending_unknown=0)
    # the next-month hold of alloc-3 is settled at its amount
    ledger.settle_hold(hold_id="nm-1", settle_id="s-1", kept=15)
    # a revocation is recorded
    ledger.record_revocation(revocation_gen=1, cause="PERMISSION_REVOKED", scopes=("egress:x",))
    # a second restore (its sends were marked by the first one) is taken while RECOVERING
    later = _ledger(raw, LedgerStart.restart())
    later.apply_restore(witness_seq=12, witness_hash=WH, usage_floor={}, void_envelopes=[])
    # RELEASE, ENVELOPE_CLOSE and the rest are judged by their own rules, not by RECOVERING
    state = later.state()
    assert state.recovering == 12
    for body in (
        Release(alloc_id="alloc-2", release_id="r-2", release_amount=0),
        EnvelopeClose(envelope_id="envl-1"),
        Charge(alloc_id="alloc-1", charge_id="c-1", actual_confirmed=30, pending_unknown=0),
        HoldSettle(hold_id="nm-1", settle_id="s-2", kept=15),
        OutcomeUnknown(
            subject="CALL_HOLD",
            ref_id="h-1",
            alloc_id="alloc-1",
            amount=30,
            witness_seq=12,
            witness_hash=WH,
        ),
    ):
        assert _refusal(state, body) != "RECOVERING", body


def _refusal(state: SpendLedgerState, body: Any) -> str | None:
    """The state's refusal of ``body``, or None when it would take it."""
    try:
        state.check(body)
    except SpendRefusedError as exc:
        return exc.reason
    return None


def _month_stopped_at_the_restore() -> tuple[SpendLedger, FakeSpendStore]:
    """An allocation of 100 in a month capped at 100; the witness saw 150 used: the
    restore's seal puts the month above its cap and stops it (as in G13)."""
    raw = FakeSpendStore()
    first = _ledger(raw, LedgerStart.first())
    first.open_envelope(envelope_id="envl-1", env_id=ENV, month=DEC, amount=100, monthly_cap=100)
    first.allocate(
        alloc_id="alloc-1",
        run_plan_id="plan-1",
        run_id="run-1",
        env_id=ENV,
        month=DEC,
        amount_max=100,
    )
    first.charge(alloc_id="alloc-1", charge_id="c-1", actual_confirmed=10, pending_unknown=0)
    ledger = _ledger(raw, LedgerStart.restart())
    ledger.record_usage_floor(month=DEC, floor=150, witness_seq=9, witness_hash=WH)
    ledger.apply_restore(witness_seq=9, witness_hash=WH, usage_floor={DEC: 150}, void_envelopes=[])
    return ledger, raw


def test_g22_the_restore_resume_does_not_lift_a_month_stop() -> None:
    ledger, raw = _month_stopped_at_the_restore()
    state = ledger.state()
    assert state.month_stopped(DEC)
    assert state.recovering == 9
    assert [e.body.kind for e in raw.entries][-2:] == ["MONTH_STOP", "RESTORE_APPLIED"]
    _resume(ledger)
    state = ledger.state()
    assert state.recovering is None
    assert state.month_stopped(DEC)  # only a MONTH_RESUME lifts it
    refused = _reason(
        lambda: ledger.allocate(
            alloc_id="alloc-2",
            run_plan_id="plan-2",
            run_id="run-2",
            env_id=ENV,
            month=DEC,
            amount_max=1,
        )
    )
    assert refused == "MONTH_STOPPED"


def test_g22_the_restore_resume_does_not_lift_the_ledgers_spending_stop() -> None:
    ledger, raw, _result, _before = _restored()
    ledger.stop_spending("G22_STOP")
    _resume(ledger)  # recorded: it is not spending
    assert raw.entries[-1].body.kind == "RESTORE_RESUME"
    assert ledger.state().recovering is None
    assert ledger.spending_stopped == "G22_STOP"
    envelope: dict[str, Any] = {"env_id": ENV, "month": FEB, "amount": 50, "monthly_cap": 50}
    ledger.open_envelope(envelope_id="envl-2", **envelope)
    refused = _reason(
        lambda: ledger.allocate(
            alloc_id="alloc-9",
            run_plan_id="plan-9",
            run_id="run-9",
            env_id=ENV,
            month=FEB,
            amount_max=1,
        )
    )
    assert refused == "SPENDING_STOPPED"
    # a new handle of the same start is stopped too
    other = _ledger(raw, LedgerStart.restart())
    assert other.state().recovering is None


def test_g22_the_restore_resume_does_not_lift_the_folders_stop(tmp_path: Path) -> None:
    paths = {}
    for name in ("p1", "w"):
        paths[name] = tmp_path / name
        paths[name].mkdir()
        paths[name].chmod(0o700)
    witness = WitnessFolder(paths["w"], ledger_id=LEDGER_ID)
    chain = Chain(
        folder=P1Folder(paths["p1"], ledger_id=LEDGER_ID, witness=witness),
        witness_folder=witness,
    )
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    chain.start_run("plan-1", "run-1")
    call = chain.call("run-1", chain.owner_approves(BODY, max_cost=40), body=BODY)
    chain.answer(call, actual=25)
    decision, restarted = chain.restart_from_folder()
    assert decision.open
    folder = restarted.folder
    assert folder is not None
    assert restarted.state().recovering == decision.witness_head
    folder.stop_spending("G22_FOLDER")
    restarted.owner_resumes_after_restore()
    assert restarted.state().recovering is None
    assert folder.spending_stopped == "G22_FOLDER"
    assert restarted.ledger.spending_stopped == "G22_FOLDER"
    restarted.owner_opens_envelope("envl-2", amount=100, monthly_cap=300)
    restarted.owner_spend_approval(("plan-9", 50), approval_id="appr-9")
    assert _reason(lambda: restarted.start_run("plan-9", "run-9", approval_id="appr-9")) == (
        "SPENDING_STOPPED"
    )
    restarted.let_folders_go()


def test_g22_an_envelope_first_seen_at_the_backups_head_must_be_restored() -> None:
    """P138 E14 (its mutant O02: ``<=`` to ``<`` at the restored head's seq): the
    witness first sees envl-2 in the checkpoint at the backup's head."""
    chain, _old, _months = _history()
    chain.owner_opens_envelope("envl-2", amount=10, monthly_cap=300, month=JAN)
    chain.witness_checkpoint()
    backup = chain.backup()
    months = month_totals(chain.state())
    head = backup.entries[-1].seq
    first_seen = min(
        b.ledger_seq
        for b in _checkpoints(chain)
        if any(m.envelope_id == "envl-2" for m in b.envelopes or ())
    )
    assert first_seen == head  # the boundary itself
    assert "envl-2" in backup.envelope_ids
    held = _decide(chain, backup, months)
    assert held.open
    lost = _decide(chain, backup, months, envelope_ids=frozenset(backup.envelope_ids - {"envl-2"}))
    assert "ENVELOPE_NOT_RESTORED" in lost.blocked
    assert not lost.open
