"""The note paste page: what the owner pastes into note by hand (nothing is sent).

A note account's draft passes the same checker (AI label, banned words, secrets, overlap,
title) before its page is made: title, body, image references and hashtags.
"""

from __future__ import annotations

from dataclasses import dataclass

from agent_core_harness.accounts import AccountBook, Platform
from agent_core_harness.checks import PostChecker
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.posts import Draft
from agent_core_harness.stop import EmergencyStop


@dataclass(frozen=True)
class NotePage:
    title: str
    body: str
    images: tuple[str, ...]
    hashtags: tuple[str, ...]

    def text(self) -> str:
        lines = [f"# {self.title}", "", self.body]
        if self.images:
            lines += ["", *(f"![]({ref})" for ref in self.images)]
        if self.hashtags:
            lines += ["", " ".join(self.hashtags)]
        return "\n".join(lines) + "\n"


def note_page(
    draft: Draft, *, book: AccountBook, checker: PostChecker, stop: EmergencyStop
) -> NotePage:
    stop.check()
    if book.account(draft.account_id).platform is not Platform.NOTE:
        raise HarnessRefusedError("NOT_NOTE")
    checker.require(draft)
    if draft.title is None:  # the checker refuses NO_TITLE first; kept for the type
        raise HarnessRefusedError("NO_TITLE")
    return NotePage(
        title=draft.title, body=draft.text, images=draft.image_refs, hashtags=draft.hashtags
    )
