"""U15a: the trial executor port (the agent side of one trial, as the Controller
sees it). ``prepare`` creates the trial's Task and Run in the home and proposes
the Run's grant and setup operations; the Controller checks and applies them
with the owner's authority (with the trial's caps). ``execute`` runs the agent
and reports how the Run ended; it never classifies the trial or writes an
evaluation record (the Controller does, D.V4, D.V8)."""

from __future__ import annotations

from collections.abc import Mapping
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


class ArtifactNotGradableError(Exception):
    """U27 (Q13 2-7): the trial's artifact cannot be graded by its own fault (the
    agent's worktree is beyond the grading bundle's limits). The Controller
    records the agent's FAIL (not gradable), never an invalid trial: an agent
    cannot turn a failure into one left out of the analysis."""


class ArtifactStorePort(Protocol):
    """U21: the evaluation side's store of trial artifacts (a trial's final
    worktree), content-addressed. ``get`` checks the digest of what it reads;
    ``bind`` names a trial's artifact once. No agent path module can reach it
    (import contracts)."""

    def get(self, digest: str) -> Mapping[str, bytes]: ...

    def has(self, digest: str) -> bool: ...

    def bind(self, trial_id: str, digest: str) -> None: ...

    def bound(self, trial_id: str) -> str | None: ...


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
