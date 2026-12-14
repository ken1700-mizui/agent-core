"""W9 (provisional): FAKE adapters for the E-6 harness (``e6_collect``).

Category A/B of the D65 report: the supervisor logic is the real one; the
cgroups, the sandbox, the clock, the systemd unit and the trace TEXT are
fakes. A fake never stands for the real environment's enforcement; it
exercises the harness and the evaluators only.

Every fault operation a case defines is implemented here -- the cgroup
faults through ``e6_cases.FakeFaultAdapter``, and the unit faults
(``restart_unit``, ``kill_main``, ``kill_unit``, ``stop_watchdog``) and
``release_while_stopping``, which the D65 fake did not have (W8).
"""

from __future__ import annotations

import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.sandbox import SandboxState
from agent_core.types.supervisor import Registration, parent_name
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor.supervisor import DsRefusedError, Supervisor
from support import builders as b
from support import supervisor_world as dsw
from support.e6_adapters import RawTrace
from support.e6_cases import FakeFaultAdapter, P1Outcome, Probe
from support.e6_evidence import Identity
from support.e6_observations import DispatchAuthorization, DispatchMonitor
from support.e6_trace import KERNEL_SOURCE_SIGNAL_RESULTS

MS = 1_000_000
SENDERS = {"harness": 4100, "systemd": 1}  # tgid of each synthetic sender
SUPERVISOR_PID = 4200  # the synthetic Supervisor's main process (start time 1)
FC05_PROBE = {
    "probe_id": "fc05-reserve-during-stop",
    "phase": "during_stop",
    "operation": "reserve",
    "expect": "refused",
    "max_count": 1,
    "target_episode": "stop",
    "side_effects": "none",
    "slots": [],
}
# D67 (D66-08): SYNTHETIC clock relations for an export (the real ones are
# measured in the E-6 VM: BOOTTIME, REALTIME and the trace clock together)
CLOCK_RELATIONS = {
    "synthetic": True,
    "boottime_ns": 1_000_000_000,
    "realtime_ns": 1_700_000_000_000_000_000,
    "trace_clock": "boot",
    "trace_ns": 1_000_000_000,
}
STATS = (
    "entries: {n}\noverrun: 0\ncommit overrun: 0\nbytes: 0\noldest event ts: 0.0\n"
    "now ts: 0.0\ndropped events: 0\nread events: {n}\n"
)


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


@dataclass
class FakeE6World:
    """A real supervisor over fake cgroups, restartable as a unit would be."""

    where: Path
    sandbox: FakeSandbox = field(default_factory=FakeSandbox)
    boot: Boot = field(default_factory=Boot)
    invocation: str = "inv-1"
    results: dict[str, str] = field(default_factory=dict)  # invocation -> Result
    # D67 (D66-04): what the trace shows, in order: ("signal", sender, pid,
    # sig, res) or ("exit", tid, tgid)
    trace: list[tuple[Any, ...]] = field(default_factory=list)
    attempts: dict[str, str] = field(default_factory=dict)
    lose_trace: bool = False
    # D76 (D75-C 01d): the world's controlled dispatch boundary (its
    # reservation), installed for a coordinated run; once installed, every
    # reservation -- the fixture's own setup included -- needs an explicit
    # authorization, on this supervisor and on every restarted one
    monitor: DispatchMonitor = field(default_factory=DispatchMonitor, repr=False)
    bounded: bool = False

    def __post_init__(self) -> None:
        self.cg = dsw.ParentCgroups(self.sandbox)
        self.kill_log: list[tuple[int, str]] = []  # (monotonic ns, target)
        real_kill = self.cg.kill_checked

        def kill_checked(target: str, ino: int) -> None:
            self.kill_log.append((time.monotonic_ns(), target))
            real_kill(target, ino)

        self.cg.kill_checked = kill_checked  # type: ignore[method-assign]
        self._n = 0
        self._restarts = 0
        self.ds = self._open(init=True)

    def stamp(self) -> int:
        self._n += 1
        return self.boot.ms * MS + self._n * 1_000

    def boundary(self) -> DispatchMonitor:
        """Install the controlled boundary (once) and return its monitor."""
        if not self.bounded:
            self.monitor.install(self.ds, "reserve", "reserve", target_of=_first)
            self.bounded = True
        return self.monitor

    @contextmanager
    def setup(self, receipt: ReceiptId) -> Iterator[None]:
        """The fixture's own reservation of ``receipt``, explicitly
        authorized when the world is bounded (single use, closed on exit)."""
        if not self.bounded:
            yield
            return
        auth = DispatchAuthorization(f"setup:{receipt}", "reserve", ("reserve",),
                                     targets={0: str(receipt)})  # fmt: skip
        with self.monitor.authorized(auth):
            yield

    def _open(self, *, init: bool) -> Supervisor:
        ds = self._supervisor(init=init)
        if self.bounded:
            self.monitor.install(ds, "reserve", "reserve", target_of=_first)
        return ds

    def _supervisor(self, *, init: bool) -> Supervisor:
        return dsw.supervisor(
            self.where,
            self.cg,
            boot=self.boot,
            layout="a1-parent",
            init=init,
            invocation=self.invocation,
            instance_id=f"ds-{self._restarts}",
            stamp=self.stamp,
        )

    @property
    def path(self) -> Path:
        return self.where / "deadline-supervisor.log"

    def unit_stop(self) -> None:
        """KillMode=control-group: the unit's stop ends every process of its
        cgroup, the delegated containers included, and removes the subtree
        (D55 7.3, D34, D38)."""
        for receipt, container in self.sandbox.containers.items():
            if container.state is SandboxState.RUNNING:
                container.state = SandboxState.STOPPED
            self.cg.parents.pop(parent_name(receipt), None)

    def restart(self, result: str) -> None:
        """The unit ends with ``result`` and starts again (new invocation)."""
        self.results[self.invocation] = result
        self.ds.close()
        self._restarts += 1
        self.invocation = f"inv-{self._restarts + 1}"
        self.ds = self._open(init=False)

    def register(
        self,
        stage: str = "attached",
        *,
        receipt: ReceiptId | None = None,
        attempt: AttemptId | None = None,
    ) -> str:
        receipt = receipt if receipt is not None else b.new_id(ReceiptId)
        attempt = attempt if attempt is not None else b.new_id(AttemptId)
        self.attempts[str(receipt)] = str(attempt)
        with self.setup(receipt):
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
        return str(receipt)

    def pid_of(self, receipt: str) -> int:
        return fake_pid(ReceiptId(receipt))

    def receipt_of(self, target: str) -> str:
        for e in self.ds.record_entries():
            if e.get("target") == target and e.get("kind") in ("reserve", "register"):
                return str(e["receipt_id"])
        raise KeyError(target)


# D67 (D66-06): faults whose effect a restore takes back (others are
# consumed by the case itself: the supervisor's handling is what is tested)
RESTORABLE = {"chown": "foreign", "make_unreadable": "fail_populated"}
RESTORABLE["release_while_stopping"] = "fail_populated"


@dataclass
class FakeFaults:
    world: FakeE6World
    applied: list[tuple[str, str]] = field(default_factory=list)
    fail_restore: bool = False
    fail_after_effect: bool = False  # D66-06: the effect happens, then apply raises
    restores: int = 0

    def is_active(self, fault: str, target: str) -> bool:
        """D66-06: whether the fault is still in effect (the recovery's check)."""
        where = RESTORABLE.get(fault)
        return where is not None and target in getattr(self.world.cg, where)

    def apply(self, fault: str, target: str) -> None:
        w = self.world
        self.applied.append((fault, target))
        if fault == "release_while_stopping":
            w.cg.fail_populated.add(target)  # the stop cannot be confirmed
        elif fault in ("restart_unit", "kill_main", "kill_unit", "stop_watchdog"):
            if fault in ("kill_main", "kill_unit"):
                pid = w.pid_of(w.receipt_of(target))
                if fault == "kill_main":
                    # D67 (D66-04, E-5 crash case A): the harness kills the
                    # Supervisor's main; it exits; then systemd stops the
                    # workload, which exits
                    w.trace += [
                        ("signal", "harness", SUPERVISOR_PID, 9, 0),
                        ("exit", SUPERVISOR_PID, SUPERVISOR_PID),
                        ("signal", "systemd", pid, 9, 0),
                        ("exit", pid, pid),
                    ]
                else:  # crash case B: systemd stops the whole unit at once
                    w.trace += [
                        ("signal", "systemd", pid, 9, 0),
                        ("signal", "systemd", SUPERVISOR_PID, 9, 0),
                        ("exit", pid, pid),
                        ("exit", SUPERVISOR_PID, SUPERVISOR_PID),
                    ]
            w.unit_stop()
            w.restart({"restart_unit": "success", "stop_watchdog": "watchdog"}.get(fault, "signal"))
        else:
            FakeFaultAdapter(w.cg, w.sandbox).apply(fault, target)
        if self.fail_after_effect:
            raise TimeoutError("synthetic: the fault took effect, its answer was lost")

    def restore(self, fault: str, target: str) -> None:
        self.restores += 1
        if self.fail_restore:
            raise OSError("synthetic: the restore failed")
        FakeFaultAdapter(self.world.cg, self.world.sandbox).restore(fault, target)


@dataclass
class FakeProber:
    """Admission attempts through the real supervisor, with record positions."""

    world: FakeE6World
    receipt: str

    def head(self) -> int:
        """D67 (D66-10 A): the main record's position (its event count)."""
        return len(self.world.ds.record_entries())

    def events(self) -> list[dict[str, Any]]:
        """D76 (D75-C 01d): the record, read only -- the phase the boundary
        checks is derived from it (as FC-08's prober does)."""
        return list(self.world.ds.record_entries())

    def window(self, lo: int, hi: int) -> dict[str, list[str]]:
        """D70: what the record shows in [lo, hi) (read from the record)."""
        from support.e6_probes import record_window

        return record_window(self.world.ds.record_entries(), lo, hi)

    def probe(self, operation: str, slot: str | None = None) -> Probe:
        """An admission attempt; an admitted reservation uses ``slot`` (an
        approved receipt id) -- without one it is a NEW, unapproved id."""
        ds = self.world.ds
        seq = len(ds.record_entries())
        try:
            if operation == "release":
                ds.release(ReceiptId(self.receipt))
            else:
                ds.reserve(ReceiptId(slot) if slot is not None else b.new_id(ReceiptId))
        except DsRefusedError:
            return Probe(operation, seq, self.world.invocation, refused=True)
        return Probe(operation, seq, self.world.invocation, refused=False)


@dataclass
class FakeUnit:
    world: FakeE6World

    def invocation_id(self) -> str:
        return self.world.invocation

    def result_of(self, invocation: str) -> str | None:
        return self.world.results.get(invocation)


@dataclass
class FakeKills:
    world: FakeE6World

    def kills(self, since_ns: int, until_ns: int) -> tuple[str, ...]:
        return tuple(t for ns, t in self.world.kill_log if since_ns <= ns <= until_ns)


@dataclass
class FakeP1:
    outcomes_by_attempt: Mapping[str, P1Outcome]

    def outcomes(self, attempt_ids: Sequence[str]) -> Mapping[str, P1Outcome]:
        return {
            a: self.outcomes_by_attempt[a] for a in attempt_ids if a in self.outcomes_by_attempt
        }

    def readings(self, attempt_ids: Sequence[str]) -> list[dict[str, Any]]:
        """D70: one journal reading per attempt (synthetic: entry 1 of 1)."""
        return [
            {
                "attempt_id": a,
                "journal_seq": 1,
                "attempt_head": 1,
                "attempt_state": o.attempt_state,
                "reservation_state": o.reservation_state,
            }
            for a, o in self.outcomes(attempt_ids).items()
        ]


@dataclass
class FakeTrace:
    """Synthetic tracefs TEXT of the world's signals (one CPU)."""

    world: FakeE6World
    started: set[str] = field(default_factory=set)
    fail_after_open: bool = False  # D66-06: the window opens, then start raises
    fail_stop: int = 0  # D66-06: the next n stops raise and leave it open

    def is_active(self, window_id: str) -> bool:
        return window_id in self.started

    def start(self, window_id: str, events: Sequence[str]) -> None:
        self.started.add(window_id)
        if self.fail_after_open:
            raise TimeoutError("synthetic: the window opened, its answer was lost")

    def stop(self, window_id: str) -> RawTrace:
        if self.fail_stop > 0:
            self.fail_stop -= 1
            raise OSError("synthetic: the stop failed")
        if window_id not in self.started:
            raise RuntimeError(f"window {window_id} was not started")
        self.started.discard(window_id)
        lines = []
        for n, item in enumerate(self.world.trace):
            ts = f"1.{n + 1:09d}"
            if item[0] == "signal":
                _, sender, pid, sig, res = item
                tgid = SENDERS[sender]
                lines.append(
                    f"  {sender}-{tgid + 1} ({tgid:>5}) [000] ..... {ts}: signal_generate: "
                    f"sig={sig} errno=0 code=0 comm=x pid={pid} grp=1 res={res}"
                )
            else:
                _, tid, tgid = item
                lines.append(
                    f"  x-{tid} ({tgid:>5}) [000] ..... {ts}: sched_process_exit: "
                    f"comm=x pid={tid} prio=120"
                )
        if self.world.lose_trace:
            lines.append("CPU:0 [LOST 2 EVENTS]")
        return RawTrace(
            text="\n".join(lines),
            stats={0: STATS.format(n=len(self.world.trace))},
            online_before="0",
            online_after="0",
            window=(1_000_000_000, 2_000_000_000),
        )


def _first(*args: Any, **kwargs: Any) -> str | None:
    return str(args[0]) if args else None


def identities() -> dict[str, Identity]:
    return {name: Identity(tgid, 1) for name, tgid in SENDERS.items()}


def fake_adapters(world: FakeE6World, receipt: str, **kw: Any) -> Any:
    """Every adapter a fake; ``kw`` replaces any of them."""
    from support.e6_adapters import AdapterSet

    base: dict[str, Any] = {
        "trace_source": FakeTrace(world),
        "unit_inspector": FakeUnit(world),
        "admission_prober": FakeProber(world, receipt),
        "p1_journal_reader": FakeP1({}),
        "kill_observer": FakeKills(world),
        "fault_adapter": FakeFaults(world),
    }
    base.update(kw)
    return AdapterSet(**base)


def target_of(receipt: str) -> str:
    return parent_name(ReceiptId(receipt))


# D130: a P2 serving with its supervisor (what a formal run needs)
SUPERVISED_P2 = (
    "serve", "--socket", "/run/agent-core/p2.sock", "--record", "/var/lib/agent-core/p2.db",
    "--key-file", "/etc/agent-core/p2.key", "--p1-uid", "1001", "--backend", "docker",
    "--supervisor-socket", "/run/agent-core/ds.sock",
    "--supervisor-key-file", "/etc/agent-core/ds-client.key", "--supervisor-uid", "1003",
)  # fmt: skip


@dataclass
class FakeRun:
    """The bounded-lifecycle adapter (``e6_evidence.RunAdapter``) with an
    observable emergency stop -- a FAKE of the caller's side of the
    contract; the real one enforces outside the VM."""

    clock: Any
    calls: list[str] = field(default_factory=list)
    fail: str = ""  # "arm", "limits", "cleanup", "disarm", "emergency", "slow"
    fired_tokens: set[str] = field(default_factory=set)  # D67: per protection
    armed: list[str] = field(default_factory=list)  # tokens never verified released
    arms: int = 0
    disarm_takes: float = 0.0  # D67: synthetic seconds a release uses (after the check)
    p2_args: tuple[str, ...] = ()  # D130: P2's launch; () is SUPERVISED_P2

    def p2_launch(self) -> list[str]:
        """D130: P2's arguments after its program, as P2 was started."""
        self.calls.append("p2_launch")
        return list(self.p2_args or SUPERVISED_P2)

    def arm_emergency_stop(self, until: float) -> str:
        self.calls.append("arm")
        if self.fail == "arm":
            raise TimeoutError("synthetic: the arm request timed out")
        self.arms += 1
        token = f"tok-{self.arms}"
        self.armed.append(token)
        return token

    def apply_limits(self, bounds: Any, deadline: float) -> dict[str, int] | None:
        self.calls.append("limits")
        if self.fail == "limits":
            return None
        if self.fail == "slow":
            self.clock.t = deadline + 1  # preparation overran the work budget
        return {"max_processes": bounds.max_processes, "max_memory_bytes": bounds.max_memory_bytes}

    def execute(
        self, operation: str, payload: bytes, deadline: float, max_output_bytes: int
    ) -> bytes:
        self.calls.append(operation)
        return b""

    def cleanup(self, deadline: float) -> bool:
        self.calls.append("cleanup")
        if self.fail == "emergency" and self.armed:
            self.fired_tokens.add(self.armed[-1])  # the external stop intervened
        return self.fail != "cleanup"

    def disarm_emergency_stop(self, token: str) -> bool:
        self.calls.append("disarm")
        self.clock.t += self.disarm_takes
        if self.fail == "disarm":
            return False
        if token in self.armed:
            self.armed.remove(token)
        return True

    def emergency_fired(self, token: str) -> bool:
        """D67 (D66-05): whether the stop of THIS protection fired."""
        return token in self.fired_tokens


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


@dataclass
class CoordinatedRun:
    world: FakeE6World
    spec: Any
    plan: list[Any]
    adapters: Any
    facts: dict[str, Any]
    clock: FakeClock
    run_adapter: FakeRun
    receipts: dict[str, str]
    writer: Any
    # D121 (W62 D-13): the out-of-VM operator's preflight record (W53),
    # handed to the run and to the authority apart from ``facts``
    ledger: dict[str, Any] = field(default_factory=dict)
    _finished: bool = field(default=False, init=False, repr=False)

    def finish(self) -> None:
        """The run ends: the collection is sealed and written, the
        supervisor releases its record. D78 (D77-03): ONE finish (a repeated
        call is a no-op); the writer and the record are released even when
        the seal fails, whose failure is the one raised."""
        if self._finished:
            return
        self._finished = True
        try:
            self.writer.seal(self.spec.diag_scope)
            self.writer.run_pending()
        except BaseException as exc:
            from support import ledger_world as lw

            lw.close_on_failure(exc, lambda: self.writer.close(1.0), self.world.ds.close)
            raise
        self.writer.close(1.0)
        self.world.ds.close()


def coordinated_run(
    where: Path,
    *,
    change_doc: Any = None,
    run_fail: str = "",
    sv03: bool = False,
    admitted_probe: bool = False,
) -> CoordinatedRun:
    """A synthetic run of three cases, one after the other on one fake
    world: FC-05 (fault case), J-01 (deadline stop) and C-01 (closure),
    under a diagnostic collection of every removal the run makes. Receipts
    are assigned before the spec is approved; each case registers its own
    receipt in its preparation, so the cases never overlap. The spec is
    approved HERE, for the test only (never in ``e6_approved_runs``)."""
    from agent_core_supervisor.diagnostic import DiagnosticWriter, RequiredObservation
    from support import e6_evidence as e6
    from support.e6_collect import CaseRequest
    from support.e6_coordinator import PlannedCase
    from support.e6_spec_fixture import good_facts, good_ledger, spec_doc

    w = FakeE6World(where)
    writer = DiagnosticWriter(w.path, dsw.DS_KEY, str(w.ds.record_id), start_thread=False)
    w.ds.attach_diagnostic(writer)
    names = ("FC-05", "J-01", "C-01", *(("SV-03",) if sv03 else ()))
    ids = {c: (b.new_id(ReceiptId), b.new_id(AttemptId)) for c in names}
    receipts = {c: str(r) for c, (r, _) in ids.items()}
    fault, stop, closure = receipts["FC-05"], receipts["J-01"], receipts["C-01"]
    # D70 (15A): J-01's approved, legitimately ADMITTED probe after its stop
    # was confirmed: a reservation-only receipt fixed before the run, ended
    # by the supervisor when its start window passes
    admitted_slot = str(b.new_id(ReceiptId))
    fields_ = ["result", "start_ns", "return_ns"]
    # the predetermined inventory: FC-05's parent is removed once closed and,
    # at the next tick, seen absent (the product reports a changed outcome
    # once: two operations); J-01's is removed once closed, then released
    required: list[dict[str, Any]] = [
        {
            "kind": "removal",
            "target": target_of(r),
            "episode": r,
            "site": s,
            "count": n,
            "fields": fields_,
        }
        for r, s, n in (
            (fault, "closed_target", 2),
            (stop, "closed_target", 1),
            (stop, "release", 1),
            (closure, "release", 1),
            *(((admitted_slot, "window_passed", 1),) if admitted_probe else ()),
        )
    ]
    # D70: every adapter call is a metered gate step: SYNTHETIC budgets
    bounds = dict(
        spec_doc()["cases"]["FC-01"],
        category="non_destructive",
        max_operations=64,
        max_output_bytes=1 << 20,
    )
    expect = {
        "FC-05": "fault_case",
        "J-01": "deadline_stop",
        "C-01": "closure",
        "SV-03": "fault_case",
    }
    doc = spec_doc(
        cases={
            "FC-05": dict(bounds, category="fault_injection"),
            "J-01": bounds,
            "C-01": bounds,
            **({"SV-03": dict(bounds, category="fault_injection")} if sv03 else {}),
        },
        manifest={
            "record_id": str(w.ds.record_id),
            "receipts": {
                str(r): {"attempt_id": str(a), "case_id": c, "expect": expect[c]}
                for c, (r, a) in ids.items()
            },
        },
        diag_required=required,
        traces_required=[f"w-{receipts['SV-03']}"] if sv03 else [],
    )
    # D68: the approved population and run bounds. FC-05's one admission
    # probe is an approved conditional slot, bound to a receipt id fixed
    # before the run: made during the stop, it must be refused
    probe_slot = str(b.new_id(ReceiptId))
    doc["population"] = {
        "instances": [
            {
                "instance_id": f"i-{c}",
                "case_id": c,
                "category": "fixed",
                "receipts": [receipts[c]],
                "max_allocations": 1 if c == "FC-05" or (c == "J-01" and admitted_probe) else 0,
            }
            for c in names
        ],
        "allocations": [
            {
                "slot_id": "s-fc05-probe",
                "instance_id": "i-FC-05",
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
            *(
                (
                    {
                        "slot_id": "s-j01-admitted",
                        "instance_id": "i-J-01",
                        "bind": {"receipt_id": admitted_slot},
                        "operation": "reserve",
                        "phase": "after_confirmation",
                        "expect": "admitted",
                        "mode": "conditional",
                        "side_effects": "reservation",
                        "population_expect": "reservation_only",
                        "cleanup": "reservation_end",
                        "required_evidence": ["record_positions"],
                    },
                )
                if admitted_probe
                else ()
            ),
        ],
    }
    doc["run_bounds"] = {
        "total_s": 600.0,  # SYNTHETIC numbers
        "preparation_s": 10.0,
        "external_protection": "required",
        "finalization": dict(bounds),
    }
    if change_doc is not None:
        change_doc(doc)
    writer.begin(
        doc["diag_scope"],
        [RequiredObservation(**{**r, "fields": tuple(r["fields"])}) for r in required],
        run_id=doc["run_id"],
    )
    spec = e6.load_run_spec(
        doc, execution_sha=doc["execution_sha"], approved=frozenset({e6.spec_digest(doc)})
    )

    def register(case_id: str, stage: str) -> None:
        receipt, attempt = ids[case_id]
        w.register(stage, receipt=receipt, attempt=attempt)

    def fc05(probe: Any) -> None:
        w.boot.ms += 6_000
        w.ds.tick()  # due; its cgroup is unreadable: the stop stays unconfirmed
        probe()

    def settle() -> None:
        for _ in range(3):  # FC-05 readable again: its stop is confirmed and closed
            w.boot.ms += 100
            w.ds.tick()

    def settle_then_register(case_id: str) -> None:
        settle()
        register(case_id, "attached")

    def j01(probe: Any) -> None:
        w.boot.ms += 6_000
        w.ds.tick()
        w.boot.ms += 100
        w.ds.tick()
        w.sandbox.containers[ids["J-01"][0]].state = SandboxState.STOPPED
        w.ds.release(ids["J-01"][0])
        if admitted_probe:
            probe()  # after the confirmed stop: admitted
            w.boot.ms += 60_000  # its start window passes: the supervisor ends it
            w.ds.tick()

    def c01(probe: Any) -> None:
        w.boot.ms += 60_000
        w.ds.tick()
        w.ds.release(ids["C-01"][0])

    def sv03_drive(probe: Any) -> None:
        w.boot.ms += 20_000  # the unit was killed (the fault): the new invocation sees it
        w.ds.tick()
        w.ds.tick()

    def request(case_id: str, state: str, probes: tuple[str, ...], **kw: Any) -> CaseRequest:
        return CaseRequest(
            run_id=doc["run_id"],
            case_id=case_id,
            receipt=receipts[case_id],
            state=state,
            target=target_of(receipts[case_id]),
            boot_id="boot-a",
            attempt_id=str(ids[case_id][1]),
            probes=probes,
            instance_id=f"i-{case_id}",
            **kw,
        )

    plan = [
        PlannedCase(
            request("FC-05", "ATTACHED", ("reserve",)),
            fc05,
            prepare=lambda: register("FC-05", "attached"),
        ),
        PlannedCase(
            request("J-01", "ATTACHED", ("reserve",) if admitted_probe else ()),
            j01,
            prepare=lambda: settle_then_register("J-01"),
        ),
        PlannedCase(
            request("C-01", "CONFIRMED", ()),
            c01,
            prepare=lambda: register("C-01", "confirmed"),
        ),
    ]
    if sv03:
        sv = receipts["SV-03"]
        plan.append(
            PlannedCase(
                request(
                    "SV-03",
                    "ATTACHED",
                    (),
                    window_id=f"w-{sv}",
                    cgroup_id=7,
                    members_at_start=frozenset({(w.pid_of(sv), 1)}),
                    known_at_start=identities(),
                    known_at_end=identities(),
                    expected_cpus=frozenset({0}),
                    supervisor_members=frozenset({(SUPERVISOR_PID, 1)}),
                    signal_results=KERNEL_SOURCE_SIGNAL_RESULTS,
                ),
                sv03_drive,
                prepare=lambda: register("SV-03", "attached"),
            )
        )
    clock = FakeClock()
    run_adapter = FakeRun(clock, fail=run_fail)
    # D76 (D75-C 01d): the coordinated run dispatches through the boundary
    adapters = fake_adapters(w, fault, run_adapter=run_adapter, dispatch_monitor=w.boundary())
    return CoordinatedRun(
        w, spec, plan, adapters, saved_facts(good_facts(doc)), clock, run_adapter, receipts,
        writer, good_ledger(),
    )  # fmt: skip


def saved_facts(facts: dict[str, Any]) -> dict[str, Any]:
    """D122 (D122-1 decision 1): the facts of a new run, whose PF-01 saves
    the print formats it read (``e6_capabilities.pf01``); the synthetic
    kernel's are ``DEFAULT_FORMATS``. A run without them is UNCONFIRMED
    (``e6_tracefs.formats_of``). The judge's ``good_items`` is unchanged."""
    from support.e6_tracefs import DEFAULT_FORMATS

    facts["items"]["PF-01"]["formats"] = dict(DEFAULT_FORMATS)
    return facts
