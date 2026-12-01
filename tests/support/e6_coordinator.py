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

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from support.e6_adapters import AdapterSet
from support.e6_cases import CASES, CaseExecution, DiagnosticSource, RunEvidence, accept_e6
from support.e6_collect import (
    RECOVERY_UNVERIFIED,
    CaseRequest,
    CollectionResult,
    collect_case_execution,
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
    load_record,
)
from support.e6_judged import JUDGED, PlannedJudgment, judge_case
from support.e6_probes import (
    AuthorizedProber,
    ProbeAuthorizationError,
    ProbeRecord,
    authorizations,
    judge_probes,
)

BLOCKED = "BLOCKED"
CLEAN = "clean"
ORDINARY = "ordinary_failure"
UNSAFE = "unsafe"
EMERGENCY = "emergency"
INCOMPLETE_RECOVERY = "incomplete_recovery"
HALTING = frozenset({UNSAFE, EMERGENCY, INCOMPLETE_RECOVERY})


@dataclass(frozen=True)
class PlannedCase:
    request: CaseRequest
    drive: Callable[[Callable[[], None]], None]
    diagnostic: bool = False  # bind the run's diagnostic source as the removal evidence
    prepare: Callable[[], Any] | None = None  # inside the protected lifecycle, first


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

    def arm_emergency_stop(self, until: float) -> str:
        token = self.inner.arm_emergency_stop(until)
        if token:
            self.tokens.append(str(token))
        return token  # type: ignore[no-any-return]

    def apply_limits(self, bounds: Any, deadline: float) -> Any:
        return self.inner.apply_limits(bounds, deadline)

    def execute(self, operation: str, payload: bytes, deadline: float, max_out: int) -> bytes:
        return self.inner.execute(operation, payload, deadline, max_out)  # type: ignore[no-any-return]

    def cleanup(self, deadline: float) -> Any:
        return self.inner.cleanup(deadline)

    def disarm_emergency_stop(self, token: str) -> Any:
        return self.inner.disarm_emergency_stop(token)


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


@dataclass
class _Gate:
    """D66-05: every coordinator-invoked step on the case's budget."""

    run: BoundedRun
    clock: Callable[[], float]

    def step(self, name: str, fn: Callable[[], Any], weight: int = 1) -> Any:
        bounds = self.run.bounds
        if self.run.operations + weight > bounds.max_operations:
            raise BoundExceededError(f"operations: {name} would exceed the approved count")
        if self.run.left() <= 0:
            raise BoundExceededError(f"duration: no time left for {name}")
        self.run.operations += weight
        out = fn()
        if self.clock() > self.run.work_end:
            raise ContractViolationError(
                f"{name} returned after its deadline (detected after the return; "
                "the external protection is the enforcement)"
            )
        size = len(out) if isinstance(out, (bytes, str)) else 0
        if size > bounds.max_output_bytes - self.run.output_bytes:
            raise ContractViolationError(f"{name} returned more than its output bound")
        self.run.output_bytes += size
        return out


def _reconcile(
    spec: RunSpec, plan: Sequence[PlannedCase]
) -> tuple[list[PlannedCase], list[CaseOutcome]]:
    """The plan entries that may run, and the outcomes of those that may not."""
    outcomes: list[CaseOutcome] = []
    keys = Counter((p.request.case_id, p.request.receipt) for p in plan)
    windows = Counter(p.request.window_id for p in plan if p.request.window_id is not None)
    runnable: list[PlannedCase] = []
    for p in plan:
        r = p.request
        entry = spec.manifest.receipts.get(r.receipt)
        if keys[(r.case_id, r.receipt)] > 1:
            outcomes.append(CaseOutcome(r.case_id, r.receipt, "duplicate", ("planned twice",)))
        elif r.window_id is not None and windows[r.window_id] > 1:
            outcomes.append(
                CaseOutcome(
                    r.case_id, r.receipt, "duplicate", (f"trace window {r.window_id} twice",)
                )
            )
        elif entry is None or entry.get("case_id") != r.case_id or r.run_id != spec.run_id:
            outcomes.append(
                CaseOutcome(r.case_id, r.receipt, "unexpected", ("not in the approved manifest",))
            )
        else:
            runnable.append(p)
    planned = {(p.request.case_id, p.request.receipt) for p in plan}
    for receipt, entry in spec.manifest.receipts.items():
        if (str(entry.get("case_id")), receipt) not in planned:
            outcomes.append(
                CaseOutcome(str(entry.get("case_id")), receipt, "missing", ("never planned",))
            )
    return runnable, outcomes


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
    finalize: RunBounds,
    judged: Sequence[PlannedJudgment] = (),
) -> RunReport:
    """One synthetic run, start to report. ``finish`` ends the run (the
    supervisor releases its record, collections are sealed) before any
    evidence is judged: a live record is never judged. It runs inside a
    protected lifecycle bounded by ``finalize``."""
    try:
        spec.verify_unchanged()
    except BoundsError as exc:
        return RunReport(spec.run_id, spec.digest, FAIL, (str(exc),), ())
    runnable, outcomes = _reconcile(spec, plan)
    by_id = {c.case_id: c for c in CASES}
    needed: set[str] = {"run_adapter"}
    for p in runnable:
        case = by_id.get(p.request.case_id)
        if case is not None:
            needed |= case_adapters(case)
    missing = tuple(sorted(needed & set(adapters.missing())))
    if missing:
        blocked = [
            CaseOutcome(p.request.case_id, p.request.receipt, "blocked", missing) for p in runnable
        ]
        return RunReport(
            spec.run_id,
            spec.digest,
            BLOCKED,
            tuple(f"E6_ADAPTER_MISSING: {n}" for n in missing),
            tuple(outcomes + blocked),
            missing_adapters=missing,
        )
    diagnostic = DiagnosticSource(
        record_path, key, spec.manifest.record_id, spec.diag_scope, spec.run_id, spec.diag_required
    )
    tracked = _Tracked(adapters.run_adapter)
    guarded = replace(adapters, run_adapter=tracked)
    # D66-10 A: admission probes only as the approved spec authorizes them
    try:
        approved_probes = authorizations(spec.manifest.receipts)
    except ProbeAuthorizationError as exc:
        return RunReport(spec.run_id, spec.digest, FAIL, (f"probe authorization: {exc}",), ())
    probe_records: list[ProbeRecord] = []
    used_slots: set[str] = set()
    # D66-05: one run deadline, coherent with every case's approved duration
    durations = [
        spec.cases[p.request.case_id].max_duration_s
        for p in runnable
        if p.request.case_id in spec.cases
    ] + [spec.cases[j.case_id].max_duration_s for j in judged if j.case_id in spec.cases]
    run_end = clock() + sum(durations) + finalize.max_duration_s
    executions: list[CaseExecution] = []
    disposition, halted_after = CLEAN, None
    for p in runnable:
        r = p.request
        if disposition in HALTING:
            outcomes.append(_unexecuted(r, f"the run halted after {halted_after} ({disposition})"))
            continue
        bounds = spec.cases.get(r.case_id)
        if (
            bounds is not None
            and clock() + bounds.max_duration_s > run_end - finalize.max_duration_s
        ):
            outcomes.append(_unexecuted(r, "it cannot fit the run's deadline"))
            continue
        prober = AuthorizedProber(
            adapters.admission_prober,
            r.receipt,
            approved_probes.get(r.receipt, ()),
            probe_records,
            used_slots,
        )
        outcome = _run_one(
            spec,
            p,
            by_id,
            replace(guarded, admission_prober=prober),
            tracked,
            clock,
            diagnostic if p.diagnostic else None,
        )
        outcomes.append(outcome)
        if outcome.disposition in HALTING:
            disposition, halted_after = str(outcome.disposition), f"{r.case_id}/{r.receipt}"
        elif outcome.disposition == ORDINARY and disposition == CLEAN:
            disposition = ORDINARY
        collected = outcome.collection.execution if outcome.collection is not None else None
        if outcome.status == "collected" and collected is not None:
            executions.append(collected)
    for j in judged:  # D66-10 C: the judged cases, after the receipt cases
        if disposition in HALTING:
            outcomes.append(
                CaseOutcome(
                    j.case_id,
                    "-",
                    "unexecuted",
                    (f"not started: the run halted after {halted_after}",),
                )
            )
            continue
        outcome = _judge_one(spec, j, tracked, clock)
        outcomes.append(outcome)
        if outcome.disposition in HALTING:
            disposition, halted_after = str(outcome.disposition), j.case_id
    final, final_disposition = _finalize(finish, finalize, tracked, clock)
    if final_disposition in HALTING and disposition not in HALTING:
        disposition = final_disposition
    if final is not None:
        return _report(spec, outcomes, final, disposition, halted_after)
    acceptance = accept_e6(
        spec,
        RunEvidence(
            record_path,
            key,
            facts,
            tuple(executions),
            tuple(w for x in executions for w in x.traces),
        ),
    )
    try:
        events = load_record(record_path, key, spec.manifest)
        probes = judge_probes(spec.manifest.receipts, probe_records, events)
    except Exception as exc:  # noqa: BLE001 -- an unreadable record judges nothing
        probes = Verdict(UNCONFIRMED, (f"the probes cannot be judged: {type(exc).__name__}",))
    if probes.result != PASS:
        acceptance = Verdict(
            FAIL if FAIL in (probes.result, acceptance.result) else UNCONFIRMED,
            (*acceptance.reasons, *(f"probes: {r}" for r in probes.reasons)),
        )
    return _report(spec, outcomes, acceptance, disposition, halted_after)


def _judge_one(
    spec: RunSpec, j: PlannedJudgment, tracked: _Tracked, clock: Callable[[], float]
) -> CaseOutcome:
    """One judged case: approved in the spec, its facts collected through
    the gate inside its protected lifecycle, then judged."""
    case = JUDGED.get(j.case_id)
    bounds = spec.cases.get(j.case_id)
    if case is None or bounds is None:
        return CaseOutcome(j.case_id, "-", "unexpected", ("not an approved judged case",))
    facts: Any = None
    before = len(tracked.tokens)
    try:
        with bounded_run(bounds, tracked, clock) as run:
            facts = _Gate(run, clock).step("collect", j.collect)
    except (CleanupIncompleteError, ProtectionStateUnknownError) as exc:
        return CaseOutcome(j.case_id, "-", "failed", (str(exc),), disposition=UNSAFE)
    except Exception as exc:  # noqa: BLE001 -- the facts were not collected
        return CaseOutcome(
            j.case_id, "-", "failed", (f"{type(exc).__name__}: {exc}"[:300],), disposition=ORDINARY
        )
    token = tracked.tokens[-1] if len(tracked.tokens) > before else None
    fired = _emergency_fired(tracked.inner, token)
    if fired or fired is None:
        why = "the external stop fired" if fired else "the emergency-stop state is unknown"
        return CaseOutcome(
            j.case_id, "-", "failed", (why,), disposition=EMERGENCY if fired else UNSAFE
        )
    verdict = judge_case(case, facts, approved_cpus=j.approved_cpus)
    return CaseOutcome(
        j.case_id,
        "-",
        "judged",
        verdict.reasons,
        cleanup_verified=True,
        disposition=CLEAN,
        token=token,
        verdict=verdict.result,
    )


def _unexecuted(r: CaseRequest, why: str) -> CaseOutcome:
    return CaseOutcome(r.case_id, r.receipt, "unexecuted", (f"not started: {why}",))


def _finalize(
    finish: Callable[[], None], bounds: RunBounds, tracked: _Tracked, clock: Callable[[], float]
) -> tuple[Verdict | None, str]:
    """The sealing, inside its own protected lifecycle. (a verdict that
    replaces the acceptance when the run did not finish, its disposition)."""
    before = len(tracked.tokens)
    try:
        with bounded_run(bounds, tracked, clock) as run:
            _Gate(run, clock).step("finish", finish)
    except (CleanupIncompleteError, ProtectionStateUnknownError) as exc:
        return Verdict(UNCONFIRMED, (f"the run did not finish safely: {exc}",)), UNSAFE
    except Exception as exc:  # noqa: BLE001 -- an unfinished run is reported, never judged
        return Verdict(UNCONFIRMED, (f"the run did not finish: {type(exc).__name__}",)), ORDINARY
    token = tracked.tokens[-1] if len(tracked.tokens) > before else None
    fired = _emergency_fired(tracked.inner, token)
    if fired:
        return Verdict(FAIL, ("the external stop fired during the finalization",)), EMERGENCY
    if fired is None:
        return Verdict(UNCONFIRMED, ("the finalization's emergency state is unknown",)), UNSAFE
    return None, CLEAN


def _run_one(
    spec: RunSpec,
    p: PlannedCase,
    by_id: Mapping[str, Any],
    adapters: AdapterSet,
    tracked: _Tracked,
    clock: Callable[[], float],
    diagnostic: DiagnosticSource | None,
) -> CaseOutcome:
    r = p.request
    case = by_id.get(r.case_id)
    bounds = spec.cases.get(r.case_id)
    if case is None or bounds is None:
        return CaseOutcome(r.case_id, r.receipt, "unexpected", ("no definition or bounds",))
    collection: CollectionResult | None = None
    reasons: list[str] = []
    cleanup: bool | None = None
    disposition = CLEAN
    before = len(tracked.tokens)
    try:
        with bounded_run(bounds, adapters.run_adapter, clock) as run:
            gate = _Gate(run, clock)
            if p.prepare is not None:
                gate.step("prepare", p.prepare)
            weight = max(1, len(r.probes))

            def drive(probe: Callable[[], None]) -> None:
                gate.step("drive", lambda: p.drive(lambda: gate.step("probe", probe, weight)))

            collection = collect_case_execution(
                case, r, adapters, drive=drive, diagnostic=diagnostic
            )
        cleanup = True
    except CleanupIncompleteError as exc:
        reasons.append(f"CleanupIncompleteError: {exc}")
        cleanup, disposition = False, UNSAFE
    except ProtectionStateUnknownError as exc:
        reasons.append(f"ProtectionStateUnknownError: {exc}")
        cleanup, disposition = True, UNSAFE
    except Exception as exc:  # noqa: BLE001 -- clean-up and disarm verified: ordinary
        reasons.append(f"{type(exc).__name__}: {exc}"[:300])
        cleanup, disposition = True, ORDINARY
    token = tracked.tokens[-1] if len(tracked.tokens) > before else None
    fired = _emergency_fired(tracked.inner, token)
    if fired:
        verdict = emergency_stop_is_not_evidence("harness_emergency_stop")
        return CaseOutcome(
            r.case_id,
            r.receipt,
            "emergency",
            verdict.reasons,
            collection,
            cleanup,
            EMERGENCY,
            token,
        )
    if fired is None:
        reasons.append("the emergency-stop state of this case is unknown")
        disposition = UNSAFE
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


def _report(
    spec: RunSpec,
    outcomes: list[CaseOutcome],
    acceptance: Verdict,
    disposition: str = CLEAN,
    halted_after: str | None = None,
) -> RunReport:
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
        or (o.status == "judged" and o.verdict != PASS and o.verdict != FAIL)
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
        tuple(reasons),
        tuple(outcomes),
        acceptance,
        disposition=disposition,
        halted_after=halted_after,
    )
