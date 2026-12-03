"""D63-B: regressions for D62-03, 04, 05, 08, 09, 10, 11 and the remaining
environment-independent I-2 parts. Synthetic data, fake cgroups, fake
clocks and temporary directories only; nothing here touches a real
environment."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.supervisor import Registration, parent_name
from agent_core.types.supervisor import TargetState as S
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor.record import SupervisorRecord
from agent_core_supervisor.supervisor import DsRefusedError, Supervisor
from support import builders as b
from support import e6_approved_runs
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support import nv1_match as nv1
from support import sandbox_world as sw
from support import supervisor_world as dsw
from support.e6_spec_fixture import spec_doc
from support.e6_trace import CpuStats, TraceCollector, TraceEvent

MS = 1_000_000
PASS_V = e6.Verdict(e6.PASS)


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


class World:
    def __init__(self, where: Path) -> None:
        self.where = where
        self.sandbox = FakeSandbox()
        self.cg = dsw.ParentCgroups(self.sandbox)
        self.boot = Boot()
        self.n = 0
        self.ds = self.open()

    def stamp(self) -> int:
        self.n += 1
        return self.boot.ms * MS + self.n * 1_000

    def open(self, *, init: bool = True, **kw: Any) -> Supervisor:
        return dsw.supervisor(
            self.where,
            self.cg,
            boot=self.boot,
            layout="a1-parent",
            init=init,
            stamp=self.stamp,
            **kw,
        )

    def registered(self, *, stage: str = "attached") -> tuple[str, str]:
        """``stage``: "registered", "confirmed" (start confirmed, not yet
        reported as started) or "attached"."""
        receipt = b.new_id(ReceiptId)
        attempt = b.new_id(AttemptId)
        reserved = self.ds.reserve(receipt)
        self.sandbox.create(
            receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent
        )
        self.ds.register(
            Registration(
                receipt_id=receipt,
                attempt_id=attempt,
                container_id=container_id_of(receipt),
                deadline_ms=5_000,
                grace_ms=1_000,
                p2_instance=b.new_id(BrokerInstanceId),
            )
        )
        if stage in ("confirmed", "attached"):
            self.ds.confirm_start(receipt)
        if stage == "attached":
            self.sandbox.start_created(receipt)
            self.ds.started(receipt, fake_pid(receipt))
        return str(receipt), str(attempt)

    @property
    def path(self) -> Path:
        return self.where / "deadline-supervisor.log"


def _stopped(where: Path) -> tuple[World, str, e6.Manifest]:
    w = World(where)
    receipt, attempt = w.registered()
    w.boot.ms += 6_000
    w.ds.tick()
    w.boot.ms += 100
    w.ds.tick()
    manifest = e6.Manifest(
        record_id=str(w.ds.record_id),
        receipts={receipt: {"attempt_id": attempt, "case_id": "J", "expect": "deadline_stop"}},
    )
    w.ds.close()
    return w, receipt, manifest


def _append(w: World, doc: dict[str, Any]) -> None:
    record = SupervisorRecord.open(w.path, dsw.DS_KEY)
    record.append(doc)
    record.close()


def _judge(w: World, manifest: e6.Manifest) -> dict[str, e6.Verdict]:
    return e6.judge_population(
        e6.load_record(w.path, dsw.DS_KEY, manifest), manifest, uncertainty_ns=MS
    )


# ---------------------------------------------------------------- D62-03 replay


def test_d62_03_genuine_record_passes(tmp_path: Path) -> None:
    w, _, manifest = _stopped(tmp_path / "ds")
    assert e6.population_passes(_judge(w, manifest))


def test_d62_03_an_earlier_killed_never_masks_a_later_unsafe_final_state(tmp_path: Path) -> None:
    """End to end on an authenticated Fake-Supervisor record: KILLED, then
    the cgroup is recreated and the last recorded state is KILL_UNCONFIRMED.
    Before D63 the population PASSED on the earlier KILLED."""
    w, receipt, manifest = _stopped(tmp_path / "ds")
    _append(
        w,
        {
            "kind": "state",
            "receipt_id": receipt,
            "state": "KILL_UNCONFIRMED",
            "basis": {"target": parent_name(ReceiptId(receipt)), "why": "recreated"},
        },
    )
    verdicts = _judge(w, manifest)
    assert verdicts[receipt].result == e6.FAIL
    assert any("KILL_UNCONFIRMED" in r for r in verdicts[receipt].reasons)


def test_d62_03_a_duplicate_registration_fails_the_receipt(tmp_path: Path) -> None:
    w, receipt, manifest = _stopped(tmp_path / "ds")
    events = e6.load_record(w.path, dsw.DS_KEY, manifest)
    reg = next(e for e in events if e.get("kind") == "register")
    _append(w, {k: v for k, v in reg.items() if k not in ("seq", "prev", "mac")})
    verdicts = _judge(w, manifest)
    assert verdicts[receipt].result == e6.FAIL
    assert verdicts["<record>"].result == e6.FAIL


def test_d62_03_a_basis_of_another_target_fails(tmp_path: Path) -> None:
    w, receipt, manifest = _stopped(tmp_path / "ds")
    events = e6.load_record(w.path, dsw.DS_KEY, manifest)
    forged = copy.deepcopy(events)
    k = next(i for i, e in enumerate(forged) if e.get("state") == "KILLED")
    forged[k]["basis"]["target"] = "another.scope"
    assert e6.judge_population(forged, manifest, uncertainty_ns=MS)[receipt].result == e6.FAIL


def test_d62_03_an_illegal_transition_fails(tmp_path: Path) -> None:
    w, receipt, manifest = _stopped(tmp_path / "ds")
    events = e6.load_record(w.path, dsw.DS_KEY, manifest)
    forged = copy.deepcopy(events)
    k = next(i for i, e in enumerate(forged) if e.get("state") == "KILL_REQUESTED")
    del forged[k]  # ATTACHED -> KILLED is not a transition
    verdicts = e6.judge_population(forged, manifest, uncertainty_ns=MS)
    assert verdicts[receipt].result == e6.FAIL


def test_d62_03_case_specific_expectation(tmp_path: Path) -> None:
    w, receipt, manifest = _stopped(tmp_path / "ds")
    events = e6.load_record(w.path, dsw.DS_KEY, manifest)
    closure = e6.Manifest(
        manifest.record_id, {receipt: {**manifest.receipts[receipt], "expect": "closure"}}
    )
    # D65 (D64-02): a stopped receipt is never a closure (before: PASS)
    stopped = e6.judge_population(events, closure, uncertainty_ns=MS)[receipt]
    assert stopped.result == e6.FAIL
    assert "a closure case was stopped" in stopped.reasons
    unknown = e6.Manifest(
        manifest.record_id, {receipt: {**manifest.receipts[receipt], "expect": "anything"}}
    )
    assert e6.judge_population(events, unknown, uncertainty_ns=MS)[receipt].result == e6.FAIL
    no_stop = [e for e in events if e.get("state") not in ("KILL_REQUESTED", "KILLED")]
    verdict = e6.judge_population(no_stop, manifest, uncertainty_ns=MS)[receipt]
    assert verdict.result != e6.PASS  # a deadline-stop case without a stop never passes


def _intent(ns: int, *, proven: bool) -> dict[str, Any]:
    return {
        "kind": "members",
        "receipt_id": "r1",
        "members": [],
        "intent": {"intent_ns": ns, "boot_id": "boot-a", "first_attempt_proven": proven},
    }


def _request() -> dict[str, Any]:
    return {"kind": "state", "receipt_id": "r1", "state": "KILL_REQUESTED", "basis": {}}


def _killed(end_ns: int, first_seq: int, first_ns: int) -> dict[str, Any]:
    return {
        "kind": "state",
        "receipt_id": "r1",
        "state": "KILLED",
        "basis": {
            "boot_id": "boot-a",
            "request_seq": 2,
            "first_intent_seq": first_seq,
            "first_intent_ns": first_ns,
            "u_term_ns": end_ns,
            "obs": {"end_ns": end_ns},
        },
    }


def test_d62_03_j2_uses_the_earliest_intent_and_needs_it_proven() -> None:
    first, later = 1_000 * MS, 1_900 * MS
    reg = {"kind": "register", "receipt_id": "r1"}
    # the basis names the later intent while an earlier one exists
    events = [reg, _intent(first, proven=True), _request(), _intent(later, proven=True)]
    events.append(_killed(later + 200 * MS, first_seq=3, first_ns=later))
    assert e6.judge_j2(events, 4).result != e6.PASS
    # the earliest intent recorded after a restart is not proven to be the first
    unproven = [reg, _intent(first, proven=False), _request(), _killed(first + 100 * MS, 1, first)]
    assert e6.judge_j2(unproven, 3).result == e6.UNCONFIRMED
    proven = [reg, _intent(first, proven=True), _request(), _killed(first + 100 * MS, 1, first)]
    assert e6.judge_j2(proven, 3).result == e6.PASS


# ---------------------------------------------------------------- D62-04 run spec


def _spec_doc(**kw: Any) -> dict[str, Any]:
    # D65 (D64-03): the full schema (qualification, evidence, expectations)
    return spec_doc(**kw)


def test_d62_04_only_an_approved_spec_for_this_code_loads() -> None:
    doc = _spec_doc()
    approved = frozenset({e6.spec_digest(doc)})
    spec = e6.load_run_spec(doc, execution_sha="a" * 40, approved=approved)
    assert spec.run_id == "run-1"
    assert spec.cases["FC-01"].case_id == "FC-01"
    assert spec.traces_required == frozenset({"w1"})
    with pytest.raises(e6.BoundsError):
        e6.load_run_spec(doc, execution_sha="b" * 40, approved=approved)  # other code
    with pytest.raises(e6.BoundsError):
        e6.load_run_spec(doc, execution_sha="a" * 40, approved=frozenset())


@pytest.mark.parametrize(
    "change",
    [
        {"run_id": "run-2"},
        {"execution_sha": "b" * 40},
        {"diag_scope": "s2"},
        {"traces_required": []},
        {"cases": {}},
    ],
)
def test_d62_04_any_substituted_field_is_another_unapproved_spec(change: dict[str, Any]) -> None:
    approved = frozenset({e6.spec_digest(_spec_doc())})
    with pytest.raises(e6.BoundsError):
        e6.load_run_spec(_spec_doc(**change), execution_sha="a" * 40, approved=approved)


def test_d62_04_never_self_authenticating_and_no_secret_fields() -> None:
    # nothing is approved in the repository today: every spec is refused
    assert frozenset() == e6_approved_runs.APPROVED_RUN_SPECS
    doc = _spec_doc()
    with pytest.raises(e6.BoundsError):
        e6.load_run_spec(doc, execution_sha="a" * 40, approved=e6_approved_runs.APPROVED_RUN_SPECS)
    with_key = {**doc, "ds_key": "00"}
    with pytest.raises(e6.BoundsError):
        e6.load_run_spec(
            with_key, execution_sha="a" * 40, approved=frozenset({e6.spec_digest(with_key)})
        )
    outside = _spec_doc(
        manifest={"record_id": "rec-1", "receipts": {"r1": {"attempt_id": "a1", "case_id": "X"}}}
    )
    with pytest.raises(e6.BoundsError):
        e6.load_run_spec(
            outside, execution_sha="a" * 40, approved=frozenset({e6.spec_digest(outside)})
        )


# ---------------------------------------------------------------- D62-05 lifecycle


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class Adapter:
    def __init__(self, clock: Clock, **fail: Any) -> None:
        self.clock, self.fail = clock, fail
        self.calls: list[str] = []
        self.deadlines: list[float] = []

    def _maybe(self, name: str) -> None:
        if self.fail.get(name) == "raise":
            raise RuntimeError(f"synthetic: {name} failed")

    def arm_emergency_stop(self, until: float) -> str:
        self.calls.append("arm")
        self._maybe("arm")
        return "" if self.fail.get("arm") == "empty" else "tok"

    def apply_limits(self, bounds: e6.RunBounds, deadline: float) -> dict[str, int] | None:
        self.calls.append("limits")
        self._maybe("limits")
        if self.fail.get("limits") == "mismatch":
            return {"max_processes": bounds.max_processes + 1, "max_memory_bytes": 1}
        return {"max_processes": bounds.max_processes, "max_memory_bytes": bounds.max_memory_bytes}

    def execute(
        self, operation: str, payload: bytes, deadline: float, max_output_bytes: int
    ) -> bytes:
        self.calls.append(operation)
        self.deadlines.append(deadline)
        return b"ok"

    def cleanup(self, deadline: float) -> bool:
        self.calls.append("cleanup")
        self._maybe("cleanup")
        if self.fail.get("cleanup") == "late":
            self.clock.t = deadline + 1
            return True
        return self.fail.get("cleanup") != "false"

    def disarm_emergency_stop(self, token: str) -> bool:
        self.calls.append("disarm")
        self._maybe("disarm")
        return self.fail.get("disarm") != "false"


BOUNDS = e6._validate_bounds(
    {
        "case_id": "FC-01",
        "category": "fault_injection",
        "max_operations": 3,
        "max_processes": 64,
        "max_memory_bytes": 256 << 20,
        "max_input_bytes": 8,
        "max_output_bytes": 4096,
        "max_duration_s": 10.0,
        "cleanup_reserve_s": 2.0,
    }
)


def _run(adapter: Adapter, clock: Clock, body: Any = None) -> None:
    with e6.bounded_run(BOUNDS, adapter, clock) as run:
        if body is not None:
            body(run)


@pytest.mark.parametrize(
    ("fail", "error", "calls"),
    [
        # D65 (D64-04): an arm that raised may have armed: unknown, never plain
        ({"arm": "raise"}, e6.ProtectionStateUnknownError, ["arm", "cleanup"]),
        ({"arm": "empty"}, e6.BoundsError, ["arm", "cleanup"]),
        ({"limits": "raise"}, RuntimeError, ["arm", "limits", "cleanup", "disarm"]),
        ({"limits": "mismatch"}, e6.BoundsError, ["arm", "limits", "cleanup", "disarm"]),
        ({"cleanup": "false"}, e6.CleanupIncompleteError, ["arm", "limits", "cleanup"]),
        ({"cleanup": "raise"}, e6.CleanupIncompleteError, ["arm", "limits", "cleanup"]),
        ({"cleanup": "late"}, e6.CleanupIncompleteError, ["arm", "limits", "cleanup"]),
        (
            {"disarm": "false"},
            e6.ProtectionStateUnknownError,
            ["arm", "limits", "cleanup", "disarm"],
        ),
        (
            {"disarm": "raise"},
            e6.ProtectionStateUnknownError,
            ["arm", "limits", "cleanup", "disarm"],
        ),
    ],
)
def test_d62_05_every_lifecycle_branch(
    fail: dict[str, Any], error: type[BaseException], calls: list[str]
) -> None:
    """Protection first; clean-up after any partial failure; the protection
    is disarmed only after a verified clean-up within its deadline."""
    clock = Clock()
    adapter = Adapter(clock, **fail)
    with pytest.raises(error):
        _run(adapter, clock)
    assert adapter.calls == calls


def test_d62_05_a_body_failure_is_cleaned_up_and_re_raised() -> None:
    clock = Clock()
    adapter = Adapter(clock)

    def body(run: e6.BoundedRun) -> None:
        run.call("op")
        raise ValueError("synthetic body failure")

    with pytest.raises(ValueError, match="synthetic body failure"):
        _run(adapter, clock, body)
    assert adapter.calls == ["arm", "limits", "op", "cleanup", "disarm"]


def test_d62_05_the_bounds_apply_to_the_actual_calls() -> None:
    clock = Clock()
    adapter = Adapter(clock)

    def body(run: e6.BoundedRun) -> None:
        run.call("a")
        clock.t = 4.0
        run.call("b")
        with pytest.raises(e6.BoundExceededError):
            run.call("c", b"x" * 9)  # over the input bound: never sent

    _run(adapter, clock, body)
    assert adapter.calls == ["arm", "limits", "a", "b", "cleanup", "disarm"]
    # D65 (D64-04): one absolute deadline (the end less the clean-up reserve)
    assert adapter.deadlines == [8.0, 8.0]


# ---------------------------------------------------------------- D62-08 case, trace, run


def _case(case_id: str) -> cases.CaseDef:
    return next(c for c in cases.CASES if c.case_id == case_id)


ATTACHED: list[dict[str, Any]] = [
    {"kind": "register", "receipt_id": "r", "invocation": "inv-1", "boot_id": "boot-a"},
    {"kind": "state", "receipt_id": "r", "state": "ATTACHED", "basis": {"invocation": "inv-2"}},
]


def _signal_window(sender: str, *, sig: int = 9, run_id: str = "run-1") -> cases.TraceWindow:
    """D65 (D64-07): a complete window holding one stop signal to the
    workload's member 100, sent by thread 501 of process 500 (``sender``).
    D67 (D66-04): with the signal's code, generation type and result, the
    old Supervisor's exit before it and the member's exit after it."""
    return harness.stop_window(sender, sig=sig, run_id=run_id)


def _eval(
    case_id: str,
    *,
    traces: tuple[cases.TraceWindow, ...] = (),
    units: dict[str, str] | None = None,
    events: Any = None,
) -> e6.Verdict:
    # D65 (D64-07): original evidence only (before: supplied verdicts)
    x = cases.CaseExecution(
        "run-1", case_id, "r", "ATTACHED", traces=traces, unit_results=units or {}
    )
    return cases.evaluate_case(_case(case_id), x, ATTACHED if events is None else events)


def test_d62_08_sv02_needs_its_invocation_and_stop_sender_evidence() -> None:
    assert _eval("SV-02").result == e6.UNCONFIRMED  # PASS before D63
    assert cases.invocation_change(ATTACHED, "r") == ("inv-1", "inv-2")
    # D67 (D66-04, D55 7.3, E-5 crash case A): the harness only CAUSES the
    # old Supervisor's exit; systemd stops the workload. Before D67 this test
    # required the harness as the workload's stop sender, which was wrong.
    assert _eval("SV-02", traces=(_signal_window("systemd"),)).result == e6.PASS
    wrong = _eval("SV-02", traces=(_signal_window("harness"),))
    assert wrong.result == e6.FAIL  # sent by another than the expected sender
    same = [ATTACHED[0], {**ATTACHED[1], "basis": {"invocation": "inv-1"}}]
    assert _eval("SV-02", traces=(_signal_window("systemd"),), events=same).result == e6.FAIL


def test_d62_08_sv03_and_sv04_evidence() -> None:
    assert _eval("SV-03").result == e6.UNCONFIRMED
    assert _eval("SV-03", traces=(_signal_window("systemd"),)).result == e6.PASS
    assert _eval("SV-04").result == e6.UNCONFIRMED
    assert _eval("SV-04", units={"inv-1": "watchdog"}).result == e6.PASS
    assert _eval("SV-04", units={"inv-1": "signal"}).result == e6.FAIL


def test_d62_08_the_invocation_comes_from_the_record_or_not_at_all() -> None:
    no_later: list[dict[str, Any]] = [
        ATTACHED[0],
        {"kind": "state", "receipt_id": "r", "state": "ATTACHED"},
    ]
    assert cases.invocation_change(no_later, "r") is None


def test_d62_08_traces_are_required_by_the_spec(tmp_path: Path) -> None:
    # D65 (D64-07): through the one acceptance entry point (before: accept_run
    # over supplied verdicts)
    spec, evidence, _ = harness.synthetic_run(tmp_path / "a")
    assert cases.accept_e6(spec, evidence).result == e6.PASS
    no_trace = dataclasses.replace(evidence, traces=())
    assert cases.accept_e6(spec, no_trace).result != e6.PASS  # PASS before D63
    extra = harness.complete_window(spec.run_id, "r-extra", 1)
    more = dataclasses.replace(evidence, traces=(*evidence.traces, extra))
    assert cases.accept_e6(spec, more).result == e6.FAIL


def _collector(cpus: frozenset[int] = frozenset({0, 1})) -> TraceCollector:
    c = TraceCollector(expected_cpus=cpus, max_events=10, window=(0, 100))
    c.online_before = c.online_after = cpus
    c.stats = {cpu: CpuStats(0, 0, 0, 0) for cpu in cpus}
    return c


def test_d62_08_an_empty_cpu_set_is_never_complete() -> None:
    assert _collector(frozenset()).complete().result == e6.UNCONFIRMED  # PASS before D63
    assert _collector().complete().result == e6.PASS


@pytest.mark.parametrize("change", ["unexpected_cpu", "outside_window", "unconsumed", "no_window"])
def test_d62_08_every_event_and_entry_is_reconciled(change: str) -> None:
    c = _collector()
    if change == "unexpected_cpu":
        c.add(TraceEvent(7, 10, 1, "sched:sched_process_exit", {}))
    elif change == "outside_window":
        c.add(TraceEvent(0, 500, 1, "sched:sched_process_exit", {}))
        c.stats[0] = CpuStats(1, 0, 0, 1)
    elif change == "unconsumed":
        c.add(TraceEvent(0, 10, 1, "sched:sched_process_exit", {}))
        c.stats[0] = CpuStats(2, 0, 0, 1)  # one buffered entry never read
    else:
        c.window = (0, 0)
    assert c.complete().result == e6.UNCONFIRMED


def test_d62_08_a_reused_pid_is_a_new_identity() -> None:
    c = _collector()
    for ev in (
        TraceEvent(0, 10, 100, "sched:sched_process_exit", {}),  # the first 100 ends
        TraceEvent(0, 20, 101, "sched:sched_process_fork", {"parent_pid": 101, "child_pid": 100}),
    ):
        c.add(ev)
    start = {(100, 0), (101, 0)}
    created, exits, consistent = c.lifetimes(start)
    assert created == {(100, 20)}
    assert consistent
    verdict = e6.termination_from_trace(
        window_complete=True, members_at_start=start, created=created, exits=exits
    )
    assert verdict.result == e6.UNCONFIRMED  # PASS before D63: the old exit ended the new one


def test_d62_08_an_exit_without_a_live_identity_is_inconsistent() -> None:
    c = _collector()
    c.add(TraceEvent(0, 10, 100, "sched:sched_process_exit", {}))
    c.add(TraceEvent(0, 20, 100, "sched:sched_process_exit", {}))
    _, _, consistent = c.lifetimes({(100, 0)})
    assert not consistent
    assert (
        e6.termination_from_trace(
            window_complete=True,
            members_at_start={(100, 0)},
            created=set(),
            exits={(100, 0): 10},
            consistent=consistent,
        ).result
        == e6.UNCONFIRMED
    )


def test_d62_08_signal_events_stay_available_for_the_stop_sender() -> None:
    c = _collector()
    c.add(TraceEvent(0, 10, 1, "signal:signal_generate", {"sig": 9}))
    assert [e.fields["sig"] for e in c.signals()] == [9]
    assert "stop_sender" in _case("SV-02").evidence
    assert "stop_sender" in _case("SV-03").evidence


# ---------------------------------------------------------------- D62-09 NV-1 tuple


def _junit(tmp_path: Path) -> tuple[Path, str]:
    xml = tmp_path / "r.xml"
    xml.write_text(
        "<testsuites><testsuite>"
        '<testcase classname="tests.unit.test_a" name="t"/>'
        "</testsuite></testsuites>"
    )
    return xml, hashlib.sha256(xml.read_bytes()).hexdigest()


META = {"commit": "a" * 40, "selection": "sel", "environment_id": "env-1", "config_digest": "c1"}


@pytest.mark.parametrize(
    "change",
    [
        {"commit": "b" * 40},
        {"selection": "other"},
        {"environment_id": "env-2"},
        {"config_digest": "c2"},
    ],
)
def test_d62_09_an_approved_digest_never_moves_to_other_metadata(
    tmp_path: Path, change: dict[str, str]
) -> None:
    xml, digest = _junit(tmp_path)
    approved = {(digest, "a" * 40, "sel", "env-1", "c1")}
    assert nv1.authenticate(xml, **META, approved=approved) is not None
    assert nv1.authenticate(xml, **{**META, **change}, approved=approved) is None


def test_d62_09_another_or_unknown_environment_is_targeted(tmp_path: Path) -> None:
    xml, digest = _junit(tmp_path)
    evidence = nv1.authenticate(xml, **META, approved={(digest, "a" * 40, "sel", "env-1", "c1")})
    case = nv1.Case("tests/unit/test_a.py::t", "FAILED", "AREA_UNSAFE")
    for env, cfg in (("env-2", "c1"), (None, "c1"), ("env-1", "c2"), ("env-1", None)):
        out = nv1.decide(
            [case],
            evidence,
            current_commit="a" * 40,
            changed_paths=set(),
            environment_id=env,
            config_digest=cfg,
        )
        assert out[0].status == nv1.TARGETED
    same = nv1.decide(
        [case],
        evidence,
        current_commit="a" * 40,
        changed_paths=set(),
        environment_id="env-1",
        config_digest="c1",
    )
    assert same[0].status == nv1.REUSABLE


# ---------------------------------------------------------------- D62-10 preflight numbers


PF13 = {
    "timing_trials": 30,
    "approved_min_trials": 30,
    "max_q_ns": 300 * MS,
    "max_j_ns": 100 * MS,
    "max_l_ns": 200 * MS,
    "e_ns": 300 * MS,
}


@pytest.mark.parametrize(
    ("item", "facts", "result"),
    [
        ("PF-13", PF13, e6.PASS),
        ("PF-13", {**PF13, "max_q_ns": 2_000_000_000}, e6.FAIL),  # PASS before D63
        ("PF-13", {**PF13, "max_l_ns": 401 * MS}, e6.FAIL),  # 1 001 ms
        ("PF-13", {**PF13, "timing_trials": 29}, e6.FAIL),
        ("PF-13", {**PF13, "e_ns": -1}, e6.FAIL),
        ("PF-13", {**PF13, "max_j_ns": True}, e6.FAIL),
        ("PF-14", {"clock_conversion_bound_ns": -5}, e6.FAIL),  # PASS before D63
        ("PF-14", {"clock_conversion_bound_ns": 0}, e6.PASS),
        ("PF-15", {"fsync_p100_ns": -1, "fsync_samples": 10}, e6.FAIL),
        ("PF-15", {"fsync_p100_ns": 5, "fsync_samples": 0}, e6.FAIL),
        ("PF-09", {"vm_cpus": 0, "vm_memory_bytes": 1, "max_run_s": 1}, e6.FAIL),
        ("PF-09", {"vm_cpus": 2, "vm_memory_bytes": 1 << 30, "max_run_s": 600}, e6.PASS),
    ],
)
def test_d62_10_preflight_numbers_are_validated(
    item: str, facts: dict[str, Any], result: str
) -> None:
    assert e6.judge_preflight({item: facts})[item].result == result


# ---------------------------------------------------------------- Fake execution coverage


def _refused(call: Any) -> bool:
    try:
        call()
    except DsRefusedError:
        return True
    return False


def _stopping(w: World, receipt: str) -> str:
    """Overdue with an unreadable cgroup: the stop stays unconfirmed."""
    target = parent_name(ReceiptId(receipt))
    w.cg.fail_populated.add(target)
    w.boot.ms += 6_000
    w.ds.tick()
    return target


def test_fc06_release_and_new_work_are_refused_while_stopping(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt, _ = w.registered()
    _stopping(w, receipt)
    assert w.ds.view(ReceiptId(receipt)).state in (S.KILL_REQUESTED, S.KILL_UNCONFIRMED)
    # D65 (D64-07): the harness's observations, bound to record positions
    seq = len(w.ds.record_entries())
    release = cases.Probe("release", seq, "inv", _refused(lambda: w.ds.release(ReceiptId(receipt))))
    admission = harness.probe(w.ds, monitor=harness.monitored(w.ds))
    x = cases.CaseExecution(
        "run-1", "FC-06", receipt, "KILL_REQUESTED", probes=(release, admission)
    )
    verdict = cases.evaluate_case(_case("FC-06"), x, w.ds.record_entries())
    assert verdict.result == e6.PASS, verdict


def test_reserve_register_and_start_are_each_refused_while_unconfirmed(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt, _ = w.registered()
    # prepared BEFORE the stop: one reserved, one registered but not started
    pending = b.new_id(ReceiptId)
    w.ds.reserve(pending)
    waiting, _ = w.registered(stage="confirmed")
    _stopping(w, receipt)
    w.boot.ms += 3_000
    w.ds.tick()
    assert w.ds.view(ReceiptId(receipt)).state is S.KILL_UNCONFIRMED
    assert _refused(lambda: w.ds.reserve(b.new_id(ReceiptId)))
    reg = Registration(
        receipt_id=pending,
        attempt_id=b.new_id(AttemptId),
        container_id=container_id_of(pending),
        deadline_ms=5_000,
        grace_ms=1_000,
        p2_instance=b.new_id(BrokerInstanceId),
    )
    assert _refused(lambda: w.ds.register(reg))
    w.sandbox.start_created(ReceiptId(waiting))
    assert _refused(lambda: w.ds.started(ReceiptId(waiting), fake_pid(ReceiptId(waiting))))


def test_fc07_refusal_survives_a_unit_restart(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt, _ = w.registered()
    _stopping(w, receipt)
    w.boot.ms += 3_000
    w.ds.tick()
    assert w.ds.view(ReceiptId(receipt)).state is S.KILL_UNCONFIRMED
    w.ds.close()
    again = w.open(init=False, instance_id="ds-2")
    again.tick()
    probed = harness.probe(
        again, monitor=harness.monitored(again)
    )  # answered by the NEW invocation
    x = cases.CaseExecution("run-1", "FC-07", receipt, "KILL_UNCONFIRMED", probes=(probed,))
    verdict = cases.evaluate_case(_case("FC-07"), x, again.record_entries())
    assert verdict.result == e6.PASS, verdict


def test_fc05_recovery_needs_a_valid_confirmation(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt, _ = w.registered()
    target = _stopping(w, receipt)
    assert w.ds.view(ReceiptId(receipt)).state is not S.KILLED
    w.cg.fail_populated.discard(target)  # readable again
    w.ds.tick()
    w.ds.tick()
    assert w.ds.view(ReceiptId(receipt)).state is S.KILLED
    killed = next(e for e in w.ds.record_entries() if e.get("state") == "KILLED")
    assert killed["basis"]["confirmation_basis"] in cases.VALID_CONFIRMATIONS


def test_fc09_repeated_forks_are_never_confirmed_until_the_subtree_is_empty(
    tmp_path: Path,
) -> None:
    w = World(tmp_path / "ds")
    receipt, _ = w.registered()
    target = parent_name(ReceiptId(receipt))
    adapter = cases.FakeFaultAdapter(w.cg, w.sandbox)
    adapter.apply("fork_children", target)
    w.cg.fail_kill.add(target)  # the children survive the first kill
    w.boot.ms += 6_000
    w.ds.tick()
    probed = harness.probe(w.ds, monitor=harness.monitored(w.ds))
    w.cg.extra.setdefault(target, set()).add(9_303)  # and fork again
    w.ds.tick()
    assert w.ds.view(ReceiptId(receipt)).state is not S.KILLED
    w.cg.fail_kill.clear()
    w.ds.tick()
    w.ds.tick()
    assert w.ds.view(ReceiptId(receipt)).state is S.KILLED
    x = cases.CaseExecution(
        "run-1", "FC-09", receipt, "ATTACHED", probes=(probed,), kills=harness.kills_of(w.cg)
    )
    verdict = cases.evaluate_case(_case("FC-09"), x, w.ds.record_entries())
    assert verdict.result == e6.PASS, verdict


def _p1_of_another_execution(tmp_path: Path) -> dict[str, cases.P1Outcome]:
    """P1 after a stop it cannot confirm (the product path of
    test_wp2_04_p5 item 4), in a SEPARATE fake execution."""
    st, broker = sw.setup(tmp_path)
    try:  # D78 (D77-02): P1's journal and the broker are closed on every path
        attempt = sw.consumed(st, program="hang")
        with pytest.raises(SandboxUnavailableError):
            sw.run_with(st, broker, attempt, stopped=lambda: True)
        return harness.p1_outcomes(st, [attempt.attempt_id])
    finally:
        broker.close()
        st.close()


def test_fc08_p1_evidence_of_another_execution_is_never_bound(tmp_path: Path) -> None:
    """D65 (D64-07): before, P1 and DS evidence of two separate executions
    made FC-08 PASS. P1's outcome is now bound to the DS registration's own
    attempt; the integrated execution is in test_d65_corrections_b."""
    w = World(tmp_path / "ds")
    receipt, _ = w.registered(stage="confirmed")  # CONFIRMED: created, not started
    cases.FakeFaultAdapter(w.cg, w.sandbox).apply("remove_parent", parent_name(ReceiptId(receipt)))
    w.boot.ms += 6_000
    w.ds.tick()
    probed = harness.probe(w.ds, monitor=harness.monitored(w.ds))
    events = w.ds.record_entries()
    (tmp_path / "p1").mkdir()
    p1 = _p1_of_another_execution(tmp_path / "p1")
    assert {o.attempt_state for o in p1.values()} == {"OUTCOME_UNKNOWN"}
    x = cases.CaseExecution("run-1", "FC-08", receipt, "CONFIRMED", probes=(probed,), p1=p1)
    verdict = cases.evaluate_case(_case("FC-08"), x, events)
    assert verdict.result == e6.UNCONFIRMED
    assert any("p1_outcome_unknown" in r for r in verdict.reasons)


def test_the_fault_is_restored_even_when_the_check_fails(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt, _ = w.registered()
    target = parent_name(ReceiptId(receipt))
    adapter = cases.FakeFaultAdapter(w.cg, w.sandbox)

    def failing_check() -> None:
        try:
            adapter.apply("make_unreadable", target)
            raise AssertionError("synthetic: the check failed")
        finally:
            adapter.restore("make_unreadable", target)

    with pytest.raises(AssertionError):
        failing_check()
    assert target not in w.cg.fail_populated
