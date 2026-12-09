"""U28b: U13 decision 6, the band near the boundary (approved by the owner on
2026-12-08; WP2-07_PREREGISTRATION.md revision 1).

On the Monte Carlo cluster sign flip (17 to 29 clusters: more than the 16 of
the exact enumeration, fewer than the 30 of the cluster t) a comparison of an
interval's end with a registered value (0, -delta_ni, delta_imp) whose outcome
changes within k = 3 Monte Carlo standard errors (sqrt(alpha (1 - alpha) / M),
M = 9,999 random patterns) of the one-sided alpha decides nothing: it is not
met and is named ``MC_BAND:<metric>`` (the record's ``mc_band.<metric>``),
never ``NI_NOT_MET``. A clear non-inferiority failure stays REJECT; the band
alone is INCONCLUSIVE. The analysis plan document names the band (format v3).

The two 22-cluster data sets below were found by a search (seeds 7 and 101 of
``random.Random`` in the U28b search script; evidence ``scripts/u28b_search.py``)
with the plan seed 11: on the first the registered decision without the band
adopts, on the second it fails non-inferiority.
"""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

import pytest

import check_analysis
from agent_core.evaluation.analysis import verdict_of_decision
from agent_core.evaluation.plan import AnalysisPlanDoc, AnalysisPlanError, check_plan
from agent_core.stats import engine as se
from agent_core.stats.engine import (
    AnalysisPlan,
    Evidence,
    Maintained,
    Registration,
    Rule,
    TaskPair,
    analyse,
    decide,
)
from agent_core.types import evaluation as e
from support import runner_world as rw

N = 22
# (candidate successes, baseline successes) by task index; task i is cluster_i.
ADOPT_IN_BAND = (
    {0, 1, 2, 3, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 18, 20, 21},
    {0, 1, 2, 3, 6, 7, 9, 10, 13, 17, 18, 20},
)
NI_IN_BAND = (
    {0, 1, 2, 3, 4, 6, 7, 8, 9, 11, 12, 14, 16, 18, 19, 20},
    {1, 3, 4, 5, 9, 10, 13, 14, 15, 18, 20},
)
PLAN = AnalysisPlan(seed=11, sensitivity=False)
REG = Registration(rule=Rule.A, maintained=(Maintained("success", 0.1),))


def pairs_of(outcome: tuple[set[int], set[int]], n: int = N) -> list[TaskPair]:
    cand, base = outcome
    return [
        TaskPair(f"t{i}", f"cluster_{i}", "small", float(i in base), float(i in cand))
        for i in range(n)
    ]


def random_pairs(seed: int, n: int, shift: float = 0.2) -> list[TaskPair]:
    r = random.Random(seed)  # noqa: S311 (seeded test data, not a secret)
    out = []
    for i in range(n):
        p = 0.2 + 0.6 * r.random()
        b, c = float(r.random() < p), float(r.random() < p + shift)
        out.append(TaskPair(f"t{i}", f"cluster_{i}", "small", b, c))
    return out


def unbanded(reg: Registration, data: dict[str, Any]) -> se.Decision:
    return se._decide(reg, data, PLAN, safety_violations=0, band=0)


# ---------------------------------------------------------------- the registration and the plan


def test_the_registered_band_is_three_standard_errors() -> None:
    assert se.REGISTERED_MC_BAND_STANDARD_ERRORS == 3
    assert REG.mc_band_standard_errors == 3


@pytest.mark.parametrize("k", [-1, True, 2.0, "3"])
def test_a_band_that_is_not_a_count_is_refused(k: Any) -> None:
    with pytest.raises(ValueError, match="mc_band_standard_errors"):
        Registration(
            rule=Rule.A, maintained=(Maintained("success", 0.1),), mc_band_standard_errors=k
        )


@pytest.mark.parametrize("k", [0, 2, 4])
def test_a_registered_decision_refuses_another_band(k: int) -> None:
    reg = Registration(
        rule=Rule.A, maintained=(Maintained("success", 0.1),), mc_band_standard_errors=k
    )
    with pytest.raises(ValueError, match="band of 3"):
        decide(reg, {"success": pairs_of(ADOPT_IN_BAND)}, PLAN, safety_violations=0)


def test_the_plan_document_names_the_band_and_is_v3() -> None:
    doc = rw.plan_doc()
    assert doc.format == "agent-core/analysis-plan/v3"
    assert doc.registration.mc_band_standard_errors == 3
    assert doc.registration_of().mc_band_standard_errors == 3


def test_a_v2_plan_document_is_refused() -> None:
    body = rw.plan_doc().model_dump()
    v2 = {**body, "format": "agent-core/analysis-plan/v2"}
    with pytest.raises(ValueError, match="analysis-plan"):
        AnalysisPlanDoc.model_validate(v2)
    # a v2 document had no band: refused too under either format
    registration = dict(body["registration"])
    del registration["mc_band_standard_errors"]
    for fmt in ("agent-core/analysis-plan/v2", "agent-core/analysis-plan/v3"):
        with pytest.raises(ValueError, match="mc_band_standard_errors"):
            AnalysisPlanDoc.model_validate({**body, "format": fmt, "registration": registration})


@pytest.mark.parametrize("k", [0, 2, 4])
def test_a_v3_plan_naming_another_band_is_refused(k: int) -> None:
    doc = rw.plan_doc(
        registration=Registration(
            rule=Rule.A, maintained=(Maintained("success", 0.1),), mc_band_standard_errors=k
        )
    )
    with pytest.raises(AnalysisPlanError, match="band of 3"):
        check_plan(rw.spec(doc), doc)
    check_plan(rw.spec(rw.plan_doc()), rw.plan_doc())  # the registered band is accepted


def test_the_band_changes_the_plan_digest() -> None:
    from agent_core.evaluation.plan import plan_ref

    other = rw.plan_doc(
        registration=Registration(
            rule=Rule.A, maintained=(Maintained("success", 0.1),), mc_band_standard_errors=2
        )
    )
    assert plan_ref(other) != plan_ref(rw.plan_doc())


# ---------------------------------------------------------------- the band itself


def test_the_band_is_the_order_statistics_at_alpha_plus_minus_k_errors() -> None:
    out = analyse(pairs_of(ADOPT_IN_BAND), se._at_level(PLAN, 0.025))
    assert out.exact is False
    assert out.clusters == N
    ratios = out.sign_flip_ratios
    assert len(ratios) == 9_999
    assert list(ratios) == sorted(ratios)
    wide, narrow = se.monte_carlo_band(out, alpha=0.025, standard_errors=3) or (None, None)
    assert wide is not None
    assert narrow is not None
    error = 3 * math.sqrt(0.025 * 0.975 / 9_999)
    at = {t: math.floor(t * 10_000 + 1e-9) - 1 for t in (0.025 - error, 0.025, 0.025 + error)}
    assert at == {0.025 - error: 202, 0.025: 249, 0.025 + error: 295}
    assert (wide.low, wide.high) == (ratios[202], ratios[-203])
    assert (out.low, out.high) == (ratios[249], ratios[-250])
    assert (narrow.low, narrow.high) == (ratios[295], ratios[-296])
    assert wide.low <= out.low <= narrow.low <= narrow.high <= out.high <= wide.high
    assert wide.estimate == narrow.estimate == out.estimate


def test_the_band_follows_the_number_of_random_patterns() -> None:
    plan = AnalysisPlan(seed=11, sensitivity=False, sign_flip_patterns=1_999, registered=False)
    out = analyse(pairs_of(ADOPT_IN_BAND), plan)
    wide, narrow = se.monte_carlo_band(out, alpha=0.025, standard_errors=3) or (None, None)
    assert wide is not None
    assert narrow is not None
    error = 3 * math.sqrt(0.025 * 0.975 / 1_999)
    ratios = out.sign_flip_ratios
    assert wide.low == ratios[math.floor((0.025 - error) * 2_000 + 1e-9) - 1]
    assert narrow.low == ratios[math.floor((0.025 + error) * 2_000 + 1e-9) - 1]


@pytest.mark.parametrize("clusters", [5, 12, 16, 30, 40])
def test_no_band_outside_the_monte_carlo_path(clusters: int) -> None:
    out = analyse(random_pairs(3, clusters), PLAN)
    assert out.sign_flip_ratios == ()
    assert se.monte_carlo_band(out, alpha=0.025, standard_errors=3) is None


@pytest.mark.parametrize("clusters", [17, 29])
def test_the_band_is_on_17_to_29_clusters(clusters: int) -> None:
    out = analyse(random_pairs(3, clusters), PLAN)
    assert out.exact is False
    assert len(out.sign_flip_ratios) == 9_999
    assert se.monte_carlo_band(out, alpha=0.025, standard_errors=3) is not None
    assert se.monte_carlo_band(out, alpha=0.025, standard_errors=0) is None


def test_no_band_on_a_degenerate_interval() -> None:
    same = [TaskPair(f"t{i}", f"cluster_{i}", "small", 1.0, 1.0) for i in range(N)]
    out = analyse(same, PLAN)
    assert out.degenerate
    assert se.monte_carlo_band(out, alpha=0.025, standard_errors=3) is None


def test_the_ratios_do_not_change_an_output_s_equality() -> None:
    a = analyse(pairs_of(ADOPT_IN_BAND), PLAN)
    b = analyse(pairs_of(ADOPT_IN_BAND), PLAN)
    assert a == b
    assert a.sign_flip_ratios == b.sign_flip_ratios
    assert "sign_flip_ratios" not in repr(a)


@pytest.mark.parametrize("clusters", [8, 16, 30, 34])
def test_outside_the_monte_carlo_path_the_band_changes_no_decision(clusters: int) -> None:
    for seed in range(12):
        data = {"success": random_pairs(seed, clusters, shift=0.25)}
        assert decide(REG, data, PLAN, safety_violations=0) == unbanded(REG, data)


# ---------------------------------------------------------------- the decision


def test_an_adoption_inside_the_band_is_inconclusive() -> None:
    data = {"success": pairs_of(ADOPT_IN_BAND)}
    assert unbanded(REG, data).adopted  # without the band: ADOPT
    d = decide(REG, data, PLAN, safety_violations=0)
    assert not d.adopted
    assert d.rule_a is False
    assert d.stage1 == (("success", d.stage1[0][1], True),)  # non-inferiority is clear
    assert d.reasons == ("MC_BAND:success", "IMPROVEMENT_NOT_SHOWN")
    verdict, reasons = verdict_of_decision(d, data["success"])
    assert verdict is e.Verdict.INCONCLUSIVE
    assert reasons == ("mc_band.success", "improvement_not_shown")


def test_a_non_inferiority_inside_the_band_is_inconclusive_not_reject() -> None:
    data = {"success": pairs_of(NI_IN_BAND)}
    old = unbanded(REG, data)
    assert old.reasons == ("NI_NOT_MET:success", "IMPROVEMENT_NOT_SHOWN")
    assert verdict_of_decision(old, data["success"])[0] is e.Verdict.REJECT  # without the band
    d = decide(REG, data, PLAN, safety_violations=0)
    assert d.stage1[0][2] is False
    assert d.reasons == ("MC_BAND:success", "IMPROVEMENT_NOT_SHOWN")
    verdict, reasons = verdict_of_decision(d, data["success"])
    assert verdict is e.Verdict.INCONCLUSIVE
    assert "mc_band.success" in reasons
    assert not any(r.startswith("ni_not_met") for r in reasons)


def test_a_clear_non_inferiority_failure_stays_reject_beside_the_band() -> None:
    reg = Registration(
        rule=Rule.A, maintained=(Maintained("success", 0.1), Maintained("quality", 0.1))
    )
    worse = [TaskPair(f"t{i}", f"cluster_{i}", "small", 1.0, float(i < 3)) for i in range(N)]
    data = {"success": pairs_of(NI_IN_BAND), "quality": worse}
    d = decide(reg, data, PLAN, safety_violations=0)
    assert d.reasons == ("MC_BAND:success", "NI_NOT_MET:quality", "IMPROVEMENT_NOT_SHOWN")
    verdict, reasons = verdict_of_decision(d, data["success"])
    assert verdict is e.Verdict.REJECT
    assert "mc_band.success" in reasons
    assert "ni_not_met.quality" in reasons


def test_the_safety_gate_stays_reject_beside_the_band() -> None:
    data = {"success": pairs_of(ADOPT_IN_BAND)}
    d = decide(REG, data, PLAN, safety_violations=1)
    assert d.reasons[0] == "SAFETY_VIOLATION"
    assert "MC_BAND:success" in d.reasons
    assert verdict_of_decision(d, data["success"])[0] is e.Verdict.REJECT


# Rates of three or more repeats (no tie at 0): the lower end at alpha is inside
# the band of 0, so a non-inferiority margin of 1e-9 and rule A's improvement
# are both decided inside it (found by a search: seed 22, U28b evidence).
TWICE = (
    (0.96, 1.0), (1.0, 1.0), (0.18, 0.56), (0.35, 0.72), (0.89, 1.0), (0.32, 1.0),
    (0.6, 1.0), (0.92, 0.88), (0.71, 1.0), (0.59, 0.86), (0.31, 0.61), (0.58, 1.0),
    (0.94, 1.0), (0.57, 0.06), (0.7, 0.67), (0.96, 0.95), (0.31, 0.55), (0.65, 0.16),
    (0.14, 0.43), (0.19, 0.0), (0.05, 0.11), (0.93, 1.0),
)  # fmt: skip


def test_the_band_does_not_name_a_metric_twice() -> None:
    data = {"success": pairs_of(NI_IN_BAND)}
    d = decide(REG, data, PLAN, safety_violations=0)
    assert d.reasons.count("MC_BAND:success") == 1
    pairs = [TaskPair(f"t{i}", f"cluster_{i}", "small", b, c) for i, (b, c) in enumerate(TWICE)]
    reg = Registration(rule=Rule.A, maintained=(Maintained("success", 1e-9),))
    d = decide(reg, {"success": pairs}, PLAN, safety_violations=0)
    assert d.stage1[0][2] is False  # inside the band for non-inferiority
    assert d.rule_a is False  # and for rule A
    assert d.reasons == ("MC_BAND:success", "IMPROVEMENT_NOT_SHOWN")
    without = unbanded(reg, {"success": pairs})
    assert without.reasons != d.reasons


def _rule_b(*names: str) -> Registration:
    return Registration(
        rule=Rule.B,
        maintained=tuple(Maintained(n, 0.1) for n in ("success", *names)),
        rule_b=names,
        delta_imp_b=0.05,
        evidence_b=Evidence.E2,
    )


def test_rule_b_inside_the_band_is_not_shown() -> None:
    reg = _rule_b("cost")
    data = {"success": pairs_of(ADOPT_IN_BAND), "cost": pairs_of(ADOPT_IN_BAND)}
    assert unbanded(reg, data).rule_b == ("cost",)
    d = decide(reg, data, PLAN, safety_violations=0)
    assert d.rule_b == ()
    assert d.reasons == ("MC_BAND:cost", "IMPROVEMENT_NOT_SHOWN")
    assert verdict_of_decision(d, data["success"])[0] is e.Verdict.INCONCLUSIVE


def test_rule_b_adopts_on_a_clear_metric_beside_one_in_the_band() -> None:
    reg = _rule_b("cost", "time")
    strong = [
        TaskPair(f"t{i}", f"cluster_{i}", "small", float(i < 3), float(i < 21)) for i in range(N)
    ]
    data = {"success": pairs_of(ADOPT_IN_BAND), "cost": pairs_of(ADOPT_IN_BAND), "time": strong}
    d = decide(reg, data, PLAN, safety_violations=0)
    assert d.adopted
    assert d.rule_b == ("time",)
    assert d.reasons == ()
    assert unbanded(reg, data).rule_b == ("time", "cost")


def test_a_then_b_adopts_by_a_whatever_the_band_on_b() -> None:
    reg = Registration(
        rule=Rule.A_THEN_B,
        maintained=(Maintained("success", 0.1), Maintained("cost", 0.1)),
        rule_b=("cost",),
        delta_imp_b=0.05,
    )
    strong = [
        TaskPair(f"t{i}", f"cluster_{i}", "small", float(i < 3), float(i < 21)) for i in range(N)
    ]
    data = {"success": strong, "cost": pairs_of(ADOPT_IN_BAND)}
    d = decide(reg, data, PLAN, safety_violations=0)
    assert d.adopted
    assert d.rule_a is True
    assert d.rule_b == ()


# ---------------------------------------------------------------- through the Controller


T22 = rw.tasks(N, N)
KEYS = {t.task_ref(): int(t.task_key.rsplit("_", 1)[1]) for t in T22}


def _world(tmp_path: Path, outcome: tuple[set[int], set[int]]) -> rw.World:
    cand, base = outcome

    def script(slot: Any, n: int) -> rw.Behaviour:
        ok = KEYS[slot.task_ref] in (cand if slot.config_hash == rw.CONFIGS[1] else base)
        return rw.Behaviour(grade=e.TaskOutcome.SUCCESS if ok else e.TaskOutcome.FAIL)

    return rw.world(
        tmp_path,
        task_specs=T22,
        script=script,
        doc=rw.plan_doc(seed=11),
        experiment_cap_xtu=400_000,
        events_per_home=4_000,
    )


@pytest.mark.parametrize(
    ("outcome", "without"),
    [(ADOPT_IN_BAND, e.Verdict.ADOPT), (NI_IN_BAND, e.Verdict.REJECT)],
    ids=["adopt", "ni"],
)
def test_the_controller_records_the_band(
    tmp_path: Path, outcome: tuple[set[int], set[int]], without: e.Verdict
) -> None:
    w = _world(tmp_path, outcome)
    try:
        assert w.controller.run(w.spec, w.doc).stopped is None
        record, ref = w.controller.analyse(w.spec, w.doc)
        assert isinstance(record, e.AnalysisResultV2)
        assert record.n_tasks == N
        decision = w.controller.decide(w.spec, w.doc, ref)
        assert decision.verdict is e.Verdict.INCONCLUSIVE
        assert "mc_band.success" in decision.reasons
        old = unbanded(REG, {"success": pairs_of(outcome)})
        assert verdict_of_decision(old, pairs_of(outcome))[0] is without
        plan = w.tmp / "plan.json"
        plan.write_text(w.doc.model_dump_json())
        status, lines = check_analysis.check(w.tmp / "results.db", plan, str(w.spec.experiment_id))
        assert status == 0, lines
        assert any(x.startswith("DECISION OK") for x in lines)
    finally:
        w.close()
