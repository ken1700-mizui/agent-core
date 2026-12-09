"""P1's mark of the Spend Ledger it has verified (pre-3a G06e; Q12 2.1).

A checkpoint is the whole folded state (``SpendLedgerState.to_checkpoint_body``: the
records, the allocations, envelopes, holds and month stops, ``head_seq`` and
``head_hash``, the ledger id and P1's key id) as canonical JSON, with P1's MAC over a
domain of its own (not a record's or a ``MONTH_RESUME``'s message), the version and the
body (G06g, Q15 4-3: the version is under the MAC)::

    {"v": 1, "body": {...}, "mac": {"key_id": ..., "value": ...}}

``SpendLedger`` keeps it in a ``SpendCheckpointStore`` (a P1-only place; the file
adapter is ``agent_core.adapters.spend_checkpoint_file``: this package does no file
I/O) and, after a restart, reads the ledger on from the mark instead of from seq 1.

``read_checkpoint``:

- A checkpoint that is not of this form (not JSON, other fields, a version other than
  1, a MAC of another form) is broken: ``SpendIntegrityError("CHECKPOINT_BROKEN")`` (G06f,
  Q14 2-3). It is not read from the start: that would also drop the check that the
  stored ledger is not shorter than the mark (``MARK_MISSING``).
- A checkpoint of this form whose MAC does not verify was rewritten (or made with
  another key): ``SpendIntegrityError("CHECKPOINT_SIGNATURE")``.
- In both cases nothing is read from the start instead: the owner decides (removing
  the checkpoint makes P1 read from the start).
- A verified checkpoint of another ledger id: ``CHECKPOINT_LEDGER``. One that does
  not hold together (its records' seq, chain, signatures and keys, one by one; its
  head; the parts against the records' kinds): ``CHECKPOINT_INVALID``.

The rest of the state is trusted on P1's MAC and not folded again; that is what makes a
restart cheap. The ledger still checks that the stored ledger joins the mark.
"""

from __future__ import annotations

import json
from typing import Any, NoReturn, Protocol

from pydantic import ValidationError

from agent_core.spend.errors import SpendIntegrityError
from agent_core.spend.signer import Signer
from agent_core.spend.state import SpendLedgerState
from agent_core.spend.types import Signature

VERSION = 1
_DOMAIN = b"agent-core/v1/spend-ledger/checkpoint\x00"
_FIELDS = frozenset({"v", "body", "mac"})


class SpendCheckpointStore(Protocol):
    """Where P1 keeps its checkpoint: only P1 may read or write it."""

    def load(self) -> bytes | None:
        """The checkpoint, or ``None`` when there is none. Raises when it cannot be read."""
        ...

    def save(self, data: bytes) -> None:
        """Replace the checkpoint (whole, or not at all). Raises when it cannot."""
        ...


def _canonical(obj: object) -> bytes:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")


def checkpoint_message(version: int, body: object) -> bytes:
    """What P1's MAC covers: the domain, then the version and the body as canonical
    JSON (G06g: a mark cannot be read as another version than the one sealed)."""
    return _DOMAIN + _canonical({"body": body, "v": version})


def seal_checkpoint(body: dict[str, Any], signer: Signer) -> bytes:
    mac = signer.sign(checkpoint_message(VERSION, body))
    return _canonical({"v": VERSION, "body": body, "mac": mac.model_dump(mode="json")})


def make_checkpoint(state: SpendLedgerState, signer: Signer) -> bytes:
    return seal_checkpoint(state.to_checkpoint_body(), signer)


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key")
        out[key] = value
    return out


def _no_constant(name: str) -> NoReturn:
    raise ValueError(name)


def read_checkpoint(
    data: bytes,
    verifier: Signer,
    *,
    owner_verifier: Signer | None = None,
    ledger_id: str | None = None,
) -> SpendLedgerState:
    """The state a checkpoint holds (see the module text for what is refused)."""
    try:
        doc = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_no_constant,
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise SpendIntegrityError("CHECKPOINT_BROKEN", 0) from exc
    if not isinstance(doc, dict) or set(doc) != _FIELDS:
        raise SpendIntegrityError("CHECKPOINT_BROKEN", 0)
    if type(doc["v"]) is not int or doc["v"] != VERSION or not isinstance(doc["body"], dict):
        raise SpendIntegrityError("CHECKPOINT_BROKEN", 0)
    try:
        mac = Signature.model_validate(doc["mac"])
    except ValidationError as exc:
        raise SpendIntegrityError("CHECKPOINT_BROKEN", 0) from exc
    body = doc["body"]
    if not verifier.verify(checkpoint_message(doc["v"], body), mac):
        raise SpendIntegrityError("CHECKPOINT_SIGNATURE", 0)
    head = body.get("head_seq")
    seq = head if type(head) is int else 0
    if body.get("ledger_id") != ledger_id:
        raise SpendIntegrityError("CHECKPOINT_LEDGER", seq)
    try:
        return SpendLedgerState.from_checkpoint_body(
            body, verifier=verifier, owner_verifier=owner_verifier
        )
    except ValueError as exc:
        raise SpendIntegrityError("CHECKPOINT_INVALID", seq) from exc


__all__ = [
    "VERSION",
    "SpendCheckpointStore",
    "checkpoint_message",
    "make_checkpoint",
    "read_checkpoint",
    "seal_checkpoint",
]
