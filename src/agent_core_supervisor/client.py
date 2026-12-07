"""P2's client of the Deadline Supervisor (a ``SupervisorPort``).

D121 (D120 decision 1): a call ends within ``CALL_TIMEOUT_S`` as a whole (its
connect, send and every receive), and within what is left of the current
``time_limit`` when one is set: P2 sets one to what is left of the request on
the START path, so a supervisor that stops answering cannot hold a request
past ``REQUEST_BUDGET_MS``. Before D121 each socket operation had its own
5 s, and a call had no bound as a whole."""

from __future__ import annotations

import contextlib
import json
import secrets
import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Protocol

from agent_core.types.ids import ReceiptId
from agent_core.types.supervisor import DsRefusal, DsStatus, Registration, Reservation, TargetView
from agent_core_supervisor.ipc import (
    REQUEST,
    RESPONSE,
    DsIpcError,
    open_sealed,
    peer_uid,
    read_payload,
    seal,
)
from agent_core_supervisor.supervisor import DsRefusedError


class SupervisorPort(Protocol):
    def status(self) -> DsStatus: ...

    def reserve(self, receipt: ReceiptId) -> Reservation: ...

    def register(self, reg: Registration) -> TargetView: ...

    def confirm_start(self, receipt: ReceiptId) -> TargetView: ...

    def started(self, receipt: ReceiptId, pid: int) -> TargetView: ...

    def release(self, receipt: ReceiptId) -> TargetView: ...


def _json(body: dict[str, Any]) -> str:
    return json.dumps(body)


class DsUnavailableError(Exception):
    """The supervisor could not be reached or answered wrongly: nothing starts."""


# D121: the bound of one call as a whole (the connector's own timeout before D121).
CALL_TIMEOUT_S = 5.0
# D121: the end (``time.monotonic``) of the current call of this thread, which
# the connector's connect also keeps to; and of the current ``time_limit``.
_BOUNDS = threading.local()


def _left(end: float) -> float:
    left = end - time.monotonic()
    if left <= 0:
        raise TimeoutError("the time of the call is spent")
    return left


def unix_connector(path: Path, *, timeout_s: float = 5.0) -> Callable[[], socket.socket]:
    if not path.is_absolute():
        raise ValueError("the supervisor socket path must be absolute")

    def connect() -> socket.socket:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            end: float | None = getattr(_BOUNDS, "call_end", None)
            s.settimeout(timeout_s if end is None else min(timeout_s, _left(end)))
            s.connect(str(path))
        except BaseException:
            s.close()
            raise
        return s

    return connect


class _Bounded:
    """D121: the call's socket; every send and receive runs within what is
    left of the call's end, so the call ends within it as a whole."""

    def __init__(self, sock: socket.socket, end: float) -> None:
        self._sock = sock
        self._end = end

    def getsockopt(self, level: int, option: int, size: int) -> bytes:
        return self._sock.getsockopt(level, option, size)

    def sendall(self, data: bytes) -> None:
        self._sock.settimeout(_left(self._end))  # the socket timeout bounds the whole sendall
        self._sock.sendall(data)

    def recv(self, size: int) -> bytes:
        self._sock.settimeout(_left(self._end))
        return self._sock.recv(size)


class SupervisorClient:
    def __init__(self, *, connector: Callable[[], socket.socket], key: bytes, ds_uid: int) -> None:
        self._connect = connector
        self._key = key
        self._ds_uid = ds_uid

    @contextlib.contextmanager
    def time_limit(self, seconds: float) -> Iterator[None]:
        """D121: every call in the block ends within ``seconds`` (and within
        ``CALL_TIMEOUT_S``); none starts once nothing is left. Nested limits
        keep the earlier end. Per thread."""
        outer: float | None = getattr(_BOUNDS, "limit_end", None)
        end = time.monotonic() + max(0.0, seconds)
        _BOUNDS.limit_end = end if outer is None else min(outer, end)
        try:
            yield
        finally:
            _BOUNDS.limit_end = outer

    def _call_end(self) -> float:
        end = time.monotonic() + CALL_TIMEOUT_S
        limit: float | None = getattr(_BOUNDS, "limit_end", None)
        if limit is None:
            return end
        if limit - time.monotonic() <= 0:
            raise DsUnavailableError("the time limit of the call is spent")
        return min(end, limit)

    def _call(self, kind: str, **fields: Any) -> dict[str, Any]:
        rid = secrets.token_hex(8)
        end = self._call_end()
        _BOUNDS.call_end = end
        try:
            with self._connect() as s:
                bounded = _Bounded(s, end)
                if peer_uid(bounded) != self._ds_uid:  # type: ignore[arg-type]
                    raise DsUnavailableError("the peer is not the supervisor's user")
                bounded.sendall(
                    seal(self._key, REQUEST, {"request_id": rid, "kind": kind, **fields})
                )
                answer = open_sealed(self._key, RESPONSE, read_payload(bounded))  # type: ignore[arg-type]
        except (OSError, ValueError, DsIpcError) as exc:
            raise DsUnavailableError(f"{type(exc).__name__}: {exc}") from exc
        finally:
            _BOUNDS.call_end = None
        early = answer.get("request_id") is None and not answer.get("ok")
        if answer.get("request_id") != rid and not early:
            raise DsUnavailableError("the answer is for another request")
        if not answer.get("ok"):
            raise DsRefusedError(
                DsRefusal(str(answer.get("refusal"))), str(answer.get("detail", ""))
            )
        body = answer.get("body")
        if not isinstance(body, dict):
            raise DsUnavailableError("the answer has no body")
        return body

    def status(self) -> DsStatus:
        return DsStatus.model_validate_json(_json(self._call("status")))

    def reserve(self, receipt: ReceiptId) -> Reservation:
        return Reservation.model_validate_json(
            _json(self._call("reserve", receipt_id=str(receipt)))
        )

    def register(self, reg: Registration) -> TargetView:
        return TargetView.model_validate_json(
            _json(self._call("register", body=reg.model_dump(mode="json")))
        )

    def confirm_start(self, receipt: ReceiptId) -> TargetView:
        return TargetView.model_validate_json(
            _json(self._call("confirm_start", receipt_id=str(receipt)))
        )

    def started(self, receipt: ReceiptId, pid: int) -> TargetView:
        return TargetView.model_validate_json(
            _json(self._call("started", receipt_id=str(receipt), pid=pid))
        )

    def release(self, receipt: ReceiptId) -> TargetView:
        return TargetView.model_validate_json(_json(self._call("release", receipt_id=str(receipt))))
