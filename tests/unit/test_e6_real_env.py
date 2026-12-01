"""D59/D61/D63/D65 I-2: E-6 real-environment checks (marker ``e6``).

IMPLEMENTED, NOT EXECUTED. Deselected unless ``-m e6`` names them; then
they fail closed (never skip) unless the run is authorized:

- ``AGENTCORE_E6=1`` and ``AGENTCORE_E6_RUN_SPEC``, ONE run specification;
- D64-03, D66-01: the code that runs is verified against a TRUSTED ANCHOR
  (``e6_identity.TrustAnchor``: V, E and the RunSpec digest) that only a
  trusted launcher outside the execution subject may hand over. No such
  launcher exists: the run fails with E6_NO_TRUSTED_LAUNCHER before anything
  else. The specification, an environment variable or a file in the
  checkout never establishes its own authority;
- D64-07: the run is accepted only through ``e6_cases.accept_e6``, on the
  original evidence of every approved case. That evidence needs the real
  E-6 adapters (fault injection, systemd, tracefs, admission probes, P1's
  journal export, the external emergency stop), which do not exist: the
  run fails with E6_ADAPTER_MISSING.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from support import e6_evidence as e6
from support import e6_identity

pytestmark = pytest.mark.e6

ROOT = Path(__file__).resolve().parents[2]


def _required(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        pytest.fail(f"E6_NOT_AUTHORIZED: {name} is not set")
    return value


def _trusted_anchor() -> e6_identity.TrustAnchor:
    """D66-01: the anchor must come from a trusted launcher outside the
    execution subject. None exists in this repository (it needs the future
    E-6 environment and the owner's approval): refuse explicitly. Reading it
    from the environment or the checkout would let the subject authorize
    itself."""
    pytest.fail(
        "E6_NO_TRUSTED_LAUNCHER: no trusted launcher hands over the approval anchor "
        "(V, E, RunSpec digest); the execution subject cannot establish it"
    )


@pytest.fixture(autouse=True)
def spec() -> e6.RunSpec:
    if os.environ.get("AGENTCORE_E6") != "1":
        pytest.fail("E6_NOT_AUTHORIZED: AGENTCORE_E6=1 is not set")
    anchor = _trusted_anchor()
    doc = json.loads(Path(_required("AGENTCORE_E6_RUN_SPEC")).read_text())
    try:
        identity = e6_identity.verify_execution(ROOT, anchor)
    except e6_identity.IdentityError as exc:
        pytest.fail(f"E6_NOT_IDENTIFIED: {exc}")
    try:
        return e6.load_run_spec(
            doc, execution_sha=identity.execution_sha, approved=identity.approved
        )
    except (e6.BoundsError, KeyError, TypeError, ValueError) as exc:
        pytest.fail(f"E6_NOT_APPROVED: {exc}")


def test_e6_the_run_is_accepted(spec: e6.RunSpec) -> None:
    del spec
    pytest.fail(
        "E6_ADAPTER_MISSING: the run's original evidence (case executions: fault "
        "injection, admission probes, observed kills, tracefs windows, systemd unit "
        "results, P1's journal outcomes) needs the real E-6 adapters; acceptance goes "
        "only through e6_cases.accept_e6"
    )


@pytest.mark.parametrize("name", ["diag.tmpfs_limit_v2", "diag.tmpfs_noexec_v2"])
def test_e6_dq8_without_false_positives(spec: e6.RunSpec, name: str) -> None:
    del spec
    pytest.fail(
        "E6_ADAPTER_MISSING: running a diagnostic needs a RunAdapter that arms an external "
        f"emergency stop and applies the limits in the E-6 VM ({name})"
    )
