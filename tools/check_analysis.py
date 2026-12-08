"""U15b (U13 decision 7): the outside check of an experiment's analyses.

For each analysis of the experiment in a Results Store, recompute it from the
trials stored before it and the analysis plan document (whose digest must be
the spec's ``analysis_plan_ref``), with the same code as the Controller
(``agent_core.evaluation.analysis``), and compare every field. Read only.

    python tools/check_analysis.py --results results.db --plan plan.json --experiment <id>

Exit status: 0 every analysis matches (and there is one); 1 a mismatch or no
analysis; 2 the plan is refused (another digest, not registered, other
configurations). The ``AnalysisResult`` gets a plan field only with U13 decision
4 (its v2, awaiting the owner); until then the store itself cannot tell which
plan made an analysis, and this check is how it is shown.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agent_core.adapters.sqlite_results import SqliteResultsStore
from agent_core.evaluation.analysis import analysis_record, task_pairs
from agent_core.evaluation.plan import AnalysisPlanDoc, AnalysisPlanError, check_plan
from agent_core.stats.engine import analyse
from agent_core.types.evaluation import AnalysisResult, TrialRecord
from agent_core.types.ids import ExperimentId


def check(results: Path, plan: Path, experiment: str) -> tuple[int, list[str]]:
    store = SqliteResultsStore.open(results)
    try:
        exp = ExperimentId(experiment)
        spec = store.spec(exp)
        doc = AnalysisPlanDoc.model_validate_json(plan.read_text())
        try:
            analysis_plan, _ = check_plan(spec, doc)
        except AnalysisPlanError as exc:
            return 2, [f"PLAN REFUSED: {exc}"]
        lines: list[str] = []
        trials: list[TrialRecord] = []
        found = mismatched = 0
        for _seq, _kind, digest, prev, record in store.entries():
            if isinstance(record, TrialRecord) and record.experiment_id == exp:
                trials.append(record)
            if not isinstance(record, AnalysisResult) or record.experiment_id != exp:
                continue
            found += 1
            pairs = task_pairs(spec, doc, trials, store.task)
            expected = analysis_record(
                spec, analyse(pairs, analysis_plan), trials, len(pairs), str(prev)
            )
            same = expected is not None and expected == record
            mismatched += not same
            lines.append(f"{'OK' if same else 'MISMATCH'} {digest}")
        if not found:
            return 1, ["NO ANALYSIS"]
        return (1 if mismatched else 0), lines
    finally:
        store.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--experiment", required=True)
    args = parser.parse_args(argv)
    status, lines = check(args.results, args.plan, args.experiment)
    for line in lines:
        print(line)
    return status


if __name__ == "__main__":
    sys.exit(main())
