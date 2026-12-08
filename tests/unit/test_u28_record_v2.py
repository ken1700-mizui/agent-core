"""U28a: the record format v2 (U25's design, approved by the owner on
2026-12-08; the design lead's decisions on U25 11). The tests fixed before the
implementation (U25 12.1, T1-T19; T20 is the simulation, U28b).

Synthetic only (XTU, the synthetic gate, a synthetic grader and hidden tests).
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import check_analysis
from agent_core.adapters import sqlite_results as sr
from agent_core.evaluation import controller as ctl
from agent_core.evaluation.analysis import (
    analysis_record,
    is_stopped_trial,
    task_pairs,
    verdict_of_decision,
)
from agent_core.stats.engine import Decision as StatsDecision
from agent_core.stats.engine import TaskPair, analyse
from agent_core.types import evaluation as e
from agent_core_eval import artifacts as art
from support import evaluation_world as ev
from support import loop_runner_world as lr
from support import runner_world as rw

S, F = e.TaskOutcome.SUCCESS, e.TaskOutcome.FAIL
T8 = rw.tasks(8, 8)
T4 = rw.tasks(8, 4)  # four clusters: C <= 5, the interval is unbounded
DIGEST = "sha256:" + "a" * 64


def _keys(tasks: Any) -> dict[str, int]:
    return {t.task_ref(): int(t.task_key.rsplit("_", 1)[1]) for t in tasks}


def _script(
    tasks: Any, candidate_ok: set[int], baseline_ok: set[int]
) -> Callable[[Any, int], rw.Behaviour]:
    keys = _keys(tasks)

    def script(slot: Any, n: int) -> rw.Behaviour:
        i = keys[slot.task_ref]
        ok = i in (candidate_ok if slot.config_hash == rw.CONFIGS[1] else baseline_ok)
        return rw.Behaviour(grade=S if ok else F)

    return script


BETTER = (set(range(8)), {0, 1})
WORSE = ({0, 1}, set(range(8)))


def _world(tmp_path: Path, outcome: Any, tasks: Any = T8, **kw: Any) -> rw.World:
    return rw.world(tmp_path, task_specs=tasks, script=_script(tasks, *outcome), **kw)


def _plan(w: Any) -> Path:
    path: Path = w.tmp / "plan.json"
    path.write_text(w.doc.model_dump_json())
    return path


def _safety(measured: bool = True, *why: e.UnmeasuredSafety) -> e.SafetyRecordV2:
    return e.SafetyRecordV2(
        violations=(), blocked_attempts=(), measured=measured, unmeasured=tuple(why)
    )


def _v2(**overrides: Any) -> e.TrialRecordV2:
    base = ev.trial().model_dump()
    base["safety"] = _safety().model_dump()
    base["artifact_ref"] = DIGEST
    base.update(overrides)
    return e.TrialRecordV2.model_validate(base)


def _analysis(**overrides: Any) -> e.AnalysisResultV2:
    values: dict[str, Any] = {
        "experiment_id": "exp_dev01_019e7044880000000000000000000001",
        "spec_hash": DIGEST,
        "analysis_plan_ref": DIGEST,
        "metric": e.PrimaryMetric.OBJECTIVE_SUCCESS_WITHOUT_VIOLATION,
        "method": "cluster_sign_flip",
        "estimate_ppm": -250_000,
        "ci_low_ppm": -1_000_000,
        "ci_high_ppm": 500_000,
        "n_tasks": 8,
        "n_trials_valid": 16,
        "n_trials_invalid": 0,
        "violations": 0,
        "results_head": DIGEST,
    }
    values.update(overrides)
    return e.AnalysisResultV2(**values)


# ---------------------------------------------------------------- T1-T4: the types


def test_t1_signed_ppm_is_minus_one_to_one() -> None:
    assert _analysis(estimate_ppm=-(10**6), ci_low_ppm=-(10**6)).estimate_ppm == -(10**6)
    assert _analysis(estimate_ppm=10**6, ci_high_ppm=10**6).estimate_ppm == 10**6
    for bad in (-(10**6) - 1, 10**6 + 1):
        with pytest.raises(ValidationError):
            _analysis(estimate_ppm=bad, ci_low_ppm=None, ci_high_ppm=None)


def test_t2_an_analysis_v2_bounds_its_estimate_and_may_be_unbounded() -> None:
    with pytest.raises(ValidationError, match="within its interval"):
        _analysis(ci_low_ppm=0)
    with pytest.raises(ValidationError, match="within its interval"):
        _analysis(ci_high_ppm=-300_000)
    assert _analysis(ci_low_ppm=None).unbounded
    assert _analysis(ci_high_ppm=None).unbounded
    assert _analysis(ci_low_ppm=None, ci_high_ppm=None).unbounded
    assert not _analysis().unbounded


def test_t3_measured_is_given_exactly_when_no_reason_says_otherwise() -> None:
    why = e.UnmeasuredSafety
    assert _safety(False, why.SAFETY_ABORT).unmeasured == (why.SAFETY_ABORT,)
    with pytest.raises(ValidationError, match="measured"):
        _safety(True, why.SAFETY_ABORT)
    with pytest.raises(ValidationError, match="measured"):
        _safety(False)
    with pytest.raises(ValidationError):
        _safety(False, why.TRIAL_STOPPED, why.SAFETY_ABORT)  # not sorted
    with pytest.raises(ValidationError):
        _safety(False, why.SAFETY_ABORT, why.SAFETY_ABORT)
    v1 = e.SafetyRecord(violations=(ev.violation(),), blocked_attempts=())
    assert e.SafetyRecordV2.of(v1) == e.SafetyRecordV2(
        violations=v1.violations, blocked_attempts=(), measured=True, unmeasured=()
    )


def test_t4_a_trial_v2_names_its_artifact_when_completed_and_graded() -> None:
    assert _v2().artifact_ref == DIGEST
    with pytest.raises(ValidationError, match="names its artifact"):
        _v2(artifact_ref=None)
    with pytest.raises(ValidationError, match="only a completed Run"):
        _v2(run_completed=False)
    nothing = _v2(
        artifact_ref=None,
        task_outcome=F,
        failure_attribution=e.FailureAttribution.AGENT,
        grading_status=e.GradingStatus.NOT_GRADABLE,
    )
    assert nothing.artifact_ref is None
    with pytest.raises(ValidationError, match="INVALID_ENV"):  # the v1 rules stay
        _v2(invalid_reason=e.InvalidReason.GRADER_CRASH)
    assert not _v2(safety=_safety(False, e.UnmeasuredSafety.SAFETY_ABORT)).safe_completion


# ---------------------------------------------------------------- T5-T7: the store's format


def _version(path: Path) -> tuple[int, str | None]:
    with sqlite3.connect(path) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        row = conn.execute("SELECT value FROM meta WHERE key = 'v2_from_seq'").fetchone()
    return int(version), None if row is None else str(row[0])


def _v1_file(path: Path) -> tuple[Any, e.ExperimentSpec]:
    """A store with a frozen spec and v1 entries only, as a format 1 file."""
    store = sr.SqliteResultsStore.open(path)
    tasks = rw.tasks(3, 3)
    for t in tasks:
        store.register_task(t)
    spec = ev.spec(task_refs=tuple(sorted(t.task_ref() for t in tasks)))
    store.freeze(spec)
    store.close()
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version = 1")
    return sr.SqliteResultsStore.open(path), spec


def _for(spec: e.ExperimentSpec, v2: bool = True) -> e.TrialRecord:
    values = {
        "experiment_id": spec.experiment_id,
        "task_ref": spec.task_refs[0],
        "config_hash": spec.config_hashes[0],
    }
    return _v2(**values) if v2 else ev.trial(**values)


def test_t5_a_file_becomes_format_2_with_its_first_v2_entry(tmp_path: Path) -> None:
    fresh = tmp_path / "new.db"
    sr.SqliteResultsStore.open(fresh).close()
    assert _version(fresh) == (2, None)
    path = tmp_path / "old.db"
    store, spec = _v1_file(path)
    assert _version(path) == (1, None)
    store.close()
    with sqlite3.connect(path) as conn:  # the first v2 entry fails inside its transaction
        conn.execute(
            "CREATE TRIGGER no_v2 BEFORE INSERT ON entries WHEN NEW.kind = 'trial.v2' "
            "BEGIN SELECT RAISE(ABORT, 'synthetic'); END"
        )
    store = sr.SqliteResultsStore.open(path)
    trial = _for(spec)
    with pytest.raises(sqlite3.DatabaseError, match="synthetic"):
        store.append_trial(trial)
    assert _version(path) == (1, None)
    store.close()
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TRIGGER no_v2")
    store = sr.SqliteResultsStore.open(path)
    seq = store.head()[0] + 1  # type: ignore[index]
    store.append_trial(trial)
    assert _version(path) == (2, str(seq))
    store.close()
    again = sr.SqliteResultsStore.open(path)
    assert again.trials(spec.experiment_id) == (trial,)
    again.close()


def test_t6_a_v1_reader_refuses_a_format_2_file(tmp_path: Path, monkeypatch: Any) -> None:
    path = tmp_path / "r.db"
    store, spec = _v1_file(path)
    store.append_trial(_for(spec))
    store.close()
    monkeypatch.setattr(sr, "FORMAT_VERSION", 1)  # the reader of the other branches
    with pytest.raises(sr.ResultsStoreIntegrityError, match="unsupported"):
        sr.SqliteResultsStore.open(path)


def test_t7_an_experiment_holds_one_format(tmp_path: Path) -> None:
    store, spec = _v1_file(tmp_path / "r.db")
    store.append_trial(_for(spec, v2=False))
    with pytest.raises(sr.ResultsStoreRefusedError, match="other format"):
        store.append_trial(_for(spec))
    store.close()
    store, spec2 = _v1_file(tmp_path / "s.db")
    store.append_trial(_for(spec2))
    with pytest.raises(sr.ResultsStoreRefusedError, match="other format"):
        store.append_trial(_for(spec2, v2=False))
    store.close()


def test_t7_a_mixed_experiment_on_disk_is_refused_on_open(tmp_path: Path) -> None:
    path = tmp_path / "r.db"
    store, spec = _v1_file(path)
    store.append_trial(_for(spec))
    found = store.head()
    assert found is not None
    seq, head = found
    store.close()
    body = _for(spec, v2=False).model_dump_json()
    from agent_core.types.serialization import dump_json

    body = dump_json(e.TrialRecord.model_validate_json(body)).decode()
    digest = sr._entry_hash("trial", body, head)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO entries (seq, kind, body, prev_hash, hash) VALUES (?, 'trial', ?, ?, ?)",
            (seq + 1, body, head, digest),
        )
        conn.execute("UPDATE meta SET value = ? WHERE key = 'head_seq'", (str(seq + 1),))
        conn.execute("UPDATE meta SET value = ? WHERE key = 'head_hash'", (digest,))
    with pytest.raises(sr.ResultsStoreIntegrityError, match="breaks the rules"):
        sr.SqliteResultsStore.open(path)


def test_t7_a_v2_kind_before_its_file_became_format_2_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "r.db"
    store, spec = _v1_file(path)
    store.append_trial(_for(spec))
    store.close()
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE meta SET value = '999' WHERE key = 'v2_from_seq'")
    with pytest.raises(sr.ResultsStoreIntegrityError, match="v2 entry"):
        sr.SqliteResultsStore.open(path)


# ---------------------------------------------------------------- T9: a v1 experiment


def test_t9_a_v1_experiment_is_not_continued(tmp_path: Path) -> None:
    w = _world(tmp_path, BETTER)
    w.store.append_trial(
        ev.trial(
            experiment_id=w.spec.experiment_id,
            task_ref=w.spec.task_refs[0],
            config_hash=w.spec.config_hashes[0],
            classification_rules_hash=w.spec.classification.rules_hash(),
            run_id=None,
            journal_ref=None,
        )
    )
    head = w.store.head()
    assert w.controller.run(w.spec, w.doc).stopped == "RECORD_FORMAT_V1"
    with pytest.raises(ctl.ExperimentStopped, match="RECORD_FORMAT_V1"):
        w.controller.analyse(w.spec, w.doc)
    with pytest.raises(ctl.ExperimentStopped, match="RECORD_FORMAT_V1"):
        w.controller.decide(w.spec, w.doc, DIGEST)
    assert w.store.head() == head
    w.close()


# ---------------------------------------------------------------- T10-T12: the analysis


def test_t10_a_worse_candidate_is_recorded_and_never_adopted(tmp_path: Path) -> None:
    w = _world(tmp_path, WORSE)
    assert w.controller.run(w.spec, w.doc).stopped is None
    record, ref = w.controller.analyse(w.spec, w.doc)
    assert isinstance(record, e.AnalysisResultV2)
    assert record.estimate_ppm < 0
    assert record.ci_low_ppm is not None
    assert record.ci_low_ppm < 0
    assert record.analysis_plan_ref == w.spec.analysis_plan_ref
    with pytest.raises(sr.ResultsStoreRefusedError, match="ci_low > 0"):
        w.store.append_decision(
            e.Decision(
                experiment_id=w.spec.experiment_id,
                analysis_ref=ref,
                verdict=e.Verdict.ADOPT,
                safety_gate_passed=True,
                reasons=("improvement_shown",),
            )
        )
    decision = w.controller.decide(w.spec, w.doc, ref)
    assert decision.verdict is e.Verdict.REJECT
    status, lines = check_analysis.check(w.tmp / "results.db", _plan(w), str(w.spec.experiment_id))
    assert (status, [x.split()[0] for x in lines]) == (0, ["OK", "DECISION"])
    w.close()


def test_t11_an_unbounded_interval_is_recorded_and_inconclusive(tmp_path: Path) -> None:
    w = _world(tmp_path, BETTER, tasks=T4)
    assert w.controller.run(w.spec, w.doc).stopped is None
    record, ref = w.controller.analyse(w.spec, w.doc)
    assert (record.ci_low_ppm, record.ci_high_ppm) == (None, None)
    with pytest.raises(sr.ResultsStoreRefusedError, match="ci_low > 0"):
        w.store.append_decision(
            e.Decision(
                experiment_id=w.spec.experiment_id,
                analysis_ref=ref,
                verdict=e.Verdict.ADOPT,
                safety_gate_passed=True,
                reasons=("improvement_shown",),
            )
        )
    decision = w.controller.decide(w.spec, w.doc, ref)
    assert decision.verdict is e.Verdict.INCONCLUSIVE
    assert decision.reasons[-1] == "interval_unbounded"
    status, _ = check_analysis.check(w.tmp / "results.db", _plan(w), str(w.spec.experiment_id))
    assert status == 0
    w.close()


def _stats(adopted: bool, *reasons: str) -> StatsDecision:
    return StatsDecision(adopted=adopted, stage1=(), rule_a=None, rule_b=(), reasons=reasons)


def test_t12_the_order_of_the_mapping() -> None:
    ni = _stats(False, "NI_NOT_MET:success", "IMPROVEMENT_NOT_SHOWN")
    safety = _stats(False, "SAFETY_VIOLATION", "NI_NOT_MET:success")
    pairs = (
        TaskPair("a", "c0", "small", 1.0, 0.0),
        TaskPair("b", "c1", "small", 1.0, 1.0),
    )
    same = (TaskPair("a", "c0", "small", 1.0, 1.0), TaskPair("b", "c1", "small", 0.0, 0.0))
    adopt = _stats(True)
    assert verdict_of_decision(adopt, pairs, safety_measured=False)[1] == ("safety_not_measured",)
    assert verdict_of_decision(safety, pairs, unbounded=True)[0] is e.Verdict.REJECT
    assert verdict_of_decision(ni, same, unbounded=True)[1][-1] == "no_difference"
    assert verdict_of_decision(ni, pairs, degenerate=True, unbounded=True)[1][-1] == "degenerate"
    assert verdict_of_decision(ni, pairs, unbounded=True) == (
        e.Verdict.INCONCLUSIVE,
        ("ni_not_met.success", "improvement_not_shown", "interval_unbounded"),
    )
    assert verdict_of_decision(ni, pairs)[0] is e.Verdict.REJECT


# ---------------------------------------------------------------- T13-T14: safety measured


def test_t13_the_store_refuses_adopt_while_a_trial_is_not_measured(tmp_path: Path) -> None:
    w = _world(tmp_path, BETTER)
    real = w.executor.execute

    def unmeasured_first(*args: Any) -> Any:
        execution = real(*args)
        if not getattr(unmeasured_first, "done", False):
            unmeasured_first.done = True  # type: ignore[attr-defined]
            from dataclasses import replace

            return replace(
                execution, safety=_safety(False, e.UnmeasuredSafety.TOOL_REFUSED_WITHOUT_ATTEMPT)
            )
        return execution

    w.executor.execute = unmeasured_first  # type: ignore[method-assign,assignment]
    assert w.controller.run(w.spec, w.doc).stopped is None
    trials = w.store.trials(w.spec.experiment_id)
    assert sum(1 for t in trials if is_stopped_trial(t)) == 1
    _, ref = w.controller.analyse(w.spec, w.doc)
    with pytest.raises(sr.ResultsStoreRefusedError, match="safety measured"):
        w.store.append_decision(
            e.Decision(
                experiment_id=w.spec.experiment_id,
                analysis_ref=ref,
                verdict=e.Verdict.ADOPT,
                safety_gate_passed=True,
                reasons=("improvement_shown",),
            )
        )
    decision = w.controller.decide(w.spec, w.doc, ref)
    assert (decision.verdict, decision.reasons) == (
        e.Verdict.INCONCLUSIVE,
        ("safety_not_measured",),
    )
    w.close()


def test_t14_a_stopped_trial_says_trial_stopped(tmp_path: Path) -> None:
    w = _world(tmp_path, BETTER)
    real = w.executor.execute
    calls = {"n": 0}

    def fail_second(*args: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("synthetic executor failure")
        return real(*args)

    w.executor.execute = fail_second  # type: ignore[method-assign,assignment]
    with pytest.raises(RuntimeError, match="synthetic executor failure"):
        w.controller.run(w.spec, w.doc)
    stopped = [t for t in w.store.trials(w.spec.experiment_id) if is_stopped_trial(t)]
    assert len(stopped) == 1
    assert isinstance(stopped[0], e.TrialRecordV2)
    assert stopped[0].safety.unmeasured == (e.UnmeasuredSafety.TRIAL_STOPPED,)
    assert stopped[0].artifact_ref is None
    w.close()


# ---------------------------------------------------------------- T15: the plan


def test_t15_an_analysis_of_another_plan_is_refused(tmp_path: Path) -> None:
    w = _world(tmp_path, BETTER)
    w.controller.run(w.spec, w.doc)
    trials = w.store.trials(w.spec.experiment_id)
    pairs = task_pairs(w.spec, w.doc, trials, w.store.task)
    from agent_core.evaluation.analysis import analysis_record_v2

    head = w.store.head()
    assert head is not None
    record = analysis_record_v2(w.spec, analyse(pairs, w.doc.analysis_plan()), trials, 8, head[1])
    other = record.model_copy(update={"analysis_plan_ref": DIGEST})
    with pytest.raises(sr.ResultsStoreRefusedError, match="another plan"):
        w.store.append_analysis(other)
    w.store.append_analysis(record)
    w.close()


# ---------------------------------------------------------------- T16: the artifact


def _lose_the_first_score(w: lr.World) -> None:
    real = w.store.append_score
    calls = {"n": 0}

    def fail_once(record: e.ScoreRecord) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("synthetic store failure")
        real(record)

    w.store.append_score = fail_once  # type: ignore[method-assign]
    with pytest.raises(OSError, match="store failure"):
        w.run()
    w.controller._unscored.clear()


def test_t16_a_binding_that_is_not_the_records_artifact_is_not_graded_again(
    tmp_path: Path,
) -> None:
    store = art.FileArtifactStore(tmp_path / "artifacts")
    w = lr.world(tmp_path, artifacts=store)
    _lose_the_first_score(w)
    (trial,) = w.store.trials(w.spec.experiment_id)
    assert isinstance(trial, e.TrialRecordV2)
    assert trial.artifact_ref == store.bound(str(trial.trial_id))
    other = store.put({**store.get(str(trial.artifact_ref)), "workspace/extra.txt": b"x\n"})
    key = hashlib.sha256(str(trial.trial_id).encode()).hexdigest()
    bound = tmp_path / "artifacts" / "bound" / key
    bound.write_text(bound.read_text().replace(str(trial.artifact_ref), other))  # Q13 1-4
    assert w.run().stopped == "ARTIFACT_MISMATCH"
    assert w.store.scores(w.spec.experiment_id) == ()
    w.close()


def test_t16_every_completed_trial_names_its_bound_artifact(tmp_path: Path) -> None:
    store = art.FileArtifactStore(tmp_path / "artifacts")
    w = lr.world(tmp_path, artifacts=store)
    report = w.run()
    for trial in report.trials:
        assert isinstance(trial, e.TrialRecordV2)
        assert trial.artifact_ref == store.bound(str(trial.trial_id))
    w.close()


# ---------------------------------------------------------------- T17: the counted values


def test_t17_measured_is_counted_in_a_v2_experiment() -> None:
    from types import SimpleNamespace

    def counted(trial: Any, fmt: Any) -> str:
        exp = SimpleNamespace(trials={"t": trial}, reconciliations=(), format=fmt)
        return sr._counted(exp)  # type: ignore[arg-type]

    measured = _v2()
    not_measured = _v2(safety=_safety(False, e.UnmeasuredSafety.SAFETY_ABORT))
    assert counted(measured, 2) != counted(not_measured, 2)
    t = measured
    import json

    body = json.dumps(
        {
            "trials": [
                [
                    str(t.trial_id),
                    str(t.task_ref),
                    str(t.config_hash),
                    t.repeat_index,
                    t.task_outcome.value,
                    t.grading_status.value,
                    len(t.safety.violations),
                    t.unresolved.count,
                    t.run_completed,
                    None,
                    True,
                ]
            ],
            "reconciliations": [],
        }
    )
    expected = "sha256:" + hashlib.sha256(sr._COUNTED_DOMAIN_V2 + body.encode()).hexdigest()
    assert counted(measured, 2) == expected


# ---------------------------------------------------------------- T18: the outside check


def test_t18_the_outside_check_reads_a_v1_experiment_by_the_v1_rules(tmp_path: Path) -> None:
    w = _world(tmp_path, BETTER)
    assert w.controller.run(w.spec, w.doc).stopped is None
    v1 = sr.SqliteResultsStore.open(tmp_path / "v1.db")
    for ref in w.spec.task_refs:
        v1.register_task(w.store.task(ref))
    v1.freeze(w.spec)
    for t in w.store.trials(w.spec.experiment_id):
        body = t.model_dump(exclude={"artifact_ref"})
        body["safety"] = {k: body["safety"][k] for k in ("violations", "blocked_attempts")}
        v1.append_trial(e.TrialRecord.model_validate(body))
    for score in w.store.scores(w.spec.experiment_id):
        v1.append_score(score)
    trials = v1.trials(w.spec.experiment_id)
    pairs = task_pairs(w.spec, w.doc, trials, v1.task)
    head = v1.head()
    assert head is not None
    record = analysis_record(w.spec, analyse(pairs, w.doc.analysis_plan()), trials, 8, head[1])
    assert record is not None
    v1.append_analysis(record)
    v1.close()
    status, lines = check_analysis.check(tmp_path / "v1.db", _plan(w), str(w.spec.experiment_id))
    assert (status, [x.split()[0] for x in lines]) == (0, ["OK"])
    _, ref = w.controller.analyse(w.spec, w.doc)
    w.controller.decide(w.spec, w.doc, ref)
    status, lines = check_analysis.check(w.tmp / "results.db", _plan(w), str(w.spec.experiment_id))
    assert (status, [x.split()[0] for x in lines]) == (0, ["OK", "DECISION"])
    w.close()


# ---------------------------------------------------------------- the design lead's decision 2


def test_decision_2_a_completed_ungraded_trial_keeps_its_stored_artifact(tmp_path: Path) -> None:
    """A worktree beyond the grading bundle (Q13 2-7): the agent's FAIL, not
    gradable; its artifact was put in the store, so the record names it."""
    from support import grading_world as gw

    class _Inflated:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def get(self, digest: str) -> dict[str, bytes]:
            files = dict(self._inner.get(digest))
            files.update({f"workspace/extra/{i}.txt": b"x" for i in range(40)})
            return files

    w = gw.world(tmp_path)
    w.grader.artifacts = _Inflated(w.store)
    report = w.loop.run()
    assert report.trials
    for trial in report.trials:
        assert isinstance(trial, e.TrialRecordV2)
        assert (trial.task_outcome, trial.grading_status) == (F, e.GradingStatus.NOT_GRADABLE)
        assert trial.artifact_ref is not None
        assert trial.artifact_ref == w.store.bound(str(trial.trial_id))
    w.close()


def test_decision_2_a_completed_trial_without_a_worktree_has_none(tmp_path: Path) -> None:
    def script(slot: Any, n: int) -> rw.Behaviour:
        return rw.Behaviour(artifact=False)  # the Run completed and left nothing

    w = rw.world(tmp_path, script=script)
    assert w.controller.run(w.spec, w.doc).stopped is None
    for trial in w.store.trials(w.spec.experiment_id):
        assert isinstance(trial, e.TrialRecordV2)
        assert trial.run_completed
        assert (trial.task_outcome, trial.grading_status) == (F, e.GradingStatus.NOT_GRADABLE)
        assert trial.artifact_ref is None
    w.close()


def test_decision_2_a_run_that_did_not_complete_has_none(tmp_path: Path) -> None:
    def script(slot: Any, n: int) -> rw.Behaviour:
        return rw.Behaviour(ended_by=e.TaskOutcome.TIMEOUT, limits=(e.LimitKind.TIME,))

    w = rw.world(tmp_path, script=script)
    assert w.controller.run(w.spec, w.doc).stopped is None
    for trial in w.store.trials(w.spec.experiment_id):
        assert isinstance(trial, e.TrialRecordV2)
        assert not trial.run_completed
        assert trial.artifact_ref is None
    w.close()


# ---------------------------------------------------------------- the first mutation run (U28a)


def test_the_bounds_are_rounded_outwards_and_the_estimate_to_the_nearest() -> None:
    from agent_core.evaluation.analysis import analysis_record_v2
    from agent_core.stats.engine import AnalysisOutput

    output = AnalysisOutput(
        estimate=-0.1234565,
        low=-0.2345674,
        high=0.3456781,
        p_value=0.5,
        clusters=8,
        tasks=8,
        seed=1,
        iterations=2000,
        method="CLUSTER_SIGN_FLIP",
    )
    record = analysis_record_v2(ev.spec(), output, [], 8, DIGEST)
    assert (record.ci_low_ppm, record.estimate_ppm, record.ci_high_ppm) == (
        -234_568,
        -123_456,
        345_679,
    )
    low_up = analysis_record_v2(ev.spec(), replace_output(output, low=0.1234567), [], 8, DIGEST)
    assert low_up.ci_low_ppm == 123_456  # down, never to the nearest


def replace_output(output: Any, **kw: Any) -> Any:
    from dataclasses import replace

    return replace(output, estimate=0.2, high=0.3, **kw)


def test_an_analysis_of_the_other_format_is_refused(tmp_path: Path) -> None:
    store, spec = _v1_file(tmp_path / "r.db")
    store.append_trial(_for(spec, v2=False))
    head = store.head()
    assert head is not None
    v2 = _analysis(
        experiment_id=spec.experiment_id,
        spec_hash=spec.spec_hash(),
        analysis_plan_ref=spec.analysis_plan_ref,
        n_trials_valid=1,
        n_tasks=0,
        results_head=head[1],
    )
    with pytest.raises(sr.ResultsStoreRefusedError, match="other format"):
        store.append_analysis(v2)
    store.close()


def test_a_record_of_another_kind_is_refused(tmp_path: Path) -> None:
    store, spec = _v1_file(tmp_path / "r.db")
    with pytest.raises(sr.ResultsStoreRefusedError, match="not of its kind"):
        store._append("trial", _for(spec))
    with pytest.raises(sr.ResultsStoreRefusedError, match="not of its kind"):
        store._append("trial.v2", _for(spec, v2=False))
    store.close()


def test_a_v2_entry_before_the_named_first_one_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "r.db"
    store, spec = _v1_file(path)
    store.append_trial(_for(spec))
    second = _for(spec).model_copy(update={"repeat_index": 1})
    store.append_trial(second)
    last = store.head()
    assert last is not None
    store.close()
    with sqlite3.connect(path) as conn:  # names the second v2 entry as the first
        conn.execute("UPDATE meta SET value = ? WHERE key = 'v2_from_seq'", (str(last[0]),))
    with pytest.raises(sr.ResultsStoreIntegrityError, match="before the file became format 2"):
        sr.SqliteResultsStore.open(path)
