"""Errors of the Spend Ledger. Messages carry reason codes and ids only, never amounts
from outside or other input text."""

from __future__ import annotations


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
