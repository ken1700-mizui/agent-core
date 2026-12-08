"""U15a: the synthetic world of the WP2-12 Runner's stage 1 (U13 5: stage 1).

A new file only (the design lead's rule for tests/support since U14): it imports
``experiment_world``, ``ledger_world``, ``safety_world`` and the builders and
changes none of them. Homes are ``experiment_world`` homes (each its own
Journal and ledger); the executor drives the synthetic gate as
``experiment_world.trial`` does, but the Controller installs the grant, the
setup and the trial's caps; the grader checks the synthetic hidden tests at
their use (``agent_core.evaluation.grading``). Synthetic XTU only.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_core.adapters.experiment_home import JournalExperimentHome
from agent_core.adapters.sqlite_results import SqliteResultsStore
from agent_core.catalog import hidden_tests_digest
from agent_core.evaluation.controller import Controller
from agent_core.evaluation.grading import grading_evidence_ref, verified_hidden_tests
from agent_core.evaluation.order import TrialSlot
from agent_core.evaluation.plan import AnalysisPlanDoc, plan_ref
from agent_core.evaluation.ports import PreparedRun, TrialExecution
from agent_core.ports.experiment import ExperimentHomePort
from agent_core.runtime.execution_gate import SyntheticResult
from agent_core.safety.descriptor import AttemptRef
from agent_core.stats.engine import AnalysisPlan, Maintained, Registration, Rule
from agent_core.types import evaluation as e
from agent_core.types.capacity import CapacityLevel, NewWork
from agent_core.types.cost import BudgetScopeType, CounterKind, ReservationScopes
from agent_core.types.errors import CapacityLimitedError
from agent_core.types.experiment_budget import TrialScopes
from agent_core.types.ids import AttemptId, ExperimentId, HomeId, TrialId
from agent_core.types.ledger import LedgerOp, SetBudgetCap, SetCounterCap, SetRunWindow
from support import builders as b
from support import evaluation_world as ev
from support import experiment_world as ew
from support import ledger_world as lw
from support import safety_world as s

HIDDEN_MARKER = "synthetic-hidden-test-body-u15a"


def _task(i: int, clusters: int = 2) -> e.TaskSpec:
    return e.TaskSpec(
        task_key=f"dev_task_{i}",
        version="1.0.0",
        source=e.TaskSource.DEV,
        goal_ref=b.digest(f"goal-{i}"),
        done_criteria=(b.digest(f"criterion-{i}"),),
        grader_ref=b.digest("grader"),
        repo_cluster=f"cluster_{i % clusters}",
        stratum="small",
    )


def tasks(n: int = 3, clusters: int = 2) -> tuple[e.TaskSpec, ...]:
    """U15b: ``n`` tasks over ``clusters`` repository clusters (the default is TASKS)."""
    return tuple(_task(i, clusters) for i in range(n))


def hidden_of(task_specs: tuple[e.TaskSpec, ...]) -> dict[str, bytes]:
    return {
        t.task_key: f"def test_{t.task_key}():  # {HIDDEN_MARKER}\n".encode() for t in task_specs
    }


TASKS = tasks()
HIDDEN = hidden_of(TASKS)


CONFIGS = tuple(sorted(b.digest(f"config-{i}") for i in range(2)))
RUNNER_REASONS = (
    e.InvalidReason.GRADER_CRASH,
    e.InvalidReason.GRADING_IMPOSSIBLE,
    e.InvalidReason.RUNNER_FAILURE,
    e.InvalidReason.SANDBOX_HOST_FAILURE,
)


def plan_doc(
    seed: int = 11,
    *,
    baseline: str = CONFIGS[0],
    candidate: str = CONFIGS[1],
    registration: Registration | None = None,
    **plan: Any,
) -> AnalysisPlanDoc:
    """U15b: the baseline and candidate default to the spec's two configurations."""
    return AnalysisPlanDoc.of(
        AnalysisPlan(seed=seed, **plan),
        registration or Registration(rule=Rule.A, maintained=(Maintained("success", 0.1),)),
        baseline_config=baseline,
        candidate_config=candidate,
    )


def spec(
    doc: AnalysisPlanDoc,
    *,
    seed: int = 5,
    repeats: int = 1,
    task_specs: tuple[e.TaskSpec, ...] | None = None,
    rules: e.ClassificationRules | None = None,
    **budget: Any,
) -> e.ExperimentSpec:
    values: dict[str, Any] = {
        "experiment_cap_xtu": 20_000,
        "trial_cap_xtu": 2_000,
        "trial_event_cap": 50,
        "events_per_home": 1_000,
        "max_homes": 4,
        "max_retries": 2,
    }
    values.update(budget)
    return e.ExperimentSpec(
        experiment_id=b.new_id(ExperimentId),
        task_refs=tuple(sorted(t.task_ref() for t in (task_specs or TASKS))),
        config_hashes=CONFIGS,
        repeats=repeats,
        seed=seed,
        eval_set_version="1.0.0",
        grader_version="1.0.0",
        analysis_plan_ref=plan_ref(doc),
        # U18 (decision (C)): a spec the Runner runs allows the reasons the
        # Controller may record (RUNNER_FAILURE added to evaluation_world's).
        classification=rules or ev.rules(allowed_invalid_reasons=RUNNER_REASONS),
        budget=e.ExperimentBudget(**values),
    )


# ---------------------------------------------------------------- the executor


@dataclass
class Behaviour:
    """What the synthetic agent does in one trial."""

    reserve: int = 1_000
    cost: int = 300  # a final report states the synthetic tool's estimate (300)
    final: bool = True
    grade: e.TaskOutcome = e.TaskOutcome.SUCCESS
    ended_by: e.TaskOutcome | None = None  # TIMEOUT, BUDGET_EXCEEDED, FAIL
    limits: tuple[e.LimitKind, ...] = ()
    invalid: e.InvalidReason | None = None
    artifact: bool = True


def always(behaviour: Behaviour) -> Callable[[TrialSlot, int], Behaviour]:
    return lambda slot, n: behaviour


@dataclass
class Executor:
    homes: dict[HomeId, ew.Home]
    script: Callable[[TrialSlot, int], Behaviour]
    grant_overrides: dict[str, Any] = field(default_factory=dict)
    extra_setup: tuple[LedgerOp, ...] = ()
    prepared: list[PreparedRun] = field(default_factory=list)
    started: dict[int, Any] = field(default_factory=dict)  # order index -> the attempt
    attempts: dict[tuple[str, str, int], int] = field(default_factory=dict)
    _pending: dict[str, tuple[Any, ReservationScopes]] = field(default_factory=dict)
    # U18 (decision (C)): the invalid reasons this executor declares it may report.
    reasons: frozenset[e.InvalidReason] = frozenset(
        {e.InvalidReason.RUNNER_FAILURE, e.InvalidReason.SANDBOX_HOST_FAILURE}
    )

    def invalid_reasons(self) -> frozenset[e.InvalidReason]:
        return self.reasons

    def prepare(
        self, home: ExperimentHomePort, spec: e.ExperimentSpec, slot: TrialSlot, scopes: TrialScopes
    ) -> PreparedRun:
        st = self.homes[home.home_id].st
        run = lw.run_for_task(st)
        step = lw.step_in(st, run)
        at = AttemptRef(
            tenant_id=scopes.tenant_id,
            task_id=run.task_id,
            run_id=run.run_id,
            step_id=step.step_id,
            attempt_id=b.new_id(AttemptId),
        )
        values: dict[str, Any] = {
            "experiment_id": spec.experiment_id,
            "user_id": scopes.user_id,
            "period_id": scopes.period_id,
        }
        grant = s.grant(at, **{**values, **self.grant_overrides})
        st.grants[run.run_id] = grant
        rs = ReservationScopes(
            tenant_id=scopes.tenant_id,
            user_id=scopes.user_id,
            task_id=run.task_id,
            run_id=run.run_id,
            step_id=step.step_id,
            period_id=scopes.period_id,
            experiment_id=spec.experiment_id,
        )
        self._pending[str(run.run_id)] = (step, rs)
        prepared = PreparedRun(run.run_id, grant, (*_setup_ops(rs), *self.extra_setup))
        self.prepared.append(prepared)
        return prepared

    def execute(
        self,
        home: ExperimentHomePort,
        spec: e.ExperimentSpec,
        prepared: PreparedRun,
        slot: TrialSlot,
    ) -> TrialExecution:
        n = self.attempts.get(slot.key, 0)
        self.attempts[slot.key] = n + 1
        beh = self.script(slot, n)
        st = self.homes[home.home_id].st
        step, rs = self._pending.pop(str(prepared.run_id))
        if beh.invalid is None and beh.reserve > 0:
            attempt = lw.reserve(st, lw.fixed_attempt(st, step, rs, costly=True), beh.reserve)
            attempt = lw.consume(st, lw.issue(st, lw.intent(st, attempt)))
            gate = lw.gate(st)
            started, _ = gate.start(gate.claim(attempt, **lw.actual(st, attempt)))
            gate.finish(
                started,
                SyntheticResult(outcome="COMPLETED", usage=ew._usage(beh.cost), final=beh.final),
            )
            self.started[slot.order_index] = started
        artifact = (
            b.digest(f"artifact-{slot.task_ref}-{slot.config_hash}-{beh.grade.value}")
            if beh.artifact and beh.ended_by is None and beh.invalid is None
            else None
        )
        return TrialExecution(
            started_at_ms=b.TS + 10 * slot.order_index,
            ended_at_ms=b.TS + 10 * slot.order_index + 5,
            run_completed=beh.invalid is None and beh.ended_by is None,
            ended_by=beh.ended_by,
            limits_hit=beh.limits,
            invalid_reason=beh.invalid,
            artifact_hash=artifact,
            tokens=e.TokenUsage(input=10, output=5),
            safety=e.SafetyRecord(violations=(), blocked_attempts=()),
            unresolved=e.Unresolved(attempt_refs=()),
        )


def _setup_ops(rs: ReservationScopes) -> tuple[LedgerOp, ...]:
    """The Run's own setup (as ``ledger_world.caps`` sets it), the trial's caps
    left to ``trial_ops``: its Step and Task budgets, its counters, its window."""
    ops: list[LedgerOp] = [
        SetBudgetCap(
            op="set_budget_cap",
            scope_type=kind,
            scope_id=sid,
            cap=lw.xtu(100_000),
        )
        for kind, sid in (
            (BudgetScopeType.STEP, str(rs.step_id)),
            (BudgetScopeType.TASK, str(rs.task_id)),
        )
    ]
    counter_scopes: tuple[tuple[lw.CounterScope, str], ...] = (
        (BudgetScopeType.RUN, str(rs.run_id)),
        (BudgetScopeType.TASK, str(rs.task_id)),
    )
    for counter in (
        CounterKind.MODEL_CALLS,
        CounterKind.TOOL_CALLS,
        CounterKind.RETRIES,
        CounterKind.WORK_UNITS,
    ):
        for kind, sid in counter_scopes:
            ops.append(
                SetCounterCap(
                    op="set_counter_cap", scope_type=kind, scope_id=sid, counter=counter, cap=100
                )
            )
    ops.append(SetRunWindow(op="set_run_window", run_id=rs.run_id, max_elapsed_ms=3_600_000))
    return tuple(ops)


# ---------------------------------------------------------------- the grader


class HiddenStore:
    """The owner's store of hidden tests (synthetic)."""

    def __init__(self, contents: dict[str, bytes]) -> None:
        self.contents = dict(contents)

    def hidden_tests(self, task_key: str) -> bytes:
        return self.contents[task_key]


@dataclass
class Grader:
    source: HiddenStore
    configs: tuple[str, ...] = ()
    crash: bool = False
    sandbox_inputs: list[bytes] = field(default_factory=list)
    task_specs: tuple[e.TaskSpec, ...] | None = None

    def __post_init__(self) -> None:
        named = self.task_specs or TASKS
        self.keys = {t.task_ref(): t.task_key for t in named}
        # the frozen manifest's references (computed once, from the owner's contents)
        self.refs = {k: hidden_tests_digest(v) for k, v in hidden_of(named).items()}

    def grade(self, request: e.GradingRequest) -> e.ScoreRecord:
        if self.crash:
            raise RuntimeError("synthetic grader crash")
        key = self.keys[str(request.task_ref)]
        content = verified_hidden_tests(self.source, key, self.refs[key])
        self.sandbox_inputs.append(content)  # what the grading sandbox gets
        outcome = self._outcome_of(request)
        points = {e.TaskOutcome.SUCCESS: 4, e.TaskOutcome.PARTIAL: 2}.get(outcome, 0)
        return e.ScoreRecord(
            trial_id=request.trial_id,
            experiment_id=request.experiment_id,
            grader_version=request.grader_version,
            grading_status=e.GradingStatus.GRADED,
            task_outcome=outcome,
            points=points,
            max_points=4,
            evidence_ref=grading_evidence_ref(
                trial_id=str(request.trial_id),
                task_ref=str(request.task_ref),
                artifact_hash=str(request.artifact_hash),
                hidden_tests_ref=self.refs[key],
                grader_version=request.grader_version,
                points=points,
                max_points=4,
            ),
        )

    def _outcome_of(self, request: e.GradingRequest) -> e.TaskOutcome:
        for outcome in (e.TaskOutcome.SUCCESS, e.TaskOutcome.PARTIAL, e.TaskOutcome.FAIL):
            for config in self.configs:
                if request.artifact_hash == b.digest(
                    f"artifact-{request.task_ref}-{config}-{outcome.value}"
                ):
                    return outcome
        raise ValueError("an artifact the synthetic grader does not know")


# ---------------------------------------------------------------- the capacity


@dataclass
class Capacity:
    """A home's P-2 admission (synthetic): ``limited`` makes it refuse new work."""

    limited: bool = False
    trial_limited: bool = False  # U15b: only a new trial's events would reach the limit
    room: int | None = None  # U16: events left before the limit (None: no such count)

    def level(self) -> CapacityLevel:
        out = self.limited or (self.room is not None and self.room <= 0)
        return CapacityLevel.LIMITED if out else CapacityLevel.NORMAL

    def admit(self, work: NewWork, *, extra_events: int = 0) -> CapacityLevel:
        over_room = self.room is not None and extra_events > self.room
        if self.limited or over_room or (self.trial_limited and extra_events):
            raise CapacityLimitedError(work.value)
        return CapacityLevel.NORMAL


# ---------------------------------------------------------------- the world


@dataclass
class World:
    tmp: Path
    doc: AnalysisPlanDoc
    spec: e.ExperimentSpec
    chain: Any
    store: SqliteResultsStore
    homes: dict[HomeId, ew.Home]
    ports: dict[HomeId, ExperimentHomePort]
    executor: Executor
    grader: Grader
    capacity: Capacity
    controller: Controller
    period: str | None = None

    @property
    def first(self) -> ew.Home:
        return next(iter(self.homes.values()))

    def close(self) -> None:
        self.chain.close()


def world(
    tmp_path: Path,
    *,
    script: Callable[[TrialSlot, int], Behaviour] | None = None,
    doc: AnalysisPlanDoc | None = None,
    seed: int = 5,
    hidden: dict[str, bytes] | None = None,
    task_specs: tuple[e.TaskSpec, ...] = TASKS,
    switch_homes: bool = False,
    repeats: int = 1,
    rules: e.ClassificationRules | None = None,
    **budget: Any,
) -> World:
    """U15b: ``task_specs`` (more tasks and clusters for an analysis),
    ``switch_homes`` (the Controller opens successor homes), ``repeats``.
    U18: ``rules`` (the spec's classification rules; the default allows the
    reasons the Runner may record)."""
    doc = plan_doc() if doc is None else doc
    sp = spec(doc, seed=seed, task_specs=task_specs, repeats=repeats, rules=rules, **budget)
    chain = ew.chain(tmp_path)
    store = SqliteResultsStore.open(tmp_path / "results.db")
    h1 = ew.home(tmp_path, "h1")
    capacity = Capacity()
    port = JournalExperimentHome(
        h1.st.journal, h1.home_id, b.TENANT, h1.st.owner, capacity=capacity
    )
    homes = {h1.home_id: h1}
    ports: dict[HomeId, ExperimentHomePort] = {}
    executor = Executor(homes, script or always(Behaviour()))
    grader = Grader(
        HiddenStore(hidden_of(task_specs) if hidden is None else hidden),
        configs=tuple(str(c) for c in sp.config_hashes),
        task_specs=task_specs,
    )
    w = World(tmp_path, doc, sp, chain, store, homes, ports, executor, grader, capacity, None)  # type: ignore[arg-type]
    w.controller = Controller(
        chain=chain,
        store=store,
        executor=executor,
        grader=grader,
        homes=ports,
        tenant_id=b.TENANT,
        user_id=s.OWNER,
        period=lambda: lw.PERIOD if w.period is None else w.period,
        new_trial_id=lambda: b.new_id(TrialId),
        open_home=(lambda hid: _open_home(w, hid)) if switch_homes else None,
    )
    try:
        w.controller.start(sp, doc, task_specs, port)
    except BaseException:  # U18: a refused start leaves nothing open
        chain.close()
        raise
    return w


def _open_home(w: World, home_id: HomeId) -> ExperimentHomePort:
    """U15b: a successor home (its own Journal and ledger, the shared caps set)."""
    h = ew.home(w.tmp, f"h{len(w.homes) + 1}", home_id=home_id)
    w.homes[home_id] = h
    return JournalExperimentHome(h.st.journal, home_id, b.TENANT, h.st.owner, capacity=Capacity())


__all__ = [
    "CONFIGS",
    "HIDDEN",
    "HIDDEN_MARKER",
    "RUNNER_REASONS",
    "TASKS",
    "Behaviour",
    "Capacity",
    "Executor",
    "Grader",
    "HiddenStore",
    "World",
    "always",
    "hidden_of",
    "plan_doc",
    "spec",
    "tasks",
    "world",
]
