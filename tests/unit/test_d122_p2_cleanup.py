"""D122 (D122-1 decisions 8, 9, 10): P2's clean-up around a START.

- Decision 8: the supervisor's ``release`` (after a REAP, or a recovery's
  reap) is done like the discard of D121: within what is left of the
  request (or tick); when the supervisor cannot answer there, it is recorded
  and left to the watchdog, whose every tick tries it again. Before D122 it
  was bounded by nothing but the supervisor client's own bound (5 s), so a
  REAP could take 5 s. A refused release stays enforced (as before).
- Decision 9: while any discard is left, every new START is refused (any
  receipt; D121 refused only that receipt's).
- Decision 10: a discard left when P2 stops is in memory only; after the
  restart, ``recover_backend`` (which ``python -m agent_core_broker`` runs
  before it serves) removes the never-started container the record does not
  know. If that removal fails, the container is left to discard: no START is
  taken until the tick has removed it.
- P122 #1: the tick's end enforces what fell due before it tries the left
  clean-ups (a hanging one no longer spends the tick before a deadline).
- P122 #2: a left discard that fails again never sets ``backend_unhealthy``
  (D121 8.9); it refuses STARTs only by being left (decision 9).

In-process broker and supervisor, virtual clock, the SlowSandbox.
"""

from __future__ import annotations

import ast
import contextlib
import inspect
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import ReceiptId, RequestId
from agent_core.types.sandbox import ReapRequest
from agent_core.types.supervisor import DsRefusal
from agent_core_broker import __main__ as broker_main
from agent_core_broker import server as broker_server
from agent_core_broker.server import Broker
from agent_core_broker.staging import StagingCleanupError
from agent_core_supervisor.client import DsUnavailableError
from agent_core_supervisor.supervisor import DsRefusedError
from support import broker_world as bw
from support import builders as b
from support.slow_docker import SlowSandbox

REQ = broker_server.REQUEST_BUDGET_MS
TICK = broker_server.TICK_BUDGET_MS
HANG_MS = 10_000
m21 = __import__("importlib").import_module("test_d121_start_cleanup")


class _ReleaseDs:
    """The broker's supervisor whose ``release`` cannot answer (it takes
    ``hang_ms``, cut short by an active ``time_limit``, as the real client
    is since D121) or is refused. Everything else is the real one's."""

    def __init__(self, inner: Any, clock: Any) -> None:
        self._inner, self._clock = inner, clock
        self.mode: str | None = "hang"
        self.end: float | None = None
        self.limits: list[float | None] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    @contextlib.contextmanager
    def time_limit(self, seconds: float) -> Iterator[None]:
        outer = self.end
        end = self._clock.now + max(0.0, seconds) * 1000
        self.end = end if outer is None else min(outer, end)
        try:
            yield
        finally:
            self.end = outer

    def release(self, receipt: ReceiptId) -> Any:
        left = None if self.end is None else self.end - self._clock.now
        self.limits.append(left)
        if self.mode == "hang":
            self._clock.now += round(HANG_MS if left is None else min(HANG_MS, max(left, 0)))
            raise DsUnavailableError("synthetic: the supervisor does not answer")
        if self.mode == "refuse":
            raise DsRefusedError(DsRefusal.UNAVAILABLE, "synthetic: refused")
        return self._inner.release(receipt)


def _finished(tmp_path: Path) -> tuple[Broker, Any, _ReleaseDs, Any]:
    clock = bw.ManualMonotonic()
    broker = bw.make_broker(tmp_path / "p2", clock=clock)
    ds = _ReleaseDs(broker._supervisor, clock)
    broker._supervisor = ds
    start = bw.start_request()  # exit0: finishes at once
    bw.make_client(broker).start(start)
    return broker, start, ds, clock


def _reap(broker: Broker, start: Any) -> None:
    bw.make_client(broker).reap(
        ReapRequest(
            request_id=b.new_id(RequestId), attempt_id=start.attempt_id, receipt_id=start.receipt_id
        )
    )


# ------------------------------------------------------------------ decision 8


def test_d122_8_a_release_that_cannot_answer_is_cut_to_the_request_and_left(
    tmp_path: Path,
) -> None:
    broker, start, ds, clock = _finished(tmp_path)
    began = clock.now
    _reap(broker, start)  # answered: the container is reaped
    assert clock.now - began <= REQ
    assert ds.limits
    assert all(x is not None and 0 < x <= REQ for x in ds.limits)
    assert broker.releases_left == frozenset({start.receipt_id})
    assert any(e.startswith(f"release {start.receipt_id}: ") for e in broker.backend_errors)
    ds.mode = None
    broker.tick()
    assert broker.releases_left == frozenset()
    broker.close()


def test_d122_8_a_release_left_stays_within_the_tick_and_is_kept(tmp_path: Path) -> None:
    broker, start, ds, clock = _finished(tmp_path)
    _reap(broker, start)
    ds.limits.clear()
    began = clock.now
    broker.tick()
    assert clock.now - began <= TICK
    assert ds.limits
    assert all(x is not None and 0 < x <= TICK for x in ds.limits)
    assert broker.releases_left == frozenset({start.receipt_id})  # for the next tick
    broker.close()


def test_d122_8_no_release_starts_once_the_tick_is_spent(tmp_path: Path) -> None:
    broker, start, ds, clock = _finished(tmp_path)
    _reap(broker, start)
    ds.limits.clear()
    broker._tick_end = clock.now  # nothing left of this tick
    broker._release_left()
    broker._tick_end = None
    assert ds.limits == []
    assert f"release {start.receipt_id}: the time of the request or tick is spent" in (
        broker.backend_errors
    )
    assert broker.releases_left == frozenset({start.receipt_id})
    broker.close()


def test_d122_8_a_refused_release_is_not_left(tmp_path: Path) -> None:
    broker, start, ds, _clock = _finished(tmp_path)
    ds.mode = "refuse"
    _reap(broker, start)
    assert broker.releases_left == frozenset()  # refused: it stays enforced (as before)
    broker.close()


def test_d122_8_a_release_left_refuses_no_start(tmp_path: Path) -> None:
    """The supervisor keeps enforcing that receipt meanwhile: nothing waits."""
    broker, start, ds, _clock = _finished(tmp_path)
    _reap(broker, start)
    assert broker.releases_left == frozenset({start.receipt_id})
    ds.mode = None
    other = bw.start_request()
    assert bw.make_client(broker).start(other).receipt_id == other.receipt_id
    broker.close()


# ------------------------------------------------------------------ decision 9


def test_d122_9_a_left_discard_refuses_a_start_of_any_receipt(tmp_path: Path) -> None:
    broker, sandbox, ds, _clock = m21._world(tmp_path)
    sandbox.costs[("discard", None)] = HANG_MS
    assert m21._start(broker) == m21.DEADLINE_UNAVAILABLE
    (left,) = sandbox.created
    assert broker.discards_left == frozenset({left})
    ds._method = "none"  # the supervisor would take it
    ds.calls.clear()
    creates = len(sandbox.calls("create"))
    assert m21._start(broker) == m21.DEADLINE_UNAVAILABLE  # another receipt
    assert ds.calls == []
    assert len(sandbox.calls("create")) == creates
    del sandbox.costs[("discard", None)]
    broker.tick()
    assert broker.discards_left == frozenset()
    assert m21._start(broker) == "answered"
    broker.close()


def test_p122_2_a_left_discard_that_keeps_failing_never_marks_the_backend(
    tmp_path: Path,
) -> None:
    """P122 #2 (D121 8.9, kept by D122-1 decision 9): a left discard that
    fails again in a tick is recorded and kept; it refuses new STARTs only
    because it is left (``_left_to_discard``), never through
    ``backend_unhealthy``. P2 serves a START and a tick one at a time (its
    lock) and a complete tick sets ``backend_unhealthy`` afresh at its end,
    so the flag is also read at the next call of the same tick (the release
    left by a REAP, decision 8): it is None there as well."""
    clock = bw.ManualMonotonic()
    sandbox = SlowSandbox(clock=clock)
    broker = bw.make_broker(tmp_path / "p2", clock=clock, sandbox=sandbox)
    rel = _ReleaseDs(broker._supervisor, clock)
    method, fail = m21.FAILS["register refused"]
    ds = m21._Ds(rel, clock, "none", fail(), 0)
    broker._supervisor = ds
    done = bw.start_request()  # exit0: finishes at once
    bw.make_client(broker).start(done)
    _reap(broker, done)
    assert broker.releases_left == frozenset({done.receipt_id})
    ds._method = method  # the next START is refused after its create ...
    sandbox.costs[("discard", None)] = 50  # ... and its discard fails, each try
    assert m21._start(broker) == m21.DEADLINE_UNAVAILABLE
    (left,) = sandbox.created
    assert broker.discards_left == frozenset({left})
    seen: list[str | None] = []

    def release(receipt: ReceiptId) -> Any:
        seen.append(broker.backend_unhealthy)
        return rel._inner.release(receipt)

    rel.release = release  # type: ignore[method-assign]
    errors = len(broker.backend_errors)
    broker.tick()
    assert seen == [None]  # the left discard had just failed again
    assert broker.releases_left == frozenset()
    assert broker.discards_left == frozenset({left})
    assert any(e.startswith(f"discard {left}:") for e in broker.backend_errors[errors:])
    assert broker.backend_unhealthy is None
    ds._method = "none"  # the supervisor would take it
    assert m21._start(broker) == m21.DEADLINE_UNAVAILABLE  # refused: one is left
    assert broker.backend_unhealthy is None
    del sandbox.costs[("discard", None)]
    broker.tick()
    assert broker.discards_left == frozenset()
    assert broker.backend_unhealthy is None
    assert m21._start(broker) == "answered"
    broker.close()


def test_p122_1_a_deadline_due_during_the_tick_is_enforced_before_a_stuck_left_discard(
    tmp_path: Path,
) -> None:
    """P122 #1: a running container's deadline falls due during a watchdog
    tick (its observe takes 200 ms) while a left discard keeps hanging. The
    tick's end enforces the deadlines before it tries the left discards, so
    the container is stopped in this tick (before D122 it waited for the
    next one: the hanging discard spent what was left of the tick)."""
    broker, sandbox, ds, clock = m21._world(tmp_path)
    ds._method = "none"
    assert m21._start(broker, deadline_ms=10_000) == "answered"
    [running] = list(sandbox.containers)
    started_at = clock.now
    ds._method = "register"  # the next START is refused after its create
    sandbox.costs[("discard", None)] = HANG_MS
    assert m21._start(broker) == m21.DEADLINE_UNAVAILABLE
    (left,) = sandbox.created
    assert broker.discards_left == frozenset({left})
    assert clock.now < started_at + 9_900
    clock.now = started_at + 9_900  # not due when the tick starts
    sandbox.script[("observe", running)] = [(True, 200)]  # due during the tick
    before = len(sandbox.log)
    broker.tick()
    log = [(m, r) for m, r, *_ in sandbox.log[before:]]
    assert ("stop", running) in log, log
    assert ("discard", left) in log, log
    assert log.index(("stop", running)) < log.index(("discard", left))
    assert broker.discards_left == frozenset({left})
    broker.close()


# ------------------------------------------------------------------ decision 10


@dataclass
class _Docker(SlowSandbox):
    """A sandbox that outlives P2 (as Docker does): ``adopt`` lists the
    created (never started) and the started containers; ``reap`` removes
    either; ``reap_fails`` makes a reap fail (a staging clean-up error)."""

    reap_fails: set[ReceiptId] = field(default_factory=set)

    def adopt(self) -> list[tuple[ReceiptId, str, bool, int]]:
        found = [(r, cid, False, 0) for r, (cid, _ref) in self.created.items()]
        found += [(r, str(r), False, 0) for r in self.containers]
        return found

    def never_started(self, receipt_id: ReceiptId) -> bool:
        return receipt_id in self.created

    def reap(self, receipt_id: ReceiptId) -> None:
        self._call("reap", receipt_id)
        if receipt_id in self.reap_fails:
            raise StagingCleanupError("synthetic: the staging area cannot be removed")
        self.created.pop(receipt_id, None)
        super().reap(receipt_id)


def _left_then_restart(tmp_path: Path, *, reap_fails: bool) -> tuple[Broker, _Docker, ReceiptId]:
    clock = bw.ManualMonotonic()
    sandbox = _Docker(clock=clock)
    first = bw.make_broker(tmp_path / "p2", clock=clock, sandbox=sandbox)
    first._supervisor = m21._Ds(
        first._supervisor, clock, "register", DsRefusedError(DsRefusal.UNAVAILABLE, "x"), 0
    )
    sandbox.costs[("discard", None)] = HANG_MS
    assert m21._start(first) == m21.DEADLINE_UNAVAILABLE
    (left,) = sandbox.created
    assert first.discards_left == frozenset({left})
    first.close()  # P2 stops: its list of discards (memory) is gone
    del sandbox.costs[("discard", None)]
    if reap_fails:
        sandbox.reap_fails.add(left)
    again = bw.make_broker(tmp_path / "p2", clock=clock, sandbox=sandbox)
    assert again.discards_left == frozenset()
    return again, sandbox, left


def test_d122_10_after_a_restart_the_recovery_removes_the_left_container(
    tmp_path: Path,
) -> None:
    broker, sandbox, left = _left_then_restart(tmp_path, reap_fails=False)
    done = broker.recover_backend()
    assert f"reaped {left} (NOT_SEEN)" in done
    assert sandbox.created == {}
    assert m21._start(broker) == "answered"  # served after the recovery
    broker.close()


def test_d122_10_a_failed_removal_is_left_to_discard_and_refuses_starts(
    tmp_path: Path,
) -> None:
    broker, sandbox, left = _left_then_restart(tmp_path, reap_fails=True)
    done = broker.recover_backend()
    assert any(line.startswith(f"clean-up failed {left}") for line in done)
    assert broker.discards_left == frozenset({left})
    sandbox.costs[("discard", left)] = HANG_MS  # the request's own tick cannot remove it
    assert m21._start(broker) == m21.DEADLINE_UNAVAILABLE  # not until it is gone
    assert list(sandbox.created) == [left]  # the refused START created nothing
    del sandbox.costs[("discard", left)]
    broker.tick()  # the watchdog discards it
    assert broker.discards_left == frozenset()
    assert sandbox.created == {}
    assert m21._start(broker) == "answered"
    broker.close()


def test_d122_10_an_accepted_never_started_container_whose_removal_fails_is_left(
    tmp_path: Path,
) -> None:
    """The other leftover of a restart (D22): accepted and created, never
    started (P2 died between the acceptance and the start). If its removal
    fails at the recovery it is left to discard as well: no START until it
    is gone (the D122 mutant S07 survived without this)."""
    clock = bw.ManualMonotonic()
    sandbox = _Docker(clock=clock)
    first = bw.make_broker(tmp_path / "p2", clock=clock, sandbox=sandbox)
    start = bw.start_request(program="hang")

    def crash(receipt_id: ReceiptId) -> Any:  # P2 dies between the acceptance and the start
        raise RuntimeError("P2 crashed before the start request")

    sandbox.start_created = crash  # type: ignore[method-assign]
    with pytest.raises(SandboxUnavailableError):
        bw.make_client(first).start(start)
    left = start.receipt_id
    assert left in sandbox.created  # created, accepted, never started
    first.close()
    del sandbox.start_created
    sandbox.reap_fails.add(left)
    again = bw.make_broker(tmp_path / "p2", clock=clock, sandbox=sandbox)
    done = again.recover_backend()
    assert any(line.startswith(f"clean-up failed {left} (never started)") for line in done), done
    assert again.discards_left == frozenset({left})
    sandbox.costs[("discard", left)] = HANG_MS  # the request's own tick cannot remove it
    assert m21._start(again) == m21.DEADLINE_UNAVAILABLE  # not until it is gone
    del sandbox.costs[("discard", left)]
    again.tick()  # the watchdog discards it
    assert again.discards_left == frozenset()
    assert left not in sandbox.created
    assert m21._start(again) == "answered"
    again.close()


def test_d122_10_the_broker_serves_only_after_its_recovery() -> None:
    """``python -m agent_core_broker``: ``recover_backend`` runs before
    ``serve`` (so no START is taken while the leftovers are removed)."""
    tree = ast.parse(inspect.getsource(broker_main.main))
    calls = [
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    ]
    assert "recover_backend" in calls
    assert "serve" in calls
    lines = {
        node.func.attr: node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("recover_backend", "serve")
    }
    assert lines["recover_backend"] < lines["serve"]


@pytest.mark.parametrize("fails", [False, True])
def test_d122_10_the_recovery_leaves_no_release_behind(tmp_path: Path, fails: bool) -> None:
    """A recovery's reap releases with the supervisor too (decision 8): an
    in-process supervisor answers, nothing is left."""
    broker, _sandbox, _left = _left_then_restart(tmp_path, reap_fails=fails)
    broker.recover_backend()
    assert broker.releases_left == frozenset()
    broker.close()


# ------------------------------------------------------------------ decision 4


class _Bounded:
    """An in-process supervisor given a ``time_limit`` (as the socket
    client has): a port whose calls a request can bound."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    @contextlib.contextmanager
    def time_limit(self, seconds: float) -> Iterator[None]:
        del seconds
        yield


def _reopened(tmp_path: Path, wrap: bool) -> tuple[Broker, Any]:
    from agent_core.types.ids import BrokerInstanceId

    first = bw.make_broker(tmp_path / "p2")
    ds, sandbox = first.ds, first.sandbox  # type: ignore[attr-defined]
    first.close()
    broker = Broker.open(
        record_path=bw.record_path(tmp_path / "p2"),
        sandbox=sandbox,
        key=bw.KEY,
        p1_uid=bw.UID,
        instance_id=b.new_id(BrokerInstanceId),
        clock=bw.ManualMonotonic(),
        allowed_profiles=frozenset({bw.PROFILE}),
        supervisor=_Bounded(ds) if wrap else ds,
        require_bounded_supervisor=True,
    )
    return broker, sandbox


def test_d122_4_a_supervisor_port_without_time_limit_refuses_every_start(
    tmp_path: Path,
) -> None:
    broker, sandbox = _reopened(tmp_path, wrap=False)
    assert m21._start(broker) == m21.DEADLINE_UNAVAILABLE
    assert sandbox.created == {}
    assert sandbox.runs == {}
    broker.close()


def test_d122_4_a_port_with_time_limit_starts(tmp_path: Path) -> None:
    broker, sandbox = _reopened(tmp_path, wrap=True)
    assert m21._start(broker) == "answered"
    assert len(sandbox.runs) == 1
    broker.close()


def test_d122_4_the_in_process_supervisor_is_for_tests_only(tmp_path: Path) -> None:
    """Without the requirement (the tests' brokers) it still starts."""
    broker = bw.make_broker(tmp_path / "p2")
    assert not callable(getattr(broker._supervisor, "time_limit", None))
    assert m21._start(broker) == "answered"
    broker.close()


def test_d122_4_p2s_own_launch_requires_a_bounded_port() -> None:
    """``python -m agent_core_broker`` opens P2 with the requirement, and its
    socket client has ``time_limit``."""
    from agent_core_supervisor.client import SupervisorClient

    tree = ast.parse(inspect.getsource(broker_main.main))
    flags = [
        kw.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for kw in node.keywords
        if kw.arg == "require_bounded_supervisor"
    ]
    assert len(flags) == 1
    assert isinstance(flags[0], ast.Constant)
    assert flags[0].value is True
    assert callable(getattr(SupervisorClient, "time_limit", None))
