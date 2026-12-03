"""D93-C (D92-03, LOW): a released RecordLock is never used as held.

D92 (static): ``__enter__`` returned an already released handle, and
``verify_named`` checked ``released`` only BEFORE looking the entry up, so
a release that happened during the lookup still produced a successful
verification of a released handle.

Contract now (linearization by the handle's internal mutex; no system call
is made while it is held):

- ``release`` linearizes when it marks the handle released (under the
  mutex); the descriptor is closed afterwards, outside the mutex. Repeated
  releases are no-ops.
- ``__enter__`` linearizes at its check under the mutex: a handle released
  before that point is refused (``SupervisorRecordError``); ``__exit__``
  releases (a no-op if it is already released).
- ``verify_named`` linearizes at a final check under the mutex AFTER the
  lookup: it succeeds only if the entry named the locked inode and the
  handle had not been released by that point. A release concurrent with
  the lookup therefore makes it fail.
- A successful ``verify_named`` says nothing about later: the handle can be
  released right after it returns. Protecting an actual consumption against
  a concurrent release or disposal is the job of C6's lease, not of
  ``RecordLock`` (no lease is implemented here).

The concurrency fixtures are deterministic: the release is injected at a
known point of the lookup (same thread), or a second thread is held at
that point by events with bounded waits.
"""

from __future__ import annotations

import importlib
import os
import threading
from collections.abc import Callable
from typing import Any

import pytest

from agent_core_supervisor import record as sr

_d91e: Any = importlib.import_module("test_d91_e_lock_at")
rec = _d91e.rec
_acquire: Callable[..., Any] = _d91e._acquire
_path_lock_is_free: Callable[[dict[str, Any]], bool] = _d91e._path_lock_is_free
LIMIT = 10.0
RELEASED = "the record lock was released"


class StatHook:
    """``os.stat`` of the lock entry runs ``hook`` first (other calls pass)."""

    def __init__(self, hook: Callable[[], None]) -> None:
        self._hook = hook

    def __getattr__(self, name: str) -> Any:
        if name == "stat":

            def stat(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
                if path == "ds.log.lock":
                    self._hook()
                return os.stat(path, *args, **kwargs)

            return stat
        return getattr(os, name)


def test_d93_c_the_effective_uid_is_recorded() -> None:
    print(f"\nD93-C euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d93_c_entering_a_released_handle_is_refused(rec: dict[str, Any]) -> None:
    held = _acquire(rec)
    held.release()
    with pytest.raises(sr.SupervisorRecordError, match=RELEASED), held:
        raise AssertionError("entered a released handle")
    assert held.released
    assert _path_lock_is_free(rec)


def test_d93_c_release_inside_the_context_then_exit(rec: dict[str, Any]) -> None:
    with _acquire(rec) as held:
        held.release()
        assert held.released
        assert _path_lock_is_free(rec)
    held.release()  # repeated: nothing


def test_d93_c_verify_named_after_release_fails(rec: dict[str, Any]) -> None:
    held = _acquire(rec)
    held.verify_named(rec["dir_fd"])
    held.release()
    with pytest.raises(sr.SupervisorRecordError, match=RELEASED):
        held.verify_named(rec["dir_fd"])


def test_d93_c_a_release_during_the_lookup_fails_verify_named(
    rec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The D92-03 reproduction: the handle is released while
    ``verify_named`` looks its entry up (same thread, deterministic)."""
    held = _acquire(rec)
    monkeypatch.setattr(sr, "os", StatHook(held.release))
    try:
        with pytest.raises(sr.SupervisorRecordError, match=RELEASED):
            held.verify_named(rec["dir_fd"])
    finally:
        monkeypatch.undo()
    assert held.released
    assert _path_lock_is_free(rec)


def test_d93_c_a_concurrent_release_during_the_lookup_fails_verify_named(
    rec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another thread releases while the verifying thread is held inside
    the lookup; the verification must fail. A release that waited on the
    verifier would deadlock here (bounded by the events' timeouts)."""
    held = _acquire(rec)
    reached, go = threading.Event(), threading.Event()
    outcome: list[BaseException | None] = []

    def hold() -> None:
        reached.set()
        assert go.wait(LIMIT), "the test never let the lookup go on"

    def verify() -> None:
        try:
            held.verify_named(rec["dir_fd"])
            outcome.append(None)
        except BaseException as exc:  # noqa: BLE001 -- recorded and checked
            outcome.append(exc)

    monkeypatch.setattr(sr, "os", StatHook(hold))
    verifier = threading.Thread(target=verify)
    try:
        verifier.start()
        assert reached.wait(LIMIT), "the lookup never started"
        releaser = threading.Thread(target=held.release)
        releaser.start()
        releaser.join(LIMIT)
        assert not releaser.is_alive(), "release waited for the verifier's lookup"
    finally:
        go.set()
        verifier.join(LIMIT)
        monkeypatch.undo()
    assert not verifier.is_alive()
    assert len(outcome) == 1
    assert isinstance(outcome[0], sr.SupervisorRecordError), outcome
    assert RELEASED in str(outcome[0])
    assert _path_lock_is_free(rec)


def test_d93_c_a_successful_verification_does_not_hold_the_lock_afterwards(
    rec: dict[str, Any],
) -> None:
    """Documented boundary: ``verify_named`` is a check at one point; the
    handle can be released right after it (only C6's lease protects use)."""
    held = _acquire(rec)
    held.verify_named(rec["dir_fd"])
    held.release()
    assert _path_lock_is_free(rec)
