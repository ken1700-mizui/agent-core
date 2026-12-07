"""D121 (D120 decision 1): the Deadline Supervisor's calls on the START path
are under ``REQUEST_BUDGET_MS``.

Before D121 (A ``51b5fa9``) the five calls a START makes to the supervisor
(``status``, ``reserve``, ``register``, ``confirm_start``, ``started``) were
bounded only by the supervisor client's socket timeout (5 s for each socket
operation, none for the call as a whole): a supervisor that stopped
answering held the request past ``REQUEST_BUDGET_MS`` and P1 (timeout 5 s)
received no reason.

Since D121 each call runs within min(5 s, what is left of the request) (the
client's ``time_limit``), as a whole, and none starts once nothing is left.

The supervisor here is the real ``SupervisorServer`` and ``SupervisorClient``
over a real AF_UNIX socket, with one kind of request left unanswered; the
sandbox is a fake (``support.slow_docker``).
"""

from __future__ import annotations

import contextlib
import os
import socket
import struct
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.errors import SandboxUnavailableError
from agent_core_broker import server as broker_server
from agent_core_broker.server import Broker
from agent_core_supervisor import client as ds_client
from agent_core_supervisor.client import DsUnavailableError, SupervisorClient, unix_connector
from agent_core_supervisor.ipc import REQUEST, open_sealed, read_payload
from agent_core_supervisor.server import SupervisorServer
from support import broker_world as bw
from support.slow_docker import RealClock, SlowSandbox

P1_CLIENT_TIMEOUT_S = 5.0  # agent_core.adapters.broker_client (timeout_s=5.0)
DS_KEY = b"d121-synthetic-ds-key-for-tests-only"
SLACK_S = 0.75  # the rest of the request (record, tick, answer) on a loaded runner
START_CALLS = ("status", "reserve", "register", "confirm_start", "started")


class _HangingDs:
    """The real supervisor server behind a socket pair (the unit tests refuse
    bind and connect), except that requests of ``hang`` get no answer (the
    connection stays open until the test ends)."""

    def __init__(self, served: SupervisorServer, hang: str | None) -> None:
        self._served = served
        self.hang = hang
        self.kinds: list[str] = []
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def connector(self) -> socket.socket:
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        ours.settimeout(5.0)  # unix_connector's own timeout (each operation before D121)
        thread = threading.Thread(target=self._one, args=(theirs,), daemon=True)
        thread.start()
        self._threads.append(thread)
        return ours

    def _one(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(10)
            try:
                raw = read_payload(conn)
                kind = str(open_sealed(DS_KEY, REQUEST, raw).get("kind"))
                self.kinds.append(kind)
                if kind == self.hang:
                    self._stop.wait(30)  # never answered while the test runs
                    return
                conn.sendall(self._served.handle(raw, os.getuid()))
            except (OSError, ValueError):
                return

    def close(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(5)


@contextlib.contextmanager
def _world(directory: Path, hang: str | None) -> Iterator[tuple[Broker, SlowSandbox, _HangingDs]]:
    clock: Any = RealClock()
    sandbox = SlowSandbox(clock=clock, real_time=True)
    broker = bw.make_broker(directory, clock=clock, sandbox=sandbox)
    served = SupervisorServer(broker.ds, key=DS_KEY, p2_uid=os.getuid())  # type: ignore[attr-defined]
    ds = _HangingDs(served, hang)
    broker._supervisor = SupervisorClient(  # the real client, over a real socket
        connector=ds.connector, key=DS_KEY, ds_uid=os.getuid()
    )
    try:
        yield broker, sandbox, ds
    finally:
        ds.close()
        broker.close()


def _answer(call: Any) -> str:
    """``answered``, the refusal P1 received, or ``no answer``."""
    try:
        call()
    except SandboxUnavailableError as exc:
        return exc.refusal or "no answer"
    return "answered"


def test_the_real_supervisor_socket_answers_a_start(tmp_path: Path) -> None:
    """The control: nothing hangs, the START goes through all five calls."""
    with _world(tmp_path, None) as (broker, _sandbox, ds):
        request = bw.start_request(program="hang", deadline_ms=60_000)
        assert _answer(lambda: bw.make_client(broker).start(request)) == "answered"
        assert [k for k in ds.kinds if k in START_CALLS] == list(START_CALLS)


@pytest.mark.parametrize(
    ("hang", "refusal"),
    [
        ("status", "DEADLINE_UNAVAILABLE"),
        ("reserve", "DEADLINE_UNAVAILABLE"),
        ("register", "DEADLINE_UNAVAILABLE"),
        ("confirm_start", "DEADLINE_UNAVAILABLE"),
        # after the acceptance: recorded (supervisor_report), and the request's
        # time is then spent, so the observation after it is SANDBOX_FAILURE
        ("started", "SANDBOX_FAILURE"),
    ],
)
def test_p1_receives_the_reason_within_the_budget_when_the_supervisor_hangs(
    tmp_path: Path, hang: str, refusal: str
) -> None:
    """Real time, the real P1 client (timeout 5 s), the real supervisor
    client: the supervisor never answers ``hang``; P1 receives the refusal
    within REQUEST_BUDGET_MS (before D121: no answer within 5 s)."""
    with _world(tmp_path, hang) as (broker, sandbox, ds):
        request = bw.start_request(program="hang", deadline_ms=60_000)
        began = time.monotonic()
        outcome = _answer(lambda: bw.make_client(broker).start(request))
        took = time.monotonic() - began
        assert hang in ds.kinds, ds.kinds
        assert took < broker_server.REQUEST_BUDGET_MS / 1000 + SLACK_S, took
        assert took < P1_CLIENT_TIMEOUT_S, took
        assert outcome == refusal, (outcome, took)
        entry = broker.record_latest(request.receipt_id)
        if hang == "started":
            assert entry is not None
            assert entry.get("supervisor_report") == "DsUnavailableError", entry
        else:
            assert entry is None  # not run: nothing accepted
            assert sandbox.runs == {}  # nothing started
            # P119 #1 (D121): a created container is discarded within what is
            # left of the request, or, when nothing is left, by the watchdog
            left = set(sandbox.created)
            assert left == set(broker.discards_left), (left, broker.discards_left)
            broker.tick()
            assert sandbox.created == {}
            assert broker.discards_left == frozenset()


class _Recording:
    """A port around the in-process supervisor that keeps every
    ``time_limit`` it is given, and lets each call take ``cost_ms`` of the
    broker's (manual) clock."""

    def __init__(self, ds: Any, clock: Any, cost_ms: int) -> None:
        self._ds, self._clock, self._cost = ds, clock, cost_ms
        self.limits: list[tuple[str, int, float]] = []  # (kind, at_ms, seconds)
        self._pending: float | None = None

    @contextlib.contextmanager
    def time_limit(self, seconds: float) -> Iterator[None]:
        self._pending = seconds
        try:
            yield
        finally:
            self._pending = None

    def __getattr__(self, name: str) -> Any:
        real = getattr(self._ds, name)
        if name not in START_CALLS:
            return real

        def call(*args: Any) -> Any:
            assert self._pending is not None, f"{name} ran outside a time_limit"
            self.limits.append((name, self._clock.now, self._pending))
            self._clock.now += self._cost
            return real(*args)

        return call


def test_every_supervisor_call_runs_within_what_is_left_of_the_request(tmp_path: Path) -> None:
    """Each of the five calls gets a time limit of what is left of the
    request (the earlier calls' time counted), never the whole budget again."""
    clock = bw.ManualMonotonic()
    sandbox = SlowSandbox(clock=clock)
    broker = bw.make_broker(tmp_path, clock=clock, sandbox=sandbox)
    port = _Recording(broker.ds, clock, cost_ms=400)  # type: ignore[attr-defined]
    broker._supervisor = port
    request = bw.start_request(program="hang", deadline_ms=60_000)
    began = clock.now
    assert _answer(lambda: bw.make_client(broker).start(request)) == "answered"
    assert [kind for kind, _at, _s in port.limits] == list(START_CALLS)
    for kind, at, seconds in port.limits:
        left_ms = broker_server.REQUEST_BUDGET_MS - (at - began)
        assert 0 < seconds * 1000 <= left_ms, (kind, at - began, seconds)
    broker.close()


@pytest.mark.parametrize("spent_by", ["status", "reserve", "create", "register"])
def test_no_supervisor_call_starts_once_the_request_time_is_spent(
    tmp_path: Path, spent_by: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The request's time is spent by ``spent_by``: no later supervisor call
    starts, and the refusal is "not run" (DEADLINE_UNAVAILABLE)."""
    clock = bw.ManualMonotonic()
    sandbox = SlowSandbox(clock=clock)
    broker = bw.make_broker(tmp_path, clock=clock, sandbox=sandbox)
    ds: Any = broker.ds  # type: ignore[attr-defined]
    called: list[str] = []
    for kind in START_CALLS:
        real = getattr(ds, kind)

        def wrapped(*args: Any, _kind: str = kind, _real: Any = real) -> Any:
            called.append(_kind)
            if _kind == spent_by:
                clock.now += broker_server.REQUEST_BUDGET_MS  # answered late
            return _real(*args)

        monkeypatch.setattr(ds, kind, wrapped)
    if spent_by == "create":
        real_call = sandbox._call

        def slow(method: str, receipt: Any, grace_ms: int | None = None) -> None:
            if method == "create":
                clock.now += broker_server.REQUEST_BUDGET_MS
            real_call(method, receipt, grace_ms)

        sandbox._call = slow  # type: ignore[method-assign]
    request = bw.start_request(program="hang", deadline_ms=60_000)
    outcome = _answer(lambda: bw.make_client(broker).start(request))
    assert outcome == "DEADLINE_UNAVAILABLE"
    order = list(START_CALLS)
    stop = order.index(spent_by) + 1 if spent_by in order else order.index("register")
    assert called == order[:stop], called
    assert broker.record_latest(request.receipt_id) is None
    broker.close()


# ------------------------------------------------------------------ the client itself


class _Dripping:
    """A supervisor that answers one byte at a time, forever: each receive
    gets something, so no single socket timeout ever ends the call."""

    def __init__(self, gap_s: float) -> None:
        self._gap = gap_s
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def connector(self) -> socket.socket:
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        ours.settimeout(5.0)  # unix_connector's own timeout (each operation)
        thread = threading.Thread(target=self._drip, args=(theirs,), daemon=True)
        thread.start()
        self._threads.append(thread)
        return ours

    def _drip(self, conn: socket.socket) -> None:
        with conn:
            try:
                read_payload(conn)
                for byte in struct.pack(">I", 60_000) + b"x" * 60_000:
                    if self._stop.wait(self._gap):
                        return
                    conn.sendall(bytes([byte]))
            except (OSError, ValueError):
                return

    def close(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(5)


def _bounded_call(call: Any, *, wait_s: float) -> tuple[str, float]:
    """Run ``call`` in a thread; ``(outcome, seconds)``, or ``("still running",
    wait_s)`` when it has not ended after ``wait_s``."""
    out: list[str] = []
    began = time.monotonic()

    def run() -> None:
        try:
            call()
            out.append("answered")
        except DsUnavailableError as exc:
            out.append(f"unavailable: {exc}")

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(wait_s)
    if thread.is_alive():
        return "still running", wait_s
    return out[0], time.monotonic() - began


def test_a_call_ends_within_its_own_bound_as_a_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A supervisor that drips its answer: the call ends within the client's
    own bound (``CALL_TIMEOUT_S``, here 0.6 s) as a whole (before D121 each
    receive had its own 5 s, and the call no bound)."""
    monkeypatch.setattr(ds_client, "CALL_TIMEOUT_S", 0.6, raising=False)
    drip = _Dripping(gap_s=0.1)
    client = SupervisorClient(connector=drip.connector, key=DS_KEY, ds_uid=os.getuid())
    try:
        outcome, took = _bounded_call(client.status, wait_s=3.0)
    finally:
        drip.close()
    assert outcome.startswith("unavailable"), outcome
    assert took < 0.6 + SLACK_S, took


def test_time_limit_cuts_the_call_to_what_is_left(tmp_path: Path) -> None:
    """Under ``time_limit(0.3)`` a call to a supervisor that drips ends
    within 0.3 s (and the client's own bound, 5 s, is not given again)."""
    drip = _Dripping(gap_s=0.05)
    client = SupervisorClient(connector=drip.connector, key=DS_KEY, ds_uid=os.getuid())

    def limited() -> None:
        with client.time_limit(0.3):
            client.status()

    try:
        outcome, took = _bounded_call(limited, wait_s=3.0)
    finally:
        drip.close()
    assert outcome.startswith("unavailable"), outcome
    assert took < 0.3 + SLACK_S, took


def test_no_call_starts_once_the_time_limit_is_spent(tmp_path: Path) -> None:
    """``time_limit(0)``: the call does not connect at all."""
    connected: list[bool] = []

    def connector() -> socket.socket:
        connected.append(True)
        raise AssertionError("connected after the time limit was spent")

    client = SupervisorClient(connector=connector, key=DS_KEY, ds_uid=os.getuid())
    with client.time_limit(0), pytest.raises(DsUnavailableError, match="spent"):
        client.status()
    assert connected == []


def test_nested_time_limits_keep_the_earlier_end(tmp_path: Path) -> None:
    """An inner, longer limit does not extend the outer one."""
    drip = _Dripping(gap_s=0.05)
    client = SupervisorClient(connector=drip.connector, key=DS_KEY, ds_uid=os.getuid())

    def nested() -> None:
        with client.time_limit(0.3), client.time_limit(30):
            client.status()

    try:
        outcome, took = _bounded_call(nested, wait_s=3.0)
    finally:
        drip.close()
    assert outcome.startswith("unavailable"), outcome
    assert took < 0.3 + SLACK_S, took


@pytest.mark.parametrize(("limit", "expected"), [(None, 5.0), (30.0, 5.0), (0.4, 0.4)])
def test_the_connect_keeps_to_the_end_of_the_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: float | None, expected: float
) -> None:
    """``unix_connector``'s connect runs within min(its own timeout, what is
    left of the call) (the unit tests refuse connect: it is recorded)."""
    timeouts: list[float | None] = []

    def record(sock: socket.socket, _address: Any) -> None:
        timeouts.append(sock.gettimeout())
        raise ConnectionRefusedError("recorded")

    monkeypatch.setattr(socket.socket, "connect", record)
    client = SupervisorClient(
        connector=unix_connector(tmp_path / "ds.sock"), key=DS_KEY, ds_uid=os.getuid()
    )
    with contextlib.ExitStack() as stack:
        if limit is not None:
            stack.enter_context(client.time_limit(limit))
        with pytest.raises(DsUnavailableError, match="recorded"):
            client.status()
    assert len(timeouts) == 1
    assert timeouts[0] is not None
    assert expected - 0.2 < timeouts[0] <= expected, timeouts


def test_a_send_that_cannot_go_ends_within_the_call(tmp_path: Path) -> None:
    """The supervisor reads nothing and the socket's buffer is full: the
    send of the call ends within what is left of the call, not within the
    socket's own timeout (5 s, as ``unix_connector`` sets it)."""
    ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        ours.setblocking(False)
        with contextlib.suppress(BlockingIOError):
            while True:  # fill the buffer: nothing is read on the other side
                ours.send(b"x" * 65_536)
        ours.settimeout(5.0)
        bounded = ds_client._Bounded(ours, time.monotonic() + 0.3)
        out: list[str] = []

        def send() -> None:
            try:
                bounded.sendall(b"y" * 65_536)
                out.append("sent")
            except TimeoutError:
                out.append("timed out")

        began = time.monotonic()
        thread = threading.Thread(target=send, daemon=True)
        thread.start()
        thread.join(3.0)
        took = time.monotonic() - began
        assert not thread.is_alive(), "the send did not end"
        assert out == ["timed out"], out
        assert took < 0.3 + SLACK_S, took
    finally:
        ours.close()
        theirs.close()
