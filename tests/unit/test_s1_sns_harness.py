"""S1: the SNS harness skeleton on Fakes (agent_core_harness).

The day's flow (collect, plan, write, check, approve, publish, measure) goes through the
pre-3a chain: every model call is held and charged on the spend ledger, every post goes
through P1's send entrance and the PEP to a Fake platform. What must not go out does not:
an unapproved or changed text, another account's approval or destination, a post over the
daily limit, a text without the AI label or with a secret, anything after the emergency
stop. Two accounts cannot use each other's keys, limits or approvals.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

import agent_core_harness
from agent_core.spend.errors import SpendRefusedError
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.types import Signature
from agent_core_harness.accounts import (
    ALL,
    DEFAULT_DAILY_LIMIT,
    Account,
    AccountBook,
    Platform,
    account_document,
    book_message,
    limit_document,
)
from agent_core_harness.approval import ApprovedPost, DeviceApproval, post_approval_message
from agent_core_harness.checks import PostChecker, similarity
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.metrics import weekly_report
from agent_core_harness.note import note_page
from agent_core_harness.posts import Draft, post_body
from agent_core_harness.publisher import PostLog, Publisher
from agent_core_harness.roles import Topic
from pre3a_support.chain import CANARY, SECRET, owner_signer, p1_signer
from sns_support.world import (
    AUDIT_KEY,
    BOOK_ID,
    SENTENCES,
    FakeMetrics,
    World,
    account,
    approver,
    book_owner_signer,
    posts_on,
    sent_bytes,
    verifier_of,
    world,
)

LABEL = "[AI-assisted post]"


def _refused(fn: Callable[..., object], *args: Any, **kw: Any) -> str:
    return _reason(lambda: fn(*args, **kw))


def _reason(call: Callable[[], object]) -> str:
    with pytest.raises((HarnessRefusedError, SpendRefusedError)) as exc:
        call()
    return str(getattr(exc.value, "reason", exc.value))


def _draft(account_id: str = "acct-a", text: str = "A calm first line.", **kw: Any) -> Draft:
    if account_id == "acct-b" and "image_refs" not in kw:
        kw["image_refs"] = ("img://cup-1",)
    return Draft(account_id=account_id, text=f"{text}\n{LABEL}", **kw)


def _issue(w: World, draft: Draft, request: Any, signature: Signature) -> ApprovedPost:
    """S2: the desk only verifies. The approver's ``signature`` with the owner's real
    approval of another post: the checks before the approval's own are what refuse."""
    other = w.approve(_draft(text="An unrelated approved line."))
    device = DeviceApproval(approver_signature=signature, signed=other.signed)
    return w.desk.verify(draft, request, device, expected=other.signed.approval)


def _texts(n: int) -> list[str]:
    return [
        "Morning light on the counter while the kettle warms up slowly.",
        "A quiet street market where every stall smells of citrus.",
        "Three small habits that keep a busy week calm and steady.",
        "The old bridge at dusk, painted orange by the last sun.",
    ][:n]


# ---------------------------------------------------------------- the day's flow


def test_one_day_collects_plans_writes_approves_publishes_and_measures() -> None:
    w = world()
    sent: dict[str, list[Any]] = {}
    for account_id in ("acct-a", "acct-b"):
        acct = w.book.account(account_id)
        topics = w.collector.collect(acct, ["source one", "source two"])
        assert len(topics) == 5
        picks = w.planner.plan(acct, topics, 2)
        assert picks == topics[:2]
        for topic in picks:
            images = ("img://1",) if acct.platform is Platform.INSTAGRAM else ()
            draft = w.writer.write(acct, topic, image_refs=images)
            assert w.checker.reasons(draft) == ()
            outcome = w.publisher.publish(w.approve(draft))
            assert (outcome.stage, outcome.reason) == ("SENT", "")
            sent.setdefault(account_id, []).append(outcome)
    # behind the PEP: each Fake platform got its own account's posts, with the AI label
    threads, insta = posts_on(w.chain, "threads-a"), posts_on(w.chain, "insta-b")
    assert [p["account_id"] for p in threads] == ["acct-a", "acct-a"]
    assert [p["account_id"] for p in insta] == ["acct-b", "acct-b"]
    assert all(LABEL in p["text"] and p["text"].endswith("#coffee") for p in threads)
    assert all(LABEL in p["caption"] and p["image_refs"] == ["img://1"] for p in insta)
    # every model call was held and charged on the ledger: 2 collect, 2 plan, 4 write
    model = w.chain.state().allocation("alloc-run-model")
    assert model is not None
    assert (model.actual_confirmed, model.pending_unknown) == (8 * 2, 0)
    holds = [e for e in w.chain.raw_store.entries if e.body.kind == "CALL_HOLD"]
    assert len([h for h in holds if getattr(h.body, "alloc_id", None) == "alloc-run-model"]) == 8
    assert all(w.chain.state().call_hold_settled(f"sns-model-{n}") for n in range(1, 9))
    # the answers come; the week is measured from the log
    assert w.chain.entrance is not None
    for outcomes in sent.values():
        for outcome in outcomes:
            w.chain.entrance.answer(outcome, actual=1)
    metrics = FakeMetrics()
    report = weekly_report(
        w.log, metrics, week_start=w.chain.wall.now().date(), account_ids=w.book.account_ids()
    )
    assert [(r.account_id, r.posts, r.impressions, r.likes) for r in report.rows] == [
        ("acct-a", 2, 200, 14),
        ("acct-b", 2, 200, 14),
    ]
    assert "acct-a: posts 2" in report.text()
    assert len(metrics.asked) == 4
    # a day outside the week counts nothing
    later = weekly_report(
        w.log,
        metrics,
        week_start=w.chain.wall.now().date() + timedelta(days=7),
        account_ids=["acct-a"],
    )
    assert later.rows[0].posts == 0


# ---------------------------------------------------------------- what does not go out


def test_an_unapproved_or_changed_text_is_not_sent() -> None:
    w = world()
    draft = _draft()
    approved = w.approve(draft)
    changed = _draft(text="A different line nobody approved.")
    request = w.desk.request_for(changed, max_cost=5)
    # the approver signed the first text: the desk refuses the second
    signature = w.approvers["acct-a"].sign(w.desk.message(approved.request))
    assert _reason(lambda: _issue(w, changed, request, signature)) == ("APPROVER_SIGNATURE")
    assert _reason(lambda: _issue(w, changed, approved.request, signature)) == "REQUEST_MISMATCH"
    # the first approval put on the changed text: the entrance refuses the action
    forged = ApprovedPost(request=request, draft=changed, signed=approved.signed)
    outcome = w.publisher.publish(forged)
    assert (outcome.stage, outcome.reason) == ("APPROVAL", "WRONG_ACTION")
    # the request's body changed under the approved draft: the publisher refuses
    tampered = replace(approved, request=replace(approved.request, body=request.body))
    assert _reason(lambda: w.publisher.publish(tampered)) == "BODY_MISMATCH"
    assert sent_bytes(w.chain) == 0
    # the approved text goes, once
    assert w.publisher.publish(approved).stage == "SENT"
    assert _reason(lambda: w.publisher.publish(approved)) == "OVERLAP"
    assert len(posts_on(w.chain, "threads-a")) == 1


def test_a_changed_path_is_refused_and_a_used_approval_stays_used_after_a_restart() -> None:
    w = world()
    approved = w.approve(_draft())
    moved = replace(approved, request=replace(approved.request, path="/v1/threads/other"))
    assert _reason(lambda: w.publisher.publish(moved)) == "PATH_MISMATCH"
    assert w.publisher.publish(approved).stage == "SENT"
    # S2: the post log is kept in a folder now (test_s2 R01/R02); a harness that lost
    # its log (an empty one) is still refused by the entrance's one-use approval
    log = PostLog()
    checker = PostChecker(book=w.book, scanner=w.chain.scanner, audit_key=AUDIT_KEY, history=log)
    assert w.chain.entrance is not None
    restarted = Publisher(
        book=w.book,
        checker=checker,
        entrance=w.chain.entrance,
        log=log,
        stop=w.stops,
        runs=w.runs,
        wall=w.chain.wall,
    )
    outcome = restarted.publish(approved)
    assert (outcome.stage, outcome.reason) == ("APPROVAL", "USED")
    assert len(posts_on(w.chain, "threads-a")) == 1


class _Broken:
    def call(self, *args: Any, **kw: Any) -> Any:
        raise ConnectionError("the entrance broke mid-call")


def test_a_post_whose_call_broke_counts_as_unknown_against_the_limit() -> None:
    w = world()
    w.set_limit("acct-a", 1)
    broken = Publisher(
        book=w.book,
        checker=w.checker,
        entrance=_Broken(),
        log=w.log,
        stop=w.stops,
        runs=w.runs,
        wall=w.chain.wall,
    )
    with pytest.raises(ConnectionError):
        broken.publish(w.approve(_draft()))
    assert [r.stage for r in w.log.records()] == ["UNKNOWN"]
    later = w.approve(_draft(text=_texts(2)[1]))
    assert _reason(lambda: w.publisher.publish(later)) == "DAILY_LIMIT"
    assert sent_bytes(w.chain) == 0


def test_an_approval_or_destination_of_one_account_is_not_valid_for_another() -> None:
    w = world()
    draft_a = _draft("acct-a")
    request_a = w.desk.request_for(draft_a, max_cost=5)
    # B's approver signs A's post: A's key only is asked
    by_b = w.approvers["acct-b"].sign(w.desk.message(request_a))
    assert _reason(lambda: _issue(w, draft_a, request_a, by_b)) == ("APPROVER_SIGNATURE")
    approved_a = w.approve(draft_a)
    # A's approval moved to B's destination, or put under B's draft
    to_b = replace(approved_a, request=replace(approved_a.request, destination_id="insta-b"))
    assert _reason(lambda: w.publisher.publish(to_b)) == "DESTINATION_MISMATCH"
    draft_b = _draft("acct-b")
    # A's request put under B's draft at the desk
    assert _reason(lambda: _issue(w, draft_b, request_a, by_b)) == ("ACCOUNT_MISMATCH")
    as_b = ApprovedPost(
        request=w.desk.request_for(draft_b, max_cost=5), draft=draft_b, signed=approved_a.signed
    )
    outcome = w.publisher.publish(as_b)
    assert (outcome.stage, outcome.reason) == ("APPROVAL", "WRONG_ACTION")
    mixed = ApprovedPost(request=approved_a.request, draft=draft_b, signed=approved_a.signed)
    assert _reason(lambda: w.publisher.publish(mixed)) == "ACCOUNT_MISMATCH"
    assert sent_bytes(w.chain) == 0


def test_the_daily_limit_is_agent_cores_and_only_the_owner_changes_it() -> None:
    w = world()
    assert w.book.limit("acct-a") == DEFAULT_DAILY_LIMIT[Platform.THREADS] == 50
    w.set_limit("acct-a", 2)
    for text in _texts(2):
        assert w.publisher.publish(w.approve(_draft(text=text))).stage == "SENT"
    third = w.approve(_draft(text=_texts(3)[2]))
    before = sent_bytes(w.chain)
    assert _reason(lambda: w.publisher.publish(third)) == "DAILY_LIMIT"
    assert sent_bytes(w.chain) == before
    # B's limit is its own
    assert w.book.limit("acct-b") == DEFAULT_DAILY_LIMIT[Platform.INSTAGRAM]
    assert w.publisher.publish(w.approve(_draft("acct-b"))).stage == "SENT"
    # the next UTC day counts again
    w.chain.wall.t += timedelta(days=1)
    fresh = w.approve(_draft(text=_texts(4)[3]))
    assert w.publisher.publish(fresh).stage == "SENT"
    # a limit signed by anyone but the owner, for another book, or replayed, is refused
    document = limit_document("acct-a", 40)
    seq = w.book.next_seq
    for signer in (
        w.approvers["acct-a"],
        p1_signer(),
        HmacSha256Signer(key=b"q" * 32, key_id=book_owner_signer().key_id),
        owner_signer(),  # S3: the ledger owner's key is not the book's
    ):
        sig = signer.sign(book_message(BOOK_ID, seq, "LIMIT", document))
        assert _refused(w.book.change_limit, "acct-a", 40, owner_signature=sig) in {
            "OWNER_SIGNATURE",
            "OWNER_KEY_IS_P1",
        }
    other_book = book_owner_signer().sign(book_message("sns-book-2", seq, "LIMIT", document))
    old_seq = book_owner_signer().sign(book_message(BOOK_ID, seq - 1, "LIMIT", document))
    for sig in (other_book, old_seq):
        assert _refused(w.book.change_limit, "acct-a", 40, owner_signature=sig) == (
            "OWNER_SIGNATURE"
        )
    signed_b = book_owner_signer().sign(
        book_message(BOOK_ID, seq, "LIMIT", limit_document("acct-b", 40))
    )
    assert _reason(lambda: w.book.change_limit("acct-a", 40, owner_signature=signed_b)) == (
        "OWNER_SIGNATURE"
    )
    assert w.book.limit("acct-a") == 2
    for bad in (0, 1001, True):
        assert _refused(w.set_limit, "acct-a", bad) == "BAD_LIMIT"


@pytest.mark.parametrize(
    ("draft", "reason"),
    [
        (Draft(account_id="acct-a", text="A line with no label at all."), "NO_AI_LABEL"),
        (_draft(text=f"The key is {SECRET} here."), "SECRET"),
        (_draft(text=f"A canary {CANARY} flies."), "SECRET"),
        (_draft("acct-b", text="A picture.", image_refs=(f"img://{SECRET}",)), "SECRET"),
        (_draft(text="This has a FORBIDDEN-WORD inside."), "BANNED_WORD"),
        (_draft(text="This says never-acct-a in it."), "BANNED_WORD"),
        (_draft(text="x" * 500), "TOO_LONG"),
        (_draft(text="Two tags.", hashtags=("#a", "#b")), "TOO_MANY_HASHTAGS"),
        (_draft(text="Bad tag.", hashtags=("no-hash",)), "BAD_HASHTAG"),
        (_draft("acct-b", text="No picture.", image_refs=()), "NO_IMAGE"),
        (_draft(text="   "), "EMPTY"),
        (_draft("acct-z"), "UNKNOWN_ACCOUNT"),
    ],
)
def test_a_text_the_checker_refuses_is_neither_approved_nor_sent(draft: Draft, reason: str) -> None:
    w = world()
    assert reason in w.checker.reasons(draft)
    if reason != "UNKNOWN_ACCOUNT":
        request = w.desk.request_for(draft, max_cost=5)
        sig = w.approvers[draft.account_id].sign(w.desk.message(request))
        assert _reason(lambda: _issue(w, draft, request, sig)) == (w.checker.reasons(draft)[0])
        # an ExactApproval made around the desk (the owner channel signs the exact request)
        # still meets the publisher's checker
        approved = w.chain.owner_approves(
            request.body, max_cost=5, path=request.path, destination_id=request.destination_id
        )
        forged = ApprovedPost(request=request, draft=draft, signed=approved.signed)
        assert _reason(lambda: w.publisher.publish(forged)) == (w.checker.reasons(draft)[0])
    assert sent_bytes(w.chain) == 0


def test_a_text_too_like_an_earlier_post_of_the_account_is_refused() -> None:
    w = world()
    first = _draft(text="Morning light on the counter while the kettle warms up.")
    assert w.publisher.publish(w.approve(first)).stage == "SENT"
    near = _draft(text="Morning light on the counter while the kettle warms up!")
    assert w.checker.reasons(near) == ("OVERLAP",)
    assert _reason(lambda: w.approve(near)) == "OVERLAP"
    # approved before the first went out: the publisher checks again
    w2 = world()
    a1, a2 = w2.approve(first), w2.approve(near)
    assert w2.publisher.publish(a1).stage == "SENT"
    assert _reason(lambda: w2.publisher.publish(a2)) == "OVERLAP"
    # another account's history is not this one's; the label alone is no overlap
    assert w.checker.reasons(_draft("acct-b", text=first.text.split("\n")[0])) == ()
    assert similarity("abc", "abc") == 1.0
    assert similarity("", "x") == 0.0
    assert similarity("Morning light today", "Evening rain tonight") < 0.6


def test_an_owner_made_exact_approval_meets_the_publishers_checks_only() -> None:
    """The owner's ExactApproval of a request the desk would not have issued (no
    approver's signature) still meets every check of the publisher and the entrance:
    the desk is where the approver is asked, the publisher where the checks repeat."""
    w = world()
    draft = _draft()
    request = w.desk.request_for(draft, max_cost=5)
    approved = w.chain.owner_approves(
        request.body, max_cost=5, path=request.path, destination_id=request.destination_id
    )
    post = ApprovedPost(request=request, draft=draft, signed=approved.signed)
    assert w.publisher.publish(post).stage == "SENT"


# ---------------------------------------------------------------- the emergency stop


def test_after_the_emergency_stop_nothing_goes_out() -> None:
    """S2: the SNS stop (scope ``ALL``, the owner's signed record) stops the SNS Runs
    and sends; the ledger's stop (MONTH_STOP) is not touched (test_s2 R07-R11)."""
    w = world()
    ready = w.approve(_draft())
    w.stop(ALL, "owner pressed stop")
    assert w.stops.stopped() == "owner pressed stop"
    assert _reason(lambda: w.stop(ALL, "second")) == "ALREADY_STOPPED"
    assert w.stops.stopped() == "owner pressed stop"
    assert w.chain.ledger.spending_stopped is None
    assert _reason(lambda: w.publisher.publish(ready)) == "SNS_STOPPED"
    assert _reason(lambda: w.approve(_draft(text="Another line."))) == "SNS_STOPPED"
    assert _reason(lambda: w.budgeted.complete("collect\ngenre: x", max_cost=1)) == "SNS_STOPPED"
    acct = w.book.account("acct-a")
    assert _reason(lambda: w.collector.collect(acct, [])) == "SNS_STOPPED"
    # the entrance itself refuses too: the post Run is finished
    assert w.chain.entrance is not None
    assert "run-post-a" not in w.chain.entrance.open_runs
    outcome = w.chain.entrance.call(
        "run-post-a",
        ready.signed,
        destination_id="threads-a",
        method="POST",
        path=ready.request.path,
        body=ready.request.body,
        content_type="application/json",
        labels=frozenset(),
        max_cost=5,
    )
    # the finished Run's binding is used up: the entrance refuses before the PEP
    assert (outcome.stage, outcome.reason) == ("BINDING", "BINDING_CONSUMED")
    assert sent_bytes(w.chain) == 0


def test_a_post_waiting_at_the_peps_check_is_not_sent_after_the_stop() -> None:
    w = world()
    ready = w.approve(_draft())
    sends: list[int] = []
    w.stop_during_check(ALL, "stop while waiting", sends)
    outcome = w.publisher.publish(ready)
    assert (outcome.stage, outcome.reason) == ("PERMIT", "RUN_FINISHED")
    assert (sends, sent_bytes(w.chain)) == ([], 0)


# ---------------------------------------------------------------- two accounts


def test_two_accounts_share_no_approver_key_and_no_destination() -> None:
    w = world()
    shared_key = account(
        "acct-c",
        Platform.THREADS,
        destination_id="threads-c",
        approver_key_id="approver-a",
        approver_n=4,
    )
    assert _reason(lambda: w.add_account(shared_key, approver("a"))) == "APPROVER_KEY_SHARED"
    shared_dest = account(
        "acct-c",
        Platform.THREADS,
        destination_id="threads-a",
        approver_key_id="approver-c",
        approver_n=4,
    )
    assert _reason(lambda: w.add_account(shared_dest, approver("c"))) == "DESTINATION_SHARED"
    wrong_key = account(
        "acct-c",
        Platform.THREADS,
        destination_id="threads-c",
        approver_key_id="approver-c",
        approver_n=4,
    )
    assert _reason(lambda: w.add_account(wrong_key, approver("d"))) == "APPROVER_KEY_MISMATCH"
    owners = replace_key(wrong_key, "owner-spend-1")
    assert _reason(lambda: w.add_account(owners, owner_signer())) == "APPROVER_KEY_NOT_ITS_OWN"
    p1 = replace_key(wrong_key, "p1-spend-1")
    assert _reason(lambda: w.add_account(p1, p1_signer())) == "APPROVER_KEY_NOT_ITS_OWN"
    again = account(
        "acct-a",
        Platform.THREADS,
        destination_id="threads-z",
        approver_key_id="approver-z",
        approver_n=4,
    )
    assert _reason(lambda: w.add_account(again, approver("z"))) == "ACCOUNT_TAKEN"
    w.add_account(wrong_key, approver("c"))
    assert w.book.account_ids() == ("acct-a", "acct-b", "acct-c")
    # a limit change of one account leaves the other's
    w.set_limit("acct-c", 3)
    assert (w.book.limit("acct-a"), w.book.limit("acct-c")) == (50, 3)


def replace_key(acct: Account, key_id: str) -> Account:
    return acct.model_copy(update={"approver_key_id": key_id})


def test_the_book_takes_an_account_only_on_the_owners_signature() -> None:
    w = world(with_accounts=False)
    acct = account(
        "acct-a",
        Platform.THREADS,
        destination_id="threads-a",
        approver_key_id="approver-a",
        approver_n=2,
    )
    document = account_document(acct)
    for sig in (
        approver("a").sign(book_message(BOOK_ID, 1, "ACCOUNT", document)),
        book_owner_signer().sign(book_message(BOOK_ID, 2, "ACCOUNT", document)),
        book_owner_signer().sign(book_message(BOOK_ID, 1, "LIMIT", document)),
        book_owner_signer().sign(book_message("sns-book-2", 1, "ACCOUNT", document)),
        owner_signer().sign(book_message(BOOK_ID, 1, "ACCOUNT", document)),  # S3
    ):
        assert _refused(w.book.register, acct, approver=approver("a"), owner_signature=sig) == (
            "OWNER_SIGNATURE"
        )
    p1 = p1_signer().sign(book_message(BOOK_ID, 1, "ACCOUNT", document))
    assert _reason(lambda: w.book.register(acct, approver=approver("a"), owner_signature=p1)) == (
        "OWNER_KEY_IS_P1"
    )
    assert w.book.account_ids() == ()
    w.add_account(acct, approver("a"))
    assert w.book.records[0][:2] == (1, "ACCOUNT")
    assert _reason(lambda: w.book.account("acct-b")) == "UNKNOWN_ACCOUNT"
    assert _reason(lambda: w.book.limit("acct-b")) == "UNKNOWN_ACCOUNT"
    assert _reason(lambda: w.set_limit("acct-b", 3)) == "UNKNOWN_ACCOUNT"
    with pytest.raises(ValueError, match="P1"):
        AccountBook(
            book_id=BOOK_ID,
            owner_verifier=verifier_of(p1_signer()),
            ledger_owner=verifier_of(owner_signer()),
            p1_key_ids=frozenset({"p1-spend-1"}),
        )
    with pytest.raises(ValueError, match="book_id"):
        AccountBook(
            book_id="Bad Id",
            owner_verifier=verifier_of(book_owner_signer()),
            ledger_owner=verifier_of(owner_signer()),
        )
    with pytest.raises(ValueError, match="note account"):
        account("acct-n", Platform.NOTE, destination_id="x-1", approver_key_id="k-n", approver_n=5)


class _LaxVerifier:
    """A verifier that compares no key id (the desk must not rely on it to)."""

    def __init__(self, key_id: str) -> None:
        self.key_id = key_id

    def verify(self, message: bytes, signature: Signature) -> bool:
        return True


def test_the_desk_compares_the_approvers_key_id_itself() -> None:
    w = world()
    acct = account(
        "acct-c",
        Platform.THREADS,
        destination_id="threads-c",
        approver_key_id="approver-c",
        approver_n=4,
    )
    w.book.register(
        acct,
        approver=_LaxVerifier("approver-c"),
        owner_signature=w.owner_signs("ACCOUNT", account_document(acct)),
    )
    draft = _draft("acct-c")
    request = w.desk.request_for(draft, max_cost=5)
    other = Signature(key_id="approver-x", value="0" * 64)
    assert _reason(lambda: _issue(w, draft, request, other)) == ("APPROVER_SIGNATURE")


def test_the_approval_message_names_the_book_account_destination_body_and_cost() -> None:
    w = world()
    request = w.desk.request_for(_draft(), max_cost=5)
    base = post_approval_message(BOOK_ID, request)
    assert base.startswith(b"agent-core/v1/sns/post-approval\x00")
    for changed in (
        replace(request, account_id="acct-b"),
        replace(request, destination_id="insta-b"),
        replace(request, path="/v1/other"),
        replace(request, body=request.body + b" "),
        replace(request, max_cost=6),
    ):
        assert post_approval_message(BOOK_ID, changed) != base
    assert post_approval_message("sns-book-2", request) != base


# ---------------------------------------------------------------- the model's budget


def test_a_model_call_is_held_and_charged_and_an_unknown_one_counts_in_full() -> None:
    w = world()

    def view() -> Any:
        return w.chain.state().allocation("alloc-run-model")

    assert w.budgeted.complete("write one", max_cost=4) == SENTENCES[0]
    assert (view().actual_confirmed, view().pending_unknown) == (2, 0)
    w.model.fail_next = True
    with pytest.raises(TimeoutError):
        w.budgeted.complete("write two", max_cost=4)
    assert (view().actual_confirmed, view().pending_unknown) == (2, 4)
    assert w.chain.state().call_hold_settled("sns-model-2")
    for bad in (5, -1, "2", None):
        w.model.cost = bad
        assert _reason(lambda: w.budgeted.complete("write three", max_cost=4)) == "MODEL_COST"
    assert view().pending_unknown == 4 + 4 * 4
    w.model.cost = 4
    assert w.budgeted.complete("write four", max_cost=4)
    assert view().actual_confirmed == 6
    for bad_cost in (0, -3, True):
        assert _refused(w.budgeted.complete, "x", max_cost=bad_cost) == "BAD_COST"
    # over the Run's plan: the ledger refuses the hold, the model is not asked
    asked = len(w.model.prompts)
    assert _reason(lambda: w.budgeted.complete("write big", max_cost=90)) == "ABOVE_ALLOCATION"
    assert len(w.model.prompts) == asked
    w.chain.ledger.stop_spending("G18_STOP")
    assert _reason(lambda: w.budgeted.complete("write five", max_cost=1)) == "SPENDING_STOPPED"
    assert len(w.model.prompts) == asked


def test_the_planner_takes_only_topics_it_was_given() -> None:
    w = world()
    acct = w.book.account("acct-a")
    topics = (Topic("coffee topic 1"), Topic("coffee topic 2"))
    assert w.planner.plan(acct, topics, 0) == ()
    assert w.planner.plan(acct, (), 3) == ()
    w.model.prompts.clear()

    class _Odd:
        def complete(self, prompt: str, *, max_cost: int) -> Any:
            from agent_core_harness.budget import ModelAnswer

            return ModelAnswer("not a topic\ncoffee topic 2\ncoffee topic 2\ncoffee topic 1", 1)

    w.budgeted._model = _Odd()
    assert w.planner.plan(acct, topics, 1) == (Topic("coffee topic 2"),)
    assert w.planner.plan(acct, topics, 5) == (Topic("coffee topic 2"), Topic("coffee topic 1"))


# ---------------------------------------------------------------- note


def test_the_note_page_is_made_after_the_checks_and_is_never_sent() -> None:
    w = world()
    note = account(
        "acct-n", Platform.NOTE, destination_id=None, approver_key_id="approver-n", approver_n=5
    )
    w.add_account(note, approver("n"))
    assert w.book.limit("acct-n") == DEFAULT_DAILY_LIMIT[Platform.NOTE]
    draft = w.writer.write(
        w.book.account("acct-n"), Topic("A slow Sunday"), image_refs=("img://n1",)
    )
    page = note_page(draft, book=w.book, checker=w.checker, stop=w.stops)
    assert page.title == "A slow Sunday"
    text = page.text()
    assert text.startswith("# A slow Sunday\n\n")
    for part in (LABEL, "![](img://n1)", "#coffee"):
        assert part in text
    untitled = replace(draft, title=None)
    assert _reason(lambda: note_page(untitled, book=w.book, checker=w.checker, stop=w.stops)) == (
        "NO_TITLE"
    )
    assert _reason(lambda: note_page(_draft(), book=w.book, checker=w.checker, stop=w.stops)) == (
        "NOT_NOTE"
    )
    assert _reason(lambda: w.desk.request_for(draft, max_cost=5)) == "MANUAL_ONLY"
    assert _reason(lambda: post_body(w.book.account("acct-n"), draft)) == "MANUAL_ONLY"
    w.stop("acct-n", "stop")
    assert _reason(lambda: note_page(draft, book=w.book, checker=w.checker, stop=w.stops)) == (
        "ACCOUNT_STOPPED"
    )
    w.resume("acct-n")
    w.stop(ALL, "stop")
    assert _reason(lambda: note_page(draft, book=w.book, checker=w.checker, stop=w.stops)) == (
        "SNS_STOPPED"
    )
    assert sent_bytes(w.chain) == 0


# ---------------------------------------------------------------- the package's place


_CORE = (
    "agent_core",
    "agent_core_cli",
    "agent_core_broker",
    "agent_core_supervisor",
    "agent_core_egress",
)


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_the_core_never_imports_the_harness_and_the_harness_goes_through_the_entrance() -> None:
    src = Path(agent_core_harness.__file__).resolve().parents[1]
    for package in _CORE:
        for path in (src / package).rglob("*.py"):
            assert not any(n.split(".")[0] == "agent_core_harness" for n in _imports(path)), path
    modules = {p.name: _imports(p) for p in (src / "agent_core_harness").rglob("*.py")}
    screen = modules.pop("web.py")  # S2: the approval screen, a server on loopback only
    harness = set().union(*modules.values())
    # no transport, no egress internals, no storage: sending is the entrance's
    forbidden = ("agent_core_egress", "agent_core.adapters", "socket", "http", "urllib", "sqlite3")
    for name in forbidden:
        assert not any(n == name or n.startswith(name + ".") for n in harness), name
    # the screen serves (http.server) and reads its forms (urllib.parse); it opens no
    # connection and no other part imports it
    served = {"socket", "socketserver", "http", "http.server", "urllib.parse"}
    for name in forbidden:
        assert not any(
            (n == name or n.startswith(name + ".")) and n not in served for n in screen
        ), name
    assert not any(n == "agent_core_harness.web" for n in harness)
