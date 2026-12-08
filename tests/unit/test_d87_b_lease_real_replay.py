"""D87-A on B: the verification lease with the REAL independent replay.

The shared lease (``test_d87_a_lease.py``, cherry-picked from A) is
exercised here on the evidence the real replay retains -- the supervisor
record, its lock and the P1 journal snapshot: an overlapping verification
of the same bundle is refused and never releases the active one's lock;
release during the verification is refused and changes nothing; repeated
sequential verifications each end their lease. Overlap is driven by
events with bounded waits (no sleeps).

D124 (W-C3b, D-1): the bundle is the trusted launcher's (``e6_real_world``)
and the formal acceptance is the C6 pipeline; the pause points are A's since
D123 (``test_d87_a_lease.POINTS``: the verification is C6 stage 5, the use
``e6_cases._accept_verified``; there is no ``e6_trust._accept`` any more).
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_formal_authority as fa
from support import e6_trust as trust

_d76b: Any = importlib.import_module("test_d76_b_corrections")
_d87: Any = importlib.import_module("test_d87_a_lease")
passed = _d76b.passed
verified = _d76b.verified
_formal = _d76b._formal
bounded = _d87.bounded
paused_in = _d87.paused_in
_independent_lock_is_held = _d87._independent_lock_is_held
_fds = _d87._fds

SYNTHETIC = ("synthetic provenance never qualifies",)
IN_PROGRESS = _d87.IN_PROGRESS


def test_d87_b_the_effective_uid_is_recorded() -> None:
    print(f"\nD87-B euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


def test_d87_b_an_overlapping_verification_of_the_real_replay_is_refused(
    verified: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    v = verified
    bundle = v["bundle"]
    # D124: paused inside the C6 verification (stage 5; it was ``_accept``)
    with paused_in(monkeypatch, "verification", lambda: _formal(v, bundle)) as (pause, first):
        with bounded():
            second = _formal(v, bundle)
        assert _independent_lock_is_held(bundle), (
            "an independent supervisor could take the lock during the first verification"
        )
        assert (second.result, second.reasons) == (e6.FAIL, IN_PROGRESS)
        pause.go.set()
        verdict = first.join()
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert not _independent_lock_is_held(bundle)


def test_d87_b_release_during_a_real_replay_verification_is_refused(
    verified: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    v = verified
    bundle = v["bundle"]
    journal = Path(bundle.evidence.p1_snapshots[0].path)
    # D124: paused at the use of the lease (it was ``_accept``)
    with paused_in(monkeypatch, "use", lambda: _formal(v, bundle)) as (pause, first):
        with bounded(), pytest.raises(trust.BundleInUseError, match="being verified"):
            v["launcher"].release(bundle)
        assert journal.is_file()  # nothing of the bundle was changed
        assert _independent_lock_is_held(bundle)
        pause.go.set()
        verdict = first.join()
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert v["launcher"].release(bundle) is True


def test_d87_b_repeated_real_replay_verifications_end_their_leases(verified: Any) -> None:
    """D124 (W62 D-8, as A's D123): changed expectation -- the same bundle
    is accepted once; the repeats are refused before any lease (it was clean
    three times). Nothing accumulates: no lock held, no descriptor left."""
    v = verified
    bundle = v["bundle"]
    before = _fds()
    for n in range(3):
        with bounded():
            verdict = _formal(v, bundle)
        want = (e6.UNCONFIRMED, SYNTHETIC) if n == 0 else (e6.FAIL, fa.ACCEPTED_ONCE)
        assert (verdict.result, verdict.reasons) == want
        assert not _independent_lock_is_held(bundle)
        assert _fds() == before
