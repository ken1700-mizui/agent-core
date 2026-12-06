"""D110 (C6F-N1, C6-A final internal review F01).

An operation that fails NATURALLY (a source read fails, the assembler
fails, the budget refuses a read, the source's ``dispose`` raises) runs
its failure handling: it closes its reservations and records the failure.
A single interruption that landed in that handling (at the reservation's
closing commit, or at the failure record) left a reservation RESERVED or
IN_PROGRESS that ``dispose`` never closed, and at the disposal's failure
record it lost the source's own exception from the record.

Now a closing step whose own commit is interrupted keeps the reservation
and its known actual in the owner's lifecycle record (one assignment);
``dispose`` closes every kept reservation from that record with the
recorded actual: 0 when the record proves nothing was consumed, the known
actual when it is known, held UNRESOLVED only when the outcome is really
unknown. The close is idempotent, so a reservation the interrupted step
did close is never counted twice. A failure record interrupted while it
is written is recorded with the natural failure it was handling.

The points are found semantically (the commit instruction reached from a
given owner step), not by offset: the offsets move with the fix.
"""

from __future__ import annotations

import dis
import functools
import itertools
import sys
import types
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import pytest

from prototypes.c6_foundation.foundation import (
    Budget,
    OwnershipRegistry,
    Purpose,
    ReservationState,
    Resource,
    SyntheticOwner,
)
from prototypes.c6_foundation.test_d99_c6_interruption import Source, _budget, _owner
from prototypes.c6_foundation.test_d103_c6_exclusive_gate import OWNER_CODES
from prototypes.c6_foundation.test_d108_c6_cleanup_rescan_lockexit import ERRORS, _call, _watch

R = Resource
RS = ReservationState
OPEN = (RS.RESERVED, RS.IN_PROGRESS)
FAIL_LISTS = ("_work_failures", "_verification_failures", "_cleanup_failures", "_recovery_failures")
SELF_CODES = [c for c in OWNER_CODES if c.co_qualname.startswith("SyntheticOwner.")]
LEDGER = Budget._commit.__code__
CLAIMS = OwnershipRegistry._commit.__code__
WATCHED = [*SELF_CODES, LEDGER, CLAIMS]


class SourceFault(Exception):  # noqa: N818 -- domain name
    """The natural failure of the synthetic source (never injected)."""


class FaultySource(Source):
    """A source that fails naturally: at its n-th read, or in ``dispose``."""

    def __init__(self, read_fail_at: int = 0, dispose_raises: bool = False, **kw: Any) -> None:
        super().__init__(**kw)
        self.read_fail_at = read_fail_at
        self.dispose_raises = dispose_raises
        self.faults: list[SourceFault] = []

    def read_chunk(self, offset: int, length: int) -> bytes:
        part = super().read_chunk(offset, length)
        if len(self.reads) == self.read_fail_at:
            fault = SourceFault(f"read {len(self.reads)} failed")
            self.faults.append(fault)
            raise fault
        return part

    def dispose(self) -> object:
        confirm = super().dispose()
        if self.dispose_raises:
            fault = SourceFault("dispose failed")
            self.faults.append(fault)
            raise fault
        return confirm


class FailingAssembler:
    def __init__(self) -> None:
        self.faults: list[SourceFault] = []

    def __call__(self, parts: object) -> object:
        fault = SourceFault("assembly failed")
        self.faults.append(fault)
        raise fault


# ------------------------------------------------------------- scenarios


@dataclass
class Run:
    owner: SyntheticOwner
    source: FaultySource
    budget: Budget
    faults: list[SourceFault]
    prefix: tuple[str, ...]
    op: str


def _scenario(name: str) -> Run:
    """The C6F extension fixtures (one budget each)."""
    source = FaultySource()
    budget = _budget()
    kwargs: dict[str, Any] = {}
    faults = source.faults
    prefix: tuple[str, ...] = ()
    op = "acquire"
    if name == "readfail":
        source.read_fail_at = 2
    elif name == "asmfail":
        assembler = FailingAssembler()
        kwargs["assembler"] = assembler
        faults = assembler.faults
    elif name == "budget":
        budget = _budget(READ_BYTES=16, reserve_READ_BYTES=0)  # the third read is refused
    elif name == "dispose_raise":
        source.dispose_raises = True
        prefix, op = ("acquire",), "dispose"
    elif name == "dispose_false":
        source.confirm = False
        prefix, op = ("acquire",), "dispose"
    elif name == "acqfailed":
        source.read_fail_at = 2
        prefix, op = ("acquire",), "dispose"
    elif name == "submit_budget":
        budget = _budget(SQLITE_UNITS=4)
        prefix, op = ("acquire",), "submit"
    elif name == "rescan_budget":
        budget = _budget(SCANS=2, reserve_SCANS=1)
        prefix, op = ("acquire",), "rescan"
    else:
        raise AssertionError(name)
    owner = _owner(source, budget, **kwargs)
    return Run(owner, source, budget, faults, prefix, op)


def _invoke(owner: SyntheticOwner, op: str) -> None:
    if op == "acquire":
        owner.acquire()
    elif op == "dispose":
        owner.dispose()
    elif op == "submit":
        owner.submit_for_verification(8, 8)
    elif op == "rescan":
        owner.rescan("d110")
    else:
        raise AssertionError(op)


def _prepare(name: str) -> Run:
    run = _scenario(name)
    for op in run.prefix:
        _call(functools.partial(_invoke, run.owner, op))
    return run


# ----------------------------------------------------------- commit points


def _commit_points() -> dict[types.CodeType, dict[int, str]]:
    """The commit instructions: the ledger, claims and lifecycle stores, the
    failure appends and the source's dispose (the CALL that runs them)."""
    table: dict[types.CodeType, dict[int, str]] = {}
    for code in WATCHED:
        ins = list(dis.get_instructions(code))
        found: dict[int, str] = {}
        for k, i in enumerate(ins):
            if i.opname == "STORE_ATTR":
                if code is LEDGER and i.argval == "_ledger":
                    found[i.offset] = "ledger"
                elif code is CLAIMS and i.argval == "_state":
                    found[i.offset] = "claims"
                elif code.co_qualname == "SyntheticOwner._commit" and i.argval == "_life":
                    found[i.offset] = "life"
            if code in (LEDGER, CLAIMS) or i.opname != "LOAD_ATTR" or k == 0:
                continue
            prev = ins[k - 1]
            kind = None
            if i.argval == "append" and prev.opname == "LOAD_ATTR" and prev.argval in FAIL_LISTS:
                kind = "failure"
            elif i.argval == "dispose" and prev.opname == "LOAD_ATTR" and prev.argval == "_source":
                kind = "source.dispose"
            if kind is not None:
                call = next(j for j in ins[k + 1 :] if j.opname.startswith("CALL"))
                found[call.offset] = kind
        if found:
            table[code] = found
    return table


POINTS = _commit_points()
NEXT = {
    code: {a.offset: b.offset for a, b in itertools.pairwise(ins)}
    for code in POINTS
    for ins in [list(dis.get_instructions(code))]
}


def _owner_step(frame: types.FrameType | None) -> str:
    """The first owner step (method or its lambda) on the stack, with any
    nested-code suffix removed: '_accounted' for both a direct call and
    a call made by a lambda defined inside it."""
    while frame is not None:
        q = frame.f_code.co_qualname
        if q.startswith("SyntheticOwner.") and not q.startswith("SyntheticOwner._recover"):
            return q.removeprefix("SyntheticOwner.").split(".", 1)[0]
        frame = frame.f_back
    return ""


def _frame_of(code: types.CodeType) -> types.FrameType:
    frame = sys._getframe(1)
    while frame.f_code is not code:
        frame = frame.f_back  # type: ignore[assignment]
    return frame


def _label(code: types.CodeType, offset: int, frame: types.FrameType) -> str:
    """A semantic name: kind, the Budget/registry operation and the owner step."""
    kind = POINTS[code][offset]
    if kind in ("ledger", "claims"):
        operation = frame.f_back.f_code.co_name if frame.f_back else "?"
        return f"{kind}:{operation}@{_owner_step(frame)}"
    if kind == "life":
        return f"life@{_owner_step(frame.f_back)}"
    return f"{kind}@{_owner_step(frame)}"


@contextmanager
def _injection(
    pick: Callable[[str, int], bool], position: str, error: type[BaseException]
) -> Iterator[list[str]]:
    """Raise ``error`` once: at the picked commit instruction (B), at the
    next instruction of its frame (A), or at the next owner instruction
    after it (R). ``pick(label, n)`` gets the label and its occurrence."""
    seen: Counter[str] = Counter()
    fired: list[str] = []
    armed: list[tuple[types.CodeType, int | None]] = []

    def on_instruction(code: types.CodeType, offset: int) -> None:
        if fired:
            return
        if armed:
            where, at = armed[0]
            if (at is None and code in SELF_CODES) or (code is where and offset == at):
                fired.append("fired")
                raise error("injected")
            return
        kinds = POINTS.get(code)
        if kinds is None or offset not in kinds:
            return
        label = _label(code, offset, _frame_of(code))
        seen[label] += 1
        if not pick(label, seen[label]):
            return
        if position == "B":
            fired.append(label)
            raise error("injected")
        if position == "A":
            armed.append((code, NEXT[code][offset]))
        else:
            armed.append((code, None))

    with _watch(WATCHED, "INSTRUCTION", on_instruction):
        yield fired


def _trace(name: str) -> list[str]:
    """The commit points the uninjected operation reaches, in order."""
    run = _prepare(name)
    labels: list[str] = []

    def record(label: str, n: int) -> bool:
        labels.append(label)
        return False

    with _injection(record, "B", RuntimeError):
        _call(lambda: _invoke(run.owner, run.op))
    return labels


# ------------------------------------------------------------- invariants


def _records(budget: Budget, resource: Resource, purpose: Purpose | None = None) -> list[Any]:
    return [
        (state, amount, actual)
        for _, r, p, amount, state, actual in budget.snapshot().reservations
        if r is resource and (purpose is None or p is purpose)
    ]


def _violations(run: Run) -> list[str]:
    """After the follow-up ``dispose``: every reservation closed, the unknown
    held explicitly UNRESOLVED and reported, the natural failure recorded,
    and no effect counted more (or less) than it happened."""
    owner, budget, source = run.owner, run.budget, run.source
    out: list[str] = []
    if budget.outstanding():
        out.append(f"outstanding {budget.outstanding()}")
    if getattr(owner._life, "unclosed", ()):
        out.append("kept reservations not closed by dispose")
    outcome = owner.completion()
    if budget.unresolved_total() and not (
        outcome.accounting_unresolved and "accounting is unresolved" in outcome.reasons
    ):
        out.append("an unresolved amount is not reported")
    text = " | ".join(owner.failures)
    for fault in run.faults:
        if repr(fault) not in text:
            out.append(f"natural failure not recorded: {fault!r}")
    if run.op in ("acquire", "dispose"):
        read = sum(length for _, length in source.reads)
        reads = _records(budget, R.READ_BYTES)
        settled = sum(a for s, _, a in reads if s is RS.SETTLED)
        held = sum(m for s, m, _ in reads if s is RS.UNRESOLVED)
        if settled > read:
            out.append(f"reads counted twice: settled {settled} > read {read}")
        if settled + held < read:
            out.append(f"reads not accounted: {settled}+{held} < read {read}")
    cleanup = _records(budget, R.SCANS, Purpose.CLEANUP)
    done = sum(a for s, _, a in cleanup if s is RS.SETTLED)
    unknown = sum(m for s, m, _ in cleanup if s is RS.UNRESOLVED)
    if done > source.disposals:
        out.append(f"disposal counted twice: settled {done} > called {source.disposals}")
    if done + unknown < source.disposals:
        out.append("source disposal not accounted")
    return out


def _follow_up(run: Run) -> None:
    _call(run.owner.dispose)


# ------------------------------------------------- the seven review points


def _closing(step: str) -> Callable[[str, int], bool]:
    """The first closing (abandon) commit of the given owner step."""
    return lambda label, n: label == f"ledger:abandon@{step}" and n == 1


def _cleanup_record(label: str, n: int) -> bool:
    return label == "failure@_dispose" and n == 1


# name: (scenario, picker, position). The inspector's C6F-N1 points on 177fee2.
REVIEW_POINTS: dict[str, tuple[str, Callable[[str, int], bool], str]] = {
    "readfail/079": ("readfail", _closing("_accounted"), "B"),
    "readfail/083": ("readfail", _closing("_acquire_claimed"), "B"),
    "asmfail/103": ("asmfail", _closing("_acquire_claimed"), "B"),
    "budget/059": ("budget", _closing("_acquire_claimed"), "B"),
    "dispose!raise/025": ("dispose_raise", _cleanup_record, "B"),
    "dispose!raise/026": ("dispose_raise", _cleanup_record, "A"),
    "dispose!raise/027": ("dispose_raise", _closing("_dispose"), "B"),
}


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("point", sorted(REVIEW_POINTS))
def test_c6f_n1_a_failure_path_interruption_is_closed_by_dispose(
    point: str, error: type[BaseException]
) -> None:
    name, pick, position = REVIEW_POINTS[point]
    run = _prepare(name)
    with _injection(pick, position, error) as fired:
        _call(lambda: _invoke(run.owner, run.op))
    assert fired, f"{point}: the injection did not fire"
    refused = any("BudgetExceeded" in f for f in run.owner.failures)
    assert run.faults or refused, f"{point}: the natural failure did not happen"
    _follow_up(run)
    assert _violations(run) == []


def test_the_review_points_are_reached_in_their_failure_handling() -> None:
    """Each point is the closing commit or the failure record of a failure
    path: the natural failure happened before it in the same run."""
    for name, step in (
        ("readfail", "_accounted"),
        ("readfail", "_acquire_claimed"),
        ("asmfail", "_acquire_claimed"),
        ("budget", "_acquire_claimed"),
        ("dispose_raise", "_dispose"),
    ):
        labels = _trace(name)
        assert f"ledger:abandon@{step}" in labels, (name, step, labels)
    assert "failure@_dispose" in _trace("dispose_raise")


# ------------------------------------------------- single-interruption sweep


SWEEP = (
    "readfail",
    "asmfail",
    "budget",
    "dispose_raise",
    "dispose_false",
    "acqfailed",
    "submit_budget",
    "rescan_budget",
)


def _sweep(name: str, error: type[BaseException]) -> Counter[str]:
    """Every commit point of the failing operation, at B, A and R (R only
    after a Budget or registry commit), with one interruption, then one
    ``dispose``. Returns the violations (and the number of conditions)."""
    labels = _trace(name)
    result: Counter[str] = Counter()
    seen: Counter[str] = Counter()
    for label in labels:
        seen[label] += 1
        n = seen[label]
        positions = ("B", "A", "R") if label.startswith(("ledger", "claims")) else ("B", "A")
        for position in positions:
            run = _prepare(name)

            def pick(got: str, k: int, label: str = label, n: int = n) -> bool:
                return got == label and k == n

            with _injection(pick, position, error) as fired:
                _call(functools.partial(_invoke, run.owner, run.op))
            if not fired:
                result["not reached"] += 1
                continue
            result["conditions"] += 1
            _follow_up(run)
            for violation in _violations(run):
                result[f"{label}#{n}/{position}: {violation}"] += 1
    return result


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("name", SWEEP)
def test_a_single_interruption_on_a_failure_path_leaves_nothing_unclosed(
    name: str, error: type[BaseException]
) -> None:
    result = _sweep(name, error)
    assert result["conditions"] > 0
    violations = {k: v for k, v in result.items() if k not in ("conditions", "not reached")}
    assert violations == {}


def test_the_sweep_reaches_the_failure_handling_of_every_fixture() -> None:
    """Each failing fixture really fails naturally without injection."""
    for name in SWEEP:
        run = _prepare(name)
        outcome = _call(functools.partial(_invoke, run.owner, run.op))
        failed = bool(run.faults) or outcome is not None or bool(run.owner.failures)
        assert failed, name


# ------------------------------------------ the closing amount from the record


def _first(step: str, operation: str) -> Callable[[str, int], bool]:
    return lambda label, n: label == f"ledger:{operation}@{step}" and n == 1


@contextmanager
def _two(
    first: Callable[[str, int], bool],
    second: Callable[[str, int], bool],
    error: type[BaseException],
) -> Iterator[list[str]]:
    """Two interruptions: one makes the operation fail, the other hits its
    closing commit (the D108 case A shape, now on a failure path)."""
    hits: list[str] = []
    stage = [0]

    def pick(label: str, n: int) -> bool:
        if stage[0] == 0 and first(label, n):
            stage[0] = 1
            hits.append(label)
            return True
        if stage[0] == 1 and second(label, n):
            stage[0] = 2
            hits.append(label)
            return True
        return False

    seen: Counter[str] = Counter()

    def on_instruction(code: types.CodeType, offset: int) -> None:
        kinds = POINTS.get(code)
        if stage[0] == 2 or kinds is None or offset not in kinds:
            return
        label = _label(code, offset, _frame_of(code))
        seen[label] += 1
        if pick(label, seen[label]):
            raise error("injected")

    with _watch(WATCHED, "INSTRUCTION", on_instruction):
        yield hits


def _life_commit_from_dispose(label: str, n: int) -> bool:
    """The lifecycle commit made by ``_dispose`` itself: the attempt record
    (source disposal UNCONFIRMED), committed BEFORE the source is called."""
    return label == "life@_dispose" and n == 1


# name: (prefix, op, first interruption, owner step that closes, resource, purpose, actual)
KNOWN = {
    "disposal never ran: 0": (
        ("acquire",),
        "dispose",
        _life_commit_from_dispose,
        "_dispose",
        R.SCANS,
        Purpose.CLEANUP,
        0,
    ),
    "disposal returned: 1": (
        ("acquire",),
        "dispose",
        _first("_dispose", "settle"),
        "_dispose",
        R.SCANS,
        Purpose.CLEANUP,
        1,
    ),
    "read returned: its length": (
        (),
        "acquire",
        _first("_accounted", "settle"),
        "_accounted",
        R.READ_BYTES,
        Purpose.WORK,
        8,
    ),
    "copy assembled: its size": (
        (),
        "acquire",
        _first("_acquire_claimed", "settle"),
        "_acquire_claimed",
        R.WRITE_COPY_BYTES,
        Purpose.WORK,
        30,
    ),
}


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
@pytest.mark.parametrize("case", sorted(KNOWN))
def test_dispose_closes_a_kept_reservation_with_the_recorded_actual(
    case: str, error: type[BaseException]
) -> None:
    prefix, op, first, step, resource, purpose, actual = KNOWN[case]
    source = Source()
    budget = _budget()
    owner = _owner(source, budget)
    for name in prefix:
        _invoke(owner, name)
    with _two(first, _closing(step), error) as hits:
        _call(lambda: _invoke(owner, op))
    assert len(hits) == 2, hits
    before = _records(budget, resource, purpose)
    assert any(s in OPEN for s, _, _ in before), before  # the closing commit was interrupted
    _call(owner.dispose)
    after = _records(budget, resource, purpose)
    closed = [rec for rec, old in zip(after[: len(before)], before, strict=True) if old[0] in OPEN]
    assert closed == [(RS.SETTLED, closed[0][1], actual)]
    assert budget.outstanding() == 0
    assert budget.unresolved(resource) == 0
    assert not getattr(owner._life, "unclosed", ())


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
def test_a_reservation_closed_before_the_interruption_is_not_closed_again(
    error: type[BaseException],
) -> None:
    """The interruption lands right AFTER the closing commit (A): the
    reservation is closed and kept; dispose's close leaves it as it is."""
    run = _prepare("readfail")
    with _injection(_closing("_accounted"), "A", error) as fired:
        _call(lambda: _invoke(run.owner, run.op))
    assert fired
    reads = _records(run.budget, R.READ_BYTES)
    assert [m for s, m, _ in reads if s is RS.UNRESOLVED] == [8]  # closed by the step itself
    _follow_up(run)
    assert _records(run.budget, R.READ_BYTES) == reads
    assert _violations(run) == []


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
def test_the_source_exception_is_kept_with_the_interruption(error: type[BaseException]) -> None:
    """dispose!raise/025: the failure record of the disposal is interrupted
    while it is written. The source's exception and the interruption are
    both recorded; the interruption propagates (an ordinary one too, as a
    failure of the failure handling), and the next dispose recovers."""
    run = _prepare("dispose_raise")
    with _injection(_cleanup_record, "B", error):
        raised = _call(run.owner.dispose)
    assert type(raised) is error
    (fault,) = run.faults
    text = " | ".join(run.owner.failures)
    assert repr(fault) in text
    assert repr(raised) in text
    _follow_up(run)
    assert _violations(run) == []


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
def test_an_interrupted_closure_in_dispose_keeps_the_record_for_the_next(
    error: type[BaseException],
) -> None:
    """dispose's own close of a kept reservation is interrupted: the record
    is cleared only after every kept reservation closed, so the next
    ``dispose`` still closes it (accounting only, nothing else repeated)."""
    run = _prepare("readfail")
    with _injection(_closing("_accounted"), "B", error):
        _call(lambda: _invoke(run.owner, run.op))
    assert run.budget.outstanding() == 1
    with _injection(_closing("_close_unclosed"), "B", error) as fired:
        _call(run.owner.dispose)
    assert fired
    assert run.budget.outstanding() == 1  # the close did not commit
    _follow_up(run)
    assert _violations(run) == []
    assert run.source.disposals == 1  # the source disposal ran once


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: e.__name__)
def test_a_kept_reservation_is_reported_until_dispose_closes_it(
    error: type[BaseException],
) -> None:
    """The closing step committed (RELEASED) and the interruption landed
    right after it: nothing is outstanding, but the record still says the
    close was interrupted, and the completion reports it until ``dispose``."""
    run = _prepare("budget")
    with _injection(_closing("_acquire_claimed"), "A", error) as fired:
        _call(lambda: _invoke(run.owner, run.op))
    assert fired
    assert run.budget.outstanding() == 0
    assert run.budget.unresolved_total() == 0
    outcome = run.owner.completion()
    assert outcome.accounting_unresolved
    assert "accounting is unresolved" in outcome.reasons
    _follow_up(run)
    assert not run.owner._life.unclosed
    assert _violations(run) == []
