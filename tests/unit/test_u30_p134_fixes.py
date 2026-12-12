"""U30: the fixes of P134 (the review of U28b and U29), as the design lead
approved them.

1. #1: the Monte Carlo band is judged end by end. A maintained metric compares
   its lower end with ``-delta_ni`` and, when a degradation within the margin is
   not allowed, its upper end with 0. A comparison whose answer differs between
   the band's two intervals is in the band (``MC_BAND:<metric>``), also when
   both ends are (P134's scene: the two intervals fail at different ends).
2. #2: every part of the artifact store's path is checked when the store is
   made: each directory passed, each link (its owner; the directory it sits in;
   its destination). A link in a directory another user can change is refused.
3. #4: the path is checked before anything is made; a refusal leaves nothing.
4. #5: a ``v2_from_seq`` of too many digits is an integrity error.
5. The name of the plan digest's domain (v3) is fixed by a test.
"""

from __future__ import annotations

import hashlib
import math
import os
import random
import sqlite3
import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agent_core.adapters import sqlite_results as sr
from agent_core.evaluation.analysis import verdict_of_decision
from agent_core.evaluation.plan import check_plan, plan_ref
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
from agent_core.types.serialization import dump_json
from agent_core_eval import artifacts as art
from support import runner_world as rw

# ================================================================ 1: P134 #1, the band end by end

PLAN = AnalysisPlan(seed=4242, sensitivity=False)
ALPHA = 0.025
EPS = 1e-4


def _gen(rng: random.Random, clusters: int, effect: float) -> list[TaskPair]:
    """P134's generator (its probe's ``gen``): 1 to 3 tasks a cluster."""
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
    """The data of P134's probe 1h: (the primary metric, clearly good; cost
    before it is moved), 20 clusters."""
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


def test_1_p134_both_ends_in_the_band_is_inconclusive() -> None:
    """P134 #1: the registered interval (-0.32771, 0.00271), the margin 0.33174.
    The wide interval fails at its lower end, the narrow one at its upper end;
    only the registered one meets. It was ADOPT with no mark."""
    good, cost0 = _p134()
    _, registered, narrow = _band(cost0)
    cost = _shifted(cost0, -(registered.high + narrow.high) / 2.0)
    wide, registered, narrow = _band(cost)
    margin = -(wide.low + registered.low) / 2.0
    assert (round(registered.low, 5), round(registered.high, 5)) == (-0.32771, 0.00271)
    assert round(margin, 5) == 0.33174
    assert wide.low <= -margin < registered.low  # the lower end: answers differ
    assert narrow.high < 0 <= registered.high  # the upper end: answers differ
    d = _decided(good, cost, margin, allow=False)
    assert d.plain.adopted  # without the band: ADOPT (the band adds none)
    assert not d.band.adopted
    assert d.band.reasons == ("MC_BAND:cost",)
    assert d.band.stage1[1] == ("cost", "NON_INFERIOR", False)
    verdict, reasons = verdict_of_decision(d.band, good)
    assert verdict is e.Verdict.INCONCLUSIVE
    assert reasons == ("mc_band.cost",)
    # the looser registration (a degradation within the margin allowed) was right before
    loose = _decided(good, cost, margin, allow=True)
    assert loose.band.reasons == ("MC_BAND:cost",)
    # the plan document carries the field: the registered path reaches the scene
    doc = rw.plan_doc(seed=4242, sensitivity=False, registration=_registration(margin, False))
    assert check_plan(rw.spec(doc), doc)[1].maintained[1].allow_degraded_within_margin is False


def _scene(low: str, high: str) -> tuple[list[TaskPair], list[TaskPair], float]:
    """Cost moved so that 0 sits, for the upper end, clearly below both
    intervals' ends ("T": not degraded), between them ("B") or above both ("F":
    degraded); the margin chosen so that ``-margin`` sits, for the lower end,
    below both ("T": non-inferior), between ("B") or above both ("F")."""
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
    answers_low = (wide.low > -margin, narrow.low > -margin)
    answers_high = (wide.high >= 0, narrow.high >= 0)
    assert answers_low == {"T": (True, True), "B": (False, True), "F": (False, False)}[low]
    assert answers_high == {"T": (True, True), "B": (True, False), "F": (False, False)}[high]
    return good, cost, margin


def _expected(low: str, high: str, allow: bool) -> tuple[str, ...]:
    if low == "F":  # a clear failure of non-inferiority, outside the band
        return ("NI_NOT_MET:cost",)
    if low == "B" and not allow and high == "F":  # U31: the upper end fails clearly
        return ("NI_NOT_MET:cost",)
    if low == "B":
        return ("MC_BAND:cost",)
    if allow or high == "T":
        return ()
    return ("MC_BAND:cost",) if high == "B" else ("NI_NOT_MET:cost",)


@pytest.mark.parametrize("allow", [True, False])
@pytest.mark.parametrize("high", ["T", "B", "F"])
@pytest.mark.parametrize("low", ["T", "B", "F"])
def test_1_each_end_is_compared_on_its_own(low: str, high: str, allow: bool) -> None:
    """The lower end against -delta_ni; the upper end against 0 when a
    degradation within the margin is not allowed. An end whose answer differs
    between the two intervals puts the metric in the band; a lower end that
    fails on both is a clear failure (NI_NOT_MET), whatever the upper end. U31:
    so is an upper end that fails on both, beside a lower end in the band."""
    good, cost, margin = _scene(low, high)
    d = _decided(good, cost, margin, allow).band
    assert d.reasons == _expected(low, high, allow)
    assert d.adopted is (d.reasons == ())
    assert d.stage1[1][2] is d.adopted
    verdict = verdict_of_decision(d, good)[0]
    assert (
        verdict
        is {
            (): e.Verdict.ADOPT,
            ("MC_BAND:cost",): e.Verdict.INCONCLUSIVE,
            ("NI_NOT_MET:cost",): e.Verdict.REJECT,
        }[d.reasons]
    )


def _met(interval: Interval, m: Maintained) -> bool:
    return se._ni_met(se.classify(interval, delta_ni=m.delta_ni, delta_imp=math.inf), m)


def test_1_the_band_adds_no_adopt_and_adopt_needs_both_intervals() -> None:
    """The preregistration 6.1: the band only takes ADOPT away, and an ADOPT
    meets the comparison on the wide and on the narrow interval. Scenes aimed at
    the corner (both ends near their values), 17 to 29 clusters."""
    rng = random.Random(30)  # noqa: S311 (seeded test data, not a secret)
    moved = {"adopt_to_band": 0, "reject_to_band": 0, "same": 0}
    for _ in range(60):
        clusters = rng.randint(17, 29)
        good = _shifted(_gen(rng, clusters, 0.1), 0.9)
        cost0 = _gen(rng, clusters, 0.0)
        wide, _, narrow = _band(cost0)
        t = rng.uniform(-0.6, 1.6)  # 0 from above the wide upper end to below the narrow one
        cost = _shifted(cost0, -(narrow.high + t * (wide.high - narrow.high)))
        wide, _, narrow = _band(cost)
        u = rng.uniform(-0.6, 1.6)
        margin = -(wide.low + u * (narrow.low - wide.low))
        allow = rng.random() < 0.25
        d = _decided(good, cost, margin, allow)
        m = _registration(margin, allow).maintained[1]
        assert not (d.band.adopted and not d.plain.adopted)  # no ADOPT of the band alone
        if d.band.adopted:
            assert _met(wide, m)
            assert _met(narrow, m)
        if d.band.reasons == d.plain.reasons:
            moved["same"] += 1
        else:
            assert d.band.reasons == ("MC_BAND:cost",)  # the only move: into the band
            moved["adopt_to_band" if d.plain.adopted else "reject_to_band"] += 1
    assert min(moved.values()) >= 5, moved  # every kind of scene was met


# ================================================================ 2, 3: P134 #2, #4, the path


def _mode(path: Path, mode: int) -> None:
    """The scenes need directories other users may change."""
    os.chmod(path, mode)


def _made(root: Path) -> Any:
    store = art.FileArtifactStore(root)
    assert store.get(store.put({"a": b"x"})) == {"a": b"x"}
    return store


def _info(uid: int, mode: int) -> Any:
    return SimpleNamespace(st_uid=uid, st_mode=mode)


def test_2_a_link_in_a_directory_others_may_change_is_refused(tmp_path: Path) -> None:
    """P134 #2: ``loose/x`` is a link to a private directory. Whoever can change
    ``loose`` can point ``x`` elsewhere, and a store made again on the same path
    (a resumed process) would be another store. Refused when it is made."""
    loose = tmp_path / "loose"
    private = tmp_path / "q1"
    loose.mkdir()
    private.mkdir(mode=0o700)
    (loose / "x").symlink_to(private)
    _mode(loose, 0o777)  # any user may rename or replace x
    try:
        with pytest.raises(art.ArtifactError, match="ancestor"):
            art.FileArtifactStore(loose / "x" / "store")
        assert list(private.iterdir()) == []  # nothing made behind the link
        if os.geteuid() == 0:  # P134's own scene: the directory is another user's
            _mode(loose, 0o755)
            os.chown(loose, 1000, 1000)
            with pytest.raises(art.ArtifactError, match="ancestor"):
                art.FileArtifactStore(loose / "x" / "store")
            assert list(private.iterdir()) == []
            os.chown(loose, 0, 0)
    finally:
        _mode(loose, 0o700)
    assert _made(loose / "x" / "store")._root == private / "store"  # this user's: followed


def test_2_a_link_of_another_user_is_refused(tmp_path: Path) -> None:
    """A link's owner can point it elsewhere, also in a sticky directory (as
    ``/tmp``). Only root can make the scene; the rule is a function of the
    link's owner."""
    me = os.geteuid()
    sticky = tmp_path / "sticky"
    private = tmp_path / "q1"
    sticky.mkdir()
    private.mkdir(mode=0o700)
    (sticky / "x").symlink_to(private)
    _mode(sticky, 0o1777)
    if me == 0:
        os.lchown(sticky / "x", 1000, 1000)
        with pytest.raises(art.ArtifactError, match="a link in the artifact store's path"):
            art.FileArtifactStore(sticky / "x" / "store")
        assert list(private.iterdir()) == []
        os.lchown(sticky / "x", 0, 0)
    assert _made(sticky / "x" / "store")._root == private / "store"
    link = stat.S_IFLNK | 0o777
    assert art._link_safe(_info(1000, link), 1000)  # this user's
    assert art._link_safe(_info(0, link), 1000)  # root's
    assert art._link_safe(_info(0, link), 0)
    assert not art._link_safe(_info(1001, link), 1000)  # another user's
    assert not art._link_safe(_info(1000, link), 0)


def test_2_every_link_of_the_path_is_asked_for_its_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The walk asks ``_link_safe`` for each link it meets (at any UID: the
    scene above needs root), and for nothing else."""
    private = tmp_path / "q1"
    private.mkdir(mode=0o700)
    (tmp_path / "x").symlink_to(private)
    asked: list[tuple[bool, int, int]] = []

    def refuse(info: os.stat_result, me: int) -> bool:
        asked.append((stat.S_ISLNK(info.st_mode), info.st_uid, me))
        return False

    monkeypatch.setattr(art, "_link_safe", refuse)
    with pytest.raises(art.ArtifactError, match="a link in the artifact store's path can be"):
        art.FileArtifactStore(tmp_path / "x" / "store")
    assert asked == [(True, os.geteuid(), os.geteuid())]
    assert list(private.iterdir()) == []


def test_2_the_destination_of_a_link_is_checked(tmp_path: Path) -> None:
    """The directories a link leads through are parts of the path too."""
    loose = tmp_path / "loose"
    (loose / "q").mkdir(parents=True)
    (tmp_path / "x").symlink_to(loose / "q")
    _mode(loose, 0o777)
    try:
        with pytest.raises(art.ArtifactError, match="ancestor"):
            art.FileArtifactStore(tmp_path / "x" / "store")
        assert list((loose / "q").iterdir()) == []
    finally:
        _mode(loose, 0o700)


def test_2_a_link_to_a_link_in_a_directory_others_may_change_is_refused(tmp_path: Path) -> None:
    """The second link of a chain sits in a directory others may change: the
    first link's destination is a part of the path as well."""
    loose = tmp_path / "loose"
    private = tmp_path / "q1"
    loose.mkdir()
    private.mkdir(mode=0o700)
    (loose / "second").symlink_to(private)
    (tmp_path / "first").symlink_to("loose/second")  # relative, through loose
    _mode(loose, 0o777)
    try:
        with pytest.raises(art.ArtifactError, match="ancestor"):
            art.FileArtifactStore(tmp_path / "first" / "store")
        assert list(private.iterdir()) == []
    finally:
        _mode(loose, 0o700)
    assert _made(tmp_path / "first" / "store")._root == private / "store"


def test_2_this_users_links_are_followed_as_the_system_does(tmp_path: Path) -> None:
    """Relative and absolute links, a chain, ``..`` after a link (the parent of
    the link's destination, not of the link): the store keeps the real path."""
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "c" / "d" / "e").mkdir(parents=True)
    (tmp_path / "a" / "rel").symlink_to("../c/./d")  # relative, with a dot part
    (tmp_path / "a" / "b" / "abs").symlink_to(tmp_path / "c" / "d" / "e")
    (tmp_path / "chain").symlink_to("a/rel")
    for given, real in [
        (tmp_path / "a" / "rel" / "store", tmp_path / "c" / "d" / "store"),
        (tmp_path / "a" / "b" / "abs" / "s", tmp_path / "c" / "d" / "e" / "s"),
        (tmp_path / "chain" / "e" / "s2", tmp_path / "c" / "d" / "e" / "s2"),
        (tmp_path / "a" / "b" / "abs" / ".." / "s3", tmp_path / "c" / "d" / "s3"),
        (
            tmp_path / "a" / "rel" / "new" / "deep" / "s4",
            tmp_path / "c" / "d" / "new" / "deep" / "s4",
        ),
    ]:
        assert Path(os.path.realpath(given)) == real
        assert _made(given)._root == real
        assert stat.S_ISDIR(os.lstat(real).st_mode)


def test_2_a_relative_path_is_read_from_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "work").mkdir()
    monkeypatch.chdir(tmp_path / "work")
    assert _made(Path("stores") / "s")._root == tmp_path / "work" / "stores" / "s"


@pytest.mark.parametrize(
    ("shape", "message"),
    [
        ("loop", "leads nowhere"),
        ("dangling", "leads nowhere"),
        ("too_many_links", "leads nowhere"),
        ("file", "is not a directory"),
        ("dotdot_below_missing", "a directory not made yet"),
    ],
)
def test_2_a_path_that_cannot_be_walked_is_refused_and_nothing_is_made(
    tmp_path: Path, shape: str, message: str
) -> None:
    top = tmp_path / "top"
    top.mkdir()
    if shape == "loop":
        (top / "x").symlink_to("y")
        (top / "y").symlink_to("x")
        root = top / "x" / "store"
    elif shape == "dangling":
        (top / "x").symlink_to(tmp_path / "nowhere" / "deep")
        root = top / "x" / "store"
    elif shape == "too_many_links":
        (top / "x").symlink_to(".")  # each x is the directory itself: 41 links in one path
        root = top.joinpath(*["x"] * 41) / "store"
    elif shape == "file":
        (top / "x").write_bytes(b"")
        root = top / "x" / "store"
    else:
        root = top / "new" / ".." / "other" / "store"
    before = sorted(p.name for p in top.iterdir())
    with pytest.raises(art.ArtifactError, match=message):
        art.FileArtifactStore(root)
    assert sorted(p.name for p in top.iterdir()) == before
    assert not (tmp_path / "nowhere").exists()


def test_2_a_path_of_forty_links_is_followed(tmp_path: Path) -> None:
    """The system's own limit: 40 links in one path."""
    top = tmp_path / "top"
    top.mkdir()
    (top / "x").symlink_to(".")
    assert _made(top.joinpath(*["x"] * 40) / "store")._root == top / "store"


def test_3_a_refusal_leaves_no_directory(tmp_path: Path) -> None:
    """P134 #4: the parents were made before the check and stayed."""
    loose = tmp_path / "loose"
    loose.mkdir()
    _mode(loose, 0o777)
    try:
        with pytest.raises(art.ArtifactError, match="ancestor"):
            art.FileArtifactStore(loose / "x" / "y" / "store")
        assert list(loose.iterdir()) == []
        if os.geteuid() == 0:  # root's directories left under another user's
            _mode(loose, 0o755)
            os.chown(loose, 1000, 1000)
            with pytest.raises(art.ArtifactError, match="ancestor"):
                art.FileArtifactStore(loose / "x" / "y" / "store")
            assert list(loose.iterdir()) == []
            os.chown(loose, 0, 0)
    finally:
        _mode(loose, 0o700)
    assert _made(loose / "x" / "y" / "store")._root == loose / "x" / "y" / "store"


def test_3_a_part_that_appears_while_the_path_is_made_is_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A part that was missing when the path was walked and is there when it is
    made (another process was first) is checked as every other part."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    real_mkdir = os.mkdir

    def raced(path: Any, mode: int = 0o777, **kw: Any) -> None:
        if Path(path).name == "x":
            os.symlink(elsewhere, path)
            raise FileExistsError(path)
        real_mkdir(path, mode, **kw)

    monkeypatch.setattr(os, "mkdir", raced)
    with pytest.raises(art.ArtifactError, match="ancestor"):
        art.FileArtifactStore(tmp_path / "x" / "store")
    assert list(elsewhere.iterdir()) == []


def test_3_the_parents_made_are_not_writable_by_others(tmp_path: Path) -> None:
    """The missing parents are made 0755 at most, whatever the umask: a parent
    made loose was refused afterwards and left behind."""
    old = os.umask(0)
    try:
        store = _made(tmp_path / "x" / "y" / "store")
    finally:
        os.umask(old)
    for made in (tmp_path / "x", tmp_path / "x" / "y"):
        assert stat.S_IMODE(os.lstat(made).st_mode) == 0o755
    assert stat.S_IMODE(os.lstat(store._root).st_mode) == 0o700
    old = os.umask(0o077)
    try:
        _made(tmp_path / "p" / "q" / "store")
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.lstat(tmp_path / "p" / "q").st_mode) == 0o700  # the umask still narrows


# ================================================================ 4: P134 #5, v2_from_seq


@pytest.mark.parametrize("digits", [20, 4300, 4301, 5000, 100_000])
def test_4_a_v2_from_seq_of_too_many_digits_is_an_integrity_error(
    tmp_path: Path, digits: int
) -> None:
    """P134 #5: beyond 4,300 digits ``int`` raised ValueError. An entry's number
    is an SQLite integer: 19 digits at most."""
    with pytest.raises(sr.ResultsStoreIntegrityError, match="v2_from_seq is not an entry's number"):
        sr._v2_from({"v2_from_seq": "9" * digits})
    with pytest.raises(sr.ResultsStoreIntegrityError, match="v2_from_seq is not an entry's number"):
        sr._v2_from({"v2_from_seq": "1" + "0" * (digits - 1)})
    path = tmp_path / "r.db"
    sr.SqliteResultsStore.open(path).close()
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO meta (key, value) VALUES ('v2_from_seq', ?)", ("7" * digits,))
    with pytest.raises(sr.ResultsStoreIntegrityError, match="v2_from_seq is not an entry's number"):
        sr.SqliteResultsStore.open(path)


def test_4_the_largest_entry_number_is_still_read() -> None:
    assert sr._v2_from({"v2_from_seq": str(2**63 - 1)}) == 2**63 - 1
    assert sr._v2_from({"v2_from_seq": "1" * 19}) == int("1" * 19)
    assert sr._v2_from({}) is None


# ================================================================ 5: the plan digest's domain


def test_5_the_plan_digest_is_taken_in_the_v3_domain() -> None:
    """P134's surviving mutant B14: no test fixed the domain's name."""
    doc = rw.plan_doc()
    assert doc.format == "agent-core/analysis-plan/v3"

    def digest(domain: bytes) -> str:
        return "sha256:" + hashlib.sha256(domain + dump_json(doc)).hexdigest()

    assert plan_ref(doc) == digest(b"agent-core/analysis-plan/v3\x00")
    assert plan_ref(doc) != digest(b"agent-core/analysis-plan/v2\x00")
    assert plan_ref(doc) != digest(b"agent-core/analysis-plan/v3")
