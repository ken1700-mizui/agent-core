"""The Final Egress Inspector (C2 5.3): a supplement to the structural rules.

It looks at the sealed request itself, before the credential goes in: the URL,
the query keys and values, the header values and the body (as bytes read as UTF-8,
and the strings of the JSON body, every value of a repeated key included). It finds
registered canaries, known secrets by their keyed fingerprint, credential shapes,
and long random tokens in the URL, query and headers. A finding refuses the request
with ``INSPECT:<kind>:<where>``; the value found is never part of the refusal
(C2 14.2).

G06c: each text is also looked at decoded (percent escapes, ``\\uXXXX`` escapes,
HTML character references, and their combinations) and normalised (NFKC, zero-width
characters removed). Canaries are compared after casefolding both sides; the other
checks see the decoded and normalised text without casefolding. What it still does
not decode (base64 and other encodings, a value split over several fields, look-alike
characters NFKC does not fold) is listed in docs/reviews/G06C_P121_FIXES.md.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterator

from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.request import JSON_MEDIA_TYPE, MIN_KEY_BYTES, CanonicalRequest

MIN_CANARY_CHARS = 8
_FP_DOMAIN = b"agent-core/egress/fingerprint/v1\n"
_PATTERNS = tuple(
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
_TOKEN_SPLIT = re.compile(r"[\s\"'`{}\[\](),;&=<>|]+")
_LONG_TOKEN = re.compile(r"[A-Za-z0-9+/=_-]{32,}")
_ENTROPY_BITS = 4.0
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u180e\u00ad"))
_BACKSLASH_U = re.compile(r"\\u([0-9A-Fa-f]{4})")
_PERCENT = re.compile(r"%([0-9A-Fa-f]{2})")


def fingerprint(secret: str, key: bytes) -> str:
    """The keyed fingerprint of a known secret (C2 4.1 (2), 5.3)."""
    if len(key) < MIN_KEY_BYTES:
        raise ValueError("KEY_TOO_SHORT")
    return hmac.new(key, _FP_DOMAIN + secret.encode(), hashlib.sha256).hexdigest()


def _entropy(token: str) -> float:
    counts = Counter(token)
    n = len(token)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def _decode_percent(text: str) -> str:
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


def _decode_backslash_u(text: str) -> str:
    """``\\uXXXX`` escapes back to characters (surrogate pairs joined)."""
    if "\\u" not in text:
        return text
    joined = _BACKSLASH_U.sub(lambda m: chr(int(m.group(1), 16)), text)
    return joined.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _decoded(text: str) -> Iterator[str]:
    """The text and its decoded forms, each once."""
    seen: set[str] = set()
    for first in (text, _decode_percent(text)):
        for second in (first, _decode_backslash_u(first)):
            for third in (second, html.unescape(second)):
                for form in (third, _decode_backslash_u(third)):
                    if form not in seen:
                        seen.add(form)
                        yield form


def _normal(text: str) -> str:
    """NFKC with the zero-width characters removed (G06c)."""
    return unicodedata.normalize("NFKC", text.translate(_ZERO_WIDTH)).translate(_ZERO_WIDTH)


def _folded(text: str) -> str:
    return unicodedata.normalize("NFKC", _normal(text).casefold())


class _Pairs(list[tuple[str, object]]):
    """A JSON object read with every pair kept, a repeated key included."""


def _json_strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, _Pairs):
        for k, v in value:
            yield k
            yield from _json_strings(v)
    elif isinstance(value, list):
        for item in value:
            yield from _json_strings(item)


def _json_body(text: str) -> object:
    try:
        return json.loads(text, object_pairs_hook=_Pairs)
    except ValueError:
        return None


class FinalEgressInspector:
    def __init__(
        self, *, canaries: tuple[str, ...], fingerprint_key: bytes, fingerprints: frozenset[str]
    ) -> None:
        if len(fingerprint_key) < MIN_KEY_BYTES:
            raise ValueError("KEY_TOO_SHORT")
        if any(len(c) < MIN_CANARY_CHARS or len(_folded(c)) < MIN_CANARY_CHARS for c in canaries):
            raise ValueError("CANARY_TOO_SHORT")
        self._canaries = canaries
        self._folded_canaries = tuple(_folded(c) for c in canaries)
        self._key = fingerprint_key
        self._fingerprints = fingerprints

    def _fields(self, req: CanonicalRequest) -> Iterator[tuple[str, str]]:
        yield "url", req.path
        for k, v in req.query:
            yield "query", k
            yield "query", v
        for _name, value in req.headers:
            yield "header", value
        for body_header in (req.content_type, req.content_encoding):
            if body_header is not None:
                yield "header", body_header
        text = req.body.decode("utf-8", "replace")
        yield "body", text
        if req.content_type == JSON_MEDIA_TYPE:
            for s in _json_strings(_json_body(text)):
                yield "body", s

    def _finding(self, where: str, text: str) -> str | None:
        for form in _decoded(text):
            kind = self._finding_in(where, form)
            if kind is not None:
                return kind
        return None

    def _finding_in(self, where: str, form: str) -> str | None:
        folded = _folded(form)
        if any(c in folded for c in self._folded_canaries):
            return "CANARY"
        for view in (form, _normal(form)):
            for token in _TOKEN_SPLIT.split(view):
                if token and fingerprint(token, self._key) in self._fingerprints:
                    return "FINGERPRINT"
            if any(p.search(view) for p in _PATTERNS):
                return "CREDENTIAL_PATTERN"
            if where != "body":
                for token in _LONG_TOKEN.findall(view):
                    if _entropy(token) >= _ENTROPY_BITS:
                        return "HIGH_ENTROPY"
        return None

    def inspect(self, req: CanonicalRequest) -> None:
        for where, text in self._fields(req):
            kind = self._finding(where, text)
            if kind is not None:
                raise EgressRefusedError(f"INSPECT:{kind}:{where}")
