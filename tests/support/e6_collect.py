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
    KILL_OUTSIDE_EVERY_WINDOW,
    CaseDef,
    CaseExecution,
    DiagnosticSource,
    KillObservation,
    P1Outcome,
    Probe,
    TraceWindow,
)
from support.e6_evidence import Identity
from support.e6_tracefs import DEFAULT_FORMATS, parse_raw


def describe_failure(exc: BaseException, limit: int = 300) -> str:
    """D78 (D77-03): a failure as reported: its ORIGINAL type and message
    first, then any failure of the clean-up that ran while it was handled
    (kept with it as a note, never replacing it), bounded."""
    text = f"{type(exc).__name__}: {exc}"
    notes = [str(n) for n in getattr(exc, "__notes__", ())]
    if notes:
        text = f"{text} [{'; '.join(notes)}]"
    return text[:limit]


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
    # D68: the approved case instance; a DYNAMIC instance has no receipt
    # before its operation (``receipt == ""``): it is resolved afterwards
    instance_id: str = ""


# D67 (D66-06): the recovery of a collection's side effects
RECOVERY_NONE = "none_needed"
RECOVERY_VERIFIED = "verified"
RECOVERY_UNVERIFIED = "unverified"
MAX_RECOVERY_ATTEMPTS = 2


@dataclass(frozen=True)
class CollectionResult:
    request: CaseRequest
    execution: CaseExecution | None
    blockers: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()
    raw_traces: Mapping[str, RawTrace] = field(default_factory=dict)  # window id -> text
    recovery: str = RECOVERY_NONE  # D66-06: none_needed, verified or unverified
    # D68: a dynamic instance's operation: (record head before, after, the
    # receipt it created or None) -- the harness's view; acceptance re-derives
    # the link from the authenticated record
    allocation: tuple[int, int, str | None] | None = None
    # D126 (P132 #1): the instant up to which this collection read the kill
    # observer (the end of the case's window); ``None``: it never read it
    kills_read_until_ns: int | None = None

    @property
    def complete(self) -> bool:
        return (
            self.execution is not None
            and not self.blockers
            and not self.problems
            and self.recovery != RECOVERY_UNVERIFIED
        )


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
    resolve_receipt: Callable[[str], str | None] | None = None,
    formats: Mapping[str, str] | None = None,
    since_ns: int | None = None,
    outside_since_ns: int | None = None,
) -> CollectionResult:
    """D121 (D117 9 judgment 2): ``formats`` are the print formats PF-01
    saved (``e6_tracefs.formats_of``); none given: ``DEFAULT_FORMATS``.

    D126 (P132 #1): the case's kill window begins at ``since_ns`` -- the
    coordinator gives the instant BEFORE the case's preparation, so that a
    stop made there (FC-01's) is the case's own; none given: here. With
    ``outside_since_ns`` the kills from that instant up to the window's
    beginning -- outside every case's window -- are recorded too, each as
    ``outside_kill``: the judge FAILS them whatever their target."""
    blocked = sorted(required_adapters(case) & set(adapters.missing()))
    if blocked:
        return CollectionResult(
            request, None, blockers=tuple(f"E6_ADAPTER_MISSING: {n}" for n in blocked)
        )
    problems = _check_request(case, request)
    dynamic = request.receipt == ""
    if dynamic and (not request.attempt_id or resolve_receipt is None):
        problems.append("a dynamic instance needs its approved attempt and a receipt resolver")
    if problems:
        return CollectionResult(request, None, problems=tuple(problems))
    receipt = request.receipt
    allocation: tuple[int, int, str | None] | None = None
    trace_needed = "stop_sender" in case.evidence
    # D66-06: recovery responsibility is taken BEFORE each side-effecting
    # call: a call that raises after (part of) its effect, or before its
    # result was delivered, is still recovered
    pending: list[str] = []
    probes: list[Probe] = []
    windows: list[TraceWindow] = []
    p1: dict[str, P1Outcome] = {}
    units: dict[str, str] = {}
    kills: tuple[KillObservation | str, ...] = ()
    invocation_before: str | None = None
    raws: dict[str, RawTrace] = {}
    # kills are observed from here: this case only (D126: from its preparation)
    started_ns = time.monotonic_ns() if since_ns is None else since_ns
    read_until_ns: int | None = None
    try:
        if trace_needed:
            pending.append("trace")
            adapters.trace_source.start(str(request.window_id), TRACE_EVENTS)
        if "watchdog_result" in case.evidence:
            invocation_before = adapters.unit_inspector.invocation_id()
        if case.fault != "none":
            pending.append("fault")
            adapters.fault_adapter.apply(case.fault, request.target)

        def probe() -> None:  # the run decides WHEN: during the stop it exercises
            probes.extend(adapters.admission_prober.probe(op) for op in request.probes)

        head_before = adapters.admission_prober.head() if dynamic else 0
        drive(probe)
        if dynamic and resolve_receipt is not None:
            created = resolve_receipt(str(request.attempt_id))
            allocation = (head_before, int(adapters.admission_prober.head()), created)
            if created is None:
                problems.append("the approved operation created no receipt")
            else:
                receipt = created
        if request.probes and not probes:
            problems.append("the run made no admission probe")
        if trace_needed:
            raw = adapters.trace_source.stop(str(request.window_id))
            pending.remove("trace")  # stopped and read: nothing left open
            raws[str(request.window_id)] = raw
            collector, report = parse_raw(
                raw,
                expected_cpus=request.expected_cpus,
                max_events=request.max_events,
                signal_results=request.signal_results,
                formats=DEFAULT_FORMATS if formats is None else formats,
            )
            problems.extend(f"trace: {p}" for p in report.problems)
            windows.append(
                TraceWindow(
                    str(request.window_id),
                    request.run_id,
                    receipt,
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
        until_ns = time.monotonic_ns()
        kills = tuple(adapters.kill_observer.kills(started_ns, until_ns))
        if outside_since_ns is not None:
            kills += outside_kills(
                adapters.kill_observer, request.run_id, outside_since_ns, started_ns - 1
            )
        read_until_ns = until_ns
    except Exception as exc:  # noqa: BLE001 -- an interrupted collection is reported
        problems.append(f"collection interrupted: {describe_failure(exc)}"[:300])
    finally:
        recovery, failed = recover(case, request, adapters, pending)
        problems.extend(failed)
    if problems:
        return CollectionResult(
            request, None, problems=tuple(problems), recovery=recovery, allocation=allocation
        )
    return CollectionResult(
        request,
        CaseExecution(
            request.run_id,
            case.case_id,
            receipt,
            request.state,
            probes=tuple(probes),
            kills=kills,
            diagnostic=diagnostic,
            traces=tuple(windows),
            p1=p1,
            unit_results=units,
            instance_id=request.instance_id or None,
        ),
        raw_traces=raws,
        recovery=recovery,
        allocation=allocation,
        kills_read_until_ns=read_until_ns,
    )


def outside_kill(run_id: str, target: str) -> KillObservation:
    """D126 (P132 #1): a kill of ``target`` the observer saw outside every
    case's window. Nothing attributes it (no receipt, episode, actor or
    record position is known: ``None`` and 0); its operation is the mark the
    judge reads (``KILL_OUTSIDE_EVERY_WINDOW``)."""
    return KillObservation(run_id, target, None, None, None, None, KILL_OUTSIDE_EVERY_WINDOW, 0)


def outside_kills(
    observer: Any, run_id: str, since_ns: int, until_ns: int
) -> tuple[KillObservation, ...]:
    """The kills in ``[since_ns, until_ns]`` as kills outside every case's
    window (an empty span holds none: the observer is not asked)."""
    if since_ns > until_ns:
        return ()
    return tuple(outside_kill(run_id, t) for t in observer.kills(since_ns, until_ns))


def _verified_absent(probe: Any, *args: str) -> bool:
    """Whether the adapter can SHOW the effect is absent (False otherwise)."""
    query = getattr(probe, "is_active", None)
    if query is None:
        return False
    try:
        return query(*args) is False
    except Exception:  # noqa: BLE001 -- an unanswered query proves nothing
        return False


def _undo(undo: Any, check: Any, args: tuple[str, ...], what: str) -> str | None:
    """Bounded, idempotent recovery of one effect: at most
    ``MAX_RECOVERY_ATTEMPTS`` undo calls, then the adapter must show the
    effect absent. A problem text when that cannot be shown."""
    last = ""
    for _ in range(MAX_RECOVERY_ATTEMPTS):
        try:
            undo(*args)
        except Exception as exc:  # noqa: BLE001 -- recorded; absence still checked
            last = f"{type(exc).__name__}"
        if _verified_absent(check, *args):
            return None
    return f"{what} not shown recovered" + (f" ({last})" if last else "")


def _recovery_view(adapter: Any) -> Any:
    """D117 (C02 T18-F2): the adapter as recovery calls it -- outside the
    coordinator's work budget (``recovery_view`` of a metered adapter), the
    adapter itself otherwise."""
    return getattr(adapter, "recovery_view", adapter)


def recover(
    case: CaseDef, request: CaseRequest, adapters: AdapterSet, pending: list[str]
) -> tuple[str, list[str]]:
    """D66-06: undo every effect whose responsibility was taken -- whether
    the call completed, failed part-way or never returned -- and VERIFY it
    undone through the adapter's own query (``is_active``). Idempotent:
    calling it again on recovered effects changes nothing. (recovery state,
    problems): unverified when any effect cannot be shown undone."""
    if not pending:
        return RECOVERY_NONE, []
    problems: list[str] = []
    if "fault" in pending:
        problem = _undo(
            adapters.fault_adapter.restore,
            adapters.fault_adapter,
            (case.fault, request.target),
            "the fault",
        )
        if problem:
            problems.append(problem)
    if "trace" in pending:
        # D117 (C02 T18-F2): the recovery's stop is never refused by the work
        # budget (a metered stop left the window open once the time was used)
        trace = _recovery_view(adapters.trace_source)
        problem = _undo(
            trace.stop,
            trace,
            (str(request.window_id),),
            "the trace window",
        )
        if problem:
            problems.append(problem)
    pending.clear()
    return (RECOVERY_UNVERIFIED if problems else RECOVERY_VERIFIED), problems


def describe(result: CollectionResult) -> dict[str, Any]:
    """A plain, reportable view of one collection."""
    return {
        "case": result.request.case_id,
        "receipt": result.request.receipt,
        "complete": result.complete,
        "blockers": list(result.blockers),
        "problems": list(result.problems),
    }
