"""D59/D61/D63 I-2: E-6 real-environment checks (marker ``e6``).

IMPLEMENTED, NOT EXECUTED. Deselected unless ``-m e6`` names them; then
they fail closed (never skip) unless the run is authorized: ``AGENTCORE_E6=1``
and ``AGENTCORE_E6_RUN_SPEC``, ONE run specification (D62-04) whose
canonical digest is in the owner-approved list committed to the repository
(``support.e6_approved_runs``, empty today) and which names exactly the code
under test (``AGENTCORE_E6_EXECUTION_SHA``). The manifest, the evidence
scope, the required diagnostic inventory and the trace windows all come
from that one specification, never from separate variables. Anything that
would act on the environment also needs a real ``RunAdapter``, which does
not exist yet (it needs the E-6 VM): such a check fails with
E6_ADAPTER_MISSING.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from support import e6_approved_runs
from support import e6_evidence as e6

pytestmark = pytest.mark.e6


def _required(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        pytest.fail(f"E6_NOT_AUTHORIZED: {name} is not set")
    return value


@pytest.fixture(autouse=True)
def spec() -> e6.RunSpec:
    if os.environ.get("AGENTCORE_E6") != "1":
        pytest.fail("E6_NOT_AUTHORIZED: AGENTCORE_E6=1 is not set")
    doc = json.loads(Path(_required("AGENTCORE_E6_RUN_SPEC")).read_text())
    try:
        return e6.load_run_spec(
            doc,
            execution_sha=_required("AGENTCORE_E6_EXECUTION_SHA"),
            approved=e6_approved_runs.APPROVED_RUN_SPECS,
        )
    except (e6.BoundsError, KeyError, TypeError, ValueError) as exc:
        pytest.fail(f"E6_NOT_APPROVED: {exc}")


def _key() -> bytes:
    return bytes.fromhex(Path(_required("AGENTCORE_E6_DS_KEY_FILE")).read_text().strip())


def test_e6_preflight_every_item_passes(spec: e6.RunSpec) -> None:
    del spec
    facts = json.loads(Path(_required("AGENTCORE_E6_FACTS")).read_text())
    verdicts = e6.judge_preflight(facts)
    assert {k: v.result for k, v in verdicts.items()} == dict.fromkeys(verdicts, e6.PASS)


def test_e6_every_approved_receipt_passes_j1_and_j2(spec: e6.RunSpec) -> None:
    events = e6.load_record(Path(_required("AGENTCORE_E6_DS_RECORD")), _key(), spec.manifest)
    verdicts = e6.judge_population(
        events, spec.manifest, uncertainty_ns=int(_required("AGENTCORE_E6_UNCERTAINTY_NS"))
    )
    assert e6.population_passes(verdicts), verdicts


def test_e6_diagnostic_collection_is_complete(spec: e6.RunSpec) -> None:
    verdict = e6.judge_diagnostic(
        Path(_required("AGENTCORE_E6_DS_RECORD")),
        _key(),
        spec.manifest.record_id,
        spec.diag_scope,
        list(spec.diag_required),
        run_id=spec.run_id,
    )
    assert verdict.result == e6.PASS, verdict.reasons


@pytest.mark.parametrize("name", ["diag.tmpfs_limit_v2", "diag.tmpfs_noexec_v2"])
def test_e6_dq8_without_false_positives(spec: e6.RunSpec, name: str) -> None:
    del spec
    pytest.fail(
        "E6_ADAPTER_MISSING: running a diagnostic needs a RunAdapter that arms an external "
        f"emergency stop and applies the limits in the E-6 VM ({name})"
    )
