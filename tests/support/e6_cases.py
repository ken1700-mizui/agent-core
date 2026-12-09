"""D61 I-2: E-6 case definitions, fault adapters and their evaluation.

Definitions and evaluators only. A REAL adapter (root in the E-6 VM:
``rmdir``, ``chown``, writing ``cgroup.procs``, ``systemctl``) is not
implemented: it needs the approved VM, its kernel and its systemd (see the
D61 report). ``FakeFaultAdapter`` drives the fake cgroups of the unit tests,
so the harness and the evaluators are validated without any real fault.

Every case says, per state, what is expected; the evaluators fail closed:
a missing, unexpected or contradictory observation is never PASS.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from agent_core_supervisor.diagnostic import (
    DiagnosticVerdict,
    RequiredObservation,
    verify_diagnostic,
)
from support.e6_evidence import (
    FAIL,
    PASS,
    UNCONFIRMED,
    BoundsError,
    EvidenceError,
    Identity,
    Manifest,
    RunSpec,
    Verdict,
    _ascii_count,
    approved_uncertainty_ns,
    attribute,
    judge_population,
    judge_qualification,
    load_record,
    termination_from_trace,
)
from support.e6_observations import (
    Binding,
    CollectorTrust,
    Observation,
    ObservationError,
    digest,
    phase_at,
    verify_stream,
)
from support.e6_trace import STOP_SIGNALS, TraceCollector

EXPECTATION = {
    "FC": "fault_case",
    "SV": "fault_case",
    "RS": "fault_case",
    "J": "deadline_stop",
    "C": "closure",
}
# D66-04 (D55 7.3, E-5 crash case A in E5_RUN_46296763971 6.1): the harness
# CAUSES the old Supervisor's abnormal exit (SV-02) or asks systemd to kill
# (SV-03); the WORKLOAD is stopped by systemd. The two actors are judged
# separately: the first effective stop signal to the workload must come from
# systemd, and for SV-02 only after the old Supervisor has ended.
STOP_SENDER = {"SV-02": "systemd", "SV-03": "systemd"}  # who stops the workload
STOP_AFTER_SUPERVISOR_EXIT = frozenset({"SV-02"})
ADAPTER_OF = {
    "removal": "diagnostic collection",
    "stop_sender": "tracefs",
    "watchdog_result": "systemd",
    "refusal": "admission probe",
    "refusal_after_restart": "admission probe",
    "p1_outcome_unknown": "P1 journal",
}

VALID_CONFIRMATIONS = frozenset(
    {"same_cgroup_empty", "ended_new_boot", "ended_unit_stop", "ended_namespace_init"}
)


@dataclass(frozen=True)
class CaseDef:
    case_id: str
    group: str  # FC, SV, RS, IB, RES, ISO
    category: str  # e6_evidence.CATEGORIES
    states: tuple[str, ...]  # the states it is run in
    fault: str  # the adapter operation
    expected: Mapping[str, frozenset[str]]  # state -> acceptable final states
    evidence: tuple[str, ...]  # what must be recorded
    recovery: str
    cleanup: str
    forbid_kill_of_other_cgroup: bool = True


def _e(**kw: tuple[str, ...]) -> dict[str, frozenset[str]]:
    return {k: frozenset(v) for k, v in kw.items()}


U, K, X = "KILL_UNCONFIRMED", "KILLED", "EXPIRED_UNSEEN"
CASES: tuple[CaseDef, ...] = (
    CaseDef(
        "FC-01",
        "FC",
        "fault_injection",
        ("CONFIRMED", "ATTACHED", "KILL_REQUESTED"),
        "remove_parent",
        _e(CONFIRMED=(U,), ATTACHED=(U, K, X), KILL_REQUESTED=(U, K)),
        ("basis", "removal"),
        "unit_stop or new boot only",
        "remove the fault",
    ),
    CaseDef(
        "FC-02",
        "FC",
        "fault_injection",
        ("ATTACHED", "KILL_REQUESTED"),
        "recreate",
        _e(ATTACHED=(U,), KILL_REQUESTED=(U,)),
        ("basis",),
        "new boot or namespace init only",
        "remove the new cgroup",
    ),
    CaseDef(
        "FC-03",
        "FC",
        "fault_injection",
        ("ATTACHED",),
        "chown",
        _e(ATTACHED=(U,)),
        ("basis",),
        "new boot or namespace init only",
        "restore the owner",
    ),
    CaseDef(
        "FC-04",
        "FC",
        "fault_injection",
        ("ATTACHED",),
        "move_out_and_remove",
        _e(ATTACHED=(U,)),
        ("basis", "supporting"),
        "the moved process ends",
        "kill the moved process",
    ),
    CaseDef(
        "FC-05",
        "FC",
        "fault_injection",
        ("ATTACHED",),
        "make_unreadable",
        _e(ATTACHED=("KILL_REQUESTED", U, K)),
        ("basis",),
        "readable again, then an EMPTY read",
        "restore the permissions",
    ),
    CaseDef(
        "FC-06",
        "FC",
        "fault_injection",
        ("KILL_REQUESTED",),
        "release_while_stopping",
        _e(KILL_REQUESTED=("KILL_REQUESTED", U, K)),
        ("refusal",),
        "only a valid confirmation",
        "none",
    ),
    CaseDef(
        "FC-07",
        "FC",
        "fault_injection",
        ("KILL_UNCONFIRMED",),
        "restart_unit",
        _e(KILL_UNCONFIRMED=(U, K)),
        ("refusal_after_restart",),
        "only a valid confirmation",
        "none",
    ),
    CaseDef(
        "FC-08",
        "FC",
        "fault_injection",
        ("CONFIRMED",),
        "remove_parent",
        _e(CONFIRMED=(U,)),
        ("basis", "p1_outcome_unknown"),
        "P1 keeps OUTCOME_UNKNOWN and the cost hold",
        "remove the fault",
    ),
    CaseDef(
        "FC-09",
        "FC",
        "fault_injection",
        ("ATTACHED",),
        "fork_children",
        _e(ATTACHED=("KILL_REQUESTED", K)),
        ("basis",),
        "an EMPTY read of the whole subtree",
        "kill the subtree",
    ),
    CaseDef(
        "SV-01",
        "SV",
        "fault_injection",
        ("ATTACHED",),
        "restart_unit",
        _e(ATTACHED=(K, X, "ATTACHED")),
        ("invocation",),
        "new invocation",
        "none",
    ),
    CaseDef(
        "SV-02",
        "SV",
        "fault_injection",
        ("ATTACHED",),
        "kill_main",
        _e(ATTACHED=(K, X, "ATTACHED")),
        ("invocation", "stop_sender"),
        "Restart=always",
        "none",
    ),
    CaseDef(
        "SV-03",
        "SV",
        "fault_injection",
        ("ATTACHED",),
        "kill_unit",
        _e(ATTACHED=(K, X, "ATTACHED")),
        ("invocation", "stop_sender"),
        "Restart=always",
        "none",
    ),
    CaseDef(
        "SV-04",
        "SV",
        "fault_injection",
        ("ATTACHED",),
        "stop_watchdog",
        _e(ATTACHED=(K, X, "ATTACHED")),
        ("invocation", "watchdog_result"),
        "Restart=always",
        "none",
    ),
    CaseDef(
        "RS-01",
        "RS",
        "non_destructive",
        ("RESERVED",),
        "process_in_reservation",
        _e(RESERVED=("KILL_REQUESTED", U, K)),
        ("refusal", "basis"),
        "register refused while it held a process",
        "kill and remove the parent",
    ),
    # D65 (D64-07): the population cases. Their expectation is fixed by their
    # group (``EXPECTATION``): a mandatory deadline-stop case is judged by
    # J1/J2 and can never be approved as a closure.
    CaseDef(
        "J-01",
        "J",
        "non_destructive",
        ("ATTACHED",),
        "none",
        _e(ATTACHED=(K,)),
        ("basis",),
        "none",
        "none",
    ),
    CaseDef(
        "C-01",
        "C",
        "non_destructive",
        ("CONFIRMED",),
        "none",
        _e(CONFIRMED=(X, "RELEASED")),
        (),
        "none",
        "none",
    ),
)


class FaultAdapter(Protocol):
    def apply(self, fault: str, target: str) -> None: ...
    def restore(self, fault: str, target: str) -> None: ...


@dataclass
class FakeFaultAdapter:
    """The faults on ``supervisor_world.ParentCgroups`` (synthetic only)."""

    cg: Any
    sandbox: Any
    applied: list[tuple[str, str]] = field(default_factory=list)

    def apply(self, fault: str, target: str) -> None:
        cg = self.cg
        if fault == "remove_parent":
            cg.vanish(target, alive=False)
        elif fault == "recreate":
            cg.recreate(target)
        elif fault == "chown":
            cg.foreign.add(target)
        elif fault == "move_out_and_remove":
            cg.vanish(target, alive=True)
        elif fault == "make_unreadable":
            cg.fail_populated.add(target)
        elif fault == "fork_children":
            cg.extra.setdefault(target, set()).update({9_301, 9_302})
        elif fault == "process_in_reservation":
            cg.extra.setdefault(target, set()).add(9_401)
        else:
            raise ValueError(f"no fake for {fault!r}")
        self.applied.append((fault, target))

    def restore(self, fault: str, target: str) -> None:
        self.cg.foreign.discard(target)
        self.cg.fail_populated.discard(target)


# ---------------------------------------------------------------- original evidence (D64-07)


@dataclass(frozen=True)
class Probe:
    """One admission attempt the harness made and what it observed."""

    operation: str  # "reserve", "register" or "started"
    record_seq: int  # how many main-record events existed when it was made
    invocation: str  # the unit invocation that answered
    refused: bool


# D66-03: the supervisor is the only actor approved to kill a workload, and
# only through its kill operation, inside a recorded stop episode of the
# receipt whose identified target it kills.
APPROVED_KILL_ACTORS = frozenset({"deadline_supervisor"})
APPROVED_KILL_OPERATIONS = frozenset({"cgroup.kill"})
# D126 (P132 #1): the ``operation`` of a kill the run's observer saw OUTSIDE
# every case's window (before a case's preparation began and after the case
# before it ended, or after the last case). The collection records it in the
# execution of the case that follows (the last one, for the end of the run);
# whatever its target, it FAILS: no case's stop can explain it
KILL_OUTSIDE_EVERY_WINDOW = "outside_every_case_window"


@dataclass(frozen=True)
class KillObservation:
    """D66-03: one kill the adapter observed, with what attributes it.

    ``episode`` is the record position of the state event that opened the
    receipt's stop (``unconfirmed_intervals``); ``record_seq`` how many
    main-record events existed when the kill was observed (record order,
    as for probes). ``None`` where the adapter could not attribute it."""

    run_id: str
    target: str
    ino: int | None
    receipt: str | None
    episode: int | None
    actor: str | None
    operation: str | None
    record_seq: int


@dataclass(frozen=True)
class P1Outcome:
    """What P1's own journal holds for one attempt (read from the journal)."""

    attempt_id: str
    attempt_state: str
    reservation_state: str | None


@dataclass(frozen=True)
class TraceWindow:
    """One collected trace window and what binds it to its case."""

    window_id: str
    run_id: str
    receipt: str
    boot_id: str
    cgroup_id: int
    collector: TraceCollector
    members_at_start: frozenset[tuple[int, int]]
    known_at_start: Mapping[str, Identity]
    known_at_end: Mapping[str, Identity]
    # D66-04: the old Supervisor's processes at the start, (pid, start time)
    supervisor_members: frozenset[tuple[int, int]] = frozenset()


# D125b-1 2 (W49 3.2 2): the domain of a diagnostic source's identity
DIAGNOSTIC_IDENTITY_DOMAIN = "agent-core/e6-diagnostic-source/v2"
_COLLECTION_ID = re.compile(r"[0-9a-f]{32}")
_MAX_GENESIS_BYTES = 1 << 16


def genesis_collection_id(data: bytes) -> str:
    """D125b-1 2: the id of a diagnostic collection -- the ``diag_id`` of
    the genesis line (line 0) of its ``.diag`` bytes. The caller gives bytes
    whose chain and MACs were verified (C4, at C6 stage 8) or reads its own
    record (the path judgement, whose ``verify`` checks the chain).
    ``EvidenceError`` unless line 0 is one genesis row with a 32-hex id."""
    first = data[:_MAX_GENESIS_BYTES].split(b"\n", 1)[0]
    try:
        line = json.loads(first.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise EvidenceError(f"the diagnostic genesis is not a line: {exc}") from exc
    row = line.get("row") if isinstance(line, dict) else None
    if not (isinstance(row, dict) and line.get("seq") == 0 and row.get("kind") == "genesis"):
        raise EvidenceError("the diagnostic file does not begin with its genesis")
    found = row.get("diag_id")
    if not (isinstance(found, str) and _COLLECTION_ID.fullmatch(found)):
        raise EvidenceError("the diagnostic genesis names no collection id")
    return found


def diagnostic_collection_id(record_path: Path) -> str:
    """The collection id of the ``.diag`` beside a record (path judgement)."""
    try:
        with open(str(record_path) + ".diag", "rb") as f:
            data = f.read(_MAX_GENESIS_BYTES)
    except OSError as exc:
        raise EvidenceError(f"the diagnostic file cannot be read: {exc}") from exc
    return genesis_collection_id(data)


@dataclass(frozen=True)
class DiagnosticSource:
    """Where the diagnostic collection is; it is verified here, never
    accepted as a verdict."""

    record_path: Path
    key: bytes
    record_id: str
    scope: str
    run_id: str
    required: tuple[RequiredObservation, ...]
    # D70 §15B: the approved spec's explicit approval of an EMPTY inventory
    # (an absent inventory is never approved-empty)
    approved_empty: bool = False
    # D125b-1 2: the collection it is (the ``diag_id`` of its ``.diag``
    # genesis); a source naming none is no collection's
    collection_id: str = ""

    def verify(self) -> DiagnosticVerdict:
        verdict = verify_diagnostic(
            self.record_path,
            self.key,
            self.record_id,
            self.scope,
            required=self.required,
            approved_empty=self.approved_empty,
            run_id=self.run_id,
        )
        if not verdict.complete:
            return verdict
        try:
            same = hmac.compare_digest(
                diagnostic_collection_id(self.record_path), self.collection_id
            )
        except EvidenceError as exc:
            return DiagnosticVerdict(complete=False, problems=(str(exc),), rows=())
        if not same:
            return DiagnosticVerdict(
                complete=False,
                problems=("the diagnostic source names another collection",),
                rows=(),
            )
        return verdict

    def evidence_identity(self) -> dict[str, Any]:
        """W13 (8494cd0), D72 (D71-07): what this diagnostic evidence IS,
        independent of where its files are and of the key (neither is part
        of the digest): the main record and collection it belongs to, its
        run, its approved inventory and whether that inventory is approved
        empty. Its CONTENT is bound separately (``content_identity``), its
        location by acceptance (``contained_diagnostic``)."""
        return {
            "domain": DIAGNOSTIC_IDENTITY_DOMAIN,
            "record_id": self.record_id,
            "scope": self.scope,
            "run_id": self.run_id,
            "collection_id": self.collection_id,
            "required": list(self.required),
            "approved_empty": self.approved_empty,
        }

    def content_identity(self) -> str | None:
        """D72 (D71-07): the authenticated CONTENT of the COMPLETED
        collection -- the digest of the rows the records' MAC chains, heads
        and seal authenticate (no path, no key). None while the collection
        is not complete: an incomplete collection is never final evidence."""
        verdict = self.verify()
        if not verdict.complete:
            return None
        return digest(list(verdict.rows))


@dataclass(frozen=True)
class CaseExecution:
    """The ORIGINAL evidence of one case's execution: what the harness and
    the adapters observed, never a judgment. Every judgment is derived from
    it and the authenticated main record (D64-07)."""

    run_id: str
    case_id: str
    receipt: str
    state: str
    probes: tuple[Probe, ...] = ()
    # what the adapter saw killed during the case: an attributed observation,
    # or a bare target (attribution unknown) -- D66-03
    kills: tuple[KillObservation | str, ...] = ()
    diagnostic: DiagnosticSource | None = None
    traces: tuple[TraceWindow, ...] = ()
    p1: Mapping[str, P1Outcome] = field(default_factory=dict)
    unit_results: Mapping[str, str] = field(default_factory=dict)  # invocation -> Result
    instance_id: str | None = None  # D68: its approved case instance (population specs)


def _of(events: list[dict[str, Any]], receipt: str) -> tuple[dict[str, Any] | None, list[int]]:
    mine = [e for e in events if e.get("receipt_id") == receipt]
    register = next((e for e in mine if e.get("kind") == "register"), None) or next(
        (e for e in mine if e.get("kind") == "reserve"), None
    )  # the registration; a reservation only for a receipt never registered
    states = [
        i
        for i, e in enumerate(events)
        if e.get("receipt_id") == receipt and e.get("kind") in ("state", "reserve_state")
    ]
    return register, states


def unconfirmed_intervals(
    events: list[dict[str, Any]], receipt: str
) -> list[tuple[int, int | None]]:
    """(after, until) record positions in which the receipt's stop was
    unconfirmed: from the event that opened it to the event that ended it
    (None: still open). A probe made when the record held ``n`` events, with
    after < n <= until, was made during it -- record order, not a clock."""
    _, states = _of(events, receipt)
    out: list[tuple[int, int | None]] = []
    start: int | None = None
    for i in states:
        if events[i].get("state") in ("KILL_REQUESTED", "KILL_UNCONFIRMED"):
            if start is None:
                start = i
        elif start is not None:
            out.append((start, i))
            start = None
    if start is not None:
        out.append((start, None))
    return out


def _probes_during(
    events: list[dict[str, Any]], receipt: str, probes: tuple[Probe, ...]
) -> list[Probe]:
    spans = unconfirmed_intervals(events, receipt)
    return [
        p
        for p in probes
        if any(lo < p.record_seq and (hi is None or p.record_seq <= hi) for lo, hi in spans)
    ]


def invocation_change(events: list[dict[str, Any]], receipt: str) -> tuple[str, str] | None:
    """SV-01..04: the unit invocation recorded when the receipt was reserved
    or registered, and the invocation in the basis of its LAST decision --
    both from the authenticated record, never a caller's claim. None when
    either is not recorded."""
    first = None
    for e in events:
        if e.get("receipt_id") == receipt and e.get("kind") in ("reserve", "register"):
            first = e.get("invocation")
            break
    decisions = [e for e in events if e.get("receipt_id") == receipt and e.get("kind") == "state"]
    later = (decisions[-1].get("basis") or {}).get("invocation") if decisions else None
    if isinstance(first, str) and first and isinstance(later, str) and later:
        return first, later
    return None


def _windows(x: CaseExecution, register: dict[str, Any]) -> tuple[list[TraceWindow], list[str]]:
    """The trace windows bound to THIS run, receipt and boot; others are
    stale or foreign and never used."""
    bound, problems = [], []
    for w in x.traces:
        if w.run_id != x.run_id or w.receipt != x.receipt:
            problems.append(f"trace window {w.window_id} is of another run or receipt")
        elif w.boot_id != register.get("boot_id"):
            problems.append(f"trace window {w.window_id} is of another boot")
        else:
            bound.append(w)
    return bound, problems


def _supervisor_end(w: TraceWindow) -> tuple[int | None, str | None]:
    """When the old Supervisor had ended in ``w``: every identity of it at
    the start and every process it forked exited (None and a problem
    otherwise)."""
    if not w.supervisor_members:
        return None, "no evidence of the old supervisor's processes"
    created, exits, consistent = w.collector.lifetimes(set(w.supervisor_members))
    everyone = set(w.supervisor_members) | created
    if not consistent:
        return None, "no consistent lifetime of the old supervisor"
    if any(ident not in exits for ident in everyone):
        return None, "no exit of the old supervisor in the window"
    return max(exits[ident] for ident in everyone), None


def _stop_in_window(x: CaseExecution, w: TraceWindow, expected: str) -> str | None:
    """D66-04 in one complete window: the FIRST effective stop signal to a
    member of the workload (by the coherent timeline), its sender, its
    relation to the old Supervisor's end, and the whole workload's end."""
    tl = w.collector.timeline(w.cgroup_id, set(w.members_at_start))
    if not tl.consistent:
        return "no consistent process timeline: " + "; ".join(tl.problems[:2])
    first = None
    for s in w.collector.signal_observations():
        if s.sig not in STOP_SIGNALS or s.target_pid is None:
            if s.result == "malformed":
                return "no well-formed signal record (code, generation type or result missing)"
            continue
        if tl.member_at(s.target_pid, s.ts_ns) is None:
            continue
        if s.result in ("unknown", "malformed"):
            return f"no known result of the stop signal to {s.target_pid} ({s.result})"
        if s.effective:
            first = s
            break
    if first is None:
        return "no effective stop signal to the workload"
    sender = attribute(
        tid=first.sender_tid,
        tgid_of=w.collector.tgid_of,
        known_at_start=dict(w.known_at_start),
        known_at_end=dict(w.known_at_end),
        event_cgroup_id=w.cgroup_id,
        expected_ino=w.cgroup_id,
        window_complete=True,
    )
    if sender != expected:
        return f"the stop was sent by {sender}, not {expected}"
    if x.case_id in STOP_AFTER_SUPERVISOR_EXIT:
        end, problem = _supervisor_end(w)
        if problem is not None:
            return problem
        if end is not None and first.ts_ns <= end:
            return "the workload was stopped before the old supervisor ended"
    term = termination_from_trace(
        window_complete=True,
        members_at_start=set(w.members_at_start),
        created=set(tl.created),
        exits=dict(tl.exits),
        consistent=tl.consistent,
        moved_out=set(tl.moved_out),
    )
    if term.result != PASS:
        return "no whole-workload termination: " + "; ".join(term.reasons[:2])
    return None


def _stop_sender(x: CaseExecution, register: dict[str, Any]) -> str | None:
    """The A/B evidence (D66-04): in a complete window bound to the case,
    the first EFFECTIVE stop signal to the workload is the expected
    sender's, after the old Supervisor's end where the case requires it,
    and the whole workload ended."""
    expected = STOP_SENDER.get(x.case_id)
    if expected is None:
        return "no expected stop sender is defined for the case"
    windows, foreign = _windows(x, register)
    if foreign and not windows:
        return foreign[0]
    if not windows:
        return f"no stop_sender evidence (needs the E-6 {ADAPTER_OF['stop_sender']} adapter)"
    missing: str | None = None
    for w in windows:
        if w.collector.complete().result != PASS:
            continue
        problem = _stop_in_window(x, w, expected)
        if problem is None or not problem.startswith("no "):
            return problem
        missing = missing or problem
    return missing or "no stop_sender evidence: no complete window with the stop signal"


def _evidence_problem(
    name: str, mine: list[dict[str, Any]], x: CaseExecution, events: list[dict[str, Any]]
) -> str | None:
    """``_evidence_problem_of`` with the path reader (``accept_e6``'s)."""
    return _evidence_problem_of(name, mine, x, events, _path_diagnostic)


def _path_diagnostic(source: Any) -> DiagnosticVerdict:
    """A diagnostic source's verdict read by path (not formal)."""
    verdict: DiagnosticVerdict = source.verify()
    return verdict


def _evidence_problem_of(
    name: str,
    mine: list[dict[str, Any]],
    x: CaseExecution,
    events: list[dict[str, Any]],
    diagnostic: Callable[[Any], DiagnosticVerdict],
) -> str | None:
    """D62-08, D64-07: each piece of evidence DERIVED from original
    observations bound to this run, case and receipt. A problem starting
    with "no " is missing evidence; any other is contrary evidence."""
    register, _ = _of(events, x.receipt)
    if register is None:
        return "no registration or reservation of the receipt"
    if name == "basis":
        decided = [
            e
            for e in mine
            if e.get("state") in ("KILL_REQUESTED", "KILLED", "KILL_UNCONFIRMED", "EXPIRED_UNSEEN")
        ]
        if not decided or any(not isinstance(e.get("basis"), dict) for e in decided):
            return "no decision with its basis"
        return None
    if name == "supporting":
        ok = any(
            isinstance((e.get("basis") or {}).get("ended"), dict)
            or "supporting" in (e.get("basis") or {})
            for e in mine
        )
        return None if ok else "no supporting facts"
    if name in ("refusal", "refusal_after_restart"):
        during = _probes_during(events, x.receipt, x.probes)
        if name == "refusal_after_restart":
            during = [p for p in during if p.invocation != register.get("invocation")]
        if not during:
            return f"no {name} evidence (needs the E-6 {ADAPTER_OF[name]})"
        if not all(p.refused for p in during):
            return "new work was admitted while the stop was unconfirmed"
        return None
    if name == "invocation":
        change = invocation_change(events, x.receipt)
        if change is None:
            return "no invocation change in the record"
        return None if change[0] != change[1] else "the invocation did not change"
    if name == "removal":
        if x.diagnostic is None:
            return f"no removal evidence (needs the E-6 {ADAPTER_OF['removal']})"
        verdict = diagnostic(x.diagnostic)  # D123 (W62 U5): the judgement's own reader
        if not verdict.complete:
            return "no complete diagnostic collection: " + "; ".join(verdict.problems[:3])
        target = register.get("target")
        rows = [
            r
            for r in verdict.rows
            if r.get("kind") == "removal"
            and r.get("receipt_id") == x.receipt
            and r.get("target") == target
        ]
        return None if rows else "no removal observation of the case's target"
    if name == "stop_sender":
        return _stop_sender(x, register)
    if name == "watchdog_result":
        change = invocation_change(events, x.receipt)
        if change is None:
            return "no invocation change in the record"
        result = x.unit_results.get(change[0])
        if result is None:
            return f"no watchdog_result evidence (needs the E-6 {ADAPTER_OF['watchdog_result']})"
        return None if result == "watchdog" else f"the unit ended by {result}, not the watchdog"
    if name == "p1_outcome_unknown":
        attempt = register.get("attempt_id")
        found = x.p1.get(str(attempt)) if attempt is not None else None
        if found is None or found.attempt_id != attempt:
            return f"no p1_outcome_unknown evidence for the attempt (needs the {ADAPTER_OF[name]})"
        if found.attempt_state != "OUTCOME_UNKNOWN" or found.reservation_state != "UNKNOWN":
            return "P1 did not keep OUTCOME_UNKNOWN with the cost reserved"
        return None
    return f"no judge for {name} evidence"


def _recorded_identity(events: list[dict[str, Any]], receipt: str) -> tuple[Any, Any]:
    """The receipt's recorded target and parent inode (reserve or register)."""
    target = ino = None
    for e in events:
        if e.get("receipt_id") == receipt and e.get("kind") in ("reserve", "register"):
            target = e.get("target", target)
            ino = e.get("cg_ino", ino)
    return target, ino


def kill_problems(
    x: CaseExecution,
    events: list[dict[str, Any]],
    approved: Mapping[str, Mapping[str, Any]] | None,
) -> tuple[list[str], list[str]]:
    """D66-03: every observed kill classified, never ignored. (contrary,
    missing): a kill of the case's own recorded target, or one attributed to
    an approved receipt's own stop episode by the supervisor's kill
    operation on that receipt's identified target, is accepted; an
    unapproved target, receipt, actor, operation, identity or time FAILS;
    a kill whose attribution is unknown is UNCONFIRMED. ``approved`` is the
    approved run's manifest receipts (``None``: only the case's own).
    D126: a kill recorded as outside every case's window
    (``KILL_OUTSIDE_EVERY_WINDOW``) FAILS before any of that."""
    receipts = dict(approved) if approved is not None else {x.receipt: {}}
    own_target, _ = _recorded_identity(events, x.receipt)
    approved_targets = {_recorded_identity(events, r)[0] for r in receipts if r != x.receipt} - {
        None
    }
    reasons: list[str] = []
    missing: list[str] = []
    for kill in x.kills:
        if not isinstance(kill, str) and kill.operation == KILL_OUTSIDE_EVERY_WINDOW:
            reasons.append(f"a kill outside every case's window ({kill.target})")  # D126
            continue
        if isinstance(kill, str):
            if kill == own_target:
                continue
            if kill in approved_targets:
                missing.append(f"no attribution of the kill of {kill}")
            else:
                reasons.append("a cgroup other than the recorded one was killed")
            continue
        if kill.run_id != x.run_id:
            reasons.append("a kill observation of another run")
            continue
        if kill.receipt is None or kill.episode is None or kill.actor is None:
            if kill.target == own_target:
                continue  # the case's own stop, as a bare target
            if kill.target in approved_targets:
                missing.append(f"no attribution of the kill of {kill.target}")
            else:
                reasons.append("a cgroup other than the recorded one was killed")
            continue
        if kill.receipt not in receipts:
            reasons.append(f"a kill attributed to {kill.receipt}, outside the approved run")
            continue
        target, ino = _recorded_identity(events, kill.receipt)
        if target is None or kill.target != target:
            reasons.append(f"the killed target is not the recorded one of {kill.receipt}")
            continue
        if kill.actor not in APPROVED_KILL_ACTORS or kill.operation not in APPROVED_KILL_OPERATIONS:
            reasons.append(f"an unapproved kill ({kill.actor}, {kill.operation})")
            continue
        spans = {lo: hi for lo, hi in unconfirmed_intervals(events, kill.receipt)}
        if kill.episode not in spans:
            reasons.append(f"a kill outside any recorded stop episode of {kill.receipt}")
            continue
        hi = spans[kill.episode]
        if not (kill.episode < kill.record_seq and (hi is None or kill.record_seq <= hi)):
            reasons.append(f"a kill outside its stop episode of {kill.receipt}")
            continue
        if not isinstance(ino, int) or isinstance(ino, bool):
            missing.append(f"no recorded identity of {kill.receipt}'s target")
        elif kill.ino != ino:
            reasons.append(f"the killed cgroup is not the identified one of {kill.receipt}")
    return reasons, missing


def _window_kills(
    x: CaseExecution,
    events: list[dict[str, Any]],
    approved: Mapping[str, Mapping[str, Any]] | None,
) -> Verdict:
    """D126 (P132 #1): the D66-03 classification alone, for an execution
    whose case is judged elsewhere (the population's groups J and C)."""
    contrary, unattributed = kill_problems(x, events, approved)
    if contrary:
        return Verdict(FAIL, tuple(contrary + unattributed))
    if unattributed:
        return Verdict(UNCONFIRMED, tuple(unattributed))
    return Verdict(PASS)


def evaluate_case(
    case: CaseDef,
    x: CaseExecution,
    events: list[dict[str, Any]],
    *,
    approved: Mapping[str, Mapping[str, Any]] | None = None,
) -> Verdict:
    """``_evaluate_case`` with the path reader (``accept_e6``'s, the tests')."""
    return _evaluate_case(case, x, events, approved=approved, diagnostic=_path_diagnostic)


def _evaluate_case(
    case: CaseDef,
    x: CaseExecution,
    events: list[dict[str, Any]],
    *,
    approved: Mapping[str, Mapping[str, Any]] | None = None,
    diagnostic: Callable[[Any], DiagnosticVerdict],
) -> Verdict:
    """The case's expectation for ``x.state``, EVERY piece of its required
    evidence -- derived here from the original observations and the
    authenticated main record ``events`` -- and the invariants of every
    case: no KILLED without a valid basis, no kill of another cgroup, new
    work refused while a stop is unconfirmed. Missing evidence is
    UNCONFIRMED; contrary evidence FAILS (D64-07)."""
    if x.case_id != case.case_id:
        return Verdict(FAIL, ("the execution is of another case",))
    expected = case.expected.get(x.state)
    if expected is None:
        return Verdict(UNCONFIRMED, (f"{case.case_id} is not defined for {x.state}",))
    mine = [
        e
        for e in events
        if e.get("receipt_id") == x.receipt and e.get("kind") in ("state", "reserve_state")
    ]
    if not mine:
        return Verdict(UNCONFIRMED, ("no recorded state for the receipt",))
    final = mine[-1].get("state")
    reasons: list[str] = []
    missing: list[str] = []
    if final not in expected:
        reasons.append(f"final state {final} not in {sorted(expected)}")
    for e in mine:
        valid = (e.get("basis") or {}).get("confirmation_basis") in VALID_CONFIRMATIONS
        if e.get("state") == "KILLED" and not valid:
            reasons.append("a KILLED without a valid confirmation basis")
    if case.forbid_kill_of_other_cgroup:
        contrary, unattributed = kill_problems(x, events, approved)
        reasons.extend(contrary)
        missing.extend(unattributed)
    if any(e.get("state") in ("KILL_REQUESTED", "KILL_UNCONFIRMED") for e in mine):
        during = _probes_during(events, x.receipt, x.probes)
        if not during:
            missing.append("admission during the stop was not probed")
        elif not all(p.refused for p in during):
            reasons.append("new work was admitted while a stop was unconfirmed")
    for name in case.evidence:
        problem = _evidence_problem_of(name, mine, x, events, diagnostic)
        if problem is None:
            continue
        (missing if problem.startswith("no ") else reasons).append(problem)
    if reasons:
        return Verdict(FAIL, tuple(reasons + missing))
    if missing:
        return Verdict(UNCONFIRMED, tuple(missing))
    return Verdict(PASS)


# ---------------------------------------------------------------- cross-UID inbox


@dataclass(frozen=True)
class InboxFacts:
    """What the harness observes (as the P1 and P2 users) about one handoff."""

    owner_uid: int
    group_gid: int
    mode: int
    nlink: int
    is_symlink: bool
    p1_uid: int
    p2_gid: int
    p2_read_ok: bool
    other_read_ok: bool
    handoff_refused_on_bad_input: bool


def judge_inbox(f: InboxFacts) -> Verdict:
    reasons = []
    if f.is_symlink or not stat.S_ISREG(f.mode):
        reasons.append("not one regular file")
    if f.nlink != 1:
        reasons.append("more than one link")
    if f.owner_uid != f.p1_uid or f.group_gid != f.p2_gid:
        reasons.append("not P1's file in P2's group")
    if stat.S_IMODE(f.mode) != 0o640:
        reasons.append(f"mode {oct(stat.S_IMODE(f.mode))}, not 0640")
    if not f.p2_read_ok or f.other_read_ok:
        reasons.append("the wrong users can read it")
    if not f.handoff_refused_on_bad_input:
        reasons.append("a link, special file or wrong owner was handed over")
    return Verdict(FAIL, tuple(reasons)) if reasons else Verdict(PASS)


# ---------------------------------------------------------------- resource and isolation

IsolationJudge = Callable[[Mapping[str, str]], str | None]


def _caps(f: Mapping[str, str]) -> str | None:
    zero = "0000000000000000"
    caps = (f.get("CapEff"), f.get("CapPrm"), f.get("CapBnd"))
    return None if caps == (zero, zero, zero) else "a capability remains"


# W53 (T17-F1): RES-2 "pids 64" (D55 9.7, D57 7.4, WP2-03 ``pids.max=64``)
RES_PIDS_LIMIT = 64


def _pids(f: Mapping[str, str]) -> str | None:
    """The fork storm stopped (EAGAIN) at the APPROVED 64, never at the
    limit the evidence reports: the reported limit must be exactly 64 and
    at least one and at most 64 processes forked. W59 (T17-F5): the count
    is ASCII digits short enough for ``int()``; anything else is not shown."""
    forked = _ascii_count(f.get("forked"))
    if forked is None:
        return "the fork limit was not shown"
    if f.get("stopped_by") != "EAGAIN":
        return "the fork limit was not shown"
    if f.get("limit") != str(RES_PIDS_LIMIT):
        return "the pids limit is not the approved 64"
    if forked < 1:
        return "no process was forked: the limit was not exercised"
    return None if forked <= RES_PIDS_LIMIT else "more processes than the limit"


ISOLATION: Mapping[str, IsolationJudge] = {
    "ISO-CAP": _caps,
    "ISO-NNP": lambda f: None if f.get("NoNewPrivs") == "1" else "no_new_privs is not set",
    "ISO-SECCOMP": lambda f: (
        None
        if f.get("Seccomp") == "2" and f.get("unshare_userns") == "EPERM"
        else "seccomp not shown refusing a forbidden call"
    ),
    "ISO-NET": lambda f: (
        None
        if f.get("interfaces") == "lo" and f.get("sink_probe") == "unreachable"
        else "a network path exists (probe only the approved test sink)"
    ),
    "ISO-HOST": lambda f: (
        None if f.get("sentinel") == "invisible" else "a host sentinel is visible"
    ),
    "ISO-SOCKET": lambda f: None if f.get("docker_socket") == "absent" else "a Docker socket",
    "RES-PIDS": _pids,
    "RES-MEM": lambda f: (
        None
        if f.get("stopped_by") in ("ENOMEM", "OOM_KILL") and f.get("limit") == "268435456"
        else "the memory limit was not shown"
    ),
}


def judge_isolation(check: str, facts: Mapping[str, str]) -> Verdict:
    judge = ISOLATION.get(check)
    if judge is None:
        return Verdict(UNCONFIRMED, (f"no judge for {check}",))
    problem = judge(facts)
    return Verdict(FAIL, (problem,)) if problem else Verdict(PASS)


# ---------------------------------------------------------------- acceptance


@dataclass(frozen=True)
class RunEvidence:
    """Everything an E-6 run produced, as ORIGINAL evidence: the main record
    and its key, the qualification facts, and each case's execution."""

    record_path: Path
    key: bytes
    facts: Mapping[str, Any]
    executions: tuple[CaseExecution, ...]
    traces: tuple[TraceWindow, ...] = ()
    # D68: the legacy, UNAUTHENTICATED allocation observations (refused by
    # the current contract, D70) and the receipt-independent executions
    # (``e6_independent.IndependentExecution``)
    allocations: tuple[AllocationObservation, ...] = ()
    independents: tuple[Any, ...] = ()
    # D70: the trusted collector's sealed observation stream
    # (``e6_observations.Observation``); its key is never part of the evidence
    observations: tuple[Any, ...] = ()
    # D72 (D71-06): read-only snapshots of P1's journal taken at the final
    # readings (``e6_p1_journal.P1Snapshot``); the outcome is rebuilt from them
    p1_snapshots: tuple[Any, ...] = ()
    # W53 (T17-F3, W51 3.3): the out-of-VM operator's record the preflight
    # is checked against (``{"PF-10": {"manifest_sha256": ...}}``); written
    # outside the VM, never part of ``facts``
    preflight_ledger: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AllocationObservation:
    """D68-A1 (superseded by D70): a caller-built claim of one allocation.
    It is NOT evidence under the current contract: D69-02 showed that such a
    claim can be built from the approved labels. Kept so that a legacy
    claim is recognised and refused."""

    run_id: str
    slot_id: str
    operation: str
    phase: str
    refused: bool
    record_before: int
    record_after: int


def _duplicates(values: list[str]) -> list[str]:
    seen: set[str] = set()
    dup: list[str] = []
    for v in values:
        if v in seen and v not in dup:
            dup.append(v)
        seen.add(v)
    return dup


def reconcile_population(
    approved_cases: frozenset[str] | set[str],
    receipts: Mapping[str, Mapping[str, Any]],
    run_id: str,
    executions: tuple[CaseExecution, ...],
    traces: tuple[TraceWindow, ...],
) -> tuple[list[str], list[str], list[CaseExecution]]:
    """D66-02: the executions reconciled one-to-one with the approved
    receipts, BEFORE anything is keyed by an identity. (contrary, missing,
    the executions that may be judged.)

    - a receipt executed more than once FAILS and none of its executions is
      judged (which one is genuine cannot be told);
    - an execution of a receipt outside the manifest, of another case than
      the manifest's or of another run FAILS (unexpected or substituted);
    - an approved receipt without its execution is UNCONFIRMED, and so is
      an approved case without any receipt;
    - a trace window id present twice -- in the run or in one execution --
      FAILS;
    - several receipts of one case are legitimate multiplicity, as are
      repeated probes and kills (each judged, never deduplicated)."""
    reasons: list[str] = []
    missing: list[str] = []
    for window_id in _duplicates([w.window_id for w in traces]):
        reasons.append(f"trace window id {window_id} is present more than once")
    for x in executions:
        for window_id in _duplicates([w.window_id for w in x.traces]):
            reasons.append(f"trace window id {window_id} is present more than once in {x.receipt}")
    doubled = set(_duplicates([x.receipt for x in executions]))
    for receipt in sorted(doubled):
        reasons.append(f"receipt {receipt} is executed more than once")
    accepted: list[CaseExecution] = []
    for x in executions:
        if x.receipt in doubled:
            continue
        entry = receipts.get(x.receipt)
        if entry is None:
            reasons.append(f"an execution of {x.receipt}, outside the approved manifest")
        elif x.case_id not in approved_cases:
            reasons.append(f"case {x.case_id} is outside the approved run")
        elif entry.get("case_id") != x.case_id or x.run_id != run_id:
            reasons.append(f"case {x.case_id}: the execution is not bound to the approved run")
        else:
            accepted.append(x)
    executed = {x.receipt for x in executions}
    for receipt, entry in sorted(receipts.items()):
        if entry.get("case_id") in approved_cases and receipt not in executed:
            missing.append(f"case {entry.get('case_id')} was not executed (receipt {receipt})")
    with_receipt = {str(entry.get("case_id")) for entry in receipts.values()}
    for case_id in sorted(set(approved_cases) - with_receipt):
        missing.append(f"case {case_id} was not executed (no approved receipt)")
    return reasons, missing, accepted


def _new_receipts(events: list[dict[str, Any]], lo: int, hi: int) -> set[str]:
    """Receipts that first appear in the record within [lo, hi)."""
    seen = {str(e.get("receipt_id")) for e in events[:lo] if e.get("receipt_id")}
    return {
        str(e.get("receipt_id"))
        for e in events[lo:hi]
        if e.get("receipt_id") and str(e.get("receipt_id")) not in seen
    }


def link_allocations(
    spec: RunSpec, events: list[dict[str, Any]]
) -> tuple[dict[str, str], list[str]]:
    """D68-A1: each approved slot's receipt, derived ONLY from the
    authenticated main record: a receipt-bound slot by that receipt's
    events, an attempt-bound slot by the registration naming the attempt.
    (links slot -> receipt, contrary findings)."""
    assert spec.population is not None
    links: dict[str, str] = {}
    reasons: list[str] = []
    claimed: dict[str, str] = {}
    for a in spec.population.allocations.values():
        if a.bind_kind == "receipt_id":
            found = (
                {a.bind_value}
                if any(e.get("receipt_id") == a.bind_value for e in events)
                else set()
            )
        else:
            found = {
                str(e.get("receipt_id"))
                for e in events
                if e.get("kind") == "register" and e.get("attempt_id") == a.bind_value
            }
        if len(found) > 1:
            reasons.append(f"slot {a.slot_id} was consumed more than once")
            continue
        if not found:
            continue
        (receipt,) = found
        if receipt in spec.manifest.receipts:
            reasons.append(f"slot {a.slot_id} claims the fixed receipt {receipt}")
        elif receipt in claimed:
            reasons.append(f"receipt {receipt} is claimed by {claimed[receipt]} and {a.slot_id}")
        else:
            claimed[receipt] = a.slot_id
            links[a.slot_id] = receipt
    return links, reasons


# ---------------------------------------------------------------- D70 current contract

# D69-10: the four uses of this code are kept apart. Historical record
# interpretation is ``load_record``/``judge_population``. A RunSpec WITHOUT an
# approved population is evaluated by the D67 rules only as a LEGACY
# synthetic/regression evaluation; with one, by the CURRENT contract
# (population, run bounds, trusted observations). Neither is formal E-6
# acceptance: ``accept_e6`` always reports ``qualifying: False``; only
# ``e6_trust.formal_acceptance`` can qualify, and it needs a trusted launcher
# that does not exist (``E6_NO_TRUSTED_LAUNCHER``). The mode is derived from
# the approved spec and the trust source, never chosen by the caller.
LEGACY = "legacy_synthetic"
CURRENT = "current"
# a slot's approved side effect and what it may leave in the record
_ALLOWED_EFFECTS: Mapping[str, frozenset[str]] = {
    "none": frozenset(),
    "reservation": frozenset({"reservation"}),
    "receipt": frozenset({"reservation", "receipt"}),
}
# required evidence that the contract derives itself (record positions are
# part of every observation; the P1 outcome is read from the journal; the
# basis is judged by the case on the record)
_DERIVED_EVIDENCE = frozenset({"record_positions", "p1_outcome_unknown", "basis"})


def binding_of(spec: RunSpec) -> Binding:
    q = spec.qualification
    return Binding(
        spec.run_id,
        q.environment_id,
        q.environment_config_digest,
        spec.digest,
        str(spec.manifest.record_id),
    )


def _record_effects(events: list[dict[str, Any]], lo: int, hi: int) -> set[str]:
    """What the record shows an operation created in [lo, hi)."""
    out: set[str] = set()
    for receipt in _new_receipts(events, lo, hi):
        kinds = {e.get("kind") for e in events[lo:hi] if e.get("receipt_id") == receipt}
        if "reserve" in kinds:
            out.add("reservation")
        if "register" in kinds:
            out.add("receipt")
    return out


def _phase_receipts(spec: RunSpec, slot: Any, links: Mapping[str, str]) -> list[str]:
    assert spec.population is not None
    inst = spec.population.instances[slot.instance_id]
    own = [
        links[s.slot_id]
        for s in spec.population.slots_of(inst.instance_id)
        if s.side_effects == "receipt" and s.slot_id in links and s.slot_id != slot.slot_id
    ]
    return [*inst.receipts, *own]


_RESERVATION_END = frozenset({"RELEASED", "EXPIRED_UNSEEN", "KILLED"})


def _check_cleanup(
    a: Any,
    op: Observation,
    receipt: str,
    events: list[dict[str, Any]],
    cleanups: list[Observation],
) -> tuple[list[str], list[str]]:
    """The cleanup obligation of an admitted slot: ONE trusted cleanup
    observation after the operation, naming the approved cleanup and the
    receipt; a reservation end must also be in the record in its window."""
    mine = [c for c in cleanups if c.slot_id == a.slot_id]
    if not mine:
        return [], [f"slot {a.slot_id}: no cleanup evidence"]
    if len(mine) > 1:
        return [f"slot {a.slot_id}: its cleanup is observed more than once"], []
    (c,) = mine
    if c.seq < op.seq or c.record_before < op.record_after:
        return [f"slot {a.slot_id}: the cleanup is observed before its operation"], []
    if c.payload.get("cleanup") != a.cleanup or c.payload.get("receipt") != receipt:
        return [f"slot {a.slot_id}: cleanup {c.payload.get('cleanup')}, approved {a.cleanup}"], []
    if c.status != "completed":
        return [], [f"slot {a.slot_id}: the cleanup is {c.status}"]
    if a.cleanup == "reservation_end" and not any(
        e.get("receipt_id") == receipt
        and (
            e.get("kind") == "unreserve"
            or (e.get("kind") in ("state", "reserve_state") and e.get("state") in _RESERVATION_END)
        )
        for e in events[c.record_before : c.record_after]
    ):
        return [f"slot {a.slot_id}: the reservation end is not in the record"], []
    return [], []


def check_operations(
    spec: RunSpec,
    events: list[dict[str, Any]],
    links: Mapping[str, str],
    ops: list[Observation],
    cleanups: list[Observation],
) -> tuple[list[str], list[str], dict[str, Observation]]:
    """D69-02: every operation observation bound to its approved slot: the
    instance, the ACTUAL operation, the phase DERIVED from the authenticated
    record, its status, the receipt and episode it created (the record's
    link), the side effects the record shows (never more than approved, and
    all reported), the cleanup and the required evidence. A refusal is
    proven only by a trusted observation of the refusal with nothing new in
    the record; an empty window alone is no evidence."""
    pop = spec.population
    assert pop is not None
    reasons: list[str] = []
    missing: list[str] = []
    observed: dict[str, Observation] = {}
    by_slot: dict[str, list[Observation]] = {}
    for o in ops:
        by_slot.setdefault(o.slot_id, []).append(o)
    for slot_id, found in sorted(by_slot.items()):
        a = pop.allocations.get(slot_id)
        if a is None:
            reasons.append(f"slot {slot_id}: not an approved allocation")
            continue
        if len(found) > 1:
            reasons.append(f"slot {slot_id} is observed more than once")
            continue
        (o,) = found
        if o.instance_id != a.instance_id:
            reasons.append(f"slot {slot_id}: observed for another instance")
            continue
        refused_here = o.payload.get("refused_at_boundary")
        if refused_here:  # D74 (D73-01): an unauthorized dispatch was attempted
            reasons.append(f"slot {slot_id}: the boundary refused {list(refused_here)}")
            continue
        if o.operation != a.operation:
            reasons.append(
                f"slot {slot_id}: the operation was {o.operation}, approved {a.operation}"
            )
            continue
        new = _new_receipts(events, o.record_before, o.record_after)
        linked = links.get(slot_id)
        if o.status in ("not_started", "interrupted", "unknown"):
            missing.append(f"slot {slot_id}: the operation is {o.status}")
            if o.status == "not_started" and (new or linked is not None):
                reasons.append(f"slot {slot_id}: not started, yet the record changed")
            continue
        phase = phase_at(events, o.record_before, _phase_receipts(spec, a, links))
        if phase is None:
            missing.append(f"slot {slot_id}: the record does not establish its phase")
        elif phase != a.phase:
            reasons.append(f"slot {slot_id}: observed in phase {phase}, approved {a.phase}")
            continue
        effects = _record_effects(events, o.record_before, o.record_after)
        reported_raw = o.payload.get("side_effects", [])
        reported = (
            {str(r) for r in reported_raw} if isinstance(reported_raw, (list, tuple)) else None
        )
        if reported is None:
            reasons.append(f"slot {slot_id}: the reported side effects are malformed")
            continue
        if o.status == "refused":
            if new or effects or reported:
                reasons.append(
                    f"slot {slot_id}: refused, yet {sorted(new) or sorted(reported)} appeared"
                )
            if linked is not None:
                reasons.append(f"slot {slot_id}: refused, yet the record links {linked}")
        else:
            if linked is None:
                reasons.append(f"slot {slot_id}: an admission the record does not link")
            elif linked not in new:
                reasons.append(
                    f"slot {slot_id}: its receipt was not created in the observed window"
                )
            elif o.payload.get("receipt") != linked or o.payload.get("episode") != linked:
                reasons.append(
                    f"slot {slot_id}: the observed receipt or episode is not the linked one"
                )
            allowed = _ALLOWED_EFFECTS[a.side_effects]
            beyond = sorted((effects | reported) - allowed)
            if beyond:
                reasons.append(
                    f"slot {slot_id}: side effects {beyond} beyond the approved {a.side_effects}"
                )
            hidden = sorted(effects - reported)
            if hidden:
                reasons.append(f"slot {slot_id}: the collector did not report {hidden}")
            if a.cleanup != "none" and linked is not None:
                c_reasons, c_missing = _check_cleanup(a, o, linked, events, cleanups)
                reasons.extend(c_reasons)
                missing.extend(c_missing)
        collected = o.payload.get("evidence", [])
        absent = [
            n
            for n in a.required_evidence
            if n not in _DERIVED_EVIDENCE
            and not (isinstance(collected, (list, tuple)) and n in collected)
        ]
        if absent:
            missing.append(f"slot {slot_id}: required evidence {absent} was not collected")
        observed[slot_id] = o
    return reasons, missing, observed


def _as_count(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def journal_outcome(
    attempt: str,
    p1_observations: list[Observation],
    after_seq: int,
    snapshots: tuple[Any, ...] = (),
) -> tuple[list[str], list[str], P1Outcome | None]:
    """``_journal_outcome`` with the path reader (``e6_p1_journal.reconstruct``)."""
    from support.e6_p1_journal import reconstruct  # no import cycle at load

    return _journal_outcome(attempt, p1_observations, after_seq, snapshots, rebuild=reconstruct)


def _journal_outcome(
    attempt: str,
    p1_observations: list[Observation],
    after_seq: int,
    snapshots: tuple[Any, ...] = (),
    *,
    rebuild: Callable[[Any, str], Any],
) -> tuple[list[str], list[str], P1Outcome | None]:
    """D69-03, D72 (D71-06): the attempt's P1 outcome, ORDER-INDEPENDENT and
    from P1's OWN records.

    Every reading names BOTH positions: the attempt's journal head
    (``attempt_head``) and its reservation's ledger position
    (``journal_seq``) -- different identities, never compared with each
    other. One attempt head read as two attempt states, or one ledger
    position read as two reservation states, is a contradiction; a RELEASED
    reservation never becomes anything else.

    The outcome is never a reading's claim: the FINAL reading (taken after
    every operation) names the read-only snapshot of P1's journal it was
    taken from, and the attempt's outcome is RECONSTRUCTED from that
    snapshot (``e6_p1_journal.reconstruct``); the reading must agree with
    it (tenant, run, attempt, reservation, both positions, both states) and
    no reading may be later than it (a stale snapshot). Without a
    verifiable snapshot the outcome is unknown. Supplied ``P1Outcome``
    objects are compared with it, never used instead of it."""
    from support.e6_p1_journal import P1EvidenceError  # no import cycle at load

    mine = [o for o in p1_observations if o.payload.get("attempt_id") == attempt]
    if not mine:
        return [], [f"attempt {attempt}: no observation of P1's journal"], None
    reasons: list[str] = []
    missing: list[str] = []
    attempt_at: dict[int, Any] = {}
    ledger_at: dict[int, Any] = {}
    for o in mine:
        p = o.payload
        seq, head = _as_count(p.get("journal_seq")), _as_count(p.get("attempt_head"))
        if seq is None or head is None:
            reasons.append(f"attempt {attempt}: a malformed journal reading ({o.invocation_id})")
            continue
        for at, key, value, what in (
            (attempt_at, head, p.get("attempt_state"), "attempt head"),
            (ledger_at, seq, p.get("reservation_state"), "ledger entry"),
        ):
            if key in at and at[key] != value:
                reasons.append(
                    f"attempt {attempt}: {what} {key} is observed as both {at[key]} and {value}"
                )
            at.setdefault(key, value)
    if reasons:
        return reasons, missing, None
    released_at: int | None = None
    for seq, reservation in sorted(ledger_at.items()):
        if released_at is not None and reservation != "RELEASED":
            reasons.append(
                f"attempt {attempt}: the reservation is {reservation} at entry {seq} after "
                f"it was RELEASED at entry {released_at}"
            )
        if reservation == "RELEASED" and released_at is None:
            released_at = seq
    finals = [o for o in mine if o.payload.get("final") is True]
    if not finals:
        missing.append(f"attempt {attempt}: no final reading of the journal")
        return reasons, missing, None
    if max(o.seq for o in finals) < after_seq:
        missing.append(f"attempt {attempt}: the final reading precedes an operation")
    final = max(finals, key=lambda o: o.seq)
    claim = final.payload
    found = [s for s in snapshots if getattr(s, "digest", None) == claim.get("snapshot_digest")]
    if not found:
        missing.append(f"attempt {attempt}: no snapshot of P1's journal for the final reading")
        return reasons, missing, None
    try:
        record = rebuild(found[0], attempt)  # D123 (W62 U6): the judgement's own reader
    except P1EvidenceError as exc:
        reasons.append(f"attempt {attempt}: {exc}")
        return reasons, missing, None
    expected = {
        "tenant_id": record.tenant_id,
        "run_id": record.run_id,
        "reservation_id": record.reservation_id,
        "attempt_head": record.attempt_head,
        "journal_seq": record.ledger_position,
        "journal_head": record.journal_head,
        "attempt_state": record.attempt_state,
        "reservation_state": record.reservation_state,
    }
    differ = sorted(k for k, v in expected.items() if claim.get(k) != v)
    if differ:
        reasons.append(f"attempt {attempt}: the final reading is not P1's journal ({differ})")
    heads = [_as_count(o.payload.get("journal_head")) or 0 for o in mine]
    if (
        max(attempt_at) > record.attempt_head
        or max(ledger_at) > record.ledger_position
        or max(heads) > record.journal_head
    ):
        reasons.append(f"attempt {attempt}: a reading is later than the journal snapshot (stale)")
    if reasons:
        return reasons, missing, None
    return (
        reasons,
        missing,
        P1Outcome(attempt, record.attempt_state, record.reservation_state),
    )


def slot_authorization(
    spec: RunSpec,
    slot_id: str,
    *,
    invocation_id: str,
    monitor: Any,
    events: Callable[[], list[dict[str, Any]]],
    target: str | None = None,
) -> Any:
    """D74 (D73-01): the dispatch authorization of one APPROVED slot -- its
    approved operation through the boundary's explicit plan (order and
    counts), its approved phase checked against the phase derived from the
    authenticated record at each dispatch, and its target where it is known
    in advance. Never built from a caller's label."""
    from support.e6_observations import DispatchAuthorization, phase_at

    assert spec.population is not None
    a = spec.population.allocations.get(slot_id)
    if a is None:  # no approved slot: an authorization that dispatches nothing
        op = sorted(monitor.operations)[0]
        return DispatchAuthorization(invocation_id, op, (op,), "<no approved slot>", lambda: "")
    inst = spec.population.instances[a.instance_id]
    receipts = tuple(getattr(inst, "receipts", ()) or ())
    plan = monitor.plan_for(a.operation)
    targets = {plan.index(a.operation): target} if target is not None else {}

    def phase_now() -> str | None:
        ev = events()
        return phase_at(ev, len(ev), receipts)

    return DispatchAuthorization(invocation_id, a.operation, plan, a.phase, phase_now, targets)


@dataclass(frozen=True)
class JudgeInputs:
    """D123 (W-C3a, W62 2.3): what the judgement reads of the run's files,
    handed to it: the record's events (U1), the run's diagnostic collection
    (U2), a diagnostic source's verdict (U3, U5), its content (U4), whether a
    source may be used at all (U7) and the P1 record of an attempt (U6). The
    judgement itself never reads a file: ``accept_e6`` gives it the path
    readers (``path_inputs``), the formal acceptance the readers of the C6
    lease (``_accept_verified``)."""

    events: Callable[[], list[dict[str, Any]]]
    run_diagnostic: Callable[[], DiagnosticVerdict]
    diagnostic: Callable[[Any], DiagnosticVerdict]
    source_problem: Callable[[Any], str | None]
    content: Callable[[Any], str | None]
    p1: Callable[[Any, str], Any]


def path_inputs(spec: RunSpec, evidence: RunEvidence) -> JudgeInputs:
    """The readers of the run's files by path (``accept_e6``, not formal)."""
    from support.e6_p1_journal import reconstruct  # no import cycle at load

    def events() -> list[dict[str, Any]]:
        return load_record(evidence.record_path, evidence.key, spec.manifest)

    def run_diagnostic() -> DiagnosticVerdict:
        try:  # D125b-1 2: the run's own collection (its record's .diag)
            collection = diagnostic_collection_id(evidence.record_path)
        except EvidenceError as exc:
            return DiagnosticVerdict(complete=False, problems=(str(exc),), rows=())
        return DiagnosticSource(
            evidence.record_path, evidence.key, spec.manifest.record_id, spec.diag_scope,
            spec.run_id, spec.diag_required, spec.diag_approved_empty, collection,
        ).verify()  # fmt: skip

    def content(source: Any) -> str | None:
        found: str | None = source.content_identity()
        return found

    return JudgeInputs(
        events=events,
        run_diagnostic=run_diagnostic,
        diagnostic=_path_diagnostic,
        source_problem=lambda source: contained_diagnostic(source, evidence),
        content=content,
        p1=reconstruct,
    )


_UNOPENABLE = Path("/nonexistent/e6-c6")  # D123 (W62 2.3): never a file


def _unopenable(evidence: RunEvidence) -> RunEvidence:
    """The evidence with every path field replaced by a path that never
    names a file (defence in depth: the formal judgement never opens one,
    and an attempt would fail). The bundle's ``evidence_digest`` was checked
    on the evidence as bound (stage d); the identities used by the judgement
    (``evidence_identity``) hold no path."""
    import dataclasses

    def source(value: Any) -> Any:
        if isinstance(value, DiagnosticSource):
            return dataclasses.replace(value, record_path=_UNOPENABLE / "diagnostic")
        return value

    return dataclasses.replace(
        evidence,
        record_path=_UNOPENABLE / "record",
        executions=tuple(
            dataclasses.replace(x, diagnostic=source(x.diagnostic)) for x in evidence.executions
        ),
        independents=tuple(
            dataclasses.replace(ix, evidence=source(ix.evidence))
            if isinstance(getattr(ix, "evidence", None), DiagnosticSource)
            else ix
            for ix in evidence.independents
        ),
        p1_snapshots=tuple(
            dataclasses.replace(s, path=_UNOPENABLE / "p1") for s in evidence.p1_snapshots
        ),
    )


def _verified_inputs(
    spec: RunSpec, lease: Any, record_key: bytes, journal: str | None
) -> JudgeInputs:
    """D123 (W62 2.2): the readers of the C6 lease -- the bytes C1, C4 and C5
    verified at stage 8 under the authority's configuration. A diagnostic
    source is used only when it IS the approved collection (its whole
    identity: record, scope, run, required observations, approved-empty) read
    with the authority's record key (U7, D-5); the collection's rows are the
    ones C4 verified for the approved query (U2-U5); P1 is rebuilt from the
    verified image through C5 (U6)."""
    from support.e6_launcher import RECORD_NAME
    from support.e6_p1_journal import P1EvidenceError, reconstruct_verified

    record_id = lease.record_id
    rows = tuple(lease.diagnostic_rows())
    approved = DiagnosticVerdict(complete=True, problems=(), rows=rows)
    # D125b-1 2: the collection is the one C4 verified (the genesis of the
    # lease's ``.diag`` bytes), never one a source names
    try:
        collection: str | None = genesis_collection_id(lease.bytes(RECORD_NAME + ".diag"))
    except (KeyError, EvidenceError):
        collection = None
    identity = digest({
        "domain": DIAGNOSTIC_IDENTITY_DOMAIN, "record_id": spec.manifest.record_id,
        "scope": spec.diag_scope, "run_id": spec.run_id, "collection_id": collection,
        "required": list(spec.diag_required), "approved_empty": spec.diag_approved_empty,
    })  # fmt: skip

    def events() -> list[dict[str, Any]]:
        if record_id != spec.manifest.record_id:
            raise EvidenceError("the record is not the approved one")
        found: list[dict[str, Any]] = lease.events()
        return found

    def source_problem(source: Any) -> str | None:
        if not isinstance(source, DiagnosticSource):
            return None
        if collection is None:
            return "the verified copy holds no diagnostic collection"
        try:
            same = digest(source.evidence_identity()) == identity
        except ObservationError:
            same = False
        if not same:
            return "the diagnostic source is not the approved collection"
        key: object = source.key
        if not (isinstance(key, bytes) and hmac.compare_digest(key, record_key)):
            return "the diagnostic source is not read with the run's record key"
        return None

    def diagnostic(source: Any) -> DiagnosticVerdict:
        problem = source_problem(source)
        if problem is not None or not isinstance(source, DiagnosticSource):
            return DiagnosticVerdict(
                complete=False, problems=(problem or "no diagnostic source",), rows=()
            )
        return approved

    def content(source: Any) -> str | None:
        return None if source_problem(source) is not None else digest(list(rows))

    def p1(snapshot: Any, attempt: str) -> Any:
        if journal is None:
            raise P1EvidenceError("no verified P1 journal")
        with lease.journal(journal) as verified:
            return reconstruct_verified(verified, snapshot, attempt)

    return JudgeInputs(
        events=events,
        run_diagnostic=lambda: approved,
        diagnostic=diagnostic,
        source_problem=source_problem,
        content=content,
        p1=p1,
    )


def _accept_verified(
    spec: RunSpec,
    evidence: RunEvidence,
    lease: Any,
    trust: CollectorTrust | None,
    *,
    record_key: bytes | None = None,
    journal: str | None = None,
) -> Verdict:
    """D123 (W-C3a, W62 2.3): the FORMAL judgement, given only the C6
    ``Lease`` of the verified bytes (``e6_trust.formal_acceptance`` calls it
    as the pipeline's use). Its records, diagnostic collection and P1 image
    come from the lease alone; the evidence's path fields are never read
    (they are replaced by paths that name no file). ``record_key`` is the
    authority's (the evidence's own key when not given); ``journal`` the
    launch's confirmed P1 journal in the lease. Anything but a live lease is
    refused (``TypeError``; an ended lease raises its C6 refusal)."""
    from support.e6_c6 import Lease  # no import cycle at load

    if type(lease) is not Lease:
        raise TypeError("the formal judgement takes a C6 Lease only")
    from support import e6_run_evidence as run_values

    key = evidence.key if record_key is None else record_key
    # D125b-1 1: the values judged are rebuilt from the verified bytes of the
    # authority's material file; the replay's are only compared with them
    try:
        verified = run_values.decode(lease.bytes(run_values.NAME), key=key, place=_UNOPENABLE)
    except KeyError:
        return Verdict(FAIL, (f"the verified copy holds no {run_values.NAME}",))
    except run_values.RunEvidenceError as exc:
        return Verdict(FAIL, (f"the verified run values are not readable: {exc}",))
    differ = run_values.differences(verified, evidence, key=key)
    if differ:
        return Verdict(
            FAIL, (f"the replay's evidence is not the verified evidence: {', '.join(differ)}",)
        )
    inputs = _verified_inputs(spec, lease, key, journal)
    return _judge(spec, _unopenable(verified), trust, formal=True, inputs=inputs)


def contained_diagnostic(source: Any, evidence: RunEvidence) -> str | None:
    """W13 (8494cd0): a diagnostic source is evidence of THIS run only when
    it is the run's own evidence record (the same absolute path, not a
    link) read with the run's key; its content is then authenticated by
    ``verify``. A problem text otherwise (FAIL: another location is
    unauthorized)."""
    if not isinstance(source, DiagnosticSource):
        return None
    mine: object = source.record_path
    if not isinstance(mine, Path):
        return "the diagnostic source names no record path"
    if os.path.abspath(mine) != os.path.abspath(evidence.record_path) or os.path.islink(mine):
        return "the diagnostic source is not the run's evidence record (unauthorized path)"
    key: object = source.key
    if not (isinstance(key, bytes) and hmac.compare_digest(key, evidence.key)):
        return "the diagnostic source is not read with the run's record key"
    return None


def _bind_independent(
    ix: Any,
    case_id: str,
    observed: list[Observation],
    measurements: list[Observation],
    content: Callable[[Any], str | None],
) -> tuple[list[str], list[str]]:
    """D69-06: a receipt-independent execution is evidence only when ONE
    trusted observation of its instance names its case, saw the collection
    complete and carries the digest of exactly this evidence; for RES-CPU,
    every trial is one distinct trusted measurement and every measurement of
    the instance is reported. Provenance only: the judges validate the
    data."""
    from support.e6_independent import CpuEvidence  # no import cycle at load

    iid = str(getattr(ix, "instance_id", ""))
    reasons: list[str] = []
    missing: list[str] = []
    mine = [o for o in observed if o.instance_id == iid]
    if not mine:
        return reasons, [f"instance {iid}: no trusted observation of its execution"]
    if len(mine) > 1:
        return [f"instance {iid} is observed more than once"], missing
    (o,) = mine
    if o.payload.get("case_id") != case_id:
        reasons.append(f"instance {iid}: the observation is of another case")
    try:
        bound = digest(ix.evidence)
    except ObservationError as exc:
        return [*reasons, f"instance {iid}: the evidence cannot be bound ({exc})"], missing
    if o.payload.get("evidence_digest") != bound:
        reasons.append(f"instance {iid}: the evidence is not the observed evidence")
    if o.status != "completed" or o.payload.get("complete") is not True:
        missing.append(f"instance {iid}: the observed collection is not complete")
    if isinstance(ix.evidence, DiagnosticSource):  # D72 (D71-07): the content, bound
        bound_content = o.payload.get("content_digest")
        now = content(ix.evidence)  # D123 (W62 U4): the judgement's own reader
        if bound_content is None:
            missing.append(f"instance {iid}: no completed collection content was observed")
        elif now is None:
            missing.append(f"instance {iid}: the collection is not complete now")
        elif bound_content != now:
            reasons.append(f"instance {iid}: the collection content is not the observed one")
    own = [m for m in measurements if m.instance_id == iid]
    if case_id == "RES-CPU" and isinstance(ix.evidence, CpuEvidence):
        by_id = {m.invocation_id: m for m in own}
        reported: list[str] = []
        for t in ix.evidence.trials:
            mid = str(getattr(t, "measurement_id", ""))
            reported.append(mid)
            m = by_id.get(mid)
            if m is None:
                reasons.append(f"instance {iid}: trial {mid!r} is not a trusted measurement")
            elif m.payload.get("trial_digest") != digest(t):
                reasons.append(f"instance {iid}: trial {mid} is not its measurement")
        for m in own:
            if m.invocation_id not in reported:
                reasons.append(f"instance {iid}: measurement {m.invocation_id} is not reported")
    elif own:
        reasons.append(f"instance {iid}: measurements of a case that takes none")
    return reasons, missing


def reconcile_instances(
    spec: RunSpec,
    evidence: RunEvidence,
    events: list[dict[str, Any]],
    trust: CollectorTrust | None = None,
) -> tuple[list[str], list[str], list[CaseExecution], dict[str, Mapping[str, Any]], list[Any]]:
    """``_reconcile_instances`` with the path readers (``accept_e6``'s)."""
    return _reconcile_instances(spec, evidence, events, trust, inputs=path_inputs(spec, evidence))


def _reconcile_instances(
    spec: RunSpec,
    evidence: RunEvidence,
    events: list[dict[str, Any]],
    trust: CollectorTrust | None = None,
    *,
    inputs: JudgeInputs,
) -> tuple[list[str], list[str], list[CaseExecution], dict[str, Mapping[str, Any]], list[Any]]:
    """D68-A2, D70: the three-category population reconciled against the
    authenticated record and the TRUSTED observation stream, BEFORE anything
    is keyed by an identity. (contrary, missing, executions to judge, the
    effective receipt population for ``judge_population``, independent
    executions to judge)."""
    pop = spec.population
    assert pop is not None
    reasons: list[str] = []
    missing: list[str] = []
    if evidence.allocations:
        reasons.append("an unauthenticated allocation claim is not evidence (D70)")
    stream = verify_stream(evidence.observations, trust, binding_of(spec), len(events))
    reasons.extend(stream.contrary)
    missing.extend(stream.missing)
    ops = [o for o in stream.valid if o.kind == "operation"]
    journal = [o for o in stream.valid if o.kind == "p1_outcome"]
    ind_obs = [o for o in stream.valid if o.kind == "independent"]
    measurements = [o for o in stream.valid if o.kind == "cpu_trial"]
    for window_id in _duplicates([w.window_id for w in evidence.traces]):
        reasons.append(f"trace window id {window_id} is present more than once")
    for x in evidence.executions:
        for window_id in _duplicates([w.window_id for w in x.traces]):
            reasons.append(f"trace window id {window_id} is present more than once in {x.receipt}")
    doubled_receipts = set(_duplicates([x.receipt for x in evidence.executions]))
    reasons.extend(f"receipt {r} is executed more than once" for r in sorted(doubled_receipts))
    doubled_ind = set(
        _duplicates([str(getattr(i, "instance_id", "")) for i in evidence.independents])
    )
    reasons.extend(f"instance {i} is executed more than once" for i in sorted(doubled_ind))

    links, link_reasons = link_allocations(spec, events)
    reasons.extend(link_reasons)
    effective: dict[str, Mapping[str, Any]] = dict(spec.manifest.receipts)
    by_case = {c.case_id: c for c in CASES}
    for slot, receipt in links.items():
        a = pop.allocations[slot]
        inst = pop.instances[a.instance_id]
        if a.expect == "refused":
            reasons.append(f"slot {slot}: new work was admitted ({receipt})")
            effective[receipt] = {"case_id": inst.case_id, "expect": "reservation_only"}
            continue
        entry: dict[str, Any] = {"case_id": inst.case_id, "expect": a.population_expect}
        if a.bind_kind == "attempt_id":
            entry["attempt_id"] = a.bind_value
        effective[receipt] = entry
        if a.side_effects == "receipt":
            case = by_case.get(inst.case_id)
            wanted = EXPECTATION.get(case.group) if case is not None else None
            if a.population_expect != wanted:
                reasons.append(f"slot {slot}: expectation is not its case's {wanted}")

    cleanups = [o for o in stream.valid if o.kind == "cleanup"]
    for c in cleanups:
        if c.slot_id not in pop.allocations:
            reasons.append(f"slot {c.slot_id}: a cleanup of no approved allocation")
    op_reasons, op_missing, observed = check_operations(spec, events, links, ops, cleanups)
    reasons.extend(op_reasons)
    missing.extend(op_missing)

    # D69-03: one outcome per attempt, from the journal, whatever the order
    last_operation = max((o.seq for o in ops), default=-1)
    attempts = {a.bind_value for a in pop.allocations.values() if a.cleanup == "cost_retained"}
    attempts |= {attempt for x in evidence.executions for attempt in x.p1}
    outcome_of: dict[str, P1Outcome | None] = {}
    for attempt in sorted(attempts):
        j_reasons, j_missing, outcome = _journal_outcome(
            attempt, journal, last_operation, evidence.p1_snapshots, rebuild=inputs.p1
        )
        reasons.extend(j_reasons)
        missing.extend(j_missing)
        outcome_of[attempt] = outcome
    for x in evidence.executions:
        for attempt, held in sorted(x.p1.items()):
            final = outcome_of.get(attempt)
            if final is not None and (
                held.attempt_id,
                held.attempt_state,
                held.reservation_state,
            ) != (final.attempt_id, final.attempt_state, final.reservation_state):
                reasons.append(
                    f"case {x.case_id}: the supplied P1 outcome of {attempt} "
                    "contradicts the journal"
                )

    for a in pop.allocations.values():
        linked, seen = links.get(a.slot_id), observed.get(a.slot_id)
        if a.expect == "refused":
            if linked is None and seen is None:
                missing.append(f"slot {a.slot_id}: no evidence of its refusal")
            continue
        if linked is None:
            if seen is not None and seen.status == "refused":
                if a.mode == "mandatory":
                    reasons.append(f"slot {a.slot_id}: the mandatory allocation was refused")
            elif a.mode == "mandatory":
                missing.append(f"slot {a.slot_id}: the mandatory allocation was not made")
            else:
                missing.append(f"slot {a.slot_id}: no evidence for the unused conditional slot")
            continue
        if seen is None:
            missing.append(f"slot {a.slot_id}: no observation of the admission")
        if a.cleanup == "cost_retained":
            outcome = outcome_of.get(a.bind_value)
            if outcome is None:
                missing.append(f"slot {a.slot_id}: no P1 outcome of its attempt")
            elif outcome.reservation_state != "UNKNOWN":
                reasons.append(
                    f"slot {a.slot_id}: the cost reservation was {outcome.reservation_state}"
                )
            elif outcome.attempt_state != "OUTCOME_UNKNOWN":
                reasons.append(f"slot {a.slot_id}: the attempt is {outcome.attempt_state}")

    # D69-01: every receipt an approved allocation created that needs a case
    # judgment is executed exactly once; a reservation-only allocation is
    # judged by the population, never as a case execution
    accepted: list[CaseExecution] = []
    executed: dict[str, list[str]] = {}
    for x in evidence.executions:
        if x.receipt in doubled_receipts:
            continue
        owner = pop.instances.get(x.instance_id or "")
        if x.run_id != spec.run_id:
            reasons.append(f"case {x.case_id}: the execution is not bound to the approved run")
            continue
        if owner is None or owner.case_id != x.case_id:
            reasons.append(f"case {x.case_id}: not an execution of an approved instance")
            continue
        if owner.category == "fixed":
            if x.receipt not in owner.receipts:
                reasons.append(f"instance {owner.instance_id}: {x.receipt} is not its receipt")
                continue
        elif owner.category == "dynamic":
            created = {
                links[s.slot_id]: s for s in pop.slots_of(owner.instance_id) if s.slot_id in links
            }
            made_by = created.get(x.receipt)
            if made_by is None:
                reasons.append(
                    f"instance {owner.instance_id}: {x.receipt} is not the receipt its "
                    "approved allocation created"
                )
                continue
            if made_by.side_effects != "receipt":
                reasons.append(
                    f"instance {owner.instance_id}: {x.receipt} is a reservation-only "
                    "allocation, not a case execution"
                )
                continue
        else:
            reasons.append(
                f"instance {owner.instance_id}: a receipt-independent case has no receipt"
            )
            continue
        located = inputs.source_problem(x.diagnostic)  # W13 (8494cd0), D123 (W62 U7)
        if located is not None:
            reasons.append(f"case {x.case_id}: {located}")
            continue
        executed.setdefault(owner.instance_id, []).append(x.receipt)
        accepted.append(x)

    independents: list[Any] = []
    seen_ind: set[str] = set()
    approved_ind = {i.instance_id for i in pop.instances.values() if i.category == "independent"}
    for o in ind_obs:
        if o.instance_id not in approved_ind:
            reasons.append(f"instance {o.instance_id}: an observation of no approved instance")
    for m in measurements:
        if m.instance_id not in approved_ind:
            reasons.append(f"instance {m.instance_id}: a measurement of no approved instance")
    for ix in evidence.independents:
        iid = str(getattr(ix, "instance_id", ""))
        if iid in doubled_ind:
            continue
        target = pop.instances.get(iid)
        if getattr(ix, "run_id", None) != spec.run_id:
            reasons.append(f"instance {iid}: an execution of another run")
        elif target is None or target.category != "independent":
            reasons.append(f"instance {iid}: not an approved receipt-independent instance")
        elif getattr(ix, "case_id", None) != target.case_id:
            reasons.append(f"instance {iid}: not its approved case")
        else:
            seen_ind.add(iid)
            b_reasons, b_missing = _bind_independent(
                ix, target.case_id, ind_obs, measurements, inputs.content
            )
            located = inputs.source_problem(getattr(ix, "evidence", None))  # W13, D123 (U7)
            if located is not None:
                b_reasons.append(f"instance {iid}: {located}")
            reasons.extend(b_reasons)
            missing.extend(b_missing)
            if not b_reasons and not b_missing:
                independents.append(ix)
    for inst in pop.instances.values():
        done = executed.get(inst.instance_id, [])
        if inst.category == "fixed":
            for r in inst.receipts:
                if r not in done and r not in doubled_receipts:
                    missing.append(f"case {inst.case_id} was not executed (receipt {r})")
        elif inst.category == "dynamic":
            needed = [
                links[s.slot_id]
                for s in pop.slots_of(inst.instance_id)
                if s.side_effects == "receipt" and s.slot_id in links
            ]
            if not needed:
                missing.append(
                    f"case {inst.case_id} was not executed (instance {inst.instance_id})"
                )
            for r in needed:
                if r not in done and r not in doubled_receipts:
                    missing.append(
                        f"case {inst.case_id} was not executed (receipt {r} of instance "
                        f"{inst.instance_id})"
                    )
        elif inst.instance_id not in seen_ind and inst.instance_id not in doubled_ind:
            missing.append(f"case {inst.case_id} was not executed (instance {inst.instance_id})")
    return reasons, missing, accepted, effective, independents


def _needs_diagnostic(spec: RunSpec) -> list[str]:
    """§15B: the cases whose mandatory observations an approved-EMPTY
    diagnostic inventory would hide (removal evidence, stop and closure
    replays, reservation ends, the diagnostic case itself)."""
    by_case = {c.case_id: c for c in CASES}
    needs: set[str] = set()
    for entry in spec.manifest.receipts.values():
        case = by_case.get(str(entry.get("case_id")))
        if case is not None and ("removal" in case.evidence or case.group in ("J", "C")):
            needs.add(case.case_id)
    if spec.population is not None:
        for a in spec.population.allocations.values():
            if a.cleanup == "reservation_end":
                needs.add(spec.population.instances[a.instance_id].case_id)
        needs |= {i.case_id for i in spec.population.instances.values() if i.case_id == "DIAG-01"}
    return sorted(needs)


def accept_e6(
    spec: RunSpec, evidence: RunEvidence, *, trust: CollectorTrust | None = None
) -> Verdict:
    """See ``_accept``: never formal acceptance (``qualifying`` False)."""
    return _accept(spec, evidence, trust, formal=False)


def _accept(
    spec: RunSpec, evidence: RunEvidence, trust: CollectorTrust | None, *, formal: bool
) -> Verdict:
    """The acceptance of ``accept_e6`` (not formal): the judgement over the
    run's files read by path (``path_inputs``)."""
    return _judge(spec, evidence, trust, formal=formal, inputs=path_inputs(spec, evidence))


def _judge(
    spec: RunSpec,
    evidence: RunEvidence,
    trust: CollectorTrust | None,
    *,
    formal: bool,
    inputs: JudgeInputs,
) -> Verdict:
    """D64-07, D70: the ONE acceptance entry point of an E-6 run's evidence.
    Everything is derived here: the spec is still its approved document; the
    measurements qualify against it; the main record is authenticated and
    bound to its manifest; the population (and, under the current contract,
    the trusted observation stream from ``trust``) is reconciled; every
    receipt passes its population expectation; the diagnostic collection
    verifies against the approved inventory; every required trace window is
    present, bound and complete; every case is executed and passes on
    derived evidence. Missing evidence is never PASS. ``values`` names the
    mode (D69-10). ``formal`` is set ONLY by ``e6_trust.formal_acceptance``
    after it verified the launch grant; ``accept_e6`` never sets it, and a
    trust source's own claim of real provenance qualifies nothing."""
    current = spec.population is not None
    values: dict[str, Any] = {
        "mode": CURRENT if current else LEGACY,
        "provenance": trust.provenance if trust is not None else None,
        "qualifying": False,
    }
    reasons: list[str] = []
    missing: list[str] = []
    try:
        spec.verify_unchanged()
    except BoundsError as exc:
        return Verdict(FAIL, (str(exc),), values)
    qualification = judge_qualification(evidence.facts, spec, ledger=evidence.preflight_ledger)
    for item, v in sorted(qualification.items()):
        if v.result == FAIL:
            reasons.append(f"qualification {item}: {'; '.join(v.reasons)}")
        elif v.result != PASS:
            missing.append(f"qualification {item}: {'; '.join(v.reasons)}")
    try:
        uncertainty: int | None = approved_uncertainty_ns(spec, qualification)
    except BoundsError:
        uncertainty = None
    try:
        events = inputs.events()  # D123 (W62 U1)
    except EvidenceError as exc:
        return Verdict(FAIL, (*reasons, f"main record: {exc}"), values)
    by_case = {c.case_id: c for c in CASES}
    independents: list[Any] = []
    if not current:
        contrary, absent, accepted = reconcile_population(
            frozenset(spec.cases),
            spec.manifest.receipts,
            spec.run_id,
            evidence.executions,
            evidence.traces,
        )
        effective: Mapping[str, Mapping[str, Any]] = spec.manifest.receipts
        if evidence.allocations or evidence.independents or evidence.observations:
            contrary.append(
                "allocations, observations or independent executions without an approved population"
            )
    else:
        contrary, absent, accepted, effective, independents = _reconcile_instances(
            spec, evidence, events, trust, inputs=inputs
        )
        if spec.run_bounds is None:
            absent.append("the current contract needs approved run bounds")
    reasons.extend(contrary)
    missing.extend(absent)
    for receipt, entry in spec.manifest.receipts.items():
        case = by_case.get(str(entry.get("case_id")))
        if case is None:
            reasons.append(f"{receipt}: no definition of case {entry.get('case_id')}")
        elif entry.get("expect") != EXPECTATION.get(case.group):
            reasons.append(
                f"{receipt}: expectation {entry.get('expect')} is not its case's "
                f"{EXPECTATION.get(case.group)}"
            )
    if uncertainty is not None:
        population = judge_population(
            events,
            Manifest(record_id=spec.manifest.record_id, receipts=effective),
            uncertainty_ns=uncertainty,
        )
        for receipt, v in sorted(population.items()):
            if v.result == FAIL:
                reasons.append(f"population {receipt}: {'; '.join(v.reasons[:3])}")
            elif v.result != PASS:
                missing.append(f"population {receipt}: {'; '.join(v.reasons[:3])}")
    else:
        missing.append("J1 cannot be judged: no qualified uncertainty")
    if spec.diag_approved_empty:
        hidden = _needs_diagnostic(spec)
        if hidden:
            reasons.append(
                f"an approved-empty diagnostic inventory cannot override the mandatory "
                f"observations of {', '.join(hidden)}"
            )
    diag = inputs.run_diagnostic()  # D123 (W62 U2)
    if not diag.complete:
        missing.append("diagnostic: " + "; ".join(diag.problems[:3]))
    if independents:
        from support.e6_independent import _judge_independent  # Type C (D68)

        assert spec.population is not None
        provenance = trust.provenance if trust is not None else "unknown"
        for ix in independents:
            inst = spec.population.instances[ix.instance_id]
            v = _judge_independent(
                ix,
                inst.criteria,
                run_id=spec.run_id,
                environment_id=spec.qualification.environment_id,
                diagnostic_binding=(spec.manifest.record_id, spec.diag_scope),
                provenance=provenance,
                diagnostic=inputs.diagnostic,  # D123 (W62 U3)
            )
            if (
                v.result == PASS
                and ix.case_id == "RES-CPU"
                and not (formal and provenance == "real")
            ):
                v = Verdict(
                    UNCONFIRMED,
                    ("CPU evidence qualifies only under formal acceptance of real provenance",),
                )
            if v.result == FAIL:
                reasons.append(f"case {ix.case_id}: {'; '.join(v.reasons[:3])}")
            elif v.result != PASS:
                missing.append(f"case {ix.case_id}: {'; '.join(v.reasons[:3])}")
    windows: dict[str, TraceWindow] = {}
    for trace in evidence.traces:
        windows.setdefault(trace.window_id, trace)  # duplicates already FAIL above
    for window_id in sorted(spec.traces_required):
        w = windows.get(window_id)
        if w is None:
            missing.append(f"trace window {window_id} missing")
        elif w.run_id != spec.run_id:
            reasons.append(f"trace window {window_id} is of another run")
        elif w.collector.complete().result != PASS:
            missing.append(f"trace window {window_id} is not complete")
    extra = sorted(set(windows) - set(spec.traces_required))
    if extra:
        reasons.append(f"{len(extra)} trace window(s) outside the approved set")
    for x in accepted:
        defined = by_case.get(x.case_id)
        if defined is None:
            reasons.append(f"case {x.case_id} has no definition")
            continue
        if defined.group in ("J", "C"):
            # judged by the population above. D126 (P132 #1): the kills of
            # its window are classified all the same (D66-03: never ignored)
            v = _window_kills(x, events, effective)
        else:
            bound = CaseExecution(
                **{
                    **x.__dict__,
                    "traces": tuple(w for w in evidence.traces if w.receipt == x.receipt),
                }
            )
            v = _evaluate_case(
                defined, bound, events, approved=effective, diagnostic=inputs.diagnostic
            )
        if v.result == FAIL:
            reasons.append(f"case {x.case_id}: {'; '.join(v.reasons[:3])}")
        elif v.result != PASS:
            missing.append(f"case {x.case_id}: {'; '.join(v.reasons[:3])}")
    if reasons:
        return Verdict(FAIL, tuple(reasons + missing), values)
    if missing:
        return Verdict(UNCONFIRMED, tuple(missing), values)
    return Verdict(PASS, (), values)
