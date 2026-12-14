"""S1/S2: an SNS harness on the pre-3a chain (P1's send entrance, the ledger, the PEP),
with Fakes only: the model, the metrics, the owner's device, and the platforms (Threads
and Instagram are PEP destinations whose fake transport records the bytes; ``posts_on``
reads them back).

S2: each account posts through its own Run (``run-post-a``, ``run-post-b``), the model
through ``run-model``, and ``run-other`` is a Run outside the SNS harness. With
``folder`` the book and the post log are kept in an ``SnsFolder`` there; ``reopen`` makes
the harness anew on the same folder and the same P1 (a restart of the harness). The
signing keys are the device's (``FakeOwnerDevice``) and the test's: the harness gets
verifiers only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from agent_core.safety.approval import OwnerApprovalChannel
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
from agent_core_egress.request import canonicalize, request_hash
from agent_core_harness.accounts import (
    Account,
    AccountBook,
    Platform,
    account_document,
    book_message,
    default_limit,
    label_document,
    limit_document,
    pair_document,
    price_document,
    resume_document,
    stop_document,
)
from agent_core_harness.approval import ApprovalDesk, ApprovedPost
from agent_core_harness.budget import BudgetedModel, ModelAnswer
from agent_core_harness.checks import PostChecker
from agent_core_harness.metrics import PostMetrics
from agent_core_harness.posts import JSON_TYPE, PATHS, Draft
from agent_core_harness.publisher import PostLog, Publisher
from agent_core_harness.roles import Collector, Planner, Writer
from agent_core_harness.stop import SnsRuns, SnsStop
from agent_core_harness.store import FileOps, SnsFolder, SnsMarkFolder
from agent_core_harness.tips import pair_id, tokyo_today
from pre3a_support.chain import (
    _ID_SITE,
    _ID_TS,
    _OWNER_APPROVAL_KEY,
    DEC,
    SEAL_KEY,
    T0,
    TENANT,
    CallResult,
    Chain,
    body_of,
    owner_signer,
    p1_signer,
)
from sns_support.device import DeviceApprovalVerifier, FakeOwnerDevice, HmacVerifier

BOOK_ID = "sns-book-1"
BOOK_OWNER_KEY = b"s" * 32  # S3: the book's owner key (the ledger owner's is b"w" * 32)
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


POST_RUNS = {"acct-a": "run-post-a", "acct-b": "run-post-b"}


@dataclass
class World:
    chain: Chain
    folder: SnsFolder | None
    book: AccountBook
    log: PostLog
    runs: SnsRuns
    stops: SnsStop
    checker: PostChecker
    desk: ApprovalDesk
    publisher: Publisher
    model: FakeModel
    budgeted: BudgetedModel
    collector: Collector
    planner: Planner
    writer: Writer
    device: FakeOwnerDevice
    approvers: dict[str, HmacSha256Signer] = field(default_factory=dict)
    verifiers: dict[str, HmacVerifier] = field(default_factory=dict)

    # ---------------------------------------------------------------- the owner

    def owner_signs(self, kind: str, document: dict[str, object]) -> Signature:
        return book_owner_signer().sign(book_message(BOOK_ID, self.book.next_seq, kind, document))

    def add_account(self, account: Account, approver: HmacSha256Signer) -> None:
        verifier = verifier_of(approver)
        self.book.register(
            account,
            approver=verifier,
            owner_signature=self.owner_signs("ACCOUNT", account_document(account)),
        )
        self.approvers[account.account_id] = approver
        self.verifiers[approver.key_id] = verifier
        self.device.add_approver(account.account_id, approver)

    def approver_signer(self, account_id: str) -> HmacSha256Signer:
        return self.approvers[account_id]

    def set_limit(self, account_id: str, limit: int) -> None:
        self.book.change_limit(
            account_id,
            limit,
            owner_signature=self.owner_signs("LIMIT", limit_document(account_id, limit)),
        )

    def choose_label(self, account_id: str, label: str) -> None:
        """S4: the owner picks an account's AI label."""
        self.book.choose_label(
            account_id,
            label,
            owner_signature=self.owner_signs("LABEL", label_document(account_id, label)),
        )

    def record_pair(self, free_account_id: str, paid_account_id: str, title: str) -> str:
        """S5: the owner records a free tip and its paid article; the pair's id."""
        pair = pair_id(free_account_id, paid_account_id, title)
        document = pair_document(pair, free_account_id, paid_account_id, title)
        self.book.record_pair(document, owner_signature=self.owner_signs("PAIR", document))
        return pair

    def set_price(self, account_id: str, pair: str, yen: object) -> None:
        """S5: the owner prices a recorded pair's paid article."""
        document = price_document(account_id, pair, yen)
        self.book.set_price(document, owner_signature=self.owner_signs("PRICE", document))

    def stop(self, scope: str, reason: str = "owner") -> None:
        self.stop_with(scope, reason, self.owner_signs("STOP", stop_document(scope, reason)))

    def stop_with(self, scope: str, reason: str, signature: Signature) -> None:
        self.stops.stop(scope, reason, owner_signature=signature)

    def resume(self, scope: str) -> None:
        self.resume_with(scope, self.owner_signs("RESUME", resume_document(scope)))

    def resume_with(self, scope: str, signature: Signature) -> None:
        self.stops.resume(scope, owner_signature=signature)

    def attach_run(self, account_id: str, run_id: str) -> None:
        """A new post Run for ``account_id`` (the owner's spend approval lists it)."""
        approval_id = f"appr-{run_id}"
        self.chain.owner_spend_approval((f"plan-{run_id}", 100), approval_id=approval_id)
        self.chain.start_run(f"plan-{run_id}", run_id, approval_id=approval_id)
        self.runs.attach(account_id, run_id)

    # ---------------------------------------------------------------- the flow

    def approve(self, draft: Draft, *, max_cost: int = 5) -> ApprovedPost:
        """Propose, have the owner's device sign, and verify."""
        proposal = self.desk.propose(draft, max_cost=max_cost)
        return self.desk.accept(proposal.proposal_id, self.device.sign(proposal.challenge()))

    def publish(self, post: ApprovedPost) -> Any:
        return self.publisher.publish(post)

    def today(self) -> str:
        return self.publisher.day()

    def sent_bytes(self) -> int:
        return sent_bytes(self.chain)

    def other_call(self) -> CallResult:
        """A call of ``run-other``, a Run outside the SNS harness."""
        body = body_of("not an SNS post")
        return self.chain.call("run-other", self.chain.owner_approves(body, max_cost=5), body=body)

    def stop_during_check(self, scope: str, reason: str, sends: list[int]) -> None:
        """The next post's PEP check sets the stop ``scope`` while it waits."""
        assert self.chain.entrance is not None
        self.chain.entrance.use_pep(_StopDuringCheck(self, scope, reason, sends))

    # ---------------------------------------------------------------- a restart

    def reopen(self, *, ops: FileOps | None = None) -> World:
        """The harness made anew on the same folder and P1 (its memory is gone)."""
        assert self.folder is not None, "a world in memory cannot be reopened"
        self.folder.close()
        runs = SnsRuns(model_run=self.runs.model_run)
        for account_id in self.book.account_ids():
            run_id = self.runs.post_run(account_id)
            if run_id is not None:
                runs.attach(account_id, run_id)
        return _build(
            self.chain,
            folder=open_folder(self.folder.path, ops),
            runs=runs,
            device=self.device,
            approvers=dict(self.approvers),
            verifiers=dict(self.verifiers),
        )


class _StopDuringCheck:
    """A PEP port that sets an SNS stop while the post waits at its check."""

    def __init__(self, w: World, scope: str, reason: str, sends: list[int]) -> None:
        self.p3, self.w, self.scope, self.reason, self.sends = w.chain.p3, w, scope, reason, sends

    @property
    def pep_instance_id(self) -> Any:
        return self.p3.pep_instance_id

    def check(self, sealed: object, **kw: Any) -> Any:
        answer = self.p3.check(sealed, **kw)
        self.w.stop(self.scope, self.reason)
        return answer

    def grant_lease(self, ttl: float) -> None:
        self.p3.entrance.grant_lease(ttl)

    def send(self, *args: Any, **kw: Any) -> Any:
        self.sends.append(1)
        return self.p3.entrance.send(*args, **kw)

    def revoke(self, new_gen: int) -> Any:
        return self.p3.revoke(new_gen)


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


class RequestHashOf:
    """The request hash of a post (what the entrance hashes), from P3's destinations
    only (not the whole test chain, which holds the owner channel)."""

    def __init__(self, registry: Any) -> None:
        self._registry = registry

    def __call__(self, destination_id: str, path: str, body: bytes) -> str:
        built = canonicalize(
            self._registry.get(destination_id),
            method="POST",
            path=path,
            body=body,
            content_type=JSON_TYPE,
        )
        return request_hash(built, SEAL_KEY)


def approver_key(name: str) -> bytes:
    return name.encode().ljust(32, b"-")


def book_owner_signer() -> HmacSha256Signer:
    """S3: the book's owner key, not the ledger owner's (``owner_signer``)."""
    return HmacSha256Signer(key=BOOK_OWNER_KEY, key_id="sns-owner-1")


def approver(name: str) -> HmacSha256Signer:
    return HmacSha256Signer(key=approver_key(name), key_id=f"approver-{name}")


def verifier_of(signer: HmacSha256Signer) -> HmacVerifier:
    """The verify-only half of a test signer (the key bytes are the test's)."""
    name = signer.key_id.removeprefix("approver-")
    if signer.key_id == owner_signer().key_id:
        return HmacVerifier(b"w" * 32, signer.key_id)
    if signer.key_id == book_owner_signer().key_id:
        return HmacVerifier(BOOK_OWNER_KEY, signer.key_id)
    if signer.key_id == p1_signer().key_id:
        return HmacVerifier(b"p" * 32, signer.key_id)
    return HmacVerifier(approver_key(name), signer.key_id)


def marks_path(folder: Path) -> Path:
    """S3: the folder of the SNS folder's marks, beside it (made 0700 when missing)."""
    path = folder.with_name(f"{folder.name}-marks")
    if not path.exists():
        path.mkdir(mode=0o700)
    return path


def open_folder(folder: Path, ops: FileOps | None = None) -> SnsFolder:
    marks = SnsMarkFolder(marks_path(folder), book_id=BOOK_ID, ops=ops)
    return SnsFolder(folder, book_id=BOOK_ID, marks=marks, ops=ops)


def world(
    *,
    with_accounts: bool = True,
    folder: Path | None = None,
    ops: FileOps | None = None,
    with_tips: bool = False,
) -> World:
    """S4: ``with_tips`` adds the tip accounts ``acct-t`` (Threads, its own destination
    ``threads-t`` and Run ``run-post-t``; the AI label not picked; half of its free tips
    lead to ``acct-n``) and ``acct-n`` (note, paid articles)."""
    chain = Chain()
    chain.registry.register(
        platform_destination("threads-a", "threads.fake.test", PATHS[Platform.THREADS])
    )
    chain.registry.register(
        platform_destination("insta-b", "instagram.fake.test", PATHS[Platform.INSTAGRAM])
    )
    if with_tips:
        chain.registry.register(
            platform_destination("threads-t", "threads-t.fake.test", PATHS[Platform.THREADS])
        )
    chain.boot()
    plans = [("plan-model", 100), ("plan-post-a", 200), ("plan-post-b", 200), ("plan-other", 50)]
    if with_tips:
        plans.append(("plan-post-t", 200))
    chain.owner_spend_approval(*plans)
    chain.owner_opens_envelope("envl-1", amount=1000, monthly_cap=1000)
    chain.start_run("plan-model", "run-model")
    chain.start_run("plan-other", "run-other")
    runs = SnsRuns(model_run="run-model")
    if with_accounts:
        for account_id, run_id in POST_RUNS.items():
            chain.start_run(f"plan-post-{account_id[-1]}", run_id)
            runs.attach(account_id, run_id)
    if with_tips:
        chain.start_run("plan-post-t", "run-post-t")
        runs.attach("acct-t", "run-post-t")
    assert chain.entrance is not None

    hasher = RequestHashOf(chain.registry)
    device = FakeOwnerDevice(
        channel=OwnerApprovalChannel(_OWNER_APPROVAL_KEY),
        hasher=hasher,
        action=chain.entrance.approved_action,
    )
    w = _build(
        chain,
        folder=open_folder(folder, ops) if folder is not None else None,
        runs=runs,
        device=device,
        approvers={},
        verifiers={},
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
    if with_tips:
        for tip_account, signer in tip_accounts():
            w.add_account(tip_account, signer)
    return w


TIPS_GENRE = "AI の小技"


def tip_accounts() -> tuple[tuple[Account, HmacSha256Signer], ...]:
    """S4: a Threads tip account leading to a note account's paid articles."""
    free = account(
        "acct-t",
        Platform.THREADS,
        destination_id="threads-t",
        approver_key_id="approver-t",
        approver_n=4,
        genre=TIPS_GENRE,
    ).model_copy(
        update={
            "ai_label": "",
            "tips": True,
            "note_account_id": "acct-n",
            "note_url": "https://note.example/owner",
            "note_guide_percent": 50,
        }
    )
    paid = account(
        "acct-n",
        Platform.NOTE,
        destination_id=None,
        approver_key_id="approver-n",
        approver_n=5,
        genre=TIPS_GENRE,
    ).model_copy(update={"ai_label": "", "tips": True})
    return ((free, approver("t")), (paid, approver("n")))


def _build(
    chain: Chain,
    *,
    folder: SnsFolder | None,
    runs: SnsRuns,
    device: FakeOwnerDevice,
    approvers: dict[str, HmacSha256Signer],
    verifiers: dict[str, HmacVerifier],
) -> World:
    """The harness's objects on ``chain``: given verifiers only, never a signer."""
    assert chain.entrance is not None
    entrance = chain.entrance
    book = AccountBook(
        book_id=BOOK_ID,
        owner_verifier=HmacVerifier(BOOK_OWNER_KEY, book_owner_signer().key_id),
        ledger_owner=HmacVerifier(b"w" * 32, owner_signer().key_id),
        p1_key_ids=frozenset({p1_signer().key_id}),
        journal=folder.book if folder is not None else None,
        approvers=dict(verifiers),
    )
    log = PostLog(folder.posts if folder is not None else None)
    stops = SnsStop(book=book, runs=runs, closer=entrance)
    checker = PostChecker(
        book=book,
        scanner=chain.scanner,
        audit_key=AUDIT_KEY,
        history=log,
        banned_words=BANNED,
        today=tokyo_today(chain.wall),  # S5: the reader's day, Asia/Tokyo
    )

    hasher = RequestHashOf(chain.registry)
    desk = ApprovalDesk(
        book=book,
        checker=checker,
        verifier=DeviceApprovalVerifier(_OWNER_APPROVAL_KEY),
        hasher=hasher,
        action=entrance.approved_action,
        tenant_id=TENANT,
        site=SiteId("dev01"),
        wall=chain.wall,
        stop=stops,
    )
    publisher = Publisher(
        book=book,
        checker=checker,
        entrance=entrance,
        log=log,
        stop=stops,
        runs=runs,
        wall=chain.wall,
    )
    model = FakeModel()
    budgeted = BudgetedModel(
        model=model, ledger=chain.ledger, alloc_id="alloc-run-model", month=DEC, stop=stops
    )
    return World(
        chain=chain,
        folder=folder,
        book=book,
        log=log,
        runs=runs,
        stops=stops,
        checker=checker,
        desk=desk,
        publisher=publisher,
        model=model,
        budgeted=budgeted,
        collector=Collector(budgeted, max_cost=3),
        planner=Planner(budgeted, max_cost=3),
        writer=Writer(budgeted, max_cost=3),
        device=device,
        approvers=approvers,
        verifiers=verifiers,
    )
