"""D121 (P119 #1): the START path's clean-up is under ``REQUEST_BUDGET_MS``.

When the Deadline Supervisor refuses (or cannot take) the registration or
the confirmation of a START, P2 discards the container it created (never
started). Before D121 (A ``51b5fa9``) that ``discard`` (Docker: an inspect
and a DELETE) was bounded by nothing but the Docker client's own timeout: a
discard that hung 10 s held the request 10 s, and P1 (timeout 5 s) received
no reason (P119 #1, MEDIUM; A and B, effective UID 0 and 1000).

Since D121 the discard runs within what is left of the request; when it
fails, or when nothing is left, the request is answered within its bound
(DEADLINE_UNAVAILABLE: nothing ran) and the discard is handed to the
watchdog: every tick tries it again (within the tick), and a START of that
receipt is refused until it is done.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.supervisor import DsRefusal
from agent_core_broker import server as broker_server
from agent_core_broker.server import Broker
from agent_core_supervisor.client import DsUnavailableError
from agent_core_supervisor.supervisor import DsRefusedError
from support import broker_world as bw
from support.slow_docker import RealClock, SlowSandbox

REQ = broker_server.REQUEST_BUDGET_MS
TICK = broker_server.TICK_BUDGET_MS
HANG_MS = 10_000  # P119: the discard hangs 10 s
P1_CLIENT_TIMEOUT_S = 5.0  # agent_core.adapters.broker_client (timeout_s=5.0)


class _Ds:
    """The broker's supervisor with one method failing (after ``cost_ms`` of
    the broker's clock). Any other call, ``time_limit`` too, is the real
    test supervisor's."""

    def __init__(self, inner: Any, clock: Any, method: str, fail: Exception, cost_ms: int) -> None:
        self._inner, self._clock = inner, clock
        self._method, self._fail, self._cost = method, fail, cost_ms
        self.calls: list[str] = []

    def __getattr__(self, name: str) -> Any:
        target = getattr(self._inner, name)
        if not callable(target):
            return target

        def call(*a: Any, **kw: Any) -> Any:
            self.calls.append(name)
            if name == self._method:
                if self._cost:
                    if isinstance(self._clock, RealClock):
                        time.sleep(self._cost / 1000)
                    else:
                        self._clock.now += self._cost
                raise self._fail
            return target(*a, **kw)

        return call


FAILS: dict[str, tuple[str, Callable[[], Exception]]] = {
    "register refused": ("register", lambda: DsRefusedError(DsRefusal.UNAVAILABLE, "synthetic")),
    "register unavailable": ("register", lambda: DsUnavailableError("synthetic: no answer")),
    "confirm_start refused": (
        "confirm_start",
        lambda: DsRefusedError(DsRefusal.UNAVAILABLE, "synthetic"),
    ),
    "confirm_start unavailable": (
        "confirm_start",
        lambda: DsUnavailableError("synthetic: no answer"),
    ),
}


def _world(
    tmp_path: Path, case: str = "register refused", *, ds_cost_ms: int = 0, real: bool = False
) -> tuple[Broker, SlowSandbox, _Ds, Any]:
    clock: Any = RealClock() if real else bw.ManualMonotonic()
    sandbox = SlowSandbox(clock=clock, real_time=real)
    broker = bw.make_broker(tmp_path / "p2", clock=clock, sandbox=sandbox)
    method, fail = FAILS[case]
    ds = _Ds(broker._supervisor, clock, method, fail(), ds_cost_ms)
    broker._supervisor = ds
    return broker, sandbox, ds, clock


def _now(clock: Any) -> float:
    return clock.monotonic_ms() if isinstance(clock, RealClock) else float(clock.now)


def _start(broker: Broker, **request: Any) -> str:
    try:
        bw.make_client(broker).start(bw.start_request(program="hang", **request))
    except SandboxUnavailableError as exc:
        return exc.refusal or "no answer"
    return "answered"


DEADLINE_UNAVAILABLE = "DEADLINE_UNAVAILABLE"


# ------------------------------------------------------------------ the request


@pytest.mark.parametrize("case", list(FAILS))
def test_a_hanging_discard_is_cut_to_the_request_and_handed_to_the_watchdog(
    tmp_path: Path, case: str
) -> None:
    """P119 #1: before D121 the request took 10 000 ms (the whole hang)."""
    broker, sandbox, _ds, clock = _world(tmp_path, case)
    sandbox.costs[("discard", None)] = HANG_MS
    began = _now(clock)
    assert _start(broker) == DEADLINE_UNAVAILABLE
    assert _now(clock) - began <= REQ
    [(_at, limit, _grace)] = sandbox.calls("discard")
    assert limit is not None
    assert 0 < limit <= REQ  # under what was left of the request
    [receipt] = sandbox.created  # created, never started, not yet removed
    assert broker.discards_left == frozenset({receipt})
    assert any(e.startswith("discard") for e in broker.backend_errors), broker.backend_errors
    assert sandbox.containers == {}  # nothing ran
    broker.close()


def test_no_discard_starts_once_the_request_is_spent(tmp_path: Path) -> None:
    """The registration took what was left of the request: the discard is not
    started in the request at all; the watchdog does it."""
    broker, sandbox, _ds, clock = _world(tmp_path, ds_cost_ms=REQ)
    began = _now(clock)
    assert _start(broker) == DEADLINE_UNAVAILABLE
    assert _now(clock) - began <= REQ
    assert sandbox.calls("discard") == []  # never asked of Docker in the request
    [receipt] = sandbox.created
    assert broker.discards_left == frozenset({receipt})
    assert "discard: the time of the request is spent" in broker.backend_errors
    broker.tick()
    assert len(sandbox.calls("discard")) == 1  # the watchdog's
    assert sandbox.created == {}
    assert broker.discards_left == frozenset()
    broker.close()


def test_a_discard_that_works_leaves_nothing_to_the_watchdog(tmp_path: Path) -> None:
    broker, sandbox, _ds, _clock = _world(tmp_path)
    assert _start(broker) == DEADLINE_UNAVAILABLE
    assert len(sandbox.calls("discard")) == 1
    assert sandbox.created == {}
    assert broker.discards_left == frozenset()
    assert not any(e.startswith("discard") for e in broker.backend_errors)
    broker.close()


# ------------------------------------------------------------------ the watchdog


def test_the_watchdog_discards_what_the_request_could_not(tmp_path: Path) -> None:
    broker, sandbox, _ds, _clock = _world(tmp_path)
    sandbox.costs[("discard", None)] = HANG_MS
    assert _start(broker) == DEADLINE_UNAVAILABLE
    [receipt] = sandbox.created
    del sandbox.costs[("discard", None)]  # Docker answers again
    broker.tick()
    assert sandbox.created == {}
    assert broker.discards_left == frozenset()
    assert [r for m, r, *_ in sandbox.log if m == "discard"] == [receipt, receipt]
    broker.close()


def test_a_discard_that_still_hangs_stays_within_the_tick_and_is_kept(tmp_path: Path) -> None:
    broker, sandbox, _ds, clock = _world(tmp_path)
    sandbox.costs[("discard", None)] = HANG_MS
    assert _start(broker) == DEADLINE_UNAVAILABLE
    [receipt] = sandbox.created
    before = len(sandbox.calls("discard"))
    began = _now(clock)
    broker.tick()
    assert _now(clock) - began <= TICK
    tried = sandbox.calls("discard")[before:]
    assert tried
    assert all(limit is not None and limit <= TICK for _at, limit, _g in tried)
    assert broker.discards_left == frozenset({receipt})  # kept for the next tick
    del sandbox.costs[("discard", None)]
    broker.tick()
    assert broker.discards_left == frozenset()
    assert sandbox.created == {}
    broker.close()


def test_the_tick_before_a_request_tries_it_within_its_own_part(tmp_path: Path) -> None:
    """A request's own tick tries the left discard too, within REQUEST_TICK_MS,
    and the request is still answered within its bound.

    D122 (D122-1 decision 9): the answer is now DEADLINE_UNAVAILABLE (before
    D122 "answered": a START of another receipt was taken while a discard
    was left); nothing is created for it."""
    broker, sandbox, ds, clock = _world(tmp_path)
    sandbox.costs[("discard", None)] = HANG_MS
    assert _start(broker) == DEADLINE_UNAVAILABLE
    [receipt] = sandbox.created
    ds._method = "none"  # the supervisor takes the next one
    before = len(sandbox.calls("discard"))
    began = _now(clock)
    assert _start(broker) == DEADLINE_UNAVAILABLE  # D122-1 decision 9 (was "answered")
    assert list(sandbox.created) == [receipt]  # the second START created nothing
    assert _now(clock) - began <= REQ
    tried = sandbox.calls("discard")[before:]
    assert len(tried) >= 1
    assert all(
        limit is not None and limit <= broker_server.REQUEST_TICK_MS for _a, limit, _g in tried
    )
    assert broker.discards_left == frozenset({receipt})
    broker.close()


def test_a_start_of_a_receipt_left_to_discard_is_refused(tmp_path: Path) -> None:
    """While its discard is left, a START of the same receipt is refused
    before the supervisor or Docker is asked (nothing runs)."""
    broker, sandbox, ds, _clock = _world(tmp_path)
    sandbox.costs[("discard", None)] = HANG_MS
    request = bw.start_request(program="hang")
    with pytest.raises(SandboxUnavailableError):
        bw.make_client(broker).start(request)
    ds._method = "none"
    ds.calls.clear()
    creates = len(sandbox.calls("create"))
    again = request.model_copy(update={"request_id": bw.start_request().request_id})
    with pytest.raises(SandboxUnavailableError) as raised:
        bw.make_client(broker).start(again)
    assert raised.value.refusal == DEADLINE_UNAVAILABLE
    assert ds.calls == []
    assert len(sandbox.calls("create")) == creates
    assert sandbox.containers == {}
    del sandbox.costs[("discard", None)]
    broker.tick()
    assert broker.discards_left == frozenset()
    broker.close()


# ------------------------------------------------------------------ P1 in real time


def test_p1_gets_the_reason_within_its_timeout_in_real_time(tmp_path: Path) -> None:
    """P119's real-time measure: the discard hangs (8 s of real time); P1's
    real client (timeout 5 s) gets DEADLINE_UNAVAILABLE within the request's
    bound (before D121: no answer at 5.0 s)."""
    broker, sandbox, _ds, _clock = _world(tmp_path, real=True)
    sandbox.costs[("discard", None)] = 8_000
    began = time.monotonic()
    outcome = _start(broker)
    took = time.monotonic() - began
    assert outcome == DEADLINE_UNAVAILABLE, (outcome, took)
    assert took < P1_CLIENT_TIMEOUT_S * 0.8, took
    assert len(broker.discards_left) == 1
    broker.close()


# ------------------------------------------------------------------ the unsupervised stop


def test_the_stop_of_a_container_found_unsupervised_is_under_the_request(tmp_path: Path) -> None:
    """P119 item 3 (unverified there): the supervisor finds the started
    container outside the registered cgroup (``started`` refused
    NOT_A_MEMBER), so P2 stops it at once (outside the supervision). That
    stop runs within what is left of the request (D120 ``_within_request``):
    a stop that hangs is cut, and P1 is answered within the bound."""
    clock = bw.ManualMonotonic()
    sandbox = SlowSandbox(clock=clock)
    broker = bw.make_broker(tmp_path / "p2", clock=clock, sandbox=sandbox)
    refusal = DsRefusedError(DsRefusal.NOT_A_MEMBER, "synthetic: outside the cgroup")
    broker._supervisor = _Ds(broker._supervisor, clock, "started", refusal, 0)
    sandbox.costs[("stop", None)] = HANG_MS
    began = _now(clock)
    assert _start(broker) == "SANDBOX_FAILURE"
    assert _now(clock) - began <= REQ
    [(_at, limit, grace)] = sandbox.calls("stop")
    assert limit is not None
    assert 0 < limit <= REQ
    assert grace == 0
    broker.close()


def test_a_tick_tries_no_discard_once_its_time_is_spent_and_they_take_turns(
    tmp_path: Path,
) -> None:
    """Two discards are left; the first still hangs and takes what is left of
    the tick: the second is not asked of Docker in that tick (the record says
    why). The one that failed goes last, so the next tick tries the second
    first (one that keeps hanging cannot keep the others waiting).

    D122 (D122-1 decision 9): a second START is now refused before anything
    is created while the first discard is left, so the second leftover is
    another created container put in the list directly (as a restart's
    never-started leftover is, decision 10); before D122 it came from a
    second START."""
    broker, sandbox, ds, _clock = _world(tmp_path)
    sandbox.costs[("discard", None)] = HANG_MS
    assert _start(broker) == DEADLINE_UNAVAILABLE
    assert _start(broker) == DEADLINE_UNAVAILABLE  # refused before any create (decision 9)
    (first,) = sandbox.created
    second = bw.start_request().receipt_id
    sandbox.create(second, bw.fake_ref("hang"), 1_000)
    broker._left_to_discard[second] = None
    assert broker.discards_left == frozenset({first, second})
    del sandbox.costs[("discard", None)]
    sandbox.costs[("discard", first)] = HANG_MS  # the first keeps hanging
    before = len(sandbox.log)
    broker.backend_errors.clear()
    broker.tick()
    tried = [r for m, r, *_ in sandbox.log[before:] if m == "discard"]
    assert tried
    assert set(tried) == {first}
    assert f"discard {second}: the time of the request or tick is spent" in broker.backend_errors
    assert broker.discards_left == frozenset({first, second})
    before = len(sandbox.log)
    broker.tick()  # the second's turn first
    tried = [r for m, r, *_ in sandbox.log[before:] if m == "discard"]
    assert tried[0] == second
    assert broker.discards_left == frozenset({first})
    assert list(sandbox.created) == [first]
    del sandbox.costs[("discard", first)]
    broker.tick()
    assert broker.discards_left == frozenset()
    assert sandbox.created == {}
    assert ds.calls.count("register") == 1
    broker.close()


def test_a_record_error_during_a_left_discard_is_raised_and_the_discard_kept(
    tmp_path: Path,
) -> None:
    """The record's own rule (D22): its error is never taken for a failed
    discard; it ends the tick, and the discard is still left."""
    from agent_core_broker.record import ExecutionRecordError

    broker, sandbox, _ds, _clock = _world(tmp_path)
    sandbox.costs[("discard", None)] = HANG_MS
    assert _start(broker) == DEADLINE_UNAVAILABLE
    [receipt] = sandbox.created

    def broken(receipt_id: Any) -> None:
        raise ExecutionRecordError("synthetic: the record failed")

    sandbox.discard = broken  # type: ignore[method-assign]
    with pytest.raises(ExecutionRecordError, match="synthetic"):
        broker.tick()
    assert broker.discards_left == frozenset({receipt})
    broker.close()
