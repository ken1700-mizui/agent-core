"""D85-B: DR-1, verification-to-use consistency (target A first; shared).

Before D85: ``formal_acceptance`` verified the retained evidence by PATH and
then ran ``_accept`` on the bundle's evidence, which REOPENED the same paths.
D85-B made the boundary one locked pass through HELD objects into a private
copy that ``_accept`` read through ``/proc/self/fd``.

D123 (W-C3a, W62 2.1-2.4; K: "drop the copy and ``/proc``, rewrite in the
N1 form"): the boundary is now the C6 pipeline. Under the bundle's lease the
authority checks the held lock and directory objects (D83, D85-B) and the
retained files' protection (D81); the pipeline takes the supervisor's lock on
the HELD lock object, reads every retained file ONCE through the HELD
directory descriptor and verifies those bytes (stages 1-9); the use reads
only the C6 ``Lease`` of the verified bytes (no file, no copy, no ``/proc``);
stage 12 reads the files again (the same inodes) and a lasting change is a
FAIL; stage 13 disposes -- also when anything fails part-way. What each test
held before and holds now is said in it. The changes are injected at the use
(``Pipeline.consume``), between the verification and the use.

What is NOT claimed: protection against the same effective user changing a
file while it is used and restoring it before stage 12 (N1-12, N4),
production adversaries.
"""

from __future__ import annotations

import hashlib
import importlib
import os
import shutil
import stat
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import record as sr
from support import e6_c6 as c6
from support import e6_evidence as e6
from support import e6_formal_authority as fa
from support import e6_trust as trust
from support.e6_observations import ObservationError

_d83: Any = importlib.import_module("test_d83_a_shared")
stub_replay = _d83.stub_replay
authority = _d83.authority
verifying_replay = _d83.verifying_replay
bounded = _d83.bounded
_fds = _d83._fds
_formal = _d83._formal
_verify = _d83._verify

SYNTHETIC = ("synthetic provenance never qualifies",)
RECORD = "deadline-supervisor.log"


@pytest.fixture
def staging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where a private copy would be made (observable here: none is, D123)."""
    root = tmp_path / "staging"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


def _wrap(monkeypatch: pytest.MonkeyPatch, around: Callable[..., Any]) -> list[Any]:
    """D123: wrap the C6 pipeline's use: ``around(use, lease)``, where
    ``use(lease)`` runs the real use (``e6_cases._accept_verified``) on the
    lease. Returns the leases seen. (Before: ``e6_trust._accept`` and the
    evidence of the private copy.)"""
    seen: list[Any] = []
    real: Callable[..., Any] = c6.Pipeline.consume

    def consume(self: Any, evidence: object, use: Callable[[Any], Any]) -> Any:
        def wrapped(lease: Any) -> Any:
            seen.append(lease)
            return around(use, lease)

        return real(self, evidence, wrapped)

    monkeypatch.setattr(c6.Pipeline, "consume", consume)
    return seen


def _flip(path: Path) -> None:
    os.chmod(path, 0o600)
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0x01
    path.write_bytes(bytes(data))
    os.chmod(path, 0o400)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _free(record: Path) -> bool:
    """Whether the supervisor's record lock can be taken now."""
    try:
        fd = sr.acquire_lock(record)
    except sr.SupervisorRecordBusyError:
        return False
    os.close(fd)
    return True


def _post(name: str) -> str:
    return f"the retained evidence: E6_C6_POST_DIGEST: {name} changed after verification"


def test_d85_b_the_effective_uid_is_recorded() -> None:
    print(f"\nD85-B euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d85_b_acceptance_uses_the_verified_bytes_and_no_copy(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before: the use read a private copy (0700 directory, 0400 files) of
    the verified bytes. Now (D123): it reads the lease of the verified bytes
    -- the same digests as the bundle's inventory -- and no copy is made;
    the retained files keep their protection. A bundle is accepted once
    (W62 D-8: the second acceptance was clean again)."""
    a = verifying_replay
    bundle = _verify(a)
    work = Path(bundle.evidence_dir)
    used: dict[str, Any] = {}

    def around(use: Callable[[Any], Any], lease: Any) -> Any:
        used["digests"] = {n: lease.digest(n) for n in (RECORD, RECORD + ".head")}
        used["active"] = lease.active
        return use(lease)

    seen = _wrap(monkeypatch, around)
    modes = {p.name: stat.S_IMODE(p.lstat().st_mode) for p in work.iterdir()}
    before = _fds()
    with bounded():
        verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert _fds() == before
    assert len(seen) == 1
    assert used["active"] is True
    assert not seen[0].active  # the lease ended with the acceptance
    retained = dict(bundle.retained)
    assert used["digests"] == {n: retained[n] for n in used["digests"]}  # the verified bytes
    assert used["digests"][RECORD] == _sha(work / RECORD)
    assert {p.name: stat.S_IMODE(p.lstat().st_mode) for p in work.iterdir()} == modes
    assert list(staging.iterdir()) == []  # no copy
    with bounded():
        again = _formal(a, bundle)
    assert (again.result, again.reasons) == (e6.FAIL, fa.ACCEPTED_ONCE)
    assert len(seen) == 1  # not used again


def test_d85_b_a_retained_change_after_verification_is_found_at_stage_12(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The retained record changed between the verification and the use.
    Before: the use read the copy of the verified bytes (clean) and the NEXT
    verification saw the change. Now (D123, N1-7): the use reads the
    verified bytes (the lease) and stage 12, before the release, finds the
    lasting change in THIS acceptance: FAIL."""
    a = verifying_replay
    bundle = _verify(a)
    retained = Path(bundle.evidence.record_path)
    used: list[str] = []

    def around(use: Callable[[Any], Any], lease: Any) -> Any:
        _flip(retained)  # after the verification, before the use
        used.append(lease.digest(RECORD))
        return use(lease)

    _wrap(monkeypatch, around)
    with bounded():
        verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, (_post(RECORD),))
    assert used == [dict(bundle.retained)[RECORD]]  # the use had the verified bytes


def test_d85_b_a_replaced_directory_after_verification_does_not_reach_the_use(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Path reopening: the retained directory renamed away and replaced by
    a copy with a changed record between the verification and the use. The
    use reads the lease, and stage 12 reads the HELD directory (the one
    renamed away, unchanged): clean, as before (then the copy was used)."""
    a = verifying_replay
    bundle = _verify(a)
    work = Path(bundle.evidence_dir)

    def around(use: Callable[[Any], Any], lease: Any) -> Any:
        os.rename(work, tmp_path / "moved-away")
        shutil.copytree(tmp_path / "moved-away", work)
        _flip(work / RECORD)
        return use(lease)

    _wrap(monkeypatch, around)
    with bounded():
        verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)


def test_d85_b_a_replaced_directory_at_verification_is_refused(
    verifying_replay: Any, staging: Path, tmp_path: Path
) -> None:
    """Retention-to-verification identity of the DIRECTORY object: an
    equivalent copy (same names, content, owner and modes) is refused."""
    a = verifying_replay
    bundle = _verify(a)
    work = Path(bundle.evidence_dir)
    os.rename(work, tmp_path / "moved-away")
    shutil.copytree(tmp_path / "moved-away", work)
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == (
        "the retained evidence: the evidence directory is not the retained directory object",
    )
    assert list(staging.iterdir()) == []


@pytest.mark.parametrize("change", ["record", "added"])
def test_d85_b_a_change_while_it_was_used(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Before: the PRIVATE COPY changed while it was used was a FAIL. There
    is no copy now (D123). A lasting change of a retained file while it was
    used is found by stage 12: FAIL. A file ADDED to the retained directory
    while it was used is not evidence the use read (the use reads the lease
    only) and stage 12 re-reads the files used: changed expectation, the
    verdict is clean; the next verification's inventory refuses the
    directory (C6 stage 2; D81 unexpected files)."""
    a = verifying_replay
    bundle = _verify(a)

    def around(use: Callable[[Any], Any], lease: Any) -> Any:
        out = use(lease)
        record = Path(bundle.evidence.record_path)
        if change == "record":
            _flip(record)  # a lasting change while it was in use
        else:
            (record.parent / "added").write_bytes(b"x")
        return out

    _wrap(monkeypatch, around)
    before = _fds()
    with bounded():
        verdict = _formal(a, bundle)
    if change == "record":
        assert (verdict.result, verdict.reasons) == (e6.FAIL, (_post(RECORD),))
    else:
        assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
        assert "added" not in dict(bundle.retained)
    assert _fds() == before
    assert list(staging.iterdir()) == []


def test_d85_b_the_record_lock_is_held_from_verification_through_use(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutual exclusion: a supervisor cannot take the retained record's
    lock while acceptance verifies and uses it, and can afterwards."""
    a = verifying_replay
    bundle = _verify(a)
    retained = Path(bundle.evidence.record_path)
    during: list[bool] = []

    def around(use: Callable[[Any], Any], lease: Any) -> Any:
        during.append(_free(retained))
        return use(lease)

    _wrap(monkeypatch, around)
    with bounded():
        verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert during == [False]
    assert _free(retained)


def test_d85_b_normal_contention_is_a_failure_and_leaves_nothing(
    verifying_replay: Any, staging: Path
) -> None:
    a = verifying_replay
    bundle = _verify(a)
    before = _fds()
    held = sr.acquire_lock(Path(bundle.evidence.record_path))
    try:
        with bounded():
            busy = _formal(a, bundle)
    finally:
        os.close(held)
    assert busy.result == e6.FAIL
    # D123 (W-C3a): C6 takes the lock at stage 3 (its code, not the record's)
    assert busy.reasons == (fa.C6_BUSY,)
    assert _fds() == before
    assert list(staging.iterdir()) == []
    with bounded():
        after = _formal(a, bundle)
    assert (after.result, after.reasons) == (e6.UNCONFIRMED, SYNTHETIC)


def test_d85_b_a_refusal_part_way_through_the_pass_cleans_up(
    verifying_replay: Any, staging: Path
) -> None:
    """A special file found in the retained directory: refused without
    blocking, the lock released, nothing left (D123: no partial copy exists;
    the reason is C6's inventory of the flat directory -- it was "not a
    regular file" from the copying pass)."""
    a = verifying_replay
    bundle = _verify(a)
    os.mkfifo(Path(bundle.evidence_dir, "zz-late.fifo"), 0o600)
    before = _fds()
    with bounded():
        verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, (fa.c6_extra("zz-late.fifo"),))
    assert _fds() == before
    assert list(staging.iterdir()) == []
    assert _free(Path(bundle.evidence.record_path))


def test_d85_b_no_private_copy_is_made(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before: a private copy that could not be made failed closed. D123:
    changed expectation -- no copy is made (the use reads the lease), so a
    refused ``mkdtemp`` is never reached and the verdict is clean."""
    a = verifying_replay
    bundle = _verify(a)
    calls: list[Any] = []

    def refused(*args: Any, **kwargs: Any) -> str:
        calls.append(args)
        raise PermissionError(13, "synthetic: no private copy")

    monkeypatch.setattr(tempfile, "mkdtemp", refused)
    before = _fds()
    with bounded():
        verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert calls == []
    assert _fds() == before
    assert _free(Path(bundle.evidence.record_path))


def test_d85_b_an_exception_during_use_fails_and_cleans_up(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before: an exception in the use propagated. D123 (W62 2.4): changed
    expectation -- an ``Exception`` in the use is C6's refusal
    ``E6_C6_USE``, a FAIL after the disposal (a ``BaseException`` still
    propagates after it: ``test_d123_wc3a`` C-3). Nothing is left, the lock
    is free and the bundle is still retained."""
    a = verifying_replay
    bundle = _verify(a)

    def around(*args: Any) -> Any:
        raise RuntimeError("synthetic failure during use")

    _wrap(monkeypatch, around)
    before = _fds()
    with bounded():
        verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (
        e6.FAIL,
        ("the retained evidence: E6_C6_USE: RuntimeError: synthetic failure during use",),
    )
    assert _fds() == before
    assert list(staging.iterdir()) == []
    assert _free(Path(bundle.evidence.record_path))
    assert a["launcher"].ledger.retained_lock(bundle.evidence_dir) is not None  # still retained


def test_d85_b_released_and_unretained_evidence_is_never_used(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = verifying_replay
    bundle = _verify(a)
    seen = _wrap(monkeypatch, lambda use, lease: use(lease))
    assert a["launcher"].release(bundle) is True
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    assert seen == []
    assert list(staging.iterdir()) == []


def test_d85_b_a_failure_after_the_holds_releases_both(
    authority: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exceptional cleanup at retention: the directory object is held with
    the lock object and released with it."""
    a = authority

    def failing(evidence: Any) -> str:
        raise ObservationError("synthetic failure after the holds")

    monkeypatch.setattr(trust, "digest", failing)
    before = _fds()
    with bounded(), pytest.raises(trust.TrustError, match="synthetic failure after the holds"):
        _verify(a)
    assert _fds() == before
    assert (a["launcher"].ledger._locks, a["launcher"].ledger._dirs) == ({}, {})
    assert list(a["root"].iterdir()) == []


def test_d85_b_a_collected_ledger_closes_its_directory_objects(tmp_path: Path) -> None:
    """The automatic finalizer also ends directory holds."""
    work = tmp_path / "held"
    work.mkdir(mode=0o700)
    before = _fds()
    ledger = trust.ExportLedger()
    ledger._hold_dir(str(work), trust._prepare_dir(work))
    assert _fds() == before + 1
    del ledger
    assert _fds() == before  # ``_fds`` collects first
