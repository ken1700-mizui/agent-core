"""The account book: one entry per SNS account, owner-signed.

An account names its owner, brand, genre, daily limit (Agent Core's own limit, below any
platform limit), the AI label its posts carry, its approver (id and key id), its banned
words and the PEP destination its posts go to. The book takes an account and every change
of a limit only as a record signed by the owner, for this book and at the book's next
sequence number (a record cannot be replayed or moved to another book). The owner's key is
neither an approver's key nor P1's.

S3 (P140 note 1): the book's owner key is not the ledger owner's key either: the same key
id, or the same key bytes (``fingerprint``), is refused when the book is made, and an
approver key may not be the ledger owner's. This only keeps the two keys apart in the
harness's wiring; the real separation (the owner's passkey, and the entrance checking
which key signed what) is a change of the passkey and the entrance's checks, after the
decision on the keys.

S3 (P140 low 2): a stop holds in memory before its record is kept: ``stop`` checks the
record, holds the stop (``stopped`` answers it at once), runs ``before_write`` (the Runs
are finished), then keeps the record. A record that cannot be kept leaves the stop held
(the folder stops too) until the harness is made anew.

S4 (the first genre, practical AI tips): an account may be a tip account (each post needs
the record of its check, old after ``verify_days``), adds hype words, PR marks,
promotional query names and domains to the harness's lists, and a Threads account may
lead to a note account's paid articles at a rate (``note_guide_percent``). The AI label
has three default choices; the owner picks one with a LABEL record (one of the choices
only), and until then ``ai_label`` is empty.

S5 (P141): two more owner-signed records. ``PAIR`` records a free tip and its paid
article (``tips.pair_id`` of the two accounts and the title; a Threads account and the
note account it names, of the same owner); only a recorded pair is sent. ``PRICE`` sets
the price of a recorded pair's paid article (a whole number of yen, 1 to
``tips.MAX_PRICE_YEN``; a later record replaces it): a note page shows only this price.
An AI label choice and the picked label have at least ``tips.MIN_LABEL_CHARS`` visible
characters (at ``ACCOUNT`` and again at ``LABEL``).

Each account has its own approver key and its own destination: no two accounts share
either, so an approval or a destination of one account is never valid for another.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from agent_core.spend.types import Signature
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.store import Journal, MemoryJournal, keep
from agent_core_harness.tips import (
    AI_LABEL_CHOICES,
    DEFAULT_VERIFY_DAYS,
    MAX_PRICE_YEN,
    MAX_VERIFY_DAYS,
    MIN_LABEL_CHARS,
    label_ok,
    pair_id,
)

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
_Label = Annotated[str, StringConstraints(strict=True, max_length=200)]
_Days = Annotated[int, Field(strict=True, ge=1, le=MAX_VERIFY_DAYS)]
_Percent = Annotated[int, Field(strict=True, ge=0, le=100)]


class Verifier(Protocol):
    key_id: str

    def verify(self, message: bytes, signature: Signature) -> bool: ...


class OwnerVerifier(Verifier, Protocol):
    """S3: an owner's verifier also names its key bytes by a fingerprint (a hash over a
    domain and the key; never the key)."""

    @property
    def fingerprint(self) -> str: ...


class Account(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    account_id: _Id
    platform: Platform
    owner: _Text
    brand: _Text
    genre: _Text
    daily_limit: _Limit
    approver_id: _Text
    approver_key_id: _Text
    destination_id: _Id | None
    # S4: empty until the owner picks one of ``ai_label_choices`` (a LABEL record); while
    # empty, a post may carry any of the choices and the approval screen warns
    ai_label: _Label = ""
    banned_words: tuple[_Text, ...] = ()
    # S4: the first genre, practical AI tips (see ``tips``)
    ai_label_choices: tuple[_Text, ...] = AI_LABEL_CHOICES
    tips: bool = False  # each post needs the record of its check
    verify_days: _Days = DEFAULT_VERIFY_DAYS
    hype_words: tuple[_Text, ...] = ()
    pr_marks: tuple[_Text, ...] = ()
    promo_queries: tuple[_Text, ...] = ()
    promo_domains: tuple[_Text, ...] = ()
    note_account_id: _Id | None = None  # a Threads account's paid articles
    note_url: _Text | None = None
    note_guide_percent: _Percent = 0

    def model_post_init(self, _context: object) -> None:
        if (self.platform is Platform.NOTE) != (self.destination_id is None):
            raise ValueError("a note account has no destination; every other account has one")
        if not self.ai_label_choices:
            raise ValueError("an account has at least one AI label choice")
        # S5: a label a post must carry has enough characters to be seen
        if not all(label_ok(c) for c in self.ai_label_choices) or (
            self.ai_label and not label_ok(self.ai_label)
        ):
            raise ValueError(f"an AI label has at least {MIN_LABEL_CHARS} visible characters")
        if self.note_account_id is not None and self.platform is not Platform.THREADS:
            raise ValueError("only a Threads account leads to note articles")

    def labels(self) -> tuple[str, ...]:
        """The AI labels a post may carry: the picked one, or any choice until one is."""
        return (self.ai_label,) if self.ai_label else self.ai_label_choices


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


def label_document(account_id: str, ai_label: str) -> dict[str, object]:
    """S4: the owner's pick of an account's AI label (one of its choices)."""
    return {"account_id": account_id, "ai_label": ai_label}


def pair_document(
    pair: str, free_account_id: str, paid_account_id: str, title: str
) -> dict[str, object]:
    """S5: the owner's record of a free tip and its paid article."""
    return {
        "pair_id": pair,
        "free_account_id": free_account_id,
        "paid_account_id": paid_account_id,
        "title": title,
    }


def price_document(account_id: str, pair: str, yen: object) -> dict[str, object]:
    """S5: the owner's price of a recorded pair's paid article."""
    return {"account_id": account_id, "pair_id": pair, "yen": yen}


@dataclass(frozen=True)
class RecordedPair:
    pair_id: str
    free_account_id: str
    paid_account_id: str
    title: str


ALL = "ALL"  # S2: the scope of a stop of the whole harness


def stop_document(scope: str, reason: str) -> dict[str, object]:
    return {"scope": scope, "reason": reason}


def resume_document(scope: str) -> dict[str, object]:
    return {"scope": scope}


_BOOK_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


class AccountBook:
    """The book (see the module text). Its records are kept in ``journal`` (S2: the
    harness's folder) before they take effect, and read back when the book is made: each
    is checked again (the owner's signature at its sequence number, the same rules).
    ``approvers`` names the approver verifiers by key id for the accounts read back."""

    def __init__(
        self,
        *,
        book_id: str,
        owner_verifier: OwnerVerifier,
        ledger_owner: OwnerVerifier,
        p1_key_ids: frozenset[str] = frozenset(),
        journal: Journal | None = None,
        approvers: Mapping[str, Verifier] | None = None,
    ) -> None:
        if _BOOK_ID.fullmatch(book_id) is None:
            raise ValueError("book_id")
        if owner_verifier.key_id in p1_key_ids:
            raise ValueError("the owner's key is not P1's")
        if owner_verifier.key_id == ledger_owner.key_id or (
            owner_verifier.fingerprint == ledger_owner.fingerprint
        ):
            raise ValueError("the book's owner key is not the ledger owner's")
        self.book_id = book_id
        self._owner = owner_verifier
        self._ledger_owner_key_id = ledger_owner.key_id
        self._p1_key_ids = p1_key_ids
        self._journal: Journal = journal if journal is not None else MemoryJournal()
        self._known: dict[str, Verifier] = dict(approvers or {})
        self._accounts: dict[str, Account] = {}
        self._approvers: dict[str, Verifier] = {}
        self._limits: dict[str, int] = {}
        self._stops: dict[str, str] = {}
        self._held: dict[str, str] = {}  # S3: stops held whose records are not kept yet
        self._pairs: dict[str, RecordedPair] = {}  # S5
        self._prices: dict[tuple[str, str], int] = {}  # S5
        self._records: list[tuple[int, str, dict[str, object], Signature]] = []
        self._lock = threading.Lock()
        for record in self._journal.records():
            self._replay(record)

    @property
    def owner_key_id(self) -> str:
        return self._owner.key_id

    @property
    def next_seq(self) -> int:
        return len(self._records) + 1

    @property
    def records(self) -> tuple[tuple[int, str, dict[str, object], Signature], ...]:
        return tuple(self._records)

    # ---------------------------------------------------------------- changes

    def register(self, account: Account, *, approver: Verifier, owner_signature: Signature) -> None:
        """Take ``account`` with its approver's verifier, on the owner's signature."""
        with self._lock:
            self._known_live()
            self._change("ACCOUNT", account_document(account), owner_signature, approver)

    def change_limit(
        self, account_id: str, daily_limit: int, *, owner_signature: Signature
    ) -> None:
        """A new daily limit for one account, on the owner's signature only."""
        with self._lock:
            self._known_live()
            self._change("LIMIT", limit_document(account_id, daily_limit), owner_signature)

    def choose_label(self, account_id: str, ai_label: str, *, owner_signature: Signature) -> None:
        """S4: the owner picks the AI label of one account from its choices."""
        with self._lock:
            self._known_live()
            self._change("LABEL", label_document(account_id, ai_label), owner_signature)

    def record_pair(self, document: dict[str, object], *, owner_signature: Signature) -> None:
        """S5: record a free tip and its paid article, on the owner's signature only."""
        with self._lock:
            self._known_live()
            self._change("PAIR", dict(document), owner_signature)

    def set_price(self, document: dict[str, object], *, owner_signature: Signature) -> None:
        """S5: the price of a recorded pair's paid article, on the owner's signature only."""
        with self._lock:
            self._known_live()
            self._change("PRICE", dict(document), owner_signature)

    def stop(
        self,
        scope: str,
        reason: str,
        *,
        owner_signature: Signature,
        before_write: Callable[[], None] | None = None,
    ) -> None:
        """S2: stop one account (``scope`` its id) or the whole harness (``ALL``), on the
        owner's signature only. S3: the checked stop holds in memory first, then
        ``before_write`` runs, then its record is kept (also when ``before_write``
        raised); a record that cannot be kept leaves the stop held."""
        with self._lock:
            self._known_live()
            document = stop_document(scope, reason)
            seq = self.next_seq
            apply = self._check("STOP", seq, document, owner_signature, None)
            self._held[scope] = reason
            try:
                if before_write is not None:
                    before_write()
            finally:
                self._keep("STOP", seq, document, owner_signature, apply)
                del self._held[scope]

    def resume(self, scope: str, *, owner_signature: Signature) -> None:
        """S2: lift a stop, on the owner's signature only."""
        with self._lock:
            self._known_live()
            self._change("RESUME", resume_document(scope), owner_signature)

    def _known_live(self) -> None:
        if self._journal.stopped is not None:
            raise HarnessRefusedError("STORE_STOPPED")

    def _change(
        self,
        kind: str,
        document: dict[str, object],
        sig: Signature,
        approver: Verifier | None = None,
    ) -> None:
        seq = self.next_seq
        apply = self._check(kind, seq, document, sig, approver)
        self._keep(kind, seq, document, sig, apply)

    def _keep(
        self,
        kind: str,
        seq: int,
        document: dict[str, object],
        sig: Signature,
        apply: Callable[[], None],
    ) -> None:
        record = {
            "kind": kind,
            "seq": seq,
            "document": document,
            "signature": {"key_id": sig.key_id, "value": sig.value},
        }
        keep(self._journal, record)  # before it takes effect
        apply()
        self._records.append((seq, kind, document, sig))

    def _replay(self, record: dict[str, object]) -> None:
        try:
            kind, seq, document = record["kind"], record["seq"], record["document"]
            raw = record["signature"]
            if not isinstance(raw, dict) or not isinstance(document, dict):
                raise TypeError("record")
            sig = Signature(key_id=raw["key_id"], value=raw["value"])
        except (KeyError, TypeError, ValueError):
            raise HarnessRefusedError("BOOK_RECORD_BROKEN") from None
        if seq != self.next_seq or not isinstance(kind, str):
            raise HarnessRefusedError("BOOK_RECORD_BROKEN")
        approver = None
        if kind == "ACCOUNT":
            approver = self._known.get(str(document.get("approver_key_id")))
            if approver is None:
                raise HarnessRefusedError("APPROVER_UNKNOWN")
        self._check(kind, seq, document, sig, approver)()
        self._records.append((seq, kind, document, sig))

    # ---------------------------------------------------------------- the rules

    def _owner_signed(
        self, kind: str, seq: int, document: dict[str, object], sig: Signature
    ) -> None:
        if sig.key_id in self._p1_key_ids:
            raise HarnessRefusedError("OWNER_KEY_IS_P1")
        if sig.key_id != self._owner.key_id or not self._owner.verify(
            book_message(self.book_id, seq, kind, document), sig
        ):
            raise HarnessRefusedError("OWNER_SIGNATURE")

    def _check(
        self,
        kind: str,
        seq: int,
        document: dict[str, object],
        sig: Signature,
        approver: Verifier | None,
    ) -> Callable[[], None]:
        """Check one record; return what applies it."""
        if kind == "ACCOUNT":
            return self._check_account(seq, document, sig, approver)
        if kind == "LIMIT":
            return self._check_limit(seq, document, sig)
        if kind == "LABEL":
            return self._check_label(seq, document, sig)
        if kind == "PAIR":
            return self._check_pair(seq, document, sig)
        if kind == "PRICE":
            return self._check_price(seq, document, sig)
        if kind in ("STOP", "RESUME"):
            return self._check_stop(kind, seq, document, sig)
        raise HarnessRefusedError("BOOK_RECORD_BROKEN")

    def _check_account(
        self, seq: int, document: dict[str, object], sig: Signature, approver: Verifier | None
    ) -> Callable[[], None]:
        try:
            account = Account.model_validate_json(json.dumps(document))
        except ValueError:
            raise HarnessRefusedError("BAD_ACCOUNT") from None
        self._owner_signed("ACCOUNT", seq, document, sig)
        if approver is None:
            raise HarnessRefusedError("APPROVER_UNKNOWN")
        if account.account_id in self._accounts:
            raise HarnessRefusedError("ACCOUNT_TAKEN")
        if approver.key_id != account.approver_key_id:
            raise HarnessRefusedError("APPROVER_KEY_MISMATCH")
        if approver.key_id in (self._owner.key_id, self._ledger_owner_key_id) or (
            approver.key_id in self._p1_key_ids
        ):
            raise HarnessRefusedError("APPROVER_KEY_NOT_ITS_OWN")
        for other in self._accounts.values():
            if other.approver_key_id == account.approver_key_id:
                raise HarnessRefusedError("APPROVER_KEY_SHARED")
            if account.destination_id is not None and (
                other.destination_id == account.destination_id
            ):
                raise HarnessRefusedError("DESTINATION_SHARED")

        def apply() -> None:
            self._accounts[account.account_id] = account
            self._approvers[account.account_id] = approver
            self._known[approver.key_id] = approver
            self._limits[account.account_id] = account.daily_limit

        return apply

    def _check_limit(
        self, seq: int, document: dict[str, object], sig: Signature
    ) -> Callable[[], None]:
        account_id, daily_limit = document.get("account_id"), document.get("daily_limit")
        if set(document) != {"account_id", "daily_limit"} or not isinstance(account_id, str):
            raise HarnessRefusedError("BAD_LIMIT")
        if type(daily_limit) is not int or not 1 <= daily_limit <= MAX_DAILY_LIMIT:
            raise HarnessRefusedError("BAD_LIMIT")
        if account_id not in self._accounts:
            raise HarnessRefusedError("UNKNOWN_ACCOUNT")
        self._owner_signed("LIMIT", seq, document, sig)

        def apply() -> None:
            self._limits[account_id] = daily_limit

        return apply

    def _check_label(
        self, seq: int, document: dict[str, object], sig: Signature
    ) -> Callable[[], None]:
        account_id, ai_label = document.get("account_id"), document.get("ai_label")
        if set(document) != {"account_id", "ai_label"} or not isinstance(account_id, str):
            raise HarnessRefusedError("BAD_LABEL")
        found = self._accounts.get(account_id)
        if found is None:
            raise HarnessRefusedError("UNKNOWN_ACCOUNT")
        if not isinstance(ai_label, str) or ai_label not in found.ai_label_choices:
            raise HarnessRefusedError("BAD_LABEL")
        if not label_ok(ai_label):  # S5: on its own, whatever the choices hold
            raise HarnessRefusedError("BAD_LABEL")
        self._owner_signed("LABEL", seq, document, sig)

        def apply() -> None:
            self._accounts[account_id] = found.model_copy(update={"ai_label": ai_label})

        return apply

    def _check_pair(
        self, seq: int, document: dict[str, object], sig: Signature
    ) -> Callable[[], None]:
        keys = {"pair_id", "free_account_id", "paid_account_id", "title"}
        values = [document.get(k) for k in ("pair_id", "free_account_id", "paid_account_id")]
        title = document.get("title")
        if set(document) != keys or not all(isinstance(v, str) for v in (*values, title)):
            raise HarnessRefusedError("BAD_PAIR")
        pair, free_id, paid_id = (str(v) for v in values)
        if not isinstance(title, str) or not title.strip() or len(title) > 200:
            raise HarnessRefusedError("BAD_PAIR")
        free, paid = self._accounts.get(free_id), self._accounts.get(paid_id)
        if free is None or paid is None:
            raise HarnessRefusedError("UNKNOWN_ACCOUNT")
        if (
            free.platform is not Platform.THREADS
            or paid.platform is not Platform.NOTE
            or free.note_account_id != paid.account_id
            or free.owner != paid.owner
            or pair != pair_id(free_id, paid_id, title)
        ):
            raise HarnessRefusedError("BAD_PAIR")
        if pair in self._pairs:
            raise HarnessRefusedError("PAIR_TAKEN")
        self._owner_signed("PAIR", seq, document, sig)

        def apply() -> None:
            self._pairs[pair] = RecordedPair(pair, free_id, paid_id, title)

        return apply

    def _check_price(
        self, seq: int, document: dict[str, object], sig: Signature
    ) -> Callable[[], None]:
        account_id, pair, yen = (document.get(k) for k in ("account_id", "pair_id", "yen"))
        if set(document) != {"account_id", "pair_id", "yen"}:
            raise HarnessRefusedError("BAD_PRICE")
        if not isinstance(account_id, str) or not isinstance(pair, str):
            raise HarnessRefusedError("BAD_PRICE")
        if type(yen) is not int or not 1 <= yen <= MAX_PRICE_YEN:
            raise HarnessRefusedError("BAD_PRICE")
        found = self._accounts.get(account_id)
        if found is None:
            raise HarnessRefusedError("UNKNOWN_ACCOUNT")
        if found.platform is not Platform.NOTE:
            raise HarnessRefusedError("BAD_PRICE")
        recorded = self._pairs.get(pair)
        if recorded is None or recorded.paid_account_id != account_id:
            raise HarnessRefusedError("UNKNOWN_PAIR")
        self._owner_signed("PRICE", seq, document, sig)

        def apply() -> None:
            self._prices[(account_id, pair)] = yen

        return apply

    def _check_stop(
        self, kind: str, seq: int, document: dict[str, object], sig: Signature
    ) -> Callable[[], None]:
        scope = document.get("scope")
        if not isinstance(scope, str):
            raise HarnessRefusedError("BAD_SCOPE")
        if scope != ALL and scope not in self._accounts:
            raise HarnessRefusedError("UNKNOWN_ACCOUNT")
        if kind == "STOP":
            reason = document.get("reason")
            if set(document) != {"scope", "reason"} or not isinstance(reason, str):
                raise HarnessRefusedError("BAD_STOP")
            if not 1 <= len(reason) <= 200:
                raise HarnessRefusedError("BAD_STOP")
            if scope in self._stops or scope in self._held:
                raise HarnessRefusedError("ALREADY_STOPPED")
        else:
            if set(document) != {"scope"}:
                raise HarnessRefusedError("BAD_STOP")
            if scope not in self._stops:
                raise HarnessRefusedError("NOT_STOPPED")
        self._owner_signed(kind, seq, document, sig)

        def apply() -> None:
            if kind == "STOP":
                self._stops[scope] = str(document["reason"])
            else:
                del self._stops[scope]

        return apply

    # ---------------------------------------------------------------- reads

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

    def pair(self, pair: str) -> RecordedPair | None:
        """S5: the owner's record of ``pair``, or None."""
        return self._pairs.get(pair)

    def price(self, account_id: str, pair: str) -> int | None:
        """S5: the owner's price of ``pair``'s paid article, or None."""
        return self._prices.get((account_id, pair))

    def account_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._accounts))

    def stopped(self, account_id: str | None = None) -> str | None:
        """Why the whole harness, or else ``account_id``, is stopped; None when neither.
        S3: a stop held whose record is not kept (yet, or at all) counts."""
        for stops in (self._stops, self._held):
            if ALL in stops:
                return stops[ALL]
        if account_id is None:
            return None
        return self._stops.get(account_id) or self._held.get(account_id)

    @property
    def store_stopped(self) -> str | None:
        return self._journal.stopped
