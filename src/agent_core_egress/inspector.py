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

G08c (P129 #1, #2, #4): the text rules are ``agent_core_textscan.text``'s, shared with
G08 (no copy here). A registered secret is looked for in every window of its length
of the squeezed text, at every place, so it is found whatever stands next to it, and
a squeezed secret shorter than ``MIN_SECRET_CHARS`` (8) cannot be registered, nor
(G06g) one of fewer than two kinds of characters (``SECRET_TOO_WEAK``).
Space-like characters count as a space (the U24 rule) and canaries are compared with
the spaces dropped. A base64 run that decodes to UTF-8 text is also looked at decoded
(canaries, secrets and patterns; the entropy rule measures the run as written).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
from collections import Counter
from collections.abc import Iterator

from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.request import JSON_MEDIA_TYPE, MIN_KEY_BYTES, CanonicalRequest
from agent_core_textscan.text import MIN_SECRET_CHARS as MIN_SECRET_CHARS
from agent_core_textscan.text import PATTERNS as PATTERNS
from agent_core_textscan.text import SEPARATORS as SEPARATORS
from agent_core_textscan.text import (
    JsonObject,
    WindowHasher,
    base64_texts,
    decoded_forms,
    drop_spaces,
    fold_canary,
    json_strings,
    json_too_deep,
    normal,
    secret_problem,
    squeezed,
    still_encoded,
    strip_format_chars,
    windows,
)

MIN_CANARY_CHARS = 8
_FP_DOMAIN = b"agent-core/egress/fingerprint/v2\n"
_REGISTRATION = re.compile(r"([1-9][0-9]{0,8}):([0-9a-f]{64})")
_PATTERNS = PATTERNS  # the name tests/unit/test_g08_sag_checks.py reads
_LONG_TOKEN = re.compile(r"[A-Za-z0-9+/=_-]{32,}")
_ENTROPY_BITS = 4.0


def _keyed(squeezed_text: str, key: bytes) -> str:
    data = squeezed_text.encode("utf-8", "surrogatepass")  # as a window is read (G10)
    return hmac.new(key, _FP_DOMAIN + data, hashlib.sha256).hexdigest()


def fingerprint(secret: str, key: bytes) -> str:
    """The registration of a known secret (C2 4.1 (2), 5.3; G08b): the length of its
    squeezed form and that form's keyed hash, as ``"<length>:<hex>"``."""
    if len(key) < MIN_KEY_BYTES:
        raise ValueError("KEY_TOO_SHORT")
    problem = secret_problem(secret)
    if problem is not None:
        raise ValueError(problem)
    form = squeezed(secret)
    return f"{len(form)}:{_keyed(form, key)}"


def _registered(fingerprints: frozenset[str]) -> dict[int, frozenset[str]]:
    """The registered hashes by the length of their squeezed form."""
    by_length: dict[int, set[str]] = {}
    for item in fingerprints:
        m = _REGISTRATION.fullmatch(item) if type(item) is str else None
        if m is None or int(m.group(1)) < MIN_SECRET_CHARS:
            raise ValueError("BAD_FINGERPRINT")
        by_length.setdefault(int(m.group(1)), set()).add(m.group(2))
    return {n: frozenset(h) for n, h in by_length.items()}


def _entropy(token: str) -> float:
    counts = Counter(token)
    n = len(token)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def _canary_form(text: str) -> str:
    return drop_spaces(fold_canary(text))[0]


def _json_body(text: str) -> object:
    if json_too_deep(text):
        raise EgressRefusedError("BODY_TOO_DEEP")
    try:
        return json.loads(text, object_pairs_hook=JsonObject)
    except ValueError:
        return None  # not JSON: the request rules refuse such a body before this


class FinalEgressInspector:
    def __init__(
        self, *, canaries: tuple[str, ...], fingerprint_key: bytes, fingerprints: frozenset[str]
    ) -> None:
        if len(fingerprint_key) < MIN_KEY_BYTES:
            raise ValueError("KEY_TOO_SHORT")
        if any(
            len(c) < MIN_CANARY_CHARS or len(_canary_form(c)) < MIN_CANARY_CHARS for c in canaries
        ):
            raise ValueError("CANARY_TOO_SHORT")
        self._canaries = canaries
        self._folded_canaries = tuple(_canary_form(c) for c in canaries)
        self._key = fingerprint_key
        self._fingerprints = _registered(fingerprints)
        self._lengths = frozenset(self._fingerprints)
        self._hasher = WindowHasher(fingerprint_key, _FP_DOMAIN)
        self._digests = {
            n: frozenset(bytes.fromhex(h) for h in hashes)
            for n, hashes in self._fingerprints.items()
        }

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
        for form in decoded_forms(text):
            kind = self._finding_in(where, form, measure=True)
            if kind is not None:
                return kind
            for decoded in base64_texts(form):
                kind = self._finding_in(where, decoded, measure=False)
                if kind is not None:
                    return kind
        if single_encoding and still_encoded(text):
            return "DOUBLE_ENCODING"
        return None

    def _is_registered(self, window: str) -> bool:
        """``_keyed`` as bytes (a window is hashed at every place). A lone surrogate
        (a JSON string may hold one) is read as G08 reads it, not refused by the
        codec (G10, P131 #2): the only refusal of ``inspect`` is ``EgressRefusedError``."""
        data = window.encode("utf-8", "surrogatepass")
        return self._hasher.digest(data) in self._digests[len(window)]

    def _finding_in(self, where: str, form: str, *, measure: bool) -> str | None:
        folded = _canary_form(form)
        if any(c in folded for c in self._folded_canaries):
            return "CANARY"
        normal_form = normal(form)
        for view in (form,) if normal_form == form else (form, normal_form):
            for _, _, window in windows(view, self._lengths):
                if self._is_registered(window):
                    return "FINGERPRINT"
            if any(p.search(view) for p in PATTERNS):
                return "CREDENTIAL_PATTERN"
            if measure and where != "body":
                for token in _LONG_TOKEN.findall(view):
                    if _entropy(token) >= _ENTROPY_BITS:
                        return "HIGH_ENTROPY"
        return None

    def inspect(self, req: CanonicalRequest) -> None:
        for where, text, single_encoding in self._fields(req):
            kind = self._finding(where, text, single_encoding)
            if kind is not None:
                raise EgressRefusedError(f"INSPECT:{kind}:{where}")
