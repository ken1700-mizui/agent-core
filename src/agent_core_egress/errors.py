"""Errors of the Egress Gateway logic. Messages carry reason codes only, never the
request's values (C2 14.2: no found value in an error message)."""

from __future__ import annotations


class EgressError(Exception):
    """Base of every Egress Gateway error."""


class EgressRefusedError(EgressError):
    """The request must not be sent. Nothing was sent."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason
