"""D101: a recoverable owner lifecycle (D100-01, D100-02).

Faults are injected with ``sys.monitoring`` LINE events (before the line
runs), never by writing internal state. Named tests pin the boundaries the
D100 review reported and their neighbours; the sweep at the end interrupts
the clean lifecycle at EVERY line event of the owner (and at every line of
the accounting and registry commits, and of the source and assembler side
effects), once with a catchable exception and once with KeyboardInterrupt,
and then checks the same invariants after the supported recovery (dispose).
Expected values are literals worked out by hand (synthetic numbers only).
Developer-authored regression tests, not independent acceptance.
"""

from __future__ import annotations

import functools
import inspect
import sys
import threading
import types
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import pytest

from prototypes.c6_foundation.foundation import (
    Budget,
    ClaimStatus,
    Disposal,
    FoundationError,
    InvalidSource,
    InvalidTransition,
    OwnershipRegistry,
    OwnerState,
    Purpose,
    Resource,
    SourceDisposal,
    SyntheticOwner,
    Verification,
    _Gate,
)
from prototypes.c6_foundation.test_d99_c6_interruption import (
    LIMITS,
    Source,
    _owner,
    _state,
)

R = Resource
OWNER_COMMIT = "# owner commit point"
OWNER_AFTER = "# after owner commit"
COMMIT = "# commit point"
AFTER = "# after commit"
SIZE = 30  # Source(): 30 bytes, chunk 8 -> reads of 8, 8, 8, 6
READS = 4

ERRORS = pytest.mark.parametrize(
    "error", [RuntimeError("injected"), KeyboardInterrupt()], ids=["exc", "interrupt"]
)


# =====================================================================
# Injection
# =====================================================================


@dataclass
class Point:
    """Raise ``error`` once, before the ``nth`` matching execution of the
    line containing ``marker`` in ``func`` (``when`` filters on the
    monitored frame)."""

    func: Callable[..., object]
    marker: str
    error: BaseException
    when: Callable[[types.FrameType], bool] | None = None
    nth: int = 1
    seen: int = 0
    fired: int = 0


def _line(func: Callable[..., object], marker: str) -> int:
    lines, start = inspect.getsourcelines(func)
    hits = [start + i for i, text in enumerate(lines) if marker in text]
    assert len(hits) == 1, (func.__qualname__, marker, hits)
    return hits[0]


_TOOL = 4


@contextmanager
def _monitor(
    codes: Sequence[types.CodeType], on_line: Callable[[Any, int], None]
) -> Iterator[None]:
    monitoring = sys.monitoring
    monitoring.use_tool_id(_TOOL, "d101-fault-injection")
    try:
        monitoring.register_callback(_TOOL, monitoring.events.LINE, on_line)
        for code in codes:
            monitoring.set_local_events(_TOOL, code, monitoring.events.LINE)
        yield
    finally:
        for code in codes:
            monitoring.set_local_events(_TOOL, code, 0)
        monitoring.register_callback(_TOOL, monitoring.events.LINE, None)
        monitoring.free_tool_id(_TOOL)


@contextmanager
def _inject(*points: Point) -> Iterator[None]:
    table: dict[object, list[tuple[int, Point]]] = {}
    for point in points:
        code = point.func.__code__
        table.setdefault(code, []).append((_line(point.func, point.marker), point))

    def on_line(code: object, line: int) -> None:
        for at, point in table.get(code, ()):
            if line != at or point.fired:
                continue
            if point.when is not None and not point.when(sys._getframe(1)):
                continue
            point.seen += 1
            if point.seen == point.nth:
                point.fired += 1
                raise point.error

    with _monitor(list({p.func.__code__: None for p in points}), on_line):
        yield
    for point in points:
        assert point.fired == 1, f"{point.func.__qualname__} {point.marker!r} did not fire"


def _changes(**expected: object) -> Callable[[types.FrameType], bool]:
    """Match an owner commit by the values it commits."""

    def match(frame: types.FrameType) -> bool:
        changes = frame.f_locals.get("changes", {})
        return all(key in changes and changes[key] is value for key, value in expected.items())

    return match


def _called_from(func: Callable[..., object]) -> Callable[[types.FrameType], bool]:
    def match(frame: types.FrameType) -> bool:
        back = frame.f_back
        return back is not None and back.f_code is func.__code__

    return match


def _run(call: Callable[[], object]) -> BaseException | None:
    try:
        call()
    except BaseException as exc:  # noqa: BLE001 -- returned to the test
        return exc
    return None


# =====================================================================
# Helpers
# =====================================================================


class Counting:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, parts: Sequence[bytes]) -> object:
        self.calls += 1
        return b"".join(parts)


@dataclass
class World:
    owner: SyntheticOwner
    source: Source
    registry: OwnershipRegistry
    assembler: Counting

    @property
    def budget(self) -> Budget:
        return self.owner.budget


def _world() -> World:
    registry, source, assembler = OwnershipRegistry(), Source("x"), Counting()
    owner = _owner(source, registry=registry, assembler=assembler)
    return World(owner, source, registry, assembler)


def _token(owner: SyntheticOwner) -> object:
    """White-box READ of the owner's exact claim token (never written)."""
    return owner._life.claim  # read-only observation


def _verified(world: World) -> None:
    world.owner.acquire()
    world.owner.submit_for_verification(1, 1)
    world.owner.pass_verification()


def _cleanup_scans(budget: Budget) -> int:
    """consumed + held + unresolved of the CLEANUP scan records."""
    total = 0
    for _, resource, purpose, amount, state, actual in budget.snapshot().reservations:
        if resource is R.SCANS and purpose is Purpose.CLEANUP:
            total += (
                actual
                if state.value == "settled"
                else (amount if state.value in ("reserved", "in_progress", "unresolved") else 0)
            )
    return total


def _bal(budget: Budget, resource: Resource) -> tuple[int, int, int]:
    b = dict(budget.snapshot().balances)[resource]
    return (b.consumed, b.held, b.unresolved)


# =====================================================================
# D100-01: acquisition
# =====================================================================


@ERRORS
def test_d100_01_a_claim_committed_before_acquiring_is_never_overwritten(
    error: BaseException,
) -> None:
    # D100-01 exactly: commit_claim succeeded and returned to acquire; the
    # owner is interrupted before it records ACQUIRING. D99 overwrote the
    # token on a second acquire, then disposed nothing and reported clean.
    w = _world()
    point = Point(
        SyntheticOwner._commit, OWNER_COMMIT, error, when=_changes(state=OwnerState.ACQUIRING)
    )
    with _inject(point), pytest.raises(type(error)):
        w.owner.acquire()
    token = _token(w.owner)
    assert w.owner.state is OwnerState.UNACQUIRED
    assert w.registry.held() == ("x",)
    done = w.owner.completion()
    assert (done.claim, done.ownership_unresolved) == (ClaimStatus.HELD, True)
    # a repeated acquisition is refused BEFORE it touches ownership
    with pytest.raises(InvalidTransition, match="already attempted"):
        w.owner.acquire()
    assert _token(w.owner) is token
    assert w.registry.held() == ("x",)
    assert w.owner.completion().claim is ClaimStatus.HELD
    assert w.source.reads == []
    w.owner.dispose()
    done = w.owner.completion()
    assert w.source.disposals == 1  # D99: 0
    assert w.registry.held() == ()  # D99: ("x",)
    assert (done.state, done.disposal, done.claim) == (
        OwnerState.DISPOSED,
        Disposal.DISPOSED,
        ClaimStatus.RELEASED,
    )
    assert done.source_disposal is SourceDisposal.CONFIRMED
    assert not done.ownership_unresolved
    assert not done.operation_succeeded
    assert not done.eligible_for_success
    assert "the acquisition was interrupted: unacquired" in done.reasons
    assert w.source.reads == []
    assert w.assembler.calls == 0
    assert _bal(w.budget, R.SCANS) == (1, 0, 0)  # the cleanup scan only
    assert w.budget.outstanding() == 0


# (point, state after, claim after, retry acquire refused?, reads, assemblies,
#  final disposals, READ, WRITE after recovery)
ACQUISITION_BOUNDARIES = [
    pytest.param(
        Point(
            SyntheticOwner._commit, OWNER_COMMIT, KeyboardInterrupt(), when=_changes(attempted=True)
        ),
        OwnerState.UNACQUIRED,
        None,
        False,
        0,
        0,
        1,
        (30, 0, 0),
        (30, 0, 0),
        id="attempt-pre",
    ),
    pytest.param(
        Point(
            SyntheticOwner._commit, OWNER_AFTER, KeyboardInterrupt(), when=_changes(attempted=True)
        ),
        OwnerState.UNACQUIRED,
        None,
        True,
        0,
        0,
        0,
        (0, 0, 0),
        (0, 0, 0),
        id="attempt-post",
    ),
    pytest.param(
        Point(
            OwnershipRegistry._commit,
            COMMIT,
            KeyboardInterrupt(),
            when=_called_from(OwnershipRegistry.commit_claim),
        ),
        OwnerState.FAILED,
        ClaimStatus.UNCOMMITTED,
        True,
        0,
        0,
        0,
        (0, 0, 0),
        (0, 0, 0),
        id="claim-pre",
    ),
    pytest.param(
        Point(
            OwnershipRegistry._commit,
            AFTER,
            KeyboardInterrupt(),
            when=_called_from(OwnershipRegistry.commit_claim),
        ),
        OwnerState.FAILED,
        ClaimStatus.HELD,
        True,
        0,
        0,
        1,
        (0, 0, 0),
        (0, 0, 0),
        id="claim-post",
    ),
    pytest.param(
        Point(
            SyntheticOwner._commit,
            OWNER_AFTER,
            KeyboardInterrupt(),
            when=_changes(state=OwnerState.ACQUIRING),
        ),
        OwnerState.ACQUIRING,
        ClaimStatus.HELD,
        True,
        0,
        0,
        1,
        (0, 0, 0),
        (0, 0, 0),
        id="acquiring-post",
    ),
    pytest.param(
        Point(
            SyntheticOwner._acquire, "data = self._acquire_claimed(identity)", KeyboardInterrupt()
        ),
        OwnerState.FAILED,
        ClaimStatus.HELD,
        True,
        0,
        0,
        1,
        (0, 0, 0),
        (0, 0, 0),
        id="before-work",
    ),
    pytest.param(
        Point(SyntheticOwner._acquire_claimed, "if type(data) is not bytes", KeyboardInterrupt()),
        OwnerState.FAILED,
        ClaimStatus.HELD,
        True,
        READS,
        1,
        1,
        (30, 0, 0),
        (0, 0, 30),
        id="after-assembly",
    ),
    pytest.param(
        Point(
            SyntheticOwner._commit,
            OWNER_COMMIT,
            KeyboardInterrupt(),
            when=_changes(state=OwnerState.RETAINED),
        ),
        OwnerState.FAILED,
        ClaimStatus.HELD,
        True,
        READS,
        1,
        1,
        (30, 0, 0),
        (30, 0, 0),
        id="retained-pre",
    ),
    pytest.param(
        Point(
            SyntheticOwner._commit,
            OWNER_AFTER,
            KeyboardInterrupt(),
            when=_changes(state=OwnerState.RETAINED),
        ),
        OwnerState.RETAINED,
        ClaimStatus.HELD,
        True,
        READS,
        1,
        1,
        (30, 0, 0),
        (30, 0, 0),
        id="retained-post",
    ),
]


@pytest.mark.parametrize(
    ("point", "state", "claim", "refused", "reads", "assemblies", "disposals", "read", "write"),
    ACQUISITION_BOUNDARIES,
)
def test_every_acquisition_boundary_recovers_into_a_disposable_state(
    point: Point,
    state: OwnerState,
    claim: ClaimStatus | None,
    refused: bool,
    reads: int,
    assemblies: int,
    disposals: int,
    read: tuple[int, int, int],
    write: tuple[int, int, int],
) -> None:
    point.seen = point.fired = 0
    w = _world()
    with _inject(point), pytest.raises(KeyboardInterrupt):
        w.owner.acquire()
    done = w.owner.completion()
    assert (done.state, done.claim) == (state, claim)
    assert done.ownership_unresolved is (claim is ClaimStatus.HELD)
    assert not done.eligible_for_success
    assert (len(w.source.reads), w.assembler.calls) == (reads, assemblies)
    held_before, token = w.registry.held(), _token(w.owner)
    retry = _run(w.owner.acquire)
    if refused:
        assert isinstance(retry, InvalidTransition)
        assert (w.registry.held(), _token(w.owner)) == (held_before, token)
        assert _token(w.owner) is token
    else:  # nothing had been committed: the first acquisition simply runs
        assert retry is None
        assert w.owner.state is OwnerState.RETAINED
    w.owner.dispose()
    done = w.owner.completion()
    assert done.state is OwnerState.DISPOSED
    assert w.registry.held() == ()
    assert not done.ownership_unresolved
    assert w.source.disposals == disposals
    # completed side effects are never repeated by the recovery
    assert len(w.source.reads) == (READS if not refused else reads)
    assert w.assembler.calls == (1 if not refused else assemblies)
    assert (_bal(w.budget, R.READ_BYTES), _bal(w.budget, R.WRITE_COPY_BYTES)) == (read, write)
    assert done.deadline_expired is False
    assert done.verification is Verification.NOT_RUN
    assert not done.eligible_for_success  # verification never ran
    assert done.operation_succeeded is (not refused)  # only the clean retry succeeded


def test_a_retained_commit_followed_by_an_interruption_is_truthful() -> None:
    w = _world()
    point = Point(
        SyntheticOwner._commit,
        OWNER_AFTER,
        KeyboardInterrupt(),
        when=_changes(state=OwnerState.RETAINED),
    )
    with _inject(point), pytest.raises(KeyboardInterrupt):
        w.owner.acquire()
    assert w.owner.state is OwnerState.RETAINED  # the acquisition DID commit
    assert w.owner.retained == bytes(i % 251 for i in range(SIZE))
    assert w.owner.failures == ("during acquisition: KeyboardInterrupt()",)
    done = w.owner.completion()
    assert not done.operation_succeeded  # the interruption is recorded
    w.owner.submit_for_verification(1, 1)  # the retained copy stays usable
    w.owner.pass_verification()
    w.owner.dispose()
    done = w.owner.completion()
    assert (done.disposal, done.source_disposal) == (Disposal.DISPOSED, SourceDisposal.CONFIRMED)
    assert not done.eligible_for_success


def test_a_refused_claim_may_be_retried_and_owns_nothing() -> None:
    registry = OwnershipRegistry()
    first = _owner(Source("x"), registry=registry)
    first.acquire()
    late = _owner(Source("x"), registry=registry)
    assert isinstance(_run(late.acquire), FoundationError)
    assert late.state is OwnerState.UNACQUIRED
    assert late.completion().claim is None
    first.dispose()
    late.acquire()  # the refusal registered nothing, so a retry is safe
    assert _state(late) is OwnerState.RETAINED
    assert registry.held() == ("x",)


def test_a_secondary_failure_while_recording_an_acquisition_failure() -> None:
    # The work fails (wrong assembled size) and the handler is interrupted
    # before it commits FAILED: the owner is left ACQUIRING, the primary is
    # recorded, and dispose recovers it.
    registry, source = OwnershipRegistry(), Source("x")
    owner = _owner(source, registry=registry, assembler=lambda parts: b"short")
    secondary = KeyboardInterrupt()
    point = Point(
        SyntheticOwner._commit, OWNER_COMMIT, secondary, when=_changes(state=OwnerState.FAILED)
    )
    with _inject(point), pytest.raises(KeyboardInterrupt) as raised:
        owner.acquire()
    assert raised.value is secondary
    assert isinstance(raised.value.__context__, InvalidSource)
    assert owner.state is OwnerState.ACQUIRING
    assert owner.failures[0].startswith("during acquisition: InvalidSource(")
    owner.dispose()
    done = owner.completion()
    assert done.state is OwnerState.DISPOSED
    assert "the acquisition was interrupted: acquiring" in done.reasons
    assert source.disposals == 1
    assert registry.held() == ()
    assert _bal(owner.budget, R.WRITE_COPY_BYTES) == (0, 0, 30)  # uncertain: held


# =====================================================================
# D100-02: disposal
# =====================================================================


# (point, state after the first call, claim, source disposal, disposals,
#  retry outcome, final state, final disposals, eligible at the end)
DISPOSAL_BOUNDARIES = [
    pytest.param(
        Point(
            SyntheticOwner._exclusive,
            "cell.append(invocation)",  # D103: before the invocation starts
            KeyboardInterrupt(),
            when=_called_from(SyntheticOwner.dispose),
        ),
        OwnerState.VERIFICATION_PENDING,
        ClaimStatus.HELD,
        SourceDisposal.NOT_ATTEMPTED,
        0,
        None,
        OwnerState.DISPOSED,
        1,
        True,
        id="busy-pre",
    ),
    pytest.param(
        Point(
            _Gate.enter,
            "self._tip = epoch",  # D103: just after the gate claim
            KeyboardInterrupt(),
            when=_called_from(SyntheticOwner._invocation),
        ),
        OwnerState.VERIFICATION_PENDING,
        ClaimStatus.HELD,
        SourceDisposal.NOT_ATTEMPTED,
        0,
        None,
        OwnerState.DISPOSED,
        1,
        True,
        id="busy-post",
    ),
    pytest.param(
        Point(
            SyntheticOwner._commit,
            OWNER_COMMIT,
            KeyboardInterrupt(),
            when=_changes(state=OwnerState.DISPOSING),
        ),
        OwnerState.VERIFICATION_PENDING,
        ClaimStatus.HELD,
        SourceDisposal.NOT_ATTEMPTED,
        0,
        None,
        OwnerState.DISPOSED,
        1,
        False,
        id="disposing-pre",
    ),
    pytest.param(
        Point(
            SyntheticOwner._commit,
            OWNER_AFTER,
            KeyboardInterrupt(),
            when=_changes(state=OwnerState.DISPOSING),
        ),
        OwnerState.CLEANUP_INCOMPLETE,
        ClaimStatus.HELD,
        SourceDisposal.NOT_ATTEMPTED,
        0,
        None,
        OwnerState.DISPOSED,
        1,
        False,
        id="disposing-post",
    ),
    pytest.param(
        Point(
            OwnershipRegistry._commit,
            COMMIT,
            KeyboardInterrupt(),
            when=_called_from(OwnershipRegistry.begin_disposal),
        ),
        OwnerState.CLEANUP_INCOMPLETE,
        ClaimStatus.HELD,
        SourceDisposal.NOT_ATTEMPTED,
        0,
        None,
        OwnerState.DISPOSED,
        1,
        False,
        id="authority-pre",
    ),
    pytest.param(
        Point(
            OwnershipRegistry._commit,
            AFTER,
            KeyboardInterrupt(),
            when=_called_from(OwnershipRegistry.begin_disposal),
        ),
        OwnerState.CLEANUP_INCOMPLETE,
        ClaimStatus.DISPOSING,
        SourceDisposal.NOT_ATTEMPTED,
        0,
        None,
        OwnerState.DISPOSED,
        1,
        False,
        id="authority-post",
    ),
    pytest.param(
        Point(
            SyntheticOwner._commit,
            OWNER_COMMIT,
            KeyboardInterrupt(),
            when=_changes(source_disposal=SourceDisposal.UNCONFIRMED),
        ),
        OwnerState.CLEANUP_INCOMPLETE,
        ClaimStatus.DISPOSING,
        SourceDisposal.NOT_ATTEMPTED,
        0,
        None,
        OwnerState.DISPOSED,
        1,
        False,
        id="attempt-pre",
    ),
    pytest.param(
        Point(
            SyntheticOwner._commit,
            OWNER_AFTER,
            KeyboardInterrupt(),
            when=_changes(source_disposal=SourceDisposal.UNCONFIRMED),
        ),
        OwnerState.CLEANUP_INCOMPLETE,
        ClaimStatus.DISPOSING,
        SourceDisposal.UNCONFIRMED,
        0,
        InvalidTransition,
        OwnerState.CLEANUP_INCOMPLETE,
        0,
        False,
        id="attempt-post",
    ),
    pytest.param(
        Point(Source.dispose, "self.disposals += 1", KeyboardInterrupt()),
        OwnerState.CLEANUP_INCOMPLETE,
        ClaimStatus.DISPOSING,
        SourceDisposal.UNCONFIRMED,
        0,
        InvalidTransition,
        OwnerState.CLEANUP_INCOMPLETE,
        0,
        False,
        id="side-effect",
    ),
    pytest.param(
        Point(
            SyntheticOwner._commit,
            OWNER_COMMIT,
            KeyboardInterrupt(),
            when=_changes(source_disposal=SourceDisposal.CONFIRMED),
        ),
        OwnerState.CLEANUP_INCOMPLETE,
        ClaimStatus.DISPOSING,
        SourceDisposal.UNCONFIRMED,
        1,
        InvalidTransition,
        OwnerState.CLEANUP_INCOMPLETE,
        1,
        False,
        id="confirmed-pre",
    ),
    pytest.param(
        Point(
            SyntheticOwner._commit,
            OWNER_AFTER,
            KeyboardInterrupt(),
            when=_changes(source_disposal=SourceDisposal.CONFIRMED),
        ),
        OwnerState.CLEANUP_INCOMPLETE,
        ClaimStatus.DISPOSING,
        SourceDisposal.CONFIRMED,
        1,
        None,
        OwnerState.DISPOSED,
        1,
        False,
        id="confirmed-post",
    ),
    pytest.param(
        Point(
            OwnershipRegistry._commit,
            COMMIT,
            KeyboardInterrupt(),
            when=_called_from(OwnershipRegistry.release),
        ),
        OwnerState.CLEANUP_INCOMPLETE,
        ClaimStatus.DISPOSING,
        SourceDisposal.CONFIRMED,
        1,
        None,
        OwnerState.DISPOSED,
        1,
        False,
        id="release-pre",
    ),
    pytest.param(
        Point(
            OwnershipRegistry._commit,
            AFTER,
            KeyboardInterrupt(),
            when=_called_from(OwnershipRegistry.release),
        ),
        OwnerState.DISPOSED,
        ClaimStatus.RELEASED,
        SourceDisposal.CONFIRMED,
        1,
        InvalidTransition,
        OwnerState.DISPOSED,
        1,
        False,
        id="release-post",
    ),
    pytest.param(
        Point(
            SyntheticOwner._commit,
            OWNER_COMMIT,
            KeyboardInterrupt(),
            when=_changes(state=OwnerState.DISPOSED),
        ),
        OwnerState.DISPOSED,
        ClaimStatus.RELEASED,
        SourceDisposal.CONFIRMED,
        1,
        InvalidTransition,
        OwnerState.DISPOSED,
        1,
        False,
        id="disposed-pre",
    ),
    pytest.param(
        Point(
            SyntheticOwner._commit,
            OWNER_AFTER,
            KeyboardInterrupt(),
            when=_changes(state=OwnerState.DISPOSED),
        ),
        OwnerState.DISPOSED,
        ClaimStatus.RELEASED,
        SourceDisposal.CONFIRMED,
        1,
        InvalidTransition,
        OwnerState.DISPOSED,
        1,
        False,
        id="disposed-post",
    ),
]


@pytest.mark.parametrize(
    (
        "point",
        "state",
        "claim",
        "source_state",
        "disposals",
        "retry",
        "final",
        "final_disposals",
        "eligible",
    ),
    DISPOSAL_BOUNDARIES,
)
def test_every_disposal_boundary_is_recoverable_without_a_blind_repeat(
    point: Point,
    state: OwnerState,
    claim: ClaimStatus,
    source_state: SourceDisposal,
    disposals: int,
    retry: type[BaseException] | None,
    final: OwnerState,
    final_disposals: int,
    eligible: bool,
) -> None:
    point.seen = point.fired = 0
    w = _world()
    _verified(w)
    with _inject(point), pytest.raises(KeyboardInterrupt):
        w.owner.dispose()
    done = w.owner.completion()
    assert (done.state, done.claim, done.source_disposal) == (state, claim, source_state)
    assert w.source.disposals == disposals
    assert done.ownership_unresolved is (claim is not ClaimStatus.RELEASED)
    assert not done.eligible_for_success
    if claim is not ClaimStatus.RELEASED:
        assert w.registry.held() == ("x",)  # exclusive while unresolved
        assert isinstance(_run(_owner(Source("x"), registry=w.registry).acquire), FoundationError)
    outcome = _run(w.owner.dispose)
    if retry is None:
        assert outcome is None
    else:
        assert isinstance(outcome, retry)
    done = w.owner.completion()
    assert done.state is final
    assert w.source.disposals == final_disposals  # never a blind repeat
    assert (done.disposal is Disposal.DISPOSED) is (final is OwnerState.DISPOSED)
    if final is OwnerState.DISPOSED:
        assert w.registry.held() == ()
        assert (done.claim, done.source_disposal) == (
            ClaimStatus.RELEASED,
            SourceDisposal.CONFIRMED,
        )
        assert not done.ownership_unresolved
    else:
        assert done.disposal is Disposal.CLEANUP_INCOMPLETE
        assert done.ownership_unresolved
        assert w.registry.held() == ("x",)
    assert done.eligible_for_success is eligible
    assert done.deadline_expired is False
    assert done.verification is Verification.PASSED
    assert done.operation_succeeded
    assert _cleanup_scans(w.budget) >= w.source.disposals
    assert min(min(_bal(w.budget, r)) for r in R) >= 0
    # a later call never changes a settled outcome
    assert isinstance(_run(w.owner.dispose), InvalidTransition)
    assert w.source.disposals == final_disposals


def test_d100_02_b_a_lost_final_transition_and_a_lost_response_are_distinct() -> None:
    # D100-02 B: the source was confirmed and the claim released; only the
    # final transition was interrupted. D99 left DISPOSING / NOT_DISPOSED
    # and refused every later call. Now the failure handler derives
    # DISPOSED from the confirmed disposal and the committed release, and
    # the interruption stays recorded.
    lost_transition = _world()
    _verified(lost_transition)
    point = Point(
        SyntheticOwner._commit,
        OWNER_COMMIT,
        KeyboardInterrupt(),
        when=_changes(state=OwnerState.DISPOSED),
    )
    with _inject(point), pytest.raises(KeyboardInterrupt):
        lost_transition.owner.dispose()
    one = lost_transition.owner.completion()
    assert (one.state, one.disposal) == (OwnerState.DISPOSED, Disposal.DISPOSED)
    assert "cleanup: KeyboardInterrupt()" in one.reasons
    assert not one.eligible_for_success
    # A response lost AFTER the call returned: nothing was interrupted.
    lost_response = _world()
    _verified(lost_response)
    lost_response.owner.dispose()
    two = lost_response.owner.completion()
    assert (two.state, two.disposal) == (OwnerState.DISPOSED, Disposal.DISPOSED)
    assert two.eligible_for_success
    with pytest.raises(InvalidTransition, match="already completed"):
        lost_response.owner.dispose()
    assert lost_response.owner.completion() == two
    assert (lost_transition.source.disposals, lost_response.source.disposals) == (1, 1)


def test_a_secondary_failure_during_disposal_recovery_keeps_the_primary() -> None:
    w = _world()
    _verified(w)
    primary, secondary = KeyboardInterrupt(), RuntimeError("status unavailable")
    points = (
        Point(
            OwnershipRegistry._commit, COMMIT, primary, when=_called_from(OwnershipRegistry.release)
        ),
        # the recovery query only (a `with` line also has an exit event)
        Point(
            OwnershipRegistry.status,
            "with self._lock",
            secondary,
            when=_called_from(SyntheticOwner._claim_status),
        ),
    )
    with _inject(*points), pytest.raises(KeyboardInterrupt) as raised:
        w.owner.dispose()
    assert raised.value is primary
    assert w.owner.failures == (
        "cleanup: KeyboardInterrupt()",
        "cleanup recovery: RuntimeError('status unavailable')",
    )
    assert w.owner.state is OwnerState.CLEANUP_INCOMPLETE
    assert w.source.disposals == 1
    w.owner.dispose()  # release only: the confirmed side effect is not repeated
    assert w.source.disposals == 1
    assert w.owner.completion().disposal is Disposal.DISPOSED
    assert w.registry.held() == ()


# =====================================================================
# Exclusivity between owner operations
# =====================================================================


class SlowRead(Source):
    def __init__(self) -> None:
        super().__init__("x")
        self.entered = threading.Event()
        self.proceed = threading.Event()

    def read_chunk(self, offset: int, length: int) -> bytes:
        if not self.entered.is_set():
            self.entered.set()
            assert self.proceed.wait(timeout=10)
        return super().read_chunk(offset, length)


def test_disposal_is_refused_while_an_acquisition_is_in_progress() -> None:
    registry, source = OwnershipRegistry(), SlowRead()
    owner = _owner(source, registry=registry)
    errors: list[BaseException] = []

    def acquire() -> None:
        try:
            owner.acquire()
        except BaseException as exc:  # noqa: BLE001 -- asserted below
            errors.append(exc)

    worker = threading.Thread(target=acquire)
    worker.start()
    assert source.entered.wait(timeout=10)
    assert owner.state is OwnerState.ACQUIRING
    with pytest.raises(InvalidTransition, match="busy"):
        owner.dispose()  # not mistaken for an interrupted acquisition
    with pytest.raises(InvalidTransition, match="busy"):
        owner.acquire()
    assert source.disposals == 0
    source.proceed.set()
    worker.join(timeout=10)
    assert not worker.is_alive()
    assert errors == []
    assert _state(owner) is OwnerState.RETAINED
    owner.dispose()
    assert source.disposals == 1
    assert registry.held() == ()


def test_an_interruption_while_releasing_the_call_lock_fails_closed() -> None:
    # D101 documented this as a limit: an interruption delivered exactly as
    # the call released its lock left the owner busy for ever (D102-01).
    # D103: the gate is held by the running invocation itself, so the same
    # interruption (the last line of the call, after its work) ends the
    # invocation and frees the gate; recovery is no longer refused.
    w = _world()
    point = Point(
        SyntheticOwner._invocation,
        "yield from ()",
        KeyboardInterrupt(),
        when=lambda frame: frame.f_locals.get("operation") == w.owner._acquire,
    )
    with _inject(point), pytest.raises(KeyboardInterrupt):
        w.owner.acquire()
    assert w.owner.state is OwnerState.RETAINED
    assert not w.owner._gate_active()
    token = _token(w.owner)
    w.owner.dispose()
    assert _token(w.owner) is token
    done = w.owner.completion()
    assert done.state is OwnerState.DISPOSED
    assert not done.ownership_unresolved
    assert not done.eligible_for_success  # verification never passed
    assert w.source.disposals == 1
    assert w.registry.held() == ()


def test_a_clean_lifecycle_makes_exactly_ten_owner_commits() -> None:
    # attempted, claim, ACQUIRING, RETAINED, VERIFICATION_PENDING, PASSED,
    # DISPOSING, UNCONFIRMED, CONFIRMED, DISPOSED: one commit each.
    commits: list[dict[str, object]] = []
    w = _world()
    line = _line(SyntheticOwner._commit, OWNER_COMMIT)

    def on_line(code: object, at: int) -> None:
        if at == line:
            commits.append(dict(sys._getframe(1).f_locals["changes"]))

    with _monitor([SyntheticOwner._commit.__code__], on_line):
        _verified(w)
        w.owner.dispose()
    assert [sorted(c) for c in commits] == [
        ["attempted"],
        ["claim"],
        ["identity", "state"],
        ["acquired", "retained", "state"],
        ["state"],
        ["verification"],
        ["state"],
        ["source_disposal"],
        ["source_disposal"],
        ["retained", "state"],
    ]
    assert w.owner.completion().eligible_for_success


# =====================================================================
# The sweep: every line of the lifecycle
# =====================================================================


def _codes(cls: type) -> list[types.CodeType]:
    found: list[types.CodeType] = []

    def walk(code: types.CodeType) -> None:
        found.append(code)
        for const in code.co_consts:
            if isinstance(const, types.CodeType):
                walk(const)

    for value in vars(cls).values():
        if isinstance(value, types.FunctionType):
            walk(value.__code__)
    return found


SWEPT = [
    *_codes(SyntheticOwner),
    Budget._commit.__code__,
    OwnershipRegistry._commit.__code__,
    Source.read_chunk.__code__,
    Source.dispose.__code__,
    Counting.__call__.__code__,
]
STEPS: tuple[Callable[[SyntheticOwner], object], ...] = (
    lambda o: o.acquire(),
    lambda o: o.submit_for_verification(1, 1),
    lambda o: o.pass_verification(),
    lambda o: o.dispose(),
)


def _events() -> list[tuple[str, int]]:
    seen: list[tuple[str, int]] = []
    w = _world()

    def on_line(code: Any, line: int) -> None:
        seen.append((code.co_qualname, line))

    with _monitor(SWEPT, on_line):
        for step in STEPS:
            step(w.owner)
    assert w.owner.completion().eligible_for_success
    return seen


EVENTS = _events()


def test_the_sweep_reaches_every_reported_boundary() -> None:
    names = {name for name, _ in EVENTS}
    for needed in (
        "SyntheticOwner._acquire",
        "SyntheticOwner._acquire_claimed",
        "SyntheticOwner._dispose",
        "SyntheticOwner._exclusive",
        "SyntheticOwner._commit",
        "Budget._commit",
        "OwnershipRegistry._commit",
        "Source.read_chunk",
        "Source.dispose",
        "Counting.__call__",
    ):
        assert needed in names, needed
    acquire_lines = {line for name, line in EVENTS if name == "SyntheticOwner._acquire"}
    for marker in (
        "self._commit(attempted=True)",
        "self._registry.commit_claim(claim, self)",
        "self._transition(OwnerState.ACQUIRING, identity=identity)",
        "self._transition(OwnerState.RETAINED, acquired=True, retained=data)",
    ):
        assert _line(SyntheticOwner._acquire, marker) in acquire_lines, marker
    dispose_lines = {line for name, line in EVENTS if name == "SyntheticOwner._dispose"}
    for marker in (
        "self._enter_disposal()",
        "self._registry.begin_disposal(claim, self)",
        "confirmed = self._source.dispose()",
        "self._registry.release(claim, self)\n",  # the first release (the second resumes)
        "self._transition(OwnerState.DISPOSED, retained=None)",
    ):
        assert _line(SyntheticOwner._dispose, marker) in dispose_lines, marker


def _check(w: World, label: str) -> list[str]:
    """The invariants after an interruption and the supported recovery."""
    bad: list[str] = []
    done = w.owner.completion()
    budget = w.budget
    for resource in R:
        consumed, held, unresolved = _bal(budget, resource)
        if min(consumed, held, unresolved) < 0:
            bad.append(f"{label}: negative balance {resource}")
        if consumed + held + unresolved > LIMITS[resource]:
            bad.append(f"{label}: over the limit {resource}")
    read = sum(length for _, length in w.source.reads)
    c, h, u = _bal(budget, R.READ_BYTES)
    if not c <= read <= c + h + u:
        bad.append(f"{label}: READ {read} outside {(c, h, u)}")
    c, h, u = _bal(budget, R.WRITE_COPY_BYTES)
    if w.assembler.calls * SIZE > c + h + u:
        bad.append(f"{label}: assembly not accounted {(c, h, u)}")
    if len(w.source.reads) > READS or w.assembler.calls > 1:
        bad.append(f"{label}: acquisition side effects repeated")
    if w.source.disposals > 1:
        bad.append(f"{label}: disposal repeated")
    if _cleanup_scans(budget) < w.source.disposals:
        bad.append(f"{label}: disposal not accounted")
    if done.deadline_expired is not False:
        bad.append(f"{label}: deadline {done.deadline_expired}")
    if done.state is OwnerState.DISPOSED:
        if w.registry.held() != () or done.ownership_unresolved:
            bad.append(f"{label}: DISPOSED while ownership is held")
        if done.claim is ClaimStatus.RELEASED and not (
            w.source.disposals == 1 and done.source_disposal is SourceDisposal.CONFIRMED
        ):
            bad.append(f"{label}: released without a confirmed disposal")
        if done.claim in (None, ClaimStatus.UNCOMMITTED) and w.source.disposals != 0:
            bad.append(f"{label}: disposed a source it never owned")
    elif done.state is OwnerState.CLEANUP_INCOMPLETE:
        if done.source_disposal is not SourceDisposal.UNCONFIRMED:
            bad.append(f"{label}: recoverable owner left CLEANUP_INCOMPLETE")
        if not done.ownership_unresolved or w.registry.held() != ("x",):
            bad.append(f"{label}: unresolved disposal without visible ownership")
    else:  # D103: no busy exemption remains (D102-01)
        bad.append(f"{label}: stranded in {done.state.value}")
    if done.eligible_for_success and not (
        done.state is OwnerState.DISPOSED
        and done.source_disposal is SourceDisposal.CONFIRMED
        and done.verification is Verification.PASSED
        and w.source.disposals == 1
        and budget.outstanding() == 0
        and budget.unresolved_total() == 0
        and not w.owner.failures
    ):
        bad.append(f"{label}: eligible without a clean outcome")
    if done.operation_succeeded and not (len(w.source.reads) == READS and w.assembler.calls == 1):
        bad.append(f"{label}: success without the completed acquisition")
    return bad


def _interrupt_lifecycle(
    index: int, error: BaseException
) -> tuple[World, bool, BaseException | None]:
    """Run the clean lifecycle and raise ``error`` at the ``index``-th line
    event. Returns the world, whether the point executed, and any exception
    other than the injected one that a step raised."""
    w = _world()
    count = 0
    fired = False

    def on_line(code: Any, at: int) -> None:
        nonlocal count, fired
        count += 1
        if count == index and not fired:
            fired = True
            raise error

    unexpected: BaseException | None = None
    with _monitor(SWEPT, on_line):
        for step in STEPS:
            outcome = _run(functools.partial(step, w.owner))
            if outcome is not None:
                if outcome is not error:
                    unexpected = outcome
                break
    return w, fired, unexpected


@ERRORS
def test_an_interruption_at_any_lifecycle_line_is_recoverable(error: BaseException) -> None:
    assert len(EVENTS) > 150  # the whole lifecycle, not a sample
    violations: list[str] = []
    for index in range(1, len(EVENTS) + 1):
        name, line = EVENTS[index - 1]
        label = f"{index}:{name}:{line}"
        w, fired, unexpected = _interrupt_lifecycle(index, error)
        if unexpected is not None:
            violations.append(f"{label}: unexpected {unexpected!r}")
        if not fired:
            violations.append(f"{label}: the injection point was not executed")
            continue
        # supported recovery: a repeated acquisition, then disposal (twice)
        if w.owner.state is OwnerState.UNACQUIRED:
            held, token = w.registry.held(), _token(w.owner)
            again = _run(w.owner.acquire)
            if again is not None and (w.registry.held(), _token(w.owner)) != (held, token):
                violations.append(f"{label}: a refused acquisition changed ownership")
        for _ in range(2):
            outcome = _run(w.owner.dispose)
            if outcome is not None and not isinstance(outcome, FoundationError):
                violations.append(f"{label}: recovery raised {outcome!r}")
        violations.extend(_check(w, label))
    assert violations == []
