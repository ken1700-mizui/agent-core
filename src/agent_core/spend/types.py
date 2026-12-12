"""Records of the Spend Ledger (E 34.1).

Amounts are integers in the smallest currency unit, from 0 to 2**63 - 1 (E 4.3).
A ``CHARGE`` carries the allocation's cumulative values (each new one replaces the
last): ``actual_confirmed`` never goes down; ``pending_unknown`` goes down only
when a later reconciliation settles it.

The idempotency key of a record follows from its body (``idempotency_key``), so
a stored record cannot carry a key of another record.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

MAX_AMOUNT = 2**63 - 1

Amount = Annotated[int, Field(strict=True, ge=0, le=MAX_AMOUNT)]
Ident = Annotated[
    str, StringConstraints(strict=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
]
# A call of an allocation (G06c): no ":", so the hold key reads back one way.
CallId = Annotated[
    str, StringConstraints(strict=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,55}$")
]
# A budget month (the calendar month of the budget time zone; G04 decides which).
Month = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]
Hash = Annotated[str, StringConstraints(strict=True, pattern=r"^sha256:[0-9a-f]{64}$")]
SignatureValue = Annotated[
    str, StringConstraints(strict=True, pattern=r"^(?:[0-9a-f]{64}|[0-9a-f]{128})$")
]


class _Frozen(BaseModel):
    model_config = ConfigDict(
        strict=True,
        frozen=True,
        extra="forbid",
        allow_inf_nan=False,
        validate_default=True,
        revalidate_instances="always",
        hide_input_in_errors=True,
    )


class EnvelopeOpen(_Frozen):
    """An environment's budget envelope for one month, with the monthly cap in force."""

    kind: Literal["ENVELOPE_OPEN"] = "ENVELOPE_OPEN"
    envelope_id: Ident
    env_id: Ident
    month: Month
    amount: Amount
    monthly_cap: Amount


class EnvelopeClose(_Frozen):
    kind: Literal["ENVELOPE_CLOSE"] = "ENVELOPE_CLOSE"
    envelope_id: Ident


class Allocate(_Frozen):
    kind: Literal["ALLOCATE"] = "ALLOCATE"
    alloc_id: Ident
    run_plan_id: Ident
    run_id: Ident
    env_id: Ident
    month: Month
    amount_max: Amount


class Charge(_Frozen):
    kind: Literal["CHARGE"] = "CHARGE"
    alloc_id: Ident
    charge_id: Ident
    actual_confirmed: Amount
    pending_unknown: Amount


class Release(_Frozen):
    """The one final release of an allocation's unused amount."""

    kind: Literal["RELEASE"] = "RELEASE"
    alloc_id: Ident
    release_id: Ident
    release_amount: Amount


class HoldNextMonth(_Frozen):
    """The call ``call_id`` of ``alloc_id`` may be billed to the later ``month``: hold
    ``amount`` there (G04 decision 3). One hold per allocation, month and call (G06c),
    so a second call of the allocation writes its own. A record of what has happened:
    no cap refuses it."""

    kind: Literal["HOLD_NEXT_MONTH"] = "HOLD_NEXT_MONTH"
    hold_id: Ident
    alloc_id: Ident
    month: Month
    call_id: CallId
    amount: Amount


class HoldSettle(_Frozen):
    """The one reconciliation of a hold: ``kept`` stays counted in the hold's month."""

    kind: Literal["HOLD_SETTLE"] = "HOLD_SETTLE"
    hold_id: Ident
    settle_id: Ident
    kept: Amount


class CallHold(_Frozen):
    """Hold ``amount`` of ``alloc_id`` for one call before it is sent (G12): the call's
    largest cost. It counts as the allocation's ``pending_unknown`` from this record on;
    the ``CHARGE`` after the call sets the allocation's totals as before. ``month`` is the
    budget month the call is made in and must be the allocation's. A hold is asked
    for, not a record of what has happened: the ledger refuses it (a stopped month, an
    allocation without that much left, a month that would pass its cap)."""

    kind: Literal["CALL_HOLD"] = "CALL_HOLD"
    alloc_id: Ident
    hold_id: Ident
    month: Month
    amount: Amount


class UsageFloor(_Frozen):
    """A restore found that ``month`` was used up to ``floor`` (G12, the restore gate's
    ``usage_floor``): the witness record ``witness_seq`` with the hash ``witness_hash``
    is the head the decision was made at. The month's usage is raised to ``floor`` if
    it is below, and counted on from there; it is never lowered."""

    kind: Literal["USAGE_FLOOR"] = "USAGE_FLOOR"
    month: Month
    floor: Amount
    witness_seq: Annotated[int, Field(strict=True, ge=1, le=MAX_AMOUNT)]
    witness_hash: Hash


class AllocationSeal(_Frozen):
    """A restore found ``alloc_id`` not released in the restored ledger (G13): what
    its Run spent after the backup is not known, so the whole of its amount counts as
    used (its ``pending_unknown`` is raised to ``amount_max - actual_confirmed`` if it is
    below) and the allocation takes no new hold from this record on. ``witness_seq`` /
    ``witness_hash`` is the witness head the restore was decided at. A later ``CHARGE``
    (what was really spent, once known) and the final ``RELEASE`` stay possible; the
    seal itself is never lifted."""

    kind: Literal["ALLOCATION_SEAL"] = "ALLOCATION_SEAL"
    alloc_id: Ident
    witness_seq: Annotated[int, Field(strict=True, ge=1, le=MAX_AMOUNT)]
    witness_hash: Hash


class AppliedRestore(_Frozen):
    """A restore's corrections are in this ledger (G15): the last record of
    ``SpendLedger.apply_restore``, for the restore decided at the witness head
    ``witness_seq`` / ``witness_hash``. The ledger takes it only when no allocation is
    left that is neither released nor sealed. It changes no sum; a ledger handle that
    was opened after a restart gives no ``ALLOCATE``, ``CALL_HOLD`` or
    ``HOLD_NEXT_MONTH`` before its start has written this record.

    ``start_id`` (G16) names the start of P1 that applied the restore
    (``LedgerStart.start_id``): one restore is applied once at a witness head, and a
    start that finds the record of another start is refused."""

    kind: Literal["RESTORE_APPLIED"] = "RESTORE_APPLIED"
    witness_seq: Annotated[int, Field(strict=True, ge=1, le=MAX_AMOUNT)]
    witness_hash: Hash
    start_id: Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{32}$")]


class FirstStartRecord(_Frozen):
    """A first start of P1 took this ledger (G16): the ledger's first record, written
    when the send entrance opens on a first-start mark. The ledger takes it only while
    it holds no record at all, and only once, so a second "first start" finds it and is
    refused. ``start_id`` is the writing start's own random id (it tells a write of
    this start that was not confirmed from another start's). It changes no sum."""

    kind: Literal["FIRST_START"] = "FIRST_START"
    start_id: Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{32}$")]


class RevocationRecorded(_Frozen):
    """A revocation of P1's (G09) is recorded (G20): the send entrance writes it after the
    raised generation floor is in the witness and before the revocation book raises its
    generation (``SendEntrance.record_revocation``). ``revocation_gen`` is the raised
    generation; the ledger takes it only above every earlier one. ``cause`` and
    ``scopes`` are the book's values as text. It changes no sum; it is taken while
    spending is stopped (a revocation only takes away)."""

    kind: Literal["REVOCATION_RECORDED"] = "REVOCATION_RECORDED"
    revocation_gen: Annotated[int, Field(strict=True, ge=1, le=MAX_AMOUNT)]
    cause: Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Z][A-Z_]{0,63}$")]
    scopes: Annotated[
        tuple[
            Annotated[str, StringConstraints(strict=True, pattern=r"^[\x21-\x7e]{1,128}$")],
            ...,
        ],
        Field(min_length=1, max_length=64),
    ]

    @model_validator(mode="after")
    def _scopes_once_and_sorted(self) -> Self:
        if list(self.scopes) != sorted(set(self.scopes)):
            raise ValueError("scopes are sorted and named once")
        return self


class OutcomeUnknown(_Frozen):
    """G21 (E 21.3 R9): a restore found a send whose outcome is not known, in the
    restored ledger: a ``CALL_HOLD`` whose allocation has no later ``CHARGE`` or
    ``RELEASE`` (``subject`` ``CALL_HOLD``, ``ref_id`` the hold), a ``HOLD_NEXT_MONTH``
    without ``HOLD_SETTLE`` (``NEXT_MONTH_HOLD``, the hold), or the last ``CHARGE`` of an
    allocation whose pending cost was never answered (``CHARGE_PENDING``, the charge).
    ``amount`` is the hold's amount or the charge's pending cost: the largest it may
    cost, which stays counted. It moves no sum. The send is not sent again: an unknown
    next-month hold is not answered again and is not settled below its amount.
    ``witness_seq`` / ``witness_hash`` is the witness head the restore was decided at."""

    kind: Literal["OUTCOME_UNKNOWN"] = "OUTCOME_UNKNOWN"
    subject: Literal["CALL_HOLD", "NEXT_MONTH_HOLD", "CHARGE_PENDING"]
    ref_id: Ident
    alloc_id: Ident
    amount: Annotated[int, Field(strict=True, ge=1, le=MAX_AMOUNT)]
    witness_seq: Annotated[int, Field(strict=True, ge=1, le=MAX_AMOUNT)]
    witness_hash: Hash


class Signature(_Frozen):
    key_id: Ident
    value: SignatureValue


StopNo = Annotated[int, Field(strict=True, ge=1, le=MAX_AMOUNT)]


class MonthStop(_Frozen):
    """The month is stopped (G06b, designer decision 1). Written automatically when a
    record puts the month over a limit (``reason``; ``cause_seq`` is that record).
    ``stop_no`` counts the month's stops from 1."""

    kind: Literal["MONTH_STOP"] = "MONTH_STOP"
    month: Month
    stop_no: StopNo
    reason: Literal["ALLOCATION_OVERRUN", "OVER_MONTH_CAP"]
    cause_seq: Annotated[int, Field(strict=True, ge=1, le=MAX_AMOUNT)]


class MonthResume(_Frozen):
    """The owner lifts the month's stop ``stop_no`` (the ``MONTH_STOP`` record whose
    hash is ``stop_hash``) of the ledger ``ledger_id``. ``owner_signature`` is the
    owner's signature over ``chain.month_resume_message`` (G06d: it covers the ledger
    id, so it lifts the stop of that ledger only)."""

    kind: Literal["MONTH_RESUME"] = "MONTH_RESUME"
    ledger_id: Ident
    month: Month
    stop_no: StopNo
    stop_hash: Hash
    owner_signature: Signature


class RestoreResume(_Frozen):
    """G21 (E 21.3 R12): the owner ends the RECOVERING state of the restore applied at
    the witness head ``witness_seq`` (its ``RESTORE_APPLIED`` record has the hash
    ``applied_hash``) in the ledger ``ledger_id``. ``owner_signature`` is the owner's
    signature over ``chain.restore_resume_message``, checked as a ``MONTH_RESUME``'s.
    Until it is written the ledger takes no ``ALLOCATE``, ``CALL_HOLD`` or
    ``HOLD_NEXT_MONTH``. It moves no sum and starts nothing again."""

    kind: Literal["RESTORE_RESUME"] = "RESTORE_RESUME"
    ledger_id: Ident
    witness_seq: Annotated[int, Field(strict=True, ge=1, le=MAX_AMOUNT)]
    applied_hash: Hash
    owner_signature: Signature


AnyBody = (
    EnvelopeOpen
    | EnvelopeClose
    | Allocate
    | Charge
    | Release
    | HoldNextMonth
    | HoldSettle
    | MonthStop
    | MonthResume
    | CallHold
    | UsageFloor
    | AllocationSeal
    | AppliedRestore
    | FirstStartRecord
    | RevocationRecorded
    | OutcomeUnknown
    | RestoreResume
)

Body = Annotated[
    EnvelopeOpen
    | EnvelopeClose
    | Allocate
    | Charge
    | Release
    | HoldNextMonth
    | HoldSettle
    | MonthStop
    | MonthResume
    | CallHold
    | UsageFloor
    | AllocationSeal
    | AppliedRestore
    | FirstStartRecord
    | RevocationRecorded
    | OutcomeUnknown
    | RestoreResume,
    Field(discriminator="kind"),
]


def idempotency_key(body: AnyBody) -> str:
    """The key that makes a record unique in the ledger (E 34.1)."""
    if isinstance(body, EnvelopeOpen):
        return f"envelope:{body.envelope_id}"
    if isinstance(body, EnvelopeClose):
        return f"close:{body.envelope_id}"
    if isinstance(body, Allocate):
        return f"alloc:{body.alloc_id}"
    if isinstance(body, Charge):
        return f"charge:{body.charge_id}"
    if isinstance(body, HoldNextMonth):
        return f"hold:{body.alloc_id}:{body.month}:{body.call_id}"
    if isinstance(body, HoldSettle):
        return f"hold_settle:{body.settle_id}"
    if isinstance(body, MonthStop):
        return f"month_stop:{body.month}:{body.stop_no}"
    if isinstance(body, MonthResume):
        return f"month_resume:{body.month}:{body.stop_no}"
    if isinstance(body, CallHold):
        return f"call_hold:{body.hold_id}"
    if isinstance(body, UsageFloor):
        return f"usage_floor:{body.month}:{body.witness_seq}"
    if isinstance(body, AllocationSeal):
        return f"allocation_seal:{body.alloc_id}:{body.witness_seq}"
    if isinstance(body, AppliedRestore):
        return f"restore_applied:{body.witness_seq}"
    if isinstance(body, FirstStartRecord):
        return "first_start"
    if isinstance(body, RevocationRecorded):
        return f"revocation:{body.revocation_gen}"
    if isinstance(body, OutcomeUnknown):
        return f"outcome_unknown:{body.subject}:{body.ref_id}:{body.witness_seq}"
    if isinstance(body, RestoreResume):
        return f"restore_resume:{body.witness_seq}"
    return f"release:{body.release_id}"


class SignedEntry(_Frozen):
    """One stored record: its place in the chain, its body and its signature."""

    seq: Annotated[int, Field(strict=True, ge=1, le=MAX_AMOUNT)]
    prev_hash: Hash
    idempotency_key: Annotated[str, StringConstraints(strict=True, max_length=200)]
    body: Body
    signature: Signature

    @model_validator(mode="after")
    def _key_follows_the_body(self) -> Self:
        if self.idempotency_key != idempotency_key(self.body):
            raise ValueError("idempotency key does not follow the body")
        return self
