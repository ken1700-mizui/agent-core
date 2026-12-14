"""The note paste page: what the owner pastes into note by hand (nothing is sent).

A note account's draft passes the same checker (AI label, banned words, secrets, overlap,
title) before its page is made: title, body, image references and hashtags.

S4: a paid article (a draft of a free-and-paid pair, or one carrying ``PAID_MARK``) has
the mark exactly once, on a line of its own, where its paid part starts (``NO_PAID_MARK``
otherwise); its page has a price field the harness never fills: the owner sets the price
by hand (``with_price``; a whole number of yen above 0, nothing else is checked: note's
own price rules were not read in this session). The tips the article quotes pass the
checker too (``STALE`` asks for a new check before they are quoted).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from agent_core_harness.accounts import AccountBook, Platform
from agent_core_harness.checks import PostChecker
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.posts import Draft
from agent_core_harness.stop import SnsStop
from agent_core_harness.tips import PAID_MARK


@dataclass(frozen=True)
class NotePage:
    title: str
    body: str
    images: tuple[str, ...]
    hashtags: tuple[str, ...]
    # S4: a paid article's pair, its paid mark, and the price the owner sets by hand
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

    def with_price(self, yen: int) -> NotePage:
        """The owner's price for a paid article (the harness never sets one)."""
        if not self.paid:
            raise HarnessRefusedError("NOT_PAID")
        if type(yen) is not int or yen < 1:
            raise HarnessRefusedError("BAD_PRICE")
        return replace(self, price=yen)


def note_page(draft: Draft, *, book: AccountBook, checker: PostChecker, stop: SnsStop) -> NotePage:
    stop.check(draft.account_id)
    if book.account(draft.account_id).platform is not Platform.NOTE:
        raise HarnessRefusedError("NOT_NOTE")
    checker.require(draft)
    if draft.title is None:  # the checker refuses NO_TITLE first; kept for the type
        raise HarnessRefusedError("NO_TITLE")
    paid = draft.pair_id is not None or PAID_MARK in draft.text
    on_its_line = draft.text.split("\n").count(PAID_MARK)
    if paid and (on_its_line != 1 or draft.text.count(PAID_MARK) != 1):
        raise HarnessRefusedError("NO_PAID_MARK")
    return NotePage(
        title=draft.title,
        body=draft.text,
        images=draft.image_refs,
        hashtags=draft.hashtags,
        pair_id=draft.pair_id,
        paid=paid,
    )
