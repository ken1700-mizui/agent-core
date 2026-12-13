"""The harness's refusal."""

from __future__ import annotations


class HarnessRefusedError(Exception):
    """A part of the harness refused; ``reason`` names why."""

    def __init__(self, reason: str) -> None:
        if not reason:
            raise ValueError("reason")
        super().__init__(reason)
        self.reason = reason
