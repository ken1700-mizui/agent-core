"""The transport port of the Egress Gateway (G06; E 30.3, 35). Only the interface:
no socket here (G01 designer decision 5). The real transport is an integration item.

- ``Transport.open`` is the first call that may start external communication
  (name resolution, connection, TLS: E 30.3 X0-X2). It fails with
  ``TransportFailedError``.
- ``Connection.write`` returns how many bytes the OS accepted (0 means none).
  ``TransportWouldBlockError`` means "try again later" (EAGAIN): nothing accepted.
  ``TransportFailedError`` means the write failed. Its ``nothing_sent`` is True only
  when the adapter knows that no byte of this call left (G06c); otherwise bytes may
  have gone and the gate treats the outcome as unknown.

Any other exception from the adapter is outside this contract: the gate ends the
attempt as OUTCOME_UNKNOWN and keeps the exception (G06c).
"""

from __future__ import annotations

from typing import Protocol


class TransportError(Exception):
    """Base of transport errors."""


class TransportWouldBlockError(TransportError):
    """The OS accepted nothing; the write may be tried again (after the gate check)."""


class TransportFailedError(TransportError):
    """The call failed. ``nothing_sent`` says the adapter knows no byte of it left."""

    def __init__(self, reason: str = "", *, nothing_sent: bool = False) -> None:
        super().__init__(reason)
        self.nothing_sent = nothing_sent


class Connection(Protocol):
    def write(self, data: bytes) -> int: ...

    def close(self) -> None: ...


class Transport(Protocol):
    def open(self, destination_id: str) -> Connection: ...
