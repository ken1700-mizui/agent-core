"""D116 (P113-F1): one receipt's failure in a tick is that receipt's failure.

P113 found that an exception from the backend that is neither ``DockerError``
nor ``OSError`` (for one: Docker reports a whole-second ``FinishedAt`` with no
fraction, ``"...T10:00:01Z"``, and ``_parse_time`` raised ``ValueError``)
escaped ``_backend``, ended the tick, and escaped ``handle``: every request,
for any receipt, was then left without an answer (the connection dropped).
D116:

- A tick handles each receipt on its own: an exception of one receipt (of any
  kind but a record error) is recorded as that receipt's failure, keeps new
  starts refused, and when the receipt is past its deadline it is stopped all
  the same (closed side). The other receipts are still enforced.
- When the tick before a request fails all the same, the request is answered
  with a refusal (``SANDBOX_FAILURE``), never left unanswered; a record error
  is still ``RECORD_UNAVAILABLE``.
- ``_parse_time`` takes RFC 3339 with or without a fraction (and an offset).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from agent_core.types import broker_ipc as ipc
from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import ReceiptId, RequestId
from agent_core.types.sandbox import SandboxState, StatusRequest
from agent_core_broker.docker_backend import _parse_time
from agent_core_broker.fake import FakeSandbox
from agent_core_broker.record import ExecutionRecordError
from agent_core_broker.server import Broker
from support import broker_world as bw
from support import builders as b

ODD_ERRORS = (
    ValueError("Invalid isoformat string: '2026-12-06T10:00:01Z.000000+00:00'"),
    RuntimeError("an unexpected backend error"),
    KeyError("State"),
    TypeError("an unexpected answer"),
)


@dataclass
class OddSandbox(FakeSandbox):
    """``odd[(method, receipt)] = exc``: that call raises ``exc`` (not a
    Docker or OS error)."""

    odd: dict[tuple[str, Any], BaseException] = field(default_factory=dict)

    def observe(self, receipt_id: ReceiptId) -> Any:
        exc = self.odd.get(("observe", receipt_id))
        if exc is not None:
            raise exc
        return super().observe(receipt_id)

    def stop(self, receipt_id: ReceiptId, grace_ms: int) -> bool:
        exc = self.odd.get(("stop", receipt_id))
        if exc is not None:
            raise exc
        return super().stop(receipt_id, grace_ms)


def _world(directory: Path) -> tuple[Broker, OddSandbox, Any, Any]:
    clock = bw.ManualMonotonic()
    sandbox = OddSandbox()
    broker = bw.make_broker(directory, clock=clock, sandbox=sandbox)
    return broker, sandbox, clock, bw.make_client(broker)


def _status(client: Any, req: Any) -> str:
    """``"answered"`` or the refusal code; anything else fails the test (an
    unanswered request is what P113 found)."""
    try:
        client.status(
            StatusRequest(
                request_id=b.new_id(RequestId), attempt_id=req.attempt_id, receipt_id=req.receipt_id
            )
        )
    except SandboxUnavailableError as exc:
        if exc.refusal is None:
            pytest.fail(f"the request was not answered: {exc}")
        return str(exc.refusal)
    return "answered"


def _start(client: Any, **kwargs: Any) -> Any:
    request = bw.start_request(program="hang", **kwargs)
    client.start(request)
    return request


# ------------------------------------------------------------------ _parse_time


def _unhealthy(broker: Any) -> str | None:
    """Read afresh (not narrowed by an earlier assertion)."""
    value: str | None = broker.backend_unhealthy
    return value


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-12-06T10:00:01Z", datetime(2026, 12, 6, 10, 0, 1, tzinfo=UTC)),
        ("2026-12-06T10:00:01.5Z", datetime(2026, 12, 6, 10, 0, 1, 500_000, tzinfo=UTC)),
        (
            "2026-12-06T10:00:01.123456789Z",
            datetime(2026, 12, 6, 10, 0, 1, 123_456, tzinfo=UTC),
        ),
        ("2026-12-06T19:00:01+09:00", datetime(2026, 12, 6, 10, 0, 1, tzinfo=UTC)),
        ("2026-12-06T09:30:01.25-00:30", datetime(2026, 12, 6, 10, 0, 1, 250_000, tzinfo=UTC)),
    ],
)
def test_parse_time_takes_rfc3339_with_or_without_a_fraction(text: str, expected: datetime) -> None:
    assert _parse_time(text) == expected.timestamp()


@pytest.mark.parametrize("text", ["", "0001-01-01T00:00:00Z"])
def test_parse_time_of_no_time_is_none(text: str) -> None:
    assert _parse_time(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "2026-12-06",
        "2026-12-06T10:00:01",  # no zone
        "2026-12-06T10:00:01.Z",
        "2026-12-06T10:00:01.1234567890Z",  # more than nanoseconds
        "2026-12-06 10:00:01Z",
        "2026-12-06T10:00:01Zjunk",
        "2026-13-06T10:00:01Z",
    ],
)
def test_parse_time_refuses_what_is_not_rfc3339(text: str) -> None:
    with pytest.raises(ValueError, match="RFC 3339"):
        _parse_time(text)


# ------------------------------------------------------------------ the tick


@pytest.mark.parametrize("error", ODD_ERRORS, ids=lambda e: type(e).__name__)
def test_an_odd_observe_of_one_receipt_never_stops_the_others_or_the_answers(
    tmp_path: Path, error: BaseException
) -> None:
    broker, sandbox, clock, client = _world(tmp_path)
    odd = _start(client, deadline_ms=3_000_000)
    victim = _start(client, deadline_ms=1_000)
    sandbox.odd[("observe", odd.receipt_id)] = error
    clock.now += 5_000  # the victim is past its deadline; the odd one is not
    broker.tick()
    assert broker.record_state(victim.receipt_id) is SandboxState.STOPPED
    assert sandbox.containers[victim.receipt_id].state is SandboxState.STOPPED
    assert broker.backend_unhealthy is not None  # new starts refused
    assert any(type(error).__name__ in line for line in broker.backend_errors)
    assert _status(client, victim) == "answered"
    assert _status(client, odd) == str(ipc.RefusalCode.SANDBOX_FAILURE)
    with pytest.raises(SandboxUnavailableError) as caught:
        client.start(bw.start_request(program="exit0"))
    assert caught.value.refusal == str(ipc.RefusalCode.DEADLINE_UNAVAILABLE)
    broker.close()


@pytest.mark.parametrize("error", ODD_ERRORS, ids=lambda e: type(e).__name__)
def test_an_expired_receipt_that_cannot_be_observed_is_stopped_all_the_same(
    tmp_path: Path, error: BaseException
) -> None:
    broker, sandbox, clock, client = _world(tmp_path)
    odd = _start(client, deadline_ms=1_000)
    sandbox.odd[("observe", odd.receipt_id)] = error
    clock.now += 5_000
    broker.tick()
    assert broker.record_state(odd.receipt_id) is SandboxState.STOPPED
    assert sandbox.containers[odd.receipt_id].state is SandboxState.STOPPED
    assert broker.backend_unhealthy is not None
    broker.close()


@pytest.mark.parametrize("error", ODD_ERRORS, ids=lambda e: type(e).__name__)
def test_an_odd_stop_of_one_expired_receipt_never_stops_the_others(
    tmp_path: Path, error: BaseException
) -> None:
    broker, sandbox, clock, client = _world(tmp_path)
    first = _start(client, deadline_ms=1_000)
    second = _start(client, deadline_ms=1_000)
    sandbox.odd[("stop", first.receipt_id)] = error
    clock.now += 5_000
    broker.tick()
    assert broker.record_state(second.receipt_id) is SandboxState.STOPPED
    assert broker.record_state(first.receipt_id) is SandboxState.ACCEPTED  # not confirmed
    assert broker.backend_unhealthy is not None
    assert broker.backend_unhealthy == f"stop {first.receipt_id}"
    assert any(type(error).__name__ in line for line in broker.backend_errors)
    # the next tick tries again; once it succeeds, the receipt is stopped
    del sandbox.odd[("stop", first.receipt_id)]
    broker.tick()
    assert broker.record_state(first.receipt_id) is SandboxState.STOPPED
    assert _unhealthy(broker) is None
    broker.close()


def test_an_odd_error_is_not_retried(tmp_path: Path) -> None:
    broker, sandbox, _clock, client = _world(tmp_path)
    odd = _start(client, deadline_ms=3_000_000)
    calls: list[ReceiptId] = []

    class CountingError(ValueError):
        def __init__(self) -> None:
            calls.append(odd.receipt_id)
            super().__init__("an unparsable answer")

    original = sandbox.observe

    def observe(receipt_id: ReceiptId) -> Any:
        if receipt_id == odd.receipt_id:
            raise CountingError()
        return original(receipt_id)

    sandbox.observe = observe  # type: ignore[method-assign]
    broker.tick()
    assert len(calls) == 1  # not a transient Docker error: one try
    broker.close()


@pytest.mark.parametrize("error", ODD_ERRORS, ids=lambda e: type(e).__name__)
def test_an_odd_error_of_an_expired_receipt_between_retries_is_its_own(
    tmp_path: Path, error: BaseException
) -> None:
    """``_enforce_due`` (before every retry, and at the end of a tick) handles
    each due receipt on its own as well."""
    broker, sandbox, clock, client = _world(tmp_path)
    first = _start(client, deadline_ms=1_000)
    second = _start(client, deadline_ms=1_000)
    clock.now += 5_000
    sandbox.odd[("observe", first.receipt_id)] = error
    sandbox.odd[("stop", first.receipt_id)] = error
    broker._handled, broker._due_failure = set(), None
    try:
        broker._enforce_due()
    finally:
        broker._handled = None
    assert broker.record_state(second.receipt_id) is SandboxState.STOPPED
    assert broker.record_state(first.receipt_id) is SandboxState.ACCEPTED
    due: str | None = broker.__dict__["_due_failure"]  # read afresh, not narrowed
    assert due == f"observe {first.receipt_id}"
    assert _unhealthy(broker) is not None
    broker.close()


def test_a_malformed_entry_of_one_receipt_is_that_receipts_failure(tmp_path: Path) -> None:
    """Anything that fails while one receipt is handled (here: the deadline
    of its entry cannot be read) is that receipt's failure."""
    broker, _sandbox, clock, client = _world(tmp_path)
    odd = _start(client, deadline_ms=3_000_000)
    victim = _start(client, deadline_ms=1_000)
    clock.now += 5_000
    original = broker._left_ms

    def left(entry: dict[str, Any], now: int, boot: Any) -> int | None:
        if entry["receipt_id"] == str(odd.receipt_id):
            raise KeyError("deadline_ms")
        return original(entry, now, boot)

    broker._left_ms = left  # type: ignore[method-assign]
    broker.tick()
    assert broker.record_state(victim.receipt_id) is SandboxState.STOPPED
    assert broker.backend_unhealthy is not None
    assert any("KeyError" in line for line in broker.backend_errors)
    broker.close()


# ------------------------------------------------------------------ the answer


@pytest.mark.parametrize("error", ODD_ERRORS, ids=lambda e: type(e).__name__)
def test_a_failed_tick_before_a_request_is_answered_with_a_refusal(
    tmp_path: Path, error: BaseException
) -> None:
    broker, _sandbox, _clock, client = _world(tmp_path)
    req = _start(client, deadline_ms=3_000_000)

    def failing(record: Any) -> None:
        raise error

    broker._tick = failing  # type: ignore[method-assign]
    assert _status(client, req) == str(ipc.RefusalCode.SANDBOX_FAILURE)
    assert broker.backend_unhealthy is not None
    assert any(line.startswith(f"tick: {type(error).__name__}") for line in broker.backend_errors)
    assert broker.connection_errors == []
    broker.close()


def test_a_record_error_in_the_tick_is_still_record_unavailable(tmp_path: Path) -> None:
    broker, _sandbox, _clock, client = _world(tmp_path)
    req = _start(client, deadline_ms=3_000_000)

    def failing(record: Any) -> None:
        raise ExecutionRecordError("the record cannot be written")

    broker._tick = failing  # type: ignore[method-assign]
    assert _status(client, req) == str(ipc.RefusalCode.RECORD_UNAVAILABLE)
    broker.close()


def test_the_watchdog_keeps_answering_after_an_odd_tick(tmp_path: Path) -> None:
    """P113's case end to end: the watchdog lives, the victim is stopped, and
    every request is answered (the odd receipt's with a refusal)."""
    broker, sandbox, clock, client = _world(tmp_path)
    odd = _start(client, deadline_ms=3_000_000)
    victim = _start(client, deadline_ms=1_000)
    sandbox.odd[("observe", odd.receipt_id)] = ODD_ERRORS[0]
    clock.now += 5_000
    broker.tick()
    assert broker.record_state(victim.receipt_id) is SandboxState.STOPPED
    for _ in range(3):
        assert _status(client, victim) == "answered"
        assert _status(client, odd) == str(ipc.RefusalCode.SANDBOX_FAILURE)
    assert broker.connection_errors == []
    broker.close()
