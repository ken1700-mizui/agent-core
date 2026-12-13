"""The account book: one entry per SNS account, owner-signed.

An account names its owner, brand, genre, daily limit (Agent Core's own limit, below any
platform limit), the AI label its posts carry, its approver (id and key id), its banned
words and the PEP destination its posts go to. The book takes an account and every change
of a limit only as a record signed by the owner, for this book and at the book's next
sequence number (a record cannot be replayed or moved to another book). The owner's key is
neither an approver's key nor P1's.

Each account has its own approver key and its own destination: no two accounts share
either, so an approval or a destination of one account is never valid for another.
"""

from __future__ import annotations

import json
import re
import threading
from enum import StrEnum
from typing import Annotated, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from agent_core.spend.types import Signature
from agent_core_harness.errors import HarnessRefusedError

BOOK_DOMAIN = b"agent-core/v1/sns/account-book\x00"


class Platform(StrEnum):
    THREADS = "threads"
    INSTAGRAM = "instagram"
    NOTE = "note"  # pasted by hand: no destination, nothing is sent


# Agent Core's own daily limits (the instruction: Threads 50 a day). Instagram's and
# note's are this skeleton's choice, not the design's (the design text was not received).
DEFAULT_DAILY_LIMIT: dict[Platform, int] = {
    Platform.THREADS: 50,
    Platform.INSTAGRAM: 25,
    Platform.NOTE: 1,
}
MAX_DAILY_LIMIT = 1000

_Id = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")]
_Text = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=200)]
_Limit = Annotated[int, Field(strict=True, ge=1, le=MAX_DAILY_LIMIT)]


class Verifier(Protocol):
    key_id: str

    def verify(self, message: bytes, signature: Signature) -> bool: ...


class Account(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    account_id: _Id
    platform: Platform
    owner: _Text
    brand: _Text
    genre: _Text
    daily_limit: _Limit
    ai_label: _Text
    approver_id: _Text
    approver_key_id: _Text
    destination_id: _Id | None
    banned_words: tuple[_Text, ...] = ()

    def model_post_init(self, _context: object) -> None:
        if (self.platform is Platform.NOTE) != (self.destination_id is None):
            raise ValueError("a note account has no destination; every other account has one")


def default_limit(platform: Platform) -> int:
    return DEFAULT_DAILY_LIMIT[platform]


def book_message(book_id: str, seq: int, kind: str, document: dict[str, object]) -> bytes:
    """What the owner signs for one record of the book."""
    text = json.dumps(
        {"book_id": book_id, "seq": seq, "kind": kind, "record": document},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return BOOK_DOMAIN + text.encode("ascii")


def account_document(account: Account) -> dict[str, object]:
    return account.model_dump(mode="json")


def limit_document(account_id: str, daily_limit: int) -> dict[str, object]:
    return {"account_id": account_id, "daily_limit": daily_limit}


_BOOK_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


class AccountBook:
    def __init__(
        self,
        *,
        book_id: str,
        owner_verifier: Verifier,
        p1_key_ids: frozenset[str] = frozenset(),
    ) -> None:
        if _BOOK_ID.fullmatch(book_id) is None:
            raise ValueError("book_id")
        if owner_verifier.key_id in p1_key_ids:
            raise ValueError("the owner's key is not P1's")
        self.book_id = book_id
        self._owner = owner_verifier
        self._p1_key_ids = p1_key_ids
        self._accounts: dict[str, Account] = {}
        self._approvers: dict[str, Verifier] = {}
        self._limits: dict[str, int] = {}
        self._records: list[tuple[int, str, dict[str, object], Signature]] = []
        self._lock = threading.Lock()

    @property
    def next_seq(self) -> int:
        return len(self._records) + 1

    @property
    def records(self) -> tuple[tuple[int, str, dict[str, object], Signature], ...]:
        return tuple(self._records)

    def _owner_signed(self, kind: str, document: dict[str, object], sig: Signature) -> None:
        if sig.key_id in self._p1_key_ids:
            raise HarnessRefusedError("OWNER_KEY_IS_P1")
        if sig.key_id != self._owner.key_id or not self._owner.verify(
            book_message(self.book_id, self.next_seq, kind, document), sig
        ):
            raise HarnessRefusedError("OWNER_SIGNATURE")

    def register(self, account: Account, *, approver: Verifier, owner_signature: Signature) -> None:
        """Take ``account`` with its approver's verifier, on the owner's signature."""
        document = account_document(account)
        with self._lock:
            self._owner_signed("ACCOUNT", document, owner_signature)
            if account.account_id in self._accounts:
                raise HarnessRefusedError("ACCOUNT_TAKEN")
            if approver.key_id != account.approver_key_id:
                raise HarnessRefusedError("APPROVER_KEY_MISMATCH")
            if approver.key_id == self._owner.key_id or approver.key_id in self._p1_key_ids:
                raise HarnessRefusedError("APPROVER_KEY_NOT_ITS_OWN")
            for other in self._accounts.values():
                if other.approver_key_id == account.approver_key_id:
                    raise HarnessRefusedError("APPROVER_KEY_SHARED")
                if account.destination_id is not None and (
                    other.destination_id == account.destination_id
                ):
                    raise HarnessRefusedError("DESTINATION_SHARED")
            self._records.append((self.next_seq, "ACCOUNT", document, owner_signature))
            self._accounts[account.account_id] = account
            self._approvers[account.account_id] = approver
            self._limits[account.account_id] = account.daily_limit

    def change_limit(
        self, account_id: str, daily_limit: int, *, owner_signature: Signature
    ) -> None:
        """A new daily limit for one account, on the owner's signature only."""
        if type(daily_limit) is not int or not 1 <= daily_limit <= MAX_DAILY_LIMIT:
            raise HarnessRefusedError("BAD_LIMIT")
        document = limit_document(account_id, daily_limit)
        with self._lock:
            if account_id not in self._accounts:
                raise HarnessRefusedError("UNKNOWN_ACCOUNT")
            self._owner_signed("LIMIT", document, owner_signature)
            self._records.append((self.next_seq, "LIMIT", document, owner_signature))
            self._limits[account_id] = daily_limit

    def account(self, account_id: str) -> Account:
        found = self._accounts.get(account_id)
        if found is None:
            raise HarnessRefusedError("UNKNOWN_ACCOUNT")
        return found

    def approver(self, account_id: str) -> Verifier:
        self.account(account_id)
        return self._approvers[account_id]

    def limit(self, account_id: str) -> int:
        self.account(account_id)
        return self._limits[account_id]

    def account_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._accounts))
