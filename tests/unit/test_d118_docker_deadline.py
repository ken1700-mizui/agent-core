"""D118 (P115-N2): ``DockerAPI.time_limit`` (and Docker's own timeout) bound
the whole call, not each socket operation.

Before D118 the limit only set the socket timeout, which applies to each
blocking operation: a daemon that answers one byte at a time (each byte
sooner than the timeout) held a call under ``time_limit(1.0)`` for 28 s
(P115, ``d113_dribble.py``). Since D118 every call has one deadline (its
timeout, cut to what is left of an active ``time_limit``): before every
send and receive what is left is measured again, the socket timeout is set
to it, and the call ends (``DockerError``) once nothing is left.

The daemon here is a thread of this process on the other end of a socket
pair; Docker is never contacted.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_core_broker import docker_api
from agent_core_broker.docker_api import DockerAPI, DockerError

STEP_S = 0.1  # one byte every STEP_S: each byte well within any timeout below


def _serve(conn: socket.socket, mode: str, stop: threading.Event) -> None:
    try:
        conn.recv(65536)
        body = b"{}" if mode != "dribble_body" else b"x" * 200
        head = (
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Content-Length: %d\r\n\r\n" % len(body)
        )
        if mode == "ok":
            conn.sendall(head + body)
            return
        if mode == "dribble_body":
            conn.sendall(head)  # the headers at once, then the body a byte at a time
            data = body
        elif mode == "dribble_then_silent":
            data = head[:6]  # a few bytes, then nothing more until the client gives up
        else:  # dribble_head
            data = head + body
        for byte in data:
            if stop.wait(STEP_S):
                return
            conn.sendall(bytes([byte]))
        stop.wait(30)  # silent (the client ends the call)
    except OSError:
        pass  # the client gave up: the end this test expects
    finally:
        conn.close()


@pytest.fixture
def daemon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Path, list[str]]]:
    """Every connection of the client is one end of a socket pair; a thread
    plays the daemon on the other end (bind and connect stay blocked)."""
    path = tmp_path / "docker.sock"
    stop = threading.Event()
    mode = ["ok"]
    workers: list[threading.Thread] = []

    def connect(where: Path, deadline: float) -> socket.socket:
        assert where == path
        client, server = socket.socketpair()
        worker = threading.Thread(target=_serve, args=(server, mode[0], stop), daemon=True)
        worker.start()
        workers.append(worker)
        sock = docker_api._DeadlineSocket(socket.AF_UNIX, socket.SOCK_STREAM, 0, client.detach())
        sock.deadline = deadline
        return sock

    monkeypatch.setattr(docker_api, "_connect_unix", connect)
    try:
        yield path, mode
    finally:
        stop.set()
        for worker in workers:
            worker.join(5)


def _timed(call: object) -> tuple[float, BaseException | None]:
    began = time.monotonic()
    try:
        call()  # type: ignore[operator]
    except BaseException as exc:  # noqa: BLE001 -- returned to the test
        return time.monotonic() - began, exc
    return time.monotonic() - began, None


def test_a_prompt_daemon_is_answered(daemon: tuple[Path, list[str]]) -> None:
    path, _mode = daemon
    api = DockerAPI(path, timeout_s=2.0)
    with api.time_limit(1.0):
        assert api.raw("GET", "/containers/x/json") == (200, b"{}")


@pytest.mark.parametrize("mode", ["dribble_head", "dribble_body"])
@pytest.mark.parametrize("limit", [0.5, 1.0])
def test_a_slow_daemon_cannot_hold_a_call_past_its_time_limit(
    daemon: tuple[Path, list[str]], mode: str, limit: float
) -> None:
    """P115-N2: a byte every 0.1 s never lets a socket operation time out;
    the call still ends at the time limit (before D118: 8 s and more)."""
    path, current = daemon
    current[0] = mode
    api = DockerAPI(path, timeout_s=10.0)
    with api.time_limit(limit):
        wall, exc = _timed(lambda: api.raw("GET", "/containers/x/json"))
    assert isinstance(exc, DockerError)
    assert wall < limit + 0.5


def test_docker_s_own_timeout_bounds_the_whole_call(daemon: tuple[Path, list[str]]) -> None:
    """Without a time limit the call's own timeout is its deadline."""
    path, current = daemon
    current[0] = "dribble_body"
    api = DockerAPI(path, timeout_s=0.7)
    wall, exc = _timed(lambda: api.raw("GET", "/containers/x/json"))
    assert isinstance(exc, DockerError)
    assert wall < 0.7 + 0.5


def test_what_is_left_is_measured_before_every_receive(
    daemon: tuple[Path, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The socket timeout of each receive is what is left of the call, never
    the whole timeout again (a fake clock moves 0.3 s per measurement)."""
    path, current = daemon
    current[0] = "dribble_body"
    real = time.monotonic
    base = real()
    ticks = [0.0]

    class _Clock:
        @staticmethod
        def monotonic() -> float:
            ticks[0] += 0.3
            return base + ticks[0]

    monkeypatch.setattr(docker_api, "time", _Clock)
    api = DockerAPI(path, timeout_s=10.0)
    with api.time_limit(2.0):
        wall, exc = _timed(lambda: api.raw("GET", "/containers/x/json"))
    assert isinstance(exc, DockerError)
    assert wall < 2.0  # 200 bytes at 0.1 s: 20 s if the timeout were set once


def test_a_receive_after_a_pause_waits_only_for_what_is_left(
    daemon: tuple[Path, list[str]],
) -> None:
    """A daemon that sends a few bytes (0.6 s) and then nothing: the receive
    that then blocks waits only for what is left of the limit (1.0 s), not a
    whole timeout counted from its own start."""
    path, current = daemon
    current[0] = "dribble_then_silent"
    api = DockerAPI(path, timeout_s=10.0)
    with api.time_limit(1.0):
        wall, exc = _timed(lambda: api.raw("GET", "/containers/x/json"))
    assert isinstance(exc, DockerError)
    assert wall < 1.0 + 0.3, wall


@pytest.mark.parametrize("op", ["recv", "recv_into", "send"])
def test_a_spent_deadline_refuses_even_what_is_ready(op: str) -> None:
    """Once the call's deadline has passed, no receive or send runs, even when
    its bytes are already there (not a 1 ms try that would still succeed)."""
    a, b = socket.socketpair()
    sock = docker_api._DeadlineSocket(socket.AF_UNIX, socket.SOCK_STREAM, 0, a.detach())
    calls: dict[str, Any] = {
        "recv": lambda: sock.recv(64),
        "recv_into": lambda: sock.recv_into(bytearray(64)),
        "send": lambda: sock.send(b"x"),
    }
    try:
        b.sendall(b"HTTP/1.1 200 OK\r\n")
        sock.deadline = time.monotonic() - 1
        with pytest.raises(TimeoutError, match="spent"):
            calls[op]()
    finally:
        sock.close()
        b.close()
