"""The two-step revocation on P1's side (pre-3a G09; E 3.2, 3.3, 30.1, E.Z29).

Every cause of revocation (a permission revoked, a deletion request, an approval or a
SpendApproval withdrawn, a stop, a lowered budget cap) goes through one mechanism: P1
raises ``revocation_gen`` by one and records the revocation as ``RECORDED``. It becomes
``ENFORCED`` only when every PEP that was running at that moment is confirmed by one of
three kinds of evidence (E 30.1):

- ``ACK``: the PEP's acknowledgement (G06's ``Ack``) of that generation or a newer one.
  An ack that lists a connection it could not close does not count: that connection
  may still send. Its started and unclosed attempts go to reconciliation (E 3.2).
  From then on no ack of that PEP instance counts (G10, P131 #1): a later ack, which
  lists nothing, does not show that the connection was closed. Only the two kinds
  below confirm a revocation for such a PEP.
- ``PROCESS_STOPPED``: a trusted Supervisor stopped the PEP's process and saw it end.
  The PEP is gone: no revocation waits for it again, and its role may take a new one.
- ``EGRESS_BLOCKED``: the Supervisor confirmed that the firewall rule denying the P3
  user's outbound traffic is in effect, for that generation or a newer one.

A Lease that ran out is not evidence (E.Z29): there is no such kind, and the book reads
no clock. Until a revocation is ENFORCED, ``check_issue`` refuses a new Permit or Receipt
in its scope (E 3.3). A new PEP instance is registered only once per id, and only after
the previous instance of its role was confirmed stopped (E 30.1, on restart).

The book is P1's single writer's: the caller orders calls (inside P1's Journal
transaction, at integration). Refusals are ``RevocationRefusedError`` with a reason
code only, never an input value.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from agent_core.types.values import MAX_INT64

ALL = "*"
_MAX_ID = 128

_Id = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=_MAX_ID)]


class RevocationRefusedError(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class RevocationCause(StrEnum):
    PERMISSION_REVOKED = "PERMISSION_REVOKED"
    DELETION_REQUESTED = "DELETION_REQUESTED"
    APPROVAL_WITHDRAWN = "APPROVAL_WITHDRAWN"
    STOPPED = "STOPPED"
    SPEND_APPROVAL_WITHDRAWN = "SPEND_APPROVAL_WITHDRAWN"
    BUDGET_CAP_LOWERED = "BUDGET_CAP_LOWERED"


class RevocationState(StrEnum):
    RECORDED = "RECORDED"
    ENFORCED = "ENFORCED"


class EvidenceKind(StrEnum):
    ACK = "ACK"
    PROCESS_STOPPED = "PROCESS_STOPPED"
    EGRESS_BLOCKED = "EGRESS_BLOCKED"


class Evidence(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)

    kind: EvidenceKind
    pep_instance_id: _Id
    revocation_gen: Annotated[int, Field(strict=True, ge=0, le=MAX_INT64)]
    started_before: tuple[_Id, ...] = ()
    close_failed: tuple[_Id, ...] = ()

    @model_validator(mode="after")
    def _only_an_ack_lists_attempts(self) -> Evidence:
        if self.kind is not EvidenceKind.ACK and (self.started_before or self.close_failed):
            raise ValueError("ONLY_ACK_LISTS_ATTEMPTS")
        return self


@dataclass(frozen=True)
class RevocationRecord:
    revocation_gen: int
    cause: RevocationCause
    scopes: frozenset[str]
    waits_for: frozenset[str]  # the PEPs running when it was recorded


@dataclass(frozen=True)
class ConfirmResult:
    counted: bool
    reason: str | None
    enforced: tuple[int, ...]  # the generations this evidence made ENFORCED


def _check_id(value: object) -> str:
    if type(value) is not str or not 1 <= len(value) <= _MAX_ID:
        raise RevocationRefusedError("BAD_ID")
    return value


def _check_scope(value: object) -> str:
    if type(value) is not str or not 1 <= len(value) <= _MAX_ID:
        raise RevocationRefusedError("BAD_SCOPE")
    return value


class RevocationBook:
    def __init__(self, *, revocation_gen: int = 0) -> None:
        if type(revocation_gen) is not int or not 0 <= revocation_gen <= MAX_INT64:
            raise ValueError("BAD_GENERATION")
        self._gen = revocation_gen
        self._records: dict[int, RevocationRecord] = {}
        self._state: dict[int, RevocationState] = {}
        self._role_of: dict[str, str] = {}  # every instance id ever registered -> role
        self._live: dict[str, str] = {}  # role -> its running instance
        self._stopped: set[str] = set()
        self._confirmed: dict[str, int] = {}  # running instance -> newest confirmed gen
        self._reconcile: dict[str, None] = {}
        self._unclosed: set[str] = set()  # running instances whose ack listed close_failed

    @property
    def revocation_gen(self) -> int:
        return self._gen

    @property
    def to_reconcile(self) -> tuple[str, ...]:
        return tuple(self._reconcile)

    def register_pep(self, role: str, pep_instance_id: str) -> int:
        role = _check_id(role)
        pep = _check_id(pep_instance_id)
        if pep in self._role_of:
            raise RevocationRefusedError("PEP_INSTANCE_REUSED")
        if role in self._live:
            raise RevocationRefusedError("OLD_PEP_NOT_STOPPED")
        self._role_of[pep] = role
        self._live[role] = pep
        # A record waits only for the PEPs running when it was made (``waits_for``).
        self._confirmed[pep] = 0
        return self._gen

    def prepare(
        self, cause: RevocationCause, scopes: Iterable[str]
    ) -> tuple[RevocationCause, frozenset[str], int]:
        """G20: what ``record`` would take (the cause, the scope names) and the generation
        it would raise to, checked as ``record`` checks them; nothing changes. The send
        entrance writes the floor and the ledger's record of that generation first."""
        cause = RevocationCause(cause)
        if isinstance(scopes, str):  # one string is not a set of scope names
            raise RevocationRefusedError("BAD_SCOPE")
        names = frozenset(_check_scope(s) for s in scopes)
        if not names:
            raise RevocationRefusedError("BAD_SCOPE")
        if cause is RevocationCause.STOPPED and names != {ALL}:
            raise RevocationRefusedError("BAD_SCOPE")
        if self._gen >= MAX_INT64:
            raise RevocationRefusedError("GENERATION_EXHAUSTED")
        return cause, names, self._gen + 1

    def record(self, cause: RevocationCause, scopes: Iterable[str]) -> RevocationRecord:
        cause, names, _ = self.prepare(cause, scopes)
        self._gen += 1
        rec = RevocationRecord(
            revocation_gen=self._gen,
            cause=cause,
            scopes=names,
            waits_for=frozenset(self._live.values()),
        )
        self._records[self._gen] = rec
        self._state[self._gen] = RevocationState.RECORDED
        self._settle()
        return rec

    def _record_of(self, revocation_gen: int) -> RevocationRecord:
        rec = self._records.get(revocation_gen)
        if rec is None:
            raise RevocationRefusedError("UNKNOWN_REVOCATION")
        return rec

    def state(self, revocation_gen: int) -> RevocationState:
        self._record_of(revocation_gen)
        return self._state[revocation_gen]

    def pending(self, revocation_gen: int) -> frozenset[str]:
        rec = self._record_of(revocation_gen)
        return frozenset(
            pep
            for pep in rec.waits_for
            if pep not in self._stopped and self._confirmed[pep] < rec.revocation_gen
        )

    def _settle(self) -> tuple[int, ...]:
        enforced = []
        for gen, state in self._state.items():
            if state is RevocationState.RECORDED and not self.pending(gen):
                self._state[gen] = RevocationState.ENFORCED
                enforced.append(gen)
        return tuple(enforced)

    def confirm(self, evidence: Evidence) -> ConfirmResult:
        pep = evidence.pep_instance_id
        role = self._role_of.get(pep)
        if role is None or self._live.get(role) != pep:
            raise RevocationRefusedError("UNKNOWN_PEP")
        if evidence.revocation_gen > self._gen:
            raise RevocationRefusedError("FUTURE_GENERATION")
        for attempt in (*evidence.started_before, *evidence.close_failed):
            self._reconcile.setdefault(attempt, None)
        if evidence.kind is EvidenceKind.PROCESS_STOPPED:
            self._stopped.add(pep)
            del self._live[role]
            self._unclosed.discard(pep)
        elif evidence.close_failed or (
            evidence.kind is not EvidenceKind.EGRESS_BLOCKED and pep in self._unclosed
        ):
            # A connection the PEP could not close may still send. Its later acks do
            # not say it was closed: only a stop or an egress block is evidence.
            if evidence.close_failed:
                self._unclosed.add(pep)
            return ConfirmResult(counted=False, reason="ACK_CLOSE_FAILED", enforced=())
        else:
            self._confirmed[pep] = max(self._confirmed[pep], evidence.revocation_gen)
        return ConfirmResult(counted=True, reason=None, enforced=self._settle())

    def check_issue(self, scope: str) -> int:
        """May P1 issue a new Permit or Receipt in ``scope``? The generation to put in it."""
        name = _check_scope(scope)
        if name == ALL:
            raise RevocationRefusedError("BAD_SCOPE")
        for gen, state in self._state.items():
            if state is RevocationState.RECORDED:
                scopes = self._records[gen].scopes
                if ALL in scopes or name in scopes:
                    raise RevocationRefusedError("REVOCATION_NOT_ENFORCED")
        return self._gen
