"""D112 (W-C6c): C02 findings T11-F1, C2-N1, T11-F5 and T23-F1 in the P2 broker,
corrected before E-6. Fake sandbox only (no Docker, no process); the Docker
errors are the ``DockerError`` the real ``DockerSandbox`` raises on a timeout or
an unexpected answer (C02 drove them through the real code over a fake
transport). Connections are socket pairs to ``serve_connection`` (the test guard refuses
AF_UNIX bind and connect).

- T11-F1 / C2-N1: a transient backend error (Docker timeout, 404) in observe,
  stop or reap -- in the watchdog's tick or while answering STATUS, STOP,
  COLLECT or REAP -- silently killed the watchdog thread or ended ``serve()``.
  Now each backend call is retried a bounded number of times; a failure that
  remains is recorded (``backend_errors``), answered as SANDBOX_FAILURE, and,
  while the tick cannot enforce deadlines, new starts are refused before
  acceptance (DEADLINE_UNAVAILABLE). The watchdog and ``serve()`` stay alive.
- T11-F5: a COLLECT reply within P2's own output limits could exceed the 64 KiB
  frame; the uncaught error crashed P2. Now a reply too large for the frame is
  detected before it is sent and answered as SANDBOX_FAILURE.
- T23-F1: a request whose ``mac`` held non-ASCII text made ``_verify`` raise
  TypeError, which ended ``serve()`` (the sender needs only the P1 UID). Now a
  MAC that is not 64 lowercase hex digits is an authentication failure; the
  same in the Deadline Supervisor's IPC (same class).
- Any other per-connection error is recorded and the connection dropped (no
  answer: P1 asks with STATUS); ``serve()`` continues.
"""

from __future__ import annotations

import contextlib
import json
import socket
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_core.types import broker_ipc as ipc
from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import RequestId
from agent_core.types.sandbox import (
    CollectRequest,
    ReapRequest,
    SandboxState,
    StatusRequest,
    StopRequest,
)
from agent_core.types.sandbox_io import DEFAULT_LIMITS, OutputFile, check_limits
from agent_core_broker.docker_api import DockerError
from agent_core_broker.fake import FakeSandbox
from agent_core_broker.server import Broker
from agent_core_supervisor import ipc as ds_ipc
from agent_core_supervisor.server import SupervisorServer
from support import broker_world as bw
from support import builders as b
from support import supervisor_world as dsw

_TOOL = 4  # a sys.monitoring tool id not used by pytest here
TIMEOUT = DockerError("the Docker daemon is not reachable: TimeoutError")
NOT_FOUND = DockerError("Docker GET /containers/" + "f" * 64 + "/json answered 404", 404)


def _unhealthy(broker: Broker) -> str | None:
    """The broker's health mark, read fresh (not narrowed across calls)."""
    return broker.backend_unhealthy


class FlakySandbox(FakeSandbox):
    """The fake sandbox; ``arm(method, n, exc)`` makes the next ``n`` calls of
    ``observe``, ``stop`` or ``reap`` raise ``exc`` (what DockerSandbox raises)."""

    @property
    def calls(self) -> dict[str, int]:
        """How many times each armed method was called."""
        calls: dict[str, int] = self.__dict__.setdefault("calls", {})
        return calls

    def arm(self, method: str, times: int, exc: Exception = TIMEOUT) -> None:
        self.__dict__.setdefault("_fail", {})[method] = [times, exc]

    def _maybe_fail(self, method: str) -> None:
        self.calls[method] = self.calls.get(method, 0) + 1
        armed = self.__dict__.get("_fail", {}).get(method)
        if armed and armed[0] > 0:
            armed[0] -= 1
            raise armed[1]

    def observe(self, receipt_id: Any) -> Any:
        self._maybe_fail("observe")
        return super().observe(receipt_id)

    def stop(self, receipt_id: Any, grace_ms: int) -> bool:
        self._maybe_fail("stop")
        return super().stop(receipt_id, grace_ms)

    def reap(self, receipt_id: Any) -> None:
        self._maybe_fail("reap")
        super().reap(receipt_id)


class Peer:
    """P1's connections to ``serve_connection``: what ``serve()`` runs for each
    accepted connection, with no handler around it (its loop catches only the
    accept timeout), so ``serve()`` continues exactly when this returns. The
    test guard refuses AF_UNIX bind and connect; socket pairs are allowed.
    ``raised``: what escaped (before D112 it ended ``serve()``)."""

    def __init__(self, broker: Broker) -> None:
        self.broker = broker
        self.raised: list[BaseException] = []
        self._threads: list[threading.Thread] = []

    def connect(self) -> socket.socket:
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        thread = threading.Thread(target=self._serve, args=(theirs,), daemon=True)
        thread.start()
        self._threads.append(thread)
        return ours

    def _serve(self, sock: socket.socket) -> None:
        try:
            self.broker.serve_connection(sock)
        except BaseException as exc:  # noqa: BLE001 (what the test checks)
            self.raised.append(exc)

    def alive(self) -> bool:
        for thread in self._threads:
            thread.join(5)
        return not self.raised

    def raw(self, payload: bytes) -> bytes:
        with self.connect() as sock:
            sock.settimeout(5)
            sock.sendall(payload)
            return ipc.read_frame(sock)


@contextlib.contextmanager
def _raise_once_at_start(function: Any, error: BaseException) -> Iterator[None]:
    """Injection with sys.monitoring: ``error`` is raised once, when
    ``function`` starts (in whichever thread runs it); the code is unchanged."""
    monitoring = sys.monitoring
    code = function.__code__
    state = {"raised": False}

    def at_start(_code: Any, _offset: int) -> None:
        if not state["raised"]:
            state["raised"] = True
            raise error

    monitoring.use_tool_id(_TOOL, "d112-injection")
    try:
        monitoring.register_callback(_TOOL, monitoring.events.PY_START, at_start)
        monitoring.set_local_events(_TOOL, code, monitoring.events.PY_START)
        yield
    finally:
        monitoring.set_local_events(_TOOL, code, 0)
        monitoring.register_callback(_TOOL, monitoring.events.PY_START, None)
        monitoring.free_tool_id(_TOOL)
    assert state["raised"], "the injection point was never reached"


@contextlib.contextmanager
def serving(broker: Broker) -> Iterator[Peer]:
    try:
        yield Peer(broker)
    finally:
        broker.close()


def _flaky_broker(directory: Path, **kw: Any) -> tuple[Broker, FlakySandbox, bw.ManualMonotonic]:
    clock = bw.ManualMonotonic()
    sandbox = FlakySandbox()
    sandbox.arm("observe", 0)
    return bw.make_broker(directory, clock=clock, sandbox=sandbox, **kw), sandbox, clock


def _status(req: Any) -> StatusRequest:
    return StatusRequest(
        request_id=b.new_id(RequestId), attempt_id=req.attempt_id, receipt_id=req.receipt_id
    )


def _refusal(call: Any) -> str | None:
    with pytest.raises(SandboxUnavailableError) as caught:
        call()
    return caught.value.refusal


# ------------------------------------------------------------------ T11-F1: the watchdog tick


@pytest.mark.parametrize("exc", [TIMEOUT, NOT_FOUND, TimeoutError("timed out")])
def test_t11_f1_one_transient_observe_error_in_the_tick_is_retried(
    tmp_path: Path, exc: Exception
) -> None:
    broker, sandbox, clock = _flaky_broker(tmp_path)
    hang = bw.start_request(program="hang", deadline_ms=1_000)
    bw.make_client(broker).start(hang)
    clock.now += 2_000  # past the deadline
    sandbox.arm("observe", 1, exc)
    broker.tick()  # did raise DockerError (the watchdog thread then died silently)
    assert broker.record_state(hang.receipt_id) is SandboxState.STOPPED
    assert sandbox.containers[hang.receipt_id].state is SandboxState.STOPPED
    assert len(broker.backend_errors) == 1
    assert "observe" in broker.backend_errors[0]
    assert broker.backend_unhealthy is None  # the retry succeeded: starts stay open
    broker.close()


def test_t11_f1_one_transient_stop_error_in_the_tick_is_retried(tmp_path: Path) -> None:
    broker, sandbox, clock = _flaky_broker(tmp_path)
    hang = bw.start_request(program="hang", deadline_ms=1_000)
    bw.make_client(broker).start(hang)
    clock.now += 2_000
    sandbox.arm("stop", 1)
    broker.tick()
    assert broker.record_state(hang.receipt_id) is SandboxState.STOPPED
    assert any("stop" in e for e in broker.backend_errors)
    broker.close()


def test_t11_f1_an_expired_run_that_cannot_be_observed_is_still_stopped(tmp_path: Path) -> None:
    """Closed side: past its deadline and not observable -> stopped anyway."""
    broker, sandbox, clock = _flaky_broker(tmp_path)
    hang = bw.start_request(program="hang", deadline_ms=1_000)
    bw.make_client(broker).start(hang)
    clock.now += 2_000
    sandbox.arm("observe", 10_000)
    broker.tick()
    assert sandbox.containers[hang.receipt_id].state is SandboxState.STOPPED
    assert broker.record_state(hang.receipt_id) is SandboxState.STOPPED
    broker.close()


def test_t11_f1_a_lasting_backend_failure_refuses_new_starts_until_it_recovers(
    tmp_path: Path,
) -> None:
    broker, sandbox, clock = _flaky_broker(tmp_path)
    client = bw.make_client(broker)
    hang = bw.start_request(program="hang", deadline_ms=1_000)
    client.start(hang)
    clock.now += 2_000
    sandbox.arm("observe", 10_000)
    sandbox.arm("stop", 10_000)
    broker.tick()  # cannot enforce the deadline: recorded, not raised
    assert broker.record_state(hang.receipt_id) is SandboxState.ACCEPTED
    assert _unhealthy(broker) is not None
    fresh = bw.start_request(program="exit0")
    assert _refusal(lambda: client.start(fresh)) == "DEADLINE_UNAVAILABLE"
    assert fresh.receipt_id not in sandbox.containers  # refused before acceptance
    assert broker.record_latest(fresh.receipt_id) is None
    sandbox.arm("observe", 0)
    sandbox.arm("stop", 0)
    broker.tick()  # the backend answers again: the deadline is enforced
    assert broker.record_state(hang.receipt_id) is SandboxState.STOPPED
    assert _unhealthy(broker) is None
    assert client.start(bw.start_request(program="exit0")).status.value == "STARTED"
    broker.close()


def test_t11_f1_the_retries_are_bounded(tmp_path: Path) -> None:
    from agent_core_broker.server import BACKEND_ATTEMPTS

    broker, sandbox, _clock = _flaky_broker(tmp_path)
    hang = bw.start_request(program="hang", deadline_ms=60_000)
    bw.make_client(broker).start(hang)
    sandbox.arm("observe", 10_000)
    before = sandbox.calls.get("observe", 0)
    broker.tick()
    assert sandbox.calls["observe"] - before == BACKEND_ATTEMPTS
    assert 1 < BACKEND_ATTEMPTS <= 5
    broker.close()


def test_t11_f1_the_watchdog_thread_survives_backend_and_unexpected_errors(
    tmp_path: Path,
) -> None:
    broker, sandbox, clock = _flaky_broker(tmp_path)
    hang = bw.start_request(program="hang", deadline_ms=1_000)
    bw.make_client(broker).start(hang)
    sandbox.arm("observe", 3 * 10)  # several whole ticks fail
    watchdog = broker.start_watchdog(0.01)
    try:
        deadline = time.monotonic() + 5
        while sandbox.__dict__["_fail"]["observe"][0] > 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        with _raise_once_at_start(Broker._tick, RuntimeError("an unexpected error in one tick")):
            time.sleep(0.1)
        clock.now += 2_000
        while (
            broker.record_state(hang.receipt_id) is not SandboxState.STOPPED
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        assert watchdog._thread.is_alive()
        assert broker.record_state(hang.receipt_id) is SandboxState.STOPPED
        assert any("RuntimeError" in e for e in watchdog.errors)
        assert broker.backend_errors
    finally:
        watchdog.stop()
        broker.close()


# ------------------------------------------------------------------ T11-F1 / C2-N1: serve()


@pytest.mark.parametrize("kind", ["status", "stop", "collect", "reap"])
@pytest.mark.parametrize("exc", [TIMEOUT, NOT_FOUND])
def test_t11_f1_a_lasting_observe_error_is_refused_and_serve_continues(
    tmp_path: Path, kind: str, exc: Exception
) -> None:
    broker, sandbox, _ = _flaky_broker(tmp_path)
    with serving(broker) as server:
        client = bw.make_client(broker, connector=server.connect)
        hang = bw.start_request(program="hang", deadline_ms=60_000)
        client.start(hang)
        rid, aid, receipt = b.new_id(RequestId), hang.attempt_id, hang.receipt_id
        calls = {
            "status": lambda: client.status(_status(hang)),
            "stop": lambda: client.stop(
                StopRequest(request_id=rid, attempt_id=aid, receipt_id=receipt, grace_ms=0)
            ),
            "collect": lambda: client.collect(
                CollectRequest(request_id=rid, attempt_id=aid, receipt_id=receipt)
            ),
            "reap": lambda: client.reap(
                ReapRequest(request_id=rid, attempt_id=aid, receipt_id=receipt)
            ),
        }
        sandbox.arm("observe", 10_000, exc)
        assert _refusal(calls[kind]) == "SANDBOX_FAILURE"
        assert server.alive(), server.raised
        sandbox.arm("observe", 0)
        assert client.status(_status(hang)).state is SandboxState.RUNNING
        assert server.alive()


def test_t11_f1_one_transient_observe_error_while_answering_is_retried(tmp_path: Path) -> None:
    broker, sandbox, _ = _flaky_broker(tmp_path)
    with serving(broker) as server:
        client = bw.make_client(broker, connector=server.connect)
        hang = bw.start_request(program="hang", deadline_ms=60_000)
        client.start(hang)
        broker.tick()
        sandbox.arm("observe", 1, NOT_FOUND)
        assert client.status(_status(hang)).state is SandboxState.RUNNING
        assert server.alive()


def test_t11_f1_a_lasting_stop_error_is_refused_and_a_retry_stops(tmp_path: Path) -> None:
    broker, sandbox, _ = _flaky_broker(tmp_path)
    with serving(broker) as server:
        client = bw.make_client(broker, connector=server.connect)
        hang = bw.start_request(program="hang", deadline_ms=60_000)
        client.start(hang)

        def stop() -> Any:
            return client.stop(
                StopRequest(
                    request_id=b.new_id(RequestId),
                    attempt_id=hang.attempt_id,
                    receipt_id=hang.receipt_id,
                    grace_ms=0,
                )
            )

        sandbox.arm("stop", 10_000)
        assert _refusal(stop) == "SANDBOX_FAILURE"
        assert server.alive(), server.raised
        sandbox.arm("stop", 1)  # one more transient error: retried within the request
        assert stop().stop_confirmed is True
        assert server.alive()


def test_c2_n1_a_docker_error_in_reap_is_recorded_refused_and_retried(tmp_path: Path) -> None:
    broker, sandbox, _ = _flaky_broker(tmp_path)
    with serving(broker) as server:
        client = bw.make_client(broker, connector=server.connect)
        done = bw.start_request(program="exit0")
        client.start(done)
        assert client.status(_status(done)).state is SandboxState.FINISHED

        def reap() -> Any:
            return client.reap(
                ReapRequest(
                    request_id=b.new_id(RequestId),
                    attempt_id=done.attempt_id,
                    receipt_id=done.receipt_id,
                )
            )

        sandbox.arm("reap", 10_000, NOT_FOUND)
        assert _refusal(reap) == "SANDBOX_FAILURE"
        assert server.alive(), server.raised
        latest = broker.record_latest(done.receipt_id)
        assert latest is not None
        assert latest["cleanup_error"] == "DockerError"
        assert broker.record_state(done.receipt_id) is SandboxState.FINISHED  # not reaped
        sandbox.arm("reap", 1, TIMEOUT)  # transient: retried within the request
        assert reap().state is SandboxState.REAPED
        assert done.receipt_id not in sandbox.containers


# ------------------------------------------------------------------ T11-F5


def _outputs(char: str) -> tuple[OutputFile, ...]:
    files = tuple(
        OutputFile.of(f"{i:02d}" + char * 198, bytes([65 + i % 26]) * 1024) for i in range(32)
    )
    check_limits(files, DEFAULT_LIMITS)  # within P2's own limits
    return files


def test_t11_f5_a_collect_reply_too_large_for_the_frame_is_refused_before_sending(
    tmp_path: Path,
) -> None:
    broker, sandbox, _ = _flaky_broker(tmp_path)
    with serving(broker) as server:
        client = bw.make_client(broker, connector=server.connect)
        big, small = bw.start_request(program="exit0"), bw.start_request(program="exit0")
        for req, char in ((big, "é"), (small, "a")):
            client.start(req)
            client.status(_status(req))
            sandbox.outputs[req.receipt_id] = _outputs(char)

        def collect(req: Any) -> Any:
            return client.collect(
                CollectRequest(
                    request_id=b.new_id(RequestId),
                    attempt_id=req.attempt_id,
                    receipt_id=req.receipt_id,
                )
            )

        assert _refusal(lambda: collect(big)) == "SANDBOX_FAILURE"
        assert server.alive(), server.raised
        assert len(collect(small).outputs) == 32  # the control: within the frame
        assert server.alive()
        assert any("too large" in e for e in broker.response_errors)


def test_t11_f5_no_reply_of_handle_exceeds_the_frame(tmp_path: Path) -> None:
    broker, sandbox, _ = _flaky_broker(tmp_path)
    client = bw.make_client(broker)
    req = bw.start_request(program="exit0")
    client.start(req)
    sandbox.outputs[req.receipt_id] = _outputs("é")
    data = ipc.sign_request(
        ipc.unsigned_request(
            kind=ipc.RequestKind.COLLECT,
            request_id=(rid := b.new_id(RequestId)),
            attempt_id=req.attempt_id,
            owner_epoch=1,
            body=json.loads(
                CollectRequest(
                    request_id=rid, attempt_id=req.attempt_id, receipt_id=req.receipt_id
                ).model_dump_json()
            ),
        ),
        bw.KEY,
    )
    reply = broker.handle(ipc.frame(ipc.encode_request(data)), peer_uid=bw.UID)
    assert len(reply) <= ipc.MAX_MESSAGE_BYTES + 4
    response = ipc.decode_response(ipc.unframe(reply), bw.KEY)
    assert response.ok is False
    assert response.refusal is ipc.RefusalCode.SANDBOX_FAILURE
    broker.close()


# ------------------------------------------------------------------ T23-F1


BAD_MACS = ["é" * 64, "Ā" + "0" * 63, "A" * 64, "0" * 63, "0" * 65, "", 7, None]


def _signed_status_frame(mac: Any) -> bytes:
    data = ipc.sign_request(
        ipc.unsigned_request(
            kind=ipc.RequestKind.SELF_DIAGNOSE,
            request_id=b.new_id(RequestId),
            attempt_id=None,
            owner_epoch=1,
            body={},
        ),
        bw.KEY,
    )
    data["mac"] = mac
    return ipc.frame(json.dumps(data, ensure_ascii=False).encode())


@pytest.mark.parametrize("mac", BAD_MACS)
def test_t23_f1_a_malformed_mac_is_an_authentication_refusal(tmp_path: Path, mac: Any) -> None:
    broker = bw.make_broker(tmp_path)
    reply = broker.handle(_signed_status_frame(mac), peer_uid=bw.UID)
    response = ipc.decode_response(ipc.unframe(reply), bw.KEY)
    assert response.refusal is ipc.RefusalCode.AUTHENTICATION
    broker.close()


@pytest.mark.parametrize("mac", BAD_MACS)
def test_t23_f1_decode_raises_the_typed_error_for_a_malformed_mac(mac: Any) -> None:
    for decode, direction in (
        (ipc.decode_request, ipc.sign_request),
        (ipc.decode_response, ipc.sign_response),
    ):
        data = direction({"version": 1, "kind": "STATUS"}, bw.KEY)
        data["mac"] = mac
        with pytest.raises(ipc.IpcAuthenticationError):
            decode(json.dumps(data, ensure_ascii=False).encode(), bw.KEY)


def test_t23_f1_serve_continues_after_a_non_ascii_mac(tmp_path: Path) -> None:
    broker = bw.make_broker(tmp_path)
    with serving(broker) as server:
        reply = server.raw(_signed_status_frame("é" * 64))
        response = ipc.decode_response(ipc.unframe(reply), bw.KEY)
        assert response.refusal is ipc.RefusalCode.AUTHENTICATION
        time.sleep(0.1)
        assert server.alive(), server.raised
        client = bw.make_client(broker, connector=server.connect)
        req = bw.start_request(program="exit0")
        assert client.start(req).status.value == "STARTED"


@pytest.mark.parametrize("mac", ["é" * 64, "A" * 64, "0" * 10])
def test_t23_f1_the_supervisor_ipc_refuses_a_malformed_mac_too(tmp_path: Path, mac: str) -> None:
    """Same class at the Deadline Supervisor's socket (C02 T23 sibling)."""
    key = b"d112-ds-key-0123456789abcdef0123"
    raw = json.dumps({"kind": "status", "request_id": "r", "mac": mac}, ensure_ascii=False)
    with pytest.raises(ds_ipc.DsIpcError, match="AUTHENTICATION"):
        ds_ipc.open_sealed(key, ds_ipc.REQUEST, raw.encode())
    ds = dsw.memory_supervisor(dsw.ParentCgroups(FakeSandbox()), layout="a1-parent")
    server = SupervisorServer(ds, key=key, p2_uid=bw.UID)
    answer = json.loads(ipc.unframe(server.handle(raw.encode(), bw.UID)))
    assert answer["ok"] is False
    assert answer["refusal"] == "AUTHENTICATION"
    ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    with ours:
        ours.sendall(ipc.frame(raw.encode()))
        server.serve_connection(theirs)  # did raise TypeError
        assert json.loads(ipc.unframe(ipc.read_frame(ours)))["refusal"] == "AUTHENTICATION"


# ------------------------------------------------------------------ any other error


def test_serve_records_an_unexpected_error_and_continues(tmp_path: Path) -> None:
    broker = bw.make_broker(tmp_path)
    with serving(broker) as server:
        client = bw.make_client(broker, connector=server.connect)
        req = bw.start_request(program="exit0")
        injected = RuntimeError("an unexpected error while answering")
        with _raise_once_at_start(Broker.handle, injected), pytest.raises(SandboxUnavailableError):
            client.start(req)  # no answer: P1 asks with status
        assert server.alive(), server.raised
        assert any("RuntimeError" in e for e in broker.connection_errors)
        assert client.start(req).status.value == "STARTED"  # the next request is answered
