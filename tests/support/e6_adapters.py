"""Weekend W2 (provisional): the E-6 adapter interfaces and their explicit
blockers.

Every source of ORIGINAL evidence the acceptance entry point
(``e6_cases.accept_e6``) needs is an adapter here. None of the real ones
exists: each needs the E-6 VM (``docs/e6/ENVIRONMENT_REQUIREMENTS.md``).
The ``Unavailable*`` implementations raise ``AdapterMissingError`` -- an
unavailable adapter is a named blocker, never a silent PASS or a skip.

Already defined elsewhere (not repeated): ``e6_evidence.RunAdapter``
(protection, limits, bounded execution, clean-up) and ``e6_cases.FaultAdapter``
(fault injection).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields
from typing import Any, Protocol

from support.e6_cases import P1Outcome, Probe


class AdapterMissingError(Exception):
    """An adapter a real E-6 run needs does not exist (``E6_ADAPTER_MISSING``)."""

    def __init__(self, name: str, needs: str) -> None:
        super().__init__(f"E6_ADAPTER_MISSING: {name}: needs {needs}")
        self.name = name


@dataclass(frozen=True)
class RawTrace:
    """What a trace source hands over, unparsed (``e6_tracefs`` parses it)."""

    text: str  # the trace buffer's lines
    stats: Mapping[int, str]  # cpu -> its per-CPU ``stats`` block
    online_before: str  # ``/sys/devices/system/cpu/online`` at the start
    online_after: str  # ... and at the end
    window: tuple[int, int]  # trace clock, ns


class TraceSource(Protocol):
    """tracefs: one bounded instance per window (root, ``record-tgid``)."""

    def start(self, window_id: str, events: Sequence[str]) -> None: ...
    def stop(self, window_id: str) -> RawTrace: ...
    # D67 (D66-06): whether the window is still open (recovery's check)
    def is_active(self, window_id: str) -> bool: ...


class UnitInspector(Protocol):
    """systemd: the supervisor unit's invocations and how each ended."""

    def invocation_id(self) -> str: ...
    def result_of(self, invocation: str) -> str | None: ...


class AdmissionProber(Protocol):
    """One admission attempt through the real P2/DS path, with the main
    record's position (its head) when it was made."""

    def probe(self, operation: str, slot: str | None = None) -> Probe: ...
    # D67 (D66-10 A): the main record's head, read before and after a probe
    def head(self) -> int: ...


class P1JournalReader(Protocol):
    """P1's own journal: each attempt's state and its cost reservation."""

    def outcomes(self, attempt_ids: Sequence[str]) -> Mapping[str, P1Outcome]: ...


class KillObserver(Protocol):
    """Which cgroups were killed during a case (from tracefs or an audit)."""

    def kills(self, since_ns: int, until_ns: int) -> tuple[str, ...]: ...


_NEEDS = {
    "trace_source": "tracefs in the E-6 VM (root, record-tgid, cgroup/sched/signal tracepoints)",
    "unit_inspector": "systemd in the E-6 VM (the unit's InvocationID and Result)",
    "admission_prober": "the P2 and DS sockets of the E-6 VM and the main record's head",
    "p1_journal_reader": "P1's journal location and user in the E-6 VM",
    "kill_observer": "tracefs or an audit of cgroup.kill writes in the E-6 VM",
    "run_adapter": "the external emergency stop and the VM's limits (e6_evidence.RunAdapter)",
    "fault_adapter": "root fault injection in the E-6 VM (e6_cases.FaultAdapter)",
    "dispatch_monitor": "the controlled dispatch boundaries of the E-6 VM (D72, D71-02)",
}


class _Unavailable:
    name = ""

    def _missing(self) -> AdapterMissingError:
        return AdapterMissingError(self.name, _NEEDS[self.name])


class UnavailableTraceSource(_Unavailable):
    name = "trace_source"

    def start(self, window_id: str, events: Sequence[str]) -> None:
        raise self._missing()

    def stop(self, window_id: str) -> RawTrace:
        raise self._missing()

    def is_active(self, window_id: str) -> bool:
        raise self._missing()


class UnavailableUnitInspector(_Unavailable):
    name = "unit_inspector"

    def invocation_id(self) -> str:
        raise self._missing()

    def result_of(self, invocation: str) -> str | None:
        raise self._missing()


class UnavailableAdmissionProber(_Unavailable):
    name = "admission_prober"

    def probe(self, operation: str, slot: str | None = None) -> Probe:
        raise self._missing()

    def head(self) -> int:
        raise self._missing()


class UnavailableP1JournalReader(_Unavailable):
    name = "p1_journal_reader"

    def outcomes(self, attempt_ids: Sequence[str]) -> Mapping[str, P1Outcome]:
        raise self._missing()


class UnavailableKillObserver(_Unavailable):
    name = "kill_observer"

    def kills(self, since_ns: int, until_ns: int) -> tuple[str, ...]:
        raise self._missing()


class UnavailableRunAdapter(_Unavailable):
    name = "run_adapter"

    def arm_emergency_stop(self, until: float) -> str:
        raise self._missing()

    def apply_limits(self, bounds: Any, deadline: float) -> Mapping[str, int] | None:
        raise self._missing()

    def execute(
        self, operation: str, payload: bytes, deadline: float, max_output_bytes: int
    ) -> bytes:
        raise self._missing()

    def cleanup(self, deadline: float) -> bool:
        raise self._missing()

    def disarm_emergency_stop(self, token: str) -> bool:
        raise self._missing()


class UnavailableDispatchMonitor(_Unavailable):
    name = "dispatch_monitor"
    operations: frozenset[str] = frozenset()

    def mark(self) -> int:
        raise AdapterMissingError(self.name, _NEEDS[self.name])

    def identify(self, since: int) -> str:
        raise AdapterMissingError(self.name, _NEEDS[self.name])


class UnavailableFaultAdapter(_Unavailable):
    name = "fault_adapter"

    def apply(self, fault: str, target: str) -> None:
        raise self._missing()

    def restore(self, fault: str, target: str) -> None:
        raise self._missing()


def is_missing(adapter: Any) -> bool:
    """D129 (B5-recheck): an adapter that is not there -- the unavailable
    placeholder, or ``None`` in its place."""
    return adapter is None or isinstance(adapter, _Unavailable)


@dataclass(frozen=True)
class AdapterSet:
    """Every adapter a real E-6 run needs. The default is all unavailable:
    that is the state of the repository today."""

    trace_source: Any = field(default_factory=UnavailableTraceSource)
    unit_inspector: Any = field(default_factory=UnavailableUnitInspector)
    admission_prober: Any = field(default_factory=UnavailableAdmissionProber)
    p1_journal_reader: Any = field(default_factory=UnavailableP1JournalReader)
    kill_observer: Any = field(default_factory=UnavailableKillObserver)
    run_adapter: Any = field(default_factory=UnavailableRunAdapter)
    fault_adapter: Any = field(default_factory=UnavailableFaultAdapter)
    # D72 (D71-02): the controlled dispatch boundary (e6_observations.DispatchMonitor)
    dispatch_monitor: Any = field(default_factory=lambda: UnavailableDispatchMonitor())

    def missing(self) -> list[str]:
        """The adapters that are still blockers, by name (D129: ``None`` in
        an adapter's place is one)."""
        return sorted(f.name for f in fields(self) if is_missing(getattr(self, f.name)))

    def require(self) -> None:
        """Raise one ``AdapterMissingError`` naming every blocker."""
        gone = self.missing()
        if gone:
            raise AdapterMissingError(", ".join(gone), "; ".join(_NEEDS[n] for n in gone))


def blockers() -> dict[str, str]:
    """Every adapter and what it needs (for reports)."""
    return dict(sorted(_NEEDS.items()))
