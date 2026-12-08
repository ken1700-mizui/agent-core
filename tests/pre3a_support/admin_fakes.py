"""Fakes of the ledger admin channel (G07; E 41).

- ``FakeBackend``: the independent ledger behind P3 (``LedgerBackend``), over the
  G02 in-process store. Entries cross it as JSON objects, the way they cross the
  wire. The store's queued faults become the backend's errors; ``hooks`` run
  before an append or read is decided (a test uses one to move the clock or to
  return its own answer).
- ``FakeAudit``: the audit sink. ``fail`` makes the next writes raise.
- ``SocketPairLink``: an ``AdminLink`` over a real AF_UNIX socket pair. Each
  exchange makes a new pair, runs the P3 side in a thread that reads the peer's
  credentials from the kernel (``SO_PEERCRED``) and passes them to the service.
  No root is needed, and no file or network address is used.
- ``CallableLink``: an ``AdminLink`` that answers with whatever a function returns.
"""

from __future__ import annotations

import contextlib
import json
import socket
import struct
import threading
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from agent_core.spend.admin_client import AdminLinkLostError, AdminLinkNotSentError
from agent_core.spend.store import (
    StoreOutcomeUnknownError,
    StoreReadError,
    StoreWriteError,
)
from agent_core.spend.types import SignedEntry
from agent_core_egress.ledger_admin import (
    MAX_REQUEST_BYTES,
    AdminAuditRecord,
    BackendAppendResult,
    BackendOutcomeUnknownError,
    BackendReadError,
    BackendWriteError,
    LedgerAdminService,
    PeerCred,
)
from pre3a_support.spend_fakes import FakeSpendStore

_PEERCRED = struct.Struct("3i")  # struct ucred: pid, uid, gid
_LEN = struct.Struct(">I")
TIMEOUT_S = 10.0


def _to_entry(raw: Mapping[str, Any]) -> SignedEntry:
    return SignedEntry.model_validate_json(json.dumps(raw))


def _to_raw(entry: SignedEntry) -> dict[str, Any]:
    return entry.model_dump(mode="json")


class FakeBackend:
    def __init__(self, store: FakeSpendStore | None = None) -> None:
        self.store = store if store is not None else FakeSpendStore()
        self.append_hooks: deque[Callable[[], BackendAppendResult | None]] = deque()
        self.read_hooks: deque[Callable[[], Sequence[Mapping[str, Any]] | None]] = deque()
        self.calls: list[tuple[str, int]] = []
        self.other_error_next = False

    def append_conditional(
        self, entry: Mapping[str, Any], expected_head_seq: int, idempotency_key: str
    ) -> BackendAppendResult:
        self.calls.append(("append", expected_head_seq))
        if self.append_hooks:
            answer = self.append_hooks.popleft()()
            if answer is not None:
                return answer
        if self.other_error_next:
            self.other_error_next = False
            raise RuntimeError("injected")
        signed = _to_entry(entry)
        assert signed.idempotency_key == idempotency_key
        try:
            result = self.store.append_conditional(signed, expected_head_seq)
        except StoreWriteError as exc:
            raise BackendWriteError("injected") from exc
        except StoreOutcomeUnknownError as exc:
            raise BackendOutcomeUnknownError("injected") from exc
        existing = None if result.existing is None else _to_raw(result.existing)
        return BackendAppendResult(
            status=result.status.value, head_seq=result.head_seq, existing=existing
        )

    def read(self, from_seq: int, limit: int) -> Sequence[Mapping[str, Any]]:
        self.calls.append(("read", from_seq))
        if self.read_hooks:
            answer = self.read_hooks.popleft()()
            if answer is not None:
                return answer
        try:
            entries = self.store.read(from_seq)
        except StoreReadError as exc:
            raise BackendReadError("injected") from exc
        return [_to_raw(e) for e in entries[:limit]]


class FakeAudit:
    def __init__(self) -> None:
        self.records: list[AdminAuditRecord] = []
        self.fail: deque[bool] = deque()  # one value per write; True raises

    def write(self, record: AdminAuditRecord) -> None:
        if self.fail and self.fail.popleft():
            raise OSError("injected audit failure")
        self.records.append(record)


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    return data


class SocketPairLink:
    """An ``AdminLink`` over a real AF_UNIX socket pair, one pair per exchange.

    ``faults`` holds what the next exchanges do:

    - ``"not_sent"``: raise ``AdminLinkNotSentError`` before anything is sent;
    - ``"lost_before"``: the P3 side closes without reading (P3 never saw it);
    - ``"lost_after"``: the P3 side handles the request, then closes without
      answering.
    """

    def __init__(self, service: LedgerAdminService) -> None:
        self.service = service
        self.faults: deque[str] = deque()
        self.peers: list[PeerCred] = []
        self.exchanges = 0

    def _serve(self, sock: socket.socket, fault: str | None) -> None:
        try:
            if fault == "lost_before":
                return
            raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _PEERCRED.size)
            pid, uid, gid = _PEERCRED.unpack(raw)
            peer = PeerCred(pid=pid, uid=uid, gid=gid)
            self.peers.append(peer)
            (length,) = _LEN.unpack(_recv_exact(sock, _LEN.size))
            request = _recv_exact(sock, min(length, MAX_REQUEST_BYTES + 1))
            answer = self.service.handle(peer, request)
            if fault == "lost_after":
                return
            sock.sendall(_LEN.pack(len(answer)) + answer)
        except (OSError, ConnectionError):
            return
        finally:
            sock.close()

    def exchange(self, request: bytes) -> bytes:
        self.exchanges += 1
        fault = self.faults.popleft() if self.faults else None
        if fault == "not_sent":
            raise AdminLinkNotSentError("injected")
        client, server = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(TIMEOUT_S)
        server.settimeout(TIMEOUT_S)
        thread = threading.Thread(target=self._serve, args=(server, fault), daemon=True)
        thread.start()
        try:
            # The P3 side may close before reading; the answer is then lost.
            with contextlib.suppress(OSError):
                client.sendall(_LEN.pack(len(request)) + request)
            try:
                (length,) = _LEN.unpack(_recv_exact(client, _LEN.size))
                answer = _recv_exact(client, length)
            except (OSError, ConnectionError) as exc:
                raise AdminLinkLostError("no answer") from exc
        finally:
            client.close()
            thread.join(TIMEOUT_S)
        assert not thread.is_alive()
        return answer


class CallableLink:
    def __init__(self, answer: Callable[[bytes], bytes]) -> None:
        self.answer = answer
        self.requests: list[bytes] = []

    def exchange(self, request: bytes) -> bytes:
        self.requests.append(request)
        return self.answer(request)
