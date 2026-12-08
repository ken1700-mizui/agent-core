"""Destinations and their data policy (C1 9.1, C2 5.1).

Only the owner can mark a data policy as verified, with a reference to the
evidence and an expiry. A destination whose policy is unverified takes only
``public`` content (C2 5.1; the rule itself is applied by EgressCheck).

G06c: the path grammar is strict and always on (``path_problem``); the allowed
paths follow it and no destination may allow ambiguous paths. The credential header
is one of an allow list and never a header of the HTTP frame.
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from agent_core_egress.errors import EgressRefusedError

Ident = Annotated[
    str, StringConstraints(strict=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
]
# A lower-case ASCII host name: LDH labels, no trailing dot, no port. An
# internationalised name is registered in its xn-- form.
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_HOST = re.compile(rf"^(?=.{{1,253}}$){_LABEL}(?:\.{_LABEL})*$")
# A header name in its canonical (lower-case) form: an RFC 9110 token.
HEADER_NAME = re.compile(r"^[!#$%&'*+\-.^_`|~0-9a-z]+$")
_METHOD = re.compile(r"^[A-Z]+$")
OWNER = "owner"
# Header names the caller may not set and the credential may not use (C2 5.6, C1 9.5).
RESERVED_HEADERS = frozenset(
    {
        "host",
        "content-length",
        "transfer-encoding",
        "content-type",
        "content-encoding",
        "connection",
        "keep-alive",
        "proxy-connection",
        "te",
        "trailer",
        "upgrade",
        "proxy-authorization",
        "proxy-authenticate",
        "cookie",
        "expect",
    }
)
# The header names a credential may be sent under (G06c).
CREDENTIAL_HEADER_NAMES = frozenset({"authorization", "x-api-key", "api-key", "x-goog-api-key"})
MAX_CREDENTIAL_BYTES = 512
# A path segment's characters: the RFC 3986 unreserved set, nothing else (G06c).
_PATH_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_HEX_UPPER = frozenset("0123456789ABCDEF")
_HEX_ANY = frozenset("0123456789ABCDEFabcdef")


def _percent_problem(path: str) -> str:
    """Every percent escape is refused; the reason says how (G06c)."""
    i = 0
    while i < len(path):
        if path[i] == "%":
            pair = path[i + 1 : i + 3]
            if len(pair) != 2 or not all(c in _HEX_ANY for c in pair):
                return "BAD_PERCENT"
            if not all(c in _HEX_UPPER for c in pair):
                return "AMBIGUOUS_ENCODING"
            i += 3
        else:
            i += 1
    return "AMBIGUOUS_PATH"


def path_problem(path: str) -> str | None:
    """The strict path grammar (G06c), or the reason the path breaks it: "/" then
    non-empty segments of unreserved characters, none made of dots only, no escape."""
    if not path.startswith("/") or any(not ("!" <= c <= "~") or c in "?#\\" for c in path):
        return "BAD_PATH"
    if "%" in path:
        return _percent_problem(path)
    segments = path[1:].split("/")
    if any(not seg or seg.strip(".") == "" for seg in segments):
        return "AMBIGUOUS_PATH"
    if any(c not in _PATH_CHARS for seg in segments for c in seg):
        return "PATH_CHAR_NOT_ALLOWED"
    return None


def _allowed_path_ok(entry: str) -> bool:
    return path_problem(entry[:-2] if entry.endswith("/*") else entry) is None


class _Frozen(BaseModel):
    model_config = ConfigDict(
        strict=True,
        frozen=True,
        extra="forbid",
        allow_inf_nan=False,
        validate_default=True,
        revalidate_instances="always",
        hide_input_in_errors=True,
    )


class DataLabel(StrEnum):
    """C2 3.1 and 3.2. ``unclassified`` is handled as ``confidential``."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    PERSONAL = "personal"
    CREDENTIAL = "credential"
    UNCLASSIFIED = "unclassified"


class PolicyStatus(StrEnum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"


class Purpose(StrEnum):
    MODEL = "model"
    TOKEN_COUNT = "token_count"  # noqa: S105 - a purpose name, not a secret
    MCP = "mcp"
    WEB = "web"
    API = "api"


class Deployment(StrEnum):
    LOCAL = "local"
    CLOUD = "cloud"


def _aware(t: datetime) -> bool:
    return t.tzinfo is not None and t.utcoffset() is not None


class DataPolicy(_Frozen):
    """C2 5.1. A verified policy names the owner as reviewer, the evidence and its
    period; an unverified one carries none of them."""

    status: PolicyStatus
    verified_at: datetime | None = None
    expires_at: datetime | None = None
    evidence_ref: Annotated[str, StringConstraints(strict=True, min_length=1)] | None = None
    reviewer: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        parts = (self.verified_at, self.expires_at, self.evidence_ref, self.reviewer)
        if self.status is PolicyStatus.UNVERIFIED:
            if any(p is not None for p in parts):
                raise ValueError("UNVERIFIED_POLICY_WITH_VERIFICATION")
            return self
        if self.verified_at is None or self.expires_at is None or self.evidence_ref is None:
            raise ValueError("VERIFICATION_INCOMPLETE")
        if self.reviewer != OWNER:
            raise ValueError("ONLY_THE_OWNER_VERIFIES")
        if not (_aware(self.verified_at) and _aware(self.expires_at)):
            raise ValueError("NAIVE_TIME")
        if not self.verified_at < self.expires_at:
            raise ValueError("EMPTY_PERIOD")
        return self

    def valid_at(self, now: datetime) -> bool:
        if not _aware(now):
            raise ValueError("NAIVE_TIME")
        if self.verified_at is None or self.expires_at is None:
            return False
        return self.verified_at <= now < self.expires_at


Positive = Annotated[int, Field(strict=True, ge=1)]


class Destination(_Frozen):
    """A registered destination (C1 9.1 with C2 5.1)."""

    destination_id: Ident
    purpose: Purpose
    deployment: Deployment
    scheme: Literal["https"]
    host: str
    port: Annotated[int, Field(strict=True, ge=1, le=65535)]
    allowed_methods: frozenset[str]
    allowed_paths: tuple[str, ...]
    allowed_headers: frozenset[str]
    allowed_labels: frozenset[DataLabel]
    credential_header: str | None
    data_policy: DataPolicy
    allow_ambiguous_path: bool = False  # G06c: True is refused at registration
    max_request_bytes: Positive
    max_header_count: Positive
    max_header_bytes: Positive
    max_query_bytes: Positive

    @model_validator(mode="after")
    def _canonical(self) -> Self:
        if not _HOST.match(self.host):
            raise ValueError("BAD_HOST")
        if not all(_METHOD.match(m) for m in self.allowed_methods):
            raise ValueError("BAD_METHOD")
        if self.allow_ambiguous_path:
            raise ValueError("AMBIGUOUS_PATH_NOT_ALLOWED")
        if not all(_allowed_path_ok(p) for p in self.allowed_paths):
            raise ValueError("BAD_PATH")
        if not all(HEADER_NAME.match(h) for h in self.allowed_headers):
            raise ValueError("BAD_HEADER_NAME")
        if self.allowed_labels & {DataLabel.CREDENTIAL, DataLabel.UNCLASSIFIED}:
            raise ValueError("LABEL_NOT_REGISTRABLE")
        if self.credential_header is not None:
            if not HEADER_NAME.match(self.credential_header):
                raise ValueError("BAD_HEADER_NAME")
            if self.credential_header in RESERVED_HEADERS:
                raise ValueError("CREDENTIAL_HEADER_RESERVED")
            if self.credential_header not in CREDENTIAL_HEADER_NAMES:
                raise ValueError("CREDENTIAL_HEADER_NOT_ALLOWED")
            if self.credential_header in self.allowed_headers:
                raise ValueError("CREDENTIAL_HEADER_ALLOWED")
        return self


class DestinationRegistry:
    """The owner's destination registry (in memory; its store is an integration item)."""

    def __init__(self) -> None:
        self._by_id: dict[str, Destination] = {}

    def register(self, destination: Destination) -> None:
        if destination.destination_id in self._by_id:
            raise EgressRefusedError("DESTINATION_EXISTS")
        self._by_id[destination.destination_id] = destination

    def get(self, destination_id: str) -> Destination:
        found = self._by_id.get(destination_id)
        if found is None:
            raise EgressRefusedError("UNKNOWN_DESTINATION")
        return found
