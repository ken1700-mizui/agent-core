"""D39-R01 (MEDIUM, D40): the signal record is complete only for a SHOWN CPU set,
and the evidence lets a reviewer recompute that judgement.

Found by the independent review (D39): D37's ``parse()`` compared the number
and the sum of the per-CPU statistics, not WHICH CPUs they were for; and the
published evidence did not let anyone recompute "nothing lost".

Rules (``tests/support/e5_signal_trace.py``):

- the observed CPU sets are recorded: online at the start and at the end
  (``/sys/devices/system/cpu/online``), traced (the instance's
  ``tracing_cpumask``), possible;
- each ``per_cpu/cpu<N>/stats`` keeps its number; a block without a number,
  one CPU twice, a CPU not possible, an online CPU without statistics or not
  traced, a change of the online set during the observation, a CPU whose
  ``entries`` differ from the events parsed on it, or an event on a CPU not
  online and traced: a problem, so the record is unusable;
- every loss counter is kept; ``lost`` is never 0 unless every count is
  present and agrees;
- ``judge_completeness`` decides from the facts alone; the crash evidence
  publishes those facts (``trace_completeness``: counts and CPU numbers, no raw
  trace) so the verdict can be recomputed from them.

Synthetic records in the kernel's formats; the runner's own kernel is checked
only in a real E-5 run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from support import e5_signal_trace as st
from support import e5_trace_samples as ts

CPID, MAIN = 7211, 7152


def _sig(
    tid: int, pid: int, *, cpu: int = 1, ts_: float = 133.4715, comm: str = "docker-init"
) -> str:
    return (
        f"       systemd-{tid}       [{cpu:03d}] d..2.   {ts_:.6f}: signal_generate: sig=9 "
        f"errno=0 code=0 comm={comm} pid={pid} grp=1 res=0"
    )


def _exit(pid: int, *, cpu: int = 0, ts_: float = 133.4720, comm: str = "docker-init") -> str:
    return (
        f"   {comm}-{pid}    [{cpu:03d}] .....   {ts_:.6f}: sched_process_exit: "
        f"comm={comm} pid={pid} prio=120"
    )


LINES = [
    _sig(1, MAIN, comm="python", ts_=133.4686),
    _exit(MAIN, comm="python", ts_=133.4700),
    _sig(1, CPID),
    _exit(CPID),
]  # CPU 1: two events, CPU 0: two events


def _header(n: int, online: int = 2) -> str:
    return f"# tracer: nop\n#\n# entries-in-buffer/entries-written: {n}/{n}   #P:{online}\n#\n"


def _text(lines: list[str] = LINES, online: int = 2) -> str:
    return _header(len(lines), online) + "\n".join(lines) + "\n"


def _cpus(**override: frozenset[int]) -> st.CpuSets:
    base = {
        "online_before": frozenset({0, 1}),
        "online_after": frozenset({0, 1}),
        "traced": frozenset({0, 1}),
        "possible": frozenset({0, 1}),
    }
    return st.CpuSets(**{**base, **override})


def _parse(stats: Any = None, cpus: st.CpuSets | None = None, **kw: Any) -> dict[str, Any]:
    found = st.parse(
        kw.get("text", _text()),
        ts.stats_for(LINES) if stats is None else stats,
        _cpus() if cpus is None else cpus,
    )
    found["cleaned_up"] = True
    return found


def _incomplete(found: dict[str, Any], problem: str) -> None:
    assert problem in found["problems"], found["problems"]
    assert found["completeness"]["complete"] is False
    assert found["lost"] != 0
    sender = st.sender_of(found, {})
    assert sender["status"] == "unusable"


# ---------------------------------------------------------------- 1 to 6


def test_1_an_exact_cpu_set_is_complete() -> None:
    found = _parse()
    assert found["problems"] == []
    assert (found["lost"], found["completeness"]["complete"]) == (0, True)
    facts = found["completeness"]
    assert facts["cpus"] == {
        "online_before": [0, 1],
        "online_after": [0, 1],
        "traced": [0, 1],
        "possible": [0, 1],
    }
    assert [(r["cpu"], r["entries"]) for r in facts["per_cpu"]] == [(0, 2), (1, 2)]
    assert facts["events_by_cpu"] == [{"cpu": 0, "events": 2}, {"cpu": 1, "events": 2}]


def test_1_an_offline_possible_cpu_with_empty_statistics_is_fine() -> None:
    stats = [*ts.stats_for(LINES), (2, ts.stats_text(0))]
    found = _parse(stats, _cpus(possible=frozenset({0, 1, 2})))
    assert found["completeness"]["complete"] is True


def test_2_the_same_counts_under_other_cpu_numbers_are_refused() -> None:
    stats = [(0, ts.stats_text(2)), (2, ts.stats_text(2))]  # sums agree; CPU 1 is missing
    found = _parse(stats)
    _incomplete(found, "an online CPU has no statistics")
    assert "statistics for a CPU that is not possible" in found["problems"]


def test_3_one_cpu_twice_is_refused() -> None:
    stats = [(0, ts.stats_text(2)), (0, ts.stats_text(2)), (1, ts.stats_text(0))]
    _incomplete(_parse(stats), "statistics for one CPU more than once")


def test_4_a_missing_cpu_is_refused() -> None:
    _incomplete(_parse([(0, ts.stats_text(4))]), "an online CPU has no statistics")


@pytest.mark.parametrize(
    ("cpus", "problem"),
    [
        (_cpus(online_after=frozenset({0})), "the online CPUs changed during the observation"),
        (
            _cpus(online_after=frozenset({0, 1, 2}), possible=frozenset({0, 1, 2})),
            "the online CPUs changed during the observation",
        ),
        (_cpus(online_before=frozenset()), "the online CPUs changed during the observation"),
        (_cpus(traced=frozenset({0})), "an online CPU is not traced"),
    ],
)
def test_5_a_cpu_set_that_changes_or_is_not_traced_is_refused(
    cpus: st.CpuSets, problem: str
) -> None:
    _incomplete(_parse(cpus=cpus), problem)


def test_6_events_on_one_cpu_counted_on_another_are_refused() -> None:
    stats = [(0, ts.stats_text(1)), (1, ts.stats_text(3))]  # the totals agree (4)
    _incomplete(_parse(stats), "a CPU's entries disagree with its events")
    elsewhere = [*LINES[:3], _exit(CPID, cpu=3)]
    text = _text(elsewhere)
    found = st.parse(text, [(0, ts.stats_text(1)), (1, ts.stats_text(2))], _cpus())
    found["cleaned_up"] = True
    _incomplete(found, "an event on a CPU that is not online and traced")


def test_6_the_header_online_count_must_match_the_online_set() -> None:
    _incomplete(
        _parse(text=_text(online=4)), "the header's online CPUs disagree with the online set"
    )


# ---------------------------------------------------------------- 7, 8


def test_7_the_published_facts_recompute_the_verdict() -> None:
    found = _parse()
    published = json.loads(json.dumps(st.completeness_public(found)))  # as in the evidence
    assert published["facts_recorded"] is True
    again = st.judge_completeness(published)
    assert (again["complete"], again["lost"], again["problems"]) == (True, 0, [])
    # a published count that does not fit is seen by anyone who recomputes
    tampered = json.loads(json.dumps(published))
    tampered["per_cpu"][1]["dropped_events"] = 1
    assert st.judge_completeness(tampered)["complete"] is False
    hidden = json.loads(json.dumps(published))
    hidden["per_cpu"] = hidden["per_cpu"][:1]
    assert st.judge_completeness(hidden)["complete"] is False
    assert "raw" not in json.dumps(published)  # counts and CPU numbers only


@pytest.mark.parametrize("loss", [{"overrun": 1}, {"commit_overrun": 2}, {"read_events": 1}])
def test_8_a_loss_on_any_cpu_is_never_zero(loss: dict[str, int]) -> None:
    found = _parse(ts.stats_for(LINES, **loss))
    assert found["lost"] > 0
    assert st.sender_of(found, {})["reason"] == "events were lost"


@pytest.mark.parametrize(
    ("stats", "cpus", "problem"),
    [
        (
            [ts.stats_text(2), ts.stats_text(2)],
            _cpus(),
            "per-CPU statistics without their CPU numbers",
        ),
        (
            [(None, ts.stats_text(2)), (1, ts.stats_text(2))],
            _cpus(),
            "per-CPU statistics without their CPU numbers",
        ),
        (None, None, "the observed CPU set is not known"),
    ],
)
def test_8_an_unshown_cpu_set_is_never_counted_as_nothing_lost(
    stats: Any, cpus: st.CpuSets | None, problem: str
) -> None:
    found = st.parse(_text(), ts.stats_for(LINES) if stats is None else stats, cpus)
    found["cleaned_up"] = True
    assert found["lost"] is None
    _incomplete(found, problem)


def test_8_an_unavailable_observation_publishes_no_completeness() -> None:
    public = st.completeness_public({"available": False})
    assert (public["facts_recorded"], public["complete"], public["lost"]) == (False, False, None)


# ---------------------------------------------------------------- the tracer's reads


@pytest.mark.parametrize(
    ("text", "cpus"),
    [("0-3\n", {0, 1, 2, 3}), ("0,2-3", {0, 2, 3}), ("5", {5}), ("3-1", None), ("x", None)],
)
def test_cpu_lists_are_read_exactly(text: str, cpus: set[int] | None) -> None:
    assert st.cpu_list(text) == (None if cpus is None else frozenset(cpus))


@pytest.mark.parametrize(
    ("text", "cpus"),
    [("3\n", {0, 1}), ("ff", set(range(8))), ("1,00000000", {32}), ("zz", None), ("", None)],
)
def test_cpu_masks_are_read_exactly(text: str, cpus: set[int] | None) -> None:
    assert st.cpu_mask(text) == (None if cpus is None else frozenset(cpus))


class _Fake(st.SignalTrace):
    """A tracefs instance in a directory, with a fake CPU directory."""

    lines = LINES
    mask = "3\n"
    cpu_dirs: tuple[str, ...] = ("cpu0", "cpu1")

    def _create_instance(self) -> None:
        self.dir.mkdir()
        for event in st.EVENTS:
            (self.dir / "events" / event).mkdir(parents=True)
        counts = ts.entries_by_cpu(self.lines)
        for name in self.cpu_dirs:
            (self.dir / "per_cpu" / name).mkdir(parents=True)
            cpu = int(name[3:]) if name[3:].isdigit() else 0
            (self.dir / "per_cpu" / name / "stats").write_text(ts.stats_text(counts.get(cpu, 0)))
        if self.mask is not None:
            (self.dir / "tracing_cpumask").write_text(self.mask)
        (self.dir / "trace").write_text(_text(list(self.lines)))

    def _remove_instance(self) -> None:
        import shutil

        shutil.rmtree(self.dir)


def _tracer(tmp_path: Path, **attrs: Any) -> _Fake:
    root = tmp_path / "tracing"
    (root / "instances").mkdir(parents=True)
    for event in st.EVENTS:
        (root / "events" / event).mkdir(parents=True)
    tracer = _Fake(root, ts.write_cpu_files(tmp_path / "cpu"))
    for key, value in attrs.items():
        setattr(tracer, key, value)
    return tracer


def test_the_tracer_records_its_cpu_sets(tmp_path: Path) -> None:
    tracer = _tracer(tmp_path)
    tracer.start(signal_targets=[CPID, MAIN], process=CPID)
    found = tracer.finish()
    assert found["completeness"]["complete"] is True
    assert found["completeness"]["cpus"]["traced"] == [0, 1]


def test_a_cpu_brought_online_during_the_observation_is_refused(tmp_path: Path) -> None:
    tracer = _tracer(tmp_path)
    tracer.start(signal_targets=[CPID], process=CPID)
    (tmp_path / "cpu" / "online").write_text("0-2\n")
    (tmp_path / "cpu" / "possible").write_text("0-2\n")
    found = tracer.finish()
    _incomplete(found, "the online CPUs changed during the observation")


@pytest.mark.parametrize(
    ("attrs", "problem"),
    [
        ({"mask": None}, "the observed CPU set is not known"),  # no tracing_cpumask
        ({"mask": "1\n"}, "an online CPU is not traced"),
        ({"cpu_dirs": ("cpu0", "cpuX")}, "per-CPU statistics without their CPU numbers"),
        ({"cpu_dirs": ("cpu0",)}, "an online CPU has no statistics"),
    ],
)
def test_the_tracer_refuses_an_unshown_cpu_set(
    tmp_path: Path, attrs: dict[str, Any], problem: str
) -> None:
    tracer = _tracer(tmp_path, **attrs)
    tracer.start(signal_targets=[CPID], process=CPID)
    _incomplete(tracer.finish(), problem)
    assert not tracer.dir.exists()  # removed on every path


def test_the_crash_evidence_carries_the_recomputable_facts() -> None:
    import json as js

    from e5 import stage_artifacts as sa
    from support import e5_evidence_samples as samples

    check = sa.VALIDATORS["evidence/supervisor_crash_main.json"]
    good = js.loads(js.dumps(samples.CRASH_CASE))
    good["trace_completeness"] = st.completeness_public(_parse())
    assert check(js.dumps(good).encode())
    for key, value in (("complete", "yes"), ("per_cpu", "0,1"), ("problems", "none")):
        bad = js.loads(js.dumps(good))
        bad["trace_completeness"][key] = value
        assert not check(js.dumps(bad).encode()), key
    missing = js.loads(js.dumps(good))
    del missing["trace_completeness"]
    assert not check(js.dumps(missing).encode())
