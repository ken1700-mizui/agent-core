"""D87-A: the per-bundle verification lease (D86 MEDIUM, shared).

D86: the authority holds ONE open file description of the retained lock
per bundle. ``flock`` locks belong to the open file description, so a
second, overlapping ``formal_acceptance`` of the same bundle took the
"exclusive" lock again without contention, and whichever call finished
first unlocked it (``LOCK_UN``) for both: an independently opened lock
became available while the other call was still using the evidence. A
concurrent ``release``/``close`` could also close the held descriptors in
the middle of a verification.

Now each bundle has a verification LEASE, taken before the held
descriptor references are examined and ended only after the lock is
released. It covers: the held descriptor references, the lock, the
verification pass and the private copy, every acceptance consumer, the
post-use check, the copy's removal and the unlock. Defined behavior
(fail closed, never waiting):

- a second verification of a leased bundle (another thread, or re-entered
  from inside a consumer) is refused: "a verification of this bundle is
  already in progress";
- ``release`` of a leased bundle raises ``TrustError`` and changes nothing;
  ``close`` releases every other bundle and then raises for the leased
  ones; both succeed after the lease ends;
- an exception, a partial construction failure or a contended supervisor
  lock ends the lease; repeated sequential verifications each take and
  end their own lease.

Overlap is made deterministic with ``threading.Event`` handshakes (no
sleeps); every wait and join is bounded, and main-thread blocks run under
the D83 hard alarm.

D123 (W-C3a): the lease is unchanged; what it covers is now the C6 pipeline
(the lock, stages 1-9, the use, stage 12, the disposal) instead of the
private copy. Two things the tests now say: the pause points are the C6
ones (``Pipeline._stage5`` inside the verification, ``_accept_verified`` the
use, ``Pipeline._dispose`` the cleanup); and a bundle is formally accepted
once (W62 D-8), marked as soon as it is verified, so a second acceptance of
the SAME bundle that overlaps its use or cleanup -- or follows it -- is
refused by D-8 before it reaches the lease (``ACCEPTED_ONCE``), and only one
that overlaps the verification meets the lease (``IN_PROGRESS``). In every
case the second call never releases the first one's lock (D86).
"""

from __future__ import annotations

import importlib
import os
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor import record as sr
from support import e6_c6 as c6
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_formal_authority as fa
from support import e6_launcher as lm
from support import e6_trust as trust

_d83: Any = importlib.import_module("test_d83_a_shared")
stub_replay = _d83.stub_replay
authority = _d83.authority
verifying_replay = _d83.verifying_replay
bounded = _d83.bounded
_fds = _d83._fds
_formal = _d83._formal
_verify = _d83._verify
LIMIT: float = _d83.LIMIT

SYNTHETIC = ("synthetic provenance never qualifies",)
IN_PROGRESS = ("the retained evidence: a verification of this bundle is already in progress",)


class Worker:
    """One call in another thread; its result or exception is kept."""

    def __init__(self, call: Callable[[], Any]) -> None:
        self.result: Any = None
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, args=(call,), daemon=True)
        self.thread.start()

    def _run(self, call: Callable[[], Any]) -> None:
        try:
            self.result = call()
        except BaseException as exc:  # noqa: BLE001 -- kept and re-raised by join()
            self.error = exc

    def join(self) -> Any:
        self.thread.join(LIMIT)
        assert not self.thread.is_alive(), "the verification did not end within the bound"
        if self.error is not None:
            raise self.error
        return self.result


class Pause:
    """Stop the FIRST call that reaches ``point`` until ``go`` is set."""

    def __init__(self) -> None:
        self.reached = threading.Event()
        self.go = threading.Event()
        self.calls = 0

    def wrap(self, real: Callable[..., Any]) -> Callable[..., Any]:
        def paused(*args: Any, **kwargs: Any) -> Any:
            self.calls += 1
            if self.calls == 1:
                self.reached.set()
                assert self.go.wait(LIMIT), "the test never let the paused call go on"
            return real(*args, **kwargs)

        return paused


# D123: the pause points of the formal path (owner, attribute)
POINTS: dict[str, tuple[Any, str]] = {
    "verification": (c6.Pipeline, "_stage5"),  # inside the C6 lock, before D-8's mark
    "use": (cases, "_accept_verified"),
    "cleanup": (c6.Pipeline, "_dispose"),
}


@contextmanager
def paused_in(
    monkeypatch: pytest.MonkeyPatch, name: str, call: Callable[[], Any]
) -> Iterator[tuple[Pause, Worker]]:
    """Run ``call`` in a worker paused at the point ``name`` (``POINTS``);
    always let it go on and join it."""
    pause = Pause()
    owner, attr = POINTS[name]
    monkeypatch.setattr(owner, attr, pause.wrap(getattr(owner, attr)))
    worker = Worker(call)
    try:
        assert pause.reached.wait(LIMIT), f"the verification never reached {name}"
        yield pause, worker
    finally:
        pause.go.set()
        worker.thread.join(LIMIT)


def _record(bundle: trust.VerifiedRun) -> Path:
    return Path(bundle.evidence.record_path)


def _independent_lock_is_held(bundle: trust.VerifiedRun) -> bool:
    """Whether an INDEPENDENTLY opened supervisor lock is unavailable."""
    try:
        fd = sr.acquire_lock(_record(bundle))
    except sr.SupervisorRecordBusyError:
        return True
    os.close(fd)
    return False


def test_d87_a_the_effective_uid_is_recorded() -> None:
    print(f"\nD87-A euid={os.geteuid()} uid={os.getuid()}")
    assert os.geteuid() == os.getuid()


@pytest.mark.parametrize(
    ("point", "refusal"),
    [("verification", IN_PROGRESS), ("use", fa.ACCEPTED_ONCE), ("cleanup", fa.ACCEPTED_ONCE)],
    ids=["during-verification", "during-use", "at-cleanup"],
)
def test_d87_a_an_overlapping_verification_is_refused_and_the_lock_stays_held(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch, point: str, refusal: Any
) -> None:
    """The D86 scenario through the whole formal path: while one
    verification is inside its lease (verifying, using the lease, or
    disposing after stage 12), a second verification of the same bundle must
    not take -- and then release -- the same lock. D123: the refusal is the
    lease's during the verification and D-8's once the bundle is verified
    (it was the lease's at the use and the copy's removal)."""
    a = verifying_replay
    bundle = _verify(a)
    with paused_in(monkeypatch, point, lambda: _formal(a, bundle)) as (pause, first):
        assert _independent_lock_is_held(bundle)
        with bounded():
            second = _formal(a, bundle)
        # D86: the second call must never release the first one's lock
        assert _independent_lock_is_held(bundle), (
            "an independent supervisor could take the lock during the first verification"
        )
        assert (second.result, second.reasons) == (e6.FAIL, refusal)
        pause.go.set()
        verdict = first.join()
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert not _independent_lock_is_held(bundle)  # released after the whole lifecycle


def test_d87_a_a_verification_re_entered_from_a_consumer_is_refused(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same thread, no deadlock: another verification of the same bundle
    started from inside the verification (C6 stage 5) is refused by the
    lease, and from inside the consumer (the use) by D-8 (D123: it was the
    lease's); the outer lock stays held."""
    a = verifying_replay
    bundle = _verify(a)
    real5: Callable[..., Any] = c6.Pipeline._stage5
    real: Callable[..., Any] = cases._accept_verified
    inner: list[e6.Verdict] = []
    held_after_inner: list[bool] = []

    def reenter() -> None:
        if len(inner) < 2:
            inner.append(e6.Verdict(e6.UNCONFIRMED, ("pending",)))  # not re-entered below
            inner[-1] = _formal(a, bundle)
            held_after_inner.append(_independent_lock_is_held(bundle))

    def stage5(self: Any) -> Any:
        reenter()
        return real5(self)

    def consumer(*args: Any, **kwargs: Any) -> Any:
        reenter()
        return real(*args, **kwargs)

    monkeypatch.setattr(c6.Pipeline, "_stage5", stage5)
    monkeypatch.setattr(cases, "_accept_verified", consumer)
    with bounded():
        verdict = _formal(a, bundle)
    assert [(v.result, v.reasons) for v in inner] == [
        (e6.FAIL, IN_PROGRESS), (e6.FAIL, fa.ACCEPTED_ONCE),
    ]  # fmt: skip
    assert held_after_inner == [True, True]
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert not _independent_lock_is_held(bundle)


def test_d87_a_release_during_a_verification_is_refused_until_it_ends(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = verifying_replay
    bundle = _verify(a)
    ledger = a["launcher"].ledger
    where = bundle.evidence_dir
    lock_fd, dir_fd = ledger._locks[where].fd, ledger._dirs[where].fd
    with paused_in(monkeypatch, "use", lambda: _formal(a, bundle)) as (pause, first):
        with bounded(), pytest.raises(trust.TrustError, match="being verified"):
            a["launcher"].release(bundle)
        # nothing was changed: the descriptors are open, the evidence retained
        os.fstat(lock_fd)
        os.fstat(dir_fd)
        assert Path(where).is_dir()
        assert _independent_lock_is_held(bundle)
        pause.go.set()
        verdict = first.join()
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    before = _fds()
    assert a["launcher"].release(bundle) is True  # after the lease
    assert _fds() == before - 2
    assert list(a["root"].iterdir()) == []


def test_d87_a_close_during_a_verification_releases_the_others_then_refuses(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = verifying_replay
    busy, idle = _verify(a), _verify(a)
    with paused_in(monkeypatch, "use", lambda: _formal(a, busy)) as (pause, first):
        with bounded(), pytest.raises(trust.TrustError, match="being verified"):
            a["launcher"].close()
        assert not Path(idle.evidence_dir).exists()  # the idle bundle was released
        assert a["launcher"].ledger.retained_lock(idle.evidence_dir) is None
        assert Path(busy.evidence_dir).is_dir()
        assert _independent_lock_is_held(busy)
        pause.go.set()
        verdict = first.join()
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    a["launcher"].close()  # after the lease
    assert list(a["root"].iterdir()) == []
    assert (a["launcher"].ledger._locks, a["launcher"].ledger._dirs) == ({}, {})


def test_d87_a_the_lease_covers_the_held_descriptor_references(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The held descriptors are examined INSIDE the lease: a release while
    they are examined is refused (it could otherwise close them, and their
    numbers could be reused, between the check and the use)."""
    a = verifying_replay
    bundle = _verify(a)
    ledger = a["launcher"].ledger
    real: Callable[[str], str] = ledger._held_problem
    refused: list[str] = []

    def examined(where: str) -> str:
        try:
            a["launcher"].release(bundle)
        except trust.TrustError as exc:
            refused.append(str(exc))
        return real(where)

    monkeypatch.setattr(ledger, "_held_problem", examined)
    with bounded():
        verdict = _formal(a, bundle)
    assert len(refused) == 1
    assert "being verified" in refused[0]
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)


def test_d87_a_an_exception_in_a_consumer_ends_the_lease(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D123 (W62 2.4): changed expectation -- an ``Exception`` in the
    consumer is C6's refusal ``E6_C6_USE`` (FAIL, after the disposal; it
    propagated before). The lease ends: the lock is free and the bundle can
    be released (it is refused while leased)."""
    a = verifying_replay
    bundle = _verify(a)

    def failing(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("synthetic consumer failure")

    with monkeypatch.context() as mp:
        mp.setattr(cases, "_accept_verified", failing)
        with bounded():
            failed = _formal(a, bundle)
    assert (failed.result, failed.reasons) == (
        e6.FAIL,
        ("the retained evidence: E6_C6_USE: RuntimeError: synthetic consumer failure",),
    )
    assert not _independent_lock_is_held(bundle)
    with bounded():
        assert a["launcher"].release(bundle) is True


def test_d87_a_a_partial_construction_failure_ends_the_lease(
    verifying_replay: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D123: the partial construction is the C6 pipeline's (there is no copy
    to make): ``acceptance_pipeline`` refusing ends the lease; the bundle is
    not marked accepted, so the next acceptance is clean."""
    a = verifying_replay
    bundle = _verify(a)

    def no_pipeline(*args: Any, **kwargs: Any) -> Any:
        raise lm.RecordError("synthetic: no pipeline")

    with monkeypatch.context() as mp:
        mp.setattr(lm, "acceptance_pipeline", no_pipeline)
        with bounded():
            failed = _formal(a, bundle)
    assert (failed.result, failed.reasons) == (
        e6.FAIL, ("the retained evidence: E6_C6_LAUNCH: synthetic: no pipeline",),
    )  # fmt: skip
    assert not _independent_lock_is_held(bundle)
    with bounded():
        verdict = _formal(a, bundle)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)


def test_d87_a_repeated_sequential_verifications_each_take_their_own_lease(
    verifying_replay: Any,
) -> None:
    """D123 (W62 D-8): changed expectation -- the same bundle is accepted
    once; the repeats are refused before any lease (it was clean three
    times). Nothing accumulates: no lock held, no descriptor left, and the
    next bundle takes and ends its own lease."""
    a = verifying_replay
    bundle = _verify(a)
    before = _fds()
    for n in range(3):
        with bounded():
            verdict = _formal(a, bundle)
        want = (e6.UNCONFIRMED, SYNTHETIC) if n == 0 else (e6.FAIL, fa.ACCEPTED_ONCE)
        assert (verdict.result, verdict.reasons) == want
        assert not _independent_lock_is_held(bundle)
        assert _fds() == before
    assert a["launcher"].release(bundle) is True
    other = _verify(a)
    with bounded():
        verdict = _formal(a, other)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
    assert not _independent_lock_is_held(other)


def test_d87_a_independent_lock_contention_fails_closed_and_ends_the_lease(
    verifying_replay: Any,
) -> None:
    a = verifying_replay
    bundle = _verify(a)
    held = sr.acquire_lock(_record(bundle))
    try:
        with bounded():
            busy = _formal(a, bundle)
    finally:
        os.close(held)
    assert busy.result == e6.FAIL
    # D123 (W-C3a): C6 takes the lock at stage 3 (its code, not the record's)
    assert busy.reasons == (fa.C6_BUSY,)
    with bounded():
        after = _formal(a, bundle)  # the refused call left no lease behind
    assert (after.result, after.reasons) == (e6.UNCONFIRMED, SYNTHETIC)
