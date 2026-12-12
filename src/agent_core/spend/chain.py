"""The chain of the Spend Ledger: the signed message of a record and its hash (E.Z28).

The signed message is a purpose label and the canonical JSON of the record's
place (``seq``, ``prev_hash``), key and body. The hash of a record covers the
message and the signature; the next record's ``prev_hash`` is that hash.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence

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


_RESTORE_RESUME_DOMAIN = b"agent-core/v1/spend-ledger/restore-resume\x00"


def restore_resume_message(*, ledger_id: str, witness_seq: int, applied_hash: str) -> bytes:
    """What the owner signs to end the RECOVERING state of a restore (G21, E 21.3 R12):
    the restore applied at the witness head ``witness_seq``, whose ``RESTORE_APPLIED``
    record has the hash ``applied_hash``, in the ledger ``ledger_id``. As strong as a
    ``MONTH_RESUME`` (the owner's key, checked against P1's), with its own label."""
    document = {
        "v": 1,
        "ledger_id": ledger_id,
        "witness_seq": witness_seq,
        "applied_hash": applied_hash,
    }
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return _RESTORE_RESUME_DOMAIN + text.encode("ascii")


_RECORD_HASH = re.compile(r"sha256:[0-9a-f]{64}")


def merkle_root(hashes: Sequence[str]) -> str:
    """G21 (E 21.3 R1): the Merkle root of a ledger's records 1..n, given their hashes
    (``entry_hash``) in seq order. The tree is RFC 6962's (2.1): a leaf is
    ``SHA-256(0x00 || hash)``, a node ``SHA-256(0x01 || left || right)``, the left part
    the largest power of two below n; no records give ``SHA-256()``. ``ValueError``
    (``RECORD_HASH``) for anything that is not a record hash. The witness signs the
    root with its record (the ``WitnessSigner`` port), so it is bound to the witness's
    key, whatever that key becomes."""
    for value in hashes:
        if type(value) is not str or _RECORD_HASH.fullmatch(value) is None:
            raise ValueError("RECORD_HASH")
    if not hashes:
        return "sha256:" + hashlib.sha256(b"").hexdigest()
    return "sha256:" + _tree(list(hashes)).hex()


def _tree(hashes: list[str]) -> bytes:
    if len(hashes) == 1:
        return hashlib.sha256(b"\x00" + hashes[0].encode("ascii")).digest()
    split = 1
    while split * 2 < len(hashes):
        split *= 2
    left, right = _tree(hashes[:split]), _tree(hashes[split:])
    return hashlib.sha256(b"\x01" + left + right).digest()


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
