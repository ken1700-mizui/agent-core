"""The checker: what a draft must pass before it is approved and again before it is sent.

Reasons (all are reported, the first is raised by ``require``):

- ``UNKNOWN_ACCOUNT``; ``EMPTY``; ``TOO_LONG`` (characters of the full text over the
  platform's limit); ``TOO_MANY_HASHTAGS``; ``BAD_HASHTAG`` (``#`` and word characters);
  ``NO_IMAGE`` (Instagram needs one); ``NO_TITLE`` (note needs one);
- ``NO_AI_LABEL``: the account's AI label is not in the text;
- ``BANNED_WORD``: a word of the harness's list or the account's, case folded;
- ``SECRET``: the SAG's credential scanner finds anything in the full post (patterns,
  registered secrets by fingerprint, canaries);
- ``OVERLAP``: the text (without the AI label) is too like an earlier post of the same
  account: character 3-gram Jaccard similarity at or above the limit, or the same text;
- ``BIDI_CONTROL`` (S3, P140 note 2): a character that changes the writing direction
  (U+202A to U+202E, U+2066 to U+2069) in the text, the title, a hashtag or an image
  reference: what the owner reads could be shown in another order than what is posted.
  Other invisible characters are not refused; the approval screen marks them.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Protocol

from agent_core_harness.accounts import AccountBook, Platform
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.posts import MAX_CHARS, MAX_HASHTAGS, Draft

DEFAULT_OVERLAP = 0.6
_HASHTAG = re.compile(r"^#\w{1,50}$")
BIDI_CONTROLS = frozenset(chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A)))


class SecretScanner(Protocol):
    def scan(self, data: bytes, audit_key: bytes) -> tuple[object, ...]: ...


class History(Protocol):
    def texts(self, account_id: str) -> Iterable[str]: ...


def _normal(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def _grams(text: str) -> frozenset[str]:
    t = _normal(text)
    if len(t) < 3:
        return frozenset({t}) if t else frozenset()
    return frozenset(t[i : i + 3] for i in range(len(t) - 2))


def similarity(a: str, b: str) -> float:
    """Character 3-gram Jaccard similarity of two texts (spaces and case ignored)."""
    ga, gb = _grams(a), _grams(b)
    if not ga or not gb:
        return 1.0 if _normal(a) == _normal(b) else 0.0
    return len(ga & gb) / len(ga | gb)


class PostChecker:
    def __init__(
        self,
        *,
        book: AccountBook,
        scanner: SecretScanner,
        audit_key: bytes,
        history: History,
        banned_words: tuple[str, ...] = (),
        overlap_limit: float = DEFAULT_OVERLAP,
    ) -> None:
        if not 0.0 < overlap_limit <= 1.0:
            raise ValueError("overlap_limit")
        self._book = book
        self._scanner = scanner
        self._audit_key = audit_key
        self._history = history
        self._banned = banned_words
        self._overlap = overlap_limit

    def reasons(self, draft: Draft) -> tuple[str, ...]:
        try:
            account = self._book.account(draft.account_id)
        except HarnessRefusedError as exc:
            return (exc.reason,)
        out: list[str] = []
        full = draft.full_text()
        own = draft.text.replace(account.ai_label, "")
        if not own.strip():
            out.append("EMPTY")
        if len(full) > MAX_CHARS[account.platform]:
            out.append("TOO_LONG")
        if len(draft.hashtags) > MAX_HASHTAGS[account.platform]:
            out.append("TOO_MANY_HASHTAGS")
        if any(_HASHTAG.fullmatch(tag) is None for tag in draft.hashtags):
            out.append("BAD_HASHTAG")
        if account.platform is Platform.INSTAGRAM and not draft.image_refs:
            out.append("NO_IMAGE")
        if account.platform is Platform.NOTE and not (draft.title or "").strip():
            out.append("NO_TITLE")
        if account.ai_label not in draft.text:
            out.append("NO_AI_LABEL")
        folded = unicodedata.normalize("NFKC", full + "\n" + (draft.title or "")).casefold()
        words = (*self._banned, *account.banned_words)
        if any(unicodedata.normalize("NFKC", w).casefold() in folded for w in words):
            out.append("BANNED_WORD")
        scanned = "\n".join((draft.title or "", full, *draft.image_refs))
        if self._scanner.scan(scanned.encode("utf-8"), self._audit_key):
            out.append("SECRET")
        parts = (draft.text, draft.title or "", *draft.hashtags, *draft.image_refs)
        if any(BIDI_CONTROLS.intersection(part) for part in parts):
            out.append("BIDI_CONTROL")
        for earlier in self._history.texts(draft.account_id):
            if similarity(own, earlier.replace(account.ai_label, "")) >= self._overlap:
                out.append("OVERLAP")
                break
        return tuple(out)

    def require(self, draft: Draft) -> None:
        found = self.reasons(draft)
        if found:
            raise HarnessRefusedError(found[0])
