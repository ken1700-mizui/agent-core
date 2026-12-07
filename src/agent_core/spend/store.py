"""The store behind the Spend Ledger (E 34.3, E 41).

The store keeps the records in ``seq`` order and offers exactly two operations,
the ones the ledger admin channel carries (E 41):

- ``append_conditional(entry, expected_head_seq)``: stores the entry only when the
  head is still ``expected_head_seq`` and no record has the entry's idempotency
  key. A key already used returns ``DUPLICATE`` with the stored record.
- ``read(from_seq)``: the records from ``from_seq`` on.

A store that cannot append conditionally is not used as the independent ledger
(E 34.3). Which external store has the property is not verified (EXT).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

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
    """The store could not be read."""


class SpendLedgerStore(Protocol):
    def append_conditional(self, entry: SignedEntry, expected_head_seq: int) -> AppendResult: ...

    def read(self, from_seq: int) -> tuple[SignedEntry, ...]: ...
