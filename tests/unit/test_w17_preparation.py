"""W17: the preparation package -- the template is valid but never real,
its fixed requirements hold, stages are gated in order, formal E-6 stays
blocked, and cost inputs are listed without any price. Nothing is
provisioned or executed; the existing setup script is not run."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from support.e6_preparation import (
    STAGES,
    PreparationError,
    load_preparation,
    missing_cost_inputs,
    require_real,
    stage_blockers,
)

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = json.loads((ROOT / "deploy" / "e6" / "preparation.example.json").read_text())


def _filled() -> dict[str, Any]:
    doc: dict[str, Any] = copy.deepcopy(TEMPLATE)
    doc["environment_id"] = "env-synthetic"
    for part in doc.values():
        if not isinstance(part, dict):
            continue
        for key, value in part.items():
            if isinstance(value, str) and value.startswith("<"):
                part[key] = "a" * 64 if key.endswith("sha256") else f"synthetic-{key}"
            elif isinstance(value, int) and not isinstance(value, bool) and value == 0:
                part[key] = 1
    return doc


def test_w17_the_template_loads_and_is_never_real() -> None:
    placeholders = load_preparation(TEMPLATE)
    assert "cost_inputs.provider" in placeholders
    assert "trust.anchor_delivery" in placeholders
    with pytest.raises(PreparationError, match="placeholder"):
        require_real(TEMPLATE)
    require_real(_filled())


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["network"].update(egress="allow"),
        lambda d: d["network"].update(egress_allowlist=["example.org"]),
        lambda d: d["network"].update(inbound="any"),
        lambda d: d["lifetime"].update(destroy_after_run=False),
        lambda d: d["administration"].update(independent_of_workload=False),
        lambda d: d["evidence"].update(retention_days=-1),
        lambda d: d["cost_inputs"].update(vcpus=True),
        lambda d: d["destruction"].update(procedure_sha256="not-a-digest"),
        lambda d: d["trust"].update(extra="x"),
        lambda d: d.pop("trust"),
        lambda d: d["emergency_stop"].update(owner="line\nbreak"),
    ],
)
def test_w17_the_fixed_requirements_hold(change: Any) -> None:
    doc = _filled()
    change(doc)
    with pytest.raises(PreparationError):
        load_preparation(doc)


def test_w17_stages_are_gated_in_order() -> None:
    assert stage_blockers("preparation", {}) == []
    assert stage_blockers("deployment", {}) == [
        "preparation is not completed with an owner approval reference"
    ]
    assert len(stage_blockers("qualification", {"preparation": "ref-1"})) == 1
    done = {s: f"ref-{s}" for s in STAGES[:3]}
    assert stage_blockers("formal_e6", done) == [
        "E6_NO_TRUSTED_LAUNCHER: no trusted launcher exists"
    ]
    with pytest.raises(PreparationError):
        stage_blockers("production", {})


def test_w17_cost_inputs_are_listed_never_priced() -> None:
    missing = missing_cost_inputs(TEMPLATE)
    assert {"provider", "instance_type", "expected_hours", "egress_bytes"} <= set(missing)
    assert missing_cost_inputs(_filled()) == []
    assert "price" not in json.dumps(TEMPLATE).lower()


def test_w17_the_existing_setup_script_stays_guarded() -> None:
    script = (ROOT / "tools" / "e6" / "prepare_vm.sh").read_text()
    assert "NOT EXECUTED" in script
    assert "AGENTCORE_E6_PREPARE_APPROVAL" in script
    assert "--apply" in script
