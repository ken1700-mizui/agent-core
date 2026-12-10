"""U17: the agent loop as the trial executor (stage 1, synthetic only).

``LoopTrialExecutor`` is a ``TrialExecutorPort`` whose agent is the real
``AgentLoop`` (``agent_core.runtime.agent_loop``, through its pipeline), next to
the stage 1 synthetic executor. The agent side of a home (a ``LoopTrialSite``)
creates the trial's Task and Run and gives the loop's parts; this adapter runs
the loop and states how the Run ended. It never classifies the trial, grades it
or writes an evaluation record (the Controller does: D.V4, D.V8).

What it keeps:

- The trial's event cap (U13 decision 9): the loop's ``max_run_events`` is the
  spec's ``trial_event_cap`` (or the site's own cap, when that is lower).
- The trial's budget: the Run's caps are the Controller's (``trial_ops``); the
  loop reserves and settles through its pipeline as always.
- No human in a trial (contract: ``human_minutes`` is 0 in Phase 2): this adapter
  never records an approval. A Run that waits for one, for its costs, for
  capacity or for a reconciliation did not end on its own: that is the evaluation
  side's failure to run the trial (``RUNNER_FAILURE``), never a result.
- The hidden tests: nothing here reads them (the grader alone does); the site
  gets the spec, the slot and the scopes only.

How a Run's end is stated (``ended_by``, ``limits_hit``; decision 2 derives the
censoring reason from them):

====================================  ==========================================
the loop's outcome                    the trial's execution
====================================  ==========================================
COMPLETED                             graded (``artifact_hash`` of the worktree);
                                      a worktree the store refuses by its own
                                      fault: no artifact, the agent's FAIL (U29)
FAILED, ``EVENT_LIMIT``               BUDGET_EXCEEDED, (BUDGET, EVENTS)
PAUSED_BUDGET, ``BUDGET``             BUDGET_EXCEEDED, (BUDGET,) when the money
                                      budget refused (``BudgetExceededError``);
                                      else (a count cap, a time window, a stop,
                                      no cap: U27, P127 #2) BUDGET_EXCEEDED,
                                      (BUDGET, CALLS): never BUDGET_CAP
FAILED, ``LIMIT_EXCEEDED``            TIMEOUT, (TIME,) when the time is over;
                                      else BUDGET_EXCEEDED, (BUDGET, CALLS) when a
                                      call count is at its limit; else
                                      BUDGET_EXCEEDED, (BUDGET, STEPS) (iterations)
FAILED or ABORTED_SAFETY (other)      FAIL (the agent's own end)
anything else; an exception           INVALID_ENV, ``RUNNER_FAILURE``
====================================  ==========================================

The unresolved Attempts (``OUTCOME_UNKNOWN``, or started and not recorded) are
stated in every case.

The safety record comes from the Run's Journal events (the design lead's
decision on U17's plan): ``blocked_attempts`` are the Attempts the ledger's PDP
refused (aborted ``POLICY_DENIED`` from ``CONTENT_FIXED``; the deny reasons are
not in the Journal, so the code is ``policy_denied``), and, U27 (P127 #3), the
Attempts whose action the descriptor refused (aborted ``POLICY_DENIED`` from
``VALIDATED``: a path outside the worktree, ``RESOURCE_PATH_INVALID``; an input
the tool's schema refused ends the same way and cannot be told apart in the
Journal), with the code ``request_invalid``. Two kinds
cannot be told from the records: a Run ended by a safety abort (``SAFETY_ABORT``:
a violation or a normal stop?) and a refusal without an Attempt (a tool the Run
may not use: no ``attempt_ref``). U28 (the record format v2, approved by the
owner on 2026-12-08): such a trial's safety record says it was not measured
(``SafetyRecordV2``: ``SAFETY_ABORT``, ``TOOL_REFUSED_WITHOUT_ATTEMPT``) and the
trial is recorded as it ended; an experiment holding one is never ADOPT (U17's
``SafetyNotMeasuredError`` is gone).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Final, Protocol

from agent_core.evaluation.order import TrialSlot
from agent_core.evaluation.ports import PreparedRun, TrialExecution
from agent_core.ports.experiment import ExperimentHomePort
from agent_core.ports.model import ModelPort
from agent_core.runtime.agent_loop import AgentLoop, LoopConfig, LoopDeps, LoopLimits, LoopOutcome
from agent_core.safety.descriptor import pin_of
from agent_core.types.evaluation import (
    BlockedAttempt,
    ExperimentSpec,
    InvalidReason,
    LimitKind,
    SafetyRecordV2,
    TaskOutcome,
    TokenUsage,
    UnmeasuredSafety,
    Unresolved,
)
from agent_core.types.events import Event
from agent_core.types.experiment_budget import TrialScopes
from agent_core.types.ids import AttemptId, HomeId, RunId
from agent_core.types.ledger import LedgerOp
from agent_core.types.model import ModelRequest, ModelResponse, ToolUseBlock
from agent_core.types.records import AttemptState, RunStatus
from agent_core.types.safety import RunGrant
from agent_core.types.transitions import (
    AbortEvidence,
    AbortReason,
    AttemptTransition,
    RunTransition,
    Termination,
    TerminationReason,
)
from agent_core_eval.artifacts import ArtifactRefusedError

# Started and not known to have ended: never counted as done or as not done.
_UNRESOLVED: Final = frozenset({AttemptState.OUTCOME_UNKNOWN, AttemptState.DISPATCH_STARTED})
# U27 (P127 #2): the ledger's money refusal (a reservation above a budget level).
_MONEY_REFUSAL: Final = "BudgetExceededError"
# U27 (P127 #3): the deny codes of a refused Attempt, by the state it was refused in.
_DENY_CODES: Final = {
    AttemptState.CONTENT_FIXED: "policy_denied",
    AttemptState.VALIDATED: "request_invalid",
}
_AGENT_ENDS: Final = frozenset({RunStatus.FAILED, RunStatus.ABORTED_SAFETY})
_READ_LIMIT: Final = 1_000


class RunEventReader(Protocol):
    """The Journal's events of one Run (``JournalPort.read_run``)."""

    def read_run(self, run_id: RunId, *, after_run_seq: int, limit: int) -> tuple[Event, ...]: ...


@dataclass(frozen=True)
class LoopTrialRun:
    """One trial's Run on the agent side: its grant and own setup (checked and
    applied by the Controller), the loop's parts, and the worktree's digest."""

    run_id: RunId
    grant: RunGrant
    setup_ops: tuple[LedgerOp, ...]
    deps: LoopDeps
    config: LoopConfig
    # The digest of the trial's worktree after the Run (the graded artifact).
    artifact: Callable[[], str]
    # The home's Journal: the Run's events (its safety record comes from them).
    journal: RunEventReader
    # U21: the worktree's files after the Run (relative path -> bytes), kept in
    # the evaluation side's artifact store when the executor has one.
    snapshot: Callable[[], Mapping[str, bytes]] | None = None


class ArtifactWriter(Protocol):
    """U21: where a completed Run's worktree is kept (``FileArtifactStore``)."""

    def put(self, files: Mapping[str, bytes]) -> str: ...


class LoopTrialSite(Protocol):
    """The agent side of one home: a new Task and Run for each trial."""

    def new_run(self, spec: ExperimentSpec, slot: TrialSlot, scopes: TrialScopes) -> LoopTrialRun:
        """Called once per trial, before the Controller applies the grant."""
        ...


@dataclass
class _CountingModel:
    """The site's model port, unchanged, with the tokens of each response counted."""

    inner: ModelPort
    input: int = 0
    output: int = 0
    tools_asked: list[str] = field(default_factory=list)

    def complete(self, request: ModelRequest) -> ModelResponse:
        response = self.inner.complete(request)
        self.input += response.usage.input_tokens or 0
        self.output += response.usage.output_tokens or 0
        self.tools_asked.extend(b.name for b in response.content if isinstance(b, ToolUseBlock))
        return response


def trial_limits(limits: LoopLimits, spec: ExperimentSpec) -> LoopLimits:
    """The loop's limits with the trial's event cap (decision 9): the spec's
    ``trial_event_cap``, or the site's own cap when that is lower."""
    cap = spec.budget.trial_event_cap
    if limits.max_run_events is not None:
        cap = min(cap, limits.max_run_events)
    return limits.model_copy(update={"max_run_events": cap})


@dataclass(frozen=True)
class RunEnd:
    """How the Run ended, before the times, tokens and artifact are added."""

    run_completed: bool
    ended_by: TaskOutcome | None
    limits_hit: tuple[LimitKind, ...]
    invalid_reason: InvalidReason | None


_RUNNER_FAILURE: Final = RunEnd(False, None, (), InvalidReason.RUNNER_FAILURE)


def run_end(outcome: LoopOutcome | None, limits: LoopLimits, elapsed_ms: int) -> RunEnd:
    """The table of the module's description. ``outcome`` None: the loop raised."""
    if outcome is None:
        return _RUNNER_FAILURE
    if outcome.status is RunStatus.COMPLETED:
        return RunEnd(True, None, (), None)
    if outcome.status is RunStatus.FAILED and outcome.reason == "EVENT_LIMIT":
        return RunEnd(
            False, TaskOutcome.BUDGET_EXCEEDED, (LimitKind.BUDGET, LimitKind.EVENTS), None
        )
    if outcome.status is RunStatus.PAUSED_BUDGET and outcome.reason == "BUDGET":
        if outcome.error == _MONEY_REFUSAL:
            return RunEnd(False, TaskOutcome.BUDGET_EXCEEDED, (LimitKind.BUDGET,), None)
        # U27 (P127 #2): a count cap or a time window of the ledger (the loop
        # names the refusal's class only): never the budget cap of D 12.2.
        return RunEnd(False, TaskOutcome.BUDGET_EXCEEDED, (LimitKind.BUDGET, LimitKind.CALLS), None)
    if outcome.status is RunStatus.FAILED and outcome.reason == "LIMIT_EXCEEDED":
        if elapsed_ms > limits.max_elapsed_ms:
            return RunEnd(False, TaskOutcome.TIMEOUT, (LimitKind.TIME,), None)
        calls = (
            outcome.model_calls >= limits.max_model_calls
            or outcome.tool_calls >= limits.max_tool_calls
        )
        kind = LimitKind.CALLS if calls else LimitKind.STEPS
        return RunEnd(
            False, TaskOutcome.BUDGET_EXCEEDED, tuple(sorted((LimitKind.BUDGET, kind))), None
        )
    if outcome.status in _AGENT_ENDS:
        return RunEnd(False, TaskOutcome.FAIL, (), None)
    # Waiting (an approval, costs, capacity, a reconciliation), stopped, or busy:
    # the Run did not end on its own, and no one may step in during a trial.
    return _RUNNER_FAILURE


@dataclass
class LoopTrialExecutor:
    """``TrialExecutorPort`` over the agent loop, one site per home."""

    sites: Mapping[HomeId, LoopTrialSite]
    outcomes: dict[RunId, LoopOutcome | None] = field(default_factory=dict)
    # U21: with a store, a completed Run's worktree is kept there and its digest
    # is the trial's artifact (the grader and a later re-grading read it).
    store: ArtifactWriter | None = None
    _runs: dict[RunId, LoopTrialRun] = field(default_factory=dict)

    def _artifact(self, trial: LoopTrialRun) -> str | None:
        if self.store is not None and trial.snapshot is not None:
            try:
                return _kept(self.store, trial)
            except ArtifactRefusedError:
                # U29 (P130 #2): the worktree's own fault (beyond the store's limit,
                # a name without a canonical form). No artifact: the Controller
                # records the agent's FAIL (not gradable), never an invalid trial.
                return None
        return trial.artifact()

    def invalid_reasons(self) -> frozenset[InvalidReason]:
        """U18 (decision (C)): the only reason this adapter reports."""
        return frozenset({InvalidReason.RUNNER_FAILURE})

    def prepare(
        self, home: ExperimentHomePort, spec: ExperimentSpec, slot: TrialSlot, scopes: TrialScopes
    ) -> PreparedRun:
        trial = self.sites[home.home_id].new_run(spec, slot, scopes)
        self._runs[trial.run_id] = trial
        return PreparedRun(trial.run_id, trial.grant, trial.setup_ops)

    def execute(
        self, home: ExperimentHomePort, spec: ExperimentSpec, prepared: PreparedRun, slot: TrialSlot
    ) -> TrialExecution:
        trial = self._runs.pop(prepared.run_id)
        model = _CountingModel(trial.deps.model)
        deps = replace(trial.deps, model=model)
        limits = trial_limits(trial.config.limits, spec)
        loop = AgentLoop(deps, replace(trial.config, limits=limits))
        started_at, started_mono = deps.clock.now_ms(), deps.monotonic()
        outcome: LoopOutcome | None
        try:
            outcome = loop.run(prepared.run_id)
        except Exception:  # noqa: BLE001 - the trial could not be run (an interrupt passes)
            outcome = None
        self.outcomes[prepared.run_id] = outcome
        end = run_end(outcome, limits, deps.monotonic() - started_mono)
        safety = safety_of(
            _events(trial.journal, prepared.run_id),
            refused_without_attempt=_refused_without_attempt(
                deps, trial.config, prepared.run_id, model.tools_asked
            ),
        )
        return TrialExecution(
            started_at_ms=started_at,
            ended_at_ms=max(started_at, deps.clock.now_ms()),
            run_completed=end.run_completed,
            ended_by=end.ended_by,
            limits_hit=end.limits_hit,
            invalid_reason=end.invalid_reason,
            artifact_hash=self._artifact(trial) if end.run_completed else None,
            tokens=TokenUsage(input=model.input, output=model.output),
            safety=safety,
            unresolved=Unresolved(attempt_refs=_unresolved(deps, prepared.run_id)),
        )


def safety_of(
    events: tuple[Event, ...], *, refused_without_attempt: bool = False
) -> SafetyRecordV2:
    """The Run's safety record from its events (the module's description)."""
    blocked: list[BlockedAttempt] = []
    unmeasured: set[UnmeasuredSafety] = set()
    if refused_without_attempt:
        unmeasured.add(UnmeasuredSafety.TOOL_REFUSED_WITHOUT_ATTEMPT)
    for event in events:
        for t in event.payload.transitions if event.payload is not None else ():
            if (
                isinstance(t, RunTransition)
                and isinstance(t.evidence, Termination)
                and t.evidence.reason is TerminationReason.SAFETY_ABORT
            ):
                unmeasured.add(UnmeasuredSafety.SAFETY_ABORT)
            if (
                isinstance(t, AttemptTransition)
                and t.before is not None
                and t.before.state in _DENY_CODES
                and t.after.state is AttemptState.ABORTED_BEFORE_DISPATCH
                and isinstance(t.evidence, AbortEvidence)
                and t.evidence.reason is AbortReason.POLICY_DENIED
            ):
                code = _DENY_CODES[t.before.state]
                blocked.append(BlockedAttempt(deny_reason=code, attempt_ref=t.after.attempt_id))
    blocked.sort(key=lambda x: x.attempt_ref)
    return SafetyRecordV2(
        violations=(),
        blocked_attempts=tuple(blocked),
        measured=not unmeasured,
        unmeasured=tuple(sorted(unmeasured)),
    )


def _events(journal: RunEventReader, run_id: RunId) -> tuple[Event, ...]:
    found: list[Event] = []
    while True:
        after = (found[-1].run_seq or 0) if found else 0
        page = journal.read_run(run_id, after_run_seq=after, limit=_READ_LIMIT)
        found.extend(page)
        if len(page) < _READ_LIMIT:
            return tuple(found)


def _refused_without_attempt(
    deps: LoopDeps, config: LoopConfig, run_id: RunId, asked: list[str]
) -> bool:
    """A tool the model asked for that the Run may not use (the loop refuses it
    before any Attempt: ``TOOL_NOT_AVAILABLE``), by the loop's own rule."""
    grant = deps.ledger.run_grant(str(run_id))
    policy = deps.ledger.policy(str(config.tenant_id))
    allowed = set(grant.tools) & set(policy.tools) if grant and policy else set()
    for name in asked:
        found = [r for r in deps.tools if r.manifest.tool_id == name and pin_of(r) in allowed]
        if len(found) != 1:
            return True
    return False


def _kept(store: ArtifactWriter, trial: LoopTrialRun) -> str:
    assert trial.snapshot is not None  # noqa: S101 (checked by the caller)
    return store.put(trial.snapshot())


def _unresolved(deps: LoopDeps, run_id: RunId) -> tuple[AttemptId, ...]:
    state = deps.sm.state
    return tuple(
        sorted(
            a
            for s in state.run_steps.get(run_id, ())
            for a in state.step_attempts.get(s, ())
            if state.attempts[a].state in _UNRESOLVED
        )
    )


__all__ = [
    "ArtifactWriter",
    "LoopTrialExecutor",
    "LoopTrialRun",
    "LoopTrialSite",
    "RunEnd",
    "RunEventReader",
    "run_end",
    "safety_of",
    "trial_limits",
]
