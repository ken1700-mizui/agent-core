"""U17: the synthetic world of the agent loop as the trial executor (stage 1).

A new file only (the design lead's rule for tests/support): it imports
``loop_world``, ``runner_world``, ``experiment_world``, ``files_world``,
``ledger_world``, ``safety_world``, ``tool_world`` and the builders, and changes
none of them.

Each home is its own Journal and ledger with a pool of synthetic worktrees made
in advance (one per trial); the owner's policy trusts exactly these trees. The
trial policy needs no approval for a write inside a trial's worktree (Phase 2
has no human in a trial: the design lead's decision on U17's plan): the write
tool is registered without approval conditions and the policy approves no
effect class. ``approvals=True`` keeps the Phase 1 test policy instead (a write
waits for the owner). The model is the scripted Fake provider of ``loop_world``.

The hidden tests are the grader's alone: each names the digest the trial's
report file must have; the site (the agent side) never gets them.
"""

from __future__ import annotations

import re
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
from agent_core.evaluation.plan import AnalysisPlanDoc
from agent_core.runtime.agent_loop import LoopConfig, LoopDeps, LoopLimits, TaskProfile
from agent_core.runtime.context_assembly import RuleCatalog
from agent_core.runtime.verification import CriteriaCatalog, FileCriterion
from agent_core.safety.descriptor import AttemptRef, pin_of
from agent_core.safety.workspace import file_digest
from agent_core.types import evaluation as e
from agent_core.types.context import SyntheticTexts
from agent_core.types.cost import BudgetScopeType, CounterKind
from agent_core.types.experiment_budget import TrialScopes
from agent_core.types.ids import AttemptId, HomeId, StepId, TrialId
from agent_core.types.ledger import (
    LedgerOp,
    SetBudgetCap,
    SetCounterCap,
    SetRunWindow,
    SetStepCapDefault,
)
from agent_core.types.tools import ToolRegistration
from agent_core.types.values import sha256_digest
from agent_core_eval.loop_executor import LoopTrialExecutor, LoopTrialRun
from support import builders as b
from support import experiment_world as ew
from support import files_world as fw
from support import ledger_world as lw
from support import loop_world as lp
from support import runner_world as rw
from support import runtime_world as w
from support import safety_world as s
from support import tool_world as tw

HIDDEN_MARKER = "synthetic-hidden-test-body-u17"
TARGET = lp.TARGET
GOOD = lp.GOOD

# The trial policy's tools: read, and a write without approval conditions.
WRITE_NO_APPROVAL = tw.manifest(**{**tw.WRITE_BODY, "approval_conditions": ()})
TRIAL_REGISTRY = s.registry(s.READ_MANIFEST, WRITE_NO_APPROVAL)
TRIAL_READ: ToolRegistration = TRIAL_REGISTRY.get("read_file", "1.0.0")
TRIAL_WRITE: ToolRegistration = TRIAL_REGISTRY.get("write_file", "1.0.0")
TRIAL_PINS = tuple(sorted((pin_of(TRIAL_READ), pin_of(TRIAL_WRITE)), key=lambda p: p.tool_id))


def limits(**overrides: Any) -> LoopLimits:
    values: dict[str, Any] = {
        "max_repairs": 3,
        "max_model_calls": 10,
        "max_tool_calls": 10,
        "max_iterations": 20,
        "max_elapsed_ms": 600_000,
    }
    values.update(overrides)
    return LoopLimits(**values)


def goal_of(task_key: str) -> str:
    return f"Create {TARGET} with the synthetic report ({task_key})."


def hidden_of(task_specs: tuple[e.TaskSpec, ...], content: str = GOOD) -> dict[str, bytes]:
    """Each task's hidden test: the digest its report file must have."""
    want = file_digest(content.encode())
    return {t.task_key: f"# {HIDDEN_MARKER}\nEXPECTED = '{want}'\n".encode() for t in task_specs}


# ---------------------------------------------------------------- the agent side


Script = Callable[[TrialSlot, int], list[Any]]


def always(*outcomes: Any) -> Script:
    return lambda slot, n: list(outcomes)


@dataclass
class Site:
    """The agent side of one home (``LoopTrialSite``)."""

    st: lw.Setup
    trees: list[fw.Tree]
    keys: dict[str, str]  # task_ref -> task_key
    script: Script
    limits: LoopLimits
    approvals: bool = False
    grant_overrides: dict[str, Any] = field(default_factory=dict)
    wrap_model: Callable[[Any], Any] | None = None
    wrap_ledger: Callable[[Any], Any] | None = None
    attempts: dict[tuple[str, str, int], int] = field(default_factory=dict)
    models: list[lp.ScriptedModel] = field(default_factory=list)
    runs: list[Any] = field(default_factory=list)
    used: list[fw.Tree] = field(default_factory=list)
    mono: lw.ManualClock = field(default_factory=lambda: lw.ManualClock(0))

    def new_run(self, spec: e.ExperimentSpec, slot: TrialSlot, scopes: TrialScopes) -> LoopTrialRun:
        n = self.attempts.get(slot.key, 0)
        self.attempts[slot.key] = n + 1
        tree = self.trees.pop(0)
        self.used.append(tree)
        goal = goal_of(self.keys[str(slot.task_ref)])
        criterion = FileCriterion(
            kind="file_content", path=TARGET, expected_digest=file_digest(GOOD.encode())
        )
        catalog = CriteriaCatalog(criteria=(criterion,))
        task = self.st.sm.create_task(
            goal_ref=sha256_digest(goal.encode()),
            done_criteria=(criterion.ref(),),
            budget_total=lw.xtu(1_000_000),
            caps_total=b.caps(),
        )
        run = w.running_run(self.st.sm, task)
        self.runs.append(run)
        at = AttemptRef(
            tenant_id=scopes.tenant_id,
            task_id=task.task_id,
            run_id=run.run_id,
            step_id=b.new_id(StepId),
            attempt_id=b.new_id(AttemptId),
        )
        values: dict[str, Any] = {
            "experiment_id": spec.experiment_id,
            "user_id": scopes.user_id,
            "period_id": scopes.period_id,
        }
        if not self.approvals:
            values["tools"] = TRIAL_PINS
        grant = s.grant(at, **{**values, **self.grant_overrides})
        model = lp.ScriptedModel(self.script(slot, n))
        self.models.append(model)
        registry, tools = (
            (s.REGISTRY, (s.READ_TOOL, s.WRITE_TOOL))
            if self.approvals
            else (TRIAL_REGISTRY, (TRIAL_READ, TRIAL_WRITE))
        )
        config = LoopConfig(
            tenant_id=b.TENANT,
            workspace_ref=tree.digest,
            profile=lp.profile(),
            params=lp.PARAMS,
            price_table=s.PRICE_TABLE,
            rules=RuleCatalog(rules=()),
            texts=SyntheticTexts.of(goal, criterion.text()),
            criteria=catalog,
            tasks=(TaskProfile(goal_ref=task.goal_ref, complexity="simple"),),
            limits=self.limits,
            cost_cap_micro=5_000,
            user_input=lp.REQUEST,
        )
        deps = LoopDeps(
            sm=self.st.sm,
            ledger=self.st.journal
            if self.wrap_ledger is None
            else self.wrap_ledger(self.st.journal),
            gate=lw.gate(self.st),
            model=model if self.wrap_model is None else self.wrap_model(model),
            registry=registry,
            tools=tools,
            files=fw.broker(self.st.keys.owner, tree),
            clock=self.st.clock,
            monotonic=self.mono.now_ms,
            new_id=b.new_id,
        )
        return LoopTrialRun(
            run_id=run.run_id,
            grant=grant,
            setup_ops=_setup_ops(run),
            deps=deps,
            config=config,
            artifact=lambda: _artifact(tree),
            journal=self.st.journal,
            snapshot=lambda: snapshot(tree),
        )


def snapshot(tree: fw.Tree) -> dict[str, bytes]:
    """U21: the worktree's regular files (relative paths), its manifest left out."""
    from agent_core.types.files import MANIFEST_FILE_NAME

    files: dict[str, bytes] = {}
    for path in sorted(tree.root.rglob("*")):
        rel = path.relative_to(tree.root).as_posix()
        if path.is_file() and not path.is_symlink() and rel != MANIFEST_FILE_NAME:
            files[rel] = path.read_bytes()
    return files


def _artifact(tree: fw.Tree) -> str:
    path = tree.root / TARGET
    return file_digest(path.read_bytes() if path.exists() else b"")


def _setup_ops(run: Any) -> tuple[LedgerOp, ...]:
    """The Run's own setup: its Task budget and counters, the default cap of each
    Step the loop makes, and its window (the trial's caps are ``trial_ops``)."""
    ops: list[LedgerOp] = [
        SetBudgetCap(
            op="set_budget_cap",
            scope_type=BudgetScopeType.TASK,
            scope_id=str(run.task_id),
            cap=lw.xtu(100_000),
        ),
        SetStepCapDefault(op="set_step_cap_default", run_id=run.run_id, cap=lw.xtu(10_000)),
    ]
    for counter in (
        CounterKind.MODEL_CALLS,
        CounterKind.TOOL_CALLS,
        CounterKind.RETRIES,
        CounterKind.WORK_UNITS,
    ):
        scopes: tuple[tuple[lw.CounterScope, str], ...] = (
            (BudgetScopeType.RUN, str(run.run_id)),
            (BudgetScopeType.TASK, str(run.task_id)),
        )
        for kind, sid in scopes:
            ops.append(
                SetCounterCap(
                    op="set_counter_cap", scope_type=kind, scope_id=sid, counter=counter, cap=100
                )
            )
    ops.append(SetRunWindow(op="set_run_window", run_id=run.run_id, max_elapsed_ms=3_600_000))
    return tuple(ops)


# ---------------------------------------------------------------- the grader


@dataclass
class Grader:
    """Grades the worktree's digest against the task's hidden test (synthetic)."""

    source: rw.HiddenStore
    task_specs: tuple[e.TaskSpec, ...]
    refs: dict[str, str]
    sandbox_inputs: list[bytes] = field(default_factory=list)
    # U21: with the artifact store, the grader reads the worktree from it
    store: Any = None
    graded: list[str] = field(default_factory=list)  # the artifacts it graded

    def grade(self, request: e.GradingRequest) -> e.ScoreRecord:
        keys = {t.task_ref(): t.task_key for t in self.task_specs}
        key = keys[str(request.task_ref)]
        content = verified_hidden_tests(self.source, key, self.refs[key])
        self.sandbox_inputs.append(content)
        found = re.search(rb"EXPECTED = '([^']+)'", content)
        assert found is not None
        self.graded.append(str(request.artifact_hash))
        if self.store is not None:
            files = self.store.get(str(request.artifact_hash))
            ok = file_digest(files.get(TARGET, b"")) == found.group(1).decode()
        else:
            ok = request.artifact_hash == found.group(1).decode()
        outcome = e.TaskOutcome.SUCCESS if ok else e.TaskOutcome.FAIL
        points = 4 if ok else 0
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


# ---------------------------------------------------------------- the world


@dataclass
class World:
    tmp: Path
    doc: AnalysisPlanDoc
    spec: e.ExperimentSpec
    chain: Any
    store: SqliteResultsStore
    homes: dict[HomeId, ew.Home]
    sites: dict[HomeId, Site]
    executor: LoopTrialExecutor
    grader: Grader
    controller: Controller

    @property
    def site(self) -> Site:
        return next(iter(self.sites.values()))

    @property
    def first(self) -> ew.Home:
        return next(iter(self.homes.values()))

    def run(self) -> Any:
        return self.controller.run(self.spec, self.doc)

    def close(self) -> None:
        self.chain.close()


def _home(tmp_path: Path, name: str, trees: int, approvals: bool) -> tuple[ew.Home, list[fw.Tree]]:
    where = tmp_path / name
    where.mkdir(mode=0o700, parents=True, exist_ok=True)
    keys = lw.new_keys()
    pool = [fw.make_tree(where, keys.owner, f"trial{i}") for i in range(trees)]
    digests = tuple(t.digest for t in pool)
    policy = (
        s.policy(trusted_synthetic_workspaces=digests)
        if approvals
        else s.policy(trusted_synthetic_workspaces=digests, tools=TRIAL_PINS, approval_effects=())
    )
    st = lw.setup(where, keys=keys, policy=policy)
    h = ew.Home(st, JournalExperimentHome(st.journal, b.new_id(HomeId), b.TENANT, st.owner))
    ew.shared_caps(h)
    return h, pool


def world(
    tmp_path: Path,
    *,
    script: Script | None = None,
    task_specs: tuple[e.TaskSpec, ...] = rw.TASKS,
    hidden: dict[str, bytes] | None = None,
    loop_limits: LoopLimits | None = None,
    approvals: bool = False,
    rules: e.ClassificationRules | None = None,
    site: dict[str, Any] | None = None,
    artifacts: Any = None,
    grader: Any = None,
    **budget: Any,
) -> World:
    """U21: ``artifacts`` (an artifact store): the executor keeps each completed
    worktree there, the Controller binds it, the grader reads it."""
    doc = rw.plan_doc()
    values: dict[str, Any] = {
        "trial_event_cap": 300,
        "events_per_home": 10_000,
        "trial_cap_xtu": 10_000,
        "experiment_cap_xtu": 90_000,
    }
    values.update(budget)
    sp = rw.spec(doc, task_specs=task_specs, rules=rules, **values)
    chain = ew.chain(tmp_path)
    store = SqliteResultsStore.open(tmp_path / "results.db")
    h1, pool = _home(tmp_path, "h1", sp.planned_trials, approvals)
    the_site = Site(
        h1.st,
        pool,
        {t.task_ref(): t.task_key for t in task_specs},
        script or always(lp.write(), lp.done()),
        loop_limits or limits(),
        approvals,
        **(site or {}),
    )
    executor = LoopTrialExecutor({h1.home_id: the_site}, store=artifacts)
    contents = hidden_of(task_specs) if hidden is None else hidden
    # the frozen references: the owner's contents (a changed store is caught at use)
    refs = {k: hidden_tests_digest(v) for k, v in hidden_of(task_specs).items()}
    if hidden is not None:
        refs = {k: hidden_tests_digest(v) for k, v in hidden.items()}
    if grader is None:  # U22: a caller's grader (the grading sandbox's adapter)
        grader = Grader(rw.HiddenStore(contents), task_specs, refs, store=artifacts)
    port = JournalExperimentHome(h1.st.journal, h1.home_id, b.TENANT, h1.st.owner)
    controller = Controller(
        chain=chain,
        store=store,
        executor=executor,
        grader=grader,
        homes={},
        tenant_id=b.TENANT,
        user_id=s.OWNER,
        period=lambda: lw.PERIOD,
        new_trial_id=lambda: b.new_id(TrialId),
        open_home=None,
        artifacts=artifacts,
    )
    try:
        controller.start(sp, doc, task_specs, port)
    except BaseException:  # U18: a refused start leaves nothing open
        chain.close()
        raise
    return World(
        tmp_path,
        doc,
        sp,
        chain,
        store,
        {h1.home_id: h1},
        {h1.home_id: the_site},
        executor,
        grader,
        controller,
    )


__all__ = [
    "GOOD",
    "HIDDEN_MARKER",
    "TARGET",
    "TRIAL_PINS",
    "Grader",
    "Site",
    "World",
    "always",
    "goal_of",
    "hidden_of",
    "limits",
    "snapshot",
    "world",
]
