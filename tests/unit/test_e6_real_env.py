"""D59/D61 I-2: E-6 real-environment checks (marker ``e6``).

IMPLEMENTED, NOT EXECUTED. Deselected unless ``-m e6`` names them; then
they fail closed (never skip) unless the run is authorized for the case:
``AGENTCORE_E6=1``, ``AGENTCORE_E6_BOUNDS`` (the exact configuration) and
``AGENTCORE_E6_APPROVAL`` (case, category and the configuration's digest).
Evidence is judged only through the authenticated main record bound to an
approved manifest (``AGENTCORE_E6_MANIFEST``). Anything that would act on
the environment also needs a real ``RunAdapter``, which does not exist yet
(it needs the E-6 VM): such a check fails with E6_ADAPTER_MISSING.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from agent_core_supervisor.diagnostic import RequiredObservation
from support import e6_evidence as e6

pytestmark = pytest.mark.e6


def _required(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        pytest.fail(f"E6_NOT_AUTHORIZED: {name} is not set")
    return value


@pytest.fixture(autouse=True)
def bounds() -> e6.RunBounds:
    if os.environ.get("AGENTCORE_E6") != "1":
        pytest.fail("E6_NOT_AUTHORIZED: AGENTCORE_E6=1 is not set")
    config = json.loads(Path(_required("AGENTCORE_E6_BOUNDS")).read_text())
    approval = e6.Approval(**json.loads(Path(_required("AGENTCORE_E6_APPROVAL")).read_text()))
    try:
        return e6.require_bounds(config, approval)
    except e6.BoundsError as exc:
        pytest.fail(f"E6_NOT_BOUNDED: {exc}")


def _manifest() -> e6.Manifest:
    doc = json.loads(Path(_required("AGENTCORE_E6_MANIFEST")).read_text())
    return e6.Manifest(record_id=doc["record_id"], receipts=doc["receipts"])


def _key() -> bytes:
    return bytes.fromhex(Path(_required("AGENTCORE_E6_DS_KEY_FILE")).read_text().strip())


def test_e6_preflight_every_item_passes() -> None:
    facts = json.loads(Path(_required("AGENTCORE_E6_FACTS")).read_text())
    verdicts = e6.judge_preflight(facts)
    assert {k: v.result for k, v in verdicts.items()} == dict.fromkeys(verdicts, e6.PASS)


def test_e6_every_approved_receipt_passes_j1_and_j2() -> None:
    manifest = _manifest()
    events = e6.load_record(Path(_required("AGENTCORE_E6_DS_RECORD")), _key(), manifest)
    verdicts = e6.judge_population(
        events, manifest, uncertainty_ns=int(_required("AGENTCORE_E6_UNCERTAINTY_NS"))
    )
    assert e6.population_passes(verdicts), verdicts


def test_e6_diagnostic_collection_is_complete() -> None:
    required = [
        RequiredObservation(**x) for x in json.loads(_required("AGENTCORE_E6_DIAG_REQUIRED"))
    ]
    verdict = e6.judge_diagnostic(
        Path(_required("AGENTCORE_E6_DS_RECORD")),
        _key(),
        _manifest().record_id,
        _required("AGENTCORE_E6_DIAG_SCOPE"),
        required,
        run_id=_required("AGENTCORE_E6_RUN_ID"),
    )
    assert verdict.result == e6.PASS, verdict.reasons


@pytest.mark.parametrize("name", ["diag.tmpfs_limit_v2", "diag.tmpfs_noexec_v2"])
def test_e6_dq8_without_false_positives(bounds: e6.RunBounds, name: str) -> None:
    del bounds
    pytest.fail(
        "E6_ADAPTER_MISSING: running a diagnostic needs a RunAdapter that applies the "
        f"limits and arms an external emergency stop in the E-6 VM ({name})"
    )
