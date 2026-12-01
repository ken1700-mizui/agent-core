"""W9 (provisional): the harness that collects ONE case's original evidence
from an ``AdapterSet`` (``e6_adapters``) into a ``CaseExecution``
(``e6_cases``).

Environment-independent orchestration only; every observation comes from
an adapter. Order, per case:

1. the case's required adapters are checked FIRST: a missing one is a
   named blocker and nothing is collected (no observation is invented);
2. the trace window is started (when the case needs one) and the unit's
   invocation is read before anything changes;
3. the fault is applied through the fault adapter (``none`` applies none);
4. ``drive(probe)`` advances the synthetic or real run and calls
   ``probe()`` while the stop it exercises is under way (the admission
   probes are bound to record positions, so WHEN matters);
5. the stop of the trace window, unit results, P1's journal and the
   observed kills are collected;
6. ALWAYS, also after a failure: the fault is restored and an open trace
   window is stopped. A failed restoration is a problem of the result,
   never swallowed.

Every observation is bound to the request (run, case, receipt, target,
attempt, boot, trace window); an observation of anything else makes the
collection fail. A result with problems or blockers carries no execution:
it is never a partial PASS.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from support.e6_adapters import AdapterSet, RawTrace
from support.e6_cases import (
    CaseDef,
    CaseExecution,
    DiagnosticSource,
    P1Outcome,
    Probe,
    TraceWindow,
)
from support.e6_evidence import Identity
from support.e6_tracefs import parse_raw

TRACE_EVENTS = (
    "cgroup:cgroup_rmdir",
    "cgroup:cgroup_attach_task",
    "sched:sched_process_fork",
    "sched:sched_process_exit",
    "signal:signal_generate",
)

# which adapter each kind of evidence needs (``removal`` needs a diagnostic
# SOURCE, given with the request; ``basis``/``supporting``/``invocation``
# come from the main record itself)
NEEDS: dict[str, str] = {
    "refusal": "admission_prober",
    "refusal_after_restart": "admission_prober",
    "stop_sender": "trace_source",
    "watchdog_result": "unit_inspector",
    "p1_outcome_unknown": "p1_journal_reader",
}
ALWAYS = ("admission_prober", "kill_observer")  # every stop is probed; kills observed


@dataclass(frozen=True)
class CaseRequest:
    """What one case execution must be bound to (fixed before it runs)."""

    run_id: str
    case_id: str
    receipt: str
    state: str
    target: str
    boot_id: str
    attempt_id: str | None = None
    window_id: str | None = None
    cgroup_id: int | None = None
    members_at_start: frozenset[tuple[int, int]] = frozenset()
    known_at_start: Mapping[str, Identity] = field(default_factory=dict)
    known_at_end: Mapping[str, Identity] = field(default_factory=dict)
    expected_cpus: frozenset[int] = frozenset()
    max_events: int = 4096
    probes: tuple[str, ...] = ("reserve",)
    # D67 (D66-04): the old Supervisor's processes at the start (SV-02), and
    # the qualified meaning of ``signal_generate``'s ``res`` (none: unknown)
    supervisor_members: frozenset[tuple[int, int]] = frozenset()
    signal_results: Mapping[int, str] = field(default_factory=dict)


@dataclass(frozen=True)
class CollectionResult:
    request: CaseRequest
    execution: CaseExecution | None
    blockers: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()
    raw_traces: Mapping[str, RawTrace] = field(default_factory=dict)  # window id -> text

    @property
    def complete(self) -> bool:
        return self.execution is not None and not self.blockers and not self.problems


def required_adapters(case: CaseDef) -> frozenset[str]:
    needed = set(ALWAYS) | {NEEDS[e] for e in case.evidence if e in NEEDS}
    if case.fault != "none":
        needed.add("fault_adapter")
    return frozenset(needed)


def _check_request(case: CaseDef, request: CaseRequest) -> list[str]:
    problems = []
    if request.case_id != case.case_id:
        problems.append("the request is for another case")
    if request.state not in case.states:
        problems.append(f"{case.case_id} is not run in {request.state}")
    if "stop_sender" in case.evidence and (
        request.window_id is None or request.cgroup_id is None or not request.expected_cpus
    ):
        problems.append("a stop-sender case needs its trace window, cgroup and CPUs")
    if "p1_outcome_unknown" in case.evidence and not request.attempt_id:
        problems.append("a P1 case needs its attempt")
    return problems


def collect_case_execution(
    case: CaseDef,
    request: CaseRequest,
    adapters: AdapterSet,
    *,
    drive: Callable[[Callable[[], None]], None],
    diagnostic: DiagnosticSource | None = None,
) -> CollectionResult:
    blocked = sorted(required_adapters(case) & set(adapters.missing()))
    if blocked:
        return CollectionResult(
            request, None, blockers=tuple(f"E6_ADAPTER_MISSING: {n}" for n in blocked)
        )
    problems = _check_request(case, request)
    if problems:
        return CollectionResult(request, None, problems=tuple(problems))
    trace_needed = "stop_sender" in case.evidence
    window_open = fault_applied = False
    probes: list[Probe] = []
    windows: list[TraceWindow] = []
    p1: dict[str, P1Outcome] = {}
    units: dict[str, str] = {}
    kills: tuple[str, ...] = ()
    invocation_before: str | None = None
    raws: dict[str, RawTrace] = {}
    started_ns = time.monotonic_ns()  # kills are observed from here: this case only
    try:
        if trace_needed:
            adapters.trace_source.start(str(request.window_id), TRACE_EVENTS)
            window_open = True
        if "watchdog_result" in case.evidence:
            invocation_before = adapters.unit_inspector.invocation_id()
        if case.fault != "none":
            adapters.fault_adapter.apply(case.fault, request.target)
            fault_applied = True

        def probe() -> None:  # the run decides WHEN: during the stop it exercises
            probes.extend(adapters.admission_prober.probe(op) for op in request.probes)

        drive(probe)
        if request.probes and not probes:
            problems.append("the run made no admission probe")
        if trace_needed:
            raw = adapters.trace_source.stop(str(request.window_id))
            window_open = False
            raws[str(request.window_id)] = raw
            collector, report = parse_raw(
                raw,
                expected_cpus=request.expected_cpus,
                max_events=request.max_events,
                signal_results=request.signal_results,
            )
            problems.extend(f"trace: {p}" for p in report.problems)
            windows.append(
                TraceWindow(
                    str(request.window_id),
                    request.run_id,
                    request.receipt,
                    request.boot_id,
                    int(request.cgroup_id or 0),
                    collector,
                    request.members_at_start,
                    request.known_at_start,
                    request.known_at_end,
                    supervisor_members=request.supervisor_members,
                )
            )
        if invocation_before is not None:
            result = adapters.unit_inspector.result_of(invocation_before)
            if result is not None:
                units[invocation_before] = result
        if "p1_outcome_unknown" in case.evidence:
            found = dict(adapters.p1_journal_reader.outcomes([str(request.attempt_id)]))
            stray = sorted(set(found) - {request.attempt_id})
            if stray or any(o.attempt_id != k for k, o in found.items()):
                problems.append("P1 outcomes of another attempt were returned")
            p1 = {k: v for k, v in found.items() if k == request.attempt_id}
        kills = tuple(adapters.kill_observer.kills(started_ns, time.monotonic_ns()))
    except Exception as exc:  # noqa: BLE001 -- an interrupted collection is reported
        problems.append(f"collection interrupted: {type(exc).__name__}: {exc}"[:300])
    finally:
        problems.extend(_clean_up(case, request, adapters, fault_applied, window_open))
    if problems:
        return CollectionResult(request, None, problems=tuple(problems))
    return CollectionResult(
        request,
        CaseExecution(
            request.run_id,
            case.case_id,
            request.receipt,
            request.state,
            probes=tuple(probes),
            kills=kills,
            diagnostic=diagnostic,
            traces=tuple(windows),
            p1=p1,
            unit_results=units,
        ),
        raw_traces=raws,
    )


def _clean_up(
    case: CaseDef, request: CaseRequest, adapters: AdapterSet, fault: bool, window: bool
) -> list[str]:
    problems = []
    if fault:
        try:
            adapters.fault_adapter.restore(case.fault, request.target)
        except Exception as exc:  # noqa: BLE001 -- reported, never swallowed
            problems.append(f"the fault was not restored: {type(exc).__name__}")
    if window:
        try:
            adapters.trace_source.stop(str(request.window_id))
        except Exception as exc:  # noqa: BLE001 -- reported, never swallowed
            problems.append(f"the trace window was not stopped: {type(exc).__name__}")
    return problems


def describe(result: CollectionResult) -> dict[str, Any]:
    """A plain, reportable view of one collection."""
    return {
        "case": result.request.case_id,
        "receipt": result.request.receipt,
        "complete": result.complete,
        "blockers": list(result.blockers),
        "problems": list(result.problems),
    }
