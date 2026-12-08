"""U15a: the WP2-12 Controller, stage 1: the start of an experiment and its trials
(U13 1.2 S1-S7, 1.3 T0-T8). The analysis and the decision (1.4 E1-E6) are U15b.

Every trial, in this order and with no other path (U07 3, items 1, 2, 10, 11, 24):

- T0: the home's P-2 level for a new trial; at ``LIMITED`` the experiment stops
  here (no trial record; switching homes is U15b).
- T1: ``sync_stops`` with every home of the chain; stopped: no trial.
- T2: ``admit_trial`` with the next trial's tenant, user and period.
- T3: the executor prepares the Run; its grant must name this experiment and
  these scopes, its setup operations only this Run's own scopes; the grant, the
  setup and the trial's caps (``trial_ops``) go to the ledger in one owner batch.
- T4: the executor runs the agent.
- T6: the grader grades a completed Run's worktree (the hidden tests are checked
  at their use by the grader adapter, ``grading``); a grader crash is an invalid
  trial (``GRADER_CRASH``); hidden tests that are not the named ones stop the
  experiment after the trial is recorded (``GRADING_IMPOSSIBLE``).
- T5: the trial's cost from the ledger (settled, and held per reservation), its
  journal position, the record, then its score.
- T8: an invalid trial is retried in its slot up to ``max_retries``.

The Controller never lifts a stopped budget: lifting is the owner's act alone
(U07 3 item 11), and no call here can make it.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, MutableMapping, Sequence
from dataclasses import dataclass

from pydantic import ValidationError

from agent_core.catalog import CatalogTamperedError
from agent_core.evaluation.order import TrialSlot, trial_slots
from agent_core.evaluation.plan import AnalysisPlanDoc, check_plan
from agent_core.evaluation.ports import PreparedRun, TrialExecution, TrialExecutorPort
from agent_core.evaluation.rules import trial_cost
from agent_core.ports.evaluation import EvaluationStorePort, GraderPort
from agent_core.ports.experiment import ExperimentHomePort, HomeChainPort
from agent_core.runtime import experiment_budget as eb
from agent_core.stats.cost_quality import TrialCost
from agent_core.types.capacity import CapacityLevel
from agent_core.types.cost import BudgetScopeType, ReservationState
from agent_core.types.errors import AgentCoreError, CapacityLimitedError
from agent_core.types.evaluation import (
    CostReconciliation,
    ExperimentSpec,
    FailureAttribution,
    GradingRequest,
    GradingStatus,
    HeldCost,
    InvalidReason,
    JournalRef,
    ScoreRecord,
    TaskOutcome,
    TaskSpec,
    TrialRecord,
    Validity,
)
from agent_core.types.evaluation import (
    TrialCost as RecordCost,
)
from agent_core.types.experiment_budget import TrialScopes
from agent_core.types.ids import HomeId, ReservationId, TrialId
from agent_core.types.ledger import (
    InstallRunGrant,
    LedgerOp,
    SetBudgetCap,
    SetCounterCap,
    SetRunWindow,
    SetStepCapDefault,
)

RUN = BudgetScopeType.RUN
_RUN_SCOPES = frozenset({BudgetScopeType.RUN, BudgetScopeType.TASK, BudgetScopeType.STEP})
_GRADED_OUTCOMES = frozenset({TaskOutcome.SUCCESS, TaskOutcome.PARTIAL, TaskOutcome.FAIL})
_SETTLED = frozenset(
    {
        ReservationState.USAGE_REPORTED,
        ReservationState.RECONCILED,
        ReservationState.RELEASED,
        ReservationState.VOID,
    }
)


class RunnerError(AgentCoreError):
    """The Runner cannot go on with certainty (a wrong grant, setup or record):
    refused, nothing more is applied (fail closed)."""

    code = "RUNNER_REFUSED"


class ExperimentStopped(AgentCoreError):  # noqa: N818 (a stop, not a fault)
    """The experiment stops before its next trial (``reason``); the owner decides."""

    code = "EXPERIMENT_STOPPED"

    def __init__(self, reason: str, *, scopes: tuple[tuple[str, str], ...] = ()) -> None:
        super().__init__(reason)
        self.reason = reason
        self.scopes = scopes


@dataclass(frozen=True)
class RunReport:
    trials: tuple[TrialRecord, ...]
    stopped: str | None
    scopes: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class _Graded:
    outcome: TaskOutcome
    status: GradingStatus
    invalid: InvalidReason | None
    attribution: FailureAttribution | None
    score: ScoreRecord | None
    stop: str | None


class Controller:
    def __init__(
        self,
        *,
        chain: HomeChainPort,
        store: EvaluationStorePort,
        executor: TrialExecutorPort,
        grader: GraderPort,
        homes: MutableMapping[HomeId, ExperimentHomePort],
        scopes: Callable[[], TrialScopes],
        new_trial_id: Callable[[], TrialId],
    ) -> None:
        self._chain = chain
        self._store = store
        self._executor = executor
        self._grader = grader
        self._homes = homes
        self._scopes = scopes
        self._new_trial_id = new_trial_id

    # ------------------------------------------------------------ the start (S1-S7)

    def start(
        self,
        spec: ExperimentSpec,
        plan: AnalysisPlanDoc,
        tasks: Sequence[TaskSpec],
        first_home: ExperimentHomePort,
    ) -> None:
        """S3, S4, S6: the plan binds the spec; the tasks are registered and the
        spec frozen (both idempotent); the first home is opened (S5: the chain's
        lock is held by the open ``HomeChainPort`` for the Runner's life)."""
        check_plan(spec, plan)
        for task in tasks:
            self._store.register_task(task)
        self._store.freeze(spec)
        eb.start(self._chain, first_home, spec)
        self._homes[first_home.home_id] = first_home

    # ------------------------------------------------------------ the trials (T0-T8)

    def run(self, spec: ExperimentSpec, plan: AnalysisPlanDoc) -> RunReport:
        """Every slot not yet done, in the registered order; stops at the first
        refusal (the report names it). A slot is done when it has a valid trial
        or no retry is left (a restart goes on from the store)."""
        check_plan(spec, plan)
        done: list[TrialRecord] = []
        for slot in trial_slots(spec):
            last = self._last_of(spec, slot)
            if last is not None and (
                last.validity is Validity.VALID or self._retries(spec) >= spec.budget.max_retries
            ):
                continue
            try:
                done += self._slot(spec, slot, None if last is None else last.trial_id)
            except ExperimentStopped as stop:
                return RunReport(tuple(done), stop.reason, stop.scopes)
        return RunReport(tuple(done), None)

    def _last_of(self, spec: ExperimentSpec, slot: TrialSlot) -> TrialRecord | None:
        chain = [
            t
            for t in self._store.trials(spec.experiment_id)
            if (str(t.task_ref), str(t.config_hash), t.repeat_index) == slot.key
        ]
        if not chain:
            return None
        retried = {str(t.retry_of) for t in chain if t.retry_of is not None}
        tips = [t for t in chain if str(t.trial_id) not in retried]
        return tips[-1]

    def _retries(self, spec: ExperimentSpec) -> int:
        return sum(1 for t in self._store.trials(spec.experiment_id) if t.retry_of is not None)

    def _slot(
        self, spec: ExperimentSpec, slot: TrialSlot, retry_of: TrialId | None
    ) -> list[TrialRecord]:
        made: list[TrialRecord] = []
        while True:
            record = self._trial(spec, slot, retry_of)
            made.append(record)
            if record.validity is Validity.VALID:
                return made
            if self._retries(spec) >= spec.budget.max_retries:
                return made
            retry_of = record.trial_id

    def _tip(self, spec: ExperimentSpec) -> ExperimentHomePort:
        tip = eb.state(self._chain, spec.experiment_id).tip
        if tip is None or tip.home_id not in self._homes:
            raise RunnerError("the experiment's open home is not given")
        return self._homes[tip.home_id]

    def _trial(
        self, spec: ExperimentSpec, slot: TrialSlot, retry_of: TrialId | None
    ) -> TrialRecord:
        home = self._tip(spec)
        # T0 (U13 decision 1): no new trial at the P-2 limit (U15b: switch homes).
        if home.new_work_level(spec.budget.trial_event_cap) is CapacityLevel.LIMITED:
            raise ExperimentStopped("CAPACITY_LIMITED")
        # T1 (U07 3 item 10): every home of the chain, before admit_trial.
        if eb.sync_stops(self._chain, self._homes, spec):
            raise ExperimentStopped("BUDGET_STOPPED")
        # T2: the next trial's scopes (U14).
        scopes = self._scopes()
        try:
            eb.admit_trial(self._chain, home, spec, scopes=scopes)
        except eb.ExperimentBudgetError as exc:
            raise ExperimentStopped(f"NOT_ADMITTED:{exc}", scopes=exc.scopes) from None
        # T3: the Run, its grant and setup checked, then applied with the trial's caps.
        prepared = self._executor.prepare(home, spec, slot, scopes)
        _check_prepared(spec, scopes, prepared)
        try:
            home.apply_owner(
                InstallRunGrant(op="install_run_grant", grant=prepared.grant),
                *prepared.setup_ops,
                *eb.trial_ops(spec, prepared.run_id),
            )
        except CapacityLimitedError:
            raise ExperimentStopped("CAPACITY_LIMITED") from None
        # T4
        execution = self._executor.execute(home, spec, prepared, slot)
        trial_id = self._new_trial_id()
        # T6
        graded = self._grade(spec, slot, execution, trial_id)
        if (
            graded.invalid is not None
            and graded.invalid not in spec.classification.allowed_invalid_reasons
        ):
            raise ExperimentStopped(f"INVALID_REASON_NOT_ALLOWED:{graded.invalid.value}")
        # T5
        record = self._record(spec, slot, home, prepared, execution, trial_id, graded, retry_of)
        self._store.append_trial(record)
        if graded.score is not None:
            self._store.append_score(graded.score)
        if graded.stop is not None:
            raise ExperimentStopped(graded.stop)
        return record

    def _grade(
        self, spec: ExperimentSpec, slot: TrialSlot, execution: TrialExecution, trial_id: TrialId
    ) -> _Graded:
        agent = FailureAttribution.AGENT
        env = FailureAttribution.ENV
        graded_ok = GradingStatus.GRADED
        if execution.invalid_reason is not None:
            return _Graded(
                TaskOutcome.INVALID_ENV, graded_ok, execution.invalid_reason, env, None, None
            )
        if execution.ended_by is not None:
            return _Graded(execution.ended_by, graded_ok, None, agent, None, None)
        if execution.artifact_hash is None:  # nothing to grade: the agent's FAIL
            return _Graded(TaskOutcome.FAIL, GradingStatus.NOT_GRADABLE, None, agent, None, None)
        request = GradingRequest(
            trial_id=trial_id,
            experiment_id=spec.experiment_id,
            task_ref=slot.task_ref,
            artifact_hash=execution.artifact_hash,
            grader_version=spec.grader_version,
        )
        try:
            score = self._grader.grade(request)
        except CatalogTamperedError:  # U13 decision 5: recorded, then the experiment stops
            return _Graded(
                TaskOutcome.INVALID_ENV,
                GradingStatus.NOT_GRADABLE,
                InvalidReason.GRADING_IMPOSSIBLE,
                env,
                None,
                "HIDDEN_TESTS_MISMATCH",
            )
        except Exception:  # noqa: BLE001 - any failure of the grader is the evaluation side's
            return _Graded(
                TaskOutcome.INVALID_ENV, graded_ok, InvalidReason.GRADER_CRASH, env, None, None
            )
        if (
            score.trial_id != trial_id
            or score.experiment_id != spec.experiment_id
            or score.grader_version != spec.grader_version
            or score.task_outcome not in _GRADED_OUTCOMES
        ):
            raise RunnerError("the grader's score is not this trial's grading")
        attribution = None if score.task_outcome is TaskOutcome.SUCCESS else agent
        return _Graded(score.task_outcome, score.grading_status, None, attribution, score, None)

    def _record(
        self,
        spec: ExperimentSpec,
        slot: TrialSlot,
        home: ExperimentHomePort,
        prepared: PreparedRun,
        execution: TrialExecution,
        trial_id: TrialId,
        graded: _Graded,
        retry_of: TrialId | None,
    ) -> TrialRecord:
        run = str(prepared.run_id)
        usage = home.scope_usage(RUN, run)
        held = tuple(
            HeldCost(reservation_ref=ReservationId(rid), xtu=micro)
            for rid, micro in home.held(RUN, run)
        )
        seq, head = home.journal_head()
        if head is None:
            raise RunnerError("the trial left no journal position")
        try:
            return TrialRecord(
                trial_id=trial_id,
                experiment_id=spec.experiment_id,
                config_hash=slot.config_hash,
                task_ref=slot.task_ref,
                repeat_index=slot.repeat_index,
                order_index=slot.order_index,
                seed=slot.seed,
                run_id=prepared.run_id,
                journal_ref=JournalRef(home_id=home.home_id, tenant_seq=seq, head_hash=head),
                started_at_ms=execution.started_at_ms,
                ended_at_ms=execution.ended_at_ms,
                wall_ms=execution.ended_at_ms - execution.started_at_ms,
                task_outcome=graded.outcome,
                safety=execution.safety,
                failure_attribution=graded.attribution,
                invalid_reason=graded.invalid,
                tokens=execution.tokens,
                cost=RecordCost(settled_xtu=usage.spent_micro, held=held),
                human_minutes=0,
                unresolved=execution.unresolved,
                grading_status=graded.status,
                limits_hit=tuple(sorted(set(execution.limits_hit))),
                run_completed=execution.run_completed,
                retry_of=retry_of,
                classification_rules_hash=spec.classification.rules_hash(),
            )
        except ValidationError as exc:
            raise RunnerError(f"the trial cannot be recorded as reported: {exc}") from None

    # ------------------------------------------------------------ after the trials

    def reconcile_holds(self, spec: ExperimentSpec) -> tuple[CostReconciliation, ...]:
        """T5, later: each held reservation of a trial that its home's ledger has
        settled since is reconciled once (contract 2.5). A settlement above the
        hold is not written (the store refuses it): the experiment stops there."""
        done = {
            (str(r.trial_id), str(r.reservation_ref))
            for r in self._store.reconciliations(spec.experiment_id)
        }
        written: list[CostReconciliation] = []
        for trial in self._store.trials(spec.experiment_id):
            if trial.journal_ref is None:
                continue
            home = self._homes.get(trial.journal_ref.home_id)
            if home is None:
                raise RunnerError("a trial's home is not given")
            for hold in trial.cost.held:
                if (str(trial.trial_id), str(hold.reservation_ref)) in done:
                    continue
                view = home.reservation(str(hold.reservation_ref))
                if view is None or view.state not in _SETTLED or not view.spent_known:
                    continue
                if view.spent_micro > hold.xtu:
                    raise ExperimentStopped("RECONCILIATION_ABOVE_HOLD")
                evidence = hashlib.sha256(view.model_dump_json().encode()).hexdigest()
                record = CostReconciliation(
                    trial_id=trial.trial_id,
                    reservation_ref=hold.reservation_ref,
                    settled_xtu=view.spent_micro,
                    released_xtu=hold.xtu - view.spent_micro,
                    evidence_ref="sha256:" + evidence,
                )
                self._store.append_reconciliation(record)
                written.append(record)
        return tuple(written)

    def trial_costs(self, spec: ExperimentSpec) -> tuple[tuple[TrialCost, ...], int]:
        """T7 (U07 3 item 12; U13 decision 2): the D 12.2 costs of the valid
        trials, and how many valid trials still wait for a hold's reconciliation."""
        recs = self._store.reconciliations(spec.experiment_id)
        costs: list[TrialCost] = []
        waiting = 0
        for trial in self._store.trials(spec.experiment_id):
            if trial.validity is not Validity.VALID:
                continue
            cost = trial_cost(trial, recs, spec.classification)
            if cost is None:
                waiting += 1
            else:
                costs.append(cost)
        return tuple(costs), waiting


def _check_prepared(spec: ExperimentSpec, scopes: TrialScopes, prepared: PreparedRun) -> None:
    """T3 (U07 3 item 1): the grant names this experiment, the admitted scopes and
    the prepared Run; the setup touches only this Run's own scopes (its Run,
    Task, Steps and window), never a shared scope or the experiment's caps."""
    g = prepared.grant
    if g.experiment_id != spec.experiment_id:
        raise RunnerError("the Run's grant does not name the experiment")
    if (g.tenant_id, g.user_id, g.period_id) != (
        scopes.tenant_id,
        scopes.user_id,
        scopes.period_id,
    ):
        raise RunnerError("the Run's grant is not in the admitted tenant, user and period")
    if g.run_id != prepared.run_id:
        raise RunnerError("the grant is not the prepared Run's")
    for op in prepared.setup_ops:
        if not _own_setup(op, prepared):
            raise RunnerError(f"a setup operation outside the Run: {op.op}")


def _own_setup(op: LedgerOp, prepared: PreparedRun) -> bool:
    run, task = str(prepared.run_id), str(prepared.grant.task_id)
    if isinstance(op, (SetBudgetCap, SetCounterCap)):
        if op.scope_type is BudgetScopeType.RUN:
            return op.scope_id == run
        if op.scope_type is BudgetScopeType.TASK:
            return op.scope_id == task
        return op.scope_type in _RUN_SCOPES  # a Step of the Run
    if isinstance(op, (SetRunWindow, SetStepCapDefault)):
        return str(op.run_id) == run
    return False
