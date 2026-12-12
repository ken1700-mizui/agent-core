"""U31: the rest of U30's reading 1, as the design lead decided it.

Stage 1 (non-inferiority) of a maintained metric compares its lower end with
``-delta_ni`` and, when a degradation within the margin is not allowed, its upper
end with 0. When any end used for the comparison fails on both the wide and the
narrow interval, the metric is a clear failure (``NI_NOT_MET``, REJECT). The band
mark (``MC_BAND:<metric>``) is written only when no end fails clearly and some
end's answer differs between the two intervals.
"""

from __future__ import annotations

import math
import random
from types import SimpleNamespace
from typing import Any

import pytest

from agent_core.evaluation.analysis import verdict_of_decision
from agent_core.stats import engine as se
from agent_core.stats.engine import (
    AnalysisPlan,
    Evidence,
    Interval,
    Maintained,
    Registration,
    Rule,
    TaskPair,
)
from agent_core.types import evaluation as e

PLAN = AnalysisPlan(seed=4242, sensitivity=False)
ALPHA = 0.025
EPS = 1e-4


def _gen(rng: random.Random, clusters: int, effect: float) -> list[TaskPair]:
    """P134's generator (as in the U30 tests): 1 to 3 tasks a cluster."""
    out: list[TaskPair] = []
    for c in range(clusters):
        mean = rng.gauss(effect, 0.3)
        for i in range(rng.randint(1, 3)):
            b = rng.random()
            out.append(TaskPair(f"t{c:02d}-{i}", f"c{c:02d}", "s", b, b + mean + rng.gauss(0, 0.1)))
    return out


def _shifted(tasks: list[TaskPair], c: float) -> list[TaskPair]:
    return [TaskPair(t.task, t.cluster, t.stratum, t.baseline, t.candidate + c) for t in tasks]


def _band(tasks: list[TaskPair]) -> tuple[Interval, Interval, Interval]:
    """(wide, registered, narrow) at the registered alpha."""
    out = se.analyse(tasks, se._at_level(PLAN, ALPHA))
    ends = se.monte_carlo_band(out, alpha=ALPHA, standard_errors=3)
    assert ends is not None
    assert ends[0].low < out.low < ends[1].low < ends[1].high < out.high < ends[0].high
    return ends[0], Interval(out.low, out.estimate, out.high), ends[1]


def _p134() -> tuple[list[TaskPair], list[TaskPair]]:
    """P134's probe 1h: (the primary metric, clearly good; cost before it is
    moved), 20 clusters."""
    rng = random.Random(77)  # noqa: S311 (seeded test data, not a secret)
    good = _shifted(_gen(rng, 20, 0.1), 0.9)
    return good, _gen(rng, 20, 0.0)


def _registration(margin: float, allow: bool) -> Registration:
    return Registration(
        rule=Rule.A,
        maintained=(
            Maintained("success", 5.0),
            Maintained("cost", margin, allow_degraded_within_margin=allow),
        ),
        delta_imp_primary=0.0,
        evidence_a=Evidence.E1,
    )


def _decided(good: list[TaskPair], cost: list[TaskPair], margin: float, allow: bool) -> Any:
    data = {"success": good, "cost": cost}
    reg = _registration(margin, allow)
    with_band = se.decide(reg, data, PLAN, safety_violations=0)
    without = se._decide(reg, data, PLAN, safety_violations=0, band=0)
    return SimpleNamespace(band=with_band, plain=without)


def _scene(low: str, high: str) -> tuple[list[TaskPair], list[TaskPair], float]:
    """Each end's answer on (wide, narrow): "T" both meet, "B" they differ, "F"
    both fail (the lower end against -margin, the upper end against 0)."""
    good, cost0 = _p134()
    wide, _, narrow = _band(cost0)
    shift = {
        "T": EPS - narrow.high,
        "B": -(wide.high + narrow.high) / 2.0,
        "F": -EPS - wide.high,
    }[high]
    cost = _shifted(cost0, shift)
    wide, _, narrow = _band(cost)
    margin = {
        "T": EPS - wide.low,
        "B": -(wide.low + narrow.low) / 2.0,
        "F": -EPS - narrow.low,
    }[low]
    assert (wide.low > -margin, narrow.low > -margin) == {
        "T": (True, True),
        "B": (False, True),
        "F": (False, False),
    }[low]
    assert (wide.high >= 0, narrow.high >= 0) == {
        "T": (True, True),
        "B": (True, False),
        "F": (False, False),
    }[high]
    return good, cost, margin


_VERDICT = {
    (): e.Verdict.ADOPT,
    ("MC_BAND:cost",): e.Verdict.INCONCLUSIVE,
    ("NI_NOT_MET:cost",): e.Verdict.REJECT,
}


def test_a_lower_end_in_the_band_beside_an_upper_end_clearly_below_0_is_reject() -> None:
    """The scene U30 marked MC_BAND (only when a degradation within the margin is
    not allowed): the lower end differs between the intervals, the upper end is
    below 0 on both. The upper end fails clearly: NI_NOT_MET, REJECT, no mark."""
    good, cost, margin = _scene("B", "F")
    d = _decided(good, cost, margin, allow=False)
    assert d.band.reasons == ("NI_NOT_MET:cost",)
    assert d.band.stage1[1][0] == "cost"
    assert d.band.stage1[1][2] is False
    assert not d.band.adopted
    verdict, reasons = verdict_of_decision(d.band, good)
    assert verdict is e.Verdict.REJECT
    assert not any(r.startswith("mc_band") for r in reasons)
    assert d.plain.reasons == ("NI_NOT_MET:cost",)  # the band changes nothing here


def _expected(low: str, high: str, allow: bool) -> tuple[str, ...]:
    """Instruction 1: the ends used are the lower end, and the upper end when a
    degradation within the margin is not allowed."""
    used = (low,) if allow else (low, high)
    if "F" in used:
        return ("NI_NOT_MET:cost",)
    if "B" in used:
        return ("MC_BAND:cost",)
    return ()


@pytest.mark.parametrize("allow", [True, False])
@pytest.mark.parametrize("high", ["T", "B", "F"])
@pytest.mark.parametrize("low", ["T", "B", "F"])
def test_a_clearly_failing_end_decides_before_the_band(low: str, high: str, allow: bool) -> None:
    good, cost, margin = _scene(low, high)
    d = _decided(good, cost, margin, allow).band
    assert d.reasons == _expected(low, high, allow)
    assert d.adopted is (d.reasons == ())
    assert d.stage1[1][2] is d.adopted
    assert verdict_of_decision(d, good)[0] is _VERDICT[d.reasons]


def test_p134s_scene_stays_inconclusive() -> None:
    """P134 #1: the registered interval (-0.32771, 0.00271), the margin 0.33174.
    Each end differs between the intervals and neither fails on both."""
    good, cost0 = _p134()
    _, registered, narrow = _band(cost0)
    cost = _shifted(cost0, -(registered.high + narrow.high) / 2.0)
    wide, registered, narrow = _band(cost)
    margin = -(wide.low + registered.low) / 2.0
    assert (round(registered.low, 5), round(registered.high, 5)) == (-0.32771, 0.00271)
    assert round(margin, 5) == 0.33174
    d = _decided(good, cost, margin, allow=False)
    assert d.plain.adopted
    assert d.band.reasons == ("MC_BAND:cost",)
    verdict, reasons = verdict_of_decision(d.band, good)
    assert verdict is e.Verdict.INCONCLUSIVE
    assert reasons == ("mc_band.cost",)


def _answers(interval: Interval, margin: float, allow: bool) -> tuple[bool, ...]:
    """Each end used, met (True) or failed, computed here from the interval."""
    lower = interval.low > -margin
    return (lower,) if allow else (lower, interval.high >= 0)


def test_random_scenes_follow_the_rule_and_the_band_adds_no_adopt() -> None:
    """Scenes aimed at the corner (both ends near their values), 17 to 29 clusters.
    The decision follows the rule from each end's answers; the band only takes
    ADOPT away; an ADOPT meets on both intervals. With a degradation allowed (the
    default) the decision is U30's: the lower end alone."""
    rng = random.Random(31)  # noqa: S311 (seeded test data, not a secret)
    seen = {"clear": 0, "band": 0, "met": 0, "clear_beside_band": 0}
    for _ in range(80):
        clusters = rng.randint(17, 29)
        good = _shifted(_gen(rng, clusters, 0.1), 0.9)
        cost0 = _gen(rng, clusters, 0.0)
        wide, _, narrow = _band(cost0)
        t = rng.uniform(-0.6, 1.6)
        cost = _shifted(cost0, -(narrow.high + t * (wide.high - narrow.high)))
        wide, _, narrow = _band(cost)
        u = rng.uniform(-0.6, 1.6)
        margin = -(wide.low + u * (narrow.low - wide.low))
        allow = rng.random() < 0.4
        d = _decided(good, cost, margin, allow)
        answers = (_answers(wide, margin, allow), _answers(narrow, margin, allow))
        pairs = list(zip(*answers, strict=True))
        clear = any(not w and not n for w, n in pairs)
        banded = any(w != n for w, n in pairs)
        if clear:
            assert d.band.reasons == ("NI_NOT_MET:cost",)
            seen["clear"] += 1
            seen["clear_beside_band"] += banded
        elif banded:
            assert d.band.reasons == ("MC_BAND:cost",)
            seen["band"] += 1
        else:
            assert d.band.reasons == ()
            seen["met"] += 1
        assert not (d.band.adopted and not d.plain.adopted)  # no ADOPT of the band alone
        if allow:  # the default registration: the lower end only, as before
            w, n = pairs[0]
            old = ("NI_NOT_MET:cost",) if not w and not n else ("MC_BAND:cost",) if w != n else ()
            assert d.band.reasons == old
    assert min(seen.values()) >= 3, seen  # every kind of scene was met


def test_the_band_check_itself_names_a_clear_failure_outside_the_band() -> None:
    """``_ni_in_band`` answers False when an end used fails on both intervals."""
    _, cost, margin = _scene("B", "F")
    out = se.analyse(cost, se._at_level(PLAN, ALPHA))
    strict = _registration(margin, False).maintained[1]
    loose = _registration(margin, True).maintained[1]
    assert se._ni_in_band(out, ALPHA, 3, strict) is False
    assert se._ni_in_band(out, ALPHA, 3, loose) is True  # the upper end is not used
    assert se._ni_in_band(out, ALPHA, 0, strict) is False  # no band at all
    assert math.isfinite(margin)


def test_a_lower_end_failing_on_both_is_clear_also_when_one_interval_is_wholly_below() -> None:
    """-delta_ni between the narrow and the wide interval's upper ends: the narrow
    interval lies wholly below it (practically degraded), the wide one does not.
    The lower end fails on both: NI_NOT_MET, not the band (either registration)."""
    good, cost0 = _p134()
    wide, _, _ = _band(cost0)
    cost = _shifted(cost0, -0.5 - wide.high)  # both intervals well below 0
    wide, _, narrow = _band(cost)
    margin = -(wide.high + narrow.high) / 2.0
    assert margin > 0
    assert narrow.high < -margin < wide.high
    for allow in (True, False):
        d = _decided(good, cost, margin, allow)
        assert d.band.reasons == ("NI_NOT_MET:cost",)
        assert verdict_of_decision(d.band, good)[0] is e.Verdict.REJECT
