"""D118 (Q02-F4): the per-receipt isolation of a tick, the branches no test
reached (Q02's surviving mutants K01, K02, K03, K06, K07).

- K01: an error that is not a backend error (here ``RuntimeError`` raised
  outside the backend, in the receipt's own handling) is that receipt's
  failure; the others are still observed and the tick completes.
- K02: a deadline that cannot be read is due (closed side): the receipt is
  stopped (``test_d118_p2_time_bounds.test_n1_an_unreadable_deadline_is_due``).
- K03: a deadline that cannot be read goes first.
- K06: a grace that cannot be read is none: the stop asks for grace 0.
- K07: a record error raised inside a backend call is the record's
  (RECORD_UNAVAILABLE), not wrapped as a backend failure.

Fake sandboxes only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.types import broker_ipc as ipc
from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import ReceiptId, RequestId
from agent_core.types.sandbox import SandboxState, StatusRequest
from agent_core_broker import server as broker_server
from agent_core_broker.record import ExecutionRecordError
from agent_core_broker.server import Broker
from support import broker_world as bw
from support import builders as b
from support.slow_docker import SlowSandbox

HANG_MS = 10_000


def _world(directory: Path) -> tuple[Broker, SlowSandbox, Any]:
    clock = bw.ManualMonotonic()
    sandbox = SlowSandbox(clock=clock)
    return bw.make_broker(directory, clock=clock, sandbox=sandbox), sandbox, clock


def _start(broker: Broker, *, deadline_ms: int, grace_ms: int = 100) -> Any:
    request = bw.start_request(program="hang", deadline_ms=deadline_ms, grace_ms=grace_ms)
    bw.make_client(broker).start(request)
    return request


def _due(broker: Broker, receipt: ReceiptId) -> int:
    entry = broker.record_latest(receipt)
    assert entry is not None
    return int(entry["started_ms"]) + int(entry["deadline_ms"])


def _status(broker: Broker, req: Any) -> str:
    try:
        bw.make_client(broker).status(
            StatusRequest(
                request_id=b.new_id(RequestId), attempt_id=req.attempt_id, receipt_id=req.receipt_id
            )
        )
    except SandboxUnavailableError as exc:
        return str(exc.refusal)
    return "answered"


@pytest.mark.parametrize("error", [RuntimeError("odd"), AttributeError("odd"), TypeError("odd")])
def test_k01_an_odd_error_outside_the_backend_is_that_receipts_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    broker, sandbox, _clock = _world(tmp_path)
    odd = _start(broker, deadline_ms=300_000)  # the most urgent: handled first
    later = _start(broker, deadline_ms=600_000)
    real = broker._tick_one

    def tick_one(record: Any, entry: Any, receipt: ReceiptId) -> Any:
        if receipt == odd.receipt_id:
            raise error
        return real(record, entry, receipt)

    monkeypatch.setattr(broker, "_tick_one", tick_one)
    since = len(sandbox.log)
    broker.tick()  # nothing escapes
    observed = [r for m, r, *_ in sandbox.log[since:] if m == "observe"]
    assert later.receipt_id in observed
    assert broker.backend_unhealthy == f"tick {odd.receipt_id}"
    assert _status(broker, later) == "answered"
    broker.close()


def test_k03_an_unreadable_deadline_goes_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One receipt fits the enforcement of a tick; the unreadable deadline is
    enforced before an expired receipt that is long overdue."""
    monkeypatch.setattr(broker_server, "DUE_BUDGET_MS", broker_server.DUE_TRY_MS)
    broker, sandbox, clock = _world(tmp_path)
    overdue = _start(broker, deadline_ms=1_000)
    unreadable = _start(broker, deadline_ms=600_000)
    clock.now = _due(broker, overdue.receipt_id) + 60_000
    for r in (overdue, unreadable):
        sandbox.costs[("observe", r.receipt_id)] = HANG_MS
        sandbox.costs[("stop", r.receipt_id)] = HANG_MS
    real = broker._left_ms

    def left_ms(entry: Any, now: int, boot: Any) -> int | None:
        if entry["receipt_id"] == str(unreadable.receipt_id):
            raise ValueError("an unreadable deadline")
        return real(entry, now, boot)

    monkeypatch.setattr(broker, "_left_ms", left_ms)
    since = len(sandbox.log)
    broker.tick()
    first = next(r for m, r, *_ in sandbox.log[since:] if m in ("observe", "stop"))
    assert first == unreadable.receipt_id
    broker.close()


def test_k06_an_unreadable_grace_is_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broker, sandbox, clock = _world(tmp_path)
    due = _start(broker, deadline_ms=1_000, grace_ms=5_000)
    clock.now = _due(broker, due.receipt_id) + 10
    real = broker_server._grace

    def grace(entry: Any) -> int:
        if entry["receipt_id"] == str(due.receipt_id):
            raise ValueError("an unreadable grace")
        return real(entry)

    monkeypatch.setattr(broker_server, "_grace", grace)
    broker.tick()
    assert broker.record_state(due.receipt_id) is SandboxState.STOPPED
    assert [g for _at, _limit, g in sandbox.calls("stop", due.receipt_id)] == [0]
    assert broker.backend_unhealthy is not None  # the unreadable grace is recorded
    broker.close()


def test_k07_a_record_error_inside_a_backend_call_is_the_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker, sandbox, _clock = _world(tmp_path)
    req = _start(broker, deadline_ms=600_000)
    real = sandbox.observe

    def observe(receipt: ReceiptId) -> Any:
        if receipt == req.receipt_id:
            raise ExecutionRecordError("the record cannot be written")
        return real(receipt)

    monkeypatch.setattr(sandbox, "observe", observe)
    assert _status(broker, req) == str(ipc.RefusalCode.RECORD_UNAVAILABLE)
    broker.close()
