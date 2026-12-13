"""S1: an SNS harness on the pre-3a chain (P1's send entrance, the ledger, the PEP), with
Fakes only: the model, the metrics, and the platforms (Threads and Instagram are PEP
destinations whose fake transport records the bytes; ``posts_on`` reads them back).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.types import Signature
from agent_core.types.ids import SiteId, UserId
from agent_core_egress.destination import (
    DataLabel,
    DataPolicy,
    Deployment,
    Destination,
    PolicyStatus,
    Purpose,
)
from agent_core_egress.request import request_hash
from agent_core_harness.accounts import (
    Account,
    AccountBook,
    Platform,
    account_document,
    book_message,
    default_limit,
    limit_document,
)
from agent_core_harness.approval import ApprovalDesk, ApprovedPost
from agent_core_harness.budget import BudgetedModel, ModelAnswer
from agent_core_harness.checks import PostChecker
from agent_core_harness.metrics import PostMetrics
from agent_core_harness.posts import PATHS, Draft
from agent_core_harness.publisher import PostLog, Publisher
from agent_core_harness.roles import Collector, Planner, Writer
from agent_core_harness.stop import EmergencyStop
from pre3a_support.chain import (
    _ID_SITE,
    _ID_TS,
    DEC,
    SEAL_KEY,
    T0,
    TENANT,
    Chain,
    owner_signer,
    p1_signer,
)

BOOK_ID = "sns-book-1"
AUDIT_KEY = b"x" * 32
BANNED = ("forbidden-word",)
SENTENCES = (
    "Morning light on the counter while the kettle warms up slowly.",
    "A quiet street market where every stall smells of citrus.",
    "Three small habits that keep a busy week calm and steady.",
    "The old bridge at dusk, painted orange by the last sun.",
    "Notes from a rainy afternoon spent reading by the window.",
    "Why the second cup tastes better than the first, maybe.",
    "Packing light: one bag, two shirts, and a paperback novel.",
    "A neighbourhood bakery that opens before the trains run.",
)


def platform_destination(destination_id: str, host: str, path: str) -> Destination:
    """A Fake platform behind the PEP: public data, one POST path."""
    return Destination(
        destination_id=destination_id,
        purpose=Purpose.API,
        deployment=Deployment.CLOUD,
        scheme="https",
        host=host,
        port=443,
        allowed_methods=frozenset({"POST"}),
        allowed_paths=(path,),
        allowed_headers=frozenset({"accept"}),
        allowed_labels=frozenset({DataLabel.PUBLIC}),
        credential_header="authorization",
        data_policy=DataPolicy(
            status=PolicyStatus.VERIFIED,
            verified_at=T0 - timedelta(days=10),
            expires_at=T0 + timedelta(days=80),
            evidence_ref="doc://sns-policy-review-1",
            reviewer="owner",
        ),
        max_request_bytes=8192,
        max_header_count=8,
        max_header_bytes=256,
        max_query_bytes=128,
    )


class FakeModel:
    """Answers by the prompt's first word: ``collect``, ``plan N``, ``write``."""

    def __init__(self, cost: int = 2) -> None:
        self.cost: Any = cost
        self.prompts: list[str] = []
        self.fail_next = False
        self._written = 0

    def complete(self, prompt: str, *, max_cost: int) -> ModelAnswer:
        self.prompts.append(prompt)
        if self.fail_next:
            self.fail_next = False
            raise TimeoutError("the fake model did not answer")
        head, _, rest = prompt.partition("\n")
        if head == "collect":
            genre = rest.splitlines()[0].removeprefix("genre: ")
            text = "\n".join(f"{genre} topic {i}" for i in range(1, 6))
        elif head.startswith("plan "):
            count = int(head.split()[1])
            text = "\n".join(rest.splitlines()[:count])
        else:
            text = SENTENCES[self._written % len(SENTENCES)]
            self._written += 1
        return ModelAnswer(text=text, cost=self.cost)


class FakeMetrics:
    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    def fetch(self, account_id: str, call_id: str) -> PostMetrics:
        self.asked.append((account_id, call_id))
        return PostMetrics(impressions=100, likes=7, replies=2)


def posts_on(chain: Chain, destination_id: str) -> list[dict[str, Any]]:
    """The bodies the Fake platform ``destination_id`` received (behind the PEP)."""
    out = []
    for conn in chain.p3.transport.connections:
        if conn.destination_id == destination_id and conn.received:
            out.append(json.loads(bytes(conn.received).split(b"\r\n\r\n", 1)[1]))
    return out


def sent_bytes(chain: Chain) -> int:
    return sum(len(c.received) for c in chain.p3.transport.connections)


@dataclass
class World:
    chain: Chain
    book: AccountBook
    log: PostLog
    stop: EmergencyStop
    checker: PostChecker
    desk: ApprovalDesk
    publisher: Publisher
    model: FakeModel
    budgeted: BudgetedModel
    collector: Collector
    planner: Planner
    writer: Writer
    approvers: dict[str, HmacSha256Signer] = field(default_factory=dict)

    def owner_signs(self, kind: str, document: dict[str, object]) -> Signature:
        return owner_signer().sign(book_message(BOOK_ID, self.book.next_seq, kind, document))

    def add_account(self, account: Account, approver: HmacSha256Signer) -> None:
        self.book.register(
            account,
            approver=approver,
            owner_signature=self.owner_signs("ACCOUNT", account_document(account)),
        )
        self.approvers[account.account_id] = approver

    def set_limit(self, account_id: str, limit: int) -> None:
        self.book.change_limit(
            account_id,
            limit,
            owner_signature=self.owner_signs("LIMIT", limit_document(account_id, limit)),
        )

    def approve(self, draft: Draft, *, max_cost: int = 5, approver: Any = None) -> ApprovedPost:
        request = self.desk.request_for(draft, max_cost=max_cost)
        signer = approver or self.approvers[draft.account_id]
        return self.desk.issue(
            draft, request, approver_signature=signer.sign(self.desk.message(request))
        )


def account(
    account_id: str,
    platform: Platform,
    *,
    destination_id: str | None,
    approver_key_id: str,
    approver_n: int,
    genre: str = "coffee",
    daily_limit: int | None = None,
) -> Account:
    return Account(
        account_id=account_id,
        platform=platform,
        owner="owner",
        brand=f"brand of {account_id}",
        genre=genre,
        daily_limit=daily_limit if daily_limit is not None else default_limit(platform),
        ai_label="[AI-assisted post]",
        approver_id=str(UserId.compose(_ID_SITE, _ID_TS, approver_n)),
        approver_key_id=approver_key_id,
        destination_id=destination_id,
        banned_words=(f"never-{account_id}",),
    )


def approver(name: str) -> HmacSha256Signer:
    return HmacSha256Signer(key=name.encode().ljust(32, b"-"), key_id=f"approver-{name}")


def world(*, with_accounts: bool = True) -> World:
    chain = Chain()
    chain.registry.register(
        platform_destination("threads-a", "threads.fake.test", PATHS[Platform.THREADS])
    )
    chain.registry.register(
        platform_destination("insta-b", "instagram.fake.test", PATHS[Platform.INSTAGRAM])
    )
    chain.boot()
    chain.owner_spend_approval(("plan-model", 100), ("plan-post", 200))
    chain.owner_opens_envelope("envl-1", amount=600, monthly_cap=600)
    chain.start_run("plan-model", "run-model")
    chain.start_run("plan-post", "run-post")
    assert chain.entrance is not None
    book = AccountBook(
        book_id=BOOK_ID,
        owner_verifier=owner_signer(),
        p1_key_ids=frozenset({p1_signer().key_id}),
    )
    log = PostLog()
    stop = EmergencyStop(ledger=chain.ledger)
    checker = PostChecker(
        book=book, scanner=chain.scanner, audit_key=AUDIT_KEY, history=log, banned_words=BANNED
    )

    def hasher(destination_id: str, path: str, body: bytes) -> str:
        return request_hash(chain.build(body, path, destination_id), SEAL_KEY)

    desk = ApprovalDesk(
        book=book,
        checker=checker,
        signer=chain.owner_channel,
        hasher=hasher,
        action=chain.entrance.approved_action,
        tenant_id=TENANT,
        site=SiteId("dev01"),
        wall=chain.wall,
        stop=stop,
    )
    publisher = Publisher(
        book=book, checker=checker, entrance=chain.entrance, log=log, stop=stop, wall=chain.wall
    )
    model = FakeModel()
    budgeted = BudgetedModel(
        model=model, ledger=chain.ledger, alloc_id="alloc-run-model", month=DEC, stop=stop
    )
    w = World(
        chain=chain,
        book=book,
        log=log,
        stop=stop,
        checker=checker,
        desk=desk,
        publisher=publisher,
        model=model,
        budgeted=budgeted,
        collector=Collector(budgeted, max_cost=3),
        planner=Planner(budgeted, max_cost=3),
        writer=Writer(budgeted, max_cost=3),
    )
    if with_accounts:
        w.add_account(
            account(
                "acct-a",
                Platform.THREADS,
                destination_id="threads-a",
                approver_key_id="approver-a",
                approver_n=2,
            ),
            approver("a"),
        )
        w.add_account(
            account(
                "acct-b",
                Platform.INSTAGRAM,
                destination_id="insta-b",
                approver_key_id="approver-b",
                approver_n=3,
                genre="travel",
            ),
            approver("b"),
        )
    return w
