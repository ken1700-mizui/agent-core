"""The approval desk (S2: it verifies, it does not sign).

The desk turns a draft into a *proposal*: the exact request (this account's destination
and path, the body the draft makes, the largest cost), the checker's findings, the text
the post shows and its SHA-256, and the unsigned ExactApproval for that request (the
send entrance's action hash: destination, request hash, largest cost; used once; the
account's approver; ``OWNER`` role, as the entrance requires).

The owner's device (a separate part; a Fake in the skeleton, a passkey on the owner's
phone later) holds every signing key: it shows the text, checks that the body carries
it and that the approval's action is the body's, and returns a ``DeviceApproval``: the
account approver's signature over ``post_approval_message`` and the ``SignedApproval``.
The desk holds no signing port: it verifies the approver's signature with that account's
approver verifier only, checks that the signed approval is exactly the one it proposed,
and verifies its signature through an ``ApprovalVerifier`` (a port). The send entrance
checks the approval once more, with its own key, at its permit step.

``accept`` with ``shown_sha256`` (the approval screen) also requires that the text shown
is the proposal's: the screen cannot change the text after it showed it.

S4: a tip account's draft without the record of its check (``NOT_VERIFIED``, or
``NO_CLOCK`` when the checker has no clock) is refused by ``propose``: it is never shown
for approval. An old record (``STALE``) is shown, marked, and cannot be accepted.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
from dataclasses import dataclass, replace
from typing import Any, Protocol

from agent_core.runtime.send_entrance import WallClock
from agent_core.spend.types import Signature
from agent_core.types.ids import RANDOM_BITS, ApprovalId, SiteId, TenantId, UserId
from agent_core.types.safety import ApproverRole, ExactApproval, SignedApproval
from agent_core_harness.accounts import AccountBook
from agent_core_harness.checks import PostChecker
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.posts import Draft, path_for, post_body
from agent_core_harness.stop import SnsStop

POST_DOMAIN = b"agent-core/v1/sns/post-approval\x00"
DEFAULT_TTL_MS = 600_000
# S4: findings a proposal is never made with (the draft is not shown for approval)
_NOT_SHOWN = ("NOT_VERIFIED", "NO_CLOCK")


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
    text_sha256: str = ""


@dataclass(frozen=True)
class DeviceApproval:
    """What the owner's device returns for one proposal."""

    approver_signature: Signature
    signed: SignedApproval


class ApprovalVerifier(Protocol):
    """Verifies an approval's signature; it cannot make one (S2)."""

    def verify(self, signed: SignedApproval) -> bool: ...


class RequestHasher(Protocol):
    def __call__(self, destination_id: str, path: str, body: bytes) -> str: ...


class ActionOf(Protocol):
    def __call__(self, destination_id: str, request_hash: str, max_cost: int) -> str: ...


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    book_id: str
    request: PostRequest
    draft: Draft
    approval: ExactApproval
    shown_text: str
    text_sha256: str
    checks: tuple[str, ...]

    def challenge(self) -> dict[str, Any]:
        """What the owner's device is shown and signs (JSON)."""
        request = self.request
        return {
            "v": 1,
            "book_id": self.book_id,
            "proposal_id": self.proposal_id,
            "account_id": request.account_id,
            "destination_id": request.destination_id,
            "path": request.path,
            "body": request.body.decode("utf-8"),
            "max_cost": request.max_cost,
            "shown_text": self.shown_text,
            "text_sha256": self.text_sha256,
            "approval": self.approval.model_dump(mode="json"),
        }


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
        verifier: ApprovalVerifier,
        hasher: RequestHasher,
        action: ActionOf,
        tenant_id: TenantId,
        site: SiteId,
        wall: WallClock,
        stop: SnsStop,
        ttl_ms: int = DEFAULT_TTL_MS,
    ) -> None:
        self._book = book
        self._checker = checker
        self._verifier = verifier
        self._hasher = hasher
        self._action = action
        self._tenant_id = tenant_id
        self._site = site
        self._wall = wall
        self._stop = stop
        self._ttl_ms = ttl_ms
        self._pending: dict[str, Proposal] = {}
        self._approved: list[ApprovedPost] = []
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

    def account_label(self, account_id: str) -> str:
        return self._book.account(account_id).ai_label

    def account_labels(self, account_id: str) -> tuple[str, ...]:
        """S4: the labels a post may carry (the picked one, or every choice)."""
        return self._book.account(account_id).labels()

    def _approval_for(self, request: PostRequest) -> ExactApproval:
        account = self._book.account(request.account_id)
        try:
            approver = UserId(account.approver_id)
        except ValueError as exc:
            raise HarnessRefusedError("APPROVER_ID") from exc
        action = self._action(
            request.destination_id,
            self._hasher(request.destination_id, request.path, request.body),
            request.max_cost,
        )
        now_ms = int(self._wall.now().timestamp() * 1000)
        return ExactApproval(
            approval_version=1,
            # the id's random part (S2: a counter restarted with the harness and
            # gave an id it had used before)
            approval_id=ApprovalId.compose(self._site, now_ms, secrets.randbits(RANDOM_BITS)),
            tenant_id=self._tenant_id,
            action_hash=action,
            approver_id=approver,
            approver_role=ApproverRole.OWNER,
            granted_at_ms=now_ms,
            expires_at_ms=now_ms + self._ttl_ms,
            max_uses=1,
        )

    # ---------------------------------------------------------------- proposals

    def propose(self, draft: Draft, *, max_cost: int) -> Proposal:
        """A proposal for ``draft``, waiting for the owner (the checker's findings are
        shown; a proposal with findings cannot be accepted)."""
        self._stop.check(draft.account_id)
        request = self.request_for(draft, max_cost=max_cost)
        approval = self._approval_for(request)
        checks = self._checker.reasons(draft)
        for unshown in _NOT_SHOWN:  # S4: a tip without a record is never shown
            if unshown in checks:
                raise HarnessRefusedError(unshown)
        shown = draft.full_text()
        proposal = Proposal(
            proposal_id=str(approval.approval_id),
            book_id=self._book.book_id,
            request=request,
            draft=draft,
            approval=approval,
            shown_text=shown,
            text_sha256=text_sha256(shown),
            checks=checks,
        )
        with self._lock:
            self._pending[proposal.proposal_id] = proposal
        return proposal

    def pending(self) -> tuple[Proposal, ...]:
        with self._lock:
            return tuple(self._pending.values())

    def proposal(self, proposal_id: str) -> Proposal:
        with self._lock:
            found = self._pending.get(proposal_id)
        if found is None:
            raise HarnessRefusedError("UNKNOWN_PROPOSAL")
        return found

    def reject(self, proposal_id: str) -> None:
        with self._lock:
            if self._pending.pop(proposal_id, None) is None:
                raise HarnessRefusedError("UNKNOWN_PROPOSAL")

    def revise(self, proposal_id: str, text: str) -> Proposal:
        """The owner's corrected text: the old proposal is withdrawn, a new one made."""
        old = self.proposal(proposal_id)
        draft = replace(old.draft, text=text)
        new = self.propose(draft, max_cost=old.request.max_cost)
        with self._lock:
            self._pending.pop(proposal_id, None)
        return new

    def accept(
        self, proposal_id: str, device: DeviceApproval, *, shown_sha256: str | None = None
    ) -> ApprovedPost:
        """Verify the device's answer for a pending proposal; the approved post waits in
        ``take_approved``."""
        proposal = self.proposal(proposal_id)
        if shown_sha256 is not None and shown_sha256 != proposal.text_sha256:
            raise HarnessRefusedError("TEXT_CHANGED")
        post = self.verify(proposal.draft, proposal.request, device, expected=proposal.approval)
        post = replace(post, text_sha256=proposal.text_sha256)
        with self._lock:
            if self._pending.pop(proposal_id, None) is None:
                raise HarnessRefusedError("UNKNOWN_PROPOSAL")
            self._approved.append(post)
        return post

    def take_approved(self) -> tuple[ApprovedPost, ...]:
        with self._lock:
            taken = tuple(self._approved)
            self._approved.clear()
        return taken

    # ---------------------------------------------------------------- verifying

    def verify(
        self,
        draft: Draft,
        request: PostRequest,
        device: DeviceApproval,
        *,
        expected: ExactApproval,
    ) -> ApprovedPost:
        """The checks of one approval (see the module text)."""
        self._stop.check(request.account_id)
        account = self._book.account(request.account_id)
        if draft.account_id != account.account_id:
            raise HarnessRefusedError("ACCOUNT_MISMATCH")
        if request != self.request_for(draft, max_cost=request.max_cost):
            raise HarnessRefusedError("REQUEST_MISMATCH")
        self._checker.require(draft)
        approver = self._book.approver(account.account_id)
        signature = device.approver_signature
        if signature.key_id != approver.key_id or not approver.verify(
            self.message(request), signature
        ):
            raise HarnessRefusedError("APPROVER_SIGNATURE")
        signed = device.signed
        if type(signed) is not SignedApproval or signed.approval != expected:
            raise HarnessRefusedError("APPROVAL_MISMATCH")
        if not self._verifier.verify(signed):
            raise HarnessRefusedError("APPROVAL_SIGNATURE")
        exact = signed.approval
        action = self._action(
            request.destination_id,
            self._hasher(request.destination_id, request.path, request.body),
            request.max_cost,
        )
        if exact.action_hash != action:
            raise HarnessRefusedError("APPROVAL_ACTION")
        if str(exact.approver_id) != account.approver_id or exact.max_uses != 1:
            raise HarnessRefusedError("APPROVAL_TERMS")
        if int(self._wall.now().timestamp() * 1000) >= exact.expires_at_ms:
            raise HarnessRefusedError("APPROVAL_EXPIRED")
        return ApprovedPost(request=request, draft=draft, signed=signed)
