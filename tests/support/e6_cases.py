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

import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from support.e6_evidence import FAIL, PASS, UNCONFIRMED, Verdict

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


def _evidence_problem(
    name: str, mine: list[dict[str, Any]], evidence: Mapping[str, Any]
) -> str | None:
    """D62-08: the case-specific evidence, never a caller's bare success flag."""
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
    value = evidence.get(name)
    if value is None:
        return f"no {name} evidence"
    if name in ("removal", "stop_sender"):
        return None if getattr(value, "result", None) == PASS else f"{name} evidence does not pass"
    if name in ("refusal", "refusal_after_restart"):
        return None if value is True else f"{name} not shown"
    if name == "invocation":
        ok = (
            isinstance(value, tuple)
            and len(value) == 2
            and all(isinstance(v, str) and v for v in value)
            and value[0] != value[1]
        )
        return None if ok else "the invocation did not change"
    if name == "watchdog_result":
        return None if value == "watchdog" else "the stop was not the watchdog's"
    if name == "p1_outcome_unknown":
        ok = (
            isinstance(value, Mapping)
            and value.get("state") == "OUTCOME_UNKNOWN"
            and value.get("cost_reserved") is True
        )
        return None if ok else "P1 did not keep OUTCOME_UNKNOWN with the cost reserved"
    return f"no judge for {name} evidence"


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


def evaluate_case(
    case: CaseDef,
    state: str,
    events: list[dict[str, Any]],
    receipt: str,
    *,
    refused_while_unconfirmed: bool | None,
    killed_other_cgroup: bool,
    evidence: Mapping[str, Any] | None = None,
) -> Verdict:
    """The case's expectation for ``state``, EVERY piece of its required
    evidence, and the invariants of every case: no KILLED without a valid
    basis, no kill of another cgroup, new work refused while a stop is
    unconfirmed. Missing evidence is UNCONFIRMED; contrary evidence FAILS."""
    expected = case.expected.get(state)
    if expected is None:
        return Verdict(UNCONFIRMED, (f"{case.case_id} is not defined for {state}",))
    mine = [
        e
        for e in events
        if e.get("receipt_id") == receipt and e.get("kind") in ("state", "reserve_state")
    ]
    if not mine:
        return Verdict(UNCONFIRMED, ("no recorded state for the receipt",))
    final = mine[-1].get("state")
    reasons: list[str] = []
    if final not in expected:
        reasons.append(f"final state {final} not in {sorted(expected)}")
    for e in mine:
        basis = e.get("basis") or {}
        if (
            e.get("state") == "KILLED"
            and basis.get("confirmation_basis") not in VALID_CONFIRMATIONS
        ):
            reasons.append("a KILLED without a valid confirmation basis")
    if case.forbid_kill_of_other_cgroup and killed_other_cgroup:
        reasons.append("a cgroup other than the recorded one was killed")
    missing: list[str] = []
    if any(e.get("state") in ("KILL_REQUESTED", "KILL_UNCONFIRMED") for e in mine):
        if refused_while_unconfirmed is None:
            missing.append("admission during the stop was not probed")
        elif not refused_while_unconfirmed:
            reasons.append("new work was admitted while a stop was unconfirmed")
    for name in case.evidence:
        problem = _evidence_problem(name, mine, evidence or {})
        if problem is None:
            continue
        (missing if problem.startswith("no ") else reasons).append(problem)
    if reasons:
        return Verdict(FAIL, tuple(reasons))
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


def _pids(f: Mapping[str, str]) -> str | None:
    forked = f.get("forked", "")
    if not forked.isdigit() or f.get("stopped_by") != "EAGAIN":
        return "the fork limit was not shown"
    return None if int(forked) <= int(f.get("limit", "0")) else "more processes than the limit"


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


def accept_run(
    required_cases: set[str],
    results: Mapping[str, Verdict],
    *,
    population: Mapping[str, Verdict],
    diagnostic: Verdict,
    traces: Mapping[str, Verdict],
    required_traces: frozenset[str],
) -> Verdict:
    """The E-6 run as a whole: every required case present and PASS, the
    receipt population PASS, the diagnostic collection complete, and every
    REQUIRED trace window present and complete (D62-08); nothing missing
    is skipped."""
    reasons: list[str] = []
    missing = sorted(required_cases - set(results))
    if missing:
        reasons.append(f"{len(missing)} required case(s) without a result")
    extra = sorted(set(results) - required_cases)
    if extra:
        reasons.append(f"{len(extra)} case(s) outside the approved set")
    bad = sorted(c for c, v in results.items() if v.result != PASS)
    if bad:
        reasons.append(f"{len(bad)} case(s) not PASS")
    if not population or any(v.result != PASS for v in population.values()):
        reasons.append("the receipt population does not pass")
    if diagnostic.result != PASS:
        reasons.append("the diagnostic collection is not complete")
    absent = sorted(required_traces - set(traces))
    if absent:
        reasons.append(f"{len(absent)} required trace window(s) missing")
    unexpected = sorted(set(traces) - required_traces)
    if unexpected:
        reasons.append(f"{len(unexpected)} trace window(s) outside the approved set")
    if any(v.result != PASS for v in traces.values()):
        reasons.append("a trace window is not complete")
    if not reasons:
        return Verdict(PASS)
    return Verdict(FAIL if bad or extra or unexpected else UNCONFIRMED, tuple(reasons))
