"""D67-A (D66-04 signal semantics and lifetime replay): permanent regressions
of the D66 finding(s) on the shared evidence layer. Each test that
reproduces a D66 counterexample keeps its adversarial condition and
asserts the corrected rejection. Synthetic data only: no real run, no real
approval.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support.e6_trace import CpuStats, TraceCollector, TraceEvent

# ---------------------------------------------------------------- D66-04 signals and timeline

SV_ATTACHED: list[dict[str, Any]] = [
    {"kind": "register", "receipt_id": "r", "invocation": "inv-1", "boot_id": "boot-a"},
    {"kind": "state", "receipt_id": "r", "state": "ATTACHED", "basis": {"invocation": "inv-2"}},
]


def _sv(case_id: str, window: cases.TraceWindow) -> e6.Verdict:
    x = cases.CaseExecution("run-1", case_id, "r", "ATTACHED", traces=(window,))
    case = next(c for c in cases.CASES if c.case_id == case_id)
    return cases.evaluate_case(case, x, SV_ATTACHED)


def _with(window: cases.TraceWindow, *events: TraceEvent) -> cases.TraceWindow:
    """The window with more events, still fully read."""
    for e in events:
        window.collector.add(e)
    n = len(window.collector.events)
    window.collector.stats = {0: CpuStats(n, 0, 0, n)}
    return window


def test_d66_04_sv02_the_harness_causes_systemd_stops() -> None:
    """D55 7.3 / E-5 crash case A: the workload's stop is systemd's, after
    the old Supervisor's end; a harness signal to the workload is wrong."""
    assert _sv("SV-02", harness.stop_window("systemd")).result == e6.PASS
    wrong = _sv("SV-02", harness.stop_window("harness"))
    assert wrong.result == e6.FAIL
    assert any("not systemd" in r for r in wrong.reasons)


def test_d66_04_sv02_the_stop_must_follow_the_old_supervisors_end() -> None:
    before = harness.stop_window("systemd", supervisor_exit_ns=15)
    assert _sv("SV-02", before).result == e6.FAIL
    same_time = harness.stop_window("systemd", supervisor_exit_ns=10)
    assert _sv("SV-02", same_time).result == e6.FAIL
    never = harness.stop_window("systemd", supervisor_exit_ns=None)
    assert _sv("SV-02", never).result == e6.UNCONFIRMED
    unknown = dataclasses.replace(harness.stop_window("systemd"), supervisor_members=frozenset())
    assert _sv("SV-02", unknown).result == e6.UNCONFIRMED


def test_d66_04_sv03_does_not_need_the_supervisors_end_first() -> None:
    """A whole-unit ``systemctl kill`` (crash case B) stops everything at
    once: no ordering against the Supervisor is required."""
    assert _sv("SV-03", harness.stop_window("systemd", supervisor_exit_ns=15)).result == e6.PASS


def test_d66_04_res_2_already_pending_is_not_an_effective_stop() -> None:
    """``res=2`` (already pending): the signal changed nothing; it is never
    the first effective stop."""
    pending = harness.stop_window("systemd", fields={"res": 2})
    assert _sv("SV-02", pending).result == e6.UNCONFIRMED
    ignored = harness.stop_window("systemd", fields={"res": 1})
    assert _sv("SV-02", ignored).result == e6.UNCONFIRMED


def test_d66_04_the_first_effective_stop_decides_not_the_first_signal() -> None:
    """An ineffective harness signal first, then systemd's delivered one:
    systemd's is the first EFFECTIVE stop."""
    w = harness.stop_window("systemd", signal_ns=12)
    w.collector.note_tgid(601, 600)
    known = {"systemd": e6.Identity(500, 1), "harness": e6.Identity(600, 1)}
    early = TraceEvent(
        0, 11, 601, "signal:signal_generate", {"sig": 9, "pid": 100, "code": 0, "grp": 1, "res": 1}
    )
    w = dataclasses.replace(_with(w, early), known_at_start=known, known_at_end=known)
    assert _sv("SV-02", w).result == e6.PASS
    # ... and a DELIVERED harness signal first makes the harness the sender
    w2 = harness.stop_window("systemd", signal_ns=12)
    w2.collector.note_tgid(601, 600)
    first = TraceEvent(
        0, 11, 601, "signal:signal_generate", {"sig": 9, "pid": 100, "code": 0, "grp": 1, "res": 0}
    )
    w2 = dataclasses.replace(_with(w2, first), known_at_start=known, known_at_end=known)
    assert _sv("SV-02", w2).result == e6.FAIL


def test_d66_04_no_result_mapping_means_no_effective_signal() -> None:
    """The code mapping is never assumed: without the qualified mapping the
    result is unknown, and the stop is UNCONFIRMED."""
    assert _sv("SV-02", harness.stop_window("systemd", results={})).result == e6.UNCONFIRMED


@pytest.mark.parametrize("dropped", ["res", "code", "grp"])
def test_d66_04_a_signal_without_code_type_or_result_is_unconfirmed(dropped: str) -> None:
    w = harness.stop_window("systemd")
    (signal,) = w.collector.signals()
    del signal.fields[dropped]
    assert _sv("SV-02", w).result == e6.UNCONFIRMED
    (obs,) = w.collector.signal_observations()
    assert obs.result == "malformed"


def test_d66_04_code_type_and_result_are_preserved() -> None:
    w = harness.stop_window("systemd", fields={"code": 128, "grp": 0, "res": 0})
    (obs,) = w.collector.signal_observations()
    assert (obs.sig, obs.code, obs.grp, obs.res, obs.result) == (9, 128, 0, 0, "delivered")
    assert obs.effective


def test_d66_04_contradictory_tgids_make_the_window_incomplete() -> None:
    w = harness.stop_window("systemd")
    assert w.collector.complete().result == e6.PASS
    w.collector.note_tgid(501, 777)  # the same TID, another TGID
    assert w.collector.complete().result == e6.UNCONFIRMED
    assert _sv("SV-02", w).result == e6.UNCONFIRMED
    assert w.collector.tgid_of[501] == 500  # the first relation is never overwritten


def test_d66_04_the_tgid_table_is_bounded() -> None:
    c = TraceCollector(expected_cpus=frozenset({0}), max_events=4, window=(0, 10), max_tgids=2)
    for tid in range(5):
        c.note_tgid(tid, tid)
    assert len(c.tgid_of) == 2
    assert c.tgid_overflow == 3
    assert any("bound" in r for r in c.complete().reasons)


def test_d66_04_pid_reuse_never_makes_a_later_process_a_member() -> None:
    """Member 100 exits; an unrelated process later gets pid 100 and is
    signalled: that is not a signal to the workload."""
    w = harness.stop_window("systemd", member_exit_ns=8)  # the member ends first
    reused = TraceEvent(0, 9, 1, "sched:sched_process_fork", {"parent_pid": 300, "child_pid": 100})
    w = _with(w, reused)
    tl = w.collector.timeline(7, {(100, 0)})
    assert tl.member_at(100, 10) is None
    assert _sv("SV-02", w).result == e6.UNCONFIRMED  # no effective stop to a member


def test_d66_04_an_unresolved_pid_reuse_is_inconsistent() -> None:
    w = harness.stop_window("systemd")
    w = _with(
        w,
        TraceEvent(0, 3, 100, "sched:sched_process_fork", {"parent_pid": 100, "child_pid": 101}),
        TraceEvent(0, 4, 100, "sched:sched_process_fork", {"parent_pid": 100, "child_pid": 101}),
    )
    tl = w.collector.timeline(7, {(100, 0)})
    assert not tl.consistent
    assert _sv("SV-02", w).result == e6.UNCONFIRMED


def test_d66_04_move_out_is_kept_even_if_an_exit_follows() -> None:
    w = harness.stop_window("systemd")
    w = _with(
        w,
        TraceEvent(0, 2, 100, "sched:sched_process_fork", {"parent_pid": 100, "child_pid": 101}),
        TraceEvent(0, 3, 9, "cgroup:cgroup_attach_task", {"pid": 101, "dst_id": 99}),
        TraceEvent(0, 30, 101, "sched:sched_process_exit", {}),
    )
    tl = w.collector.timeline(7, {(100, 0)})
    assert (101, 2) in tl.moved_out
    assert (101, 2) in tl.exits  # the exit is recorded, the move-out stays
    verdict = _sv("SV-02", w)
    assert verdict.result == e6.UNCONFIRMED
    assert any("whole-workload" in r for r in verdict.reasons)


def test_d66_04_a_missing_exit_leaves_the_workload_unterminated() -> None:
    w = harness.stop_window("systemd")
    w = _with(
        w, TraceEvent(0, 2, 100, "sched:sched_process_fork", {"parent_pid": 100, "child_pid": 101})
    )
    assert _sv("SV-02", w).result == e6.UNCONFIRMED  # child 101 never exits
    w2 = _with(harness.stop_window("systemd", member_exit_ns=None))
    assert _sv("SV-02", w2).result == e6.UNCONFIRMED


def test_d66_04_a_missed_fork_is_a_contradiction() -> None:
    """A thread of the member (TGID 100) exits although its creation was
    never seen: a missing event, never ignored."""
    w = harness.stop_window("systemd")
    w.collector.note_tgid(150, 100)
    w = _with(w, TraceEvent(0, 15, 150, "sched:sched_process_exit", {}))
    tl = w.collector.timeline(7, {(100, 0)})
    assert not tl.consistent
    assert _sv("SV-02", w).result == e6.UNCONFIRMED


def test_d66_04_a_double_exit_is_a_contradiction() -> None:
    w = _with(
        harness.stop_window("systemd"), TraceEvent(0, 25, 100, "sched:sched_process_exit", {})
    )
    assert not w.collector.timeline(7, {(100, 0)}).consistent


def test_d66_04_one_timeline_orders_fork_exit_and_attach_together() -> None:
    """A process attached in, forking a child that exits, then itself
    exiting: every identity in one timeline, each with its own interval."""
    c = TraceCollector(expected_cpus=frozenset({0}), max_events=10, window=(0, 100))
    c.add(TraceEvent(0, 5, 1, "cgroup:cgroup_attach_task", {"pid": 300, "dst_id": 7}))
    c.add(TraceEvent(0, 6, 300, "sched:sched_process_fork", {"parent_pid": 300, "child_pid": 301}))
    c.add(TraceEvent(0, 7, 301, "sched:sched_process_exit", {}))
    c.add(TraceEvent(0, 9, 300, "sched:sched_process_exit", {}))
    tl = c.timeline(7, set())
    assert tl.members == {(300, 5), (301, 6)}
    assert tl.exits == {(300, 5): 9, (301, 6): 7}
    assert tl.member_at(301, 6) == (301, 6)
    assert tl.member_at(301, 8) is None
    assert tl.consistent


def test_d66_04_the_collector_is_bounded() -> None:
    c = TraceCollector(expected_cpus=frozenset({0}), max_events=2, window=(0, 100))
    for ts in range(5):
        c.add(TraceEvent(0, ts, 1, "sched:sched_process_exit", {}))
    assert len(c.events) == 2
    assert c.overflow == 3
    assert c.complete().result == e6.UNCONFIRMED
