"""The restore gate's decision (pre-3a G09; E 21.3, 21.4, 29.1, E.Z24, E.Z28).

``decide_restore`` compares what was restored from a backup with the freshness witness
and decides whether the restored state may go on, and with which corrections. It only
reads. ``RestoreApplication`` (G13) carries one decision out: it voids the approvals,
hands the ledger its corrections, tells the surviving PEPs the new revocation
generation, and keeps the stop state ``STOPPED`` until the owner resumes (R5), also
when the decision is open. Recording the new generation floor in the witness (before
``apply``) stays wiring.

Stop (``blocked``; no execution, no spending, no external send, E 21.3 and 21.4) when:

- the witness cannot be reached (``WITNESS_UNREACHABLE``), or its records do not hold
  together (``WITNESS_INVALID``: seq from 1 without gaps, the chain of hashes, P1's
  signatures, each release after its one allocation and only once, allocation ids once,
  policy versions growing, checkpoint ledger seqs and generation floors not going back,
  one hash per checkpointed ledger seq, and no month's confirmed amount going down
  from one checkpoint to a later one, a month left out counting as 0; G10, P131 #5);
- the witness is behind or apart from what the backup saw, or from P1's own mark of
  the witness head (``WitnessHeadMark``: kept outside the backup, only ever raised;
  G10, P131 #4), or a restored generation is above the witnessed floor, which is
  written before a generation is raised (``WITNESS_ROLLED_BACK``, ``WITNESS_FORKED``);
- P1 has no mark of the witness head, or one older than what the backup saw: the
  newest head cannot be confirmed (``WITNESS_HEAD_UNCONFIRMED``; G10);
- R3: the current Policy Store is behind the witness, apart from it, or ahead of it
  (a change the witness never saw), or the witness has no policy version
  (``POLICY_ROLLED_BACK``, ``POLICY_FORKED``, ``POLICY_NOT_WITNESSED``);
- R6: the restored Spend Ledger has the seq of a witnessed checkpoint (any of them,
  not only the last; G10, P131 #5) with another hash (``LEDGER_FORKED``), or has
  records while the witness has no checkpoint (``NO_COST_CHECKPOINT``);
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
- R11: each generation becomes the witnessed floor + 1: the restored value + 1 could
  equal one already used in the lost period (and the restored value is never above
  the floor: that stops, above).

When blocked, none of the corrections is handed out.

After a restore (G13, review P135): nothing granted before it is good after it.

- A Run of before the restore makes no new call: its approval is void (R7), so its
  binding is (``BindingBook.check_call``), and its allocation is sealed in the ledger
  (``SpendLedger.apply_restore``: the whole amount counts as used, no new hold). To go
  on, the owner gives a new approval, and the Run a new plan and a new allocation.
- An ExactApproval is signed for ``epoch_bound_action(action, owner_epoch)``. A restore
  raises ``owner_epoch`` (R11), so an approval of before it names another action than
  any request checked after it: used or not (the restored P1 cannot know), it approves
  nothing.
- A Receipt of before the restore carries an older revocation generation; a PEP that
  outlived P1 is told the new one (``apply`` with ``peps``) and marks it ``REVOKED``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from collections.abc import Collection, Iterable, Mapping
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
from agent_core.spend.chain import entry_hash, merkle_root
from agent_core.spend.types import SignedEntry
from agent_core.types.values import MAX_INT64, Epoch, PolicyVersion

_Hash = Annotated[str, StringConstraints(strict=True, pattern=r"^sha256:[0-9a-f]{64}$")]
_ROLLED_BACK = "WITNESS_ROLLED_BACK"
_FORKED = "WITNESS_FORKED"
_UNCONFIRMED = "WITNESS_HEAD_UNCONFIRMED"
_GENERATIONS = ("owner_epoch", "access_epoch", "revocation_gen", "worker_gen")


class _Model(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)


class PolicyHead(_Model):
    """The current Policy Store's head (R3: not the policy inside the backup)."""

    version_seq: Annotated[int, Field(strict=True, ge=1, le=MAX_INT64)]
    policy_version: PolicyVersion
    policy_hash: _Hash


class WitnessHeadMark(_Model):
    """P1's own mark of the newest witness record it knows (G10, P131 #4): the seq and
    the hash of that record. P1 keeps it outside what a backup restores and only ever
    raises it (where it is kept, and that it is raised before a record is appended,
    are wiring). There is no mark of an empty witness: P1 has none (``None``) until
    it wrote a record."""

    seq: Annotated[int, Field(strict=True, ge=1, le=MAX_INT64)]
    record_hash: _Hash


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
    # G12: the hash of the witness record at ``witness_head`` when the gate is open:
    # what a ``USAGE_FLOOR`` record of the Spend Ledger names (None when blocked).
    witness_head_hash: str | None = None
    # G21 (E 21.4): envelopes the witness saw (in its last checkpoint) that the restored
    # ledger does not hold: opened after the backup. Reported; they are not in the
    # restored ledger, so nothing can be allocated from them.
    envelopes_after_backup: tuple[str, ...] = ()
    # G16: the gate's seal over every field above. Only ``decide_restore`` sets it; a
    # decision built by hand, or copied with other values (``dataclasses.replace``), has
    # none, and ``RestoreApplication`` takes no decision without it.
    seal: bytes = field(default=b"", init=False, repr=False, compare=False)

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
        lines.extend(f"ENVELOPE_AFTER_BACKUP envelope={e}" for e in self.envelopes_after_backup)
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


_SEAL_KEY = secrets.token_bytes(32)  # this process's; a decision is not carried over


def _seal_of(decision: RestoreDecision) -> bytes:
    new = decision.new_generations
    fields = [
        list(decision.blocked),
        decision.witness_head,
        sorted(decision.void_approvals),
        sorted(decision.void_envelopes),
        sorted([month, floor] for month, floor in decision.usage_floor.items()),
        decision.ledger_rolled_back,
        list(decision.unreleased_allocations),
        list(decision.lost_runs),
        None if new is None else new.model_dump(mode="json"),
        decision.ledger_seq_restored,
        decision.ledger_seq_witnessed,
        [[c.month, c.restored, c.corrected, c.source] for c in decision.ledger_corrections],
        decision.witness_head_hash,
        list(decision.envelopes_after_backup),
    ]
    text = json.dumps(fields, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hmac.new(_SEAL_KEY, text.encode(), hashlib.sha256).digest()


def _sealed(decision: RestoreDecision) -> RestoreDecision:
    object.__setattr__(decision, "seal", _seal_of(decision))
    return decision


def _from_the_gate(decision: RestoreDecision) -> bool:
    """The decision is one ``decide_restore`` made, with the values it made it with."""
    seal = decision.seal
    if type(seal) is not bytes or not seal:
        return False
    try:
        return hmac.compare_digest(seal, _seal_of(decision))
    except (AttributeError, TypeError, ValueError):
        return False  # a hand-made decision of a shape the seal has no text for


def _holds_together(records: tuple[WitnessRecord, ...], verifier: WitnessVerifier) -> bool:
    prev = GENESIS_HASH
    allocations: set[str] = set()
    released: set[str] = set()
    policy_seq = 0
    ledger_seq = 0
    ledger_hashes: dict[int, str] = {}
    confirmed: dict[str, int] = {}
    floor: GenerationFloorBody | None = None
    roots: dict[int, str] = {}
    envelopes: dict[str, str] | None = None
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
            if ledger_hashes.setdefault(ledger_seq, body.ledger_hash) != body.ledger_hash:
                return False  # two hashes for one ledger seq
            # What was confirmed is never taken back; a hold may go down (settled).
            now = {total.month: total.confirmed for total in body.months}
            if any(now.get(month, 0) < amount for month, amount in confirmed.items()):
                return False
            confirmed = now
            # G21 (R1): once the witness carries the root it always does; one root a seq
            if body.ledger_root is None:
                if roots:
                    return False
            elif roots.setdefault(ledger_seq, body.ledger_root) != body.ledger_root:
                return False
            # G21 (E 21.4): an envelope is never forgotten, and a closed one never reopens
            if body.envelopes is None:
                if envelopes is not None:
                    return False
            else:
                states: dict[str, str] = {m.envelope_id: m.state for m in body.envelopes}
                for envelope_id, state in (envelopes or {}).items():
                    if envelope_id not in states or (state, states[envelope_id]) == (
                        "CLOSED",
                        "OPEN",
                    ):
                        return False
                envelopes = states
        else:
            if floor is not None and any(
                getattr(body, name) < getattr(floor, name) for name in _GENERATIONS
            ):
                return False
            floor = body
    return True


def decide_restore(
    restored: RestoredState,
    *,
    witness: WitnessPort,
    verifier: WitnessVerifier,
    seen_head: WitnessHeadMark | None,
) -> RestoreDecision:
    """``seen_head`` is P1's own mark of the witness head, or ``None`` when P1 has
    none (the gate then stops: the newest head cannot be confirmed)."""

    def stop(reasons: tuple[str, ...], head: int) -> RestoreDecision:
        # R7 holds whatever happens; nothing that would let the restored state run does.
        return _sealed(
            RestoreDecision(
                blocked=reasons,
                witness_head=head,
                void_approvals=restored.approval_ids,
                void_envelopes=restored.envelope_ids,
            )
        )

    try:
        records = witness.read(1)
    except WitnessUnreachableError:
        return stop(("WITNESS_UNREACHABLE",), 0)
    head = len(records)
    if not _holds_together(records, verifier):
        return stop(("WITNESS_INVALID",), head)

    blocked: list[str] = []
    policy: PolicyVersionBody | None = None
    checkpoint: CostCheckpointBody | None = None
    checkpoints: dict[int, str] = {}
    roots: dict[int, str] = {}  # G21 (R1)
    envelope_marks: dict[int, frozenset[str]] = {}  # G21 (E 21.4): ids by ledger seq
    floor: GenerationFloorBody | None = None
    allocations: dict[str, SpendAllocationBody] = {}
    used: dict[str, int] = {}
    for record in records:
        body = record.body
        if isinstance(body, PolicyVersionBody):
            policy = body
        elif isinstance(body, CostCheckpointBody):
            checkpoint = body
            checkpoints[body.ledger_seq] = body.ledger_hash
            if body.ledger_root is not None:
                roots[body.ledger_seq] = body.ledger_root
            if body.envelopes is not None:
                envelope_marks[body.ledger_seq] = frozenset(m.envelope_id for m in body.envelopes)
        elif isinstance(body, SpendAllocationBody):
            allocations[body.allocation_id] = body
        elif isinstance(body, SpendReleaseBody):
            used[body.allocation_id] = body.amount_used
        else:
            floor = body

    # E 21.1 / 21.4 / 29.3: the witness must not be behind or apart from anything P1
    # knows of it: what the backup saw, P1's own mark of the head (G10: a witness that
    # lost its tail above the backup's position), and the generations P1 had, whose
    # floor is witnessed before they are raised.
    at_backup = restored.witness_seq_at_backup
    known: list[tuple[int, str | None]] = []
    if at_backup:
        known.append((at_backup, restored.witness_hash_at_backup))
    if seen_head is not None:
        known.append((seen_head.seq, seen_head.record_hash))
    above_floor = floor is not None and any(
        getattr(restored.generations, name) > getattr(floor, name) for name in _GENERATIONS
    )
    if above_floor or any(head < seq for seq, _ in known):
        blocked.append(_ROLLED_BACK)
    if any(seq <= head and witness_hash(records[seq - 1]) != ref for seq, ref in known):
        blocked.append(_FORKED)
    if seen_head is None or seen_head.seq < at_backup:
        blocked.append(_UNCONFIRMED)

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
    elif any(
        ledger.hash_at(seq) != ref for seq, ref in checkpoints.items() if seq <= ledger.head_seq
    ):
        blocked.append("LEDGER_FORKED")  # at any checkpoint the ledger reaches (G10)
    elif ledger.head_seq < checkpoint.ledger_seq:
        rolled_back = True
    # G21 (E 21.3 R1): every witnessed root the restored ledger reaches is the root of
    # its records 1..seq, so no record of the backup differs from what was witnessed
    # (the hashes at the checkpoint seqs alone do not show an earlier record changed).
    reached = sorted(seq for seq in roots if seq <= ledger.head_seq)
    if reached:
        hashes = [ledger.hash_at(seq) for seq in range(1, reached[-1] + 1)]
        if any(merkle_root(hashes[:seq]) != roots[seq] for seq in reached):
            blocked.append("LEDGER_ROOT_MISMATCH")
    # G21 (E 21.4): the restored ledger holds every envelope the witness saw at a ledger
    # seq it reaches; the ones of later checkpoints were opened after the backup.
    held = restored.envelope_ids
    if any(not ids <= held for seq, ids in envelope_marks.items() if seq <= ledger.head_seq):
        blocked.append("ENVELOPE_NOT_RESTORED")
    last_marks = envelope_marks[max(envelope_marks)] if envelope_marks else frozenset()

    # R11: past every generation the restored state or the witness has seen.
    new: Generations | None = None
    if floor is None:
        blocked.append("NO_GENERATION_FLOOR")
    else:
        # No restored generation is above the floor here (that stopped, above).
        values = {name: getattr(floor, name) + 1 for name in _GENERATIONS}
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
    return _sealed(
        RestoreDecision(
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
            witness_head_hash=witness_hash(records[head - 1]) if head else None,
            envelopes_after_backup=tuple(sorted(last_marks - held)),
        )
    )


# ------------------------------------------------------------------ applying it (G13)

_ACTION_DOMAIN = b"agent-core/pre-3a/epoch-bound-action/v1\n"
_HASH_RE = re.compile(r"sha256:[0-9a-f]{64}")


def epoch_bound_action(action_hash: str, owner_epoch: int) -> str:
    """G13: the ``action_hash`` an ExactApproval is signed for and checked against:
    ``action_hash`` (what the owner approved, ``sha256:<hex>``) tied to the owner epoch
    it is approved in. The same action in another epoch is another value, so after a
    restore (which raises ``owner_epoch``) no approval of before it matches
    (``WRONG_ACTION`` at the approval check), whether it was used or not.
    ``ValueError``: ``BAD_ACTION``, ``BAD_EPOCH``."""
    if type(action_hash) is not str or _HASH_RE.fullmatch(action_hash) is None:
        raise ValueError("BAD_ACTION")
    if type(owner_epoch) is not int or not 0 <= owner_epoch <= MAX_INT64:
        raise ValueError("BAD_EPOCH")
    text = _ACTION_DOMAIN + f"{owner_epoch}\n{action_hash}".encode()
    return "sha256:" + hashlib.sha256(text).hexdigest()


class RestoreRefusedError(ValueError):
    """A restore does not let this go on. ``reason``: the decision's first stop reason
    when it is blocked, else ``STOPPED``, ``RESTORE_BLOCKED``, ``RESTORE_NOT_APPLIED``
    or ``DECISION_INCOMPLETE``; from the start marks (G14) also ``NOT_FIRST_START``,
    ``WITNESS_UNREACHABLE``, ``RESTORE_OTHER_LEDGER`` and ``START_MARK_USED``; for a
    decision the gate did not make (G16), ``DECISION_NOT_FROM_GATE``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class RestoreLedger(Protocol):
    """The Spend Ledger as a restore uses it (``SpendLedger.apply_restore``)."""

    def apply_restore(
        self,
        *,
        witness_seq: int,
        witness_hash: str,
        usage_floor: Mapping[str, int],
        void_envelopes: Collection[str],
    ) -> object: ...

    def restore_resumed(self, witness_seq: int) -> bool:
        """G21 (R12): the owner's ``RESTORE_RESUME`` of that restore is in the ledger."""
        ...


class RestoreBindings(Protocol):
    """The binding book as a restore uses it (``BindingBook.void_approval``)."""

    def void_approval(self, approval_id: str) -> object: ...


class RestoreWitness(Protocol):
    """G20: where an open restore writes its raised generation floor before anything
    of it takes effect (the send entrance's ``WitnessWriter.floor``)."""

    def floor(self, generations: Generations) -> object: ...


class LedgerRecords:
    """G20 (was GAP-11): ``RestoredLedger`` over a ledger's stored records, in order
    from seq 1 (``ValueError`` otherwise)."""

    def __init__(self, entries: Iterable[SignedEntry]) -> None:
        self._entries = tuple(entries)
        for number, entry in enumerate(self._entries, 1):
            if type(entry) is not SignedEntry or entry.seq != number:
                raise ValueError("LEDGER_RECORDS_ORDER")

    @property
    def head_seq(self) -> int:
        return len(self._entries)

    def hash_at(self, seq: int) -> str:
        if type(seq) is not int or not 1 <= seq <= len(self._entries):
            raise IndexError(seq)
        return entry_hash(self._entries[seq - 1])


class RestorePep(Protocol):
    """A PEP that outlived P1 (``SendGate.revoke``)."""

    def revoke(self, new_gen: int) -> object: ...


@dataclass(frozen=True)
class AppliedRestore:
    """What ``RestoreApplication.apply`` did: the approvals it voided, the ledger's
    answer (``None`` when blocked) and each surviving PEP's answer to the new generation."""

    void_approvals: tuple[str, ...]
    ledger: object
    acks: tuple[object, ...]


class FirstStart:
    """The mark of a first start (G14): the witness held nothing and P1 had no mark of
    its head. Made by ``first_start`` only. The send entrance opens on this mark (with
    an empty ledger) or on an applied ``RestoreApplication``, and on nothing else."""

    witness_head = 0

    def __init__(self, mint: object) -> None:
        if mint is not _FIRST:
            raise TypeError("a FirstStart mark is made by first_start only")
        self._claimed = False

    def claim_entrance(self) -> None:
        """One mark opens one entrance (the call ids are numbered under it)."""
        if self._claimed:
            raise RestoreRefusedError("START_MARK_USED")
        self._claimed = True


_FIRST = object()


def first_start(*, witness: WitnessPort, seen_head: WitnessHeadMark | None) -> FirstStart:
    """A first start is one the witness knows nothing of. A P1 that finds any witness
    record, or its own mark of the witness head, has run before: it passes
    ``decide_restore`` instead."""
    if seen_head is not None:
        raise RestoreRefusedError("NOT_FIRST_START")
    try:
        records = witness.read(1)
    except WitnessUnreachableError as exc:
        raise RestoreRefusedError("WITNESS_UNREACHABLE") from exc
    if records:
        raise RestoreRefusedError("NOT_FIRST_START")
    return FirstStart(_FIRST)


class RestoreApplication:
    """One restore decision, carried out (G13; before, the caller did each step).

    ``apply`` does what the decision says: R7, every restored approval is voided (also
    when blocked); when open, the new generation floor goes to the witness first (G20:
    ``witness`` is required then, ``WITNESS_REQUIRED`` and nothing done without it),
    then the ledger takes its corrections (the unreleased
    allocations sealed, the months raised to their floors, the void envelopes closed,
    all tied to the witness head the decision was made at) and each surviving PEP
    takes the new revocation generation. The caller has registered the restored
    approvals with ``bindings`` before. An exception leaves the restore not applied;
    ``apply`` may be run again.

    ``check`` is asked before anything is started, spent or sent: it raises while the
    restore is blocked, and while it is ``STOPPED`` (R5). ``owner_resume`` lifts the
    stop: never for a blocked restore, only after ``apply`` went through, and only when
    the ledger it applied to holds the owner's signed ``RESTORE_RESUME`` of this restore
    (G21, R12: ``SpendLedger.resume_after_restore``; ``OWNER_RESUME_NOT_RECORDED``
    otherwise). Until then the ledger itself is RECOVERING and takes no new spending.

    The application is the start mark of a restored P1 (G14): ``apply`` remembers the
    ledger and the binding book it was given, ``admits`` answers the send entrance
    whether those are the ones it holds (and then ``check``), and ``claim_entrance``
    lets one entrance open on it. ``witness_head`` (the witness head the decision was
    made at) numbers that entrance's call ids, so they differ from every earlier
    start's.

    G16: only a decision ``decide_restore`` made is taken (its ``seal``): one built by
    hand, or a copy with other values, is ``RestoreRefusedError(
    "DECISION_NOT_FROM_GATE")``, here and again in ``apply``. The ledger takes one
    application per witness head (``SpendLedger.apply_restore``): a second application
    of the same decision is refused by it, so it is never applied and opens nothing.
    Run again after a failure behind the ledger's step, ``apply`` does not ask the
    ledger a second time."""

    def __init__(self, decision: RestoreDecision) -> None:
        if type(decision) is not RestoreDecision:
            raise TypeError("RestoreDecision")
        if not _from_the_gate(decision):
            raise RestoreRefusedError("DECISION_NOT_FROM_GATE")
        self._decision = decision
        self._ledger_done: tuple[object, object] | None = None
        self._floor_done: object | None = None
        self._applied = False
        self._resumed = False
        self._resume_ledger: RestoreLedger | None = None
        self._bound: tuple[object, object] | None = None
        self._claimed = False

    @property
    def decision(self) -> RestoreDecision:
        return self._decision

    @property
    def blocked(self) -> tuple[str, ...]:
        return self._decision.blocked

    @property
    def applied(self) -> bool:
        return self._applied

    @property
    def stopped(self) -> bool:
        return not self._resumed

    @property
    def witness_head(self) -> int:
        return self._decision.witness_head

    def bound_to(self, *, ledger: object, bindings: object) -> None:
        """Raise unless ``apply`` ran on exactly this ledger and this binding book."""
        if self._bound is None:
            raise RestoreRefusedError("RESTORE_NOT_APPLIED")
        if self._bound[0] is not ledger or self._bound[1] is not bindings:
            raise RestoreRefusedError("RESTORE_OTHER_LEDGER")

    def admits(self, *, ledger: object, bindings: object) -> None:
        """The send entrance's question before every call: the same ledger and book,
        and ``check``."""
        self.bound_to(ledger=ledger, bindings=bindings)
        self.check()

    def claim_entrance(self) -> None:
        if self._claimed:
            raise RestoreRefusedError("START_MARK_USED")
        self._claimed = True

    def apply(
        self,
        *,
        ledger: RestoreLedger,
        bindings: RestoreBindings,
        peps: Iterable[RestorePep] = (),
        witness: RestoreWitness | None = None,
    ) -> AppliedRestore:
        decision = self._decision
        if not _from_the_gate(decision):  # changed since it was taken
            raise RestoreRefusedError("DECISION_NOT_FROM_GATE")
        if decision.open and witness is None:
            raise RestoreRefusedError("WITNESS_REQUIRED")  # G20; nothing is done
        voided = tuple(sorted(decision.void_approvals))
        for approval_id in voided:  # R7, also when blocked
            bindings.void_approval(approval_id)
        if not decision.open:
            self._bound = (ledger, bindings)
            return AppliedRestore(void_approvals=voided, ledger=None, acks=())
        new, head_hash = decision.new_generations, decision.witness_head_hash
        if new is None or head_hash is None:
            raise RestoreRefusedError("DECISION_INCOMPLETE")
        if witness is None:  # (refused above; said again for the reader)
            raise RestoreRefusedError("WITNESS_REQUIRED")
        if self._floor_done is not witness:
            witness.floor(new)  # G20: the floor first, then the raise takes effect
            self._floor_done = witness
        done = self._ledger_done
        if done is not None and done[0] is ledger:
            result = done[1]  # this ledger took the restore in an earlier run of apply
        else:
            result = ledger.apply_restore(
                witness_seq=decision.witness_head,
                witness_hash=head_hash,
                usage_floor=decision.usage_floor,
                void_envelopes=decision.void_envelopes,
            )
            self._ledger_done = (ledger, result)
        acks = tuple(pep.revoke(new.revocation_gen) for pep in peps)
        self._resume_ledger = ledger
        self._applied = True
        self._bound = (ledger, bindings)
        return AppliedRestore(void_approvals=voided, ledger=result, acks=acks)

    def check(self) -> None:
        """Raise unless the restore is open, applied and resumed by the owner."""
        if self._decision.blocked:
            raise RestoreRefusedError(self._decision.blocked[0])
        if not self._resumed:
            raise RestoreRefusedError("STOPPED")

    def owner_resume(self) -> None:
        if self._decision.blocked:
            raise RestoreRefusedError("RESTORE_BLOCKED")
        ledger = self._resume_ledger
        if not self._applied or ledger is None:
            raise RestoreRefusedError("RESTORE_NOT_APPLIED")
        if ledger.restore_resumed(self._decision.witness_head) is not True:
            raise RestoreRefusedError("OWNER_RESUME_NOT_RECORDED")  # G21 (R12)
        self._resumed = True
