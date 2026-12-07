"""D120 (P118 #3, #9 M25): the Docker client's whole-call deadline also bounds
the connect and every ``sendall``.

P118's mutants that survived the D118 tests:

- M27: the deadline was not set before ``connect``. A daemon socket whose
  listen backlog is full makes a blocking connect wait with no bound
  (P118: still waiting after 6 s with ``timeout_s=1.0``).
- M25: the deadline was not set again before ``sendall``; the timeout left
  from an earlier step was used, so a send could pass the deadline.

A synthetic Unix socket only (bind and connect are allowed to that one path
in ``tmp_path`` and refused elsewhere, as ``tests/conftest.py`` does); no
Docker daemon.
"""

from __future__ import annotations

import _socket
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_core_broker import docker_api
from agent_core_broker.docker_api import DockerAPI, DockerError


@pytest.fixture
def full_backlog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A Unix socket that listens (backlog 0) and never accepts, its backlog
    already filled: a further blocking connect waits."""
    path = tmp_path / "docker.sock"

    def only_this_path(method: str) -> Any:
        def call(self: socket.socket, address: Any) -> Any:
            if self.family != socket.AF_UNIX or address != str(path):
                raise RuntimeError("network access is blocked in Agent Core tests")
            return getattr(_socket.socket, method)(self, address)

        return call

    monkeypatch.setattr(socket.socket, "bind", only_this_path("bind"))
    monkeypatch.setattr(socket.socket, "connect", only_this_path("connect"))
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen(0)
    fillers: list[socket.socket] = []
    for _ in range(8):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.setblocking(False)
        try:
            s.connect(str(path))
        except BlockingIOError:
            s.close()
            break
        fillers.append(s)
    try:
        yield path
    finally:
        for s in fillers:
            s.close()
        server.close()


def _within(call: object, seconds: float) -> tuple[float, BaseException | None]:
    """Run ``call`` in a thread; its time and error (fails if still running
    after ``seconds``)."""
    out: dict[str, object] = {}

    def go() -> None:
        began = time.monotonic()
        try:
            call()  # type: ignore[operator]
        except BaseException as exc:  # noqa: BLE001 -- the error is the result here
            out["exc"] = exc
        out["took"] = time.monotonic() - began

    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    thread.join(seconds)
    assert not thread.is_alive(), f"still waiting after {seconds} s (the connect is not bounded)"
    exc = out.get("exc")
    assert exc is None or isinstance(exc, BaseException)
    return float(out["took"]), exc  # type: ignore[arg-type]


def test_p118_3_a_connect_to_a_full_backlog_ends_within_the_call_timeout(
    full_backlog: Path,
) -> None:
    api = DockerAPI(full_backlog, timeout_s=1.0)
    took, exc = _within(api.version, 4.0)
    assert isinstance(exc, DockerError), exc
    assert took < 1.5, took


def test_p118_3_a_connect_within_a_time_limit_ends_within_it(full_backlog: Path) -> None:
    api = DockerAPI(full_backlog, timeout_s=10.0)

    def limited() -> None:
        with api.time_limit(0.5):
            api.version()

    took, exc = _within(limited, 4.0)
    assert isinstance(exc, DockerError), exc
    assert took < 1.0, took


def test_p118_3_the_connect_itself_is_armed(full_backlog: Path) -> None:
    """The connect of one call: no wait past its deadline."""
    took, exc = _within(lambda: docker_api._connect_unix(full_backlog, time.monotonic() + 0.3), 4.0)
    assert isinstance(exc, OSError), exc  # a timeout (or the backlog's refusal)
    assert took < 0.8, took


def test_p118_9_m25_a_sendall_after_the_deadline_is_refused() -> None:
    """The deadline is measured again before every ``sendall``: once it has
    passed, nothing is sent, even with room in the buffer (before: the
    timeout set by an earlier step was still used and the send went
    through)."""
    a, b = socket.socketpair()
    sock = docker_api._DeadlineSocket(socket.AF_UNIX, socket.SOCK_STREAM, 0, a.detach())
    try:
        sock.deadline = time.monotonic() + 5
        sock._arm()  # an earlier step armed it (5 s were left then)
        sock.deadline = time.monotonic() - 1
        with pytest.raises(TimeoutError, match="spent"):
            sock.sendall(b"GET /version HTTP/1.1\r\n\r\n")
        b.setblocking(False)
        with pytest.raises(BlockingIOError):
            b.recv(1)  # nothing arrived
    finally:
        sock.close()
        b.close()


def test_p118_9_m25_a_sendall_is_limited_to_what_is_left() -> None:
    """The timeout of a ``sendall`` is what is left of the deadline, not
    the timeout an earlier step set."""
    a, b = socket.socketpair()
    sock = docker_api._DeadlineSocket(socket.AF_UNIX, socket.SOCK_STREAM, 0, a.detach())
    try:
        sock.deadline = time.monotonic() + 5
        sock._arm()
        sock.deadline = time.monotonic() + 0.3
        began = time.monotonic()
        with pytest.raises(TimeoutError):
            sock.sendall(b"x" * (64 << 20))  # more than the pair holds: nobody reads
        assert time.monotonic() - began < 1.0
    finally:
        sock.close()
        b.close()
