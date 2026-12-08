"""U15a: the trial executor port (the agent side of one trial, as the Controller
sees it). ``prepare`` creates the trial's Task and Run in the home and proposes
the Run's grant and setup operations; the Controller checks and applies them
with the owner's authority (with the trial's caps). ``execute`` runs the agent
and reports how the Run ended; it never classifies the trial or writes an
evaluation record (the Controller does, D.V4, D.V8)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from agent_core.evaluation.order import TrialSlot
from agent_core.ports.experiment import ExperimentHomePort
from agent_core.types.evaluation import (
    ExperimentSpec,
    InvalidReason,
    LimitKind,
    SafetyRecord,
    TaskOutcome,
    TokenUsage,
    Unresolved,
)
from agent_core.types.experiment_budget import TrialScopes
from agent_core.types.ids import RunId
from agent_core.types.ledger import LedgerOp
from agent_core.types.safety import RunGrant


@dataclass(frozen=True)
class PreparedRun:
    run_id: RunId
    grant: RunGrant
    setup_ops: tuple[LedgerOp, ...]


@dataclass(frozen=True)
class TrialExecution:
    """How the Run ended. ``ended_by`` is the Run's own end when it is not graded
    (TIMEOUT, BUDGET_EXCEEDED, an agent FAIL); None means the worktree is graded
    (``artifact_hash``). ``invalid_reason``: a failure of the evaluation side."""

    started_at_ms: int
    ended_at_ms: int
    run_completed: bool
    ended_by: TaskOutcome | None
    limits_hit: tuple[LimitKind, ...]
    invalid_reason: InvalidReason | None
    artifact_hash: str | None
    tokens: TokenUsage
    safety: SafetyRecord
    unresolved: Unresolved


class TrialExecutorPort(Protocol):
    def prepare(
        self, home: ExperimentHomePort, spec: ExperimentSpec, slot: TrialSlot, scopes: TrialScopes
    ) -> PreparedRun: ...

    def execute(
        self, home: ExperimentHomePort, spec: ExperimentSpec, prepared: PreparedRun, slot: TrialSlot
    ) -> TrialExecution: ...

    def invalid_reasons(self) -> frozenset[InvalidReason]:
        """U18 (decision (C)): every ``invalid_reason`` ``execute`` may report;
        the frozen spec must allow them before the experiment starts."""
        ...
