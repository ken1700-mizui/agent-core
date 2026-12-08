"""U26: the number of tasks and the power of the decision (the ``simulation``
mark; deselected by default). An experiment only: no code is changed.

The decision is the U25 mapping (the record format v2 as designed, not built):
the registered analysis and decision (``stats.engine.analyse`` and ``decide``,
``evaluation.analysis.verdict_of_decision``), with an unbounded interval read as
INCONCLUSIVE (``interval_unbounded``, U25 8). The registration is the one of
the U23 world (``runner_world.plan_doc``): rule A, success maintained with
delta_ni = 0.10, delta_imp = 0.05, evidence E2, alpha = 0.025 one-sided; one
repeat per task and configuration; the analysis seed is the data seed + 100,000.

Fixed before the first run (U26 document, 2): the cells, their seeds, the
effects and the checks. No seed is replaced after a result is seen.

- Tasks: 8, 16, 22, 32. Two cluster structures: one task per cluster
  (``independent``), and the six repositories of the catalog 0.1.0 (``repos``:
  the 22 HIDDEN_TESTS tasks of ``evaluation/dev/0.1.0/tasks.json`` by their
  ``repo_key``; 8, 16 and 32 tasks in turn over the same six).
- Effects: ``none`` (the same success probability, drawn per task from 0.2 to
  0.8), ``small`` (the candidate +0.10), ``similar`` (the candidate -0.05,
  inside the non-inferiority margin).
- 2,000 runs per cell; no invalid trial (an invalid trial only takes a task out
  of the pairs).

Checked: every ``none`` cell's ADOPT rate is within the preregistered bound
(alpha + 3 sqrt(alpha (1 - alpha) / runs)); the direct path gives the same
decision as the Controller (``runner_world``, the Results Store, the ledger) on
the first runs of two cells (``test_the_direct_path_is_the_controllers``).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from agent_core.evaluation import controller as ctl
from agent_core.evaluation.analysis import task_pairs, verdict_of_decision
from agent_core.evaluation.plan import check_plan
from agent_core.stats.engine import TaskPair, analyse, decide
from agent_core.types import evaluation as e
from support import builders as b
from support import runner_world as rw

pytestmark = pytest.mark.simulation

ALPHA = 0.025
RUNS = int(os.environ.get("AGENTCORE_U26_RUNS", "2000"))  # fewer for a trial run only
CATALOG = Path(__file__).resolve().parents[2] / "evaluation" / "dev" / "0.1.0" / "tasks.json"
EFFECTS = {"none": 0.0, "small": 0.10, "similar": -0.05}
SIZES = (8, 16, 22, 32)
STRUCTURES = ("independent", "repos")


@dataclass(frozen=True)
class Cell:
    number: int
    tasks: int
    structure: str
    effect: str

    @property
    def label(self) -> str:
        return f"c{self.number:02d}_{self.structure}_{self.tasks}_{self.effect}"

    @property
    def first_seed(self) -> int:
        return 20270000 + 10_000 * self.number


CELLS = tuple(
    Cell(n, size, structure, effect)
    for n, (structure, size, effect) in enumerate(
        ((s, z, f) for s in STRUCTURES for z in SIZES for f in EFFECTS), start=1
    )
)


def bound(runs: int) -> float:
    return ALPHA + 3 * math.sqrt(ALPHA * (1 - ALPHA) / runs)


def _repos() -> list[str]:
    tasks = json.loads(CATALOG.read_text())
    return [t["repo_key"] for t in tasks if t["grading"]["method"] == "HIDDEN_TESTS"]


def task_specs(size: int, structure: str) -> tuple[e.TaskSpec, ...]:
    """The tasks of a cell: only their clusters matter to the analysis."""
    if structure == "independent":
        clusters = [f"cluster_{i}" for i in range(size)]
    else:
        catalog = _repos()
        names = sorted(set(catalog))
        clusters = catalog if size == len(catalog) else [names[i % 6] for i in range(size)]
    return tuple(
        e.TaskSpec(
            task_key=f"dev_task_{i}",
            version="1.0.0",
            source=e.TaskSource.DEV,
            goal_ref=b.digest(f"goal-{i}"),
            done_criteria=(b.digest(f"criterion-{i}"),),
            grader_ref=b.digest("grader"),
            repo_cluster=cluster,
            stratum="small",
        )
        for i, cluster in enumerate(clusters)
    )


def _draw(seed: int, *parts: Any) -> float:
    data = repr((seed, *parts)).encode()
    return int.from_bytes(hashlib.sha256(data).digest()[:8], "big") / 2**64


def succeeded(seed: int, index: int, slot_key: tuple[str, str, int], delta: float) -> bool:
    """One trial: the task's probability (0.2 to 0.8), the candidate's + delta."""
    p = 0.2 + 0.6 * _draw(seed, "p", index)
    if slot_key[1] == rw.CONFIGS[1]:
        p += delta
    return _draw(seed, "ok", slot_key, 0) < p


def label_of(verdict: e.Verdict, reasons: Sequence[str]) -> str:
    if verdict is e.Verdict.ADOPT:
        return "ADOPT"
    if verdict is e.Verdict.REJECT:
        return "REJECT_NI" if any(r.startswith("ni_not_met") for r in reasons) else "REJECT_OTHER"
    for name in ("interval_unbounded", "no_difference", "safety_not_measured"):
        if name in reasons:
            return f"INCONCLUSIVE_{name}"
    return "INCONCLUSIVE_not_shown"


def v2_decision(doc: Any, pairs: Sequence[TaskPair]) -> str:
    """The U25 mapping on the pairs (no safety violation, safety measured)."""
    plan, registration = doc.analysis_plan(), doc.registration_of()
    out = analyse(pairs, plan)
    unbounded = not (math.isfinite(out.low) and math.isfinite(out.high))
    stats = decide(registration, {"success": pairs}, plan, safety_violations=0)
    verdict, reasons = verdict_of_decision(stats, pairs)
    if unbounded and verdict is e.Verdict.REJECT:
        verdict, reasons = e.Verdict.INCONCLUSIVE, (*reasons, "interval_unbounded")
    return label_of(verdict, reasons)


def direct(cell: Cell, seed: int, specs: tuple[e.TaskSpec, ...]) -> str:
    delta = EFFECTS[cell.effect]
    pairs: list[TaskPair] = []
    index = {str(t.task_ref()): i for i, t in enumerate(specs)}
    for ref in sorted(index):
        i = index[ref]
        rates = [
            1.0 if succeeded(seed, i, (ref, str(config), 0), delta) else 0.0
            for config in rw.CONFIGS
        ]
        task = specs[i]
        pairs.append(TaskPair(ref, task.repo_cluster, task.stratum, rates[0], rates[1]))
    return v2_decision(rw.plan_doc(seed=seed + 100_000), pairs)


def through_controller(tmp: Path, cell: Cell, seed: int, specs: tuple[e.TaskSpec, ...]) -> str:
    delta = EFFECTS[cell.effect]
    index = {str(t.task_ref()): i for i, t in enumerate(specs)}

    def script(slot: Any, n: int) -> rw.Behaviour:
        ok = succeeded(seed, index[str(slot.task_ref)], slot.key, delta)
        return rw.Behaviour(grade=e.TaskOutcome.SUCCESS if ok else e.TaskOutcome.FAIL)

    doc = rw.plan_doc(seed=seed + 100_000)
    w = rw.world(
        tmp,
        task_specs=specs,
        script=script,
        seed=seed,
        doc=doc,
        experiment_cap_xtu=400_000,
        events_per_home=4_000,
    )
    try:
        assert w.controller.run(w.spec, w.doc).stopped is None
        stopped: str | None = None
        try:
            _, ref = w.controller.analyse(w.spec, w.doc)
        except ctl.ExperimentStopped as stop:
            stopped = stop.reason
        if stopped is not None:
            assert stopped == "ANALYSIS_NOT_RECORDABLE"  # v1: the U25 mapping decides
            check_plan(w.spec, w.doc)
            trials = w.store.trials(w.spec.experiment_id)
            return v2_decision(w.doc, task_pairs(w.spec, w.doc, trials, w.store.task))
        decision = w.controller.decide(w.spec, w.doc, ref)
        return label_of(decision.verdict, decision.reasons)
    finally:
        w.close()


def _cells() -> tuple[Cell, ...]:
    chosen = os.environ.get("AGENTCORE_U26_CELLS")
    if not chosen:
        return CELLS
    wanted = {int(x) for x in chosen.split(",")}
    return tuple(c for c in CELLS if c.number in wanted)


@pytest.mark.parametrize("cell", _cells(), ids=lambda c: c.label)
def test_u26_cell(cell: Cell) -> None:
    specs = task_specs(cell.tasks, cell.structure)
    counts: dict[str, int] = {}
    for k in range(RUNS):
        label = direct(cell, cell.first_seed + k, specs)
        counts[label] = counts.get(label, 0) + 1
    clusters = len({t.repo_cluster for t in specs})
    print(
        "U26_RESULT "
        + json.dumps(
            {
                "cell": cell.label,
                "tasks": cell.tasks,
                "clusters": clusters,
                "effect": cell.effect,
                "runs": RUNS,
                "first_seed": cell.first_seed,
                "counts": dict(sorted(counts.items())),
            }
        )
    )
    if cell.effect == "none":
        assert counts.get("ADOPT", 0) / RUNS <= bound(RUNS)
    assert counts.get("REJECT_OTHER", 0) == 0


CHECKED: tuple[tuple[int, int], ...] = (
    (1, 200),
    (19, 50),
    (11, 30),
)  # 8/8 none, 22 repos, 32 small


@pytest.mark.parametrize(("number", "runs"), CHECKED)
def test_the_direct_path_is_the_controllers(tmp_path: Path, number: int, runs: int) -> None:
    cell = CELLS[number - 1]
    specs = task_specs(cell.tasks, cell.structure)
    found: dict[str, int] = {}
    for k in range(runs):
        seed = cell.first_seed + k
        expected = direct(cell, seed, specs)
        assert through_controller(tmp_path / f"r{k}", cell, seed, specs) == expected, seed
        found[expected] = found.get(expected, 0) + 1
    print(f"U26_CHECK {cell.label} runs={runs} same={json.dumps(dict(sorted(found.items())))}")
