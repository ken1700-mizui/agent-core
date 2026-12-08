"""D89-A: atomic disposal ownership of a retained bundle (D88 LOW, shared).

D88: ``release`` and ``close`` decided "this bundle is still retained"
(``_live``) OUTSIDE the boundary where the authority ended the holds
(the ledger's mutex). Two overlapping disposals of the same bundle could
both pass that check: one recovered the held descriptors, and the other
-- which recovered nothing -- also removed the evidence directory and
reported success. Neither the descriptor recovery nor the removal had a
single owner.

Now ONE atomic decision, taken under the ledger's mutex together with the
D87 lease check, assigns the disposal to exactly one caller. Only that
owner closes the retained descriptors and removes the directory (outside
the mutex: nothing that may block is done under it). Defined results:

- the owner returns ``True`` (``release``) or returns normally (``close``);
- a losing caller changes nothing: ``DisposalInProgressError`` while the
  owner is disposing of the bundle, ``False`` (``release``) once it is
  gone; ``close`` disposes of everything else it owns first;
- a leased bundle (a verification in progress) is refused as in D87
  (``BundleInUseError``), and a verification started during a disposal is
  refused without holding anything;
- a partial failure (a descriptor that does not close, a directory that is
  not removed) raises ``DisposalError`` after every other step was done;
  the holds are gone, and a later ``release`` retries the removal.

Overlap is made deterministic by pausing the first disposal where it
closes the retained lock descriptor (``threading.Event``; no sleeps).
Every wait and join is bounded; main-thread blocks run under the D83 hard
alarm.
"""

from __future__ import annotations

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

_d87: Any = importlib.import_module("test_d87_a_lease")
stub_replay = _d87.stub_replay
authority = _d87.authority
verifying_replay = _d87.verifying_replay
bounded = _d87.bounded
_fds = _d87._fds
_formal = _d87._formal
_verify = _d87._verify
Worker = _d87.Worker
_independent_lock_is_held = _d87._independent_lock_is_held
LIMIT: float = _d87.LIMIT

SYNTHETIC = ("synthetic provenance never qualifies",)
NOT_RETAINED = ("the retained evidence: the verification lock is not retained by the authority",)


class Removals:
    """Every ``shutil.rmtree`` of an evidence directory, with its thread."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
        self.calls: list[tuple[int, str]] = []
        self.fail_next = 0
        real: Callable[..., Any] = shutil.rmtree

        def removing(path: Any, *args: Any, **kwargs: Any) -> Any:
            if Path(path).parent == root:
                self.calls.append((threading.get_ident(), str(path)))
                if self.fail_next:
                    self.fail_next -= 1
                    raise PermissionError(13, "synthetic removal failure", str(path))
            return real(path, *args, **kwargs)

        monkeypatch.setattr(shutil, "rmtree", removing)


@contextmanager
def paused_at_close(
    monkeypatch: pytest.MonkeyPatch, fd: int, call: Callable[[], Any]
) -> Iterator[tuple[threading.Event, Any]]:
    """Run ``call`` in a worker that stops when it closes ``fd`` (the
    retained lock descriptor), before the descriptor is closed; always let
    it go on and join it."""
    reached, go = threading.Event(), threading.Event()
    real: Callable[[int], None] = os.close
    seen = [False]

    def closing(n: int) -> None:
        if n == fd and not seen[0] and threading.get_ident() != main:
            seen[0] = True
            reached.set()
            assert go.wait(LIMIT), "the test never let the paused disposal go on"
        real(n)

    main = threading.get_ident()
    monkeypatch.setattr(os, "close", closing)
    worker = Worker(call)
    try:
        assert reached.wait(LIMIT), "the disposal never closed the retained lock"
        yield go, worker
    finally:
        go.set()
        worker.thread.join(LIMIT)


def _dispose(a: dict[str, Any], how: str, bundle: trust.VerifiedRun) -> Any:
    return a["launcher"].release(bundle) if how == "release" else a["launcher"].close()


def _clean(a: dict[str, Any]) -> None:
    ledger = a["launcher"].ledger
    assert (ledger._locks, ledger._dirs, ledger._leases) == ({}, {}, set())
    assert ledger._disposals == {}
    assert list(a["root"].iterdir()) == []


def test_d89_a_the_effective_uid_is_recorded() -> None:
    print(f"\nD89-A euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


@pytest.mark.parametrize("first", ["release", "close"])
@pytest.mark.parametrize("second", ["release", "close"])
def test_d89_a_overlapping_disposals_have_exactly_one_owner(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch, first: str, second: str
) -> None:
    """release/release, release/close, close/release, close/close: the
    first disposal is stopped while it recovers the retained descriptors;
    the second must neither remove the directory nor report success."""
    a = verifying_replay
    bundle = _verify(a)
    removals = Removals(monkeypatch, a["root"])
    before = _fds()
    fd = a["launcher"].ledger._locks[bundle.evidence_dir].fd
    with paused_at_close(monkeypatch, fd, lambda: _dispose(a, first, bundle)) as (go, owner):
        loser = threading.get_ident()
        outcome: Any
        try:
            with bounded():
                outcome = _dispose(a, second, bundle)
        except trust.TrustError as exc:
            outcome = exc
        # D88: the caller that recovered nothing must not remove anything
        assert [t for t, _ in removals.calls if t == loser] == [], (
            "a losing disposal caller removed the evidence directory"
        )
        assert Path(bundle.evidence_dir).is_dir()
        assert type(outcome).__name__ == "DisposalInProgressError", repr(outcome)
        assert "being disposed of by another caller" in str(outcome)
        go.set()
        result = owner.join()
    assert result is (True if first == "release" else None)
    assert [t for t, _ in removals.calls] == [owner.thread.ident]  # exactly once, by the owner
    assert _fds() == before - 2
    _clean(a)
    assert a["launcher"].release(bundle) is False  # gone: later callers change nothing


def test_d89_a_a_close_disposes_of_its_own_bundles_before_reporting_the_others(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = verifying_replay
    busy, other = _verify(a), _verify(a)
    removals = Removals(monkeypatch, a["root"])
    fd = a["launcher"].ledger._locks[busy.evidence_dir].fd
    with paused_at_close(monkeypatch, fd, lambda: a["launcher"].release(busy)) as (go, owner):
        raised: BaseException | None = None
        with bounded():
            try:
                a["launcher"].close()
            except Exception as exc:  # noqa: BLE001 -- its type is checked below
                raised = exc
        assert not Path(other.evidence_dir).exists()  # close owned this one
        assert Path(busy.evidence_dir).is_dir(), "close removed a bundle another caller owned"
        assert type(raised).__name__ == "DisposalInProgressError", repr(raised)
        assert busy.evidence_dir in str(raised)
        go.set()
        assert owner.join() is True
    assert sorted(p for _, p in removals.calls) == sorted([busy.evidence_dir, other.evidence_dir])
    _clean(a)


def test_d89_a_a_verification_started_during_a_disposal_holds_nothing(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = verifying_replay
    bundle = _verify(a)
    fd = a["launcher"].ledger._locks[bundle.evidence_dir].fd
    with paused_at_close(monkeypatch, fd, lambda: a["launcher"].release(bundle)) as (go, owner):
        with bounded():
            verdict = _formal(a, bundle)
        assert (verdict.result, verdict.reasons) == (e6.FAIL, NOT_RETAINED)
        assert a["launcher"].ledger._leases == set()
        go.set()
        assert owner.join() is True
    _clean(a)


def test_d89_a_disposal_during_a_verification_is_refused_by_the_lease(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The D87 lease is kept: the ownership decision is refused -- and
    assigns nothing -- while a verification of the bundle is in progress."""
    a = verifying_replay
    bundle = _verify(a)
    # D123: the use is the C6 pipeline's (``e6_cases._accept_verified``; it was ``_accept``)
    with _d87.paused_in(monkeypatch, "use", lambda: _formal(a, bundle)) as (pause, first):
        for how in ("release", "close"):
            with bounded(), pytest.raises(trust.BundleInUseError, match="being verified"):
                _dispose(a, how, bundle)
        assert a["launcher"].ledger._disposals == {}
        assert _independent_lock_is_held(bundle)
        pause.go.set()
        verdict = first.join()
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert a["launcher"].release(bundle) is True
    _clean(a)


def test_d89_a_a_failed_removal_is_reported_and_retried_by_a_later_release(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = verifying_replay
    bundle = _verify(a)
    removals = Removals(monkeypatch, a["root"])
    removals.fail_next = 1
    before = _fds()
    raised: BaseException | None = None
    with bounded():
        try:
            a["launcher"].release(bundle)
        except Exception as exc:  # noqa: BLE001 -- its type is checked below
            raised = exc
    assert _fds() == before - 2  # the descriptors were recovered all the same
    ledger = a["launcher"].ledger
    assert (ledger._locks, ledger._dirs) == ({}, {})
    assert Path(bundle.evidence_dir).is_dir()  # the remaining evidence ...
    with bounded():
        verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, NOT_RETAINED)  # ... is never accepted
    retried = a["launcher"].release(bundle)  # ... and a later release removes it
    assert (retried, Path(bundle.evidence_dir).exists()) == (True, False), (
        "a failed removal was not retried: the evidence was left behind"
    )
    assert len(removals.calls) == 2
    assert type(raised).__name__ == "DisposalError", repr(raised)
    assert "synthetic removal failure" in str(raised)
    assert a["launcher"].release(bundle) is False
    _clean(a)


def test_d89_a_a_descriptor_that_does_not_close_is_reported_after_the_removal(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = verifying_replay
    bundle = _verify(a)
    fd = a["launcher"].ledger._locks[bundle.evidence_dir].fd
    real: Callable[[int], None] = os.close

    def closing(n: int) -> None:
        if n == fd:
            raise OSError(5, "synthetic close failure")
        real(n)

    monkeypatch.setattr(os, "close", closing)
    raised: BaseException | None = None
    try:
        with bounded():
            try:
                a["launcher"].release(bundle)
            except Exception as exc:  # noqa: BLE001 -- its type is checked below
                raised = exc
        assert not Path(bundle.evidence_dir).exists()  # every other step was done
        assert type(raised).__name__ == "DisposalError", repr(raised)
        assert "synthetic close failure" in str(raised)
    finally:
        monkeypatch.setattr(os, "close", real)
        real(fd)  # the synthetic failure left it open
    _clean(a)


def test_d89_a_repeated_bundles_are_disposed_of_once_each_and_the_lease_still_works(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = verifying_replay
    removals = Removals(monkeypatch, a["root"])
    before = _fds()
    for _ in range(3):
        bundle = _verify(a)
        with bounded():
            verdict = _formal(a, bundle)
        assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
        assert a["launcher"].release(bundle) is True
        assert a["launcher"].release(bundle) is False
    assert len(removals.calls) == 3
    assert _fds() == before
    _clean(a)
