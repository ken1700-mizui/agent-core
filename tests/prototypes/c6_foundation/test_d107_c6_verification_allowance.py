"""D107: the verification allowance is consumed at most once (C4-N1).

C4-N1 (Codex C05): ``submit_for_verification`` consumed its two allowances
(``SQLITE_UNITS`` and ``TEMP_STORAGE_BYTES``) and then committed
VERIFICATION_PENDING *outside* its failure handler. One interruption in
between left the owner RETAINED with no recorded failure, so a retry of the
same call succeeded and consumed the allowances a second time.

Required behaviour (option (b) of the D107 instruction): an interruption
anywhere inside the submission is recorded as a verification failure
(FAILED, ``verification=failed``), the retry is refused, and the recovery
path (``dispose``) completes it. The allowances are therefore consumed at
most once, whatever the interruption point; an owner left RETAINED after an
interrupted call has consumed nothing.

The sweeps interrupt the submission once at every watched line (the D103
line set, which includes the budget's and registry's commit functions) and
at every bytecode instruction of the owner's own code, then retry the call
and recover. Developer-authored regression tests, not independent
acceptance.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any

import pytest

from prototypes.c6_foundation.foundation import (
    Budget,
    ClaimStatus,
    InvalidTransition,
    OwnershipToken,
    OwnerState,
    Resource,
    SyntheticOwner,
    Verification,
)
from prototypes.c6_foundation.test_d101_c6_owner_lifecycle import (
    World,
    _line,
    _monitor,
    _run,
    _token,
    _world,
)
from prototypes.c6_foundation.test_d103_c6_exclusive_gate import (
    OWNER_CODES,
    Watch,
    _instructions,
    _lines,
    _recover,
)

UNITS, TEMP = 5, 10
ALLOWANCE = {Resource.SQLITE_UNITS: UNITS, Resource.TEMP_STORAGE_BYTES: TEMP}
ERRORS = pytest.mark.parametrize(
    "error", [RuntimeError("injected"), KeyboardInterrupt()], ids=["exc", "interrupt"]
)


def _owner_instructions(callback: Callable[[Any, int], None]) -> Any:
    """Every bytecode instruction of the owner's own code (the gate, the
    transitions and the lifecycle record included)."""
    return _instructions(OWNER_CODES, callback)


def _allowance(budget: Budget) -> dict[Resource, int]:
    """consumed + held + unresolved of each verification allowance."""
    balances = dict(budget.snapshot().balances)
    return {
        resource: balances[resource].consumed
        + balances[resource].held
        + balances[resource].unresolved
        for resource in ALLOWANCE
    }


def _submit(w: World) -> None:
    w.owner.submit_for_verification(UNITS, TEMP)


def _retained() -> World:
    w = _world()
    w.owner.acquire()
    assert _allowance(w.budget) == {resource: 0 for resource in ALLOWANCE}
    return w


def _interrupt_at_line(
    w: World, func: Callable[..., object], marker: str, error: BaseException
) -> None:
    """One interruption at the first execution of ``marker`` in ``func``."""
    code, line = func.__code__, _line(func, marker)
    fired = False

    def on_line(at: Any, number: int) -> None:
        nonlocal fired
        if at is code and number == line and not fired:
            fired = True
            raise error

    with _monitor([code], on_line):
        outcome = _run(functools.partial(_submit, w))
    assert fired
    assert outcome is error


# =====================================================================
# The reproduction (C05: 5/10 after the interruption, 10/20 after the retry)
# =====================================================================


@ERRORS
def test_c4_n1_an_interrupted_submission_never_consumes_the_allowance_twice(
    error: BaseException,
) -> None:
    w = _retained()
    token = _token(w.owner)
    assert isinstance(token, OwnershipToken)
    _interrupt_at_line(
        w, SyntheticOwner._submit, "self._transition(OwnerState.VERIFICATION_PENDING)", error
    )
    # recorded: a verification failure, never a silent RETAINED
    assert w.owner.state is OwnerState.FAILED
    assert w.owner.verification is Verification.FAILED
    assert any(reason.startswith("verification allowance:") for reason in w.owner.failures)
    assert _allowance(w.budget) == ALLOWANCE  # consumed exactly once
    assert _token(w.owner) is token
    assert w.registry.status(token, w.owner) is ClaimStatus.HELD
    # the retry is refused before it touches the budget
    refused = _run(functools.partial(_submit, w))
    assert isinstance(refused, InvalidTransition)
    assert "submit from failed" in str(refused)
    assert _allowance(w.budget) == ALLOWANCE
    # the recovery path completes it: one disposal, nothing unresolved
    assert _run(w.owner.dispose) is None
    done = w.owner.completion()
    assert done.state is OwnerState.DISPOSED
    assert w.source.disposals == 1
    assert _allowance(w.budget) == ALLOWANCE
    assert not done.accounting_unresolved
    assert not done.ownership_unresolved
    assert not done.eligible_for_success


@ERRORS
def test_an_interruption_after_the_pending_commit_is_recorded_and_not_repeated(
    error: BaseException,
) -> None:
    """The owner record already says VERIFICATION_PENDING when the
    interruption arrives (just after the one assignment): the submission is
    still recorded as failed (the caller never learnt it succeeded), the
    allowance stays consumed once and the retry is refused."""
    w = _retained()
    _interrupt_at_line(w, SyntheticOwner._commit, "return  # after owner commit", error)
    # the first _commit of the call is the pending transition
    assert w.owner.state is OwnerState.FAILED
    assert w.owner.verification is Verification.FAILED
    assert _allowance(w.budget) == ALLOWANCE
    assert isinstance(_run(functools.partial(_submit, w)), InvalidTransition)
    assert _allowance(w.budget) == ALLOWANCE
    assert _run(w.owner.dispose) is None
    assert w.owner.completion().state is OwnerState.DISPOSED
    assert w.source.disposals == 1


def test_a_clean_submission_still_consumes_once_and_completes() -> None:
    w = _retained()
    _submit(w)
    assert w.owner.state is OwnerState.VERIFICATION_PENDING
    assert _allowance(w.budget) == ALLOWANCE
    assert not w.owner.failures
    refused = _run(functools.partial(_submit, w))
    assert isinstance(refused, InvalidTransition)
    assert _allowance(w.budget) == ALLOWANCE
    w.owner.pass_verification()
    w.owner.dispose()
    done = w.owner.completion()
    assert done.eligible_for_success
    assert _allowance(w.budget) == ALLOWANCE


# =====================================================================
# Sweeps: one interruption at every point of the submission
# =====================================================================


def _submission_events(watch: Watch) -> int:
    w = _retained()
    count = 0

    def on_event(code: Any, where: int) -> None:
        nonlocal count
        count += 1

    with watch(on_event):
        _submit(w)
    assert w.owner.state is OwnerState.VERIFICATION_PENDING
    return count


def _interrupted_submission(index: int, error: BaseException, watch: Watch) -> list[str]:
    """Interrupt the submission at its ``index``-th watched event, retry it
    once, then recover. The allowance is consumed at most once (all or, when
    the failure is recorded, possibly nothing or the first part only, the
    D99 conservative rule); an owner left RETAINED consumed nothing; the
    source is disposed at most once; nothing is stranded."""
    w = _retained()
    label = f"{index}:{type(error).__name__}"
    count = 0
    fired = False

    def on_event(code: Any, where: int) -> None:
        nonlocal count, fired
        count += 1
        if count == index and not fired:
            fired = True
            raise error

    with watch(on_event):
        outcome = _run(functools.partial(_submit, w))
    if not fired:
        return [f"{label}: the injection point was not executed"]
    bad: list[str] = []
    if outcome is not error:
        bad.append(f"{label}: the caller received {outcome!r}")
    state, spent = w.owner.state, _allowance(w.budget)
    recorded = any(reason.startswith("verification allowance:") for reason in w.owner.failures)
    nothing = {resource: 0 for resource in ALLOWANCE}
    if state is OwnerState.RETAINED:
        if spent != nothing:
            bad.append(f"{label}: RETAINED after consuming {spent}")
        if w.owner.failures:
            bad.append(f"{label}: RETAINED with failures {w.owner.failures}")
    elif state is OwnerState.FAILED:
        if not recorded or w.owner.verification is not Verification.FAILED:
            bad.append(f"{label}: FAILED without the allowance failure recorded")
    elif state is OwnerState.VERIFICATION_PENDING:
        if spent != ALLOWANCE:  # a lost response after a complete submission
            bad.append(f"{label}: VERIFICATION_PENDING with {spent}")
    else:
        bad.append(f"{label}: unexpected state {state.value}")
    retry = _run(functools.partial(_submit, w))
    if state is OwnerState.RETAINED:
        if retry is not None:
            bad.append(f"{label}: the retry from an untouched RETAINED failed: {retry!r}")
    elif not isinstance(retry, InvalidTransition):
        bad.append(f"{label}: the retry was not refused: {retry!r}")
    after = _allowance(w.budget)
    for resource, amount in after.items():
        if amount not in (0, ALLOWANCE[resource]):
            bad.append(f"{label}: {resource.name} consumed {amount}")
    if after != ALLOWANCE and not recorded:
        bad.append(f"{label}: a partial allowance {after} without a recorded failure")
    bad.extend(_recover(w, label))
    if _allowance(w.budget) != after:
        bad.append(f"{label}: recovery changed the allowance")
    if w.source.disposals > 1:
        bad.append(f"{label}: the source was disposed {w.source.disposals} times")
    return bad


WATCHES = pytest.mark.parametrize(
    "watch", [_lines, _owner_instructions], ids=["line", "instruction"]
)


@ERRORS
@WATCHES
def test_an_interruption_anywhere_in_the_submission_consumes_at_most_once(
    watch: Watch, error: BaseException
) -> None:
    total = _submission_events(watch)
    assert total > 100
    violations: list[str] = []
    for index in range(1, total + 1):
        violations.extend(_interrupted_submission(index, error, watch))
    assert violations == []


def test_the_sweeps_reach_every_line_of_the_submission() -> None:
    """Every line of ``_submit`` (and both consumptions' commits) is
    executed inside the swept call, so the sweep covers the gap C4-N1
    found."""
    body = SyntheticOwner._submit.__code__
    seen: set[int] = set()
    commits = 0

    def on_line(code: Any, line: int) -> None:
        nonlocal commits
        if code is body:
            seen.add(line)
        if code is Budget._commit.__code__:
            commits += 1

    w = _retained()
    with _lines(on_line):
        _submit(w)
    needed = {
        _line(SyntheticOwner._submit, "units = _count(sqlite_units"),
        _line(SyntheticOwner._submit, "self._spend(Resource.SQLITE_UNITS, units)"),
        _line(SyntheticOwner._submit, "self._spend(Resource.TEMP_STORAGE_BYTES, temp)"),
        _line(SyntheticOwner._submit, "self._transition(OwnerState.VERIFICATION_PENDING)"),
    }
    assert needed <= seen
    assert commits >= 2
