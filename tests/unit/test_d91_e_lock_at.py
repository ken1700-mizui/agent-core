"""D91-E (C3, OD-87-6, OD-87-9): descriptor-relative record locking.

``acquire_lock_at(dir_fd, record_name, *, policy, expected=None,
dir_identity=None) -> RecordLock`` takes the SAME lock as the path API
(``acquire_lock``/``SupervisorRecord.open``/``inspect``): an exclusive
``flock`` on ``<record_name>.lock`` in the directory ``dir_fd``. The contract
tested here:

- the lock file name is ``record_name + ".lock"`` (``lock_path``'s rule);
  ``record_name`` is one path component;
- the lock file must ALREADY exist (it is created only by the path API /
  ``SupervisorRecord.create``); it is looked up without following a link,
  must be a regular file with one link, the policy's owner, no forbidden
  mode bit, and the ``expected`` inode when given; it is opened read-only
  (``O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC``), never created, truncated or written;
- ``flock(LOCK_EX|LOCK_NB)``: contention is refused at once
  (``SupervisorRecordBusyError``, OD-87-9) without touching the other
  holder's lock; after locking, the entry must still name the locked inode;
- the returned ``RecordLock`` alone owns its descriptor (not exposed, not
  copyable); ``release`` closes it once (idempotent, thread-safe; a failed
  close is reported and never retried); every failed acquisition closes the
  descriptor it opened; the borrowed ``dir_fd`` is never closed.

Cooperative only: a ``flock`` excludes holders of the SAME inode. Two
different inodes with the same file name do not exclude each other, so the
lock's identity must be kept (``expected``/``verify_named``) for the whole
protected lifecycle.
"""

from __future__ import annotations

import copy
import errno
import os
import pickle
import threading
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import record as sr
from agent_core_supervisor.record import SupervisorRecord, lock_path

KEY = b"d91-record-key-0123456789abcdef!"


def _open_fds() -> int:
    return len(os.listdir("/proc/self/fd"))


@pytest.fixture
def rec(tmp_path: Path) -> Iterator[dict[str, Any]]:
    d = tmp_path / "ds"
    path = d / "ds.log"
    SupervisorRecord.create(path, KEY).close()  # the record, its head and its lock file
    dir_fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    before = _open_fds()
    try:
        yield {"dir": d, "path": path, "lock": lock_path(path), "dir_fd": dir_fd}
        assert _open_fds() == before, "a descriptor was left open"
        os.fstat(dir_fd)  # the borrowed descriptor is still open
    finally:
        os.close(dir_fd)


def _policy(**change: Any) -> Any:
    return sr.OwnershipPolicy(**{"uid": os.geteuid(), "forbidden_mode": 0o077, **change})


def _acquire(r: dict[str, Any], name: str = "ds.log", **kwargs: Any) -> Any:
    args: dict[str, Any] = {"policy": _policy(), **kwargs}
    return sr.acquire_lock_at(r["dir_fd"], name, **args)


def _error(call: Callable[[], Any]) -> tuple[str, str]:
    try:
        held = call()
    except Exception as exc:  # noqa: BLE001 -- the type and message are checked
        return type(exc).__name__, str(exc)
    held.release()
    raise AssertionError("no error")


def _path_lock_is_free(r: dict[str, Any]) -> bool:
    try:
        fd = sr.acquire_lock(r["path"])
    except sr.SupervisorRecordBusyError:
        return False
    os.close(fd)
    return True


class FcntlProxy:
    def __init__(self, flock: Callable[[int, int], None]) -> None:
        self._flock = flock

    def __getattr__(self, name: str) -> Any:
        import fcntl

        return self._flock if name == "flock" else getattr(fcntl, name)


def test_d91_e_the_effective_uid_is_recorded() -> None:
    print(f"\nD91-E euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d91_e_an_existing_path_lock_blocks_acquire_lock_at(rec: dict[str, Any]) -> None:
    fd = sr.acquire_lock(rec["path"])
    try:
        assert _error(lambda: _acquire(rec)) == (
            "SupervisorRecordBusyError",
            "another holder holds the record lock",
        )
    finally:
        os.close(fd)
    held = _acquire(rec)
    held.release()


def test_d91_e_acquire_lock_at_blocks_the_path_api(rec: dict[str, Any]) -> None:
    held = _acquire(rec)
    try:
        assert not _path_lock_is_free(rec)
        with pytest.raises(sr.SupervisorRecordBusyError):
            SupervisorRecord.open(rec["path"], KEY)
        with pytest.raises(sr.SupervisorRecordBusyError):
            SupervisorRecord.inspect(rec["path"], KEY)
    finally:
        held.release()
    assert _path_lock_is_free(rec)
    SupervisorRecord.open(rec["path"], KEY).close()


def test_d91_e_independent_attempts_exclude_each_other(rec: dict[str, Any]) -> None:
    first = _acquire(rec)
    try:
        assert _error(lambda: _acquire(rec))[0] == "SupervisorRecordBusyError"
        assert not _path_lock_is_free(rec)  # the refused attempt unlocked nothing
        assert not first.released
    finally:
        first.release()
    with _acquire(rec) as again:  # release, then reacquisition
        assert not again.released
        assert not _path_lock_is_free(rec)
    assert again.released
    assert _path_lock_is_free(rec)


def test_d91_e_release_is_once_idempotent_and_thread_safe(
    rec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    held = _acquire(rec)
    closes: list[int] = []
    real_close = os.close
    gate = threading.Barrier(4)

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

        def release() -> None:
            gate.wait(5)
            held.release()

        threads = [threading.Thread(target=release) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)
    finally:
        monkeypatch.undo()
    assert len(closes) == 1
    assert held.released
    held.release()  # again: nothing
    assert _path_lock_is_free(rec)


def test_d91_e_a_failed_close_is_reported_and_not_retried(
    rec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    held = _acquire(rec)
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

    monkeypatch.setattr(sr, "os", OsProxy())
    try:
        with pytest.raises(sr.SupervisorRecordError, match="synthetic close failure"):
            held.release()
        held.release()  # not retried
        assert len(attempts) == 1
        assert held.released
    finally:
        monkeypatch.undo()
        real_close(attempts[0])  # the synthetic failure left it open


def test_d91_e_the_descriptor_is_not_exposed_or_copied(rec: dict[str, Any]) -> None:
    with _acquire(rec) as held:
        assert not hasattr(held, "fd")
        assert not hasattr(held, "fileno")
        for duplicate in (copy.copy, copy.deepcopy, pickle.dumps):
            with pytest.raises(TypeError):
                duplicate(held)


def test_d91_e_the_lock_identity_is_the_retained_inode(rec: dict[str, Any]) -> None:
    info = os.stat(rec["lock"])
    expected = sr.FileIdentity(info.st_dev, info.st_ino)
    with _acquire(rec, expected=expected) as held:
        assert held.identity == expected
        held.verify_named(rec["dir_fd"])
    assert _error(lambda: _acquire(rec, expected=sr.FileIdentity(info.st_dev, 1))) == (
        "SupervisorRecordError",
        "the record lock is not the expected file",
    )


def test_d91_e_a_replaced_lock_file_is_another_lock(rec: dict[str, Any]) -> None:
    """Same name, different inode: no mutual exclusion. ``expected`` keeps
    the retained identity; without it, the new inode is (wrongly) free."""
    info = os.stat(rec["lock"])
    retained = sr.FileIdentity(info.st_dev, info.st_ino)
    old = sr.acquire_lock(rec["path"])  # a holder of the ORIGINAL inode
    try:
        new = rec["dir"] / "new.lock"
        new.write_bytes(b"")
        os.chmod(new, 0o600)
        os.replace(new, rec["lock"])
        assert _error(lambda: _acquire(rec, expected=retained)) == (
            "SupervisorRecordError",
            "the record lock is not the expected file",
        )
        with _acquire(rec) as other:  # the new inode: both "hold the lock"
            assert other.identity != retained
            other.verify_named(rec["dir_fd"])  # it is the inode the name now gives
    finally:
        os.close(old)


def test_d91_e_verify_named_detects_a_later_replacement(rec: dict[str, Any]) -> None:
    with _acquire(rec) as held:
        held.verify_named(rec["dir_fd"])
        os.rename(rec["lock"], rec["dir"] / "moved.lock")
        with pytest.raises(sr.SupervisorRecordError, match="no longer named"):
            held.verify_named(rec["dir_fd"])
        os.rename(rec["dir"] / "moved.lock", rec["lock"])


def test_d91_e_a_replacement_during_acquisition_is_refused(
    rec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    import fcntl

    new = rec["dir"] / "new.lock"
    new.write_bytes(b"")
    os.chmod(new, 0o600)

    def flock(fd: int, op: int) -> None:
        fcntl.flock(fd, op)
        os.replace(new, rec["lock"])  # after the lock, before the check

    monkeypatch.setattr(sr, "fcntl", FcntlProxy(flock))
    try:
        result = _error(lambda: _acquire(rec))
    finally:
        monkeypatch.undo()
    assert result == ("SupervisorRecordError", "the record lock was replaced while it was acquired")
    assert _path_lock_is_free(rec)  # (the new inode) and nothing is held


def test_d91_e_a_flock_failure_closes_the_descriptor(
    rec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def flock(fd: int, op: int) -> None:
        raise OSError(errno.EIO, "synthetic flock failure")

    monkeypatch.setattr(sr, "fcntl", FcntlProxy(flock))
    try:
        kind, message = _error(lambda: _acquire(rec))
    finally:
        monkeypatch.undo()
    assert kind == "SupervisorRecordError"
    assert "synthetic flock failure" in message  # (the fixture checks the descriptors)


def test_d91_e_the_lock_file_is_never_created_or_changed(rec: dict[str, Any]) -> None:
    rec["lock"].write_bytes(b"lock contents")
    before = os.stat(rec["lock"])
    with _acquire(rec):
        pass
    after = os.stat(rec["lock"])
    assert rec["lock"].read_bytes() == b"lock contents"
    assert (after.st_size, after.st_mtime_ns, after.st_ino) == (
        before.st_size,
        before.st_mtime_ns,
        before.st_ino,
    )
    rec["lock"].unlink()
    assert _error(lambda: _acquire(rec)) == (
        "SupervisorRecordError",
        "the record lock is missing",
    )
    assert not rec["lock"].exists()  # not created


def test_d91_e_foreign_owner_permissions_and_links_are_refused(rec: dict[str, Any]) -> None:
    assert _error(lambda: _acquire(rec, policy=_policy(uid=os.geteuid() + 1))) == (
        "SupervisorRecordError",
        "the record lock is not owned by the expected user",
    )
    os.chmod(rec["lock"], 0o644)
    assert _error(lambda: _acquire(rec)) == (
        "SupervisorRecordError",
        "the record lock has a forbidden permission bit",
    )
    os.chmod(rec["lock"], 0o600)
    os.link(rec["lock"], rec["dir"] / "second")
    assert _error(lambda: _acquire(rec)) == (
        "SupervisorRecordError",
        "the record lock has more than one link",
    )


@pytest.mark.parametrize("kind", ["symlink", "dangling", "directory", "fifo"])
def test_d91_e_unsupported_lock_entries_are_refused(rec: dict[str, Any], kind: str) -> None:
    lock = rec["lock"]
    lock.unlink()
    if kind == "symlink":
        os.symlink("ds.log", lock)
    elif kind == "dangling":
        os.symlink("nowhere", lock)
    elif kind == "directory":
        lock.mkdir()
    else:
        os.mkfifo(lock, 0o600)
    expected = "a symbolic link" if kind in ("symlink", "dangling") else "not a regular file"
    assert _error(lambda: _acquire(rec)) == (
        "SupervisorRecordError",
        f"the record lock is {expected}",
    )


@pytest.mark.parametrize(
    ("name", "error"),
    [
        ("", "ValueError"),
        (".", "ValueError"),
        ("..", "ValueError"),
        ("a/b", "ValueError"),
        ("/ds.log", "ValueError"),
        ("ds\x00log", "ValueError"),
        (b"ds.log", "TypeError"),
    ],
)
def test_d91_e_only_one_path_component_is_accepted(
    rec: dict[str, Any], name: Any, error: str
) -> None:
    assert _error(partial(_acquire, rec, name))[0] == error


def test_d91_e_invalid_arguments_and_directories_are_refused(rec: dict[str, Any]) -> None:
    assert _error(lambda: _acquire(rec, policy=None))[0] == "TypeError"
    assert _error(lambda: _acquire(rec, expected=(1, 2)))[0] == "TypeError"
    assert _error(lambda: _acquire(rec, dir_identity=sr.FileIdentity(0, 0))) == (
        "SupervisorRecordError",
        "the directory descriptor is not the expected directory",
    )
    fd = os.open(rec["path"], os.O_RDONLY)
    try:
        policy = _policy()
        assert _error(lambda: sr.acquire_lock_at(fd, "ds.log", policy=policy)) == (
            "SupervisorRecordError",
            "the directory descriptor is not a directory",
        )
    finally:
        os.close(fd)


def test_d91_e_the_lock_file_is_opened_read_only_without_blocking(
    rec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[int] = []

    class OsProxy:
        def __getattr__(self, name: str) -> Any:
            if name == "open":

                def open_(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
                    opened.append(flags)
                    return os.open(path, flags, *args, **kwargs)

                return open_
            return getattr(os, name)

    monkeypatch.setattr(sr, "os", OsProxy())
    try:
        held = _acquire(rec)
    finally:
        monkeypatch.undo()
    held.release()
    assert len(opened) == 1
    flags = opened[0]
    for flag in (os.O_NOFOLLOW, os.O_NONBLOCK, os.O_CLOEXEC, os.O_NOCTTY):
        assert flags & flag
    assert flags & os.O_ACCMODE == os.O_RDONLY
    for flag in (os.O_CREAT, os.O_TRUNC, os.O_APPEND):
        assert not flags & flag
