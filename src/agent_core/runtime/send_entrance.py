"""P1's one entrance for a call that leaves the host (G14).

Before G14 the order of a call was the caller's work: the parts (restore application,
binding book, month gate, SAG, ExactApproval, Spend Ledger, revocation book, the PEP)
each decided their own question, and a caller could skip one, swap two, or forget to
give a hold back. ``SendEntrance.call`` runs them in one fixed order and ends every
path with the hold and the approval's use in a defined state::

    RESTORE   the start mark admits this ledger and book; not blocked, not stopped
    PEP       a PEP is attached
    BINDING   the Run's binding is live (BindingBook.check_call); the allocation is the Run's
    MONTH     the month is open and the call fits before its boundary (CallGate)
    BUILD     the canonical request and its keyed hash (the sealer)
    SAG       the request record, head and body (admit)
    APPROVAL  the owner's ExactApproval for exactly this action at this owner epoch
    HOLD      CALL_HOLD of the call's largest cost         -- from here a hold stands
    EGRESS    the PEP's EgressCheck (gives the mark the send needs)
    RECORD    the request record is stored
    PERMIT    the scope is not under an open revocation; the approval is checked
              again and its use is counted                 -- from here the approval is used
    (send)    the PEP: EgressCheck again, the last look, the gate

After the hold, a path that ends with nothing sent gives the hold back (a CHARGE that
leaves the allocation's sums as they were); a path where it cannot be known keeps it:
an attempt that ended ``OUTCOME_UNKNOWN`` is recorded as unknown at once, and an
exception out of the PEP's send leaves the hold standing and is raised again. An
exception before the send is raised again after the hold was given back. The
approval's use, once counted, is never given back.

Start marks (review P135, G13's "caller's duty"): an entrance opens only on a
``FirstStart`` (with an empty ledger) or on a ``RestoreApplication`` whose ``apply`` ran
on this very ledger and binding book; one mark opens one entrance. The entrance makes
the hold ids itself, ``call-w<witness head of its start>-<n>``: the witness head
differs for every restore, so an id of before a restore cannot come again.

One first start per ledger (G16, review P136): opening on a ``FirstStart`` writes the
record ``FIRST_START`` into the ledger (``SpendLedger.record_first_start``), which the
ledger takes only as its first record and from one start; a second first-start mark
(the witness is still empty until its first record) opens no second entrance on that
ledger. A restore is applied once at a witness head (the ledger's ``RESTORE_APPLIED``),
so one decision does not open two entrances either.

Faults that end as refusals (G16): a ``CALL_HOLD`` whose id is held with other content
(``HOLD``, ``HOLD_ID_CONFLICT``; nothing of the other record is given back) and an
``answer`` for a call whose request was only begun (``CALL_NOT_SENT``). The clean-up
before the send also runs for a ``BaseException`` (a ``KeyboardInterrupt``).

What an ExactApproval approves is fixed here (``call_action``): the destination, the
keyed request hash and the largest cost, bound to the owner epoch by
``epoch_bound_action``.

The Receipt's mark (G15). A PEP's door used to take any Receipt of the right form, so a
caller holding the PEP port could send without this entrance. Now the permit step, and
nothing else, signs the Receipt: every field the gate reads (ids, PEP instance,
revocation generation, both ends, request hash, destination) and, with them, the hold's
id, the approval's id and the owner epoch, the ledger's id, a one-time number and the
key's generation (``RECEIPT_FIELDS``, ``receipt_message``). It is reached only after the
hold, the approval, the SAG and the PEP's EgressCheck. The PEP's door verifies the mark
and refuses a Receipt without it. ``ReceiptSigner`` is the port: ``key_generation`` and
``sign(message)``. ``HmacReceiptSigner`` is test-grade (a shared key, handed in when the
entrance is built, never written to code or records); a private-key signer fits the
same port, and then the Gateway holds no key that can sign. Where the real key lives,
how it is changed and which scheme it is are the owner's decision; none of that is
built here.

P1 does not import the Gateway package. The sealer and the PEP are ports
(``Sealer``, ``PepPort``); what crosses them are plain values and opaque objects.
One lock serialises this entrance's own ledger writes, permit step and bookkeeping;
the PEP is called outside it. Starting and finishing a Run, the witness and the
revocations stay with the caller (docs/reviews/G14_SEND_ENTRANCE.md).

A write that fails (G18): the hold (``CALL_HOLD``), the approval's use (``claim``), a
``CHARGE``, or P1's mark of the witness head after it (``after_charge``). The entrance
stops its ledger handle (``SpendLedger.stop_spending``; the handle stops itself when
one of its own writes failed) and raises the failure. A stopped entrance passes no call
(``STOPPED``, before anything else is asked: nothing is sent) and its handle gives no
``ALLOCATE`` or ``CALL_HOLD``, until P1 is started again and reads its ledger back. A
call already sent may still be answered or found lost (its ``CHARGE`` is tried).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import secrets
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from agent_core.runtime.restore_gate import (
    FirstStart,
    RestoreApplication,
    RestoreRefusedError,
    epoch_bound_action,
)
from agent_core.safety.approval import check_approval
from agent_core.safety.revocation import RevocationBook, RevocationRefusedError
from agent_core.safety.sag_checks import (
    CredentialScanner,
    Form,
    Label,
    Profile,
    RequestRecordOrder,
    RequestStep,
    SagAuditPort,
    SagLimits,
    SagRefusedError,
    StoreRequest,
    Target,
    admit,
    request_head,
)
from agent_core.spend.binding import BindingBook
from agent_core.spend.errors import SpendConflictError, SpendRefusedError, SpendStoreError
from agent_core.spend.ledger import SpendLedger
from agent_core.spend.month import CallGate
from agent_core.spend.types import FirstStartRecord, SignedEntry
from agent_core.types.errors import ApprovalRejectedError
from agent_core.types.safety import SecretKey, SignedApproval

__all__ = [
    "RECEIPT_FIELDS",
    "ApprovalUses",
    "Attempt",
    "CallOutcome",
    "EntranceRefusedError",
    "HmacReceiptSigner",
    "PepPort",
    "ReceiptSigner",
    "RecordPolicy",
    "RequestRecord",
    "RequestRecordStore",
    "SagSettings",
    "Sealer",
    "SendEntrance",
    "call_action",
    "egress_scope",
    "receipt_message",
]

_Pairs = tuple[tuple[str, str], ...]


class EntranceRefusedError(ValueError):
    """The entrance does not open, or a settle does not fit the call's state.
    ``reason``: ``START_MARK_REQUIRED``, ``LEDGER_NOT_EMPTY``, ``CALL_IDS_TAKEN``,
    ``LEDGER_AFTER_RESTART`` / ``LEDGER_NOT_AFTER_RESTART`` (G15: the ledger handle's own
    start does not fit the start mark), ``LEDGER_ID_REQUIRED`` (G15), ``UNKNOWN_CALL``,
    ``CALL_NOT_OPEN``, ``CALL_NOT_UNKNOWN``, ``BAD_COST``, ``NOT_INSPECTED`` (the PEP
    began to send without the last look), ``CALL_NOT_SENT`` (G16: an answer for a call
    whose request was not written out), ``FIRST_START_RECORDED`` (G16: the ledger was
    taken by a first start already)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def call_action(destination_id: str, request_hash: str, max_cost: int) -> str:
    """What one ExactApproval approves for an egress call: the destination, the keyed
    request hash (so the method, path, headers and body) and the largest cost."""
    text = json.dumps(
        {"destination_id": destination_id, "max_cost": max_cost, "request_hash": request_hash},
        sort_keys=True,
        separators=(",", ":"),
    )
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def egress_scope(destination_id: str) -> str:
    """The revocation scope of sends to one destination."""
    return f"egress:{destination_id}"


# ------------------------------------------------------------------ the Receipt's mark (G15)

_RECEIPT_DOMAIN = b"agent-core/send-receipt/v1"
# every field of a Receipt as it is handed to the PEP, in the order the mark covers
# them. The Gateway has its own copy of this table and of ``receipt_message`` (the two
# packages do not import each other); a test holds the two together.
RECEIPT_FIELDS: tuple[tuple[str, type], ...] = (
    ("receipt_id", str),
    ("permit_id", str),
    ("attempt_id", str),
    ("pep_instance_id", str),
    ("revocation_gen", int),
    ("expires_mono", float),
    ("approval_expires_mono", float),
    ("request_hash", str),
    ("destination_id", str),
    ("hold_id", str),
    ("approval_id", str),
    ("owner_epoch", int),
    ("ledger_id", str),
    ("nonce", str),
    ("key_generation", int),
)
_MAX_TEXT = 200
_MIN_KEY = 32


def _well_formed(kind: type, value: object) -> bool:
    if type(value) is not kind:  # exact: a bool is not an int here
        return False
    if isinstance(value, str):
        return 0 < len(value) <= _MAX_TEXT and value.isprintable()
    if isinstance(value, float):
        return math.isfinite(value)
    return isinstance(value, int) and value >= 0


def receipt_message(fields: Mapping[str, object]) -> bytes:
    """The bytes a Receipt's mark covers: a domain line, then one line per field of
    ``RECEIPT_FIELDS`` in that order, ``name=<s|i|f>:<value>`` (a float in its exact hex
    form). ``ValueError("BAD_RECEIPT")`` unless the fields are exactly those, each of its
    exact type (text printable, so no line can be forged inside a value)."""
    if set(fields) != {name for name, _ in RECEIPT_FIELDS}:
        raise ValueError("BAD_RECEIPT")
    lines = [_RECEIPT_DOMAIN]
    for name, kind in RECEIPT_FIELDS:
        value = fields[name]
        if not _well_formed(kind, value):
            raise ValueError("BAD_RECEIPT")
        if isinstance(value, str):
            text = f"s:{value}"
        elif isinstance(value, float):
            text = f"f:{value.hex()}"
        else:
            text = f"i:{value}"
        lines.append(f"{name}={text}".encode())
    return b"\n".join(lines) + b"\n"


class ReceiptSigner(Protocol):
    """P1's half of the Receipt's mark. ``key_generation`` is the number of the key it
    signs with; the PEP's door refuses a Receipt of another generation."""

    @property
    def key_generation(self) -> int: ...

    def sign(self, message: bytes) -> str: ...


class HmacReceiptSigner:
    """Test-grade: HMAC-SHA-256 with a key shared with the PEP's verifier. The key is
    given here and kept in memory only; it is not written to code, records or logs."""

    __slots__ = ("_generation", "_key")

    def __init__(self, key: bytes, *, key_generation: int) -> None:
        if type(key) is not bytes or len(key) < _MIN_KEY:
            raise ValueError("RECEIPT_KEY_TOO_SHORT")
        if type(key_generation) is not int or key_generation < 0:
            raise ValueError("BAD_KEY_GENERATION")
        self._key = key
        self._generation = key_generation

    def __repr__(self) -> str:
        return f"HmacReceiptSigner(key_generation={self._generation})"

    @property
    def key_generation(self) -> int:
        return self._generation

    def sign(self, message: bytes) -> str:
        if type(message) is not bytes:
            raise TypeError("message")
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()


# ------------------------------------------------------------------ settings and ports


@dataclass(frozen=True)
class RecordPolicy:
    """How a request record is kept (C2 4.1)."""

    encryption_key_id: str
    lineage_ref: str
    retention_days: int
    profile: Profile


@dataclass(frozen=True)
class SagSettings:
    scanner: CredentialScanner
    limits: SagLimits
    audit_key: bytes
    audit: SagAuditPort
    record: RecordPolicy


@dataclass(frozen=True)
class RequestRecord:
    request_hash: str
    run_id: str
    call_id: str
    destination_id: str


class RequestRecordStore(Protocol):
    def store(self, record: RequestRecord) -> None: ...


class WallClock(Protocol):
    def now(self) -> datetime: ...


class MonoClock(Protocol):
    def now(self) -> float: ...


class Built(Protocol):
    """A built request as P1 sees it: ``refused`` is the reason when it was not built."""

    @property
    def refused(self) -> str | None: ...
    @property
    def request_hash(self) -> str: ...
    @property
    def method(self) -> str: ...
    @property
    def path(self) -> str: ...
    @property
    def query(self) -> _Pairs: ...
    @property
    def headers(self) -> _Pairs: ...
    @property
    def body(self) -> bytes: ...


class Sealer(Protocol):
    def build(
        self,
        *,
        destination_id: str,
        method: str,
        path: str,
        query: _Pairs,
        headers: _Pairs,
        body: bytes,
        content_type: str | None,
    ) -> Built: ...

    def seal(self, built: object, *, labels: frozenset[str], action_hash: str) -> object: ...


class CheckAnswer(Protocol):
    @property
    def mark(self) -> object | None: ...
    @property
    def refused(self) -> str | None: ...


class Attempt(Protocol):
    """One send attempt as the PEP reports it."""

    @property
    def written(self) -> bool: ...
    @property
    def unfinished(self) -> bool: ...
    @property
    def nothing_sent(self) -> bool: ...
    @property
    def inspected(self) -> bool: ...
    @property
    def refused_at(self) -> str | None: ...
    @property
    def reason(self) -> str | None: ...
    def complete(self) -> None: ...
    def receive_failed(self) -> None: ...


class PepPort(Protocol):
    @property
    def pep_instance_id(self) -> str: ...

    def check(
        self, sealed: object, *, action_hash: str, request_hash: str, access_epoch: int
    ) -> CheckAnswer: ...

    def send(
        self, receipt: Mapping[str, object], mark: object, sealed: object, *, begin_only: bool
    ) -> Attempt: ...


class ApprovalUses:
    """How often each ExactApproval was used, and which are withdrawn. ``claim`` counts
    a use only while the approval has one left, atomically."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._uses: dict[str, int] = {}
        self._revoked: set[str] = set()

    def uses(self, approval_id: str) -> int:
        with self._lock:
            return self._uses.get(approval_id, 0)

    def revoked(self, approval_id: str) -> bool:
        with self._lock:
            return approval_id in self._revoked

    def revoke(self, approval_id: str) -> None:
        with self._lock:
            self._revoked.add(approval_id)

    def claim(self, approval_id: str, max_uses: int) -> bool:
        with self._lock:
            used = self._uses.get(approval_id, 0)
            if used >= max_uses or approval_id in self._revoked:
                return False
            self._uses[approval_id] = used + 1
            return True

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._uses)


# ------------------------------------------------------------------ one call's record


@dataclass(frozen=True)
class CallOutcome:
    """Where a call ended. ``stage`` is ``SENT`` when the request was fully written,
    ``STARTED`` when it was begun and left partly written (``begin_only``), else the
    stage that refused or ended it."""

    stage: str
    reason: str
    order: RequestStep | None
    call_id: str = ""
    alloc_id: str = ""
    max_cost: int = 0
    receipt_id: str = ""
    attempt: Attempt | None = None

    @property
    def sent(self) -> bool:
        return self.stage == "SENT"


_HELD, _GIVEN_BACK, _UNKNOWN, _DONE = "HELD", "GIVEN_BACK", "UNKNOWN", "DONE"


@dataclass
class _Call:
    call_id: str
    alloc_id: str
    max_cost: int
    pending: int
    state: str = _HELD
    attempt: Attempt | None = None


@dataclass(frozen=True)
class _Ready:
    call: _Call
    pep: PepPort
    sealed: object
    request_hash: str
    approved_action: str  # bare hex, as the seal and the PEP take it
    action: str  # the epoch-bound action the approval is checked against


def _own_first_start(head: SignedEntry, ledger: SpendLedger) -> bool:
    """The ledger's only record is the ``FIRST_START`` of this handle's own start: an
    opening that failed after the record was written (the store's answer was lost) is
    tried again; ``record_first_start`` then finds the record, and refuses when an
    entrance already opened on it."""
    body = head.body
    return isinstance(body, FirstStartRecord) and body.start_id == ledger.start.start_id


class SendEntrance:
    """One started P1's entrance for calls. See the module text for the order."""

    def __init__(
        self,
        *,
        start: FirstStart | RestoreApplication,
        ledger: SpendLedger,
        bindings: BindingBook,
        call_gate: CallGate,
        revocations: RevocationBook,
        uses: ApprovalUses,
        approval_key: SecretKey,
        tenant_id: str,
        max_approval_ttl_ms: int,
        owner_epoch: int,
        access_epoch: int,
        sealer: Sealer,
        sag: SagSettings,
        records: RequestRecordStore,
        wall: WallClock,
        mono: MonoClock,
        call_seconds: float,
        receipt_signer: ReceiptSigner,
        after_charge: Callable[[], object] | None = None,
    ) -> None:
        if type(start) is FirstStart:
            if ledger.after_restart:
                raise EntranceRefusedError("LEDGER_AFTER_RESTART")
            head = ledger.state().head_entry
            if head is not None and not _own_first_start(head, ledger):
                raise EntranceRefusedError("LEDGER_NOT_EMPTY")
        elif type(start) is RestoreApplication:
            # G15: the handle of a restored P1 is one that holds spending back by itself
            # until the application is recorded
            if not ledger.after_restart:
                raise EntranceRefusedError("LEDGER_NOT_AFTER_RESTART")
            start.bound_to(ledger=ledger, bindings=bindings)
        else:
            raise EntranceRefusedError("START_MARK_REQUIRED")
        if type(call_seconds) not in (int, float) or not call_seconds > 0:
            raise ValueError("BAD_CALL_SECONDS")
        # G15: the Receipt's mark names the ledger, and is made by a signer handed in here
        if ledger.ledger_id is None:
            raise EntranceRefusedError("LEDGER_ID_REQUIRED")
        generation = getattr(receipt_signer, "key_generation", None)
        if type(generation) is not int or not callable(getattr(receipt_signer, "sign", None)):
            raise TypeError("ReceiptSigner")
        self._prefix = f"call-w{start.witness_head}"
        # A blocked restore opens an entrance that never passes a call (RESTORE); for
        # every other start the first id must be new to the ledger.
        blocked = type(start) is RestoreApplication and bool(start.blocked)
        if not blocked and ledger.state().call_hold_settled(f"{self._prefix}-1") is not None:
            raise EntranceRefusedError("CALL_IDS_TAKEN")
        start.claim_entrance()
        if type(start) is FirstStart:
            # G16: the ledger records that a first start took it; it does so once
            try:
                ledger.record_first_start()
            except SpendRefusedError as exc:
                raise EntranceRefusedError(exc.reason) from exc
        self._start = start
        self._ledger = ledger
        self._bindings = bindings
        self._call_gate = call_gate
        self._revocations = revocations
        self._uses = uses
        self._approval_key = approval_key
        self._tenant_id = tenant_id
        self._max_approval_ttl_ms = max_approval_ttl_ms
        self._owner_epoch = owner_epoch
        self._access_epoch = access_epoch
        self._sealer = sealer
        self._sag = sag
        self._records = records
        self._wall = wall
        self._mono = mono
        self._call_seconds = float(call_seconds)
        self._receipt_signer = receipt_signer
        self._ledger_id = ledger.ledger_id
        self._after_charge = after_charge
        self._lock = threading.RLock()
        self._serial = 0
        self._calls: dict[str, _Call] = {}
        self._pep: PepPort | None = None

    # ------------------------------------------------------------ the PEP

    def use_pep(self, pep: PepPort) -> None:
        """Attach the PEP instance calls go to from now on (a new instance replaces
        the last; a call in flight keeps the one it started with)."""
        with self._lock:
            self._pep = pep

    @property
    def owner_epoch(self) -> int:
        return self._owner_epoch

    @property
    def stopped(self) -> str | None:
        """G18: why the entrance passes no call any more (a write that failed), or None.
        It is its ledger handle's stop."""
        return self._ledger.spending_stopped

    def _stop(self, reason: str) -> None:
        self._ledger.stop_spending(reason)

    def check_start(self) -> None:
        """Asked before a Run is started or anything else is spent on this ledger:
        raises ``RestoreRefusedError`` while the entrance's start does not admit it (a
        restore that is blocked, stopped, or of another ledger)."""
        if type(self._start) is RestoreApplication:
            self._start.admits(ledger=self._ledger, bindings=self._bindings)

    def approved_action(self, destination_id: str, request_hash: str, max_cost: int) -> str:
        """The action hash an ExactApproval for this call is signed with at this
        entrance's owner epoch."""
        return epoch_bound_action(
            call_action(destination_id, request_hash, max_cost), self._owner_epoch
        )

    # ------------------------------------------------------------ one call

    def call(
        self,
        run_id: str,
        signed: SignedApproval,
        *,
        alloc_id: str,
        destination_id: str,
        method: str,
        path: str,
        body: bytes,
        labels: frozenset[Label],
        max_cost: int,
        query: _Pairs = (),
        headers: _Pairs = (),
        content_type: str | None = None,
        begin_only: bool = False,
    ) -> CallOutcome:
        order = RequestRecordOrder()

        def end(stage: str, reason: str, call: _Call | None = None) -> CallOutcome:
            return CallOutcome(
                stage,
                reason,
                order.state,
                call_id="" if call is None else call.call_id,
                alloc_id=alloc_id,
                max_cost=max_cost,
            )

        with self._lock:
            ready = self._to_the_hold(
                order,
                end,
                run_id,
                signed,
                alloc_id=alloc_id,
                destination_id=destination_id,
                method=method,
                path=path,
                query=query,
                headers=headers,
                body=body,
                content_type=content_type,
                labels=labels,
                max_cost=max_cost,
            )
        if isinstance(ready, CallOutcome):
            return ready
        call = ready.call
        handed = False
        try:
            answer = ready.pep.check(
                ready.sealed,
                action_hash=ready.approved_action,
                request_hash=ready.request_hash,
                access_epoch=self._access_epoch,
            )
            if answer.mark is None or answer.refused is not None:
                self._give_back(call)
                return end("EGRESS", answer.refused or "NO_MARK", call)
            order.advance(RequestStep.EGRESS_CHECKED)
            self._records.store(
                RequestRecord(
                    request_hash=ready.request_hash,
                    run_id=run_id,
                    call_id=call.call_id,
                    destination_id=destination_id,
                )
            )
            order.advance(RequestStep.RECORD_STORED)
            with self._lock:
                permit = self._permit(ready, signed, destination_id)
            if isinstance(permit, tuple):
                self._give_back(call)
                return end(permit[0], permit[1], call)
            order.advance(RequestStep.PERMIT_CONSUMED)
            handed = True
            attempt = ready.pep.send(permit, answer.mark, ready.sealed, begin_only=begin_only)
        except BaseException:
            # Before the send nothing can have left: the hold goes back, then the fault
            # is raised again. Out of the send itself nothing is known: the hold stays.
            if not handed:
                self._give_back(call)
            raise
        return self._after_send(order, call, attempt, str(permit["receipt_id"]))

    def _to_the_hold(
        self,
        order: RequestRecordOrder,
        end: Callable[[str, str], CallOutcome],
        run_id: str,
        signed: SignedApproval,
        *,
        alloc_id: str,
        destination_id: str,
        method: str,
        path: str,
        query: _Pairs,
        headers: _Pairs,
        body: bytes,
        content_type: str | None,
        labels: frozenset[Label],
        max_cost: int,
    ) -> CallOutcome | _Ready:
        stopped = self.stopped
        if stopped is not None:  # G18: before anything is asked or built
            return end("STOPPED", stopped)
        try:
            self.check_start()
        except RestoreRefusedError as exc:
            return end("RESTORE", exc.reason)
        pep = self._pep
        if pep is None:
            return end("PEP", "NO_PEP")
        try:
            binding = self._bindings.check_call(run_id, current_epoch=self._owner_epoch)
        except SpendRefusedError as exc:
            return end("BINDING", exc.reason)
        except BaseException:
            self._stop("BOOK_UNAVAILABLE")  # G18: the book cannot answer (it stopped)
            raise
        view = self._ledger.state().allocation(alloc_id)
        if view is not None and (view.run_id != run_id or view.run_plan_id != binding.run_plan_id):
            return end("BINDING", "ALLOCATION_OF_ANOTHER_RUN")
        try:
            window = self._call_gate.check(timedelta(seconds=self._call_seconds))
        except SpendRefusedError as exc:
            return end("MONTH", exc.reason)
        built = self._sealer.build(
            destination_id=destination_id,
            method=method,
            path=path,
            query=query,
            headers=headers,
            body=body,
            content_type=content_type,
        )
        if built.refused is not None:
            return end("BUILD", built.refused)
        order.advance(RequestStep.BUILT)
        sag = self._sag
        try:
            admit(
                StoreRequest(
                    target=Target.REQUEST_RECORD,
                    form=Form.BODY,
                    data=built.body,
                    head=request_head(
                        method=built.method,
                        path=built.path,
                        query=built.query,
                        headers=built.headers,
                    ),
                    labels=labels,
                    encryption_key_id=sag.record.encryption_key_id,
                    lineage_ref=sag.record.lineage_ref,
                    retention_days=sag.record.retention_days,
                    profile=sag.record.profile,
                ),
                scanner=sag.scanner,
                limits=sag.limits,
                audit_key=sag.audit_key,
                audit=sag.audit,
            )
        except SagRefusedError as exc:
            order.sag_refused()
            return end("SAG", exc.reasons[0])
        order.advance(RequestStep.SAG_ADMITTED)
        action = self.approved_action(destination_id, built.request_hash, max_cost)
        refusal = self._approval_refusal(signed, action)
        if refusal is not None:
            return end("APPROVAL", refusal)
        approved_action = action.removeprefix("sha256:")
        sealed = self._sealer.seal(
            built, labels=frozenset(label.value for label in labels), action_hash=approved_action
        )
        self._serial += 1
        call_id = f"{self._prefix}-{self._serial}"
        try:
            self._ledger.hold_call(
                alloc_id=alloc_id, hold_id=call_id, month=window.month, amount=max_cost
            )
        except SpendRefusedError as exc:
            if exc.reason == "SPENDING_STOPPED":
                return end("STOPPED", self.stopped or exc.reason)
            return end("HOLD", exc.reason)
        except SpendStoreError:
            self._stop("HOLD_NOT_WRITTEN")  # G18 (the handle stopped itself if it wrote)
            raise
        except SpendConflictError:
            # G16: the id is held by a record with other content: not this call's hold
            return end("HOLD", "HOLD_ID_CONFLICT")
        call = _Call(call_id=call_id, alloc_id=alloc_id, max_cost=max_cost, pending=max_cost)
        self._calls[call_id] = call
        return _Ready(
            call=call,
            pep=pep,
            sealed=sealed,
            request_hash=built.request_hash,
            approved_action=approved_action,
            action=action,
        )

    def _approval_refusal(self, signed: SignedApproval, action: str) -> str | None:
        """The ExactApproval's own check, with the uses counted so far."""
        approval_id = signed.approval.approval_id
        try:
            check_approval(
                signed,
                key=self._approval_key,
                action_hash=action,
                tenant_id=self._tenant_id,
                now_ms=int(self._wall.now().timestamp() * 1000),
                max_ttl_ms=self._max_approval_ttl_ms,
                uses=self._uses.uses(approval_id),
                revoked=self._uses.revoked(approval_id),
            )
        except ApprovalRejectedError as exc:
            return str(exc.reasons[0])
        return None

    def _permit(
        self, ready: _Ready, signed: SignedApproval, destination_id: str
    ) -> dict[str, object] | tuple[str, str]:
        """The permit step: the scope's revocation, the approval once more, its use
        counted, the Receipt's fields and P1's mark over them (G15). Run under the
        entrance's lock."""
        try:
            gen = self._revocations.check_issue(egress_scope(destination_id))
        except RevocationRefusedError as exc:
            return "PERMIT", exc.reason
        refusal = self._approval_refusal(signed, ready.action)
        if refusal is not None:
            return "APPROVAL", refusal
        exact = signed.approval
        try:
            claimed = self._uses.claim(exact.approval_id, exact.max_uses)
        except BaseException:
            self._stop("USE_NOT_WRITTEN")  # G18
            raise
        if not claimed:
            return "APPROVAL", "USED"
        call_id = ready.call.call_id
        now_mono = self._mono.now()
        left_s = (exact.expires_at_ms - int(self._wall.now().timestamp() * 1000)) / 1000
        receipt: dict[str, object] = {
            "receipt_id": f"rcpt-{call_id}",
            "permit_id": f"permit-{call_id}",
            "attempt_id": f"att-{call_id}",
            "pep_instance_id": str(ready.pep.pep_instance_id),
            "revocation_gen": gen,
            "expires_mono": float(now_mono + self._call_seconds),
            "approval_expires_mono": float(now_mono + left_s),
            "request_hash": str(ready.request_hash),
            "destination_id": str(destination_id),
            # G15: what the mark also binds (plain values: an id type becomes its text)
            "hold_id": call_id,
            "approval_id": str(exact.approval_id),
            "owner_epoch": self._owner_epoch,
            "ledger_id": str(self._ledger_id),
            "nonce": secrets.token_hex(16),
            "key_generation": self._receipt_signer.key_generation,
        }
        # the only place a Receipt is signed: the hold stands, the approval's use is
        # counted, the SAG and the PEP's EgressCheck passed
        receipt["mac"] = self._receipt_signer.sign(receipt_message(receipt))
        return receipt

    def _after_send(
        self, order: RequestRecordOrder, call: _Call, attempt: Attempt, receipt_id: str
    ) -> CallOutcome:
        call.attempt = attempt
        if (attempt.written or attempt.unfinished) and not attempt.inspected:
            # a PEP that began to send without the last look: the hold stays
            raise EntranceRefusedError("NOT_INSPECTED")
        if attempt.inspected:
            order.advance(RequestStep.INSPECTED)
        if attempt.written:
            order.advance(RequestStep.SENT)
            stage = "SENT"
        elif attempt.unfinished:
            stage = "STARTED"
        elif attempt.nothing_sent:
            self._give_back(call)
            stage = attempt.refused_at or "GATE"
        else:
            self._record_unknown(call)
            stage = "GATE"
        return CallOutcome(
            stage=stage,
            reason=attempt.reason or "",
            order=order.state,
            call_id=call.call_id,
            alloc_id=call.alloc_id,
            max_cost=call.max_cost,
            receipt_id=receipt_id,
            attempt=attempt,
        )

    # ------------------------------------------------------------ the ledger's side of a call

    def _charge(self, call: _Call, *, confirmed: int, pending: int, phase: str) -> None:
        """A CHARGE carries the allocation's sums, not a difference: this call's part
        of the pending sum is replaced by ``pending`` and ``confirmed`` is added."""
        with self._lock:
            try:
                view = self._ledger.state().allocation(call.alloc_id)
                if view is None:
                    raise EntranceRefusedError("UNKNOWN_CALL")
                self._ledger.charge(
                    alloc_id=call.alloc_id,
                    charge_id=f"charge-{call.call_id}-{phase}",
                    actual_confirmed=view.actual_confirmed + confirmed,
                    pending_unknown=view.pending_unknown - call.pending + pending,
                )
            except (EntranceRefusedError, SpendRefusedError, SpendConflictError):
                raise  # refused: nothing was written
            except BaseException:
                self._stop("CHARGE_NOT_WRITTEN")  # G18
                raise
            call.pending = pending
            if self._after_charge is not None:
                try:
                    self._after_charge()
                except BaseException:
                    self._stop("MARK_NOT_WRITTEN")  # G18: P1's mark of the witness head
                    raise

    def _give_back(self, call: _Call) -> None:
        with self._lock:
            if call.state != _HELD:
                return
            self._charge(call, confirmed=0, pending=0, phase="not-sent")
            call.state = _GIVEN_BACK

    def _record_unknown(self, call: _Call) -> None:
        with self._lock:
            self._charge(call, confirmed=0, pending=call.max_cost, phase="unknown")
            call.state = _UNKNOWN

    def _call_of(self, outcome: CallOutcome) -> _Call:
        call = self._calls.get(outcome.call_id)
        if call is None:
            raise EntranceRefusedError("UNKNOWN_CALL")
        return call

    def answer(self, outcome: CallOutcome, *, actual: int) -> None:
        """The answer came: the attempt is completed and its real cost is charged."""
        if type(actual) is not int or actual < 0:
            raise EntranceRefusedError("BAD_COST")
        with self._lock:
            call = self._call_of(outcome)
            if call.state != _HELD or call.attempt is None:
                raise EntranceRefusedError("CALL_NOT_OPEN")
            if not call.attempt.written:
                # G16: the request was only begun; there is no answer to complete
                raise EntranceRefusedError("CALL_NOT_SENT")
            call.attempt.complete()
            self._charge(call, confirmed=actual, pending=0, phase="done")
            call.state = _DONE

    def answer_lost(self, outcome: CallOutcome) -> None:
        """No answer can be read, or the attempt ended while it was being written. If
        nothing left the host the hold is given back; otherwise the call is unknown
        and its largest cost stays held. Asking again changes nothing."""
        with self._lock:
            call = self._call_of(outcome)
            if call.state in (_UNKNOWN, _GIVEN_BACK):
                return
            if call.state != _HELD or call.attempt is None:
                raise EntranceRefusedError("CALL_NOT_OPEN")
            if call.attempt.nothing_sent:
                self._give_back(call)
                return
            if call.attempt.written:
                call.attempt.receive_failed()
            self._record_unknown(call)

    def reconcile(self, outcome: CallOutcome, *, actual: int) -> None:
        """Later the real cost of an unknown call is learned: pending becomes confirmed."""
        if type(actual) is not int or actual < 0:
            raise EntranceRefusedError("BAD_COST")
        with self._lock:
            call = self._call_of(outcome)
            if call.state != _UNKNOWN:
                raise EntranceRefusedError("CALL_NOT_UNKNOWN")
            self._charge(call, confirmed=actual, pending=0, phase="reconciled")
            call.state = _DONE
