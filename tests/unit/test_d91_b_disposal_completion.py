"""D91-B (D90-02, LOW): a disposal completes only on CONFIRMED absence.

D90: ``_discard`` decided "the evidence directory is gone" with
``os.path.lexists``, which answers ``False`` when it cannot look (for
example, EACCES because the evidence root lost its search permission). The
owner then skipped the removal, recorded the disposal as complete and
``release`` returned ``True`` while the directory still existed.

Now existence is decided by ``os.lstat`` with explicit errors: only
``FileNotFoundError`` is confirmed absence; a permission or I/O error is
"cannot tell", which is a ``DisposalError`` with the retry state kept
(``failed``) so that a later ``release``/``close`` owns the recovery. The
D86/D87 lease, the D89 single-owner decision under the ledger's mutex, and
cleanup outside that mutex are unchanged.

The real permission failure exists only without the privilege to bypass
directory permissions: under euid 0 the chmod does not deny anything, and
the test says so instead of claiming a reproduction. The injected variant
(a ``PermissionError`` from ``os.lstat`` for the bundle) runs under both
UIDs.
"""

from __future__ import annotations

import errno
import importlib
import os
import shutil
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_trust as trust

_d89: Any = importlib.import_module("test_d89_a_disposal")
stub_replay = _d89.stub_replay
authority = _d89.authority
verifying_replay = _d89.verifying_replay
bounded = _d89.bounded
_fds = _d89._fds
_formal = _d89._formal
_verify = _d89._verify
_clean = _d89._clean
Worker = _d89.Worker
LIMIT: float = _d89.LIMIT
NOT_RETAINED = _d89.NOT_RETAINED


def _release(a: dict[str, Any], bundle: trust.VerifiedRun) -> Any:
    try:
        with bounded():
            return a["launcher"].release(bundle)
    except Exception as exc:  # noqa: BLE001 -- its type is checked by the caller
        return exc


@contextmanager
def _unsearchable(root: Path) -> Iterator[None]:
    mode = root.stat().st_mode & 0o7777
    os.chmod(root, 0o600)  # no search permission
    try:
        yield
    finally:
        os.chmod(root, mode)  # always restored


@contextmanager
def _lstat_fails(monkeypatch: pytest.MonkeyPatch, target: str, err: int) -> Iterator[list[str]]:
    """``os.lstat`` of ``target`` (or anything under it) raises ``err``."""
    real: Callable[..., os.stat_result] = os.lstat
    calls: list[str] = []

    def lstat(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        p = os.fspath(path)
        if isinstance(p, str) and (p == target or p.startswith(target + os.sep)):
            calls.append(p)
            raise OSError(err, os.strerror(err), p)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", lstat)
    try:
        yield calls
    finally:
        monkeypatch.setattr(os, "lstat", real)


def _assert_undetermined_then_recovered(
    a: dict[str, Any], bundle: trust.VerifiedRun, outcome: Any, before: int, reason: str
) -> None:
    where = bundle.evidence_dir
    ledger = a["launcher"].ledger
    assert Path(where).is_dir()  # the evidence was NOT removed ...
    assert type(outcome).__name__ == "DisposalError", (
        f"the disposal reported {outcome!r} while the directory remained"
    )  # ... and that is not reported as completion
    assert reason in str(outcome)
    assert ledger._disposals == {where: "failed"}  # the recovery stays recorded
    assert (ledger._locks, ledger._dirs, ledger._leases) == ({}, {}, set())
    assert _fds() == before - 2  # the retained descriptors were recovered
    with bounded():
        verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, NOT_RETAINED)  # never reusable
    assert a["launcher"].release(bundle) is True  # exactly one recovery ...
    assert not Path(where).exists()
    assert a["launcher"].release(bundle) is False  # ... and only one
    _clean(a)


def test_d91_b_the_effective_uid_is_recorded() -> None:
    print(f"\nD91-B euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d91_b_a_parent_without_search_permission_is_not_confirmed_absence(
    verifying_replay: Any,
) -> None:
    """The D90 reproduction: the evidence root loses its search permission."""
    a = verifying_replay
    bundle = _verify(a)
    before = _fds()
    with _unsearchable(a["root"]):
        try:
            os.lstat(bundle.evidence_dir)
            denied = False
        except PermissionError:
            denied = True
        outcome = _release(a, bundle)
    if not denied:  # euid 0 bypasses directory permissions: nothing is denied
        print("\nD91-B: euid 0 is not denied search; the EACCES case is not reproduced here")
        assert outcome is True
        assert not Path(bundle.evidence_dir).exists()
        _clean(a)
        return
    _assert_undetermined_then_recovered(a, bundle, outcome, before, "PermissionError")


def test_d91_b_an_injected_permission_error_is_not_confirmed_absence(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same failure injected into ``os.lstat`` (both UIDs)."""
    a = verifying_replay
    bundle = _verify(a)
    before = _fds()
    with _lstat_fails(monkeypatch, bundle.evidence_dir, errno.EACCES) as calls:
        outcome = _release(a, bundle)
    assert calls  # existence was asked, and could not be told
    _assert_undetermined_then_recovered(a, bundle, outcome, before, "PermissionError")


def test_d91_b_an_io_error_after_the_removal_is_reported_and_then_confirmed(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The removal ran but its confirmation failed (EIO): not completed; a
    later release confirms the absence once."""
    a = verifying_replay
    bundle = _verify(a)
    where = bundle.evidence_dir
    real_rmtree: Callable[..., Any] = shutil.rmtree
    state = {"removed": False}

    def removing(path: Any, *args: Any, **kwargs: Any) -> Any:
        result = real_rmtree(path, *args, **kwargs)
        if os.fspath(path) == where:
            state["removed"] = True
        return result

    monkeypatch.setattr(shutil, "rmtree", removing)
    real_lstat: Callable[..., os.stat_result] = os.lstat

    def lstat(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        if state["removed"] and os.fspath(path) == where:
            raise OSError(errno.EIO, "synthetic I/O error", where)
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", lstat)
    outcome = _release(a, bundle)
    monkeypatch.setattr(os, "lstat", real_lstat)
    assert not Path(where).exists()  # removed, but not confirmed then
    assert type(outcome).__name__ == "DisposalError", repr(outcome)
    assert "synthetic I/O error" in str(outcome)
    assert a["launcher"].ledger._disposals == {where: "failed"}
    assert a["launcher"].release(bundle) is True  # the absence is now confirmed
    assert a["launcher"].release(bundle) is False
    _clean(a)


def test_d91_b_a_recovery_has_one_owner_and_cleans_up_outside_the_mutex(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retrying a failed disposal is the same atomic ownership decision:
    an overlapping retry is refused, and the owner's removal runs while the
    ledger's mutex is free."""
    a = verifying_replay
    bundle = _verify(a)
    where = bundle.evidence_dir
    with _lstat_fails(monkeypatch, where, errno.EACCES):
        assert type(_release(a, bundle)).__name__ == "DisposalError"
    ledger = a["launcher"].ledger
    reached, go = threading.Event(), threading.Event()
    real_rmtree: Callable[..., Any] = shutil.rmtree
    mutex_free: list[bool] = []

    def removing(path: Any, *args: Any, **kwargs: Any) -> Any:
        if os.fspath(path) == where:
            free = ledger._mutex.acquire(blocking=False)
            if free:
                ledger._mutex.release()
            mutex_free.append(free)
            reached.set()
            assert go.wait(LIMIT), "the test never let the recovery go on"
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", removing)
    owner = Worker(lambda: a["launcher"].release(bundle))
    try:
        assert reached.wait(LIMIT), "the recovery never started its removal"
        loser = _release(a, bundle)
        assert type(loser).__name__ == "DisposalInProgressError", repr(loser)
        assert Path(where).is_dir()
    finally:
        go.set()
    assert owner.join() is True
    assert mutex_free == [True]  # the removal ran outside the ledger's mutex
    _clean(a)


def test_d91_b_a_descriptor_whose_close_failed_is_never_closed_again(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a close error the descriptor number is dropped, not retried:
    it may already be free and reused by someone else."""
    a = verifying_replay
    bundle = _verify(a)
    fd = a["launcher"].ledger._locks[bundle.evidence_dir].fd
    real: Callable[[int], None] = os.close
    attempts: list[int] = []

    def closing(n: int) -> None:
        if n == fd:
            attempts.append(n)
            raise OSError(errno.EIO, "synthetic close failure")
        real(n)

    monkeypatch.setattr(os, "close", closing)
    try:
        outcome = _release(a, bundle)
        assert type(outcome).__name__ == "DisposalError", repr(outcome)
        assert a["launcher"].release(bundle) is False
        a["launcher"].close()
        assert attempts == [fd]  # exactly one attempt, never a blind retry
    finally:
        monkeypatch.setattr(os, "close", real)
        real(fd)  # the synthetic failure left it open
    _clean(a)
