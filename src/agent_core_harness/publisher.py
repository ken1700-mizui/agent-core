"""The publisher: every post goes out through the send entrance (G14), never around it.

Before the entrance is asked, the publisher checks the stops (S2: the whole harness, the
account, the folder), that the post is of a known account and goes to that account's own
destination and path with the body the draft makes, the checker once more (an earlier
post may now overlap), that the account has an open post Run, and the account's daily
limit (Agent Core's count, in the wall clock's UTC day). The entrance then checks the
ExactApproval, the Run, the ledger's hold, the SAG and the PEP's EgressCheck; the send
itself happens behind the PEP.

S2: the post log is kept in the harness's folder. A ``STARTED`` record is kept before
the entrance is asked (nothing is sent when it cannot be kept) and the outcome after; a
post's last record decides its stage, and ``SENT``, ``STARTED`` and ``UNKNOWN`` count
toward the limit. So a post whose process ended in the middle counts after the restart.
S3: an answer after a send attempt that cannot say nothing was sent is kept as
``UNKNOWN`` (``_kept``).
S5 (P141 note 3): a post of a pair goes only when the pair is the owner's ``PAIR`` record
of this account and the note account it leads to (``PAIR_UNKNOWN`` otherwise); the
checker, run again here, checks the guide's target and rate against the post log.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC
from typing import Any, Protocol

from agent_core.runtime.send_entrance import CallOutcome, WallClock
from agent_core.safety.sag_checks import Label
from agent_core.types.safety import SignedApproval
from agent_core_harness.accounts import AccountBook
from agent_core_harness.approval import ApprovedPost
from agent_core_harness.checks import PostChecker
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.posts import JSON_TYPE, path_for, post_body
from agent_core_harness.stop import SnsRuns, SnsStop
from agent_core_harness.store import Journal, MemoryJournal, keep

_COUNTED = frozenset({"SENT", "STARTED", "UNKNOWN"})


def _kept(outcome: CallOutcome) -> str:
    """S3 (P140 low 1): the stage kept for an entrance answer. An answer after a send
    attempt that cannot say nothing was sent (a write that failed after bytes left: stage
    ``GATE``) is ``UNKNOWN``: it may have been posted, so it counts."""
    attempt = outcome.attempt
    if outcome.stage in ("SENT", "STARTED") or attempt is None or attempt.nothing_sent:
        return outcome.stage
    return "UNKNOWN"


class EntrancePort(Protocol):
    def call(
        self,
        run_id: str,
        signed: SignedApproval,
        *,
        destination_id: str,
        method: str,
        path: str,
        body: bytes,
        labels: frozenset[Label],
        max_cost: int,
        content_type: str | None = None,
    ) -> CallOutcome: ...


@dataclass(frozen=True)
class PostRecord:
    post_id: str
    account_id: str
    day: str
    call_id: str
    text: str
    stage: str


class PostLog:
    """What the publisher handed to the entrance and how it ended, kept in ``journal``
    (S2: the harness's folder). ``records`` gives each post's last record."""

    def __init__(self, journal: Journal | None = None) -> None:
        self._journal: Journal = journal if journal is not None else MemoryJournal()
        self._lock = threading.Lock()
        self._last: dict[str, PostRecord] = {}
        for raw in self._journal.records():
            record = _record_of(raw)
            self._last[record.post_id] = record

    @property
    def stopped(self) -> str | None:
        return self._journal.stopped

    def add(self, record: PostRecord) -> None:
        """Keep ``record`` (``HarnessRefusedError`` ``STORE_*`` when it cannot be)."""
        with self._lock:
            keep(self._journal, {"kind": "POST", **record.__dict__})
            self._last[record.post_id] = record

    def counted(self, post_id: str) -> bool:
        """Whether ``post_id``'s last record counts (sent, started or unknown)."""
        with self._lock:
            last = self._last.get(post_id)
        return last is not None and last.stage in _COUNTED

    def raw(self) -> tuple[dict[str, Any], ...]:
        return self._journal.records()

    def records(self) -> tuple[PostRecord, ...]:
        with self._lock:
            return tuple(self._last.values())

    def count(self, account_id: str, day: str) -> int:
        return sum(
            1
            for r in self.records()
            if r.account_id == account_id and r.day == day and r.stage in _COUNTED
        )

    def texts(self, account_id: str) -> tuple[str, ...]:
        return tuple(
            r.text for r in self.records() if r.account_id == account_id and r.stage in _COUNTED
        )


def _record_of(raw: dict[str, Any]) -> PostRecord:
    fields = ("post_id", "account_id", "day", "call_id", "text", "stage")
    if set(raw) != {"kind", *fields} or raw["kind"] != "POST":
        raise HarnessRefusedError("POST_RECORD_BROKEN")
    if not all(isinstance(raw[f], str) for f in fields):
        raise HarnessRefusedError("POST_RECORD_BROKEN")
    return PostRecord(**{f: raw[f] for f in fields})


class Publisher:
    def __init__(
        self,
        *,
        book: AccountBook,
        checker: PostChecker,
        entrance: EntrancePort,
        log: PostLog,
        stop: SnsStop,
        runs: SnsRuns,
        wall: WallClock,
    ) -> None:
        self._book = book
        self._checker = checker
        self._entrance = entrance
        self._log = log
        self._stop = stop
        self._runs = runs
        self._wall = wall
        self._lock = threading.Lock()

    def day(self) -> str:
        return self._wall.now().astimezone(UTC).date().isoformat()

    def publish(self, post: ApprovedPost) -> CallOutcome:
        request, draft = post.request, post.draft
        with self._lock:
            self._stop.check(request.account_id)
            account = self._book.account(request.account_id)
            if draft.account_id != account.account_id:
                raise HarnessRefusedError("ACCOUNT_MISMATCH")
            if account.destination_id is None or request.destination_id != account.destination_id:
                raise HarnessRefusedError("DESTINATION_MISMATCH")
            if request.path != path_for(account):
                raise HarnessRefusedError("PATH_MISMATCH")
            if request.body != post_body(account, draft):
                raise HarnessRefusedError("BODY_MISMATCH")
            self._checker.require(draft)
            if draft.pair_id is not None:  # S5: only the owner's recorded pair
                recorded = self._book.pair(draft.pair_id)
                if (
                    recorded is None
                    or recorded.free_account_id != account.account_id
                    or recorded.paid_account_id != account.note_account_id
                ):
                    raise HarnessRefusedError("PAIR_UNKNOWN")
            post_id = str(post.signed.approval.approval_id)
            if self._log.counted(post_id):  # a refused attempt may be tried again
                raise HarnessRefusedError("ALREADY_POSTED")
            run_id = self._runs.post_run(account.account_id)
            if run_id is None:
                raise HarnessRefusedError("NO_RUN")
            day = self.day()
            if self._log.count(account.account_id, day) >= self._book.limit(account.account_id):
                raise HarnessRefusedError("DAILY_LIMIT")
            record = PostRecord(post_id, account.account_id, day, "", draft.text, "STARTED")
            self._log.add(record)  # before the entrance is asked
            try:
                outcome = self._entrance.call(
                    run_id,
                    post.signed,
                    destination_id=request.destination_id,
                    method="POST",
                    path=request.path,
                    body=request.body,
                    content_type=JSON_TYPE,
                    labels=frozenset({Label.PUBLIC}),
                    max_cost=request.max_cost,
                )
            except BaseException as exc:
                try:
                    self._log.add(PostRecord(**{**record.__dict__, "stage": "UNKNOWN"}))
                except HarnessRefusedError as kept:  # STARTED stands and counts
                    exc.add_note(f"post log: {kept.reason}")
                raise
            self._log.add(
                PostRecord(
                    **{**record.__dict__, "call_id": outcome.call_id, "stage": _kept(outcome)}
                )
            )
            return outcome
