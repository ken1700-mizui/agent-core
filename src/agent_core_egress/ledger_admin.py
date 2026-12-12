"""The ledger admin channel, P3's side (pre-3a G07; E 41, E.Z46).

P1 has no network, but must write the independent Spend Ledger before a Run
starts. It asks P3 over a dedicated IPC socket, apart from the send gate's path.
This module decides the answer to one request from the peer's credentials (read
by the socket side with ``SO_PEERCRED``) and the request bytes:

1. only the P1 user (other peers are refused and not counted);
2. at most ``READ_RATE_LIMIT`` reads and, apart, ``APPEND_RATE_LIMIT`` appends from P1
   in any ``RATE_WINDOW_S`` (monotonic). A request whose op cannot be told (too
   large or malformed) counts as an append (G06d);
3. a request of at most ``MAX_REQUEST_BYTES``;
4. typed messages only: ``LEDGER_APPEND_CONDITIONAL{entry, expected_head_seq,
   idempotency_key}`` and ``LEDGER_READ{from_seq}``;
5. the key is the entry's key and the entry is next to the expected head;
6. while stopped, only reads and the safe-side records (``STOPPED_ALLOWED``);
7. an audit record before the backend is called (none: refused) and after (none:
   an append is answered as unknown, a read is refused). Audit records never
   hold the entry;
8. the backend call takes at most ``REQUEST_TIME_LIMIT_S``; past it an append is
   unknown and a read is refused;
9. the backend's ``APPENDED`` is relayed only when it names the entry's seq and the
   record read back at that seq is the entry (G06d, Q10 4); otherwise the append is
   unknown (``BAD_BACKEND_ANSWER``, ``NOT_STORED``, ``UNCONFIRMED``). The time limit
   counts the read back.

``REFUSED`` always means nothing was written. ``OUTCOME_UNKNOWN`` means P1 must
read the ledger again to find out. ``handle`` never raises.

The entry is relayed as a JSON object: P3 checks only its shape, seq, key and
kind. P1 verifies records when it folds them (G02). No socket here: the AF_UNIX
listener comes at integration.

The message definitions (``PROTO``, the op names, the field sets, the answers) are
written again in P1's ``agent_core.spend.admin_client``, because neither side may
import the other; a test checks the two copies are the same (G06d).
"""

from __future__ import annotations

import contextlib
import json
import threading
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, NoReturn, Protocol

PROTO = "agent-core/v1/ledger-admin"
MAX_REQUEST_BYTES = 64 * 1024  # PROVISIONAL
MAX_ANSWER_BYTES = 1024 * 1024  # PROVISIONAL
MAX_READ_ENTRIES = 256  # PROVISIONAL
READ_RATE_LIMIT = 60  # PROVISIONAL (E 41: 60 an hour; G06d: reads and appends apart)
APPEND_RATE_LIMIT = 60  # PROVISIONAL
RATE_WINDOW_S = 3600.0
REQUEST_TIME_LIMIT_S = 10.0  # PROVISIONAL (E 41: 10 s a request)
MAX_SEQ = 2**63 - 1
MAX_KEY_LENGTH = 200

APPEND = "LEDGER_APPEND_CONDITIONAL"
READ = "LEDGER_READ"
ENTRY_KINDS = frozenset(
    {
        "ENVELOPE_OPEN",
        "ENVELOPE_CLOSE",
        "ALLOCATE",
        "CHARGE",
        "RELEASE",
        "HOLD_NEXT_MONTH",
        "HOLD_SETTLE",
        "MONTH_STOP",
        "MONTH_RESUME",
        "CALL_HOLD",
        "USAGE_FLOOR",
        "ALLOCATION_SEAL",
        "RESTORE_APPLIED",
        "FIRST_START",
        "REVOCATION_RECORDED",
        "OUTCOME_UNKNOWN",
        "RESTORE_RESUME",
    }
)
# E 41: while stopped, reads and the safe-side records only. CHARGE records spend
# that already happened and MONTH_STOP stops more; ALLOCATE is never allowed, nor is a
# CALL_HOLD (a new call). USAGE_FLOOR only raises a month's count, and a restore, which
# writes it, runs while stopped (G12). ALLOCATION_SEAL (G13) is a restore's record too:
# it only raises what an allocation counts and shuts it for new holds. RESTORE_APPLIED
# (G15) ends a restore's application, which runs while stopped; it moves no sum.
# FIRST_START (G16) is the first record of a first start, not a restore's: it is not
# taken while stopped. REVOCATION_RECORDED (G20) only takes away (a revocation): it is
# taken while stopped. OUTCOME_UNKNOWN (G21) is a restore's record and moves no sum: it is
# taken while stopped. RESTORE_RESUME (G21) is the owner's, as MONTH_RESUME: not taken.
STOPPED_ALLOWED = frozenset(
    {
        "ENVELOPE_CLOSE",
        "CHARGE",
        "MONTH_STOP",
        "USAGE_FLOOR",
        "ALLOCATION_SEAL",
        "RESTORE_APPLIED",
        "REVOCATION_RECORDED",
        "OUTCOME_UNKNOWN",
    }
)
APPEND_STATUSES = frozenset({"APPENDED", "DUPLICATE", "HEAD_MOVED"})
APPEND_FIELDS = frozenset({"proto", "op", "entry", "expected_head_seq", "idempotency_key"})
READ_FIELDS = frozenset({"proto", "op", "from_seq"})
ANSWERS = frozenset({"APPEND_RESULT", "READ_RESULT", "REFUSED", "OUTCOME_UNKNOWN"})
APPEND_RESULT_FIELDS = frozenset({"proto", "answer", "status", "head_seq", "existing"})
READ_RESULT_FIELDS = frozenset({"proto", "answer", "entries", "complete"})


@dataclass(frozen=True)
class PeerCred:
    """The peer's credentials as the kernel gives them (``SO_PEERCRED``)."""

    pid: int
    uid: int
    gid: int


@dataclass(frozen=True)
class BackendAppendResult:
    status: str
    head_seq: int
    existing: Mapping[str, Any] | None


class BackendWriteError(Exception):
    """The backend is sure nothing was written."""


class BackendOutcomeUnknownError(Exception):
    """The backend cannot tell whether the record was written."""


class BackendReadError(Exception):
    """The backend could not be read."""


class LedgerBackend(Protocol):
    """The independent ledger behind P3 (E 34.3): a conditional append and a read."""

    def append_conditional(
        self, entry: Mapping[str, Any], expected_head_seq: int, idempotency_key: str
    ) -> BackendAppendResult: ...

    def read(self, from_seq: int, limit: int) -> Sequence[Mapping[str, Any]]: ...


@dataclass(frozen=True)
class AdminAuditRecord:
    """One audit record. Never the entry itself (E 41: no body in the audit log)."""

    stage: Literal["REFUSED", "ATTEMPT", "OUTCOME"]
    peer_uid: int
    request_bytes: int
    op: str | None = None
    answer: str | None = None
    reason: str | None = None
    idempotency_key: str | None = None
    kind: str | None = None
    expected_head_seq: int | None = None
    from_seq: int | None = None
    entries: int | None = None


class AdminAuditSink(Protocol):
    def write(self, record: AdminAuditRecord) -> None: ...


class MonotonicClock(Protocol):
    def now(self) -> float: ...


@dataclass(frozen=True)
class _Append:
    entry: Mapping[str, Any]
    expected_head_seq: int
    idempotency_key: str
    kind: str
    op: str = APPEND


@dataclass(frozen=True)
class _Read:
    from_seq: int
    op: str = READ


class _RefusedError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _bad() -> NoReturn:
    raise _RefusedError("BAD_REQUEST")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key")
        out[key] = value
    return out


def _no_constant(name: str) -> NoReturn:
    raise ValueError(name)


def _loads(data: bytes) -> Any:
    return json.loads(
        data.decode("utf-8"),
        object_pairs_hook=_no_duplicate_keys,
        parse_constant=_no_constant,
    )


def _dumps(obj: Mapping[str, Any]) -> bytes:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")


def _is_int(value: Any, low: int) -> bool:
    return type(value) is int and low <= value <= MAX_SEQ


def _parse(data: bytes) -> _Append | _Read:
    try:
        msg = _loads(data)
    except (UnicodeDecodeError, ValueError, RecursionError):
        _bad()
    if not isinstance(msg, dict) or msg.get("proto") != PROTO:
        _bad()
    op = msg.get("op")
    if op == READ:
        if set(msg) != READ_FIELDS or not _is_int(msg["from_seq"], 1):
            _bad()
        return _Read(from_seq=msg["from_seq"])
    if op != APPEND or set(msg) != APPEND_FIELDS:
        _bad()
    entry, expected, key = msg["entry"], msg["expected_head_seq"], msg["idempotency_key"]
    if not _is_int(expected, 0) or not isinstance(key, str) or len(key) > MAX_KEY_LENGTH:
        _bad()
    if not isinstance(entry, dict) or not isinstance(entry.get("body"), dict):
        _bad()
    kind = entry["body"].get("kind")
    if (
        not _is_int(entry.get("seq"), 1)
        or not isinstance(entry.get("idempotency_key"), str)
        or kind not in ENTRY_KINDS
    ):
        _bad()
    return _Append(entry=entry, expected_head_seq=expected, idempotency_key=key, kind=kind)


def _answer(kind: str, **fields: Any) -> dict[str, Any]:
    return {"proto": PROTO, "answer": kind, **fields}


def _canonical(record: Any) -> str | None:
    """A record's JSON text with sorted keys, to compare two records; None if it is
    not a JSON object."""
    if not isinstance(record, Mapping):
        return None
    try:
        return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return None


def _good_append(result: Any) -> bool:
    if not isinstance(result, BackendAppendResult) or result.status not in APPEND_STATUSES:
        return False
    if not _is_int(result.head_seq, 0):
        return False
    if result.status == "DUPLICATE":
        return isinstance(result.existing, Mapping)
    return result.existing is None


class LedgerAdminService:
    """P3's decision on one admin request. Thread-safe; ``handle`` never raises."""

    def __init__(
        self,
        *,
        backend: LedgerBackend,
        audit: AdminAuditSink,
        clock: MonotonicClock,
        p1_uid: int,
        is_stopped: Callable[[], bool],
    ) -> None:
        self._backend = backend
        self._audit = audit
        self._clock = clock
        self._p1_uid = p1_uid
        self._is_stopped = is_stopped
        self._lock = threading.Lock()
        self._recent: dict[str, deque[float]] = {READ: deque(), APPEND: deque()}

    def handle(self, peer: PeerCred, request: bytes) -> bytes:
        try:
            return _dumps(self._handle(peer, request))
        except Exception:  # noqa: BLE001 - never raise to the socket side; P1 re-reads
            return _dumps(_answer("OUTCOME_UNKNOWN", reason="INTERNAL"))

    # ------------------------------------------------------------------ steps

    def _handle(self, peer: PeerCred, request: bytes) -> dict[str, Any]:
        size = len(request)
        try:
            if peer.uid != self._p1_uid:
                raise _RefusedError("PEER_NOT_P1")
            parsed: _Append | _Read | None = None
            if size <= MAX_REQUEST_BYTES:
                with contextlib.suppress(_RefusedError):  # refused below, after the count
                    parsed = _parse(request)
            self._count(READ if isinstance(parsed, _Read) else APPEND)
            if size > MAX_REQUEST_BYTES:
                raise _RefusedError("TOO_LARGE")
            if parsed is None:
                raise _RefusedError("BAD_REQUEST")
            req = parsed
            if isinstance(req, _Append):
                self._check_append(req)
        except _RefusedError as refused:
            self._audit_refusal(peer, size, refused.reason)
            return _answer("REFUSED", reason=refused.reason)
        base: dict[str, Any] = {"peer_uid": peer.uid, "request_bytes": size, "op": req.op}
        if isinstance(req, _Append):
            base.update(idempotency_key=req.idempotency_key, kind=req.kind,
                        expected_head_seq=req.expected_head_seq)  # fmt: skip
        else:
            base.update(from_seq=req.from_seq)
        try:
            self._audit.write(AdminAuditRecord(stage="ATTEMPT", **base))
        except Exception:  # noqa: BLE001 - no audit, no backend call (nothing written)
            return _answer("REFUSED", reason="AUDIT_UNAVAILABLE")
        answer = self._append(req) if isinstance(req, _Append) else self._read(req)
        entries = len(answer["entries"]) if answer["answer"] == "READ_RESULT" else None
        try:
            self._audit.write(
                AdminAuditRecord(stage="OUTCOME", answer=answer["answer"],
                                 reason=answer.get("reason"), entries=entries, **base)
            )  # fmt: skip
        except Exception:  # noqa: BLE001 - the outcome is not audited: P1 re-reads
            if isinstance(req, _Append):
                return _answer("OUTCOME_UNKNOWN", reason="AUDIT_UNAVAILABLE")
            return _answer("REFUSED", reason="AUDIT_UNAVAILABLE")
        return answer

    def _count(self, op: str) -> None:
        limit = READ_RATE_LIMIT if op == READ else APPEND_RATE_LIMIT
        with self._lock:
            recent = self._recent[op]
            now = self._clock.now()
            while recent and now >= recent[0] + RATE_WINDOW_S:
                recent.popleft()
            if len(recent) >= limit:
                raise _RefusedError("RATE_LIMITED")
            recent.append(now)

    def _check_append(self, req: _Append) -> None:
        if req.idempotency_key != req.entry["idempotency_key"]:
            raise _RefusedError("KEY_MISMATCH")
        if req.entry["seq"] != req.expected_head_seq + 1:
            raise _RefusedError("SEQ_MISMATCH")
        if req.kind not in STOPPED_ALLOWED and self._stopped():
            raise _RefusedError("STOPPED")

    def _stopped(self) -> bool:
        try:
            return bool(self._is_stopped())
        except Exception:  # noqa: BLE001 - an unreadable stop state is the stopped state
            return True

    def _audit_refusal(self, peer: PeerCred, size: int, reason: str) -> None:
        # The answer is a refusal whether or not its audit record is written.
        with contextlib.suppress(Exception):
            self._audit.write(
                AdminAuditRecord(stage="REFUSED", peer_uid=peer.uid, request_bytes=size,
                                 answer="REFUSED", reason=reason)
            )  # fmt: skip

    def _append(self, req: _Append) -> dict[str, Any]:
        start = self._clock.now()
        try:
            result = self._backend.append_conditional(
                req.entry, req.expected_head_seq, req.idempotency_key
            )
        except BackendWriteError:
            return _answer("REFUSED", reason="WRITE_FAILED")
        except BackendOutcomeUnknownError:
            return _answer("OUTCOME_UNKNOWN", reason="LOST")
        except Exception:  # noqa: BLE001 - outside the backend's contract: may be written
            return _answer("OUTCOME_UNKNOWN", reason="BACKEND_ERROR")
        if self._clock.now() - start > REQUEST_TIME_LIMIT_S:
            return _answer("OUTCOME_UNKNOWN", reason="TIMEOUT")
        if not _good_append(result):
            return _answer("OUTCOME_UNKNOWN", reason="BAD_BACKEND_ANSWER")
        if result.status == "APPENDED":
            unconfirmed = self._unconfirmed(req.entry, result.head_seq)
            if unconfirmed is not None:
                return _answer("OUTCOME_UNKNOWN", reason=unconfirmed)
            if self._clock.now() - start > REQUEST_TIME_LIMIT_S:  # the read back counts
                return _answer("OUTCOME_UNKNOWN", reason="TIMEOUT")
        existing = None if result.existing is None else dict(result.existing)
        return _answer("APPEND_RESULT", status=result.status, head_seq=result.head_seq,
                       existing=existing)  # fmt: skip

    def _unconfirmed(self, entry: Mapping[str, Any], head_seq: int) -> str | None:
        """Why the backend's APPENDED cannot be relayed, or None: it must name the
        entry's seq, and the record read back at that seq must be the entry (as a
        DUPLICATE's record is compared by P1)."""
        seq = entry["seq"]
        if head_seq != seq:
            return "BAD_BACKEND_ANSWER"
        try:
            back = list(self._backend.read(seq, 1))
        except Exception:  # noqa: BLE001 - not read back: not confirmed
            return "UNCONFIRMED"
        if not back or _canonical(back[0]) != _canonical(entry):
            return "NOT_STORED"
        return None

    def _read(self, req: _Read) -> dict[str, Any]:
        start = self._clock.now()
        try:
            found = list(self._backend.read(req.from_seq, MAX_READ_ENTRIES + 1))
            if not all(isinstance(e, Mapping) for e in found):
                raise BackendReadError("not objects")
        except Exception:  # noqa: BLE001 - any read failure: nothing to answer with
            return _answer("REFUSED", reason="UNAVAILABLE")
        if self._clock.now() - start > REQUEST_TIME_LIMIT_S:
            return _answer("REFUSED", reason="TIMEOUT")
        page = [dict(e) for e in found[:MAX_READ_ENTRIES]]
        answer = _answer("READ_RESULT", entries=page, complete=len(found) <= MAX_READ_ENTRIES)
        try:
            size = len(_dumps(answer))
        except (TypeError, ValueError):
            return _answer("REFUSED", reason="UNAVAILABLE")
        if size > MAX_ANSWER_BYTES:
            return _answer("REFUSED", reason="ANSWER_TOO_LARGE")
        return answer


__all__ = [
    "ANSWERS",
    "APPEND",
    "APPEND_FIELDS",
    "APPEND_RATE_LIMIT",
    "APPEND_RESULT_FIELDS",
    "APPEND_STATUSES",
    "ENTRY_KINDS",
    "MAX_ANSWER_BYTES",
    "MAX_READ_ENTRIES",
    "MAX_REQUEST_BYTES",
    "PROTO",
    "RATE_WINDOW_S",
    "READ",
    "READ_FIELDS",
    "READ_RATE_LIMIT",
    "READ_RESULT_FIELDS",
    "REQUEST_TIME_LIMIT_S",
    "STOPPED_ALLOWED",
    "AdminAuditRecord",
    "AdminAuditSink",
    "BackendAppendResult",
    "BackendOutcomeUnknownError",
    "BackendReadError",
    "BackendWriteError",
    "LedgerAdminService",
    "LedgerBackend",
    "MonotonicClock",
    "PeerCred",
]
