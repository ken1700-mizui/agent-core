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

What stays outside: the Supervisor's send Lease (``grant_lease``), stop and resume, and
the revocation (``revoke``) are given to the entrance by their owners. A caller that
holds the transport itself, or builds a gate of its own, is not stopped by this class.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime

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

__all__ = ["BuiltRequest", "CheckAnswer", "Checked", "PepEntrance", "RequestSealer"]

_Pairs = tuple[tuple[str, str], ...]
_MINT = object()  # only ``PepEntrance.check`` makes a ``Checked``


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
        denylist: frozenset[str] = frozenset(),
        max_write_calls: int = 64,
    ) -> None:
        if type(inspector) is not FinalEgressInspector:
            raise TypeError("FinalEgressInspector")
        if type(access_epoch) is not int or access_epoch < 0:
            raise ValueError("BAD_ACCESS_EPOCH")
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

    def send(
        self,
        receipt: Receipt | Mapping[str, object],
        mark: object,
        sealed: object,
        *,
        begin_only: bool = False,
    ) -> Dispatch:
        """Accept the Receipt and send its request: only with a live mark of this
        entrance for that request, and only after EgressCheck passed again. The mark is
        spent by the try. ``begin_only`` starts the attempt and leaves the writes to
        the caller (``Dispatch.step``)."""
        receipt_id = receipt.receipt_id if type(receipt) is Receipt else ""
        if type(mark) is not Checked:
            return self._refused(receipt_id, "NOT_CHECKED")
        with self._table:
            live = mark in self._live
            self._live.discard(mark)
        if not live:
            return self._refused(receipt_id, "NOT_CHECKED")
        if type(receipt) is not Receipt:
            try:
                receipt = Receipt(**receipt)  # type: ignore[arg-type]
            except (TypeError, ValidationError):
                return self._refused("", "BAD_RECEIPT")
        if type(sealed) is not SealedRequest:
            return self._refused(receipt.receipt_id, "BAD_REQUEST")
        if receipt.request_hash != mark.request_hash:
            return self._refused(receipt.receipt_id, "RECEIPT_MISMATCH")
        credential = self._credentials(receipt.destination_id)
        try:
            self._egress_check(sealed, mark)
            self._gate.accept_receipt(receipt)
        except EgressRefusedError as exc:
            return self._refused(receipt.receipt_id, exc.reason)
        if begin_only:
            return self._gate.begin(receipt.receipt_id, sealed, credential)
        return self._gate.send(receipt.receipt_id, sealed, credential)
