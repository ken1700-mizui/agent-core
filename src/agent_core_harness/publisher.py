"""The publisher: every post goes out through the send entrance (G14), never around it.

Before the entrance is asked, the publisher checks the emergency stop, that the post is
of a known account and goes to that account's own destination and path with the body
the draft makes, the checker once more (an earlier post may now overlap), and the
account's daily limit (Agent Core's count, in the wall clock's UTC day). The entrance then
checks the ExactApproval, the Run, the ledger's hold, the SAG and the PEP's EgressCheck;
the send itself happens behind the PEP. A post whose outcome is not known (the entrance
raised) counts toward the limit, as a sent one does.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC
from typing import Protocol

from agent_core.runtime.send_entrance import CallOutcome, WallClock
from agent_core.safety.sag_checks import Label
from agent_core.types.safety import SignedApproval
from agent_core_harness.accounts import AccountBook
from agent_core_harness.approval import ApprovedPost
from agent_core_harness.checks import PostChecker
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.posts import JSON_TYPE, path_for, post_body
from agent_core_harness.stop import EmergencyStop

_COUNTED = frozenset({"SENT", "STARTED", "UNKNOWN"})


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
    account_id: str
    day: str
    call_id: str
    text: str
    stage: str


class PostLog:
    """What the publisher handed to the entrance and how it ended (in memory)."""

    def __init__(self) -> None:
        self._records: list[PostRecord] = []
        self._lock = threading.Lock()

    def add(self, record: PostRecord) -> None:
        with self._lock:
            self._records.append(record)

    def records(self) -> tuple[PostRecord, ...]:
        with self._lock:
            return tuple(self._records)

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


class Publisher:
    def __init__(
        self,
        *,
        book: AccountBook,
        checker: PostChecker,
        entrance: EntrancePort,
        log: PostLog,
        stop: EmergencyStop,
        wall: WallClock,
    ) -> None:
        self._book = book
        self._checker = checker
        self._entrance = entrance
        self._log = log
        self._stop = stop
        self._wall = wall
        self._lock = threading.Lock()

    def publish(self, run_id: str, post: ApprovedPost) -> CallOutcome:
        request, draft = post.request, post.draft
        with self._lock:
            self._stop.check()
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
            day = self._wall.now().astimezone(UTC).date().isoformat()
            if self._log.count(account.account_id, day) >= self._book.limit(account.account_id):
                raise HarnessRefusedError("DAILY_LIMIT")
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
            except BaseException:
                self._log.add(PostRecord(account.account_id, day, "", draft.text, "UNKNOWN"))
                raise
            self._log.add(
                PostRecord(account.account_id, day, outcome.call_id, draft.text, outcome.stage)
            )
            return outcome
