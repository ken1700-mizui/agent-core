"""EgressCheck (C2 5.2): a sealed request may be sent only when every rule holds.

Order: the time is aware; the seal is verified; the destination is registered and
matches; a verified data policy is inside its period; the labels are allowed
(``credential`` never, ``unclassified`` as ``confidential`` and never to the
cloud, an unverified destination takes ``public`` only); no deleted content and
the current access epoch; an approval, if any, matches the action and the
request; the request rules of C2 5.6 hold again. Any failure refuses (fail-closed).
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import datetime

from agent_core_egress.destination import (
    DataLabel,
    Deployment,
    Destination,
    DestinationRegistry,
    PolicyStatus,
)
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.request import (
    SealedRequest,
    check_destination,
    check_request,
    verify_seal,
)


@dataclass(frozen=True)
class Approval:
    """The approved action and request (C2 5.2 (4))."""

    action_hash: str
    request_hash: str


def _effective(labels: frozenset[DataLabel]) -> frozenset[DataLabel]:
    return frozenset(
        DataLabel.CONFIDENTIAL if label is DataLabel.UNCLASSIFIED else label for label in labels
    )


def egress_check(
    registry: DestinationRegistry,
    sealed: SealedRequest,
    *,
    key: bytes,
    now: datetime,
    content_refs: frozenset[str],
    denylist: frozenset[str],
    access_epoch: int,
    current_access_epoch: int,
    approval: Approval | None,
) -> Destination:
    if now.tzinfo is None or now.utcoffset() is None:
        raise EgressRefusedError("NAIVE_TIME")
    verify_seal(sealed, key)
    req = sealed.request
    dest = registry.get(req.destination_id)
    check_destination(dest, req)
    policy = dest.data_policy
    if policy.status is PolicyStatus.VERIFIED and not policy.valid_at(now):
        raise EgressRefusedError("DATA_POLICY_EXPIRED")
    labels = sealed.labels
    if not labels:
        raise EgressRefusedError("UNLABELLED")
    if DataLabel.CREDENTIAL in labels:
        raise EgressRefusedError("CREDENTIAL_CONTENT")
    if DataLabel.UNCLASSIFIED in labels and dest.deployment is Deployment.CLOUD:
        raise EgressRefusedError("UNCLASSIFIED_TO_CLOUD")
    effective = _effective(labels)
    if policy.status is not PolicyStatus.VERIFIED and effective != {DataLabel.PUBLIC}:
        raise EgressRefusedError("UNVERIFIED_DESTINATION")
    if not effective <= dest.allowed_labels:
        raise EgressRefusedError("LABEL_NOT_ALLOWED")
    if content_refs & denylist:
        raise EgressRefusedError("DELETED_CONTENT")
    if access_epoch != current_access_epoch:
        raise EgressRefusedError("STALE_ACCESS_EPOCH")
    if approval is not None:
        same_action = hmac.compare_digest(approval.action_hash, sealed.action_hash)
        same_request = hmac.compare_digest(approval.request_hash, sealed.request_hash)
        if not (same_action and same_request):
            raise EgressRefusedError("APPROVAL_MISMATCH")
    check_request(dest, req)
    return dest
