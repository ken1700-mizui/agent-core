"""S4: the first genre, practical AI tips (free on Threads, the full method in a paid
note article).

- ``Verification``: the record of a tip's check (the tool's name and version, the day of
  the check, the steps' result, and whether it passed). A tip account's draft without a
  passed record of a day not after today is ``NOT_VERIFIED`` and never shown for
  approval; a record older than the account's ``verify_days`` is ``STALE`` (the draft is
  shown with an old mark and cannot be approved or sent until the tip is checked again;
  the same holds for the tips a paid article quotes).
- ``HYPE_WORDS``: claims a tip never makes (the book adds its own); matched after NFKC,
  case folding and with spaces removed.
- A promotional URL (a query name of ``PROMO_QUERIES`` or the book's, or a host under a
  domain the book registers) needs a PR mark (``PR_MARKS`` or the book's) in the post.
- ``pair_id`` names a free tip and the paid article it leads to (``roles.TipPair``);
  ``guide_due`` spreads the guide to the article over the free posts at the book's rate.
- ``AI_LABEL_CHOICES``: the AI label's three default choices.

The lists are this skeleton's first values (the design document SNS_HARNESS_DESIGN v1.1
was not received; only the instruction's summary was).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

AI_LABEL_CHOICES: tuple[str, ...] = (
    "この投稿は AI の手を借りて作っています",
    "AI で下書きし、人が確認しています",
    "#AI生成",
)
DEFAULT_VERIFY_DAYS = 90
MAX_VERIFY_DAYS = 3650
HYPE_WORDS: tuple[str, ...] = (
    "誰でも必ず",
    "絶対に稼げる",
    "100%",
    "必ず稼げる",
    "確実に稼げる",
    "絶対に儲かる",
    "必ず儲かる",
)
PROMO_QUERIES: tuple[str, ...] = (
    "tag",
    "a8mat",
    "aff",
    "aff_id",
    "affid",
    "affiliate",
    "affiliate_id",
)
PR_MARKS: tuple[str, ...] = ("#PR", "#広告", "【PR】", "【広告】", "[PR]")
PAID_MARK = "――― ここから有料 ―――"
# a URL, with or without its scheme (a platform links ``shop.example/x`` too); only URL
# characters after NFKC, so a word right after the URL does not hide its host
_URL = re.compile(
    r"(?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?(?:[/?#][a-z0-9\-._~:/?#\[\]@!$&*+,;=%]*)?",
    re.IGNORECASE,
)
_MAX_RECORD_TEXT = 2000


@dataclass(frozen=True)
class Verification:
    tool: str
    version: str
    checked_on: date
    steps: str
    passed: bool


def record_ok(record: Verification | None, today: date) -> bool:
    """A record of a passed check, filled in, of a day not after ``today``."""
    if not isinstance(record, Verification) or record.passed is not True:
        return False
    if type(record.checked_on) is not date or record.checked_on > today:
        return False
    texts: tuple[object, ...] = (record.tool, record.version, record.steps)
    return all(isinstance(t, str) and bool(t.strip()) and len(t) <= _MAX_RECORD_TEXT for t in texts)


def is_stale(record: Verification, today: date, verify_days: int) -> bool:
    return (today - record.checked_on).days > verify_days


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _squeezed(text: str) -> str:
    return "".join(_fold(text).split())


def hype_found(text: str, extra: Iterable[str] = ()) -> bool:
    folded = _squeezed(text)
    return any(_squeezed(w) in folded for w in (*HYPE_WORDS, *extra) if _squeezed(w))


def _host_under(host: str, domains: Iterable[str]) -> bool:
    for domain in domains:
        d = _fold(domain).strip(".")
        if d and (host == d or host.endswith("." + d)):
            return True
    return False


def _unquote(text: str) -> str:
    raw = re.sub(rb"%([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), text.encode())
    return raw.decode("utf-8", "replace").replace("+", " ")


def _parts(url: str) -> tuple[str, tuple[str, ...]]:
    """The host and the query's names of ``url`` (the harness imports no URL library: the
    S1 boundary keeps network modules out)."""
    rest = url.split("://", 1)[-1].split("#", 1)[0]
    authority = re.split(r"[/?]", rest, maxsplit=1)[0]
    host = authority.rsplit("@", 1)[-1]
    host = host.split("]", 1)[0] + "]" if host.startswith("[") else host.split(":", 1)[0]
    query = rest.split("?", 1)[1] if "?" in rest else ""
    names = tuple(_unquote(part.split("=", 1)[0]) for part in re.split(r"[&;]", query) if part)
    return _unquote(host).casefold().strip("."), names


def promo_urls(
    text: str, domains: Iterable[str] = (), queries: Iterable[str] = ()
) -> tuple[str, ...]:
    """The URLs of ``text`` that promote: a promotional query name or a registered host."""
    names = {_fold(q) for q in (*PROMO_QUERIES, *queries)}
    domains = tuple(domains)
    found: list[str] = []
    for url in _URL.findall(unicodedata.normalize("NFKC", text)):
        host, query_names = _parts(url)
        if _host_under(host, domains) or any(_fold(k) in names for k in query_names):
            found.append(url)
    return tuple(found)


def has_pr_mark(text: str, extra: Iterable[str] = ()) -> bool:
    folded = _fold(text)
    for mark in (*PR_MARKS, *extra):
        m = _fold(mark)
        if not m:
            continue
        start = folded.find(m)
        while start != -1:
            after = folded[start + len(m) : start + len(m) + 1]
            if not (m[-1].isalnum() or m[-1] == "_") or not (after.isalnum() or after == "_"):
                return True
            start = folded.find(m, start + 1)
    return False


def pair_id(free_account_id: str, paid_account_id: str, title: str) -> str:
    digest = hashlib.sha256(
        "\x00".join(("agent-core/v1/sns/pair", free_account_id, paid_account_id, title)).encode()
    ).hexdigest()
    return f"pair-{digest[:16]}"


def guide_due(index: int, percent: int) -> bool:
    """Whether the ``index``-th free tip (from 0) carries the guide: ``percent`` of them,
    spread evenly."""
    return (index + 1) * percent // 100 > index * percent // 100
