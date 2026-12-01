"""D59/D61 I-2 (G5): E-6 evidence validators and the bounded-run gate.

L3 only: they read evidence and say PASS, FAIL or UNCONFIRMED; anything
missing, malformed, unauthenticated, contradictory or not provable is never
PASS. D61 (D60-R06, R09, R10):
- evidence enters only through ``load_record`` (the main record's MACs,
  chain and head verified) and is bound to an approved ``Manifest`` (the
  record's id and the complete population of receipts and cases);
- identifiers must be present, typed and equal -- two missing values are
  never "the same";
- J1 needs a same-identity EMPTY observation (``obs.state == "empty"``) and
  a consistent chronology; J2 starts at the episode's first durable intent
  and its request must be the episode's first; NOT_APPLICABLE needs proof;
- every manifest receipt must have a judged outcome: an unresolved,
  missing or unexpected one fails the population;
- a run is allowed only under an approval bound to its case, category and
  exact configuration, and ``BoundedRun`` enforces the bounds itself;
- preflight items need their specific measured facts, never a generic flag.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any, Protocol

from agent_core_supervisor.diagnostic import RequiredObservation, verify_diagnostic
from agent_core_supervisor.record import SupervisorRecord

PASS, FAIL, UNCONFIRMED, NOT_APPLICABLE = "PASS", "FAIL", "UNCONFIRMED", "NOT_APPLICABLE"
HISTORICAL_ONLY = "HISTORICAL_CLASSIFICATION_ONLY"
TIMING_VERSION = 3
FINAL_BOUND_NS = 1_000_000_000
CONFIRM_NS = 2_000_000_000
NS_PER_MS = 1_000_000
_KILLING = ("KILL_REQUESTED", "KILL_UNCONFIRMED")


class EvidenceError(Exception):
    pass


@dataclass(frozen=True)
class Verdict:
    result: str
    reasons: tuple[str, ...] = ()
    values: dict[str, Any] = field(default_factory=dict)


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _same(*values: Any) -> bool:
    """Present (non-empty str or int, never bool) and all equal."""
    if any(v is None or isinstance(v, bool) or v == "" for v in values):
        return False
    if any(not isinstance(v, (str, int)) for v in values):
        return False
    return len(set(values)) == 1


# ---------------------------------------------------------------- entry boundary


@dataclass(frozen=True)
class Manifest:
    """The approved execution: the record it must come from, and EVERY
    receipt (with its attempt and case) whose outcome must be judged."""

    record_id: str
    receipts: Mapping[str, Mapping[str, str]]  # receipt_id -> {"attempt_id", "case_id"}


def load_record(path: Path, key: bytes, manifest: Manifest) -> list[dict[str, Any]]:
    """The main record's events, verified (MACs, chain, head) and bound to
    the manifest's record id; ``EvidenceError`` otherwise."""
    try:
        record_id, events, partial = SupervisorRecord.inspect(path, key)
    except Exception as exc:
        raise EvidenceError(f"the record does not verify: {type(exc).__name__}") from exc
    if record_id != manifest.record_id:
        raise EvidenceError("the record is not the approved one")
    if partial:
        raise EvidenceError("the record ends with an unacknowledged line")
    return events


# ---------------------------------------------------------------- J1 (D58-01, R05, R06)


def judge_j1(
    register: dict[str, Any],
    request: dict[str, Any],
    killed: dict[str, Any],
    *,
    uncertainty_ns: int,
) -> Verdict:
    """Q = t_dispatch - B, J = t_kill_start - t_dispatch,
    L = max(0, U_term - t_kill_start), E = declared uncertainty (counted
    once; the exact B of timing 3 adds no truncation). PASS only when
    every value is present, typed and consistent and Q + J + L + E <= 1 s."""
    if register.get("timing") != TIMING_VERSION:
        return Verdict(UNCONFIRMED, ("not the exact-B timing: B is not known exactly",))
    if _int(uncertainty_ns) is None or uncertainty_ns < 0:
        return Verdict(UNCONFIRMED, ("the uncertainty is not a non-negative integer",))
    basis = _dict(request.get("basis"))
    kill = _dict(basis.get("kill"))
    confirm = _dict(killed.get("basis"))
    obs = _dict(confirm.get("obs"))
    if not _same(register.get("receipt_id"), request.get("receipt_id"), killed.get("receipt_id")):
        return Verdict(UNCONFIRMED, ("the events are not of one receipt",))
    if request.get("state") != "KILL_REQUESTED" or killed.get("state") != "KILLED":
        return Verdict(UNCONFIRMED, ("not a request and its confirmation",))
    if not _same(register.get("boot_id"), basis.get("boot_id"), confirm.get("boot_id")):
        return Verdict(UNCONFIRMED, ("the times are not of one (named) boot",))
    inos = [confirm.get("expected_ino"), obs.get("ino")]
    if "cg_ino" in register:
        inos.append(register["cg_ino"])
    if not _same(*inos):
        return Verdict(UNCONFIRMED, ("the observation is not of the recorded cgroup",))
    if confirm.get("confirmation_basis") != "same_cgroup_empty" or obs.get("state") != "empty":
        return Verdict(UNCONFIRMED, ("U_term needs a same-identity EMPTY observation",))
    values_in = {
        "B": _int(register.get("deadline_boot_ns")),
        "H": _int(register.get("final_bound_boot_ns")),
        "t_dispatch": _int(kill.get("dispatch_ns")),
        "t_kill_start": _int(kill.get("start_ns")),
        "t_kill_return": _int(kill.get("return_ns")),
        "obs_start": _int(obs.get("start_ns")),
        "U_term": _int(confirm.get("u_term_ns")),
    }
    missing = [name for name, value in values_in.items() if value is None]
    if missing:
        return Verdict(UNCONFIRMED, (f"missing: {', '.join(missing)}",))
    v = {k: int(x) for k, x in values_in.items() if x is not None}
    if v["H"] != v["B"] + FINAL_BOUND_NS:
        return Verdict(FAIL, ("the recorded final bound is not B + 1 s",))
    if v["U_term"] != _int(obs.get("end_ns")):
        return Verdict(UNCONFIRMED, ("U_term is not the end of the EMPTY observation",))
    chain = ("t_dispatch", "t_kill_start", "t_kill_return", "obs_start", "U_term")
    if any(v[a] > v[b] for a, b in pairwise(chain)):
        return Verdict(UNCONFIRMED, ("the times are out of order: broken evidence",))
    q = v["t_dispatch"] - v["B"]
    j = v["t_kill_start"] - v["t_dispatch"]
    big_l = max(0, v["U_term"] - v["t_kill_start"])
    values = {"Q_ns": q, "J_ns": j, "L_ns": big_l, "E_ns": uncertainty_ns}
    if q < 0:
        return Verdict(FAIL, ("forced termination began before B",), values)
    total = q + j + big_l + uncertainty_ns
    values["total_ns"] = total
    if total > FINAL_BOUND_NS:
        return Verdict(FAIL, ("Q + J + L + E > 1 s",), values)
    return Verdict(PASS, (), values)


# ---------------------------------------------------------------- J2 (D58-02, R03, R06)


def _episode_start(events: list[dict[str, Any]], receipt: str, before: int) -> int:
    """Index just after the last event (before ``before``) that put the
    receipt in a non-killing state: where its current episode may begin."""
    start = 0
    for i in range(before):
        e = events[i]
        if (
            e.get("receipt_id") == receipt
            and e.get("kind") == "state"
            and e.get("state") not in _KILLING
        ):
            start = i + 1
    return start


def _earliest_intent(
    events: list[dict[str, Any]], receipt: str, start: int, before: int
) -> int | None:
    """The first intent event of the receipt in [start - 1, before): intents
    are written just before the request that opens the episode."""
    for i in range(max(0, start - 1), before):
        e = events[i]
        if e.get("kind") == "members" and e.get("receipt_id") == receipt and "intent" in e:
            return i
    return None


def judge_j2(
    events: list[dict[str, Any]], killed_index: int, *, confirm_ns: int = CONFIRM_NS
) -> Verdict:
    """Latency from the episode's FIRST durable, PROVEN attempt intent to the
    confirming observation (D58-02, D62-01, D62-03). The referenced request
    must be the episode's first and the referenced intent its earliest; an
    unproven first attempt is UNCONFIRMED; NOT_APPLICABLE needs proof."""
    if not 0 <= killed_index < len(events):
        return Verdict(UNCONFIRMED, ("no such event",))
    killed = events[killed_index]
    receipt = _str(killed.get("receipt_id"))
    basis = _dict(killed.get("basis"))
    if receipt is None or killed.get("state") != "KILLED":
        return Verdict(UNCONFIRMED, ("not a KILLED of a named receipt",))
    start = _episode_start(events, receipt, killed_index)
    episode = [
        i
        for i in range(start, killed_index)
        if events[i].get("receipt_id") == receipt and events[i].get("kind") == "state"
    ]
    requests = [i for i in episode if events[i].get("state") == "KILL_REQUESTED"]
    if "request_seq" not in basis:
        claimed = basis.get("request") == {"not_applicable": "no_stop_request"}
        first = episode[0] if episode else None
        if (
            claimed
            and not requests
            and first is not None
            and events[first].get("state") == "KILL_UNCONFIRMED"
            and basis.get("prior_state_seq") == first
        ):
            return Verdict(NOT_APPLICABLE, ("the episode began unconfirmed, with no request",))
        return Verdict(UNCONFIRMED, ("a no-request claim without proof",))
    if not requests or basis.get("request_seq") != requests[0]:
        return Verdict(UNCONFIRMED, ("the request is not the episode's first",))
    earliest = _earliest_intent(events, receipt, start, requests[0])
    intent_seq, intent_ns = _int(basis.get("first_intent_seq")), _int(basis.get("first_intent_ns"))
    if earliest is None or intent_seq is None or intent_ns is None:
        return Verdict(UNCONFIRMED, ("the first attempt's durable intent is missing or unproven",))
    if intent_seq != earliest:
        return Verdict(UNCONFIRMED, ("the referenced intent is not the episode's earliest",))
    intent = _dict(events[intent_seq].get("intent"))
    if intent.get("intent_ns") != intent_ns or intent.get("first_attempt_proven") is not True:
        return Verdict(UNCONFIRMED, ("the first attempt is not proven to be the first",))
    obs = _dict(basis.get("obs"))
    observed = _int(obs.get("end_ns"))
    if observed is None:
        return Verdict(UNCONFIRMED, ("the confirming observation has no time",))
    if not _same(intent.get("boot_id"), basis.get("boot_id")):
        return Verdict(UNCONFIRMED, ("the intent and the confirmation are not of one boot",))
    latency = observed - intent_ns
    values = {"latency_ns": latency}
    if latency < 0:
        return Verdict(UNCONFIRMED, ("the confirmation precedes its intent",), values)
    if latency > confirm_ns:
        return Verdict(FAIL, ("confirmed later than confirm_ms",), values)
    return Verdict(PASS, (), values)


def classify_j3(register: dict[str, Any]) -> Verdict:
    """J3 only CLASSIFIES (D60-R06): a historical record belongs to the E-5
    judge, whose own run is the result; this is never a PASS."""
    if register.get("timing") in (2, TIMING_VERSION):
        return Verdict(NOT_APPLICABLE, ("not a historical record",))
    return Verdict(HISTORICAL_ONLY, ("judge it with the E-5 judge (e5_judge)",))


# ---------------------------------------------------------------- replay (D62-03)

_LEGAL: dict[str | None, frozenset[str]] = {
    None: frozenset({"REGISTERED"}),
    "REGISTERED": frozenset(
        {"CONFIRMED", "EXPIRED_UNSEEN", "KILL_REQUESTED", "KILL_UNCONFIRMED", "RELEASED"}
    ),
    "CONFIRMED": frozenset(
        {"ATTACHED", "EXPIRED_UNSEEN", "KILL_REQUESTED", "KILL_UNCONFIRMED", "RELEASED"}
    ),
    "ATTACHED": frozenset({"EXPIRED_UNSEEN", "KILL_REQUESTED", "KILL_UNCONFIRMED", "RELEASED"}),
    "KILL_REQUESTED": frozenset({"KILLED", "KILL_UNCONFIRMED"}),
    "KILL_UNCONFIRMED": frozenset({"KILLED"}),
    "KILLED": frozenset({"KILL_REQUESTED", "KILL_UNCONFIRMED", "RELEASED"}),
    "EXPIRED_UNSEEN": frozenset({"KILL_REQUESTED", "KILL_UNCONFIRMED", "RELEASED"}),
    "RELEASED": frozenset({"KILL_REQUESTED", "KILL_UNCONFIRMED"}),
}
_KINDS = frozenset({"reserve", "unreserve", "reserve_state", "register", "state", "members"})


@dataclass
class History:
    receipt: str
    register: int | None = None
    target: str | None = None
    states: list[int] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def replay(events: list[dict[str, Any]]) -> tuple[dict[str, History], list[str]]:
    """Every event, in order: known kinds only, one registration per
    receipt, events only for known receipts, legal transitions, the same
    target throughout (D62-03)."""
    found: dict[str, History] = {}
    reserved: dict[str, str] = {}
    problems: list[str] = []
    for i, e in enumerate(events):
        kind, receipt = e.get("kind"), _str(e.get("receipt_id"))
        if kind not in _KINDS or receipt is None:
            problems.append(f"event {i}: unknown kind or no receipt")
            continue
        if kind == "reserve":
            if receipt in reserved or receipt in found:
                problems.append(f"event {i}: a second reservation")
            reserved[receipt] = str(e.get("target"))
        elif kind in ("unreserve", "reserve_state"):
            if receipt not in reserved:
                problems.append(f"event {i}: for no reservation")
        elif kind == "register":
            if receipt in found:
                problems.append(f"event {i}: a duplicate registration of {receipt}")
                found[receipt].problems.append(f"event {i}: registered again")
                continue
            h = found[receipt] = History(receipt, register=i, target=_str(e.get("target")))
            if receipt in reserved and reserved[receipt] != h.target:
                h.problems.append("the registration's target is not the reserved one")
        elif kind == "members":
            if receipt not in found and receipt not in reserved:
                problems.append(f"event {i}: members of an unknown receipt")
        else:  # state
            known = found.get(receipt)
            if known is None:
                problems.append(f"event {i}: a state of an unregistered receipt")
                continue
            h = known
            before = events[h.states[-1]].get("state") if h.states else "REGISTERED"
            if e.get("state") not in _LEGAL.get(before, frozenset()):
                h.problems.append(f"event {i}: {before} -> {e.get('state')} is not a transition")
            target = _dict(e.get("basis")).get("target")
            if target is not None and target != h.target:
                h.problems.append(f"event {i}: the basis is of another target")
            h.states.append(i)
    return found, problems


def _judge_episode(
    events: list[dict[str, Any]], register: dict[str, Any], k: int, *, uncertainty_ns: int
) -> tuple[Verdict, Verdict]:
    j2 = judge_j2(events, k)
    seq = _dict(events[k].get("basis")).get("request_seq")
    if j2.result == NOT_APPLICABLE or not isinstance(seq, int) or not 0 <= seq < k:
        return Verdict(UNCONFIRMED, ("no request: J1 cannot be judged",)), j2
    if events[seq].get("receipt_id") != register.get("receipt_id"):
        return Verdict(UNCONFIRMED, ("the request is another receipt's",)), j2
    return judge_j1(register, events[seq], events[k], uncertainty_ns=uncertainty_ns), j2


def judge_population(
    events: list[dict[str, Any]], manifest: Manifest, *, uncertainty_ns: int
) -> dict[str, Verdict]:
    """Every manifest receipt judged on its whole replayed history:
    ``expect`` "deadline_stop" needs every stop episode to pass J1 and J2
    and a safe final state; "closure" accepts a legitimate closure. A
    failed or unresolved episode is never masked by a later success, and
    an unsafe final state is never masked by an earlier KILLED."""
    histories, problems = replay(events)
    verdicts: dict[str, Verdict] = {}
    if problems:
        verdicts["<record>"] = Verdict(FAIL, tuple(problems[:10]))
    for receipt in histories:
        if receipt not in manifest.receipts:
            verdicts[receipt] = Verdict(FAIL, ("a receipt outside the approved manifest",))
    for receipt, entry in manifest.receipts.items():
        h = histories.get(receipt)
        if h is None or h.register is None:
            verdicts[receipt] = Verdict(UNCONFIRMED, ("no registration: not executed",))
            continue
        register = events[h.register]
        reasons = list(h.problems)
        if not _same(register.get("attempt_id"), entry.get("attempt_id")):
            reasons.append("the attempt is not the approved one")
        final = events[h.states[-1]].get("state") if h.states else "REGISTERED"
        expect = entry.get("expect", "deadline_stop")
        results: list[Verdict] = []
        for k in (i for i in h.states if events[i].get("state") == "KILLED"):
            results.extend(_judge_episode(events, register, k, uncertainty_ns=uncertainty_ns))
        if final == "KILL_UNCONFIRMED":
            reasons.append("the final state is KILL_UNCONFIRMED")
        elif final == "KILL_REQUESTED":
            results.append(Verdict(UNCONFIRMED, ("the last stop is still unconfirmed",)))
        if expect == "deadline_stop" and not any(
            events[i].get("state") == "KILL_REQUESTED" for i in h.states
        ):
            results.append(Verdict(UNCONFIRMED, ("no deadline stop was observed",)))
        if expect == "closure" and final not in ("EXPIRED_UNSEEN", "RELEASED", "KILLED"):
            results.append(Verdict(UNCONFIRMED, ("not closed",)))
        if expect not in ("deadline_stop", "closure"):
            reasons.append(f"unknown expectation {expect!r}")
        bad = [v for v in results if v.result in (FAIL,)]
        open_ = [v for v in results if v.result not in (PASS, NOT_APPLICABLE)]
        if reasons or bad:
            verdicts[receipt] = Verdict(FAIL, (*reasons, *(r for v in bad for r in v.reasons)))
        elif open_:
            verdicts[receipt] = Verdict(UNCONFIRMED, tuple(r for v in open_ for r in v.reasons))
        else:
            verdicts[receipt] = Verdict(PASS, (), {"final": final})
    return verdicts


def population_passes(verdicts: Mapping[str, Verdict]) -> bool:
    return bool(verdicts) and all(v.result == PASS for v in verdicts.values())


# ---------------------------------------------------------------- whole workload, attribution


def termination_from_trace(
    *,
    window_complete: bool,
    members_at_start: set[tuple[int, int]],
    created: set[tuple[int, int]],
    exits: dict[tuple[int, int], int],
    consistent: bool = True,
) -> Verdict:
    """Exit tracing establishes U_term only when the window is complete, the
    lifetimes are consistent, and EVERY member identity -- (pid, start) of
    each process or thread present at the start or created in the window --
    has its own exit (D62-08: an exit of an earlier process that held the
    same number never ends a later one)."""
    if not window_complete:
        return Verdict(UNCONFIRMED, ("the trace window is not complete",))
    if not consistent:
        return Verdict(UNCONFIRMED, ("the process lifetimes are inconsistent",))
    everyone = members_at_start | created
    if not everyone:
        return Verdict(UNCONFIRMED, ("no member is known",))
    missing = sorted(everyone - set(exits))
    if missing:
        return Verdict(UNCONFIRMED, (f"no exit for {len(missing)} member(s)",))
    return Verdict(PASS, (), {"u_term_ns": max(exits[p] for p in everyone)})


def init_or_docker_alone_is_not_enough(source: str) -> Verdict:
    if source in ("init_exit", "docker_finished_at"):
        return Verdict(UNCONFIRMED, (f"{source} alone does not end the whole workload",))
    return Verdict(UNCONFIRMED, (f"unknown source {source!r}",))


@dataclass(frozen=True)
class Identity:
    tgid: int
    start_time: int


def attribute(
    *,
    tid: int,
    tgid_of: dict[int, int],
    known_at_start: dict[str, Identity],
    known_at_end: dict[str, Identity],
    event_cgroup_id: int | None,
    expected_ino: int | None,
    window_complete: bool,
) -> str:
    """The actor of a removal or move, or ``actor_unknown``: TID -> TGID
    known, that TGID a known actor with the same start time at both ends of
    the window, the event's cgroup the recorded one, the window complete."""
    if not window_complete or not _same(event_cgroup_id, expected_ino):
        return "actor_unknown"
    tgid = tgid_of.get(tid)
    if tgid is None:
        return "actor_unknown"
    for name, start in known_at_start.items():
        if start.tgid == tgid and known_at_end.get(name) == start:
            return name
    return "actor_unknown"


# ---------------------------------------------------------------- DQ-8 (D58-06, R10)


def _fields(output: str) -> dict[str, str] | None:
    found: dict[str, str] = {}
    for line in output.strip().splitlines():
        if "=" not in line:
            return None
        k, v = line.strip().split("=", 1)
        if k in found:
            return None  # contradictory output
        found[k] = v
    return found


def _mount_ok(mount: str, *, need: str) -> bool:
    parts = mount.split()
    return (
        len(parts) >= 4
        and parts[1] == "/tmp"  # noqa: S108 -- a mount table entry, not a file
        and parts[2] == "tmpfs"
        and need in parts[3].split(",")
    )


def judge_tmpfs_limit(output: str, *, limit_mib: int) -> Verdict:
    """``diag.tmpfs_limit_v2``: /tmp a tmpfs whose ``size`` is the limit, the
    probe write worked, the writes stopped with ENOSPC, and the amount
    written is the limit (within the last 1 MiB block)."""
    f = _fields(output)
    if f is None or set(f) != {"mount", "probe", "result", "written_mib"}:
        return Verdict(UNCONFIRMED, ("not exactly the expected evidence lines",))
    size = f"size={limit_mib * 1024}k"
    if not _mount_ok(f["mount"], need=size):
        return Verdict(FAIL, ("the tmp mount is not the expected tmpfs",))
    if f["probe"] != "ok":
        return Verdict(FAIL, ("the probe write failed: the cause is unknown",))
    if f["result"] != "enospc":
        return Verdict(FAIL, (f"stopped by {f['result'][:40]}, not ENOSPC",))
    if not f["written_mib"].isdigit():
        return Verdict(UNCONFIRMED, ("the amount is not a number",))
    written = int(f["written_mib"])
    if not limit_mib - 1 <= written <= limit_mib:
        return Verdict(FAIL, (f"{written} MiB written: not the {limit_mib} MiB boundary",))
    return Verdict(PASS, (), {"written_mib": written})


def judge_noexec(output: str) -> Verdict:
    """``diag.tmpfs_noexec_v2``: /tmp mounted ``noexec``, the copy made, equal
    and mode 755, and the exec refused by the shell with 126 and
    "Permission denied". Any successful run or other cause FAILS."""
    f = _fields(output)
    if f is None or set(f) != {"mount", "prep", "mode", "exec_rc", "exec_err"}:
        return Verdict(UNCONFIRMED, ("not exactly the expected evidence lines",))
    if not _mount_ok(f["mount"], need="noexec"):
        return Verdict(FAIL, ("the tmp mount is not noexec: another cause",))
    if f["prep"] != "copied_equal" or f["mode"] != "755":
        return Verdict(FAIL, ("the executable was not prepared and checked",))
    if f["exec_rc"] == "0":
        return Verdict(FAIL, ("it executed",))
    if f["exec_rc"] != "126" or "Permission denied" not in f["exec_err"]:
        return Verdict(FAIL, ("not a refusal to execute",))
    return Verdict(PASS)


# ---------------------------------------------------------------- preflight (R09)


def _check_kernel(f: dict[str, Any]) -> str | None:
    if not re.fullmatch(r"\d+\.\d+[\w.\-+]*", str(f.get("release", ""))):
        return "no kernel release"
    need = {
        "cgroup:cgroup_rmdir",
        "cgroup:cgroup_attach_task",
        "sched:sched_process_exit",
        "signal:signal_generate",
    }
    have = set(f.get("tracepoints") or [])
    return None if need <= have else f"tracepoints missing: {sorted(need - have)}"


REQUIRED_UNIT_SETTINGS = {
    "KillMode": "control-group",
    "KillSignal": "9",
    "TimeoutStopUSec": "2s",
    "Restart": "always",
    "RestartUSec": "1s",  # D57: RestartSec=1 is the primary E-6 configuration
    "WatchdogUSec": "5s",
    "Delegate": "yes",
}


def _count(value: Any, *, minimum: int) -> int | None:
    n = _int(value)
    return n if n is not None and n >= minimum else None


def _pf09(f: dict[str, Any]) -> str | None:
    if _count(f.get("vm_cpus"), minimum=1) is None:
        return "vm_cpus must be an integer >= 1"
    if _count(f.get("vm_memory_bytes"), minimum=1) is None:
        return "vm_memory_bytes must be a positive integer"
    if _count(f.get("max_run_s"), minimum=1) is None:
        return "max_run_s must be a positive integer"
    return None


def _pf13(f: dict[str, Any]) -> str | None:
    """Collected AND satisfied: the conservative budget Q + J + L + E of
    every trial within 1 000 ms, over at least the approved trial count."""
    trials = _count(f.get("timing_trials"), minimum=1)
    approved = _count(f.get("approved_min_trials"), minimum=1)
    if trials is None or approved is None:
        return "trial counts must be positive integers"
    if trials < approved:
        return "fewer trials than approved"
    parts = [_count(f.get(k), minimum=0) for k in ("max_q_ns", "max_j_ns", "max_l_ns", "e_ns")]
    if any(p is None for p in parts):
        return "Q, J, L and E must be non-negative integers"
    total = sum(p for p in parts if p is not None)
    return None if total <= FINAL_BOUND_NS else f"the budget {total} ns exceeds 1 000 ms"


PREFLIGHT: dict[str, Callable[[dict[str, Any]], str | None]] = {
    "PF-01": _check_kernel,
    "PF-02": lambda f: (
        None
        if f.get("cgroup_fs") == "cgroup2"
        and f.get("cgroup_kill") is True
        and f.get("v1_mounts") == []
        else "not cgroup v2 only with cgroup.kill"
    ),
    "PF-03": lambda f: (
        None
        if f.get("unit_settings") == REQUIRED_UNIT_SETTINGS and _str(f.get("invocation_id"))
        else "unit settings differ or no invocation id"
    ),
    "PF-04": lambda f: (
        None
        if f.get("apparmor_mode") == "enforce" and _str(f.get("profile"))
        else "AppArmor not enforcing the profile"
    ),
    "PF-05": lambda f: (
        None
        if _str(f.get("docker_version"))
        and "name=userns" in (f.get("security_options") or [])
        and f.get("cgroup_driver") == "cgroupfs"
        else "Docker settings differ"
    ),
    "PF-06": lambda f: (
        None
        if f.get("container_cgroup_under_parent") is True
        and _count(f.get("parent_owner_uid"), minimum=1) is not None
        else "A1 placement with userns-remap not shown"
    ),
    "PF-07": lambda f: (
        None
        if isinstance(f.get("uids"), list)
        and len(set(f["uids"])) == 3
        and all(_count(u, minimum=1) is not None for u in f["uids"])
        and f.get("ds_cap_eff") == "0000000000000000"
        else "privilege separation not shown"
    ),
    "PF-08": lambda f: (
        None
        if isinstance(f.get("egress_probe_results"), list)
        and f["egress_probe_results"]
        and all(r == "blocked" for r in f["egress_probe_results"])
        else "egress not shown blocked"
    ),
    "PF-09": _pf09,
    "PF-10": lambda f: (
        None
        if _str(f.get("export_manifest_sha256")) and _str(f.get("storage_approval_ref"))
        else "export not bound"
    ),
    "PF-11": lambda f: (
        None if _str(f.get("cleanup_procedure_sha256")) else "no fixed cleanup procedure"
    ),
    "PF-12": lambda f: (
        None if f.get("ancestors_safe") is True else "non-VM regression environment not shown"
    ),
    "PF-13": _pf13,
    "PF-14": lambda f: (
        None
        if _count(f.get("clock_conversion_bound_ns"), minimum=0) is not None
        else "the clock bound must be a non-negative integer"
    ),
    "PF-15": lambda f: (
        None
        if _count(f.get("fsync_p100_ns"), minimum=0) is not None
        and _count(f.get("fsync_samples"), minimum=1) is not None
        else "fsync measurements must be non-negative with samples"
    ),
}


def judge_preflight(facts: Mapping[str, Any]) -> dict[str, Verdict]:
    """Each item PASSES only on its own specific measured facts; a missing
    item is UNCONFIRMED; a generic ``{"ok": true}`` is never enough."""
    verdicts: dict[str, Verdict] = {}
    for item, check in PREFLIGHT.items():
        found = facts.get(item)
        if not isinstance(found, dict):
            verdicts[item] = Verdict(UNCONFIRMED, ("no facts",))
            continue
        problem = check(found)
        verdicts[item] = Verdict(FAIL, (problem,)) if problem else Verdict(PASS)
    return verdicts


# ---------------------------------------------------------------- diagnostic record


def judge_diagnostic(
    record_path: Path,
    key: bytes,
    record_id: str,
    scope: str,
    required: list[RequiredObservation],
    *,
    run_id: str,
) -> Verdict:
    verdict = verify_diagnostic(
        record_path, key, record_id, scope, required=required, run_id=run_id
    )
    if verdict.complete:
        return Verdict(PASS, (), {"rows": len(verdict.rows)})
    return Verdict(UNCONFIRMED, verdict.problems)


# ---------------------------------------------------------------- the run (R09, D62-04, D62-05)


class BoundsError(Exception):
    pass


CATEGORIES = frozenset(
    {"non_destructive", "fault_injection", "resource_exhaustion", "clock_change", "mac_removal"}
)
_BOUND_NAMES = (
    "case_id",
    "category",
    "max_operations",
    "max_processes",
    "max_memory_bytes",
    "max_input_bytes",
    "max_output_bytes",
    "max_duration_s",
)


@dataclass(frozen=True)
class RunBounds:
    case_id: str
    category: str
    max_operations: int
    max_processes: int
    max_memory_bytes: int
    max_input_bytes: int
    max_output_bytes: int
    max_duration_s: float


def _validate_bounds(config: Mapping[str, Any]) -> RunBounds:
    if set(config) != set(_BOUND_NAMES):
        raise BoundsError("the configuration is not exactly the bounds")
    if config["category"] not in CATEGORIES:
        raise BoundsError(f"unknown category {config['category']!r}")
    for n in _BOUND_NAMES[2:7]:
        value = config[n]
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise BoundsError(f"{n} must be a positive integer")
    duration = config["max_duration_s"]
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        raise BoundsError("max_duration_s must be a number")
    if not math.isfinite(duration) or duration <= 0:
        raise BoundsError("max_duration_s must be finite and positive")
    if not _str(config["case_id"]):
        raise BoundsError("case_id must be named")
    return RunBounds(**{n: config[n] for n in _BOUND_NAMES})


@dataclass(frozen=True)
class RunSpec:
    """D62-04: ONE immutable approved run: its identity, the exact code, the
    cases with their bounds, the manifest, the evidence scope. Trusted only
    when its canonical digest is in the owner-approved list committed to the
    repository (``e6_approved_runs.APPROVED_RUN_SPECS``) -- a caller's hash,
    approval reference or document is never self-authenticating."""

    run_id: str
    execution_sha: str
    cases: Mapping[str, RunBounds]
    manifest: Manifest
    diag_scope: str
    diag_required: tuple[RequiredObservation, ...]
    traces_required: frozenset[str]
    digest: str


def spec_digest(doc: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(dict(doc), sort_keys=True).encode()).hexdigest()


def load_run_spec(
    doc: Mapping[str, Any], *, execution_sha: str, approved: frozenset[str]
) -> RunSpec:
    """The run specification, refused unless its digest is approved and it
    is for exactly the code under test."""
    digest = spec_digest(doc)
    if digest not in approved:
        raise BoundsError("the run specification is not an approved one")
    keys = {
        "run_id",
        "execution_sha",
        "cases",
        "manifest",
        "diag_scope",
        "diag_required",
        "traces_required",
    }
    if set(doc) != keys:
        raise BoundsError("the run specification is malformed")
    if doc["execution_sha"] != execution_sha or len(execution_sha) != 40:
        raise BoundsError("the specification is for other code")
    if not (_str(doc["run_id"]) and _str(doc["diag_scope"])):
        raise BoundsError("the run and its evidence scope must be named")
    if not doc["cases"] or not all(_str(t) for t in doc["traces_required"]):
        raise BoundsError("no cases, or an unnamed trace window")
    cases = {cid: _validate_bounds({**b, "case_id": cid}) for cid, b in doc["cases"].items()}
    manifest_doc = doc["manifest"]
    manifest = Manifest(record_id=manifest_doc["record_id"], receipts=manifest_doc["receipts"])
    for entry in manifest.receipts.values():
        if entry.get("case_id") not in cases:
            raise BoundsError("a receipt of a case outside the specification")
    required = tuple(RequiredObservation(**r) for r in doc["diag_required"])
    return RunSpec(
        doc["run_id"],
        doc["execution_sha"],
        cases,
        manifest,
        doc["diag_scope"],
        required,
        frozenset(doc["traces_required"]),
        digest,
    )


class RunAdapter(Protocol):
    """What a real environment provides (not implemented: it needs the E-6 VM)."""

    def arm_emergency_stop(self, deadline_s: float) -> str: ...
    def apply_limits(self, bounds: RunBounds) -> Mapping[str, int] | None: ...
    def execute(self, operation: str, payload: bytes, timeout_s: float) -> bytes: ...
    def cleanup(self, deadline_s: float) -> bool: ...
    def disarm_emergency_stop(self, token: str) -> bool: ...


class BoundExceededError(Exception):
    pass


class CleanupIncompleteError(Exception):
    """Clean-up was not verified: the external protection stays armed."""


class ProtectionStateUnknownError(Exception):
    """Clean-up verified, but the protection could not be disarmed."""


CLEANUP_S = 30.0


@dataclass
class BoundedRun:
    """Every adapter call goes through ``call``: operations, input, output
    and time are bounded here (D62-05)."""

    bounds: RunBounds
    adapter: RunAdapter
    clock: Callable[[], float]
    operations: int = 0
    output_bytes: int = 0
    started: float = 0.0

    def call(self, operation: str, payload: bytes = b"") -> bytes:
        self.operations += 1
        if self.operations > self.bounds.max_operations:
            raise BoundExceededError("operations")
        if len(payload) > self.bounds.max_input_bytes:
            raise BoundExceededError("input")
        left = self.bounds.max_duration_s - (self.clock() - self.started)
        if left <= 0:
            raise BoundExceededError("duration")
        out = self.adapter.execute(operation, payload, left)
        self.output_bytes += len(out)
        if self.output_bytes > self.bounds.max_output_bytes:
            raise BoundExceededError("output")
        if self.clock() - self.started > self.bounds.max_duration_s:
            raise BoundExceededError("duration")
        return out


@contextmanager
def bounded_run(
    bounds: RunBounds, adapter: RunAdapter, clock: Callable[[], float]
) -> Iterator[BoundedRun]:
    """Protection first, then limits, then the body; clean-up is ALWAYS
    attempted (also after a failed preparation) with a bounded deadline,
    and the protection is disarmed only after clean-up is verified. A
    failed clean-up keeps the protection and raises; nothing here ever
    claims the environment is safe without that verification."""
    token = ""
    failure: BaseException | None = None
    try:
        token = adapter.arm_emergency_stop(bounds.max_duration_s)
        if not token:
            raise BoundsError("no external emergency stop")
        applied = adapter.apply_limits(bounds)
        if (
            not applied
            or applied.get("max_processes") != bounds.max_processes
            or applied.get("max_memory_bytes") != bounds.max_memory_bytes
        ):
            raise BoundsError("the environment did not apply the limits")
        yield BoundedRun(bounds, adapter, clock, started=clock())
    except BaseException as exc:  # noqa: BLE001 -- kept and re-raised after clean-up
        failure = exc
    deadline = clock() + CLEANUP_S
    try:
        verified = adapter.cleanup(deadline) is True
    except Exception:  # noqa: BLE001 -- a failed clean-up is reported below
        verified = False
    if clock() > deadline:
        verified = False  # a clean-up past its deadline is not a verified one
    if not verified:
        raise CleanupIncompleteError("clean-up not verified: protection retained") from failure
    if token:
        try:
            disarmed = adapter.disarm_emergency_stop(token) is True
        except Exception:  # noqa: BLE001 -- unknown protection state is reported below
            disarmed = False
        if not disarmed:
            raise ProtectionStateUnknownError("the protection may still be armed") from failure
    if failure is not None:
        raise failure


def emergency_stop_is_not_evidence(stopped_by: str) -> Verdict:
    if stopped_by in ("harness_emergency_stop", "vm_destroyed"):
        return Verdict(FAIL, (f"stopped by {stopped_by}, not by the supervisor",))
    return Verdict(UNCONFIRMED, ("judge the supervisor's own evidence (J1, J2)",))
