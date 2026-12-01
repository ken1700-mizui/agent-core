"""W17 (provisional): the isolated-environment PREPARATION package --
validation of ``deploy/e6/preparation.example.json`` and the stage gates.

Nothing here provisions, configures, deploys or prices anything. The
template's ``<...>`` texts and zero bounds are placeholders; a real
preparation document may hold none (``require_real``). The four stages are
kept apart and each needs the previous one completed and its own owner
approval reference:

1. ``preparation`` -- the documents (this template, the environment
   template ``deploy/e6/environment.example.json``, the procedures) filled
   in and approved;
2. ``deployment`` -- the VM created and configured by the operator (not
   authorized in development sessions);
3. ``qualification`` -- the preflight checks PF-01..PF-15 run in the VM and
   the environment's configuration digest recorded;
4. ``formal_e6`` -- an approved RunSpec run through a trusted launcher
   (``E6_NO_TRUSTED_LAUNCHER`` until one exists).

Cost: ``missing_cost_inputs`` lists what an estimate needs; no price is
known or assumed here.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

SHAPE: dict[str, tuple[str, ...]] = {
    "network": ("egress", "egress_allowlist", "admin_path", "inbound"),
    "lifetime": ("max_vm_lifetime_s", "idle_shutdown_s", "destroy_after_run"),
    "administration": ("operator", "independent_of_workload", "access_log_ref"),
    "emergency_stop": ("mechanism", "owner", "test_procedure_sha256"),
    "destruction": ("procedure_sha256", "billing_termination_ref", "verification"),
    "evidence": ("storage", "retention_days", "approval_ref"),
    "trust": (
        "launcher_location",
        "anchor_delivery",
        "collector_key_delivery",
        "export_digest_ledger",
    ),
    "cost_inputs": (
        "provider",
        "region",
        "instance_type",
        "vcpus",
        "memory_bytes",
        "disk_bytes",
        "expected_hours",
        "runs",
        "evidence_storage_bytes",
        "egress_bytes",
    ),
}
FIXED: dict[tuple[str, str], Any] = {
    ("network", "egress"): "deny",
    ("network", "inbound"): "admin_only",
    ("lifetime", "destroy_after_run"): True,
    ("administration", "independent_of_workload"): True,
}
COUNTS = frozenset(
    {
        ("lifetime", "max_vm_lifetime_s"),
        ("lifetime", "idle_shutdown_s"),
        ("evidence", "retention_days"),
        *(
            ("cost_inputs", k)
            for k in SHAPE["cost_inputs"]
            if k not in ("provider", "region", "instance_type")
        ),
    }
)
HEX = frozenset({("emergency_stop", "test_procedure_sha256"), ("destruction", "procedure_sha256")})
STAGES = ("preparation", "deployment", "qualification", "formal_e6")
_HEX64 = re.compile(r"[0-9a-f]{64}")


class PreparationError(Exception):
    pass


def _placeholder(value: Any) -> bool:
    return (isinstance(value, str) and value.startswith("<") and value.endswith(">")) or (
        isinstance(value, int) and not isinstance(value, bool) and value == 0
    )


def load_preparation(doc: Mapping[str, Any]) -> list[str]:
    """The document's shape (``PreparationError``); returns the
    placeholders still in it."""
    given: object = doc
    if not isinstance(given, Mapping) or set(given) != {"environment_id", *SHAPE}:
        raise PreparationError("not exactly the preparation sections")
    placeholders: list[str] = []
    if not isinstance(doc["environment_id"], str) or not doc["environment_id"]:
        raise PreparationError("environment_id is not text")
    if _placeholder(doc["environment_id"]):
        placeholders.append("environment_id")
    for section, keys in SHAPE.items():
        part = doc[section]
        if not isinstance(part, Mapping) or set(part) != set(keys):
            raise PreparationError(f"{section}: not exactly {list(keys)}")
        for key in keys:
            value = part[key]
            where = (section, key)
            if where in FIXED:
                if value != FIXED[where] or type(value) is not type(FIXED[where]):
                    raise PreparationError(f"{section}.{key} must be {FIXED[where]!r}")
            elif where == ("network", "egress_allowlist"):
                if not isinstance(value, list) or value:
                    raise PreparationError("the egress allowlist is empty (egress is denied)")
            elif where in COUNTS:
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise PreparationError(f"{section}.{key} is not a count")
            elif not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
                raise PreparationError(f"{section}.{key} is not plain text")
            elif where in HEX and not _placeholder(value) and not _HEX64.fullmatch(value):
                raise PreparationError(f"{section}.{key} is not a SHA-256")
            if _placeholder(value):
                placeholders.append(f"{section}.{key}")
    return placeholders


def require_real(doc: Mapping[str, Any]) -> None:
    left = load_preparation(doc)
    if left:
        raise PreparationError(f"{len(left)} placeholder(s) left: {left[:5]}")


def missing_cost_inputs(doc: Mapping[str, Any]) -> list[str]:
    """What an infrastructure cost estimate still needs (no price here)."""
    load_preparation(doc)
    return [k for k in SHAPE["cost_inputs"] if _placeholder(doc["cost_inputs"][k])]


def stage_blockers(stage: str, completed: Mapping[str, str | None]) -> list[str]:
    """Why ``stage`` cannot start: each earlier stage must be completed with
    its owner approval reference (``completed[stage] = reference``), and the
    formal E-6 stage also needs a trusted launcher, which does not exist."""
    if stage not in STAGES:
        raise PreparationError(f"an unknown stage {stage!r}")
    blockers = [
        f"{earlier} is not completed with an owner approval reference"
        for earlier in STAGES[: STAGES.index(stage)]
        if not completed.get(earlier)
    ]
    if stage == "formal_e6":
        blockers.append("E6_NO_TRUSTED_LAUNCHER: no trusted launcher exists")
    return blockers
