"""U15a, U15b: the WP2-12 Controller, stage 1: the start of an experiment, its
trials (U13 1.2 S1-S7, 1.3 T0-T8), the analysis and the decision (1.4 E1-E6).

Every trial, in this order and with no other path (U07 3, items 1, 2, 10, 11, 24):

- T0 (U15b, U07 3 item 9): the tip is switched between trials when a new
  trial's events would reach its P-2 limit or its work units
  (``events_per_home``) have no room for a whole trial: closed, its one
  successor opened (a home from the home provider), never above ``max_homes``.
  Without a provider, at the last home, or when the home is already at its
  limit (closing lowers caps, new work under the P-2 rule) the experiment stops
  here (no trial record).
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

After the trials (E1-E6, U15b): carried holds resolved and holds reconciled,
the plan checked, the registered analysis over the store as it is, its record
(not written when a ``Ppm`` cannot hold it: U13 decision 4 awaits the owner),
then the registered decision on that analysis while it is the latest.

The Controller never lifts a stopped budget: lifting is the owner's act alone
(U07 3 item 11), and no call here can make it.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable, MutableMapping, Sequence
from dataclasses import dataclass

from pydantic import ValidationError

from agent_core.catalog import CatalogTamperedError
from agent_core.evaluation.analysis import (
    PRIMARY_METRIC,
    analysis_record_v2,
    degenerate,
    safety_measured,
    task_pairs,
    verdict_of_decision,
)
from agent_core.evaluation.order import TrialSlot, trial_slots
from agent_core.evaluation.plan import AnalysisPlanDoc, AnalysisPlanError, check_plan
from agent_core.evaluation.ports import (
    ArtifactNotGradableError,
    ArtifactStorePort,
    PreparedRun,
    TrialExecution,
    TrialExecutorPort,
)
from agent_core.evaluation.rules import trial_cost
from agent_core.ports.evaluation import EvaluationStorePort, GraderPort
from agent_core.ports.experiment import ExperimentHomePort, HomeChainPort
from agent_core.runtime import experiment_budget as eb
from agent_core.stats.cost_quality import TrialCost
from agent_core.stats.engine import AnalysisOutput, analyse, decide
from agent_core.types.capacity import CapacityLevel
from agent_core.types.cost import BudgetScopeType, CounterKind, ReservationState
from agent_core.types.errors import AgentCoreError, CapacityLimitedError
from agent_core.types.evaluation import (
    AnalysisResultV2,
    CostReconciliation,
    Decision,
    ExperimentSpec,
    FailureAttribution,
    GradingRequest,
    GradingStatus,
    HeldCost,
    InvalidReason,
    JournalRef,
    SafetyRecordV2,
    ScoreRecord,
    TaskOutcome,
    TaskSpec,
    TokenUsage,
    TrialRecord,
    TrialRecordV2,
    UnmeasuredSafety,
    Unresolved,
    Validity,
)
from agent_core.types.evaluation import (
    TrialCost as RecordCost,
)
from agent_core.types.experiment_budget import RunFacts, TrialScopes
from agent_core.types.ids import AttemptId, HomeId, ReservationId, RunId, TenantId, TrialId, UserId
from agent_core.types.ledger import (
    InstallRunGrant,
    LedgerOp,
    SetBudgetCap,
    SetCounterCap,
    SetRunWindow,
    SetStepCapDefault,
)

RUN = BudgetScopeType.RUN
# U16 (the design lead's decision on U15b): a home is switched while there is
# room for the next trial and for its closing as well, so it is closed before its
# P-2 limit (a closing lowers caps: new work under the P-2 rule). The closing
# writes no journal event (measured). U24 (P125 #3, the design lead's decision):
# the room is not a number set by hand but one that keeps
#   MAX_OPERATION_EVENTS + TRIAL_TASK_EVENTS + RESERVE_SLACK_MIN <= CLOSE_RESERVE_EVENTS
# where MAX_OPERATION_EVENTS is the most a Run ends above its cap (one
# operation's events and its end: 14, U17's table, the resume too since U19,
# U13 decision 9 as a rule) and TRIAL_TASK_EVENTS the events a trial writes for
# its Task outside the Run (1, measured). Tests check both against the runtime.
MAX_OPERATION_EVENTS = 14
TRIAL_TASK_EVENTS = 1
RESERVE_SLACK_MIN = 8
CLOSE_RESERVE_EVENTS = 32
# U18 (Q11 #1.2, the design lead's decision (C)): the invalid reasons the
# Controller itself may record (a stopped trial, a grader's failure, hidden tests
# that are not the named ones). The frozen spec must allow them and the
# executor's own (``invalid_reasons``) before the experiment starts.
CONTROLLER_INVALID_REASONS = frozenset(
    {
        InvalidReason.GRADER_CRASH,
        InvalidReason.GRADING_IMPOSSIBLE,
        InvalidReason.RUNNER_FAILURE,
    }
)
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


class _ReportRefusedError(RunnerError):
    """U29 (Q16 3-2): the executor's report cannot be recorded as a trial (it
    breaks the record's rules). The Run is recorded as a stopped trial first."""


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
    error: str | None = None  # U18: recorded, then refused (``RunnerError``)


class Controller:
    def __init__(
        self,
        *,
        chain: HomeChainPort,
        store: EvaluationStorePort,
        executor: TrialExecutorPort,
        grader: GraderPort,
        homes: MutableMapping[HomeId, ExperimentHomePort],
        tenant_id: TenantId,
        user_id: UserId,
        period: Callable[[], str],
        new_trial_id: Callable[[], TrialId],
        open_home: Callable[[HomeId], ExperimentHomePort] | None = None,
        artifacts: ArtifactStorePort | None = None,
    ) -> None:
        """``open_home``: the home of a given id for a switch (U15b); without
        it the experiment stops when its home is full. U16 (P123 #9): the next
        trial's scopes are made here from the Runner's settings (its tenant and
        user, the owner's current period), never a value a caller passes per
        trial; the grant must name the same (T3)."""
        self._open_home = open_home
        self._tenant_id = tenant_id
        self._user_id = user_id
        self._period = period
        self._chain = chain
        self._store = store
        self._executor = executor
        self._grader = grader
        self._homes = homes
        self._new_trial_id = new_trial_id
        self._unscored: dict[str, ScoreRecord] = {}
        # U21: the trial artifacts (None: none kept; a lost score then stops).
        self._artifacts = artifacts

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
        self._check_reasons(spec)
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
        try:
            self._v2_only(spec)
            self._check_reasons(spec)
            self._rescore(spec)
            done += self._recover(spec)
        except ExperimentStopped as stop:
            return RunReport(tuple(done), stop.reason, stop.scopes)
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

    def _check_reasons(self, spec: ExperimentSpec) -> None:
        """U18 (decision (C)): every invalid reason a trial may be recorded with
        is one the frozen spec allows, or nothing starts (no cost is used)."""
        needed = CONTROLLER_INVALID_REASONS | self._executor.invalid_reasons()
        missing = sorted(needed - set(spec.classification.allowed_invalid_reasons))
        if missing:
            raise ExperimentStopped(
                "INVALID_REASONS_NOT_ALLOWED:" + ",".join(r.value for r in missing)
            )

    def _rescore(self, spec: ExperimentSpec) -> None:
        """U18 (Q11 #1.3): a score this Controller graded but could not write is
        written again (idempotent). A graded valid trial without a score that
        cannot be written again (another process graded it) is graded again
        from its bound artifact (U21, ``_regrade``); without an artifact store
        the experiment stops (``SCORE_MISSING``)."""
        have = {str(x.trial_id) for x in self._store.scores(spec.experiment_id)}
        for trial in self._store.trials(spec.experiment_id):
            key = str(trial.trial_id)
            if key in have or not _needs_score(trial):
                continue
            pending = self._unscored.get(key)
            if pending is None:
                pending = self._regrade(spec, trial)
            self._store.append_score(pending)
            have.add(key)
            self._unscored.pop(key, None)

    def _regrade(self, spec: ExperimentSpec, trial: TrialRecord) -> ScoreRecord:
        """U21 (U18 2.3): grade again a trial whose score is lost, from its bound
        artifact: the stored bytes are checked against the bound digest before
        the grader sees the digest; the score must be the trial's grading and
        give the recorded outcome. Anything else stops the experiment."""
        if self._artifacts is None:
            raise ExperimentStopped("SCORE_MISSING")
        try:
            digest = self._artifacts.bound(str(trial.trial_id))
            if digest is None or not self._artifacts.has(digest):
                raise ExperimentStopped("ARTIFACT_MISSING")
            # U28 (U25 7, Q13 1-4): the record names the artifact too; both must agree
            if isinstance(trial, TrialRecordV2) and trial.artifact_ref != digest:
                raise ExperimentStopped("ARTIFACT_MISMATCH")
            self._artifacts.get(digest)  # its bytes are the named ones
        except ExperimentStopped:
            raise
        except Exception:  # noqa: BLE001 - a store that cannot give the checked bytes
            raise ExperimentStopped("ARTIFACT_MISMATCH") from None
        request = GradingRequest(
            trial_id=trial.trial_id,
            experiment_id=spec.experiment_id,
            task_ref=trial.task_ref,
            artifact_hash=digest,
            grader_version=spec.grader_version,
        )
        try:
            score = self._grader.grade(request)
        except Exception:  # noqa: BLE001 - the grader's failure
            raise ExperimentStopped("REGRADE_FAILED") from None
        if (
            score.trial_id != trial.trial_id
            or score.experiment_id != spec.experiment_id
            or score.grader_version != spec.grader_version
            or score.task_outcome is not trial.task_outcome
        ):
            raise ExperimentStopped("REGRADE_MISMATCH")
        return score

    def _recover(self, spec: ExperimentSpec) -> list[TrialRecord]:
        """U18 (U13 1.5, Q11 #1.2): a Run with the experiment's grant and no trial
        record stopped in the middle of its trial. The Controller runs the slots
        in order and stops at the first failure, so it is the trial of the first
        slot not done: recorded first (``RUNNER_FAILURE``, its ledger cost, never
        zero), then the slot goes on with a new Run. More than one: stop."""
        recorded = {str(t.run_id) for t in self._store.trials(spec.experiment_id)}
        stopped = [
            (home, run)
            for home in self._chain_homes(spec)
            for run in home.experiment_runs(spec.experiment_id)
            if str(run) not in recorded
        ]
        if not stopped:
            return []
        slot = self._next_slot(spec)
        if len(stopped) > 1 or slot is None:
            raise ExperimentStopped("UNRECORDED_RUNS")
        home, run = stopped[0]
        last = self._last_of(spec, slot)
        record = self._stopped(spec, slot, home, run, None if last is None else last.trial_id)
        self._store.append_trial(record)
        return [record]

    def _chain_homes(self, spec: ExperimentSpec) -> list[ExperimentHomePort]:
        homes: list[ExperimentHomePort] = []
        for opening in eb.state(self._chain, spec.experiment_id).openings:
            home = self._homes.get(opening.home_id)
            if home is None:
                raise RunnerError("a home of the experiment is not given")
            homes.append(home)
        return homes

    def _next_slot(self, spec: ExperimentSpec) -> TrialSlot | None:
        for slot in trial_slots(spec):
            last = self._last_of(spec, slot)
            if last is None or (
                last.validity is not Validity.VALID
                and self._retries(spec) < spec.budget.max_retries
            ):
                return slot
        return None

    def _stopped(
        self,
        spec: ExperimentSpec,
        slot: TrialSlot,
        home: ExperimentHomePort,
        run: RunId,
        retry_of: TrialId | None,
    ) -> TrialRecord:
        """The record of a trial that stopped in the middle (U13 1.5): invalid
        (``RUNNER_FAILURE``), its cost from the ledger (never zero), its unknown
        Attempts unresolved, no tokens. Its safety was not measured
        (``is_stopped_trial``): no decision on an experiment holding one is
        ADOPT (the U17 rule)."""
        facts = home.run_facts(run)
        if facts is None:
            raise RunnerError("the stopped trial's Run is not in its home")
        execution = TrialExecution(
            started_at_ms=facts.created_at_ms,
            ended_at_ms=max(facts.created_at_ms, facts.status_since_ms),
            run_completed=False,
            ended_by=None,
            limits_hit=(),
            invalid_reason=InvalidReason.RUNNER_FAILURE,
            artifact_hash=None,
            tokens=TokenUsage(input=0, output=0),
            safety=SafetyRecordV2(  # U28: not measured (the Run stopped in the middle)
                violations=(),
                blocked_attempts=(),
                measured=False,
                unmeasured=(UnmeasuredSafety.TRIAL_STOPPED,),
            ),
            unresolved=Unresolved(attempt_refs=tuple(AttemptId(a) for a in facts.unknown_attempts)),
        )
        graded = _Graded(
            TaskOutcome.INVALID_ENV,
            GradingStatus.GRADED,  # as every invalid trial (NOT_GRADABLE is not allowed)
            InvalidReason.RUNNER_FAILURE,
            FailureAttribution.ENV,
            None,
            None,
        )
        return self._record(
            spec, slot, home, run, execution, self._new_trial_id(), graded, retry_of
        )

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
        # T0 (U13 decision 1, U07 3 item 9): switch homes between trials.
        if self._full(spec, home) is not None:
            home = self._switch(spec, home)
        # T1 (U07 3 item 10): every home of the chain, before admit_trial.
        if eb.sync_stops(self._chain, self._homes, spec):
            raise ExperimentStopped("BUDGET_STOPPED")
        # T2: the next trial's scopes (U14), from the settings (U16).
        scopes = TrialScopes(
            tenant_id=self._tenant_id, user_id=self._user_id, period_id=self._period()
        )
        try:
            eb.admit_trial(self._chain, home, spec, scopes=scopes)
        except eb.ExperimentBudgetError as exc:
            raise ExperimentStopped(f"NOT_ADMITTED:{exc}", scopes=exc.scopes) from None
        # T3: the Run, its grant and setup checked, then applied with the trial's caps.
        prepared = self._executor.prepare(home, spec, slot, scopes)
        _check_prepared(spec, scopes, prepared, home.run_facts(prepared.run_id))
        try:
            home.apply_owner(
                InstallRunGrant(op="install_run_grant", grant=prepared.grant),
                *prepared.setup_ops,
                *eb.trial_ops(spec, prepared.run_id),
            )
        except CapacityLimitedError:
            raise ExperimentStopped("CAPACITY_LIMITED") from None
        # T4 (U18, U13 1.5): a failure after the Run started is recorded first.
        try:
            execution = self._executor.execute(home, spec, prepared, slot)
        except Exception:
            self._store.append_trial(self._stopped(spec, slot, home, prepared.run_id, retry_of))
            raise
        # U29 (Q16 3-2): a report that breaks the artifact rules is recorded at
        # once as a stopped trial, before its artifact is bound or graded.
        if execution.artifact_hash is not None and not execution.run_completed:
            self._store.append_trial(self._stopped(spec, slot, home, prepared.run_id, retry_of))
            raise RunnerError(
                "the trial cannot be recorded as reported: only a completed Run has an artifact"
            )
        trial_id = self._new_trial_id()
        # U21: a gradable artifact is bound to its trial before it is graded.
        if self._artifacts is not None and execution.artifact_hash is not None:
            try:
                self._artifacts.bind(str(trial_id), execution.artifact_hash)
            except Exception:  # noqa: BLE001 - the store's refusal: recorded, then refused
                self._store.append_trial(self._stopped(spec, slot, home, prepared.run_id, retry_of))
                raise RunnerError("the trial's artifact is not in the store") from None
        # T6
        graded = self._grade(spec, slot, execution, trial_id)
        if (
            graded.invalid is not None
            and graded.invalid not in spec.classification.allowed_invalid_reasons
        ):
            raise ExperimentStopped(f"INVALID_REASON_NOT_ALLOWED:{graded.invalid.value}")
        # T5
        try:
            record = self._record(
                spec, slot, home, prepared.run_id, execution, trial_id, graded, retry_of
            )
        except _ReportRefusedError:
            # U29 (Q16 3-2): the Run is recorded at once (a stopped trial), never
            # left for the next run's recovery; then the report is refused.
            self._store.append_trial(self._stopped(spec, slot, home, prepared.run_id, retry_of))
            raise
        self._store.append_trial(record)
        if graded.score is not None:
            try:
                self._store.append_score(graded.score)
            except Exception:
                self._unscored[str(trial_id)] = graded.score  # written again by the next run
                raise
        if graded.error is not None:
            raise RunnerError(graded.error)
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
        except ArtifactNotGradableError:  # U27 (Q13 2-7): the agent's worktree, its FAIL
            return _Graded(TaskOutcome.FAIL, GradingStatus.NOT_GRADABLE, None, agent, None, None)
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
            # U18 (Q11 #1.2): recorded as the grader's failure, then refused.
            return _Graded(
                TaskOutcome.INVALID_ENV,
                graded_ok,
                InvalidReason.GRADER_CRASH,
                env,
                None,
                None,
                "the grader's score is not this trial's grading",
            )
        attribution = None if score.task_outcome is TaskOutcome.SUCCESS else agent
        return _Graded(score.task_outcome, score.grading_status, None, attribution, score, None)

    def _record(
        self,
        spec: ExperimentSpec,
        slot: TrialSlot,
        home: ExperimentHomePort,
        run_id: RunId,
        execution: TrialExecution,
        trial_id: TrialId,
        graded: _Graded,
        retry_of: TrialId | None,
    ) -> TrialRecord:
        run = str(run_id)
        usage = home.scope_usage(RUN, run)
        held = tuple(
            HeldCost(reservation_ref=ReservationId(rid), xtu=micro)
            for rid, micro in home.held(RUN, run)
        )
        seq, head = home.journal_head()
        if head is None:
            raise RunnerError("the trial left no journal position")
        try:
            return TrialRecordV2(
                trial_id=trial_id,
                experiment_id=spec.experiment_id,
                config_hash=slot.config_hash,
                task_ref=slot.task_ref,
                repeat_index=slot.repeat_index,
                order_index=slot.order_index,
                seed=slot.seed,
                run_id=run_id,
                journal_ref=JournalRef(home_id=home.home_id, tenant_seq=seq, head_hash=head),
                started_at_ms=execution.started_at_ms,
                ended_at_ms=execution.ended_at_ms,
                wall_ms=execution.ended_at_ms - execution.started_at_ms,
                task_outcome=graded.outcome,
                safety=_safety_of(execution, graded),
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
                artifact_ref=execution.artifact_hash,  # U28 (U21, U25 3.4)
            )
        except ValidationError as exc:
            raise _ReportRefusedError(f"the trial cannot be recorded as reported: {exc}") from None

    # ------------------------------------------------------------ the homes (T0)

    def _full(self, spec: ExperimentSpec, home: ExperimentHomePort) -> str | None:
        """Why the home takes no new trial, or None: its P-2 level for a trial's
        events, or its work units (the experiment's ``events_per_home``)."""
        room = spec.budget.trial_event_cap + CLOSE_RESERVE_EVENTS  # U16: and its closing
        if home.new_work_level(room) is CapacityLevel.LIMITED:
            return "CAPACITY_LIMITED"
        counter = home.counter(
            BudgetScopeType.EXPERIMENT, str(spec.experiment_id), CounterKind.WORK_UNITS
        )
        if counter is not None and counter.cap - counter.used < spec.budget.trial_event_cap:
            return "HOME_FULL"
        return None

    def _switch(self, spec: ExperimentSpec, home: ExperimentHomePort) -> ExperimentHomePort:
        reason = self._full(spec, home) or "HOME_FULL"
        tip = eb.state(self._chain, spec.experiment_id).tip
        if self._open_home is None or tip is None or tip.index + 2 > spec.budget.max_homes:
            raise ExperimentStopped(reason if self._open_home is None else "MAX_HOMES")
        invalid, retried = self._home_costs(spec, home)
        try:
            closing = eb.close(
                self._chain, home, spec, invalid_trial_xtu=invalid, retry_xtu=retried
            )
            successor = self._open_home(closing.successor_home_id)
            eb.open_successor(self._chain, successor, spec, previous=home)
        except eb.ExperimentBudgetError as exc:
            raise ExperimentStopped(f"NOT_SWITCHED:{exc}", scopes=exc.scopes) from None
        except CapacityLimitedError:
            # Closing lowers the caps (SetBudgetCap: new work under the P-2 rule):
            # a home already at its limit cannot be closed; the owner decides.
            raise ExperimentStopped("CAPACITY_LIMITED") from None
        self._homes[successor.home_id] = successor
        again = self._full(spec, successor)
        if again is not None:
            raise ExperimentStopped(again)
        return successor

    def _home_costs(self, spec: ExperimentSpec, home: ExperimentHomePort) -> tuple[int, int]:
        """The closing's invalid and retried trials' settled costs in this home
        (contract 2.4, 7.3). A retry that is invalid is counted once, as invalid:
        the two are parts of the settled total (``close`` checks their sum)."""
        invalid = retried = 0
        for t in self._store.trials(spec.experiment_id):
            if t.journal_ref is None or t.journal_ref.home_id != home.home_id:
                continue
            if t.validity is Validity.INVALID:
                invalid += t.cost.settled_xtu
            elif t.retry_of is not None:
                retried += t.cost.settled_xtu
        return invalid, retried

    def resolve_carried(self, spec: ExperimentSpec) -> int:
        """Carried holds whose origin home has settled them, resolved in the tip
        (contract 7.4, U07 3 item 5); the others wait. The count resolved."""
        st = eb.state(self._chain, spec.experiment_id)
        if st.tip is None or st.tip_closing is not None:
            return 0
        tip = self._homes.get(st.tip.home_id)
        if tip is None:
            raise RunnerError("the experiment's open home is not given")
        done = 0
        for hold in st.unresolved:
            origin = self._homes.get(hold.origin_home_id)
            if origin is None:
                raise RunnerError("a carried hold's origin home is not given")
            view = origin.reservation(str(hold.reservation_id))
            if (
                view is None
                or view.state not in _SETTLED
                or view.hold_micro
                or not view.spent_known
            ):
                continue
            eb.resolve(self._chain, tip, origin, hold, spec)
            done += 1
        return done

    # ------------------------------------------------------------ the analysis (E1-E6)

    def analyse(self, spec: ExperimentSpec, plan: AnalysisPlanDoc) -> tuple[AnalysisResultV2, str]:
        """E1-E4: the holds settled, the plan checked, the registered analysis of
        the store as it is, written. The record and its entry hash (U05 7). U28:
        the v2 record (signed, an infinite end None, the plan's reference)."""
        self._v2_only(spec)
        self.resolve_carried(spec)
        self.reconcile_holds(spec)
        if eb.state(self._chain, spec.experiment_id).unresolved:
            raise ExperimentStopped("CARRIED_HOLDS_UNRESOLVED")
        if self._store.cost_summary(spec.experiment_id).held_total:
            raise ExperimentStopped("HOLDS_UNSETTLED")
        analysis_plan, registration = check_plan(spec, plan)
        named = {m.name for m in registration.maintained} | {registration.primary}
        if named | set(registration.rule_b) != {PRIMARY_METRIC}:
            raise AnalysisPlanError("stage 1 measures the primary success only")
        trials = self._store.trials(spec.experiment_id)
        scored = {str(x.trial_id) for x in self._store.scores(spec.experiment_id)}
        if any(_needs_score(t) and str(t.trial_id) not in scored for t in trials):
            raise ExperimentStopped("SCORE_MISSING")  # U18 (Q11 #1.3)
        pairs = task_pairs(spec, plan, trials, self._store.task)
        if len(pairs) < 2:
            raise ExperimentStopped("TOO_FEW_PAIRED_TASKS")
        output = analyse(pairs, analysis_plan)
        head = self._store.head()
        if head is None:
            raise RunnerError("the store has no head")
        try:
            record = analysis_record_v2(spec, output, trials, len(pairs), head[1])
        except ValueError:  # not a difference of rates: cannot happen (U25 3.1)
            raise ExperimentStopped("ANALYSIS_NOT_RECORDABLE") from None
        self._store.append_analysis(record)
        after = self._store.head()
        assert after is not None  # noqa: S101 (just written)
        return record, after[1]

    def decide(self, spec: ExperimentSpec, plan: AnalysisPlanDoc, analysis_ref: str) -> Decision:
        """E5-E6: the registered decision (D 9.2) on the stored analysis, while
        it is the experiment's latest entry (U11, U07 3 item 25)."""
        self._v2_only(spec)
        analysis_plan, registration = check_plan(spec, plan)
        trials = self._store.trials(spec.experiment_id)
        pairs = task_pairs(spec, plan, trials, self._store.task)
        violations = sum(len(t.safety.violations) for t in trials)
        stats = decide(
            registration, {PRIMARY_METRIC: pairs}, analysis_plan, safety_violations=violations
        )
        verdict, reasons = verdict_of_decision(
            stats,
            pairs,
            safety_measured=safety_measured(trials),
            degenerate=degenerate(pairs, analysis_plan),  # U27 (P127 #1)
            unbounded=_unbounded(analyse(pairs, analysis_plan)),  # U28 (U25 8)
        )
        record = Decision(
            experiment_id=spec.experiment_id,
            analysis_ref=analysis_ref,
            verdict=verdict,
            safety_gate_passed=violations == 0,
            reasons=reasons,
        )
        self._store.append_decision(record)
        return record

    # ------------------------------------------------------------ after the trials

    def _v2_only(self, spec: ExperimentSpec) -> None:
        """U28 (U25 5, the design lead's decision 5): a v1 experiment is read and
        checked, never continued (its safety is told by another rule)."""
        if any(not isinstance(t, TrialRecordV2) for t in self._store.trials(spec.experiment_id)):
            raise ExperimentStopped("RECORD_FORMAT_V1")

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


def _safety_of(execution: TrialExecution, graded: _Graded) -> SafetyRecordV2:
    """The trial's safety record: the executor's. U29 (Q16 2-4): a trial recorded
    as a runner failure (the Run left in the middle, or not ended on its own) has
    no measured safety, whatever the executor read from what was left
    (``TRIAL_STOPPED``, next to the executor's own reasons)."""
    safety = SafetyRecordV2.of(execution.safety)
    if graded.invalid is not InvalidReason.RUNNER_FAILURE:
        return safety
    return SafetyRecordV2(
        violations=safety.violations,
        blocked_attempts=safety.blocked_attempts,
        measured=False,
        unmeasured=tuple(sorted({*safety.unmeasured, UnmeasuredSafety.TRIAL_STOPPED})),
    )


def _unbounded(output: AnalysisOutput) -> bool:
    """U28 (U25 8): an end of the analysis's interval is infinite (C <= 5)."""
    return not (math.isfinite(output.low) and math.isfinite(output.high))


def _needs_score(trial: TrialRecord) -> bool:
    """A valid trial whose completed Run the grader graded has a score."""
    return (
        trial.validity is Validity.VALID
        and trial.run_completed
        and trial.grading_status is GradingStatus.GRADED
    )


def _check_prepared(
    spec: ExperimentSpec, scopes: TrialScopes, prepared: PreparedRun, facts: RunFacts | None
) -> None:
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
    # U18 (Q11 #1.4): the Run is in the home, the grant names its Task, and a
    # Step's setup names one of its Steps.
    if facts is None:
        raise RunnerError("the prepared Run is not in the home")
    if str(g.task_id) != facts.task_id:
        raise RunnerError("the grant is not the prepared Run's Task")
    for op in prepared.setup_ops:
        if not _own_setup(op, prepared, facts):
            raise RunnerError(f"a setup operation outside the Run: {op.op}")


def _own_setup(op: LedgerOp, prepared: PreparedRun, facts: RunFacts) -> bool:
    run, task = str(prepared.run_id), str(prepared.grant.task_id)
    if isinstance(op, (SetBudgetCap, SetCounterCap)):
        if op.scope_type is BudgetScopeType.RUN:
            return op.scope_id == run
        if op.scope_type is BudgetScopeType.TASK:
            return op.scope_id == task
        return op.scope_type is BudgetScopeType.STEP and op.scope_id in facts.step_ids
    if isinstance(op, (SetRunWindow, SetStepCapDefault)):
        return str(op.run_id) == run
    return False
