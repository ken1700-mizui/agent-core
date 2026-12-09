"""U23: WP2-12 stage 2, the Runner's end-to-end simulation (the ``simulation``
mark; deselected by default).

U28b (U25 9.2, the preregistration's revision 1): run again under the record
format v2 (U28a) and U13 decision 6 (U28b; 8 clusters take the exact sign flip,
so the band never applies here). Every analysis is recorded (only
``TOO_FEW_PAIRED_TASKS`` may stop it) and decided; the expected counts of the
2,000 runs are U25 9.1's (ADOPT 5, INCONCLUSIVE 297, REJECT 1,698), compared on
the formal run. Two more scenarios, fixed in the revision before running: few
clusters (8 tasks in 4 clusters, the first 200 seeds: every decision
INCONCLUSIVE, ``interval_unbounded``) and unmeasured trials (the first 200
seeds; 5% of first valid attempts report a tool refused without an attempt:
an experiment holding one is never ADOPT).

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
  the analysis and the decision: OK), ADOPT only with the Safety Gate passed;
- U28b (U25 9.2, items 1-4): the analysis is a v2 record naming the spec's
  ``analysis_plan_ref``; every trial is a v2 record, measured unless the
  scenario made it unmeasured; ``artifact_ref`` only on a completed Run, and on
  every graded one.

On the first 50 runs, reproducibility: the same seed gives the same records
(their contents, ids aside) and the same decision.

The rate of ADOPT under no effect must stay within the preregistered bound
(WP2-07 PREREGISTRATION 4: alpha = 0.025, alpha + 3 sqrt(alpha (1 - alpha) /
2,000) = 0.0355).
"""

from __future__ import annotations

import dataclasses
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
T8C4 = rw.tasks(8, 4)  # U28b: few clusters (C <= 5: an unbounded interval)
EXTRA_RUNS = min(200, RUNS)  # U28b: the two added scenarios, the first 200 seeds
UNMEASURED_RATE = 0.05
# U25 9.1 (the projection, the same seeds and mapping): the formal run's counts.
EXPECTED = {"ADOPT": 5, "INCONCLUSIVE": 297, "REJECT": 1_698}


def _index(specs: tuple[e.TaskSpec, ...]) -> dict[Any, int]:
    return {t.task_ref(): int(t.task_key.rsplit("_", 1)[1]) for t in specs}


def _draw(seed: int, *parts: Any) -> float:
    """A uniform draw fixed by the seed and the parts (no shared state)."""
    data = repr((seed, *parts)).encode()
    return int.from_bytes(hashlib.sha256(data).digest()[:8], "big") / 2**64


def _script(seed: int, specs: tuple[e.TaskSpec, ...] = T8) -> Any:
    probabilities = [0.2 + 0.6 * _draw(seed, "p", i) for i in range(8)]
    index = _index(specs)

    def script(slot: Any, n: int) -> rw.Behaviour:
        if n == 0 and _draw(seed, "invalid", slot.key) < INVALID_RATE:
            return rw.Behaviour(invalid=e.InvalidReason.SANDBOX_HOST_FAILURE)
        ok = _draw(seed, "ok", slot.key, n) < probabilities[index[str(slot.task_ref)]]
        return rw.Behaviour(grade=e.TaskOutcome.SUCCESS if ok else e.TaskOutcome.FAIL)

    return script


@dataclass(frozen=True)
class Result:
    verdict: str  # ADOPT, REJECT, INCONCLUSIVE, or the stop reason
    records: tuple[Any, ...]
    reasons: tuple[str, ...] = ()
    unmeasured: int = 0  # trials whose safety was not measured


def _unmeasured(seed: int, executor: Any) -> None:
    """U28b: 5% of first valid attempts report a tool refused without an
    attempt (U17 (b)): the safety is not measured (the executor is wrapped
    here; tests/support is not changed)."""
    execute = executor.execute

    def wrapped(home: Any, spec: Any, prepared: Any, slot: Any) -> Any:
        first = executor.attempts.get(slot.key, 0) == 0
        out = execute(home, spec, prepared, slot)
        if (
            first
            and out.invalid_reason is None
            and _draw(seed, "unmeasured", slot.key) < (UNMEASURED_RATE)
        ):
            safety = e.SafetyRecordV2(
                violations=(),
                blocked_attempts=(),
                measured=False,
                unmeasured=(e.UnmeasuredSafety.TOOL_REFUSED_WITHOUT_ATTEMPT,),
            )
            return dataclasses.replace(out, safety=safety)
        return out

    executor.execute = wrapped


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


def _experiment(
    tmp_path: Path, seed: int, specs: tuple[e.TaskSpec, ...] = T8, *, unmeasured: bool = False
) -> Result:
    doc = rw.plan_doc(seed=seed + 100_000)
    w = rw.world(tmp_path, task_specs=specs, script=_script(seed, specs), seed=seed, doc=doc)
    if unmeasured:
        _unmeasured(seed, w.executor)
    try:
        report = w.controller.run(w.spec, w.doc)
        assert report.stopped is None
        trials = w.store.trials(w.spec.experiment_id)
        scores = {str(s.trial_id): s for s in w.store.scores(w.spec.experiment_id)}
        _check_classification(seed, trials, scores, specs)
        _check_costs(w)
        not_measured = _check_v2_trials(trials, unmeasured=unmeasured)
        stopped: str | None = None
        try:
            record, ref = w.controller.analyse(w.spec, w.doc)
        except ctl.ExperimentStopped as stop:
            stopped = stop.reason
        if stopped is not None:
            # U28b (U25 9.2 item 1): only too few pairs stops the analysis now
            assert stopped == "TOO_FEW_PAIRED_TASKS"
            return Result(stopped, tuple(_content(t) for t in trials), (), not_measured)
        assert isinstance(record, e.AnalysisResultV2)  # U25 9.2 item 3
        assert record.analysis_plan_ref == w.spec.analysis_plan_ref
        decision = w.controller.decide(w.spec, w.doc, ref)
        if decision.verdict is e.Verdict.ADOPT:
            assert decision.safety_gate_passed
            assert not_measured == 0  # U25 decision 6: a trial not measured is never ADOPT
        plan = w.tmp / "plan.json"
        plan.write_text(w.doc.model_dump_json())
        status, lines = check_analysis.check(w.tmp / "results.db", plan, str(w.spec.experiment_id))
        assert status == 0, lines  # U25 9.2 item 2: the analysis and the decision OK
        assert any(x.startswith("OK") for x in lines)
        assert any(x.startswith("DECISION OK") for x in lines)
        return Result(
            decision.verdict.value,
            tuple(_content(t) for t in trials),
            tuple(decision.reasons),
            not_measured,
        )
    finally:
        w.close()


def _check_v2_trials(trials: tuple[e.TrialRecord, ...], *, unmeasured: bool) -> int:
    """U25 9.2 item 4: v2 records; measured unless the scenario made them not;
    an artifact only on a completed Run, and on every graded one."""
    not_measured = 0
    for t in trials:
        assert isinstance(t, e.TrialRecordV2)
        if not t.safety.measured:
            assert unmeasured
            assert t.safety.unmeasured == (e.UnmeasuredSafety.TOOL_REFUSED_WITHOUT_ATTEMPT,)
            not_measured += 1
        if not t.run_completed:
            assert t.artifact_ref is None
        if t.run_completed and t.grading_status is e.GradingStatus.GRADED:
            assert t.artifact_ref is not None
    return not_measured


def _check_classification(
    seed: int,
    trials: tuple[e.TrialRecord, ...],
    scores: dict[str, e.ScoreRecord],
    specs: tuple[e.TaskSpec, ...] = T8,
) -> None:
    script = _script(seed, specs)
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
    if RUNS == 2_000:  # U28b (U25 9.2): the projection's counts, the same seeds
        assert verdicts == EXPECTED


def test_few_clusters_decide_nothing(tmp_path: Path) -> None:
    """U28b (U25 8, 9.2): 4 clusters, an unbounded interval: INCONCLUSIVE.

    The reason is ``interval_unbounded``, or ``degenerate`` when no cluster
    differs from another (the mapping looks at it first: WP2-07
    PREREGISTRATION 6.3; corrected in 6.4 after the formal run, the design
    lead's decision: 6 of the 200 are ``degenerate``)."""
    verdicts: dict[str, int] = {}
    for k in range(EXTRA_RUNS):
        result = _experiment(tmp_path / f"c{k}", FIRST_SEED + k, T8C4)
        assert result.verdict == e.Verdict.INCONCLUSIVE.value, result.reasons
        reason = result.reasons[-1]
        assert reason in ("interval_unbounded", "degenerate"), result.reasons
        verdicts[f"{result.verdict}:{reason}"] = verdicts.get(f"{result.verdict}:{reason}", 0) + 1
    print(f"U23 few_clusters: runs={EXTRA_RUNS} verdicts={sorted(verdicts.items())}")


def test_unmeasured_trials_are_never_adopted(tmp_path: Path) -> None:
    """U28b (U25 9.2): 5% of first valid attempts not measured."""
    verdicts: dict[str, int] = {}
    holding = 0
    for k in range(EXTRA_RUNS):
        result = _experiment(tmp_path / f"u{k}", FIRST_SEED + k, unmeasured=True)
        label = result.verdict + (":unmeasured" if result.unmeasured else "")
        verdicts[label] = verdicts.get(label, 0) + 1
        if result.unmeasured:
            holding += 1
            assert result.verdict != e.Verdict.ADOPT.value
    print(
        f"U23 unmeasured: runs={EXTRA_RUNS} holding_unmeasured={holding} "
        f"verdicts={sorted(verdicts.items())}"
    )
    assert holding > 0
