"""The emergency stop: once tripped, nothing more goes out.

``trip`` keeps the first reason. With a ledger, the trip also stops the ledger's spending
(G18): the send entrance then refuses at its door and, for a call already waiting at the
PEP's check, at the permit step (G22), and no model call is held any more. The stop is not
lifted in the process: a new start after the owner's review is the way back (as G18).
"""

from __future__ import annotations

import threading
from typing import Protocol

from agent_core_harness.errors import HarnessRefusedError

STOP_REASON = "SNS_EMERGENCY_STOP"


class SpendingStopper(Protocol):
    def stop_spending(self, reason: str) -> None: ...


class EmergencyStop:
    def __init__(self, *, ledger: SpendingStopper | None = None) -> None:
        self._ledger = ledger
        self._reason: str | None = None
        self._lock = threading.Lock()

    @property
    def stopped(self) -> str | None:
        """Why the harness stopped, or None."""
        return self._reason

    def trip(self, reason: str) -> None:
        if not reason:
            raise ValueError("reason")
        with self._lock:
            if self._reason is None:
                self._reason = reason
        if self._ledger is not None:
            self._ledger.stop_spending(STOP_REASON)

    def check(self) -> None:
        """Raise ``HarnessRefusedError("EMERGENCY_STOP")`` once tripped."""
        if self._reason is not None:
            raise HarnessRefusedError("EMERGENCY_STOP")
