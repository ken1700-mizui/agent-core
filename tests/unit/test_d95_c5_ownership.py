"""D95-A/B/C (D94-01, D94-02, D94-03): C5's connection ownership, primary
errors and closed-state contract.

D94 (static):
- D94-01 (MEDIUM): ``open_verified_bytes`` built the ``VerifiedJournalSnapshot``
  after its cleanup scope; a constructor failure after a completed
  verification left a live connection owned by nobody.
- D94-02 (LOW): the failure paths closed the connection with a close that
  could raise; a close failure replaced the initialization or verification
  error (which survived only as ``__context__``).
- D94-03 (LOW): ``owner_epoch`` and ``instance_id`` were still served after
  ``close``.

Contract now:
- the factory owns the connection until the handle is constructed; any
  failure until then (``Exception`` or ``BaseException``) closes it with
  exactly one attempt, and the original failure propagates (a SQLite error
  converted to ``JournalStorageError`` as before);
- a close failure during that cleanup (an ``Exception``) is a note on the
  primary error, never a replacement and never retried; an interruption
  (a non-``Exception`` ``BaseException``) raised by the close itself is not
  suppressed;
- the same holds for a rollback failure after a failed verification, for a
  fatal read error, and for an exception leaving a ``with`` block;
- an explicit ``close`` that fails is ``JournalStorageError`` ("not
  retried"); the snapshot is closed afterwards either way;
- after ``close`` every reader AND ``owner_epoch``/``instance_id`` raise
  ``JournalClosedError``; entering a closed snapshot is refused.

Close and rollback failures are SIMULATED by a connection proxy: either the
real connection is closed first and an error is reported (``reclaimed``), or
it is left open and an error is reported (``kept``: the TEST closes it
afterwards; that final cleanup is the fixture's, not C5's).
"""

from __future__ import annotations

import importlib
import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from agent_core.adapters import sqlite_journal as sj
from agent_core.adapters.sqlite_journal import SqliteJournal
from agent_core.types.errors import (
    JournalClosedError,
    JournalCorruptionError,
    JournalStorageError,
)

_d93e: Any = importlib.import_module("test_d93_e_verified_snapshot")
world = _d93e.world
_snapshot: Callable[..., bytes] = _d93e._snapshot
_open_fds: Callable[[], int] = _d93e._open_fds
TENANT = _d93e.TENANT
LIMIT: int = _d93e.LIMIT
CLOSE_NOTE = "closing the snapshot connection also failed (not retried)"


class InjectedError(Exception):
    pass


class InjectedBaseError(BaseException):
    pass


class ConnProxy:
    """The snapshot's connection (the FIRST one the module makes; the schema
    reference connection made later by ``_expected_schema_objects`` is left
    real): a real connection whose ``close`` (and optionally ``ROLLBACK``) can be
    made to fail. ``close_mode``: None (real close), "reclaimed" (really
    closed, then an error), "kept" (left open, then an error), "interrupt"
    (really closed, then a ``BaseException``)."""

    def __init__(self, real: sqlite3.Connection, close_mode: str | None, fail_rollback: bool):
        self._real = real
        self._close_mode = close_mode
        self._fail_rollback = fail_rollback
        self.close_attempts = 0

    def close(self) -> None:
        self.close_attempts += 1
        if self._close_mode in (None, "reclaimed", "interrupt"):
            self._real.close()
        if self._close_mode in ("reclaimed", "kept"):
            raise sqlite3.OperationalError("synthetic close failure")
        if self._close_mode == "interrupt":
            raise InjectedBaseError("synthetic interruption during close")

    def execute(self, sql: str, *args: Any) -> sqlite3.Cursor:
        if self._fail_rollback and sql == "ROLLBACK":
            raise sqlite3.OperationalError("synthetic rollback failure")
        return self._real.execute(sql, *args)

    def really_closed(self) -> bool:
        try:
            self._real.total_changes  # noqa: B018 -- raises once closed
        except sqlite3.ProgrammingError:
            return True
        return False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


@contextmanager
def _connections(
    monkeypatch: pytest.MonkeyPatch, *, close_mode: str | None = None, fail_rollback: bool = False
) -> Iterator[list[ConnProxy]]:
    made: list[ConnProxy] = []

    class Sqlite3Proxy:
        def __getattr__(self, name: str) -> Any:
            if name == "connect":

                def connect(*args: Any, **kwargs: Any) -> Any:
                    real = sqlite3.connect(*args, **kwargs)
                    if made:  # later connections (the schema reference) stay real
                        return real
                    proxy = ConnProxy(real, close_mode, fail_rollback)
                    made.append(proxy)
                    return proxy

                return connect
            return getattr(sqlite3, name)

    monkeypatch.setattr(sj, "sqlite3", Sqlite3Proxy())
    try:
        yield made
    finally:
        monkeypatch.setattr(sj, "sqlite3", sqlite3)
        for proxy in made:
            if not proxy.really_closed():
                proxy._real.close()  # the fixture's own final cleanup ("kept")


def _failing_constructor(error: BaseException, *, after_init: bool) -> Callable[..., Any]:
    real = sj.VerifiedJournalSnapshot

    def construct(*args: Any) -> Any:
        if after_init:
            real(*args)  # fully initialized, holding the connection
        raise error

    return construct


def _notes(error: BaseException) -> list[str]:
    return list(getattr(error, "__notes__", []))


def test_d95_the_environment_is_recorded() -> None:
    print(f"\nD95 euid={os.geteuid()} uid={os.getuid()} sqlite={sqlite3.sqlite_version}")
    assert os.geteuid() == os.getuid()


# ------------------------------------------------- D95-A (D94-01) ownership


def test_d95_a_successful_construction_transfers_the_connection(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    with _connections(monkeypatch) as made:
        snap = SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        assert len(made) == 1
        owned: Any = snap._conn
        assert owned is made[0]  # the one connection, now the handle's
        assert not made[0].really_closed()
        assert made[0].close_attempts == 0
        snap.close()
        assert made[0].really_closed()
        assert made[0].close_attempts == 1


@pytest.mark.parametrize("after_init", [False, True], ids=["before-init", "after-init"])
@pytest.mark.parametrize(
    "error", [InjectedError("synthetic"), InjectedBaseError("synthetic")], ids=["Exception", "Base"]
)
def test_d95_a_a_constructor_failure_closes_the_connection_once(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, error: BaseException, after_init: bool
) -> None:
    """The D94-01 reproduction: the verification completed, then the handle's
    construction fails. The connection must be closed (once) by the factory
    and the original failure must propagate unchanged."""
    data = _snapshot(world)
    verified: list[object] = []
    real_verify = sj._verify_snapshot

    def verify(conn: Any) -> Any:
        result = real_verify(conn)
        verified.append(result)
        return result

    monkeypatch.setattr(sj, "_verify_snapshot", verify)
    monkeypatch.setattr(
        sj, "VerifiedJournalSnapshot", _failing_constructor(error, after_init=after_init)
    )
    with _connections(monkeypatch) as made, pytest.raises(type(error)) as caught:
        SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
    assert caught.value is error
    assert len(verified) == 1  # the failure came after a completed verification
    assert len(made) == 1
    assert made[0].close_attempts == 1
    assert made[0].really_closed(), "a live connection was left without an owner"


@pytest.mark.parametrize("mode", ["reclaimed", "kept"])
def test_d95_a_a_secondary_cleanup_failure_is_noted(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    data = _snapshot(world)
    error = InjectedError("synthetic constructor failure")
    monkeypatch.setattr(sj, "VerifiedJournalSnapshot", _failing_constructor(error, after_init=True))
    with _connections(monkeypatch, close_mode=mode) as made:
        with pytest.raises(InjectedError) as caught:
            SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        # "reclaimed": C5's one attempt really closed it; "kept": it did not,
        # and only the fixture closes it when this block ends.
        assert made[0].really_closed() is (mode == "reclaimed")
    assert caught.value is error
    assert made[0].close_attempts == 1  # never retried
    assert any(CLOSE_NOTE in n and "synthetic close failure" in n for n in _notes(error))


def test_d95_a_an_interruption_raised_by_the_cleanup_is_not_suppressed(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    error = InjectedError("synthetic constructor failure")
    monkeypatch.setattr(sj, "VerifiedJournalSnapshot", _failing_constructor(error, after_init=True))
    with (
        _connections(monkeypatch, close_mode="interrupt") as made,
        pytest.raises(InjectedBaseError) as caught,
    ):
        SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
    assert caught.value.__context__ is error  # the primary is chained, not lost
    assert made[0].close_attempts == 1


def test_d95_a_repeated_independent_construction(world: dict[str, Any]) -> None:
    data = _snapshot(world)
    before = _open_fds()
    snaps = [SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT) for _ in range(8)]
    assert len({id(s._conn) for s in snaps}) == 8  # one connection each
    snaps[3].close()
    for i, snap in enumerate(snaps):
        assert snap.closed is (i == 3)
        if i != 3:
            assert snap.head(TENANT) is not None
            snap.close()
    assert _open_fds() == before


def test_d95_a_public_ownership_restrictions_are_kept(world: dict[str, Any]) -> None:
    with pytest.raises(TypeError):
        sj.VerifiedJournalSnapshot(object(), None, 1, "x")  # type: ignore[arg-type]
    with SqliteJournal.open_verified_bytes(_snapshot(world), max_bytes=LIMIT) as snap:
        for name in ("connection", "execute", "cursor", "conn"):
            assert not hasattr(snap, name), name


# ---------------------------------------- D95-B (D94-02) primary preservation


def _fail_verification(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    def fail(*args: Any) -> None:
        raise error

    monkeypatch.setattr(sj, "_verify_tenant", fail)


@pytest.mark.parametrize("mode", ["reclaimed", "kept"])
def test_d95_b_a_verification_failure_stays_primary(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """The D94-02 reproduction: the verification fails AND the cleanup's close
    fails in the same call."""
    data = _snapshot(world)
    error = JournalCorruptionError("synthetic verification failure")
    _fail_verification(monkeypatch, error)
    with (
        _connections(monkeypatch, close_mode=mode) as made,
        pytest.raises(JournalCorruptionError) as caught,
    ):
        SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
    assert caught.value is error
    assert any(CLOSE_NOTE in n for n in _notes(error)), _notes(error)
    assert made[0].close_attempts == 1


def test_d95_b_a_converted_sqlite_error_stays_primary(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A SQLite error is still converted to ``JournalStorageError``; the
    close failure is a note on that converted error."""
    data = _snapshot(world)
    garbage = data[:100] + b"\xff" * (len(data) - 100)  # valid header, garbage pages
    with (
        _connections(monkeypatch, close_mode="reclaimed") as made,
        pytest.raises(JournalStorageError) as caught,
    ):
        SqliteJournal.open_verified_bytes(garbage, max_bytes=LIMIT)
    assert str(caught.value).startswith("cannot read the snapshot: ")
    assert isinstance(caught.value.__cause__, sqlite3.Error)
    assert any(CLOSE_NOTE in n for n in _notes(caught.value)), _notes(caught.value)
    assert made[0].close_attempts == 1


def test_d95_b_an_interruption_during_verification_stays_primary(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    error = InjectedBaseError("synthetic interruption")
    _fail_verification(monkeypatch, error)
    with (
        _connections(monkeypatch, close_mode="reclaimed") as made,
        pytest.raises(InjectedBaseError) as caught,
    ):
        SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
    assert caught.value is error
    assert any(CLOSE_NOTE in n for n in _notes(error))
    assert made[0].close_attempts == 1


def test_d95_b_a_rollback_failure_after_a_failed_verification(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    error = JournalCorruptionError("synthetic verification failure")
    _fail_verification(monkeypatch, error)
    with (
        _connections(monkeypatch, fail_rollback=True) as made,
        pytest.raises(JournalCorruptionError) as caught,
    ):
        SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
    assert caught.value is error
    assert any("synthetic rollback failure" in n for n in _notes(error)), _notes(error)
    assert made[0].close_attempts == 1
    assert made[0].really_closed()


def test_d95_b_a_rollback_failure_after_a_successful_verification_is_no_evidence(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    with (
        _connections(monkeypatch, fail_rollback=True) as made,
        pytest.raises(JournalStorageError),
    ):
        SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
    assert made[0].close_attempts == 1
    assert made[0].really_closed()


def test_d95_b_a_fatal_read_error_stays_primary(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    with _connections(monkeypatch, close_mode="reclaimed") as made:
        snap = SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        error = JournalCorruptionError("synthetic read failure")
        _fail_verification(monkeypatch, error)
        with pytest.raises(JournalCorruptionError) as caught:
            snap.verify_tenant(TENANT)
        assert caught.value is error
        assert any(CLOSE_NOTE in n for n in _notes(error)), _notes(error)
        assert snap.closed
        assert made[0].close_attempts == 1
        snap.close()  # already closed: no second attempt
        assert made[0].close_attempts == 1


def test_d95_b_an_exception_leaving_the_context_stays_primary(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    error = InjectedError("synthetic body failure")
    with _connections(monkeypatch, close_mode="reclaimed") as made:
        with (
            pytest.raises(InjectedError) as caught,
            SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT) as snap,
        ):
            raise error
        assert caught.value is error
        assert any(CLOSE_NOTE in n for n in _notes(error)), _notes(error)
        assert snap.closed
        assert made[0].close_attempts == 1


@pytest.mark.parametrize("mode", ["reclaimed", "kept"])
def test_d95_b_a_standalone_close_failure_is_a_storage_error(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    data = _snapshot(world)
    with _connections(monkeypatch, close_mode=mode) as made:
        snap = SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        with pytest.raises(JournalStorageError, match="cannot close the snapshot"):
            snap.close()
        assert snap.closed
        snap.close()  # never retried
        assert made[0].close_attempts == 1


# --------------------------------------------- D95-C (D94-03) closed state


def test_d95_c_metadata_is_served_while_open(world: dict[str, Any]) -> None:
    with SqliteJournal.open_verified_bytes(_snapshot(world), max_bytes=LIMIT) as snap:
        assert snap.owner_epoch == world["epoch"]
        assert snap.instance_id == world["instance"]


def test_d95_c_metadata_is_refused_after_close(world: dict[str, Any]) -> None:
    """The D94-03 reproduction."""
    snap = SqliteJournal.open_verified_bytes(_snapshot(world), max_bytes=LIMIT)
    snap.close()
    with pytest.raises(JournalClosedError):
        _ = snap.owner_epoch
    with pytest.raises(JournalClosedError):
        _ = snap.instance_id


def test_d95_c_every_public_accessor_is_refused_after_close(world: dict[str, Any]) -> None:
    snap = SqliteJournal.open_verified_bytes(_snapshot(world), max_bytes=LIMIT)
    snap.close()
    snap.close()  # idempotent
    calls: dict[str, Callable[[], object]] = {
        "read_tenant": lambda: snap.read_tenant(TENANT, after_tenant_seq=0, limit=1),
        "read_run": lambda: snap.read_run(world["run"], after_run_seq=0, limit=1),
        "head": lambda: snap.head(TENANT),
        "verify_tenant": lambda: snap.verify_tenant(TENANT),
        "owner_epoch": lambda: snap.owner_epoch,
        "instance_id": lambda: snap.instance_id,
    }
    for name, call in calls.items():
        try:
            call()
        except JournalClosedError:
            continue
        pytest.fail(f"{name} answered after close")
    assert snap.closed is True  # the only accessor answered after close
    with pytest.raises(JournalClosedError), snap:
        pytest.fail("entered a closed snapshot")


def test_d95_c_metadata_is_refused_after_a_fatal_stop(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = SqliteJournal.open_verified_bytes(_snapshot(world), max_bytes=LIMIT)
    _fail_verification(monkeypatch, JournalCorruptionError("synthetic read failure"))
    with pytest.raises(JournalCorruptionError):
        snap.verify_tenant(TENANT)
    assert snap.closed
    with pytest.raises(JournalClosedError):
        _ = snap.owner_epoch
