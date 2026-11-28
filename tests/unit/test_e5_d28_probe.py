"""D28: the E-5 probe's supervisor commands follow the product's A1 path
(reserve, register, confirm), tell a refusal of new work apart, and a short
program's /proc race is recorded, not guessed. Ordinary tests: a recording
stand-in for the supervisor client, no supervisor and no Docker."""

from __future__ import annotations

from typing import Any

import pytest

from agent_core.types.ids import ReceiptId
from agent_core.types.supervisor import DsRefusal, Reservation, TargetState, TargetView
from agent_core_supervisor.client import DsUnavailableError
from agent_core_supervisor.supervisor import DsRefusedError
from support import e5_probe as probe


class Recording:
    def __init__(self, fail: Exception | None = None) -> None:
        self.calls: list[str] = []
        self.fail = fail
        self.registered: Any = None

    def reserve(self, receipt: ReceiptId) -> Reservation:
        self.calls.append("reserve")
        if self.fail is not None:
            raise self.fail
        return Reservation(receipt_id=receipt, target="r-" + "a" * 32, cgroup_parent="/x/r-a")

    def register(self, reg: Any) -> Any:
        self.calls.append("register")
        self.registered = reg
        return _view(reg, TargetState.REGISTERED)

    def confirm_start(self, receipt: ReceiptId) -> Any:
        self.calls.append("confirm_start")
        return _view(self.registered, TargetState.CONFIRMED)


def _view(reg: Any, state: TargetState) -> TargetView:
    return TargetView(
        receipt_id=reg.receipt_id,
        container_id=reg.container_id,
        target="r-" + "a" * 32,
        state=state,
        stop_requested=False,
        stop_confirmed=False,
    )


def test_the_unseen_registration_reserves_first_then_registers_and_confirms(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = Recording()
    monkeypatch.setattr(probe, "_client", lambda: client)
    found = probe.ds_register_unseen(8_000)
    assert client.calls == ["reserve", "register", "confirm_start"]
    assert found["reserved_receipt"] == found["receipt"]  # the same Receipt throughout
    assert found["receipt"] == str(client.registered.receipt_id)
    assert found["attempt"] == str(client.registered.attempt_id)
    assert found["target"] == "r-" + "a" * 32
    assert (found["deadline_ms"], found["grace_ms"]) == (8_000, 0)
    assert found["state"] == "CONFIRMED"


@pytest.mark.parametrize(
    ("fail", "expected"),
    [
        (DsUnavailableError("ConnectionRefusedError"), "unavailable"),
        (DsRefusedError(DsRefusal.FAIL_SAFE, ""), DsRefusal.FAIL_SAFE.value),
    ],
)
def test_new_work_while_down_is_reported_as_refused(
    monkeypatch: pytest.MonkeyPatch, fail: Exception, expected: str
) -> None:
    monkeypatch.setattr(probe, "_client", lambda: Recording(fail))
    found = probe.ds_reserve_new()
    assert found["refused"] == expected
    assert "reserved" not in found


def test_new_work_that_is_accepted_is_reported_as_reserved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(probe, "_client", lambda: Recording())
    assert probe.ds_reserve_new() == {"reserved": "r-" + "a" * 32}


def test_a_process_gone_before_its_proc_entry_is_read_is_recorded_as_gone() -> None:
    import os
    import subprocess
    import sys

    child = subprocess.Popen([sys.executable, "-c", "pass"])
    pid = child.pid
    child.wait()  # reaped: its /proc entry is gone
    assert probe.read_proc_cgroup(pid) == (None, True)
    text, gone = probe.read_proc_cgroup(os.getpid())
    assert not gone
    assert text
