"""D93-E (C5, OD-87-6, OD-87-8): verified SQLite journal snapshot consumption.

``SqliteJournal.open_verified_bytes(data, *, max_bytes)`` consumes ONE
single-database SQLite image already held in memory and returns a
``VerifiedJournalSnapshot``: a dedicated in-memory connection (SQLite's
deserialize), the same whole-journal verification as ``open_read_only``
(schema, SQLite's checks, every tenant chain, the ledger's agreement), and
only the verified readers (``read_tenant``, ``read_run``, ``head``,
``verify_tenant``). It is isolated: no producer file, no path, no lock, no
authority, no operational consumer.

Accepted format (checked on the bytes before SQLite sees them): an SQLite
3 image in rollback-journal format (header bytes 18 and 19 equal 1), a
supported page size, a length that is a whole number of pages equal to
the header's valid page count, schema format 4, UTF-8, the journal's
application id and schema version, at most ``max_bytes`` bytes. A WAL-mode
image (bytes 18/19 equal 2) is refused: it is what copying a WAL database's
main file gives, and its committed WAL content may be missing.

What the consumer can NOT know: how the bytes were collected. A
consistent, standalone image of an OLDER committed state (rows committed
later omitted) is indistinguishable from a current one; binding the
snapshot to an expected head or digest is the trusted acquirer's and the
authority's job (C6), not C5's.

The snapshot generators used here are SYNTHETIC test fixtures that
establish the prerequisites (``VACUUM INTO`` and the online backup followed
by ``journal_mode=DELETE``, both read through a read-only connection);
neither is an approved production acquisition mechanism.
"""

from __future__ import annotations

import copy
import os
import pickle
import shutil
import sqlite3
import struct
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters import sqlite_journal as sj
from agent_core.adapters import sqlite_ledger
from agent_core.adapters.sqlite_journal import SqliteJournal
from agent_core.adapters.system import OsRandomSource, SystemClock
from agent_core.types.errors import (
    JournalArgumentError,
    JournalClosedError,
    JournalCorruptionError,
    JournalError,
    JournalSchemaError,
)
from agent_core.types.ids import RunId, TenantId
from support import builders as b
from support.fakes import append_next

LIMIT = 4 << 20  # a synthetic test bound, not an approved threshold
TENANT = b.TENANT


def _open_fds() -> int:
    return len(os.listdir("/proc/self/fd"))


def _ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)


def vacuum_into(path: Path, dest: Path) -> bytes:
    """Synthetic generator 1: ``VACUUM INTO`` from a read-only connection
    (one read transaction of the source, through its WAL)."""
    src = _ro(path)
    try:
        src.execute("VACUUM INTO ?", (str(dest),))
    finally:
        src.close()
    return dest.read_bytes()


def backup_delete(path: Path, dest: Path) -> bytes:
    """Synthetic generator 2: the online backup from a read-only connection,
    then ``journal_mode=DELETE`` on the copy (one self-contained file)."""
    src = _ro(path)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
        finally:
            dst.close()
    finally:
        src.close()
    return dest.read_bytes()


GENERATORS: dict[str, Callable[[Path, Path], bytes]] = {
    "vacuum-into": vacuum_into,
    "backup-delete": backup_delete,
}


@pytest.fixture
def world(tmp_path: Path) -> Iterator[dict[str, Any]]:
    """A producer journal (WAL mode) with three committed events, its writer
    still open: the events are in the WAL, not in the main file."""
    d = tmp_path / "producer"
    d.mkdir()
    path = d / "journal.db"
    journal = SqliteJournal.open(path, clock=SystemClock(), random=OsRandomSource())
    try:
        run = b.new_id(RunId)
        events = [
            append_next(journal, b.event_draft(owner_epoch=journal.owner_epoch, run_id=r))
            for r in (None, run, run)
        ]
        yield {
            "run": run,
            "dir": d,
            "path": path,
            "journal": journal,
            "events": events,
            "work": tmp_path,
            "epoch": journal.owner_epoch,
            "instance": journal.instance_id,
        }
    finally:
        if not journal.closed:
            journal.close()


def _snapshot(w: dict[str, Any], how: str = "vacuum-into", name: str = "snap.db") -> bytes:
    return GENERATORS[how](w["path"], w["work"] / f"{how}-{name}")


def _open(data: Any, max_bytes: Any = LIMIT) -> Any:
    return SqliteJournal.open_verified_bytes(data, max_bytes=max_bytes)


def _all(reader: Any) -> tuple[Any, ...]:
    out: list[Any] = []
    while page := reader.read_tenant(TENANT, after_tenant_seq=len(out), limit=2):
        out.extend(page)
    return tuple(out)


def _u32(image: bytes, offset: int) -> int:
    value: int = struct.unpack(">I", image[offset : offset + 4])[0]
    return value


# ---------------------------------------------------------------- environment


def test_d93_e_the_environment_is_recorded() -> None:
    print(
        f"\nD93-E euid={os.geteuid()} uid={os.getuid()} sqlite={sqlite3.sqlite_version} "
        f"deserialize={hasattr(sqlite3.Connection, 'deserialize')}"
    )
    assert os.geteuid() == os.getuid()
    assert hasattr(sqlite3.Connection, "deserialize")
    assert sqlite3.sqlite_version_info >= sj.MIN_SQLITE_VERSION


# ------------------------------------------------- snapshot prerequisites (WAL)


def test_d93_e_committed_rows_are_in_the_wal_not_in_the_main_file(world: dict[str, Any]) -> None:
    """Why copying the main file is not a snapshot: with the writer open,
    the committed events are only in the WAL."""
    wal = Path(f"{world['path']}-wal")
    assert wal.exists()
    assert wal.stat().st_size > 0
    main = world["path"].read_bytes()
    assert (main[18], main[19]) == (2, 2)  # a WAL-mode file
    copy_path = world["work"] / "main-only.db"
    shutil.copyfile(world["path"], copy_path)
    conn = sqlite3.connect(copy_path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    assert "events" not in tables  # the main file alone lacks the committed rows


@pytest.mark.parametrize("how", list(GENERATORS))
def test_d93_e_the_snapshot_includes_rows_committed_to_the_wal(
    world: dict[str, Any], how: str
) -> None:
    data = _snapshot(world, how)
    assert (data[18], data[19]) == (1, 1)  # a standalone rollback-journal image
    with _open(data) as snap:
        assert _all(snap) == tuple(world["events"])
        head = snap.head(TENANT)
        assert head is not None
        assert head.tenant_seq == 3
        assert snap.verify_tenant(TENANT) == head
        assert (snap.owner_epoch, snap.instance_id) == (world["epoch"], world["instance"])


def test_d93_e_the_producer_database_is_never_used(world: dict[str, Any]) -> None:
    """The bytes are consumed after the producer's files are gone."""
    data = _snapshot(world)
    world["journal"].close()
    shutil.rmtree(world["dir"])
    with _open(data) as snap:
        assert _all(snap) == tuple(world["events"])


# ------------------------------------------- format, provenance and integrity


def test_d93_e_a_main_file_copy_of_a_wal_database_is_refused(world: dict[str, Any]) -> None:
    """Missing WAL correspondence: the main file's bytes (WAL-mode header)."""
    with pytest.raises(JournalSchemaError, match="WAL-mode"):
        _open(world["path"].read_bytes())
    world["journal"].close()  # checkpointed now: still a WAL-mode file
    with pytest.raises(JournalSchemaError, match="WAL-mode"):
        _open(world["path"].read_bytes())


def test_d93_e_a_serialized_wal_database_is_refused_not_repaired(world: dict[str, Any]) -> None:
    """``serialize`` of a WAL database keeps the WAL-mode header: refused,
    not patched (C5 repairs nothing)."""
    src = _ro(world["path"])
    try:
        image = src.serialize()
    finally:
        src.close()
    assert (image[18], image[19]) == (2, 2)
    with pytest.raises(JournalSchemaError, match="WAL-mode"):
        _open(image)


def test_d93_e_concatenated_database_and_wal_bytes_are_refused(world: dict[str, Any]) -> None:
    joined = world["path"].read_bytes() + Path(f"{world['path']}-wal").read_bytes()
    with pytest.raises(JournalError):
        _open(joined)


def test_d93_e_an_older_consistent_snapshot_is_not_detectable(world: dict[str, Any]) -> None:
    """A source-consistency property C5 cannot check: a standalone image of
    an older committed state verifies (with fewer events)."""
    older = _snapshot(world, name="older.db")
    append_next(world["journal"], b.event_draft(owner_epoch=world["epoch"]))
    with _open(older) as snap:
        head = snap.head(TENANT)
        assert head is not None
        assert head.tenant_seq == 3  # the fourth event is omitted
    with _open(_snapshot(world, name="newer.db")) as snap:
        head = snap.head(TENANT)
        assert head is not None
        assert head.tenant_seq == 4


def test_d93_e_a_foreign_database_is_refused(tmp_path: Path) -> None:
    other = tmp_path / "other.db"
    conn = sqlite3.connect(other)
    conn.execute("CREATE TABLE t (x)")
    conn.commit()
    conn.close()
    with pytest.raises(JournalSchemaError):
        _open(other.read_bytes())


def test_d93_e_a_wrong_schema_version_is_refused(world: dict[str, Any]) -> None:
    dest = world["work"] / "versioned.db"
    vacuum_into(world["path"], dest)
    conn = sqlite3.connect(dest)
    conn.execute("PRAGMA user_version = 7")
    conn.commit()
    conn.close()
    with pytest.raises(JournalSchemaError, match="schema version"):
        _open(dest.read_bytes())


@pytest.mark.parametrize(
    "cut",
    [
        lambda d: b"",
        lambda d: d[:99],
        lambda d: d[:100],
        lambda d: d[: len(d) - 4096],  # a whole page short
        lambda d: d[: len(d) - 100],  # inside a page
        lambda d: d + b"\x00" * 4096,  # a page too many
        lambda d: b"Not SQLite form" + d[15:],
    ],
)
def test_d93_e_truncated_or_malformed_images_are_refused(
    world: dict[str, Any], cut: Callable[[bytes], bytes]
) -> None:
    with pytest.raises(JournalError) as caught:
        _open(cut(_snapshot(world)))
    assert isinstance(caught.value, (JournalSchemaError, JournalCorruptionError)), caught.value


def test_d93_e_changed_content_is_refused(world: dict[str, Any]) -> None:
    data = bytearray(_snapshot(world))
    marker = str(world["events"][1].event_id).encode()
    at = data.find(b'"' + marker) + 1
    assert at > 0
    data[at] = ord("0") if data[at] != ord("0") else ord("1")
    with pytest.raises(JournalError):
        _open(bytes(data))


# ------------------------------------------------------------- input bounds


def test_d93_e_the_size_limit_is_exact(world: dict[str, Any]) -> None:
    data = _snapshot(world)
    with _open(data, max_bytes=len(data)) as snap:
        assert snap.head(TENANT) is not None
    with pytest.raises(JournalArgumentError, match=f"exceeds {len(data) - 1} bytes"):
        _open(data, max_bytes=len(data) - 1)


@pytest.mark.parametrize("data", ["text", bytearray(b"x"), memoryview(b"x"), None])
def test_d93_e_only_bytes_are_accepted(data: Any) -> None:
    with pytest.raises(JournalArgumentError, match="bytes"):
        _open(data)


@pytest.mark.parametrize("limit", [0, -1, True, 1.0, "1", None])
def test_d93_e_the_limit_is_a_positive_int(world: dict[str, Any], limit: Any) -> None:
    with pytest.raises(JournalArgumentError, match="max_bytes"):
        _open(_snapshot(world), max_bytes=limit)


# ---------------------------------------------------- agreement and read-only


def test_d93_e_agrees_with_open_read_only(world: dict[str, Any]) -> None:
    data = _snapshot(world)
    world["journal"].close()
    run = world["run"]
    ro = SqliteJournal.open_read_only(world["path"], clock=SystemClock())
    try:
        expected = (
            _all(ro),
            ro.head(TENANT),
            ro.verify_tenant(TENANT),
            ro.read_run(run, after_run_seq=0, limit=10),
            ro.read_run(run, after_run_seq=1, limit=1),
            (ro.owner_epoch, ro.instance_id),
        )
    finally:
        ro.close()
    with _open(data) as snap:
        got = (
            _all(snap),
            snap.head(TENANT),
            snap.verify_tenant(TENANT),
            snap.read_run(run, after_run_seq=0, limit=10),
            snap.read_run(run, after_run_seq=1, limit=1),
            (snap.owner_epoch, snap.instance_id),
        )
    assert got == expected
    assert got[3] == tuple(world["events"][1:])


def test_d93_e_corruption_is_refused_like_open_read_only(world: dict[str, Any]) -> None:
    """The same changed bytes, as a file for ``open_read_only`` and as bytes
    for C5: both refuse them (the same verification)."""
    data = bytearray(_snapshot(world))
    marker = str(world["events"][1].event_id).encode()
    at = data.find(b'"' + marker) + 1
    data[at] = ord("0") if data[at] != ord("0") else ord("1")
    changed = world["work"] / "changed" / "journal.db"
    changed.parent.mkdir()
    changed.write_bytes(bytes(data))
    with pytest.raises(JournalError) as by_path:
        SqliteJournal.open_read_only(changed, clock=SystemClock()).close()
    with pytest.raises(JournalError) as by_bytes:
        _open(bytes(data))
    assert type(by_bytes.value) is type(by_path.value)


def test_d93_e_the_interface_has_no_writes_or_sql(world: dict[str, Any]) -> None:
    with _open(_snapshot(world)) as snap:
        for name in (
            "append",
            "append_with_ledger",
            "apply_ledger",
            "apply_owner_ledger",
            "observe_time",
            "execute",
            "connection",
            "connection_settings",
            "repair_projections",
            "capacity_usage",
        ):
            assert not hasattr(snap, name), name


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO tenant_head VALUES ('t', 1, 'x')",
        "DELETE FROM events",
        "UPDATE runtime_owner SET epoch = 99",
        "CREATE TABLE extra (x)",
        "DROP TABLE events",
        "ATTACH DATABASE ':memory:' AS other",
        "PRAGMA query_only = OFF",
        "PRAGMA writable_schema = ON",
        "PRAGMA journal_mode = WAL",
        "SELECT load_extension('x')",
        "VACUUM INTO 'leak.db'",
    ],
)
def test_d93_e_mutation_is_refused_even_on_the_private_connection(
    world: dict[str, Any], sql: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Defense in depth below the restricted interface: the connection C5
    owns refuses writes, attachment, setting changes, extensions and file
    output (its authorizer, ``query_only`` and no attached databases)."""
    monkeypatch.chdir(tmp_path)
    with _open(_snapshot(world)) as snap:
        before = _all(snap)
        with pytest.raises(sqlite3.DatabaseError):
            snap._conn.execute(sql)
        assert _all(snap) == before
    assert not (tmp_path / "leak.db").exists()


# ------------------------------------------------------ ownership and cleanup


def test_d93_e_repeated_open_and_close_leave_nothing(world: dict[str, Any]) -> None:
    data = _snapshot(world)
    before = _open_fds()
    for _ in range(20):
        snap = _open(data)
        assert snap.head(TENANT) is not None
        snap.close()
        snap.close()  # idempotent
        assert snap.closed
    assert _open_fds() == before


def test_d93_e_use_after_close_is_refused(world: dict[str, Any]) -> None:
    snap = _open(_snapshot(world))
    snap.close()
    calls: tuple[Callable[[], object], ...] = (
        lambda: snap.head(TENANT),
        lambda: snap.read_tenant(TENANT, after_tenant_seq=0, limit=1),
        lambda: snap.verify_tenant(TENANT),
        lambda: snap.read_run(world["run"], after_run_seq=0, limit=1),
    )
    for call in calls:
        with pytest.raises(JournalClosedError):
            call()


def test_d93_e_the_snapshot_cannot_be_copied_or_built_directly(world: dict[str, Any]) -> None:
    with _open(_snapshot(world)) as snap:
        for duplicate in (copy.copy, copy.deepcopy, pickle.dumps):
            with pytest.raises(TypeError):
                duplicate(snap)
    with pytest.raises(TypeError):
        sj.VerifiedJournalSnapshot()  # type: ignore[call-arg]


class _Recorder:
    """``sqlite3`` for the journal module, recording the connections made."""

    def __init__(self) -> None:
        self.made: list[sqlite3.Connection] = []

    def __getattr__(self, name: str) -> Any:
        if name == "connect":

            def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
                conn: sqlite3.Connection = sqlite3.connect(*args, **kwargs)
                self.made.append(conn)
                return conn

            return connect
        return getattr(sqlite3, name)


def _closed(conn: sqlite3.Connection) -> bool:
    try:
        conn.total_changes  # noqa: B018 -- raises once closed
    except sqlite3.ProgrammingError:
        return True
    return False


@pytest.mark.parametrize("stage", ["deserialize", "verification", "ledger"])
def test_d93_e_a_failure_closes_the_owned_connection(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    data = _snapshot(world)
    recorder = _Recorder()
    monkeypatch.setattr(sj, "sqlite3", recorder)
    if stage == "deserialize":
        data = data[:100] + b"\xff" * (len(data) - 100)  # header valid, pages garbage
    elif stage == "verification":

        def fail(*args: Any) -> None:
            raise JournalCorruptionError("synthetic verification failure")

        monkeypatch.setattr(sj, "_verify_tenant", fail)
    else:

        def fail_ledger(*args: Any) -> None:
            raise RuntimeError("synthetic ledger failure")

        monkeypatch.setattr(sqlite_ledger, "verify_consistency", fail_ledger)
    expected: type[BaseException] = RuntimeError if stage == "ledger" else JournalError
    try:
        with pytest.raises(expected) as caught:
            _open(data)
    finally:
        monkeypatch.undo()
    if stage == "ledger":
        assert type(caught.value) is RuntimeError  # the original exception, unchanged
    else:
        assert isinstance(caught.value, JournalError)
    snapshot_conns = [c for c in recorder.made]
    assert snapshot_conns, "no connection was made"
    assert all(_closed(c) for c in snapshot_conns)


def test_d93_e_a_fatal_read_error_stops_the_snapshot(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = _open(_snapshot(world))

    def fail(*args: Any) -> None:
        raise JournalCorruptionError("synthetic read failure")

    monkeypatch.setattr(sj, "_verify_tenant", fail)
    try:
        with pytest.raises(JournalCorruptionError):
            snap.verify_tenant(TenantId(str(TENANT)))
    finally:
        monkeypatch.undo()
    assert snap.closed  # as SqliteJournal: a fatal error stops the instance


WRITES = (
    "INSERT INTO tenant_head VALUES ('t', 1, 'x')",
    "DELETE FROM events",
    "CREATE TABLE extra (x)",
    "ATTACH DATABASE ':memory:' AS other",
    "VACUUM INTO 'leak.db'",
)


def _layer(
    data: bytes, *, restrict: bool, query_only: bool, authorizer: bool
) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    if restrict:
        sj._restrict_snapshot_connection(conn)
    conn.deserialize(data)
    if query_only:
        conn.execute("PRAGMA query_only = ON")
    if authorizer:
        conn.set_authorizer(sj._snapshot_authorizer)
    return conn


@pytest.mark.parametrize(
    "layers",
    [
        {"restrict": False, "query_only": False, "authorizer": True},
        {"restrict": True, "query_only": True, "authorizer": False},
    ],
    ids=["authorizer-alone", "restrictions-and-query-only-alone"],
)
def test_d93_e_each_layer_refuses_writes_on_its_own(
    world: dict[str, Any], layers: dict[str, bool], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Defense in depth: the authorizer alone, and the connection limits with
    ``query_only`` alone, each refuse writes, attachment and file output."""
    monkeypatch.chdir(tmp_path)
    data = _snapshot(world)
    for sql in WRITES:
        conn = _layer(data, **layers)
        try:
            with pytest.raises(sqlite3.DatabaseError):
                conn.execute(sql)
        finally:
            conn.close()
    assert not (tmp_path / "leak.db").exists()


def test_d93_e_query_only_alone_is_not_isolation(
    world: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Why ``query_only`` is not the claim (SQLite 3.45.1, observed): with it
    alone, ``VACUUM INTO`` still creates the output file."""
    monkeypatch.chdir(tmp_path)
    conn = _layer(_snapshot(world), restrict=False, query_only=True, authorizer=False)
    try:
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("VACUUM INTO 'leak.db'")
    finally:
        conn.close()
    assert (tmp_path / "leak.db").exists()


def test_d93_e_the_connection_restrictions_are_in_force(world: dict[str, Any]) -> None:
    with _open(_snapshot(world)) as snap:
        conn = snap._conn
        assert conn.getlimit(sqlite3.SQLITE_LIMIT_ATTACHED) == 0
        assert conn.getconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE) is True
        for off in (
            sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA,
            sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER,
            sqlite3.SQLITE_DBCONFIG_ENABLE_VIEW,
            sqlite3.SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION,
            sqlite3.SQLITE_DBCONFIG_WRITABLE_SCHEMA,
        ):
            assert conn.getconfig(off) is False
        with pytest.raises(sqlite3.DatabaseError):  # the authorizer hides the setting
            conn.execute("PRAGMA query_only")
        conn.set_authorizer(None)  # test-only inspection of the private connection
        assert conn.execute("PRAGMA query_only").fetchone() == (1,)
