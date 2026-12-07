"""The Final Egress Inspector (C2 5.3): a supplement to the structural rules.

It looks at the sealed request itself, before the credential goes in: the URL
(also with its percent escapes decoded), the query keys and values, the header
values and the body (as bytes read as UTF-8, and for JSON also the decoded
strings). It finds registered canaries, known secrets by their keyed fingerprint,
credential shapes, and long random tokens in the URL, query and headers. A
finding refuses the request with ``INSPECT:<kind>:<where>``; the value found is
never part of the refusal (C2 14.2).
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
from agent_core_egress.request import MIN_KEY_BYTES, CanonicalRequest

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


def fingerprint(secret: str, key: bytes) -> str:
    """The keyed fingerprint of a known secret (C2 4.1 (2), 5.3)."""
    if len(key) < MIN_KEY_BYTES:
        raise ValueError("KEY_TOO_SHORT")
    return hmac.new(key, _FP_DOMAIN + secret.encode(), hashlib.sha256).hexdigest()


def _entropy(token: str) -> float:
    counts = Counter(token)
    n = len(token)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def _decode_percent(path: str) -> str:
    out = bytearray()
    i = 0
    while i < len(path):
        pair = path[i + 1 : i + 3]
        if path[i] == "%" and len(pair) == 2 and all(c in "0123456789ABCDEFabcdef" for c in pair):
            out.append(int(pair, 16))
            i += 3
        else:
            out.extend(path[i].encode())
            i += 1
    return out.decode("utf-8", "replace")


def _json_strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _json_strings(item)
    elif isinstance(value, dict):
        for k, v in value.items():
            yield str(k)
            yield from _json_strings(v)


def _is_json(content_type: str | None) -> bool:
    if content_type is None:
        return False
    media = content_type.split(";", 1)[0].strip().lower()
    return media == "application/json" or media.endswith("+json")


class FinalEgressInspector:
    def __init__(
        self, *, canaries: tuple[str, ...], fingerprint_key: bytes, fingerprints: frozenset[str]
    ) -> None:
        if len(fingerprint_key) < MIN_KEY_BYTES:
            raise ValueError("KEY_TOO_SHORT")
        if any(len(c) < MIN_CANARY_CHARS for c in canaries):
            raise ValueError("CANARY_TOO_SHORT")
        self._canaries = canaries
        self._key = fingerprint_key
        self._fingerprints = fingerprints

    def _fields(self, req: CanonicalRequest) -> Iterator[tuple[str, str]]:
        yield "url", req.path
        yield "url", _decode_percent(req.path)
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
        if _is_json(req.content_type):
            try:
                decoded = json.loads(text)
            except ValueError:
                decoded = None
            for s in _json_strings(decoded):
                yield "body", s

    def _finding(self, where: str, text: str) -> str | None:
        if any(c in text for c in self._canaries):
            return "CANARY"
        for token in _TOKEN_SPLIT.split(text):
            if token and fingerprint(token, self._key) in self._fingerprints:
                return "FINGERPRINT"
        if any(p.search(text) for p in _PATTERNS):
            return "CREDENTIAL_PATTERN"
        if where != "body":
            for token in _LONG_TOKEN.findall(text):
                if _entropy(token) >= _ENTROPY_BITS:
                    return "HIGH_ENTROPY"
        return None

    def inspect(self, req: CanonicalRequest) -> None:
        for where, text in self._fields(req):
            kind = self._finding(where, text)
            if kind is not None:
                raise EgressRefusedError(f"INSPECT:{kind}:{where}")
