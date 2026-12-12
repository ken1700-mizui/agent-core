"""G20: the caller's duties that were left (G12 chapter 6, G14/G15/G17 "残る務め") become
parts (docs/reviews/G20_CALLER_DUTIES.md).

a. a Run's start and finish: the entrance binds, allocates and tells the witness, and on
   the finish gives back or counts as unknown what the Run still holds;
b. the witness: the entrance's ``WitnessWriter`` writes after each CHARGE and seal, and
   a write that fails stops spending (G18);
c. a revocation: the entrance writes the raised floor to the witness, the record to the
   ledger, then the revocation book;
d. the send Lease: the entrance grants it, at most ``MAX_LEASE_SECONDS``, right before
   the send. Fakes only.
"""

from __future__ import annotations

import inspect
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

import pre3a_support.chain as chain_module
from agent_core.ports.witness import (
    CostCheckpointBody,
    GenerationFloorBody,
    PolicyVersionBody,
    SpendAllocationBody,
    SpendReleaseBody,
    WitnessUnreachableError,
    witness_hash,
)
from agent_core.runtime.restore_gate import (
    Generations,
    LedgerRecords,
    RestoreApplication,
    RestoreRefusedError,
    WitnessHeadMark,
)
from agent_core.runtime.send_entrance import (
    MAX_LEASE_SECONDS,
    EntranceRefusedError,
    MemoryHeadMarks,
    SendEntrance,
    WitnessWriteError,
    WitnessWriter,
    month_totals,
)
from agent_core.safety.revocation import RevocationCause, RevocationState
from agent_core.spend.binding import BindingState
from agent_core.spend.chain import entry_hash
from agent_core.spend.errors import SpendConflictError, SpendRefusedError, SpendStoreError
from agent_core.spend.types import Release, RevocationRecorded
from agent_core_egress.destination import DataLabel
from agent_core_egress.ledger_admin import ENTRY_KINDS, STOPPED_ALLOWED
from pre3a_support.chain import DEC, DEST, Chain, body_of
from pre3a_support.witness_fakes import FakeWitness, HmacWitnessSigner

BODY = body_of("what the owner read")
SCOPE = f"egress:{DEST}"


def _running(**kw: Any) -> Chain:
    chain = Chain(**kw)
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100), ("plan-3", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    return chain


def _entrance(chain: Chain) -> SendEntrance:
    assert chain.entrance is not None
    return chain.entrance


def _kinds(chain: Chain) -> list[str]:
    return [e.body.kind for e in chain.raw_store.entries]


def _witnessed(chain: Chain) -> list[str]:
    return [r.body.kind for r in chain.witness.read(1)]


def _released(chain: Chain, alloc_id: str) -> int:
    for e in chain.raw_store.entries:
        if isinstance(e.body, Release) and e.body.alloc_id == alloc_id:
            return e.body.release_amount
    raise AssertionError("no RELEASE")


def _call(chain: Chain, run_id: str = "run-1", cost: int = 10, **kw: Any) -> Any:
    body = body_of(f"call {chain._bump()}")
    return chain.call(run_id, chain.owner_approves(body, max_cost=cost), body=body, **kw)


def _reason(fn: Any) -> str:
    try:
        fn()
    except (SpendRefusedError, EntranceRefusedError, RestoreRefusedError) as exc:
        return str(exc.reason)
    except (ValueError, WitnessWriteError) as exc:
        return str(getattr(exc, "reason", exc))
    raise AssertionError("not refused")


# ================================================================ a. a Run


def test_the_entrance_starts_a_run_binds_allocates_and_tells_the_witness() -> None:
    chain = _running()
    before = len(chain.witness.read(1))
    binding = _entrance(chain).start_run(chain.run_request("plan-1", "run-1"))
    assert binding.state is BindingState.BOUND
    view = chain.state().allocation("alloc-run-1")  # the entrance names it
    assert view is not None
    assert view.run_id == "run-1"
    assert view.amount_max == 100
    new = chain.witness.read(before + 1)
    assert [r.body.kind for r in new] == ["SPEND_ALLOCATION", "COST_CHECKPOINT"]
    alloc = new[0].body
    assert isinstance(alloc, SpendAllocationBody)
    assert (alloc.allocation_id, alloc.run_id, alloc.month, alloc.amount_max) == (
        "alloc-run-1",
        "run-1",
        DEC,
        100,
    )
    checkpoint = new[1].body
    assert isinstance(checkpoint, CostCheckpointBody)
    head = chain.state().head_entry
    assert head is not None
    assert (checkpoint.ledger_seq, checkpoint.ledger_hash) == (head.seq, entry_hash(head))
    assert _entrance(chain).open_runs == ("run-1",)


def test_a_refused_allocation_voids_the_binding_and_tells_the_witness_nothing() -> None:
    chain = Chain()
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100))
    chain.owner_opens_envelope("envl-1", amount=50, monthly_cap=50)  # too small
    before = _witnessed(chain)
    entrance = _entrance(chain)
    assert _reason(lambda: entrance.start_run(chain.run_request("plan-1", "run-1"))) != ""
    binding = chain.book.binding_for_run("run-1")
    assert binding is not None
    assert binding.state is BindingState.VOID
    assert "ALLOCATE" not in _kinds(chain)
    assert _witnessed(chain) == before
    assert entrance.open_runs == ()


def test_a_stopped_entrance_starts_no_run_and_binds_nothing() -> None:
    chain = _running()
    chain.ledger.stop_spending("TEST_STOP")
    entrance = _entrance(chain)
    assert _reason(lambda: entrance.start_run(chain.run_request("plan-1", "run-1"))) == (
        "SPENDING_STOPPED"
    )
    assert chain.book.binding_for_run("run-1") is None


def test_the_finish_gives_back_what_was_not_sent_and_counts_the_rest_unknown() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    done = _call(chain, cost=10)
    chain.answer(done, actual=7)  # confirmed 7
    started = _call(chain, cost=20, begin_only=True)  # the write began: unknown
    assert started.stage == "STARTED"
    chain.p3.entrance.raise_access_epoch(99)
    refused = _call(chain, cost=30)  # refused at the door: nothing left
    assert not refused.sent
    chain.finish_run("run-1")
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown) == (7, 20)
    assert _released(chain, "alloc-run-1") == 100 - 7 - 20
    release = [r.body for r in chain.witness.read(1) if isinstance(r.body, SpendReleaseBody)]
    assert [(b.allocation_id, b.amount_used) for b in release] == [("alloc-run-1", 27)]
    assert _witnessed(chain)[-1] == "COST_CHECKPOINT"
    binding = chain.book.binding_for_run("run-1")
    assert binding is not None
    assert binding.state is BindingState.CONSUMED
    assert _entrance(chain).open_runs == ()
    # the unknown call is reconciled later, after the finish
    chain.reconcile(started, actual=4)
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown) == (11, 0)


class _FinishInTheMiddle:
    """A PEP port that finishes the Run while the call is between its hold and its
    permit (another thread of P1 would)."""

    def __init__(self, chain: Chain, run_id: str) -> None:
        self.chain, self.run_id, self.p3 = chain, run_id, chain.p3
        self.sends = 0

    @property
    def pep_instance_id(self) -> str:
        return self.p3.pep_instance_id

    def check(self, sealed: object, **kw: Any) -> Any:
        answer = self.p3.check(sealed, **kw)
        _entrance(self.chain).finish_run(self.run_id)
        return answer

    def grant_lease(self, ttl: float) -> None:
        self.p3.entrance.grant_lease(ttl)

    def send(self, *args: Any, **kw: Any) -> Any:
        self.sends += 1
        return self.p3.entrance.send(*args, **kw)

    def revoke(self, new_gen: int) -> Any:
        return self.p3.revoke(new_gen)


def test_a_call_held_when_its_run_finishes_is_counted_unknown_and_not_sent() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    port = _FinishInTheMiddle(chain, "run-1")
    _entrance(chain).use_pep(port)
    result = _call(chain, cost=25)
    assert (result.stage, result.reason) == ("PERMIT", "RUN_FINISHED")
    assert port.sends == 0
    assert chain.p3.transport.events == []
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert view.pending_unknown == 25
    assert _released(chain, "alloc-run-1") == 75
    assert chain.exact_uses == {}


def test_a_finished_or_foreign_run_gets_no_call() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    chain.finish_run("run-1")
    after = _call(chain)
    assert after.stage == "BINDING"
    assert _reason(lambda: chain.finish_run("run-1")) == "RUN_NOT_OPEN"
    # bound in the book by someone else, not started by this entrance
    chain.book.start(
        chain.run_request("plan-2", "run-2"),
        now=chain.wall.now(),
        current_epoch=chain.approval_epoch,
        run_recovering=False,
    )
    foreign = _call(chain, "run-2")
    assert (foreign.stage, foreign.reason) == ("BINDING", "RUN_NOT_STARTED")
    assert "CALL_HOLD" not in _kinds(chain)


def test_a_run_in_a_with_block_is_finished_even_when_the_block_fails() -> None:
    chain = _running()
    entrance = _entrance(chain)
    with (  # noqa: PT012
        pytest.raises(RuntimeError, match="the run broke"),
        entrance.run(chain.run_request("plan-1", "run-1")),
    ):
        _call(chain, cost=10, begin_only=True)
        raise RuntimeError("the run broke")
    assert entrance.open_runs == ()
    assert _released(chain, "alloc-run-1") == 90


def test_close_finishes_every_open_run_and_then_starts_nothing() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    chain.start_run("plan-2", "run-2")
    _call(chain, "run-2", cost=10, begin_only=True)
    entrance = _entrance(chain)
    entrance.close()
    assert entrance.open_runs == ()
    allocs = [e.body.kind for e in chain.raw_store.entries if e.body.kind == "ALLOCATE"]
    releases = [e.body.kind for e in chain.raw_store.entries if e.body.kind == "RELEASE"]
    assert len(allocs) == len(releases) == 2
    assert _reason(lambda: entrance.start_run(chain.run_request("plan-3", "run-3"))) == (
        "ENTRANCE_CLOSED"
    )
    closed = _call(chain, "run-1")
    assert (closed.stage, closed.reason) == ("CLOSED", "ENTRANCE_CLOSED")


# ================================================================ b. the witness


def _writer(**kw: Any) -> tuple[WitnessWriter, FakeWitness, Chain]:
    chain = _running()
    witness = kw.pop("witness", None) or FakeWitness()
    marks = kw.pop("marks", None) or MemoryHeadMarks()
    writer = WitnessWriter(
        witness=witness, signer=HmacWitnessSigner(), marks=marks, ledger=chain.ledger
    )
    return writer, witness, chain


_POLICY = PolicyVersionBody(
    kind="POLICY_VERSION", version_seq=1, policy_version="p-1", policy_hash="sha256:" + "a" * 64
)


def test_the_writer_raises_its_mark_then_appends_and_follows_the_witness() -> None:
    order: list[str] = []
    witness = FakeWitness()

    class Marks(MemoryHeadMarks):
        def raise_mark(self, mark: WitnessHeadMark) -> None:
            order.append(f"mark {mark.seq}")
            super().raise_mark(mark)

    writer, _, _ = _writer(witness=witness, marks=Marks())
    first = writer.write(_POLICY)
    order.append(f"witness {witness.head_seq}")
    second = writer.write(_POLICY)
    assert (first.seq, second.seq) == (1, 2)
    assert second.prev_hash == witness_hash(first)
    assert order == ["mark 1", "witness 1", "mark 2"]
    assert writer.seen_head() == WitnessHeadMark(seq=2, record_hash=witness_hash(second))


@pytest.mark.parametrize(
    ("fault", "reason"),
    [("taken", "WITNESS_SEQ_TAKEN"), ("unreachable", "WITNESS_NOT_WRITTEN")],
)
def test_a_witness_write_that_fails_stops_spending(fault: str, reason: str) -> None:
    witness = FakeWitness()
    writer, _, chain = _writer(witness=witness)
    writer.write(_POLICY)
    if fault == "taken":
        witness.append = lambda record: False  # type: ignore[method-assign]
    else:
        witness.append_faults.append("unreachable")
    with pytest.raises((WitnessWriteError, WitnessUnreachableError)):
        writer.write(_POLICY)
    assert chain.ledger.spending_stopped == reason


def test_a_mark_that_cannot_be_raised_stops_spending_and_writes_nothing() -> None:
    class Broken(MemoryHeadMarks):
        def raise_mark(self, mark: WitnessHeadMark) -> None:
            raise OSError("no room")

    writer, witness, chain = _writer(marks=Broken())
    with pytest.raises(OSError, match="no room"):
        writer.write(_POLICY)
    assert witness.head_seq == 0
    assert chain.ledger.spending_stopped == "MARK_NOT_WRITTEN"


@pytest.mark.parametrize("change", ["truncate", "fork"])
def test_a_witness_that_does_not_hold_the_mark_stops_spending(change: str) -> None:
    witness = FakeWitness()
    writer, _, chain = _writer(witness=witness)
    writer.write(_POLICY)
    writer.write(_POLICY)
    if change == "truncate":
        witness.truncate(1)
    else:
        other = _POLICY.model_copy(update={"version_seq": 9})
        witness.replace(2, witness.seal(other, seq=2, prev_hash=witness_hash(witness.records[0])))
    head = witness.head_seq
    with pytest.raises(WitnessWriteError):
        writer.write(_POLICY)
    assert witness.head_seq == head
    assert chain.ledger.spending_stopped == "WITNESS_NOT_AT_MARK"


def test_the_entrance_cannot_be_built_without_its_witness_writer() -> None:
    params = inspect.signature(SendEntrance).parameters
    assert "after_charge" not in params
    assert params["witness"].default is inspect.Parameter.empty


def test_a_restore_writes_the_floor_first_and_a_checkpoint_after_its_seals() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    _call(chain, cost=10, begin_only=True)
    backup = chain.backup()
    decision, restored = chain.restore(backup)
    assert decision.open
    records = restored.witness.read(backup.witness_seq + 1)
    kinds = [r.body.kind for r in records]
    assert kinds[0] == "GENERATION_FLOOR"
    assert kinds[-1] == "COST_CHECKPOINT"
    checkpoint = records[-1].body
    assert isinstance(checkpoint, CostCheckpointBody)
    head = restored.state().head_entry
    assert head is not None
    assert head.body.kind == "RESTORE_APPLIED"
    assert checkpoint.ledger_seq == head.seq
    floor = records[0].body
    assert isinstance(floor, GenerationFloorBody)
    assert decision.new_generations is not None
    assert floor.revocation_gen == decision.new_generations.revocation_gen


def test_an_open_restore_is_not_applied_without_the_witness() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    backup = chain.backup()
    decision, _ = chain.restore(backup)
    again = Chain(entries=backup.entries, generations=backup.generations, restored=True)
    application = RestoreApplication(decision)
    with pytest.raises(RestoreRefusedError, match="WITNESS_REQUIRED"):
        application.apply(ledger=again.ledger, bindings=again.book)
    assert not application.applied
    assert "RESTORE_APPLIED" not in _kinds(again)


def test_month_totals_name_every_month_a_floor_raised() -> None:
    """GAP-10: a month that only a restore's USAGE_FLOOR raised is in the totals."""
    chain = _running()
    chain.start_run("plan-1", "run-1")
    chain.ledger.record_usage_floor(
        month="2026-11", floor=40, witness_seq=1, witness_hash="sha256:" + "b" * 64
    )
    totals = {t.month: (t.confirmed, t.held) for t in month_totals(chain.state())}
    assert totals["2026-11"] == (0, 40)
    assert totals[DEC] == (0, 100)


def test_ledger_records_answer_the_restore_gate() -> None:
    """GAP-11: the restore gate's ``RestoredLedger`` over a ledger's records is a part."""
    chain = _running()
    entries = tuple(chain.raw_store.entries)
    records = LedgerRecords(entries)
    assert records.head_seq == len(entries)
    assert records.hash_at(1) == entry_hash(entries[0])
    with pytest.raises(IndexError):
        records.hash_at(len(entries) + 1)


# ================================================================ c. a revocation


def test_a_revocation_goes_to_the_witness_then_the_ledger_then_the_book() -> None:
    chain = _running()
    gen = chain.revocations.revocation_gen
    record = _entrance(chain).record_revocation(RevocationCause.PERMISSION_REVOKED, (SCOPE,))
    assert record.revocation_gen == gen + 1
    *_, floor, checkpoint = (r.body for r in chain.witness.read(1))
    assert isinstance(floor, GenerationFloorBody)
    assert floor.revocation_gen == gen + 1
    assert isinstance(checkpoint, CostCheckpointBody)
    assert checkpoint.ledger_seq == chain.raw_store.entries[-1].seq
    body = chain.raw_store.entries[-1].body
    assert isinstance(body, RevocationRecorded)
    assert (body.revocation_gen, body.cause, body.scopes) == (
        gen + 1,
        "PERMISSION_REVOKED",
        (SCOPE,),
    )
    assert chain.revocations.state(gen + 1) is RevocationState.RECORDED
    assert chain.state().revocation_gen == gen + 1
    assert _entrance(chain).generations.revocation_gen == gen + 1


def test_a_revocation_the_witness_did_not_take_is_in_neither_ledger_nor_book() -> None:
    chain = _running()
    gen = chain.revocations.revocation_gen
    chain.witness.append_faults.append("unreachable")
    with pytest.raises(WitnessUnreachableError):
        _entrance(chain).record_revocation(RevocationCause.PERMISSION_REVOKED, (SCOPE,))
    assert "REVOCATION_RECORDED" not in _kinds(chain)
    assert chain.revocations.revocation_gen == gen
    assert _entrance(chain).stopped is not None


def test_a_revocation_the_ledger_did_not_take_is_not_in_the_book() -> None:
    chain = _running()
    gen = chain.revocations.revocation_gen
    chain.raw_store.append_faults.append("fail")
    with pytest.raises(SpendStoreError):
        _entrance(chain).record_revocation(RevocationCause.PERMISSION_REVOKED, (SCOPE,))
    assert chain.revocations.revocation_gen == gen
    assert _entrance(chain).stopped is not None


def test_a_bad_revocation_writes_nothing() -> None:
    chain = _running()
    before = (len(chain.raw_store.entries), chain.witness.head_seq)
    for scopes in ((), ("",)):
        with pytest.raises(ValueError, match="BAD_SCOPE"):
            _entrance(chain).record_revocation(RevocationCause.PERMISSION_REVOKED, scopes)
    assert (len(chain.raw_store.entries), chain.witness.head_seq) == before


def test_the_ledger_takes_only_a_raised_revocation_generation() -> None:
    chain = _running()
    record = _entrance(chain).record_revocation(RevocationCause.PERMISSION_REVOKED, (SCOPE,))
    gen = record.revocation_gen
    assert (
        _reason(
            lambda: chain.ledger.record_revocation(
                revocation_gen=gen - 1, cause="PERMISSION_REVOKED", scopes=(SCOPE,)
            )
        )
        == "REVOCATION_NOT_RAISED"
    )
    # the same record again is the ledger's own idempotent answer; other content conflicts
    again = chain.ledger.record_revocation(
        revocation_gen=gen, cause="PERMISSION_REVOKED", scopes=(SCOPE,)
    )
    assert again == chain.raw_store.entries[-1]
    with pytest.raises(SpendConflictError):
        chain.ledger.record_revocation(revocation_gen=gen, cause="STOPPED", scopes=("*",))


def test_an_entrance_does_not_open_on_a_book_behind_the_ledger() -> None:
    chain = _running()
    chain.record_revocation(RevocationCause.PERMISSION_REVOKED, SCOPE)
    backup = chain.backup()
    behind = Chain(
        entries=backup.entries,
        generations=backup.generations.model_copy(update={"revocation_gen": 1}),
        restored=True,
    )
    decision, _ = chain.restore(backup)
    for approval in backup.approvals:
        behind.book.register(approval)
    application = RestoreApplication(decision)
    assert decision.new_generations is not None
    application.apply(ledger=behind.ledger, bindings=behind.book, witness=behind.witness_writer)
    behind.open_entrance(application)
    assert behind.entrance is None
    assert behind.entrance_refused == "REVOCATION_BEHIND"


def test_the_entrance_confirms_a_revocation_at_its_pep() -> None:
    """GAP-8: the PEP's acknowledgement becomes the book's evidence in the part."""
    chain = _running()
    record = _entrance(chain).record_revocation(RevocationCause.PERMISSION_REVOKED, (SCOPE,))
    ack, confirmed = _entrance(chain).revoke_at_pep(record)
    assert ack.revocation_gen == record.revocation_gen
    assert confirmed.enforced == (record.revocation_gen,)
    assert chain.revocations.state(record.revocation_gen) is RevocationState.ENFORCED


def test_the_admin_store_takes_a_revocation_also_while_stopped() -> None:
    assert "REVOCATION_RECORDED" in ENTRY_KINDS
    assert "REVOCATION_RECORDED" in STOPPED_ALLOWED
    chain = _running(via_admin=True)
    record = _entrance(chain).record_revocation(RevocationCause.PERMISSION_REVOKED, (SCOPE,))
    assert chain.state().revocation_gen == record.revocation_gen


# ================================================================ d. the Lease


class _Recording:
    """A PEP port that records the Lease the entrance grants; ``late`` lets the mono
    clock pass that many seconds between the grant and the send."""

    def __init__(self, chain: Chain, *, late: float = 0.0) -> None:
        self.chain, self.p3, self.late = chain, chain.p3, late
        self.leases: list[float] = []

    @property
    def pep_instance_id(self) -> str:
        return self.p3.pep_instance_id

    def check(self, sealed: object, **kw: Any) -> Any:
        return self.p3.check(sealed, **kw)

    def grant_lease(self, ttl: float) -> None:
        self.leases.append(ttl)
        self.p3.entrance.grant_lease(ttl)

    def send(self, *args: Any, **kw: Any) -> Any:
        self.chain.mono.advance(self.late)
        return self.p3.entrance.send(*args, **kw)

    def revoke(self, new_gen: int) -> Any:
        return self.p3.revoke(new_gen)


@contextmanager
def _port(chain: Chain, **kw: Any) -> Iterator[_Recording]:
    port = _Recording(chain, **kw)
    _entrance(chain).use_pep(port)
    yield port


def test_the_entrance_grants_its_own_lease_before_each_send() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    with _port(chain) as port:
        assert _call(chain).sent
        assert _call(chain).sent
    assert port.leases == [MAX_LEASE_SECONDS, MAX_LEASE_SECONDS]
    assert MAX_LEASE_SECONDS == 3.0
    # the PEP does not renew it by itself any more
    assert "grant_lease" not in inspect.getsource(chain_module.FakeP3.send)


def test_a_lease_the_caller_asks_for_is_taken_only_within_the_cap() -> None:
    for bad in (0, -1.0, MAX_LEASE_SECONDS + 0.5, float("nan"), float("inf"), "1", True):
        with pytest.raises(ValueError, match="BAD_LEASE_SECONDS"):
            Chain(lease_seconds=bad)  # type: ignore[arg-type]
    chain = Chain(lease_seconds=1.0)
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    chain.start_run("plan-1", "run-1")
    with _port(chain) as port:
        assert _call(chain).sent
    assert port.leases == [1.0]


def test_a_lease_that_ran_out_sends_nothing_and_gives_the_hold_back() -> None:
    chain = Chain(lease_seconds=1.0)
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    chain.start_run("plan-1", "run-1")
    with _port(chain, late=1.5):
        result = _call(chain, cost=10)
    assert not result.sent
    assert result.reason == "LEASE_EXPIRED"
    assert chain.p3.transport.events == []
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert view.pending_unknown == 0


# ================================================================ the glue


def test_the_glue_no_longer_does_the_four_duties() -> None:
    source = inspect.getsource(chain_module)
    for gone in (
        "self.book.start(",
        "self.ledger.allocate(",
        "self.ledger.release(",
        "self.book.consume(",
        "self.revocations.record(",
        "self.witness.seal(",
        "self.witness.append(",
        "after_charge=",
        "allocation_for(",
        "def month_totals",
        "class EntriesLedger",
        "def evidence_of",
    ):
        assert gone not in source, gone
    call = inspect.getsource(chain_module.Chain.call)
    assert "alloc_id" not in call


def test_the_glue_takes_its_generations_from_the_entrance() -> None:
    chain = _running()
    before = _entrance(chain).generations
    assert isinstance(before, Generations)
    assert before == chain.generations
    chain.record_revocation(RevocationCause.PERMISSION_REVOKED, SCOPE)
    assert chain.generations == _entrance(chain).generations
    assert chain.generations.revocation_gen == before.revocation_gen + 1


# ================================================================ the edges of the parts


def _builder_parts(chain: Chain, **change: Any) -> dict[str, Any]:
    entrance = _entrance(chain)
    parts: dict[str, Any] = {
        "ledger": chain.ledger,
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
        "sag": entrance._sag,
        "records": chain.records,
        "wall": chain.wall,
        "mono": chain.mono,
        "call_seconds": 60.0,
        "receipt_signer": chain.receipt_signer,
        "witness": chain.witness_writer,
        "worker_gen": 0,
    }
    parts.update(change)
    return parts


def test_the_entrance_checks_its_witness_writer_and_worker_generation() -> None:
    chain = _running()
    start = object()  # never reached: the parts are checked first
    with pytest.raises(TypeError, match="WitnessWriter"):
        SendEntrance(start=start, **_builder_parts(chain, witness=object()))  # type: ignore[arg-type]
    other = chain_module.witness_writer_for(Chain().ledger)
    with pytest.raises(EntranceRefusedError, match="WITNESS_OF_ANOTHER_LEDGER"):
        SendEntrance(start=start, **_builder_parts(chain, witness=other))  # type: ignore[arg-type]
    for bad in (-1, True, 1.0):
        with pytest.raises(ValueError, match="BAD_WORKER_GEN"):
            SendEntrance(start=start, **_builder_parts(chain, worker_gen=bad))  # type: ignore[arg-type]


def test_the_writer_checks_its_parts_and_a_memory_mark_only_rises() -> None:
    chain = _running()
    with pytest.raises(TypeError, match="WitnessSigner"):
        WitnessWriter(
            witness=FakeWitness(),
            signer=object(),  # type: ignore[arg-type]
            marks=MemoryHeadMarks(),
            ledger=chain.ledger,
        )
    with pytest.raises(TypeError, match="SpendLedger"):
        WitnessWriter(
            witness=FakeWitness(),
            signer=HmacWitnessSigner(),
            marks=MemoryHeadMarks(),
            ledger=object(),  # type: ignore[arg-type]
        )
    marks = MemoryHeadMarks()
    one = WitnessHeadMark(seq=2, record_hash="sha256:" + "1" * 64)
    marks.raise_mark(one)
    marks.raise_mark(one)  # the same again
    assert _reason(lambda: marks.raise_mark(one.model_copy(update={"seq": 1}))) == "MARK_LOWERED"
    other = one.model_copy(update={"record_hash": "sha256:" + "2" * 64})
    assert _reason(lambda: marks.raise_mark(other)) == "MARK_FORKED"
    assert marks.mark() == one


def test_a_writer_without_a_mark_follows_the_witness_and_skips_an_empty_ledger() -> None:
    witness = FakeWitness()
    witness.add(_POLICY, _POLICY)
    chain = Chain(entries=(), with_pep=False)
    writer = WitnessWriter(
        witness=witness, signer=witness.signer, marks=MemoryHeadMarks(), ledger=chain.ledger
    )
    record = writer.write(_POLICY)
    assert (record.seq, record.prev_hash) == (3, witness_hash(witness.records[1]))
    empty = Chain(with_pep=False, restored=True)
    blank = WitnessWriter(
        witness=FakeWitness(),
        signer=HmacWitnessSigner(),
        marks=MemoryHeadMarks(),
        ledger=empty.ledger,
    )
    assert blank.checkpoint() is None


def test_a_checkpoint_whose_ledger_cannot_be_read_stops_spending() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    chain.raw_store.read_faults.append("fail")
    with pytest.raises(SpendStoreError):
        chain.witness_writer.checkpoint()
    assert chain.ledger.spending_stopped == "WITNESS_NOT_WRITTEN"


def test_ledger_records_take_records_in_order_only() -> None:
    chain = _running()
    entries = tuple(chain.raw_store.entries)
    with pytest.raises(ValueError, match="LEDGER_RECORDS_ORDER"):
        LedgerRecords(entries[1:])
    with pytest.raises(ValueError, match="LEDGER_RECORDS_ORDER"):
        LedgerRecords([object()])  # type: ignore[list-item]
    records = LedgerRecords(entries)
    for bad in (0, True):
        with pytest.raises(IndexError):
            records.hash_at(bad)


def test_the_ledgers_new_doors_take_their_own_shapes_only() -> None:
    chain = _running()
    with pytest.raises(TypeError, match="Allocate"):
        chain.ledger.allocate_from({"alloc_id": "a"})  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="scopes"):
        chain.ledger.record_revocation(revocation_gen=50, cause="STOPPED", scopes="*")
    for fields in (
        {"revocation_gen": 50, "cause": "STOPPED", "scopes": ("b", "a")},
        {"revocation_gen": 50, "cause": "STOPPED", "scopes": ("a", "a")},
        {"revocation_gen": 50, "cause": "stopped", "scopes": ("a",)},
        {"revocation_gen": 0, "cause": "STOPPED", "scopes": ("a",)},
        {"revocation_gen": 50, "cause": "STOPPED", "scopes": ()},
        {"revocation_gen": 50, "cause": "STOPPED", "scopes": ("a b",)},
    ):
        with pytest.raises(ValueError, match="validation error"):
            RevocationRecorded.model_validate(fields)
    assert Chain().state().revocation_gen == 0


def test_the_witness_folder_takes_only_a_mark_of_numbers_and_text(tmp_path: Any) -> None:
    from agent_core.adapters.p1_folder import P1FolderError, WitnessFolder

    path = tmp_path / "witness"
    path.mkdir(mode=0o700)
    with WitnessFolder(path, ledger_id="ledger-g20") as folder:
        bad = WitnessHeadMark.model_construct(seq="1", record_hash="sha256:" + "1" * 64)  # type: ignore[arg-type]
        with pytest.raises(P1FolderError, match="BAD_MARK"):
            folder.raise_mark(bad)
        assert folder.mark() is None
        folder.raise_mark(WitnessHeadMark(seq=1, record_hash="sha256:" + "1" * 64))
        mark = folder.mark()
        assert mark is not None
        assert mark.seq == 1


def test_an_open_restore_without_the_witness_voids_nothing() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    decision, _ = chain.restore(chain.backup())

    class Book:
        def __init__(self) -> None:
            self.voided: list[str] = []

        def void_approval(self, approval_id: str) -> None:
            self.voided.append(approval_id)

    book = Book()
    with pytest.raises(RestoreRefusedError, match="WITNESS_REQUIRED"):
        RestoreApplication(decision).apply(ledger=object(), bindings=book)  # type: ignore[arg-type]
    assert book.voided == []


def test_no_pep_no_confirmation_and_a_moved_generation_stops() -> None:
    lone = Chain(with_pep=False)
    lone.boot()
    record = _entrance(lone).record_revocation(RevocationCause.PERMISSION_REVOKED, (SCOPE,))
    assert _reason(lambda: _entrance(lone).revoke_at_pep(record)) == "NO_PEP"
    chain = _running()
    book = chain.revocations
    real = book.record

    def moved(cause: Any, scopes: Any) -> Any:
        real(cause, scopes)
        return real(cause, scopes)  # a second raise: not the generation written

    book.record = moved  # type: ignore[method-assign]
    with pytest.raises(EntranceRefusedError, match="REVOCATION_GEN_MOVED"):
        _entrance(chain).record_revocation(RevocationCause.PERMISSION_REVOKED, (SCOPE,))
    assert _entrance(chain).stopped == "REVOCATION_NOT_RECORDED"


def test_close_tries_every_run_and_raises_what_failed() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    chain.start_run("plan-2", "run-2")
    chain.raw_store.append_faults.extend(["fail", "fail"])
    entrance = _entrance(chain)
    with pytest.raises(ExceptionGroup) as group:
        entrance.close()
    assert len(group.value.exceptions) == 2
    assert entrance.open_runs == ("run-1", "run-2")  # their RELEASE was not written
    one = _running()
    one.start_run("plan-1", "run-1")
    one.raw_store.append_faults.append("fail")
    with pytest.raises(SpendStoreError):
        _entrance(one).close()


def test_a_finish_whose_release_failed_can_be_asked_again() -> None:
    chain = _running(via_admin=False)
    chain.start_run("plan-1", "run-1")
    chain.raw_store.append_faults.append("fail")
    with pytest.raises(SpendStoreError):
        chain.finish_run("run-1")
    assert _entrance(chain).open_runs == ("run-1",)
    chain.finish_run("run-1")  # RELEASE is a record of what happened: taken when stopped
    assert _entrance(chain).open_runs == ()
    assert _released(chain, "alloc-run-1") == 100


@pytest.mark.parametrize("where", ["start", "refused", "consume"])
def test_a_binding_book_that_fails_stops_spending(
    where: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    chain = _running()
    entrance = _entrance(chain)

    def broken(*a: Any, **k: Any) -> Any:
        raise OSError("the book could not write")

    if where == "consume":
        chain.start_run("plan-1", "run-1")
        monkeypatch.setattr(chain.book, "consume", broken)
        with pytest.raises(OSError, match="book"):
            chain.finish_run("run-1")
    elif where == "start":
        monkeypatch.setattr(chain.book, "start", broken)
        with pytest.raises(OSError, match="book"):
            entrance.start_run(chain.run_request("plan-1", "run-1"))
    else:
        chain.owner_spend_approval(("plan-big", 500), approval_id="appr-big")
        monkeypatch.setattr(chain.book, "allocation_refused", broken)
        with pytest.raises(OSError, match="book"):  # the envelope of 300 refuses 500
            entrance.start_run(chain.run_request("plan-big", "run-1", approval_id="appr-big"))
    assert entrance.stopped == "BOOK_NOT_WRITTEN"


def test_a_lease_the_pep_did_not_take_gives_the_hold_back() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")

    class NoLease(_Recording):
        def grant_lease(self, ttl: float) -> None:
            raise RuntimeError("the supervisor is away")

    _entrance(chain).use_pep(NoLease(chain))
    with pytest.raises(RuntimeError, match="supervisor"):
        _call(chain, cost=10)
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert view.pending_unknown == 0
    assert chain.p3.transport.events == []


def test_a_restored_entrance_that_is_not_resumed_starts_no_run() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    _, restored = chain.restore(chain.backup())
    restored.owner_spend_approval(("plan-7", 50), approval_id="appr-7")
    assert _reason(lambda: restored.start_run("plan-7", "run-7", approval_id="appr-7")) == (
        "STOPPED"
    )
    restored.owner_resumes_after_restore()
    restored.owner_opens_envelope("envl-7", amount=100, monthly_cap=300)
    restored.start_run("plan-7", "run-7", approval_id="appr-7")
    assert _entrance(restored).open_runs == ("run-7",)


class _NoWordAttempt:
    """What a PEP answers when it says neither sent, started nor nothing sent."""

    written = unfinished = nothing_sent = inspected = False
    refused_at = reason = None

    def complete(self) -> None:
        raise AssertionError("not asked")

    def receive_failed(self) -> None:
        raise AssertionError("not asked")


class _FinishDuringTheSend(_FinishInTheMiddle):
    """A PEP port whose send runs while the Run is finished, and answers nothing clear."""

    def check(self, sealed: object, **kw: Any) -> Any:
        return self.p3.check(sealed, **kw)

    def send(self, *args: Any, **kw: Any) -> Any:
        self.sends += 1
        _entrance(self.chain).finish_run(self.run_id)
        return _NoWordAttempt()


def test_a_call_counted_unknown_by_its_runs_finish_is_not_charged_again() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    port = _FinishDuringTheSend(chain, "run-1")
    _entrance(chain).use_pep(port)
    body = body_of("a call whose Run ends during the send")
    approved = chain.owner_approves(body, max_cost=25)
    outcome = _entrance(chain).call(
        "run-1",
        approved.signed,
        destination_id=DEST,
        method="POST",
        path=chain_module.PATH,
        body=body,
        content_type=chain_module.JSON_TYPE,
        labels=chain_module.egress_labels(frozenset({DataLabel.INTERNAL})),
        max_cost=25,
    )
    assert (outcome.stage, port.sends) == ("GATE", 1)
    kinds = _kinds(chain)
    assert kinds[-1] == "RELEASE"  # nothing after the Run's release
    assert kinds.count("CHARGE") == 1
    # (the ledger would take the same CHARGE again as its idempotent answer; the
    # witness would get a second checkpoint)
    assert _witnessed(chain)[-2:] == ["SPEND_RELEASE", "COST_CHECKPOINT"]
    view = chain.state().allocation("alloc-run-1")
    assert view is not None
    assert view.pending_unknown == 25


def test_the_ledger_sorts_the_scope_names_of_a_revocation_and_names_each_once() -> None:
    chain = _running()
    entry = chain.ledger.record_revocation(
        revocation_gen=50, cause="STOPPED", scopes=["b-scope", "a-scope", "b-scope"]
    )
    assert isinstance(entry.body, RevocationRecorded)
    assert entry.body.scopes == ("a-scope", "b-scope")


def test_a_revocation_is_recorded_while_spending_is_stopped() -> None:
    chain = _running()
    chain.ledger.stop_spending("TEST_STOP")
    record = _entrance(chain).record_revocation(RevocationCause.PERMISSION_REVOKED, (SCOPE,))
    gen = record.revocation_gen
    assert chain.state().revocation_gen == gen
    assert _kinds(chain)[-1] == "REVOCATION_RECORDED"
    entry = chain.ledger.record_revocation(revocation_gen=gen + 1, cause="STOPPED", scopes=("*",))
    assert entry.body.kind == "REVOCATION_RECORDED"
    assert chain.ledger.spending_stopped == "TEST_STOP"


def test_allocate_from_waits_for_the_restore_to_be_applied() -> None:
    chain = _running()
    chain.start_run("plan-1", "run-1")
    backup = chain.backup()
    again = Chain(entries=backup.entries, generations=backup.generations, restored=True)
    body = next(e.body for e in backup.entries if e.body.kind == "ALLOCATE")
    fresh = body.model_copy(update={"alloc_id": "alloc-new", "run_id": "run-new"})
    assert _reason(lambda: again.ledger.allocate_from(fresh)) == "RESTORE_NOT_APPLIED"
    assert "alloc-new" not in str(_kinds(again))
