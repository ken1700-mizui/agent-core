"""D65 (D64-07): the FAKE harness side of E-6 -- the original observations a
harness makes (admission probes, observed kills, P1's journal) and one
complete synthetic run for the acceptance entry point.

Synthetic only (category B/A of the D65 report): the supervisor logic is
real, the cgroups, sandbox, clocks and trace events are fakes. A real
harness needs the E-6 VM adapters, which do not exist.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.sandbox import SandboxState
from agent_core.types.supervisor import Registration, parent_name
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor.diagnostic import DiagnosticWriter
from agent_core_supervisor.supervisor import DsRefusedError, Supervisor
from support import builders as b
from support import e6_evidence as e6
from support import supervisor_world as dsw
from support.e6_cases import CaseExecution, P1Outcome, Probe, RunEvidence, TraceWindow
from support.e6_spec_fixture import good_facts, spec_doc
from support.e6_trace import KERNEL_SOURCE_SIGNAL_RESULTS, CpuStats, TraceCollector, TraceEvent

MS = 1_000_000


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


def probe(ds: Supervisor, operation: str = "reserve") -> Probe:
    """One admission attempt, as the harness observes it (a fresh receipt),
    with the record position it was made at."""
    refused = False
    try:
        ds.reserve(b.new_id(ReceiptId))
    except DsRefusedError:
        refused = True
    return Probe(operation, len(ds.record_entries()), str(ds._invocation), refused)


def kills_of(cg: Any) -> tuple[str, ...]:
    """The targets the fake cgroups saw killed (what an adapter observes)."""
    return tuple(target for target, _ in cg.checked_kills)


def p1_outcomes(st: Any, attempt_ids: list[AttemptId]) -> dict[str, P1Outcome]:
    """What P1's own journal holds for each attempt (read, never claimed)."""
    from support import ledger_world as lw

    found: dict[str, P1Outcome] = {}
    for attempt_id in attempt_ids:
        attempt = st.sm.state.attempts[attempt_id]
        reservation = st.journal.reservation(lw.rsv(attempt))
        found[str(attempt_id)] = P1Outcome(
            str(attempt_id),
            attempt.state.value,
            None if reservation is None else reservation.state.value,
        )
    return found


@dataclass
class SyntheticRun:
    where: Path
    sandbox: FakeSandbox = field(default_factory=FakeSandbox)
    boot: Boot = field(default_factory=Boot)
    attempts: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.cg = dsw.ParentCgroups(self.sandbox)
        self._n = 0
        self.ds = dsw.supervisor(
            self.where,
            self.cg,
            boot=self.boot,
            layout="a1-parent",
            invocation="inv-1",
            stamp=self.stamp,
        )

    def stamp(self) -> int:
        """The supervisor's stamp and boot clock are one clock (production)."""
        self._n += 1
        return self.boot.ms * MS + self._n * 1_000

    @property
    def path(self) -> Path:
        return self.where / "deadline-supervisor.log"

    def register(self, *, start: bool) -> str:
        receipt = b.new_id(ReceiptId)
        attempt = b.new_id(AttemptId)
        self.attempts[str(receipt)] = str(attempt)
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
        self.ds.confirm_start(receipt)
        if start:
            self.sandbox.start_created(receipt)
            self.ds.started(receipt, fake_pid(receipt))
        return str(receipt)


def complete_window(run_id: str, receipt: str, cgroup_id: int) -> TraceWindow:
    """A complete synthetic trace window of one receipt: one CPU, no event."""
    collector = TraceCollector(expected_cpus=frozenset({0}), max_events=16, window=(0, 10**18))
    collector.online_before = collector.online_after = frozenset({0})
    collector.stats = {0: CpuStats(0, 0, 0, 0)}
    return TraceWindow(
        f"w-{receipt}",
        run_id,
        receipt,
        "boot-a",
        cgroup_id,
        collector,
        frozenset(),
        {},
        {},
    )


def synthetic_run(
    where: Path, *, change_doc: Any = None
) -> tuple[e6.RunSpec, RunEvidence, SyntheticRun]:
    """One complete synthetic E-6 run: a deadline stop (J-01) and a closure
    (C-01), both released, under a diagnostic collection of their removals,
    with a trace window, qualification facts and an approved specification
    (approved HERE, for the test only -- never in ``e6_approved_runs``)."""
    run = SyntheticRun(where)
    record_id = str(run.ds.record_id)
    writer = DiagnosticWriter(run.path, dsw.DS_KEY, record_id, start_thread=False)
    run.ds.attach_diagnostic(writer)
    stop = run.register(start=True)
    closure = run.register(start=False)
    # the approved inventory: every removal operation the run must show --
    # the stopped target's parent removed once closed, then each release
    required: list[dict[str, Any]] = [
        {
            "kind": "removal",
            "target": parent_name(ReceiptId(r)),
            "episode": r,
            "site": site,
            "fields": ["result", "start_ns", "return_ns"],
        }
        for r, site in ((stop, "closed_target"), (stop, "release"), (closure, "release"))
    ]
    doc = spec_doc(
        cases={
            "J-01": dict(spec_doc()["cases"]["FC-01"], category="non_destructive"),
            "C-01": dict(spec_doc()["cases"]["FC-01"], category="non_destructive"),
        },
        manifest={
            "record_id": record_id,
            "receipts": {
                stop: {
                    "attempt_id": run.attempts[stop],
                    "case_id": "J-01",
                    "expect": "deadline_stop",
                },
                closure: {
                    "attempt_id": run.attempts[closure],
                    "case_id": "C-01",
                    "expect": "closure",
                },
            },
        },
        diag_required=required,
        traces_required=[f"w-{stop}"],
    )
    if change_doc is not None:
        change_doc(doc)
    from agent_core_supervisor.diagnostic import RequiredObservation

    writer.begin(
        doc["diag_scope"],
        [RequiredObservation(**{**r, "fields": tuple(r.get("fields", ()))}) for r in required],
        run_id=doc["run_id"],
    )
    run.boot.ms += 6_000  # the deadline of both
    run.ds.tick()
    run.boot.ms += 100
    run.ds.tick()
    run.sandbox.containers[ReceiptId(stop)].state = SandboxState.STOPPED
    run.ds.release(ReceiptId(stop))
    run.ds.release(ReceiptId(closure))
    writer.seal(doc["diag_scope"])
    writer.run_pending()
    writer.close(1.0)
    cg_ino = next(
        e["cg_ino"]
        for e in run.ds.record_entries()
        if e.get("receipt_id") == stop and "cg_ino" in e
    )
    run.ds.close()
    spec = e6.load_run_spec(
        doc, execution_sha=doc["execution_sha"], approved=frozenset({e6.spec_digest(doc)})
    )
    executions = (
        CaseExecution(doc["run_id"], "J-01", stop, "ATTACHED"),
        CaseExecution(doc["run_id"], "C-01", closure, "CONFIRMED"),
    )
    evidence = RunEvidence(
        run.path,
        dsw.DS_KEY,
        good_facts(doc),
        executions,
        (complete_window(doc["run_id"], stop, int(cg_ino)),),
    )
    return spec, evidence, run


def stop_window(
    sender: str,
    *,
    sig: int = 9,
    run_id: str = "run-1",
    receipt: str = "r",
    boot_id: str = "boot-a",
    cgroup_id: int = 7,
    pid: int = 100,
    fields: dict[str, Any] | None = None,
    who: dict[str, e6.Identity] | None = None,
    supervisor_exit_ns: int | None = 5,
    signal_ns: int = 10,
    member_exit_ns: int | None = 20,
    results: Any = KERNEL_SOURCE_SIGNAL_RESULTS,
) -> TraceWindow:
    """D66-04: a complete synthetic window of a stop as SV-02/03 require it.

    The old Supervisor (process 200) exits at ``supervisor_exit_ns``; thread
    501 of process 500 (``sender``) sends ``sig`` to the workload's member
    ``pid`` at ``signal_ns`` with its code, generation type and result; the
    member exits at ``member_exit_ns``. The result mapping is GIVEN
    (``results``), as the environment qualification would."""
    collector = TraceCollector(expected_cpus=frozenset({0}), max_events=10, window=(0, 100))
    collector.online_before = collector.online_after = frozenset({0})
    collector.signal_results = dict(results)
    collector.note_tgid(501, 500)
    if supervisor_exit_ns is not None:
        collector.add(TraceEvent(0, supervisor_exit_ns, 200, "sched:sched_process_exit", {}))
    signal = {"sig": sig, "pid": pid, "code": 0, "grp": 1, "res": 0, **(fields or {})}
    collector.add(TraceEvent(0, signal_ns, 501, "signal:signal_generate", signal))
    if member_exit_ns is not None:
        collector.add(TraceEvent(0, member_exit_ns, 100, "sched:sched_process_exit", {}))
    n = len(collector.events)
    collector.stats = {0: CpuStats(n, 0, 0, n)}
    known = who if who is not None else {sender: e6.Identity(500, 1)}
    return TraceWindow(
        "w1",
        run_id,
        receipt,
        boot_id,
        cgroup_id,
        collector,
        frozenset({(100, 0)}),
        known,
        known,
        supervisor_members=frozenset({(200, 0)}),
    )


def population_doc(
    *,
    stop: str,
    closure: str,
    refused_slot: str,
    admitted_slot: str,
    attempts: dict[str, str],
) -> dict[str, Any]:
    """D68: the approved population of ``population_run``: two fixed
    instances (J-01, C-01), a conditional refused probe slot during the stop
    and a conditional admitted reservation slot after confirmation (both on
    J-01's instance), and one receipt-independent instance (ISO-NNP)."""
    probe: dict[str, Any] = {
        "instance_id": "i-j01",
        "operation": "reserve",
        "mode": "conditional",
        "required_evidence": ["record_positions"],
    }
    return {
        "instances": [
            {
                "instance_id": "i-j01",
                "case_id": "J-01",
                "category": "fixed",
                "receipts": [stop],
                "max_allocations": 2,
            },
            {
                "instance_id": "i-c01",
                "case_id": "C-01",
                "category": "fixed",
                "receipts": [closure],
                "max_allocations": 0,
            },
            {"instance_id": "i-iso-nnp", "case_id": "ISO-NNP", "category": "independent"},
        ],
        "allocations": [
            {
                **probe,
                "slot_id": "s-refused",
                "bind": {"receipt_id": refused_slot},
                "phase": "during_stop",
                "expect": "refused",
                "side_effects": "none",
                "population_expect": None,
                "cleanup": "none",
            },
            {
                **probe,
                "slot_id": "s-admitted",
                "bind": {"receipt_id": admitted_slot},
                "phase": "after_confirmation",
                "expect": "admitted",
                "side_effects": "reservation",
                "population_expect": "reservation_only",
                "cleanup": "reservation_end",
            },
        ],
    }


def run_bounds_doc(**kw: Any) -> dict[str, Any]:
    """D68-A3: SYNTHETIC run bounds (explicitly synthetic numbers)."""
    final = {k: v for k, v in spec_doc()["cases"]["FC-01"].items()}
    final["category"] = "non_destructive"
    return {
        "total_s": 600.0,
        "preparation_s": 10.0,
        "external_protection": "required",
        "finalization": final,
        **kw,
    }


def _attempt_probe(ds: Supervisor, slot: str) -> tuple[bool, int, int]:
    before = len(ds.record_entries())
    try:
        ds.reserve(ReceiptId(slot))
        refused = False
    except DsRefusedError:
        refused = True
    return refused, before, len(ds.record_entries())


def population_run(
    where: Path, *, change_doc: Any = None
) -> tuple[e6.RunSpec, RunEvidence, SyntheticRun]:
    """D68: one complete synthetic run of the three-category population
    over the real supervisor (fake cgroups): the J-01 stop with a probe
    REFUSED during it, the C-01 closure, a probe ADMITTED after the stop was
    confirmed (its reservation then released), and an ISO-NNP judged case."""
    from support.e6_cases import AllocationObservation
    from support.e6_independent import IndependentExecution

    run = SyntheticRun(where)
    record_id = str(run.ds.record_id)
    writer = DiagnosticWriter(run.path, dsw.DS_KEY, record_id, start_thread=False)
    run.ds.attach_diagnostic(writer)
    stop = run.register(start=True)
    closure = run.register(start=False)
    refused_slot, admitted_slot = str(b.new_id(ReceiptId)), str(b.new_id(ReceiptId))
    required: list[dict[str, Any]] = [
        {
            "kind": "removal",
            "target": parent_name(ReceiptId(r)),
            "episode": r,
            "site": site,
            "fields": ["result", "start_ns", "return_ns"],
        }
        for r, site in (
            (stop, "closed_target"),
            (stop, "release"),
            (closure, "release"),
            (closure, "closed_target"),
            (admitted_slot, "window_passed"),
        )
    ]
    bounds = dict(spec_doc()["cases"]["FC-01"], category="non_destructive")
    doc = spec_doc(
        cases={"J-01": bounds, "C-01": bounds, "ISO-NNP": bounds},
        manifest={
            "record_id": record_id,
            "receipts": {
                stop: {
                    "attempt_id": run.attempts[stop],
                    "case_id": "J-01",
                    "expect": "deadline_stop",
                },
                closure: {
                    "attempt_id": run.attempts[closure],
                    "case_id": "C-01",
                    "expect": "closure",
                },
            },
        },
        diag_required=required,
        traces_required=[f"w-{stop}"],
        population=population_doc(
            stop=stop,
            closure=closure,
            refused_slot=refused_slot,
            admitted_slot=admitted_slot,
            attempts=run.attempts,
        ),
        run_bounds=run_bounds_doc(),
    )
    if change_doc is not None:
        change_doc(doc)
    from agent_core_supervisor.diagnostic import RequiredObservation

    writer.begin(
        doc["diag_scope"],
        [RequiredObservation(**{**r, "fields": tuple(r.get("fields", ()))}) for r in required],
        run_id=doc["run_id"],
    )
    run.boot.ms += 6_000
    run.ds.tick()
    refused, r_before, r_after = _attempt_probe(run.ds, refused_slot)  # during the stop
    run.boot.ms += 100
    run.ds.tick()
    run.sandbox.containers[ReceiptId(stop)].state = SandboxState.STOPPED
    run.ds.release(ReceiptId(stop))
    run.ds.release(ReceiptId(closure))
    admitted, a_before, a_after = _attempt_probe(run.ds, admitted_slot)  # after confirmation
    run.boot.ms += 60_000  # its start window passes: the supervisor ends the reservation
    run.ds.tick()
    writer.seal(doc["diag_scope"])
    writer.run_pending()
    writer.close(1.0)
    cg_ino = next(
        e["cg_ino"]
        for e in run.ds.record_entries()
        if e.get("receipt_id") == stop and "cg_ino" in e
    )
    run.ds.close()
    spec = e6.load_run_spec(
        doc, execution_sha=doc["execution_sha"], approved=frozenset({e6.spec_digest(doc)})
    )
    run_id = doc["run_id"]
    evidence = RunEvidence(
        run.path,
        dsw.DS_KEY,
        good_facts(doc),
        (
            CaseExecution(run_id, "J-01", stop, "ATTACHED", instance_id="i-j01"),
            CaseExecution(run_id, "C-01", closure, "CONFIRMED", instance_id="i-c01"),
        ),
        (complete_window(run_id, stop, int(cg_ino)),),
        allocations=(
            AllocationObservation(
                run_id, "s-refused", "reserve", "during_stop", refused, r_before, r_after
            ),
            AllocationObservation(
                run_id, "s-admitted", "reserve", "after_confirmation", admitted, a_before, a_after
            ),
        ),
        independents=(IndependentExecution(run_id, "i-iso-nnp", "ISO-NNP", {"NoNewPrivs": "1"}),),
    )
    return spec, evidence, run
