"""S5: the fixes of P141 (the SNS harness's tips genre).

1. The checker reads the text after the PEP's canonical form (format characters removed)
   for hype, promotional URLs, PR marks and the AI label; the approval screen shows what
   the canonical form removes.
2. A PR mark counts only in the text the platform is sent (a Threads title is not).
3. A draft that quotes tips (or belongs to a pair) has its records checked whatever the
   account's ``tips``; a pair joins two accounts of the same owner only.
4. Hype is found through punctuation and symbols, kanji numbers, percent words and
   polite forms (by stem).
5. More promotional URL forms (``tag[]``, IP hosts, punycode, 「。」, a query after
   ``#``); a ``#PR`` inside a URL is not a PR mark.
6. The pair id, the guide's rate and the guide's target are checked before the send too
   (recorded pairs only; the same owner's paired note only; the rate from the post log).
7. A note page's price comes only from the owner's signed record; a paid page needs the
   paid mark in its exact form, pair or not.
8. The records' hash is in the approved request; the record's day is Asia/Tokyo's.
9. AI label choices and the picked label have a minimum of visible characters.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from agent_core_harness import accounts as book_rules
from agent_core_harness import tips as tip_rules
from agent_core_harness.accounts import Account, Platform
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.note import NotePage, note_page
from agent_core_harness.posts import Draft
from agent_core_harness.roles import TipPair, Topic
from agent_core_harness.tips import PAID_MARK, Verification, pair_id
from agent_core_harness.web import ApprovalWeb
from pre3a_support.chain import T0
from sns_support.web_client import get
from sns_support.world import World, account, approver, posts_on, world

TODAY = T0.date()  # T0 is 21:00 in Tokyo: the same day
CHOICES = (
    "この投稿は AI の手を借りて作っています",
    "AI で下書きし、人が確認しています",
    "#AI生成",
)
TIP = "ChatGPT の会話を要約させるときは、最後に「三行で」と付けると短くまとまります。"
NOTE_URL = "https://note.example/owner"
CF = ("​", "‌", "‍", "⁠", "­", "﻿")


def checked(days_ago: int = 0, *, on: date | None = None, **kw: object) -> Verification:
    fields: dict[str, object] = {
        "tool": "ExampleAI",
        "version": "1.2.3",
        "checked_on": on if on is not None else TODAY - timedelta(days=days_ago),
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


def note_draft(text: str = TIP, account_id: str = "acct-n", **kw: object) -> Draft:
    return Draft(
        account_id=account_id,
        text=f"{text}\n{PAID_MARK}\n詳しい手順はここから。\n{CHOICES[0]}",
        title="要約の小技",
        **kw,  # type: ignore[arg-type]
    )


def guide(title: str, url: str = NOTE_URL) -> str:
    return f"▶ 本格のやり方は note の有料記事「{title}」で {url}"


@pytest.fixture
def w() -> World:
    return world(with_tips=True)


def _note(w: World, draft: Draft) -> NotePage:
    return note_page(draft, book=w.book, checker=w.checker, stop=w.stops)


def _refused(reason: str, call: Any, *args: Any, **kw: Any) -> None:
    with pytest.raises(HarnessRefusedError) as exc:
        call(*args, **kw)
    assert exc.value.reason == reason


def _add(w: World, account_id: str, platform: Platform, n: int, **update: object) -> Account:
    dest = None if platform is Platform.NOTE else f"threads-{account_id[-1]}"
    made = account(
        account_id,
        platform,
        destination_id=dest,
        approver_key_id=f"approver-{account_id[-1]}",
        approver_n=n,
    ).model_copy(update=update)
    w.add_account(made, approver(account_id[-1]))
    return w.book.account(account_id)


# ------------------------------------------------------------------ 1. the canonical form


@pytest.mark.parametrize("cf", CF)
def test_u01_hype_with_a_format_character_is_found(w: World, cf: str) -> None:
    for text in (f"絶対に稼{cf}げる", f"10{cf}0%", f"必{cf}ず儲かる"):
        assert "HYPE" in w.checker.reasons(plain(text)), text
        assert "HYPE" in w.checker.reasons(tip(text, record=checked())), text
    _refused("HYPE", w.approve, plain(f"これで絶対に稼{cf}げる"))
    assert posts_on(w.chain, "threads-a") == []


@pytest.mark.parametrize("cf", CF)
def test_u02_a_promotional_url_with_a_format_character_is_found(w: World, cf: str) -> None:
    for text in (
        f"見て https://shop.example/x?ta{cf}g=abc",
        f"見て https://shop.example/x?{cf}tag=abc",
        f"見て https://sh{cf}op.example/x?tag=abc",
    ):
        assert "PROMO_WITHOUT_PR" in w.checker.reasons(plain(text)), text
    _add(w, "acct-p", Platform.THREADS, 7, promo_domains=("aff.example",))
    found = w.checker.reasons(plain(f"見て https://af{cf}f.example/x", "acct-p"))
    assert "PROMO_WITHOUT_PR" in found
    _refused("PROMO_WITHOUT_PR", w.approve, plain(f"見て https://shop.example/x?ta{cf}g=abc"))
    assert posts_on(w.chain, "threads-a") == []


def test_u03_the_label_and_the_pr_mark_are_read_as_they_are_sent(w: World) -> None:
    # the PEP removes the format character: the platform reads the label and the mark
    sent_label = Draft(account_id="acct-a", text="A quiet street.\n[AI-assis​ted post]")
    assert "NO_AI_LABEL" not in w.checker.reasons(sent_label)
    marked = plain("見て https://shop.example/x?tag=abc #P​R")
    assert "PROMO_WITHOUT_PR" not in w.checker.reasons(marked)
    # banned words and an empty text are read as sent too
    assert "BANNED_WORD" in w.checker.reasons(plain("never-acct\u200b-a here"))
    assert "EMPTY" in w.checker.reasons(plain("\u200b\u2060"))
    # a format character inside the hype word list's own entries changes nothing either
    _add(w, "acct-h", Platform.THREADS, 8, hype_words=("月収​7桁",))
    assert "HYPE" in w.checker.reasons(plain("月収7桁を目指す", "acct-h"))


def test_u04_the_screen_shows_what_the_canonical_form_removes(w: World) -> None:
    p = w.desk.propose(plain("A quiet​ street️ at noon."), max_cost=5)
    page = get(ApprovalWeb(w.desk), f"/draft/{p.proposal_id}").text
    assert "送る時に除く字: U+200B x1、U+FE0F x1" in page
    assert "⟨U+FE0F⟩" in page  # a variation selector is shown too
    q = w.desk.propose(plain("A plain street market at noon."), max_cost=5)
    page = get(ApprovalWeb(w.desk), f"/draft/{q.proposal_id}").text
    assert "送る時に除く字: なし" in page


# ------------------------------------------------------ 2. the PR mark in the sent text


def test_u05_a_pr_mark_only_in_a_threads_title_does_not_count(w: World) -> None:
    url = "見て https://shop.example/x?tag=abc"
    assert "PROMO_WITHOUT_PR" in w.checker.reasons(plain(url, title="【PR】"))
    assert "PROMO_WITHOUT_PR" in w.checker.reasons(tip(url, record=checked(), title="#PR"))
    _refused("PROMO_WITHOUT_PR", w.approve, plain(url, title="【PR】"))
    assert posts_on(w.chain, "threads-a") == []
    # hashtags are sent: a mark there counts
    assert "PROMO_WITHOUT_PR" not in w.checker.reasons(plain(url, hashtags=("#PR",)))
    # a note page shows its title: there the mark counts
    note = replace(note_draft(f"道具 {url}", verification=checked()), title="【PR】要約の小技")
    assert "PROMO_WITHOUT_PR" not in w.checker.reasons(note)
    # hype in a title is still hype
    assert "HYPE" in w.checker.reasons(plain("A quiet street.", title="絶対に稼げる"))


# ------------------------------------------------------ 3. records by quoting; owners


def test_u06_a_quoting_article_is_checked_on_an_account_without_tips(w: World) -> None:
    _add(w, "acct-m", Platform.NOTE, 9, ai_label="")
    assert w.book.account("acct-m").tips is False
    old = note_draft(account_id="acct-m", verification=checked(200), quotes=(checked(400),))
    assert "STALE" in w.checker.reasons(old)
    _refused("STALE", _note, w, old)
    bad = note_draft(account_id="acct-m", verification=checked(), quotes=(checked(passed=False),))
    _refused("NOT_VERIFIED", _note, w, bad)
    paired = note_draft(account_id="acct-m", verification=checked(120), pair_id="pair-x")
    assert "STALE" in w.checker.reasons(paired)
    fresh = note_draft(account_id="acct-m", verification=checked(3), quotes=(checked(10),))
    assert w.checker.reasons(fresh) == ()
    assert _note(w, fresh).paid
    # no clock: a quoting draft is not shown
    from agent_core_harness.checks import PostChecker
    from sns_support.world import AUDIT_KEY

    blind = PostChecker(book=w.book, scanner=w.chain.scanner, audit_key=AUDIT_KEY, history=w.log)
    assert blind.reasons(fresh) == ("NO_CLOCK",)


def test_u07_a_pair_joins_accounts_of_one_owner_only(w: World) -> None:
    other = _add(w, "acct-o", Platform.NOTE, 10, owner="someone else", ai_label="")
    free = _add(w, "acct-v", Platform.THREADS, 11, note_account_id="acct-o", note_url=NOTE_URL)
    _refused("BAD_PAIR", w.planner.pair, free, other, (Topic("t1"),), 1)
    p = TipPair(pair_id("acct-v", "acct-o", "t1"), "acct-v", "acct-o", Topic("t1"), False)
    _refused("BAD_PAIR", w.writer.write_pair, p, free, other, checked())
    _refused("BAD_PAIR", w.record_pair, "acct-v", "acct-o", "t1")


# ------------------------------------------------------------------ 4. hype forms


@pytest.mark.parametrize(
    "text",
    [
        "絶対・に稼げる",
        "絶対に・稼げる",
        "絶対、に稼げる",
        "絶/対に稼げる",
        "絶.対に稼げる",
        "絶対に稼げます",
        "絶対に稼げますよ",
        "必ず稼げます",
        "必ず儲かります",
        "確実に稼げます!",
        "百パーセント",
        "100パーセント",
        "\uff11\uff10\uff10\uff05",  # full-width 100%
        "100٪",
        "百%",
        "一〇〇%",
        "1̃0̃0%",
        "誰でも・必ず",
    ],
)
def test_u08_hype_is_found_in_its_other_forms(w: World, text: str) -> None:
    assert "HYPE" in w.checker.reasons(plain(text)), text


@pytest.mark.parametrize(
    "text",
    [
        "稼げるかは人によります",
        "100円で買えます",
        "絶対に稼げないとは言いません",
        "百人に聞きました",
    ],
)
def test_u09_plain_words_are_not_hype(w: World, text: str) -> None:
    assert "HYPE" not in w.checker.reasons(plain(text)), text


def test_u10_the_books_hype_words_are_read_the_same_way(w: World) -> None:
    _add(w, "acct-h", Platform.THREADS, 8, hype_words=("月収7桁になる",))
    assert "HYPE" in w.checker.reasons(plain("すぐ月収・7桁になります", "acct-h"))


# ------------------------------------------------------------------ 5. URL forms


@pytest.mark.parametrize(
    "url",
    [
        "https://shop.example/x?tag[]=abc",
        "https://shop.example/x?tag%5B%5D=abc",
        "https://shop.example/x?tag[0]=abc",
        "http://192.0.2.1/x?tag=abc",
        "192.0.2.1/x?tag=abc",
        "https://[2001:db8::1]/x?tag=abc",
        "https://shop.xn--zckzah/x?tag=abc",
        "https://shop。example/x?tag=abc",
        "https://shop｡example/x?tag=abc",
        "https://shop.example/x#?tag=abc",
        "https://shop.example/#/item?tag=abc",
    ],
)
def test_u11_more_promotional_url_forms(w: World, url: str) -> None:
    assert "PROMO_WITHOUT_PR" in w.checker.reasons(plain(f"見て {url}")), url


def test_u12_registered_domains_in_other_forms(w: World) -> None:
    _add(w, "acct-p", Platform.THREADS, 7, promo_domains=("aff.example", "例え.jp"))
    for url in (
        "https://aff。example/x",
        "https://aff%2eexample/x",
        "https://xn--r8jz45g.jp/x",
        "https://shop.xn--r8jz45g.jp/x",
    ):
        assert "PROMO_WITHOUT_PR" in w.checker.reasons(plain(f"見て {url}", "acct-p")), url
    assert "PROMO_WITHOUT_PR" not in w.checker.reasons(plain("見て https://other.jp/x", "acct-p"))
    assert "PROMO_WITHOUT_PR" not in w.checker.reasons(
        plain("見て https://shop.example/x?page=2#top")
    )


def test_u13_a_pr_mark_inside_a_url_is_not_a_mark(w: World) -> None:
    assert "PROMO_WITHOUT_PR" in w.checker.reasons(plain("見て https://shop.example/x?tag=abc#PR"))
    assert "PROMO_WITHOUT_PR" in w.checker.reasons(
        plain("見て https://shop.example/x?tag=abc&q=#PR")
    )
    _refused("PROMO_WITHOUT_PR", w.approve, plain("見て https://shop.example/x?tag=abc#PR"))
    assert posts_on(w.chain, "threads-a") == []
    assert "PROMO_WITHOUT_PR" not in w.checker.reasons(
        plain("見て https://shop.example/x?tag=abc #PR")
    )


# ------------------------------------------------------------------ 6. pairs, guides, the rate

TIPS = (
    "画像生成のプロンプトは、主語・場所・時間帯の順に書くと狙いがぶれにくくなります。",
    "表計算の関数が思い出せない時は、やりたい事を日本語で書いて候補を三つ出させます。",
    "長い議事録は、決まった事と宿題に分けて箇条書きにしてもらうと後から探せます。",
    "英語のメールを書く前に、相手との関係と温度感を一行で伝えると敬語の度合いが合います。",
    "コードの説明を頼む時は、読む人の経験年数を添えると説明の細かさがちょうどよくなります。",
)


def _free(w: World, i: int, *, guided: bool, url: str = NOTE_URL, pid: str | None = "") -> Draft:
    title = f"小技 {i}"
    if pid == "":
        pid = w.record_pair("acct-t", "acct-n", title)
    lines = [TIPS[i]]
    if guided:
        lines.append(guide(title, url))
    lines.append(CHOICES[0])
    return Draft(account_id="acct-t", text="\n".join(lines), verification=checked(), pair_id=pid)


def test_u14_write_pair_takes_only_the_pair_its_id_names(w: World) -> None:
    t, n = w.book.account("acct-t"), w.book.account("acct-n")
    p = w.planner.pair(t, n, (Topic("要約の小技"),), 1)[0]
    other_id = replace(p, pair_id="pair-0123456789abcdef")
    _refused("BAD_PAIR", w.writer.write_pair, other_id, t, n, checked())
    _refused("BAD_PAIR", w.writer.write_pair, replace(p, topic=Topic("別の題")), t, n, checked())
    w.writer.write_pair(p, t, n, checked())


def test_u15_the_book_records_a_pair_on_the_owners_signature(w: World) -> None:
    pid = w.record_pair("acct-t", "acct-n", "要約の小技")
    assert pid == pair_id("acct-t", "acct-n", "要約の小技")
    recorded = w.book.pair(pid)
    assert recorded is not None
    assert (recorded.free_account_id, recorded.paid_account_id, recorded.title) == (
        "acct-t",
        "acct-n",
        "要約の小技",
    )
    _refused("PAIR_TAKEN", w.record_pair, "acct-t", "acct-n", "要約の小技")
    for free, paid in (("acct-a", "acct-n"), ("acct-t", "acct-b"), ("acct-n", "acct-t")):
        _refused("BAD_PAIR", w.record_pair, free, paid, "t")
    document = book_rules.pair_document("pair-0123456789abcdef", "acct-t", "acct-n", "t")
    _refused(
        "BAD_PAIR",
        w.book.record_pair,
        document,
        owner_signature=w.owner_signs("PAIR", document),
    )
    good = book_rules.pair_document(pair_id("acct-t", "acct-n", "t2"), "acct-t", "acct-n", "t2")
    bad_sig = w.approver_signer("acct-t").sign(b"not the owner")
    _refused("OWNER_SIGNATURE", w.book.record_pair, good, owner_signature=bad_sig)
    assert w.book.pair(good["pair_id"]) is None  # type: ignore[arg-type]


def test_u16_a_pair_not_recorded_is_not_sent(w: World) -> None:
    unrecorded = _free(w, 0, guided=False, pid=pair_id("acct-t", "acct-n", "記録の無い題"))
    post = w.approve(unrecorded)
    _refused("PAIR_UNKNOWN", w.publish, post)
    assert posts_on(w.chain, "threads-t") == []
    w.publish(w.approve(_free(w, 1, guided=False)))
    assert len(posts_on(w.chain, "threads-t")) == 1


def test_u17_a_guide_leads_only_to_the_same_owners_paired_note(w: World) -> None:
    assert w.checker.reasons(_free(w, 0, guided=True)) == ()
    found = w.checker.reasons(_free(w, 1, guided=True, url="https://note.example/someone-else"))
    assert "BAD_GUIDE" in found
    assert "BAD_GUIDE" in w.checker.reasons(_free(w, 2, guided=True, pid=None))
    a_guide = plain(f"A quiet street.\n{guide('X')}")
    assert "BAD_GUIDE" in w.checker.reasons(a_guide)
    _refused("BAD_GUIDE", w.approve, a_guide)
    # a Threads account whose note account is another owner's
    _add(w, "acct-o", Platform.NOTE, 10, owner="someone else", ai_label="")
    _add(w, "acct-v", Platform.THREADS, 11, note_account_id="acct-o", note_url=NOTE_URL)
    v_guide = Draft(
        account_id="acct-v",
        text=f"{TIPS[3]}\n{guide('t')}\n[AI-assisted post]",
        pair_id=pair_id("acct-v", "acct-o", "t"),
    )
    assert "BAD_GUIDE" in w.checker.reasons(v_guide)
    # a paid article may name note's paid articles: it guides no one
    article = note_draft(f"{TIPS[4]} {guide('X')}", verification=checked())
    assert "BAD_GUIDE" not in w.checker.reasons(article)


def test_u18_the_guide_rate_is_counted_from_the_post_log(w: World) -> None:
    # acct-t: 50 %; a guided post may go while the guided share stays at or below it
    w.publish(w.approve(_free(w, 0, guided=True)))
    second = _free(w, 1, guided=True)
    assert "GUIDE_RATE" in w.checker.reasons(second)
    _refused("GUIDE_RATE", w.approve, second)
    w.publish(w.approve(_free(w, 2, guided=False)))
    w.publish(w.approve(_free(w, 3, guided=True)))
    assert "GUIDE_RATE" in w.checker.reasons(_free(w, 4, guided=True))
    assert len(posts_on(w.chain, "threads-t")) == 3
    # approved together, sent one after the other: the send checks again
    v = world(with_tips=True)
    first, then = v.approve(_free(v, 0, guided=True)), v.approve(_free(v, 1, guided=True))
    v.publish(first)
    _refused("GUIDE_RATE", v.publish, then)
    assert len(posts_on(v.chain, "threads-t")) == 1


def test_u19_planning_again_does_not_raise_the_rate(w: World) -> None:
    t, n = w.book.account("acct-t"), w.book.account("acct-n")
    sent = 0
    for i in range(4):
        p = w.planner.pair(t, n, (Topic(f"小技 {i}"),), 1, start=1)[0]
        assert p.guide  # each plan alone says "guide"
        w.record_pair("acct-t", "acct-n", p.topic.title)
        draft = Draft(
            account_id="acct-t",
            text=f"{TIPS[i]}\n{guide(p.topic.title)}\n{CHOICES[0]}",
            verification=checked(),
            pair_id=p.pair_id,
        )
        if not w.checker.reasons(draft):
            w.publish(w.approve(draft))
            sent += 1
    assert sent == 1


# ------------------------------------------------------------------ 7. the price and the mark


def test_u20_the_price_comes_only_from_the_owners_record(w: World) -> None:
    assert not hasattr(NotePage, "with_price")
    t, n = w.book.account("acct-t"), w.book.account("acct-n")
    p = w.planner.pair(t, n, (Topic("要約の小技"),), 1)[0]
    _, paid = w.writer.write_pair(p, t, n, checked())
    assert _note(w, paid).price is None
    assert "値段: 未設定" in _note(w, paid).text()
    _refused("UNKNOWN_PAIR", w.set_price, "acct-n", p.pair_id, 980)
    w.record_pair("acct-t", "acct-n", "要約の小技")
    for bad in (0, -5, True, 1.5, "980", 10**12):
        _refused("BAD_PRICE", w.set_price, "acct-n", p.pair_id, bad)
    _refused("BAD_PRICE", w.set_price, "acct-t", p.pair_id, 980)
    document = book_rules.price_document("acct-n", p.pair_id, 980)
    bad_sig = w.approver_signer("acct-n").sign(b"not the owner")
    _refused("OWNER_SIGNATURE", w.book.set_price, document, owner_signature=bad_sig)
    w.set_price("acct-n", p.pair_id, 980)
    page = _note(w, paid)
    assert page.price == 980
    assert "値段: 980 円" in page.text()
    w.set_price("acct-n", p.pair_id, 1200)  # the owner changes it
    assert _note(w, paid).price == 1200
    # a paid page without a pair has no price record: the field stays blank
    lone = replace(paid, pair_id=None)
    assert _note(w, lone).paid
    assert _note(w, lone).price is None
    assert w.book.price("acct-n", p.pair_id) == 1200


@pytest.mark.parametrize(
    "mark",
    [
        "——— ここから有料 ———",
        "――― ここから​有料 ―――",
        "​――― ここから有料 ―――",
        "――― ここから有料 ―――\r",
        "――― ここから有料 ――― ",
        "ーーー ここから有料 ーーー",
        "--- ここから有料 ---",
        "ここから有料",
    ],
)
def test_u21_a_paid_page_needs_the_exact_mark_pair_or_not(w: World, mark: str) -> None:
    for pid in (None, "pair-x"):
        draft = note_draft(verification=checked(), pair_id=pid)
        draft = replace(draft, text=draft.text.replace(PAID_MARK, mark))
        _refused("NO_PAID_MARK", _note, w, draft)
    # the exact mark and a near one beside it: two marks
    both = note_draft(verification=checked(), pair_id=None)
    both = replace(both, text=both.text.replace(PAID_MARK, f"{PAID_MARK}\nx\n{mark}"))
    _refused("NO_PAID_MARK", _note, w, both)
    plain_page = note_draft(verification=checked())
    plain_page = replace(plain_page, text=plain_page.text.replace(PAID_MARK, "--"))
    assert not _note(w, plain_page).paid


# ---------------------------------------------------- 8. records in the approval; Tokyo


def test_u22_a_record_changed_after_the_approval_is_not_sent(w: World) -> None:
    draft = tip(record=checked(3))
    post = w.approve(draft)
    sha = tip_rules.records_sha256(draft)
    assert sha is not None
    assert sha.encode() in post.request.body
    swapped = replace(post, draft=replace(post.draft, verification=checked(1)))
    _refused("BODY_MISMATCH", w.publish, swapped)
    quoted = replace(post, draft=replace(post.draft, quotes=(checked(1),)))
    _refused("BODY_MISMATCH", w.publish, quoted)
    assert posts_on(w.chain, "threads-t") == []
    w.publish(post)
    sent = posts_on(w.chain, "threads-t")
    assert len(sent) == 1
    # a post without records keeps its body as before
    assert tip_rules.records_sha256(plain("A quiet street market at noon.")) is None


def test_u23_the_screen_shows_the_records_hash(w: World) -> None:
    draft = tip(record=checked(3))
    p = w.desk.propose(draft, max_cost=5)
    page = get(ApprovalWeb(w.desk), f"/draft/{p.proposal_id}").text
    sha = tip_rules.records_sha256(draft)
    assert sha is not None
    assert f'記録の SHA-256: <span class="hash">{sha}</span>' in page


def test_u24_a_records_day_is_tokyos(w: World) -> None:
    # 16:00 UTC is 01:00 the next day in Tokyo
    w.chain.wall.t = datetime(2026, 12, 10, 16, 0, tzinfo=UTC)
    tokyo = date(2026, 12, 11)
    assert w.checker.reasons(tip(record=checked(on=tokyo))) == ()
    assert w.checker.reasons(tip(record=checked(on=tokyo - timedelta(days=90)))) == ()
    assert "STALE" in w.checker.reasons(tip(record=checked(on=tokyo - timedelta(days=91))))
    tomorrow = tip(record=checked(on=tokyo + timedelta(days=1)))
    assert "NOT_VERIFIED" in w.checker.reasons(tomorrow)
    # 14:59 UTC is still the same day in Tokyo
    w.chain.wall.t = datetime(2026, 12, 10, 14, 59, tzinfo=UTC)
    assert "NOT_VERIFIED" in w.checker.reasons(tip(record=checked(on=tokyo)))


# ------------------------------------------------------------------ 9. label lengths


@pytest.mark.parametrize("choices", [(" ",), ("AI",), ("​​​​A",), (CHOICES[0], "  AI  ")])
def test_u25_label_choices_have_a_minimum_length(w: World, choices: tuple[str, ...]) -> None:
    base = w.book.account("acct-a")
    with pytest.raises(ValidationError):
        Account.model_validate({**base.model_dump(), "ai_label_choices": choices})
    made = account(
        "acct-l",
        Platform.THREADS,
        destination_id="threads-l",
        approver_key_id="approver-l",
        approver_n=12,
    ).model_dump()
    document = {**made, "ai_label_choices": list(choices)}
    _refused(
        "BAD_ACCOUNT",
        w.book.register,
        _Raw(document),
        approver=w.verifiers[w.approver_signer("acct-a").key_id],
        owner_signature=w.owner_signs("ACCOUNT", document),
    )


def test_u26_the_picked_label_has_a_minimum_length(w: World) -> None:
    assert tip_rules.MIN_LABEL_CHARS >= 3
    base = w.book.account("acct-a")
    for label in (" ", "AI", "​AI​"):
        with pytest.raises(ValidationError):
            Account.model_validate({**base.model_dump(), "ai_label": label})
    # LABEL checks the length on its own (an account kept before S5 may hold a short one)
    held = w.book.account("acct-t")
    w.book._accounts["acct-t"] = held.model_copy(update={"ai_label_choices": ("AI", *CHOICES)})
    _refused("BAD_LABEL", w.choose_label, "acct-t", "AI")
    w.choose_label("acct-t", CHOICES[2])
    assert w.book.account("acct-t").ai_label == CHOICES[2]


class _Raw:
    """An account document that skips the model's own checks (the book checks it)."""

    def __init__(self, document: dict[str, object]) -> None:
        self.document = document
        self.account_id = str(document["account_id"])

    def model_dump(self, mode: str = "python") -> dict[str, object]:
        return dict(self.document)
