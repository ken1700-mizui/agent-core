"""D93-B (D92-02, MEDIUM): C3 owns its descriptor until the handle owns it.

D92 (static): ``acquire_lock_at`` built the ``RecordLock`` after its cleanup
scope: a failure while constructing the handle, after ``flock`` succeeded,
left the descriptor open and the record lock held by nobody who could
release it.

Contract now: the acquisition owns the descriptor until the handle is
constructed; construction is inside the same cleanup scope, so any
failure there (including a ``BaseException``) closes this call's
descriptor exactly once, which releases this call's lock (and only it:
another holder's lock is a different open file description). The original
exception propagates; a failure of that close is attached as a note and is
not retried. The borrowed directory descriptor is never closed.

Construction failures are injected (the real constructor cannot fail on
demand); the descriptors are real, so the counts and the reacquisition
after the failure observe actual OS state.
"""

from __future__ import annotations

import errno
import importlib
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from agent_core_supervisor import record as sr

_d91e: Any = importlib.import_module("test_d91_e_lock_at")
rec = _d91e.rec
_acquire: Callable[..., Any] = _d91e._acquire
_path_lock_is_free: Callable[[dict[str, Any]], bool] = _d91e._path_lock_is_free


class InjectedError(Exception):
    pass


class InjectedBaseError(BaseException):
    pass


def _failing_own(error: BaseException) -> Any:
    real: Callable[..., Any] = sr.RecordLock._own

    def own(cls: type, fd: int, identity: Any, lock_name: str) -> Any:
        real(fd, identity, lock_name)  # fully built, then the failure
        raise error

    return classmethod(own)


@contextmanager
def _construction_fails(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> Iterator[None]:
    monkeypatch.setattr(sr.RecordLock, "_own", _failing_own(error))
    try:
        yield
    finally:
        monkeypatch.undo()


class ThreadingProxy:
    """``threading.Lock()`` fails while the handle is being built."""

    def __getattr__(self, name: str) -> Any:
        import threading

        if name == "Lock":

            def lock() -> Any:
                raise MemoryError("synthetic allocation failure")

            return lock
        return getattr(threading, name)


def test_d93_b_the_effective_uid_is_recorded() -> None:
    print(f"\nD93-B euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


@pytest.mark.parametrize("error", [InjectedError("synthetic"), InjectedBaseError("synthetic")])
def test_d93_b_a_construction_failure_releases_the_lock(
    rec: dict[str, Any], monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    """The D92-02 reproduction: the failure comes after ``flock``; the lock
    must be free again and no descriptor left (the fixture counts them)."""
    with _construction_fails(monkeypatch, error), pytest.raises(type(error)) as caught:
        _acquire(rec)
    assert caught.value is error  # the original exception, unchanged
    assert _path_lock_is_free(rec), "the record lock is still held after the failure"
    with _acquire(rec) as again:  # and C3 can take it again
        assert not again.released


def test_d93_b_an_allocation_failure_in_the_handle_releases_the_lock(
    rec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sr, "threading", ThreadingProxy())
    try:
        with pytest.raises(MemoryError, match="synthetic allocation failure"):
            _acquire(rec)
    finally:
        monkeypatch.undo()
    assert _path_lock_is_free(rec)


def test_d93_b_the_cleanup_closes_exactly_once(
    rec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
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

    monkeypatch.setattr(sr.RecordLock, "_own", _failing_own(InjectedError("synthetic")))
    monkeypatch.setattr(sr, "os", OsProxy())
    try:
        with pytest.raises(InjectedError):
            _acquire(rec)
    finally:
        monkeypatch.undo()
    assert len(closes) == 1, closes
    assert closes[0] != rec["dir_fd"]  # never the borrowed descriptor


def test_d93_b_a_failed_cleanup_is_noted_and_not_retried(
    rec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts: list[int] = []
    real_close = os.close

    class OsProxy:
        def __getattr__(self, name: str) -> Any:
            if name == "close":

                def close(n: int) -> None:
                    attempts.append(n)
                    raise OSError(errno.EIO, "synthetic close failure")

                return close
            return getattr(os, name)

    error = InjectedError("synthetic")
    monkeypatch.setattr(sr.RecordLock, "_own", _failing_own(error))
    monkeypatch.setattr(sr, "os", OsProxy())
    try:
        with pytest.raises(InjectedError) as caught:
            _acquire(rec)
    finally:
        monkeypatch.undo()
        for fd in attempts:
            real_close(fd)  # the simulated failure left it open (test cleanup only)
    assert caught.value is error
    assert len(attempts) == 1  # one attempt, never a retry
    notes = getattr(caught.value, "__notes__", [])
    assert any("synthetic close failure" in note for note in notes), notes


def test_d93_b_another_holders_lock_is_untouched(
    rec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed construction while the path lock is free releases only this
    call's lock; with the path lock held, the attempt is refused before any
    handle exists and the holder keeps the lock."""
    holder = sr.acquire_lock(rec["path"])
    try:
        failing = _construction_fails(monkeypatch, InjectedError("synthetic"))
        with failing, pytest.raises(sr.SupervisorRecordBusyError):
            _acquire(rec)
        assert not _path_lock_is_free(rec)  # still held by the holder
    finally:
        os.close(holder)
    assert _path_lock_is_free(rec)
