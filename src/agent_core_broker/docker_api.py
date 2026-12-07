"""Minimal Docker Engine API client over AF_UNIX (WP2-03; D17 import exception).

The only place in Agent Core that talks to Docker. P2 only (import contracts);
P1 has no path to it. Standard library only: ``http.client`` over a Unix
stream socket to the daemon's socket path. No TCP, no TLS, no other host.

Every call has a timeout (B1A-05): a slow or stuck daemon raises, it never
blocks the broker indefinitely. The API version is fixed (``API_VERSION``) and
checked against the daemon's supported range before use.

D113: ``time_limit`` shortens every timeout inside its block to what is left of
it (and refuses a call once nothing is left), so P2 can bound the time of its
retries.

D118 (P115-N2): a call's timeout (cut to what is left of an active
``time_limit``) is the deadline of the whole call, not of each socket
operation: before every send and receive what is left is measured again and
set as the socket timeout, and the call ends (``DockerError``) once nothing is
left. A daemon that answers one byte at a time cannot hold a call longer.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

API_VERSION = "1.44"
DEFAULT_SOCKET = Path("/var/run/docker.sock")
DEFAULT_TIMEOUT_S = 10.0
MAX_RESPONSE_BYTES = 4 * 1024 * 1024


class DockerError(Exception):
    """The daemon could not be used or answered with an error."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class _DeadlineSocket(socket.socket):
    """D118: a stream socket whose every send and receive runs within what is
    left of one deadline (``time.monotonic`` seconds)."""

    deadline: float = 0.0

    def _arm(self) -> None:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("the deadline of the call is spent")
        self.settimeout(left)

    def recv_into(self, buffer: Any, nbytes: int = 0, flags: int = 0) -> int:
        self._arm()
        return super().recv_into(buffer, nbytes, flags)

    def recv(self, bufsize: int, flags: int = 0) -> bytes:
        self._arm()
        return super().recv(bufsize, flags)

    def send(self, data: Any, flags: int = 0) -> int:
        self._arm()
        return super().send(data, flags)

    def sendall(self, data: Any, flags: int = 0) -> None:
        self._arm()  # the socket timeout bounds the whole sendall
        super().sendall(data, flags)


def _connect_unix(path: Path, deadline: float) -> socket.socket:
    sock = _DeadlineSocket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.deadline = deadline
        sock._arm()
        sock.connect(str(path))
    except BaseException:
        sock.close()
        raise
    return sock


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: Path, timeout: float) -> None:
        super().__init__("docker", timeout=timeout)
        self._path = path
        self._deadline = time.monotonic() + timeout  # D118: of the whole call

    def connect(self) -> None:
        self.sock = _connect_unix(self._path, self._deadline)


class DockerAPI:
    def __init__(
        self, path: Path = DEFAULT_SOCKET, *, timeout_s: float = DEFAULT_TIMEOUT_S
    ) -> None:
        if not path.is_absolute():
            raise ValueError("the Docker socket path must be absolute")
        self._path = path
        self._timeout = timeout_s
        self._limit = threading.local()  # D113: the end of the current time_limit

    @contextlib.contextmanager
    def time_limit(self, seconds: float) -> Iterator[None]:
        """D113: every call in the block ends within ``seconds`` (each call's
        deadline is cut to what is left; none starts once nothing is left).
        D118: the deadline bounds the whole call (every send and receive), not
        each socket operation. Nested limits keep the earlier end. Per thread."""
        outer: float | None = getattr(self._limit, "end", None)
        end = time.monotonic() + max(0.0, seconds)
        self._limit.end = end if outer is None else min(outer, end)
        try:
            yield
        finally:
            self._limit.end = outer

    def _timeout_for(self, timeout_s: float | None) -> float:
        timeout = timeout_s or self._timeout
        end: float | None = getattr(self._limit, "end", None)
        if end is None:
            return timeout
        left = end - time.monotonic()
        if left <= 0:
            raise DockerError("the time limit of the call is spent")
        return min(timeout, left)

    def raw(
        self,
        method: str,
        endpoint: str,
        *,
        body: bytes | None = None,
        content_type: str = "application/json",
        timeout_s: float | None = None,
        versioned: bool = True,
    ) -> tuple[int, bytes]:
        url = f"/v{API_VERSION}{endpoint}" if versioned else endpoint
        conn = _UnixConnection(self._path, self._timeout_for(timeout_s))
        try:
            headers = {"Content-Type": content_type} if body is not None else {}
            conn.request(method, url, body=body, headers=headers)
            response = conn.getresponse()
            data = response.read(MAX_RESPONSE_BYTES + 1)
        except (OSError, http.client.HTTPException) as exc:
            raise DockerError(f"the Docker daemon is not reachable: {type(exc).__name__}") from exc
        finally:
            conn.close()
        if len(data) > MAX_RESPONSE_BYTES:
            raise DockerError("the Docker answer is too large")
        return response.status, data

    def call(
        self,
        method: str,
        endpoint: str,
        payload: Any = None,
        *,
        ok: tuple[int, ...] = (200, 201, 204, 304),
        timeout_s: float | None = None,
        versioned: bool = True,
    ) -> Any:
        body = None if payload is None else json.dumps(payload).encode()
        status, data = self.raw(
            method, endpoint, body=body, timeout_s=timeout_s, versioned=versioned
        )
        if status not in ok:
            raise DockerError(f"Docker {method} {endpoint.split('?')[0]} answered {status}", status)
        if not data:
            return None
        try:
            return json.loads(data)
        except ValueError as exc:
            raise DockerError("the Docker answer is not JSON") from exc

    def version(self) -> dict[str, Any]:
        found = self.call("GET", "/version", versioned=False)
        if not isinstance(found, dict):
            raise DockerError("unexpected /version answer")
        return found

    def info(self) -> dict[str, Any]:
        found = self.call("GET", "/info")
        if not isinstance(found, dict):
            raise DockerError("unexpected /info answer")
        return found

    @staticmethod
    def q(value: str) -> str:
        """Percent-encode a path or query value (no urllib: one import exception only)."""
        safe = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
        return "".join(c if c in safe else "".join(f"%{b:02X}" for b in c.encode()) for c in value)
