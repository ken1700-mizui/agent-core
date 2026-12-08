"""D81 on B: the D80-01 regression with the REAL independent replay.

The shared correction (``test_d81_a_shared.py``, cherry-picked from A)
keeps the main record's verification lock usable without UID 0. Here the
real replay (``support.e6_replay``) creates that lock when it verifies its
private copy of the record, so these cases exercise the lock exactly as
the D80 reviewer's failing tests did.
"""

from __future__ import annotations

import hashlib
import importlib
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import record as sr
from support import e6_evidence as e6
from support import e6_formal_authority as fa
from support import e6_trust as trust

# the D76 B fixtures: a passed FC-08 run, exported and verified by the
# authority with the real replay. D124 (W-C3b, W62 D-1): the authority is the
# TRUSTED LAUNCHER's (``e6_real_world``); the formal acceptance uses the
# retained evidence through the C6 pipeline, so the reasons of a refused
# acceptance are C6's (as on A since D123: ``e6_formal_authority``)
_d76b: Any = importlib.import_module("test_d76_b_corrections")
passed = _d76b.passed
verified = _d76b.verified
_formal = _d76b._formal

EMPTY = hashlib.sha256(b"").hexdigest()
SYNTHETIC = ("synthetic provenance never qualifies",)


def _modes(work: Path) -> dict[str, int]:
    return {
        p.relative_to(work).as_posix(): stat.S_IMODE(p.lstat().st_mode)
        for p in work.rglob("*")
        if not p.is_dir()
    }


def test_d81_b_the_effective_uid_is_recorded() -> None:
    print(f"\nD81 euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d81_b_the_real_replay_lock_is_the_only_mutable_state(verified: Any) -> None:
    bundle = verified["bundle"]
    work = Path(bundle.evidence_dir)
    lock = sr.lock_path(Path(bundle.evidence.record_path))
    assert lock == trust.verification_lock(bundle.evidence)
    assert lock.parent == work
    modes = _modes(work)
    assert modes.pop(lock.name) == 0o600  # made by the replay's verification
    assert set(modes.values()) == {0o400}
    assert "p1-journal-final.db" in modes
    assert dict(bundle.retained)[lock.name] == EMPTY
    assert set(dict(bundle.retained)) == {*modes, lock.name}
    assert (lock.lstat().st_uid, lock.lstat().st_size) == (os.geteuid(), 0)
    verdict = _formal(verified, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    # verification changes nothing retained. D124 (W62 D-8, as A's D123): a
    # bundle is formally accepted once; the second acceptance is refused as
    # such, and still changes nothing
    again = _formal(verified, bundle)
    assert (again.result, again.reasons) == (e6.FAIL, fa.ACCEPTED_ONCE)
    assert _modes(work) == {**modes, lock.name: 0o600}


@pytest.mark.parametrize("name", ["deadline-supervisor.log.diag", "p1-journal-final.db"])
def test_d81_b_modified_or_deleted_evidence_is_rejected(verified: Any, name: str) -> None:
    bundle = verified["bundle"]
    path = Path(bundle.evidence_dir, name)
    os.chmod(path, 0o600)
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0x01
    path.write_bytes(bytes(data))
    os.chmod(path, 0o400)
    changed = _formal(verified, bundle)
    assert changed.result == e6.FAIL
    # D124 (W-C3b): the content is C6's (stage 5), so the reason is C6's code
    assert changed.reasons == (fa.c6_digest(name),)
    os.remove(path)
    deleted = _formal(verified, bundle)
    assert deleted.result == e6.FAIL
    assert "retained evidence" in deleted.reasons[0]


@pytest.mark.parametrize("extra", ["unexpected.db", "deadline-supervisor.log.diag.lock"])
def test_d81_b_unexpected_files_are_rejected(verified: Any, extra: str) -> None:
    bundle = verified["bundle"]
    Path(bundle.evidence_dir, extra).touch(mode=0o400)
    verdict = _formal(verified, bundle)
    assert verdict.result == e6.FAIL
    # D124 (W-C3b): C6's inventory of the flat directory names the extra entry
    assert verdict.reasons == (fa.c6_extra(extra),)


# D124 (W-C3b): a written lock is refused by the authority's own check of the
# lock before C6 (the lock is "not empty"; before, its retained "content")
@pytest.mark.parametrize(
    ("change", "word"),
    [("write", "not empty"), ("chmod", "permission")],
    ids=["write-content", "chmod-permission"],  # the ids before D124
)
def test_d81_b_a_changed_lock_is_rejected(verified: Any, change: str, word: str) -> None:
    bundle = verified["bundle"]
    lock = trust.verification_lock(bundle.evidence)
    if change == "write":
        lock.write_bytes(b"held")
    else:
        os.chmod(lock, 0o400)  # the pre-D81 retention
    verdict = _formal(verified, bundle)
    assert verdict.result == e6.FAIL
    assert "retained evidence" in verdict.reasons[0]
    assert word in verdict.reasons[0]


def test_d81_b_a_held_lock_still_excludes(verified: Any) -> None:
    bundle = verified["bundle"]
    held = sr.acquire_lock(Path(bundle.evidence.record_path))
    try:
        busy = _formal(verified, bundle)
    finally:
        os.close(held)
    assert busy.result == e6.FAIL
    # D124 (W-C3b): C6 takes the lock at stage 3 (its code, not the record's)
    assert busy.reasons == (fa.C6_BUSY,)
    after = _formal(verified, bundle)
    assert (after.result, after.reasons) == (e6.UNCONFIRMED, SYNTHETIC)


def test_d81_b_released_evidence_and_its_lock_are_gone(verified: Any) -> None:
    bundle = verified["bundle"]
    lock = trust.verification_lock(bundle.evidence)
    assert verified["launcher"].release(bundle) is True
    assert not lock.exists()
    assert not Path(bundle.evidence_dir).exists()
    verdict = _formal(verified, bundle)
    assert verdict.result == e6.FAIL
    # D124 (W-C3b): the lease finds the held objects gone (the reason the
    # retained-evidence check gave before is now the lease's)
    assert verdict.reasons == (fa.NOT_HELD,)
