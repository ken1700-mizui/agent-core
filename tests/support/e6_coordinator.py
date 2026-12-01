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

It adds receipt-level and duplicate-window reconciliation in FRONT of
``accept_e6`` because ``accept_e6`` (D65, frozen) reconciles cases by id and
keys trace windows by id (see the W10 record: two D65 gaps, reproduced).

An emergency intervention is never the supervisor meeting its deadline
(``e6_evidence.emergency_stop_is_not_evidence``): a case during which the
external stop fired FAILS.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from support.e6_adapters import AdapterSet
from support.e6_cases import CASES, CaseExecution, DiagnosticSource, RunEvidence, accept_e6
from support.e6_collect import CaseRequest, CollectionResult, collect_case_execution
from support.e6_collect import required_adapters as case_adapters
from support.e6_evidence import (
    FAIL,
    PASS,
    UNCONFIRMED,
    BoundsError,
    RunSpec,
    Verdict,
    bounded_run,
    emergency_stop_is_not_evidence,
)

BLOCKED = "BLOCKED"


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
    status: str  # collected, blocked, failed, duplicate, unexpected, missing, emergency
    reasons: tuple[str, ...] = ()
    collection: CollectionResult | None = None
    cleanup_verified: bool | None = None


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

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "spec_digest": self.spec_digest,
            "verdict": self.verdict,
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
                }
                for o in self.outcomes
            ],
        }


def _emergency_fired(adapter: Any) -> bool | None:
    """Whether the external stop fired; None when the adapter cannot say."""
    probe = getattr(adapter, "emergency_fired", None)
    if probe is None:
        return None
    try:
        return bool(probe())
    except Exception:  # noqa: BLE001 -- unknown, reported by the caller
        return None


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
) -> RunReport:
    """One synthetic run, start to report. ``finish`` ends the run (the
    supervisor releases its record, collections are sealed) before any
    evidence is judged: a live record is never judged."""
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
    executions: list[CaseExecution] = []
    for p in runnable:
        outcome = _run_one(spec, p, by_id, adapters, clock, diagnostic if p.diagnostic else None)
        outcomes.append(outcome)
        collected = outcome.collection.execution if outcome.collection is not None else None
        if outcome.status == "collected" and collected is not None:
            executions.append(collected)
    try:
        finish()
    except Exception as exc:  # noqa: BLE001 -- an unfinished run is reported, never judged
        return _report(
            spec,
            outcomes,
            Verdict(UNCONFIRMED, (f"the run did not finish: {type(exc).__name__}",)),
        )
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
    return _report(spec, outcomes, acceptance)


def _run_one(
    spec: RunSpec,
    p: PlannedCase,
    by_id: Mapping[str, Any],
    adapters: AdapterSet,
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
    try:
        with bounded_run(bounds, adapters.run_adapter, clock) as run:
            if p.prepare is not None:
                p.prepare()
            collection = collect_case_execution(
                case, r, adapters, drive=p.drive, diagnostic=diagnostic
            )
            if run.left() <= 0:
                reasons.append("the time budget was exhausted before the case ended")
        cleanup = True
    except Exception as exc:  # noqa: BLE001 -- every lifecycle failure is an outcome
        reasons.append(f"{type(exc).__name__}: {exc}"[:300])
        cleanup = type(exc).__name__ not in ("CleanupIncompleteError",)
    fired = _emergency_fired(adapters.run_adapter)
    if fired:
        verdict = emergency_stop_is_not_evidence("harness_emergency_stop")
        return CaseOutcome(r.case_id, r.receipt, "emergency", verdict.reasons, collection, cleanup)
    if fired is None:
        reasons.append("the emergency-stop state is unknown")
    if collection is not None and not collection.complete:
        reasons.extend(collection.blockers)
        reasons.extend(collection.problems)
    if reasons or collection is None:
        return CaseOutcome(r.case_id, r.receipt, "failed", tuple(reasons), collection, cleanup)
    return CaseOutcome(r.case_id, r.receipt, "collected", (), collection, cleanup)


def _report(spec: RunSpec, outcomes: list[CaseOutcome], acceptance: Verdict) -> RunReport:
    failing = [
        o for o in outcomes if o.status in ("failed", "duplicate", "unexpected", "emergency")
    ]
    open_ = [o for o in outcomes if o.status in ("missing", "blocked")]
    reasons = [f"{o.case_id}/{o.receipt}: {o.status}" for o in failing + open_]
    if acceptance.result != PASS:
        reasons.append(f"accept_e6: {acceptance.result}")
    if failing or acceptance.result == FAIL:
        verdict = FAIL
    elif open_ or acceptance.result != PASS:
        verdict = UNCONFIRMED
    else:
        verdict = PASS
    return RunReport(spec.run_id, spec.digest, verdict, tuple(reasons), tuple(outcomes), acceptance)
