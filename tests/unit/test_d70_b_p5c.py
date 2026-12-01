"""D70-B (15D): P5-C -- "one liveness record, never appended; a journal
of the previous version can be opened" (``docs/design/phase-2/WP2-04_P5.md``
item C; D55 9.2).

The requirement has three separate parts, checked apart:

1. heartbeat overwrite -- one liveness file, overwritten each cycle:
   ``test_wp2_04_p5.py::test_item_c_one_liveness_record_overwritten``;
2. old journal compatibility -- a real Phase 1 (v3) journal opens with the
   same meaning: ``test_wp2_01_journal_v4.py::test_phase1_journals_open_with_the_same_meaning``;
3. the MONITOR against an old journal (this file): the P-5 deadline monitor
   runs its cycles on a real Phase 1 journal (``tests/fixtures/phase1_v3``,
   written by the Phase 1 code), keeps ONE liveness record outside the
   journal, never rewrites an old event, writes anything new as v4, changes
   no table of the journal, and the journal still verifies and reopens to
   the same state.

Synthetic keys and a manual clock only; no network, no real deadline."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.heartbeat_file import HeartbeatFile
from agent_core.runtime.monitor import DeadlineMonitor
from agent_core.safety.approval import OwnerApprovalChannel
from agent_core.types.monitor import MonitorConfig
from agent_core.types.safety import LedgerKeys, SecretKey
from support import builders as b
from support import identity_world as iw
from support import ledger_world as lw
from support import runtime_world as w

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "phase1_v3"
SCENARIOS = ("late", "recovery", "stop", "unknown")
CONFIG = MonitorConfig()


def _keys() -> LedgerKeys:
    """The synthetic keys the Phase 1 fixtures were written with."""

    def key(label: str) -> SecretKey:
        return SecretKey(hashlib.sha256(f"p7-identity-synthetic-{label}".encode()).digest())

    return LedgerKeys(owner=key("owner"), permit=key("permit"))


def _restore(name: str, tmp_path: Path) -> Path:
    path = tmp_path / name / "journal.db"
    path.parent.mkdir(parents=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript((FIXTURES / f"{name}.sql").read_text())
    finally:
        conn.close()
    return path


def _setup(path: Path) -> lw.Setup:
    keys = _keys()
    journal = lw.open_journal(path, lw.ManualClock(), keys)
    conn = sqlite3.connect(path)
    try:
        last = int(conn.execute("SELECT last_seq FROM owner_sequence").fetchone()[0])
    finally:
        conn.close()
    channel = OwnerApprovalChannel(keys.owner)
    return lw.Setup(
        path, journal, w.machine(journal), keys, lw.ManualClock(), channel, owner_seq=[last]
    )


def _query(path: Path, sql: str) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(path)
    try:
        return list(conn.execute(sql))
    finally:
        conn.close()


def _rows(path: Path) -> list[tuple[Any, ...]]:
    return _query(path, "SELECT * FROM events ORDER BY tenant_seq")


def _versions(path: Path) -> list[int]:
    return [
        json.loads(r[0])["schema_version"]
        for r in _query(path, "SELECT body FROM events ORDER BY tenant_seq")
    ]


@pytest.mark.parametrize("name", SCENARIOS)
def test_p5c_the_monitor_runs_on_an_old_journal(name: str, tmp_path: Path) -> None:
    path = _restore(name, tmp_path)
    old_rows = _rows(path)
    tables = _query(path, "SELECT name, sql FROM sqlite_master ORDER BY name")
    assert set(_versions(path)) <= {1, 3}  # really the previous format
    st = _setup(path)
    beats = tmp_path / "beats"
    beats.mkdir()
    store = HeartbeatFile(beats / "heartbeat", st.keys.owner)
    monitor = DeadlineMonitor(iw.deps(st), CONFIG, store)
    for _ in range(3):
        monitor.cycle()
    live = iw.semantic(st.sm.state)
    head = st.journal.head(b.TENANT)
    st.journal.close()

    # 1. one liveness record, overwritten, outside the journal
    assert [p.name for p in beats.iterdir()] == ["heartbeat"]
    beat, authentic = store.read()
    assert authentic
    assert beat is not None
    assert beat.cycle == 3
    # 3. the old events keep their bytes; anything new is v4; no table changed
    rows = _rows(path)
    assert rows[: len(old_rows)] == old_rows
    assert set(_versions(path)[len(old_rows) :]) <= {4}
    assert _query(path, "SELECT name, sql FROM sqlite_master ORDER BY name") == tables
    # ... and the journal still verifies and reopens to the same state
    again = _setup(path)
    try:
        assert again.journal.verify_tenant(b.TENANT) == head
        assert iw.semantic(again.sm.state) == live
    finally:
        again.journal.close()
