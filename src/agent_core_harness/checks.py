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
- S4: ``NO_AI_LABEL`` takes any of the account's AI label choices while the owner has
  picked none; ``HYPE`` (a hype word of ``tips.HYPE_WORDS`` or the account's);
  ``PROMO_WITHOUT_PR`` (a promotional URL without a PR mark); on a tip account
  ``NOT_VERIFIED`` (the draft, or a tip it quotes, has no record of a passed check of a
  day not after today) and ``STALE`` (a record older than the account's ``verify_days``).
  Without a clock (``today``) a tip account's draft is ``NO_CLOCK``.
- S5 (P141): the text is read as the PEP sends it (``tips.canonical``: format characters
  removed) for the AI label, banned words, hype, promotional URLs and PR marks. A PR mark
  counts only in what the platform gets (Threads and Instagram: the text and hashtags;
  note: the title too, its page shows it), and not inside a URL. The records are checked
  on every draft that has one, quotes tips or belongs to a pair, whatever the account's
  ``tips``. ``BAD_GUIDE``: a guide line (``tips.guide_lines``) on a draft of no pair, of
  an account that leads to no note account, to another owner's, or to a URL other than
  the account's ``note_url``. ``GUIDE_RATE``: one more guided post would put the guided
  share of the account's counted posts (the post log) over its ``note_guide_percent``,
  rounded up. The clock (``today``) gives the day in Asia/Tokyo (``tips.tokyo_today``).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable
from datetime import date
from typing import Protocol

from agent_core_harness.accounts import Account, AccountBook, Platform
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.posts import MAX_CHARS, MAX_HASHTAGS, Draft
from agent_core_harness.tips import (
    canonical,
    guide_lines,
    guide_urls,
    has_pr_mark,
    hype_found,
    is_stale,
    promo_urls,
    record_ok,
    without_urls,
)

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


def _without(text: str, labels: tuple[str, ...]) -> str:
    for label in labels:
        text = text.replace(label, "")
    return text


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
        today: Callable[[], date] | None = None,
    ) -> None:
        if not 0.0 < overlap_limit <= 1.0:
            raise ValueError("overlap_limit")
        self._book = book
        self._scanner = scanner
        self._audit_key = audit_key
        self._history = history
        self._banned = banned_words
        self._overlap = overlap_limit
        self._today = today

    def reasons(self, draft: Draft) -> tuple[str, ...]:
        try:
            account = self._book.account(draft.account_id)
        except HarnessRefusedError as exc:
            return (exc.reason,)
        out: list[str] = []
        full = draft.full_text()
        labels = account.labels()
        text = canonical(draft.text)  # S5: as the PEP sends it
        sent_labels = tuple(canonical(label) for label in labels)
        own = _without(text, sent_labels)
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
        if not any(label in text for label in sent_labels):
            out.append("NO_AI_LABEL")
        shown = full + "\n" + (draft.title or "")
        folded = unicodedata.normalize("NFKC", canonical(shown)).casefold()
        words = (*self._banned, *account.banned_words)
        if any(unicodedata.normalize("NFKC", canonical(w)).casefold() in folded for w in words):
            out.append("BANNED_WORD")
        if hype_found(shown, account.hype_words):
            out.append("HYPE")
        # S5: the mark counts only in what the platform gets, and not inside a URL
        sent = shown if account.platform is Platform.NOTE else full
        if promo_urls(shown, account.promo_domains, account.promo_queries) and not has_pr_mark(
            without_urls(sent), account.pr_marks
        ):
            out.append("PROMO_WITHOUT_PR")
        if account.tips or draft.verification is not None or draft.quotes or draft.pair_id:
            out.extend(self._tip_reasons(draft, account.verify_days))
        out.extend(self._guide_reasons(draft, account))
        scanned = "\n".join((draft.title or "", full, *draft.image_refs))
        if self._scanner.scan(scanned.encode("utf-8"), self._audit_key):
            out.append("SECRET")
        parts = (draft.text, draft.title or "", *draft.hashtags, *draft.image_refs)
        if any(BIDI_CONTROLS.intersection(part) for part in parts):
            out.append("BIDI_CONTROL")
        for earlier in self._history.texts(draft.account_id):
            if similarity(own, _without(canonical(earlier), sent_labels)) >= self._overlap:
                out.append("OVERLAP")
                break
        return tuple(out)

    def _guide_reasons(self, draft: Draft, account: Account) -> tuple[str, ...]:
        """S5: a guide goes only to the same owner's paired note account, at its rate."""
        lines = guide_lines(draft.text)
        if not lines or account.platform is Platform.NOTE:  # a paid article guides no one
            return ()
        partner = None
        if account.platform is Platform.THREADS and account.note_account_id is not None:
            try:
                partner = self._book.account(account.note_account_id)
            except HarnessRefusedError:
                partner = None
        allowed = set(guide_urls(account.note_url)) if account.note_url else set()
        if (
            partner is None
            or partner.platform is not Platform.NOTE
            or partner.owner != account.owner
            or not draft.pair_id
            or any(url not in allowed for line in lines for url in guide_urls(line))
        ):
            return ("BAD_GUIDE",)
        earlier = tuple(self._history.texts(draft.account_id))
        guided = sum(1 for t in earlier if guide_lines(t))
        if (guided + 1) * 100 > (len(earlier) + 1) * account.note_guide_percent + 99:
            return ("GUIDE_RATE",)
        return ()

    def _tip_reasons(self, draft: Draft, verify_days: int) -> tuple[str, ...]:
        if self._today is None:
            return ("NO_CLOCK",)
        today = self._today()
        records = (draft.verification, *draft.quotes)
        if not all(record_ok(r, today) for r in records):
            return ("NOT_VERIFIED",)
        if any(r is not None and is_stale(r, today, verify_days) for r in records):
            return ("STALE",)
        return ()

    def require(self, draft: Draft) -> None:
        found = self.reasons(draft)
        if found:
            raise HarnessRefusedError(found[0])
