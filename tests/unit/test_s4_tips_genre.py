"""S4: the SNS harness for its first genre, practical AI tips (free on Threads, the full
method in a paid note article).

1. A tip carries the record of its check (tool, version, date, the steps' result); a tip
   without one is never shown for approval (``NOT_VERIFIED``). A record older than the
   account's ``verify_days`` (90 by default) is old (``STALE``): a repost or a quote in a
   paid article needs a new check first.
2. The checker refuses hype (a list the book can add to) and a promotional URL (a query
   name or a registered domain) without a PR mark.
3. The planner pairs a free tip (Threads) with a paid article (note); the free post ends
   with a guide to the article at the book's rate; the note page marks where the paid part
   starts and has a price field the owner fills in by hand.
4. The AI label has three default choices; until the owner picks one, the approval screen
   warns.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from pydantic import ValidationError

from agent_core_harness.accounts import Account, Platform, label_document
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.note import note_page
from agent_core_harness.posts import Draft
from agent_core_harness.roles import Topic
from agent_core_harness.tips import (
    AI_LABEL_CHOICES,
    PAID_MARK,
    Verification,
    guide_due,
)
from agent_core_harness.web import ApprovalWeb
from pre3a_support.chain import T0
from sns_support.web_client import get
from sns_support.world import (
    World,
    account,
    approver,
    posts_on,
    world,
)

TODAY = T0.date()
CHOICES = (
    "この投稿は AI の手を借りて作っています",
    "AI で下書きし、人が確認しています",
    "#AI生成",
)
TIP = "ChatGPT の会話を要約させるときは、最後に「三行で」と付けると短くまとまります。"


def checked(days_ago: int = 0, **kw: object) -> Verification:
    fields: dict[str, object] = {
        "tool": "ExampleAI",
        "version": "1.2.3",
        "checked_on": TODAY - timedelta(days=days_ago),
        "steps": "手順 1〜3 を実行し、説明どおりの結果を得た",
        "passed": True,
    }
    fields.update(kw)
    return Verification(**fields)  # type: ignore[arg-type]


def tip(text: str = TIP, *, record: Verification | None = None, **kw: object) -> Draft:
    return Draft(
        account_id="acct-t",
        text=f"{text}\n{CHOICES[0]}",
        verification=record,
        **kw,  # type: ignore[arg-type]
    )


def plain(text: str, account_id: str = "acct-a", **kw: object) -> Draft:
    return Draft(account_id=account_id, text=f"{text}\n[AI-assisted post]", **kw)  # type: ignore[arg-type]


def note_draft(text: str = TIP, **kw: object) -> Draft:
    return Draft(
        account_id="acct-n",
        text=f"{text}\n{PAID_MARK}\n詳しい手順はここから。\n{CHOICES[0]}",
        title="要約の小技",
        **kw,  # type: ignore[arg-type]
    )


@pytest.fixture
def w() -> World:
    return world(with_tips=True)


def _note(w: World, draft: Draft):  # type: ignore[no-untyped-def]
    return note_page(draft, book=w.book, checker=w.checker, stop=w.stops)


# ------------------------------------------------------------------ 1. the check record


def test_t01_a_tip_without_a_record_is_not_shown(w: World) -> None:
    draft = tip()
    assert "NOT_VERIFIED" in w.checker.reasons(draft)
    with pytest.raises(HarnessRefusedError) as exc:
        w.desk.propose(draft, max_cost=5)
    assert exc.value.reason == "NOT_VERIFIED"
    assert w.desk.pending() == ()


@pytest.mark.parametrize(
    "record",
    [
        checked(passed=False),
        checked(days_ago=-1),
        checked(tool=""),
        checked(tool="   "),
        checked(version=""),
        checked(version="\t"),
        checked(steps=""),
        checked(steps="  "),
    ],
)
def test_t02_a_failed_future_or_blank_record_is_not_a_record(
    w: World, record: Verification
) -> None:
    draft = tip(record=record)
    assert "NOT_VERIFIED" in w.checker.reasons(draft)
    with pytest.raises(HarnessRefusedError) as exc:
        w.desk.propose(draft, max_cost=5)
    assert exc.value.reason == "NOT_VERIFIED"
    assert w.desk.pending() == ()


def test_t03_a_checked_tip_is_shown_with_its_record_and_sent(w: World) -> None:
    draft = tip(record=checked(days_ago=3))
    assert w.checker.reasons(draft) == ()
    p = w.desk.propose(draft, max_cost=5)
    page = get(ApprovalWeb(w.desk), f"/draft/{p.proposal_id}").text
    assert "ExampleAI" in page
    assert "1.2.3" in page
    assert (TODAY - timedelta(days=3)).isoformat() in page
    assert "手順 1〜3 を実行し" in page
    assert "古い" not in page
    post = w.desk.accept(p.proposal_id, w.device.sign(p.challenge()))
    w.publish(post)
    assert len(posts_on(w.chain, "threads-t")) == 1


def test_t04_after_90_days_a_tip_is_old_and_refused(w: World) -> None:
    assert w.checker.reasons(tip(record=checked(days_ago=90))) == ()
    old = tip(record=checked(days_ago=91))
    found = w.checker.reasons(old)
    assert "STALE" in found
    assert "NOT_VERIFIED" not in found
    p = w.desk.propose(old, max_cost=5)  # shown, with the old mark
    page = get(ApprovalWeb(w.desk), f"/draft/{p.proposal_id}").text
    assert "古い" in page
    assert "確かめ直し" in page
    with pytest.raises(HarnessRefusedError) as exc:
        w.desk.accept(p.proposal_id, w.device.sign(p.challenge()))
    assert exc.value.reason == "STALE"
    assert posts_on(w.chain, "threads-t") == []


def test_t05_a_tip_that_grows_old_before_it_is_sent_is_not_sent(w: World) -> None:
    post = w.approve(tip(record=checked(days_ago=90)))
    w.chain.wall.t += timedelta(days=1)
    with pytest.raises(HarnessRefusedError) as exc:
        w.publish(post)
    assert exc.value.reason == "STALE"
    assert posts_on(w.chain, "threads-t") == []
    # checked again: the same tip with a new record goes out
    w.chain.wall.t -= timedelta(days=1)
    w.publish(w.approve(tip(record=checked(days_ago=0))))
    assert len(posts_on(w.chain, "threads-t")) == 1


def test_t06_the_days_are_the_books(w: World) -> None:
    short = account(
        "acct-s",
        Platform.THREADS,
        destination_id="threads-s",
        approver_key_id="approver-s",
        approver_n=9,
    )
    short = short.model_copy(update={"tips": True, "verify_days": 30})
    w.add_account(short, approver("s"))
    fresh = Draft(account_id="acct-s", text=f"{TIP}\n[AI-assisted post]")
    assert w.checker.reasons(replace(fresh, verification=checked(days_ago=30))) == ()
    assert "STALE" in w.checker.reasons(replace(fresh, verification=checked(days_ago=31)))
    assert Account.model_fields["verify_days"].default == 90
    for bad in (0, -1, 3651, True, "90"):
        with pytest.raises(ValidationError):
            Account.model_validate({**short.model_dump(), "verify_days": bad})


def test_t07_a_paid_article_that_quotes_an_old_tip_is_refused(w: World) -> None:
    assert _note(w, note_draft(verification=checked(), quotes=(checked(days_ago=10),)))
    draft = note_draft(verification=checked(), quotes=(checked(days_ago=10), checked(91)))
    assert "STALE" in w.checker.reasons(draft)
    with pytest.raises(HarnessRefusedError) as exc:
        _note(w, draft)
    assert exc.value.reason == "STALE"
    bad = note_draft(verification=checked(), quotes=(checked(passed=False),))
    with pytest.raises(HarnessRefusedError) as exc:
        _note(w, bad)
    assert exc.value.reason == "NOT_VERIFIED"
    with pytest.raises(HarnessRefusedError) as exc:
        _note(w, note_draft())
    assert exc.value.reason == "NOT_VERIFIED"
    with pytest.raises(HarnessRefusedError) as exc:
        _note(w, note_draft(verification=checked(91)))
    assert exc.value.reason == "STALE"


def test_t08_an_account_outside_the_genre_needs_no_record(w: World) -> None:
    assert w.checker.reasons(plain("A quiet street market at noon.")) == ()
    assert Account.model_fields["tips"].default is False


# ------------------------------------------------------------------ 2. hype and promotion


@pytest.mark.parametrize(
    "text",
    [
        "このやり方なら誰でも必ずうまくいきます。",
        "この方法で絶対に稼げる。",
        "成功率 100% の小技です。",
        "成功率 \uff11\uff10\uff10\uff05 の小技です。",
        "この方法で絶対 に 稼げる。",
    ],
)
def test_t09_hype_is_refused_on_every_account(w: World, text: str) -> None:
    assert "HYPE" in w.checker.reasons(tip(text, record=checked()))
    assert "HYPE" in w.checker.reasons(plain(text))
    with pytest.raises(HarnessRefusedError) as exc:
        w.approve(plain(text))
    assert exc.value.reason == "HYPE"


def test_t10_the_book_adds_hype_words(w: World) -> None:
    more = account(
        "acct-h",
        Platform.THREADS,
        destination_id="threads-h",
        approver_key_id="approver-h",
        approver_n=8,
    ).model_copy(update={"hype_words": ("月収7桁",)})
    w.add_account(more, approver("h"))
    text = "この型で月収\uff17桁も見えてきます。"
    assert "HYPE" in w.checker.reasons(
        Draft(account_id="acct-h", text=f"{text}\n[AI-assisted post]")
    )
    assert "HYPE" not in w.checker.reasons(plain(text))


@pytest.mark.parametrize(
    "url",
    [
        "https://shop.example/item?tag=abc-22",
        "https://shop.example/item?TAG=abc-22",
        "https://shop.example/item?x=1&%74ag=abc",
        "https://px.example/svt/ejp?a8mat=3ABC",
        "\uff48\uff54\uff54\uff50\uff53://shop.example/item?tag=abc",
        "https://shop.example/item?tag=abcはこちら",
        "shop.example/item?tag=abc",
    ],
)
def test_t11_an_affiliate_query_needs_a_pr_mark(w: World, url: str) -> None:
    text = f"使った道具はこちら {url}"
    assert "PROMO_WITHOUT_PR" in w.checker.reasons(plain(text))
    assert "PROMO_WITHOUT_PR" in w.checker.reasons(tip(text, record=checked()))
    assert "PROMO_WITHOUT_PR" in w.checker.reasons(plain(f"{text} #PROMPT"))
    for mark in ("#PR", "【広告】", "#pr"):
        assert "PROMO_WITHOUT_PR" not in w.checker.reasons(plain(f"{text} {mark}"))
    assert "PROMO_WITHOUT_PR" not in w.checker.reasons(plain(f"{text}", hashtags=("#PR",)))


def test_t12_registered_domains_queries_and_marks_are_the_books(w: World) -> None:
    more = account(
        "acct-p",
        Platform.THREADS,
        destination_id="threads-p",
        approver_key_id="approver-p",
        approver_n=7,
    ).model_copy(
        update={
            "promo_domains": ("aff.example",),
            "promo_queries": ("mid",),
            "pr_marks": ("\uff08プロモーション\uff09",),
        }
    )
    w.add_account(more, approver("p"))

    def found(text: str) -> tuple[str, ...]:
        return w.checker.reasons(Draft(account_id="acct-p", text=f"{text}\n[AI-assisted post]"))

    assert "PROMO_WITHOUT_PR" in found("見て https://aff.example/x")
    assert "PROMO_WITHOUT_PR" in found("見て https://www.AFF.example/x")
    assert "PROMO_WITHOUT_PR" in found("見て https://shop.example/x?mid=9")
    assert "PROMO_WITHOUT_PR" in found("見て https://aff.exampleはこちら")
    assert "PROMO_WITHOUT_PR" in found("見て aff.example/x")
    assert "PROMO_WITHOUT_PR" in found("見て https://user@aff.example:8443/x")
    assert "PROMO_WITHOUT_PR" not in found("見て https://notaff.example/x")
    assert "PROMO_WITHOUT_PR" not in found("見て https://aff.example.other.test/x")
    assert "PROMO_WITHOUT_PR" not in found("見て https://shop.example/x?page=2")
    assert "PROMO_WITHOUT_PR" not in found("見て https://aff.example/x\uff08プロモーション\uff09")
    # another account knows none of these
    assert "PROMO_WITHOUT_PR" not in w.checker.reasons(plain("見て https://aff.example/x"))


def test_t13_a_promotional_url_in_a_note_title_counts(w: World) -> None:
    draft = note_draft(verification=checked())
    draft = replace(draft, title="道具 https://shop.example/i?tag=z")
    assert "PROMO_WITHOUT_PR" in w.checker.reasons(draft)


# ------------------------------------------------------------------ 3. free and paid


def test_t14_the_planner_pairs_a_free_tip_with_a_paid_article(w: World) -> None:
    free, paid = w.book.account("acct-t"), w.book.account("acct-n")
    topics = tuple(Topic(f"AI の小技 {i}") for i in range(1, 6))
    pairs = w.planner.pair(free, paid, topics, 4)
    assert len(pairs) == 4
    assert [p.topic for p in pairs] == list(topics[:4])
    assert len({p.pair_id for p in pairs}) == 4
    assert [p.guide for p in pairs] == [False, True, False, True]  # the book's 50 %
    for p in pairs:
        assert (p.free_account_id, p.paid_account_id) == ("acct-t", "acct-n")
        record = checked()
        free_draft, paid_draft = w.writer.write_pair(p, free, paid, record)
        assert free_draft.account_id == "acct-t"
        assert paid_draft.account_id == "acct-n"
        assert free_draft.pair_id == paid_draft.pair_id == p.pair_id
        assert free_draft.verification == paid_draft.verification == record
        assert paid_draft.title == p.topic.title
        has_guide = f"「{p.topic.title}」" in free_draft.text
        assert has_guide is p.guide
        assert ("https://note.example/owner" in free_draft.text) is p.guide
        assert paid_draft.text.count(PAID_MARK) == 1
        assert w.checker.reasons(free_draft) == ()
        assert w.checker.reasons(paid_draft) == ()
        page = _note(w, paid_draft)
        assert page.pair_id == p.pair_id
        assert page.paid
        assert page.price is None
        assert PAID_MARK in page.text()
        assert "値段: 未設定" in page.text()
        assert page.text().index(PAID_MARK) > page.text().index(paid_draft.text.split("\n")[0])
    # the pairs go on where the last plan stopped
    later = w.planner.pair(free, paid, topics, 2, start=1)
    assert [p.guide for p in later] == [True, False]


def test_t15_the_price_is_the_owners(w: World) -> None:
    # S5 (P141 note 4): the price is the owner's signed PRICE record of a recorded pair;
    # the page has no setter (``with_price`` is gone)
    p = w.planner.pair(w.book.account("acct-t"), w.book.account("acct-n"), (Topic("t"),), 1)[0]
    _, paid = w.writer.write_pair(p, w.book.account("acct-t"), w.book.account("acct-n"), checked())
    page = _note(w, paid)
    w.record_pair("acct-t", "acct-n", "t")
    w.set_price("acct-n", p.pair_id, 980)
    priced = _note(w, paid)
    assert priced.price == 980
    assert "値段: 980 円" in priced.text()
    assert page.price is None
    for bad in (0, -5, True, 1.5, "980"):
        with pytest.raises(HarnessRefusedError) as exc:
            w.set_price("acct-n", p.pair_id, bad)
        assert exc.value.reason == "BAD_PRICE"
    unpaid = _note(w, replace(paid, pair_id=None, text=paid.text.replace(PAID_MARK, "--")))
    assert not unpaid.paid
    assert "値段" not in unpaid.text()
    with pytest.raises(HarnessRefusedError) as exc:
        w.set_price("acct-t", p.pair_id, 500)  # not a note account
    assert exc.value.reason == "BAD_PRICE"


def test_t16_a_paid_page_needs_one_paid_mark(w: World) -> None:
    base = note_draft(verification=checked(), pair_id="pair-x")
    assert _note(w, base).paid
    assert _note(w, replace(base, pair_id=None)).paid  # the mark alone makes it paid
    for text in (
        base.text.replace(PAID_MARK, ""),
        base.text + "\n" + PAID_MARK,
        base.text.replace(PAID_MARK, PAID_MARK + "\nx" + PAID_MARK),  # one more, in a line
        base.text.replace(PAID_MARK, "x" + PAID_MARK),  # not on a line of its own
    ):
        with pytest.raises(HarnessRefusedError) as exc:
            _note(w, replace(base, text=text))
        assert exc.value.reason == "NO_PAID_MARK"


def test_t17_a_pair_joins_only_its_own_accounts(w: World) -> None:
    t, n = w.book.account("acct-t"), w.book.account("acct-n")
    a, b = w.book.account("acct-a"), w.book.account("acct-b")
    topics = (Topic("t1"),)
    for free, paid in ((a, n), (t, b), (n, t), (t, t)):
        with pytest.raises(HarnessRefusedError) as exc:
            w.planner.pair(free, paid, topics, 1)
        assert exc.value.reason == "BAD_PAIR"
    # each part of the rule on its own (accounts made without the book's checks)
    note_to_note = n.model_copy(update={"note_account_id": "acct-n"})
    to_instagram = t.model_copy(update={"note_account_id": "acct-b"})
    for free, paid in ((note_to_note, n), (to_instagram, b)):
        with pytest.raises(HarnessRefusedError) as exc:
            w.planner.pair(free, paid, topics, 1)
        assert exc.value.reason == "BAD_PAIR"
    for start in (-1, True):
        with pytest.raises(HarnessRefusedError) as exc:
            w.planner.pair(t, n, topics, 1, start=start)
        assert exc.value.reason == "BAD_PAIR"
    p = w.planner.pair(t, n, topics, 1)[0]
    other_free = t.model_copy(update={"account_id": "acct-u"})
    other_paid = n.model_copy(update={"account_id": "acct-m"})
    other_free_to_m = other_free.model_copy(update={"note_account_id": "acct-m"})
    t_to_m = t.model_copy(update={"note_account_id": "acct-m"})
    for free, paid in (
        (a, n),
        (t, b),
        (other_free, n),
        (t_to_m, other_paid),
        (other_free_to_m, other_paid),
    ):
        with pytest.raises(HarnessRefusedError) as exc:
            w.writer.write_pair(p, free, paid, checked())
        assert exc.value.reason == "BAD_PAIR"


def test_t18_the_guide_rate(w: World) -> None:
    assert sum(guide_due(i, 30) for i in range(100)) == 30
    assert sum(guide_due(i, 30) for i in range(10)) == 3
    assert not any(guide_due(i, 0) for i in range(50))
    assert all(guide_due(i, 100) for i in range(50))
    assert Account.model_fields["note_guide_percent"].default == 0
    t = w.book.account("acct-t")
    for bad in (-1, 101, True):
        with pytest.raises(ValidationError):
            Account.model_validate({**t.model_dump(), "note_guide_percent": bad})


# ------------------------------------------------------------------ 4. the AI label


def test_t19_three_label_choices_and_a_warning_until_one_is_picked(w: World) -> None:
    assert AI_LABEL_CHOICES == CHOICES
    t = w.book.account("acct-t")
    assert t.ai_label == ""
    assert t.ai_label_choices == CHOICES
    assert Account.model_fields["ai_label"].default == ""
    for label in CHOICES:
        assert "NO_AI_LABEL" not in w.checker.reasons(
            Draft(account_id="acct-t", text=f"{TIP}\n{label}", verification=checked())
        )
    assert "NO_AI_LABEL" in w.checker.reasons(
        Draft(account_id="acct-t", text=TIP, verification=checked())
    )
    written = w.writer.write(t, Topic("小技"), verification=checked())
    assert written.text.endswith(CHOICES[0])
    assert written.verification == checked()
    p = w.desk.propose(tip(record=checked()), max_cost=5)
    page = get(ApprovalWeb(w.desk), f"/draft/{p.proposal_id}").text
    assert "まだ選ばれていません" in page

    w.choose_label("acct-t", CHOICES[1])
    assert w.book.account("acct-t").ai_label == CHOICES[1]
    assert "NO_AI_LABEL" in w.checker.reasons(tip(record=checked()))  # CHOICES[0] no longer
    picked = Draft(account_id="acct-t", text=f"{TIP}\n{CHOICES[1]}", verification=checked())
    assert w.checker.reasons(picked) == ()
    p2 = w.desk.propose(picked, max_cost=5)
    page2 = get(ApprovalWeb(w.desk), f"/draft/{p2.proposal_id}").text
    assert "まだ選ばれていません" not in page2
    assert "AI ラベル: あり" in page2


def test_t20_only_the_owner_picks_and_only_a_choice(w: World, tmp_path) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(HarnessRefusedError) as exc:
        w.choose_label("acct-t", "自作のラベル")
    assert exc.value.reason == "BAD_LABEL"
    with pytest.raises(HarnessRefusedError) as exc:
        w.choose_label("acct-zz", CHOICES[0])
    assert exc.value.reason == "UNKNOWN_ACCOUNT"
    forged = approver("t").sign(b"anything")
    with pytest.raises(HarnessRefusedError) as exc:
        w.book.choose_label("acct-t", CHOICES[2], owner_signature=forged)
    assert exc.value.reason == "OWNER_SIGNATURE"
    assert w.book.account("acct-t").ai_label == ""
    assert label_document("acct-t", CHOICES[2]) == {"account_id": "acct-t", "ai_label": CHOICES[2]}

    folder = tmp_path / "f"
    folder.mkdir(mode=0o700)
    kept = world(with_tips=True, folder=folder)
    kept.choose_label("acct-t", CHOICES[2])
    again = kept.reopen()
    assert again.book.account("acct-t").ai_label == CHOICES[2]


# ------------------------------------------------------------------ 5. nothing bad goes out


def test_t21_none_of_the_bad_tips_goes_out(w: World) -> None:
    bad = [
        tip(),
        tip(record=checked(days_ago=200)),
        tip("誰でも必ずできる小技です。", record=checked()),
        tip("道具 https://shop.example/i?tag=z", record=checked()),
    ]
    for draft in bad:
        with pytest.raises(HarnessRefusedError):
            w.publish(w.approve(draft))
    assert posts_on(w.chain, "threads-t") == []
    w.publish(w.approve(tip("道具 https://shop.example/i?tag=z #PR", record=checked())))
    assert len(posts_on(w.chain, "threads-t")) == 1


def test_t22_a_checker_without_a_clock_shows_no_tip(
    w: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_core_harness.checks import PostChecker
    from sns_support.world import AUDIT_KEY

    blind = PostChecker(book=w.book, scanner=w.chain.scanner, audit_key=AUDIT_KEY, history=w.log)
    assert blind.reasons(tip(record=checked())) == ("NO_CLOCK",)
    assert blind.reasons(plain("A quiet street market at noon.")) == ()
    monkeypatch.setattr(w.desk, "_checker", blind)
    with pytest.raises(HarnessRefusedError) as exc:
        w.desk.propose(tip(record=checked()), max_cost=5)
    assert exc.value.reason == "NO_CLOCK"
    assert w.desk.pending() == ()
