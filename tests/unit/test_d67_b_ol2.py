"""D67-B (D66-10 E, OL-2): the Docker API response limit of 4 MiB, tested
directly on ``DockerAPI.raw``'s own read path. The test guard refuses
``bind`` and ``connect``, so the daemon's end is a ``socketpair`` handed
to the client's connection (no Docker, no network, no socket file)."""

from __future__ import annotations

import socket
import threading
from pathlib import Path

import pytest

from agent_core_broker import docker_api
from agent_core_broker.docker_api import MAX_RESPONSE_BYTES, DockerAPI, DockerError


@pytest.mark.parametrize(
    ("size", "accepted"), [(MAX_RESPONSE_BYTES, True), (MAX_RESPONSE_BYTES + 1, False)]
)
def test_ol2_the_docker_api_response_is_bounded_at_4_mib(
    monkeypatch: pytest.MonkeyPatch, size: int, accepted: bool
) -> None:
    assert MAX_RESPONSE_BYTES == 4 * 1024 * 1024
    client, daemon = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)

    def connect(self: docker_api._UnixConnection) -> None:
        self.sock = client

    def answer() -> None:
        try:
            daemon.recv(65536)
            head = f"HTTP/1.1 200 OK\r\nContent-Length: {size}\r\n\r\n".encode()
            daemon.sendall(head + b"x" * size)
        except OSError:
            pass  # the client may close early once the bound is passed
        finally:
            daemon.close()

    monkeypatch.setattr(docker_api._UnixConnection, "connect", connect)
    thread = threading.Thread(target=answer, daemon=True)
    thread.start()
    api = DockerAPI(Path("/nonexistent/docker.sock"), timeout_s=10.0)
    if accepted:
        status, data = api.raw("GET", "/info")
        assert status == 200
        assert len(data) == size
    else:
        with pytest.raises(DockerError, match="too large"):
            api.raw("GET", "/info")
    thread.join(10.0)
