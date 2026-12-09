"""The restore gate's decision (pre-3a G09; E 21.3, 21.4, 29.1, E.Z24, E.Z28).

``decide_restore`` compares what was restored from a backup with the freshness witness
and decides whether the restored state may go on, and with which corrections. It only
reads: recording the restore in the witness and applying the corrections are wiring
(at integration). Even when the decision is open, the stop state stays ``STOPPED``
until the owner resumes (R5).

Stop (``blocked``; no execution, no spending, no external send, E 21.3 and 21.4) when:

- the witness cannot be reached (``WITNESS_UNREACHABLE``), or its records do not hold
  together (``WITNESS_INVALID``: seq from 1 without gaps, the chain of hashes, P1's
  signatures, each release after its one allocation and only once, allocation ids once,
  policy versions growing, checkpoint ledger seqs and generation floors not going back);
- the witness is behind or apart from what the backup saw (``WITNESS_ROLLED_BACK``,
  ``WITNESS_FORKED``);
- R3: the current Policy Store is behind the witness, apart from it, or ahead of it
  (a change the witness never saw), or the witness has no policy version
  (``POLICY_ROLLED_BACK``, ``POLICY_FORKED``, ``POLICY_NOT_WITNESSED``);
- R6: the restored Spend Ledger has the witnessed checkpoint's seq with another hash
  (``LEDGER_FORKED``), or has records while the witness has no checkpoint
  (``NO_COST_CHECKPOINT``);
- R11: the witness has no generation floor (``NO_GENERATION_FLOOR``), or a new
  generation would pass the int64 ceiling (``GENERATION_EXHAUSTED``).

Otherwise it is open, with:

- R6: a ledger behind the witnessed checkpoint is rolled back, not stopped: each month
  counts at least the largest of the restored total, the witnessed total and the sum
  of the witnessed allocations (an allocation without a release counts in full, 29.1).
  Every hold from before the restore is to be held as UNKNOWN by the caller.
  A count is only ever raised, never lowered (G06g-add2): each month raised above the
  restored count is a ``LedgerCorrection`` (restored, corrected, which witnessed count
  gave it), kept as a record (``correction_record``) and reported (``report``).
  Allocations whose run is not in the restored journal are runs of the lost period.
- R7: every restored SpendApproval and envelope is void (also when blocked).
- R11: each generation becomes ``max(restored, witnessed floor) + 1``: the restored
  value + 1 could equal one already used in the lost period.

When blocked, none of the corrections is handed out.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Annotated, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from agent_core.ports.witness import (
    GENESIS_HASH,
    CostCheckpointBody,
    GenerationFloorBody,
    MonthTotal,
    PolicyVersionBody,
    SpendAllocationBody,
    SpendReleaseBody,
    WitnessPort,
    WitnessRecord,
    WitnessUnreachableError,
    WitnessVerifier,
    witness_hash,
    witness_message,
)
from agent_core.types.values import MAX_INT64, Epoch, PolicyVersion

_Hash = Annotated[str, StringConstraints(strict=True, pattern=r"^sha256:[0-9a-f]{64}$")]
_GENERATIONS = ("owner_epoch", "access_epoch", "revocation_gen", "worker_gen")


class _Model(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)


class PolicyHead(_Model):
    """The current Policy Store's head (R3: not the policy inside the backup)."""

    version_seq: Annotated[int, Field(strict=True, ge=1, le=MAX_INT64)]
    policy_version: PolicyVersion
    policy_hash: _Hash


class Generations(_Model):
    owner_epoch: Epoch
    access_epoch: Epoch
    revocation_gen: Epoch
    worker_gen: Epoch


class RestoredLedger(Protocol):
    """The restored Spend Ledger as the gate reads it."""

    @property
    def head_seq(self) -> int: ...

    def hash_at(self, seq: int) -> str:
        """The hash of the record at ``seq`` (1 <= seq <= head_seq)."""
        ...


@dataclass(frozen=True)
class RestoredState:
    """A summary of what was restored (no bodies)."""

    witness_seq_at_backup: int  # the backup manifest's witness_refs (E 21.1)
    witness_hash_at_backup: str | None
    policy_store: PolicyHead
    ledger: RestoredLedger
    months: tuple[MonthTotal, ...]
    journal_run_ids: frozenset[str]
    approval_ids: frozenset[str]
    envelope_ids: frozenset[str]
    generations: Generations

    def __post_init__(self) -> None:
        seq, ref = self.witness_seq_at_backup, self.witness_hash_at_backup
        if type(seq) is not int or seq < 0 or (seq == 0) != (ref is None):
            raise ValueError("BAD_BACKUP_WITNESS_REF")


_FROM_CHECKPOINT = "WITNESS_CHECKPOINT"
_FROM_ALLOCATIONS = "WITNESS_ALLOCATIONS"


@dataclass(frozen=True)
class LedgerCorrection:
    """R6 (G06g-add2): one month whose count is raised above the restored ledger's.

    ``restored`` is the restored ``confirmed + held`` (0 when the month is not in it),
    ``corrected`` the larger count taken (the month's ``usage_floor``), and ``source``
    the witnessed count that gave it (``WITNESS_CHECKPOINT``, or
    ``WITNESS_ALLOCATIONS`` when the allocations are larger than the checkpoint)."""

    month: str
    restored: int
    corrected: int
    source: str


@dataclass(frozen=True)
class RestoreDecision:
    blocked: tuple[str, ...]
    witness_head: int
    void_approvals: frozenset[str]
    void_envelopes: frozenset[str]
    usage_floor: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))
    ledger_rolled_back: bool = False
    unreleased_allocations: tuple[str, ...] = ()
    lost_runs: tuple[str, ...] = ()
    new_generations: Generations | None = None
    ledger_seq_restored: int = 0
    ledger_seq_witnessed: int = 0
    ledger_corrections: tuple[LedgerCorrection, ...] = ()

    @property
    def open(self) -> bool:
        return not self.blocked

    def correction_record(self) -> dict[str, object]:
        """The ledger's correction as a record of plain values (G06g-add2), for the
        restore's audit record; empty corrections when blocked."""
        return {
            "ledger_rolled_back": self.ledger_rolled_back,
            "ledger_seq_restored": self.ledger_seq_restored,
            "ledger_seq_witnessed": self.ledger_seq_witnessed,
            "corrections": [
                {"month": c.month, "restored": c.restored, "corrected": c.corrected,
                 "source": c.source}
                for c in self.ledger_corrections
            ],
        }  # fmt: skip

    def report(self) -> tuple[str, ...]:
        """One line per fact for the owner's report (G06g-add2): the rollback, then each
        month raised. Nothing when blocked (the reasons are ``blocked``)."""
        lines: list[str] = []
        if self.ledger_rolled_back:
            lines.append(
                f"LEDGER_ROLLED_BACK restored_seq={self.ledger_seq_restored} "
                f"witnessed_seq={self.ledger_seq_witnessed}"
            )
        lines.extend(
            f"USAGE_RAISED month={c.month} restored={c.restored} corrected={c.corrected} "
            f"source={c.source}"
            for c in self.ledger_corrections
        )
        return tuple(lines)

    def accepts_permit(self, owner_epoch: int, access_epoch: int) -> bool:
        new = self.new_generations
        return (
            self.open
            and new is not None
            and owner_epoch == new.owner_epoch
            and access_epoch == new.access_epoch
        )

    def accepts_approval(self, approval_id: str) -> bool:
        return self.open and approval_id not in self.void_approvals


def _holds_together(records: tuple[WitnessRecord, ...], verifier: WitnessVerifier) -> bool:
    prev = GENESIS_HASH
    allocations: set[str] = set()
    released: set[str] = set()
    policy_seq = 0
    ledger_seq = 0
    floor: GenerationFloorBody | None = None
    for i, record in enumerate(records, start=1):
        if record.seq != i or record.prev_hash != prev:
            return False
        message = witness_message(seq=record.seq, prev_hash=record.prev_hash, body=record.body)
        if not verifier.verify(message, record.signature):
            return False
        prev = witness_hash(record)
        body = record.body
        if isinstance(body, SpendAllocationBody):
            if body.allocation_id in allocations:
                return False
            allocations.add(body.allocation_id)
        elif isinstance(body, SpendReleaseBody):
            if body.allocation_id not in allocations or body.allocation_id in released:
                return False
            released.add(body.allocation_id)
        elif isinstance(body, PolicyVersionBody):
            if body.version_seq <= policy_seq:
                return False
            policy_seq = body.version_seq
        elif isinstance(body, CostCheckpointBody):
            if body.ledger_seq < ledger_seq:
                return False
            ledger_seq = body.ledger_seq
        else:
            if floor is not None and any(
                getattr(body, name) < getattr(floor, name) for name in _GENERATIONS
            ):
                return False
            floor = body
    return True


def decide_restore(
    restored: RestoredState, *, witness: WitnessPort, verifier: WitnessVerifier
) -> RestoreDecision:
    def stop(reasons: tuple[str, ...], head: int) -> RestoreDecision:
        # R7 holds whatever happens; nothing that would let the restored state run does.
        return RestoreDecision(
            blocked=reasons,
            witness_head=head,
            void_approvals=restored.approval_ids,
            void_envelopes=restored.envelope_ids,
        )

    try:
        records = witness.read(1)
    except WitnessUnreachableError:
        return stop(("WITNESS_UNREACHABLE",), 0)
    head = len(records)
    if not _holds_together(records, verifier):
        return stop(("WITNESS_INVALID",), head)

    blocked: list[str] = []
    # E 21.1 / 29.3: the witness must not be behind or apart from what the backup saw.
    at_backup = restored.witness_seq_at_backup
    if head < at_backup:
        blocked.append("WITNESS_ROLLED_BACK")
    elif at_backup and witness_hash(records[at_backup - 1]) != restored.witness_hash_at_backup:
        blocked.append("WITNESS_FORKED")

    policy: PolicyVersionBody | None = None
    checkpoint: CostCheckpointBody | None = None
    floor: GenerationFloorBody | None = None
    allocations: dict[str, SpendAllocationBody] = {}
    used: dict[str, int] = {}
    for record in records:
        body = record.body
        if isinstance(body, PolicyVersionBody):
            policy = body
        elif isinstance(body, CostCheckpointBody):
            checkpoint = body
        elif isinstance(body, SpendAllocationBody):
            allocations[body.allocation_id] = body
        elif isinstance(body, SpendReleaseBody):
            used[body.allocation_id] = body.amount_used
        else:
            floor = body

    # R3: the current Policy Store against the witnessed version.
    store = restored.policy_store
    if policy is None or store.version_seq > policy.version_seq:
        blocked.append("POLICY_NOT_WITNESSED")
    elif store.version_seq < policy.version_seq:
        blocked.append("POLICY_ROLLED_BACK")
    elif (store.policy_version, store.policy_hash) != (policy.policy_version, policy.policy_hash):
        blocked.append("POLICY_FORKED")

    # R6: the restored Spend Ledger against the witnessed checkpoint (E.Z28: by seq).
    ledger = restored.ledger
    rolled_back = False
    if checkpoint is None:
        if ledger.head_seq > 0:
            blocked.append("NO_COST_CHECKPOINT")
    elif ledger.head_seq < checkpoint.ledger_seq:
        rolled_back = True
    elif ledger.hash_at(checkpoint.ledger_seq) != checkpoint.ledger_hash:
        blocked.append("LEDGER_FORKED")

    # R11: past every generation the restored state or the witness has seen.
    new: Generations | None = None
    if floor is None:
        blocked.append("NO_GENERATION_FLOOR")
    else:
        values = {
            name: max(getattr(restored.generations, name), getattr(floor, name)) + 1
            for name in _GENERATIONS
        }
        if max(values.values()) > MAX_INT64:
            blocked.append("GENERATION_EXHAUSTED")
        else:
            new = Generations(**values)

    if blocked:
        return stop(tuple(blocked), head)

    def by_month(totals: tuple[MonthTotal, ...]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for total in totals:
            counts[total.month] = max(counts.get(total.month, 0), total.confirmed + total.held)
        return counts

    from_restored = by_month(restored.months)
    from_checkpoint = by_month(checkpoint.months) if checkpoint is not None else {}
    by_allocations: dict[str, int] = {}
    for aid, allocation in allocations.items():
        amount = used.get(aid, allocation.amount_max)
        by_allocations[allocation.month] = by_allocations.get(allocation.month, 0) + amount
    # The largest count wins, month by month; a raise above the restored count is a
    # correction, recorded and reported (G06g-add2). Nothing is lowered.
    floor_by_month: dict[str, int] = {}
    corrections: list[LedgerCorrection] = []
    for month in sorted(from_restored.keys() | from_checkpoint.keys() | by_allocations.keys()):
        kept = from_restored.get(month, 0)
        witnessed = from_checkpoint.get(month, 0)
        taken = max(kept, witnessed, by_allocations.get(month, 0))
        floor_by_month[month] = taken
        if taken > kept:
            source = _FROM_CHECKPOINT if witnessed == taken else _FROM_ALLOCATIONS
            corrections.append(LedgerCorrection(month, kept, taken, source))

    lost: dict[str, None] = {}
    for allocation in allocations.values():
        if allocation.run_id not in restored.journal_run_ids:
            lost.setdefault(allocation.run_id, None)
    return RestoreDecision(
        blocked=tuple(blocked),
        witness_head=head,
        usage_floor=MappingProxyType(floor_by_month),
        ledger_rolled_back=rolled_back,
        ledger_seq_restored=ledger.head_seq,
        ledger_seq_witnessed=checkpoint.ledger_seq if checkpoint is not None else 0,
        ledger_corrections=tuple(corrections),
        unreleased_allocations=tuple(aid for aid in allocations if aid not in used),
        lost_runs=tuple(lost),
        new_generations=new,
        void_approvals=restored.approval_ids,
        void_envelopes=restored.envelope_ids,
    )
