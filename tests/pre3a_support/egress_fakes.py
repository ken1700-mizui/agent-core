"""In-process fakes of the Egress Gateway's transport and clock (G06).

They have the same interface as the real ones will have
(``agent_core_egress.transport``): ``open`` starts name resolution, connection
and TLS; ``write`` returns how many bytes the OS accepted. No socket is used
(G01 designer decision 5). Every call is recorded in ``events`` with the
context the test sets (``context``), so a test can count what was sent and when.

Each opened connection takes the next script from ``write_scripts`` (or accepts
everything). A script item is an ``int`` (accept at most that many bytes, 0
allowed), ``"block"`` (raise ``TransportWouldBlockError``), ``"fail"`` (raise
``TransportFailedError`` saying nothing was sent) or ``"fail_after_send"`` (take one
byte, then raise ``TransportFailedError`` without saying nothing was sent: an adapter
whose send went out before the error surfaced, G06c); when the script runs out,
writes accept everything.
``open_faults`` holds the faults of the next opens (``"fail"``). Hooks
(``on_open``, ``on_close``) run inside the call, so a test can interleave another
thread at an exact point without waiting for time.

``FakePepInstances`` is the PEP instance registry (G06c): an id is claimed once.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from typing import Literal

from agent_core_egress.transport import TransportFailedError, TransportWouldBlockError

WriteAction = int | Literal["block", "fail", "fail_after_send"]


class FakeClock:
    """A monotonic clock that moves only when the test says so."""

    def __init__(self, start: float = 1000.0) -> None:
        self.t = start

    def now(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class FakeConnection:
    def __init__(self, transport: FakeTransport, destination_id: str, script: list[WriteAction]):
        self._transport = transport
        self.destination_id = destination_id
        self._script = deque(script)
        self.received = bytearray()
        self.closed = False
        self.context = transport.context

    def write(self, data: bytes) -> int:
        self._transport.events.append(("write", self.context, len(data)))
        if self.closed:
            self._transport.writes_after_close += 1
            raise TransportFailedError("CLOSED")
        action: WriteAction = self._script.popleft() if self._script else len(data)
        if action == "block":
            raise TransportWouldBlockError()
        if action == "fail":
            raise TransportFailedError("FAKE_FAILURE", nothing_sent=True)
        if action == "fail_after_send":
            self.received += data[:1]
            raise TransportFailedError("FAKE_FAILURE_AFTER_SEND")
        accepted = min(action, len(data))
        self.received += data[:accepted]
        return accepted

    def close(self) -> None:
        self._transport.events.append(("close", self.context, 0))
        if self._transport.on_close is not None:
            self._transport.on_close(self)
        self.closed = True


class FakeTransport:
    def __init__(self) -> None:
        self.events: list[tuple[str, object, int]] = []
        self.connections: list[FakeConnection] = []
        self.write_scripts: deque[list[WriteAction]] = deque()
        self.open_faults: deque[Literal["fail"] | None] = deque()
        self.on_open: Callable[[str], None] | None = None
        self.on_close: Callable[[FakeConnection], None] | None = None
        self.context: object = None
        self.writes_after_close = 0

    def open(self, destination_id: str) -> FakeConnection:
        self.events.append(("open", self.context, 0))
        if self.on_open is not None:
            self.on_open(destination_id)
        fault = self.open_faults.popleft() if self.open_faults else None
        if fault == "fail":
            raise TransportFailedError("FAKE_OPEN_FAILURE")
        script = self.write_scripts.popleft() if self.write_scripts else []
        conn = FakeConnection(self, destination_id, script)
        self.connections.append(conn)
        return conn


class FakePepInstances:
    """The PEP instance registry: ``claim`` is True only the first time for an id."""

    def __init__(self, used: tuple[str, ...] = ()) -> None:
        self.used: set[str] = set(used)
        self.calls: list[str] = []

    def claim(self, pep_instance_id: str) -> bool:
        self.calls.append(pep_instance_id)
        if pep_instance_id in self.used:
            return False
        self.used.add(pep_instance_id)
        return True
