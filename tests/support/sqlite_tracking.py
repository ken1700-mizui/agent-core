"""D78 (D77-02): direct verification that SQLite connections are closed.

Python 3.12 closes a dropped ``sqlite3.Connection`` silently when it is
collected; only Python 3.13 reports it as a ResourceWarning. A warning is
therefore no evidence either way here. This tracker records every
connection ``sqlite3.connect`` returns while it is active and keeps a
STRONG reference to each, so a connection is never collected (and so never
closed implicitly) before it is checked: a connection reported open was
not closed by the code under test. Synthetic tests only.
"""

from __future__ import annotations

import sqlite3
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ConnectionTracker:
    opened: list[tuple[sqlite3.Connection, str]] = field(default_factory=list)

    def still_open(self) -> list[str]:
        """The creation site of every tracked connection still open."""
        out: list[str] = []
        for conn, where in self.opened:
            try:
                conn.execute("select 1").close()
            except sqlite3.ProgrammingError:  # closed: the only expected refusal
                continue
            out.append(where)
        return out

    def close_all(self) -> None:
        """Teardown of the TRACKER only (after the check): nothing leaks
        out of a failing test."""
        for conn, _ in self.opened:
            conn.close()


@contextmanager
def tracked_connections() -> Iterator[ConnectionTracker]:
    tracker = ConnectionTracker()
    real = sqlite3.connect

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        conn: sqlite3.Connection = real(*args, **kwargs)
        site = traceback.extract_stack(limit=6)[:-1]
        tracker.opened.append(
            (conn, " <- ".join(f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno}" for f in site))
        )
        return conn

    sqlite3.connect = connect  # type: ignore[assignment]
    try:
        yield tracker
    finally:
        sqlite3.connect = real
