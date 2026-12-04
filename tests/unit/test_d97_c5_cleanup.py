"""D97-H: C5 auxiliary-connection and published-read cleanup diagnostics.

- D96-01 (MEDIUM): ``_expected_schema_objects`` closed its auxiliary
  ``:memory:`` connection in a ``finally``; a close failure replaced the
  primary schema-processing failure.
- D96-02 (LOW): the C5 snapshot's published reads (``verify_tenant`` etc.)
  reused ``SqliteJournal._rollback_quietly``, which discards a ROLLBACK
  failure; the rollback diagnostic was lost, and a close note landed on the
  internal SQLite error instead of the raised one.

Failures are SIMULATED on real SQLite connections by a proxy whose flags can
be switched after the snapshot is opened. ``reclaimed``: the real connection
is closed, then an error is reported. ``kept``: it is left open, then an
error is reported -- the test's fixture closes it afterwards (that final
cleanup is the fixture's, not C5's). Both the number of close calls and the
real connection's state are asserted.
"""

from __future__ import annotations

import importlib
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from agent_core.adapters import sqlite_journal as sj
from agent_core.adapters.sqlite_journal import SqliteJournal
from agent_core.types.errors import (
    JournalArgumentError,
    JournalCorruptionError,
    JournalStorageError,
)

_d93e: Any = importlib.import_module("test_d93_e_verified_snapshot")
world = _d93e.world
_snapshot: Callable[..., bytes] = _d93e._snapshot
TENANT = _d93e.TENANT
LIMIT: int = _d93e.LIMIT

SNAPSHOT_CLOSE_NOTE = "closing the snapshot connection also failed (not retried)"
SCHEMA_CLOSE_NOTE = "closing the schema reference connection also failed (not retried)"
ROLLBACK_NOTE = "rolling the snapshot read back also failed"


class InjectedError(Exception):
    pass


class InjectedBaseError(BaseException):
    pass


class Proxy:
    """A real connection with switchable failures."""

    def __init__(self, real: sqlite3.Connection) -> None:
        self._real = real
        self.close_mode: str | None = None  # None, "reclaimed", "kept", "interrupt"
        self.fail_sql: dict[str, BaseException] = {}  # statement prefix -> error
        self.close_attempts = 0

    def close(self) -> None:
        self.close_attempts += 1
        if self.close_mode in (None, "reclaimed", "interrupt"):
            self._real.close()
        if self.close_mode in ("reclaimed", "kept"):
            raise sqlite3.OperationalError("synthetic close failure")
        if self.close_mode == "interrupt":
            raise InjectedBaseError("synthetic interruption during close")

    def execute(self, sql: str, *args: Any) -> sqlite3.Cursor:
        for prefix, error in self.fail_sql.items():
            if sql.lstrip().startswith(prefix):
                raise error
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
def _connections(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Proxy]]:
    """Every connection the module makes is a Proxy, in creation order."""
    made: list[Proxy] = []

    class Sqlite3Proxy:
        def __getattr__(self, name: str) -> Any:
            if name == "connect":

                def connect(*args: Any, **kwargs: Any) -> Any:
                    proxy = Proxy(sqlite3.connect(*args, **kwargs))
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


def _notes(error: BaseException | None) -> list[str]:
    return list(getattr(error, "__notes__", []))


def _has(error: BaseException | None, text: str) -> bool:
    return any(text in note for note in _notes(error))


# ---------------------------------------------------------------- D96-01


class _ArmSecond:
    """Arms the second connection (the schema reference) when it is created."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, error: BaseException | None, close_mode: str
    ) -> None:
        self.made: list[Proxy] = []
        self._error = error
        self._close_mode = close_mode
        outer = self

        class Sqlite3Proxy:
            def __getattr__(self, name: str) -> Any:
                if name == "connect":

                    def connect(*args: Any, **kwargs: Any) -> Any:
                        proxy = Proxy(sqlite3.connect(*args, **kwargs))
                        if len(outer.made) == 1:  # the schema reference connection
                            if outer._error is not None:
                                proxy.fail_sql = {"SELECT": outer._error}
                            proxy.close_mode = outer._close_mode
                        outer.made.append(proxy)
                        return proxy

                    return connect
                return getattr(sqlite3, name)

        monkeypatch.setattr(sj, "sqlite3", Sqlite3Proxy())

    def cleanup(self) -> None:
        for proxy in self.made:
            if not proxy.really_closed():
                proxy._real.close()


@pytest.mark.parametrize("mode", ["reclaimed", "kept"])
def test_d97_h_schema_failure_stays_primary_when_its_close_fails(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    data = _snapshot(world)
    primary = sqlite3.DatabaseError("synthetic schema failure")
    arm = _ArmSecond(monkeypatch, primary, mode)
    try:
        with pytest.raises(JournalStorageError) as caught:
            SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        # The primary is the schema failure (DatabaseError), not the close one.
        assert "DatabaseError" in str(caught.value)
        assert caught.value.__cause__ is primary
        assert _has(primary, SCHEMA_CLOSE_NOTE), _notes(primary)
        snapshot_conn, reference = arm.made[0], arm.made[1]
        assert reference.close_attempts == 1
        assert reference.really_closed() is (mode == "reclaimed")
        assert snapshot_conn.close_attempts == 1  # no handle; the factory closed it
        assert snapshot_conn.really_closed()
    finally:
        arm.cleanup()


def test_d97_h_a_non_sqlite_schema_failure_stays_primary(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    primary = InjectedError("synthetic schema processing failure")
    arm = _ArmSecond(monkeypatch, primary, "reclaimed")
    try:
        with pytest.raises(InjectedError) as caught:
            SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        assert caught.value is primary
        assert _has(primary, SCHEMA_CLOSE_NOTE), _notes(primary)
        assert arm.made[1].close_attempts == 1
        assert arm.made[0].close_attempts == 1
    finally:
        arm.cleanup()


def test_d97_h_an_interruption_from_the_reference_close_is_not_suppressed(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    primary = sqlite3.DatabaseError("synthetic schema failure")
    arm = _ArmSecond(monkeypatch, primary, "interrupt")
    try:
        with pytest.raises(InjectedBaseError) as caught:
            SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        assert caught.value.__context__ is primary
        assert arm.made[1].close_attempts == 1
        assert arm.made[0].close_attempts == 1  # the snapshot connection too
    finally:
        arm.cleanup()


def test_d97_h_a_reference_close_failure_after_success_issues_no_handle(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    arm = _ArmSecond(monkeypatch, None, "reclaimed")  # only the close fails
    try:
        with pytest.raises(JournalStorageError):
            SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        assert arm.made[1].close_attempts == 1
        assert arm.made[0].close_attempts == 1
        assert arm.made[0].really_closed()
    finally:
        arm.cleanup()


def test_d97_h_the_schema_reference_still_succeeds_normally(world: dict[str, Any]) -> None:
    snap = SqliteJournal.open_verified_bytes(_snapshot(world), max_bytes=LIMIT)
    with snap:
        assert snap.verify_tenant(TENANT) is not None


# ---------------------------------------------------------------- D96-02


def _fail_verification(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    def fail(*args: Any) -> None:
        raise error

    monkeypatch.setattr(sj, "_verify_tenant", fail)


@pytest.mark.parametrize("mode", ["reclaimed", "kept"])
def test_d97_h_verify_tenant_keeps_rollback_and_close_diagnostics(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    data = _snapshot(world)
    with _connections(monkeypatch) as made:
        snap = SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        conn = made[0]
        conn.fail_sql = {"ROLLBACK": sqlite3.OperationalError("synthetic rollback failure")}
        conn.close_mode = mode
        error = JournalCorruptionError("synthetic verification failure")
        _fail_verification(monkeypatch, error)
        with pytest.raises(JournalCorruptionError) as caught:
            snap.verify_tenant(TENANT)
        assert caught.value is error
        assert _has(error, ROLLBACK_NOTE), _notes(error)
        assert _has(error, SNAPSHOT_CLOSE_NOTE), _notes(error)
        assert snap.closed
        assert conn.close_attempts == 1
        assert conn.really_closed() is (mode == "reclaimed")


def test_d97_h_a_converted_read_error_carries_its_diagnostics(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    with _connections(monkeypatch) as made:
        snap = SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        conn = made[0]
        conn.fail_sql = {"ROLLBACK": sqlite3.OperationalError("synthetic rollback failure")}
        conn.close_mode = "reclaimed"
        cause = sqlite3.DatabaseError("synthetic read failure")
        _fail_verification(monkeypatch, cause)
        with pytest.raises(JournalStorageError) as caught:
            snap.verify_tenant(TENANT)
        assert caught.value.__cause__ is cause
        # The diagnostics are on the error the caller receives.
        assert _has(caught.value, ROLLBACK_NOTE), _notes(caught.value)
        assert _has(caught.value, SNAPSHOT_CLOSE_NOTE), _notes(caught.value)
        assert conn.close_attempts == 1


def test_d97_h_a_rollback_failure_after_a_non_fatal_error_stops_the_snapshot(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    with _connections(monkeypatch) as made:
        snap = SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        conn = made[0]
        conn.fail_sql = {"ROLLBACK": sqlite3.OperationalError("synthetic rollback failure")}
        error = JournalArgumentError("synthetic non-fatal failure")
        _fail_verification(monkeypatch, error)
        with pytest.raises(JournalArgumentError) as caught:
            snap.verify_tenant(TENANT)
        assert caught.value is error
        assert _has(error, ROLLBACK_NOTE), _notes(error)
        # Its transaction state is unknown: fail closed.
        assert snap.closed
        assert conn.close_attempts == 1
        assert conn.really_closed()


def test_d97_h_a_non_fatal_error_with_a_good_rollback_keeps_the_snapshot_open(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    with _connections(monkeypatch) as made:
        snap = SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        error = JournalArgumentError("synthetic non-fatal failure")
        _fail_verification(monkeypatch, error)
        with pytest.raises(JournalArgumentError):
            snap.verify_tenant(TENANT)
        assert _notes(error) == []
        assert not snap.closed
        assert made[0].close_attempts == 0
        snap.close()
        assert made[0].close_attempts == 1


def test_d97_h_an_interruption_from_the_rollback_still_closes_once(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    with _connections(monkeypatch) as made:
        snap = SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        conn = made[0]
        conn.fail_sql = {"ROLLBACK": InjectedBaseError("synthetic interruption in rollback")}
        error = JournalCorruptionError("synthetic verification failure")
        _fail_verification(monkeypatch, error)
        with pytest.raises(InjectedBaseError) as caught:
            snap.verify_tenant(TENANT)
        assert caught.value.__context__ is error
        assert snap.closed
        assert conn.close_attempts == 1
        assert conn.really_closed()


def test_d97_h_an_end_of_read_failure_keeps_its_diagnostics(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    with _connections(monkeypatch) as made:
        snap = SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        conn = made[0]
        conn.fail_sql = {
            "COMMIT": sqlite3.OperationalError("synthetic commit failure"),
            "ROLLBACK": sqlite3.OperationalError("synthetic rollback failure"),
        }
        conn.close_mode = "kept"
        with pytest.raises(JournalStorageError) as caught:
            snap.verify_tenant(TENANT)
        assert "cannot end read" in str(caught.value)
        assert _has(caught.value, ROLLBACK_NOTE), _notes(caught.value)
        assert _has(caught.value, SNAPSHOT_CLOSE_NOTE), _notes(caught.value)
        assert conn.close_attempts == 1
        assert not conn.really_closed()  # kept: C5 does not claim reclamation


def test_d97_h_a_begin_failure_keeps_its_close_diagnostic(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _snapshot(world)
    with _connections(monkeypatch) as made:
        snap = SqliteJournal.open_verified_bytes(data, max_bytes=LIMIT)
        conn = made[0]
        conn.fail_sql = {"BEGIN": sqlite3.OperationalError("synthetic begin failure")}
        conn.close_mode = "reclaimed"
        with pytest.raises(JournalStorageError) as caught:
            snap.verify_tenant(TENANT)
        assert "cannot begin read" in str(caught.value)
        assert _has(caught.value, SNAPSHOT_CLOSE_NOTE), _notes(caught.value)
        assert conn.close_attempts == 1


def test_d97_h_the_ordinary_journal_still_swallows_its_rollback_failure_quietly() -> None:
    # Non-C5 compatibility: SqliteJournal's own helper is unchanged.
    assert SqliteJournal._rollback_quietly.__qualname__ == "SqliteJournal._rollback_quietly"
    own: object = sj.VerifiedJournalSnapshot._read_transaction
    shared: object = SqliteJournal._read_transaction
    assert own is not shared
