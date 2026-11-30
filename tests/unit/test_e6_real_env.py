"""D59 I-2: E-6 real-environment checks (marker ``e6``).

IMPLEMENTED, NOT EXECUTED. They are deselected unless ``-m e6`` names them,
and then they fail closed (never skip) unless the run is authorized and
bounded: ``AGENTCORE_E6=1``, ``AGENTCORE_E6_BOUNDS`` (a JSON file accepted by
``e6_evidence.require_bounds``) and the evidence inputs each check names.
They judge evidence with ``support.e6_evidence``; a check that cannot find
its evidence fails. Destructive categories (fault injection, resource
exhaustion, clock changes, MAC removal) are not among them: those need a
separate, explicit authorization (D59 15).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import pytest

from support import e6_evidence as e6

pytestmark = pytest.mark.e6


def _required(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        pytest.fail(f"E6_NOT_AUTHORIZED: {name} is not set")
    return value


@pytest.fixture(autouse=True)
def _authorized_and_bounded() -> e6.RunBounds:
    if os.environ.get("AGENTCORE_E6") != "1":
        pytest.fail("E6_NOT_AUTHORIZED: AGENTCORE_E6=1 is not set")
    config = json.loads(Path(_required("AGENTCORE_E6_BOUNDS")).read_text())
    try:
        return e6.require_bounds(config)
    except e6.BoundsError as exc:
        pytest.fail(f"E6_NOT_BOUNDED: {exc}")


def _events() -> list[dict[str, Any]]:
    path = Path(_required("AGENTCORE_E6_DS_EVENTS"))  # the record's events, one per line
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_e6_preflight_every_item_passes() -> None:
    facts = json.loads(Path(_required("AGENTCORE_E6_FACTS")).read_text())
    verdicts = e6.judge_preflight(facts)
    assert {k: v.result for k, v in verdicts.items()} == dict.fromkeys(verdicts, e6.PASS)


def test_e6_j1_and_j2_hold_for_every_enforced_stop() -> None:
    events = _events()
    uncertainty_ns = int(_required("AGENTCORE_E6_UNCERTAINTY_NS"))
    registers = {e["receipt_id"]: e for e in events if e.get("kind") == "register"}
    judged = 0
    for index, event in enumerate(events):
        if event.get("state") != "KILLED" or "request_seq" not in (event.get("basis") or {}):
            continue
        register = registers[event["receipt_id"]]
        request = events[event["basis"]["request_seq"]]
        j1 = e6.judge_j1(register, request, event, uncertainty_ns=uncertainty_ns)
        j2 = e6.judge_j2(events, index)
        assert (j1.result, j2.result) == (e6.PASS, e6.PASS), (j1, j2)
        judged += 1
    assert judged > 0, "no enforced stop to judge"


def test_e6_diagnostic_collection_is_complete() -> None:
    verdict = e6.judge_diagnostic(
        Path(_required("AGENTCORE_E6_DS_RECORD")),
        bytes.fromhex(Path(_required("AGENTCORE_E6_DS_KEY_FILE")).read_text().strip()),
        _required("AGENTCORE_E6_DS_RECORD_ID"),
        _required("AGENTCORE_E6_DIAG_SCOPE"),
    )
    assert verdict.result == e6.PASS, verdict.reasons


@pytest.mark.parametrize("name", ["diag.tmpfs_limit_v2", "diag.tmpfs_noexec_v2"])
def test_e6_dq8_without_false_positives(tmp_path: Path, name: str) -> None:
    from agent_core.types.ids import ReceiptId
    from agent_core.types.sandbox import Containment, SandboxState
    from agent_core_broker.docker_backend import program_ref
    from support import builders as b
    from support import docker_world as dw

    backend = dw.sandbox(tmp_path)
    receipt = b.new_id(ReceiptId)
    assert backend.start(receipt, program_ref(name), 30_000) is Containment.CONTAINED
    deadline = time.monotonic() + 40
    seen = backend.observe(receipt)
    while seen is not None and seen.state is SandboxState.RUNNING and time.monotonic() < deadline:
        time.sleep(0.2)
        seen = backend.observe(receipt)
    output = backend.outputs[receipt].decode(errors="replace")
    backend.reap(receipt)
    if name == "diag.tmpfs_limit_v2":
        verdict = e6.judge_tmpfs_limit(output, limit_mib=16)
    else:
        verdict = e6.judge_noexec(output)
    assert verdict.result == e6.PASS, (verdict, output)
