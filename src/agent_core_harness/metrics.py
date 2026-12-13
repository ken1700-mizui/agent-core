"""The metrics desk: numbers of the sent posts and a weekly report.

The numbers come from a port (a Fake in tests; reading a real platform would be an egress
call of its own, later). Only posts the log says were sent are measured.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

from agent_core_harness.publisher import PostLog


@dataclass(frozen=True)
class PostMetrics:
    impressions: int
    likes: int
    replies: int


class MetricsPort(Protocol):
    def fetch(self, account_id: str, call_id: str) -> PostMetrics: ...


@dataclass(frozen=True)
class AccountWeek:
    account_id: str
    posts: int
    impressions: int
    likes: int
    replies: int


@dataclass(frozen=True)
class WeeklyReport:
    week_start: str
    rows: tuple[AccountWeek, ...]

    def text(self) -> str:
        lines = [f"week of {self.week_start}"]
        for r in self.rows:
            lines.append(
                f"{r.account_id}: posts {r.posts}, impressions {r.impressions}, "
                f"likes {r.likes}, replies {r.replies}"
            )
        return "\n".join(lines) + "\n"


def weekly_report(
    log: PostLog, port: MetricsPort, *, week_start: date, account_ids: Iterable[str]
) -> WeeklyReport:
    days = {(week_start + timedelta(days=i)).isoformat() for i in range(7)}
    rows = []
    for account_id in sorted(set(account_ids)):
        sent = [
            r
            for r in log.records()
            if r.account_id == account_id and r.day in days and r.stage == "SENT"
        ]
        numbers = [port.fetch(account_id, r.call_id) for r in sent]
        rows.append(
            AccountWeek(
                account_id=account_id,
                posts=len(sent),
                impressions=sum(m.impressions for m in numbers),
                likes=sum(m.likes for m in numbers),
                replies=sum(m.replies for m in numbers),
            )
        )
    return WeeklyReport(week_start=week_start.isoformat(), rows=tuple(rows))
