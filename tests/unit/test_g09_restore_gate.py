"""G09 (pre-3a): the restore gate's decision.

docs/reviews/G09_REVOCATION_WITNESS_RESTORE.md 2.4. E 21.3 (R3, R6, R7, R11 and "when
freshness cannot be confirmed, no execution and no external send"), 21.4 (compare with
the witness; never go back in the direction that reuses a limit), 29.1 (allocations
without a release are held as used; runs in the witness but not in the journal are
runs of the lost period), E.Z24 and E.Z28. E 24's rows "used budget comes back" and
"old approvals and Permits come back" are counted here with the Fake witness.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest

from agent_core.ports.witness import (
    CostCheckpointBody,
    GenerationFloorBody,
    MonthTotal,
    PolicyVersionBody,
    SpendAllocationBody,
    SpendReleaseBody,
    WitnessBody,
    witness_hash,
)
from agent_core.runtime.restore_gate import (
    Generations,
    PolicyHead,
    RestoreDecision,
    RestoredState,
    WitnessHeadMark,
    decide_restore,
)
from agent_core.types.values import MAX_INT64
from agent_core_egress.gate import Receipt, SendGate
from pre3a_support.egress_fakes import FakeClock, FakePepInstances, FakeTransport
from pre3a_support.gate_requests import KEY, SEALED, registry
from pre3a_support.witness_fakes import FakeWitness, HmacWitnessSigner

DEC = "2026-12"
NOV = "2026-11"


def h(n: int) -> str:
    return "sha256:" + format(n, "064x")


def pv(seq: int, version: str | None = None, hash_: str | None = None) -> PolicyVersionBody:
    return PolicyVersionBody(
        kind="POLICY_VERSION",
        version_seq=seq,
        policy_version=version or f"p-{seq}",
        policy_hash=hash_ or h(1000 + seq),
    )


def cp(
    ledger_seq: int, months: dict[str, tuple[int, int]], hash_: str | None = None
) -> CostCheckpointBody:
    return CostCheckpointBody(
        kind="COST_CHECKPOINT",
        ledger_seq=ledger_seq,
        ledger_hash=hash_ or h(ledger_seq),
        months=tuple(MonthTotal(month=m, confirmed=c, held=h) for m, (c, h) in months.items()),
    )


def al(aid: str, run: str, amount: int, month: str = DEC) -> SpendAllocationBody:
    return SpendAllocationBody(
        kind="SPEND_ALLOCATION", allocation_id=aid, run_id=run, month=month, amount_max=amount
    )


def rl(aid: str, used: int) -> SpendReleaseBody:
    return SpendReleaseBody(kind="SPEND_RELEASE", allocation_id=aid, amount_used=used)


def fl(owner: int = 5, access: int = 6, rev: int = 9, worker: int = 2) -> GenerationFloorBody:
    return GenerationFloorBody(
        kind="GENERATION_FLOOR",
        owner_epoch=owner,
        access_epoch=access,
        revocation_gen=rev,
        worker_gen=worker,
    )


class Ledger:
    """The restored Spend Ledger as the gate reads it: its head and a hash per seq."""

    def __init__(self, head: int, fork_at: int | None = None) -> None:
        self.head_seq = head
        self.fork_at = fork_at
        self.asked: list[int] = []

    def hash_at(self, seq: int) -> str:
        self.asked.append(seq)
        if not 1 <= seq <= self.head_seq:
            raise IndexError(seq)
        return h(seq + 7) if seq == self.fork_at else h(seq)


BASE_BODIES: list[WitnessBody] = [
    pv(1),
    fl(),
    pv(2),
    al("a1", "r1", 100),
    rl("a1", 40),
    al("a2", "r2", 50),
    cp(20, {DEC: (60, 30), NOV: (500, 0)}),
    pv(3),
]


def _witness(*extra: WitnessBody, bodies: Sequence[WitnessBody] | None = None) -> FakeWitness:
    witness = FakeWitness()
    witness.add(*(BASE_BODIES if bodies is None else bodies), *extra)
    return witness


def _restored(witness: FakeWitness, **kw: Any) -> RestoredState:
    base: dict[str, Any] = {
        "witness_seq_at_backup": witness.head_seq,
        "witness_hash_at_backup": witness.head_hash if witness.head_seq else None,
        "policy_store": PolicyHead(version_seq=3, policy_version="p-3", policy_hash=h(1003)),
        "ledger": Ledger(25),
        "months": (
            MonthTotal(month=DEC, confirmed=70, held=30),
            MonthTotal(month=NOV, confirmed=500, held=0),
        ),
        "journal_run_ids": frozenset({"r1", "r2"}),
        "approval_ids": frozenset({"ap-1", "ap-2"}),
        "envelope_ids": frozenset({"env-1"}),
        "generations": Generations(owner_epoch=5, access_epoch=6, revocation_gen=9, worker_gen=2),
    }
    base.update(kw)
    return RestoredState(**base)


def _mark(witness: FakeWitness) -> WitnessHeadMark | None:
    """G10 (P131 #4): P1's own mark of the witness head, here the witness's own head
    (none while the witness is empty). ``tests/unit/test_g10_p131_restore.py`` has the
    scenes where the two differ."""
    if not witness.head_seq:
        return None
    return WitnessHeadMark(seq=witness.head_seq, record_hash=witness.head_hash)


def _decide(witness: FakeWitness, **kw: Any) -> RestoreDecision:
    return decide_restore(
        _restored(witness, **kw),
        witness=witness,
        verifier=witness.signer,
        seen_head=_mark(witness),
    )


def _blocked(decision: RestoreDecision, *reasons: str) -> None:
    assert decision.blocked == reasons
    assert not decision.open
    # nothing that would let the restored state run is handed out (2.4)
    assert decision.new_generations is None
    assert dict(decision.usage_floor) == {}
    assert decision.unreleased_allocations == ()
    assert decision.lost_runs == ()
    assert decision.ledger_rolled_back is False
    assert not decision.accepts_permit(5, 6)
    assert not decision.accepts_approval("new-approval")


# ------------------------------------------------------------------ a fresh restore


def test_a_restore_that_matches_the_witness_opens() -> None:
    witness = _witness()
    d = _decide(witness)
    assert d.blocked == ()
    assert d.open
    assert d.witness_head == witness.head_seq == 8
    assert d.ledger_rolled_back is False
    assert dict(d.usage_floor) == {DEC: 100, NOV: 500}
    assert d.unreleased_allocations == ("a2",)
    assert d.lost_runs == ()
    assert d.void_approvals == frozenset({"ap-1", "ap-2"})
    assert d.void_envelopes == frozenset({"env-1"})
    assert d.new_generations == Generations(
        owner_epoch=6, access_epoch=7, revocation_gen=10, worker_gen=3
    )


def test_the_gate_only_reads() -> None:
    witness = _witness()
    before = len(witness.calls)
    _decide(witness)
    assert witness.calls[before:] == [("read", 1)]
    assert witness.head_seq == 8


# ------------------------------------------------------------------ E 24: used budget comes back


def test_a_rolled_back_ledger_is_corrected_by_the_witness_every_time() -> None:
    witness = _witness()
    corrected = 0
    points = range(0, 20)
    for head in points:
        # an older ledger: fewer records and lower totals than the witness saw
        d = _decide(
            witness,
            ledger=Ledger(head),
            months=(MonthTotal(month=DEC, confirmed=head, held=0),),
        )
        assert d.open
        assert d.ledger_rolled_back is True
        if d.usage_floor[DEC] >= 90 and d.usage_floor[NOV] == 500:
            corrected += 1
    assert corrected == len(points)  # 100 %


def test_the_floor_is_the_largest_of_the_three_counts() -> None:
    witness = _witness(
        al("a3", "r3", 70, month="2027-01"), al("a4", "r4", 20, month="2027-01"), rl("a4", 15)
    )
    d = _decide(witness, journal_run_ids=frozenset({"r1", "r2", "r3", "r4"}))
    assert d.usage_floor["2027-01"] == 85  # 70 unreleased (as used) + 15 used
    assert d.unreleased_allocations == ("a2", "a3")
    d = _decide(
        witness,
        months=(MonthTotal(month="2027-01", confirmed=90, held=5),),
        journal_run_ids=frozenset({"r1", "r2", "r3", "r4"}),
    )
    assert d.usage_floor["2027-01"] == 95  # the restored count when it is larger
    assert d.usage_floor[DEC] == 90  # the witness's checkpoint (60 + 30) and allocations (40 + 50)


def test_the_latest_checkpoint_is_used() -> None:
    # G10 (P131 #5): November is kept in the later checkpoint (G09 left it out; a
    # month whose confirmed amount vanishes now counts as one that went down).
    witness = _witness(cp(30, {DEC: (200, 10), NOV: (500, 0)}))
    d = _decide(witness, ledger=Ledger(29))
    assert d.ledger_rolled_back is True
    assert d.usage_floor[DEC] == 210
    _blocked(_decide(_witness(cp(30, {DEC: (200, 10)}))), "WITNESS_INVALID")
    d = _decide(witness, ledger=Ledger(30))
    assert d.ledger_rolled_back is False


def test_runs_of_the_lost_period() -> None:
    witness = _witness(al("a3", "r3", 5))
    d = _decide(witness, journal_run_ids=frozenset({"r1"}))
    assert d.open
    assert d.lost_runs == ("r2", "r3")


# ------------------------------------------------------------------ E 24: old approvals and Permits


def test_old_approvals_permits_and_receipts_are_not_usable() -> None:
    # the lost period raised the generations past the backup's; the witness saw it
    witness = _witness(fl(owner=8, access=9, rev=14, worker=4))
    d = _decide(witness)
    assert d.open
    new = d.new_generations
    assert new == Generations(owner_epoch=9, access_epoch=10, revocation_gen=15, worker_gen=5)
    used = 0
    for approval in ("ap-1", "ap-2"):
        used += d.accepts_approval(approval)
    for owner in range(0, 9):
        for access in range(0, 10):
            used += d.accepts_permit(owner, access)
    used += d.accepts_permit(9, 9) + d.accepts_permit(8, 10)
    # old Receipts at a new PEP instance under the new generation
    assert new is not None
    transport = FakeTransport()
    gate = SendGate(
        pep_instance_id="pep-after-restore",
        revocation_gen=new.revocation_gen,
        clock=FakeClock(),
        transport=transport,
        margin=0.5,
        instances=FakePepInstances(),
        registry=registry(),
        key=KEY,
    )
    gate.grant_lease(3.0)
    n = 0
    for pep in ("pep-before", "pep-after-restore"):
        for gen in (9, 14):
            n += 1
            gate.accept_receipt(
                Receipt(
                    request_hash=SEALED.request_hash,  # G12: the Receipt names its request
                    destination_id=SEALED.request.destination_id,
                    receipt_id=f"r{n}",
                    permit_id=f"p{n}",
                    attempt_id=f"a{n}",
                    pep_instance_id=pep,
                    revocation_gen=gen,
                    expires_mono=1100.0,
                    approval_expires_mono=1200.0,
                )
            )
            used += gate.send(f"r{n}", SEALED).written
    assert used == 0
    assert transport.events == []
    assert d.accepts_permit(9, 10)
    assert d.accepts_approval("ap-new")


def test_a_restored_generation_larger_than_the_floor_stops() -> None:
    """G10 (P131 #4) changed this expectation: G09 took the larger value + 1 (51, 7,
    10, 71). The floor is witnessed before a generation is raised, so a restored
    generation above it shows a witness that went back."""
    witness = _witness()
    d = _decide(
        witness,
        generations=Generations(owner_epoch=50, access_epoch=1, revocation_gen=9, worker_gen=70),
    )
    _blocked(d, "WITNESS_ROLLED_BACK")
    d = _decide(
        witness,
        generations=Generations(owner_epoch=5, access_epoch=1, revocation_gen=9, worker_gen=0),
    )
    assert d.new_generations == Generations(
        owner_epoch=6, access_epoch=7, revocation_gen=10, worker_gen=3
    )


# ------------------------------------------------------------------ the witness


def test_an_unreachable_witness_stops_everything() -> None:
    witness = _witness()
    witness.reachable = False
    d = _decide(witness)
    _blocked(d, "WITNESS_UNREACHABLE")
    assert d.witness_head == 0
    assert d.void_approvals == frozenset({"ap-1", "ap-2"})  # R7 holds whatever happens


def test_other_port_errors_are_not_swallowed() -> None:
    witness = _witness()

    def broken(from_seq: int) -> Any:
        raise RuntimeError("disk")

    witness.read = broken  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="disk"):
        _decide(witness)


def _resealed_head(witness: FakeWitness, **kw: Any) -> FakeWitness:
    """Replace the head with a record that differs in one way only."""
    head = witness.head_seq
    prev = witness_hash(witness.records[head - 2])
    args: dict[str, Any] = {"seq": head, "prev_hash": prev}
    args.update(kw)
    witness.replace(head, witness.seal(pv(4), **args))
    return witness


@pytest.mark.parametrize(
    "change",
    [
        {"seq": 9},
        {"prev_hash": "sha256:" + "e" * 64},
        {"signer": HmacWitnessSigner(key=b"x" * 32)},
        {"signer": HmacWitnessSigner(key_id="p1-witness-2")},
    ],
)
def test_a_broken_chain_stops(change: dict[str, Any]) -> None:
    witness = _witness()
    ref = (7, witness_hash(witness.records[6]))
    _resealed_head(witness, **change)
    d = _decide(
        witness,
        witness_seq_at_backup=ref[0],
        witness_hash_at_backup=ref[1],
        policy_store=PolicyHead(version_seq=4, policy_version="p-4", policy_hash=h(1004)),
    )
    _blocked(d, "WITNESS_INVALID")


def test_a_well_resealed_head_is_fine() -> None:
    witness = _witness()
    ref = (7, witness_hash(witness.records[6]))
    _resealed_head(witness)
    d = _decide(
        witness,
        witness_seq_at_backup=ref[0],
        witness_hash_at_backup=ref[1],
        policy_store=PolicyHead(version_seq=4, policy_version="p-4", policy_hash=h(1004)),
    )
    assert d.open


@pytest.mark.parametrize(
    "extra",
    [
        [rl("zz", 1)],  # a release of nothing
        [rl("a9", 1), al("a9", "r1", 5)],  # a release before its allocation
        [rl("a1", 40)],  # a second release
        [al("a1", "r1", 5)],  # an allocation id used twice
        [pv(3)],  # the policy version does not grow
        [pv(2)],
        [cp(19, {DEC: (90, 0)})],  # the ledger seq goes back
        [fl(owner=4)],  # a generation goes back
        [fl(access=5)],
        [fl(rev=8)],
        [fl(worker=1)],
    ],
)
def test_records_that_do_not_hold_together_stop(extra: list[WitnessBody]) -> None:
    witness = _witness(*extra)
    _blocked(_decide(witness), "WITNESS_INVALID")


def test_equal_and_growing_values_hold_together() -> None:
    # G10 (P131 #5): November is kept in the second checkpoint (G09 left it out; a
    # month whose confirmed amount vanishes now counts as one that went down).
    witness = _witness(cp(20, {DEC: (60, 30), NOV: (500, 0)}), fl(), fl(owner=6), pv(4))
    d = _decide(
        witness, policy_store=PolicyHead(version_seq=4, policy_version="p-4", policy_hash=h(1004))
    )
    assert d.open


def test_a_rolled_back_or_forked_witness_stops() -> None:
    witness = _witness()
    restored = _restored(witness)
    mark = _mark(witness)
    witness.truncate(7)
    d = decide_restore(restored, witness=witness, verifier=witness.signer, seen_head=mark)
    _blocked(d, "WITNESS_ROLLED_BACK", "POLICY_NOT_WITNESSED")
    witness = _witness()
    d = _decide(witness, witness_hash_at_backup=witness_hash(witness.records[6]))
    _blocked(d, "WITNESS_FORKED")
    d = _decide(
        witness, witness_seq_at_backup=3, witness_hash_at_backup=witness_hash(witness.records[2])
    )
    assert d.open  # the witness went on after the backup


def test_an_empty_witness_with_an_empty_backup() -> None:
    witness = FakeWitness()
    d = _decide(witness, ledger=Ledger(0), months=())
    # G10 (P131 #4): an empty witness has no head for P1 to have marked.
    _blocked(d, "WITNESS_HEAD_UNCONFIRMED", "POLICY_NOT_WITNESSED", "NO_GENERATION_FLOOR")
    with pytest.raises(ValueError, match=r"^BAD_BACKUP_WITNESS_REF$"):
        _restored(witness, witness_seq_at_backup=0, witness_hash_at_backup=h(1))
    with pytest.raises(ValueError, match=r"^BAD_BACKUP_WITNESS_REF$"):
        _restored(witness, witness_seq_at_backup=2, witness_hash_at_backup=None)


# ------------------------------------------------------------------ R3 policy


@pytest.mark.parametrize(
    ("store", "reason"),
    [
        (
            PolicyHead(version_seq=2, policy_version="p-2", policy_hash=h(1002)),
            "POLICY_ROLLED_BACK",
        ),
        (PolicyHead(version_seq=3, policy_version="p-3", policy_hash=h(9)), "POLICY_FORKED"),
        (PolicyHead(version_seq=3, policy_version="p-x", policy_hash=h(1003)), "POLICY_FORKED"),
        (
            PolicyHead(version_seq=4, policy_version="p-4", policy_hash=h(1004)),
            "POLICY_NOT_WITNESSED",
        ),
    ],
)
def test_the_policy_store_against_the_witness(store: PolicyHead, reason: str) -> None:
    _blocked(_decide(_witness(), policy_store=store), reason)


def test_no_policy_record_stops() -> None:
    witness = _witness(bodies=[b for b in BASE_BODIES if b.kind != "POLICY_VERSION"])
    _blocked(_decide(witness), "POLICY_NOT_WITNESSED")


# ------------------------------------------------------------------ R6 ledger


def test_a_forked_ledger_stops_and_the_boundary_is_exact() -> None:
    witness = _witness()
    _blocked(_decide(witness, ledger=Ledger(25, fork_at=20)), "LEDGER_FORKED")
    ledger = Ledger(20)
    d = _decide(witness, ledger=ledger)
    assert d.open
    assert d.ledger_rolled_back is False
    assert ledger.asked == [20]
    d = _decide(witness, ledger=Ledger(25, fork_at=21))
    assert d.open


def test_no_checkpoint_stops_unless_the_ledger_is_empty() -> None:
    bodies = [b for b in BASE_BODIES if b.kind != "COST_CHECKPOINT"]
    _blocked(_decide(_witness(bodies=bodies)), "NO_COST_CHECKPOINT")
    d = _decide(_witness(bodies=bodies), ledger=Ledger(0), months=())
    assert d.open
    assert dict(d.usage_floor) == {DEC: 90}


# ------------------------------------------------------------------ R11 generations


def test_no_generation_floor_stops() -> None:
    bodies = [b for b in BASE_BODIES if b.kind != "GENERATION_FLOOR"]
    _blocked(_decide(_witness(bodies=bodies)), "NO_GENERATION_FLOOR")


def test_the_generation_ceiling() -> None:
    # G10 (P131 #4): the ceiling is reached through the witnessed floor (G09 put it in
    # the restored generations, which may no longer be above the floor).
    gens = Generations(owner_epoch=5, access_epoch=6, revocation_gen=MAX_INT64, worker_gen=2)
    _blocked(_decide(_witness(fl(rev=MAX_INT64)), generations=gens), "GENERATION_EXHAUSTED")
    _blocked(_decide(_witness(fl(rev=MAX_INT64))), "GENERATION_EXHAUSTED")
    _blocked(_decide(_witness(), generations=gens), "WITNESS_ROLLED_BACK")
    gens = Generations(owner_epoch=5, access_epoch=6, revocation_gen=MAX_INT64 - 1, worker_gen=2)
    assert _decide(
        _witness(fl(rev=MAX_INT64 - 1)), generations=gens
    ).new_generations == Generations(
        owner_epoch=6, access_epoch=7, revocation_gen=MAX_INT64, worker_gen=3
    )


def test_every_reason_is_listed() -> None:
    # G10 (P131 #4): the ceiling comes from the witnessed floor (see the test above).
    witness = _witness(fl(owner=MAX_INT64))
    d = _decide(
        witness,
        witness_hash_at_backup=h(5),
        policy_store=PolicyHead(version_seq=1, policy_version="p-1", policy_hash=h(1001)),
        ledger=Ledger(25, fork_at=20),
    )
    _blocked(d, "WITNESS_FORKED", "POLICY_ROLLED_BACK", "LEDGER_FORKED", "GENERATION_EXHAUSTED")
