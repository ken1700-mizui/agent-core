"""S2: the owner's device (a Fake) and the verify-only parts the harness is given.

The device holds every signing key: the owner channel's approval key (the send entrance
checks it) and each account's approver key. It signs a challenge only after it checked
that the body carries the text it shows and that the approval's action is that body's.
The harness gets verifiers only (``HmacVerifier``, ``DeviceApprovalVerifier``): no
``sign`` or ``approve`` method. With HMAC a verifier still holds the key bytes; the real
way (a passkey, a public key) is the owner's decision on keys (S2 document, chapter 7).
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from agent_core.safety.approval import OwnerApprovalChannel, verify_signature
from agent_core.spend.signer import _LABEL, HmacSha256Signer
from agent_core.spend.types import Signature
from agent_core.types.errors import ApprovalRejectedError
from agent_core.types.safety import ExactApproval, SecretKey, SignedApproval
from agent_core_harness.approval import (
    ActionOf,
    DeviceApproval,
    PostRequest,
    RequestHasher,
    post_approval_message,
    text_sha256,
)
from agent_core_harness.errors import HarnessRefusedError

_FINGERPRINT = b"agent-core/v1/test-key-fingerprint\x00"


class HmacVerifier:
    """Verifies what an ``HmacSha256Signer`` with the same key signed; signs nothing."""

    __slots__ = ("_key", "key_id")

    def __init__(self, key: bytes, key_id: str) -> None:
        self._key = key
        self.key_id = key_id

    @property
    def fingerprint(self) -> str:
        """S3: names the key bytes (a hash over a domain and the key)."""
        return "sha256:" + hashlib.sha256(_FINGERPRINT + self._key).hexdigest()

    def verify(self, message: bytes, signature: Signature) -> bool:
        if signature.key_id != self.key_id:
            return False
        expected = hmac.new(self._key, _LABEL + message, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature.value)


class DeviceApprovalVerifier:
    """Verifies an ExactApproval's MAC (the entrance's form); makes none."""

    __slots__ = ("_key",)

    def __init__(self, key: SecretKey) -> None:
        self._key = key

    def verify(self, signed: SignedApproval) -> bool:
        try:
            verify_signature(self._key, signed)
        except ApprovalRejectedError:
            return False
        return True


class FakeOwnerDevice:
    """The owner's device (see the module text)."""

    def __init__(
        self, *, channel: OwnerApprovalChannel, hasher: RequestHasher, action: ActionOf
    ) -> None:
        self._channel = channel
        self._hasher = hasher
        self._action = action
        self._approvers: dict[str, HmacSha256Signer] = {}
        self.signed: list[str] = []

    def add_approver(self, account_id: str, signer: HmacSha256Signer) -> None:
        self._approvers[account_id] = signer

    def sign(self, challenge: dict[str, Any]) -> DeviceApproval:
        body = str(challenge["body"]).encode("utf-8")
        document = json.loads(body)
        shown = str(challenge["shown_text"])
        text = document.get("text", document.get("caption"))
        if text != shown or text_sha256(shown) != challenge["text_sha256"]:
            raise HarnessRefusedError("DEVICE_TEXT_MISMATCH")
        account_id = str(challenge["account_id"])
        if document.get("account_id") != account_id:
            raise HarnessRefusedError("DEVICE_ACCOUNT_MISMATCH")
        destination_id, path = str(challenge["destination_id"]), str(challenge["path"])
        max_cost = int(challenge["max_cost"])
        approval = ExactApproval.model_validate_json(json.dumps(challenge["approval"]))
        expected = self._action(destination_id, self._hasher(destination_id, path, body), max_cost)
        if approval.action_hash != expected:
            raise HarnessRefusedError("DEVICE_ACTION_MISMATCH")
        request = PostRequest(
            account_id=account_id,
            destination_id=destination_id,
            path=path,
            body=body,
            max_cost=max_cost,
        )
        signer = self._approvers[account_id]
        message = post_approval_message(str(challenge["book_id"]), request)
        self.signed.append(str(challenge["proposal_id"]))
        return DeviceApproval(
            approver_signature=signer.sign(message), signed=self._channel.approve(approval)
        )


def answer_json(answer: DeviceApproval) -> str:
    """The device's answer as the approval screen's form carries it."""
    return json.dumps(
        {
            "approver_signature": {
                "key_id": answer.approver_signature.key_id,
                "value": answer.approver_signature.value,
            },
            "signed": answer.signed.model_dump(mode="json"),
        }
    )
