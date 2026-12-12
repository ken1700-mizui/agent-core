"""An in-process fake of the Spend Ledger store (G02; E 34.3, E 41).

It has the same interface as the real store will have
(``agent_core.spend.store.SpendLedgerStore``): a conditional append on the head
``seq`` with an idempotency key, and a read from a ``seq``. No socket and no
file. Faults are queued per call so a test decides exactly what the next append
or read does:

- ``"fail"``: the append raises ``StoreWriteError`` and stores nothing;
- ``"unknown_before"``: raises ``StoreOutcomeUnknownError`` and stores nothing;
- ``"unknown_after"``: stores the entry, then raises ``StoreOutcomeUnknownError``;
- a callable: called with the store before the append is decided (a test uses
  it to interleave another writer's entry; appends made inside it take no
  queued fault).

``read_faults`` holds the faults of the next reads (``"fail"`` raises
``StoreReadError``). Every call is recorded in ``calls``.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from typing import Literal

from agent_core.spend.ledger import LedgerStart
from agent_core.spend.store import (
    AppendResult,
    AppendStatus,
    StoreOutcomeUnknownError,
    StoreReadError,
    StoreWriteError,
)
from agent_core.spend.types import SignedEntry

AppendFault = (
    Literal["fail", "unknown_before", "unknown_after"] | Callable[["FakeSpendStore"], None]
)


class FakeSpendStore:
    def __init__(self) -> None:
        self.entries: list[SignedEntry] = []
        self.append_faults: deque[AppendFault] = deque()
        self.read_faults: deque[Literal["fail"]] = deque()
        self.calls: list[tuple[str, int]] = []
        self._in_hook = False

    @property
    def head_seq(self) -> int:
        return len(self.entries)

    def _by_key(self, key: str) -> SignedEntry | None:
        for entry in self.entries:
            if entry.idempotency_key == key:
                return entry
        return None

    def raw_append(self, entry: SignedEntry) -> None:
        """Store an entry without any check (a test plants or interleaves one)."""
        self.entries.append(entry)

    def append_conditional(self, entry: SignedEntry, expected_head_seq: int) -> AppendResult:
        self.calls.append(("append", expected_head_seq))
        fault = None
        if self.append_faults and not self._in_hook:
            fault = self.append_faults.popleft()
        if callable(fault):
            # A hook's own writes (another writer) do not take the queued faults.
            self._in_hook = True
            try:
                fault(self)
            finally:
                self._in_hook = False
            fault = None
        if fault == "fail":
            raise StoreWriteError("injected")
        if fault == "unknown_before":
            raise StoreOutcomeUnknownError("injected")
        existing = self._by_key(entry.idempotency_key)
        if existing is not None:
            return AppendResult(
                status=AppendStatus.DUPLICATE, head_seq=self.head_seq, existing=existing
            )
        if expected_head_seq != self.head_seq:
            return AppendResult(
                status=AppendStatus.HEAD_MOVED, head_seq=self.head_seq, existing=None
            )
        self.entries.append(entry)
        if fault == "unknown_after":
            raise StoreOutcomeUnknownError("injected")
        return AppendResult(status=AppendStatus.APPENDED, head_seq=self.head_seq, existing=None)

    def read(self, from_seq: int) -> tuple[SignedEntry, ...]:
        self.calls.append(("read", from_seq))
        if self.read_faults:
            self.read_faults.popleft()
            raise StoreReadError("injected")
        return tuple(self.entries[from_seq - 1 :])


def applied_restart() -> LedgerStart:
    """Test support (G16): the start for a handle a test opens on a store that already
    holds records, where the test is about the ledger's other rules (written before a
    handle was told its start): a restart whose restore counts as applied, so the
    handle spends and nothing is added to the store or read from it. It sets the
    start's private flag; nothing in ``src`` does (there, only ``apply_restore`` ends
    a restart's hold). Tests of the start rules themselves use
    ``LedgerStart.restart()`` and a real ``apply_restore``."""
    start = LedgerStart.restart()
    start._restore_pending = False
    return start
