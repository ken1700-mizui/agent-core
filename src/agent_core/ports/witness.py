"""The freshness witness port (pre-3a G09; E 17.2, 21.4, 29.1, 29.3, E.Z19, E.Z28).

The witness shows only how far P1's records had gone; it never brings their content
back (E.Z19). Freshness is a growing ``seq`` and a chain of hashes, not a total (E.Z28).

A record is ``{seq, prev_hash, body, signature}``. The signed message is a purpose label
and the canonical JSON of ``{v, seq, prev_hash, body}``; a record's hash covers the
message, the key id and the signature, and the next record's ``prev_hash`` is that hash
(the first one's is ``GENESIS_HASH``), as in the Spend Ledger.

The kinds (2.3 of docs/reviews/G09_REVOCATION_WITNESS_RESTORE.md):

- ``POLICY_VERSION``: the Policy Store's place in its chain of versions (R3).
- ``COST_CHECKPOINT``: the Spend Ledger's head and each month's confirmed and held (R6).
- ``SPEND_ALLOCATION`` / ``SPEND_RELEASE``: a Run's budget slot taken before the Run
  starts, and released after it is reconciled (29.1).
- ``GENERATION_FLOOR``: the epochs and generations P1 has handed out (R11).

The port: ``read(from_seq)`` returns the records from that seq on, in order;
``append(record)`` adds the record at ``seq = head + 1`` and returns ``True``, or returns
``False`` when that seq is taken (read again, 29.3). When the witness cannot be reached,
or whether an append happened is not known, it raises ``WitnessUnreachableError``: the
caller treats the record as not written (29.3) and stops spending and sending (21.4).
That the real witness checks the signature and the seq, and that P1's credential may
only append, are premises of E 29.3 not verified here.
"""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from agent_core.types.values import Count, Epoch, PolicyVersion

GENESIS_HASH = "sha256:" + "0" * 64
_DOMAIN = b"agent-core/v1/witness/record\x00"

_Id = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128)]
_Hash = Annotated[str, StringConstraints(strict=True, pattern=r"^sha256:[0-9a-f]{64}$")]
_Month = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]
_Seq = Annotated[int, Field(strict=True, ge=1, le=(1 << 63) - 1)]


class WitnessKind(StrEnum):
    POLICY_VERSION = "POLICY_VERSION"
    COST_CHECKPOINT = "COST_CHECKPOINT"
    SPEND_ALLOCATION = "SPEND_ALLOCATION"
    SPEND_RELEASE = "SPEND_RELEASE"
    GENERATION_FLOOR = "GENERATION_FLOOR"


class _Model(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)


class PolicyVersionBody(_Model):
    kind: Literal["POLICY_VERSION"]
    version_seq: _Seq
    policy_version: PolicyVersion
    policy_hash: _Hash


class MonthTotal(_Model):
    month: _Month
    confirmed: Count
    held: Count


class EnvelopeMark(_Model):
    """G21 (E 21.4 ``envelope_state``): one envelope's state in the ledger."""

    envelope_id: _Id
    state: Literal["OPEN", "CLOSED"]


class CostCheckpointBody(_Model):
    """The ledger's head and month totals. G21: ``ledger_root`` is the Merkle root of
    the ledger's records 1..``ledger_seq`` (``spend.chain.merkle_root``, E 21.3 R1) and
    ``envelopes`` the state of every envelope of the ledger (E 21.4), sorted by id.
    Both are left out of the signed message while ``None``, so a checkpoint without
    them signs the bytes it signed before G21."""

    kind: Literal["COST_CHECKPOINT"]
    ledger_seq: _Seq
    ledger_hash: _Hash
    months: tuple[MonthTotal, ...]
    ledger_root: _Hash | None = None
    envelopes: tuple[EnvelopeMark, ...] | None = None

    @model_validator(mode="after")
    def _one_per_month(self) -> CostCheckpointBody:
        if len({m.month for m in self.months}) != len(self.months):
            raise ValueError("MONTH_TWICE")
        if self.envelopes is not None:
            ids = [m.envelope_id for m in self.envelopes]
            if ids != sorted(set(ids)):
                raise ValueError("envelopes are sorted and named once")
        return self


class SpendAllocationBody(_Model):
    kind: Literal["SPEND_ALLOCATION"]
    allocation_id: _Id
    run_id: _Id
    month: _Month
    amount_max: Annotated[int, Field(strict=True, ge=1, le=(1 << 63) - 1)]


class SpendReleaseBody(_Model):
    kind: Literal["SPEND_RELEASE"]
    allocation_id: _Id
    amount_used: Count


class GenerationFloorBody(_Model):
    kind: Literal["GENERATION_FLOOR"]
    owner_epoch: Epoch
    access_epoch: Epoch
    revocation_gen: Epoch
    worker_gen: Epoch


WitnessBody = Annotated[
    PolicyVersionBody
    | CostCheckpointBody
    | SpendAllocationBody
    | SpendReleaseBody
    | GenerationFloorBody,
    Field(discriminator="kind"),
]


class WitnessSignature(_Model):
    key_id: _Id
    value: Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{64}$")]


class WitnessRecord(_Model):
    seq: _Seq
    prev_hash: _Hash
    body: WitnessBody
    signature: WitnessSignature


def witness_message(*, seq: int, prev_hash: str, body: WitnessBody) -> bytes:
    """What P1 signs for a record at ``seq`` after ``prev_hash``."""
    body_json = body.model_dump(mode="json", exclude_none=True)  # G21: absent while None
    document = {"v": 1, "seq": seq, "prev_hash": prev_hash, "body": body_json}
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return _DOMAIN + text.encode("ascii")


def witness_hash(record: WitnessRecord) -> str:
    """The record's hash: the next record's ``prev_hash``."""
    digest = hashlib.sha256()
    digest.update(witness_message(seq=record.seq, prev_hash=record.prev_hash, body=record.body))
    digest.update(b"\x00" + record.signature.key_id.encode("utf-8"))
    digest.update(b"\x00" + record.signature.value.encode("ascii"))
    return "sha256:" + digest.hexdigest()


class WitnessUnreachableError(Exception):
    """The witness could not be reached, or whether an append happened is not known."""


class WitnessVerifier(Protocol):
    """Checks P1's signature on a witness record (P1's key; wired at integration)."""

    def verify(self, message: bytes, signature: WitnessSignature) -> bool: ...


class WitnessPort(Protocol):
    def read(self, from_seq: int) -> tuple[WitnessRecord, ...]:
        """The records from ``from_seq`` on, in order. Raises ``WitnessUnreachableError``."""
        ...

    def append(self, record: WitnessRecord) -> bool:
        """Add the record at ``seq = head + 1``: ``True``; that seq is taken: ``False``.
        Raises ``WitnessUnreachableError`` when it cannot tell."""
        ...
