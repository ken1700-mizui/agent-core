"""U23: WP2-12 stage 2, the Runner's end-to-end simulation (the ``simulation``
mark; deselected by default). U13 decision 6 (the band near the boundary)
waits for the owner and is left out.

Fixed before the first run (U23 document, 2): the data seeds 20261401 to
20263400 (2,000 runs), the analysis seed (data seed + 100,000), the scenario,
the bound and the checks. No seed is replaced after a result is seen.

Each run is one whole experiment through the Controller (the synthetic world
of ``runner_world``: SQLite homes, the ledger, the Results Store, the
synthetic grader): 8 tasks in 8 clusters, the two configurations with the
same success probability per task (no effect), drawn per task from 0.2 to 0.8,
and 5% of first attempts an allowed invalid trial (retried in its slot).

Checked on every run:

- classification: every trial record is the scripted end (SUCCESS, FAIL or the
  invalid reason), invalid trials have no score, valid graded trials have one;
- costs: the ledger's totals equal the Results Store's and the chain check is
  completable;
- the decision: the registered mapping (``tools/check_analysis.py`` recomputes
  the analysis and the decision: OK), ADOPT only with the Safety Gate passed.

On the first 50 runs, reproducibility: the same seed gives the same records
(their contents, ids aside) and the same decision.

The rate of ADOPT under no effect must stay within the preregistered bound
(WP2-07 PREREGISTRATION 4: alpha = 0.025, alpha + 3 sqrt(alpha (1 - alpha) /
2,000) = 0.0355).
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

import check_analysis
from agent_core.evaluation import controller as ctl
from agent_core.runtime import experiment_budget as eb
from agent_core.types import evaluation as e
from support import runner_world as rw

pytestmark = pytest.mark.simulation

# The formal run is 2,000 (the bound below). AGENTCORE_U23_RUNS sets fewer runs
# for the mutation runs only (their bound is computed from the same formula).
RUNS, ALPHA = int(os.environ.get("AGENTCORE_U23_RUNS", "2000")), 0.025
BOUND = ALPHA + 3 * (ALPHA * (1 - ALPHA) / RUNS) ** 0.5
FIRST_SEED = 20261401
REPRODUCED = min(50, RUNS)
INVALID_RATE = 0.05
T8 = rw.tasks(8, 8)
INDEX = {t.task_ref(): int(t.task_key.rsplit("_", 1)[1]) for t in T8}


def _draw(seed: int, *parts: Any) -> float:
    """A uniform draw fixed by the seed and the parts (no shared state)."""
    data = repr((seed, *parts)).encode()
    return int.from_bytes(hashlib.sha256(data).digest()[:8], "big") / 2**64


def _script(seed: int) -> Any:
    probabilities = [0.2 + 0.6 * _draw(seed, "p", i) for i in range(8)]

    def script(slot: Any, n: int) -> rw.Behaviour:
        if n == 0 and _draw(seed, "invalid", slot.key) < INVALID_RATE:
            return rw.Behaviour(invalid=e.InvalidReason.SANDBOX_HOST_FAILURE)
        ok = _draw(seed, "ok", slot.key, n) < probabilities[INDEX[str(slot.task_ref)]]
        return rw.Behaviour(grade=e.TaskOutcome.SUCCESS if ok else e.TaskOutcome.FAIL)

    return script


@dataclass(frozen=True)
class Result:
    verdict: str  # ADOPT, REJECT, INCONCLUSIVE, or the stop reason
    records: tuple[Any, ...]


def _content(trial: e.TrialRecord) -> tuple[Any, ...]:
    return (
        str(trial.task_ref),
        str(trial.config_hash),
        trial.repeat_index,
        trial.order_index,
        trial.task_outcome,
        trial.invalid_reason,
        trial.cost.settled_xtu,
        trial.retry_of is not None,
    )


def _experiment(tmp_path: Path, seed: int) -> Result:
    doc = rw.plan_doc(seed=seed + 100_000)
    w = rw.world(tmp_path, task_specs=T8, script=_script(seed), seed=seed, doc=doc)
    try:
        report = w.controller.run(w.spec, w.doc)
        assert report.stopped is None
        trials = w.store.trials(w.spec.experiment_id)
        scores = {str(s.trial_id): s for s in w.store.scores(w.spec.experiment_id)}
        _check_classification(seed, trials, scores)
        _check_costs(w)
        stopped: str | None = None
        try:
            _, ref = w.controller.analyse(w.spec, w.doc)
        except ctl.ExperimentStopped as stop:
            stopped = stop.reason
        if stopped is not None:
            # no recordable analysis (U13 decision 4) or too few pairs: no decision
            assert stopped in ("ANALYSIS_NOT_RECORDABLE", "TOO_FEW_PAIRED_TASKS")
            return Result(stopped, tuple(_content(t) for t in trials))
        decision = w.controller.decide(w.spec, w.doc, ref)
        if decision.verdict is e.Verdict.ADOPT:
            assert decision.safety_gate_passed
        plan = w.tmp / "plan.json"
        plan.write_text(w.doc.model_dump_json())
        status, lines = check_analysis.check(w.tmp / "results.db", plan, str(w.spec.experiment_id))
        assert status == 0, lines
        assert any(x.startswith("DECISION OK") for x in lines)
        return Result(decision.verdict.value, tuple(_content(t) for t in trials))
    finally:
        w.close()


def _check_classification(
    seed: int, trials: tuple[e.TrialRecord, ...], scores: dict[str, e.ScoreRecord]
) -> None:
    script = _script(seed)
    attempts: dict[Any, int] = {}
    for trial in sorted(trials, key=lambda t: (t.order_index, t.retry_of is not None)):
        key = (str(trial.task_ref), str(trial.config_hash), trial.repeat_index)
        n = attempts.get(key, 0)
        attempts[key] = n + 1
        slot = type("Slot", (), {"key": key, "task_ref": trial.task_ref})()
        expected = script(slot, n)
        if expected.invalid is not None:
            assert (trial.task_outcome, trial.invalid_reason) == (
                e.TaskOutcome.INVALID_ENV,
                expected.invalid,
            )
            assert str(trial.trial_id) not in scores
        else:
            assert trial.task_outcome is expected.grade
            assert scores[str(trial.trial_id)].task_outcome is expected.grade


def _check_costs(w: rw.World) -> None:
    summary = w.store.cost_summary(w.spec.experiment_id)
    results = eb.ResultsTotals(settled_xtu=summary.settled_total, held_xtu=summary.held_total)
    check = eb.check_chain(w.chain, w.controller._homes, w.spec, results=results)
    assert (check.settled_xtu, check.unresolved_xtu) == (results.settled_xtu, results.held_xtu)
    assert check.completable, check.mismatches


def test_no_effect_through_the_runner_stays_within_the_preregistered_error_rate(
    tmp_path: Path,
) -> None:
    verdicts: dict[str, int] = {}
    for k in range(RUNS):
        seed = FIRST_SEED + k
        result = _experiment(tmp_path / f"r{k}", seed)
        verdicts[result.verdict] = verdicts.get(result.verdict, 0) + 1
        if k < REPRODUCED:
            again = _experiment(tmp_path / f"r{k}-again", seed)
            assert again == result  # the same seed: the same records and decision
    adopt = verdicts.get(e.Verdict.ADOPT.value, 0) / RUNS
    print(
        f"U23 no_effect: runs={RUNS} verdicts={sorted(verdicts.items())} "
        f"adopt_rate={adopt:.4f} bound={BOUND:.4f}"
    )
    assert adopt <= BOUND
