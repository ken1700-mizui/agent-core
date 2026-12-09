"""U26: the number of tasks and the power of the decision (the ``simulation``
mark; deselected by default). An experiment only: no code is changed.

U28b (the preregistration's revision 1): run again on the built record format
v2 (U28a) and U13 decision 6 (U28b). The decision is now the Controller's own
mapping (``verdict_of_decision`` with ``degenerate`` and ``unbounded``, U27,
U28a) and ``decide`` holds the Monte Carlo band (17-29 clusters: here the 22
``independent`` tasks, and the two cells added in the revision, 24
``independent`` tasks, cells 25 and 26). When the band named a metric, the
decision without the band (``stats.engine._decide`` with the band 0) is
counted too (``band_changed``). The Controller is compared on one more cell
(7, 22 clusters, the band's path).

The first run's decision was the U25 mapping (the record format v2 as designed,
not built): the registered analysis and decision (``stats.engine.analyse`` and
``decide``, ``evaluation.analysis.verdict_of_decision``), with an unbounded
interval read as INCONCLUSIVE (``interval_unbounded``, U25 8). The registration is the one of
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

from agent_core.evaluation.analysis import degenerate, verdict_of_decision
from agent_core.stats import engine as se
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


CELLS = (
    *(
        Cell(n, size, structure, effect)
        for n, (structure, size, effect) in enumerate(
            ((s, z, f) for s in STRUCTURES for z in SIZES for f in EFFECTS), start=1
        )
    ),
    # U28b (the preregistration's revision 1): the band's path, 24 clusters
    Cell(25, 24, "independent", "none"),
    Cell(26, 24, "independent", "small"),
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
    for name in (
        "interval_unbounded",
        "no_difference",
        "degenerate",
        "safety_not_measured",
        "mc_band.success",
    ):
        if name in reasons:
            return f"INCONCLUSIVE_{name.replace('.success', '')}"
    return "INCONCLUSIVE_not_shown"


def v2_decision(doc: Any, pairs: Sequence[TaskPair]) -> str:
    """The Controller's mapping on the pairs (no safety violation, safety
    measured): ``decide`` with the band, ``degenerate`` and ``unbounded``."""
    return v2_decisions(doc, pairs)[0]


def v2_decisions(doc: Any, pairs: Sequence[TaskPair]) -> tuple[str, str]:
    """(the decision, the decision without the band). The second is computed
    only when the band named a metric (otherwise the band changed nothing)."""
    plan, registration = doc.analysis_plan(), doc.registration_of()
    out = analyse(pairs, plan)
    unbounded = not (math.isfinite(out.low) and math.isfinite(out.high))
    flags = {"degenerate": degenerate(pairs, plan), "unbounded": unbounded}
    stats = decide(registration, {"success": pairs}, plan, safety_violations=0)
    label = label_of(*verdict_of_decision(stats, pairs, **flags))
    if not any(r.startswith("MC_BAND") for r in stats.reasons):
        return label, label
    without = se._decide(registration, {"success": pairs}, plan, safety_violations=0, band=0)
    return label, label_of(*verdict_of_decision(without, pairs, **flags))


def pairs_of(cell: Cell, seed: int, specs: tuple[e.TaskSpec, ...]) -> list[TaskPair]:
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
    return pairs


def direct(cell: Cell, seed: int, specs: tuple[e.TaskSpec, ...]) -> str:
    return v2_decision(rw.plan_doc(seed=seed + 100_000), pairs_of(cell, seed, specs))


def direct_both(cell: Cell, seed: int, specs: tuple[e.TaskSpec, ...]) -> tuple[str, str]:
    return v2_decisions(rw.plan_doc(seed=seed + 100_000), pairs_of(cell, seed, specs))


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
        # U28b: v2 records every analysis (the U25 mapping is no longer needed)
        _, ref = w.controller.analyse(w.spec, w.doc)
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
    changed: dict[str, int] = {}
    for k in range(RUNS):
        label, without = direct_both(cell, cell.first_seed + k, specs)
        counts[label] = counts.get(label, 0) + 1
        if label != without:
            key = f"{without}->{label}"
            changed[key] = changed.get(key, 0) + 1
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
                "band_changed": dict(sorted(changed.items())),
            }
        )
    )
    if clusters <= 16 or clusters >= 30:
        assert not changed  # the band is on the Monte Carlo path only
    assert all(k.endswith("INCONCLUSIVE_mc_band") for k in changed)
    if cell.effect == "none":
        assert counts.get("ADOPT", 0) / RUNS <= bound(RUNS)
    assert counts.get("REJECT_OTHER", 0) == 0


CHECKED: tuple[tuple[int, int], ...] = (
    (1, 200),
    (19, 50),
    (11, 30),
    (7, 50),  # U28b: 22 clusters, the band's path
)  # 8/8 none, 22 repos, 32 small, 22/22 none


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
