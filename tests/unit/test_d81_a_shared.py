"""D81: the shared D80 correction (target A first; cherry-picked to B).

- D80-01 (MEDIUM): valid retained synthetic evidence did not verify under a
  non-privileged effective UID. Verifying the main record takes the
  supervisor's record lock (``<record>.lock``, opened read-write); the
  authority made EVERY retained file owner-read-only (0400), the lock
  included, so only UID 0 (which bypasses file permissions) could take it.

The correction distinguishes immutable retained evidence from the one
mutable verification-lock file: the lock is exactly
``record.lock_path(evidence.record_path)``, an empty regular file owned by
the effective UID with the supervisor's own mode 0600, created at retention
when the replay did not create it, kept IN the content inventory, and
removed with the bundle. Every other retained file stays exactly 0400.

Content integrity is not file identity: the inventory detects a write to
the lock or its removal, and a symbolic link or a directory in its place is
refused, but content hashes do not establish inode or file identity, and
these tests do not claim otherwise. D83 (``test_d83_a_shared.py``) adds the
lock OBJECT's identity from retention to verification (D82-01) and bounded
special-file rejection (D82-02). The checks hold at verification, not
continuously until use (DR-1, unresolved).

A's tests stand in for the independent replay (it lives on B). Here the
stand-in also VERIFIES its copy of the record the way the real replay does
(``SupervisorRecord.inspect``), which is what creates the lock.
"""

from __future__ import annotations

import hashlib
import importlib
import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import record as sr
from support import e6_evidence as e6
from support import e6_formal_authority as fa
from support import e6_trust as trust
from support import supervisor_world as dsw

# the D76 authority fixtures (the stand-in replay, the authority) and helpers;
# D123 (W-C3a, W62 D-1): over the trusted launcher (``e6_formal_authority``)
_d76: Any = importlib.import_module("test_d76_a_shared")
stub_replay = fa.stub_replay
authority = fa.authority
RECORD_FILES: tuple[str, ...] = _d76.RECORD_FILES
_formal = fa.formal
_verify = fa.verify

EMPTY = hashlib.sha256(b"").hexdigest()
SYNTHETIC = ("synthetic provenance never qualifies",)


@pytest.fixture
def verifying_replay(authority: Any, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The stand-in replay, verifying its copy of the main record as the
    real replay does (it takes, and so creates, the record lock)."""
    module = sys.modules["d76_stub_replay"]
    copy: Callable[..., Any] = module.replay_export

    def replay_export(directory: Path, *, workdir: Path, **kw: Any) -> Any:
        out = copy(directory, workdir=workdir, **kw)
        for name in RECORD_FILES:  # private copies, as the real replay writes them
            os.chmod(workdir / name, 0o600)
        sr.SupervisorRecord.inspect(workdir / "deadline-supervisor.log", dsw.DS_KEY)
        return out

    monkeypatch.setattr(module, "replay_export", replay_export)
    out: dict[str, Any] = authority
    return out


def _lock(bundle: trust.VerifiedRun) -> Path:
    return sr.lock_path(Path(bundle.evidence.record_path))


def _modes(bundle: trust.VerifiedRun) -> dict[str, int]:
    work = Path(bundle.evidence_dir)
    return {
        p.relative_to(work).as_posix(): stat.S_IMODE(p.lstat().st_mode)
        for p in work.rglob("*")
        if not p.is_dir()
    }


def test_d81_the_effective_uid_is_recorded() -> None:
    """The run's actual effective UID (also printed by the runner): the
    regression below is meaningful only without UID 0's permission bypass."""
    print(f"\nD81 euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


# ---------------------------------------------------------------- D80-01: valid evidence


def test_d81_valid_evidence_verifies_before_the_provenance_rejection(
    verifying_replay: Any,
) -> None:
    a = verifying_replay
    bundle = _verify(a)
    assert _lock(bundle).name in dict(bundle.retained)  # the replay took the lock
    first = _formal(a, bundle)
    assert first.result == e6.UNCONFIRMED, first.reasons
    assert first.reasons == SYNTHETIC
    # verifying leaves the retained state unchanged. D123 (W62 D-8): a bundle
    # is formally accepted once, so the state is compared directly and the
    # second acceptance is the D-8 refusal (it was the clean verdict again).
    assert trust._contents(Path(bundle.evidence_dir)) == dict(bundle.retained)
    again = _formal(a, bundle)
    assert (again.result, again.reasons) == (e6.FAIL, fa.ACCEPTED_ONCE)


def test_d81_a_lock_the_replay_did_not_create_is_made_at_retention(authority: Any) -> None:
    """The plain stand-in never takes the lock: the authority creates it at
    retention, so acceptance does not ADD a file to the retained evidence
    (before D81, a second acceptance of the same bundle failed)."""
    a = authority
    bundle = _verify(a)
    assert dict(bundle.retained)[_lock(bundle).name] == EMPTY
    verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    # D123 (W62 D-8): the second acceptance of the bundle is refused as such
    # (it was clean again); that acceptance added no file is compared directly
    assert trust._contents(Path(bundle.evidence_dir)) == dict(bundle.retained)
    verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, fa.ACCEPTED_ONCE)


# ---------------------------------------------------------------- the protection model


def test_d81_the_evidence_is_read_only_and_the_lock_is_the_only_mutable_state(
    verifying_replay: Any,
) -> None:
    a = verifying_replay
    bundle = _verify(a)
    lock = _lock(bundle)
    modes = _modes(bundle)
    assert modes.pop(lock.name) == 0o600
    assert modes
    assert set(modes.values()) == {0o400}
    assert set(dict(bundle.retained)) == {*modes, lock.name}  # the lock is IN the inventory
    info = lock.lstat()
    assert stat.S_ISREG(info.st_mode)
    assert (info.st_uid, info.st_size) == (os.geteuid(), 0)
    assert dict(bundle.retained)[lock.name] == EMPTY
    assert _formal(a, bundle).result == e6.UNCONFIRMED
    assert _modes(bundle) == {**modes, lock.name: 0o600}  # still read-only afterwards


@pytest.mark.parametrize("change", ["record", "head", "diag"])
def test_d81_modified_evidence_is_rejected(verifying_replay: Any, change: str) -> None:
    a = verifying_replay
    bundle = _verify(a)
    name = {"record": "", "head": ".head", "diag": ".diag"}[change]
    path = Path(bundle.evidence_dir, "deadline-supervisor.log" + name)
    os.chmod(path, 0o600)
    data = bytearray(path.read_bytes())
    data[-2] ^= 0x01
    path.write_bytes(bytes(data))
    os.chmod(path, 0o400)  # read-only again: the CONTENT is what differs
    verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    # D123 (W-C3a): the content is C6's (stage 5), so the reason is C6's code
    assert verdict.reasons == (fa.c6_digest(path.name),)


@pytest.mark.parametrize("name", ["deadline-supervisor.log", "deadline-supervisor.log.head",
                                  "deadline-supervisor.log.lock"])  # fmt: skip
def test_d81_deleted_evidence_or_lock_is_rejected(verifying_replay: Any, name: str) -> None:
    a = verifying_replay
    bundle = _verify(a)
    os.remove(Path(bundle.evidence_dir, name))
    verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    assert "retained evidence" in verdict.reasons[0]


@pytest.mark.parametrize(
    "extra",
    ["unexpected.txt", "deadline-supervisor.log.head.lock", "sub/deadline-supervisor.log.lock"],
)
def test_d81_unexpected_files_are_rejected(verifying_replay: Any, extra: str) -> None:
    """Only the one lock is mutable state: no other file, whatever its name
    or place, is excluded from (or allowed into) the verified inventory."""
    a = verifying_replay
    bundle = _verify(a)
    path = Path(bundle.evidence_dir, extra)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    path.touch(mode=0o400)
    verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    # D123 (W-C3a): C6's inventory of the flat directory names the extra entry
    assert verdict.reasons == (fa.c6_extra(extra.split("/")[0]),)


@pytest.mark.parametrize(
    ("name", "mode"),
    [("deadline-supervisor.log", 0o600), ("deadline-supervisor.log.head", 0o644),
     ("deadline-supervisor.log.lock", 0o400), ("deadline-supervisor.log.lock", 0o640)],
)  # fmt: skip
def test_d81_a_changed_permission_is_rejected(verifying_replay: Any, name: str, mode: int) -> None:
    """Unchanged content is not enough: evidence made writable again, or a
    lock whose mode is not the supervisor's 0600, is a changed retention."""
    a = verifying_replay
    bundle = _verify(a)
    os.chmod(Path(bundle.evidence_dir, name), mode)
    verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    assert "retained evidence" in verdict.reasons[0]
    assert "permission" in verdict.reasons[0]


@pytest.mark.parametrize("change", ["written", "symlink", "directory"])
def test_d81_a_changed_lock_is_rejected(verifying_replay: Any, change: str) -> None:
    a = verifying_replay
    bundle = _verify(a)
    lock = _lock(bundle)
    if change == "written":
        lock.write_bytes(b"x")
    else:
        os.remove(lock)
        if change == "symlink":
            lock.symlink_to(Path(bundle.evidence.record_path).name)
        else:
            lock.mkdir(mode=0o700)
    verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    assert "retained evidence" in verdict.reasons[0]


def test_d81_a_retained_file_of_another_owner_is_rejected(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ownership: every retained file is the effective user's (modelled by
    a different effective UID; changing a file's owner needs privilege)."""
    a = verifying_replay
    bundle = _verify(a)
    real = os.geteuid()
    monkeypatch.setattr(os, "geteuid", lambda: real + 1)
    verdict = _formal(a, bundle)
    monkeypatch.undo()
    assert verdict.result == e6.FAIL
    assert "owned" in verdict.reasons[0]


# ---------------------------------------------------------------- mutual exclusion and lifetime


def test_d81_the_lock_still_excludes(verifying_replay: Any) -> None:
    """Mutual exclusion is unchanged: while another holder has the record
    lock, verification is refused (never accepted); once released, it is."""
    a = verifying_replay
    bundle = _verify(a)
    held = sr.acquire_lock(Path(bundle.evidence.record_path))
    try:
        busy = _formal(a, bundle)
    finally:
        os.close(held)
    assert busy.result == e6.FAIL
    # D123 (W-C3a): C6 takes the lock at stage 3 (its code, not the record's)
    assert busy.reasons == (fa.C6_BUSY,)
    after = _formal(a, bundle)
    assert (after.result, after.reasons) == (e6.UNCONFIRMED, SYNTHETIC)


def test_d81_released_evidence_is_never_accepted(verifying_replay: Any) -> None:
    a = verifying_replay
    bundle = _verify(a)
    lock = _lock(bundle)
    assert a["launcher"].release(bundle) is True
    assert not lock.exists()  # the lock ends with the bundle
    verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    # D123 (W-C3a): the lease finds the held objects gone (the reason the
    # retained-evidence check gave before is now the lease's)
    assert verdict.reasons == (fa.NOT_HELD,)


@pytest.mark.parametrize("state", ["written", "symlink"])
def test_d81_an_unusable_lock_at_retention_is_refused(
    authority: Any, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    """The authority never retains a lock it did not verify as an empty
    regular file; nothing is retained for a refused bundle."""
    a = authority
    module = sys.modules["d76_stub_replay"]
    copy: Callable[..., Any] = module.replay_export

    def replay_export(directory: Path, *, workdir: Path, **kw: Any) -> Any:
        out = copy(directory, workdir=workdir, **kw)
        lock = workdir / "deadline-supervisor.log.lock"
        if state == "written":
            lock.write_bytes(b"held")
        else:
            lock.symlink_to("deadline-supervisor.log")
        return out

    monkeypatch.setattr(module, "replay_export", replay_export)
    with pytest.raises(trust.TrustError, match="lock"):
        _verify(a)
    assert list(a["root"].iterdir()) == []
