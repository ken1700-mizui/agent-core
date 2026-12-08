"""CanonicalRequest, the keyed request hash, the sealed request and the
deterministic HTTP/1.1 build (C1 9.5, C2 5.6).

The Gateway builds the bytes itself from the CanonicalRequest; it never sends
bytes it was handed (C2 5.6). Every consumer (``canonicalize``, ``build_http11``
and EgressCheck) runs the same ``check_request``, so a CanonicalRequest made
directly, without ``canonicalize``, is refused at the same rules.

G06c: the path follows the strict grammar (``destination.path_problem``); only
POST, PUT and PATCH carry a body; a body is ``application/json`` (exactly), valid
UTF-8 JSON without NaN or Infinity, and not content-encoded (``identity`` only);
the credential value is bounded and the request size counts it.

G06d (Q10): JSON nesting deeper than ``MAX_JSON_DEPTH`` is refused
(``BODY_TOO_DEEP``) before the body is parsed, counted in one pass without
recursion. Unicode format characters (``is_format_char``: category Cf, variation
selectors, the Mongolian selectors, the grapheme joiner and the Hangul fillers) are
removed by ``canonicalize`` from the query and from the strings of a JSON body
(written or as ``\\uXXXX``), so the request carried is the text the inspector
checks; a request still holding one is refused (``FORMAT_CHAR_NOT_ALLOWED``).
The path and header values are ASCII by their own rules.

G06e (Q12, the decision on G06d's 8.4): a format character written encoded
(``%E2%80%8E``, ``\\u200e`` written in the text, ``&#x200E;``, ``&lrm;``) is refused
too (``FORMAT_CHAR_NOT_ALLOWED``), wherever it is carried: each text is also looked at
decoded once of each kind, in the inspector's order (percent, ``\\uXXXX``, HTML,
``\\uXXXX``). ``canonicalize`` does not decode what is carried; it refuses it. So the
text the inspector checks (decoded, format characters removed) has nothing removed
that the carried text still holds.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from agent_core_egress.destination import (
    HEADER_NAME,
    MAX_CREDENTIAL_BYTES,
    RESERVED_HEADERS,
    DataLabel,
    Destination,
    path_problem,
)
from agent_core_egress.errors import EgressRefusedError

MIN_KEY_BYTES = 32
_HASH_DOMAIN = b"agent-core/egress/request-hash/v1\n"
_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_FORBIDDEN_METHODS = frozenset({"CONNECT", "TRACE"})
_BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})
MAX_JSON_DEPTH = 64  # PROVISIONAL (G06d, Q10 3)
# Format characters outside category Cf (G06d, Q10 2): variation selectors, the
# Mongolian free variation selectors, the combining grapheme joiner, Hangul fillers.
_FORMAT_EXTRA = (
    frozenset(range(0xFE00, 0xFE10))
    | frozenset(range(0xE0100, 0xE01F0))
    | frozenset(range(0x180B, 0x1810))
    | frozenset({0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0})
)
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
_PERCENT = re.compile(r"%([0-9A-Fa-f]{2})")
_BACKSLASH_U = re.compile(r"\\u([0-9A-Fa-f]{4})")


def is_format_char(ch: str) -> bool:
    """A Unicode format character, or one of its kind that is not category Cf."""
    return unicodedata.category(ch) == "Cf" or ord(ch) in _FORMAT_EXTRA


def strip_format_chars(text: str) -> str:
    if text.isascii():
        return text
    return "".join(c for c in text if not is_format_char(c))


def has_format_chars(text: str) -> bool:
    return not text.isascii() and any(is_format_char(c) for c in text)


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


def decoded_forms(text: str) -> Iterator[str]:
    """G06e: the text and its forms decoded once of each kind, in the inspector's order
    (percent, ``\\uXXXX``, HTML, ``\\uXXXX``), each once."""
    seen: set[str] = set()
    for first in (text, _decode_percent(text)):
        for second in (first, _decode_backslash_u(first)):
            for third in (second, html.unescape(second)):
                for form in (third, _decode_backslash_u(third)):
                    if form not in seen:
                        seen.add(form)
                        yield form


def has_encoded_format_chars(text: str) -> bool:
    """G06e: a format character in the text or in one of its decoded forms."""
    if not any(c in text for c in "%\\&"):
        return has_format_chars(text)
    return any(has_format_chars(form) for form in decoded_forms(text))


def _hex4(text: str, at: int) -> bool:
    return len(text) >= at + 4 and all(c in _HEX_DIGITS for c in text[at : at + 4])


def strip_json_format_chars(text: str) -> str:
    """The JSON text with the format characters removed from its strings, written or
    as ``\\uXXXX`` (a surrogate pair is one character). Escapes are read in order,
    so a written backslash (``\\\\``) is never the start of one. Text outside the
    strings is left as it is."""
    if text.isascii() and "\\u" not in text:
        return text
    out: list[str] = []
    i, n, in_string = 0, len(text), False
    while i < n:
        ch = text[i]
        if not in_string:
            in_string = ch == '"'
            out.append(ch)
            i += 1
        elif ch == '"':
            in_string = False
            out.append(ch)
            i += 1
        elif ch == "\\" and text.startswith("u", i + 1) and _hex4(text, i + 2):
            code, end = int(text[i + 2 : i + 6], 16), i + 6
            if 0xD800 <= code < 0xDC00 and text.startswith("\\u", end) and _hex4(text, end + 2):
                low = int(text[end + 2 : end + 6], 16)
                if 0xDC00 <= low < 0xE000:
                    code, end = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00), end + 6
            if 0xD800 <= code < 0xE000 or not is_format_char(chr(code)):
                out.append(text[i:end])
            i = end
        elif ch == "\\":
            out.append(text[i : i + 2])  # any other escape, a written backslash included
            i += 2
        else:
            if not is_format_char(ch):
                out.append(ch)
            i += 1
    return "".join(out)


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


JSON_MEDIA_TYPE = "application/json"
_IDENTITY = "identity"

Hex64 = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{64}$")]


class CanonicalRequest(BaseModel):
    """C1 9.5. Header names are lower case; query and headers keep their order."""

    model_config = ConfigDict(
        strict=True,
        frozen=True,
        extra="forbid",
        hide_input_in_errors=True,
        ser_json_bytes="base64",
        val_json_bytes="base64",
    )

    protocol: Literal["HTTP/1.1"] = "HTTP/1.1"
    destination_id: str
    scheme: Literal["https"]
    host: str
    port: Annotated[int, Field(strict=True, ge=1, le=65535)]
    method: str
    path: str
    query: tuple[tuple[str, str], ...] = ()
    headers: tuple[tuple[str, str], ...] = ()
    content_type: str | None = None
    content_encoding: str | None = None
    body: bytes = b""

    def canonical_bytes(self) -> bytes:
        """The deterministic form the request hash covers. The body appears only
        as its length and SHA-256."""
        data = {
            "protocol": self.protocol,
            "destination_id": self.destination_id,
            "scheme": self.scheme,
            "host": self.host,
            "port": self.port,
            "method": self.method,
            "path": self.path,
            "query": [list(pair) for pair in self.query],
            "headers": [list(pair) for pair in self.headers],
            "body": {
                "content_type": self.content_type,
                "content_encoding": self.content_encoding,
                "length": len(self.body),
                "sha256": hashlib.sha256(self.body).hexdigest(),
            },
        }
        return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


@dataclass(frozen=True)
class Credential:
    """The credential bound to one destination. Its value is never shown."""

    destination_id: str
    value: str = field(repr=False)


class SealedRequest(BaseModel):
    """What the Broker hands to the Gateway: the request, its hash, the labels of
    its content and the action it belongs to. Immutable."""

    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)

    request: CanonicalRequest
    request_hash: Hex64
    labels: frozenset[DataLabel]
    action_hash: Hex64


def _check_key(key: bytes) -> None:
    if len(key) < MIN_KEY_BYTES:
        raise ValueError("KEY_TOO_SHORT")


def request_hash(req: CanonicalRequest, key: bytes) -> str:
    """HMAC-SHA256 of the canonical form (C1 9.5; the key comes from C2 6.2)."""
    _check_key(key)
    return hmac.new(key, _HASH_DOMAIN + req.canonical_bytes(), hashlib.sha256).hexdigest()


def seal(
    req: CanonicalRequest, *, labels: frozenset[DataLabel], action_hash: str, key: bytes
) -> SealedRequest:
    return SealedRequest(
        request=req, request_hash=request_hash(req, key), labels=labels, action_hash=action_hash
    )


def verify_seal(sealed: SealedRequest, key: bytes) -> None:
    """C1 9.2 (1): the Gateway computes the hash again and compares."""
    if not hmac.compare_digest(request_hash(sealed.request, key), sealed.request_hash):
        raise EgressRefusedError("HASH_MISMATCH")


# ---------------------------------------------------------------- the rules


def _header_value_problem(value: str) -> str | None:
    if "\r" in value or "\n" in value:
        return "HEADER_CRLF"
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in value):
        return "HEADER_CONTROL"
    if any(ord(c) > 0x7E for c in value):
        return "HEADER_NON_ASCII"
    if value != value.strip(" "):
        return "HEADER_WHITESPACE"
    return None


def _check_header_value(value: str) -> None:
    problem = _header_value_problem(value)
    if problem is not None:
        raise EgressRefusedError(problem)


def _check_method(dest: Destination, method: str) -> None:
    if not method.isascii() or not method.isalpha() or not method.isupper():
        raise EgressRefusedError("BAD_METHOD")
    if method in _FORBIDDEN_METHODS:
        raise EgressRefusedError("METHOD_FORBIDDEN")
    if method not in dest.allowed_methods:
        raise EgressRefusedError("METHOD_NOT_ALLOWED")


def _check_path(dest: Destination, path: str) -> None:
    problem = path_problem(path)
    if problem is not None:
        raise EgressRefusedError(problem)
    for entry in dest.allowed_paths:
        if entry.endswith("/*"):
            prefix = entry[:-1]
            if path.startswith(prefix) and len(path) > len(prefix):
                return
        elif path == entry:
            return
    raise EgressRefusedError("PATH_NOT_ALLOWED")


def _check_headers(dest: Destination, headers: tuple[tuple[str, str], ...]) -> None:
    seen: set[str] = set()
    for name, value in headers:
        if not HEADER_NAME.match(name):
            raise EgressRefusedError("BAD_HEADER_NAME")
        if name in seen:
            raise EgressRefusedError("DUPLICATE_HEADER")
        seen.add(name)
        if name in RESERVED_HEADERS:
            raise EgressRefusedError("RESERVED_HEADER")
        if dest.credential_header is not None and name == dest.credential_header:
            raise EgressRefusedError("CREDENTIAL_HEADER_PRESENT")
        if name not in dest.allowed_headers:
            raise EgressRefusedError("HEADER_NOT_ALLOWED")
        _check_header_value(value)
        if len(name) + 2 + len(value) > dest.max_header_bytes:
            raise EgressRefusedError("HEADER_TOO_LARGE")
    if len(headers) > dest.max_header_count:
        raise EgressRefusedError("TOO_MANY_HEADERS")


def _reject_constant(name: str) -> object:
    raise ValueError(name)


def _check_body(req: CanonicalRequest) -> object:
    """G06c: the body rules, after the body headers' values are checked. Returns the
    parsed JSON body (None without one). G06d: the depth is counted before parsing."""
    has_body_parts = req.body or req.content_type is not None or req.content_encoding is not None
    if req.method not in _BODY_METHODS:
        if has_body_parts:
            raise EgressRefusedError("BODY_NOT_ALLOWED")
        return None
    if req.content_encoding is not None and req.content_encoding != _IDENTITY:
        raise EgressRefusedError("CONTENT_ENCODING_NOT_ALLOWED")
    if req.content_type is not None and req.content_type != JSON_MEDIA_TYPE:
        raise EgressRefusedError("CONTENT_TYPE_NOT_ALLOWED")
    if req.body and req.content_type is None:
        raise EgressRefusedError("CONTENT_TYPE_REQUIRED")
    if req.content_type != JSON_MEDIA_TYPE:
        return None
    try:
        text = req.body.decode("utf-8")
    except ValueError as exc:  # UnicodeDecodeError
        raise EgressRefusedError("BODY_NOT_JSON") from exc
    if json_too_deep(text):
        raise EgressRefusedError("BODY_TOO_DEEP")
    try:
        return json.loads(text, parse_constant=_reject_constant, object_pairs_hook=JsonObject)
    except ValueError as exc:  # JSONDecodeError included
        raise EgressRefusedError("BODY_NOT_JSON") from exc


def _check_format_chars(req: CanonicalRequest, body: object) -> None:
    """G06d: no format character in what is carried (``canonicalize`` removes them).
    G06e: nor one written encoded (``has_encoded_format_chars``)."""
    texts = [req.path, *(t for pair in req.query for t in pair), *(v for _, v in req.headers)]
    texts += [v for v in (req.content_type, req.content_encoding) if v is not None]
    if any(has_encoded_format_chars(t) for t in texts) or any(
        has_encoded_format_chars(t) for t in json_strings(body)
    ):
        raise EgressRefusedError("FORMAT_CHAR_NOT_ALLOWED")


def _pct(text: str) -> str:
    return "".join(chr(b) if chr(b) in _UNRESERVED else f"%{b:02X}" for b in text.encode("utf-8"))


def _encode_query(query: tuple[tuple[str, str], ...]) -> str:
    try:
        return "&".join(f"{_pct(k)}={_pct(v)}" for k, v in query)
    except UnicodeEncodeError as exc:
        raise EgressRefusedError("BAD_QUERY") from exc


def check_destination(dest: Destination, req: CanonicalRequest) -> None:
    same = (req.destination_id, req.scheme, req.host, req.port) == (
        dest.destination_id,
        dest.scheme,
        dest.host,
        dest.port,
    )
    if not same:
        raise EgressRefusedError("DESTINATION_MISMATCH")


def check_request(dest: Destination, req: CanonicalRequest) -> None:
    """Every rule of C2 5.6 and C1 9.5 for this request at this destination."""
    check_destination(dest, req)
    _check_method(dest, req.method)
    _check_path(dest, req.path)
    _check_headers(dest, req.headers)
    for value in (req.content_type, req.content_encoding):
        if value is not None:
            _check_header_value(value)
    body = _check_body(req)
    _check_format_chars(req, body)
    if len(_encode_query(req.query)) > dest.max_query_bytes:
        raise EgressRefusedError("QUERY_TOO_LONG")
    if len(_wire(dest, req, None)) > dest.max_request_bytes:
        raise EgressRefusedError("REQUEST_TOO_LARGE")


def canonicalize(
    dest: Destination,
    *,
    method: str,
    path: str,
    query: tuple[tuple[str, str], ...] = (),
    headers: tuple[tuple[str, str], ...] = (),
    body: bytes = b"",
    content_type: str | None = None,
    content_encoding: str | None = None,
) -> CanonicalRequest:
    """The CanonicalRequest for ``dest``: header names in lower case, order kept.
    G06d: format characters are removed from the query and from the strings of a
    JSON body (the body's bytes are kept when there is nothing to remove)."""
    query = tuple((strip_format_chars(k), strip_format_chars(v)) for k, v in query)
    if content_type == JSON_MEDIA_TYPE and body:
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            text = None  # refused by the body rules below
        if text is not None:
            stripped = strip_json_format_chars(text)
            if stripped != text:
                body = stripped.encode("utf-8")
    req = CanonicalRequest(
        destination_id=dest.destination_id,
        scheme=dest.scheme,
        host=dest.host,
        port=dest.port,
        method=method,
        path=path,
        query=query,
        headers=tuple((name.lower(), value) for name, value in headers),
        content_type=content_type,
        content_encoding=content_encoding,
        body=body,
    )
    check_request(dest, req)
    return req


# ---------------------------------------------------------------- the build


def _wire(dest: Destination, req: CanonicalRequest, credential: Credential | None) -> bytes:
    target = req.path + ("?" + _encode_query(req.query) if req.query else "")
    host = req.host if req.port == 443 else f"{req.host}:{req.port}"
    lines = [f"{req.method} {target} HTTP/1.1", f"host: {host}"]
    if credential is not None:
        lines.append(f"{dest.credential_header}: {credential.value}")
    lines += [f"{name}: {value}" for name, value in req.headers]
    if req.content_type is not None:
        lines.append(f"content-type: {req.content_type}")
    if req.content_encoding is not None:
        lines.append(f"content-encoding: {req.content_encoding}")
    if req.body or req.method in _BODY_METHODS:
        lines.append(f"content-length: {len(req.body)}")
    head = "".join(line + "\r\n" for line in lines) + "\r\n"
    return head.encode("ascii") + req.body


def build_http11(dest: Destination, req: CanonicalRequest, credential: Credential | None) -> bytes:
    """C2 5.6: the bytes to send, built by the Gateway. The credential goes in only
    under the registered name and only for its own destination (C1 9.3, 9.5)."""
    check_request(dest, req)
    if credential is not None:
        if dest.credential_header is None:
            raise EgressRefusedError("NO_CREDENTIAL_HEADER")
        if credential.destination_id != dest.destination_id:
            raise EgressRefusedError("CREDENTIAL_MISMATCH")
        if not credential.value or _header_value_problem(credential.value) is not None:
            raise EgressRefusedError("BAD_CREDENTIAL_VALUE")
        if len(credential.value.encode("ascii")) > MAX_CREDENTIAL_BYTES:
            raise EgressRefusedError("BAD_CREDENTIAL_VALUE")
    wire = _wire(dest, req, credential)
    if len(wire) > dest.max_request_bytes:
        raise EgressRefusedError("REQUEST_TOO_LARGE")
    return wire
