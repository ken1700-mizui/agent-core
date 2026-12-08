"""D123-1 decision 6 (P122 #8, option (b)): the DS reservation left by a START
whose ``create`` failed is not given back by P2; the DS removes it itself once
its start window has passed. This is the formal behaviour (the external
contract is not changed: the DS has no operation to give a reservation back,
and ``release`` of a reservation is refused as an unknown target).

The test pins all four facts the D122 probe showed (A1 layout, where the DS
keeps reservations): the reservation is kept after the failed START, ``release``
refuses it, another receipt's START is answered meanwhile, and after the start
window the DS's own tick removes it. Synthetic: fake sandbox, in-process DS.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import ReceiptId
from agent_core_supervisor.supervisor import DsRefusedError
from support import broker_world as bw
from support import supervisor_world as dsw
from support.slow_docker import SlowSandbox

m21: Any = importlib.import_module("test_d121_start_cleanup")
a1: Any = importlib.import_module("test_e5_r03_a1_parent")

START_WINDOW_MS = 10_000  # the DS's start window (``start_window_ms``)


def test_d123_6_a_failed_create_leaves_the_reservation_to_the_ds_start_window(
    tmp_path: Path,
) -> None:
    clock = bw.ManualMonotonic()
    sandbox = SlowSandbox(clock=clock)
    boot = a1.Boot()
    real = dsw.supervisor(
        tmp_path / "ds", dsw.ParentCgroups(sandbox), boot=boot, layout="a1-parent"
    )
    broker = bw.make_broker(tmp_path / "p2", clock=clock, sandbox=sandbox, supervisor=real)
    try:
        ds = m21._Ds(broker._supervisor, clock, "none", RuntimeError("x"), 0)
        broker._supervisor = ds
        sandbox.costs[("create", None)] = m21.HANG_MS
        assert m21._start(broker) == "DEADLINE_UNAVAILABLE"
        assert ds.calls == ["status", "reserve"]  # P2 asks the DS for nothing more
        held = sorted(real._reserved)
        assert len(held) == 1  # the DS keeps the reservation
        with pytest.raises(DsRefusedError, match="UNKNOWN_TARGET"):
            real.release(ReceiptId(held[0]))  # no operation gives a reservation back
        del sandbox.costs[("create", None)]
        ds.calls.clear()
        assert m21._start(broker) == "answered"  # another receipt is not held up
        assert len(real._reserved) == 1  # the first one is still kept
        boot.ms += START_WINDOW_MS - 1
        real.tick()
        assert held[0] in real._reserved  # not before the window has passed
        boot.ms += 2
        real.tick()
        real.tick()
        assert held[0] not in real._reserved  # the DS removed it itself
    finally:
        broker.close()
