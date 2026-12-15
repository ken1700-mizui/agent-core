"""W10 (provisional): the whole-run coordinator of a SYNTHETIC E-6 run.

From an approved-style RunSpec and a plan of case executions it:

1. checks the spec is still its approved document (nothing runs otherwise);
2. reconciles the plan with the manifest at the RECEIPT level -- every
   manifest receipt planned exactly once, nothing planned outside it, no
   duplicate case/receipt and no duplicate trace window (duplicates and
   unexpected entries are never executed);
3. checks every adapter the planned cases and the lifecycle need (a missing
   one blocks the whole run: nothing is executed or invented);
4. runs each case inside the existing bounded lifecycle
   (``e6_evidence.bounded_run``: protection first, verified clean-up), and
   records the emergency-stop state and the clean-up outcome of each;
5. collects the case's original evidence (``e6_collect``);
6. builds ``RunEvidence`` and calls ``accept_e6``;
7. reports EVERY outcome: a failed, blocked, duplicate, unexpected, missing
   or emergency case is a row of the report and keeps the run from PASS.

It reconciles the plan at the receipt level in FRONT of execution (nothing
unexpected or duplicated is ever run). Since D67 (D66-02) ``accept_e6``
itself also reconciles receipts and rejects duplicate trace windows: the
coordinator is no longer the only protection.

An emergency intervention is never the supervisor meeting its deadline
(``e6_evidence.emergency_stop_is_not_evidence``): a case during which the
external stop fired FAILS.

D67 (D66-05, D66-06): a RUN-LEVEL safety disposition. Each case ends in one
of: ``clean``; ``ordinary_failure`` (it failed, its clean-up and recovery
verified, the protection disarmed); ``unsafe`` (clean-up unverified, an arm
or disarm of unknown outcome, an unknown emergency state); ``emergency``
(the external stop fired for THIS case's token); ``incomplete_recovery``
(a collection side effect not shown undone). After any of the last three
NO further case is prepared, armed or started: the remaining cases are
reported ``unexecuted`` and the protection that was not verified released
stays armed. ``prepare``, ``drive`` and each probe go through a gate on the
case's ``BoundedRun`` (operations, output and time checked BEFORE each
step; a step that returns late is a contract violation DETECTED after the
return -- the enforcement is the external protection). The run's deadline
is the sum of the planned cases' approved durations and the finalization
bound: a case that cannot fit is never started. The finalization (sealing)
runs inside its own protected lifecycle with a GIVEN bound (none is in the
approved RunSpec yet: an owner decision). A clean-up failure never yields
PASS.
"""

from __future__ import annotations

import copy
import inspect
import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields, is_dataclass, replace
from pathlib import Path, PurePath
from typing import Any

from agent_core_broker.launch_args import supervision_problem
from support.e6_adapters import AdapterSet, UnavailableKillObserver, _Unavailable, is_missing
from support.e6_cases import (
    CASES,
    CaseExecution,
    DiagnosticSource,
    RunEvidence,
    accept_e6,
    binding_of,
    diagnostic_collection_id,
)
from support.e6_collect import (
    RECOVERY_UNVERIFIED,
    CaseRequest,
    CollectionResult,
    collect_case_execution,
    describe_failure,
    outside_kills,
)
from support.e6_collect import required_adapters as case_adapters
from support.e6_evidence import (
    FAIL,
    PASS,
    UNCONFIRMED,
    BoundedRun,
    BoundExceededError,
    BoundsError,
    CleanupIncompleteError,
    ContractViolationError,
    ProtectionStateUnknownError,
    RunBounds,
    RunSpec,
    Verdict,
    bounded_run,
    emergency_stop_is_not_evidence,
)
from support.e6_harness import observe_independent
from support.e6_independent import IndependentExecution, judge_independent
from support.e6_judged import PlannedJudgment
from support.e6_lifecycle import collector_ns, observe_lifecycle, observe_run
from support.e6_observations import (
    CollectorTrust,
    DispatchAuthorization,
    ObservationError,
    TrustedCollector,
    identify,
    phase_at,
)
from support.e6_p1_journal import P1EvidenceError, reading_of, reconstruct
from support.e6_probes import AllocationProber
from support.e6_tracefs import formats_of

BLOCKED = "BLOCKED"
CLEAN = "clean"
ORDINARY = "ordinary_failure"
UNSAFE = "unsafe"
EMERGENCY = "emergency"
INCOMPLETE_RECOVERY = "incomplete_recovery"
HALTING = frozenset({UNSAFE, EMERGENCY, INCOMPLETE_RECOVERY})
# W13 (8494cd0), D72 (D71-07): a judged case whose evidence is complete only
# after the finalization (the diagnostic collection is sealed there): its
# row is judged by the final acceptance alone, and its evidence -- with the
# completed collection's content -- is observed only after the finalization
DEFERRED = "DEFERRED"
JUDGED_AFTER_FINALIZATION = frozenset({"DIAG-01"})


@dataclass(frozen=True)
class PlannedCase:
    request: CaseRequest
    drive: Callable[[Callable[[], None]], None]
    diagnostic: bool = False  # bind the run's diagnostic source as the removal evidence
    prepare: Callable[[], Any] | None = None  # inside the protected lifecycle, first
    # D68: a DYNAMIC instance's receipt, resolved from its approved attempt
    # after the operation (the harness's view; acceptance re-derives it)
    resolve: Callable[[str], str | None] | None = None


@dataclass(frozen=True)
class CaseOutcome:
    case_id: str
    receipt: str
    status: str  # collected, blocked, failed, duplicate, unexpected, missing, emergency,
    # unexecuted (D67: the run halted, or the case could not fit the run's deadline)
    reasons: tuple[str, ...] = ()
    collection: CollectionResult | None = None
    cleanup_verified: bool | None = None
    disposition: str | None = None  # D67: clean, ordinary_failure, unsafe, emergency, ...
    token: str | None = None  # D67: the protection this case armed
    verdict: str | None = None  # D67 (D66-10 C): a judged case's verdict


@dataclass(frozen=True)
class RunReport:
    run_id: str
    spec_digest: str
    verdict: str
    reasons: tuple[str, ...]
    outcomes: tuple[CaseOutcome, ...]
    acceptance: Verdict | None = None
    missing_adapters: tuple[str, ...] = ()
    extra: Mapping[str, Any] = field(default_factory=dict)
    disposition: str = CLEAN  # D67: the run's safety disposition
    halted_after: str | None = None  # D67: the case after which nothing ran
    evidence: Any = None  # D70: the RunEvidence judged (original evidence, for the export)

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "spec_digest": self.spec_digest,
            "verdict": self.verdict,
            "disposition": self.disposition,
            "halted_after": self.halted_after,
            "reasons": list(self.reasons),
            "missing_adapters": list(self.missing_adapters),
            "acceptance": None
            if self.acceptance is None
            else {"result": self.acceptance.result, "reasons": list(self.acceptance.reasons)},
            "outcomes": [
                {
                    "case": o.case_id,
                    "receipt": o.receipt,
                    "status": o.status,
                    "reasons": list(o.reasons),
                    "cleanup_verified": o.cleanup_verified,
                    "disposition": o.disposition,
                    "verdict": o.verdict,
                }
                for o in self.outcomes
            ],
        }


@dataclass
class _Tracked:
    """The run adapter, recording every protection token it hands out, so
    an emergency is tied to the case (and token) that armed it."""

    inner: Any
    tokens: list[str] = field(default_factory=list)
    # D74 (D73-03): each token's protection as the calls actually happened
    clock: Callable[[], float] | None = None
    protection: dict[str, dict[str, Any]] = field(default_factory=dict)
    # D76 (D75C-06): the protection times on the COLLECTOR's clock (the
    # lifecycle intervals they must lie within are on that clock)
    ns: Callable[[], int] | None = None
    # D119 (P117 F2): the tokens whose disarm ``bounded_run`` reached and the
    # adapter confirmed -- ``bounded_run`` disarms only after it verified the
    # clean-up in time, so a release here IS its verified clean-up
    released: list[str] = field(default_factory=list)

    def _ns(self) -> int | None:
        if self.ns is not None:
            return int(self.ns())
        return None if self.clock is None else int(self.clock() * 1e9)

    def arm_emergency_stop(self, until: float) -> str:
        token = self.inner.arm_emergency_stop(until)
        if token:
            self.tokens.append(str(token))
            self.protection[str(token)] = {"token": str(token), "armed_ns": self._ns()}
        return token  # type: ignore[no-any-return]

    def apply_limits(self, bounds: Any, deadline: float) -> Any:
        return self.inner.apply_limits(bounds, deadline)

    def execute(self, operation: str, payload: bytes, deadline: float, max_out: int) -> bytes:
        return self.inner.execute(operation, payload, deadline, max_out)  # type: ignore[no-any-return]

    def cleanup(self, deadline: float) -> Any:
        current = self.protection.get(self.tokens[-1]) if self.tokens else None
        try:
            result = self.inner.cleanup(deadline)
        except Exception:
            if current is not None:
                current.update(cleanup_ns=self._ns(), cleanup_ok=False)
            raise
        if current is not None:
            current.update(cleanup_ns=self._ns(), cleanup_ok=result is True)
        return result

    def disarm_emergency_stop(self, token: str) -> Any:
        result = self.inner.disarm_emergency_stop(token)
        if result is True:  # recorded first: nothing below can lose it
            self.released.append(str(token))
        if str(token) in self.protection:
            self.protection[str(token)]["disarmed_ns"] = self._ns()
        return result


def _emergency_fired(adapter: Any, token: str | None) -> bool | None:
    """Whether the external stop of ``token`` fired; None when unknown (no
    token, no per-token query, or no answer)."""
    probe = getattr(adapter, "emergency_fired", None)
    if probe is None or token is None:
        return None
    try:
        answer = probe(token)
    except Exception:  # noqa: BLE001 -- unknown, reported by the caller
        return None
    return answer if isinstance(answer, bool) else None


# D70 (D69-07): bounded, deterministic accounting of a step's output: an
# unsupported, cyclic or too deep structure is refused, and the count stops
# as soon as the bound is passed -- nothing is serialized without limit
MAX_OUTPUT_DEPTH = 16
MAX_OUTPUT_ITEMS = 10_000


def output_size(value: Any, limit: int) -> int:
    """The bytes ``value`` counts against an output bound: bytes and text
    by length (text in UTF-8), numbers and booleans by a fixed small size,
    containers and dataclasses by their keys and items. Raises
    ``ContractViolationError`` on an unsupported type, a structure deeper
    than ``MAX_OUTPUT_DEPTH`` (cycles included), more than
    ``MAX_OUTPUT_ITEMS`` items, or a total above ``limit``."""
    total = 0
    items = 0
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        v, depth = stack.pop()
        items += 1
        if items > MAX_OUTPUT_ITEMS:
            raise ContractViolationError("the output has too many items")
        if depth > MAX_OUTPUT_DEPTH:
            raise ContractViolationError("the output is too deep (or cyclic)")
        if v is None:
            size = 0
        elif isinstance(v, bool):
            size = 1
        elif isinstance(v, int):
            size = (v.bit_length() + 7) // 8 + 1
        elif isinstance(v, float):
            size = 8
        elif isinstance(v, (bytes, bytearray, memoryview)):
            size = len(v)
        elif isinstance(v, str):
            size = len(v) if len(v) > limit else len(v.encode())
        elif isinstance(v, PurePath):
            size = len(str(v))
        elif isinstance(v, Mapping):
            size = 2
            for k, item in v.items():
                stack.append((k, depth + 1))
                stack.append((item, depth + 1))
        elif isinstance(v, (list, tuple, set, frozenset)):
            size = 2
            stack.extend((item, depth + 1) for item in v)
        elif is_dataclass(v) and not isinstance(v, type):
            size = 2
            stack.extend((getattr(v, f.name), depth + 1) for f in fields(v))
        else:
            raise ContractViolationError(f"an unsupported output type {type(v).__name__}")
        total += size
        if total > limit:
            raise ContractViolationError("the output is larger than its bound")
    return total


@dataclass
class _Gate:
    """D66-05, D70 (D69-07): every coordinator-invoked step, and every
    adapter call made inside a case (``_Metered``), on the case's budget.
    BEFORE each step: the approved operation count, the case's time and the
    run's absolute limit. After the return: a late return and the output
    (bounded accounting) are DETECTED -- that is not enforcement; the
    external protection is."""

    run: BoundedRun
    clock: Callable[[], float]
    run_limit: float  # the absolute time no work of this phase may pass

    def step(self, name: str, fn: Callable[[], Any], weight: int = 1) -> Any:
        bounds = self.run.bounds
        if self.run.operations + weight > bounds.max_operations:
            raise BoundExceededError(f"operations: {name} would exceed the approved count")
        if self.run.left() <= 0 or self.clock() >= self.run_limit:
            raise BoundExceededError(f"duration: no time left for {name}")
        self.run.operations += weight
        out = fn()
        if self.clock() > min(self.run.work_end, self.run_limit):
            raise ContractViolationError(
                f"{name} returned after its deadline (detected after the return; "
                "the external protection is the enforcement)"
            )
        size = output_size(out, bounds.max_output_bytes - self.run.output_bytes)
        self.run.output_bytes += size
        return out


# recovery and its verification are never refused by the work budget
_UNMETERED = frozenset({"restore", "is_active", "events"})


class _Metered:
    """D70 (D69-07): an adapter whose every call is a gate step (counted,
    checked before, accounted after)."""

    def __init__(self, inner: Any, gate: _Gate, label: str) -> None:
        self._inner, self._gate, self._label = inner, gate, label

    @property
    def recovery_view(self) -> Any:
        """D117 (C02 T18-F2): the adapter for recovery (``e6_collect.recover``):
        never refused by the work budget, like ``restore`` and ``is_active``."""
        return self._inner

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._inner, name)
        if name in _UNMETERED or not callable(attr):
            return attr

        def call(*args: Any, **kwargs: Any) -> Any:
            return self._gate.step(f"{self._label}.{name}", lambda: attr(*args, **kwargs))

        return call


def _metered(adapters: AdapterSet, gate: _Gate) -> AdapterSet:
    """Every available adapter but the run adapter behind the gate (an
    unavailable one stays as it is, so it is still reported missing)."""
    changes = {
        f.name: _Metered(getattr(adapters, f.name), gate, f.name)
        for f in fields(adapters)
        if f.name not in ("run_adapter", "dispatch_monitor")  # never metered: observation only
        and not isinstance(getattr(adapters, f.name), _Unavailable)
    }
    return replace(adapters, **changes)


def _describe(exc: BaseException) -> str:
    return describe_failure(exc)  # D78 (D77-03): the original first, its notes kept


def _dispose(
    failure: BaseException | None, token: str | None, tracked: _Tracked
) -> tuple[str, list[str]]:
    """D70 (D69-04): the ONE safety disposition of a protected lifecycle
    (cases, receipt-independent executions, finalization). The emergency
    state of the lifecycle's own token is established FIRST, whatever
    happened; only then a clean-up or protection failure (unsafe), an
    unknown emergency state (unsafe), and only last an ordinary failure."""
    reasons: list[str] = []
    fired = _emergency_fired(tracked.inner, token)
    if failure is not None:
        reasons.append(_describe(failure))
    if fired:
        verdict = emergency_stop_is_not_evidence("harness_emergency_stop")
        return EMERGENCY, [*verdict.reasons, *reasons]
    if isinstance(failure, (CleanupIncompleteError, ProtectionStateUnknownError)):
        return UNSAFE, reasons
    if fired is None:
        return UNSAFE, [*reasons, "the emergency-stop state is unknown"]
    if failure is not None:
        return ORDINARY, reasons
    return CLEAN, reasons


def _protected(
    bounds: RunBounds,
    tracked: _Tracked,
    clock: Callable[[], float],
    run_limit: float,
    body: Callable[[_Gate], Any],
    *,
    collector: TrustedCollector | None = None,
    name: str = "",
    phase: str = "case",
) -> tuple[Any, str, list[str], str | None, BaseException | None]:
    """One protected lifecycle and its disposition: (the body's result or
    None, disposition, reasons, the token it armed, the failure -- D117). D72 (D71-05): with a
    ``collector``, the lifecycle and its disposition are observed as
    original evidence for the whole-run verdict."""
    before = len(tracked.tokens)
    releases = len(tracked.released)
    # D76 (D75C-06): the lifecycle's own start, recorded retrospectively
    # when it ends, on the collector's clock (the stream's chronology is
    # the collector's recording order, checked on completion)
    started = collector_ns(collector) if collector is not None else int(clock() * 1e9)
    result: Any = None
    failure: BaseException | None = None
    try:
        with bounded_run(bounds, tracked, clock) as run:
            result = body(_Gate(run, clock, run_limit))
    except BaseException as exc:  # noqa: BLE001 -- disposed below; an interruption raised again
        failure = exc
    token = tracked.tokens[-1] if len(tracked.tokens) > before else None
    disposition, reasons = _dispose(failure, token, tracked)
    # D117 (C02 T18-F3): an interruption (a ``BaseException`` that is not an
    # ``Exception``, also one the clean-up turned into its own failure) is
    # disposed and observed like any failure, then raised again below
    interruption = _interruption(failure)
    if interruption is not None and disposition == CLEAN:
        disposition = ORDINARY
    if collector is not None:
        try:
            observe_lifecycle(
                collector, name, phase=phase, disposition=disposition, token=token,
                emergency=_emergency_fired(tracked.inner, token), started_ns=started,
                reasons=reasons, protection=tracked.protection.get(token) if token else None,
            )  # fmt: skip
        except ObservationError as exc:  # recorded; never a clean lifecycle
            reasons.append(f"the lifecycle was not observed: {exc}")
            if disposition == CLEAN:
                disposition = ORDINARY
    if interruption is not None:
        # D119 (P117 F2): the clean-up of an interrupted lifecycle is verified
        # only when ``bounded_run`` released its protection (it disarms only
        # after a clean-up verified in time); an interruption inside the
        # clean-up, the disarm or the arm leaves it unverified (the default)
        released = token is not None and token in tracked.released[releases:]
        interruption.e6_lifecycle = _Interrupted(  # type: ignore[attr-defined]
            disposition, tuple(reasons), token, released
        )
        raise interruption
    return result, disposition, reasons, token, failure


@dataclass(frozen=True)
class _Interrupted:
    """D117 (T18-F3): what the interrupted lifecycle was disposed as."""

    disposition: str
    reasons: tuple[str, ...]
    token: str | None
    cleanup_verified: bool


def _interruption(failure: BaseException | None) -> BaseException | None:
    """D117 (T18-F3): the interruption in ``failure`` or its causes (a
    ``BaseException`` that is not an ``Exception``: ``KeyboardInterrupt``,
    ``SystemExit``, ...), or None. Bounded walk (cycles and depth)."""
    seen: set[int] = set()
    current = failure
    while current is not None and id(current) not in seen and len(seen) < 64:
        if not isinstance(current, Exception):
            return current
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return None


def _key(r: CaseRequest) -> tuple[str, str]:
    """A planned execution's identity: its receipt, or (dynamic) its
    approved attempt."""
    return (r.instance_id, r.receipt or f"attempt:{r.attempt_id}")


def _reconcile(
    spec: RunSpec, plan: Sequence[PlannedCase], judged: Sequence[PlannedJudgment]
) -> tuple[list[PlannedCase], list[PlannedJudgment], list[CaseOutcome]]:
    """D68, D70: the plan against the APPROVED population, before anything
    runs: each entry names its approved instance; each fixed receipt and
    EACH approved receipt-creating attempt of a dynamic instance exactly
    once (D69-01); receipt-independent instances through ``judged`` exactly
    once. Duplicates and unexpected entries never run; unplanned instances
    and attempts are reported missing."""
    assert spec.population is not None
    pop = spec.population
    outcomes: list[CaseOutcome] = []
    keys = Counter(_key(p.request) for p in plan)
    windows = Counter(p.request.window_id for p in plan if p.request.window_id is not None)
    runnable: list[PlannedCase] = []
    for p in plan:
        r = p.request
        inst = pop.instances.get(r.instance_id)
        attempts = (
            {a.bind_value for a in pop.slots_of(inst.instance_id) if a.side_effects == "receipt"}
            if inst is not None
            else set()
        )
        if keys[_key(r)] > 1:
            outcomes.append(CaseOutcome(r.case_id, r.receipt, "duplicate", ("planned twice",)))
        elif r.window_id is not None and windows[r.window_id] > 1:
            outcomes.append(
                CaseOutcome(
                    r.case_id, r.receipt, "duplicate", (f"trace window {r.window_id} twice",)
                )
            )
        elif (
            inst is None
            or inst.case_id != r.case_id
            or r.run_id != spec.run_id
            or (inst.category == "fixed" and r.receipt not in inst.receipts)
            or (inst.category == "dynamic" and (r.receipt or r.attempt_id not in attempts))
            or inst.category == "independent"
        ):
            outcomes.append(
                CaseOutcome(r.case_id, r.receipt, "unexpected", ("not an approved instance",))
            )
        else:
            runnable.append(p)
    planned = {_key(p.request) for p in plan}
    counts = Counter(j.instance_id for j in judged)
    runnable_judged: list[PlannedJudgment] = []
    for j in judged:
        inst = pop.instances.get(j.instance_id)
        if counts[j.instance_id] > 1:
            outcomes.append(CaseOutcome(j.instance_id, "-", "duplicate", ("planned twice",)))
        elif inst is None or inst.category != "independent":
            outcomes.append(
                CaseOutcome(j.instance_id, "-", "unexpected", ("not an approved judged instance",))
            )
        else:
            runnable_judged.append(j)
    for inst in pop.instances.values():
        if inst.category == "fixed":
            for receipt in inst.receipts:
                if (inst.instance_id, receipt) not in planned:
                    outcomes.append(
                        CaseOutcome(inst.case_id, receipt, "missing", ("never planned",))
                    )
        elif inst.category == "dynamic":
            for a in pop.slots_of(inst.instance_id):
                if a.side_effects == "receipt" and (
                    (inst.instance_id, f"attempt:{a.bind_value}") not in planned
                ):
                    outcomes.append(
                        CaseOutcome(
                            inst.case_id, f"attempt:{a.bind_value}", "missing", ("never planned",)
                        )
                    )
        elif counts[inst.instance_id] == 0:
            outcomes.append(
                CaseOutcome(inst.case_id, inst.instance_id, "missing", ("never planned",))
            )
    return runnable, runnable_judged, outcomes


def run_e6(
    spec: RunSpec,
    plan: Sequence[PlannedCase],
    *,
    adapters: AdapterSet,
    record_path: Path,
    key: bytes,
    facts: Mapping[str, Any],
    clock: Callable[[], float],
    finish: Callable[[], None],
    judged: Sequence[PlannedJudgment] = (),
    trust: CollectorTrust | None = None,
    preflight_ledger: Mapping[str, Any] | None = None,
) -> RunReport:
    """One synthetic run, start to report. D68: the run's deadline, its
    preparation budget and its finalization bound come ONLY from the
    approved RunSpec (``run_bounds``); a spec without them, or without an
    approved population, is refused. D70: the run needs the trust source of
    its collector (``trust``, handed over by the launcher -- synthetic in
    the tests); without one nothing runs. ONE absolute deadline is fixed at
    the start (start + ``total_s``); every phase is derived from it with
    the finalization reserved; nothing re-arms beyond it. ``finish`` ends
    the run (the supervisor releases its record, collections are sealed)
    inside the approved finalization bound, before any evidence is judged.

    D119 (P117 F1): wherever the run is interrupted (or fails: any
    ``BaseException``), from its start to its acceptance, the SAME exception
    is raised again with a report attached (``e6_report``) and ``finish`` has
    been called exactly once (``_ended``); an interruption of the cases keeps
    its D117 report (the interrupted case, the halted finalization).

    D121 (W62 D-13): ``preflight_ledger`` is the out-of-VM operator's record
    (W53: PF-10's manifest digest, PF-11's procedure digests), handed in
    apart from ``facts`` and judged with them; without it PF-10 and PF-11
    are UNCONFIRMED. The export carries only its fingerprint. D121 (D117 9
    judgment 2): every trace window is read with the print formats PF-01
    saved (``e6_tracefs.formats_of``).

    D121 (D119 decision 2): a return after the run started (its trusted
    collector, from which on permits are used, records opened, containers
    made) has called ``finish`` exactly once: when the finalization did not
    call it (it could not start by the deadline, or its gate refused the
    step), ``run_e6`` calls it after the finalization and says so
    (``LATE_FINISH``); a failure of it is raised with the report. A return
    before the start (the specification changed, no bounds or population,
    no trust, a missing adapter, the preparation's budget) calls nothing and
    reports why."""
    # D127 (P133 #1): the kills are counted from the run's start (nothing of
    # ``run_e6`` precedes this instant)
    progress = _Progress(kills_unread_ns=time.monotonic_ns())
    # D128 (B5): no reading of the kills waits for its observer without end
    adapters = _kills_time_limited(adapters)
    # D130: nor any other call that would keep the run from ending
    adapters = _calls_time_limited(adapters)
    once = _Once(finish)
    try:
        report = _run_e6(
            spec, plan, adapters=adapters, record_path=record_path, key=key, facts=facts,
            clock=clock, finish=once, judged=judged, trust=trust, progress=progress,
            preflight_ledger=preflight_ledger,
        )  # fmt: skip
    except BaseException as failure:
        _ended(failure, spec, plan, judged, progress, once)
        raise
    if progress.collector is None or once.entered:
        return report  # not started (nothing to finish), or finished once
    report = replace(report, reasons=(*report.reasons, LATE_FINISH))
    try:
        once()
    except BaseException as failure:
        failure.e6_report = replace(  # type: ignore[attr-defined]
            report, reasons=(*report.reasons, f"the run's finish failed: {_describe(failure)}")
        )
        raise
    report = _kills_of_a_late_finish(report, adapters.kill_observer, spec.run_id, progress)
    return report


# D121 (D119 decision 2): the reason of a started run whose finalization did
# not call ``finish`` (``run_e6`` called it after the finalization)
LATE_FINISH = "the run's finish was called after the finalization did not call it"


@dataclass
class _Once:
    """D119 (P117 F1): the run's ``finish``, called at most once; ``entered``
    from its first call (also when it failed: a release is never repeated)."""

    finish: Callable[[], None]
    entered: bool = False

    def __call__(self) -> None:
        if self.entered:
            return
        self.entered = True
        self.finish()


@dataclass
class _Progress:
    """D119 (P117 F1): how far the run got, for the report of a failure
    outside the cases (before them, in the finalization, the seal or the
    acceptance)."""

    rows: list[CaseOutcome] | None = None  # the run's rows, once reconciled
    planned: list[tuple[str, str]] = field(default_factory=list)
    initial: int = 0
    collector: TrustedCollector | None = None
    where: str = "the preparation"
    # D126 (P132 #1), D127 (P133 #1): the first instant whose kills nobody
    # has read yet -- the run's start, then one past each reading that an
    # execution carries (a collected case's) and each final reading
    kills_unread_ns: int = 0


def _ended(
    failure: BaseException,
    spec: RunSpec,
    plan: Sequence[PlannedCase],
    judged: Sequence[PlannedJudgment],
    progress: _Progress,
    once: _Once,
) -> None:
    """D119 (P117 F1): a failure escaping the run carries a report (FAIL,
    unsafe) and the run's ``finish`` has been called once; a report already
    attached (the D117 interruption of a case) is kept. The report is
    attached first; then the collection is sealed (when it is not) and
    ``finish`` is called (when it was not). A failure of ``finish`` is raised
    instead, with the report, its context being the first."""
    report = getattr(failure, "e6_report", None)
    if report is None:
        why = f"the run was interrupted: {_describe(failure)}"
        reasons = [why]
        lifecycle = getattr(failure, "e6_lifecycle", None)
        if isinstance(lifecycle, _Interrupted):  # the finalization's own lifecycle
            reasons.extend(lifecycle.reasons)
        if progress.rows is None:  # not reconciled yet: every planned entry
            rows = [
                CaseOutcome(
                    p.request.case_id, p.request.receipt, "unexecuted", (f"not started: {why}",)
                )
                for p in plan
            ] + [
                CaseOutcome(j.instance_id, "-", "unexecuted", (f"not started: {why}",))
                for j in judged
            ]
        else:
            rows = list(progress.rows)
            for case_id, receipt in progress.planned[len(rows) - progress.initial :]:
                rows.append(CaseOutcome(case_id, receipt, "unexecuted", (f"not started: {why}",)))
        report = _report(spec, rows, Verdict(FAIL, tuple(reasons)), UNSAFE, progress.where)
        failure.e6_report = report  # type: ignore[attr-defined]
        collector = progress.collector
        if collector is not None and not collector.sealed:
            try:
                collector.seal()
            except Exception as exc:  # noqa: BLE001 -- recorded in the report
                report = replace(
                    report,
                    reasons=(*report.reasons, f"the collection was not sealed: {_describe(exc)}"),
                )
                failure.e6_report = report  # type: ignore[attr-defined]
    if not once.entered:
        try:
            once()
        except BaseException as second:
            second.e6_report = replace(  # type: ignore[attr-defined]
                report, reasons=(*report.reasons, f"the run's finish failed: {_describe(second)}")
            )
            raise


def _run_e6(
    spec: RunSpec,
    plan: Sequence[PlannedCase],
    *,
    adapters: AdapterSet,
    record_path: Path,
    key: bytes,
    facts: Mapping[str, Any],
    clock: Callable[[], float],
    finish: Callable[[], None],
    judged: Sequence[PlannedJudgment],
    trust: CollectorTrust | None,
    progress: _Progress,
    preflight_ledger: Mapping[str, Any] | None,
) -> RunReport:
    start = clock()
    try:
        spec.verify_unchanged()
    except BoundsError as exc:
        return RunReport(spec.run_id, spec.digest, FAIL, (str(exc),), ())
    if spec.run_bounds is None or spec.population is None:
        return RunReport(
            spec.run_id, spec.digest, FAIL, ("no approved run bounds or population",), ()
        )
    if trust is None:
        return RunReport(
            spec.run_id, spec.digest, FAIL, ("no trusted collector was granted: nothing runs",), ()
        )
    bounds_of_run = spec.run_bounds
    finalize = bounds_of_run.finalization
    run_end = start + bounds_of_run.total_s  # D69-07: immutable, absolute
    work_limit = run_end - finalize.max_duration_s  # the finalization is reserved
    runnable, runnable_judged, outcomes = _reconcile(spec, plan, judged)
    progress.rows, progress.initial = outcomes, len(outcomes)
    progress.planned = [(p.request.case_id, p.request.receipt) for p in runnable] + [
        (spec.population.instances[j.instance_id].case_id, "-") for j in runnable_judged
    ]
    by_id = {c.case_id: c for c in CASES}
    needed: set[str] = {"run_adapter"}
    for p in runnable:
        case = by_id.get(p.request.case_id)
        if case is not None:
            needed |= case_adapters(case)
        # D72 (D71-02): a dynamic operation's boundary; D76 (D75-C 01d): an
        # admission probe is never dispatched without one either
        if not p.request.receipt or p.request.probes:
            needed.add("dispatch_monitor")
    if trust.provenance == FORMAL_PROVENANCE:
        # D128 (B5): a formal plan's kills are always observed, whatever its
        # cases are: without the observer it is refused here, at the start
        needed.add("kill_observer")
    missing = tuple(sorted(needed & set(adapters.missing())))
    # D129 (B5-recheck): a formal plan handed a kill observer whose earlier
    # reading has not returned is refused here too (any other run goes on
    # without asking it: every reading of the run fails, ``_RefusedKills``)
    busy = (
        (KILL_OBSERVER_BUSY,)
        if trust.provenance == FORMAL_PROVENANCE
        and isinstance(adapters.kill_observer, _RefusedKills)
        else ()
    )
    # D130: a formal plan's P2 serves with its supervisor; its
    # fixed-diagnostics mode (--diagnostics-without-supervisor) is refused
    # here, and so is a launch the run adapter cannot show
    if trust.provenance == FORMAL_PROVENANCE and "run_adapter" not in missing:
        busy = (*busy, *_p2_supervision(adapters.run_adapter))
    if missing or busy:
        blocked = [
            CaseOutcome(p.request.case_id, p.request.receipt, "blocked", (*missing, *busy))
            for p in runnable
        ]
        return RunReport(
            spec.run_id,
            spec.digest,
            BLOCKED,
            (*(f"E6_ADAPTER_MISSING: {n}" for n in missing), *busy),
            tuple(outcomes + blocked),
            missing_adapters=missing,
        )
    if clock() - start > bounds_of_run.preparation_s:
        return RunReport(
            spec.run_id, spec.digest, FAIL, ("the run's preparation exceeded its budget",), ()
        )
    collector = TrustedCollector(trust, binding_of(spec), lambda: int(clock() * 1e9))
    progress.collector = collector
    # D72 (D71-05): the approved bounds and the clock relation, observed
    observe_run(
        collector, start_s=start, now_s=clock(), total_s=bounds_of_run.total_s,
        finalization_s=finalize.max_duration_s,
    )  # fmt: skip
    diagnostic = DiagnosticSource(
        record_path,
        key,
        spec.manifest.record_id,
        spec.diag_scope,
        spec.run_id,
        spec.diag_required,
        spec.diag_approved_empty,
    )
    tracked = _Tracked(adapters.run_adapter, clock=clock, ns=lambda: collector_ns(collector))
    guarded = replace(adapters, run_adapter=tracked)
    used_slots: set[str] = set()
    executions: list[CaseExecution] = []
    independents: list[IndependentExecution] = []
    cost_attempts: list[str] = []
    disposition, halted_after = CLEAN, None
    # D126 (P132 #1): a case's window begins at its preparation; what lies
    # between ``progress.kills_unread_ns`` (D127: from the run's start) and
    # that beginning is outside every case's window
    current: list[tuple[str, str]] = []  # D117 (T18-F3): the case being run
    initial = len(outcomes)  # the reconciliation's rows; then one row per planned case
    try:
        for p in runnable:
            r = p.request
            if disposition in HALTING:
                outcomes.append(
                    _unexecuted(r, f"the run halted after {halted_after} ({disposition})")
                )
                continue
            bounds = spec.cases.get(r.case_id)
            if bounds is not None and clock() + bounds.max_duration_s > work_limit:
                outcomes.append(_unexecuted(r, "it cannot fit the run's deadline"))
                continue
            current[:] = [(r.case_id, r.receipt)]
            outcome = _run_one(
                spec, p, by_id, guarded, tracked, clock, collector, used_slots, work_limit,
                _collection_named(diagnostic) if p.diagnostic else None, cost_attempts,
                formats_of(facts), progress.kills_unread_ns,
            )  # fmt: skip
            current.clear()
            outcomes.append(outcome)
            if outcome.disposition in HALTING:
                disposition, halted_after = str(outcome.disposition), f"{r.case_id}/{r.receipt}"
            elif outcome.disposition == ORDINARY and disposition == CLEAN:
                disposition = ORDINARY
            collected = outcome.collection.execution if outcome.collection is not None else None
            if outcome.status == "collected" and collected is not None:
                executions.append(collected)
                read = outcome.collection.kills_read_until_ns  # type: ignore[union-attr]
                if read is not None:  # only what an execution carries counts as read
                    progress.kills_unread_ns = read + 1
        for j in runnable_judged:  # D68 Type C, after the receipt cases
            if disposition in HALTING:
                outcomes.append(
                    CaseOutcome(
                        j.instance_id,
                        "-",
                        "unexecuted",
                        (f"not started: the run halted after {halted_after}",),
                    )
                )
                continue
            case_id = spec.population.instances[j.instance_id].case_id
            if clock() + spec.cases[case_id].max_duration_s > work_limit:
                outcomes.append(
                    CaseOutcome(case_id, "-", "unexecuted", ("not started: it cannot fit",))
                )
                continue
            current[:] = [(case_id, "-")]
            outcome, execution = _judge_one(
                spec, j, tracked, clock, collector, work_limit, trust.provenance
            )
            current.clear()
            outcomes.append(outcome)
            if execution is not None:
                independents.append(execution)
            if outcome.disposition in HALTING:
                disposition, halted_after = str(outcome.disposition), j.instance_id
            elif outcome.disposition == ORDINARY and disposition == CLEAN:
                disposition = ORDINARY
    except BaseException as interruption:
        # D117 (C02 T18-F3): an interruption (or any failure escaping the
        # cases) leaves a report, the halted finalization (``finish``: seal,
        # release) runs, and the SAME exception is raised again with the
        # report attached (``e6_report``) -- the D111 policy
        _interrupted(
            interruption, spec, outcomes, runnable, runnable_judged, current, initial,
            finish=finish, bounds=finalize, tracked=tracked, clock=clock, run_end=run_end,
            collector=collector,
        )  # fmt: skip
        raise
    # D72 (D71-04): the final reading of P1's journal is part of the
    # protected, reserved finalization (never outside it). D119 (P117 F1): a
    # failure from here to the acceptance is reported by ``_ended``
    progress.where = "the finalization"

    # D126, D127: the final readings of the kills (before ``finish`` and
    # after it): what they found outside every case's window, and a reading
    # that failed
    last_kills = _LastKills(adapters.kill_observer, spec.run_id, executions, progress)
    final, final_disposition, snapshots = _finalize(
        lambda: _finish_and_read(finish, last_kills, halted=disposition in HALTING),
        finalize, tracked, clock, run_end,
        collector=collector,
        read_final=lambda: _read_final(
            adapters, last_kills, cost_attempts, collector, record_path.parent
        ),
        halted=disposition in HALTING,
    )  # fmt: skip
    if last_kills.unreadable and final is None:
        # D126 (P132 #1): the run finished, but whether a kill followed its
        # last case is unknown: never the acceptance of what was read
        final, final_disposition = Verdict(UNCONFIRMED, tuple(last_kills.unreadable)), ORDINARY
    elif last_kills.unreadable and final is not None:
        # D128 (B5): the finalization's verdict stands (the run did not
        # finish well); the failed reading is still named with it
        final = Verdict(final.result, (*final.reasons, *last_kills.unreadable))
    if last_kills.outside and (final is not None or not executions):
        # D127 (P133 #1): a kill in no case's window that the acceptance
        # will not judge (the finalization's verdict stands in its place, or
        # no collected execution carries the kill) fails the run here
        final = Verdict(FAIL, (*last_kills.outside, *(final.reasons if final else ())))
        final_disposition = ORDINARY if final_disposition == CLEAN else final_disposition
    for ix in independents:  # W13/D72: observed once the collection is complete
        if ix.case_id in JUDGED_AFTER_FINALIZATION and final is None:
            observe_independent(collector, ix)
    if final_disposition in HALTING and disposition not in HALTING:
        disposition, halted_after = final_disposition, "finalization"
    elif final_disposition == ORDINARY and disposition == CLEAN:
        disposition = ORDINARY
    collector.seal()
    evidence = RunEvidence(
        record_path,
        key,
        facts,
        tuple(executions),
        tuple(w for x in executions for w in x.traces),
        independents=tuple(independents),
        observations=tuple(collector.stream),
        p1_snapshots=snapshots,
        preflight_ledger=copy.deepcopy(dict(preflight_ledger or {})),
    )
    if final is not None:
        return _report(
            spec, outcomes, final, disposition, halted_after, evidence, said=last_kills.skipped
        )
    acceptance = accept_e6(spec, evidence, trust=trust)
    return _report(
        spec, outcomes, acceptance, disposition, halted_after, evidence, said=last_kills.skipped
    )


def _interrupted(
    interruption: BaseException,
    spec: RunSpec,
    outcomes: list[CaseOutcome],
    runnable: Sequence[PlannedCase],
    runnable_judged: Sequence[PlannedJudgment],
    current: list[tuple[str, str]],
    initial: int,
    *,
    finish: Callable[[], None],
    bounds: RunBounds,
    tracked: _Tracked,
    clock: Callable[[], float],
    run_end: float,
    collector: TrustedCollector,
) -> None:
    """D117 (C02 T18-F3): the report of an interrupted run, attached to the
    interruption (``e6_report``), after the halted finalization (nothing is
    read; ``finish`` seals and releases). The interrupted case is failed
    (unsafe: its lifecycle did not end normally), every case without an
    outcome is unexecuted, and the run's disposition is unsafe (FAIL). An
    interruption of the finalization itself is raised instead, with the
    report, its context being the first (Python's implicit chaining)."""
    why = f"the run was interrupted: {_describe(interruption)}"
    rows = list(outcomes)
    lifecycle = getattr(interruption, "e6_lifecycle", None)
    for case_id, receipt in current:
        if isinstance(lifecycle, _Interrupted):
            rows.append(
                CaseOutcome(
                    case_id, receipt, "failed", (why, *lifecycle.reasons),
                    cleanup_verified=lifecycle.cleanup_verified, disposition=UNSAFE,
                    token=lifecycle.token,
                )
            )  # fmt: skip
        else:  # interrupted outside its protected lifecycle: its clean-up is unknown
            rows.append(CaseOutcome(case_id, receipt, "failed", (why,), disposition=UNSAFE))
    planned = [(p.request.case_id, p.request.receipt) for p in runnable] + [
        (spec.population.instances[j.instance_id].case_id if spec.population else "-", "-")
        for j in runnable_judged
    ]
    for case_id, receipt in planned[len(rows) - initial :]:  # one row per planned case
        rows.append(CaseOutcome(case_id, receipt, "unexecuted", (f"not started: {why}",)))
    reasons = [why]
    where = f"{current[0][0]}/{current[0][1]}" if current else "the interruption"

    def report() -> RunReport:
        return _report(spec, rows, Verdict(FAIL, tuple(reasons)), UNSAFE, where)

    try:
        final, _, _ = _finalize(
            finish, bounds, tracked, clock, run_end,
            collector=collector, read_final=lambda: (), halted=True,
        )  # fmt: skip
        if final is not None:
            reasons.extend(final.reasons)
        collector.seal()
    except BaseException as second:
        reasons.append(f"the finalization failed: {_describe(second)}")
        second.e6_report = report()  # type: ignore[attr-defined]
        raise
    interruption.e6_report = report()  # type: ignore[attr-defined]


# the judge's reason (``e6_cases.kill_problems``), for a kill no execution carries
KILL_OUTSIDE = "a kill outside every case's window"

# D128 (B5): a formal plan is one whose collector the launcher granted as
# ``real`` (``e6_observations.PROVENANCES``; the only provenance
# ``e6_trust.formal_acceptance`` can pass)
FORMAL_PROVENANCE = "real"
# D128 (B5): the reason of a run that is not formal and has no kill observer
KILLS_NOT_OBSERVED = "the kills were not read: the run has no kill observer"
# D128 (B5): how long ONE reading of the kills waits for its observer, in
# real seconds (not the run's clock: the wait is a real one), and what a
# reading that passed it says
KILL_READ_LIMIT_S = 10.0
KILL_READ_TIMEOUT = "the reading of the kills passed its time limit"


class KillReadTimeoutError(Exception):
    """D128 (B5): a reading of the kills did not return within its limit."""


# D129 (B5-recheck): what a reading says while an earlier call of its
# observer is out, and why a formal plan handed such an observer is refused
READING_OUT = "an earlier reading has not returned"
KILL_OBSERVER_BUSY = (
    "E6_KILL_OBSERVER_BUSY: an earlier reading of the kill observer has not returned"
)


# D129 (B5-recheck): the kill observers one of whose readings is out, by the
# OBSERVER (its id) -- not by the wrapper of one run: the next ``run_e6``
# handed the same observer finds it here. Only the reading's thread is kept:
# while it lives it holds the observer (so the id names no other object), and
# the registry itself never keeps an observer alive.
# D130 (B5-recheck2): each observer has its own slot and lock (``_Slot``);
# "no reading is out, so this one is" is decided and registered in ONE step,
# BEFORE the reading starts (``_claim``): one reading of an observer runs at a
# time, and a second one that overlaps it is refused at once (two overlapping
# readings registered one over the other before, and the later one's return
# hid the earlier one that was still out). The registration is removed only
# by the reading's own thread when it ends (``_release``), never by a look.
@dataclass
class _Slot:
    lock: threading.Lock = field(default_factory=threading.Lock)
    thread: threading.Thread | None = None


_READINGS_OUT: dict[int, _Slot] = {}
_READINGS_LOCK = threading.Lock()  # guards the registry; each slot's lock its thread


def _claim(target: Any, thread: threading.Thread) -> bool:
    """D130: register ``thread`` as the one call of ``target`` that is out,
    unless one is already: checked and registered in one step."""
    with _READINGS_LOCK:
        slot = _READINGS_OUT.setdefault(id(target), _Slot())
        with slot.lock:
            if slot.thread is not None:
                return False
            slot.thread = thread
            return True


def _release(target: Any, thread: threading.Thread) -> None:
    """D130: the end of ``thread``'s call of ``target`` (only that thread's
    own registration is removed)."""
    with _READINGS_LOCK:
        slot = _READINGS_OUT.get(id(target))
        if slot is None:
            return
        with slot.lock:
            if slot.thread is thread:
                slot.thread = None
                del _READINGS_OUT[id(target)]


def _reading_out(observer: Any) -> bool:
    """Whether a call of ``observer`` (D130: any of its calls, within its
    limit or past it) has not returned."""
    with _READINGS_LOCK:
        slot = _READINGS_OUT.get(id(observer))
        if slot is None:
            return False
        with slot.lock:
            return slot.thread is not None


class _Start:
    """D131 (B5-recheck3): the beginning of a call's thread, as its caller
    and the thread itself see it. The thread marks its beginning first
    (``begin``) and asks its target only if its caller has not given it up.
    When ``thread.start()`` raised (a ``KeyboardInterrupt`` while it waited
    for the new thread, for example), the caller gives the thread up
    (``abandon``) only when it surely has not begun: no ``ident``, not
    alive, and no mark. Then a thread that runs later after all does not
    ask its target. Otherwise (it began, or it is not known) the caller keeps
    the call as out: the thread removes it when it ends, and one that never
    ends keeps its target BUSY (the safe side)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._began = False
        self._abandoned = False

    def begin(self) -> bool:
        """On the call's thread, before anything else: whether to go on."""
        with self._lock:
            if self._abandoned:
                return False
            self._began = True
            return True

    def abandon(self, thread: threading.Thread) -> bool:
        """By the caller after ``thread.start()`` raised: whether the thread
        surely has not begun (it is given up; it will not ask its target)."""
        with self._lock:
            if self._began or thread.ident is not None or thread.is_alive():
                return False
            self._abandoned = True
            return True


def _call_limited(
    target: Any,
    fn: Callable[[], Any],
    *,
    limit: float,
    name: str,
    busy: Callable[[], BaseException],
    late: Callable[[], BaseException],
) -> Any:
    """D128/D129/D130: ``fn`` (a call of ``target``) on its own daemon thread,
    claimed for ``target`` before it starts; the caller waits ``limit`` real
    seconds at most (``late()`` is raised then; the answer that comes later is
    dropped). While a call of ``target`` is out, ``busy()`` is raised at once
    and ``target`` is not asked. The answer and the call's own failure pass
    unchanged. D131: when ``thread.start()`` raises, the claim is removed
    only if the thread surely has not begun (``_Start``); otherwise the
    thread's own end removes it."""
    held: dict[str, Any] = {}
    start = _Start()

    def call() -> None:
        if not start.begin():
            return  # given up by its caller: the claim is already removed
        try:
            held["answer"] = fn()
        except BaseException as exc:  # noqa: BLE001 -- raised again in the caller
            held["failure"] = exc
        finally:
            _release(target, thread)

    thread = threading.Thread(target=call, name=name, daemon=True)
    if not _claim(target, thread):
        raise busy()
    try:
        thread.start()
    except BaseException:
        if start.abandon(thread):
            _release(target, thread)
        raise
    thread.join(limit)
    if thread.is_alive():
        raise late()
    if "failure" in held:
        raise held["failure"]
    return held["answer"]


_PAST_LIMIT: dict[int, set[threading.Thread]] = {}
_PAST_LIMIT_LOCK = threading.Lock()


def _past_limit(target: Any) -> bool:
    """D130: whether a call of ``target`` passed its limit and has not
    returned."""
    with _PAST_LIMIT_LOCK:
        return bool(_PAST_LIMIT.get(id(target)))


def _call_open(
    target: Any,
    fn: Callable[[], Any],
    *,
    limit: float,
    name: str,
    busy: Callable[[], BaseException],
    late: Callable[[], BaseException],
) -> Any:
    """D130: ``fn`` (a call of ``target``, an adapter other than the kill
    observer) on its own daemon thread; the caller waits ``limit`` real
    seconds at most (``late()`` is raised then; the answer that comes later
    is dropped). Calls of one adapter may overlap and nest (a probe reads
    the record while it runs); only a call that passed its limit and has not
    returned keeps ``target`` from being asked again (``busy()`` at once).
    The answer and the call's own failure pass unchanged. D131: a call
    whose ``thread.start()`` raised is kept like a call past its limit
    unless its thread surely has not begun (``_Start``)."""
    held: dict[str, Any] = {}
    state = {"done": False}
    start = _Start()

    def call() -> None:
        if not start.begin():
            return  # given up by its caller: never kept
        try:
            held["answer"] = fn()
        except BaseException as exc:  # noqa: BLE001 -- raised again in the caller
            held["failure"] = exc
        finally:
            with _PAST_LIMIT_LOCK:
                state["done"] = True
                out = _PAST_LIMIT.get(id(target))
                if out is not None:
                    out.discard(thread)
                    if not out:
                        del _PAST_LIMIT[id(target)]

    if _past_limit(target):
        raise busy()
    thread = threading.Thread(target=call, name=name, daemon=True)
    try:
        thread.start()
    except BaseException:
        if not start.abandon(thread):
            with _PAST_LIMIT_LOCK:
                if not state["done"]:
                    _PAST_LIMIT.setdefault(id(target), set()).add(thread)
        raise
    thread.join(limit)
    with _PAST_LIMIT_LOCK:
        if not state["done"]:
            _PAST_LIMIT.setdefault(id(target), set()).add(thread)
            raise late()
    if "failure" in held:
        raise held["failure"]
    return held["answer"]


class _TimeLimitedKills:
    """D128 (B5): the kill observer, with every ``kills`` call ended for
    its caller after ``KILL_READ_LIMIT_S``. The gate of a protected step
    (``_Gate``) checks before a call and accounts after it, but cannot end
    one: an observer that never returns would keep the run from ending. The
    call runs on its own (daemon) thread; a caller that waited the limit
    gets ``KillReadTimeoutError`` (a failed reading: the case is not
    collected, or the final reading is not read) and the answer that comes
    later is dropped. While such a call has not returned the observer is not
    asked again (refused at once: the run waits the limit once, not once per
    reading). The observer's answer and its own failure pass unchanged.

    D129 (B5-recheck): the call that is out is remembered by the observer
    (``_READINGS_OUT``), so no other wrapper of it asks it either; and the
    observer's ``kills`` attribute is looked up on the reading's thread,
    inside the limit (a lookup may not return any more than a call).

    D130 (B5-recheck2): a reading is registered before it starts, not when
    it passes its limit: a reading that overlaps another of the same
    observer (another run's, within its limit) is refused at once."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def kills(self, since_ns: int, until_ns: int) -> Any:
        inner = self._inner
        limit = KILL_READ_LIMIT_S
        return _call_limited(
            inner,
            lambda: inner.kills(since_ns, until_ns),  # looked up there, as it is now
            limit=limit,
            name="e6-kill-reading",
            busy=lambda: KillReadTimeoutError(f"{KILL_READ_TIMEOUT}: {READING_OUT}"),
            late=lambda: KillReadTimeoutError(f"{KILL_READ_TIMEOUT} ({limit:g} s)"),
        )


class _RefusedKills:
    """D129 (B5-recheck): the kill observer of a run that was handed an
    observer whose earlier reading was still out when the run began. The
    observer is not asked in this run at all (also after that call
    returned): every reading of the run is a failed reading that says so. A
    formal plan is not started with it (``KILL_OBSERVER_BUSY``)."""

    def kills(self, since_ns: int, until_ns: int) -> Any:
        raise KillReadTimeoutError(
            f"{KILL_READ_TIMEOUT}: {READING_OUT} (it was out when the run began)"
        )


def _kills_time_limited(adapters: AdapterSet) -> AdapterSet:
    """The run's adapters with its kill observer decided, in this order
    (D129): a missing one (``None`` too) is the unavailable placeholder and
    is never wrapped; one whose earlier reading is still out is refused for
    the whole run; any other has its readings time-limited (D128)."""
    observer = adapters.kill_observer
    if isinstance(observer, _Unavailable):
        return adapters
    if is_missing(observer):
        return replace(adapters, kill_observer=UnavailableKillObserver())
    if _reading_out(observer):
        return replace(adapters, kill_observer=_RefusedKills())
    return replace(adapters, kill_observer=_TimeLimitedKills(observer))


# D130 (the other adapters): the calls that, if they did not return, would
# keep the run from ending, time-limited like the kill readings (D128, D129):
# each on its own daemon thread, ``ADAPTER_CALL_LIMIT_S`` real seconds at
# most, the late answer dropped (``_call_open``). Calls of one adapter may
# overlap and nest (a probe reads the record while it runs); a call that
# passed its limit and has not returned keeps the adapter from being asked
# again (refused at once). The failure is an ``AdapterCallTimeoutError``:
# the collection is interrupted and recorded (the case is not collected; the
# run is never accepted on it), a probe's or a recovery's call fails like any
# failure of the adapter. NOT time-limited (the list is
# ``TIME_LIMITED_CALLS``): the run adapter's calls (``arm_emergency_stop``,
# ``apply_limits``, ``execute`` and ``cleanup`` carry their own deadline by
# contract; ``disarm_emergency_stop`` has none), the P1 journal reader (it
# reads P1's journal through a connection usable only on the thread that
# opened it; SQLite's busy timeout bounds only its wait for a lock), the
# dispatch monitor (the trusted boundary in this process: its calls check
# and consume an authorization here and wait on nothing outside;
# ``mark``/``identify`` are not called on this path), the run's ``finish``,
# the record reading of the run (``DiagnosticSource``) and the trusted
# collector. D131 (B5-recheck3): the budgets of ``finish`` and of the
# record reading do not cut off a call that does not return. When one of
# these calls does not return, the last guard is the time cap on the whole
# run from outside (W-C11: the launcher stops the process past it, and the
# run is not accepted); in this process nothing ends such a call.
ADAPTER_CALL_LIMIT_S = 10.0
ADAPTER_CALL_TIMEOUT = "the adapter's call passed its time limit"
CALL_OUT = "an earlier call of the adapter passed its time limit and has not returned"
TIME_LIMITED_CALLS: dict[str, frozenset[str]] = {
    "trace_source": frozenset({"start", "stop", "is_active"}),
    "unit_inspector": frozenset({"invocation_id", "result_of"}),
    "admission_prober": frozenset({"probe", "head", "events", "window"}),
    "fault_adapter": frozenset({"apply", "restore", "is_active"}),
}
_ABSENT = object()


class AdapterCallTimeoutError(Exception):
    """D130: a time-limited call of an adapter did not return within its
    limit, or was refused because an earlier call of it is out."""


class _TimeLimitedCalls:
    """D130: an adapter whose listed calls are time-limited. The method is
    looked up on the call's thread, inside the limit (D129 G); every other
    attribute passes unchanged. A listed name the adapter does not have
    stays absent (``getattr(..., None)`` still finds nothing).

    D131 (B5-recheck3): a listed name the adapter makes on demand
    (``__getattr__``) is first looked up inside the limit as well, on its
    own thread (as D129 did for the kill observer's attribute). An absent
    name stays absent (``AttributeError``). A lookup that does not return
    ends for its caller at the limit (``AdapterCallTimeoutError``, raised
    by the lookup; the adapter is not asked again until it returns); one
    that raises anything else passes that failure unchanged, also from the
    lookup (as before D131, now within the limit)."""

    def __init__(self, inner: Any, label: str, methods: frozenset[str]) -> None:
        self._inner, self._label, self._methods = inner, label, methods

    def __getattr__(self, name: str) -> Any:
        inner = self._inner
        if name not in self._methods:
            return getattr(inner, name)
        what = f"{self._label}.{name}"
        if inspect.getattr_static(inner, name, _ABSENT) is _ABSENT:
            # D131: made on demand, or absent: looked up inside the limit (an
            # absent one raises AttributeError; any other failure, the time
            # limit included, is raised here, to the caller of the lookup)
            limit = ADAPTER_CALL_LIMIT_S
            _call_open(
                inner,
                lambda: getattr(inner, name),
                limit=limit,
                name=f"e6-lookup-{what}",
                busy=lambda: AdapterCallTimeoutError(f"{ADAPTER_CALL_TIMEOUT}: {what}: {CALL_OUT}"),
                late=lambda: AdapterCallTimeoutError(
                    f"{ADAPTER_CALL_TIMEOUT}: {what} (lookup, {limit:g} s)"
                ),
            )

        def call(*args: Any, **kwargs: Any) -> Any:
            limit = ADAPTER_CALL_LIMIT_S
            return _call_open(
                inner,
                lambda: getattr(inner, name)(*args, **kwargs),
                limit=limit,
                name=f"e6-call-{what}",
                busy=lambda: AdapterCallTimeoutError(f"{ADAPTER_CALL_TIMEOUT}: {what}: {CALL_OUT}"),
                late=lambda: AdapterCallTimeoutError(
                    f"{ADAPTER_CALL_TIMEOUT}: {what} ({limit:g} s)"
                ),
            )

        return call


P2_LAUNCH_UNKNOWN = "E6_P2_LAUNCH_UNKNOWN"
P2_WITHOUT_SUPERVISOR = "E6_P2_WITHOUT_SUPERVISOR"


def _p2_supervision(run_adapter: Any) -> tuple[str, ...]:
    """D130: why a formal plan may not start on the P2 the run adapter shows
    (empty: it may). ``p2_launch()`` gives P2's arguments after its program
    (``agent_core_broker``), as P2 was started; asked within
    ``ADAPTER_CALL_LIMIT_S`` (the run adapter's other calls carry their own
    deadlines). An adapter without it, one that fails, does not answer in
    time or answers anything but a list of strings: ``P2_LAUNCH_UNKNOWN``;
    a P2 that does not serve with its supervisor (``supervision_problem``):
    ``P2_WITHOUT_SUPERVISOR``. Either refuses the plan at its start."""
    what = "run_adapter.p2_launch"
    try:
        argv = _call_open(
            run_adapter,
            lambda: run_adapter.p2_launch(),
            limit=ADAPTER_CALL_LIMIT_S,
            name=f"e6-call-{what}",
            busy=lambda: AdapterCallTimeoutError(f"{ADAPTER_CALL_TIMEOUT}: {what}: {CALL_OUT}"),
            late=lambda: AdapterCallTimeoutError(
                f"{ADAPTER_CALL_TIMEOUT}: {what} ({ADAPTER_CALL_LIMIT_S:g} s)"
            ),
        )
        if not isinstance(argv, (list, tuple)) or not all(isinstance(a, str) for a in argv):
            raise TypeError(f"P2's launch is not a list of strings: {type(argv).__name__}")
    except Exception as exc:  # noqa: BLE001 -- recorded: the plan is refused
        return (f"{P2_LAUNCH_UNKNOWN}: {type(exc).__name__}: {exc}",)
    problem = supervision_problem(argv)
    return (f"{P2_WITHOUT_SUPERVISOR}: {problem}",) if problem is not None else ()


def _calls_time_limited(adapters: AdapterSet) -> AdapterSet:
    """D130: the run's adapters with the calls of ``TIME_LIMITED_CALLS``
    time-limited (a missing adapter is left as it is: still reported
    missing)."""
    changes = {
        name: _TimeLimitedCalls(getattr(adapters, name), name, methods)
        for name, methods in TIME_LIMITED_CALLS.items()
        if not is_missing(getattr(adapters, name))
    }
    return replace(adapters, **changes)


@dataclass
class _LastKills:
    """D126 (P132 #1), D127 (P133 #1): the run's final readings of the
    kills. Each reads from the first unread instant to now: what it finds is
    outside every case's window (there is no case after it), is recorded in
    the LAST collected execution (the export and the replay judge it there:
    FAIL) and named in ``outside``; a reading that failed is named in
    ``unreadable`` and leaves its span unread (the next reading asks it
    again). A run without a kill observer ran no receipt case (every one
    needs it) and is not a formal run (D128: refused at its start); it is
    not asked, and the skipped reading is named once (``skipped``)."""

    observer: Any
    run_id: str
    executions: list[CaseExecution]
    progress: _Progress
    outside: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def read(self, what: str) -> None:
        if isinstance(self.observer, _Unavailable):
            if not self.skipped:
                self.skipped.append(KILLS_NOT_OBSERVED)
            return
        try:
            until = time.monotonic_ns()
            found = outside_kills(self.observer, self.run_id, self.progress.kills_unread_ns, until)
        except Exception as exc:  # noqa: BLE001 -- recorded: the run is then UNCONFIRMED
            self.unreadable.append(f"{what} were not read: {_describe(exc)}")
            return
        self.progress.kills_unread_ns = until + 1
        if found and self.executions:
            last = self.executions[-1]
            self.executions[-1] = replace(last, kills=(*last.kills, *found))
        self.outside.extend(f"{KILL_OUTSIDE} ({k.target})" for k in found)


def _finish_and_read(finish: Callable[[], None], last_kills: _LastKills, *, halted: bool) -> None:
    """D127 (P133 #1): the run's ``finish`` and, after it returned, the
    kills since the final reading -- ONE step of the protected finalization
    (no operation is added to its approved count). Nothing is read in a
    halted run (it is never accepted: FAIL)."""
    finish()
    if not halted:
        last_kills.read("the kills until the end of the run's finish")


def _kills_of_a_late_finish(
    report: RunReport, observer: Any, run_id: str, progress: _Progress
) -> RunReport:
    """D127 (P133 #1): after a LATE ``finish`` (the finalization did not
    call it; the evidence is sealed and the run is not accepted) the kills
    since the last reading are in no execution: the run FAILS and names
    them. A halted run is FAIL already and is not read."""
    if report.disposition in HALTING:
        return report
    late = _LastKills(observer, run_id, [], progress)
    late.read("the kills of the late finish")
    if late.outside:
        return replace(report, verdict=FAIL, reasons=(*report.reasons, *late.outside))
    skipped = tuple(r for r in late.skipped if r not in report.reasons)
    return replace(report, reasons=(*report.reasons, *late.unreadable, *skipped))


def _read_final(
    adapters: AdapterSet,
    last_kills: _LastKills,
    attempts: Sequence[str],
    collector: TrustedCollector,
    where: Path,
) -> tuple[Any, ...]:
    """The run's final reading: D126 (P132 #1) first the kills after the
    last case's window, then P1's journal (``_final_readings``). A failed
    reading of the kills is recorded (the run is then not accepted:
    UNCONFIRMED) and never prevents the journal's reading."""
    last_kills.read("the kills after the last case's window")
    return _final_readings(adapters.p1_journal_reader, attempts, collector, where)


def _final_readings(
    reader: Any, attempts: Sequence[str], collector: TrustedCollector, where: Path
) -> tuple[Any, ...]:
    """D70 (D69-03), D72 (D71-06): the FINAL reading of P1's journal for
    every attempt with a cost obligation, after every operation of the run:
    one read-only snapshot of the journal (``reader.snapshot``), each
    attempt's outcome rebuilt from it and observed with both positions.
    Raises on any failure (the finalization disposes of it)."""
    if not attempts:
        return ()
    take = getattr(reader, "snapshot", None)
    if take is None:
        raise P1EvidenceError("the P1 journal reader takes no snapshot")
    snap = take(where / "p1-journal-final.db")
    for n, attempt in enumerate(dict.fromkeys(attempts)):
        collector.observe(
            "p1_outcome",
            invocation_id=f"inv-journal-final-{n}-{attempt}",
            status="completed",
            payload=reading_of(reconstruct(snap, attempt), final=True),
        )
    return (snap,)


def _judge_one(
    spec: RunSpec,
    j: PlannedJudgment,
    tracked: _Tracked,
    clock: Callable[[], float],
    collector: TrustedCollector,
    work_limit: float,
    provenance: str,
) -> tuple[CaseOutcome, IndependentExecution | None]:
    """One receipt-independent execution: its original evidence collected
    through the gate inside its protected lifecycle, disposed by the ONE
    safety path (D69-04: an emergency is never hidden by a collection
    failure). The trusted collector observes the evidence it collected; the
    row's verdict is the local judge's, the run's acceptance judges again."""
    assert spec.population is not None
    inst = spec.population.instances[j.instance_id]
    bounds = spec.cases[inst.case_id]
    facts, disposition, reasons, token, _ = _protected(
        bounds, tracked, clock, work_limit, lambda gate: gate.step("collect", j.collect),
        collector=collector, name=f"judged:{inst.instance_id}", phase="judged",
    )  # fmt: skip
    if disposition != CLEAN:
        return (
            CaseOutcome(
                inst.case_id, "-", "failed", tuple(reasons), disposition=disposition, token=token
            ),
            None,
        )
    execution = IndependentExecution(spec.run_id, inst.instance_id, inst.case_id, facts)
    if inst.case_id in JUDGED_AFTER_FINALIZATION:
        return (
            CaseOutcome(
                inst.case_id, "-", "judged", ("observed and judged after the finalization",),
                disposition=CLEAN, token=token, verdict=DEFERRED,
            ),
            execution,
        )  # fmt: skip
    try:
        observe_independent(collector, execution)
    except ObservationError as exc:
        return (
            CaseOutcome(
                inst.case_id, "-", "failed", (f"not observable: {exc}",), disposition=ORDINARY
            ),
            None,
        )
    verdict = judge_independent(
        execution,
        inst.criteria,
        run_id=spec.run_id,
        environment_id=spec.qualification.environment_id,
        diagnostic_binding=(spec.manifest.record_id, spec.diag_scope),
        provenance=provenance,
    )
    return (
        CaseOutcome(
            inst.case_id,
            "-",
            "judged",
            verdict.reasons,
            cleanup_verified=True,
            disposition=CLEAN,
            token=token,
            verdict=verdict.result,
        ),
        execution,
    )


def _unexecuted(r: CaseRequest, why: str) -> CaseOutcome:
    return CaseOutcome(r.case_id, r.receipt, "unexecuted", (f"not started: {why}",))


def _finalize(
    finish: Callable[[], None],
    bounds: RunBounds,
    tracked: _Tracked,
    clock: Callable[[], float],
    run_end: float,
    *,
    collector: TrustedCollector,
    read_final: Callable[[], tuple[Any, ...]],
    halted: bool,
) -> tuple[Verdict | None, str, tuple[Any, ...]]:
    """The final reading of P1's journal and the sealing, inside ONE
    protected lifecycle that ends by the run's deadline (D72, D71-04: the
    reading is on the finalization's operation, output and time budget, its
    emergency token and the common disposition). It is never STARTED when it
    cannot end by the deadline. A failed reading never prevents the safe
    finishing: it is recorded (the evidence is then incomplete) and the
    run still finishes; nothing is read in a halted run. (a verdict that
    replaces the acceptance when the run did not finish, its disposition,
    the journal snapshots)."""
    if clock() + bounds.max_duration_s > run_end:
        return (
            Verdict(FAIL, ("the finalization cannot end by the run's deadline: not started",)),
            UNSAFE,
            (),
        )
    held: dict[str, Any] = {"snapshots": ()}
    reading_problem: list[str] = []

    def body(gate: _Gate) -> None:
        started = collector_ns(collector)  # D76 (D75C-06): the collector's clock
        status, note = "not_started", ["the run halted: nothing is read"]
        if not halted:
            try:
                held["snapshots"] = gate.step("p1_final_reading", read_final)
                status, note = "completed", []
            except Exception as exc:  # noqa: BLE001 -- recorded, the run still finishes
                status, note = "unknown", [f"the final reading failed: {_describe(exc)}"]
                reading_problem.extend(note)
        try:
            observe_lifecycle(
                collector, "final_reading", phase="final_reading",
                disposition=CLEAN if status == "completed" else ORDINARY, token=None,
                emergency=None, started_ns=started, reasons=note, status=status,
            )  # fmt: skip
        except BaseException as exc:
            # D78 (D77-03): the run's finish (seal, release) is never skipped
            # because its reading could not be observed; the observation's
            # failure stays the reported one (the evidence is incomplete)
            try:
                gate.step("finish", finish)
            except Exception as also:  # noqa: BLE001 -- kept with the original
                exc.add_note(f"the run's finish also failed: {_describe(also)}")
            raise
        gate.step("finish", finish)

    _, disposition, reasons, _, _ = _protected(
        bounds, tracked, clock, run_end, body,
        collector=collector, name="finalization", phase="finalization",
    )  # fmt: skip
    snapshots = tuple(held["snapshots"])
    if disposition == EMERGENCY:
        return (
            Verdict(FAIL, ("the external stop fired during the finalization", *reasons)),
            EMERGENCY,
            snapshots,
        )
    if disposition == UNSAFE:
        return (
            Verdict(UNCONFIRMED, (f"the run did not finish safely: {'; '.join(reasons)}",)),
            UNSAFE,
            snapshots,
        )
    if disposition == ORDINARY:
        return (
            Verdict(UNCONFIRMED, (f"the run did not finish: {'; '.join(reasons)}",)),
            ORDINARY,
            snapshots,
        )
    if reading_problem:  # finished safely; the evidence is incomplete: acceptance says so
        return None, ORDINARY, snapshots
    return None, CLEAN, snapshots


def _slot_of(spec: RunSpec, r: CaseRequest) -> Any:
    assert spec.population is not None
    return next(
        (
            a
            for a in spec.population.slots_of(r.instance_id)
            if a.side_effects == "receipt" and a.bind_value == r.attempt_id
        ),
        None,
    )


def _run_one(
    spec: RunSpec,
    p: PlannedCase,
    by_id: Mapping[str, Any],
    adapters: AdapterSet,
    tracked: _Tracked,
    clock: Callable[[], float],
    collector: TrustedCollector,
    used_slots: set[str],
    work_limit: float,
    diagnostic: DiagnosticSource | None,
    cost_attempts: list[str],
    formats: Mapping[str, str],
    kills_unread_ns: int,
) -> CaseOutcome:
    """One receipt case in its protected lifecycle: preparation, the
    approved operation (a DYNAMIC one observed by the trusted collector
    when it completes), the probes through the approved slots, the
    collection with recovery, the clean-up observations -- every adapter
    call through the gate -- and the ONE safety disposition."""
    assert spec.population is not None
    r = p.request
    case = by_id.get(r.case_id)
    bounds = spec.cases.get(r.case_id)
    if case is None or bounds is None:
        return CaseOutcome(r.case_id, r.receipt, "unexpected", ("no definition or bounds",))
    slots = tuple(a for a in spec.population.slots_of(r.instance_id) if a.bind_kind == "receipt_id")
    holder: dict[str, Any] = {}

    def body(gate: _Gate) -> CollectionResult:
        metered = _metered(adapters, gate)
        monitor = adapters.dispatch_monitor
        bounded = not isinstance(monitor, _Unavailable)
        events = getattr(adapters.admission_prober, "events", None)

        def phase_now() -> str | None:  # D74 (D73-01): from the authenticated record
            ev = list(events()) if events is not None else []
            mine = [r.receipt] if r.receipt else []
            op = holder.get("op")
            if op is not None and op.payload.get("receipt"):
                mine.append(str(op.payload["receipt"]))
            return phase_at(ev, len(ev), mine)

        prober = AllocationProber(
            metered.admission_prober, spec.run_id, slots, collector, used_slots,
            monitor=monitor if bounded else None, phase_now=phase_now,  # None: refused
        )  # fmt: skip
        holder["prober"] = prober
        # D126 (P132 #1): the case's kill window begins BEFORE its preparation
        # (a stop the preparation makes -- FC-01's -- is the case's own)
        window_ns = time.monotonic_ns()
        if p.prepare is not None:
            gate.step("prepare", p.prepare)
        dynamic = _slot_of(spec, r) if not r.receipt else None
        pending: dict[str, Any] = {"before": prober.head() if dynamic is not None else 0}
        if dynamic is not None:
            # D74 (D73-01): BEFORE the drive -- the invocation reserved and the
            # approved slot's authorization OPEN on the controlled boundary:
            # every dispatch of the drive is checked and consumed there first
            invocation = f"inv-{dynamic.slot_id}"
            collector.reserve(invocation)
            pending["auth"] = DispatchAuthorization(
                invocation, dynamic.operation, monitor.plan_for(dynamic.operation),
                dynamic.phase, phase_now,
            )  # fmt: skip
            monitor.open(pending["auth"])

        def flush() -> None:  # the dynamic operation has completed: observe it once
            # D78 (D77-03): the operation's finalization is ATTEMPTED once.
            # A failed attempt is never repeated: a repetition failed on the
            # already-closed authorization and replaced the original failure.
            # The authorization is closed first, on every path.
            if dynamic is None or "flushed" in holder:
                return
            holder["flushed"] = True
            auth = monitor.close()
            after = prober.head()
            created = p.resolve(str(r.attempt_id)) if p.resolve is not None else None
            seen = prober.window(pending["before"], after)
            dispatched = identify(auth)  # what the boundary consumed, in order
            extra: dict[str, Any] = {"dispatched": [list(e) for e in auth.events]}
            if auth.refused:
                extra["refused_at_boundary"] = [list(x) for x in auth.refused]
            if dispatched != dynamic.operation:
                extra["expected"] = dynamic.operation
            holder["op"] = collector.observe(
                "operation",
                invocation_id=f"inv-{dynamic.slot_id}",
                status="admitted" if created and not auth.refused else "unknown",
                instance_id=r.instance_id,
                slot_id=dynamic.slot_id,
                operation=dispatched,
                record_before=pending["before"],
                record_after=after,
                payload={
                    "receipt": created,
                    "episode": created,
                    "side_effects": seen["effects"],
                    "evidence": ["record_positions"],
                    **extra,
                },
                reserved=True,
            )

        def drive(probe: Callable[[], None]) -> None:
            def probed() -> None:
                flush()
                gate.step("probe", probe)

            try:
                gate.step("drive", lambda: p.drive(probed))
            except BaseException as exc:  # observed and closed even when the drive failed
                _finish_operation(exc)
                raise
            flush()

        def _finish_operation(failure: BaseException) -> None:
            """D78 (D77-03): the operation's finalization while ``failure``
            is handled: its own failure is kept WITH the original (a note),
            never replacing it; the original is re-raised by the caller."""
            try:
                flush()
            except Exception as exc:  # noqa: BLE001 -- kept with the original, never swallowed
                failure.add_note(
                    f"the dynamic operation's finalization also failed: {_describe(exc)}"
                )

        try:
            result = collect_case_execution(
                case,
                r,
                replace(metered, admission_prober=prober),
                drive=drive,
                diagnostic=diagnostic,
                resolve_receipt=p.resolve,
                formats=formats,
                since_ns=window_ns,
                outside_since_ns=kills_unread_ns,
            )
        except BaseException as exc:
            # D76 (D75C-03): the authorization is closed and its invocation
            # observed on EVERY exit path -- also when the collection failed
            # before the drive (a fault adapter, a trace window): nothing
            # stays authorized after its invocation. D78 (D77-03): at most
            # once, and never in place of the original failure.
            _finish_operation(exc)
            raise
        try:
            flush()  # a no-op unless the drive never ran (attempted once)
        except Exception as exc:  # noqa: BLE001 -- recorded separately, never in place of the collection's own
            # D79-F (D79-01): the collection returned without running the
            # drive (interrupted before it: its failure is in its problems),
            # so the operation is finalized here. Its failure is recorded as
            # a SEPARATE problem after the collection's own, never replacing
            # it; the unobserved operation leaves the collection incomplete
            result = replace(
                result,
                problems=(
                    *result.problems,
                    f"the dynamic operation's finalization failed: {_describe(exc)}",
                ),
            )
        if dynamic is not None and "op" not in holder:
            # D78 (D77-03): the operation was never observed (its
            # finalization failed): the collection is INCOMPLETE, never
            # collected -- the original failure stays in its problems
            result = replace(
                result,
                execution=None,
                problems=(
                    *result.problems,
                    f"the dynamic operation {dynamic.slot_id} was not observed",
                ),
            )
        _observe_cleanups(spec, r, result, prober, holder.get("op"), collector, cost_attempts)
        return result

    collection, disposition, reasons, token, failure = _protected(
        bounds, tracked, clock, work_limit, body,
        collector=collector, name=f"case:{r.case_id}/{r.receipt or r.attempt_id}",
    )  # fmt: skip
    # D117 (C02 T18-F4): from the failure's type, whatever the disposition (an
    # emergency whose clean-up also failed was reported verified)
    cleanup = not isinstance(failure, CleanupIncompleteError)
    if disposition == EMERGENCY:
        return CaseOutcome(
            r.case_id, r.receipt, "emergency", tuple(reasons), collection, cleanup, EMERGENCY, token
        )
    if collection is not None and collection.recovery == RECOVERY_UNVERIFIED:
        reasons.append("a side effect of the collection was not shown undone")
        if disposition != UNSAFE:
            disposition = INCOMPLETE_RECOVERY
    if collection is not None and not collection.complete:
        reasons.extend(collection.blockers)
        reasons.extend(collection.problems)
    if reasons or collection is None:
        if disposition == CLEAN:
            disposition = ORDINARY
        return CaseOutcome(
            r.case_id, r.receipt, "failed", tuple(reasons), collection, cleanup, disposition, token
        )
    return CaseOutcome(r.case_id, r.receipt, "collected", (), collection, cleanup, CLEAN, token)


def _observe_cleanups(
    spec: RunSpec,
    r: CaseRequest,
    result: CollectionResult,
    prober: AllocationProber,
    op: Any,
    collector: TrustedCollector,
    cost_attempts: list[str],
) -> None:
    """D70 (D69-02): the clean-up of every admitted allocation of this
    case, as the collection path SAW it: a reservation that ended in the
    record since the admission, or a cost reservation P1's journal still
    holds (read from the journal). Never the approved label."""
    assert spec.population is not None
    approved = {a.slot_id: a for a in spec.population.slots_of(r.instance_id)}
    admitted = [*prober.admitted, *([op] if op is not None and op.status == "admitted" else [])]
    for obs in admitted:
        slot = approved.get(obs.slot_id)
        receipt = obs.payload.get("receipt")
        if slot is None or slot.cleanup == "none" or not receipt:
            continue
        before, after = obs.record_after, prober.head()
        kind: str | None = None
        status = "unknown"
        if receipt in prober.window(before, after)["ended"]:
            kind, status = "reservation_end", "completed"
        elif slot.bind_kind == "attempt_id":
            cost_attempts.append(slot.bind_value)
            held = result.execution.p1.get(slot.bind_value) if result.execution else None
            if held is not None and held.reservation_state == "UNKNOWN":
                kind, status = "cost_retained", "completed"
        collector.observe(
            "cleanup",
            invocation_id=f"inv-{obs.slot_id}-cleanup",
            status=status,
            instance_id=r.instance_id,
            slot_id=obs.slot_id,
            record_before=before,
            record_after=after,
            payload={"cleanup": kind, "receipt": receipt},
        )


def _report(
    spec: RunSpec,
    outcomes: list[CaseOutcome],
    acceptance: Verdict,
    disposition: str = CLEAN,
    halted_after: str | None = None,
    evidence: Any = None,
    said: Sequence[str] = (),
) -> RunReport:
    """The run's report. ``said`` (D128, B5: a run without a kill observer
    skipped its final readings of the kills) is added to the reasons and
    changes no verdict."""
    failing = [
        o
        for o in outcomes
        if o.status in ("failed", "duplicate", "unexpected", "emergency")
        or (o.status == "judged" and o.verdict == FAIL)
    ]
    open_ = [
        o
        for o in outcomes
        if o.status in ("missing", "blocked", "unexecuted")
        or (o.status == "judged" and o.verdict not in (PASS, FAIL, DEFERRED))
    ]
    reasons = [f"{o.case_id}/{o.receipt}: {o.status}" for o in failing + open_]
    if acceptance.result != PASS:
        reasons.append(f"accept_e6: {acceptance.result}")
    if disposition in HALTING:
        reasons.append(f"run disposition: {disposition} (halted after {halted_after})")
    unverified = any(o.cleanup_verified is False for o in outcomes)
    if failing or acceptance.result == FAIL or disposition in HALTING or unverified:
        verdict = FAIL  # D66-05: an unsafe run or a clean-up failure is never PASS
    elif open_ or acceptance.result != PASS:
        verdict = UNCONFIRMED
    else:
        verdict = PASS
    return RunReport(
        spec.run_id,
        spec.digest,
        verdict,
        (*reasons, *said),
        tuple(outcomes),
        acceptance,
        disposition=disposition,
        halted_after=halted_after,
        evidence=evidence,
    )


def _collection_named(source: DiagnosticSource) -> DiagnosticSource:
    """D125b-1 2: the run's diagnostic source names the collection of its
    record's ``.diag`` (the DS opened it with its genesis before the cases).
    ``EvidenceError`` when it cannot be read: the case is not collected."""
    if source.collection_id:
        return source
    return replace(source, collection_id=diagnostic_collection_id(source.record_path))
