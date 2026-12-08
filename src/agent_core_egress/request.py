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
"""

from __future__ import annotations

import hashlib
import hmac
import json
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


def _check_body(req: CanonicalRequest) -> None:
    """G06c: the body rules, after the body headers' values are checked."""
    has_body_parts = req.body or req.content_type is not None or req.content_encoding is not None
    if req.method not in _BODY_METHODS:
        if has_body_parts:
            raise EgressRefusedError("BODY_NOT_ALLOWED")
        return
    if req.content_encoding is not None and req.content_encoding != _IDENTITY:
        raise EgressRefusedError("CONTENT_ENCODING_NOT_ALLOWED")
    if req.content_type is not None and req.content_type != JSON_MEDIA_TYPE:
        raise EgressRefusedError("CONTENT_TYPE_NOT_ALLOWED")
    if req.body and req.content_type is None:
        raise EgressRefusedError("CONTENT_TYPE_REQUIRED")
    if req.content_type == JSON_MEDIA_TYPE:
        try:
            json.loads(req.body.decode("utf-8"), parse_constant=_reject_constant)
        except ValueError as exc:  # UnicodeDecodeError and JSONDecodeError included
            raise EgressRefusedError("BODY_NOT_JSON") from exc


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
    _check_body(req)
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
    """The CanonicalRequest for ``dest``: header names in lower case, order kept."""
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
