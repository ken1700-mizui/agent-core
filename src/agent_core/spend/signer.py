"""The signing interface of the Spend Ledger (E 34.1: records signed with P1's key).

``Signer`` is the replaceable part. ``HmacSha256Signer`` stands in until an
asymmetric signature (Ed25519, C2 6.1) is approved as a dependency. Its limit:
whoever can verify an HMAC can also forge one, so a verifier other than P1 does
not get the guarantee a public-key signature would give (recorded in G02).
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Protocol

from agent_core.spend.types import Signature as Signature

_LABEL = b"agent-core/v1/spend-ledger/hmac-sha256\x00"
MIN_KEY_BYTES = 32


class Signer(Protocol):
    key_id: str

    def sign(self, message: bytes) -> Signature: ...

    def verify(self, message: bytes, signature: Signature) -> bool: ...


class HmacSha256Signer:
    """HMAC-SHA-256 over a purpose label and the message. The key never leaves it."""

    def __init__(self, *, key: bytes, key_id: str) -> None:
        if type(key) is not bytes or len(key) < MIN_KEY_BYTES:
            raise ValueError("KEY_TOO_SHORT")
        Signature(key_id=key_id, value="0" * 64)  # validates the key id
        self.key_id = key_id
        self.__key = key

    def __repr__(self) -> str:
        return f"HmacSha256Signer(key_id={self.key_id!r})"

    def _mac(self, message: bytes) -> str:
        return hmac.new(self.__key, _LABEL + message, hashlib.sha256).hexdigest()

    def sign(self, message: bytes) -> Signature:
        return Signature(key_id=self.key_id, value=self._mac(message))

    def verify(self, message: bytes, signature: Signature) -> bool:
        if signature.key_id != self.key_id:
            return False
        return hmac.compare_digest(self._mac(message), signature.value)
