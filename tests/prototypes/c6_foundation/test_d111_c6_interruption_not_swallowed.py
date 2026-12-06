"""D111 (D110 check: H01, H03, H04).

H01. A failure handler's closing step (``abandon``) that is interrupted
keeps its reservation for ``dispose`` (D110), but the interruption itself
was swallowed: the handler re-raised the natural failure it was handling,
and ``dispose`` returned normally after an ordinary failure. Now the
interruption is never swallowed: the record (the kept reservation and the
natural failure) is written first, then the very instance of the
interruption propagates to the caller, with the natural failure in its
chain (``__context__``). Inside ``dispose`` the same: it does not return
normally. The accounting outcome is unchanged: the reservation stays kept
and the next ``dispose`` closes it from the record.

H03. A failure record interrupted while it is written skips the
transition that follows it (FAILED, or the settling of a failed disposal):
the owner stays ACQUIRING or DISPOSING, and the next ``dispose`` recovers.

H04. The lifecycle record is replaced by ONE assignment: a record rewrite
(including the one that keeps a reservation) commits exactly once.
"""

from __future__ import annotations

import ast
import dis
import functools
import inspect
import itertools
import textwrap
import types
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import cast

import pytest

from prototypes.c6_foundation.foundation import (
    BudgetExceeded,
    InvalidTransition,
    OwnerState,
    SyntheticOwner,
    Verification,
)
from prototypes.c6_foundation.test_d99_c6_interruption import _budget, _owner
from prototypes.c6_foundation.test_d108_c6_cleanup_rescan_lockexit import ERRORS, _call, _watch
from prototypes.c6_foundation.test_d110_c6_failure_path_closure import (
    POINTS,
    REVIEW_POINTS,
    WATCHED,
    FaultySource,
    Run,
    SourceFault,
    _cleanup_record,
    _closing,
    _follow_up,
    _frame_of,
    _injection,
    _invoke,
    _label,
    _prepare,
    _violations,
)

# the review points whose injection lands on a closing (abandon) commit
CLOSING = sorted(k for k in REVIEW_POINTS if k not in ("dispose!raise/025", "dispose!raise/026"))


class _Capture:
    """Stands in for the exception type: makes the injected instance and
    keeps it, so the test can compare the caller's exception by identity."""

    def __init__(self, error: type[BaseException]) -> None:
        self.error = error
        self.made: list[BaseException] = []

    def __call__(self, message: str) -> BaseException:
        instance = self.error(message)
        self.made.append(instance)
        return instance


def _inject(
    pick: Callable[[str, int], bool], position: str, capture: _Capture
) -> AbstractContextManager[list[str]]:
    return _injection(pick, position, cast(type[BaseException], capture))


def _state(run: Run) -> OwnerState:
    """The owner's state, read afresh (no narrowing across operations)."""
    return run.owner._life.state


def _chain(exc: BaseException | None) -> list[BaseException]:
    out: list[BaseException] = []
    while exc is not None and all(exc is not seen for seen in out):
        out.append(exc)
        exc = exc.__cause__ or exc.__context__
    return out


def _natural_in_chain(run: Run, raised: BaseException) -> bool:
    chain = _chain(raised)[1:]
    if run.faults:
        return any(link is fault for link in chain for fault in run.faults)
    return any(isinstance(link, BudgetExceeded) for link in chain)


def _natural_recorded(run: Run) -> bool:
    text = " | ".join(run.owner.failures)
    if run.faults:
        return all(repr(fault) in text for fault in run.faults)
    return "BudgetExceeded" in text


def _interrupted(
    point: str, error: type[BaseException]
) -> tuple[Run, BaseException | None, _Capture]:
    name, pick, position = REVIEW_POINTS[point]
    run = _prepare(name)
    capture = _Capture(error)
    with _inject(pick, position, capture) as fired:
        raised = _call(lambda: _invoke(run.owner, run.op))
    assert fired, f"{point}: the injection did not fire"
    assert len(capture.made) == 1
    return run, raised, capture


# ------------------------------------------------------------------- H01


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("point", sorted(REVIEW_POINTS))
def test_h01_the_interruption_instance_reaches_the_caller(
    point: str, error: type[BaseException]
) -> None:
    """At every point of the inspector's table: the caller receives the
    very instance of the interruption (never the natural failure, never a
    normal return), and the natural failure is in its chain."""
    run, raised, capture = _interrupted(point, error)
    assert raised is capture.made[0], f"{point}: the caller got {raised!r}"
    assert _natural_in_chain(run, raised), f"{point}: chain {_chain(raised)!r}"


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("point", sorted(REVIEW_POINTS))
def test_h01_the_record_keeps_the_natural_failure_and_the_next_dispose_closes(
    point: str, error: type[BaseException]
) -> None:
    run, _, capture = _interrupted(point, error)
    assert _natural_recorded(run), (point, run.owner.failures)
    assert repr(capture.made[0]) in " | ".join(run.owner.failures)
    if point in CLOSING:
        assert run.owner._life.unclosed, f"{point}: the reservation was not kept"
        assert run.owner.completion().accounting_unresolved
    _follow_up(run)
    assert not run.owner._life.unclosed
    assert _violations(run) == []


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
def test_h01_dispose_does_not_return_normally_when_its_closing_step_is_interrupted(
    error: type[BaseException],
) -> None:
    """dispose!raise at the closing commit of ``_dispose``: the source's own
    exception is recorded, the failed disposal is settled, the reservation
    is kept, and the interruption propagates."""
    run, raised, capture = _interrupted("dispose!raise/027", error)
    assert raised is capture.made[0]
    (fault,) = run.faults
    assert raised.__context__ is fault
    assert f"cleanup: {fault!r}" in run.owner.failures
    assert _state(run) is OwnerState.CLEANUP_INCOMPLETE
    assert run.source.disposals == 1
    assert len(run.owner._life.unclosed) == 1
    _follow_up(run)
    assert _violations(run) == []
    assert run.source.disposals == 1  # never repeated


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("step", ["_spend", "_accounted", "_acquire_claimed"])
def test_h01_every_closing_step_of_acquire_propagates_the_interruption(
    step: str, error: type[BaseException]
) -> None:
    """The three acquisition handlers, each reached by its own natural
    failure: a refused counter (``_spend``), a failed read, a failed
    assembly."""
    name = {"_spend": "spendfail", "_accounted": "readfail", "_acquire_claimed": "asmfail"}[step]
    if name == "spendfail":
        source = FaultySource()
        budget = _budget(SCANS=1, reserve_SCANS=1)  # the SCANS counter is refused at consume
        run = Run(_owner(source, budget), source, budget, source.faults, (), "acquire")
    else:
        run = _prepare(name)
    capture = _Capture(error)
    with _inject(_closing(step), "B", capture) as fired:
        raised = _call(lambda: _invoke(run.owner, run.op))
    assert fired, step
    assert raised is capture.made[0], (step, raised)
    assert _natural_in_chain(run, raised), (step, _chain(raised))
    assert _natural_recorded(run), (step, run.owner.failures)
    assert run.owner._life.unclosed
    _follow_up(run)
    assert _violations(run) == []


# The same kind (found by the D111 instruction sweep): the claim status
# query of a failure handler (``_claim_status``) recorded an interruption
# and returned "unknown", so ``dispose`` returned normally after an ordinary
# failure. Now the fail-closed state is still committed (CLEANUP_INCOMPLETE,
# or FAILED keeping the claim as ours) and the interruption propagates.

STATUS_CODE = SyntheticOwner._claim_status.__code__
STATUS_CALL = next(
    k.offset
    for k in itertools.dropwhile(
        lambda i: not (i.opname == "LOAD_ATTR" and i.argval == "status"),
        dis.get_instructions(STATUS_CODE),
    )
    if k.opname.startswith("CALL")
)


@contextmanager
def _at_status_query(capture: _Capture) -> Iterator[list[str]]:
    """Raise once at the CALL of the registry's status query in
    ``_claim_status`` (a signal-reachable instruction)."""
    fired: list[str] = []

    def on_instruction(code: types.CodeType, offset: int) -> None:
        if not fired and code is STATUS_CODE and offset == STATUS_CALL:
            fired.append("status")
            raise capture("injected")

    with _watch([STATUS_CODE], "INSTRUCTION", on_instruction):
        yield fired


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("name", ["dispose_raise", "dispose_false"])
def test_h01_an_interrupted_recovery_query_in_dispose_propagates(
    name: str, error: type[BaseException]
) -> None:
    run = _prepare(name)
    capture = _Capture(error)
    with _at_status_query(capture) as fired:
        raised = _call(run.owner.dispose)
    assert fired
    assert raised is capture.made[0], raised
    assert f"cleanup recovery: {raised!r}" in run.owner.failures
    assert any(f.startswith("cleanup: ") for f in run.owner.failures)
    assert _state(run) is OwnerState.CLEANUP_INCOMPLETE  # unknown: fail closed
    assert run.source.disposals == 1
    _follow_up(run)
    assert _violations(run) == []
    assert run.source.disposals == 1


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
def test_h01_an_interrupted_recovery_query_in_acquire_propagates(
    error: type[BaseException],
) -> None:
    """The claim commit fails with an ordinary exception (nothing
    committed; the registry admits no stand-in, so the ordinary failure is
    raised at its commit); the recovery query of the handler is then
    interrupted."""
    source = FaultySource()
    owner = _owner(source, _budget())
    natural = SourceFault("claim commit failed")
    capture = _Capture(error)
    query: list[str] = []
    seen: Counter[str] = Counter()

    def on_instruction(code: types.CodeType, offset: int) -> None:
        if query:
            return
        if code is STATUS_CODE:
            if offset == STATUS_CALL and seen["claims:commit_claim@_acquire"]:
                query.append("status")
                raise capture("injected")
            return
        kinds = POINTS.get(code)
        if kinds is None or offset not in kinds:
            return
        label = _label(code, offset, _frame_of(code))
        seen[label] += 1
        if label == "claims:commit_claim@_acquire" and seen[label] == 1:
            raise natural

    with _watch([*WATCHED, STATUS_CODE], "INSTRUCTION", on_instruction):
        raised = _call(owner.acquire)
    assert query
    assert raised is capture.made[0], raised
    assert raised.__context__ is natural
    assert f"during claim: {natural!r}" in owner.failures
    assert f"claim recovery: {raised!r}" in owner.failures
    assert _owner_state(owner) is OwnerState.FAILED
    assert owner._life.identity is not None  # unknown status: the claim is kept as ours
    _call(owner.dispose)
    assert _owner_state(owner) is OwnerState.DISPOSED
    assert source.disposals == 0  # nothing was committed: nothing to reclaim


def _owner_state(owner: SyntheticOwner) -> OwnerState:
    return owner._life.state


@pytest.mark.parametrize("step", ["_accounted", "_dispose"])
def test_a_double_interruption_keeps_the_first_interruption(step: str) -> None:
    """Outside the single-interruption model, the rule is fixed: when the
    handled exception is itself an interruption (not an ``Exception``) and
    its closing step fails too, the first interruption propagates and the
    second is recorded (an interruption is never turned into an ordinary
    failure). The reservation is kept and the next ``dispose`` closes it."""
    if step == "_accounted":
        run = _prepare("readfail")
        run.source.read_fail_at = 0  # no natural failure: the first interruption fails the read
        first = "ledger:settle@_accounted"
    else:
        run = _prepare("dispose_false")
        run.source.confirm = True
        first = "ledger:settle@_dispose"
    primary, secondary = KeyboardInterrupt("first"), RuntimeError("second")
    made = iter([primary, secondary])
    stage = [0]
    seen: Counter[str] = Counter()

    def on_instruction(code: types.CodeType, offset: int) -> None:
        kinds = POINTS.get(code)
        if stage[0] == 2 or kinds is None or offset not in kinds:
            return
        label = _label(code, offset, _frame_of(code))
        seen[label] += 1
        target = first if stage[0] == 0 else f"ledger:abandon@{step}"
        if label == target and seen[label] == 1:
            stage[0] += 1
            raise next(made)

    with _watch(WATCHED, "INSTRUCTION", on_instruction):
        raised = _call(lambda: _invoke(run.owner, run.op))
    assert stage[0] == 2
    assert raised is primary
    text = " | ".join(run.owner.failures)
    assert repr(secondary) in text
    assert repr(primary) in text
    assert run.owner._life.unclosed
    _follow_up(run)
    assert not run.owner._life.unclosed
    assert run.budget.outstanding() == 0


# ------------------------------------------------------------------- H03


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
def test_h03_an_interrupted_acquisition_record_leaves_acquiring_and_dispose_recovers(
    error: type[BaseException],
) -> None:
    """The 'during acquisition' record is interrupted: the FAILED transition
    after it does not run, the owner stays ACQUIRING, the natural failure
    is recorded with the interruption, and the next ``dispose`` recovers
    (the interrupted acquisition is recorded, the source disposed once)."""
    run = _prepare("readfail")
    capture = _Capture(error)
    with _inject(lambda label, n: label == "failure@_acquire" and n == 1, "B", capture) as fired:
        raised = _call(lambda: _invoke(run.owner, run.op))
    assert fired
    assert raised is capture.made[0]
    assert _state(run) is OwnerState.ACQUIRING
    (fault,) = run.faults
    assert f"while recording {fault!r}: {raised!r}" in run.owner.failures
    assert run.budget.outstanding() == 0  # the handlers below closed theirs
    _follow_up(run)
    assert _state(run) is OwnerState.DISPOSED
    assert "the acquisition was interrupted: acquiring" in run.owner.failures
    assert run.source.disposals == 1
    assert _violations(run) == []


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
def test_h03_an_interrupted_disposal_record_leaves_disposing_and_dispose_recovers(
    error: type[BaseException],
) -> None:
    """The 'cleanup' record of a failed disposal is interrupted: the
    settling after it does not run, the owner stays DISPOSING; the next
    ``dispose`` settles it truthfully (the attempted, unconfirmed source
    disposal is never repeated: CLEANUP_INCOMPLETE)."""
    run = _prepare("dispose_raise")
    capture = _Capture(error)
    with _inject(_cleanup_record, "B", capture) as fired:
        raised = _call(run.owner.dispose)
    assert fired
    assert raised is capture.made[0]
    assert _state(run) is OwnerState.DISPOSING
    _follow_up(run)
    assert _state(run) is OwnerState.CLEANUP_INCOMPLETE
    assert run.source.disposals == 1
    assert _violations(run) == []


# The verification steps (D111-N1, found while pinning H03): a failed
# submission or rescan whose failure record is interrupted must still end
# FAILED, so the retry is refused and consumes nothing (the contract of
# ``_submit``). Before D111 the owner stayed RETAINED and a retry consumed
# the allowance again.

VERIFY_RECORD = {
    "record/B": (lambda label, n: label == "failure@_fail_verification" and n == 1, "B"),
    "record/A": (lambda label, n: label == "failure@_fail_verification" and n == 1, "A"),
    "transition/B": (lambda label, n: label == "life@_transition" and n == 1, "B"),
}


def _verification_run(op: str) -> Run:
    """A retained owner whose submission (second allowance) or rescan
    (second consumption) is refused after the first was consumed; the
    budget would admit a retry."""
    source = FaultySource()
    if op == "submit":
        budget = _budget(TEMP_STORAGE_BYTES=4, SQLITE_UNITS=100)
    else:
        budget = _budget(SCANS=10, reserve_SCANS=1, READ_BYTES=40, reserve_READ_BYTES=0)
    run = Run(_owner(source, budget), source, budget, source.faults, (), op)
    run.owner.acquire()
    return run


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("where", sorted(VERIFY_RECORD))
@pytest.mark.parametrize("op", ["submit", "rescan"])
def test_n1_an_interrupted_verification_failure_record_still_fails_closed(
    op: str, where: str, error: type[BaseException]
) -> None:
    run = _verification_run(op)
    pick, position = VERIFY_RECORD[where]
    capture = _Capture(error)
    with _inject(pick, position, capture) as fired:
        raised = _call(lambda: _invoke(run.owner, op))
    assert fired, (op, where)
    assert raised is capture.made[0]
    assert isinstance(raised.__context__, BudgetExceeded)
    assert "BudgetExceeded" in " | ".join(run.owner.failures)
    assert _state(run) is OwnerState.FAILED
    assert run.owner._life.verification is Verification.FAILED
    consumed = run.budget.snapshot()
    retry = _call(lambda: _invoke(run.owner, op))
    assert isinstance(retry, InvalidTransition), retry
    assert run.budget.snapshot() == consumed  # the retry consumed nothing
    _follow_up(run)
    assert _state(run) is OwnerState.DISPOSED
    assert _violations(run) == []


# ------------------------------------------------------------------- H04


@contextmanager
def _observe(pick: Callable[[str, int], bool], error: type[BaseException]) -> Iterator[list[str]]:
    """Inject once at the picked commit (B) and keep recording every commit
    point reached after it (the injected label first)."""
    seen: Counter[str] = Counter()
    labels: list[str] = []

    def on_instruction(code: types.CodeType, offset: int) -> None:
        kinds = POINTS.get(code)
        if kinds is None or offset not in kinds:
            return
        label = _label(code, offset, _frame_of(code))
        seen[label] += 1
        if labels:
            labels.append(label)
        elif pick(label, seen[label]):
            labels.append(label)
            raise error("injected")

    with _watch(WATCHED, "INSTRUCTION", on_instruction):
        yield labels


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("point", CLOSING)
def test_h04_keeping_a_reservation_commits_the_record_once(
    point: str, error: type[BaseException]
) -> None:
    """The kept reservation enters the record with its actual in ONE
    assignment: no intermediate record (for example without the actual)
    is ever committed."""
    name, pick, _ = REVIEW_POINTS[point]
    run = _prepare(name)
    commits: list[tuple[object, ...]] = []
    original = SyntheticOwner._commit

    def spy(self: SyntheticOwner, **changes: object) -> None:
        if "unclosed" in changes:
            commits.append(tuple(cast(tuple[object, ...], changes["unclosed"])))
        original(self, **changes)

    with _observe(pick, error) as labels:
        SyntheticOwner._commit = spy  # type: ignore[method-assign]
        try:
            _call(lambda: _invoke(run.owner, run.op))
        finally:
            SyntheticOwner._commit = original  # type: ignore[method-assign]
    assert labels, point
    assert labels.count("life@_keep_unclosed") == 1, labels
    assert len(commits) == 1, commits
    assert commits[0] == run.owner._life.unclosed


def _life_assignments() -> Counter[str]:
    """Every assignment to ``self._life`` in SyntheticOwner, by method."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(SyntheticOwner)))
    found: Counter[str] = Counter()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for sub in ast.walk(node):
            targets: list[ast.expr] = []
            if isinstance(sub, ast.Assign):
                targets = list(sub.targets)
            elif isinstance(sub, (ast.AugAssign, ast.AnnAssign)):
                targets = [sub.target]
            for target in targets:
                if isinstance(target, ast.Attribute) and target.attr == "_life":
                    found[node.name] += 1
    return found


def test_h04_the_record_is_assigned_only_by_commit_and_once() -> None:
    assert _life_assignments() == Counter({"__init__": 1, "_commit": 1})


def test_h04_the_closure_of_the_kept_reservations_clears_the_record_once() -> None:
    """``dispose`` closes every kept reservation, then clears the record
    with ONE commit."""
    run, _, _ = _interrupted("readfail/079", KeyboardInterrupt)
    clears: list[object] = []
    original = SyntheticOwner._commit

    def spy(self: SyntheticOwner, **changes: object) -> None:
        if "unclosed" in changes:
            clears.append(changes["unclosed"])
        original(self, **changes)

    SyntheticOwner._commit = spy  # type: ignore[method-assign]
    try:
        _follow_up(run)
    finally:
        SyntheticOwner._commit = original  # type: ignore[method-assign]
    assert clears == [()]
    assert _violations(run) == []


def test_the_capture_is_the_injected_instance() -> None:
    """Self-check of the identity probe: a direct raise of the captured
    instance is caught as that instance."""
    capture = _Capture(KeyboardInterrupt)
    raised = _call(functools.partial(_raise, capture))
    assert raised is capture.made[0]


def _raise(capture: _Capture) -> None:
    raise capture("probe")
