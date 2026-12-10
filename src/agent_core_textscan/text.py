"""pre-3a G08c (P129 #1): one set of text rules for G05's Final Egress Inspector
(``agent_core_egress``) and G08's SAG scanner (``agent_core.safety.sag_checks``).
docs/reviews/G08C_P129_FIXES.md.

It sits outside both packages: ``agent_core_egress`` does not import ``agent_core``
(G05) and ``agent_core`` does not import ``agent_core_egress`` (``core-does-not-import-
egress``), so a rule both use lives here. Pure: the standard library only, no file,
socket, process, clock or random source (a test runs an import contract on it).

The rules are G05's (G06c-G06e, G08b), with G08c's additions:

- Format characters (``is_format_char``): category Cf, the variation selectors, the
  Mongolian selectors, the grapheme joiner, the Hangul fillers and (G08c #4) the
  Khmer inherent vowels U+17B4 and U+17B5. They are removed before decoding.
- Decoding (``decoded_forms``): percent escapes, ``\\uXXXX`` (surrogate pairs joined),
  HTML character references, once of each kind in G05's order. A text that would
  still change after that (``still_encoded``) is refused by both checks.
- ``normal``: format characters removed, NFKC, format characters removed, and
  (G08c #4, the U24 rule) every space-like character (``str.isspace``, category Zs,
  U+2800) turned into U+0020.
- Canaries compare as ``fold_canary`` (G05's form) with the spaces dropped
  (``drop_spaces``), so a space-like character inside a canary does not hide it.
- Registered secrets (G08c #2): the text is squeezed (every ``SEPARATORS`` character
  and every white space removed) and every window of a registered length, at every
  place, is offered for the caller's keyed comparison (``windows``). A secret is
  found whatever stands next to it, and whatever separators stand inside it (G08b).
- A secret is registered only when its squeezed form has ``MIN_SECRET_CHARS``
  characters and ``MIN_SECRET_KINDS`` kinds of them (``secret_problem``; G06g, Q15
  3-2): lower case, upper case, digits, anything else. A common word, words joined by
  separators or digits alone match too much ordinary text to be registered.
- base64 (G08c #4; G10, P131 #3): a run of base64 characters is also offered decoded
  (``base64_texts``): under each alphabet (standard, URL-safe), from each of the four
  places a base64 text can start at in it (characters glued in front), in the text
  as written and in the text without its white space (a text broken into lines).
  Bytes that are not UTF-8 become U+FFFD.
- ``WindowHasher``: the keyed hash of each window, the HMAC's key states kept.
- JSON: ``json_too_deep`` (one pass, no recursion), ``JsonObject`` (every pair kept)
  and ``json_strings`` (every key and string, no recursion).
"""

from __future__ import annotations

import base64
import hashlib
import html
import re
import unicodedata
from collections.abc import Iterator

MIN_SECRET_CHARS = 8
MIN_SECRET_KINDS = 2  # G06g (Q15 3-2)
# G10: the shortest piece of a partly decoded base64 run that is looked at. Nothing
# shorter can be found: a canary and a registered secret have 8 characters or more.
MIN_BASE64_TEXT = MIN_SECRET_CHARS
MAX_JSON_DEPTH = 64  # PROVISIONAL (G06d, Q10 3)
# G08b: the separators between the parts of a secret, besides every white space.
SEPARATORS = " \t\n\r\f\v\"'`{}[](),;&=<>|-_./:"
_SEPARATOR = re.compile("[\\s" + re.escape(SEPARATORS) + "]+")
_KEPT = re.compile("[^\\s" + re.escape(SEPARATORS) + "]+")

PATTERNS = tuple(
    re.compile(p)
    for p in (
        r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----",
        r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
        r"\bgh[pousr]_[A-Za-z0-9]{36,}",
        r"\bgithub_pat_[A-Za-z0-9_]{40,}",
        r"\bsk-ant-[A-Za-z0-9_-]{20,}",
        r"\bsk-[A-Za-z0-9_-]{32,}",
        r"\bxox[abposr]-[A-Za-z0-9-]{10,}",
        r"\bAIza[0-9A-Za-z_-]{35}",
        r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
    )
)

# Format characters outside category Cf (G06d, Q10 2; G08c #4): variation selectors,
# the Mongolian free variation selectors, the combining grapheme joiner, the Hangul
# fillers and the Khmer inherent vowels.
_FORMAT_EXTRA = (
    frozenset(range(0xFE00, 0xFE10))
    | frozenset(range(0xE0100, 0xE01F0))
    | frozenset(range(0x180B, 0x1810))
    | frozenset({0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0, 0x17B4, 0x17B5})
)
_BRAILLE_BLANK = "\u2800"
_ASCII_SPACES = {i: " " for i in range(128) if chr(i).isspace()}
_PERCENT = re.compile(r"%([0-9A-Fa-f]{2})")
_BACKSLASH_U = re.compile(r"\\u([0-9A-Fa-f]{4})")
_SHA256_BLOCK = 64
_MIN_BASE64_RUN = 12
_BASE64_RUNS = (  # (a run of the alphabet, its two characters beyond letters and digits)
    (re.compile(rf"[A-Za-z0-9+/]{{{_MIN_BASE64_RUN},}}"), b"+/"),
    (re.compile(rf"[A-Za-z0-9_-]{{{_MIN_BASE64_RUN},}}"), b"-_"),
)
_NOT_TEXT = "\ufffd"  # what bytes that are not UTF-8 decode to


# ------------------------------------------------------------------ format characters


def is_format_char(ch: str) -> bool:
    """A Unicode format character, or one of its kind that is not category Cf."""
    return unicodedata.category(ch) == "Cf" or ord(ch) in _FORMAT_EXTRA


def strip_format_chars(text: str) -> str:
    if text.isascii():
        return text
    return "".join(c for c in text if not is_format_char(c))


def has_format_chars(text: str) -> bool:
    return not text.isascii() and any(is_format_char(c) for c in text)


# ------------------------------------------------------------------ spaces, normal form


def is_space_like(ch: str) -> bool:
    """G08c #4 (the U24 rule): white space, category Zs and U+2800 count as a space."""
    return ch.isspace() or ch == _BRAILLE_BLANK or unicodedata.category(ch) == "Zs"


def normal(text: str) -> str:
    """Format characters removed, NFKC, removed again; space-like characters to U+0020."""
    if text.isascii():  # the same answer, faster: ASCII is NFKC and holds no format character
        return text.translate(_ASCII_SPACES)
    form = strip_format_chars(unicodedata.normalize("NFKC", strip_format_chars(text)))
    return "".join(" " if is_space_like(c) else c for c in form)


def fold_canary(text: str) -> str:
    """G05's canary form: the normal form casefolded, then NFKC."""
    return unicodedata.normalize("NFKC", normal(text).casefold())


def drop_spaces(text: str) -> tuple[str, list[int]]:
    """The text without its space-like characters, and the place in ``text`` of each
    character kept."""
    places = [i for i, c in enumerate(text) if not is_space_like(c)]
    return "".join(text[i] for i in places), places


# ------------------------------------------------------------------ decoding


def decode_percent(text: str) -> str:
    """Percent escapes back to bytes, read as UTF-8 (bad sequences replaced)."""
    if "%" not in text:
        return text
    out = bytearray()
    i = 0
    while i < len(text):
        m = _PERCENT.match(text, i)
        if m is not None:
            out.append(int(m.group(1), 16))
            i = m.end()
        else:
            out.extend(text[i].encode("utf-8", "surrogatepass"))
            i += 1
    return out.decode("utf-8", "replace")


def decode_backslash_u(text: str) -> str:
    """``\\uXXXX`` escapes back to characters (surrogate pairs joined, a lone half
    replaced)."""
    if "\\u" not in text:
        return text
    joined = _BACKSLASH_U.sub(lambda m: chr(int(m.group(1), 16)), text)
    return joined.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def decoded_forms(text: str) -> Iterator[str]:
    """The text and its forms decoded once of each kind, in G05's order (percent,
    ``\\uXXXX``, HTML, ``\\uXXXX``), each once. The caller removes the format
    characters first."""
    seen: set[str] = set()
    for first in (text, decode_percent(text)):
        for second in (first, decode_backslash_u(first)):
            for third in (second, html.unescape(second)):
                for form in (third, decode_backslash_u(third)):
                    if form not in seen:
                        seen.add(form)
                        yield form


def still_encoded(text: str) -> bool:
    """G06d: after one decoding of each kind (format characters removed between the
    steps), another decoding would still change the text."""
    full = strip_format_chars(text)
    for decode in (decode_percent, decode_backslash_u, html.unescape, decode_backslash_u):
        full = strip_format_chars(decode(full))
    again = (decode_percent, decode_backslash_u, html.unescape)
    return any(decode(full) != full for decode in again)


def base64_texts(text: str) -> Iterator[str]:
    """G08c #4, G10 (P131 #3): the base64 runs of the text, decoded, each text once.

    A run is ``_MIN_BASE64_RUN`` or more characters of one alphabet (standard, or
    URL-safe); a run of letters and digits only reads the same under both. The base64
    text may start anywhere in its run (``key_<base64>``, ``Zq<base64>``), so each run
    is decoded from its first four places: one of them is the start of a group of
    four. It may be broken by white space (lines of 76 characters, a line break put
    in by hand), so the runs of the text without its space-like characters are read
    too; the text as written is read as well, because gluing the next word on would
    change a run's last group.

    A reading that is UTF-8 text is given whole. Of one that is not (what stood in
    front, or a run that is no base64 text), the pieces of ``MIN_BASE64_TEXT`` or more
    characters between the bytes that are not UTF-8 are given.
    """
    seen: set[str] = set()
    flat = drop_spaces(text)[0]
    for source in (text,) if flat == text else (text, flat):
        for pattern, altchars in _BASE64_RUNS:
            for m in pattern.finditer(source):
                run = m.group()
                for start in range(4):
                    body = run[start:]
                    body = body[: len(body) - (len(body) % 4 == 1)]  # no text has this length
                    # Only the alphabet, padded: decoding cannot fail.
                    raw = base64.b64decode(body + "=" * (-len(body) % 4), altchars=altchars)
                    try:
                        pieces = [raw.decode("utf-8")]
                    except UnicodeDecodeError:  # expected: not all of the run is text
                        pieces = [
                            piece
                            for piece in raw.decode("utf-8", "replace").split(_NOT_TEXT)
                            if len(piece) >= MIN_BASE64_TEXT
                        ]
                    for piece in pieces:
                        if piece not in seen:
                            seen.add(piece)
                            yield piece


# ------------------------------------------------------------------ registered secrets


def squeezed(text: str) -> str:
    """The text without separators and white space (G08b's registration form)."""
    return _SEPARATOR.sub("", text)


def _kind(char: str) -> int:
    if char.islower():
        return 0
    if char.isupper():
        return 1
    if char.isdigit():
        return 2
    return 3


def secret_problem(secret: str) -> str | None:
    """Why a secret cannot be registered, or ``None``: ``SECRET_TOO_SHORT`` (fewer than
    ``MIN_SECRET_CHARS`` once squeezed), ``SECRET_TOO_WEAK`` (fewer than
    ``MIN_SECRET_KINDS`` kinds of characters once squeezed; G06g)."""
    form = squeezed(secret)
    if len(form) < MIN_SECRET_CHARS:
        return "SECRET_TOO_SHORT"
    if len({_kind(c) for c in form}) < MIN_SECRET_KINDS:
        return "SECRET_TOO_WEAK"
    return None


def windows(text: str, lengths: frozenset[int]) -> Iterator[tuple[int, int, str]]:
    """G08c #2: (start, end, window) for every window of each of ``lengths`` in the
    squeezed text, at every place; start and end are places in ``text``."""
    if not lengths:
        return
    places: list[int] = []
    for m in _KEPT.finditer(text):
        places.extend(range(m.start(), m.end()))
    flat = "".join(text[i] for i in places)
    ordered = sorted(lengths)
    for at in range(len(flat)):
        for n in ordered:
            if at + n > len(flat):
                break
            yield places[at], places[at + n - 1] + 1, flat[at : at + n]


class WindowHasher:
    """HMAC-SHA256(key, domain + data) (RFC 2104) with the padded key's two states kept,
    so the many windows of a text cost one copy and one update each; equal to
    ``hmac.new(key, domain + data, hashlib.sha256).digest()`` (a test keeps it so)."""

    def __init__(self, key: bytes, domain: bytes) -> None:
        if len(key) > _SHA256_BLOCK:
            key = hashlib.sha256(key).digest()
        padded = key.ljust(_SHA256_BLOCK, b"\0")
        self._inner = hashlib.sha256(bytes(b ^ 0x36 for b in padded))
        self._inner.update(domain)
        self._outer = hashlib.sha256(bytes(b ^ 0x5C for b in padded))

    def digest(self, data: bytes) -> bytes:
        inner = self._inner.copy()
        inner.update(data)
        outer = self._outer.copy()
        outer.update(inner.digest())
        return outer.digest()


# ------------------------------------------------------------------ JSON


def json_too_deep(text: str, limit: int = MAX_JSON_DEPTH) -> bool:
    """Whether arrays and objects nest deeper than ``limit``: one pass from the front,
    no recursion; brackets inside strings are not counted."""
    depth = 0
    in_string = escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > limit:
                return True
        elif ch in "]}":
            depth -= 1
    return False


class JsonObject(list[tuple[str, object]]):
    """A JSON object read with every pair kept, a repeated key included."""


def json_strings(value: object) -> Iterator[str]:
    """Every key and string of a parsed JSON value, in order, without recursion."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            yield item
        elif isinstance(item, JsonObject):
            for key, inner in reversed(item):
                stack.append(inner)
                stack.append(key)
        elif isinstance(item, list):
            stack.extend(reversed(item))


def looks_like_json(text: str) -> bool:
    """G08c #1: a text read as JSON when it parses: one that starts with ``{`` or ``[``."""
    return text.lstrip(" \t\r\n")[:1] in ("{", "[")


__all__ = [
    "MAX_JSON_DEPTH",
    "MIN_SECRET_CHARS",
    "MIN_SECRET_KINDS",
    "PATTERNS",
    "SEPARATORS",
    "JsonObject",
    "WindowHasher",
    "base64_texts",
    "decode_backslash_u",
    "decode_percent",
    "decoded_forms",
    "drop_spaces",
    "fold_canary",
    "has_format_chars",
    "is_format_char",
    "is_space_like",
    "json_strings",
    "json_too_deep",
    "looks_like_json",
    "normal",
    "secret_problem",
    "squeezed",
    "still_encoded",
    "strip_format_chars",
    "windows",
]
