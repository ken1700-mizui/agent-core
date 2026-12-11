"""G12: what a send gate's test needs since the gate takes a sealed request and a
Receipt that names it (docs/reviews/G12_GAP_FIXES.md): a destination registry, the
seal key, sealed requests and the bytes the gate builds from them. Fakes only."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from agent_core_egress.destination import (
    DataLabel,
    DataPolicy,
    Deployment,
    Destination,
    DestinationRegistry,
    PolicyStatus,
    Purpose,
)
from agent_core_egress.request import (
    Credential,
    SealedRequest,
    build_http11,
    canonicalize,
    seal,
)

KEY = b"k" * 32
DEST = "fake-model"
OTHER_DEST = "fake-other"
PATH = "/v1/messages"
ACTION = "a" * 64
_T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def destination(destination_id: str = DEST, host: str = "fake.local.test") -> Destination:
    return Destination(
        destination_id=destination_id,
        purpose=Purpose.MODEL,
        deployment=Deployment.LOCAL,
        scheme="https",
        host=host,
        port=8443,
        allowed_methods=frozenset({"POST"}),
        allowed_paths=(PATH, "/v1/files/*"),
        allowed_headers=frozenset({"accept"}),
        allowed_labels=frozenset({DataLabel.PUBLIC, DataLabel.INTERNAL}),
        credential_header="x-api-key",
        data_policy=DataPolicy(
            status=PolicyStatus.VERIFIED,
            verified_at=_T0 - timedelta(days=10),
            expires_at=_T0 + timedelta(days=80),
            evidence_ref="doc://policy-review-1",
            reviewer="owner",
        ),
        max_request_bytes=4096,
        max_header_count=8,
        max_header_bytes=256,
        max_query_bytes=128,
    )


def registry() -> DestinationRegistry:
    reg = DestinationRegistry()
    reg.register(destination())
    reg.register(destination(OTHER_DEST, "other.local.test"))
    return reg


def sealed(
    text: str = "hello", *, destination_id: str = DEST, path: str = PATH, key: bytes = KEY
) -> SealedRequest:
    """A sealed JSON request to ``destination_id`` whose body holds ``text``."""
    dest = destination(
        destination_id, "fake.local.test" if destination_id == DEST else "other.local.test"
    )
    req = canonicalize(
        dest,
        method="POST",
        path=path,
        body=json.dumps({"t": text}).encode(),
        content_type="application/json",
    )
    return seal(req, labels=frozenset({DataLabel.INTERNAL}), action_hash=ACTION, key=key)


def wire(request: SealedRequest, credential: Credential | None = None) -> bytes:
    """The bytes the gate sends for ``request``."""
    dest = registry().get(request.request.destination_id)
    return build_http11(dest, request.request, credential)


SEALED = sealed()
WIRE = wire(SEALED)
