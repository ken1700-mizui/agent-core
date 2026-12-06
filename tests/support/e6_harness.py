"""D65 (D64-07): the FAKE harness side of E-6 -- the original observations a
harness makes (admission probes, observed kills, P1's journal) and one
complete synthetic run for the acceptance entry point.

Synthetic only (category B/A of the D65 report): the supervisor logic is
real, the cgroups, sandbox, clocks and trace events are fakes. A real
harness needs the E-6 VM adapters, which do not exist.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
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
from support.e6_observations import (
    CollectorTrust,
    DispatchAuthorization,
    DispatchMonitor,
    Observation,
    TrustedCollector,
    digest,
)
from support.e6_spec_fixture import good_facts, good_ledger, spec_doc
from support.e6_trace import KERNEL_SOURCE_SIGNAL_RESULTS, CpuStats, TraceCollector, TraceEvent

MS = 1_000_000


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


_PROBES = iter(range(1, 1 << 30))


class UnmonitoredDispatchError(Exception):
    """D76 (D75-C 01d): a fixture dispatch without a controlled boundary."""


def probe(ds: Supervisor, operation: str = "reserve", monitor: Any = None) -> Probe:
    """One admission attempt, as the harness observes it (a fresh receipt),
    with the record position it was made at. D74 (D73-01): through a
    controlled boundary, explicitly authorized for one reservation. D76
    (D75-C 01d): there is no unmonitored path -- without the world's
    boundary the probe is never made."""
    if monitor is None or "reserve" not in monitor.operations:
        raise UnmonitoredDispatchError("a probe is made only through the world's boundary")
    refused = False
    auth = DispatchAuthorization(f"probe-{next(_PROBES)}", "reserve", ("reserve",))
    try:
        with monitor.authorized(auth):
            ds.reserve(b.new_id(ReceiptId))
    except DsRefusedError:
        refused = True
    return Probe(operation, len(ds.record_entries()), str(ds._invocation), refused)


def monitored(ds: Supervisor) -> DispatchMonitor:
    """D76 (D75-C 01d): the controlled boundary of a bare supervisor world
    (its reservation), installed once; every later reservation in that world
    then needs an explicit authorization."""
    found: DispatchMonitor | None = getattr(ds, "_e6_boundary", None)
    if found is None:
        found = DispatchMonitor()
        found.install(ds, "reserve", "reserve", target_of=_first)
        ds._e6_boundary = found  # type: ignore[attr-defined]
    return found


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
        # D72 (D71-02): the controlled dispatch boundaries of this run, set
        # up once by the trusted side: a supervisor reservation, and a
        # sandbox container creation (which reserves first)
        self.monitor = DispatchMonitor()
        self.monitor.install(self.ds, "reserve", "reserve", target_of=_first)
        self.monitor.install(self.sandbox, "create", "sandbox_run", target_of=_first)
        # D74 (D73-01): a sandbox run reserves first -- explicitly, in order
        self.monitor.define_plan("sandbox_run", ("reserve", "sandbox_run"))

    def stamp(self) -> int:
        """The supervisor's stamp and boot clock are one clock (production)."""
        self._n += 1
        return self.boot.ms * MS + self._n * 1_000

    @property
    def path(self) -> Path:
        return self.where / "deadline-supervisor.log"

    @contextmanager
    def setup(self) -> Iterator[DispatchAuthorization]:
        """D76 (D75-C 01d): the fixture's own setup dispatch, authorized
        EXPLICITLY by the trusted side for one sandbox run (never implied
        by an absent authorization)."""
        auth = DispatchAuthorization(
            f"setup-{next(_PROBES)}", "sandbox_run", ("reserve", "sandbox_run")
        )
        with self.monitor.authorized(auth):
            yield auth

    def register(self, *, start: bool, attempt_id: str | None = None) -> str:
        """One registration through the boundary: under the authorization
        that is open (a collected operation's or ``setup()``'s), refused at
        the boundary otherwise."""
        return self._register(start=start, attempt_id=attempt_id)

    def _register(self, *, start: bool, attempt_id: str | None) -> str:
        receipt = b.new_id(ReceiptId)
        attempt = AttemptId(attempt_id) if attempt_id is not None else b.new_id(AttemptId)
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
    with run.setup():
        stop = run.register(start=True)
    with run.setup():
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
        preflight_ledger=good_ledger(),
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


# D70: the SYNTHETIC trust source of the synthetic runs' collector (a test
# key: never a real collector's, which only the trusted launcher would hold)
# D72 (D71-01): the authority-approved collection session of the synthetic runs
SYNTHETIC_SESSION = "session-synthetic-1"
SYNTHETIC_TRUST = CollectorTrust(
    "collector-synthetic", b"synthetic-collector-key-d70", "synthetic", SYNTHETIC_SESSION
)


def collector(
    spec: e6.RunSpec, clock: Any, trust: CollectorTrust = SYNTHETIC_TRUST
) -> TrustedCollector:
    """The synthetic trusted collector of one approved run."""
    from support.e6_cases import binding_of

    return TrustedCollector(trust, binding_of(spec), clock)


def _first(*args: Any, **kwargs: Any) -> str | None:
    return str(args[0]) if args else None


def _attempt_probe(
    col: TrustedCollector, run: SyntheticRun, slot: str, slot_id: str, spec: e6.RunSpec
) -> Observation:
    """One probe, observed by the collection path itself around the actual
    call (never built from the approved slot's labels)."""

    ds = run.ds

    def reserve() -> dict[str, Any]:
        ds.reserve(ReceiptId(slot))
        return {
            "receipt": slot,
            "episode": slot,
            "side_effects": ["reservation"],
            "evidence": ["record_positions"],
        }

    from support.e6_cases import slot_authorization

    return col.call(
        authorization=slot_authorization(
            spec, slot_id, invocation_id=f"inv-{slot_id}", monitor=run.monitor,
            events=ds.record_entries, target=slot,
        ),
        instance_id="i-j01",
        slot_id=slot_id,
        monitor=run.monitor,
        record_len=lambda: len(ds.record_entries()),
        action=reserve,
        refusals=(DsRefusedError,),
    )  # fmt: skip


def observe_independent(col: TrustedCollector, ix: Any, *, complete: bool = True) -> None:
    """The collection path's observation of one receipt-independent
    execution (and, for CPU evidence, of each trial as its own measurement)."""
    for t in getattr(ix.evidence, "trials", ()) or ():
        col.observe(
            "cpu_trial",
            invocation_id=t.measurement_id,
            status="completed",
            instance_id=ix.instance_id,
            payload={"trial_digest": digest(t)},
        )
    col.observe(
        "independent",
        invocation_id=f"inv-{ix.instance_id}",
        status="completed",
        instance_id=ix.instance_id,
        payload={
            "case_id": ix.case_id,
            "evidence_digest": digest(ix.evidence),
            "complete": complete,
            # D72 (D71-07): a diagnostic collection's authenticated content,
            # bound when the collection is complete (None before)
            **(
                {"content_digest": ix.evidence.content_identity()}
                if callable(getattr(ix.evidence, "content_identity", None))
                else {}
            ),
        },
    )


FC08_SLOT_EVIDENCE = ["p1_outcome_unknown", "basis"]


def dynamic_population(attempts: list[str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """D70: one FC-08 dynamic instance with one mandatory attempt-bound
    ``sandbox_run`` slot per approved attempt (each creates ONE receipt
    that needs its own case judgment)."""
    instance = {
        "instance_id": "i-fc08",
        "case_id": "FC-08",
        "category": "dynamic",
        "max_allocations": len(attempts),
    }
    slots = [
        {
            "slot_id": f"s-fc08-{k}",
            "instance_id": "i-fc08",
            "bind": {"attempt_id": attempt},
            "operation": "sandbox_run",
            "phase": "execution",
            "expect": "admitted",
            "mode": "mandatory",
            "side_effects": "receipt",
            "population_expect": "fault_case",
            "cleanup": "cost_retained",
            "required_evidence": list(FC08_SLOT_EVIDENCE),
        }
        for k, attempt in enumerate(attempts)
    ]
    return instance, slots


def _fc08_executions(
    run: SyntheticRun,
    col: TrustedCollector,
    spec: e6.RunSpec,
    attempts: list[str],
) -> list[tuple[str, CaseExecution]]:
    """The FC-08 operations of ``population_run`` (see there). D74
    (D73-01): each is dispatched only as its APPROVED slot authorizes."""
    from support.e6_cases import FakeFaultAdapter, slot_authorization

    made: list[tuple[str, str]] = []
    for k, attempt in enumerate(attempts):
        holder: dict[str, str] = {}

        def sandbox_run(attempt: str = attempt, holder: dict[str, str] = holder) -> dict[str, Any]:
            receipt = run.register(start=False, attempt_id=attempt)
            holder["receipt"] = receipt
            return {
                "receipt": receipt,
                "episode": receipt,
                "side_effects": ["reservation", "receipt"],
                "evidence": ["record_positions"],
            }

        col.call(
            authorization=slot_authorization(
                spec, f"s-fc08-{k}", invocation_id=f"inv-s-fc08-{k}", monitor=run.monitor,
                events=run.ds.record_entries,
            ),
            instance_id="i-fc08",
            slot_id=f"s-fc08-{k}",
            monitor=run.monitor,
            record_len=lambda: len(run.ds.record_entries()),
            action=sandbox_run,
            refusals=(DsRefusedError,),
        )  # fmt: skip
        if "receipt" in holder:  # refused at the boundary: nothing was created
            made.append((attempt, holder["receipt"]))
    if not made:
        return []
    for _, receipt in made:
        FakeFaultAdapter(run.cg, run.sandbox).apply(
            "remove_parent", parent_name(ReceiptId(receipt))
        )
    run.boot.ms += 6_000
    run.ds.tick()
    probed = probe(run.ds, monitor=run.monitor)
    out: list[tuple[str, CaseExecution]] = []
    for k, (attempt, receipt) in enumerate(made):
        col.observe(
            "cleanup",
            invocation_id=f"inv-s-fc08-{k}-cleanup",
            status="completed",
            instance_id="i-fc08",
            slot_id=f"s-fc08-{k}",
            record_before=len(run.ds.record_entries()),
            record_after=len(run.ds.record_entries()),
            payload={"cleanup": "cost_retained", "receipt": receipt},
        )
        out.append(
            (
                attempt,
                CaseExecution(
                    spec.run_id,
                    "FC-08",
                    receipt,
                    "CONFIRMED",
                    probes=(probed,),
                    p1={attempt: P1Outcome(attempt, "OUTCOME_UNKNOWN", "UNKNOWN")},
                    instance_id="i-fc08",
                ),
            )
        )
    return out


@dataclass
class SyntheticP1:
    """D72 (D71-06): P1's OWN journal for the synthetic FC-08 attempts: each
    attempt is consumed through the real ledger path and then recovered by
    the product (its outcome not proven): OUTCOME_UNKNOWN, the cost
    reservation UNKNOWN. Nothing is claimed; the journal is read back."""

    st: Any
    attempts: list[str]

    @classmethod
    def make(cls, where: Path, n: int) -> SyntheticP1:
        from support import ledger_world as lw

        where.mkdir(parents=True, exist_ok=True)
        st = lw.setup(where)
        try:
            return cls(st, cls._attempts(st, n))
        except BaseException as exc:  # D78 (D77-02): the world is closed, then re-raised
            lw.close_on_failure(exc, st.close)
            raise

    @staticmethod
    def _attempts(st: Any, n: int) -> list[str]:
        from agent_core.runtime import recovery as rc
        from support import ledger_world as lw

        made: list[str] = []
        for _ in range(n):
            step = lw.step_in(st)
            lw.caps(st, lw.scopes_of(st.sm, step))
            attempt = lw.consume(st, lw.issued(st, step))
            run_id = st.sm.state.steps[attempt.step_id].run_id
            deps = rc.RecoveryDeps(
                sm=st.sm,
                ledger=st.journal,
                owner=st.owner,
                clock=st.clock,
                report_key=st.keys.permit,
                journal=st.journal,
            )
            rc.recover(
                deps,
                deadlines=rc.RecoveryDeadlines(recovering_ms=60_000, cancelling_ms=60_000),
                run_ids=(run_id,),
            )
            made.append(str(attempt.attempt_id))
        return made

    def close(self) -> None:
        """D76: the world's journal connection is closed when the world is
        done (Python 3.13 reported the connections these worlds left open
        as ResourceWarning); a snapshot reads the file on its own."""
        self.st.close()

    def __enter__(self) -> SyntheticP1:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def tenant_id(self) -> str:
        return str(b.TENANT)

    def snapshot(self, dest: Path) -> Any:
        from support.e6_p1_journal import take_snapshot

        return take_snapshot(self.st.path, dest, self.tenant_id)


def _p1_readings(
    col: TrustedCollector, p1: SyntheticP1 | None, fc08: list[Any], where: Path
) -> tuple[Any, ...]:
    """D72 (D71-06): the FINAL reading of P1's journal: one read-only
    snapshot, and each attempt's reading read back from it."""
    if p1 is None or not fc08:
        return ()
    from support.e6_p1_journal import reading_of, reconstruct

    snap = p1.snapshot(where.parent / f"{where.name}-p1-final.db")
    for attempt, _ in fc08:
        col.observe(
            "p1_outcome",
            invocation_id=f"inv-journal-{attempt}",
            status="completed",
            payload=reading_of(reconstruct(snap, attempt), final=True),
        )
    return (snap,)


def population_run(
    where: Path,
    *,
    change_doc: Any = None,
    observe: Any = None,
    dynamic: int = 0,
) -> tuple[e6.RunSpec, RunEvidence, SyntheticRun]:
    """D68: one complete synthetic run of the three-category population
    over the real supervisor (fake cgroups): the J-01 stop with a probe
    REFUSED during it, the C-01 closure, a probe ADMITTED after the stop was
    confirmed (its reservation then released), and an ISO-NNP judged case.

    D70: every observation is the synthetic trusted collector's. With
    ``dynamic`` = N, an FC-08 dynamic instance with N approved attempts is
    added (mixed fixed and dynamic): each ``sandbox_run`` creates a CONFIRMED
    receipt whose parent the fake fault adapter removes; the supervisor
    cannot confirm the stop (KILL_UNCONFIRMED); the collector reads P1's
    outcome (synthetic: OUTCOME_UNKNOWN with the cost UNKNOWN) and each
    receipt is executed once."""
    run = SyntheticRun(where)
    held: dict[str, Any] = {}
    try:
        return _population_run(
            run, held, where, change_doc=change_doc, observe=observe, dynamic=dynamic
        )
    except BaseException as exc:  # D78 (D77-02): released, then re-raised
        _release(exc, run, held)
        raise


def _release(failure: BaseException, run: SyntheticRun, held: dict[str, Any]) -> None:
    """D78 (D77-02): an exceptional or early-return path of a synthetic run
    releases what the run opened -- P1's journal connection, the diagnostic
    writer, the supervisor's record -- keeping the original failure."""
    closers: list[Any] = []
    if held.get("p1") is not None:
        closers.append(held["p1"].close)
    if held.get("writer") is not None:
        closers.append(lambda: held["writer"].close(1.0))
    closers.append(run.ds.close)
    from support import ledger_world as lw

    lw.close_on_failure(failure, *closers)


def _population_run(
    run: SyntheticRun,
    held: dict[str, Any],
    where: Path,
    *,
    change_doc: Any,
    observe: Any,
    dynamic: int,
) -> tuple[e6.RunSpec, RunEvidence, SyntheticRun]:
    from support.e6_independent import IndependentExecution

    record_id = str(run.ds.record_id)
    writer = DiagnosticWriter(run.path, dsw.DS_KEY, record_id, start_thread=False)
    held["writer"] = writer
    run.ds.attach_diagnostic(writer)
    with run.setup():
        stop = run.register(start=True)
    with run.setup():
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
    p1 = SyntheticP1.make(where.parent / f"{where.name}-p1", dynamic) if dynamic else None
    held["p1"] = p1
    fc08_attempts = list(p1.attempts) if p1 is not None else []
    doc_cases: dict[str, Any] = {"J-01": bounds, "C-01": bounds, "ISO-NNP": bounds}
    if dynamic:
        doc_cases["FC-08"] = dict(spec_doc()["cases"]["FC-01"])
    doc = spec_doc(
        cases=doc_cases,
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
    if dynamic:
        instance, slots = dynamic_population(fc08_attempts)
        doc["population"]["instances"].append(instance)
        doc["population"]["allocations"].extend(slots)
    if change_doc is not None:
        change_doc(doc)
    spec = e6.load_run_spec(
        doc, execution_sha=doc["execution_sha"], approved=frozenset({e6.spec_digest(doc)})
    )
    col = collector(spec, lambda: run.boot.ms * MS)
    from agent_core_supervisor.diagnostic import RequiredObservation

    writer.begin(
        doc["diag_scope"],
        [RequiredObservation(**{**r, "fields": tuple(r.get("fields", ()))}) for r in required],
        run_id=doc["run_id"],
    )
    run.boot.ms += 6_000
    run.ds.tick()
    _attempt_probe(col, run, refused_slot, "s-refused", spec)  # during the stop
    run.boot.ms += 100
    run.ds.tick()
    run.sandbox.containers[ReceiptId(stop)].state = SandboxState.STOPPED
    run.ds.release(ReceiptId(stop))
    run.ds.release(ReceiptId(closure))
    _attempt_probe(col, run, admitted_slot, "s-admitted", spec)  # after confirmation
    c_before = len(run.ds.record_entries())
    run.boot.ms += 60_000  # its start window passes: the supervisor ends the reservation
    run.ds.tick()
    col.observe(
        "cleanup",
        invocation_id="inv-s-admitted-cleanup",
        status="completed",
        instance_id="i-j01",
        slot_id="s-admitted",
        record_before=c_before,
        record_after=len(run.ds.record_entries()),
        payload={"cleanup": "reservation_end", "receipt": admitted_slot},
    )
    fc08 = _fc08_executions(run, col, spec, fc08_attempts)
    writer.seal(doc["diag_scope"])
    writer.run_pending()
    writer.close(1.0)
    cg_ino = next(
        e["cg_ino"]
        for e in run.ds.record_entries()
        if e.get("receipt_id") == stop and "cg_ino" in e
    )
    run.ds.close()
    run_id = doc["run_id"]
    iso = IndependentExecution(run_id, "i-iso-nnp", "ISO-NNP", {"NoNewPrivs": "1"})
    observe_independent(col, iso)
    snapshots = _p1_readings(col, p1, fc08, where)
    if p1 is not None:
        p1.close()  # D76: the final reading was the world's last use
    extra: tuple[Any, ...] = tuple(observe(col, spec)) if observe is not None else ()
    col.seal()
    evidence = RunEvidence(
        run.path,
        dsw.DS_KEY,
        good_facts(doc),
        (
            CaseExecution(run_id, "J-01", stop, "ATTACHED", instance_id="i-j01"),
            CaseExecution(run_id, "C-01", closure, "CONFIRMED", instance_id="i-c01"),
            *(x for _, x in fc08),
        ),
        (complete_window(run_id, stop, int(cg_ino)),),
        independents=(iso, *extra),
        observations=tuple(col.stream),
        p1_snapshots=snapshots,
        preflight_ledger=good_ledger(),
    )
    return spec, evidence, run


def dynamic_only_run(
    where: Path, *, dynamic: int = 1, approved_empty: bool = True, change_doc: Any = None
) -> tuple[e6.RunSpec, RunEvidence, SyntheticRun]:
    """D70 §15B: a run of ONLY the FC-08 dynamic instance (no fixed
    receipt, no receipt-independent case), under a diagnostic collection
    whose EMPTY inventory the spec approves explicitly
    (``diag_approved_empty``; with ``approved_empty`` False the approval is
    absent). The collection is begun and sealed for this run and record."""
    run = SyntheticRun(where)
    held: dict[str, Any] = {}
    try:
        return _dynamic_only_run(
            run, held, where, dynamic=dynamic, approved_empty=approved_empty,
            change_doc=change_doc,
        )  # fmt: skip
    except BaseException as exc:  # D78 (D77-02): released, then re-raised
        _release(exc, run, held)
        raise


def _dynamic_only_run(
    run: SyntheticRun,
    held: dict[str, Any],
    where: Path,
    *,
    dynamic: int,
    approved_empty: bool,
    change_doc: Any,
) -> tuple[e6.RunSpec, RunEvidence, SyntheticRun]:
    record_id = str(run.ds.record_id)
    writer = DiagnosticWriter(run.path, dsw.DS_KEY, record_id, start_thread=False)
    held["writer"] = writer
    run.ds.attach_diagnostic(writer)
    p1 = SyntheticP1.make(where.parent / f"{where.name}-p1", dynamic)
    held["p1"] = p1
    attempts = list(p1.attempts)
    instance, slots = dynamic_population(attempts)
    doc = spec_doc(
        cases={"FC-08": dict(spec_doc()["cases"]["FC-01"])},
        manifest={"record_id": record_id, "receipts": {}},
        diag_required=[],
        traces_required=[],
        population={"instances": [instance], "allocations": slots},
        run_bounds=run_bounds_doc(),
    )
    if approved_empty:
        doc["diag_approved_empty"] = True
    if change_doc is not None:
        change_doc(doc)
    spec = e6.load_run_spec(
        doc, execution_sha=doc["execution_sha"], approved=frozenset({e6.spec_digest(doc)})
    )
    col = collector(spec, lambda: run.boot.ms * MS)
    writer.begin(doc["diag_scope"], [], run_id=doc["run_id"])
    fc08 = _fc08_executions(run, col, spec, attempts)
    writer.seal(doc["diag_scope"])
    writer.run_pending()
    writer.close(1.0)
    run.ds.close()
    snapshots = _p1_readings(col, p1, fc08, where)
    if p1 is not None:
        p1.close()  # D76: the final reading was the world's last use
    col.seal()
    evidence = RunEvidence(
        run.path,
        dsw.DS_KEY,
        good_facts(doc),
        tuple(x for _, x in fc08),
        observations=tuple(col.stream),
        p1_snapshots=snapshots,
        preflight_ledger=good_ledger(),
    )
    return spec, evidence, run
