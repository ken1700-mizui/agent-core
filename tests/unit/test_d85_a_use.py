"""D85-B: DR-1, verification-to-use consistency (target A first; shared).

Before: ``formal_acceptance`` verified the retained evidence by PATH and
then ran ``_accept`` on the bundle's evidence, which REOPENED the same
paths. Whatever changed at those paths between the verification and the
use -- a byte of the record, the whole directory -- was what acceptance
used. Nothing held the supervisor's record lock between the two.

Now the boundary is one locked pass through HELD objects:

1. the retained directory and lock objects are the ones held since the
   bundle was made (retention-to-verification identity, D83);
2. with the supervisor's exclusive lock taken on the HELD lock object,
   every entry is read once through the HELD directory descriptor, hashed
   and written, from the same bytes, into a new private copy that
   acceptance owns; the inventory, protection and lock identity are
   checked in that same pass;
3. ``_accept`` uses ONLY that copy, through its held directory descriptor
   (``/proc/self/fd``), never the retained paths;
4. afterwards the copy is checked again through its descriptor (a change
   while it was used is a FAIL), removed, and the lock released -- also
   when anything fails part-way.

What is NOT claimed: protection against unrestricted interference by the
same effective user (it can change the private copy while ``_accept``
reads it and restore it before the final check), production adversaries,
or anything beyond Linux local filesystems with ``/proc``. Changes are
injected deterministically by wrapping ``_accept`` (between the
verification and the use).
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
from support import e6_evidence as e6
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
    """Where acceptance's private copies are made (observable here)."""
    root = tmp_path / "staging"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


def _wrap(monkeypatch: pytest.MonkeyPatch, around: Callable[..., Any]) -> list[Any]:
    """Wrap ``_accept``: ``around(use, evidence)``, where ``use(evidence)``
    runs the real acceptance on that evidence."""
    seen: list[Any] = []
    real: Callable[..., Any] = getattr(trust, "_accept")  # noqa: B009

    def wrapped(spec: Any, evidence: Any, collector: Any, *, formal: bool) -> Any:
        seen.append(evidence)
        return around(lambda ev: real(spec, ev, collector, formal=formal), evidence)

    monkeypatch.setattr(trust, "_accept", wrapped)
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


def test_d85_b_the_effective_uid_is_recorded() -> None:
    print(f"\nD85-B euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d85_b_acceptance_uses_a_private_copy_of_the_verified_bytes(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = verifying_replay
    bundle = _verify(a)
    work = Path(bundle.evidence_dir)
    used: dict[str, Any] = {}

    def around(use: Callable[[Any], Any], evidence: Any) -> Any:
        record = Path(evidence.record_path)
        used["record_sha"] = _sha(record)
        used["head_sha"] = _sha(record.with_name(RECORD + ".head"))
        used["dir"] = os.stat(record.parent)
        used["modes"] = {
            p.name: (stat.S_IMODE(p.lstat().st_mode), p.lstat().st_uid)
            for p in record.parent.iterdir()
        }
        return use(evidence)

    seen = _wrap(monkeypatch, around)
    before = _fds()
    for _ in range(2):
        with bounded():
            verdict = _formal(a, bundle)
        assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert _fds() == before
    record = Path(seen[0].record_path)
    assert work not in record.parents  # never the retained path
    assert used["record_sha"] == dict(bundle.retained)[RECORD]  # the verified bytes
    assert used["head_sha"] == dict(bundle.retained)[RECORD + ".head"]
    info = used["dir"]
    assert (info.st_uid, stat.S_IMODE(info.st_mode)) == (os.geteuid(), 0o700)  # acceptance owns it
    lock = RECORD + ".lock"
    assert {n: m for n, (m, _) in used["modes"].items() if n != lock} == {
        n: 0o400 for n in used["modes"] if n != lock
    }
    assert {u for _, u in used["modes"].values()} == {os.geteuid()}
    assert list(staging.iterdir()) == []  # removed after use
    for s in seen[0].p1_snapshots:  # every file the evidence reads is in the copy
        assert Path(s.path).parent == record.parent


def test_d85_b_a_retained_change_after_verification_does_not_reach_the_use(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The retained record changed between the verification and the use:
    acceptance uses the bytes it verified, not the changed file."""
    a = verifying_replay
    bundle = _verify(a)
    retained = Path(bundle.evidence.record_path)

    def around(use: Callable[[Any], Any], evidence: Any) -> Any:
        _flip(retained)  # after the verification, before the use
        return use(evidence)

    _wrap(monkeypatch, around)
    with bounded():
        verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    monkeypatch.undo()
    with bounded():
        again = _formal(a, bundle)  # the NEXT verification sees the change
    assert again.reasons == ("the retained evidence: its content is not the verified content",)


def test_d85_b_a_replaced_directory_after_verification_does_not_reach_the_use(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Path reopening: the retained directory renamed away and replaced by
    a copy with a changed record between the verification and the use."""
    a = verifying_replay
    bundle = _verify(a)
    work = Path(bundle.evidence_dir)

    def around(use: Callable[[Any], Any], evidence: Any) -> Any:
        os.rename(work, tmp_path / "moved-away")
        shutil.copytree(tmp_path / "moved-away", work)
        _flip(work / RECORD)
        return use(evidence)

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
def test_d85_b_the_copy_changed_while_it_was_used_is_refused(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    a = verifying_replay
    bundle = _verify(a)

    def around(use: Callable[[Any], Any], evidence: Any) -> Any:
        out = use(evidence)
        record = Path(evidence.record_path)
        if change == "record":
            _flip(record)  # a lasting change while it was in use
        else:
            (record.parent / "added").write_bytes(b"x")
        return out

    _wrap(monkeypatch, around)
    before = _fds()
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == (
        "the retained evidence: the verified copy changed while it was used",
    )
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

    def around(use: Callable[[Any], Any], evidence: Any) -> Any:
        during.append(_free(retained))
        return use(evidence)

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
    assert "SupervisorRecordBusyError" in " ".join(busy.reasons)
    assert _fds() == before
    assert list(staging.iterdir()) == []
    with bounded():
        after = _formal(a, bundle)
    assert (after.result, after.reasons) == (e6.UNCONFIRMED, SYNTHETIC)


def test_d85_b_a_refusal_part_way_through_the_pass_cleans_up(
    verifying_replay: Any, staging: Path
) -> None:
    """A special file found part-way through the pass: refused without
    blocking; the partial copy is removed and the lock released."""
    a = verifying_replay
    bundle = _verify(a)
    os.mkfifo(Path(bundle.evidence_dir, "zz-late.fifo"), 0o600)
    before = _fds()
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    assert "not a regular file" in verdict.reasons[0]
    assert _fds() == before
    assert list(staging.iterdir()) == []
    assert _free(Path(bundle.evidence.record_path))


def test_d85_b_a_copy_that_cannot_be_made_fails_closed(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = verifying_replay
    bundle = _verify(a)

    def refused(*args: Any, **kwargs: Any) -> str:
        raise PermissionError(13, "synthetic: no private copy")

    monkeypatch.setattr(tempfile, "mkdtemp", refused)
    before = _fds()
    with bounded():
        verdict = _formal(a, bundle)
    assert verdict.result == e6.FAIL
    assert verdict.reasons[0].startswith("the retained evidence: the verified copy cannot be made")
    assert _fds() == before
    assert _free(Path(bundle.evidence.record_path))


def test_d85_b_an_exception_during_use_propagates_and_cleans_up(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = verifying_replay
    bundle = _verify(a)

    def around(*args: Any) -> Any:
        raise RuntimeError("synthetic failure during use")

    _wrap(monkeypatch, around)
    before = _fds()
    with bounded(), pytest.raises(RuntimeError, match="synthetic failure during use"):
        _formal(a, bundle)
    assert _fds() == before
    assert list(staging.iterdir()) == []
    assert _free(Path(bundle.evidence.record_path))
    assert a["launcher"].ledger.retained_lock(bundle.evidence_dir) is not None  # still retained


def test_d85_b_released_and_unretained_evidence_is_never_used(
    verifying_replay: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = verifying_replay
    bundle = _verify(a)
    seen = _wrap(monkeypatch, lambda use, ev: use(ev))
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
