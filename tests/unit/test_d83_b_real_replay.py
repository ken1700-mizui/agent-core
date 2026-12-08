"""D83 on B: the D82-01/02 regressions with the REAL independent replay.

The shared corrections (``test_d83_a_shared.py``, cherry-picked from A)
hold the retained lock object for the retention and reject special files
without blocking. Here the real replay (``support.e6_replay``) creates the
lock and the P1 journal snapshot, so the cases run on the evidence the D80
reviewer's tests used. Every potentially blocking case runs under the D83
hard alarm.
"""

from __future__ import annotations

import importlib
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import record as sr
from support import e6_evidence as e6
from support import e6_formal_authority as fa
from support import e6_real_world as rw
from support import e6_replay as replay
from support import e6_trust as trust

_d76b: Any = importlib.import_module("test_d76_b_corrections")
_d83: Any = importlib.import_module("test_d83_a_shared")
passed = _d76b.passed
verified = _d76b.verified
_formal = _d76b._formal
bounded = _d83.bounded
_fds = _d83._fds
_equivalent_lock = _d83._equivalent_lock

SYNTHETIC = ("synthetic provenance never qualifies",)


@pytest.fixture
def unverified(tmp_path: Path) -> dict[str, Any]:
    """The D76 B authority with the export retained but no bundle made.
    D124 (W-C3b, D-1): the authority the TRUSTED LAUNCHER drives
    (``e6_real_world``); ``launcher`` is that authority, ``world`` the world."""
    w = rw.make_real_world(tmp_path)
    return {"run": w.run, "launcher": w.launcher._authority, "grant": w.launch.grant,
            "inputs": w.inputs, "export": w.export, "root": w.root, "world": w}  # fmt: skip


def _verify(u: dict[str, Any]) -> trust.VerifiedRun:
    bundle: trust.VerifiedRun = u["world"].verify()
    return bundle


def test_d83_b_the_effective_uid_is_recorded() -> None:
    print(f"\nD83 euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d83_b_the_real_replay_lock_object_is_held(verified: Any) -> None:
    bundle = verified["bundle"]
    lock = trust.verification_lock(bundle.evidence)
    info = lock.lstat()
    held = verified["launcher"].ledger.retained_lock(bundle.evidence_dir)
    assert held == (info.st_dev, info.st_ino)
    with bounded():
        verdict = _formal(verified, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    # D124 (W62 D-8, as A's D123): a bundle is formally accepted once; the
    # second acceptance is refused as such, and the lock object is still held
    with bounded():
        again = _formal(verified, bundle)
    assert (again.result, again.reasons) == (e6.FAIL, fa.ACCEPTED_ONCE)
    assert verified["launcher"].ledger.retained_lock(bundle.evidence_dir) == held


@pytest.mark.parametrize("rename", [False, True], ids=["recreated", "renamed-over"])
def test_d83_b_an_equivalent_but_different_lock_is_rejected(verified: Any, rename: bool) -> None:
    bundle = verified["bundle"]
    lock = trust.verification_lock(bundle.evidence)
    before = lock.lstat()
    _equivalent_lock(lock, rename=rename)
    assert (lock.lstat().st_dev, lock.lstat().st_ino) != (before.st_dev, before.st_ino)
    with bounded():
        verdict = _formal(verified, bundle)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == (
        "the retained evidence: the verification lock is not the retained lock object",
    )


def test_d83_b_normal_lock_contention_is_unchanged(verified: Any) -> None:
    bundle = verified["bundle"]
    held = sr.acquire_lock(Path(bundle.evidence.record_path))
    try:
        with bounded():
            busy = _formal(verified, bundle)
    finally:
        os.close(held)
    assert busy.result == e6.FAIL
    # D124 (W-C3b): C6 takes the lock at stage 3 (its code, not the record's)
    assert busy.reasons == (fa.C6_BUSY,)
    with bounded():
        after = _formal(verified, bundle)
    assert (after.result, after.reasons) == (e6.UNCONFIRMED, SYNTHETIC)


@pytest.mark.parametrize("where", ["extra", "journal"])
def test_d83_b_a_fifo_at_reverification_is_rejected_without_blocking(
    verified: Any, where: str
) -> None:
    bundle = verified["bundle"]
    work = Path(bundle.evidence_dir)
    target = work / ("extra.fifo" if where == "extra" else "p1-journal-final.db")
    if target.exists():
        os.remove(target)
    os.mkfifo(target, 0o600)
    with bounded():
        verdict = _formal(verified, bundle)
    assert verdict.result == e6.FAIL
    assert verdict.reasons[0].startswith("the retained evidence: ")
    if where == "extra":  # D124 (W-C3b): an entry not retained is C6's inventory's
        assert verdict.reasons == (fa.c6_extra("extra.fifo"),)
    else:
        assert "not a regular file" in verdict.reasons[0]


def test_d83_b_a_fifo_at_retention_is_rejected_without_blocking(
    unverified: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    u = unverified
    real: Callable[..., Any] = replay.replay_export

    def replay_export(directory: Path, *, workdir: Path, **kw: Any) -> Any:
        out = real(directory, workdir=workdir, **kw)
        os.mkfifo(workdir / "extra.fifo", 0o600)
        return out

    monkeypatch.setattr(replay, "replay_export", replay_export)
    before = _fds()
    with bounded(), pytest.raises(trust.TrustError, match="not a regular file"):
        _verify(u)
    assert list(u["root"].iterdir()) == []
    assert _fds() == before
    assert u["launcher"].ledger._locks == {}


def test_d83_b_a_released_bundle_recreated_identically_is_rejected(verified: Any) -> None:
    bundle = verified["bundle"]
    work = Path(bundle.evidence_dir)
    copy = work.parent / "copy"
    shutil.copytree(work, copy)
    assert verified["launcher"].release(bundle) is True
    shutil.copytree(copy, work)
    with bounded():
        verdict = _formal(verified, bundle)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == (
        "the retained evidence: the verification lock is not retained by the authority",
    )


def test_d83_b_release_close_and_failure_end_every_hold(
    unverified: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    u = unverified
    before = _fds()
    first, second = _verify(u), _verify(u)
    assert _fds() == before + 4  # D85-B: a lock and a directory object per bundle
    assert u["launcher"].release(first) is True
    u["launcher"].close()
    assert _fds() == before
    assert _formal(u, second).result == e6.FAIL

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise replay.ReplayError("synthetic failure part-way")

    monkeypatch.setattr(replay, "_snapshots", broken)
    with bounded(), pytest.raises(trust.TrustError):
        _verify(u)
    assert _fds() == before
    assert list(u["root"].iterdir()) == []
    assert (u["launcher"].ledger._locks, u["launcher"].ledger._dirs) == ({}, {})
