"""U15b (U13 decision 7): the outside check of an experiment's analyses.

For each analysis of the experiment in a Results Store, recompute it from the
trials stored before it and the analysis plan document (whose digest must be
the spec's ``analysis_plan_ref``), with the same code as the Controller
(``agent_core.evaluation.analysis``), and compare every field. Read only.

    python tools/check_analysis.py --results results.db --plan plan.json --experiment <id>

U18 (P124 #4): each decision is checked too. Its verdict, Safety Gate and
reasons are recomputed from the analysis it names (the trials stored before
that analysis) with the registered mapping (``decide``, ``verdict_of_decision``)
and compared with the stored decision (``DECISION OK`` or ``DECISION MISMATCH``).

Exit status: 0 every analysis and decision matches (and there is an analysis);
1 a mismatch or no analysis; 2 the plan is refused (another digest, not registered, other
configurations). U28 (the record format v2, approved by the owner on
2026-12-08): a v2 analysis (``AnalysisResultV2``) is recomputed as v2 (signed, an
infinite end None, the plan's reference compared too) and its decision with the
v2 rules (safety measured from the records, an infinite end INCONCLUSIVE); a v1
analysis as before (v1 records are checked by the v1 rules).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from agent_core.adapters.sqlite_results import SqliteResultsStore
from agent_core.evaluation.analysis import (
    PRIMARY_METRIC,
    analysis_record,
    analysis_record_v2,
    degenerate,
    is_stopped_trial,
    task_pairs,
    verdict_of_decision,
)
from agent_core.evaluation.plan import AnalysisPlanDoc, AnalysisPlanError, check_plan
from agent_core.stats.engine import analyse, decide
from agent_core.types.evaluation import AnalysisResult, AnalysisResultV2, Decision, TrialRecord
from agent_core.types.ids import ExperimentId


def check(results: Path, plan: Path, experiment: str) -> tuple[int, list[str]]:
    store = SqliteResultsStore.open(results)
    try:
        exp = ExperimentId(experiment)
        spec = store.spec(exp)
        doc = AnalysisPlanDoc.model_validate_json(plan.read_text())
        try:
            analysis_plan, registration = check_plan(spec, doc)
        except AnalysisPlanError as exc:
            return 2, [f"PLAN REFUSED: {exc}"]
        lines: list[str] = []
        trials: list[TrialRecord] = []
        found = mismatched = 0
        analysed: dict[str, list[TrialRecord]] = {}  # analysis entry -> its trials
        records: dict[str, AnalysisResult | AnalysisResultV2] = {}
        for _seq, _kind, digest, prev, record in store.entries():
            if isinstance(record, TrialRecord) and record.experiment_id == exp:
                trials.append(record)
            if isinstance(record, Decision) and record.experiment_id == exp:
                same = _decision(
                    spec, doc, analysis_plan, registration, analysed, records, record, store
                )
                mismatched += not same
                lines.append(f"{'DECISION OK' if same else 'DECISION MISMATCH'} {digest}")
                continue
            if (
                not isinstance(record, (AnalysisResult, AnalysisResultV2))
                or record.experiment_id != exp
            ):
                continue
            analysed[str(digest)] = list(trials)
            records[str(digest)] = record
            found += 1
            pairs = task_pairs(spec, doc, trials, store.task)
            output = analyse(pairs, analysis_plan)
            expected: AnalysisResult | AnalysisResultV2 | None
            if isinstance(record, AnalysisResultV2):
                expected = analysis_record_v2(spec, output, trials, len(pairs), str(prev))
            else:
                expected = analysis_record(spec, output, trials, len(pairs), str(prev))
            same = expected is not None and expected == record
            mismatched += not same
            lines.append(f"{'OK' if same else 'MISMATCH'} {digest}")
        if not found:
            return 1, ["NO ANALYSIS"]
        return (1 if mismatched else 0), lines
    finally:
        store.close()


def _decision(
    spec: Any,
    doc: AnalysisPlanDoc,
    analysis_plan: Any,
    registration: Any,
    analysed: dict[str, list[TrialRecord]],
    records: dict[str, AnalysisResult | AnalysisResultV2],
    record: Decision,
    store: SqliteResultsStore,
) -> bool:
    """The decision the registered mapping gives on the analysis it names."""
    trials = analysed.get(str(record.analysis_ref))
    if trials is None:
        return False
    pairs = task_pairs(spec, doc, trials, store.task)
    violations = sum(len(t.safety.violations) for t in trials)
    stats = decide(
        registration, {PRIMARY_METRIC: pairs}, analysis_plan, safety_violations=violations
    )
    verdict, reasons = verdict_of_decision(
        stats,
        pairs,
        safety_measured=not any(is_stopped_trial(t) for t in trials),
        degenerate=degenerate(pairs, analysis_plan),  # U27 (P127 #1)
        unbounded=_unbounded(records[str(record.analysis_ref)]),  # U28 (U25 8)
    )
    expected = Decision(
        experiment_id=record.experiment_id,
        analysis_ref=record.analysis_ref,
        verdict=verdict,
        safety_gate_passed=violations == 0,
        reasons=reasons,
    )
    return expected == record


def _unbounded(analysis: AnalysisResult | AnalysisResultV2) -> bool:
    return isinstance(analysis, AnalysisResultV2) and analysis.unbounded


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
