"""W24 PROTOTYPE of WP2-09 tool selection: the data model.

PROVISIONAL forward development (a mock demonstration and interface design
under the gate fallback of the W24 assignment). This is NOT the WP2-09
implementation: WP2-09 needs SG-1, the owner's approval of untrusted-code
execution and the owner decisions C-1..C-4 of
``docs/design/phase-2/specs/WP2-09_TOOLS_SPEC.md``. Nothing here is imported
by ``agent_core``; nothing here executes anything.

The shapes follow the spec's proposal (section 4.3): a selection result is a
PROPOSAL. A ``ToolCandidate`` names a pinned tool and a reason only; it holds
no Permit, reservation, receipt or token, and the runtime would still have to
run ``propose`` -> PDP -> Permit -> reservation -> Receipt -> PEP -> Sandbox.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from agent_core.types.safety import ToolPin
from agent_core.types.tools import ToolEffectClass, ToolManifest, ToolPermission

CAPABILITY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
STEP_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
DIGEST_DOMAIN = b"agent-core/w24-prototype/selection/v0\x00"


class Availability(StrEnum):
    """A mock availability report (in WP2-09: the Sandbox self-diagnostic)."""

    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    SELF_DIAGNOSTIC_FAILED = "SELF_DIAGNOSTIC_FAILED"


class ReasonCode(StrEnum):
    SELECTED = "SELECTED"
    OUTRANKED = "OUTRANKED"
    NOT_IN_GRANT = "NOT_IN_GRANT"
    PIN_MISMATCH = "PIN_MISMATCH"
    TOOL_UNAVAILABLE = "TOOL_UNAVAILABLE"
    KIND_OUT_OF_SCOPE = "KIND_OUT_OF_SCOPE"
    PENDING_OWNER_DECISION = "PENDING_OWNER_DECISION"
    NETWORK_DESTINATION = "NETWORK_DESTINATION"
    PERMISSION_NOT_PERMITTED = "PERMISSION_NOT_PERMITTED"
    EFFECT_NOT_PERMITTED = "EFFECT_NOT_PERMITTED"


class SelectionStatus(StrEnum):
    ALL_SELECTED = "ALL_SELECTED"
    UNSATISFIED = "UNSATISFIED"  # at least one step has no eligible tool


class GrantView(Protocol):
    """What selection reads from a grant: its tool pins (``RunGrant.tools``)."""

    @property
    def tools(self) -> tuple[ToolPin, ...]: ...


@dataclass(frozen=True, slots=True)
class TaskStep:
    step_id: str
    capability: str


@dataclass(frozen=True, slots=True)
class TaskInput:
    """Structured task input: ordered steps, each needing one capability, and
    the permissions and effect classes the task may use (a MOCK constraint:
    in WP2-09 the PDP decides; selection-side filtering only narrows)."""

    task_id: str
    goal: str
    steps: tuple[TaskStep, ...]
    permitted_permissions: frozenset[ToolPermission]
    permitted_effects: frozenset[ToolEffectClass]

    def __post_init__(self) -> None:
        if not self.task_id or not self.goal:
            raise ValueError("a task needs a task_id and a goal")
        if not self.steps:
            raise ValueError("a task needs at least one step")
        ids = [s.step_id for s in self.steps]
        if len(set(ids)) != len(ids):
            raise ValueError("task step ids must be unique")
        for step in self.steps:
            if not STEP_PATTERN.fullmatch(step.step_id):
                raise ValueError(f"task step id {step.step_id!r} is not a valid identifier")
            if not CAPABILITY_PATTERN.fullmatch(step.capability):
                raise ValueError(f"task capability {step.capability!r} is not a valid identifier")
        if not all(isinstance(p, ToolPermission) for p in self.permitted_permissions):
            raise ValueError("task permissions must be ToolPermission values")
        if not all(isinstance(e, ToolEffectClass) for e in self.permitted_effects):
            raise ValueError("task effects must be ToolEffectClass values")

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "goal": self.goal,
            "steps": [{"step_id": s.step_id, "capability": s.capability} for s in self.steps],
            "permitted_permissions": sorted(self.permitted_permissions),
            "permitted_effects": sorted(self.permitted_effects),
        }


@dataclass(frozen=True, slots=True)
class ToolDescription:
    """A tool capability description: the owner-registered manifest (the
    production ``ToolManifest``), the pinned artifact hash, and the declared
    capabilities. WHERE capabilities are declared is undecided (spec 4.1,
    C-2); here they sit beside the manifest, never inside it."""

    manifest: ToolManifest
    artifact_hash: str
    capabilities: tuple[str, ...]
    summary: str

    def __post_init__(self) -> None:
        if not self.capabilities or list(self.capabilities) != sorted(set(self.capabilities)):
            raise ValueError("capabilities are non-empty, sorted and unique")
        if not all(CAPABILITY_PATTERN.fullmatch(c) for c in self.capabilities):
            raise ValueError("capabilities must be valid identifiers")

    @property
    def key(self) -> str:
        return f"{self.manifest.tool_id}@{self.manifest.version}"

    @property
    def pin(self) -> ToolPin:
        return ToolPin(
            tool_id=self.manifest.tool_id,
            version=self.manifest.version,
            manifest_hash=self.manifest.manifest_hash,
            artifact_hash=self.artifact_hash,
        )

    def as_dict(self) -> dict[str, Any]:
        m = self.manifest
        return {
            "tool": self.key,
            "kind": str(m.kind),
            "capabilities": list(self.capabilities),
            "effect_class": str(m.effect_class),
            "required_permissions": [str(p) for p in m.required_permissions],
            "destinations": list(m.destinations),
            "sandbox_profile": m.sandbox_profile,
            "summary": self.summary,
        }


@dataclass(frozen=True, slots=True)
class ToolCandidate:
    """A PROPOSAL: the pinned tool chosen for a step and why. No authority."""

    step_id: str
    capability: str
    pin: ToolPin
    reason_code: ReasonCode
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "capability": self.capability,
            "pin": self.pin.model_dump(mode="json"),
            "reason_code": str(self.reason_code),
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class Rejection:
    tool: str  # tool_id@version
    reason_codes: tuple[ReasonCode, ...]
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "reason_codes": [str(c) for c in self.reason_codes],
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class StepDecision:
    step_id: str
    capability: str
    selected: ToolCandidate | None
    rejected: tuple[Rejection, ...]  # every OTHER tool declaring the capability
    note: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "capability": self.capability,
            "selected": self.selected.as_dict() if self.selected else None,
            "rejected": [r.as_dict() for r in self.rejected],
            "note": self.note,
        }


@dataclass(frozen=True, slots=True)
class ToolScreen:
    """The screening of one tool for this task (grant, pin, kind, network,
    availability, permissions, effect): eligible, or every reason it is not."""

    tool: str
    eligible: bool
    reason_codes: tuple[ReasonCode, ...]
    reasons: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "eligible": self.eligible,
            "reason_codes": [str(c) for c in self.reason_codes],
            "reasons": list(self.reasons),
        }


def canonical_digest(data: Mapping[str, Any]) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(DIGEST_DOMAIN + raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class SelectionResult:
    task_id: str
    status: SelectionStatus
    decisions: tuple[StepDecision, ...]
    unmet: tuple[str, ...]
    screening: tuple[ToolScreen, ...]
    decision_digest: str

    def _body(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "status": str(self.status),
            "proposal_only": True,  # a selection never authorizes an execution
            "decisions": [d.as_dict() for d in self.decisions],
            "unmet": list(self.unmet),
            "screening": [s.as_dict() for s in self.screening],
        }

    def recompute_digest(self) -> str:
        return canonical_digest(self._body())

    def as_dict(self) -> dict[str, Any]:
        return {**self._body(), "decision_digest": self.decision_digest}
