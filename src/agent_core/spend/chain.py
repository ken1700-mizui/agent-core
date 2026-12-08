"""The chain of the Spend Ledger: the signed message of a record and its hash (E.Z28).

The signed message is a purpose label and the canonical JSON of the record's
place (``seq``, ``prev_hash``), key and body. The hash of a record covers the
message and the signature; the next record's ``prev_hash`` is that hash.
"""

from __future__ import annotations

import hashlib
import json

from agent_core.spend.signer import Signer
from agent_core.spend.types import AnyBody, SignedEntry, idempotency_key

GENESIS_HASH = "sha256:" + "0" * 64
_DOMAIN = b"agent-core/v1/spend-ledger/entry\x00"


def message_bytes(
    *,
    seq: int,
    prev_hash: str,
    key: str,
    body: AnyBody,
) -> bytes:
    document = {
        "v": 1,
        "seq": seq,
        "prev_hash": prev_hash,
        "idempotency_key": key,
        "body": body.model_dump(mode="json"),
    }
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return _DOMAIN + text.encode("ascii")


_RESUME_DOMAIN = b"agent-core/v1/spend-ledger/month-resume\x00"


def month_resume_message(*, ledger_id: str, month: str, stop_no: int, stop_hash: str) -> bytes:
    """What the owner signs to lift the month's stop ``stop_no`` (G06b). The stop's
    hash ties the signature to that record; the ledger id ties it to that ledger
    (G06d: two ledgers with the same records have the same stop hash)."""
    document = {
        "v": 1,
        "ledger_id": ledger_id,
        "month": month,
        "stop_no": stop_no,
        "stop_hash": stop_hash,
    }
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return _RESUME_DOMAIN + text.encode("ascii")


def entry_message(entry: SignedEntry) -> bytes:
    return message_bytes(
        seq=entry.seq, prev_hash=entry.prev_hash, key=entry.idempotency_key, body=entry.body
    )


def seal(
    *,
    seq: int,
    prev_hash: str,
    body: AnyBody,
    signer: Signer,
) -> SignedEntry:
    key = idempotency_key(body)
    signature = signer.sign(message_bytes(seq=seq, prev_hash=prev_hash, key=key, body=body))
    return SignedEntry(
        seq=seq, prev_hash=prev_hash, idempotency_key=key, body=body, signature=signature
    )


def entry_hash(entry: SignedEntry) -> str:
    digest = hashlib.sha256()
    digest.update(entry_message(entry))
    digest.update(b"\x00" + entry.signature.key_id.encode("ascii"))
    digest.update(b"\x00" + entry.signature.value.encode("ascii"))
    return "sha256:" + digest.hexdigest()
