"""D118 (P115-N1, N3): the time of deadline enforcement and of a request.

P115 found (D113 tree):

- N1: the enforcement of due deadlines (``_enforce_due``) had no time bound.
  It ran before every retry with Docker's own timeouts (10 s an observe,
  ``grace + 15`` s a stop), also after the retry budget was spent, and a
  request tried the same failing receipts again before each retry. Five
  hanging expired receipts held a victim's stop for 350 s.
- N3: one hanging receipt held a request for 26 s, past P1's client timeout
  (5 s): P1 got no answer, not the reason.

Since D118 (provisional values, decided before B8 with OD-87-10):

- Enforcement takes at most ``DUE_BUDGET_MS`` per tick (or request), each
  receipt at most ``DUE_TRY_MS`` (observe and stop together, under the
  sandbox's ``time_limit``); a receipt is tried at most once per tick or
  request; what does not fit waits for the next tick (new starts refused
  meanwhile), and receipts whose last try failed go after the others. A stop
  cut short keeps counting its grace: the next try asks for what is left of
  it, then for none.
- No enforcement starts once an operation's retry budget is spent.
- Expired receipts are handled by the enforcement only (every deadline stop
  is bounded); the tick's own operations are the observes of the others.
- A request (its tick and its own backend calls) ends within
  ``REQUEST_BUDGET_MS`` (3 s, shorter than P1's 5 s): the tick before it
  stops after ``REQUEST_TICK_MS`` (the rest is the watchdog's), and every
  backend call runs within what is left. P1 gets the reason (a refusal).

Fake sandboxes only (``support.slow_docker``); two tests use real time.
"""

from __future__ import annotations

import itertools
import math
import time
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import ReceiptId, RequestId
from agent_core.types.sandbox import SandboxState, StatusRequest, StopRequest
from agent_core_broker import server as broker_server
from agent_core_broker.server import Broker
from support import broker_world as bw
from support import builders as b
from support.slow_docker import RealClock, SlowSandbox

P1_CLIENT_TIMEOUT_MS = 5_000  # agent_core.adapters.broker_client (timeout_s=5.0)
CYCLE_MS = 1_000  # the watchdog's cycle (serve(): tick_cycle_s=1.0)
HANG_MS = 10_000  # a hanging Docker call: Docker's own timeout
# The bounds D118 sets (P115-N1/N3). A tree without them is measured against
# these values, so a test fails there on its behaviour, not on a missing name.
SPEC = {
    "REQUEST_BUDGET_MS": 3_000,
    "REQUEST_TICK_MS": 1_000,
    "DUE_BUDGET_MS": 3_000,
    "DUE_TRY_MS": 1_000,
    "TICK_BUDGET_MS": 1_500,
}


def _v(name: str) -> int:
    value = getattr(broker_server, name, SPEC[name])
    assert type(value) is int, (name, value)
    assert 0 < value <= SPEC[name], (name, value)
    return value


def _broker(directory: Path, *, real: bool = False) -> tuple[Broker, SlowSandbox, Any]:
    clock: Any = RealClock() if real else bw.ManualMonotonic()
    sandbox = SlowSandbox(clock=clock, real_time=real)
    return bw.make_broker(directory, clock=clock, sandbox=sandbox), sandbox, clock


def _start(broker: Broker, *, deadline_ms: int, grace_ms: int = 100) -> Any:
    request = bw.start_request(program="hang", deadline_ms=deadline_ms, grace_ms=grace_ms)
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


def _hang(sandbox: SlowSandbox, *receipts: ReceiptId) -> None:
    for receipt in receipts:
        sandbox.costs[("observe", receipt)] = HANG_MS
        sandbox.costs[("stop", receipt)] = HANG_MS


def _answer(call: Any) -> str:
    """``answered``, the refusal P1 received, or ``no answer``."""
    try:
        call()
    except SandboxUnavailableError as exc:
        return exc.refusal or "no answer"
    return "answered"


def test_the_provisional_values() -> None:
    s = broker_server
    assert 0 < s.REQUEST_TICK_MS < s.REQUEST_BUDGET_MS <= 3_000 < P1_CLIENT_TIMEOUT_MS
    assert 0 < s.DUE_TRY_MS <= s.DUE_BUDGET_MS <= 3_000
    # a request waits for the lock at most one watchdog tick, then takes its own
    # budget: together shorter than P1's timeout
    assert s.TICK_BUDGET_MS > 0
    assert s.TICK_BUDGET_MS + s.REQUEST_BUDGET_MS < P1_CLIENT_TIMEOUT_MS


# ------------------------------------------------------------------ N1


def test_n1_enforcement_in_a_tick_is_bounded(tmp_path: Path) -> None:
    """Three expired receipts that hang and one slow observe: the tick takes at
    most the observe's first try, its retry budget and the enforcement
    budget (before D118: 73 s of hanging enforcement)."""
    broker, sandbox, clock = _broker(tmp_path)
    slow = _start(broker, deadline_ms=600_000)
    hanging = [_start(broker, deadline_ms=1_000) for _ in range(3)]
    clock.now = max(_due(broker, h.receipt_id) for h in hanging) + 10
    _hang(sandbox, *(h.receipt_id for h in hanging))
    sandbox.costs[("observe", slow.receipt_id)] = HANG_MS
    before = clock.now
    broker.tick()
    took = clock.now - before
    s = broker_server
    assert took <= HANG_MS + s.RETRY_BUDGET_MS + _v("DUE_BUDGET_MS"), took
    assert broker.backend_unhealthy is not None
    broker.close()


def test_n1_every_enforcement_call_runs_under_a_time_limit(tmp_path: Path) -> None:
    broker, sandbox, clock = _broker(tmp_path)
    slow = _start(broker, deadline_ms=600_000)
    hanging = [_start(broker, deadline_ms=1_000, grace_ms=60_000) for _ in range(2)]
    clock.now = max(_due(broker, h.receipt_id) for h in hanging) + 10
    _hang(sandbox, *(h.receipt_id for h in hanging))
    sandbox.costs[("observe", slow.receipt_id)] = HANG_MS
    since = len(sandbox.log)  # past their deadlines from here
    broker.tick()
    _answer(lambda: bw.make_client(broker).status(_status(slow)))
    receipts = {h.receipt_id for h in hanging}
    tried = [limit for _m, r, _at, limit, _g in sandbox.log[since:] if r in receipts]
    assert tried
    assert all(limit is not None and limit <= _v("DUE_TRY_MS") for limit in tried), tried
    broker.close()


@pytest.mark.parametrize(("cost", "retries"), [(400, 2), (800, 1), (HANG_MS, 0)])
def test_n1_no_enforcement_starts_once_the_retry_budget_is_spent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cost: int, retries: int
) -> None:
    """Each retry is preceded by one enforcement and nothing else: once the
    budget (here the watchdog tick's time) is spent the operation ends
    without enforcing (before D118 it enforced, then found the budget
    spent)."""
    broker, sandbox, _clock = _broker(tmp_path)
    slow = _start(broker, deadline_ms=600_000)
    sandbox.costs[("observe", slow.receipt_id)] = cost
    events: list[str] = []
    backend, enforce = broker._backend, broker._enforce_due

    def spy_backend(what: str, call: Any, *args: Any) -> Any:
        events.append("begin")
        try:
            return backend(what, call, *args)
        finally:
            events.append("end")

    def spy_enforce(*args: Any, **kwargs: Any) -> None:
        events.append("enforce")
        enforce(*args, **kwargs)

    monkeypatch.setattr(broker, "_backend", spy_backend)
    monkeypatch.setattr(broker, "_enforce_due", spy_enforce)
    since = len(sandbox.log)
    broker.tick()
    inside = events[events.index("begin") + 1 : events.index("end")]
    tried = len([m for m, r, *_ in sandbox.log[since:] if m == "observe"]) - 1
    assert tried == retries, tried
    assert inside.count("enforce") == retries, (inside, retries)
    broker.close()


@pytest.mark.parametrize("k", [2, 3, 5])
def test_n1_two_or_more_expired_receipts_that_each_wait(tmp_path: Path, k: int) -> None:
    """``k`` expired receipts whose every call hangs (grace 60 s), then a
    victim (expired, accepted last). Each tick's enforcement stays within its
    budget, tries each receipt at most once, and the victim is stopped within
    ``ceil((k + 1) / per_tick)`` ticks (before D118: 85 s per receipt ahead)."""
    broker, sandbox, clock = _broker(tmp_path)
    hanging = [_start(broker, deadline_ms=1_000, grace_ms=60_000) for _ in range(k)]
    victim = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, victim.receipt_id) + 10
    due_at = clock.now
    _hang(sandbox, *(h.receipt_id for h in hanging))
    # a watchdog tick enforces within its own time (TICK_BUDGET_MS) too
    budget = min(_v("DUE_BUDGET_MS"), _v("TICK_BUDGET_MS"))
    per_tick = max(1, budget // _v("DUE_TRY_MS"))
    allowed = math.ceil((k + 1) / per_tick)
    ticks = 0
    while broker.record_state(victim.receipt_id) is not SandboxState.STOPPED:
        ticks += 1
        assert ticks <= allowed, ticks
        since = len(sandbox.log)
        before = clock.now
        broker.tick()
        assert clock.now - before <= budget, clock.now - before
        tried = [r for m, r, *_ in sandbox.log[since:] if m == "observe"]
        assert len(tried) == len(set(tried)), tried  # each receipt once per tick
        clock.now += CYCLE_MS
    stopped_at = sandbox.calls("stop", victim.receipt_id)[-1][0]
    assert stopped_at - due_at <= allowed * (budget + CYCLE_MS)
    assert broker.backend_unhealthy is not None  # the hanging ones remain unenforced
    broker.close()


def test_n1_a_receipt_tried_once_in_a_request_is_skipped(tmp_path: Path) -> None:
    broker, sandbox, clock = _broker(tmp_path)
    slow = _start(broker, deadline_ms=600_000)
    due = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, due.receipt_id) + 10
    sandbox.costs[("observe", slow.receipt_id)] = 300
    sandbox.costs[("stop", due.receipt_id)] = 0  # it cannot be stopped
    since = len(sandbox.log)
    assert _answer(lambda: bw.make_client(broker).status(_status(slow))) == "SANDBOX_FAILURE"
    stops = [
        i
        for i, (m, r, *_) in enumerate(sandbox.log)
        if i >= since and (m, r) == ("stop", due.receipt_id)
    ]
    # one visit: its immediate failures retried back to back, never tried again
    assert 1 <= len(stops) <= broker_server.BACKEND_ATTEMPTS, stops
    assert stops == list(range(stops[0], stops[0] + len(stops))), stops
    broker.close()


def test_n1_a_stop_cut_short_keeps_counting_its_grace(tmp_path: Path) -> None:
    """The daemon's stop waits for the grace; cut short by the time limit, the
    next try asks for what is left of the grace, and once it has passed for
    none (an immediate kill), whatever the daemon did with the first."""
    broker, sandbox, clock = _broker(tmp_path)
    hang = _start(broker, deadline_ms=1_000, grace_ms=5_000)
    clock.now = _due(broker, hang.receipt_id) + 10
    sandbox.costs[("stop", hang.receipt_id)] = HANG_MS
    for _ in range(5):
        broker.tick()
        clock.now += 2_000
    graces = [grace for _at, _limit, grace in sandbox.calls("stop", hang.receipt_id)]
    assert graces[0] == 5_000
    assert all(later <= earlier for earlier, later in itertools.pairwise(graces))
    assert graces[-1] == 0
    sandbox.costs.clear()
    broker.tick()
    assert broker.record_state(hang.receipt_id) is SandboxState.STOPPED
    broker.close()


# ------------------------------------------------------------------ N3


def _status_hanging(broker: Broker, sandbox: SlowSandbox, clock: Any) -> Any:
    hang = _start(broker, deadline_ms=600_000)
    _hang(sandbox, hang.receipt_id)
    return lambda: bw.make_client(broker).status(_status(hang))


def _status_with_expired(k: int) -> Any:
    def case(broker: Broker, sandbox: SlowSandbox, clock: Any) -> Any:
        hanging = [_start(broker, deadline_ms=1_000, grace_ms=60_000) for _ in range(k)]
        clock.now = max(_due(broker, h.receipt_id) for h in hanging) + 10
        _hang(sandbox, *(h.receipt_id for h in hanging))
        return lambda: bw.make_client(broker).status(_status(hanging[0]))

    return case


def _status_with_live_others(k: int) -> Any:
    def case(broker: Broker, sandbox: SlowSandbox, clock: Any) -> Any:
        hanging = [_start(broker, deadline_ms=600_000) for _ in range(k)]
        _hang(sandbox, *(h.receipt_id for h in hanging))
        return lambda: bw.make_client(broker).status(_status(hanging[0]))

    return case


def _stop_with_grace(broker: Broker, sandbox: SlowSandbox, clock: Any) -> Any:
    hang = _start(broker, deadline_ms=600_000, grace_ms=60_000)
    sandbox.costs[("stop", hang.receipt_id)] = 75_000
    request = StopRequest(
        request_id=b.new_id(RequestId),
        attempt_id=hang.attempt_id,
        receipt_id=hang.receipt_id,
        grace_ms=60_000,
    )
    return lambda: bw.make_client(broker).stop(request)


def _start_while_others_hang(broker: Broker, sandbox: SlowSandbox, clock: Any) -> Any:
    hanging = [_start(broker, deadline_ms=600_000) for _ in range(3)]
    _hang(sandbox, *(h.receipt_id for h in hanging))
    request = bw.start_request(program="hang", deadline_ms=60_000)
    return lambda: bw.make_client(broker).start(request)


@pytest.mark.parametrize(
    "case",
    [
        _status_hanging,
        _status_with_expired(1),
        _status_with_expired(5),
        _status_with_live_others(3),
        _stop_with_grace,
        _start_while_others_hang,
    ],
    ids=["status", "status-1-expired", "status-5-expired", "status-3-live", "stop-60s", "start"],
)
def test_n3_a_request_ends_within_its_budget(tmp_path: Path, case: Any) -> None:
    """P115 C6-C8 and more: the request (its tick and its own calls) ends
    within ``REQUEST_BUDGET_MS`` with an answer or a refusal (before D118:
    26 s for one hanging receipt, 1294 s for C7)."""
    broker, sandbox, clock = _broker(tmp_path)
    call = case(broker, sandbox, clock)
    before = clock.now
    outcome = _answer(call)
    assert clock.now - before <= _v("REQUEST_BUDGET_MS"), clock.now - before
    assert outcome != "no answer"
    broker.close()


def test_n3_the_tick_work_that_does_not_fit_is_left_to_the_watchdog(tmp_path: Path) -> None:
    """The tick before a request stops after ``REQUEST_TICK_MS``: the request
    is answered; the receipts it did not reach are the watchdog's next tick."""
    broker, sandbox, clock = _broker(tmp_path)
    hanging = [_start(broker, deadline_ms=600_000) for _ in range(3)]
    healthy = _start(broker, deadline_ms=600_000)
    _hang(sandbox, *(h.receipt_id for h in hanging))
    since = len(sandbox.log)
    before = clock.now
    answer = bw.make_client(broker).status(_status(healthy))
    assert answer.state is SandboxState.RUNNING
    assert clock.now - before <= _v("REQUEST_BUDGET_MS")
    reached = {r for m, r, *_ in sandbox.log[since:] if m == "observe"}
    left = {h.receipt_id for h in hanging} - reached
    assert left  # not every hanging receipt fit in the request's tick
    assert broker.backend_unhealthy is not None  # an incomplete tick clears nothing
    since = len(sandbox.log)
    for _ in left:  # the watchdog: within its own time, one hanging receipt a tick
        broker.tick()
        clock.now += CYCLE_MS
    assert left <= {r for m, r, *_ in sandbox.log[since:] if m == "observe"}
    broker.close()


@pytest.mark.parametrize("expired", [False, True])
def test_n3_real_time_p1_receives_the_reason_within_its_timeout(
    tmp_path: Path, expired: bool
) -> None:
    """Real time, the real P1 client (timeout 5 s): a request about a hanging
    receipt is refused (SANDBOX_FAILURE) within the budget; before D118 P1
    timed out and got no answer.

    D124: the receipts expire only after they hang. Before D124 the expired
    case started them with a 50 ms deadline and hung them after a 100 ms
    sleep; on a busy machine the later START requests took longer than
    50 ms, the tick before one of them stopped the first receipt (its stop
    did not hang yet), and the request was answered instead of refused
    (measured: the receipt STOPPED before the hang, the answer in ~1 s). The
    deadline now outlasts the starts (``setup_ms``), the receipts hang, and
    the test waits until they are due; that they are still live when the
    request is made is asserted (the scenario cannot change silently). The
    property and its bound are unchanged."""
    broker, sandbox, _clock = _broker(tmp_path, real=True)
    setup_ms = 2_000  # far longer than the three starts (~0.05 s measured under load)
    deadline = setup_ms if expired else 600_000
    hang = _start(broker, deadline_ms=deadline, grace_ms=60_000)
    others = [
        _start(broker, deadline_ms=setup_ms, grace_ms=60_000) for _ in range(2 if expired else 0)
    ]
    _hang(sandbox, hang.receipt_id, *(o.receipt_id for o in others))
    receipts = [hang.receipt_id, *(o.receipt_id for o in others)]
    if expired:  # due now (the real clock, as the broker's)
        time.sleep(
            max(0, max(_due(broker, r) for r in receipts) + 10 - RealClock().monotonic_ms()) / 1000
        )
    else:
        time.sleep(0.1)
    # the scenario: every receipt is still live (none stopped before it hung)
    states = {(broker.record_latest(r) or {}).get("state") for r in receipts}
    assert states == {SandboxState.ACCEPTED.value}, states
    began = time.monotonic()
    outcome = _answer(lambda: bw.make_client(broker).status(_status(hang)))
    took = time.monotonic() - began
    assert outcome == "SANDBOX_FAILURE"
    assert took <= _v("REQUEST_BUDGET_MS") / 1000 + 0.5, took
    broker.close()


@pytest.mark.parametrize("k", [1, 3, 5])
@pytest.mark.parametrize("expired", [False, True])
def test_n3_a_watchdog_tick_ends_within_its_budget(tmp_path: Path, k: int, expired: bool) -> None:
    """The watchdog's tick holds the lock: it ends within ``TICK_BUDGET_MS``
    whatever hangs (before: C1 13 s, C4 65 s), so a request waits for it at
    most that long."""
    broker, sandbox, clock = _broker(tmp_path)
    hanging = [_start(broker, deadline_ms=1_000 if expired else 600_000) for _ in range(k)]
    if expired:
        clock.now = _due(broker, hanging[-1].receipt_id) + 10
    _hang(sandbox, *(h.receipt_id for h in hanging))
    for _ in range(3):
        before = clock.now
        broker.tick()
        assert clock.now - before <= _v("TICK_BUDGET_MS"), clock.now - before
        clock.now += CYCLE_MS
    assert broker.backend_unhealthy is not None
    broker.close()


def test_n3_a_hanging_receipt_cannot_keep_the_others_unobserved(tmp_path: Path) -> None:
    """Live receipts whose observe failed go after the others in the next
    tick: a healthy one behind two hanging ones is observed within three
    ticks (and its end is seen)."""
    broker, sandbox, clock = _broker(tmp_path)
    hanging = [_start(broker, deadline_ms=300_000) for _ in range(2)]
    healthy = _start(broker, deadline_ms=600_000)  # the least urgent
    _hang(sandbox, *(h.receipt_id for h in hanging))
    since = len(sandbox.log)
    for _ in range(3):
        broker.tick()
        clock.now += CYCLE_MS
    observed = [r for m, r, *_ in sandbox.log[since:] if m == "observe"]
    assert healthy.receipt_id in observed, observed
    broker.close()


def test_n3_p1_is_answered_within_its_timeout_while_the_watchdog_ticks(tmp_path: Path) -> None:
    """Real time, the real watchdog and the real P1 client (timeout 5 s): live
    receipts whose observes hang hold the watchdog's tick (and its lock);
    every request is still answered before P1's timeout. Before: the
    watchdog held the lock for 2 x 6 s and P1 got no answer."""
    broker, sandbox, _clock = _broker(tmp_path, real=True)
    hanging = [_start(broker, deadline_ms=600_000) for _ in range(2)]
    asked = _start(broker, deadline_ms=600_000)
    for h in hanging:
        sandbox.costs[("observe", h.receipt_id)] = 6_000
    watchdog = broker.start_watchdog(0.05)
    try:
        took: list[float] = []
        for _ in range(3):
            time.sleep(0.4)
            began = time.monotonic()
            outcome = _answer(lambda: bw.make_client(broker).status(_status(asked)))
            took.append(time.monotonic() - began)
            assert outcome in ("answered", "SANDBOX_FAILURE"), (outcome, took)
        assert max(took) < (_v("TICK_BUDGET_MS") + _v("REQUEST_BUDGET_MS")) / 1000 + 0.3, took
    finally:
        watchdog.stop()
    broker.close()


def test_n1_an_expired_receipt_whose_observe_hangs_is_still_stopped(tmp_path: Path) -> None:
    """The closed side within the receipt's own time: the observe may take at
    most half of it, so the stop that follows a failed observe still has time
    (before: the observe took all of it, the stop none, tick after tick)."""
    broker, sandbox, clock = _broker(tmp_path)
    due = _start(broker, deadline_ms=1_000, grace_ms=0)
    clock.now = _due(broker, due.receipt_id) + 10
    sandbox.costs[("observe", due.receipt_id)] = HANG_MS
    broker.tick()
    assert broker.record_state(due.receipt_id) is SandboxState.STOPPED
    delay = sandbox.calls("stop", due.receipt_id)[0][0] - _due(broker, due.receipt_id)
    assert delay <= _v("DUE_TRY_MS"), delay
    broker.close()


# ------------------------------------------------------------------ the gaps of the N mutants


def test_n1_one_tick_tries_as_many_receipts_as_the_enforcement_budget_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the enforcement budget bounding the tick (its own time is not):
    five hanging expired receipts, each given ``DUE_TRY_MS``; exactly
    ``DUE_BUDGET_MS // DUE_TRY_MS`` are tried and the rest deferred."""
    monkeypatch.setattr(broker_server, "TICK_BUDGET_MS", 600_000)
    broker, sandbox, clock = _broker(tmp_path)
    hanging = [_start(broker, deadline_ms=1_000, grace_ms=60_000) for _ in range(5)]
    clock.now = max(_due(broker, h.receipt_id) for h in hanging) + 10
    _hang(sandbox, *(h.receipt_id for h in hanging))
    since = len(sandbox.log)
    before = clock.now
    broker.tick()
    assert clock.now - before <= _v("DUE_BUDGET_MS"), clock.now - before
    tried = {r for m, r, *_ in sandbox.log[since:] if m == "observe"}
    assert len(tried) == _v("DUE_BUDGET_MS") // _v("DUE_TRY_MS"), tried
    assert any("deferred to the next tick" in e for e in broker.backend_errors)
    broker.close()


def test_n1_a_deferral_in_a_request_keeps_new_starts_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everything tried succeeded, but an expired receipt was deferred (the
    enforcement before the request's own retry ran out of budget): new starts
    are refused until a tick enforces it (``backend_unhealthy`` names it)."""
    monkeypatch.setattr(broker_server, "DUE_BUDGET_MS", 400)
    broker, sandbox, clock = _broker(tmp_path)
    asked = _start(broker, deadline_ms=600_000)
    first = _start(broker, deadline_ms=1_000)
    second = _start(broker, deadline_ms=1_000)
    clock.now = _due(broker, second.receipt_id) - 50  # due during the request
    # the request's tick observes it; its own observe fails once (100 ms), then succeeds
    sandbox.script[("observe", asked.receipt_id)] = [(True, 0), (False, 100), (True, 0)]
    sandbox.script[("stop", first.receipt_id)] = [(True, 400)]  # the whole budget
    sandbox.script[("stop", second.receipt_id)] = [(True, 400)]
    assert broker.backend_unhealthy is None
    answer = bw.make_client(broker).status(_status(asked))
    assert answer.state is SandboxState.RUNNING
    stopped = [broker.record_state(r.receipt_id) is SandboxState.STOPPED for r in (first, second)]
    assert sorted(stopped) == [False, True], stopped  # one stopped, one deferred
    assert "deferred" in str(broker.backend_unhealthy), broker.backend_unhealthy
    broker.close()


def test_n1_an_unreadable_deadline_is_due(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """D116: the closed side. A live receipt whose deadline cannot be read is
    stopped by the enforcement (and the failure recorded)."""
    broker, _sandbox, _clock = _broker(tmp_path)
    unreadable = _start(broker, deadline_ms=600_000)
    other = _start(broker, deadline_ms=600_000)
    real = broker._left_ms

    def left_ms(entry: Any, now: int, boot: Any) -> int | None:
        if entry["receipt_id"] == str(unreadable.receipt_id):
            raise ValueError("an unreadable deadline")
        return real(entry, now, boot)

    monkeypatch.setattr(broker, "_left_ms", left_ms)
    broker.tick()
    assert broker.record_state(unreadable.receipt_id) is SandboxState.STOPPED
    assert broker.record_state(other.receipt_id) is not SandboxState.STOPPED
    assert broker.backend_unhealthy is not None
    broker.close()


def test_n1_a_receipt_that_falls_due_during_the_tick_is_stopped_when_reached(
    tmp_path: Path,
) -> None:
    """The tick reaches an execution that fell due while it ran: it is stopped
    then (bounded enforcement), not observed and left for the end of the tick
    behind the others' observes."""
    broker, sandbox, clock = _broker(tmp_path)
    slow_first = _start(broker, deadline_ms=1_000)
    falls_due = _start(broker, deadline_ms=1_100)
    slow_last = _start(broker, deadline_ms=600_000)
    clock.now = _due(broker, slow_first.receipt_id) - 300
    sandbox.script[("observe", slow_first.receipt_id)] = [(True, 600)]
    sandbox.script[("observe", slow_last.receipt_id)] = [(True, 600)]
    began = clock.now
    broker.tick()
    assert broker.record_state(falls_due.receipt_id) is SandboxState.STOPPED
    stopped_at = sandbox.calls("stop", falls_due.receipt_id)[0][0]
    assert stopped_at - began <= 600, stopped_at - began  # before slow_last's observe
    broker.close()


def test_n3_the_receipts_a_request_tick_did_not_reach_are_not_failures(tmp_path: Path) -> None:
    """The tick before a request stops at its cap: the receipts it did not
    reach are not recorded as failed (they are the watchdog's)."""
    broker, sandbox, _clock = _broker(tmp_path)
    slow = [_start(broker, deadline_ms=400_000 + n) for n in range(3)]
    asked = _start(broker, deadline_ms=500_000)
    for s in slow:
        sandbox.script[("observe", s.receipt_id)] = [(True, 600)]
    since = len(sandbox.log)
    answer = bw.make_client(broker).status(_status(asked))
    assert answer.state is SandboxState.RUNNING
    reached = {r for m, r, *_ in sandbox.log[since:] if m == "observe"}
    unreached = {s.receipt_id for s in slow} - reached
    assert unreached
    for receipt in unreached:
        assert not [e for e in broker.backend_errors if str(receipt) in e], receipt
        assert str(receipt) not in (broker.backend_unhealthy or "")
    broker.close()


def test_n3_an_incomplete_request_tick_keeps_an_earlier_failure(tmp_path: Path) -> None:
    """A watchdog tick found a hanging receipt; the next request's tick
    reaches only healthy receipts before its cap: it cannot clear the
    failure (new starts stay refused)."""
    broker, sandbox, _clock = _broker(tmp_path)
    hanging = _start(broker, deadline_ms=600_000)
    healthy = [_start(broker, deadline_ms=400_000 + n) for n in range(2)]
    _hang(sandbox, hanging.receipt_id)
    broker.tick()
    assert broker.backend_unhealthy is not None
    for h in healthy:  # together exactly the request tick's time
        sandbox.script[("observe", h.receipt_id)] = [(True, _v("REQUEST_TICK_MS") // 2)]
    since = len(sandbox.log)
    answer = bw.make_client(broker).status(_status(healthy[0]))
    assert answer.state is SandboxState.RUNNING
    assert hanging.receipt_id not in {r for m, r, *_ in sandbox.log[since:] if m == "observe"}
    assert broker.backend_unhealthy is not None
    broker.close()


def test_n1_an_expired_receipt_whose_observe_failed_is_enforced_at_the_start(
    tmp_path: Path,
) -> None:
    """Receipts whose last observe failed go after the others in the tick's
    loop; one of them that is past its deadline is still stopped at the
    start of the tick (the enforcement first), not after the others'
    observes (a request's tick could end before reaching it)."""
    broker, sandbox, clock = _broker(tmp_path)
    failed = _start(broker, deadline_ms=5_000)
    live = [_start(broker, deadline_ms=400_000 + n) for n in range(2)]
    sandbox.costs[("observe", failed.receipt_id)] = 0  # its observe fails at once
    broker.tick()
    assert broker.record_state(failed.receipt_id) is not SandboxState.STOPPED
    clock.now = _due(broker, failed.receipt_id) + 10
    for h in live:
        sandbox.script[("observe", h.receipt_id)] = [(True, 600)]
    since = len(sandbox.log)
    answer = bw.make_client(broker).status(_status(live[0]))
    assert answer.state is SandboxState.RUNNING
    assert broker.record_state(failed.receipt_id) is SandboxState.STOPPED
    stopped_at = sandbox.calls("stop", failed.receipt_id)[0][0]
    observed = [
        at for m, r, at, *_ in sandbox.log[since:] if m == "observe" and r != failed.receipt_id
    ]
    assert observed
    assert stopped_at <= min(observed), (stopped_at, observed)
    broker.close()
