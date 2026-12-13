"""The approval desk: the only place an ExactApproval for a post is made.

The account's approver reads the draft and signs ``post_approval_message`` (this book,
the account, its destination and path, the body's digest, the largest cost) with the
account's own approver key. The desk checks the draft again, rebuilds the request from
the draft (so the approver signed exactly what will be sent), verifies the signature with
that account's approver key only, and then makes one ExactApproval for the exact request
(the send entrance's action hash: destination, request hash, largest cost; used once) and
has it signed by the signer it holds. The signer is a port: an HMAC in tests (the owner
channel), the real way later.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from typing import Protocol

from agent_core.runtime.send_entrance import WallClock
from agent_core.spend.types import Signature
from agent_core.types.ids import ApprovalId, SiteId, TenantId, UserId
from agent_core.types.safety import ApproverRole, ExactApproval, SignedApproval
from agent_core_harness.accounts import AccountBook
from agent_core_harness.checks import PostChecker
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.posts import Draft, path_for, post_body
from agent_core_harness.stop import EmergencyStop

POST_DOMAIN = b"agent-core/v1/sns/post-approval\x00"
DEFAULT_TTL_MS = 600_000


@dataclass(frozen=True)
class PostRequest:
    account_id: str
    destination_id: str
    path: str
    body: bytes
    max_cost: int


@dataclass(frozen=True)
class ApprovedPost:
    request: PostRequest
    draft: Draft
    signed: SignedApproval


class ExactSigner(Protocol):
    def approve(self, approval: ExactApproval) -> SignedApproval: ...


class RequestHasher(Protocol):
    def __call__(self, destination_id: str, path: str, body: bytes) -> str: ...


class ActionOf(Protocol):
    def __call__(self, destination_id: str, request_hash: str, max_cost: int) -> str: ...


def post_approval_message(book_id: str, request: PostRequest) -> bytes:
    """What an account's approver signs for one post."""
    text = json.dumps(
        {
            "book_id": book_id,
            "account_id": request.account_id,
            "destination_id": request.destination_id,
            "path": request.path,
            "body_sha256": hashlib.sha256(request.body).hexdigest(),
            "max_cost": request.max_cost,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return POST_DOMAIN + text.encode("ascii")


class ApprovalDesk:
    def __init__(
        self,
        *,
        book: AccountBook,
        checker: PostChecker,
        signer: ExactSigner,
        hasher: RequestHasher,
        action: ActionOf,
        tenant_id: TenantId,
        site: SiteId,
        wall: WallClock,
        stop: EmergencyStop,
        ttl_ms: int = DEFAULT_TTL_MS,
    ) -> None:
        self._book = book
        self._checker = checker
        self._signer = signer
        self._hasher = hasher
        self._action = action
        self._tenant_id = tenant_id
        self._site = site
        self._wall = wall
        self._stop = stop
        self._ttl_ms = ttl_ms
        self._serial = 0
        self._lock = threading.Lock()

    def request_for(self, draft: Draft, *, max_cost: int) -> PostRequest:
        """The exact request ``draft`` becomes (what the approver signs over)."""
        if type(max_cost) is not int or max_cost < 1:
            raise HarnessRefusedError("BAD_COST")
        account = self._book.account(draft.account_id)
        destination_id = account.destination_id
        if destination_id is None:
            raise HarnessRefusedError("MANUAL_ONLY")
        return PostRequest(
            account_id=account.account_id,
            destination_id=destination_id,
            path=path_for(account),
            body=post_body(account, draft),
            max_cost=max_cost,
        )

    def message(self, request: PostRequest) -> bytes:
        return post_approval_message(self._book.book_id, request)

    def issue(
        self, draft: Draft, request: PostRequest, *, approver_signature: Signature
    ) -> ApprovedPost:
        self._stop.check()
        account = self._book.account(request.account_id)
        if draft.account_id != account.account_id:
            raise HarnessRefusedError("ACCOUNT_MISMATCH")
        if request != self.request_for(draft, max_cost=request.max_cost):
            raise HarnessRefusedError("REQUEST_MISMATCH")
        self._checker.require(draft)
        verifier = self._book.approver(account.account_id)
        if approver_signature.key_id != verifier.key_id or not verifier.verify(
            self.message(request), approver_signature
        ):
            raise HarnessRefusedError("APPROVER_SIGNATURE")
        try:
            approver = UserId(account.approver_id)
        except ValueError as exc:
            raise HarnessRefusedError("APPROVER_ID") from exc
        action = self._action(
            request.destination_id,
            self._hasher(request.destination_id, request.path, request.body),
            request.max_cost,
        )
        with self._lock:
            self._serial += 1
            now_ms = int(self._wall.now().timestamp() * 1000)
            approval = ExactApproval(
                approval_version=1,
                approval_id=ApprovalId.compose(self._site, now_ms, self._serial),
                tenant_id=self._tenant_id,
                action_hash=action,
                approver_id=approver,
                approver_role=ApproverRole.OWNER,
                granted_at_ms=now_ms,
                expires_at_ms=now_ms + self._ttl_ms,
                max_uses=1,
            )
        return ApprovedPost(request=request, draft=draft, signed=self._signer.approve(approval))
