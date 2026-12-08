"""Errors of the Spend Ledger. Messages carry reason codes and ids only, never amounts
from outside or other input text."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent_core.spend.types import SignedEntry


class SpendLedgerError(Exception):
    """Base of every Spend Ledger error."""


class SpendRefusedError(SpendLedgerError):
    """A record breaks a ledger rule (E 34.2-34.4). Nothing was written."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SpendIntegrityError(SpendLedgerError):
    """The stored ledger fails its chain, a signature or a rule. Nothing in it is trusted."""

    def __init__(self, reason: str, seq: int) -> None:
        super().__init__(f"{reason} at seq {seq}")
        self.reason = reason
        self.seq = seq


class SpendConflictError(SpendLedgerError):
    """The idempotency key is already used by a record with a different body."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


class SpendStoreError(SpendLedgerError):
    """The record could not be confirmed in the store (E 34.5): the Run must not start.

    Reasons: ``WRITE_FAILED`` (the store says nothing was written), ``UNAVAILABLE``
    (the ledger cannot be read), ``NOT_CONFIRMED`` (the head kept moving),
    ``BAD_RESPONSE`` (the store answered a duplicate without the record),
    ``DUPLICATE_NOT_VERIFIED`` (the duplicate's record is not the key's record signed by
    P1), ``STORE_ERROR`` (the store raised an error outside its contract on append; the
    outcome is unknown)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SpendStopPendingError(SpendLedgerError):
    """The record ``entry`` is stored, but the month stop it owes could not be written
    (G06d). The owed stop already stops its month; ``write_owed_stops``, the same call
    again, the next write that owes stops or ``resume_month`` writes it later.

    Not a ``SpendStoreError``: the record must not be written again. Reasons:
    ``CHARGED_STOP_PENDING`` (a ``CHARGE``), ``HELD_STOP_PENDING`` (a
    ``HOLD_NEXT_MONTH``), ``SETTLED_STOP_PENDING`` (a ``HOLD_SETTLE``).
    ``store_reason`` is the reason of the ``SpendStoreError`` that stopped the stop's
    write (also the ``__cause__``). After ``HELD_STOP_PENDING`` the call is not sent
    (G06d part 4: an owed stop means a limit is exceeded)."""

    def __init__(self, reason: str, *, entry: SignedEntry, store_reason: str) -> None:
        super().__init__(f"{reason} ({store_reason})")
        self.reason = reason
        self.entry = entry
        self.store_reason = store_reason


class SpendHoldNotSendableError(SpendLedgerError):
    """The hold ``entry`` is written (a hold is a record, never refused), but its
    ``month`` is stopped, by a written stop or an owed one, whatever the cause: the call
    is not sent (G06d part 4, the owner's decision). Reason: ``HOLD_MONTH_STOPPED``.

    Not a ``SpendRefusedError`` (the hold is written) and not a ``SpendStopPendingError``
    (no stop is left to write). The same hold again gives the same answer while the
    month is stopped; after the owner's ``MONTH_RESUME`` it is answered with its record."""

    def __init__(self, reason: str, *, entry: SignedEntry, month: str) -> None:
        super().__init__(f"{reason} ({month})")
        self.reason = reason
        self.entry = entry
        self.month = month
