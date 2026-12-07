"""D113 (T11-F1 follow-up): a bound on the time of one operation's retries.

D112 retried a failing Docker call up to ``BACKEND_ATTEMPTS`` times with no
time bound: with Docker's own timeouts (10 s per call, ``grace + 15`` s for a
stop) one receipt's retries could hold P2 for a minute while other receipts'
deadlines waited. D113:

- The retries of one operation take at most ``RETRY_BUDGET_MS`` (3 s,
  provisional) in total: a retry runs under the sandbox's ``time_limit`` of
  what is left, and none starts once the budget is spent. A failure that
  remains is recorded and refused (SANDBOX_FAILURE), as before.
- Before every retry, every other execution already past its deadline is
  stopped first (one try each), and a tick handles expired executions before
  the others. A due deadline then waits at most for one try of another
  operation.

The Docker double here takes broker-clock time for a failing call (a Docker
timeout), cut short by an active ``time_limit`` (what the Docker client does
with its socket timeout). One test uses real time.

D118 (P115-N1, N3): in a request every try, the first too, now runs within
what is left of the request (``REQUEST_BUDGET_MS``), and the enforcement of
other deadlines runs under its own time limit (``DUE_TRY_MS``), each receipt
once per request. The three request-path tests below check those bounds; the
watchdog tick keeps the D113 form (an unbounded first try, bounded retries).
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import ReceiptId, RequestId
from agent_core.types.sandbox import SandboxState, StatusRequest
from agent_core_broker import docker_api
from agent_core_broker import server as broker_server
from agent_core_broker.docker_api import DockerAPI, DockerError
from agent_core_broker.fake import FakeSandbox
from agent_core_broker.server import Broker
from support import broker_world as bw
from support import builders as b

BUDGET_MS = 3_000  # the requirement (D113 work 1): at most 3 seconds of retries
TIMEOUT = DockerError("the Docker daemon is not reachable: TimeoutError")


class RealClock:
    def monotonic_ms(self) -> int:
        return time.monotonic_ns() // 1_000_000


@dataclass
class SlowSandbox(FakeSandbox):
    """``costs[(method, receipt or None)] = ms``: that call fails after taking
    ``ms`` (of the broker's clock, or real time), cut short by ``time_limit``."""

    clock: Any = None
    real_time: bool = False
    costs: dict[tuple[str, Any], float] = field(default_factory=dict)
    limit_end: float | None = None
    log: list[tuple[str, Any, float, float | None]] = field(default_factory=list)

    def _now(self) -> float:
        return time.monotonic() * 1000 if self.real_time else float(self.clock.now)

    @contextlib.contextmanager
    def time_limit(self, seconds: float) -> Iterator[None]:
        outer = self.limit_end
        end = self._now() + seconds * 1000
        self.limit_end = end if outer is None else min(outer, end)
        try:
            yield
        finally:
            self.limit_end = outer

    def _call(self, method: str, receipt: Any) -> None:
        now = self._now()
        limit = None if self.limit_end is None else self.limit_end - now
        self.log.append((method, receipt, now, limit))
        cost = self.costs.get((method, receipt), self.costs.get((method, None)))
        if cost is None:
            return
        if limit is not None:
            cost = min(cost, max(0.0, limit))
        if self.real_time:
            time.sleep(cost / 1000)
        else:
            self.clock.now += round(cost)
        raise TIMEOUT

    def observe(self, receipt_id: ReceiptId) -> Any:
        self._call("observe", receipt_id)
        return super().observe(receipt_id)

    def stop(self, receipt_id: ReceiptId, grace_ms: int) -> bool:
        self._call("stop", receipt_id)
        return super().stop(receipt_id, grace_ms)

    def reap(self, receipt_id: ReceiptId) -> None:
        self._call("reap", receipt_id)
        super().reap(receipt_id)

    def stop_times(self, receipt: Any) -> list[float]:
        return [at for method, r, at, _ in self.log if method == "stop" and r == receipt]


def _broker(directory: Path, *, real: bool = False) -> tuple[Broker, SlowSandbox, Any]:
    clock: Any = RealClock() if real else bw.ManualMonotonic()
    sandbox = SlowSandbox(clock=clock, real_time=real)
    return bw.make_broker(directory, clock=clock, sandbox=sandbox), sandbox, clock


def _start(broker: Broker, *, deadline_ms: int) -> Any:
    request = bw.start_request(program="hang", deadline_ms=deadline_ms)
    bw.make_client(broker).start(request)
    return request


def _status(req: Any) -> StatusRequest:
    return StatusRequest(
        request_id=b.new_id(RequestId), attempt_id=req.attempt_id, receipt_id=req.receipt_id
    )


def _refusal(call: Any) -> str | None:
    with pytest.raises(SandboxUnavailableError) as caught:
        call()
    return caught.value.refusal


def _operations(
    sandbox: SlowSandbox, method: str, since: int = 0
) -> list[list[tuple[float, float | None]]]:
    """The tries of ``method`` after log index ``since``, grouped by operation
    (an operation's first try runs without a time limit, its retries with one):
    each try is ``(at, limit)``."""
    groups: list[list[tuple[float, float | None]]] = []
    for name, _receipt, at, limit in sandbox.log[since:]:
        if name != method:
            continue
        if limit is None or not groups:
            groups.append([])
        groups[-1].append((at, limit))
    return groups


def _retry_time(tries: list[tuple[float, float | None]], cost_ms: float) -> float:
    """What the retries of one operation took (each failing try costs ``cost_ms``
    cut to its limit)."""
    return sum(min(cost_ms, limit) for _at, limit in tries[1:] if limit is not None)


def _due(broker: Broker, receipt: ReceiptId) -> int:
    entry = broker.record_latest(receipt)
    assert entry is not None
    return int(entry["started_ms"]) + int(entry["deadline_ms"])


CYCLE_MS = 1_000  # the watchdog's cycle


def _tick_until_stopped(broker: Broker, sandbox: Any, clock: Any, receipt: ReceiptId) -> int:
    """D118: one watchdog tick; a deadline it could not reach within its own
    time (TICK_BUDGET_MS) is enforced first by the next tick, at its very
    start. Returns the delay of the stop after the deadline."""
    broker.tick()
    if broker.record_state(receipt) is not SandboxState.STOPPED:
        clock.now += CYCLE_MS
        started = clock.now
        broker.tick()
        assert broker.record_state(receipt) is SandboxState.STOPPED
        assert sandbox.stop_times(receipt)[0] == started  # first, at the next tick's start
    return int(sandbox.stop_times(receipt)[0]) - _due(broker, receipt)


# ------------------------------------------------------------------ the budget


def test_the_provisional_values_are_within_the_requirement() -> None:
    from agent_core_broker.server import BACKEND_ATTEMPTS, RETRY_BUDGET_MS

    assert 0 < RETRY_BUDGET_MS <= BUDGET_MS
    assert 1 < BACKEND_ATTEMPTS <= 5


@pytest.mark.parametrize("cost_ms", [500, 2_000, 10_000, 25_000])
def test_the_retries_of_one_request_operation_end_within_the_budget(
    tmp_path: Path, cost_ms: int
) -> None:
    broker, sandbox, clock = _broker(tmp_path)
    hang = _start(broker, deadline_ms=600_000)
    sandbox.costs[("observe", None)] = cost_ms
    since = len(sandbox.log)
    before = clock.now
    assert _refusal(lambda: bw.make_client(broker).status(_status(hang))) == "SANDBOX_FAILURE"
    elapsed = clock.now - before
    # A request first runs a tick (its observe of the live execution), then its
    # own observe. D118: every try, the first too, runs within what is left of
    # the request; the request ends within REQUEST_BUDGET_MS.
    tries = [(at, limit) for name, _r, at, limit in sandbox.log[since:] if name == "observe"]
    assert tries
    assert all(limit is not None and 0 < limit <= BUDGET_MS for _at, limit in tries), tries
    assert elapsed <= getattr(broker_server, "REQUEST_BUDGET_MS", 3_000), elapsed
    assert broker.backend_errors  # every failed try is recorded
    broker.close()


@pytest.mark.parametrize("method", ["observe", "stop"])
@pytest.mark.parametrize("cost_ms", [2_000, 10_000])
def test_the_retries_in_a_tick_end_within_the_budget(
    tmp_path: Path, method: str, cost_ms: int
) -> None:
    broker, sandbox, clock = _broker(tmp_path)
    hang = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, hang.receipt_id)  # expired: observe, then stop
    sandbox.costs[(method, None)] = cost_ms
    before = clock.now
    broker.tick()  # never raises (D112)
    assert clock.now - before <= cost_ms + BUDGET_MS, clock.now - before
    assert broker.backend_unhealthy is not None  # the failure that remains is kept
    broker.close()


def test_a_retry_never_starts_once_the_budget_is_spent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D118: shown on a watchdog tick whose own time (TICK_BUDGET_MS, which
    bounds every try since D118) is made longer than the first try and the
    budget, so that the retry budget is what ends the retries."""
    monkeypatch.setattr(broker_server, "TICK_BUDGET_MS", 60_000, raising=False)
    broker, sandbox, _clock = _broker(tmp_path)
    _start(broker, deadline_ms=600_000)
    sandbox.costs[("observe", None)] = 10_000
    since = len(sandbox.log)
    broker.tick()
    operations = _operations(sandbox, "observe", since)
    assert len(operations) == 1  # the tick's observe of the live execution
    for tries in operations:
        # a first try within the tick's time, then retries only within what is
        # left of the budget
        assert tries[0][1] is None or tries[0][1] > BUDGET_MS
        assert _retry_time(tries, 10_000) <= BUDGET_MS
        assert all(limit is not None and limit > 0 for _at, limit in tries[1:])
        assert len(tries) == 2  # the first retry spends the budget: no third try
    assert any("budget" in text for text in broker.backend_errors)
    broker.close()


def test_a_transient_error_within_the_budget_is_still_retried(tmp_path: Path) -> None:
    broker, sandbox, _clock = _broker(tmp_path)
    hang = _start(broker, deadline_ms=600_000)
    sandbox.costs[("observe", hang.receipt_id)] = 100

    calls = {"n": 0}
    original = sandbox._call

    def once(method: str, receipt: Any) -> None:
        if method == "observe" and receipt == hang.receipt_id:
            calls["n"] += 1
            if calls["n"] > 1:
                sandbox.costs.pop(("observe", hang.receipt_id), None)
        original(method, receipt)

    sandbox._call = once  # type: ignore[method-assign]
    answer = bw.make_client(broker).status(_status(hang))
    assert answer.state is SandboxState.RUNNING
    broker.close()


# ------------------------------------------------------------------ other deadlines


def test_an_expired_execution_is_stopped_before_another_executions_retries(
    tmp_path: Path,
) -> None:
    broker, sandbox, clock = _broker(tmp_path)
    slow = _start(broker, deadline_ms=600_000)  # accepted first
    due = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, due.receipt_id)
    sandbox.costs[("observe", slow.receipt_id)] = 1_000
    broker.tick()
    assert broker.record_state(due.receipt_id) is SandboxState.STOPPED
    delay = sandbox.stop_times(due.receipt_id)[0] - _due(broker, due.receipt_id)
    assert delay < 1_000, delay  # not after the other execution's tries
    broker.close()


def test_a_deadline_reached_during_another_executions_retries_is_stopped_within_one_try(
    tmp_path: Path,
) -> None:
    """D120 (P118 #10): named for what it holds since D118: the stop comes at
    most one try (1000 ms) after the deadline, in this tick or at the very
    start of the next one (``_tick_until_stopped``)."""
    broker, sandbox, clock = _broker(tmp_path)
    slow = _start(broker, deadline_ms=600_000)
    due = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, due.receipt_id) - 1_500  # it falls due during the retries
    sandbox.costs[("observe", slow.receipt_id)] = 1_000
    delay = _tick_until_stopped(broker, sandbox, clock, due.receipt_id)
    assert 0 <= delay <= 1_000, delay  # at most one try of the other operation
    broker.close()


def test_a_request_that_retries_first_stops_other_expired_executions(tmp_path: Path) -> None:
    broker, sandbox, clock = _broker(tmp_path)
    slow = _start(broker, deadline_ms=600_000)
    due = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, due.receipt_id) + 10  # due; no tick runs while P2 answers
    sandbox.costs[("observe", slow.receipt_id)] = 2_000
    assert _refusal(lambda: bw.make_client(broker).status(_status(slow))) == "SANDBOX_FAILURE"
    assert broker.record_state(due.receipt_id) is SandboxState.STOPPED
    delay = sandbox.stop_times(due.receipt_id)[0] - _due(broker, due.receipt_id)
    assert delay <= 10 + 2_000, delay  # waited for one try only
    broker.close()


@pytest.mark.parametrize("cost_ms", [200, 1_000, 2_500, 9_000])
@pytest.mark.parametrize("offset_ms", [0, 300, 1_700, 2_900, 4_000])
def test_the_delay_of_another_deadline_is_bounded_by_one_try(
    tmp_path: Path, cost_ms: int, offset_ms: int
) -> None:
    """Measured bound: a deadline that falls due while another operation
    retries is enforced after at most one try of that operation."""
    broker, sandbox, clock = _broker(tmp_path)
    slow = _start(broker, deadline_ms=600_000)
    due = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, due.receipt_id) - offset_ms
    sandbox.costs[("observe", slow.receipt_id)] = cost_ms
    broker.tick()
    if broker.record_state(due.receipt_id) is not SandboxState.STOPPED:
        # it fell due after the last retry: the next tick stops it at once
        clock.now = max(clock.now, _due(broker, due.receipt_id))
        sandbox.costs.clear()
        broker.tick()
    assert broker.record_state(due.receipt_id) is SandboxState.STOPPED
    delay = sandbox.stop_times(due.receipt_id)[0] - _due(broker, due.receipt_id)
    assert 0 <= delay <= cost_ms, (delay, cost_ms, offset_ms)
    broker.close()


def test_the_other_executions_are_tried_once_before_a_retry_not_retried(tmp_path: Path) -> None:
    """Enforcing other deadlines before a retry never nests retries. D118: in
    a request each other execution is visited once (its immediate failures
    retried back to back), under the enforcement's own time limit."""
    broker, sandbox, clock = _broker(tmp_path)
    slow = _start(broker, deadline_ms=600_000)
    due = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, due.receipt_id) + 10
    sandbox.costs[("observe", slow.receipt_id)] = 500
    sandbox.costs[("stop", due.receipt_id)] = 500  # the other one cannot be stopped
    since = len(sandbox.log)
    _refusal(lambda: bw.make_client(broker).status(_status(slow)))
    from agent_core_broker.server import BACKEND_ATTEMPTS

    due_try_ms = getattr(broker_server, "DUE_TRY_MS", 1_000)

    stops = [
        i for i in range(since, len(sandbox.log)) if sandbox.log[i][:2] == ("stop", due.receipt_id)
    ]
    assert 1 <= len(stops) <= BACKEND_ATTEMPTS - 1, stops
    assert stops == list(range(stops[0], stops[0] + len(stops)))  # one visit
    limits = [sandbox.log[i][3] for i in stops]
    assert all(limit is not None and limit <= due_try_ms for limit in limits), limits
    assert any("stop" in text for text in broker.backend_errors)
    broker.close()


def test_real_time_the_retries_end_within_the_budget_and_others_are_not_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(broker_server, "RETRY_BUDGET_MS", 500, raising=False)
    broker, sandbox, _clock = _broker(tmp_path, real=True)
    slow = _start(broker, deadline_ms=600_000)
    due = _start(broker, deadline_ms=50)
    time.sleep(0.12)  # due has expired; no tick runs
    sandbox.costs[("observe", slow.receipt_id)] = 500
    began = time.monotonic()
    assert _refusal(lambda: bw.make_client(broker).status(_status(slow))) == "SANDBOX_FAILURE"
    elapsed = time.monotonic() - began
    # the request's tick and its own observe: each a first try + the budget, + margin
    assert elapsed <= 2 * (0.5 + 0.5) + 0.3, elapsed
    assert broker.record_state(due.receipt_id) is SandboxState.STOPPED
    held = sandbox.stop_times(due.receipt_id)[0] / 1000 - began
    assert held <= 0.5 + 0.2, held  # one try of the slow observe
    broker.close()


def test_a_deadline_that_falls_due_during_the_last_retry_is_stopped_within_one_try(
    tmp_path: Path,
) -> None:
    """After the last retry no further retry runs: the tick enforces what fell
    due during it once more at its end. D118: a watchdog tick now ends within
    TICK_BUDGET_MS, before this deadline; the next tick enforces it first, at
    its very start. D120 (P118 #10): named for that (it was "in the same
    tick"); the stop is at most one try (1000 ms) after the deadline."""
    broker, sandbox, clock = _broker(tmp_path)
    slow = _start(broker, deadline_ms=600_000)
    due = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, due.receipt_id) - 2_500  # due during the third try
    sandbox.costs[("observe", slow.receipt_id)] = 1_000
    delay = _tick_until_stopped(broker, sandbox, clock, due.receipt_id)
    assert 0 <= delay <= 1_000, delay
    broker.close()


def test_a_deadline_reached_while_the_tick_works_is_stopped_within_one_try(
    tmp_path: Path,
) -> None:
    """Each execution's expiry is judged when the tick reaches it, not at the
    tick's start: one that fell due meanwhile is stopped within one try, not
    after the next execution's first try. D120 (P118 #10): since D118 the
    stop may be at the very start of the next tick (``_tick_until_stopped``);
    the name said it was judged in this tick."""
    broker, sandbox, clock = _broker(tmp_path)
    first = _start(broker, deadline_ms=1_000)  # expired: handled first
    due = _start(broker, deadline_ms=4_000)
    last = _start(broker, deadline_ms=600_000)
    clock.now = _due(broker, due.receipt_id) - 2_500  # ``first`` is long expired
    sandbox.costs[("observe", first.receipt_id)] = 1_000  # 3 tries: 3 s
    sandbox.costs[("observe", last.receipt_id)] = 1_000
    delay = _tick_until_stopped(broker, sandbox, clock, due.receipt_id)
    assert broker.record_state(first.receipt_id) is SandboxState.STOPPED
    assert 0 <= delay <= 1_000, delay  # at most one try of another operation
    broker.close()


def test_a_failed_enforcement_between_retries_is_recorded_and_keeps_starts_refused(
    tmp_path: Path,
) -> None:
    broker, sandbox, clock = _broker(tmp_path)
    slow = _start(broker, deadline_ms=600_000)
    due = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, due.receipt_id) - 500  # falls due during slow's first try
    calls = {"n": 0}
    original = sandbox._call

    def transient(method: str, receipt: Any) -> None:
        # slow's observe fails once only: its operation then succeeds
        if (method, receipt) == ("observe", slow.receipt_id):
            calls["n"] += 1
            if calls["n"] > 1:
                sandbox.costs.pop(("observe", slow.receipt_id), None)
        original(method, receipt)

    sandbox._call = transient  # type: ignore[method-assign]
    sandbox.costs[("observe", slow.receipt_id)] = 1_000
    sandbox.costs[("stop", due.receipt_id)] = 0  # due cannot be stopped
    broker.tick()
    # the tick's own operations all succeeded (slow's after one retry), but the
    # deadline it could not enforce keeps new starts refused
    assert broker.record_state(due.receipt_id) is SandboxState.ACCEPTED
    assert broker.backend_unhealthy is not None
    assert str(due.receipt_id) in broker.backend_unhealthy
    assert any(text.startswith(f"stop {due.receipt_id}:") for text in broker.backend_errors)
    broker.close()


def test_an_expired_execution_that_cannot_be_observed_is_stopped_between_retries(
    tmp_path: Path,
) -> None:
    """As in a tick (D112), the closed side: an expired execution whose observe
    fails is stopped all the same by the enforcement between retries."""
    broker, sandbox, clock = _broker(tmp_path)
    slow = _start(broker, deadline_ms=600_000)
    due = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, due.receipt_id) - 500  # falls due during slow's first try
    sandbox.costs[("observe", slow.receipt_id)] = 1_000
    sandbox.costs[("observe", due.receipt_id)] = 0  # due's observe fails at once
    broker.tick()
    assert broker.record_state(due.receipt_id) is SandboxState.STOPPED
    delay = sandbox.stop_times(due.receipt_id)[0] - _due(broker, due.receipt_id)
    assert 0 <= delay <= 1_000, delay
    assert any(text.startswith(f"observe {due.receipt_id}:") for text in broker.backend_errors)
    broker.close()


def test_an_execution_that_expires_during_its_own_retries_is_stopped_before_the_next(
    tmp_path: Path,
) -> None:
    """The enforcement between retries covers the execution being retried too:
    its deadline does not wait for the end of its own failing operation."""
    broker, sandbox, clock = _broker(tmp_path)
    own = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, own.receipt_id) - 500  # not expired when the tick starts
    sandbox.costs[("observe", own.receipt_id)] = 1_000
    broker.tick()
    assert broker.record_state(own.receipt_id) is SandboxState.STOPPED
    delay = sandbox.stop_times(own.receipt_id)[0] - _due(broker, own.receipt_id)
    assert 0 <= delay <= 1_000 + 1_000, delay  # its first try, then one enforcement try
    broker.close()


# ------------------------------------------------------------------ the time limit itself


class _Conn:
    timeouts: list[float] = []  # noqa: RUF012 -- a test probe

    def __init__(self, path: Path, timeout: float) -> None:
        del path
        _Conn.timeouts.append(timeout)

    def request(self, *args: Any, **kwargs: Any) -> None:
        raise TimeoutError("timed out")

    def close(self) -> None:
        pass


def test_the_docker_client_shortens_every_timeout_to_the_time_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(docker_api, "_UnixConnection", _Conn)
    _Conn.timeouts.clear()
    api = DockerAPI(Path("/nonexistent/docker.sock"))
    with pytest.raises(DockerError):
        api.raw("GET", "/x")
    with api.time_limit(2.0), pytest.raises(DockerError):
        api.raw("GET", "/x", timeout_s=75.0)  # a stop's own longer timeout too
    with api.time_limit(5.0), api.time_limit(1.0), pytest.raises(DockerError):
        api.raw("GET", "/x")  # nested: the shorter one
    with api.time_limit(1.0), api.time_limit(5.0), pytest.raises(DockerError):
        api.raw("GET", "/x")  # an inner longer limit does not extend the outer
    with pytest.raises(DockerError):
        api.raw("GET", "/x")  # the limit ends with its block
    first, limited, nested, inner_longer, after = _Conn.timeouts
    assert first == docker_api.DEFAULT_TIMEOUT_S
    assert 1.5 < limited <= 2.0
    assert 0.5 < nested <= 1.0
    assert 0.5 < inner_longer <= 1.0
    assert after == docker_api.DEFAULT_TIMEOUT_S


def test_a_spent_time_limit_refuses_the_call_without_connecting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(docker_api, "_UnixConnection", _Conn)
    _Conn.timeouts.clear()
    api = DockerAPI(Path("/nonexistent/docker.sock"))
    with api.time_limit(0.0), pytest.raises(DockerError):
        api.raw("GET", "/x")
    assert _Conn.timeouts == []


def test_both_sandboxes_offer_the_time_limit(tmp_path: Path) -> None:
    from agent_core_broker.docker_backend import DockerSandbox

    api = DockerAPI(Path("/nonexistent/docker.sock"))
    docker = DockerSandbox(api=api, profile=None, staging=tmp_path)  # type: ignore[arg-type]
    with docker.time_limit(1.0):
        assert getattr(api, "_limit").end is not None  # noqa: B009 -- the shared limit
    assert getattr(api, "_limit").end is None  # noqa: B009
    with FakeSandbox().time_limit(1.0):  # the fake's calls never block: nothing to cut
        pass
