"""U08: the remaining C02 test gaps T25-F6, F7, F8 (T25-F9 is in
``test_u08_catalog.py``; T25-F5 is in the E-6 parts, outside this range).

The behaviours are unchanged: each test pins one rule that a C02 T25 mutant
(audit/evidence/T25/mutants.py) broke without any test failing.

- T25-F6 (stats): the evidence levels E2 and E3 at the registered rule (S12,
  S13), the sign-flip p-value's tie at zero (S18), the cluster-t p-value is two
  sided (S19), Holm's boundary is inclusive (S22).
- T25-F7 (results store): a trial's configuration is in the spec (R08), a trial
  id is unique across experiments (R10), the experiment cap's boundary (R13),
  the entry hash covers the previous hash (R24), a duplicate stored entry is
  refused on open (R26), the file's application id (R29).
- T25-F8 (context): ``derived_from`` names an earlier item (X07), the latest
  input keeps tier I3 (X09), the margin's minimum (X14), a pair with a MUST
  member is never split or dropped (X21), a required fact is OPEN (X25), tool
  names are unique (X26).
"""

from __future__ import annotations

import itertools
import math
import random
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters import sqlite_results as sr
from agent_core.adapters.sqlite_results import (
    ResultsStoreIntegrityError,
    ResultsStoreRefusedError,
    SqliteResultsStore,
)
from agent_core.stats import engine as se
from agent_core.types import evaluation as e
from agent_core.types.context import Channel, FactStatus, InputKind, Priority, ProvenanceClass
from agent_core.types.errors import ContextError
from agent_core.types.ids import ExperimentId, TrialId
from agent_core.types.model import ToolSpec
from support import builders as b
from support import context_world as cw
from support.evaluation_world import budget, spec, trial

# ---------------------------------------------------------------- T25-F6 stats


def _pairs(mu: float, spread: float, n: int = 40) -> list[se.TaskPair]:
    return [
        se.TaskPair(f"t{c}", f"c{c:02d}", "h0", 0.0, mu + spread * (((c * 7) % 11) - 5) / 5)
        for c in range(n)
    ]


PLAN = se.AnalysisPlan(seed=1, sensitivity=False)
EXISTS_ONLY = (_pairs(0.1, 0.05), 0.5)  # [0.090, 0.111] with a margin of 0.5
ESTIMATE = (_pairs(0.1, 0.3), 0.05)  # [0.041, 0.166]: estimate above 0.05, low below
CONFIRMED = (_pairs(0.06, 0.05), 0.05)  # [0.050, 0.071]: low at or above 0.05


def _practical(data: list[se.TaskPair], margin: float) -> str:
    out = se.analyse(data, se.AnalysisPlan(seed=1, sensitivity=False, level=0.95))
    return se.verdict_of(out, delta_ni=math.inf, delta_imp=margin).practical


def _adopted(data: list[se.TaskPair], margin: float, evidence: se.Evidence) -> bool:
    reg = se.Registration(
        rule=se.Rule.A,
        maintained=(se.Maintained("success", 0.03),),
        delta_imp_primary=margin,
        evidence_a=evidence,
    )
    return se.decide(reg, {"success": data}, PLAN, safety_violations=0).adopted


def test_t25_f6_the_data_have_the_levels_named() -> None:
    assert _practical(*EXISTS_ONLY) == "EXISTS_ONLY"
    assert _practical(*ESTIMATE) == "PRACTICAL_ESTIMATE"
    assert _practical(*CONFIRMED) == "PRACTICAL_CONFIRMED"


@pytest.mark.parametrize(
    ("case", "evidence", "adopted"),
    [
        (EXISTS_ONLY, se.Evidence.E1, True),
        (EXISTS_ONLY, se.Evidence.E2, False),  # S13
        (EXISTS_ONLY, se.Evidence.E3, False),
        (ESTIMATE, se.Evidence.E2, True),
        (ESTIMATE, se.Evidence.E3, False),  # S12
        (CONFIRMED, se.Evidence.E3, True),
    ],
)
def test_t25_f6_the_registered_evidence_level_decides(
    case: tuple[list[se.TaskPair], float], evidence: se.Evidence, adopted: bool
) -> None:
    assert _adopted(*case, evidence) is adopted


def test_t25_f6_the_default_registration_is_e2() -> None:
    data, margin = EXISTS_ONLY
    reg = se.Registration(
        rule=se.Rule.A, maintained=(se.Maintained("success", 0.03),), delta_imp_primary=margin
    )
    assert reg.evidence_a is se.Evidence.E2
    assert not se.decide(reg, {"success": data}, PLAN, safety_violations=0).adopted


def test_t25_f6_the_sign_flip_p_value_counts_a_tie_at_zero() -> None:
    # Clusters whose contributions cancel: some sign patterns give exactly 0.
    data = [
        se.TaskPair("a", "c1", "h0", 0.0, 1.0),
        se.TaskPair("b", "c2", "h0", 1.0, 0.0),
        se.TaskPair("c", "c3", "h0", 0.0, 0.0),
        se.TaskPair("d", "c4", "h0", 0.0, 2.0),
    ]
    scores = se.cluster_scores(data, se.Weighting.TASK_COUNT)
    result = se.cluster_sign_flip_interval(scores, level=0.95, rng=random.Random(1))  # noqa: S311
    p, q = scores.numerators, scores.weights
    ratios = [
        sum(p[i] for i in picked) / sum(q[i] for i in picked)
        for size in range(1, len(p) + 1)
        for picked in itertools.combinations(range(len(p)), size)
    ]
    assert any(r == 0.0 for r in ratios)
    patterns = 1 << len(p)
    below = (1 + sum(r <= 0.0 for r in ratios)) / patterns
    above = (1 + sum(r >= 0.0 for r in ratios)) / patterns
    assert result.p_zero == pytest.approx(min(1.0, 2.0 * min(below, above)))


def test_t25_f6_the_cluster_t_p_value_is_two_sided() -> None:
    data = _pairs(0.02, 0.3, n=30)
    scores = se.cluster_scores(data, se.Weighting.TASK_COUNT)
    result = se.cluster_t_interval(scores, level=0.95)
    assert result.standard_error is not None
    assert result.df is not None
    t = scores.estimate / result.standard_error
    expected = 2.0 * (1.0 - se.t_cdf(abs(t), result.df))
    assert result.p_zero == pytest.approx(min(1.0, expected))
    assert 0.0 < result.p_zero < 1.0


def test_t25_f6_holm_rejects_at_alpha_inclusive() -> None:
    assert se.holm_reject([0.025], alpha=0.025) == [True]
    assert se.holm_reject([0.0250001], alpha=0.025) == [False]
    assert se.holm_reject([0.0125, 0.025], alpha=0.025) == [True, True]
    assert se.holm_reject([0.02, 0.03], alpha=0.025) == [False, False]


# ---------------------------------------------------------------- T25-F7 results store


def _task(key: str) -> e.TaskSpec:
    return e.TaskSpec(
        task_key=key,
        version="1.0.0",
        source=e.TaskSource.DEV,
        goal_ref=b.digest(f"goal-{key}"),
        done_criteria=(b.digest(f"c-{key}"),),
        grader_ref=b.digest("grader"),
        repo_cluster="cluster_a",
        stratum="small",
    )


def _store(tmp_path: Path, **spec_overrides: Any) -> tuple[SqliteResultsStore, e.ExperimentSpec]:
    store = SqliteResultsStore.open(tmp_path / "results.db")
    tasks = [_task(f"dev_task_{i}") for i in range(3)]
    for t in tasks:
        store.register_task(t)
    s = spec(task_refs=tuple(sorted(t.task_ref() for t in tasks)), **spec_overrides)
    store.freeze(s)
    return store, s


def _trial(s: e.ExperimentSpec, **kw: Any) -> e.TrialRecord:
    values: dict[str, Any] = {
        "experiment_id": s.experiment_id,
        "task_ref": s.task_refs[0],
        "config_hash": s.config_hashes[0],
        "classification_rules_hash": s.classification.rules_hash(),
    }
    values.update(kw)
    return trial(**values)


def test_t25_f7_a_score_needs_its_trial(tmp_path: Path) -> None:
    store, s = _store(tmp_path)
    stored = _trial(s)
    store.append_trial(stored)
    score = e.ScoreRecord(
        trial_id=b.new_id(TrialId),  # no such trial
        experiment_id=s.experiment_id,
        grader_version=s.grader_version,
        grading_status=stored.grading_status,
        task_outcome=stored.task_outcome,
        points=10,
        max_points=10,
        evidence_ref=b.digest("score"),
    )
    with pytest.raises(ResultsStoreRefusedError, match="needs its trial"):
        store.append_score(score)
    store.append_score(score.model_copy(update={"trial_id": stored.trial_id}))
    store.close()


def test_t25_f7_an_analysis_names_the_frozen_spec(tmp_path: Path) -> None:
    store, s = _store(tmp_path)
    store.append_trial(_trial(s))
    store.append_trial(_trial(s, config_hash=s.config_hashes[1]))
    trials = store.trials(s.experiment_id)
    counts = e.success_counts(trials)
    head = store.head()
    assert head is not None
    analysis = e.AnalysisResult(
        experiment_id=s.experiment_id,
        spec_hash=spec(seed=99).spec_hash(),  # another spec
        metric=s.classification.primary_metric,
        method="cluster_t",
        estimate_ppm=50_000,
        ci_low_ppm=10_000,
        ci_high_ppm=90_000,
        n_tasks=1,
        n_trials_valid=counts.denominator,
        n_trials_invalid=counts.invalid,
        violations=0,
        results_head=head[1],
    )
    with pytest.raises(ResultsStoreRefusedError, match="another spec"):
        store.append_analysis(analysis)
    store.append_analysis(analysis.model_copy(update={"spec_hash": s.spec_hash()}))
    store.close()


def test_t25_f7_a_trial_of_another_configuration_is_refused(tmp_path: Path) -> None:
    store, s = _store(tmp_path)
    with pytest.raises(ResultsStoreRefusedError, match="config"):
        store.append_trial(_trial(s, config_hash=b.digest("config-not-frozen")))
    store.append_trial(_trial(s))
    store.close()


def test_t25_f7_a_trial_id_is_unique_across_experiments(tmp_path: Path) -> None:
    store, s = _store(tmp_path)
    other = spec(experiment_id=b.new_id(ExperimentId), task_refs=s.task_refs, seed=8)
    store.freeze(other)
    first = _trial(s)
    store.append_trial(first)
    with pytest.raises(ResultsStoreRefusedError, match="once"):
        store.append_trial(_trial(other, trial_id=first.trial_id))
    store.close()


def test_t25_f7_the_experiment_cap_is_reached_not_passed(tmp_path: Path) -> None:
    store, s = _store(tmp_path, budget=budget(experiment_cap_xtu=2_500, trial_cap_xtu=1_000))
    slots = [(t, c) for t in s.task_refs for c in s.config_hashes]
    for (task, config), cost in zip(slots, (1_000, 1_000, 500), strict=False):
        store.append_trial(
            _trial(
                s, task_ref=task, config_hash=config, cost=e.TrialCost(settled_xtu=cost, held=())
            )
        )  # 2,500: exactly the cap
    task, config = slots[3]
    with pytest.raises(ResultsStoreRefusedError, match="experiment cap"):
        store.append_trial(
            _trial(s, task_ref=task, config_hash=config, cost=e.TrialCost(settled_xtu=1, held=()))
        )
    store.close()


def _raw(tmp_path: Path, *statements: tuple[str, tuple[Any, ...]]) -> None:
    conn = sqlite3.connect(tmp_path / "results.db")
    try:
        conn.execute("DROP TRIGGER IF EXISTS entries_no_update")
        conn.execute("DROP TRIGGER IF EXISTS entries_no_delete")
        for sql, args in statements:
            conn.execute(sql, args)
        conn.commit()
    finally:
        conn.close()


def _read(tmp_path: Path, sql: str) -> Any:
    conn = sqlite3.connect(tmp_path / "results.db")
    try:
        return conn.execute(sql).fetchone()
    finally:
        conn.close()


def test_t25_f7_the_entry_hash_covers_the_previous_entry(tmp_path: Path) -> None:
    """The first entry removed and the rest renumbered, with the chain columns and
    the head patched: the second entry's own hash still names the first."""
    store = SqliteResultsStore.open(tmp_path / "results.db")
    store.register_task(_task("dev_task_a"))
    store.register_task(_task("dev_task_b"))
    store.close()
    (second,) = _read(tmp_path, "SELECT hash FROM entries WHERE seq = 2")
    _raw(
        tmp_path,
        ("DELETE FROM entries WHERE seq = 1", ()),
        ("UPDATE entries SET seq = 1, prev_hash = NULL WHERE seq = 2", ()),
        ("UPDATE meta SET value = '1' WHERE key = 'head_seq'", ()),
        ("UPDATE meta SET value = ? WHERE key = 'head_hash'", (second,)),
    )
    with pytest.raises(ResultsStoreIntegrityError, match="hash"):
        SqliteResultsStore.open(tmp_path / "results.db")


def test_t25_f7_a_duplicate_stored_entry_is_refused_on_open(tmp_path: Path) -> None:
    store = SqliteResultsStore.open(tmp_path / "results.db")
    store.register_task(_task("dev_task_a"))
    store.close()
    kind, body, digest = _read(tmp_path, "SELECT kind, body, hash FROM entries WHERE seq = 1")
    again = sr._entry_hash(kind, body, digest)
    _raw(
        tmp_path,
        (
            "INSERT INTO entries (seq, kind, body, prev_hash, hash) VALUES (2, ?, ?, ?, ?)",
            (kind, body, digest, again),
        ),
        ("UPDATE meta SET value = '2' WHERE key = 'head_seq'", ()),
        ("UPDATE meta SET value = ? WHERE key = 'head_hash'", (again,)),
    )
    with pytest.raises(ResultsStoreIntegrityError, match="twice"):
        SqliteResultsStore.open(tmp_path / "results.db")


def test_t25_f7_a_file_of_another_application_is_refused(tmp_path: Path) -> None:
    SqliteResultsStore.open(tmp_path / "results.db").close()
    _raw(tmp_path, ("PRAGMA application_id = 1", ()))
    with pytest.raises(ResultsStoreIntegrityError, match="not an Agent Core results store"):
        SqliteResultsStore.open(tmp_path / "results.db")


# ---------------------------------------------------------------- T25-F8 context


def _refused(items: tuple[Any, ...], match: str, **overrides: Any) -> None:
    with pytest.raises(ContextError, match=match):
        cw.build(cw.inputs(*items, **overrides))


def test_t25_f8_derived_from_names_an_earlier_item() -> None:
    later = cw.item(
        "doc.later",
        "later text",
        Channel.EXTERNAL_DOCUMENT,
        ProvenanceClass.EXTERNAL_EXTRACTED,
        seq=20,
    )
    early = cw.item(
        "note.early",
        "derived from the later one",
        Channel.MODEL_OUTPUT,
        ProvenanceClass.MODEL_HYPOTHESIS,
        seq=10,
        derived_from=("doc.later",),
    )
    _refused((*cw.standard_items(), later, early), "DERIVED_FROM_UNKNOWN")
    # The same seq: an item placed just before (its id sorts first) is not earlier.
    same = early.model_copy(update={"seq": 20, "item_id": "note.zz"})
    _refused((*cw.standard_items(), later, same), "DERIVED_FROM_UNKNOWN")
    cw.build(cw.inputs(*cw.standard_items(), later, early.model_copy(update={"seq": 30})))


def test_t25_f8_the_latest_input_keeps_tier_i3() -> None:
    base = cw.latest(seq=100)
    lowered = base.model_copy(
        update={"provenance": base.provenance.model_copy(update={"derived_from": ("tool.out",)})}
    )
    items = tuple(i for i in cw.standard_items() if i.kind is not InputKind.LATEST)
    _refused((*items, lowered), "LATEST_INPUT_INVALID")


def test_t25_f8_the_margin_keeps_its_minimum() -> None:
    prof = cw.profile(context_window=100_000).model_copy(update={"safety_margin_min": 5_000})
    check = cw.build(cw.inputs(), prof).manifest.token_check
    assert check.margin == max(5_000, -(-check.input_tokens * check.margin_percent // 100))
    assert check.margin == 5_000


def _pair(n: int, seq: int, result_text: str, *, call_priority: Priority) -> tuple[Any, Any]:
    call = cw.item(
        f"call{n}",
        f"read {n}",
        Channel.MODEL_OUTPUT,
        ProvenanceClass.MODEL_PLAN,
        kind=InputKind.HISTORY,
        seq=seq,
        pair_id=f"p{n}",
        pair_role="CALL",
        priority=call_priority,
    )
    result = cw.item(
        f"result{n}",
        result_text,
        Channel.TOOL_OUTPUT,
        ProvenanceClass.TOOL_RESULT,
        kind=InputKind.HISTORY,
        seq=seq + 1,
        pair_id=f"p{n}",
        pair_role="RESULT",
    )
    return call, result


def test_t25_f8_a_pair_with_a_must_member_is_never_dropped() -> None:
    old = _pair(0, 10, "body " + "r" * 4_000, call_priority=Priority.MUST)
    current = _pair(1, 12, "small", call_priority=Priority.SHOULD)
    items = (*cw.standard_items(), *old, *current)
    need = cw.build(cw.inputs(*items), cw.profile(context_window=100_000)).manifest.token_check
    tight = cw.profile(context_window=need.input_tokens // 2 + 300)
    # The old pair's result is optional, its call MUST: the pair cannot leave, so
    # the build is refused rather than dropping it (or half of it).
    with pytest.raises(ContextError, match="CONTEXT_BUDGET_EXCEEDED"):
        cw.build(cw.inputs(*items), tight)
    roomy = cw.build(cw.inputs(*items), cw.profile(context_window=need.input_tokens + 400))
    assert {"call0", "result0"} <= {entry.item_id for entry in roomy.ir.entries}


def test_t25_f8_a_required_fact_is_open() -> None:
    facts = cw.journal_facts()
    required = facts.required[0]
    closed = tuple(
        f.model_copy(update={"status": FactStatus.RESOLVED, "resolution_evidence": "journal:9"})
        if f.fact_id == required
        else f
        for f in facts.facts
    )
    _refused(
        cw.standard_items(),
        "PROTECTED_FACT_MISSING",
        journal_facts=facts.model_copy(update={"facts": closed}),
    )


def test_t25_f8_tool_names_are_unique() -> None:
    tools = (
        ToolSpec(name="read_file", input_schema_ref=b.digest("one")),
        ToolSpec(name="read_file", input_schema_ref=b.digest("two")),
    )
    _refused(cw.standard_items(), "TOOL_DUPLICATE", tools=tools)
