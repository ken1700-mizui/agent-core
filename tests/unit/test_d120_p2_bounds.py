"""D120 (P118 #1, #2, #6, #8, #9): P2's time bounds after D118.

P118 found (A ``c15d399``, B ``1c0304a``):

- #1: receipts whose last enforcement failed went after the others, but
  among themselves stayed in the order of urgency. With two (or more)
  receipts that never answer, the first of them took the enforcement's time
  tick after tick, and expired receipts that answered again later were never
  stopped (60 ticks; before D118 they were stopped at tick 2).
- #2: the START path's backend calls (``create``, ``start_created``,
  ``pid_of``) were outside ``REQUEST_BUDGET_MS``: one that hung 10 s held
  the request 10 s, and P1 (timeout 5 s) got no answer.
- #6, #8, #9: mutants that survived the D118 tests (M22, M07, M18, M19).

Since D120: among the receipts whose last enforcement failed, the one tried
longest ago goes first (each receipt's last try is numbered in order); every
backend call of the START path runs within what is left of the request.

Fake sandboxes only (``support.slow_docker``); one test uses real time.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import ReceiptId, RequestId
from agent_core.types.sandbox import SandboxState, StatusRequest
from agent_core_broker import server as broker_server
from agent_core_broker.server import Broker
from support import broker_world as bw
from support import builders as b
from support.slow_docker import RealClock, SlowSandbox

P1_CLIENT_TIMEOUT_MS = 5_000  # agent_core.adapters.broker_client (timeout_s=5.0)
CYCLE_MS = 1_000  # the watchdog's cycle (serve(): tick_cycle_s=1.0)
HANG_MS = 10_000  # a hanging Docker call: Docker's own timeout


def _broker(directory: Path, *, real: bool = False) -> tuple[Broker, SlowSandbox, Any]:
    clock: Any = RealClock() if real else bw.ManualMonotonic()
    sandbox = SlowSandbox(clock=clock, real_time=real)
    return bw.make_broker(directory, clock=clock, sandbox=sandbox), sandbox, clock


def _start(broker: Broker, *, deadline_ms: int, grace_ms: int = 100, program: str = "hang") -> Any:
    request = bw.start_request(program=program, deadline_ms=deadline_ms, grace_ms=grace_ms)
    bw.make_client(broker).start(request)
    return request


def _status(req: Any) -> StatusRequest:
    return StatusRequest(
        request_id=b.new_id(RequestId), attempt_id=req.attempt_id, receipt_id=req.receipt_id
    )


def _due(broker: Broker, receipt: ReceiptId) -> int:
    entry = broker.record_latest(receipt)
    assert entry is not None
    return int(entry["started_ms"]) + int(entry["deadline_ms"])


def _answer(call: Any) -> str:
    """``answered``, the refusal P1 received, or ``no answer``."""
    try:
        call()
    except SandboxUnavailableError as exc:
        return exc.refusal or "no answer"
    return "answered"


# ------------------------------------------------------------------ #1 the order of the failed


@pytest.mark.parametrize(("k", "forever"), [(5, 2), (6, 3), (4, 2)])
def test_p118_1_receipts_that_answer_again_are_stopped(
    tmp_path: Path, k: int, forever: int
) -> None:
    """P118's shape: ``forever`` expired receipts never answer, the other
    ``k - forever`` answer again after 10 s. Every one of them is tried in
    some tick, and those that answer again are stopped (before D120: never in
    60 ticks; stop tries ``[59, 58, 1, 1, 1]``)."""
    broker, sandbox, clock = _broker(tmp_path)
    hanging = [_start(broker, deadline_ms=1_000, grace_ms=60_000) for _ in range(k)]
    clock.now += 5_000
    began = clock.now
    for h in hanging:
        sandbox.costs[("observe", h.receipt_id)] = HANG_MS
        sandbox.costs[("stop", h.receipt_id)] = 75_000
    recovered = hanging[forever:]
    stopped_at: dict[ReceiptId, int] = {}
    for tick in range(1, 61):
        if clock.now - began >= 10_000:
            for h in recovered:
                sandbox.costs.pop(("observe", h.receipt_id), None)
                sandbox.costs.pop(("stop", h.receipt_id), None)
        broker.tick()
        for h in hanging:
            if broker.record_state(h.receipt_id) is not SandboxState.ACCEPTED:
                stopped_at.setdefault(h.receipt_id, tick)
        clock.now += CYCLE_MS
    tries = {h.receipt_id: len(sandbox.calls("stop", h.receipt_id)) for h in hanging}
    assert all(tries.values()), tries  # every one was tried in some tick
    assert {h.receipt_id for h in recovered} <= set(stopped_at), (stopped_at, tries)
    assert max(stopped_at.values()) <= 20, stopped_at  # well before 60 ticks
    for h in hanging[:forever]:
        assert broker.record_state(h.receipt_id) is SandboxState.ACCEPTED
    assert broker.backend_unhealthy is not None  # the ones that never answer keep it
    broker.close()


def test_p118_1_the_failed_take_turns_oldest_try_first(tmp_path: Path) -> None:
    """Three expired receipts that never answer, one tried per tick: each
    tick tries the one tried longest ago, so they take turns (A B C A B C),
    whatever their urgency."""
    broker, sandbox, clock = _broker(tmp_path)
    hanging = [_start(broker, deadline_ms=1_000 + 100 * i, grace_ms=60_000) for i in range(3)]
    clock.now += 5_000
    for h in hanging:
        sandbox.costs[("observe", h.receipt_id)] = HANG_MS
        sandbox.costs[("stop", h.receipt_id)] = 75_000
    order = []
    for _ in range(6):
        since = len(sandbox.log)
        broker.tick()
        firsts = [r for m, r, *_ in sandbox.log[since:] if m == "observe"]
        order.append(firsts[0])
        clock.now += CYCLE_MS
    assert len(set(order[:3])) == 3, order  # all three within three ticks
    assert order[3:] == order[:3], order  # then the same turn again
    broker.close()


def _unhealthy(broker: Any) -> str | None:
    """``backend_unhealthy`` read anew (after a tick changed it)."""
    value: str | None = broker.backend_unhealthy
    return value


def test_p118_1_a_receipt_that_succeeds_leaves_the_turn(tmp_path: Path) -> None:
    """A receipt whose enforcement failed, then succeeds in the next tick
    (stopped), is no longer in the turn: nothing is left failing."""
    broker, sandbox, clock = _broker(tmp_path)
    a = _start(broker, deadline_ms=1_000, grace_ms=60_000)
    clock.now += 5_000
    sandbox.costs[("observe", a.receipt_id)] = HANG_MS
    sandbox.costs[("stop", a.receipt_id)] = HANG_MS
    broker.tick()
    assert broker.record_state(a.receipt_id) is SandboxState.ACCEPTED
    assert broker.backend_unhealthy is not None
    sandbox.costs.clear()
    clock.now += CYCLE_MS
    broker.tick()
    assert broker.record_state(a.receipt_id) is SandboxState.STOPPED
    assert _unhealthy(broker) is None
    broker.close()


# ------------------------------------------------------------------ #2 the START path


@pytest.mark.parametrize(
    ("what", "refusal"),
    [
        ("create", "DEADLINE_UNAVAILABLE"),  # before acceptance: not run
        ("start_created", "SANDBOX_FAILURE"),  # after acceptance: unknown
        ("pid_of", "SANDBOX_FAILURE"),
    ],
)
def test_p118_2_a_start_whose_backend_call_hangs_ends_within_the_budget(
    tmp_path: Path, what: str, refusal: str
) -> None:
    """A START whose ``create``, ``start_created`` or ``pid_of`` hangs (10 s)
    is refused within ``REQUEST_BUDGET_MS``: the call runs under the time
    left of the request (before D120: the request took 10 s, with no limit)."""
    broker, sandbox, clock = _broker(tmp_path)
    sandbox.costs[(what, None)] = HANG_MS
    request = bw.start_request(program="hang", deadline_ms=60_000)
    before = clock.now
    outcome = _answer(lambda: bw.make_client(broker).start(request))
    took = clock.now - before
    assert took <= broker_server.REQUEST_BUDGET_MS, took
    assert outcome == refusal
    limits = [limit for _at, limit, _grace in sandbox.calls(what)]
    assert limits, sandbox.log
    assert all(
        limit is not None and 0 < limit <= broker_server.REQUEST_BUDGET_MS for limit in limits
    ), limits
    broker.close()


@pytest.mark.parametrize("what", ["create", "start_created", "pid_of"])
def test_p118_2_every_start_call_runs_within_what_is_left(tmp_path: Path, what: str) -> None:
    """Each START call is limited to what is left of the request, not to the
    whole budget again: the earlier calls' time is counted."""
    broker, sandbox, clock = _broker(tmp_path)
    request = bw.start_request(program="hang", deadline_ms=60_000)
    began = clock.now
    real_call = sandbox._call

    def slow(method: str, receipt: Any, grace_ms: int | None = None) -> None:
        if method in ("create", "start_created", "pid_of"):
            clock.now += 700  # each START call takes 0.7 s (and succeeds)
        real_call(method, receipt, grace_ms)

    sandbox._call = slow  # type: ignore[method-assign]
    assert _answer(lambda: bw.make_client(broker).start(request)) == "answered"
    at, limit, _ = sandbox.calls(what)[0]
    assert limit is not None
    assert limit <= broker_server.REQUEST_BUDGET_MS - (at - began) + 1, (at - began, limit)
    broker.close()


def test_p118_2_a_start_with_no_time_left_does_not_call_the_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The time of the request is spent before ``create``: nothing is
    created, and the refusal is "not run" (DEADLINE_UNAVAILABLE)."""
    broker, sandbox, clock = _broker(tmp_path)
    request = bw.start_request(program="hang", deadline_ms=60_000)
    real_reserve = broker.ds.reserve  # type: ignore[attr-defined]

    def late(receipt: Any) -> Any:
        clock.now += broker_server.REQUEST_BUDGET_MS  # the DS answered late
        return real_reserve(receipt)

    monkeypatch.setattr(broker.ds, "reserve", late)  # type: ignore[attr-defined]
    outcome = _answer(lambda: bw.make_client(broker).start(request))
    assert outcome == "DEADLINE_UNAVAILABLE"
    assert sandbox.calls("create") == []
    assert sandbox.runs == {}
    broker.close()


@pytest.mark.parametrize("what", ["create", "start_created"])
def test_p118_2_real_time_p1_receives_the_reason_within_its_timeout(
    tmp_path: Path, what: str
) -> None:
    """Real time, the real P1 client (timeout 5 s): ``create`` (or
    ``start_created``) hangs 10 s; P1 receives the refusal within the budget
    (before D120: no answer after 5.01 s)."""
    broker, sandbox, _clock = _broker(tmp_path, real=True)
    sandbox.costs[(what, None)] = HANG_MS
    request = bw.start_request(program="hang", deadline_ms=60_000)
    began = time.monotonic()
    outcome = _answer(lambda: bw.make_client(broker).start(request))
    took = time.monotonic() - began
    assert outcome in ("DEADLINE_UNAVAILABLE", "SANDBOX_FAILURE"), outcome
    assert took < P1_CLIENT_TIMEOUT_MS / 1000, took
    assert took <= broker_server.REQUEST_BUDGET_MS / 1000 + 0.5, took
    broker.close()


# ------------------------------------------------------------------ #6 M22, #8 M07, #9 M18 M19


def test_p118_6_a_complete_tick_with_a_deferral_keeps_new_starts_refused(tmp_path: Path) -> None:
    """P118's M22 probe: B falls due during the tick, A's observe succeeds
    but takes the whole tick; the tick ends complete, its end enforcement
    defers B. New starts stay refused (``backend_unhealthy`` names B)."""
    broker, sandbox, _clock = _broker(tmp_path)
    a = _start(broker, deadline_ms=600_000)
    later = _start(broker, deadline_ms=1_000)
    sandbox.script[("observe", a.receipt_id)] = [(True, broker_server.TICK_BUDGET_MS)]
    broker.tick()
    assert broker.record_state(later.receipt_id) is SandboxState.ACCEPTED
    assert any("deferred" in e for e in broker.backend_errors), broker.backend_errors
    assert broker.backend_unhealthy is not None
    assert "deferred" in broker.backend_unhealthy
    broker.close()


def test_p118_8_the_observe_takes_at_most_half_of_the_receipts_time(tmp_path: Path) -> None:
    """An expired receipt whose observe hangs: the observe is limited to half
    of the receipt's time, so the stop has at least the other half."""
    broker, sandbox, clock = _broker(tmp_path)
    due = _start(broker, deadline_ms=1_000, grace_ms=0)
    clock.now = _due(broker, due.receipt_id) + 10
    sandbox.costs[("observe", due.receipt_id)] = HANG_MS
    sandbox.costs[("stop", due.receipt_id)] = HANG_MS
    since = len(sandbox.log)
    broker.tick()
    observes = [limit for m, r, _at, limit, _g in sandbox.log[since:] if m == "observe"]
    stops = [limit for m, r, _at, limit, _g in sandbox.log[since:] if m == "stop"]
    observe_limit, stop_limit = observes[0], stops[0]
    window = broker_server.DUE_TRY_MS
    assert observe_limit is not None
    assert stop_limit is not None
    assert observe_limit <= window // 2, observe_limit
    assert stop_limit >= window - window // 2, stop_limit
    broker.close()


def test_p118_9_m18_a_failure_other_than_dockers_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The enforcement's observe fails with an error that is neither
    Docker's nor the OS's: its text is in ``backend_errors`` (and the receipt
    is stopped all the same)."""
    broker, sandbox, clock = _broker(tmp_path)
    due = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, due.receipt_id) + 10
    real = sandbox.observe

    def broken(receipt: ReceiptId) -> Any:
        if receipt == due.receipt_id:
            raise RuntimeError("an answer that cannot be parsed")
        return real(receipt)

    monkeypatch.setattr(sandbox, "observe", broken)
    broker.tick()
    wanted = f"observe {due.receipt_id}: RuntimeError: an answer that cannot be parsed"
    assert wanted in broker.backend_errors, broker.backend_errors
    assert broker.record_state(due.receipt_id) is SandboxState.STOPPED
    broker.close()


def test_p118_9_m19_a_failed_observe_puts_the_receipt_after_the_others(tmp_path: Path) -> None:
    """An expired receipt whose observe failed and whose stop did not confirm
    the end (it still runs) failed: in the next tick it goes after another
    expired receipt, even a less urgent one."""
    broker, sandbox, clock = _broker(tmp_path)
    first = _start(broker, deadline_ms=1_000, program="stubborn")  # stop never confirms
    second = _start(broker, deadline_ms=3_000)  # less urgent: expires later
    sandbox.costs[("observe", first.receipt_id)] = HANG_MS
    clock.now += 1_200  # first is expired, second not yet
    broker.tick()
    assert broker.record_state(first.receipt_id) is SandboxState.ACCEPTED
    assert sandbox.calls("stop", first.receipt_id)  # stopped all the same (not confirmed)
    clock.now += 2_000  # now both are expired
    since = len(sandbox.log)
    broker.tick()
    stops = [r for m, r, *_ in sandbox.log[since:] if m == "stop"]
    assert stops[:1] == [second.receipt_id], stops
    broker.close()
