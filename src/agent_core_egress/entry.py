"""The Gateway's one door (G14): EgressCheck, the last look and the send gate, in order.

Before G14 the three were parts a caller joined by hand: nothing stopped a caller from
handing a Receipt to the gate without EgressCheck, or from sending without the Final
Egress Inspector. ``PepEntrance`` is one PEP instance with its gate inside it. It has
two calls, in the order of C2 4.3:

``check``
    EgressCheck on the sealed request against the approved action and request, at the
    entrance's own time and against its own access epoch. A pass gives a ``Checked``
    mark, made here only and good for one send.

``send``
    takes a Receipt, the mark and the sealed request. The mark has to be this
    entrance's own, unused, and of the Receipt's request; EgressCheck is run again
    (time and the access epoch may have moved); only then the gate accepts the Receipt
    and sends. The gate was built with the inspector (``SendGate(inspect=...)``), so the
    last look happens inside the gate on the very copy that is sent.

The answers are values, not exceptions: a refusal of ``check`` is a ``CheckAnswer`` with
its reason, a refusal of ``send`` is an attempt that ended before dispatch with
``refused_at`` (``EGRESS``, ``INSPECT`` or ``GATE``) and its reason. Both calls take
plain objects and check their types themselves (they stand at a process boundary).

``RequestSealer`` is P1's half of the seal (C2 6.2: P1 seals with the request-hash key
and P3 verifies with its copy): it builds the canonical request, computes the keyed
hash and seals. It decides nothing about sending.

The Receipt carries P1's mark (G15). Before G15 the door took any Receipt of the right
form, so a caller holding the PEP's port could send without P1's stages (hold, approval,
SAG). Now ``send`` takes the Receipt as a mapping of the fields in ``RECEIPT_FIELDS``
plus ``mac``, and before anything else:

- the form: exactly those fields, each of its exact type (``BAD_RECEIPT``);
- the key generation is the verifier's (``RECEIPT_KEY_GENERATION``) and the mark over
  every field verifies (``RECEIPT_NOT_AUTHENTIC``);
- it names this PEP instance (``RECEIPT_OTHER_PEP``), this door's ledger
  (``RECEIPT_OTHER_LEDGER``) and an owner epoch not older than the door's
  (``RECEIPT_STALE_EPOCH``); an older revocation generation is the gate's refusal as
  before (``REVOKED_GEN``);
- its one-time number was not seen before by this instance (``RECEIPT_REPLAYED``). The
  number is spent by the first authentic presentation, whatever comes of it: a Receipt
  the door refused once cannot be brought again.

The door verifies and never signs. ``ReceiptVerifier`` is the port: ``key_generation``
and ``verify(message, mac)``. ``HmacReceiptVerifier`` is a test-grade verifier with a
shared key (handed in when the door is built, never written anywhere): whoever holds
that key could also make marks, so with HMAC the Gateway is trusted not to. A
signature scheme with a private key at P1 and a public key here fits the same port.
Where the real key lives and which scheme it is are the owner's decision.
``receipt_message`` is the byte form both sides agree on; P1 has its own copy of it
(the two packages do not import each other) and a test holds the two together.

What stays outside: the Supervisor's send Lease (``grant_lease``), stop and resume, and
the revocation (``revoke``) are given to the entrance by their owners. A caller that
holds the transport itself, or builds a gate of its own, is not stopped by this class.
"""

from __future__ import annotations

import hashlib
import hmac
import math
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from pydantic import ValidationError

from agent_core_egress.check import Approval, egress_check
from agent_core_egress.destination import DataLabel, DestinationRegistry
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.gate import (
    Ack,
    AttemptState,
    Dispatch,
    MonotonicClock,
    PepInstanceRegistry,
    Receipt,
    ReceiptState,
    SendGate,
)
from agent_core_egress.inspector import FinalEgressInspector
from agent_core_egress.request import (
    CanonicalRequest,
    Credential,
    SealedRequest,
    canonicalize,
    request_hash,
    seal,
)
from agent_core_egress.transport import Transport

__all__ = [
    "RECEIPT_FIELDS",
    "BuiltRequest",
    "CheckAnswer",
    "Checked",
    "HmacReceiptVerifier",
    "PepEntrance",
    "ReceiptVerifier",
    "RequestSealer",
    "receipt_message",
]

_Pairs = tuple[tuple[str, str], ...]
_MINT = object()  # only ``PepEntrance.check`` makes a ``Checked``


# ------------------------------------------------------------------ the Receipt's mark (G15)

_RECEIPT_DOMAIN = b"agent-core/send-receipt/v1"
# every field of a Receipt as P1 hands it over, in the order the mark covers them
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
_GATE_FIELDS = (
    "receipt_id",
    "permit_id",
    "attempt_id",
    "pep_instance_id",
    "revocation_gen",
    "expires_mono",
    "approval_expires_mono",
    "request_hash",
    "destination_id",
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


class ReceiptVerifier(Protocol):
    """The Gateway's half of the Receipt's mark: it verifies and cannot be asked to
    sign. ``key_generation`` is the number of the key it verifies for."""

    @property
    def key_generation(self) -> int: ...

    def verify(self, message: bytes, mac: str) -> bool: ...


class HmacReceiptVerifier:
    """Test-grade: HMAC-SHA-256 with a key shared with P1. The key is given here and
    kept in memory only. (A shared key can also make marks: see the module text.)"""

    __slots__ = ("_generation", "_key")

    def __init__(self, key: bytes, *, key_generation: int) -> None:
        if type(key) is not bytes or len(key) < _MIN_KEY:
            raise ValueError("RECEIPT_KEY_TOO_SHORT")
        if type(key_generation) is not int or key_generation < 0:
            raise ValueError("BAD_KEY_GENERATION")
        self._key = key
        self._generation = key_generation

    def __repr__(self) -> str:
        return f"HmacReceiptVerifier(key_generation={self._generation})"

    @property
    def key_generation(self) -> int:
        return self._generation

    def verify(self, message: bytes, mac: str) -> bool:
        if type(message) is not bytes or type(mac) is not str:
            return False
        try:
            given = mac.encode("ascii")  # a mark is hex; anything else is not one (G16)
        except UnicodeEncodeError:
            return False
        own = hmac.new(self._key, message, hashlib.sha256).hexdigest()
        return hmac.compare_digest(own.encode(), given)


# ------------------------------------------------------------------ P1's half: build and seal


@dataclass(frozen=True)
class BuiltRequest:
    """A canonical request with its keyed hash, or why it could not be built."""

    request: CanonicalRequest | None
    request_hash: str
    refused: str | None

    def _req(self) -> CanonicalRequest:
        if self.request is None:
            raise EgressRefusedError(self.refused or "NOT_BUILT")
        return self.request

    @property
    def destination_id(self) -> str:
        return self._req().destination_id

    @property
    def method(self) -> str:
        return self._req().method

    @property
    def path(self) -> str:
        return self._req().path

    @property
    def query(self) -> _Pairs:
        return self._req().query

    @property
    def headers(self) -> _Pairs:
        return self._req().headers

    @property
    def body(self) -> bytes:
        return self._req().body


class RequestSealer:
    """Builds and seals requests under the destinations' rules and the request-hash key."""

    def __init__(self, *, registry: DestinationRegistry, key: bytes) -> None:
        self._registry = registry
        self._key = key

    def build(
        self,
        *,
        destination_id: str,
        method: str,
        path: str,
        query: _Pairs = (),
        headers: _Pairs = (),
        body: bytes = b"",
        content_type: str | None = None,
    ) -> BuiltRequest:
        try:
            request = canonicalize(
                self._registry.get(destination_id),
                method=method,
                path=path,
                query=query,
                headers=headers,
                body=body,
                content_type=content_type,
            )
            return BuiltRequest(request, request_hash(request, self._key), None)
        except EgressRefusedError as exc:
            return BuiltRequest(None, "", exc.reason)

    def seal(self, built: object, *, labels: frozenset[str], action_hash: str) -> SealedRequest:
        """Seal a request this sealer built. The labels come as their values (the SAG
        and the Gateway each have a label enum of the same values); a value the Gateway
        does not know is refused."""
        if type(built) is not BuiltRequest or built.request is None:
            raise EgressRefusedError("NOT_BUILT")
        try:
            own = frozenset(DataLabel(value) for value in labels)
        except ValueError as exc:
            raise EgressRefusedError("UNKNOWN_LABEL") from exc
        return seal(built.request, labels=own, action_hash=action_hash, key=self._key)


# ------------------------------------------------------------------ the PEP's door


class Checked:
    """The mark of a passed EgressCheck: one request under one approved action, at one
    entrance. Made by ``PepEntrance.check`` only; good for one ``send``."""

    __slots__ = ("access_epoch", "action_hash", "content_refs", "request_hash")

    def __init__(
        self,
        mint: object,
        *,
        request_hash: str,
        action_hash: str,
        access_epoch: int,
        content_refs: frozenset[str],
    ) -> None:
        if mint is not _MINT:
            raise TypeError("a Checked mark is made by PepEntrance.check only")
        self.request_hash = request_hash
        self.action_hash = action_hash
        self.access_epoch = access_epoch
        self.content_refs = content_refs


@dataclass(frozen=True)
class CheckAnswer:
    """``check``'s answer: the mark, or the reason of the refusal."""

    mark: Checked | None
    refused: str | None


class PepEntrance:
    """One PEP instance: its registry, its inspector and its gate behind two calls."""

    def __init__(
        self,
        *,
        pep_instance_id: str,
        revocation_gen: int,
        access_epoch: int,
        clock: MonotonicClock,
        wall: Callable[[], datetime],
        transport: Transport,
        margin: float,
        instances: PepInstanceRegistry,
        registry: DestinationRegistry,
        key: bytes,
        inspector: FinalEgressInspector,
        credentials: Callable[[str], Credential | None],
        receipt_verifier: ReceiptVerifier,
        ledger_id: str,
        owner_epoch: int,
        denylist: frozenset[str] = frozenset(),
        max_write_calls: int = 64,
    ) -> None:
        if type(inspector) is not FinalEgressInspector:
            raise TypeError("FinalEgressInspector")
        if type(access_epoch) is not int or access_epoch < 0:
            raise ValueError("BAD_ACCESS_EPOCH")
        if type(owner_epoch) is not int or owner_epoch < 0:
            raise ValueError("BAD_OWNER_EPOCH")
        if type(ledger_id) is not str or not ledger_id:
            raise ValueError("BAD_LEDGER_ID")
        generation = getattr(receipt_verifier, "key_generation", None)
        if type(generation) is not int or not callable(getattr(receipt_verifier, "verify", None)):
            raise TypeError("ReceiptVerifier")
        self._verifier = receipt_verifier
        self._ledger_id = ledger_id
        self._owner_epoch = owner_epoch
        self._nonces: set[str] = set()
        self._pep = pep_instance_id
        self._access_epoch = access_epoch
        self._wall = wall
        self._registry = registry
        self._key = key
        self._credentials = credentials
        self._denylist = denylist
        self._gate = SendGate(
            pep_instance_id=pep_instance_id,
            revocation_gen=revocation_gen,
            clock=clock,
            transport=transport,
            margin=margin,
            instances=instances,
            registry=registry,
            key=key,
            max_write_calls=max_write_calls,
            inspect=inspector.inspect,
        )
        self._table = threading.Lock()
        self._live: set[Checked] = set()

    # ------------------------------------------------------------ what it tells

    @property
    def pep_instance_id(self) -> str:
        return self._pep

    @property
    def revocation_gen(self) -> int:
        return self._gate.revocation_gen

    @property
    def access_epoch(self) -> int:
        return self._access_epoch

    def receipt_state(self, receipt_id: str) -> ReceiptState:
        return self._gate.receipt_state(receipt_id)

    def dispatch(self, attempt_id: str) -> Dispatch:
        return self._gate.dispatch(attempt_id)

    # ------------------------------------------------------------ its owners' inputs

    def grant_lease(self, ttl: float) -> None:
        self._gate.grant_lease(ttl)

    def stop(self) -> Ack:
        return self._gate.stop()

    def resume(self) -> None:
        self._gate.resume()

    def revoke(self, new_gen: int) -> Ack:
        return self._gate.revoke(new_gen)

    @property
    def owner_epoch(self) -> int:
        return self._owner_epoch

    def raise_owner_epoch(self, new_epoch: int) -> None:
        """The owner epoch moved (G15): a Receipt marked under an older one is refused."""
        if type(new_epoch) is not int or new_epoch < self._owner_epoch:
            raise EgressRefusedError("OWNER_EPOCH_BACKWARDS")
        self._owner_epoch = new_epoch

    def raise_access_epoch(self, new_epoch: int) -> None:
        """The access epoch only goes up; every live mark of an older epoch then fails
        its second EgressCheck."""
        if type(new_epoch) is not int or new_epoch < self._access_epoch:
            raise EgressRefusedError("ACCESS_EPOCH_BACKWARDS")
        self._access_epoch = new_epoch

    # ------------------------------------------------------------ the two calls

    def _egress_check(self, sealed: SealedRequest, mark: Checked) -> None:
        egress_check(
            self._registry,
            sealed,
            key=self._key,
            now=self._wall(),
            content_refs=mark.content_refs,
            denylist=self._denylist,
            access_epoch=mark.access_epoch,
            current_access_epoch=self._access_epoch,
            approval=Approval(action_hash=mark.action_hash, request_hash=mark.request_hash),
        )

    def check(
        self,
        sealed: object,
        *,
        action_hash: str,
        request_hash: str,
        access_epoch: int,
        content_refs: frozenset[str] = frozenset(),
    ) -> CheckAnswer:
        """EgressCheck (C2 5.2). ``action_hash`` and ``request_hash`` are what the owner
        approved; ``access_epoch`` is the epoch the request was made under."""
        if type(sealed) is not SealedRequest:
            return CheckAnswer(None, "BAD_REQUEST")
        if type(action_hash) is not str or type(request_hash) is not str:
            return CheckAnswer(None, "BAD_APPROVAL")
        if type(access_epoch) is not int or type(content_refs) is not frozenset:
            return CheckAnswer(None, "BAD_REQUEST")
        mark = Checked(
            _MINT,
            request_hash=request_hash,
            action_hash=action_hash,
            access_epoch=access_epoch,
            content_refs=content_refs,
        )
        try:
            self._egress_check(sealed, mark)
        except EgressRefusedError as exc:
            return CheckAnswer(None, exc.reason)
        with self._table:
            self._live.add(mark)
        return CheckAnswer(mark, None)

    def _refused(self, receipt_id: str, reason: str) -> Dispatch:
        d = Dispatch(self._gate, None, receipt_id, b"")
        d.state, d.reason, d.refused_at = AttemptState.ABORTED_BEFORE_DISPATCH, reason, "EGRESS"
        return d

    def _authentic(self, receipt: object) -> tuple[dict[str, object], None] | tuple[None, str]:
        """G15: the Receipt's fields, copied, when its form is right, P1's mark over
        them verifies and it is meant for this door; otherwise why not. Nothing of the
        caller's object is used after this."""
        try:
            own: dict[str, object] = dict(receipt)  # type: ignore[call-overload]
        except Exception:  # noqa: BLE001 (G16: whatever reading it raises, it is refused)
            return None, "BAD_RECEIPT"
        mac = own.pop("mac", None)
        try:
            message = receipt_message(own)
        except (TypeError, ValueError):
            return None, "BAD_RECEIPT"
        if own["key_generation"] != self._verifier.key_generation:
            return None, "RECEIPT_KEY_GENERATION"
        try:
            authentic = type(mac) is str and self._verifier.verify(message, mac) is True
        except Exception:  # noqa: BLE001 (G16: a verifier that fails has not verified)
            authentic = False
        if not authentic:
            return None, "RECEIPT_NOT_AUTHENTIC"
        if own["pep_instance_id"] != self._pep:
            return None, "RECEIPT_OTHER_PEP"
        if own["ledger_id"] != self._ledger_id:
            return None, "RECEIPT_OTHER_LEDGER"
        if own["owner_epoch"] < self._owner_epoch:  # type: ignore[operator]
            return None, "RECEIPT_STALE_EPOCH"
        return own, None

    def send(
        self,
        receipt: Mapping[str, object],
        mark: object,
        sealed: object,
        *,
        begin_only: bool = False,
    ) -> Dispatch:
        """Accept the Receipt and send its request: only a Receipt with P1's mark, meant
        for this door and not seen before (G15); only with a live mark of this entrance
        for that request; and only after EgressCheck passed again. The ``Checked`` mark
        and the Receipt's one-time number are spent by the try. ``begin_only`` starts
        the attempt and leaves the writes to the caller (``Dispatch.step``)."""
        live = False
        if type(mark) is Checked:
            with self._table:
                live = mark in self._live
                self._live.discard(mark)
        fields, problem = self._authentic(receipt)
        if fields is None:
            return self._refused("", problem or "BAD_RECEIPT")
        receipt_id = str(fields["receipt_id"])
        nonce = str(fields["nonce"])
        with self._table:
            seen = nonce in self._nonces
            self._nonces.add(nonce)
        if seen:
            return self._refused(receipt_id, "RECEIPT_REPLAYED")
        if not live or type(mark) is not Checked:
            return self._refused(receipt_id, "NOT_CHECKED")
        try:
            accepted = Receipt(**{name: fields[name] for name in _GATE_FIELDS})  # type: ignore[arg-type]
        except (TypeError, ValidationError):
            return self._refused(receipt_id, "BAD_RECEIPT")
        if type(sealed) is not SealedRequest:
            return self._refused(receipt_id, "BAD_REQUEST")
        if accepted.request_hash != mark.request_hash:
            return self._refused(receipt_id, "RECEIPT_MISMATCH")
        credential = self._credentials(accepted.destination_id)
        try:
            self._egress_check(sealed, mark)
            self._gate.accept_receipt(accepted)
        except EgressRefusedError as exc:
            return self._refused(receipt_id, exc.reason)
        if begin_only:
            return self._gate.begin(receipt_id, sealed, credential)
        return self._gate.send(receipt_id, sealed, credential)
