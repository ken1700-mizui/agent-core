"""The note paste page: what the owner pastes into note by hand (nothing is sent).

A note account's draft passes the same checker (AI label, banned words, secrets, overlap,
title) before its page is made: title, body, image references and hashtags.

S4: a paid article (a draft of a free-and-paid pair, or one carrying ``PAID_MARK``) has
the mark exactly once, on a line of its own, where its paid part starts (``NO_PAID_MARK``
otherwise); its page has a price field the harness never fills: the owner sets the price
by hand (``with_price``; a whole number of yen above 0, nothing else is checked: note's
own price rules were not read in this session). The tips the article quotes pass the
checker too (``STALE`` asks for a new check before they are quoted).

S5 (P141 note 4): the price comes only from the owner's signed ``PRICE`` record of the
article's pair (``AccountBook.price``); without one the field is blank (``with_price`` is
gone). A draft with any line that reads as a paid mark (``tips.paid_lines``: the words
「ここから有料」 after the canonical form, NFKC and without spaces) is paid, pair or not, and
needs exactly one such line, which is ``PAID_MARK`` itself (``NO_PAID_MARK`` otherwise).
"""

from __future__ import annotations

from dataclasses import dataclass

from agent_core_harness.accounts import AccountBook, Platform
from agent_core_harness.checks import PostChecker
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.posts import Draft
from agent_core_harness.stop import SnsStop
from agent_core_harness.tips import PAID_MARK, paid_lines


@dataclass(frozen=True)
class NotePage:
    title: str
    body: str
    images: tuple[str, ...]
    hashtags: tuple[str, ...]
    # S4: a paid article's pair and its paid mark; S5: the price of the owner's record
    pair_id: str | None = None
    paid: bool = False
    price: int | None = None

    def text(self) -> str:
        lines = [f"# {self.title}", "", self.body]
        if self.images:
            lines += ["", *(f"![]({ref})" for ref in self.images)]
        if self.hashtags:
            lines += ["", " ".join(self.hashtags)]
        if self.paid:
            shown = "未設定(オーナーが手で決めます)" if self.price is None else f"{self.price} 円"
            lines += ["", f"値段: {shown}"]
        return "\n".join(lines) + "\n"


def note_page(draft: Draft, *, book: AccountBook, checker: PostChecker, stop: SnsStop) -> NotePage:
    stop.check(draft.account_id)
    if book.account(draft.account_id).platform is not Platform.NOTE:
        raise HarnessRefusedError("NOT_NOTE")
    checker.require(draft)
    if draft.title is None:  # the checker refuses NO_TITLE first; kept for the type
        raise HarnessRefusedError("NO_TITLE")
    marks = paid_lines(draft.text)  # S5: every line that reads as a mark
    paid = draft.pair_id is not None or PAID_MARK in draft.text or bool(marks)
    on_its_line = draft.text.split("\n").count(PAID_MARK)
    if paid and (on_its_line != 1 or draft.text.count(PAID_MARK) != 1 or len(marks) != 1):
        raise HarnessRefusedError("NO_PAID_MARK")
    price = book.price(draft.account_id, draft.pair_id) if paid and draft.pair_id else None
    return NotePage(
        title=draft.title,
        body=draft.text,
        images=draft.image_refs,
        hashtags=draft.hashtags,
        pair_id=draft.pair_id,
        paid=paid,
        price=price,
    )
