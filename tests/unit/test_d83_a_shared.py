"""D83: the shared D82 corrections (target A first; cherry-picked to B).

- D82-01 (MEDIUM): retained lock identity. The D81 checks bind the lock's
  CONTENT, owner and mode, not the lock OBJECT: a different empty regular
  file of the same owner and mode at the same path was accepted, and so
  was a released bundle whose directory was recreated with equivalent
  content. The authority now establishes the lock's identity when it makes
  the bundle and HOLDS the lock object open (read-only, no flock) for the
  whole retention, so the identity it compares at verification cannot be
  reused by another file; the hold ends with the bundle.
- D82-02 (MEDIUM): bounded special-file rejection. Hashing opened every
  retained entry for reading; a FIFO blocked indefinitely. Entries are now
  checked without following links and opened without blocking, only
  regular files are read, and each read is bounded.

Every case that could block runs under a hard alarm (``bounded``), so a
regression fails with ``BoundExceeded`` instead of hanging. It is a
``BaseException`` on purpose: the code under test handles ``OSError`` (of
which ``TimeoutError`` is one), and a bound it could catch would be no bound.

Retention-to-verification identity is NOT verification-to-use
consistency: what happens between this verification and the record's use
by ``_accept`` remains DR-1 (unresolved).
"""

from __future__ import annotations

import gc
import importlib
import os
import shutil
import signal
import stat
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from typing import Any

import pytest

from agent_core_supervisor import record as sr
from support import e6_evidence as e6
from support import e6_formal_authority as fa
from support import e6_trust as trust
from support.e6_observations import ObservationError

# the D81/D76 authority fixtures (the stand-in replay that verifies its copy
# of the record, the authority) and helpers
_d81: Any = importlib.import_module("test_d81_a_shared")
stub_replay = _d81.stub_replay
authority = _d81.authority
verifying_replay = _d81.verifying_replay
_formal = _d81._formal
_verify = _d81._verify

SYNTHETIC = ("synthetic provenance never qualifies",)
LIMIT = 10.0  # seconds: far above any case here, far below "indefinite"


class BoundExceeded(BaseException):
    """A bounded block ran out of time (never caught by the code under test)."""


@contextmanager
def bounded(seconds: float = LIMIT) -> Iterator[None]:
    """A hard bound on a block of the test (main thread, SIGALRM): an
    interrupted blocking call raises ``BoundExceeded`` out of the block."""

    def expired(signum: int, frame: FrameType | None) -> None:
        raise BoundExceeded(f"the bounded block exceeded {seconds} s")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _fds() -> int:
    """The number of descriptors this process holds open. D85: earlier
    tests' unreleased ledgers are collected first, so that their finalizers
    (which close the objects they hold) cannot run in the middle of a count."""
    gc.collect()
    return len(os.listdir("/proc/self/fd"))


def _lock(bundle: trust.VerifiedRun) -> Path:
    return sr.lock_path(Path(bundle.evidence.record_path))


def _equivalent_lock(lock: Path, *, rename: bool) -> None:
    """Put a DIFFERENT object at the lock's path with the same path,
    content (empty), owner and mode."""
    if rename:
        other = lock.with_name("replacement")
        other.touch(mode=0o600)
        os.chmod(other, 0o600)
        os.replace(other, lock)
    else:
        os.remove(lock)
        lock.touch(mode=0o600)
        os.chmod(lock, 0o600)


def _replay_adding(monkeypatch: pytest.MonkeyPatch, add: Callable[[Path], None]) -> None:
    """The stand-in replay, leaving ``add(workdir)`` in the retained work."""
    module = sys.modules["d76_stub_replay"]
    copy: Callable[..., Any] = module.replay_export

    def replay_export(directory: Path, *, workdir: Path, **kw: Any) -> Any:
        out = copy(directory, workdir=workdir, **kw)
        add(workdir)
        return out

    monkeypatch.setattr(module, "replay_export", replay_export)


def test_d83_the_effective_uid_is_recorded() -> None:
    print(f"\nD83 euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d83_the_bound_itself_interrupts_a_blocking_open(tmp_path: Path) -> None:
    """The bound is real: an open of a FIFO with no writer blocks, and the
    alarm ends it."""
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo, 0o600)
    with pytest.raises(BoundExceeded), bounded(0.5):
        os.close(os.open(fifo, os.O_RDONLY))


# ---------------------------------------------------------------- D82-01: lock identity


def test_d83_valid_evidence_is_still_accepted_then_synthetic(verifying_replay: Any) -> None:
    a = verifying_replay
    with bounded():
        bundle = _verify(a)
        verdict = _formal(a, bundle)
        assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
        # D123 (W62 D-8): a bundle is formally accepted once (the second
        # acceptance was clean again); a second bundle is accepted as before
        verdict = _formal(a, bundle)
        assert (verdict.result, verdict.reasons) == (e6.FAIL, fa.ACCEPTED_ONCE)
        verdict = _formal(a, _verify(a))
        assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)


def test_d83_the_retained_lock_identity_is_established_and_held(verifying_replay: Any) -> None:
    a = verifying_replay
    bundle = _verify(a)
    held = a["launcher"].ledger.retained_lock(bundle.evidence_dir)
    info = _lock(bundle).lstat()
    assert held == (info.st_dev, info.st_ino)


@pytest.mark.parametrize("rename", [False, True], ids=["recreated", "renamed-over"])
def test_d83_an_equivalent_but_different_lock_is_rejected(
    verifying_replay: Any, rename: bool
) -> None:
    """Same path, content, owner and permissions -- a different object."""
    a = verifying_replay
    bundle = _verify(a)
    lock = _lock(bundle)
    before = lock.lstat()
    _equivalent_lock(lock, rename=rename)
    after = lock.lstat()
    assert trust.sha256_file(lock) == dict(bundle.retained)[lock.name]  # same content
    assert (after.st_uid, stat.S_IMODE(after.st_mode), after.st_size) == (
        before.st_uid, stat.S_IMODE(before.st_mode), before.st_size,
    )  # fmt: skip
    assert (after.st_dev, after.st_ino) != (before.st_dev, before.st_ino)
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == (
        "the retained evidence: the verification lock is not the retained lock object",
    )


def test_d83_normal_lock_contention_is_unchanged(verifying_replay: Any) -> None:
    """The authority's hold is NOT a lock: the supervisor's record lock is
    taken and contended exactly as before."""
    a = verifying_replay
    bundle = _verify(a)
    held = sr.acquire_lock(Path(bundle.evidence.record_path))  # free while retained
    try:
        with bounded():
            busy = _formal(a, bundle)
    finally:
        os.close(held)
    assert busy.result == e6.FAIL
    # D123 (W-C3a): C6 takes the lock at stage 3 (its code, not the record's)
    assert busy.reasons == (fa.C6_BUSY,)
    with bounded():
        after = _formal(a, bundle)
    assert (after.result, after.reasons) == (e6.UNCONFIRMED, SYNTHETIC)


def test_d83_a_released_bundle_recreated_identically_is_rejected(verifying_replay: Any) -> None:
    """Release ends the retention: a directory recreated afterwards at the
    same path with the same content and modes is not the retained evidence."""
    a = verifying_replay
    bundle = _verify(a)
    work = Path(bundle.evidence_dir)
    copy = work.parent / "copy"
    shutil.copytree(work, copy)
    assert a["launcher"].release(bundle) is True
    shutil.copytree(copy, work)  # same names, content, owner and modes
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == (
        "the retained evidence: the verification lock is not retained by the authority",
    )


def test_d83_released_evidence_is_never_accepted(verifying_replay: Any) -> None:
    a = verifying_replay
    bundle = _verify(a)
    assert a["launcher"].release(bundle) is True
    assert a["launcher"].ledger.retained_lock(bundle.evidence_dir) is None
    verdict = _formal(a, bundle)
    # D123 (W-C3a): the lease finds the held objects gone (the reason the
    # retained-evidence check gave before is now the lease's)
    assert verdict.reasons == (fa.NOT_HELD,)


# ---------------------------------------------------------------- D82-02: special files


def _fifo(path: Path) -> None:
    os.mkfifo(path, 0o600)


@pytest.mark.parametrize("name", ["extra.fifo", "deadline-supervisor.log.diag.fifo"])
def test_d83_a_fifo_at_retention_is_rejected_without_blocking(
    authority: Any, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    a = authority
    _replay_adding(monkeypatch, lambda work: _fifo(work / name))
    before = _fds()
    with bounded(), pytest.raises(trust.TrustError, match="not a regular file"):
        _verify(a)
    assert list(a["root"].iterdir()) == []  # nothing retained
    assert _fds() == before  # no descriptor left open by the refusal


@pytest.mark.parametrize("where", ["extra", "lock", "evidence"])
def test_d83_a_fifo_at_reverification_is_rejected_without_blocking(
    verifying_replay: Any, where: str
) -> None:
    a = verifying_replay
    bundle = _verify(a)
    work = Path(bundle.evidence_dir)
    target = {
        "extra": work / "extra.fifo",
        "lock": _lock(bundle),
        "evidence": work / "deadline-supervisor.log.diag.head",
    }[where]
    if target.exists():
        os.remove(target)
    _fifo(target)
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    assert verdict.reasons[0].startswith("the retained evidence: ")
    if where == "extra":  # D123 (W-C3a): an entry not retained is C6's inventory's
        assert verdict.reasons == (fa.c6_extra("extra.fifo"),)
    else:
        assert "not a regular file" in verdict.reasons[0]


def test_d83_hashing_is_bounded_in_size(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "big"
    path.write_bytes(b"x" * 64)
    monkeypatch.setattr(trust, "MAX_RETAINED_FILE", 32)
    with bounded(), pytest.raises(trust.TrustError, match="larger than its bound"):
        trust.sha256_file(path)


def test_d83_the_inventory_is_bounded_in_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for i in range(5):
        (tmp_path / f"f{i}").write_bytes(b"")
    monkeypatch.setattr(trust, "MAX_RETAINED_ENTRIES", 4)
    with bounded(), pytest.raises(trust.TrustError, match="more than"):
        trust._contents(tmp_path)


def test_d83_a_symlink_is_still_refused(verifying_replay: Any) -> None:
    a = verifying_replay
    bundle = _verify(a)
    (Path(bundle.evidence_dir) / "link").symlink_to("deadline-supervisor.log")
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    # D123 (W-C3a): an entry not retained is refused by C6's inventory of the
    # flat directory (it is never followed)
    assert verdict.reasons == (fa.c6_extra("link"),)


# ---------------------------------------------------------------- resource cleanup


def test_d83_release_and_close_end_every_hold(verifying_replay: Any) -> None:
    a = verifying_replay
    before = _fds()
    first, second = _verify(a), _verify(a)
    assert _fds() == before + 4  # D85-B: the lock and directory objects of each bundle
    assert a["launcher"].release(first) is True
    assert _fds() == before + 2
    a["launcher"].close()
    assert _fds() == before
    assert a["launcher"].ledger.retained_lock(second.evidence_dir) is None
    assert _formal(a, second).result == e6.FAIL


def test_d83_a_failure_after_the_lock_is_held_releases_it(
    authority: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exceptional cleanup: the bundle fails after the authority took hold
    of the lock; the hold ends and nothing is retained."""
    a = authority

    def failing(evidence: Any) -> str:
        raise ObservationError("synthetic failure after the hold")

    monkeypatch.setattr(trust, "digest", failing)
    before = _fds()
    with bounded(), pytest.raises(trust.TrustError, match="synthetic failure after the hold"):
        _verify(a)
    assert _fds() == before
    assert list(a["root"].iterdir()) == []
    assert a["launcher"].ledger._locks == {}
