"""The ledger admin channel, P1's side (pre-3a G07; E 41, E.Z46).

``LedgerAdminStore`` stands in for the Spend Ledger store (``SpendLedgerStore``)
when the independent ledger sits behind P3: it sends the two admin messages over
an ``AdminLink`` and maps the answers onto the store's results and errors.

- ``REFUSED`` (P3 is sure nothing was written) and a request that was surely not
  sent become ``StoreWriteError``.
- ``OUTCOME_UNKNOWN``, a lost answer, a malformed answer or any other failure of
  an append become ``StoreOutcomeUnknownError``: the G02 ledger then reads again
  and writes again under the same idempotency key (E 41).
- Any failure of a read becomes ``StoreReadError``: the G02 ledger cannot confirm
  and the Run does not start (E.Z46).

The message format is P3's (``agent_core_egress.ledger_admin``), written again
here because neither side may import the other; the G07 tests run both sides
together, and a G06d test checks the two copies of the definitions are the same.

P1 keeps the records it has read (G06d): a read asks P3 only for the records after
them (``head_seq + 1``) and returns them with the kept ones. The records a read
received before it failed part way are kept too (G06d, Q10 1). The G02 ledger still
folds and verifies every record.

No socket here: the AF_UNIX link (with the P3 peer check) comes at
integration. Only P1's Run start and reconciliation may hold a link; the agent,
tool and model modules cannot import this module (import-linter contract
``ledger-admin-off-the-agent-path``).
"""

from __future__ import annotations

import json
from typing import Any, NoReturn, Protocol

from pydantic import ValidationError

from agent_core.spend.store import (
    AppendResult,
    AppendStatus,
    StoreOutcomeUnknownError,
    StoreReadError,
    StoreWriteError,
)
from agent_core.spend.types import SignedEntry

PROTO = "agent-core/v1/ledger-admin"
MAX_REQUEST_BYTES = 64 * 1024  # PROVISIONAL, as P3's
MAX_ANSWER_BYTES = 1024 * 1024  # PROVISIONAL, as P3's
MAX_READ_PAGES = 1024
APPEND = "LEDGER_APPEND_CONDITIONAL"
READ = "LEDGER_READ"
APPEND_FIELDS = frozenset({"proto", "op", "entry", "expected_head_seq", "idempotency_key"})
READ_FIELDS = frozenset({"proto", "op", "from_seq"})
ANSWERS = frozenset({"APPEND_RESULT", "READ_RESULT", "REFUSED", "OUTCOME_UNKNOWN"})
APPEND_RESULT_FIELDS = frozenset({"proto", "answer", "status", "head_seq", "existing"})
READ_RESULT_FIELDS = frozenset({"proto", "answer", "entries", "complete"})
APPEND_STATUSES = frozenset({"APPENDED", "DUPLICATE", "HEAD_MOVED"})


class AdminLinkNotSentError(Exception):
    """Nothing reached P3 (no connection, or the peer was not P3)."""


class AdminLinkLostError(Exception):
    """The request may have reached P3, but no whole answer came back."""


class AdminLink(Protocol):
    """One request, one answer, over P1's dedicated socket to P3."""

    def exchange(self, request: bytes) -> bytes: ...


class _BadAnswerError(Exception):
    pass


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key")
        out[key] = value
    return out


def _no_constant(name: str) -> NoReturn:
    raise ValueError(name)


def _dumps(obj: dict[str, Any]) -> bytes:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")


def _decode(answer: bytes, expected: frozenset[str]) -> dict[str, Any]:
    """The answer object, if it is ours and one of the ``expected`` kinds."""
    if len(answer) > MAX_ANSWER_BYTES:
        raise _BadAnswerError("too large")
    try:
        msg = json.loads(
            answer.decode("utf-8"),
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_no_constant,
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise _BadAnswerError("not json") from exc
    if not isinstance(msg, dict) or msg.get("proto") != PROTO:
        raise _BadAnswerError("not ours")
    if msg.get("answer") not in expected:
        raise _BadAnswerError("unexpected answer")
    return msg


def _entry(raw: Any) -> SignedEntry:
    if not isinstance(raw, dict):
        raise _BadAnswerError("entry not an object")
    try:
        return SignedEntry.model_validate_json(_dumps(raw))
    except (ValidationError, ValueError) as exc:
        raise _BadAnswerError("entry malformed") from exc


def _seq(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise _BadAnswerError("bad head_seq")
    return value


class LedgerAdminStore:
    """A ``SpendLedgerStore`` over the admin channel to P3."""

    def __init__(self, link: AdminLink) -> None:
        self._link = link
        self._kept: tuple[SignedEntry, ...] = ()  # the records read so far, seq 1 on (G06d)

    def _send(self, request: bytes) -> bytes:
        if len(request) > MAX_REQUEST_BYTES:
            raise StoreWriteError("TOO_LARGE")
        return self._link.exchange(request)

    # ------------------------------------------------------------------ append

    def append_conditional(self, entry: SignedEntry, expected_head_seq: int) -> AppendResult:
        message = {
            "proto": PROTO,
            "op": APPEND,
            "entry": entry.model_dump(mode="json"),
            "expected_head_seq": expected_head_seq,
            "idempotency_key": entry.idempotency_key,
        }
        request = _dumps(message)
        try:
            answer = self._send(request)
        except StoreWriteError:
            raise
        except AdminLinkNotSentError as exc:
            raise StoreWriteError("NOT_SENT") from exc
        except AdminLinkLostError as exc:
            raise StoreOutcomeUnknownError("LOST") from exc
        except Exception as exc:  # outside the link's contract: the request may have gone
            raise StoreOutcomeUnknownError("LINK_ERROR") from exc
        try:
            return self._append_result(answer, entry)
        except _BadAnswerError as exc:
            raise StoreOutcomeUnknownError("BAD_ANSWER") from exc

    def _append_result(self, answer: bytes, entry: SignedEntry) -> AppendResult:
        msg = _decode(answer, ANSWERS - {"READ_RESULT"})
        if msg["answer"] == "REFUSED":
            reason = msg.get("reason")
            raise StoreWriteError(reason if isinstance(reason, str) else "REFUSED")
        if msg["answer"] == "OUTCOME_UNKNOWN":
            raise StoreOutcomeUnknownError("OUTCOME_UNKNOWN")
        if set(msg) != APPEND_RESULT_FIELDS:
            raise _BadAnswerError("fields")
        if msg["status"] not in APPEND_STATUSES:
            raise _BadAnswerError("status")
        try:
            status = AppendStatus(msg["status"])
        except ValueError as exc:
            raise _BadAnswerError("status") from exc
        head_seq = _seq(msg["head_seq"])
        if status is AppendStatus.DUPLICATE:
            return AppendResult(status=status, head_seq=head_seq, existing=_entry(msg["existing"]))
        if msg["existing"] is not None:
            raise _BadAnswerError("existing")
        if status is AppendStatus.APPENDED and head_seq != entry.seq:
            raise _BadAnswerError("head_seq")  # APPENDED names the record's seq (Q10 4)
        return AppendResult(status=status, head_seq=head_seq, existing=None)

    # ------------------------------------------------------------------ read

    def read(self, from_seq: int) -> tuple[SignedEntry, ...]:
        """The records from ``from_seq`` on: the kept ones and those P3 has after them.

        The records received are kept even when the read fails part way (G06d, Q10 1):
        the read still fails, and the next one goes on after them, so a ledger longer
        than one window's reads loads over several windows. The kept records are
        replaced only by a longer run read from seq 1 (several handles may read at
        once; the ledger only grows)."""
        found = list(self._kept)
        try:
            self._read_after(found)
        finally:
            if len(found) > len(self._kept):
                self._kept = tuple(found)
        return tuple(found[max(from_seq, 1) - 1 :])

    def _read_after(self, found: list[SignedEntry]) -> None:
        """Add to ``found`` the records after it, one page at a time; each record is
        added only once it is known to follow the last."""
        next_seq = len(found) + 1
        for _ in range(MAX_READ_PAGES):
            entries, complete = self._page(next_seq)
            for entry in entries:
                if entry.seq != next_seq:
                    raise StoreReadError("NOT_CONTIGUOUS")
                found.append(entry)
                next_seq += 1
            if complete:
                return
            if not entries:
                raise StoreReadError("EMPTY_PAGE")
        raise StoreReadError("TOO_MANY_PAGES")

    def _page(self, from_seq: int) -> tuple[list[SignedEntry], bool]:
        request = _dumps({"proto": PROTO, "op": READ, "from_seq": from_seq})
        try:
            answer = self._send(request)
            msg = _decode(answer, frozenset({"READ_RESULT"}))
            if set(msg) != READ_RESULT_FIELDS:
                raise _BadAnswerError("fields")
            if not isinstance(msg["entries"], list) or type(msg["complete"]) is not bool:
                raise _BadAnswerError("page")
            return [_entry(raw) for raw in msg["entries"]], msg["complete"]
        except Exception as exc:  # any failure of a read: the ledger cannot confirm
            raise StoreReadError("UNAVAILABLE") from exc


__all__ = [
    "ANSWERS",
    "APPEND",
    "APPEND_FIELDS",
    "APPEND_RESULT_FIELDS",
    "APPEND_STATUSES",
    "MAX_ANSWER_BYTES",
    "MAX_READ_PAGES",
    "MAX_REQUEST_BYTES",
    "PROTO",
    "READ",
    "READ_FIELDS",
    "READ_RESULT_FIELDS",
    "AdminLink",
    "AdminLinkLostError",
    "AdminLinkNotSentError",
    "LedgerAdminStore",
]
