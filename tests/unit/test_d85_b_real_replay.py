"""D85-B on B: DR-1 with the REAL independent replay.

Formal acceptance uses ONLY a private copy made, in one locked pass through
the HELD directory and lock objects, from the bytes it verified (shared
correction, cherry-picked from A). Here the real replay
(``support.e6_replay``) makes the retained evidence -- the supervisor
record, its lock and the P1 journal snapshot -- so the boundary is
exercised on the evidence the D80 reviewer's tests used: the copy is what
acceptance reads; a change of the retained evidence after verification
never reaches it; a change of the copy while it is used is a FAIL; the
supervisor lock is held from the verification through the use; every
failure releases the copy and the lock. Changes are injected
deterministically by wrapping ``_accept``.

Every case that could block runs under the D83 hard alarm.
"""

from __future__ import annotations

import hashlib
import importlib
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import record as sr
from support import e6_evidence as e6
from support import e6_trust as trust

_d76b: Any = importlib.import_module("test_d76_b_corrections")
_d83: Any = importlib.import_module("test_d83_a_shared")
passed = _d76b.passed
verified = _d76b.verified
_formal = _d76b._formal
bounded = _d83.bounded
_fds = _d83._fds

SYNTHETIC = ("synthetic provenance never qualifies",)
CHANGED = ("the retained evidence: its content is not the verified content",)
RECORD = "deadline-supervisor.log"


@pytest.fixture
def staging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where acceptance's private copies are made (observable here)."""
    root = tmp_path / "staging"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


def _wrap(monkeypatch: pytest.MonkeyPatch, around: Callable[..., Any]) -> list[Any]:
    """Wrap ``_accept``: ``around(use, evidence)`` runs between the
    verification and the use; ``use(evidence)`` is the real acceptance."""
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


def _journal(evidence: Any) -> Path:
    (snapshot,) = evidence.p1_snapshots
    return Path(snapshot.path)


def test_d85_b_the_effective_uid_is_recorded() -> None:
    print(f"\nD85-B euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


# ------------------------------------------------------------------ DR-1


def test_d85_b_the_real_replay_evidence_is_used_from_the_verified_copy(
    verified: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = verified["bundle"]
    work = Path(bundle.evidence_dir)
    retained = dict(bundle.retained)
    observed: list[dict[str, str]] = []

    def around(use: Callable[[Any], Any], evidence: Any) -> Any:
        record, journal = Path(evidence.record_path), _journal(evidence)
        observed.append({"record": _sha(record), "journal": _sha(journal)})
        assert work not in record.parents
        assert work not in journal.parents
        assert record.parent == journal.parent  # one private copy
        return use(evidence)

    seen = _wrap(monkeypatch, around)
    for _ in range(2):
        with bounded():
            verdict = _formal(verified, bundle)
        assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert len(seen) == 2
    journal_name = str(_journal(bundle.evidence).relative_to(work))
    for digests in observed:
        assert digests == {"record": retained[RECORD], "journal": retained[journal_name]}
    assert list(staging.iterdir()) == []


@pytest.mark.parametrize("target", ["record", "journal"])
def test_d85_b_a_retained_change_after_verification_never_reaches_the_use(
    verified: Any, staging: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    bundle = verified["bundle"]
    retained = dict(bundle.retained)
    work = Path(bundle.evidence_dir)
    path = Path(bundle.evidence.record_path) if target == "record" else _journal(bundle.evidence)
    name = str(path.relative_to(work))
    used: list[str] = []

    def around(use: Callable[[Any], Any], evidence: Any) -> Any:
        _flip(path)  # the RETAINED file, after the verification pass
        copy = Path(evidence.record_path) if target == "record" else _journal(evidence)
        used.append(_sha(copy))
        return use(evidence)

    _wrap(monkeypatch, around)
    with bounded():
        verdict = _formal(verified, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert used == [retained[name]]  # the verified bytes, not the changed ones
    monkeypatch.undo()
    with bounded():
        after = _formal(verified, bundle)
    assert (after.result, after.reasons) == (e6.FAIL, CHANGED)


@pytest.mark.parametrize("target", ["record", "journal"])
def test_d85_b_a_copy_changed_while_used_is_rejected(
    verified: Any, staging: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    bundle = verified["bundle"]

    def around(use: Callable[[Any], Any], evidence: Any) -> Any:
        result = use(evidence)
        _flip(Path(evidence.record_path) if target == "record" else _journal(evidence))
        return result

    _wrap(monkeypatch, around)
    with bounded():
        verdict = _formal(verified, bundle)
    assert verdict.result == e6.FAIL
    assert verdict.reasons[0].startswith(
        "the retained evidence: the verified copy changed while it was used"
    )
    assert list(staging.iterdir()) == []


def test_d85_b_the_supervisor_lock_is_held_through_the_use(
    verified: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = verified["bundle"]
    record = Path(bundle.evidence.record_path)
    contended: list[str] = []

    def around(use: Callable[[Any], Any], evidence: Any) -> Any:
        try:
            fd = sr.acquire_lock(record)
        except sr.SupervisorRecordBusyError as exc:
            contended.append(type(exc).__name__)
        else:
            os.close(fd)
            contended.append("acquired")
        return use(evidence)

    _wrap(monkeypatch, around)
    with bounded():
        verdict = _formal(verified, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert contended == ["SupervisorRecordBusyError"]
    held = sr.acquire_lock(record)  # released afterwards
    os.close(held)


def test_d85_b_a_failure_during_use_releases_the_copy_and_the_lock(
    verified: Any, staging: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = verified["bundle"]

    def around(use: Callable[[Any], Any], evidence: Any) -> Any:
        raise RuntimeError("synthetic failure during the use")

    before = _fds()
    _wrap(monkeypatch, around)
    with bounded(), pytest.raises(RuntimeError, match="during the use"):
        _formal(verified, bundle)
    assert _fds() == before
    assert list(staging.iterdir()) == []
    held = sr.acquire_lock(Path(bundle.evidence.record_path))
    os.close(held)
    monkeypatch.undo()
    with bounded():
        after = _formal(verified, bundle)
    assert (after.result, after.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert verified["launcher"].release(bundle) is True
    assert (verified["launcher"].ledger._locks, verified["launcher"].ledger._dirs) == ({}, {})
