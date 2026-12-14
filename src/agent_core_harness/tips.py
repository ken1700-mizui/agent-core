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

S5 (P141):

- ``canonical``: the text as the PEP sends it (format characters removed, the same rule
  as the PEP's ``strip_format_chars``); hype, promotional URLs, PR marks and the AI label
  are read in it.
- ``hype_found`` reads the text without punctuation, symbols and combining marks, with
  percent words and kanji numbers before ``%`` made ``%`` and digits, and a word that
  ends in る by its stem (「必ず稼げます」; a negation right after the stem is not hype).
  Not every form is found (furigana, readings, new phrasings): the owner still reads the
  text.
- ``promo_urls`` also reads ``tag[]`` names, IP hosts, punycode, 「。」 as a dot, ``%2e``,
  and a query after ``#``; registered domains are compared in their punycode form. A PR
  mark inside a URL is not a mark (``without_urls``).
- ``guide_lines``: the lines that guide to a paid article (``GUIDE_WORDS``).
- ``records_sha256``: the hash of a draft's records (it goes into the approved body).
- ``tokyo_day``: a record's day is the reader's day, Asia/Tokyo (UTC+9, no summer time).
- ``MIN_LABEL_CHARS``: an AI label (a choice or the picked one) has at least this many
  visible characters.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Protocol

from agent_core_textscan.text import strip_format_chars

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
PAID_WORDS = "ここから有料"  # S5: a line with these words is a paid mark, exact or not
GUIDE_WORDS = "noteの有料記事"  # S5: a line with these words guides to a paid article
GUIDE_LEAD = "▶ 本格のやり方は note の有料記事"
MIN_LABEL_CHARS = 4
MAX_PRICE_YEN = 100_000  # this skeleton's own cap (note's own price rules were not read)
TOKYO = timezone(timedelta(hours=9), "Asia/Tokyo")
# a URL, with or without its scheme (a platform links ``shop.example/x`` too); only URL
# characters after NFKC, so a word right after the URL does not hide its host. S5: an IP
# host (v6 with a scheme only), a punycode top-level label
_URL_TAIL = r"(?::\d+)?(?:[/?#][a-z0-9\-._~:/?#\[\]@!$&*+,;=%]*)?"
_URL = re.compile(
    r"(?:(?:https?://)?(?:(?:[a-z0-9-]+\.)+(?:xn--[a-z0-9-]+|[a-z]{2,})|\d{1,3}(?:\.\d{1,3}){3})"
    r"|https?://(?:[^\s/?#@]*@)?\[[0-9a-f:.]+\])" + _URL_TAIL,
    re.IGNORECASE,
)
_DOTS = str.maketrans({"\u3002": ".", "\uff0e": ".", "\uff61": "."})
_DOT_ESCAPE = re.compile(r"%2e", re.IGNORECASE)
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


class _Recorded(Protocol):
    @property
    def verification(self) -> Verification | None: ...

    @property
    def quotes(self) -> tuple[Verification, ...]: ...


def records_sha256(draft: _Recorded) -> str | None:
    """S5: the SHA-256 of a draft's records (its own and the ones it quotes), or None when
    it has none. It goes into the approved request's body: a record changed after the
    approval makes another body."""
    records = (draft.verification, *draft.quotes)
    if all(r is None for r in records):
        return None
    document = [
        None
        if r is None
        else {
            # str(): a record of other types is refused by the checker, never hashed wrong
            "tool": str(r.tool),
            "version": str(r.version),
            "checked_on": str(r.checked_on),
            "steps": str(r.steps),
            "passed": r.passed is True,
        }
        for r in records
    ]
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(b"agent-core/v1/sns/records\x00" + text.encode("ascii")).hexdigest()


class _Wall(Protocol):
    def now(self) -> datetime: ...


def tokyo_day(now: datetime) -> date:
    """S5: the day in Asia/Tokyo (the reader's day) of an aware time."""
    if now.tzinfo is None:
        raise ValueError("an aware time")
    return now.astimezone(TOKYO).date()


def tokyo_today(wall: _Wall) -> Callable[[], date]:
    """S5: the checker's clock: ``wall``'s day in Asia/Tokyo."""
    return lambda: tokyo_day(wall.now())


def canonical(text: str) -> str:
    """S5: the text as the PEP sends it (format characters removed)."""
    return strip_format_chars(text)


def label_chars(text: str) -> int:
    """S5: the visible characters of a label (NFKC, no format characters, no spaces)."""
    return len("".join(unicodedata.normalize("NFKC", canonical(text)).split()))


def label_ok(text: str) -> bool:
    return label_chars(text) >= MIN_LABEL_CHARS


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", canonical(text)).casefold()


def _squeezed(text: str) -> str:
    return "".join(_fold(text).split())


_PERCENT_WORDS = ("パーセント", "percent", "\u066a", "\u2030")
_KANJI_DIGITS = str.maketrans("〇一二三四五六七八九", "0123456789")
_KANJI_NUMBER = re.compile(r"[〇一二三四五六七八九百]+(?=%)")
_NEGATION = ("な", "ず", "ぬ", "らな", "らず", "らぬ")


def _kanji_number(match: re.Match[str]) -> str:
    digits = match.group(0)
    if digits == "百":
        return "100"
    return digits.replace("百", "00").translate(_KANJI_DIGITS)


def _hype_form(text: str) -> str:
    """S5: the form hype is read in (see the module text)."""
    folded = _fold(text)
    for word in _PERCENT_WORDS:
        folded = folded.replace(word, "%")
    kept = []
    for char in folded:
        kind = unicodedata.category(char)
        if char == "%" or not (char.isspace() or kind[0] in "PSZ" or kind in ("Mn", "Me")):
            kept.append(char)
    return _KANJI_NUMBER.sub(_kanji_number, "".join(kept))


def hype_found(text: str, extra: Iterable[str] = ()) -> bool:
    form = _hype_form(text)
    for word in (*HYPE_WORDS, *extra):
        w = _hype_form(word)
        if not w:
            continue
        stem = w[:-1] if len(w) >= 3 and w.endswith("る") else w
        start = form.find(stem)
        while start != -1:
            after = form[start + len(stem) :]
            if stem == w or not after.startswith(_NEGATION):
                return True
            start = form.find(stem, start + 1)
    return False


def _ascii_host(host: str) -> str:
    """A host in its punycode form when it has one (the standard library's IDNA 2003
    codec; a name it cannot encode stays as it is)."""
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return host


def _host_under(host: str, domains: Iterable[str]) -> bool:
    host = _ascii_host(host)
    for domain in domains:
        d = _ascii_host(_fold(domain).translate(_DOTS).strip("."))
        if d and (host == d or host.endswith("." + d)):
            return True
    return False


def _unquote(text: str) -> str:
    raw = re.sub(rb"%([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), text.encode())
    return raw.decode("utf-8", "replace").replace("+", " ")


def _parts(url: str) -> tuple[str, tuple[str, ...]]:
    """The host and the query's names of ``url`` (the harness imports no URL library: the
    S1 boundary keeps network modules out). S5: a query after ``#`` counts, and a name's
    ``[...]`` (``tag[]``) is not part of it."""
    rest = url.split("://", 1)[-1]
    authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
    host = authority.rsplit("@", 1)[-1]
    host = host.split("]", 1)[0] + "]" if host.startswith("[") else host.split(":", 1)[0]
    tail = rest[len(authority) :]
    query = re.split(r"[?#]", tail, maxsplit=1)[1] if re.search(r"[?#]", tail) else ""
    names = tuple(
        _unquote(part.split("=", 1)[0]).split("[", 1)[0]
        for part in re.split(r"[?#&;]", query)
        if part
    )
    return _unquote(host).casefold().translate(_DOTS).strip("."), names


def _url_form(text: str) -> str:
    """S5: the form URLs are found in: the canonical text, NFKC, 「。」 and ``%2e`` as dots."""
    return _DOT_ESCAPE.sub(".", unicodedata.normalize("NFKC", canonical(text)).translate(_DOTS))


def promo_urls(
    text: str, domains: Iterable[str] = (), queries: Iterable[str] = ()
) -> tuple[str, ...]:
    """The URLs of ``text`` that promote: a promotional query name or a registered host."""
    names = {_fold(q) for q in (*PROMO_QUERIES, *queries)}
    domains = tuple(domains)
    found: list[str] = []
    for url in _URL.findall(_url_form(text)):
        host, query_names = _parts(url)
        if _host_under(host, domains) or any(_fold(k) in names for k in query_names):
            found.append(url)
    return tuple(found)


def without_urls(text: str) -> str:
    """S5: ``text`` (in the form URLs are found in) with its URLs taken out: a PR mark
    inside a URL (``...?tag=x#PR``) is not a mark."""
    return _URL.sub(" ", _url_form(text))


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


def guide_lines(text: str) -> tuple[str, ...]:
    """S5: the lines of ``text`` that guide to a paid article (``GUIDE_WORDS`` in them,
    read as the PEP sends them, spaces removed)."""
    words = _squeezed(GUIDE_WORDS)
    return tuple(line for line in text.split("\n") if words in _squeezed(line))


def guide_urls(line: str) -> tuple[str, ...]:
    """S5: the URLs of a guide line, in the form URLs are found in."""
    return tuple(_URL.findall(_url_form(line)))


def paid_lines(text: str) -> tuple[str, ...]:
    """S5: the lines of ``text`` that mark a paid part, exact or not (``PAID_WORDS`` in
    them after the canonical form, NFKC and with spaces removed)."""
    words = _squeezed(PAID_WORDS)
    return tuple(line for line in text.split("\n") if words in _squeezed(line))


def pair_id(free_account_id: str, paid_account_id: str, title: str) -> str:
    digest = hashlib.sha256(
        "\x00".join(("agent-core/v1/sns/pair", free_account_id, paid_account_id, title)).encode()
    ).hexdigest()
    return f"pair-{digest[:16]}"


def guide_due(index: int, percent: int) -> bool:
    """Whether the ``index``-th free tip (from 0) carries the guide: ``percent`` of them,
    spread evenly."""
    return (index + 1) * percent // 100 > index * percent // 100
