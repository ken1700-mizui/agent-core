"""G10 C-4, C-5 (pre-3a): P131 #4 and #5, the restore gate.

docs/reviews/G10_P131_FIXES.md.

#4 A witness that lost its tail down to the backup's position or above was not seen:
   the used budget came back and Permits of the lost period were taken. The gate now
   also takes P1's own mark of the witness head (``WitnessHeadMark``: kept outside
   the backup, only ever raised) and stops when the witness is behind it or apart
   from it, whatever the backup's manifest says (position 0 too). Without a mark, or
   with one older than what the backup saw, the newest head cannot be confirmed and
   the gate stops. A restored generation above the witnessed floor also shows a
   witness that went back (the floor is written before a generation is raised).
#5 The restored ledger is compared at every witnessed checkpoint it reaches, not only
   the last. A month's confirmed amount that goes down from one checkpoint to a later
   one (or a month that vanishes), and two checkpoints of one ledger seq with
   different hashes, do not hold together.

Synthetic data only.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from pydantic import ValidationError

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
from agent_core.runtime import restore_gate as rg
from agent_core.runtime.restore_gate import (
    Generations,
    PolicyHead,
    RestoreDecision,
    RestoredState,
    decide_restore,
)
from pre3a_support.witness_fakes import FakeWitness

DEC = "2026-12"
NOV = "2026-11"
SAME = object()  # the mark is the witness's own head


def h(n: int) -> str:
    return "sha256:" + format(n, "064x")


def pv(seq: int) -> PolicyVersionBody:
    return PolicyVersionBody(
        kind="POLICY_VERSION",
        version_seq=seq,
        policy_version=f"p-{seq}",
        policy_hash=h(1000 + seq),
    )


def cp(
    ledger_seq: int, months: dict[str, tuple[int, int]], hash_: str | None = None
) -> CostCheckpointBody:
    return CostCheckpointBody(
        kind="COST_CHECKPOINT",
        ledger_seq=ledger_seq,
        ledger_hash=hash_ or h(ledger_seq),
        months=tuple(MonthTotal(month=m, confirmed=c, held=x) for m, (c, x) in months.items()),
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
    """The restored Spend Ledger as the gate reads it; ``forks`` are the seqs whose
    hash is not the witnessed one."""

    def __init__(self, head: int, forks: frozenset[int] = frozenset()) -> None:
        self.head_seq = head
        self.forks = forks
        self.asked: list[int] = []

    def hash_at(self, seq: int) -> str:
        self.asked.append(seq)
        if not 1 <= seq <= self.head_seq:
            raise IndexError(seq)
        return h(seq + 7) if seq in self.forks else h(seq)


def _witness(bodies: Sequence[WitnessBody], keep: int | None = None) -> FakeWitness:
    witness = FakeWitness()
    witness.add(*bodies)
    if keep is not None:
        witness.truncate(keep)
    return witness


def _mark(witness: FakeWitness, seq: int | None = None) -> Any:
    seq = witness.head_seq if seq is None else seq
    return rg.WitnessHeadMark(seq=seq, record_hash=witness_hash(witness.records[seq - 1]))


def _restored(at_backup: int, ref: str | None, **kw: Any) -> RestoredState:
    base: dict[str, Any] = {
        "witness_seq_at_backup": at_backup,
        "witness_hash_at_backup": ref,
        "policy_store": PolicyHead(version_seq=1, policy_version="p-1", policy_hash=h(1001)),
        "ledger": Ledger(4),
        "months": (MonthTotal(month=DEC, confirmed=100, held=0),),
        "journal_run_ids": frozenset({"r1"}),
        "approval_ids": frozenset({"ap1"}),
        "envelope_ids": frozenset({"e1"}),
        "generations": Generations(owner_epoch=1, access_epoch=1, revocation_gen=1, worker_gen=1),
    }
    base.update(kw)
    return RestoredState(**base)


def _decide(
    witness: FakeWitness, *, at_backup: int | None = None, seen: Any = SAME, **kw: Any
) -> RestoreDecision:
    """The backup saw the witness up to ``at_backup`` (its head when not given)."""
    at = witness.head_seq if at_backup is None else at_backup
    ref = witness_hash(witness.records[at - 1]) if at else None
    mark = _mark(witness) if seen is SAME else seen
    return decide_restore(
        _restored(at, ref, **kw),
        witness=witness,
        verifier=witness.signer,
        seen_head=mark,
    )


def _blocked(decision: RestoreDecision, *reasons: str) -> None:
    assert decision.blocked == reasons
    assert not decision.open
    assert decision.new_generations is None
    assert dict(decision.usage_floor) == {}  # no floor of the used budget is handed out
    assert decision.unreleased_allocations == ()
    assert decision.lost_runs == ()
    assert decision.ledger_corrections == ()
    assert not decision.accepts_permit(6, 7)  # a Permit of the lost period
    assert not decision.accepts_approval("ap-new")
    assert decision.void_approvals == frozenset({"ap1"})


# P131's history (B2b): seq 1..5 seen by the backup; 6..10 written in the lost period
# (three allocations' worth, a checkpoint, the floor of the generations used there).
HISTORY: list[WitnessBody] = [
    pv(1),
    fl(),
    cp(4, {DEC: (100, 0)}),
    al("a1", "r1", 50),
    rl("a1", 50),
    al("a2", "r2", 300),
    al("a3", "r3", 200),
    cp(9, {DEC: (150, 500)}),
    fl(6, 7, 12, 3),
    cp(9, {DEC: (150, 500)}),
]
TRUE_DEC = 650


def _cut(keep: int) -> tuple[FakeWitness, Any]:
    """The witness cut to ``keep`` records, and P1's mark of its true head (10)."""
    return _witness(HISTORY, keep), _mark(_witness(HISTORY))


# ================================================================== #4 the witness went back


def test_the_whole_witness_opens_with_the_true_floor() -> None:
    witness, mark = _cut(10)
    d = _decide(witness, at_backup=5, seen=mark)
    assert d.open
    assert dict(d.usage_floor) == {DEC: TRUE_DEC}
    assert d.new_generations == Generations(
        owner_epoch=7, access_epoch=8, revocation_gen=13, worker_gen=4
    )
    assert not d.accepts_permit(6, 7)
    assert d.witness_head == 10


@pytest.mark.parametrize("keep", [9, 8, 7, 6, 5])
def test_p131_b2b_a_witness_cut_at_or_above_the_backups_position_stops(keep: int) -> None:
    """P131 #4: these opened; at 8 the lost Permit was taken, at 6 and 5 the December
    floor fell to 350 and 100."""
    witness, mark = _cut(keep)
    d = _decide(witness, at_backup=5, seen=mark)
    _blocked(d, "WITNESS_ROLLED_BACK")
    assert d.witness_head == keep


def test_a_witness_cut_below_the_backups_position_stops_as_before() -> None:
    witness, mark = _cut(4)
    full = _witness(HISTORY)
    restored = _restored(5, witness_hash(full.records[4]))
    d = decide_restore(restored, witness=witness, verifier=witness.signer, seen_head=mark)
    _blocked(d, "WITNESS_ROLLED_BACK")  # named once, though both positions say so


@pytest.mark.parametrize("keep", [9, 7, 5, 3])
def test_p131_b3_a_manifest_without_a_position_is_compared_too(keep: int) -> None:
    """P131 #4 (B3): with ``witness_seq_at_backup`` 0 nothing was compared."""
    witness, mark = _cut(keep)
    _blocked(_decide(witness, at_backup=0, seen=mark), "WITNESS_ROLLED_BACK")
    whole, mark = _cut(10)
    assert _decide(whole, at_backup=0, seen=mark).open


def _rewritten(keep: int, *more: WitnessBody) -> FakeWitness:
    """The witness lost its tail after ``keep`` and other records were written there."""
    witness = _witness(HISTORY, keep)
    witness.add(*more)
    return witness


def test_p131_b9_a_tail_rewritten_where_the_backup_did_not_look_is_a_fork() -> None:
    mark = _mark(_witness(HISTORY))
    other: list[WitnessBody] = [
        al("b1", "r9", 1),
        al("b2", "r9", 1),
        al("b3", "r9", 1),
        fl(6, 7, 12, 3),
    ]
    same_length = _rewritten(6, *other)
    assert same_length.head_seq == 10
    for at_backup in (5, 0):
        _blocked(_decide(same_length, at_backup=at_backup, seen=mark), "WITNESS_FORKED")
    longer = _rewritten(6, *other, al("b4", "r9", 1), al("b5", "r9", 1))
    _blocked(_decide(longer, at_backup=5, seen=mark), "WITNESS_FORKED")
    shorter = _rewritten(6, al("b1", "r9", 1))
    _blocked(_decide(shorter, at_backup=5, seen=mark), "WITNESS_ROLLED_BACK")


def test_a_fork_at_the_backups_position_and_a_cut_below_the_mark_are_both_named() -> None:
    mark = _mark(_witness(HISTORY))
    witness = _rewritten(3, al("b1", "r9", 1), al("b2", "r9", 1), fl(6, 7, 12, 3))
    full = _witness(HISTORY)
    restored = _restored(5, witness_hash(full.records[4]))
    d = decide_restore(restored, witness=witness, verifier=witness.signer, seen_head=mark)
    _blocked(d, "WITNESS_ROLLED_BACK", "WITNESS_FORKED")


def test_the_mark_at_the_witness_head_and_the_witness_beyond_the_mark_open() -> None:
    witness = _witness(HISTORY)
    assert _decide(witness, at_backup=5).open
    for seq in (5, 7, 9):  # the witness went on after the mark was written
        assert _decide(witness, at_backup=5, seen=_mark(witness, seq)).open
    assert _decide(witness, at_backup=0, seen=_mark(witness, 1)).open


def test_without_a_mark_the_head_cannot_be_confirmed() -> None:
    witness = _witness(HISTORY)
    _blocked(_decide(witness, at_backup=5, seen=None), "WITNESS_HEAD_UNCONFIRMED")
    _blocked(_decide(witness, at_backup=0, seen=None), "WITNESS_HEAD_UNCONFIRMED")
    cut = _witness(HISTORY, 4)
    full = _witness(HISTORY)
    restored = _restored(5, witness_hash(full.records[4]))
    d = decide_restore(restored, witness=cut, verifier=cut.signer, seen_head=None)
    _blocked(d, "WITNESS_ROLLED_BACK", "WITNESS_HEAD_UNCONFIRMED")


@pytest.mark.parametrize("seq", [1, 3, 4])
def test_a_mark_older_than_what_the_backup_saw_confirms_nothing(seq: int) -> None:
    """The mark only goes up: one behind the backup's own position is not the newest
    head P1 knew. (An equal one is: the backup was the last thing P1 did.)"""
    witness = _witness(HISTORY)
    d = _decide(witness, at_backup=5, seen=_mark(witness, seq))
    _blocked(d, "WITNESS_HEAD_UNCONFIRMED")
    assert _decide(witness, at_backup=5, seen=_mark(witness, 5)).open


def test_a_stale_mark_is_still_compared() -> None:
    """A mark behind the backup's position confirms nothing, but a witness apart from
    it is still a fork."""
    witness = _witness(HISTORY)
    stale = rg.WitnessHeadMark(seq=3, record_hash=h(99))
    d = _decide(witness, at_backup=5, seen=stale)
    _blocked(d, "WITNESS_FORKED", "WITNESS_HEAD_UNCONFIRMED")


def test_the_mark_is_asked_of_every_caller() -> None:
    witness = _witness(HISTORY)
    restored = _restored(5, witness_hash(witness.records[4]))
    with pytest.raises(TypeError):
        decide_restore(restored, witness=witness, verifier=witness.signer)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "bad",
    [
        {"seq": 0, "record_hash": h(1)},
        {"seq": -1, "record_hash": h(1)},
        {"seq": 1, "record_hash": None},
        {"seq": 1, "record_hash": "sha256:00"},
        {"seq": True, "record_hash": h(1)},
        {"seq": 1, "record_hash": h(1), "extra": 1},
        {"seq": 1 << 63, "record_hash": h(1)},
    ],
)
def test_a_mark_names_a_record(bad: dict[str, Any]) -> None:
    """There is no mark of an empty witness: P1 has none until it wrote a record."""
    with pytest.raises(ValidationError):
        rg.WitnessHeadMark(**bad)
    mark = rg.WitnessHeadMark(seq=1, record_hash=h(1))
    with pytest.raises(ValidationError):
        mark.seq = 2  # type: ignore[misc]


def test_an_unreachable_witness_still_stops_first() -> None:
    witness = _witness(HISTORY)
    mark = _mark(witness)
    witness.reachable = False
    d = _decide_unreachable(witness, mark)
    assert d.blocked == ("WITNESS_UNREACHABLE",)
    assert not d.accepts_permit(7, 8)


def _decide_unreachable(witness: FakeWitness, mark: Any) -> RestoreDecision:
    return decide_restore(
        _restored(5, h(5)), witness=witness, verifier=witness.signer, seen_head=mark
    )


# ---------------------------------------------------------------- #4 generations above the floor

NAMES = ("owner_epoch", "access_epoch", "revocation_gen", "worker_gen")


@pytest.mark.parametrize("name", NAMES)
def test_a_restored_generation_above_the_witnessed_floor_shows_a_witness_behind(
    name: str,
) -> None:
    """The floor is written before P1 raises a generation, so the restored state is
    never above it. Here the mark went back with the witness (it shows nothing)."""
    witness = _witness(HISTORY, 8)  # the floor (6, 7, 12, 3) of seq 9 is lost
    floor = {"owner_epoch": 5, "access_epoch": 6, "revocation_gen": 9, "worker_gen": 2}
    at_floor = Generations(**floor)
    assert _decide(witness, at_backup=5, generations=at_floor).open
    above = Generations(**{**floor, name: floor[name] + 1})
    _blocked(_decide(witness, at_backup=5, generations=above), "WITNESS_ROLLED_BACK")


def test_a_new_generation_is_one_above_the_witnessed_floor() -> None:
    witness = _witness(HISTORY)
    low = Generations(owner_epoch=0, access_epoch=0, revocation_gen=0, worker_gen=0)
    at_floor = Generations(owner_epoch=6, access_epoch=7, revocation_gen=12, worker_gen=3)
    for restored in (low, at_floor):
        d = _decide(witness, at_backup=5, generations=restored)
        assert d.new_generations == Generations(
            owner_epoch=7, access_epoch=8, revocation_gen=13, worker_gen=4
        )


def test_the_generation_reason_is_named_once_with_a_cut_witness() -> None:
    witness, mark = _cut(8)
    above = Generations(owner_epoch=6, access_epoch=7, revocation_gen=12, worker_gen=3)
    d = _decide(witness, at_backup=5, seen=mark, generations=above)
    _blocked(d, "WITNESS_ROLLED_BACK")


# ================================================================== #5 a fork at a checkpoint

TWO: list[WitnessBody] = [pv(1), fl(), cp(5, {DEC: (100, 0)}), cp(10, {DEC: (200, 0)})]
THREE: list[WitnessBody] = [*TWO, cp(15, {DEC: (300, 0)})]
MONTHS = (MonthTotal(month=DEC, confirmed=50, held=0),)


@pytest.mark.parametrize(
    ("head", "forks"),
    [(7, {5}), (5, {5}), (9, {5}), (10, {5}), (12, {5}), (12, {10}), (12, {5, 10}), (10, {10})],
)
def test_p131_b4_a_ledger_apart_at_any_checkpoint_it_reaches_stops(
    head: int, forks: set[int]
) -> None:
    """P131 #5 (B4): only the last checkpoint's seq was compared, so (7, {5}) and
    (10, {5}) opened."""
    d = _decide(_witness(TWO), ledger=Ledger(head, frozenset(forks)), months=MONTHS)
    _blocked(d, "LEDGER_FORKED")
    assert d.ledger_rolled_back is False


@pytest.mark.parametrize(
    ("head", "forks", "asked", "rolled_back"),
    [
        (7, set(), [5], True),
        (7, {6}, [5], True),  # not a checkpoint's seq: the witness says nothing of it
        (4, {3}, [], True),  # below every checkpoint: nothing to compare
        (10, set(), [5, 10], False),
        (12, {11}, [5, 10], False),
        (9, {9}, [5], True),
    ],
)
def test_a_ledger_that_agrees_at_the_checkpoints_it_reaches_opens(
    head: int, forks: set[int], asked: list[int], rolled_back: bool
) -> None:
    ledger = Ledger(head, frozenset(forks))
    d = _decide(_witness(TWO), ledger=ledger, months=MONTHS)
    assert d.open
    assert d.ledger_rolled_back is rolled_back
    assert sorted(ledger.asked) == asked  # never a seq the ledger does not have
    assert dict(d.usage_floor) == {DEC: 200}


@pytest.mark.parametrize("fork", [5, 10, 15])
def test_every_checkpoint_is_compared(fork: int) -> None:
    d = _decide(_witness(THREE), ledger=Ledger(20, frozenset({fork})), months=MONTHS)
    _blocked(d, "LEDGER_FORKED")
    short = _decide(_witness(THREE), ledger=Ledger(12, frozenset({15})), months=MONTHS)
    assert short.open  # seq 15 is not in the restored ledger


def test_a_checkpoint_written_twice_is_compared_once() -> None:
    bodies: list[WitnessBody] = [*TWO, cp(10, {DEC: (200, 0)})]
    ledger = Ledger(12)
    assert _decide(_witness(bodies), ledger=ledger, months=MONTHS).open
    assert ledger.asked == [5, 10]


# ================================================================== #5 a checkpoint that goes down


def _checkpoints(*bodies: WitnessBody, restored: tuple[int, int] = (0, 0)) -> RestoreDecision:
    months = (MonthTotal(month=DEC, confirmed=restored[0], held=restored[1]),)
    history: list[WitnessBody] = [pv(1), fl(), *bodies]
    return _decide(_witness(history), ledger=Ledger(6), months=months)


def test_p131_b5_a_confirmed_amount_that_goes_down_does_not_hold_together() -> None:
    """P131 #5 (B5): 900 then 100 was taken, and the floor was 100."""
    d = _checkpoints(cp(5, {DEC: (900, 0)}), cp(6, {DEC: (100, 0)}), restored=(100, 0))
    _blocked(d, "WITNESS_INVALID")


@pytest.mark.parametrize(
    "later",
    [
        {DEC: (899, 0), NOV: (500, 0)},  # one below
        {DEC: (899, 500), NOV: (500, 0)},  # the hold does not make up for it
        {DEC: (900, 0), NOV: (499, 0)},  # each month by itself
        {DEC: (950, 0)},  # a month with a confirmed amount vanished
        {NOV: (500, 0)},
        {},
    ],
)
def test_each_months_confirmed_amount_never_goes_down(later: dict[str, tuple[int, int]]) -> None:
    first = cp(5, {DEC: (900, 0), NOV: (500, 0)})
    _blocked(_checkpoints(first, cp(6, later)), "WITNESS_INVALID")
    apart = _checkpoints(first, al("a1", "r1", 5), fl(), cp(6, later))
    _blocked(apart, "WITNESS_INVALID")  # not only from one record to the next


def test_a_month_that_appears_and_then_vanishes_went_down() -> None:
    d = _checkpoints(
        cp(4, {DEC: (900, 0)}), cp(5, {DEC: (900, 0), NOV: (1, 0)}), cp(6, {DEC: (950, 0)})
    )
    _blocked(d, "WITNESS_INVALID")  # November appeared with 1, then vanished


@pytest.mark.parametrize(
    "later",
    [
        {DEC: (900, 0), NOV: (500, 0)},  # equal
        {DEC: (901, 0), NOV: (500, 0)},
        {DEC: (980, 0), NOV: (500, 0)},  # a hold of 400 settled at 80: the sum went down
        {DEC: (900, 0), NOV: (500, 0), "2027-01": (1, 0)},  # a new month
    ],
)
def test_a_hold_may_go_down_and_amounts_may_grow(later: dict[str, tuple[int, int]]) -> None:
    first = cp(5, {DEC: (900, 400), NOV: (500, 0), "2026-10": (0, 30)})
    d = _checkpoints(first, cp(6, later))
    assert d.open
    assert d.usage_floor[DEC] == sum(later[DEC])  # the latest checkpoint is the one used
    assert "2026-10" not in d.usage_floor  # a month with nothing confirmed may go


def test_two_checkpoints_of_one_ledger_seq_with_different_hashes_do_not_hold_together() -> None:
    """P131 6.3 (INFO): the witness itself says two things of one ledger seq."""
    d = _checkpoints(cp(5, {DEC: (0, 0)}, h(77)), cp(5, {DEC: (0, 0)}, h(78)))
    _blocked(d, "WITNESS_INVALID")
    assert _checkpoints(cp(5, {DEC: (0, 0)}), cp(5, {DEC: (0, 0)})).open
    later = _checkpoints(cp(5, {DEC: (0, 0)}, h(77)), cp(6, {DEC: (0, 0)}), cp(6, {DEC: (0, 0)}))
    assert later.blocked == ("LEDGER_FORKED",)  # the chain holds; the ledger is apart at 5
