"""D68-B2 (provisional): FC-08 through the W collector and coordinator, on
the approved DYNAMIC allocation model.

One synthetic execution of the actual P1, broker and Deadline Supervisor
logic over the existing fakes (FakeSandbox, fake parent cgroups, a fake
boot clock): P1's approved attempt is fixed before the operation and bound
to an approved allocation slot; the broker admits and reserves; the fault
removes the parent at the start, so the start report is lost and the
target stays unconfirmed; the owner stops P1. The generated receipt is read
from the supervisor's record afterwards (the harness's view) and
``accept_e6`` re-derives the link from the AUTHENTICATED record. Nothing
here substitutes a separately generated P1 result or a success flag: P1's
outcome is read from its own journal.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import AttemptId, ReceiptId
from agent_core.types.supervisor import parent_name
from agent_core_broker.fake import FakeSandbox
from agent_core_supervisor.supervisor import DsRefusedError, Supervisor
from support import broker_world as bw
from support import builders as b
from support import e6_harness as harness
from support import ledger_world as lw
from support import sandbox_world as sw
from support import supervisor_world as dsw
from support.e6_cases import FakeFaultAdapter, P1Outcome, Probe
from support.e6_observations import DispatchAuthorization, DispatchMonitor

MS = 1_000_000


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


@dataclass
class FC08World:
    where: Path
    st: Any
    fake: FakeSandbox
    cg: Any
    boot: Boot
    ds: Supervisor
    broker: Any
    attempt: Any
    writer: Any = None
    monitor: Any = field(default_factory=lambda: DispatchMonitor())

    def receipt_of(self, attempt_id: str) -> str | None:
        """The receipt the supervisor registered for ``attempt_id``."""
        found = [
            str(e["receipt_id"])
            for e in self.ds.record_entries()
            if e.get("kind") == "register" and e.get("attempt_id") == attempt_id
        ]
        return found[0] if len(found) == 1 else None


def _first(*args: Any, **kwargs: Any) -> str | None:
    return str(args[0]) if args else None


def fc08_world(where: Path) -> FC08World:
    (where / "p1").mkdir(parents=True)
    st, unused = sw.setup(where / "p1")
    # D116 (F9): the set-up's own broker and its supervisor are not FC-08's;
    # closed here, or their record and locks stay open until collected
    try:
        unused.close()
    finally:
        unused.ds.close()  # type: ignore[attr-defined]
    fake = FakeSandbox()
    cg = dsw.ParentCgroups(fake)
    boot = Boot()
    ds = dsw.supervisor(where / "ds", cg, boot=boot, layout="a1-parent")
    broker = bw.make_broker(where / "p2", sandbox=fake, supervisor=ds)
    attempt = sw.consumed(st, program="hang")
    fake.pid_of = lambda receipt: None  # type: ignore[assignment,method-assign]
    world = FC08World(where, st, fake, cg, boot, ds, broker, attempt)
    # D72 (D71-02): the controlled dispatch boundaries, set up once by the
    # trusted side: a supervisor reservation; a sandbox start (it reserves first)
    world.monitor.install(ds, "reserve", "reserve", target_of=_first)
    world.monitor.install(fake, "start", "sandbox_run", target_of=_first)
    # D74 (D73-01): a sandbox run reserves first -- explicitly, in order
    world.monitor.define_plan("sandbox_run", ("reserve", "sandbox_run"))
    return world


@dataclass
class StartFault:
    """FC-08's fault: the parent cgroup removed at the NEXT start (the
    receipt is not known before the approved operation). Restore disarms."""

    world: FC08World
    armed: bool = False
    applied: list[str] = field(default_factory=list)

    def apply(self, fault: str, target: str) -> None:
        if fault != "remove_parent":
            raise ValueError(f"no FC-08 fault {fault!r}")
        w = self.world
        if target:
            # D125b (D125-1 1): a FIXED case's target is known before its
            # drive (FC-01): its parent is removed now. Nothing stays armed.
            FakeFaultAdapter(w.cg, w.fake).apply("remove_parent", target)
            self.applied.append(target)
            return
        real_start = w.fake.start
        self.armed = True

        def start(receipt: Any, *a: Any, **k: Any) -> Any:
            if self.armed:
                self.armed = False
                FakeFaultAdapter(w.cg, w.fake).apply("remove_parent", parent_name(receipt))
                self.applied.append(str(receipt))
            return real_start(receipt, *a, **k)

        w.fake.start = start  # type: ignore[method-assign,assignment]

    def restore(self, fault: str, target: str) -> None:
        self.armed = False

    def is_active(self, fault: str, target: str) -> bool:
        return False if target else self.armed


@dataclass
class DsProber:
    """Admission attempts on the run's supervisor, with record positions."""

    ds: Supervisor

    def head(self) -> int:
        return len(self.ds.record_entries())

    def events(self) -> list[dict[str, Any]]:
        """D74 (D73-01): the authenticated record, read only (phase checks)."""
        return list(self.ds.record_entries())

    def window(self, lo: int, hi: int) -> dict[str, list[str]]:
        """D70: what the record shows in [lo, hi) (read from the record)."""
        from support.e6_probes import record_window

        return record_window(self.ds.record_entries(), lo, hi)

    def probe(self, operation: str, slot: str | None = None) -> Probe:
        seq = self.head()
        try:
            self.ds.reserve(ReceiptId(slot) if slot is not None else b.new_id(ReceiptId))
        except DsRefusedError:
            return Probe(operation, seq, str(self.ds._invocation), refused=True)
        return Probe(operation, seq, str(self.ds._invocation), refused=False)


@dataclass
class JournalP1:
    """P1's own journal: each attempt's state and its cost reservation."""

    st: Any

    def outcomes(self, attempt_ids: Sequence[str]) -> dict[str, P1Outcome]:
        known = {str(a) for a in self.st.sm.state.attempts}
        wanted = [AttemptId(a) for a in attempt_ids if a in known]
        return harness.p1_outcomes(self.st, wanted)

    def snapshot(self, dest: Path) -> Any:
        """D72 (D71-06): a read-only snapshot of P1's journal file."""
        from support import builders as bb
        from support.e6_p1_journal import take_snapshot

        return take_snapshot(self.st.path, dest, str(bb.TENANT))

    def readings(self, attempt_ids: Sequence[str]) -> list[dict[str, Any]]:
        """D72 (D71-06): each attempt's reading REBUILT from a snapshot of
        P1's journal, with the attempt's own journal head and the cost
        ledger's position kept apart (D70 duplicated the ledger position
        as the attempt head)."""
        import tempfile

        from support.e6_p1_journal import reading_of, reconstruct

        with tempfile.TemporaryDirectory(prefix="e6-p1-read-") as d:
            snap = self.snapshot(Path(d) / "journal.db")
            known = {str(a) for a in self.st.sm.state.attempts}
            return [
                reading_of(reconstruct(snap, a), final=False) for a in attempt_ids if a in known
            ]


@dataclass
class CgKills:
    """The kills the fake cgroups saw, IN the case's window.

    D125b (D125-1 1): before, every kill of the world was returned whatever
    the window, so a case saw the kills of the cases run before it (FC-08
    saw the stop of the FC-01 run before it as an unattributed kill). Each
    checked kill that succeeded is stamped with the collector's clock
    (``time.monotonic_ns``) and only those in ``[since_ns, until_ns]`` are
    returned.

    D126 (P132 #1): the observer answers a span, nothing more; that EVERY
    kill of the run is read is the coordinator's duty (a case's window from
    its preparation; the spans outside every window read as such and
    failed: ``e6_collect.outside_kills``)."""

    cg: Any
    stamped: list[tuple[int, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        real = self.cg.kill_checked

        def kill_checked(target: str, ino: int) -> None:
            real(target, ino)  # a refused kill raises: nothing was killed
            self.stamped.append((time.monotonic_ns(), target))

        self.cg.kill_checked = kill_checked

    def kills(self, since_ns: int, until_ns: int) -> tuple[str, ...]:
        return tuple(t for at, t in self.stamped if since_ns <= at <= until_ns)


def fc08_drive(w: FC08World) -> Any:
    """The approved operation: P1 runs the attempt through the real broker;
    the start report is lost (the intended interruption); the owner stops
    P1; the supervisor's deadline passes and the probe is made."""

    def drive(probe: Any) -> None:
        # the intended interruption: the outcome is unknown to P1
        with suppress(SandboxUnavailableError):
            sw.run_with(w.st, w.broker, w.attempt, stopped=lambda: True)
        w.boot.ms += 120_000
        w.ds.tick()
        probe()

    return drive


def _state_of(ds: Supervisor, receipt: str) -> str | None:
    """The receipt's last recorded state (the supervisor's own record)."""
    states = [
        e.get("state")
        for e in ds.record_entries()
        if e.get("receipt_id") == receipt and e.get("kind") == "state"
    ]
    return states[-1] if states else None


def now_ns() -> int:
    return time.monotonic_ns()


def start_fault_receipt(
    w: FC08World, fault: ReceiptId, attempt: AttemptId, upto: str = "KILL_REQUESTED"
) -> None:
    """FC-01's fixed receipt brought to ``upto`` on the world's supervisor
    (fixture setup: explicitly authorized). ``CONFIRMED``: reserved,
    registered, its start confirmed; ``ATTACHED``: also started and
    attached; ``KILL_REQUESTED`` (the coordinated run's, D125b): its
    deadline passed too. D126 (4): the two earlier states are for the
    supervisor-level test of FC-01's limit (``test_d126_fc01_early_states``);
    the coordinated plan of ``fc08_run`` runs KILL_REQUESTED only."""
    from agent_core.types.ids import BrokerInstanceId
    from agent_core.types.supervisor import Registration
    from agent_core_broker.fake import container_id_of, fake_pid, program_ref

    if upto not in ("CONFIRMED", "ATTACHED", "KILL_REQUESTED"):
        raise ValueError(f"no FC-01 start state {upto!r}")
    setup = DispatchAuthorization("setup-fc01", "sandbox_run", ("reserve", "sandbox_run"))
    with w.monitor.authorized(setup):
        reserved = w.ds.reserve(fault)
        w.fake.create(fault, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
        w.ds.register(
            Registration(
                receipt_id=fault,
                attempt_id=attempt,
                container_id=container_id_of(fault),
                deadline_ms=5_000,
                grace_ms=1_000,
                p2_instance=b.new_id(BrokerInstanceId),
            )
        )
        w.ds.confirm_start(fault)
        if upto != "CONFIRMED":
            w.fake.start_created(fault)
    if upto != "CONFIRMED":
        w.ds.started(fault, fake_pid(fault))
    for _ in range(8 if upto == "KILL_REQUESTED" else 0):
        # the deadline passes: the supervisor requests the kill
        w.boot.ms += 2_000
        w.ds.tick()
        if _state_of(w.ds, str(fault)) == "KILL_REQUESTED":
            break
    if _state_of(w.ds, str(fault)) != upto:
        raise AssertionError(f"FC-01's receipt is {_state_of(w.ds, str(fault))}")


@dataclass
class FC08Run:
    world: FC08World
    spec: Any
    plan: list[Any]
    adapters: Any
    facts: dict[str, Any]
    clock: Any
    run_adapter: Any
    closure: str
    probe_slot: str
    # D121 (W62 D-13): the out-of-VM operator's preflight record (W53),
    # handed to the run and to the authority apart from ``facts``
    ledger: dict[str, Any] = field(default_factory=dict)
    _finished: bool = field(default=False, init=False, repr=False)
    _released: bool = field(default=False, init=False, repr=False)

    def finish(self) -> None:
        """The run ends: the collection is sealed and written, then the
        world is released. D78 (D77-03): ONE finish -- a repeated call is a
        no-op (nothing sealed twice) -- and the release runs even when the
        seal fails; the seal's failure is the one raised."""
        if self._finished:
            return
        self._finished = True
        try:
            self.world.writer.seal(self.spec.diag_scope)
            self.world.writer.run_pending()
        except BaseException as exc:
            lw.close_on_failure(exc, self.close)
            raise
        self.close()

    def close(self) -> None:
        """D78 (D77-02): the release of the world without its seal -- the
        owner's clean-up of a run that never finished (BLOCKED before it
        started, or its finish refused at the deadline). Every part is
        released even when one fails (the first failure is raised, the
        others kept with it); idempotent. P1's journal closes with the
        world (D76); snapshots read the file on their own."""
        if self._released:
            return
        self._released = True
        w = self.world
        parts = [
            lambda: w.writer.close(1.0),
            w.broker.close,
            w.ds.close,
            w.st.close,
        ]
        failure: BaseException | None = None
        for part in parts:
            try:
                part()
            except Exception as exc:  # noqa: BLE001 -- the first raised, the rest kept
                if failure is None:
                    failure = exc
                else:
                    failure.add_note(f"release also failed: {type(exc).__name__}: {exc}")
        if failure is not None:
            raise failure

    @property
    def record_path(self) -> Path:
        return self.world.where / "ds" / "deadline-supervisor.log"


def fc08_run(
    where: Path,
    *,
    change_doc: Any = None,
    run_fail: str = "",
    standalone: bool = False,
    fault_case: bool = False,
) -> FC08Run:
    """D68-B2: a synthetic run of TWO approved instances on one supervisor:
    a fixed C-01 closure (registered first: admission is refused once FC-08's
    stop is unconfirmed) and the DYNAMIC FC-08 through the actual P1, broker
    and supervisor, with an approved refusal slot for its probe. The spec is
    approved HERE, for the test only.

    D70 (15C) ``standalone``: FC-08 ALONE, without the C-01 closure: no
    fixed receipt, and a diagnostic collection whose EMPTY inventory the
    spec approves explicitly (``diag_approved_empty``).

    D125b (D125-1 1) ``fault_case``: a third, FIXED instance of FC-01 run
    between the closure and FC-08, through the coordinator's fault adapter:
    its receipt is started and its deadline passes (KILL_REQUESTED, the
    prepare); the fault removes its parent (``StartFault`` with a known
    target); the drive probes admission during the stop and lets the
    supervisor confirm it (KILLED, ``ended_namespace_init``). The supervisor
    then removes the closed target's parent and writes the ``removal`` row
    of THAT receipt and target (site ``closed_target``), which the spec
    requires: the judgement's removal reader (W62 U5) has its evidence."""
    from agent_core.types.ids import BrokerInstanceId
    from agent_core.types.supervisor import Registration
    from agent_core_broker.fake import container_id_of, program_ref
    from agent_core_supervisor.diagnostic import DiagnosticWriter, RequiredObservation
    from support import e6_evidence as e6
    from support.e6_adapters import AdapterSet
    from support.e6_collect import CaseRequest
    from support.e6_coordinator import PlannedCase
    from support.e6_fakes import FakeClock, FakeRun
    from support.e6_spec_fixture import good_facts, good_ledger, spec_doc

    w = fc08_world(where)
    path = where / "ds" / "deadline-supervisor.log"
    w.writer = DiagnosticWriter(path, dsw.DS_KEY, str(w.ds.record_id), start_thread=False)
    w.ds.attach_diagnostic(w.writer)
    closure, closure_attempt = b.new_id(ReceiptId), b.new_id(AttemptId)
    probe_slot = str(b.new_id(ReceiptId))
    attempt = str(w.attempt.attempt_id)
    required: list[dict[str, Any]] = [
        {
            "kind": "removal",
            "target": parent_name(closure),
            "episode": str(closure),
            "site": site,
            "fields": ["result", "start_ns", "return_ns"],
        }
        for site in ("closed_target", "release")
    ]
    fault, fault_attempt = b.new_id(ReceiptId), b.new_id(AttemptId)
    fault_probe = str(b.new_id(ReceiptId))
    if fault_case:
        required.append(
            {
                "kind": "removal",
                "target": parent_name(fault),
                "episode": str(fault),
                "site": "closed_target",
                "fields": ["result", "start_ns", "return_ns"],
            }
        )
    # D70: every adapter call is a metered gate step: SYNTHETIC budgets
    bounds = dict(
        spec_doc()["cases"]["FC-01"],
        category="non_destructive",
        max_operations=64,
        max_output_bytes=1 << 20,
    )
    doc = spec_doc(
        cases={"C-01": bounds, "FC-08": dict(bounds, category="fault_injection")},
        manifest={
            "record_id": str(w.ds.record_id),
            "receipts": {
                str(closure): {
                    "attempt_id": str(closure_attempt),
                    "case_id": "C-01",
                    "expect": "closure",
                }
            },
        },
        diag_required=required,
        traces_required=[],
        population={
            "instances": [
                {
                    "instance_id": "i-c01",
                    "case_id": "C-01",
                    "category": "fixed",
                    "receipts": [str(closure)],
                    "max_allocations": 0,
                },
                {
                    "instance_id": "i-fc08",
                    "case_id": "FC-08",
                    "category": "dynamic",
                    "max_allocations": 2,
                },
            ],
            "allocations": [
                {
                    "slot_id": "s-fc08",
                    "instance_id": "i-fc08",
                    "bind": {"attempt_id": attempt},
                    "operation": "sandbox_run",
                    "phase": "execution",
                    "expect": "admitted",
                    "mode": "mandatory",
                    "side_effects": "receipt",
                    "population_expect": "fault_case",
                    "cleanup": "cost_retained",
                    "required_evidence": ["basis", "p1_outcome_unknown"],
                },
                {
                    "slot_id": "s-fc08-probe",
                    "instance_id": "i-fc08",
                    "bind": {"receipt_id": probe_slot},
                    "operation": "reserve",
                    "phase": "during_stop",
                    "expect": "refused",
                    "mode": "conditional",
                    "side_effects": "none",
                    "population_expect": None,
                    "cleanup": "none",
                    "required_evidence": ["record_positions"],
                },
            ],
        },
        run_bounds={
            "total_s": 600.0,  # SYNTHETIC numbers
            "preparation_s": 10.0,
            "external_protection": "required",
            "finalization": dict(bounds),
        },
    )
    if fault_case:
        doc["cases"]["FC-01"] = dict(bounds, category="fault_injection")
        doc["manifest"]["receipts"][str(fault)] = {
            "attempt_id": str(fault_attempt),
            "case_id": "FC-01",
            "expect": "fault_case",
        }
        doc["population"]["instances"].insert(
            1,
            {
                "instance_id": "i-fc01",
                "case_id": "FC-01",
                "category": "fixed",
                "receipts": [str(fault)],
                "max_allocations": 1,
            },
        )
        doc["population"]["allocations"].append(
            {
                "slot_id": "s-fc01-probe",
                "instance_id": "i-fc01",
                "bind": {"receipt_id": fault_probe},
                "operation": "reserve",
                "phase": "during_stop",
                "expect": "refused",
                "mode": "conditional",
                "side_effects": "none",
                "population_expect": None,
                "cleanup": "none",
                "required_evidence": ["record_positions"],
            }
        )
    if standalone:
        doc["manifest"]["receipts"] = {}
        doc["population"]["instances"] = [
            i for i in doc["population"]["instances"] if i["case_id"] != "C-01"
        ]
        del doc["cases"]["C-01"]
        doc["diag_required"] = []
        doc["diag_approved_empty"] = True
        required = []
    if change_doc is not None:
        change_doc(doc)
    w.writer.begin(
        doc["diag_scope"],
        [RequiredObservation(**{**r, "fields": tuple(r["fields"])}) for r in required],
        run_id=doc["run_id"],
    )
    spec = e6.load_run_spec(
        doc, execution_sha=doc["execution_sha"], approved=frozenset({e6.spec_digest(doc)})
    )

    def register_closure() -> None:  # fixture setup: explicitly authorized
        setup = DispatchAuthorization("setup-closure", "reserve", ("reserve",))
        with w.monitor.authorized(setup):
            reserved = w.ds.reserve(closure)
        w.fake.create(closure, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
        w.ds.register(
            Registration(
                receipt_id=closure,
                attempt_id=closure_attempt,
                container_id=container_id_of(closure),
                deadline_ms=5_000,
                grace_ms=1_000,
                p2_instance=b.new_id(BrokerInstanceId),
            )
        )
        w.ds.confirm_start(closure)

    def register_fault_case() -> None:  # fixture setup: explicitly authorized
        start_fault_receipt(w, fault, fault_attempt)

    def fc01(probe: Any) -> None:
        probe()  # admission during the stop (the parent is already removed)
        w.boot.ms += 2_000
        w.ds.tick()  # the supervisor confirms the stop and removes the closed target

    def c01(probe: Any) -> None:
        w.boot.ms += 60_000
        w.ds.tick()
        w.ds.release(closure)

    plan = [
        PlannedCase(
            CaseRequest(
                run_id=doc["run_id"],
                case_id="C-01",
                receipt=str(closure),
                state="CONFIRMED",
                target=parent_name(closure),
                boot_id="boot-a",
                attempt_id=str(closure_attempt),
                probes=(),
                instance_id="i-c01",
            ),
            c01,
            prepare=register_closure,
        ),
        PlannedCase(
            CaseRequest(
                run_id=doc["run_id"],
                case_id="FC-08",
                receipt="",  # created by P1 during the approved operation
                state="CONFIRMED",
                target="",
                boot_id="boot-a",
                attempt_id=attempt,
                probes=("reserve",),
                instance_id="i-fc08",
            ),
            fc08_drive(w),
            resolve=w.receipt_of,
        ),
    ]
    if fault_case:
        plan.insert(
            1,
            PlannedCase(
                CaseRequest(
                    run_id=doc["run_id"],
                    case_id="FC-01",
                    receipt=str(fault),
                    state="KILL_REQUESTED",
                    target=parent_name(fault),
                    boot_id="boot-a",
                    attempt_id=str(fault_attempt),
                    probes=("reserve",),
                    instance_id="i-fc01",
                ),
                fc01,
                prepare=register_fault_case,
            ),
        )
    if standalone:
        plan = plan[1:]
    clock = FakeClock()
    run_adapter = FakeRun(clock, fail=run_fail)
    adapters = AdapterSet(
        fault_adapter=StartFault(w),
        admission_prober=DsProber(w.ds),
        p1_journal_reader=JournalP1(w.st),
        kill_observer=CgKills(w.cg),
        run_adapter=run_adapter,
        dispatch_monitor=w.monitor,
    )
    return FC08Run(
        w, spec, plan, adapters, good_facts(doc), clock, run_adapter, str(closure), probe_slot,
        good_ledger(),
    )  # fmt: skip
