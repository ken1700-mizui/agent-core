"""D85-B on B: DR-1 with the REAL independent replay.

Before D124: formal acceptance used ONLY a private copy made, in one locked
pass through the HELD directory and lock objects, from the bytes it verified
(D85-B). D124 (W-C3b; W62 5.3 K: "rewrite in the N1 form", as A's
``test_d85_a_use`` in D123): the boundary is the C6 pipeline over the
trusted launcher's bundle of the real replay (``e6_real_world``): the use
reads only the C6 ``Lease`` of the verified bytes (no copy, no ``/proc``),
stage 12 reads the files again and a lasting change is a FAIL, stage 13
disposes. Here the real replay (``support.e6_replay``) makes the retained
evidence -- the supervisor record, its lock and the P1 journal (the confirmed
image, W62 D-3) -- so the boundary is exercised on the evidence the D80
reviewer's tests used. Changes are injected at the use
(``Pipeline.consume``), between the verification and the use; what each test
held before and holds now is said in it.

Every case that could block runs under the D83 hard alarm.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import record as sr
from support import e6_evidence as e6
from support import e6_formal_authority as fa

_d76b: Any = importlib.import_module("test_d76_b_corrections")
_d83: Any = importlib.import_module("test_d83_a_shared")
_d85a: Any = importlib.import_module("test_d85_a_use")
verified = _d76b.verified
_formal = _d76b._formal
bounded = _d83.bounded
_fds = _d83._fds
staging = _d85a.staging
_wrap = _d85a._wrap  # the C6 pipeline's use: ``around(use, lease)``
_flip = _d85a._flip
_sha = _d85a._sha
_free = _d85a._free
_post = _d85a._post

SYNTHETIC = ("synthetic provenance never qualifies",)
RECORD = "deadline-supervisor.log"
JOURNAL = "p1-journal-final.db"


def _target(bundle: Any, target: str) -> Path:
    return Path(bundle.evidence_dir, RECORD if target == "record" else JOURNAL)


def test_d85_b_the_effective_uid_is_recorded() -> None:
    print(f"\nD85-B euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


# ------------------------------------------------------------------ DR-1


def test_d85_b_the_real_replay_evidence_is_used_from_the_verified_copy(
    verified: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before: the use read a private copy of the record and the journal,
    outside the retained directory, twice clean. Now (D124): it reads the
    lease of the verified bytes -- the bundle's digests of the record and of
    the journal -- no copy is made, and the bundle is accepted once (W62
    D-8: the second acceptance is refused as such, and not used)."""
    bundle = verified["bundle"]
    retained = dict(bundle.retained)
    observed: list[dict[str, str]] = []

    def around(use: Callable[[Any], Any], lease: Any) -> Any:
        observed.append({"record": lease.digest(RECORD), "journal": lease.digest(JOURNAL)})
        return use(lease)

    seen = _wrap(monkeypatch, around)
    with bounded():
        verdict = _formal(verified, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    with bounded():
        again = _formal(verified, bundle)
    assert (again.result, again.reasons) == (e6.FAIL, fa.ACCEPTED_ONCE)
    assert len(seen) == 1
    assert observed == [{"record": retained[RECORD], "journal": retained[JOURNAL]}]
    assert observed[0]["journal"] == _sha(Path(bundle.evidence_dir, JOURNAL))
    assert list(staging.iterdir()) == []


@pytest.mark.parametrize("target", ["record", "journal"])
def test_d85_b_a_retained_change_after_verification_never_reaches_the_use(
    verified: Any, staging: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    """Before: the use read the copy of the verified bytes (clean) and the
    NEXT verification saw the change. Now (D124, N1-7): the use reads the
    verified bytes (the lease) and stage 12, before the release, finds the
    lasting change in THIS acceptance: FAIL (changed expectation)."""
    bundle = verified["bundle"]
    path = _target(bundle, target)
    used: list[str] = []

    def around(use: Callable[[Any], Any], lease: Any) -> Any:
        _flip(path)  # the RETAINED file, after the verification pass
        used.append(lease.digest(path.name))
        return use(lease)

    _wrap(monkeypatch, around)
    with bounded():
        verdict = _formal(verified, bundle)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, (_post(path.name),))
    assert used == [dict(bundle.retained)[path.name]]  # the verified bytes, not the changed


@pytest.mark.parametrize("target", ["record", "journal"])
def test_d85_b_a_copy_changed_while_used_is_rejected(
    verified: Any, staging: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    """Before: the PRIVATE COPY changed while it was used was a FAIL. There
    is no copy now (D124): a lasting change of the retained file while it was
    used is found by stage 12: FAIL (C6's code), nothing is left."""
    bundle = verified["bundle"]
    path = _target(bundle, target)

    def around(use: Callable[[Any], Any], lease: Any) -> Any:
        result = use(lease)
        _flip(path)
        return result

    _wrap(monkeypatch, around)
    before = _fds()
    with bounded():
        verdict = _formal(verified, bundle)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, (_post(path.name),))
    assert _fds() == before
    assert list(staging.iterdir()) == []


def test_d85_b_the_supervisor_lock_is_held_through_the_use(
    verified: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unchanged: a supervisor cannot take the retained record's lock while
    acceptance uses it (C6 holds it on the held lock object), and can
    afterwards."""
    bundle = verified["bundle"]
    record = Path(bundle.evidence.record_path)
    contended: list[str] = []

    def around(use: Callable[[Any], Any], lease: Any) -> Any:
        try:
            fd = sr.acquire_lock(record)
        except sr.SupervisorRecordBusyError as exc:
            contended.append(type(exc).__name__)
        else:
            os.close(fd)
            contended.append("acquired")
        return use(lease)

    _wrap(monkeypatch, around)
    with bounded():
        verdict = _formal(verified, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert contended == ["SupervisorRecordBusyError"]
    assert _free(record)  # released afterwards


def test_d85_b_a_failure_during_use_releases_the_copy_and_the_lock(
    verified: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before: an exception in the use propagated, and the next acceptance
    was clean. Now (D124, W62 2.4, as A's D123): an ``Exception`` in the use
    is C6's refusal ``E6_C6_USE``, a FAIL after the disposal; nothing is left,
    the lock is free, the bundle is still retained, and the bundle having
    been formally used once, the next acceptance is refused as such (D-8)."""
    bundle = verified["bundle"]

    def around(*args: Any) -> Any:
        raise RuntimeError("synthetic failure during the use")

    before = _fds()
    _wrap(monkeypatch, around)
    with bounded():
        verdict = _formal(verified, bundle)
    assert (verdict.result, verdict.reasons) == (
        e6.FAIL,
        ("the retained evidence: E6_C6_USE: RuntimeError: synthetic failure during the use",),
    )
    assert _fds() == before
    assert list(staging.iterdir()) == []
    assert _free(Path(bundle.evidence.record_path))
    monkeypatch.undo()
    with bounded():
        after = _formal(verified, bundle)
    assert (after.result, after.reasons) == (e6.FAIL, fa.ACCEPTED_ONCE)
    assert verified["launcher"].release(bundle) is True
    assert (verified["launcher"].ledger._locks, verified["launcher"].ledger._dirs) == ({}, {})
