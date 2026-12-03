"""D93-D (D92-04, LOW): C2's close errors follow its error contract.

D92 (static): ``read_at`` closed its descriptor in ``finally``. A close
failure after a successful read escaped as a raw ``OSError`` (not the
``SupervisorRecordError`` contract), and a close failure after an
acquisition error replaced that error (the real cause survived only as
``__context__``).

Contract now:
- after a successful read, a close failure is ``SupervisorRecordError``
  ("could not be closed (not retried)") and no bytes are returned;
- after an acquisition error, that error stays the raised exception and
  the close failure is attached to it as a note;
- the close is attempted exactly once (never retried: on Linux the number
  is released even when ``close`` reports an error, and may already belong
  to someone else); the borrowed directory descriptor is never closed.

Close failures are SIMULATED by a proxy of the module's ``os``: either the
descriptor is left open (the test closes it afterwards) or it is really
closed and an error is reported anyway (Linux's actual behavior for
``close`` errors such as EIO: the descriptor is reclaimed). The fixture
counts the real descriptors.
"""

from __future__ import annotations

import errno
import importlib
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import record as sr

_d91d: Any = importlib.import_module("test_d91_d_read_at")
where = _d91d.where
_read: Callable[..., Any] = _d91d._read
DATA: bytes = _d91d.DATA
CLOSE_FAILED = "the record descriptor could not be closed (not retried)"


@contextmanager
def _close_fails(
    monkeypatch: pytest.MonkeyPatch, *, reclaimed: bool, read_error: bool = False
) -> Iterator[list[int]]:
    """Every close through the module fails with EIO; ``reclaimed``: the
    descriptor is really closed first (Linux), else it stays open and is
    closed by the test afterwards. ``read_error``: reads fail with EIO."""
    attempts: list[int] = []
    real_close = os.close

    class OsProxy:
        def __getattr__(self, name: str) -> Any:
            if name == "close":

                def close(n: int) -> None:
                    attempts.append(n)
                    if reclaimed:
                        real_close(n)
                    raise OSError(errno.EIO, "synthetic close failure")

                return close
            if name == "read" and read_error:

                def read(n: int, size: int) -> bytes:
                    raise OSError(errno.EIO, "synthetic read failure")

                return read
            return getattr(os, name)

    monkeypatch.setattr(sr, "os", OsProxy())
    try:
        yield attempts
    finally:
        monkeypatch.undo()
        if not reclaimed:
            for fd in attempts:
                real_close(fd)  # test cleanup of the simulated leftover


def test_d93_d_the_effective_uid_is_recorded() -> None:
    print(f"\nD93-D euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


@pytest.mark.parametrize("reclaimed", [False, True])
def test_d93_d_a_close_failure_after_a_successful_read(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch, reclaimed: bool
) -> None:
    result: list[Any] = []
    failing = _close_fails(monkeypatch, reclaimed=reclaimed)
    with failing as attempts, pytest.raises(sr.SupervisorRecordError) as caught:
        result.append(_read(where))
    assert result == []  # no bytes when the required cleanup failed
    assert CLOSE_FAILED in str(caught.value)
    assert "synthetic close failure" in str(caught.value)
    assert isinstance(caught.value.__cause__, OSError)
    assert len(attempts) == 1
    assert attempts[0] != where["dir_fd"]


@pytest.mark.parametrize("reclaimed", [False, True])
def test_d93_d_an_acquisition_error_stays_primary(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch, reclaimed: bool
) -> None:
    """The limit error (before reading) is raised; the close failure is a
    note on it."""
    failing = _close_fails(monkeypatch, reclaimed=reclaimed)
    with failing as attempts, pytest.raises(sr.SupervisorRecordLimitError) as caught:
        _read(where, limit=len(DATA) - 1)
    assert str(caught.value) == f"the record exceeds {len(DATA) - 1} bytes"
    notes = getattr(caught.value, "__notes__", [])
    assert any("synthetic close failure" in note for note in notes), notes
    assert len(attempts) == 1


def test_d93_d_a_read_error_stays_primary(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    failing = _close_fails(monkeypatch, reclaimed=True, read_error=True)
    with failing as attempts, pytest.raises(sr.SupervisorRecordError) as caught:
        _read(where)
    assert "cannot be read" in str(caught.value)
    assert "synthetic read failure" in str(caught.value)
    notes = getattr(caught.value, "__notes__", [])
    assert any("synthetic close failure" in note for note in notes), notes
    assert len(attempts) == 1


def test_d93_d_a_successful_read_closes_once(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    closes: list[int] = []
    real_close = os.close

    class OsProxy:
        def __getattr__(self, name: str) -> Any:
            if name == "close":

                def close(n: int) -> None:
                    closes.append(n)
                    real_close(n)

                return close
            return getattr(os, name)

    monkeypatch.setattr(sr, "os", OsProxy())
    try:
        got = _read(where)
    finally:
        monkeypatch.undo()
    assert got.data == DATA
    assert len(closes) == 1
    assert closes[0] != where["dir_fd"]


def test_d93_d_the_reclaimed_descriptor_is_not_closed_again(
    where: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """After a reported close failure the number is never reused by C2:
    another file opened afterwards (it may get the same number) stays open."""
    failing = _close_fails(monkeypatch, reclaimed=True)
    with failing as attempts, pytest.raises(sr.SupervisorRecordError):
        _read(where)
    other = os.open(tmp_path / "other", os.O_WRONLY | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        os.fstat(other)  # still open: nothing closed it behind our back
        assert len(attempts) == 1
    finally:
        os.close(other)
