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

G06d (Q10): every format character (``request.is_format_char``: category Cf and its
kind) is removed before decoding, after it and after NFKC. A URL, query, header or
JSON-string value that is still encoded after one decoding of each kind (``%2541``,
``&amp;#65;``) is refused (``INSPECT:DOUBLE_ENCODING:<where>``); the JSON body's own
text is not, its ``\\uXXXX`` being how JSON writes a character. A JSON body nested
deeper than ``request.MAX_JSON_DEPTH`` is refused (``BODY_TOO_DEEP``) before it is
parsed, and its strings are walked without recursion.

G08b (decision 6 on G08's judgement points): a known secret is registered by the
keyed hash of its squeezed form (every ``SEPARATORS`` character and every white
space removed) and that form's length, as ``"<length>:<hex>"``. A text is cut into
pieces at the separators; a run of whole pieces whose squeezed text has a registered
length is hashed and compared, so a secret is found whatever separators stand
between its parts, but only from the start of a piece to the end of one (a secret
glued to other letters is not found, as before). A squeezed secret shorter than
``MIN_SECRET_CHARS`` is not registered; a registration in any other form is refused.
The same rules are in ``agent_core.safety.sag_checks`` (G08); a test keeps them equal.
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
from agent_core_egress.request import (
    JSON_MEDIA_TYPE,
    MIN_KEY_BYTES,
    CanonicalRequest,
    JsonObject,
    json_strings,
    json_too_deep,
    strip_format_chars,
)

MIN_CANARY_CHARS = 8
MIN_SECRET_CHARS = 8
# G08b: the separators between the parts of a secret, besides every white space.
SEPARATORS = " \t\n\r\f\v\"'`{}[](),;&=<>|-_./:"
_FP_DOMAIN = b"agent-core/egress/fingerprint/v2\n"
_PIECE = re.compile("[^\\s" + re.escape(SEPARATORS) + "]+")
_SEPARATOR = re.compile("[\\s" + re.escape(SEPARATORS) + "]+")
_REGISTRATION = re.compile(r"([1-9][0-9]{0,8}):([0-9a-f]{64})")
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
_LONG_TOKEN = re.compile(r"[A-Za-z0-9+/=_-]{32,}")
_ENTROPY_BITS = 4.0
_BACKSLASH_U = re.compile(r"\\u([0-9A-Fa-f]{4})")
_PERCENT = re.compile(r"%([0-9A-Fa-f]{2})")


def _keyed(squeezed: str, key: bytes) -> str:
    return hmac.new(key, _FP_DOMAIN + squeezed.encode(), hashlib.sha256).hexdigest()


def fingerprint(secret: str, key: bytes) -> str:
    """The registration of a known secret (C2 4.1 (2), 5.3; G08b): the length of its
    squeezed form and that form's keyed hash, as ``"<length>:<hex>"``."""
    if len(key) < MIN_KEY_BYTES:
        raise ValueError("KEY_TOO_SHORT")
    squeezed = _SEPARATOR.sub("", secret)
    if len(squeezed) < MIN_SECRET_CHARS:
        raise ValueError("SECRET_TOO_SHORT")
    return f"{len(squeezed)}:{_keyed(squeezed, key)}"


def _registered(fingerprints: frozenset[str]) -> dict[int, frozenset[str]]:
    """The registered hashes by the length of their squeezed form."""
    by_length: dict[int, set[str]] = {}
    for item in fingerprints:
        m = _REGISTRATION.fullmatch(item) if type(item) is str else None
        if m is None or int(m.group(1)) < MIN_SECRET_CHARS:
            raise ValueError("BAD_FINGERPRINT")
        by_length.setdefault(int(m.group(1)), set()).add(m.group(2))
    return {n: frozenset(h) for n, h in by_length.items()}


def squeezed_runs(text: str, lengths: frozenset[int]) -> Iterator[tuple[int, int, str]]:
    """(start, end, squeezed): each run of whole pieces of ``text`` whose squeezed text
    has one of ``lengths``; start and end are places in ``text``."""
    if not lengths:
        return
    spans = [m.span() for m in _PIECE.finditer(text)]
    squeezed = "".join(text[a:b] for a, b in spans)
    starts: list[int] = []
    ends: dict[int, int] = {}
    at = 0
    for i, (a, b) in enumerate(spans):
        starts.append(at)
        at += b - a
        ends[at] = i
    for i, at in enumerate(starts):
        for n in lengths:
            j = ends.get(at + n)
            if j is not None:
                yield spans[i][0], spans[j][1], squeezed[at : at + n]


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


def _still_encoded(text: str) -> bool:
    """G06d: after one decoding of each kind (format characters removed between the
    steps), another decoding would still change the text."""
    full = text
    for decode in (_decode_percent, _decode_backslash_u, html.unescape, _decode_backslash_u):
        full = strip_format_chars(decode(full))
    again = (_decode_percent, _decode_backslash_u, html.unescape)
    return any(decode(full) != full for decode in again)


def _normal(text: str) -> str:
    """NFKC with the format characters removed (G06c: zero-width; G06d: all)."""
    return strip_format_chars(unicodedata.normalize("NFKC", strip_format_chars(text)))


def _folded(text: str) -> str:
    return unicodedata.normalize("NFKC", _normal(text).casefold())


def _json_body(text: str) -> object:
    if json_too_deep(text):
        raise EgressRefusedError("BODY_TOO_DEEP")
    try:
        return json.loads(text, object_pairs_hook=JsonObject)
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
        self._fingerprints = _registered(fingerprints)
        self._lengths = frozenset(self._fingerprints)

    def _fields(self, req: CanonicalRequest) -> Iterator[tuple[str, str, bool]]:
        """(where, text, whether a still-encoded text is refused)."""
        yield "url", req.path, True
        for k, v in req.query:
            yield "query", k, True
            yield "query", v, True
        for _name, value in req.headers:
            yield "header", value, True
        for body_header in (req.content_type, req.content_encoding):
            if body_header is not None:
                yield "header", body_header, True
        text = req.body.decode("utf-8", "replace")
        is_json = req.content_type == JSON_MEDIA_TYPE
        yield "body", text, not is_json  # a JSON text's own escapes are not a level
        if is_json:
            for s in json_strings(_json_body(text)):
                yield "body", s, True

    def _finding(self, where: str, text: str, single_encoding: bool) -> str | None:
        text = strip_format_chars(text)
        for form in _decoded(text):
            kind = self._finding_in(where, form)
            if kind is not None:
                return kind
        if single_encoding and _still_encoded(text):
            return "DOUBLE_ENCODING"
        return None

    def _finding_in(self, where: str, form: str) -> str | None:
        folded = _folded(form)
        if any(c in folded for c in self._folded_canaries):
            return "CANARY"
        for view in (form, _normal(form)):
            for _, _, run in squeezed_runs(view, self._lengths):
                if _keyed(run, self._key) in self._fingerprints[len(run)]:
                    return "FINGERPRINT"
            if any(p.search(view) for p in _PATTERNS):
                return "CREDENTIAL_PATTERN"
            if where != "body":
                for token in _LONG_TOKEN.findall(view):
                    if _entropy(token) >= _ENTROPY_BITS:
                        return "HIGH_ENTROPY"
        return None

    def inspect(self, req: CanonicalRequest) -> None:
        for where, text, single_encoding in self._fields(req):
            kind = self._finding(where, text, single_encoding)
            if kind is not None:
                raise EgressRefusedError(f"INSPECT:{kind}:{where}")
