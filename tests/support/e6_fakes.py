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

from collections.abc import Mapping, Sequence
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

MS = 1_000_000
SENDERS = {"harness": 4100, "systemd": 1}  # tgid of each synthetic sender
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
    signals: list[tuple[str, int, int]] = field(default_factory=list)  # (sender, pid, sig)
    attempts: dict[str, str] = field(default_factory=dict)
    lose_trace: bool = False

    def __post_init__(self) -> None:
        self.cg = dsw.ParentCgroups(self.sandbox)
        self._n = 0
        self._restarts = 0
        self.ds = self._open(init=True)

    def stamp(self) -> int:
        self._n += 1
        return self.boot.ms * MS + self._n * 1_000

    def _open(self, *, init: bool) -> Supervisor:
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

    def register(self, stage: str = "attached") -> str:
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


@dataclass
class FakeFaults:
    world: FakeE6World
    applied: list[tuple[str, str]] = field(default_factory=list)
    fail_restore: bool = False

    def apply(self, fault: str, target: str) -> None:
        w = self.world
        self.applied.append((fault, target))
        if fault == "release_while_stopping":
            w.cg.fail_populated.add(target)  # the stop cannot be confirmed
        elif fault in ("restart_unit", "kill_main", "kill_unit", "stop_watchdog"):
            if fault in ("kill_main", "kill_unit"):
                receipt = w.receipt_of(target)
                sender = "harness" if fault == "kill_main" else "systemd"
                w.signals.append((sender, w.pid_of(receipt), 9))
            w.unit_stop()
            w.restart({"restart_unit": "success", "stop_watchdog": "watchdog"}.get(fault, "signal"))
        else:
            FakeFaultAdapter(w.cg, w.sandbox).apply(fault, target)

    def restore(self, fault: str, target: str) -> None:
        if self.fail_restore:
            raise OSError("synthetic: the restore failed")
        FakeFaultAdapter(self.world.cg, self.world.sandbox).restore(fault, target)


@dataclass
class FakeProber:
    """Admission attempts through the real supervisor, with record positions."""

    world: FakeE6World
    receipt: str

    def probe(self, operation: str) -> Probe:
        ds = self.world.ds
        seq = len(ds.record_entries())
        try:
            if operation == "release":
                ds.release(ReceiptId(self.receipt))
            else:
                ds.reserve(b.new_id(ReceiptId))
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
        return tuple(target for target, _ in self.world.cg.checked_kills)


@dataclass
class FakeP1:
    outcomes_by_attempt: Mapping[str, P1Outcome]

    def outcomes(self, attempt_ids: Sequence[str]) -> Mapping[str, P1Outcome]:
        return {
            a: self.outcomes_by_attempt[a] for a in attempt_ids if a in self.outcomes_by_attempt
        }


@dataclass
class FakeTrace:
    """Synthetic tracefs TEXT of the world's signals (one CPU)."""

    world: FakeE6World
    started: set[str] = field(default_factory=set)

    def start(self, window_id: str, events: Sequence[str]) -> None:
        self.started.add(window_id)

    def stop(self, window_id: str) -> RawTrace:
        if window_id not in self.started:
            raise RuntimeError(f"window {window_id} was not started")
        self.started.discard(window_id)
        lines = []
        for n, (sender, pid, sig) in enumerate(self.world.signals):
            tgid = SENDERS[sender]
            lines.append(
                f"  {sender}-{tgid + 1} ({tgid:>5}) [000] ..... 1.{n + 1:09d}: signal_generate: "
                f"sig={sig} errno=0 code=0 comm=x pid={pid} grp=1 res=0"
            )
        if self.world.lose_trace:
            lines.append("CPU:0 [LOST 2 EVENTS]")
        return RawTrace(
            text="\n".join(lines),
            stats={0: STATS.format(n=len(self.world.signals))},
            online_before="0",
            online_after="0",
            window=(1_000_000_000, 2_000_000_000),
        )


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
