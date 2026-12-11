"""The send gate of the Egress Gateway (PEP P3): E 3.2, 3.4, 30.1, 30.3 and 35.

One read-write lock orders sending against revocation. A send holds the read
lock briefly: once to claim the Receipt (CAS, once), check it and start the first
call, then again for every write (35.4). Revocation holds the write lock: it
raises the generation, revokes the issued and claimed Receipts and closes
connections whose request is not fully written (a failed close is reported in
the acknowledgement), and acknowledges only after releasing the lock. So no
operation that had not started when revocation took the lock starts after the
acknowledgement (E 3.2). A waiting revocation stops new readers
from entering, so it is not starved.

States (E 3.1, 35.2): DISPATCH_STARTED is recorded before the first call that may
start external communication (``Transport.open``); REQUEST_SENT_POSSIBLY once the
OS has accepted one byte. A failure is FAILED_DEFINITE only when no byte can have
left: a failed open, or a failed write before any accepted byte that the adapter
says sent nothing (G06c). Every other failure, and any exception outside the
transport's contract, is OUTCOME_UNKNOWN. Nothing is retried automatically (30.3).

An attempt_id is unique in the gate (G06c): a second Receipt with one already
accepted is refused. The gate keeps every started dispatch in a list, so a
revocation closes each open connection and lists each attempt, one entry per
dispatch. A PEP instance id is claimed once from the instance registry, so a
restarted gate under the same id cannot send an old Receipt again.

A stop works like a revocation (G06d): ``stop`` holds the write lock, sets the stop,
closes the connections whose request is not fully written and acknowledges, after
releasing the lock, every attempt that reached DISPATCH_STARTED. No write that had
not started when the stop took the lock starts after its acknowledgement.
``resume`` lifts the stop, also under the write lock. The Lease ends by time and is
checked before every write.

What is sent (G12; C1 9.2 (1), C2 5.6): a Receipt names the request it was issued for
(``request_hash``, the keyed hash of the CanonicalRequest) and its destination. The
gate takes the sealed request, not bytes. Inside the gate, after the claim, it
computes the hash again from the request it is about to send, before any credential
goes in, and compares it with the Receipt's (and with the seal's own); the request's
destination must be the Receipt's. Then the gate itself builds the bytes under the
destination's rules (``build_http11``; the credential goes in at its registered place
only) and opens the Receipt's destination. A request that fails any of this is not
sent and its Receipt is spent (``NOT_DISPATCHED``). There is no entrance that takes
bytes or a destination from the caller.

What is hashed is what is sent (G13, review P135 #2): before the claim the gate copies
the request and the credential into objects of its own, value by value, and takes a
value only when it is of the exact type (``str``, ``bytes``, ``int``, a tuple of pairs
of ``str``); a subclass (which can answer the hash and the build differently) or any
other type is ``BAD_REQUEST`` and the Receipt stays as it was. The hash is computed
from that copy and the bytes are built from the same copy: nothing the caller holds
is read after it.

The last look (G14): a gate built with ``inspect`` (the Final Egress Inspector's check)
runs it inside ``begin``, after the hash matched and before the bytes are built, on the
gate's own copy: the object that was hashed, inspected and sent is one. A refusal ends
the attempt before dispatch (``refused_at`` is ``INSPECT``) and spends the Receipt; no
caller can send through such a gate without the inspection. ``Dispatch.inspected`` says
that the inspection passed, ``Dispatch.nothing_sent`` that the attempt ended with
nothing having left the host.
"""

from __future__ import annotations

import hmac
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from agent_core_egress.destination import DestinationRegistry
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.request import (
    MIN_KEY_BYTES,
    CanonicalRequest,
    Credential,
    Hex64,
    SealedRequest,
    build_http11,
    request_hash,
)
from agent_core_egress.transport import (
    Connection,
    Transport,
    TransportFailedError,
    TransportWouldBlockError,
)

# E 3.4: provisional send Lease, TTL 3 seconds, renewed every second.
MAX_LEASE_TTL = 3.0
VERIFIED_RETRY_SAFE = "verified_retry_safe"

_Id = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128)]
_Mono = Annotated[float, Field(strict=True, allow_inf_nan=False)]


class MonotonicClock(Protocol):
    """Seconds on a monotonic clock (G01 designer decision 6: injected)."""

    def now(self) -> float: ...


class PepInstanceRegistry(Protocol):
    """Where PEP instance ids are claimed (G06c). ``claim`` returns True only the first
    time an id is claimed; its store must outlive the process (an integration item)."""

    def claim(self, pep_instance_id: str) -> object: ...


class ReceiptState(StrEnum):
    ISSUED = "ISSUED"
    CLAIMED = "CLAIMED"
    USED = "USED"
    REVOKED = "REVOKED"
    NOT_DISPATCHED = "NOT_DISPATCHED"


class AttemptState(StrEnum):
    DISPATCH_AUTHORIZED = "DISPATCH_AUTHORIZED"
    DISPATCH_STARTED = "DISPATCH_STARTED"
    REQUEST_SENT_POSSIBLY = "REQUEST_SENT_POSSIBLY"
    COMPLETED = "COMPLETED"
    FAILED_DEFINITE = "FAILED_DEFINITE"
    OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"
    ABORTED_BEFORE_DISPATCH = "ABORTED_BEFORE_DISPATCH"


_NOTHING_SENT = frozenset({AttemptState.ABORTED_BEFORE_DISPATCH, AttemptState.FAILED_DEFINITE})
_TERMINAL = frozenset(
    {
        AttemptState.COMPLETED,
        AttemptState.FAILED_DEFINITE,
        AttemptState.OUTCOME_UNKNOWN,
        AttemptState.ABORTED_BEFORE_DISPATCH,
    }
)


class Receipt(BaseModel):
    """Issued by P1's consumption transaction (E 3.3). The expiries are seconds on
    this PEP's monotonic clock. ``request_hash`` and ``destination_id`` (G12) name the
    one request it lets out: the keyed hash of its CanonicalRequest and where it goes."""

    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)

    receipt_id: _Id
    permit_id: _Id
    attempt_id: _Id
    pep_instance_id: _Id
    revocation_gen: Annotated[int, Field(strict=True, ge=0)]
    expires_mono: _Mono
    approval_expires_mono: _Mono
    request_hash: Hex64
    destination_id: _Id


@dataclass(frozen=True)
class Ack:
    """The acknowledgement of a revocation or a stop. ``started_before`` lists the
    attempts that reached DISPATCH_STARTED under an older generation (a revocation)
    or at all (a stop, G06d): they go to reconciliation (E 3.2). ``close_failed``
    lists those whose connection did not close. Both have one entry per started
    dispatch (G06c)."""

    revocation_gen: int
    started_before: tuple[str, ...]
    close_failed: tuple[str, ...] = ()


def may_retry_automatically(
    *,
    declares_no_billing_or_side_effects: bool,
    external_guarantee: str,
    budget_reservable: bool,
    is_model_call: bool,
) -> bool:
    """E 30.3: all three conditions, and never a model call (it is billed)."""
    if is_model_call:
        return False
    return (
        declares_no_billing_or_side_effects
        and external_guarantee == VERIFIED_RETRY_SAFE
        and budget_reservable
    )


class _RWLock:
    """Readers share, a writer is alone; a waiting writer blocks new readers."""

    def __init__(
        self, on_read_wait: Callable[[], object] | None, on_write_wait: Callable[[], object] | None
    ) -> None:
        self._cond = threading.Condition()
        self._readers = 0
        self._writer = False
        self._waiting_writers = 0
        self._on_read_wait = on_read_wait
        self._on_write_wait = on_write_wait

    @contextmanager
    def read(self) -> Iterator[None]:
        with self._cond:
            while self._writer or self._waiting_writers:
                if self._on_read_wait is not None:
                    self._on_read_wait()
                self._cond.wait()
            self._readers += 1
        try:
            yield
        finally:
            with self._cond:
                self._readers -= 1
                if self._readers == 0:
                    self._cond.notify_all()

    @contextmanager
    def write(self) -> Iterator[None]:
        with self._cond:
            self._waiting_writers += 1
            if self._on_write_wait is not None:
                self._on_write_wait()
            while self._writer or self._readers:
                self._cond.wait()
            self._waiting_writers -= 1
            self._writer = True
        try:
            yield
        finally:
            with self._cond:
                self._writer = False
                self._cond.notify_all()


class Dispatch:
    """One attempt inside the gate. ``step`` makes one write, after the gate check."""

    def __init__(self, gate: SendGate, receipt: Receipt | None, receipt_id: str, wire: bytes):
        self._gate = gate
        self.receipt = receipt
        self.receipt_id = receipt_id
        self.attempt_id = receipt.attempt_id if receipt is not None else ""
        self._wire = wire
        self.state = AttemptState.DISPATCH_AUTHORIZED
        self.reason: str | None = None
        self.bytes_sent = 0
        self.write_calls = 0
        self.connection: Connection | None = None
        self.close_failed = False
        self.error: BaseException | None = None
        self.close_error: BaseException | None = None
        # G14: who ended the attempt before dispatch (``GATE`` or ``INSPECT``; ``EGRESS``
        # is set by the PEP's entrance), and whether the gate's inspection passed
        self.refused_at: str | None = None
        self.inspected = False

    @property
    def nothing_sent(self) -> bool:
        """The attempt ended and nothing left the host (G14): the call's hold may be
        given back. Unknown, started and completed attempts are not this."""
        return self.state in _NOTHING_SENT

    @property
    def written(self) -> bool:
        return self.bytes_sent == len(self._wire) and self.state is (
            AttemptState.REQUEST_SENT_POSSIBLY
        )

    @property
    def unfinished(self) -> bool:
        return self.state not in _TERMINAL and not self.written

    def _end(self, reason: str, *, nothing_sent: bool = True) -> None:
        """Classify, then close: definite only when no byte was accepted and nothing
        else can have left (``nothing_sent``); otherwise unknown. A failed close of any
        kind is recorded (``close_failed``, ``close_error``), not hidden."""
        definite = self.bytes_sent == 0 and nothing_sent
        self.state = AttemptState.FAILED_DEFINITE if definite else AttemptState.OUTCOME_UNKNOWN
        self.reason = reason
        if self.connection is not None:
            try:
                self.connection.close()
            except Exception as exc:  # noqa: BLE001 - any failed close is reported in the ack
                self.close_failed = True
                self.close_error = exc

    def _transport_error(self, exc: BaseException) -> None:
        """An exception outside the transport's contract: keep it, end as unknown."""
        self.error = exc
        self._end("TRANSPORT_ERROR", nothing_sent=False)

    def step(self) -> bool:
        """One write. True when the request is fully written or the attempt ended."""
        with self._gate._lock.read():
            receipt, connection = self.receipt, self.connection
            if not self.unfinished or receipt is None or connection is None:
                return True
            problem = self._gate._problem(receipt, generation=True)
            if problem is not None:
                self._end(problem)
                return True
            self.write_calls += 1
            if self.write_calls > self._gate._max_write_calls:
                self._end("WRITE_LIMIT")
                return True
            try:
                accepted = connection.write(self._wire[self.bytes_sent :])
            except TransportWouldBlockError:
                return False
            except TransportFailedError as exc:
                self._end("WRITE_FAILED", nothing_sent=exc.nothing_sent is True)
                return True
            except Exception as exc:  # noqa: BLE001 - kept in ``error``; the attempt ends unknown
                self._transport_error(exc)
                return True
            except BaseException as exc:
                self._transport_error(exc)
                raise
            if accepted > 0:
                self.bytes_sent += accepted
                self.state = AttemptState.REQUEST_SENT_POSSIBLY
            return self.written

    def complete(self) -> None:
        if not self.written:
            raise EgressRefusedError("NOT_WRITTEN")
        self.state = AttemptState.COMPLETED

    def receive_failed(self) -> None:
        if not self.written:
            raise EgressRefusedError("NOT_WRITTEN")
        self.state = AttemptState.OUTCOME_UNKNOWN
        self.reason = "RECEIVE_FAILED"


class SendGate:
    def __init__(
        self,
        *,
        pep_instance_id: str,
        revocation_gen: int,
        clock: MonotonicClock,
        transport: Transport,
        margin: float,
        instances: PepInstanceRegistry,
        registry: DestinationRegistry,
        key: bytes,
        max_write_calls: int = 64,
        on_read_wait: Callable[[], object] | None = None,
        on_write_wait: Callable[[], object] | None = None,
        inspect: Callable[[CanonicalRequest], object] | None = None,
    ) -> None:
        if margin < 0:
            raise ValueError("NEGATIVE_MARGIN")
        if type(key) is not bytes or len(key) < MIN_KEY_BYTES:
            raise ValueError("KEY_TOO_SHORT")
        if instances.claim(pep_instance_id) is not True:
            raise EgressRefusedError("PEP_INSTANCE_REUSED")
        self._pep = pep_instance_id
        self._gen = revocation_gen
        self._clock = clock
        self._transport = transport
        self._margin = margin
        self._registry = registry
        self._key = key  # the request-hash key (C2 6.2: P3 holds a copy to verify)
        self._max_write_calls = max_write_calls
        self._inspect = inspect  # G14: the last look, on the gate's own copy
        self._lock = _RWLock(on_read_wait, on_write_wait)
        self._table = threading.Lock()  # the receipt table's CAS
        self._receipts: dict[str, Receipt] = {}
        self._states: dict[str, ReceiptState] = {}
        self._attempts: set[str] = set()
        self._started: list[Dispatch] = []  # every started dispatch, in order
        self._by_attempt: dict[str, Dispatch] = {}
        self._lease_until: float | None = None
        self._stopped = False

    @property
    def revocation_gen(self) -> int:
        return self._gen

    # ------------------------------------------------------------ P1's inputs

    def accept_receipt(self, receipt: Receipt) -> None:
        with self._table:
            if receipt.receipt_id in self._receipts:
                raise EgressRefusedError("RECEIPT_EXISTS")
            if receipt.attempt_id in self._attempts:
                raise EgressRefusedError("ATTEMPT_EXISTS")
            self._attempts.add(receipt.attempt_id)
            self._receipts[receipt.receipt_id] = receipt
            self._states[receipt.receipt_id] = ReceiptState.ISSUED

    def receipt_state(self, receipt_id: str) -> ReceiptState:
        return self._states[receipt_id]

    def dispatch(self, attempt_id: str) -> Dispatch:
        return self._by_attempt[attempt_id]

    def grant_lease(self, ttl: float) -> None:
        """Grant or renew the send Lease: valid until now + ttl (E 3.4)."""
        if not 0 < ttl <= MAX_LEASE_TTL:
            raise ValueError("LEASE_TTL_OUT_OF_RANGE")
        self._lease_until = self._clock.now() + ttl

    def stop(self) -> Ack:
        """Stop sending (G06d): under the write lock, as a revocation. The ack lists
        every attempt that reached DISPATCH_STARTED."""
        with self._lock.write():
            self._stopped = True
            failed = self._close_unfinished("STOPPED")
            started = tuple(d.attempt_id for d in self._started)
            gen = self._gen
        return Ack(revocation_gen=gen, started_before=started, close_failed=failed)

    def resume(self) -> None:
        """Lift the stop (G06d), under the write lock."""
        with self._lock.write():
            self._stopped = False

    def revoke(self, new_gen: int) -> Ack:
        """E 3.2 (revocation side) and 35.3."""
        with self._lock.write():
            if new_gen <= self._gen:
                raise EgressRefusedError("STALE_REVOCATION")
            self._gen = new_gen
            with self._table:
                for rid, state in self._states.items():
                    if state in (ReceiptState.ISSUED, ReceiptState.CLAIMED):
                        self._states[rid] = ReceiptState.REVOKED
            failed = self._close_unfinished("REVOKED")
            started = tuple(
                d.attempt_id
                for d in self._started
                if d.receipt is not None and d.receipt.revocation_gen < new_gen
            )
        return Ack(revocation_gen=new_gen, started_before=started, close_failed=failed)

    def _close_unfinished(self, reason: str) -> tuple[str, ...]:
        """End and close every started dispatch whose request is not fully written
        (the write lock is held). Returns the attempts whose close failed."""
        closed: list[Dispatch] = []
        for d in self._started:
            if d.unfinished and d.connection is not None:
                d._end(reason)
                closed.append(d)
        return tuple(d.attempt_id for d in closed if d.close_failed)

    # ------------------------------------------------------------ the send side

    def _problem(self, receipt: Receipt, *, generation: bool) -> str | None:
        if generation and receipt.revocation_gen != self._gen:
            return "REVOKED_GEN"
        now = self._clock.now()
        if not now + self._margin < min(receipt.expires_mono, receipt.approval_expires_mono):
            return "EXPIRED"
        if self._stopped:
            return "STOPPED"
        if self._lease_until is None or not now < self._lease_until:
            return "LEASE_EXPIRED"
        return None

    def _claim(self, receipt_id: str) -> Receipt | str:
        with self._table:
            receipt = self._receipts.get(receipt_id)
            if receipt is None:
                return "UNKNOWN_RECEIPT"
            if self._states[receipt_id] is not ReceiptState.ISSUED:
                return "RECEIPT_NOT_ISSUED"
            self._states[receipt_id] = ReceiptState.CLAIMED
            return receipt

    def _bytes_for(
        self,
        receipt: Receipt,
        request: CanonicalRequest,
        seal_hash: str,
        credential: Credential | None,
    ) -> bytes | tuple[str, str]:
        """G12: the bytes of the Receipt's request, built here, or who refuses it and
        why (``(GATE | INSPECT, reason)``). The hash is computed again from the request
        these bytes are built from, before the credential goes in (C1 9.2 (1)).
        ``request`` and ``credential`` are the gate's own copies (G13): the one object
        is hashed, inspected (G14) and built from."""
        if request.destination_id != receipt.destination_id:
            return "GATE", "DESTINATION_MISMATCH"
        computed = request_hash(request, self._key)
        named = hmac.compare_digest(computed, receipt.request_hash)
        if not (named and hmac.compare_digest(computed, seal_hash)):
            return "GATE", "REQUEST_MISMATCH"
        if self._inspect is not None:
            try:
                self._inspect(request)
            except EgressRefusedError as exc:
                return "INSPECT", exc.reason
        try:
            dest = self._registry.get(receipt.destination_id)
            return build_http11(dest, request, credential)
        except EgressRefusedError as exc:
            return "GATE", exc.reason

    def begin(
        self, receipt_id: str, sealed: SealedRequest, credential: Credential | None = None
    ) -> Dispatch:
        """E 3.2 (send side): claim, check, build the Receipt's request (G12), record
        DISPATCH_STARTED, start the first call. The gate takes a sealed request only
        (``BAD_REQUEST`` otherwise, before the claim), and works on its own copy of it,
        made of values of the exact types (G13)."""
        request, seal_hash = _own_request(sealed)
        own_credential = None if credential is None else _own_credential(credential)
        with self._lock.read():
            claimed = self._claim(receipt_id)
            if isinstance(claimed, str):
                d = Dispatch(self, None, receipt_id, b"")
                d.state, d.reason = AttemptState.ABORTED_BEFORE_DISPATCH, claimed
                d.refused_at = "GATE"
                return d
            problem: str | None = None
            refused_at = "GATE"
            wire = b""
            if claimed.pep_instance_id != self._pep:
                problem = "PEP_MISMATCH"
            if problem is None:
                problem = self._problem(claimed, generation=True)
            if problem is None:
                built = self._bytes_for(claimed, request, seal_hash, own_credential)
                if isinstance(built, tuple):
                    refused_at, problem = built
                else:
                    wire = built
            if problem is not None:
                with self._table:
                    self._states[receipt_id] = ReceiptState.NOT_DISPATCHED
                d = Dispatch(self, claimed, receipt_id, b"")
                d.state, d.reason = AttemptState.ABORTED_BEFORE_DISPATCH, problem
                d.refused_at = refused_at
                return d
            d = Dispatch(self, claimed, receipt_id, wire)
            d.inspected = self._inspect is not None
            with self._table:
                self._states[receipt_id] = ReceiptState.USED
            self._started.append(d)
            self._by_attempt.setdefault(d.attempt_id, d)
            d.state = AttemptState.DISPATCH_STARTED
            try:
                d.connection = self._transport.open(claimed.destination_id)
            except TransportFailedError:
                d.state, d.reason = AttemptState.FAILED_DEFINITE, "OPEN_FAILED"
            except Exception as exc:  # noqa: BLE001 - kept in ``error``; the attempt ends unknown
                d._transport_error(exc)
            except BaseException as exc:
                d._transport_error(exc)
                raise
            return d

    def send(
        self, receipt_id: str, sealed: SealedRequest, credential: Credential | None = None
    ) -> Dispatch:
        """Begin and write until done or ended. No automatic retry (E 30.3)."""
        d = self.begin(receipt_id, sealed, credential)
        while not d.step():
            pass
        return d


# ------------------------------------------------------------------ exact types (G13)


def _text(value: object) -> str:
    if type(value) is not str:
        raise EgressRefusedError("BAD_REQUEST")
    return value


def _pairs(value: object) -> tuple[tuple[str, str], ...]:
    if type(value) is not tuple:
        raise EgressRefusedError("BAD_REQUEST")
    out = []
    for pair in value:
        if type(pair) is not tuple or len(pair) != 2:
            raise EgressRefusedError("BAD_REQUEST")
        out.append((_text(pair[0]), _text(pair[1])))
    return tuple(out)


def _own_request(sealed: object) -> tuple[CanonicalRequest, str]:
    """The gate's own copy of the sealed request, and the seal's hash. Every value is
    of the exact type or the request is refused: a subclass of ``str`` or ``bytes`` may
    give one answer to the hash and another to the build."""
    if type(sealed) is not SealedRequest or type(sealed.request) is not CanonicalRequest:
        raise EgressRefusedError("BAD_REQUEST")
    request = sealed.request
    try:
        body, port = request.body, request.port
        optional = (request.content_type, request.content_encoding)
        if type(body) is not bytes or type(port) is not int:
            raise EgressRefusedError("BAD_REQUEST")
        own = CanonicalRequest(
            protocol=_text(request.protocol),  # type: ignore[arg-type]
            destination_id=_text(request.destination_id),
            scheme=_text(request.scheme),  # type: ignore[arg-type]
            host=_text(request.host),
            port=port,
            method=_text(request.method),
            path=_text(request.path),
            query=_pairs(request.query),
            headers=_pairs(request.headers),
            content_type=None if optional[0] is None else _text(optional[0]),
            content_encoding=None if optional[1] is None else _text(optional[1]),
            body=body,
        )
        return own, _text(sealed.request_hash)
    except (AttributeError, ValidationError):
        raise EgressRefusedError("BAD_REQUEST") from None


def _own_credential(credential: object) -> Credential:
    if type(credential) is not Credential:
        raise EgressRefusedError("BAD_REQUEST")
    return Credential(
        destination_id=_text(credential.destination_id), value=_text(credential.value)
    )
