"""The store behind the Spend Ledger (E 34.3, E 41).

The store keeps the records in ``seq`` order and offers exactly two operations,
the ones the ledger admin channel carries (E 41):

- ``append_conditional(entry, expected_head_seq)``: stores the entry only when the
  head is still ``expected_head_seq`` and no record has the entry's idempotency
  key. A key already used returns ``DUPLICATE`` with the stored record.
- ``read(from_seq)``: the records from ``from_seq`` on. A read that fails part way
  may give the records it received (``StoreReadError.partial``).

A store that cannot append conditionally is not used as the independent ledger
(E 34.3). Which external store has the property is not verified (EXT).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable

from agent_core.spend.types import SignedEntry


class AppendStatus(StrEnum):
    APPENDED = "APPENDED"
    DUPLICATE = "DUPLICATE"
    HEAD_MOVED = "HEAD_MOVED"


@dataclass(frozen=True)
class AppendResult:
    status: AppendStatus
    head_seq: int
    existing: SignedEntry | None


class StoreWriteError(Exception):
    """The store is sure nothing was written."""


class StoreOutcomeUnknownError(Exception):
    """The store cannot tell whether the record was written (a lost answer)."""


class StoreReadError(Exception):
    """The store could not be read. ``partial`` holds the records received before the
    failure, in ``seq`` order from the ``from_seq`` asked for and without gaps; they are
    not verified (G06e: the ledger verifies them and keeps only what passes)."""

    def __init__(self, *args: object, partial: tuple[SignedEntry, ...] = ()) -> None:
        super().__init__(*args)
        self.partial = partial


class SpendLedgerStore(Protocol):
    def append_conditional(self, entry: SignedEntry, expected_head_seq: int) -> AppendResult: ...

    def read(self, from_seq: int) -> tuple[SignedEntry, ...]: ...


@runtime_checkable
class SpendingStopStore(Protocol):
    """G19: a store that keeps the spending stop itself (P1's folder), so that every
    ledger handle on it shares it, now and later. ``stop_spending`` keeps the first
    reason. A store without it leaves the stop to the handles of one start
    (``LedgerStart``)."""

    @property
    def spending_stopped(self) -> str | None: ...

    def stop_spending(self, reason: str) -> None: ...
