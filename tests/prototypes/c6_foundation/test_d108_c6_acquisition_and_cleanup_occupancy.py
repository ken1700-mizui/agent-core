"""D108 addition (Codex D106 accounting table on frozen D105).

D106A-02: an acquisition interrupted after it recorded its attempt (at the
attempt commit, or just before or after the claim token is recorded) left
nothing visible: the public state stayed UNACQUIRED, no failure was
recorded and the completion's unresolved indicators were false, although a
second ``acquire`` was refused and ``dispose`` was needed to recover. The
lifecycle record now carries ``acquisition_unresolved``: the SAME single
assignment that records the attempt sets it, and the assignment that
records the acquisition's result clears it (RETAINED, a refused claim, or
the disposal that recovers the attempt). ``completion()`` reports it.

Cleanup double occupancy: before case A (P107-01) an interrupted disposal
whose source was never called held its cleanup SCANS reservation
UNRESOLVED while the recovery settled a second one, so two cleanup scans
were occupied for one disposal. After case A, the settled-plus-unresolved
cleanup SCANS after recovery exceed one scan only when the outcome is
really unknown (the disposal was attempted: UNCONFIRMED).
"""

from __future__ import annotations

import types
from collections import Counter
from collections.abc import Sequence
from typing import Any

import pytest

from prototypes.c6_foundation.foundation import (
    DuplicateOwnership,
    InvalidSource,
    InvalidTransition,
    OwnershipRegistry,
    OwnerState,
    ReservationState,
    SourceDisposal,
    SyntheticOwner,
)
from prototypes.c6_foundation.test_d99_c6_interruption import Source, _budget, _owner
from prototypes.c6_foundation.test_d108_c6_cleanup_rescan_lockexit import (
    ERRORS,
    WATCHES,
    _call,
    _cleanup,
    _line,
    _state,
    _watch,
)

RS = ReservationState
ACQUIRE = SyntheticOwner._acquire
COMMIT = SyntheticOwner._commit
AFTER_COMMIT = _line(COMMIT, "return  # after owner commit")
CLAIM_COMMIT = _line(ACQUIRE, "self._commit(claim=claim)")


def _unresolved(owner: SyntheticOwner) -> bool:
    """The public indicator (absent before D108: read as False)."""
    return bool(getattr(owner.completion(), "acquisition_unresolved", False))


# ============================================================ D106A-02


def _interrupt_acquire(
    owner: SyntheticOwner, code: types.CodeType, lineno: int, hit: int, error: type[BaseException]
) -> BaseException | None:
    """Raise once at the ``hit``-th LINE event of (code, lineno) in acquire."""
    seen = [0]

    def on_line(where: Any, line: int) -> None:
        if where is code and line == lineno:
            seen[0] += 1
            if seen[0] == hit:
                raise error("injected")

    with _watch([code], "LINE", on_line):
        outcome = _call(owner.acquire)
    assert seen[0] >= hit, "the injection did not fire"
    return outcome


# Codex's points: right after the attempt commit, and just before and just
# after the claim token is recorded in the lifecycle record.
POINTS = {
    "after-the-attempt-commit": (COMMIT.__code__, AFTER_COMMIT, 1),
    "before-the-claim-token-commit": (ACQUIRE.__code__, CLAIM_COMMIT, 1),
    "after-the-claim-token-commit": (COMMIT.__code__, AFTER_COMMIT, 2),
}


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("point", list(POINTS))
def test_d106a_02_an_interrupted_acquisition_is_visible_at_once(
    point: str, error: type[BaseException]
) -> None:
    registry = OwnershipRegistry()
    source = Source()
    owner = _owner(source, registry=registry)
    code, lineno, hit = POINTS[point]
    outcome = _interrupt_acquire(owner, code, lineno, hit, error)
    assert isinstance(outcome, error)
    # Codex's observation: nothing else shows the partial attempt
    assert owner.state is OwnerState.UNACQUIRED
    assert owner.failures == ()
    # D108: the completion shows that a recovery is needed, from the first instant
    done = owner.completion()
    assert _unresolved(owner)
    assert "the acquisition is unresolved: dispose to recover" in done.reasons
    assert not done.eligible_for_success
    # a second acquisition is refused and changes nothing
    with pytest.raises(InvalidTransition, match="already attempted"):
        owner.acquire()
    assert _unresolved(owner)
    # dispose records the interruption and recovers; the indicator is cleared
    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    failures: tuple[str, ...] = owner.failures  # read again: no narrowing from above
    assert any("the acquisition was interrupted" in f for f in failures)
    assert registry.held() == ()
    assert source.disposals == 0  # the claim was never committed: nothing to reclaim
    assert not _unresolved(owner)


def test_a_completed_acquisition_clears_the_indicator() -> None:
    owner = _owner()
    assert not _unresolved(owner)
    owner.acquire()
    assert owner.state is OwnerState.RETAINED
    assert owner._life.attempted
    assert not _unresolved(owner)
    owner.dispose()
    assert not _unresolved(owner)


def test_a_refused_claim_clears_the_indicator() -> None:
    registry = OwnershipRegistry()
    _owner(Source(), registry=registry).acquire()
    refused = _owner(Source(), registry=registry)
    with pytest.raises(DuplicateOwnership):
        refused.acquire()
    assert refused.state is OwnerState.UNACQUIRED
    assert not refused._life.attempted  # nothing registered: may be retried
    assert not _unresolved(refused)


def test_a_failed_acquisition_stays_unresolved_until_disposed() -> None:
    """A recorded acquisition failure (FAILED) has not completed nor been
    recovered: the indicator stays set until the disposal recovers it."""
    owner = _owner(Source(size=-1))
    with pytest.raises(InvalidSource, match="size must be"):
        owner.acquire()
    assert owner.state is OwnerState.FAILED
    assert _unresolved(owner)
    owner.dispose()
    assert _state(owner) is OwnerState.DISPOSED
    assert not _unresolved(owner)


def _acquire_events(watch: str) -> int:
    owner = _owner(Source(), registry=OwnershipRegistry())
    seen: list[int] = []
    codes, event = WATCHES[watch]
    with _watch(codes, event, lambda where, at: seen.append(at)):
        owner.acquire()
    return len(seen)


def _acquire_point(watch: str, index: int, error: type[BaseException]) -> str:
    registry = OwnershipRegistry()
    source = Source()
    owner = _owner(source, registry=registry)
    seen = [0]

    def on_event(where: Any, at: int) -> None:
        seen[0] += 1
        if seen[0] == index:
            raise error("injected")

    codes, event = WATCHES[watch]
    with _watch(codes, event, on_event):
        outcome = _call(owner.acquire)
    if outcome is None:
        return "not-interrupted" if _state(owner) is OwnerState.RETAINED else "other"
    life = owner._life
    # attempted and not completed: a second acquisition is refused and dispose must recover
    partial = life.attempted and not life.acquired
    shown = _unresolved(owner)
    if partial and life.state in (OwnerState.UNACQUIRED, OwnerState.ACQUIRING) and not shown:
        return "HIDDEN"
    if partial != shown:
        return f"MISMATCH:{life.state.value}:{partial}:{shown}"
    for _ in range(3):
        if _state(owner) is OwnerState.DISPOSED:
            break
        _call(owner.dispose)
    if _state(owner) is not OwnerState.DISPOSED:
        return f"NOT-RECOVERED:{owner.state.value}"
    if _unresolved(owner):
        return "STILL-SHOWN"
    if registry.held() != ():
        return "LEAK"
    return "shown-then-recovered" if partial else "nothing-attempted"


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("watch", list(WATCHES))
def test_a_single_interruption_anywhere_in_acquire_is_never_hidden(
    watch: str, error: type[BaseException]
) -> None:
    """One interruption at every LINE (owner, ledger and claim commits, the
    source) or every owner INSTRUCTION of an acquisition: whenever the
    attempt is recorded, the indicator is set from that instant (never a
    partial attempt behind UNACQUIRED/ACQUIRING with the indicator false),
    the indicator equals the attempt record, and dispose recovers and
    clears it."""
    total = _acquire_events(watch)
    assert total > 0
    outcomes = Counter(_acquire_point(watch, i, error) for i in range(1, total + 1))
    assert outcomes["HIDDEN"] == 0, outcomes
    assert set(outcomes) <= {
        "shown-then-recovered",
        "nothing-attempted",
        "not-interrupted",
    }, outcomes
    assert outcomes["shown-then-recovered"] > 0


# ===================================================== cleanup occupancy


OCCUPANCY_BUDGETS = {
    "tight": {"SCANS": 2, "reserve_SCANS": 1},
    "ample": {"SCANS": 4, "reserve_SCANS": 2},
}


def _occupied(owner: SyntheticOwner) -> int:
    """Cleanup SCANS settled (their actual) plus held unresolved."""
    return sum(
        actual if state is RS.SETTLED else amount if state is RS.UNRESOLVED else 0
        for state, amount, actual in _cleanup(owner.budget)
    )


def _dispose_events(watch: str, budget: str) -> int:
    owner = _owner(Source(), budget=_budget(**OCCUPANCY_BUDGETS[budget]))
    owner.acquire()
    seen: list[int] = []
    codes, event = WATCHES[watch]
    with _watch(codes, event, lambda where, at: seen.append(at)):
        owner.dispose()
    return len(seen)


def _occupancy_point(watch: str, budget: str, index: int, error: type[BaseException]) -> str:
    source = Source()
    owner = _owner(source, budget=_budget(**OCCUPANCY_BUDGETS[budget]))
    owner.acquire()
    seen = [0]

    def on_event(where: Any, at: int) -> None:
        seen[0] += 1
        if seen[0] == index:
            raise error("injected")

    codes, event = WATCHES[watch]
    with _watch(codes, event, on_event):
        _call(owner.dispose)
    for _ in range(3):
        if _state(owner) is OwnerState.DISPOSED:
            break
        if owner._life.source_disposal is SourceDisposal.UNCONFIRMED:
            break  # attempted: never repeated by design
        _call(owner.dispose)
    occupied = _occupied(owner)
    unconfirmed = owner._life.source_disposal is SourceDisposal.UNCONFIRMED
    if occupied > 1:
        return "double-after-unconfirmed" if unconfirmed else "DOUBLE"
    if occupied < source.disposals:
        return "UNACCOUNTED"
    return "unconfirmed" if unconfirmed else "single"


def occupancy_counts(watch: str, budget: str, error: type[BaseException]) -> Counter[str]:
    total = _dispose_events(watch, budget)
    assert total > 0
    return Counter(_occupancy_point(watch, budget, i, error) for i in range(1, total + 1))


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("budget", list(OCCUPANCY_BUDGETS))
@pytest.mark.parametrize("watch", list(WATCHES))
def test_cleanup_is_occupied_twice_only_when_the_outcome_is_unknown(
    watch: str, budget: str, error: type[BaseException]
) -> None:
    """One interruption at every LINE or owner INSTRUCTION of a disposal,
    then the recovery: the settled-plus-unresolved cleanup SCANS exceed one
    scan only after an attempted disposal (UNCONFIRMED)."""
    outcomes = occupancy_counts(watch, budget, error)
    assert outcomes["DOUBLE"] == 0, outcomes
    assert outcomes["UNACCOUNTED"] == 0, outcomes
    assert set(outcomes) <= {"single", "unconfirmed", "double-after-unconfirmed"}, outcomes


def test_sweep_watches_are_the_d108_ones() -> None:
    codes: Sequence[types.CodeType] = WATCHES["instruction"][0]
    assert ACQUIRE.__code__ in codes
    assert COMMIT.__code__ in codes
