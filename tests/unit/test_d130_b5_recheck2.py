"""D130 (B5-recheck2 and the carry-overs before E-6).

1. Two readings of ONE kill observer that overlapped were both let through
   (a reading was registered only after it passed its limit): the later
   registration overwrote the earlier one, and when the later call returned
   the observer looked free while the earlier call was still out (a formal
   plan was no longer BLOCKED). Now a reading is claimed for its observer
   BEFORE it starts, checked and registered in one step under the
   observer's lock: one reading of an observer at a time, and the
   registration is removed only when that reading's thread ends.
2. ``--diagnostics-without-supervisor``: a formal plan (provenance ``real``)
   is refused at its start unless the run adapter shows P2 serving with its
   supervisor (``p2_launch``, checked by the broker's own parser:
   ``agent_core_broker.__main__.supervision_problem``). Any other run is
   unchanged and P2's diagnostics mode itself still serves.
3. The other adapters' calls that, if they did not return, would keep the
   run from ending are time-limited like the kill readings
   (``TIME_LIMITED_CALLS``); a call past its limit is a failure of the
   collection (never a pass), named in the report.

- L-1..L-4: one reading of an observer at a time; overlapping runs.
- T-1..T-6: the other adapters' calls.
- P-1..P-5: P2's supervision on a formal plan.

Synthetic only: temporary directories and fakes."""

from __future__ import annotations

import dataclasses
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_d127_kill_run_span as d127  # type: ignore[import-not-found]
import test_d128_kill_read_limit as d128  # type: ignore[import-not-found]
import test_d129_kill_observer_recheck as d129  # type: ignore[import-not-found]

from support import e6_coordinator as coord
from support import e6_evidence as e6
from support import e6_fakes as fk
from support.e6_harness import SYNTHETIC_TRUST

REAL, LIMIT_S, HOLD_S = d128.REAL, d128.LIMIT_S, d128.HOLD_S
TIMEOUT, OUT, BUSY = d128.TIMEOUT, d129.OUT, d129.BUSY
LATE = "late-answer-of-an-overlapping-reading"
CALL_TIMEOUT = "the adapter's call passed its time limit"
# P2 serving with its supervisor (``e6_fakes.SUPERVISED_P2``, the fake run's own)
SUPERVISED = (
    "serve", "--socket", "/run/agent-core/p2.sock", "--record", "/var/lib/agent-core/p2.db",
    "--key-file", "/etc/agent-core/p2.key", "--p1-uid", "1001", "--backend", "docker",
    "--supervisor-socket", "/run/agent-core/ds.sock",
    "--supervisor-key-file", "/etc/agent-core/ds-client.key", "--supervisor-uid", "1003",
)  # fmt: skip
DIAG_P2 = (*SUPERVISED[:11], "--diagnostics-without-supervisor")
# the calls that are time-limited (``e6_coordinator.TIME_LIMITED_CALLS``)
LIMITED = {
    "trace_source": frozenset({"start", "stop", "is_active"}),
    "unit_inspector": frozenset({"invocation_id", "result_of"}),
    "admission_prober": frozenset({"probe", "head", "events", "window"}),
    "fault_adapter": frozenset({"apply", "restore", "is_active"}),
}


class _Gates:
    """A kill observer each of whose calls waits for its own gate (``HOLD_S``
    at the latest) and then answers ``LATE``."""

    def __init__(self) -> None:
        self.gates = [threading.Event() for _ in range(4)]
        self.entered = 0
        self.returned = 0
        self.lock = threading.Lock()

    def kills(self, since_ns: int, until_ns: int) -> tuple[str, ...]:
        with self.lock:
            n = self.entered
            self.entered += 1
        self.gates[n].wait(HOLD_S)
        with self.lock:
            self.returned += 1
        return (LATE,)

    def wait_entered(self, n: int) -> None:
        for _ in range(500):
            if self.entered >= n:
                return
            time.sleep(0.01)
        raise AssertionError(f"the observer was not entered {n} times")

    def let_go(self, n: int) -> None:
        self.gates[n].set()


@pytest.fixture
def gates(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Gates]:
    monkeypatch.setattr(coord, "KILL_READ_LIMIT_S", LIMIT_S)
    g = _Gates()
    yield g
    for e in g.gates:
        e.set()
    for _ in range(500):  # the module registry is left empty for the next test
        if not coord._reading_out(g):
            break
        time.sleep(0.01)


def _read(wrapper: Any, into: list[Any]) -> threading.Thread:
    def go() -> None:
        try:
            into.append(wrapper.kills(1, 2))
        except Exception as exc:  # noqa: BLE001 -- kept for the test
            into.append(exc)

    t = threading.Thread(target=go, daemon=True)
    t.start()
    return t


# ---------------------------------------------------------------- L: one reading at a time


def test_l_1_a_reading_while_another_is_in_its_limit_is_refused_at_once(
    gates: _Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L-1 (new; B5-recheck2): while a reading of an observer is out -- even
    within its limit -- a reading of the same observer through ANOTHER
    wrapper is refused at once and the observer is not asked again; the
    first reading's answer is its own."""
    monkeypatch.setattr(coord, "KILL_READ_LIMIT_S", 5.0)
    first: list[Any] = []
    t = _read(coord._TimeLimitedKills(gates), first)
    gates.wait_entered(1)
    began = time.monotonic()
    with pytest.raises(coord.KillReadTimeoutError, match=OUT):
        coord._TimeLimitedKills(gates).kills(3, 4)
    assert time.monotonic() - began < 1.0
    assert gates.entered == 1
    assert coord._reading_out(gates)
    gates.let_go(0)
    t.join(5.0)
    assert first == [(LATE,)]
    assert not coord._reading_out(gates)


def test_l_2_two_readings_started_together_ask_the_observer_once(gates: _Gates) -> None:
    """L-2 (new): two readings of one observer started at the same moment
    (two wrappers, two threads): the check and the registration are one
    step, so the observer is asked once; the other is refused."""
    start = threading.Barrier(2)
    answers: list[Any] = []

    def go() -> None:
        start.wait(5.0)
        try:
            answers.append(coord._TimeLimitedKills(gates).kills(1, 2))
        except Exception as exc:  # noqa: BLE001 -- kept for the test
            answers.append(exc)

    ts = [threading.Thread(target=go, daemon=True) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(5.0)
    assert gates.entered == 1
    said = [str(a) for a in answers]
    assert sum(OUT in s for s in said) == 1, said
    assert sum(TIMEOUT in s and OUT not in s for s in said) == 1, said


def test_l_3_the_earlier_reading_keeps_the_observer_busy_whatever_the_later_does(
    tmp_path: Path, gates: _Gates
) -> None:
    """L-3 (new; the overwrite of B5-recheck2): two overlapping readings,
    both past their limit; the LATER call is let go first. The observer must
    stay busy while the earlier call is out: a formal plan is BLOCKED. Only
    when the earlier reading's thread ends is the observer free."""
    answers: list[Any] = []
    ts = [_read(coord._TimeLimitedKills(gates), answers) for _ in range(2)]
    for t in ts:
        t.join(5.0)
    gates.let_go(1)  # the later call (if there was one) returns
    time.sleep(0.2)
    assert coord._reading_out(gates)
    report, finished = d129._run(tmp_path / "r", gates, REAL)
    assert report.verdict == coord.BLOCKED
    assert BUSY in report.reasons
    assert finished == []
    gates.let_go(0)
    for _ in range(500):
        if not coord._reading_out(gates):
            break
        time.sleep(0.01)
    assert not coord._reading_out(gates)
    assert gates.entered == 1


def test_l_4_overlapping_runs_formal_blocked_other_not_asked(
    tmp_path: Path, gates: _Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L-4 (new): run 1 (not formal) is reading the observer, within its
    limit, when run 2 starts with the same observer. A formal run 2 is
    BLOCKED (``KILL_OBSERVER_BUSY``); a run 2 that is not formal does not
    ask the observer, and run 1's answer -- returned later -- is in neither
    run 2's report nor its evidence."""
    monkeypatch.setattr(coord, "KILL_READ_LIMIT_S", 8.0)
    holder: dict[str, Any] = {}

    def run1() -> None:
        holder["one"] = d129._run(tmp_path / "one", gates, SYNTHETIC_TRUST)

    t = threading.Thread(target=run1, daemon=True)
    t.start()
    gates.wait_entered(1)
    formal, formal_finished = d129._run(tmp_path / "two", gates, REAL)
    assert formal.verdict == coord.BLOCKED
    assert BUSY in formal.reasons
    assert formal_finished == []
    other, _ = d129._run(tmp_path / "three", gates, SYNTHETIC_TRUST)
    assert gates.entered == 1
    gates.let_go(0)
    t.join(10.0)
    assert not t.is_alive()
    for r in (formal, other):
        assert LATE not in d129._said(r)
    assert other.verdict != e6.PASS
    assert OUT in d129._said(other)


def test_l_5_only_the_readings_own_thread_removes_its_registration() -> None:
    """L-5 (new): a registration is removed only by the thread it names
    (the end of THAT reading); another thread's end leaves it, and the
    observer stays busy."""
    target = object()
    mine, other = threading.Thread(target=lambda: None), threading.Thread(target=lambda: None)
    assert coord._claim(target, mine)
    try:
        assert not coord._claim(target, other)
        coord._release(target, other)
        assert coord._reading_out(target)
    finally:
        coord._release(target, mine)
    assert not coord._reading_out(target)


# ---------------------------------------------------------------- T: the other adapters


class _Stuck:
    """Every listed method of every listed adapter: it waits for ``release``
    (``HOLD_S`` at the latest) and returns ``"late"``; ``nested`` calls
    another of its methods through the wrapper it is given."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.entered: list[str] = []
        self.plain = "unchanged"

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_") or name in ("release", "entered", "plain"):
            raise AttributeError(name)

        def call(*args: Any, **kwargs: Any) -> Any:
            self.entered.append(name)
            self.release.wait(HOLD_S)
            return "late"

        return call


@pytest.fixture
def short(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coord, "ADAPTER_CALL_LIMIT_S", LIMIT_S)


CALLS = sorted((a, m) for a, ms in LIMITED.items() for m in ms)


@pytest.mark.parametrize(("adapter", "method"), CALLS)
def test_t_1_every_listed_call_ends_at_its_limit(adapter: str, method: str, short: None) -> None:
    """T-1 (new): each call of ``TIME_LIMITED_CALLS`` that does not return
    ends for its caller at the limit with ``AdapterCallTimeoutError``
    naming the adapter and the call."""
    s = _Stuck()
    try:
        began = time.monotonic()
        with pytest.raises(
            coord.AdapterCallTimeoutError, match=f"{CALL_TIMEOUT}: {adapter}.{method}"
        ):
            getattr(coord._TimeLimitedCalls(s, adapter, LIMITED[adapter]), method)()
        assert time.monotonic() - began < LIMIT_S + 2.0
    finally:
        s.release.set()


def test_t_1_the_list_and_its_limit() -> None:
    """T-1 (new): the calls that are time-limited and the ones that are not
    (the run adapter's calls carry their own deadlines; the P1 journal
    reader's connection works only on its own thread); ten real seconds."""
    assert coord.ADAPTER_CALL_LIMIT_S == 10.0
    assert coord.TIME_LIMITED_CALLS == LIMITED


def test_t_2_a_call_past_its_limit_keeps_the_adapter_from_being_asked(short: None) -> None:
    """T-2 (new): while a call that passed its limit has not returned, every
    call of the same adapter (through any wrapper) is refused at once; once
    it returned, the adapter is asked again."""
    s = _Stuck()
    methods = LIMITED["admission_prober"]
    try:
        with pytest.raises(coord.AdapterCallTimeoutError):
            coord._TimeLimitedCalls(s, "admission_prober", methods).probe("x")
        began = time.monotonic()
        with pytest.raises(coord.AdapterCallTimeoutError, match="has not returned"):
            coord._TimeLimitedCalls(s, "admission_prober", methods).head()
        assert time.monotonic() - began < 0.3
        assert s.entered == ["probe"]
    finally:
        s.release.set()
    for _ in range(500):
        if not coord._past_limit(s):
            break
        time.sleep(0.01)
    assert coord._TimeLimitedCalls(s, "admission_prober", methods).head() == "late"


def test_t_3_calls_of_one_adapter_may_nest_and_answers_pass(short: None) -> None:
    """T-3 (new): a call that, while it runs, calls the same adapter (a
    probe reads the record) is not refused; answers and failures pass
    unchanged; every other attribute is the adapter's own; a listed call the
    adapter does not have stays absent."""

    class Prober:
        def __init__(self) -> None:
            self.me: Any = None
            self.flag = 7

        def events(self) -> list[str]:
            return ["e"]

        def probe(self, op: str) -> Any:
            return (op, self.me.events())

        def head(self) -> int:
            raise ValueError("synthetic: no head")

    p = Prober()
    w = coord._TimeLimitedCalls(p, "admission_prober", LIMITED["admission_prober"])
    p.me = w
    assert w.probe("op") == ("op", ["e"])
    with pytest.raises(ValueError, match="no head"):
        w.head()
    assert w.flag == 7
    assert (
        getattr(
            coord._TimeLimitedCalls(object(), "fault_adapter", frozenset({"is_active"})),
            "is_active",
            None,
        )
        is None
    )


def test_t_4_run_e6_time_limits_the_listed_adapters() -> None:
    """T-4 (new): ``run_e6``'s adapters: each listed adapter that is there
    is wrapped; a missing one is left missing; the run adapter, the P1
    journal reader and the dispatch monitor (the trusted boundary in this
    process) are not wrapped."""
    from support import e6_adapters as ad

    made = coord._calls_time_limited(ad.AdapterSet(trace_source=_Stuck(), run_adapter=_Stuck()))
    assert isinstance(made.trace_source, coord._TimeLimitedCalls)
    assert ad.is_missing(made.unit_inspector)
    assert not isinstance(made.run_adapter, coord._TimeLimitedCalls)
    assert not isinstance(made.p1_journal_reader, coord._TimeLimitedCalls)
    monitor = _Stuck()
    made = coord._calls_time_limited(ad.AdapterSet(dispatch_monitor=monitor))
    assert made.dispatch_monitor is monitor


@pytest.mark.parametrize(
    ("case", "adapter", "method", "named"),
    [
        ("FC-08", "admission_prober", "head", f"{CALL_TIMEOUT}: admission_prober.head"),
        ("FC-08", "admission_prober", "window", f"{CALL_TIMEOUT}: admission_prober.window"),
        ("FC-01", "fault_adapter", "restore", "not shown recovered (AdapterCallTimeoutError)"),
    ],
)
def test_t_5_a_call_that_does_not_return_in_a_case_ends_the_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    adapter: str,
    method: str,
    named: str,
) -> None:
    """T-5 (new): in the collection of a case (the real world's FC-08 reads
    the record's head after its drive; FC-01 restores its fault), an
    adapter's call does not return. The run ends without waiting for it;
    the case is not collected for the time limit (named), and the run
    FAILS."""
    release = threading.Event()
    entered: list[int] = []

    def act(run: Any) -> None:
        def stuck(*args: Any, **kwargs: Any) -> Any:
            entered.append(1)
            release.wait(HOLD_S)
            raise RuntimeError("synthetic: returned after the test")

        monkeypatch.setattr(getattr(run.adapters, adapter), method, stuck)
        monkeypatch.setattr(coord, "ADAPTER_CALL_LIMIT_S", LIMIT_S)

    try:
        began = time.monotonic()
        h = d127._scene(tmp_path, monkeypatch, "d", "drive", at=case, act=act, make=False)
        report = d127._report_of(tmp_path, h, "d")
        assert time.monotonic() - began < HOLD_S - 2.0
    finally:
        release.set()
    assert entered
    said = d128._case_reasons(report, case)
    assert any(named in r for r in said), said
    assert report.verdict == e6.FAIL


def test_t_6_the_late_answer_is_dropped(short: None) -> None:
    """T-6 (new): the answer of a call that passed its limit is never
    returned to anyone (its caller got the failure; the next caller is
    refused until it returned, then gets its own answer)."""
    s = _Stuck()
    w = coord._TimeLimitedCalls(s, "unit_inspector", LIMITED["unit_inspector"])
    with pytest.raises(coord.AdapterCallTimeoutError):
        w.result_of("i")
    s.release.set()
    for _ in range(500):
        if not coord._past_limit(s):
            break
        time.sleep(0.01)
    assert w.invocation_id() == "late"
    assert s.entered == ["result_of", "invocation_id"]


# ---------------------------------------------------------------- P: P2's supervision


def _formal(place: Path, run_adapter: Any, trust: Any = REAL) -> tuple[Any, list[int], Any]:
    seen: dict[str, Any] = {}
    real_run = fk.coordinated_run

    def made(*a: Any, **k: Any) -> Any:
        c = real_run(*a, **k)
        seen["c"] = c
        if run_adapter is not None:
            run_adapter(c)
        return c

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(fk, "coordinated_run", made)
        report, finished = d129._run(place, d128._Silent(), trust)
    return report, finished, seen["c"]


def _p2(args: Any) -> Any:
    def set_args(c: Any) -> None:
        c.adapters.run_adapter.p2_args = tuple(args)

    return set_args


def test_p_1_a_formal_plan_on_a_p2_without_its_supervisor_is_refused(tmp_path: Path) -> None:
    """P-1 (new; carry-over 2): a formal plan whose P2 serves in the
    diagnostics mode (``--diagnostics-without-supervisor``) is BLOCKED at its
    start, before anything runs; its reason names the mode."""
    report, finished, c = _formal(tmp_path, _p2(DIAG_P2))
    assert report.verdict == coord.BLOCKED
    assert any(
        r.startswith("E6_P2_WITHOUT_SUPERVISOR: ") and "--diagnostics-without-supervisor" in r
        for r in report.reasons
    ), report.reasons
    assert finished == []
    assert "arm" not in c.adapters.run_adapter.calls
    assert not any(o.status == "collected" for o in report.outcomes)


def test_p_1_also_when_the_supervisor_is_named_too(tmp_path: Path) -> None:
    """P-1 (new): the diagnostics mode with the supervisor's arguments too,
    or abbreviated as the parser allows, is still refused; a P2 with no
    supervisor at all is refused."""
    for args in (
        (*SUPERVISED, "--diagnostics-without-supervisor"),
        (*SUPERVISED, "--diag"),
        SUPERVISED[:11],
    ):
        report, finished, _ = _formal(tmp_path / str(len(args)) / args[-1].strip("-"), _p2(args))
        assert report.verdict == coord.BLOCKED, args
        assert any(r.startswith("E6_P2_WITHOUT_SUPERVISOR: ") for r in report.reasons), args
        assert finished == []


def test_p_2_a_launch_that_cannot_be_shown_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P-2 (new): a run adapter that cannot show P2's launch -- without
    ``p2_launch``, failing, answering no list of strings, or not answering
    in time -- refuses a formal plan (``E6_P2_LAUNCH_UNKNOWN``, the reason
    kept)."""
    monkeypatch.setattr(coord, "ADAPTER_CALL_LIMIT_S", LIMIT_S)
    release = threading.Event()

    def gone(c: Any) -> None:
        monkeypatch.delattr(type(c.adapters.run_adapter), "p2_launch")

    def fails(c: Any) -> None:
        def raise_() -> Any:
            raise OSError("synthetic: /proc unreadable")

        c.adapters.run_adapter.p2_launch = raise_

    def text(c: Any) -> None:
        c.adapters.run_adapter.p2_launch = lambda: " ".join(SUPERVISED)

    def stuck(c: Any) -> None:
        def wait() -> Any:
            release.wait(HOLD_S)
            return list(SUPERVISED)

        c.adapters.run_adapter.p2_launch = wait

    try:
        for name, how, said in (
            ("gone", gone, "AttributeError"),
            ("fails", fails, "/proc unreadable"),
            ("text", text, "not a list of strings"),
            ("stuck", stuck, CALL_TIMEOUT),
        ):
            began = time.monotonic()
            report, finished, _ = _formal(tmp_path / name, how)
            assert time.monotonic() - began < HOLD_S - 2.0, name
            assert report.verdict == coord.BLOCKED, name
            assert any(
                r.startswith("E6_P2_LAUNCH_UNKNOWN: ") and said in r for r in report.reasons
            ), (name, report.reasons)
            assert finished == [], name
    finally:
        release.set()


def test_p_3_a_formal_plan_on_a_supervised_p2_goes_on(tmp_path: Path) -> None:
    """P-3 (held): P2 serving with its supervisor: the formal plan is not
    refused for it (the run adapter was asked once)."""
    report, _, c = _formal(tmp_path, None)
    assert not any("E6_P2_" in r for r in report.reasons), report.reasons
    assert c.adapters.run_adapter.calls.count("p2_launch") == 1
    assert getattr(fk, "SUPERVISED_P2", None) == SUPERVISED


def test_p_4_any_other_run_is_unchanged(tmp_path: Path) -> None:
    """P-4 (held): a run that is not formal is not refused for P2's
    diagnostics mode and does not ask the run adapter for P2's launch."""
    report, _, c = _formal(tmp_path, _p2(DIAG_P2), trust=SYNTHETIC_TRUST)
    assert not any("E6_P2_" in r for r in report.reasons), report.reasons
    assert "p2_launch" not in c.adapters.run_adapter.calls


def test_p_5_the_blocked_report_is_built_like_the_busy_one(tmp_path: Path) -> None:
    """P-5 (new): with planned cases, the refusal is a BLOCKED report with
    every runnable case blocked for the same reason, no adapter named
    missing, nothing run and ``finish`` not called."""
    from support import supervisor_world as dsw

    c = fk.coordinated_run(tmp_path)
    c.adapters.run_adapter.p2_args = DIAG_P2
    finished: list[int] = []
    report = coord.run_e6(
        c.spec,
        c.plan,
        adapters=dataclasses.replace(c.adapters, kill_observer=d128._Silent()),
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=lambda: finished.append(1),
        trust=REAL,
    )
    c.finish()
    assert report.verdict == coord.BLOCKED
    assert report.missing_adapters == ()
    blocked = [o for o in report.outcomes if o.status == "blocked"]
    assert len(blocked) == len(c.plan)
    assert all(any(r.startswith("E6_P2_WITHOUT_SUPERVISOR") for r in o.reasons) for o in blocked)
    assert finished == []
    assert "arm" not in c.adapters.run_adapter.calls
