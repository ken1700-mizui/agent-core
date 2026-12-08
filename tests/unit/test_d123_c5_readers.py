"""D123 (W-C3a step 2; W62 D-4, owner O-2): C5's read-only readers for the
P1 reconstruction -- ``reservation``, ``ledger_entries`` and ``tables`` on a
``VerifiedJournalSnapshot``. They read what the product's path readers read
(the same verified readers of ``SqliteJournal``), only through the snapshot's
read transaction and allow-list; the allow-list itself is unchanged. Synthetic
only: a P1 journal of a synthetic run, its WAL-free image.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters import sqlite_journal as sj
from agent_core.adapters.sqlite_journal import SqliteJournal
from agent_core.types.errors import JournalClosedError
from support import e6_formal_world as fw
from support import e6_harness as harness
from support import e6_p1_journal as p1j


class _Clock:
    def now_ms(self) -> int:
        return 0


def _journal(tmp: Path) -> tuple[Path, bytes]:
    _, ev, _ = harness.population_run(tmp / "ds", dynamic=1)
    (snap,) = ev.p1_snapshots
    path = Path(snap.path)
    return path, fw.sqlite_image(path)


def _reservations(path: Path) -> list[str]:
    doc = json.loads(p1j.dump(path))
    found: set[str] = set()
    for table in doc["tables"].values():
        if "reservation_id" in table["columns"]:
            i = table["columns"].index("reservation_id")
            found.update(str(r[i]) for r in table["rows"] if r[i] is not None)
    return sorted(found)


def test_d123_c5_reservation_and_ledger_entries_are_the_path_readers(tmp_path: Path) -> None:
    path, image = _journal(tmp_path)
    ids = _reservations(path)
    assert ids
    by_path = SqliteJournal.open_read_only(path, clock=_Clock())
    try:
        with SqliteJournal.open_verified_bytes(image, max_bytes=len(image)) as snap:
            for rid in [*ids, "no-such-reservation"]:
                assert snap.reservation(rid) == by_path.reservation(rid)
                assert snap.ledger_entries(rid) == by_path.ledger_entries(rid)
            assert any(snap.ledger_entries(rid) for rid in ids)
    finally:
        by_path.close()


def test_d123_c5_tables_are_the_image_content(tmp_path: Path) -> None:
    path, image = _journal(tmp_path)
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        names = [
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        expected: dict[str, Any] = {
            n: (
                tuple(str(c[1]) for c in conn.execute(f'PRAGMA table_info("{n}")')),
                sorted(tuple(r) for r in conn.execute(f'SELECT * FROM "{n}"')),  # noqa: S608
            )
            for n in names
        }
        app = int(conn.execute("PRAGMA application_id").fetchone()[0])
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    finally:
        conn.close()
    with SqliteJournal.open_verified_bytes(image, max_bytes=len(image)) as snap:
        got = snap.tables()
    assert type(got) is sj.SnapshotTables
    assert (got.application_id, got.user_version) == (app, version)
    assert sorted(got.tables) == names
    assert {n: (c, sorted(r)) for n, (c, r) in got.tables.items()} == expected
    assert any(rows for _, rows in got.tables.values())


def test_d123_c5_the_new_readers_are_refused_once_closed(tmp_path: Path) -> None:
    _, image = _journal(tmp_path)
    snap = SqliteJournal.open_verified_bytes(image, max_bytes=len(image))
    snap.close()
    for read in (lambda: snap.reservation("r"), lambda: snap.ledger_entries("r"), snap.tables):
        with pytest.raises(JournalClosedError):
            read()


def test_d123_c5_the_allow_list_is_unchanged() -> None:
    """The readers add no permission: the pragmas and functions allowed are
    the D93 ones."""
    assert frozenset({"application_id", "user_version", "quick_check", "foreign_key_check"}) == (
        sj._SNAPSHOT_PRAGMAS
    )
    assert frozenset({"count", "like"}) == sj._SNAPSHOT_FUNCTIONS
