"""The transport port of the Egress Gateway (G06; E 30.3, 35). Only the interface:
no socket here (G01 designer decision 5). The real transport is an integration item.

- ``Transport.open`` is the first call that may start external communication
  (name resolution, connection, TLS: E 30.3 X0-X2). It fails with
  ``TransportFailedError``.
- ``Connection.write`` returns how many bytes the OS accepted (0 means none).
  ``TransportWouldBlockError`` means "try again later" (EAGAIN): nothing accepted.
  ``TransportFailedError`` means the write failed.
"""

from __future__ import annotations

from typing import Protocol


class TransportError(Exception):
    """Base of transport errors."""


class TransportWouldBlockError(TransportError):
    """The OS accepted nothing; the write may be tried again (after the gate check)."""


class TransportFailedError(TransportError):
    """The call failed."""


class Connection(Protocol):
    def write(self, data: bytes) -> int: ...

    def close(self) -> None: ...


class Transport(Protocol):
    def open(self, destination_id: str) -> Connection: ...
