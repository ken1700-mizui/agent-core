"""An in-process fake of the freshness witness (G09; E 17.2, 21.4, 29.1, 29.3).

It has the interface of ``agent_core.ports.witness.WitnessPort`` and behaves as E 29.3
assumes the real witness does: it takes only the record at ``seq = head + 1`` whose
``prev_hash`` is the head's hash and whose signature verifies (P1's credential may only
append). No socket and no file.

- ``reachable = False``: every call raises ``WitnessUnreachableError``.
- ``append_faults``: the faults of the next appends. ``"unreachable"`` raises and stores
  nothing; ``"lost_reply"`` stores the record, then raises (the outcome is unknown to
  the caller; a read shows it).
- An append at a taken ``seq`` returns ``False`` (a conflict: read again, 29.3). A gap,
  a wrong ``prev_hash`` or a bad signature raises ``ValueError`` (the witness refuses).

Test tools (not part of the port): ``seal`` builds the next record with the signer,
``add`` appends it, ``truncate`` rolls the witness back (a witness that lost its tail),
``replace`` puts any record at a place without checks (a forged or broken witness).
"""

from __future__ import annotations

import hashlib
import hmac
from collections import deque
from typing import Literal

from agent_core.ports.witness import (
    GENESIS_HASH,
    WitnessBody,
    WitnessRecord,
    WitnessSignature,
    WitnessUnreachableError,
    witness_hash,
    witness_message,
)

_LABEL = b"agent-core/test/witness-hmac\x00"
AppendFault = Literal["unreachable", "lost_reply"]


class HmacWitnessSigner:
    """P1's signing key for witness records, as a test stands it in (HMAC-SHA-256)."""

    def __init__(self, key: bytes = b"k" * 32, key_id: str = "p1-witness-1") -> None:
        self.key_id = key_id
        self._key = key

    def _mac(self, message: bytes) -> str:
        return hmac.new(self._key, _LABEL + message, hashlib.sha256).hexdigest()

    def sign(self, message: bytes) -> WitnessSignature:
        return WitnessSignature(key_id=self.key_id, value=self._mac(message))

    def verify(self, message: bytes, signature: WitnessSignature) -> bool:
        if signature.key_id != self.key_id:
            return False
        return hmac.compare_digest(self._mac(message), signature.value)


class FakeWitness:
    def __init__(self, signer: HmacWitnessSigner | None = None) -> None:
        self.signer = signer or HmacWitnessSigner()
        self.records: list[WitnessRecord] = []
        self.reachable = True
        self.append_faults: deque[AppendFault] = deque()
        self.calls: list[tuple[str, int]] = []

    # ------------------------------------------------------------ the port

    def read(self, from_seq: int) -> tuple[WitnessRecord, ...]:
        self.calls.append(("read", from_seq))
        if not self.reachable:
            raise WitnessUnreachableError("WITNESS_UNREACHABLE")
        if from_seq < 1:
            raise ValueError("BAD_FROM_SEQ")
        return tuple(self.records[from_seq - 1 :])

    def append(self, record: WitnessRecord) -> bool:
        self.calls.append(("append", record.seq))
        fault = self.append_faults.popleft() if self.append_faults else None
        if not self.reachable or fault == "unreachable":
            raise WitnessUnreachableError("WITNESS_UNREACHABLE")
        if record.seq <= len(self.records):
            return False
        if record.seq != len(self.records) + 1:
            raise ValueError("WITNESS_SEQ_GAP")
        if record.prev_hash != self.head_hash:
            raise ValueError("WITNESS_BAD_PREV")
        message = witness_message(seq=record.seq, prev_hash=record.prev_hash, body=record.body)
        if not self.signer.verify(message, record.signature):
            raise ValueError("WITNESS_BAD_SIGNATURE")
        self.records.append(record)
        if fault == "lost_reply":
            raise WitnessUnreachableError("WITNESS_OUTCOME_UNKNOWN")
        return True

    # ------------------------------------------------------------ test tools

    @property
    def head_seq(self) -> int:
        return len(self.records)

    @property
    def head_hash(self) -> str:
        return witness_hash(self.records[-1]) if self.records else GENESIS_HASH

    def seal(
        self,
        body: WitnessBody,
        *,
        seq: int | None = None,
        prev_hash: str | None = None,
        signer: HmacWitnessSigner | None = None,
    ) -> WitnessRecord:
        seq = self.head_seq + 1 if seq is None else seq
        prev_hash = self.head_hash if prev_hash is None else prev_hash
        signature = (signer or self.signer).sign(
            witness_message(seq=seq, prev_hash=prev_hash, body=body)
        )
        return WitnessRecord(seq=seq, prev_hash=prev_hash, body=body, signature=signature)

    def add(self, *bodies: WitnessBody) -> None:
        for body in bodies:
            if self.append(self.seal(body)) is not True:
                raise AssertionError("append refused")

    def truncate(self, seq: int) -> None:
        del self.records[seq:]

    def replace(self, seq: int, record: WitnessRecord) -> None:
        self.records[seq - 1] = record
