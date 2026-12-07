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

W53 (W-C6, T17-F1..F3, W51-D2/D3/D7/D9..D13): the preflight items that need
an approved value (PF-05, PF-06, PF-07, PF-10, PF-11) are judged against the
approved ``PreflightExpected`` of the run specification and are UNCONFIRMED
without it; PF-10 also needs the out-of-VM record of the manifest digest;
PF-12 is recomputed from the per-ancestor owner and mode (W51 3.4).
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
from types import MappingProxyType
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


def _ascii_count(value: Any) -> int | None:
    """W59 (T17-F5): a count written in collected text. Only the ASCII
    digits 0-9 (never a superscript, Arabic-Indic or full-width digit, which
    ``str.isdigit()`` and ``\\d`` accept) and at most 18 of them, so that
    ``int()`` can never refuse it (CPython refuses more than 4300 digits).
    Anything else is None, and the judge gives a closed verdict, never an
    exception."""
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{1,18}", value) is None:
        return None
    return int(value)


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


_FROM_REGISTER: Any = object()


def judge_j1(
    register: dict[str, Any],
    request: dict[str, Any],
    killed: dict[str, Any],
    *,
    uncertainty_ns: int,
    recorded_ino: Any = _FROM_REGISTER,
) -> Verdict:
    """Q = t_dispatch - B, J = t_kill_start - t_dispatch,
    L = max(0, U_term - t_kill_start), E = declared uncertainty (counted
    once; the exact B of timing 3 adds no truncation). PASS only when
    every value is present, typed and consistent and Q + J + L + E <= 1 s.

    W53 (T17-F2): the EMPTY read must be of the RECORDED cgroup identity:
    ``recorded_ino`` is the identity the record holds before the KILLED
    event (``_identity_of``; the systemd layout records it after the
    registration). Called without it, the registration's ``cg_ino`` is that
    identity. No recorded identity is never a match."""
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
    identity = _int(register.get("cg_ino")) if recorded_ino is _FROM_REGISTER else recorded_ino
    if _int(identity) is None:
        return Verdict(UNCONFIRMED, ("no recorded cgroup identity to compare the read with",))
    if not _same(confirm.get("expected_ino"), obs.get("ino"), identity):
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


_RESERVE_LEGAL: dict[str | None, frozenset[str]] = {
    None: frozenset({"KILL_REQUESTED", "KILL_UNCONFIRMED"}),
    "KILL_REQUESTED": frozenset({"KILLED", "KILL_UNCONFIRMED"}),
    "KILL_UNCONFIRMED": frozenset({"KILLED"}),
    "KILLED": frozenset({"KILL_REQUESTED", "KILL_UNCONFIRMED"}),
}
EXPECTATIONS = frozenset({"deadline_stop", "closure", "reservation_only", "fault_case"})


@dataclass
class Reservation:
    receipt: str
    reserve: int
    target: str | None
    states: list[int] = field(default_factory=list)
    unreserve: int | None = None
    problems: list[str] = field(default_factory=list)


@dataclass
class History:
    receipt: str
    register: int | None = None
    target: str | None = None
    states: list[int] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    reservation: Reservation | None = None
    ino_at: list[tuple[int, int]] = field(default_factory=list)  # (event, cgroup identity)
    init_recorded: bool = False


def replay(
    events: list[dict[str, Any]],
) -> tuple[dict[str, History], list[str], dict[str, Reservation]]:
    """Every event, in order: known kinds only, one reservation and one
    registration per receipt, a registration only after its reservation
    when the record reserves (A1) and never after a reservation-stage stop,
    events only for known receipts, legal transitions of both the target
    and the reservation, the same target throughout (D62-03, D64-02)."""
    found: dict[str, History] = {}
    reserved: dict[str, Reservation] = {}
    problems: list[str] = []
    a1 = any(e.get("kind") == "reserve" for e in events)
    for i, e in enumerate(events):
        kind, receipt = e.get("kind"), _str(e.get("receipt_id"))
        if kind not in _KINDS or receipt is None:
            problems.append(f"event {i}: unknown kind or no receipt")
            continue
        r = reserved.get(receipt)
        if kind == "reserve":
            if r is not None or receipt in found:
                problems.append(f"event {i}: a second reservation")
                continue
            reserved[receipt] = Reservation(receipt, i, _str(e.get("target")))
        elif kind == "unreserve":
            if r is None or r.unreserve is not None or receipt in found:
                problems.append(f"event {i}: an unreserve of no open reservation")
                continue
            r.unreserve = i
        elif kind == "reserve_state":
            if r is None or r.unreserve is not None or receipt in found:
                problems.append(f"event {i}: a reservation state of no open reservation")
                continue
            before = events[r.states[-1]].get("state") if r.states else None
            if e.get("state") not in _RESERVE_LEGAL.get(before, frozenset()):
                r.problems.append(f"event {i}: {before} -> {e.get('state')} is not a transition")
            r.states.append(i)
        elif kind == "register":
            if receipt in found:
                problems.append(f"event {i}: a duplicate registration of {receipt}")
                found[receipt].problems.append(f"event {i}: registered again")
                continue
            h = found[receipt] = History(receipt, register=i, target=_str(e.get("target")))
            ino = _int(e.get("cg_ino"))
            if ino is not None:
                h.ino_at.append((i, ino))
            if r is not None:
                h.reservation = r
                if r.target != h.target:
                    h.problems.append("the registration's target is not the reserved one")
                if r.unreserve is not None:
                    h.problems.append("registered after its reservation ended")
                if r.states:
                    h.problems.append("registered after a reservation-stage stop")
            elif a1:
                h.problems.append("registered without a reservation")
        elif kind == "members":
            if receipt not in found and r is None:
                problems.append(f"event {i}: members of an unknown receipt")
            elif receipt in found and e.get("inits"):
                found[receipt].init_recorded = True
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
            if "init" in e:
                h.init_recorded = True
            ino = _int(e.get("cg_ino"))
            if ino is not None:
                h.ino_at.append((i, ino))
            h.states.append(i)
    for receipt, r in reserved.items():
        if receipt not in found:
            found[receipt] = History(receipt, target=r.target, reservation=r)
    return found, problems, reserved


def _judge_episode(
    events: list[dict[str, Any]],
    register: dict[str, Any],
    k: int,
    *,
    uncertainty_ns: int,
    recorded_ino: int | None,
) -> tuple[Verdict, Verdict]:
    j2 = judge_j2(events, k)
    seq = _dict(events[k].get("basis")).get("request_seq")
    if j2.result == NOT_APPLICABLE or not isinstance(seq, int) or not 0 <= seq < k:
        return Verdict(UNCONFIRMED, ("no request: J1 cannot be judged",)), j2
    if events[seq].get("receipt_id") != register.get("receipt_id"):
        return Verdict(UNCONFIRMED, ("the request is another receipt's",)), j2
    return (
        judge_j1(
            register,
            events[seq],
            events[k],
            uncertainty_ns=uncertainty_ns,
            recorded_ino=recorded_ino,
        ),
        j2,
    )


# ---------------------------------------------------------------- closure (D64-02)


def _times_ok(obs: dict[str, Any]) -> bool:
    start, end = _int(obs.get("start_ns")), _int(obs.get("end_ns"))
    return start is not None and end is not None and 0 <= start <= end


def _identity_of(h: History, before: int) -> int | None:
    found = [ino for i, ino in h.ino_at if i < before]
    return found[-1] if found else None


def _empty_obs_problem(basis: dict[str, Any], identity: int | None) -> tuple[str | None, bool]:
    """An EMPTY read of exactly the recorded cgroup: (problem, missing?)."""
    obs = _dict(basis.get("obs"))
    if obs.get("state") != "empty":
        return "the closure's observation is not an empty read", False
    if not _times_ok(obs):
        return "the observation has no valid times", False
    expected, seen = _int(basis.get("expected_ino")), _int(obs.get("ino"))
    if identity is None or expected is None:
        return "no recorded cgroup identity to read", True
    if expected != identity or seen != identity:
        return "the empty read is of another cgroup", False
    if obs.get("owned") is False:
        return "the empty cgroup is not the supervisor's", False
    return None, False


def _absent_obs_problem(basis: dict[str, Any]) -> str | None:
    obs = _dict(basis.get("obs"))
    if obs.get("state") != "absent":
        return "the closure's observation is not an absent read"
    if not _times_ok(obs):
        return "the observation has no valid times"
    return None


def _ended_problem(
    basis: dict[str, Any], h: History, register: dict[str, Any]
) -> tuple[str | None, bool]:
    """The inference that every process ended, branch by branch."""
    branch, support = basis.get("branch"), _dict(basis.get("supporting"))
    if branch == "new_boot":
        recorded, current = support.get("recorded_boot_id"), support.get("current_boot_id")
        if not (_str(recorded) and _str(current)):
            return "the new boot is not shown", True
        if recorded != register.get("boot_id") or current == recorded:
            return "the boots contradict the registration", False
        if current != basis.get("boot_id"):
            return "the current boot is not the decision's", False
        return None, False
    if branch == "unit_stop":
        recorded, current = support.get("recorded_invocation"), support.get("current_invocation")
        if not (_str(recorded) and _str(current)):
            return "the unit stop is not shown", True
        if recorded != register.get("invocation") or current == recorded:
            return "the invocations contradict the registration", False
        if current != basis.get("invocation"):
            return "the current invocation is not the decision's", False
        if support.get("seen_by_this_invocation") is not False or support.get("prior_loss"):
            return "the new invocation saw the cgroup or a loss was recorded", False
        return None, False
    if branch == "namespace_init":
        if not (h.init_recorded and support.get("init_recorded") is True):
            return "no recorded namespace init", False
        processes = support.get("processes")
        if not isinstance(processes, list) or not processes:
            return "no recorded process shown ended", True
        for p in processes:
            if not (isinstance(p, list) and len(p) == 3 and p[1] != p[2]):
                return "a recorded process is not shown ended", False
        return None, False
    return f"no inference branch {branch!r}", branch is None


def _could_not_have_run(h: History) -> frozenset[str]:
    """The states from which nothing can have run (the supervisor's own
    ``_may_have_run``): A1 from the reservation on, the systemd layout
    until the start was attached."""
    if h.reservation is not None:
        return frozenset({"REGISTERED", "EXPIRED_UNSEEN", "KILLED", "RELEASED"})
    return frozenset({"REGISTERED", "CONFIRMED", "EXPIRED_UNSEEN", "KILLED", "RELEASED"})


def _closure_problem(
    events: list[dict[str, Any]], h: History, k: int, before: str
) -> tuple[str | None, bool]:
    """D64-02: one RELEASED or EXPIRED_UNSEEN event judged on its own branch:
    (problem, missing?). Never a termination claim: a closure says only that
    nothing can still run, through the branch's own evidence."""
    if h.register is None:
        return "a closure of an unregistered receipt", False
    register, e = events[h.register], events[k]
    basis = _dict(e.get("basis"))
    closure = basis.get("closure_basis")
    if closure is None:
        return "no closure evidence", True
    same_boot = _same(basis.get("boot_id"), register.get("boot_id"))
    state = e.get("state")
    if state == "EXPIRED_UNSEEN":
        closed, deadline = _int(e.get("closed_at_ms")), _int(register.get("deadline_boot_ms"))
        start_by = _int(register.get("start_by_boot_ms"))
        if closed is None or deadline is None or start_by is None:
            return "no closure time", True
        if same_boot:
            late_start = before != "ATTACHED" and closed > start_by
            if closed < deadline and not late_start:
                return "closed before its deadline and start window", False
        if closure == "confirm_start_expired":
            if basis.get("site") != "C2" or before != "REGISTERED":
                return "a start-confirmation expiry outside its branch", False
            if basis.get("obs") != {"not_observed": "time_only_decision"}:
                return "the expiry claims an observation it did not make", False
            if not same_boot:
                return "the expiry is not of the registration's boot", True
            return None, False
        if basis.get("site") != "C1":
            return "an expiry outside its branch", False
        if closure == "observed_empty":
            return _empty_obs_problem(basis, _identity_of(h, k))
        if closure == "absent_ended":
            problem = _absent_obs_problem(basis)
            return (problem, False) if problem else _ended_problem(basis, h, register)
        if closure == "absent_no_inference_required":
            problem = _absent_obs_problem(basis)
            if problem:
                return problem, False
            if basis.get("state_before") != before:
                return "the closure names another prior state", False
            if before not in _could_not_have_run(h):
                return f"something may have run in {before}: an inference is required", False
            return None, False
        return f"unknown expiry closure {closure!r}", False
    # RELEASED
    if basis.get("site") != "C3":
        return "a release outside its branch", False
    if closure == "released_observed_empty":
        return _empty_obs_problem(basis, _identity_of(h, k))
    if closure == "released_absent_ended":
        problem = _absent_obs_problem(basis)
        return (problem, False) if problem else _ended_problem(basis, h, register)
    if closure == "released_absent_no_inference_required":
        problem = _absent_obs_problem(basis)
        if problem:
            return problem, False
        if basis.get("state_before") != before:
            return "the release names another prior state", False
        if before not in _could_not_have_run(h):
            return f"something may have run in {before}: an inference is required", False
        return None, False
    return f"unknown release closure {closure!r}", False


def _reservation_problems(
    events: list[dict[str, Any]], r: Reservation
) -> tuple[list[str], list[str]]:
    """A reservation never registered: its stops confirmed on exactly its own
    cgroup, and its end shown by the supervisor's own removal."""
    bad: list[str] = list(r.problems)
    missing: list[str] = []
    identity = _int(events[r.reserve].get("cg_ino"))
    final = events[r.states[-1]].get("state") if r.states else None
    if final in _KILLING:
        (bad if final == "KILL_UNCONFIRMED" else missing).append(
            f"the reservation's stop is {final}"
        )
    for i in r.states:
        e = events[i]
        if e.get("state") == "KILLED":
            basis = _dict(e.get("basis"))
            if basis.get("confirmation_basis") != "same_cgroup_empty":
                bad.append("a reservation-stage KILLED without an empty read")
            else:
                problem, absent = _empty_obs_problem(basis, identity)
                if problem:
                    (missing if absent else bad).append(problem)
    if r.unreserve is None:
        missing.append("the reservation has not ended")
        return bad, missing
    removal = _dict(events[r.unreserve].get("removal"))
    if removal.get("result") == "removed_by_ds":
        if (
            removal.get("seen_before") != "empty"
            or removal.get("seen_after") != "absent"
            or identity is None
            or _int(removal.get("ino")) != identity
        ):
            bad.append("the removal is not of the reserved cgroup, empty")
    elif removal.get("result") == "absent_before":
        missing.append("the reserved cgroup was removed by someone else")
    else:
        missing.append("the reservation ended without the supervisor's removal")
    return bad, missing


def judge_population(
    events: list[dict[str, Any]], manifest: Manifest, *, uncertainty_ns: int
) -> dict[str, Verdict]:
    """Every manifest receipt judged on its whole replayed history (D62-03,
    D64-02). ``expect``:
    - "deadline_stop": every stop episode passes J1 and J2 and the final
      state is safe;
    - "closure": no stop at all, and the final state is a closure whose
      OWN evidence (branch, identity, observation, time, inference) holds;
    - "reservation_only": reserved, never registered, its end shown.
    Every RELEASED and EXPIRED_UNSEEN event of every receipt is judged on
    its own branch. A failed or unresolved episode or closure is never
    masked by a later success."""
    histories, problems, _ = replay(events)
    verdicts: dict[str, Verdict] = {}
    if problems:
        verdicts["<record>"] = Verdict(FAIL, tuple(problems[:10]))
    for receipt in histories:
        if receipt not in manifest.receipts:
            verdicts[receipt] = Verdict(FAIL, ("a receipt outside the approved manifest",))
    for receipt, entry in manifest.receipts.items():
        expect = entry.get("expect")
        h = histories.get(receipt)
        if expect not in EXPECTATIONS:
            verdicts[receipt] = Verdict(FAIL, (f"unknown expectation {expect!r}",))
            continue
        if h is None:
            verdicts[receipt] = Verdict(UNCONFIRMED, ("not executed",))
            continue
        reasons = list(h.problems)
        missing: list[str] = []
        if expect == "reservation_only":
            if h.register is not None:
                reasons.append("a reservation-only receipt was registered")
            elif h.reservation is None:
                missing.append("no reservation")
            else:
                bad, open_ = _reservation_problems(events, h.reservation)
                reasons.extend(bad)
                missing.extend(open_)
            verdicts[receipt] = _verdict(reasons, missing, {"final": "UNRESERVED"})
            continue
        if h.register is None:
            verdicts[receipt] = Verdict(UNCONFIRMED, ("no registration: not executed",))
            continue
        register = events[h.register]
        if not _same(register.get("attempt_id"), entry.get("attempt_id")):
            reasons.append("the attempt is not the approved one")
        final = events[h.states[-1]].get("state") if h.states else "REGISTERED"
        results: list[Verdict] = []
        before = "REGISTERED"
        for k in h.states:
            state = events[k].get("state")
            if state in ("RELEASED", "EXPIRED_UNSEEN"):
                problem, absent = _closure_problem(events, h, k, before)
                if problem:
                    (missing if absent else reasons).append(f"event {k}: {problem}")
            elif state == "KILLED":
                results.extend(
                    _judge_episode(
                        events,
                        register,
                        k,
                        uncertainty_ns=uncertainty_ns,
                        recorded_ino=_identity_of(h, k),
                    )
                )
            before = str(state)
        if expect == "fault_case":
            # D64-07: a fault case's outcome is judged by its case evaluation
            # (e6_cases) on its own evidence; here only its replay and closures
            verdicts[receipt] = _verdict(reasons, missing, {"final": final})
            continue
        stopped = any(events[i].get("state") in _KILLING for i in h.states)
        if final == "KILL_UNCONFIRMED":
            reasons.append("the final state is KILL_UNCONFIRMED")
        elif final == "KILL_REQUESTED":
            missing.append("the last stop is still unconfirmed")
        if expect == "deadline_stop" and not any(
            events[i].get("state") == "KILL_REQUESTED" for i in h.states
        ):
            missing.append("no deadline stop was observed")
        if expect == "closure":
            if stopped:
                reasons.append("a closure case was stopped")
            if final not in ("EXPIRED_UNSEEN", "RELEASED"):
                missing.append("not closed")
        reasons.extend(r for v in results if v.result == FAIL for r in v.reasons)
        missing.extend(
            r for v in results if v.result not in (PASS, NOT_APPLICABLE, FAIL) for r in v.reasons
        )
        verdicts[receipt] = _verdict(reasons, missing, {"final": final})
    return verdicts


def _verdict(reasons: list[str], missing: list[str], values: dict[str, Any]) -> Verdict:
    if reasons:
        return Verdict(FAIL, tuple(reasons + missing))
    if missing:
        return Verdict(UNCONFIRMED, tuple(missing))
    return Verdict(PASS, (), values)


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
    moved_out: set[tuple[int, int]] | None = None,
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
    if moved_out:
        return Verdict(UNCONFIRMED, (f"{len(moved_out)} member(s) left the cgroup alive",))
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
    written = _ascii_count(f["written_mib"])
    if written is None:
        return Verdict(UNCONFIRMED, ("the amount is not a number",))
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

# W53 (W51-D3): the five tracepoints the capability discovery needs, with fork
REQUIRED_TRACEPOINTS = frozenset(
    {
        "cgroup:cgroup_rmdir",
        "cgroup:cgroup_attach_task",
        "sched:sched_process_exit",
        "sched:sched_process_fork",
        "signal:signal_generate",
    }
)
MIN_KERNEL = (5, 14)  # SG1_AND_SR04_PLAN.md 3 (line 76), D53


def _check_kernel(f: dict[str, Any], ctx: _Context) -> _Problem:
    release = f.get("release")
    # W59 (T17-F5): ASCII digits only (re.ASCII: no Arabic-Indic or
    # full-width digits), and each number short enough for int() and whole
    # (no longer number cut into its first nine digits)
    found = (
        re.fullmatch(r"([0-9]{1,9})\.([0-9]{1,9})(?![0-9])[\w.\-+]*", release, re.ASCII)
        if isinstance(release, str)
        else None
    )
    if found is None:
        return "no kernel release"
    if (int(found[1]), int(found[2])) < MIN_KERNEL:
        return f"kernel {release} is older than 5.14"
    have = f.get("tracepoints")
    if not isinstance(have, list) or not all(isinstance(t, str) for t in have):
        return "the tracepoints are not a list of names"
    missing = REQUIRED_TRACEPOINTS - set(have)
    return f"tracepoints missing: {sorted(missing)}" if missing else None


REQUIRED_UNIT_SETTINGS = {
    "KillMode": "control-group",
    "KillSignal": "9",
    "TimeoutStopUSec": "2s",
    "Restart": "always",
    "RestartUSec": "1s",  # D57: RestartSec=1 is the primary E-6 configuration
    "WatchdogUSec": "5s",
    "Delegate": "yes",
    # W53 (W51-D13, P109 X2): D55 PF-03; the A unit's NotifyAccess=main
    "NotifyAccess": "main",
}

# W53 (W51-D7, D55 PF-05): the approved daemon.json, exactly
# (deploy/deadline-supervisor/daemon.json.example; W50 BC-5)
REQUIRED_DAEMON_JSON: Mapping[str, Any] = MappingProxyType(
    {
        "userns-remap": "default",
        "no-new-privileges": True,
        "icc": False,
        "live-restore": False,
        "log-driver": "json-file",
        "log-opts": {"max-size": "1m", "max-file": "1"},
        "exec-opts": ["native.cgroupdriver=cgroupfs"],
    }
)

# W53 (W51-D2, OD-87-2 A + e6-harness, W50 1.1): the approved roles
APPROVED_ROLES = frozenset({"p1", "p2", "ds", "collector", "authority", "harness"})
PROCEDURES = frozenset({"destruction", "stop_test", "vm_lifetime"})


@dataclass(frozen=True)
class Unconfirmed:
    """A preflight item that cannot be decided (no approved value, no
    out-of-VM record, a fact it depends on is not shown): never PASS."""

    reason: str


_Problem = str | Unconfirmed | None


@dataclass(frozen=True)
class PreflightExpected:
    """W53: what the preflight facts are compared with, approved WITH the
    run (``qualification.preflight_expected``), never taken from the facts.
    ``users`` maps each approved role to its approved account name.
    ``docker_socket_roles`` (W56) are the roles approved to be in the docker
    group and to reach the Docker socket; W57 (P114 J2, W56 decision 2):
    required, and exactly P2 (E5_E6_EXECUTION_PLAN 230,
    DEADLINE_SUPERVISOR_DESIGN 26, 172). ``authority_store_path`` and
    ``anchor_key_path`` (W57, P114 J3; W50 BC-10) are where the authority's
    store and the anchor key are, the key below the store.
    ``ipc_group_roles`` and ``ds_group_roles`` (W58, designer decision 2) are
    the roles approved in the agentcore-ipc and agentcore-ds groups:
    required, and exactly P1 and P2, and the DS and P2 (A
    tools/e5/setup_host.sh 84-86, tests/support/os_layout.py 22-23).
    W59 (designer decision K2): the key is directly in the store
    (``dirname(anchor_key_path) == authority_store_path``). W59 (W58
    judgment 2; W50 BC-2, BC-5, 6 #28; W51 item 14): ``work_image_id`` is
    the approved ID (``sha256:`` and 64 hex digits) of the E-6 work image,
    E-5's busybox, also the image of item 14's temporary container. W59
    (designer decision I1): ``judge_preflight`` checks the approved values
    again, so an instance not made by ``preflight_expected`` (for example
    by ``dataclasses.replace``) cannot widen them."""

    users: Mapping[str, str]
    docker_version: str
    storage_approval_ref: str
    environment_doc_sha256: str
    preparation_doc_sha256: str
    procedure_sha256: Mapping[str, str]
    docker_socket_roles: frozenset[str]
    authority_store_path: str
    anchor_key_path: str
    ipc_group_roles: frozenset[str]
    ds_group_roles: frozenset[str]
    work_image_id: str


_EXPECTED_KEYS = frozenset(
    {
        "users",
        "docker_version",
        "storage_approval_ref",
        "environment_doc_sha256",
        "preparation_doc_sha256",
        "procedure_sha256",
        # W57 (P114 J2): required (W56 made it optional); (P114 J3) the paths
        "docker_socket_roles",
        "authority_store_path",
        "anchor_key_path",
        # W58 (designer decision 2): the two groups' roles, required
        "ipc_group_roles",
        "ds_group_roles",
        # W59 (W58 judgment 2; W51 item 14): the work image's approved ID
        "work_image_id",
    }
)
# W57 (P114 J2, W56 decision 2): the only approvable Docker socket roles. P1
# never reaches the socket and the DS has no Docker API (DEADLINE_SUPERVISOR_
# DESIGN 26, 172); a mistyped approval must not lift that
APPROVED_SOCKET_ROLES = ("p2",)
# W58 (designer decision 2): the only approvable roles of the two groups,
# each list exactly as written (W57 PL4; A tools/e5/setup_host.sh 79-86)
APPROVED_IPC_GROUP_ROLES = ("p1", "p2")
APPROVED_DS_GROUP_ROLES = ("ds", "p2")


def _hex64(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _image_id(value: Any) -> bool:
    """W59: a Docker image ID as ``docker image inspect --format '{{.Id}}'``
    shows it (A tools/e5/setup_host.sh 60, 112-113)."""
    return isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value) is not None


def _key_in_store(store: str, key: str) -> bool:
    """W59 (designer decision K2): the key directly in the store
    (``dirname(key) == store``), never in a directory below it."""
    return key.rpartition("/")[0] == store


def _name(value: Any) -> bool:
    """W55 (P112 I6): a non-empty name with no surrounding whitespace
    (``" "`` and ``" 27.3.1"`` are not names)."""
    return isinstance(value, str) and value != "" and value.strip() == value


def preflight_expected(doc: Any) -> PreflightExpected:
    """The approved preflight expectation, or ``BoundsError``."""
    if not isinstance(doc, Mapping) or set(doc) != _EXPECTED_KEYS:
        raise BoundsError("the preflight expectation is malformed")
    users, procedures = doc["users"], doc["procedure_sha256"]
    if not isinstance(users, Mapping) or set(users) != APPROVED_ROLES:
        raise BoundsError("the approved users are not the approved roles")
    names = list(users.values())
    if not all(_name(n) for n in names) or len(set(names)) != len(names):
        raise BoundsError("every approved role needs its own named account")
    if not (_name(doc["docker_version"]) and _name(doc["storage_approval_ref"])):
        raise BoundsError("the Docker version and the storage approval must be named")
    if not (_hex64(doc["environment_doc_sha256"]) and _hex64(doc["preparation_doc_sha256"])):
        raise BoundsError("the approved documents need their SHA-256")
    if not isinstance(procedures, Mapping) or set(procedures) != PROCEDURES:
        raise BoundsError("the approved procedures are not the three procedures")
    if not all(_hex64(v) for v in procedures.values()):
        raise BoundsError("an approved procedure without its SHA-256")
    listed = doc["docker_socket_roles"]
    if type(listed) is not list or not _strict_equal(listed, list(APPROVED_SOCKET_ROLES)):
        raise BoundsError('the Docker socket roles are not exactly ["p2"]')
    for name, group, approved in (
        ("ipc_group_roles", "agentcore-ipc", APPROVED_IPC_GROUP_ROLES),
        ("ds_group_roles", "agentcore-ds", APPROVED_DS_GROUP_ROLES),
    ):
        roles = doc[name]
        if type(roles) is not list or not _strict_equal(roles, list(approved)):
            exact = ", ".join(f'"{r}"' for r in approved)
            raise BoundsError(f"the {group} group roles are not exactly [{exact}]")
    store, key = _area_path(doc["authority_store_path"]), _area_path(doc["anchor_key_path"])
    if store is None or key is None or not key.startswith(store + "/"):
        raise BoundsError("the authority's store and the anchor key below it need their paths")
    if not _key_in_store(store, key):
        raise BoundsError("the anchor key is not directly in the authority's store")
    if not _image_id(doc["work_image_id"]):
        raise BoundsError("the work image needs its approved image ID (sha256: and 64 hex digits)")
    return PreflightExpected(
        MappingProxyType(dict(users)),
        doc["docker_version"],
        doc["storage_approval_ref"],
        doc["environment_doc_sha256"],
        doc["preparation_doc_sha256"],
        MappingProxyType(dict(procedures)),
        frozenset(listed),
        store,
        key,
        frozenset(doc["ipc_group_roles"]),
        frozenset(doc["ds_group_roles"]),
        doc["work_image_id"],
    )


def _approved_values_problem(expected: PreflightExpected) -> str | None:
    """W59 (designer decision I1): the approved values of an instance,
    checked again against the approved constants and forms (the same rules
    as ``preflight_expected``), whoever made the instance."""
    for name, approved in (
        ("docker_socket_roles", APPROVED_SOCKET_ROLES),
        ("ipc_group_roles", APPROVED_IPC_GROUP_ROLES),
        ("ds_group_roles", APPROVED_DS_GROUP_ROLES),
    ):
        roles = getattr(expected, name)
        if type(roles) is not frozenset or roles != frozenset(approved):
            return f"{name} is not the approved roles"
    store, key = expected.authority_store_path, expected.anchor_key_path
    if _area_path(store) != store or _area_path(key) != key:
        return "the store or key path is not an approved path"
    if not _key_in_store(store, key):
        return "the anchor key is not directly in the authority's store"
    if not _image_id(expected.work_image_id):
        return "the work image ID is not an image ID"
    return None


@dataclass(frozen=True)
class _Context:
    facts: Mapping[str, Any]
    expected: PreflightExpected | None
    ledger: Mapping[str, Any]


def _strict_equal(a: Any, b: Any) -> bool:
    """Equal values of the same JSON types (``True`` is not ``1``)."""
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return set(a) == set(b) and all(_strict_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_strict_equal(x, y) for x, y in zip(a, b, strict=True))
    return type(a) is type(b) and a == b


def _pf03(f: dict[str, Any], ctx: _Context) -> _Problem:
    settings = f.get("unit_settings")
    if not isinstance(settings, Mapping) or not _strict_equal(settings, REQUIRED_UNIT_SETTINGS):
        return "unit settings differ or no invocation id"
    return None if _str(f.get("invocation_id")) else "unit settings differ or no invocation id"


def _security_options(value: Any) -> list[dict[str, str]] | None:
    """``docker info``'s SecurityOptions as structure: a list of
    ``name=X[,key=value...]`` strings, each key once, each name once."""
    if not isinstance(value, list) or not value:
        return None
    parsed: list[dict[str, str]] = []
    for option in value:
        if not isinstance(option, str):
            return None
        fields: dict[str, str] = {}
        for part in option.split(","):
            key, sep, val = part.partition("=")
            if not (sep and key and val) or key in fields:
                return None
            fields[key] = val
        if "name" not in fields:
            return None
        parsed.append(fields)
    names = [o["name"] for o in parsed]
    return parsed if len(set(names)) == len(names) else None


# W55 (designer decision, P112 I1): seccomp profiles Docker reports when it
# filters with its default profile; "unconfined" is seccomp switched off
SECCOMP_DEFAULT_PROFILES = frozenset({"builtin", "default"})
# AppArmor profile modes that are not enforcing (/sys/kernel/security/apparmor/profiles)
APPARMOR_NOT_ENFORCING = frozenset({"complain", "kill", "unconfined", "prompt"})


def _mac_options(options: list[dict[str, str]], docker_default: Any) -> list[_Problem]:
    """W55 (designer decision): Docker's AppArmor with ``docker-default``
    enforcing, and seccomp with Docker's default profile. A missing or
    switched-off protection is a FAIL; an option or a profile line whose
    form is not known is UNCONFIRMED (P112 I1: kept apart from the
    structural FAIL of ``_security_options``)."""
    by_name = {o["name"]: o for o in options}
    found: list[_Problem] = []
    apparmor, seccomp = by_name.get("apparmor"), by_name.get("seccomp")
    if apparmor is None:
        found.append("AppArmor is not among the security options")
    elif set(apparmor) != {"name"}:
        found.append(Unconfirmed("the AppArmor security option's form is not known"))
    if seccomp is None:
        found.append("seccomp is not among the security options")
    elif set(seccomp) != {"name", "profile"}:
        found.append(Unconfirmed("the seccomp security option's form is not known"))
    elif seccomp["profile"] == "unconfined":
        found.append("seccomp is unconfined")
    elif seccomp["profile"] not in SECCOMP_DEFAULT_PROFILES:
        found.append(Unconfirmed("the seccomp profile is not a known default profile"))
    if not isinstance(docker_default, str) or not docker_default:
        found.append("the docker-default AppArmor profile is not shown")
    else:
        line = re.fullmatch(r"docker-default \(([a-z]+)\)", docker_default)
        if line is None:
            found.append(Unconfirmed("the docker-default profile line's form is not known"))
        elif line[1] in APPARMOR_NOT_ENFORCING:
            found.append("the docker-default AppArmor profile is not enforcing")
        elif line[1] != "enforce":
            found.append(Unconfirmed("the docker-default profile mode is not known"))
    return found


def _pf05(f: dict[str, Any], ctx: _Context) -> _Problem:
    if ctx.expected is None:
        return Unconfirmed("no approved Docker version")
    version = f.get("docker_version")
    if not isinstance(version, str) or version != ctx.expected.docker_version:
        return "not the approved fixed Docker version"
    options = _security_options(f.get("security_options"))
    if options is None:
        return "the security options are not a list of name=... options"
    found: list[_Problem] = []
    if "userns" not in {o["name"] for o in options}:
        found.append("userns-remap is not among the security options")
    found += _mac_options(options, f.get("docker_default_profile"))
    if f.get("cgroup_driver") != "cgroupfs":
        found.append("the cgroup driver is not cgroupfs")
    daemon = f.get("daemon_json")
    if not isinstance(daemon, Mapping) or not _strict_equal(daemon, REQUIRED_DAEMON_JSON):
        found.append(
            "daemon.json is not the approved one (no-new-privileges, icc, logs, userns-remap)"
        )
    return _worst(found)


def _worst(found: list[_Problem]) -> _Problem:
    """The first FAIL; else the first UNCONFIRMED; else None."""
    fails = [p for p in found if isinstance(p, str)]
    if fails:
        return fails[0]
    return next((p for p in found if isinstance(p, Unconfirmed)), None)


def _layout(ctx: _Context) -> dict[str, int] | str:
    """The UID of each approved role, as PF-07 shows it, or the problem."""
    assert ctx.expected is not None
    users = _dict(ctx.facts.get("PF-07")).get("users")
    if not isinstance(users, Mapping) or set(users) != set(ctx.expected.users):
        return "the users are not the approved roles"
    uids: dict[str, int] = {}
    for role, entry in users.items():
        if not isinstance(entry, Mapping) or set(entry) != {"name", "uid"}:
            return f"the user {role} is malformed"
        uid = _count(entry["uid"], minimum=1)
        if entry["name"] != ctx.expected.users[role] or uid is None:
            return f"the user {role} is not its approved non-root account"
        uids[role] = uid
    if len(set(uids.values())) != len(uids):
        return "two roles share a UID"
    return uids


def _mode4(value: Any) -> int | None:
    """W55 (P112 F1): exactly four octal digits ("0755", "1777"), so that the
    sticky bit is always stated by the mode itself."""
    if not isinstance(value, str) or re.fullmatch(r"[0-7]{4}", value) is None:
        return None
    return int(value, 8)


def _access(uid: int, gids: list[int], entry: Mapping[str, Any], bits: int) -> bool | None:
    """Whether ``uid`` with ``gids`` has one of ``bits`` (given as the owner's
    bits: 0o4 read, 0o2 write, 0o1 search) on ``entry`` (owner, group, mode
    bits only; the callers add the ACL rule: ``_acl_unknown``). POSIX: the
    owner class alone applies to the owner."""
    # W56: four octal digits for every mode the judge reads (the socket too)
    owner, group, mode = _int(entry.get("uid")), _int(entry.get("gid")), _mode4(entry.get("mode"))
    if owner is None or group is None or mode is None:
        return None
    if uid == owner:
        return bool(mode & (bits << 6))
    if group in gids:
        return bool(mode & (bits << 3))
    return bool(mode & bits)


def _reaches(uid: int, gids: list[int], sock: Mapping[str, Any]) -> bool | None:
    """Whether ``uid`` with ``gids`` may connect (write) to the socket."""
    return _access(uid, gids, sock, 0o2)


# W56 (designer correction of W55): every role is judged against the
# approved ``docker_socket_roles``: a listed role (P2) must be in the docker
# group and reach the socket; any other role (the DS too) must do neither
ROLE_ORDER = ("p1", "p2", "ds", "collector", "authority", "harness")
_ROLE_LABEL = {"p1": "P1", "p2": "P2", "ds": "DS"}
# W55 (designer decision; W50 BC-10): what the harness must not read
PROTECTED_STORES = frozenset({"authority_store", "anchor_key"})
# W59 (designer decision K1; W50 BC-10): the roles that can neither read nor
# write the store and the key, the harness named first (W55-W58)
STORE_DENIED_ROLES = ("harness", "p1", "p2", "ds", "collector")
_STORE_LABEL = {
    "harness": "the harness",
    "p1": "P1",
    "p2": "P2",
    "ds": "the DS",
    "collector": "the collector",
}
_GROUP_KEYS = frozenset({"primary", "gids"})
_STORE_KEYS = frozenset({"path", "is_dir", "uid", "gid", "mode"})
# W56 (W55 decision 3): whether the entry has an extended ACL (getfacl);
# missing or true leaves the owner/mode reading unconfirmed
_ACL_KEY = "extended_acl"
# W57 (P114 J1): the Docker socket's keys, fixed; the ACL fact as for the stores
_SOCKET_KEYS = frozenset({"uid", "gid", "mode"})


def _acl_unknown(entry: Mapping[str, Any], what: str) -> Unconfirmed | None:
    """W56/W57: the mode leaves ``what`` closed; without the ACL fact, or
    with an extended ACL, that is not shown (a named entry may open it)."""
    if _ACL_KEY not in entry:
        return Unconfirmed(f"the ACL of {what} is not shown")
    return Unconfirmed(f"{what} has an extended ACL") if entry[_ACL_KEY] else None


def _well_formed_acl(entry: Mapping[str, Any], keys: frozenset[str]) -> bool:
    return keys <= set(entry) <= keys | {_ACL_KEY} and isinstance(entry.get(_ACL_KEY, False), bool)


def _groups(f: dict[str, Any]) -> dict[str, list[int]] | str:
    """Each approved role's groups, its primary group among them (P112 F3:
    an empty or primary-less list is "not shown", never "no group")."""
    groups = f.get("groups")
    if "p1_gids" in f:
        return "the facts use the old p1_gids form; the groups of every role are needed"
    if not isinstance(groups, Mapping) or set(groups) != APPROVED_ROLES:
        return "the groups of every approved role are not shown"
    out: dict[str, list[int]] = {}
    for role, entry in groups.items():
        if not isinstance(entry, Mapping) or set(entry) != _GROUP_KEYS:
            return f"the groups of {role} are not shown"
        primary, gids = _count(entry["primary"], minimum=0), entry["gids"]
        if (
            primary is None
            or not isinstance(gids, list)
            or not gids
            or not all(_count(g, minimum=0) is not None for g in gids)
            or primary not in gids
        ):
            return f"the groups of {role} are not shown with its primary group"
        out[role] = list(gids)
    return out


def _protected_stores(
    f: dict[str, Any],
    uids: Mapping[str, int],
    groups: Mapping[str, list[int]],
    expected: PreflightExpected,
) -> _Problem:
    """W55 (designer decision): the harness UID cannot read the authority's
    store nor the anchor key (W51 item 6: by owner and mode; a directory is
    read by listing or searching it). W57 (P114 J3; W50 BC-10): the entries
    are the approved paths, the store a directory and the key a file, both
    owned by the authority. W58 (designer decision 1; W50 BC-10): nor write
    them; read is named first.
    W59 (designer decision K1): the judge judges BC-10's layout itself: no
    group and no other bit (``mode & 0o077 == 0``), so that none of p1, p2,
    ds, collector and harness reads or writes them (each is named when the
    mode lets it in; the harness first, as before). (I2) The owner's bits
    let the authority use them: ``r`` on the key, ``rwx`` on the store. The
    ACL rule is W56's: a mode that keeps them closed still needs the ACL
    fact, without an extended ACL.
    W60 (designer decision 1): nor a set-user-ID, set-group-ID or sticky bit
    (``mode & 0o7000 == 0``), named after the group and other bits."""
    stores = f.get("protected_stores")
    if not isinstance(stores, Mapping) or set(stores) != PROTECTED_STORES:
        return "the authority's store and the anchor key are not shown"
    approved = {
        "authority_store": expected.authority_store_path,
        "anchor_key": expected.anchor_key_path,
    }
    unknown: _Problem = None
    for what in sorted(PROTECTED_STORES):
        entry = stores[what]
        if (
            not isinstance(entry, Mapping)
            or not _well_formed_acl(entry, _STORE_KEYS)
            or _area_path(entry["path"]) is None
            or not isinstance(entry["is_dir"], bool)
            or _mode4(entry["mode"]) is None
            or _count(entry["uid"], minimum=0) is None
            or _count(entry["gid"], minimum=0) is None
        ):
            return f"the {what} is malformed"
        if entry["path"] != approved[what]:
            return f"the {what} is not at its approved path"
        if entry["is_dir"] is not (what == "authority_store"):
            return f"the {what} is not a {'directory' if what == 'authority_store' else 'file'}"
        # the harness first, then the owner, then the other roles (W55-W58's
        # reasons kept: a store the harness owns is named as read by it)
        for role in STORE_DENIED_ROLES:
            label = _STORE_LABEL[role]
            if _access(uids[role], groups[role], entry, 0o5 if entry["is_dir"] else 0o4):
                return f"{label} can read the {what}"
            # W58 (designer decision 1; W50 BC-10): nor write it (a directory's
            # w bit lets entries be made or removed; a file's lets it be changed)
            if _access(uids[role], groups[role], entry, 0o2):
                return f"{label} can write the {what}"
            if role == "harness" and entry["uid"] != uids["authority"]:
                return f"the {what} is not owned by the authority"
        mode = _mode4(entry["mode"])
        assert mode is not None  # a malformed mode is refused above
        if mode & 0o077:
            return f"the {what} gives its group or others a permission"
        if mode & 0o7000:  # W60 (designer decision 1)
            return f"the {what} has a set-user-ID, set-group-ID or sticky bit"
        if what == "anchor_key" and not mode & 0o400:
            return "the authority cannot read the anchor_key"
        if what == "authority_store" and mode & 0o700 != 0o700:
            return "the authority cannot read, write and search the authority_store"
        if unknown is None:
            unknown = _acl_unknown(entry, f"the {what}")
    return unknown


def _group_members(
    f: dict[str, Any],
    groups: Mapping[str, list[int]],
    docker_gid: int,
    expected: PreflightExpected,
) -> list[_Problem]:
    """W57 (PL4): the agentcore-ipc and agentcore-ds groups hold exactly
    their roles. W58 (designer decision 2): the roles are the approved
    ``ipc_group_roles`` and ``ds_group_roles``. agentcore-ipc carries the
    broker socket between P1 and P2; agentcore-ds is the DS's primary group
    (useradd --user-group) and lets P2 reach the supervisor socket."""
    ipc, ds = _count(f.get("ipc_group_gid"), minimum=0), _count(f.get("ds_group_gid"), minimum=0)
    if ipc is None or ds is None:
        return ["the agentcore-ipc and agentcore-ds groups are not shown"]
    if len({docker_gid, ipc, ds}) != 3:
        return ["two of the docker, agentcore-ipc and agentcore-ds groups share a GID"]
    found: list[_Problem] = []
    for name, gid, roles in (
        ("agentcore-ipc", ipc, expected.ipc_group_roles),
        ("agentcore-ds", ds, expected.ds_group_roles),
    ):
        for role in ROLE_ORDER:
            label, member = _ROLE_LABEL.get(role, role), gid in groups[role]
            if role in roles and not member:
                found.append(f"{label} is not in the {name} group")
            elif role not in roles and member:
                found.append(f"{label} is in the {name} group")
    return found


def _pf07(f: dict[str, Any], ctx: _Context) -> _Problem:
    if ctx.expected is None:
        return Unconfirmed("no approved user layout")
    uids = _layout(ctx)
    if isinstance(uids, str):
        return uids
    if f.get("ds_cap_eff") != "0000000000000000":
        return "the DS keeps a capability"
    groups = _groups(f)
    if isinstance(groups, str):
        return groups
    sock, docker_gid = f.get("docker_socket"), _count(f.get("docker_group_gid"), minimum=0)
    if not isinstance(sock, Mapping) or docker_gid is None:
        return "the Docker socket and the docker group are not shown"
    reach = {role: _reaches(uids[role], groups[role], sock) for role in ROLE_ORDER}
    # W57 (P114 J1): the socket's keys fixed, its ACL fact a bool when shown
    if any(r is None for r in reach.values()) or not _well_formed_acl(sock, _SOCKET_KEYS):
        return "the Docker socket's owner, group or mode is malformed"
    claim = f.get("p1_reaches_docker_socket", False)
    if not isinstance(claim, bool):
        return "P1 can reach the Docker socket"
    found: list[_Problem] = []
    allowed = ctx.expected.docker_socket_roles
    for role in ROLE_ORDER:
        label, member = _ROLE_LABEL.get(role, role), docker_gid in groups[role]
        if role in allowed and not member:
            found.append(f"{label} is not in the docker group")
        elif role in allowed and not reach[role]:
            found.append(f"{label} cannot reach the Docker socket")
        elif role not in allowed and member:
            found.append(f"{label} is in the docker group")
        elif role not in allowed and reach[role]:
            found.append(f"{label} can reach the Docker socket")
    if claim and "p1" not in allowed:
        found.append("P1 can reach the Docker socket")
    found += _group_members(f, groups, docker_gid, ctx.expected)
    # W57 (P114 J1): the mode decided every role above; the ACL may still open it
    found.append(_acl_unknown(sock, "the Docker socket"))
    found.append(_protected_stores(f, uids, groups, ctx.expected))
    return _worst(found)


def _pf06(f: dict[str, Any], ctx: _Context) -> _Problem:
    """The container under the reserved parent, and the parent still owned
    by the DS UID that PF-07 shows (W53, P109 X1: never just ``>= 1``).
    W59 (W58 judgment 2; W51 item 14): the temporary container's image ID
    is shown, and an ID other than the approved ``work_image_id`` is a FAIL
    (item 14 does not run it), named before the placement.
    W60 (designer decision 2): ``image_id: null`` says the work image is
    absent: UNCONFIRMED (item 14 does not pull it, so no temporary container
    ran and its placement is not judged). No ``image_id`` field, or one not
    of the image ID's form, is a malformed fact: a FAIL."""
    if "image_id" not in f:
        return "the image of the temporary container is not shown"
    image = f["image_id"]
    if image is None:
        return Unconfirmed(
            "no work image: item 14 does not pull it, the temporary container did not run"
        )
    if not _image_id(image):
        return "the image ID of the temporary container is malformed"
    if ctx.expected is not None and image != ctx.expected.work_image_id:
        return "the temporary container's image is not the approved work image"
    owner = _count(f.get("parent_owner_uid"), minimum=0)
    if f.get("container_cgroup_under_parent") is not True or owner is None:
        return "A1 placement with userns-remap not shown"
    if ctx.expected is None:
        return Unconfirmed("no approved user layout")
    if not isinstance(ctx.facts.get("PF-07"), dict):
        return Unconfirmed("the DS UID is not shown (PF-07 is not shown)")
    uids = _layout(ctx)
    if isinstance(uids, str):
        return Unconfirmed(f"the DS UID is not shown (PF-07: {uids})")
    return None if owner == uids["ds"] else "the parent cgroup is not owned by the DS UID"


def canonical_sha256(value: Any) -> str:
    """W51 3.1: SHA-256 of the canonical JSON (sorted keys, no spaces, UTF-8)."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _relative(path: Any) -> bool:
    if not isinstance(path, str) or not path or path.startswith("/") or "\x00" in path:
        return False
    return all(part not in ("", ".", "..") for part in path.split("/"))


def _pf10(f: dict[str, Any], ctx: _Context) -> _Problem:
    if ctx.expected is None:
        return Unconfirmed("no approved storage")
    manifest = f.get("manifest")
    if not isinstance(manifest, list) or not manifest:
        return "no manifest"
    for entry in manifest:
        if (
            not isinstance(entry, Mapping)
            or set(entry) != {"path", "bytes", "sha256"}
            or not _relative(entry["path"])
            or _count(entry["bytes"], minimum=0) is None
            or not _hex64(entry["sha256"])
        ):
            return "a manifest entry is malformed"
    paths = [entry["path"] for entry in manifest]
    if len(set(paths)) != len(paths):
        return "a path is listed twice in the manifest"
    digest = f.get("manifest_sha256")
    if digest != canonical_sha256(manifest):
        return "the manifest digest is not of the manifest"
    if f.get("storage_approval_ref") != ctx.expected.storage_approval_ref:
        return "not the approved storage"
    if f.get("storage_approval_ref_source_sha256") != ctx.expected.environment_doc_sha256:
        return "the storage approval is not from the approved environment document"
    recorded = _dict(ctx.ledger.get("PF-10")).get("manifest_sha256")
    if not _hex64(recorded):
        return Unconfirmed("no out-of-VM record of the manifest digest")
    return None if recorded == digest else "the manifest digest differs from the out-of-VM record"


def _pf11(f: dict[str, Any], ctx: _Context) -> _Problem:
    if ctx.expected is None:
        return Unconfirmed("no approved procedures")
    shown = f.get("approved_procedure_sha256")
    if not isinstance(shown, Mapping) or set(shown) != PROCEDURES:
        return "the three procedures are not shown"
    if any(shown[k] != ctx.expected.procedure_sha256[k] for k in PROCEDURES):
        return "a procedure is not the approved one"
    if f.get("source") != ctx.expected.preparation_doc_sha256:
        return "the procedures are not from the approved preparation document"
    # W55 (designer decision, P112 I3): also the out-of-VM operator's record
    recorded = _dict(ctx.ledger.get("PF-11")).get("procedure_sha256")
    if (
        not isinstance(recorded, Mapping)
        or set(recorded) != PROCEDURES
        or not all(_hex64(v) for v in recorded.values())
    ):
        return Unconfirmed("no out-of-VM record of the procedure digests")
    if any(shown[k] != recorded[k] for k in PROCEDURES):
        return "a procedure differs from the out-of-VM record"
    return None


def _area_path(value: Any) -> str | None:
    """A normalized absolute path below ``/`` (file_broker ``_area``)."""
    if not isinstance(value, str) or not value.startswith("/") or value == "/" or "\x00" in value:
        return None
    if any(part in ("", ".", "..") for part in value.split("/")[1:]):
        return None
    return value


def _entry(value: Any, keys: frozenset[str]) -> tuple[Mapping[str, Any], int, int] | None:
    if not isinstance(value, Mapping) or set(value) != keys:
        return None
    uid, mode = _count(value["uid"], minimum=0), _mode4(value["mode"])
    if uid is None or mode is None or not isinstance(value["is_dir"], bool):
        return None
    return value, uid, mode


_ANCESTOR_KEYS = frozenset({"path", "is_dir", "uid", "mode", "sticky"})
_AREA_KEYS = frozenset({"path", "is_dir", "uid", "mode", "dev"})


def _pf12_safe(f: dict[str, Any]) -> bool | str:
    """W51 3.4: file_broker's ``_safe_ancestor`` and ``_private_dir``
    (``src/agent_core/adapters/file_broker.py:208-221``) recomputed from the
    per-ancestor facts. A malformed fact is a problem (str), never safe."""
    area, euid = _area_path(f.get("area")), _count(f.get("euid"), minimum=0)
    ancestors = f.get("ancestors")
    if area is None or euid is None or not isinstance(ancestors, list):
        return "the managed area, the run user or the ancestors are not shown"
    parts = area.split("/")[1:]
    want = ["/"] + ["/" + "/".join(parts[:i]) for i in range(1, len(parts))]
    if len(ancestors) != len(want):
        return "the ancestors are not exactly the chain from / to the area"
    safe = True
    for item, path in zip(ancestors, want, strict=True):
        found = _entry(item, _ANCESTOR_KEYS)
        if found is None or found[0]["path"] != path or not isinstance(found[0]["sticky"], bool):
            return "an ancestor is malformed or out of order"
        entry, uid, mode = found
        # W55 (P112 F1): sticky is the mode's bit (file_broker: S_ISVTX); the
        # flag is only checked against it, a disagreement either way is a FAIL
        sticky = bool(mode & 0o1000)
        if entry["sticky"] is not sticky:
            return "an ancestor's mode and sticky flag disagree"
        ok_owner = entry["is_dir"] and uid in (0, euid)
        safe = safe and ok_owner and (not (mode & 0o022) or sticky)
    own = _entry(f.get("area_entry"), _AREA_KEYS)
    if own is None or own[0]["path"] != area or _count(own[0]["dev"], minimum=0) is None:
        return "the area itself is not shown"
    entry, uid, mode = own
    return safe and entry["is_dir"] and uid == euid and not (mode & 0o077)


def _pf12(f: dict[str, Any], ctx: _Context) -> _Problem:
    safe = _pf12_safe(f)
    if isinstance(safe, str):
        return safe
    flag = f.get("ancestors_safe", safe)
    if not isinstance(flag, bool) or flag != safe:
        return "the ancestors_safe flag contradicts the per-ancestor facts"
    return None if safe else "an ancestor or the area is not safe (D57 8.4)"


def _count(value: Any, *, minimum: int) -> int | None:
    n = _int(value)
    return n if n is not None and n >= minimum else None


def _pf09(f: dict[str, Any], ctx: _Context) -> _Problem:
    if _count(f.get("vm_cpus"), minimum=1) is None:
        return "vm_cpus must be an integer >= 1"
    if _count(f.get("vm_memory_bytes"), minimum=1) is None:
        return "vm_memory_bytes must be a positive integer"
    if _count(f.get("max_run_s"), minimum=1) is None:
        return "max_run_s must be a positive integer"
    return None


def _pf13(f: dict[str, Any], ctx: _Context) -> _Problem:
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


PREFLIGHT: dict[str, Callable[[dict[str, Any], _Context], _Problem]] = {
    "PF-01": _check_kernel,
    "PF-02": lambda f, ctx: (
        None
        if f.get("cgroup_fs") == "cgroup2"
        and f.get("cgroup_kill") is True
        and f.get("v1_mounts") == []
        else "not cgroup v2 only with cgroup.kill"
    ),
    "PF-03": _pf03,
    "PF-04": lambda f, ctx: (
        None
        if f.get("apparmor_mode") == "enforce" and _str(f.get("profile"))
        else "AppArmor not enforcing the profile"
    ),
    "PF-05": _pf05,
    "PF-06": _pf06,
    "PF-07": _pf07,
    "PF-08": lambda f, ctx: (
        None
        if isinstance(f.get("egress_probe_results"), list)
        and f["egress_probe_results"]
        and all(r == "blocked" for r in f["egress_probe_results"])
        else "egress not shown blocked"
    ),
    "PF-09": _pf09,
    "PF-10": _pf10,
    "PF-11": _pf11,
    "PF-12": _pf12,
    "PF-13": _pf13,
    "PF-14": lambda f, ctx: (
        None
        if _count(f.get("clock_conversion_bound_ns"), minimum=0) is not None
        else "the clock bound must be a non-negative integer"
    ),
    "PF-15": lambda f, ctx: (
        None
        if _count(f.get("fsync_p100_ns"), minimum=0) is not None
        and _count(f.get("fsync_samples"), minimum=1) is not None
        else "fsync measurements must be non-negative with samples"
    ),
}


def judge_preflight(
    facts: Mapping[str, Any],
    expected: PreflightExpected | None = None,
    *,
    ledger: Mapping[str, Any] | None = None,
) -> dict[str, Verdict]:
    """Each item PASSES only on its own specific measured facts; a missing
    item is UNCONFIRMED; a generic ``{"ok": true}`` is never enough.
    ``expected`` is the APPROVED expectation (W53); an item that needs it
    is UNCONFIRMED without it. ``ledger`` is the out-of-VM operator's record
    (``{"PF-10": {"manifest_sha256": ...}, "PF-11": {"procedure_sha256":
    {...}}}``), never part of the facts. An ``expected`` that is not a
    ``PreflightExpected`` is no approval. W59 (designer decision I1): a
    ``PreflightExpected`` whose approved values are not the approved
    constants and forms is a ``BoundsError``, as in ``preflight_expected``."""
    if not isinstance(expected, PreflightExpected):
        expected = None  # W55 (P112 I5): only an approved expectation counts
    else:
        # W59 (designer decision I1): the approved values checked again
        refused = _approved_values_problem(expected)
        if refused is not None:
            raise BoundsError(f"the preflight expectation is not an approved one: {refused}")
    ctx = _Context(facts, expected, ledger if isinstance(ledger, Mapping) else {})
    verdicts: dict[str, Verdict] = {}
    for item, check in PREFLIGHT.items():
        found = facts.get(item)
        if not isinstance(found, dict):
            verdicts[item] = Verdict(UNCONFIRMED, ("no facts",))
            continue
        problem = check(found, ctx)
        if isinstance(problem, Unconfirmed):
            verdicts[item] = Verdict(UNCONFIRMED, (problem.reason,))
        else:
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
    "cleanup_reserve_s",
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
    max_duration_s: float  # D64-04: the WHOLE protected run: preparation, work, clean-up
    cleanup_reserve_s: float  # the part of it kept for a verified clean-up


def _validate_bounds(config: Mapping[str, Any]) -> RunBounds:
    if set(config) != set(_BOUND_NAMES):
        raise BoundsError("the configuration is not exactly the bounds")
    if config["category"] not in CATEGORIES:
        raise BoundsError(f"unknown category {config['category']!r}")
    for n in _BOUND_NAMES[2:7]:
        value = config[n]
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise BoundsError(f"{n} must be a positive integer")
    for n in ("max_duration_s", "cleanup_reserve_s"):
        value = config[n]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise BoundsError(f"{n} must be a number")
        if not math.isfinite(value) or value <= 0:
            raise BoundsError(f"{n} must be finite and positive")
    if config["cleanup_reserve_s"] >= config["max_duration_s"]:
        raise BoundsError("the clean-up reserve leaves no time for the work")
    if not _str(config["case_id"]):
        raise BoundsError("case_id must be named")
    return RunBounds(**{n: config[n] for n in _BOUND_NAMES})


def _freeze(value: Any) -> Any:
    """A deep, private, read-only copy (D64-03): mappings become read-only
    views of NEW dicts, lists become tuples; nothing aliases the input."""
    if isinstance(value, Mapping):
        if not all(isinstance(k, str) for k in value):
            raise BoundsError("a specification key is not a string")
        return MappingProxyType({k: _freeze(value[k]) for k in sorted(value)})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    if value is None or isinstance(value, (str, int, float, bool)):
        if isinstance(value, float) and not math.isfinite(value):
            raise BoundsError("a specification number is not finite")
        return value
    raise BoundsError(f"a specification value of type {type(value).__name__}")


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _thaw(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [_thaw(v) for v in value]
    return value


def spec_digest(doc: Mapping[str, Any]) -> str:
    """The canonical digest of a specification (sorted keys, no spaces)."""
    canonical = json.dumps(_thaw(_freeze(doc)), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class Qualification:
    """D64-03: what the run's measurements must come from and satisfy --
    approved WITH the run, never supplied beside it."""

    environment_id: str
    environment_config_digest: str
    sources: Mapping[str, str]  # measurement -> its approved source
    min_timing_trials: int
    load_min: float
    load_max: float
    uncertainty_max_ns: int
    preflight_required: tuple[str, ...]
    # W53: the approved values the preflight facts are compared with
    preflight_expected: PreflightExpected


@dataclass(frozen=True)
class RunSpec:
    """D62-04, D64-03: ONE immutable approved run. Every field is a deep,
    private, read-only copy of the approved document (``source``), whose
    canonical digest is ``digest``. The run names its execution code E
    (``execution_sha``); the owner approves the digest separately, in a
    later commit V that changes nothing but the approval list
    (``e6_identity``): a commit never has to contain its own SHA."""

    run_id: str
    execution_sha: str
    cases: Mapping[str, RunBounds]
    manifest: Manifest
    diag_scope: str
    diag_required: tuple[RequiredObservation, ...]
    traces_required: frozenset[str]
    qualification: Qualification
    evidence: Mapping[str, str]
    digest: str
    source: Mapping[str, Any]
    # D68: the approved population (None: every manifest receipt is a fixed
    # instance -- the D67 behaviour) and the approved run bounds (None: the
    # coordinator refuses to run)
    population: Population | None = None
    run_bounds: ApprovedRunBounds | None = None
    # D70 §15B: the owner explicitly approved an EMPTY diagnostic inventory
    diag_approved_empty: bool = False

    def verify_unchanged(self) -> None:
        """The spec still IS its approved document: re-derived from the
        frozen source, field by field, and the source's digest unchanged."""
        if spec_digest(self.source) != self.digest:
            raise BoundsError("the specification changed after its approval")
        again = _derive(self.source, self.digest)
        for name in (
            "run_id",
            "execution_sha",
            "cases",
            "manifest",
            "diag_scope",
            "diag_required",
            "traces_required",
            "qualification",
            "evidence",
            "population",
            "run_bounds",
            "diag_approved_empty",
        ):
            if getattr(again, name) != getattr(self, name):
                raise BoundsError(f"the specification's {name} is not its approved one")


# ---------------------------------------------------------------- D68 population (owner decision)

FIXED, DYNAMIC, INDEPENDENT = "fixed", "dynamic", "independent"
# D68 4: the category of each case follows its requirements and is never
# chosen by the execution subject. FC-08's receipt is created by P1 during
# the approved operation (dynamic); the judged cases create no receipt.
INDEPENDENT_CASES = frozenset(
    {
        "IB-01",
        "ISO-CAP",
        "ISO-NNP",
        "ISO-SECCOMP",
        "ISO-SOCKET",
        "ISO-NET",
        "ISO-HOST",
        "RES-PIDS",
        "RES-MEM",
        "RES-CPU",
        "DIAG-01",
        "DQ-8-TMPFS",
        "DQ-8-NOEXEC",
    }
)
DYNAMIC_CASES = frozenset({"FC-08"})
ALLOCATION_OPERATIONS = frozenset({"sandbox_run", "reserve", "register", "started", "release"})
ALLOCATION_PHASES = frozenset({"execution", "during_stop", "after_restart", "after_confirmation"})
ALLOCATION_EFFECTS = frozenset({"none", "reservation", "receipt"})
ALLOCATION_CLEANUP = frozenset({"none", "reservation_end", "cost_retained"})
CRITERIA_KEYS = frozenset(
    {
        "cpus",
        "workload_id",
        "window_ns",
        "tolerance",
        "trials",
        "synthetic",
        "limit_mib",
        "max_uncertainty_ns",  # D70 (D69-05): the approved measurement uncertainty limit
    }
)


def category_of(case_id: str) -> str:
    if case_id in INDEPENDENT_CASES:
        return INDEPENDENT
    if case_id in DYNAMIC_CASES:
        return DYNAMIC
    return FIXED


@dataclass(frozen=True)
class CaseInstance:
    instance_id: str
    case_id: str
    category: str
    receipts: tuple[str, ...] = ()  # fixed: the approved receipts
    max_allocations: int = 0  # how many of its slots it may consume
    criteria: Mapping[str, Any] = field(default_factory=dict)  # independent


@dataclass(frozen=True)
class Allocation:
    """D68-A1: one approved finite allocation slot -- exactly ONE receipt at
    most, linked through the authenticated record, never a caller's claim."""

    slot_id: str
    instance_id: str
    bind_kind: str  # "attempt_id" (linked by the registration) or "receipt_id"
    bind_value: str
    operation: str
    phase: str
    expect: str  # "admitted" or "refused"
    mode: str  # "mandatory" or "conditional"
    side_effects: str
    population_expect: str | None  # how a linked receipt is judged
    cleanup: str
    required_evidence: tuple[str, ...]


@dataclass(frozen=True)
class Population:
    instances: Mapping[str, CaseInstance]
    allocations: Mapping[str, Allocation]

    def slots_of(self, instance_id: str) -> tuple[Allocation, ...]:
        return tuple(a for a in self.allocations.values() if a.instance_id == instance_id)


@dataclass(frozen=True)
class ApprovedRunBounds:
    """D68-A3: the run's own approved bounds -- never taken from elsewhere."""

    total_s: float
    preparation_s: float
    finalization: RunBounds
    external_protection: str


def _unique(items: list[str], what: str) -> None:
    if len(set(items)) != len(items):
        raise BoundsError(f"a {what} is listed twice")


def _population(doc: Any, cases: Mapping[str, RunBounds], manifest: Manifest) -> Population:
    if not isinstance(doc, Mapping) or set(doc) != {"instances", "allocations"}:
        raise BoundsError("the population is not exactly instances and allocations")
    inst_docs, alloc_docs = doc["instances"], doc["allocations"]
    if not isinstance(inst_docs, (list, tuple)) or not isinstance(alloc_docs, (list, tuple)):
        raise BoundsError("the population lists are malformed")
    _unique([str(_dict(d).get("instance_id")) for d in inst_docs], "case instance")
    _unique([str(_dict(d).get("slot_id")) for d in alloc_docs], "slot")
    instances: dict[str, CaseInstance] = {}
    owner: dict[str, str] = {}
    for d in inst_docs:
        d = _dict(d)
        keys = set(d)
        iid, cid, category = d.get("instance_id"), d.get("case_id"), d.get("category")
        if not (_str(iid) and _str(cid)) or cid not in cases:
            raise BoundsError(f"instance {iid!r}: not of an approved case")
        if category != category_of(str(cid)):
            raise BoundsError(f"instance {iid}: {cid} is a {category_of(str(cid))} case")
        if category == FIXED:
            if keys != {"instance_id", "case_id", "category", "receipts", "max_allocations"}:
                raise BoundsError(f"instance {iid}: a fixed instance is malformed")
            receipts = tuple(d["receipts"]) if isinstance(d["receipts"], (list, tuple)) else ()
            if not receipts:
                raise BoundsError(f"instance {iid}: no approved receipt")
            for r in receipts:
                entry = manifest.receipts.get(r)
                if entry is None or entry.get("case_id") != cid:
                    raise BoundsError(f"instance {iid}: {r} is not its case's manifest receipt")
                if r in owner:
                    raise BoundsError(f"receipt {r} in two instances")
                owner[r] = str(iid)
        elif category == DYNAMIC:
            if keys != {"instance_id", "case_id", "category", "max_allocations"}:
                raise BoundsError(f"instance {iid}: a dynamic instance is malformed")
            receipts = ()
        else:
            if keys - {"criteria"} != {"instance_id", "case_id", "category"}:
                raise BoundsError(f"instance {iid}: an independent instance is malformed")
            receipts = ()
        maximum = d.get("max_allocations", 0)
        if category != INDEPENDENT and _count(maximum, minimum=0) is None:
            raise BoundsError(f"instance {iid}: max_allocations is not a count")
        criteria = d.get("criteria", {})
        if not isinstance(criteria, Mapping) or not set(criteria) <= CRITERIA_KEYS:
            raise BoundsError(f"instance {iid}: unknown criteria")
        if "synthetic" in criteria and not isinstance(criteria["synthetic"], bool):
            raise BoundsError(f"instance {iid}: synthetic must be a boolean")
        instances[str(iid)] = CaseInstance(
            str(iid), str(cid), str(category), receipts, int(maximum or 0), criteria
        )
    missing = sorted(set(manifest.receipts) - set(owner))
    if missing:
        raise BoundsError(f"{len(missing)} manifest receipt(s) in no fixed instance")
    allocations: dict[str, Allocation] = {}
    binds: list[str] = []
    approved_attempts = {str(e.get("attempt_id")) for e in manifest.receipts.values()}
    for d in alloc_docs:
        d = _dict(d)
        expected = {
            "slot_id",
            "instance_id",
            "bind",
            "operation",
            "phase",
            "expect",
            "mode",
            "side_effects",
            "population_expect",
            "cleanup",
            "required_evidence",
        }
        if set(d) != expected:
            raise BoundsError(f"slot {d.get('slot_id')!r}: not exactly {sorted(expected)}")
        sid, iid, bind = d["slot_id"], d["instance_id"], _dict(d["bind"])
        inst = instances.get(str(iid))
        if not _str(sid) or inst is None or inst.category == INDEPENDENT:
            raise BoundsError(f"slot {sid!r}: not of an approved receipt-creating instance")
        if len(bind) != 1 or next(iter(bind), None) not in ("attempt_id", "receipt_id"):
            raise BoundsError(f"slot {sid}: bind exactly one attempt_id or receipt_id")
        kind, value = next(iter(bind.items()))
        if not _str(value):
            raise BoundsError(f"slot {sid}: an unnamed binding")
        if kind == "receipt_id" and value in manifest.receipts:
            raise BoundsError(f"slot {sid}: binds a fixed receipt")
        if kind == "attempt_id" and value in approved_attempts:
            raise BoundsError(f"slot {sid}: binds a fixed receipt's attempt")
        binds.append(f"{kind}:{value}")
        if not (
            d["operation"] in ALLOCATION_OPERATIONS
            and d["phase"] in ALLOCATION_PHASES
            and d["expect"] in ("admitted", "refused")
            and d["mode"] in ("mandatory", "conditional")
            and d["side_effects"] in ALLOCATION_EFFECTS
            and d["cleanup"] in ALLOCATION_CLEANUP
            and isinstance(d["required_evidence"], (list, tuple))
            and all(_str(e) for e in d["required_evidence"])
        ):
            raise BoundsError(f"slot {sid}: a field is not an approved value")
        if d["expect"] == "refused":
            if d["mode"] != "conditional" or d["side_effects"] != "none":
                raise BoundsError(f"slot {sid}: a refusal is conditional and creates nothing")
            if d["population_expect"] is not None or d["cleanup"] != "none":
                raise BoundsError(f"slot {sid}: a refusal has no population expectation")
        else:
            if d["side_effects"] == "none" or d["population_expect"] not in EXPECTATIONS:
                raise BoundsError(f"slot {sid}: an admission needs its effect and expectation")
            if d["cleanup"] == "reservation_end" and d["population_expect"] != "reservation_only":
                raise BoundsError(f"slot {sid}: a reservation end needs reservation_only")
            if d["cleanup"] == "cost_retained" and kind != "attempt_id":
                raise BoundsError(f"slot {sid}: a retained cost is of an attempt")
        allocations[str(sid)] = Allocation(
            str(sid),
            str(iid),
            str(kind),
            str(value),
            d["operation"],
            d["phase"],
            d["expect"],
            d["mode"],
            d["side_effects"],
            d["population_expect"],
            d["cleanup"],
            tuple(d["required_evidence"]),
        )
    _unique(binds, "slot binding")
    for inst in instances.values():
        slots = [a for a in allocations.values() if a.instance_id == inst.instance_id]
        if inst.category != INDEPENDENT and inst.max_allocations != len(slots):
            raise BoundsError(f"instance {inst.instance_id}: max_allocations is not its slots")
        if inst.category == DYNAMIC and not any(
            a.mode == "mandatory" and a.expect == "admitted" and a.bind_kind == "attempt_id"
            for a in slots
        ):
            raise BoundsError(f"instance {inst.instance_id}: no mandatory attempt allocation")
    return Population(MappingProxyType(instances), MappingProxyType(allocations))


def case_executions(
    spec_cases: Mapping[str, RunBounds], manifest: Manifest, population: Population | None
) -> tuple[str, ...]:
    """The case of every protected case execution the run approves: one per
    fixed receipt, one per dynamic or independent instance."""
    if population is None:
        return tuple(str(e.get("case_id")) for e in manifest.receipts.values())
    out: list[str] = []
    for inst in population.instances.values():
        out += [inst.case_id] * (len(inst.receipts) if inst.category == FIXED else 1)
    return tuple(out)


def _run_bounds(
    doc: Any, cases: Mapping[str, RunBounds], manifest: Manifest, population: Population | None
) -> ApprovedRunBounds:
    keys = {"total_s", "preparation_s", "finalization", "external_protection"}
    if not isinstance(doc, Mapping) or set(doc) != keys:
        raise BoundsError(f"the run bounds are not exactly {sorted(keys)}")
    for n in ("total_s", "preparation_s"):
        v = doc[n]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            raise BoundsError(f"run bound {n} must be finite and positive")
    if doc["external_protection"] != "required":
        raise BoundsError("the external protection is required")
    final_doc = doc["finalization"]
    if not isinstance(final_doc, Mapping):
        raise BoundsError("the finalization bound is malformed")
    final = _validate_bounds({**final_doc, "case_id": "finalization"})
    if final.category != "non_destructive":
        raise BoundsError("the finalization creates no workload: non_destructive only")
    need = (
        float(doc["preparation_s"])
        + final.max_duration_s
        + sum(cases[c].max_duration_s for c in case_executions(cases, manifest, population))
    )
    if float(doc["total_s"]) < need:
        raise BoundsError("the total run budget is smaller than its parts")
    return ApprovedRunBounds(float(doc["total_s"]), float(doc["preparation_s"]), final, "required")


_SPEC_KEYS = frozenset(
    {
        "run_id",
        "execution_sha",
        "cases",
        "manifest",
        "diag_scope",
        "diag_required",
        "traces_required",
        "qualification",
        "evidence",
    }
)
# D68, D70: additive optional keys
_OPTIONAL_SPEC_KEYS = frozenset({"population", "run_bounds", "diag_approved_empty"})
_QUAL_KEYS = frozenset(
    {
        "environment",
        "sources",
        "min_timing_trials",
        "load_range",
        "uncertainty_max_ns",
        "preflight_required",
        "preflight_expected",
    }
)
REQUIRED_SOURCES = frozenset({"timing", "uncertainty", "trace", "preflight"})


def _qualification(doc: Any) -> Qualification:
    if not isinstance(doc, Mapping) or set(doc) != _QUAL_KEYS:
        raise BoundsError("the qualification is malformed")
    env, sources, load = doc["environment"], doc["sources"], doc["load_range"]
    if not isinstance(env, Mapping) or set(env) != {"id", "config_digest"}:
        raise BoundsError("the environment identity is malformed")
    if not (_str(env["id"]) and _str(env["config_digest"])):
        raise BoundsError("the environment must be named and its configuration fixed")
    if not isinstance(sources, Mapping) or set(sources) != REQUIRED_SOURCES:
        raise BoundsError("every measurement needs its approved source")
    if not all(_str(v) for v in sources.values()):
        raise BoundsError("an unnamed measurement source")
    trials = _count(doc["min_timing_trials"], minimum=1)
    uncertainty = _count(doc["uncertainty_max_ns"], minimum=0)
    if trials is None or uncertainty is None:
        raise BoundsError("trial count and uncertainty bound must be integers")
    if not isinstance(load, Mapping) or set(load) != {"min", "max"}:
        raise BoundsError("the load range is malformed")
    lo, hi = load["min"], load["max"]
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in (lo, hi)):
        raise BoundsError("the load range must be numbers")
    if not 0 <= lo <= hi:
        raise BoundsError("the load range is empty or negative")
    required = tuple(doc["preflight_required"])
    if not required or len(set(required)) != len(required) or not set(required) <= set(PREFLIGHT):
        raise BoundsError("the required preflight items are not known items")
    expected = preflight_expected(_thaw(doc["preflight_expected"]))
    return Qualification(
        env["id"],
        env["config_digest"],
        sources,
        trials,
        float(lo),
        float(hi),
        uncertainty,
        required,
        expected,
    )


def _derive(source: Mapping[str, Any], digest: str) -> RunSpec:
    if not _SPEC_KEYS <= set(source) <= _SPEC_KEYS | _OPTIONAL_SPEC_KEYS:
        raise BoundsError("the run specification is malformed")
    execution_sha = source["execution_sha"]
    if not (isinstance(execution_sha, str) and re.fullmatch(r"[0-9a-f]{40}", execution_sha)):
        raise BoundsError("the execution code is not a full commit id")
    if not (_str(source["run_id"]) and _str(source["diag_scope"])):
        raise BoundsError("the run and its evidence scope must be named")
    if not source["cases"] or not all(_str(t) for t in source["traces_required"]):
        raise BoundsError("no cases, or an unnamed trace window")
    cases = MappingProxyType(
        {cid: _validate_bounds({**b, "case_id": cid}) for cid, b in source["cases"].items()}
    )
    manifest_doc = source["manifest"]
    if not isinstance(manifest_doc, Mapping) or set(manifest_doc) != {"record_id", "receipts"}:
        raise BoundsError("the manifest is malformed")
    manifest = Manifest(record_id=manifest_doc["record_id"], receipts=manifest_doc["receipts"])
    for entry in manifest.receipts.values():
        if entry.get("case_id") not in cases:
            raise BoundsError("a receipt of a case outside the specification")
        if entry.get("expect") not in EXPECTATIONS:
            raise BoundsError("a receipt without an approved expectation")
    evidence = source["evidence"]
    if not isinstance(evidence, Mapping) or set(evidence) != {"collection_id", "scope"}:
        raise BoundsError("the evidence collection is not identified")
    if not (_str(evidence["collection_id"]) and _str(evidence["scope"])):
        raise BoundsError("the evidence collection is not identified")
    try:
        required = tuple(RequiredObservation(**_thaw(r)) for r in source["diag_required"])
    except TypeError as exc:
        raise BoundsError(f"a required observation is malformed: {exc}") from exc
    population = (
        _population(_thaw(source["population"]), cases, manifest)
        if "population" in source
        else None
    )
    run_bounds = (
        _run_bounds(_thaw(source["run_bounds"]), cases, manifest, population)
        if "run_bounds" in source
        else None
    )
    approved_empty = source.get("diag_approved_empty", False)
    if not isinstance(approved_empty, bool):
        raise BoundsError("diag_approved_empty must be a boolean")
    if approved_empty and required:
        raise BoundsError("an approved-empty diagnostic inventory lists observations")
    if "diag_approved_empty" in source and not approved_empty:
        raise BoundsError("diag_approved_empty is present only as an explicit approval")
    return RunSpec(
        source["run_id"],
        execution_sha,
        cases,
        manifest,
        source["diag_scope"],
        required,
        frozenset(source["traces_required"]),
        _qualification(source["qualification"]),
        evidence,
        digest,
        source,
        population,
        run_bounds,
        approved_empty,
    )


def load_run_spec(
    doc: Mapping[str, Any], *, execution_sha: str, approved: frozenset[str]
) -> RunSpec:
    """The run specification, refused unless its digest is approved and it
    names exactly the code under test. ``doc`` is copied: later changes to
    it never reach the spec. ``execution_sha`` is the identity
    ``e6_identity.verify_execution`` established from the actual code,
    never a caller's claim."""
    source = _freeze(doc)
    digest = spec_digest(source)
    if digest not in approved:
        raise BoundsError("the run specification is not an approved one")
    spec = _derive(source, digest)
    if spec.execution_sha != execution_sha:
        raise BoundsError("the specification is for other code")
    return spec


def judge_qualification(
    facts: Mapping[str, Any],
    spec: RunSpec,
    *,
    ledger: Mapping[str, Any] | None = None,
) -> dict[str, Verdict]:
    """D64-03: the preflight and timing facts judged against the APPROVED
    qualification: from the approved environment and configuration, each
    measurement from its approved source, at least the approved trials,
    within the approved load, an uncertainty measured and within the
    approved bound. A well-formed fact from elsewhere is not evidence.
    W53: the preflight items against the approved ``preflight_expected``
    and the out-of-VM ``ledger``."""
    q = spec.qualification
    verdicts: dict[str, Verdict] = {}
    env = _dict(facts.get("environment"))
    provenance: list[str] = []
    if env.get("id") != q.environment_id or env.get("config_digest") != (
        q.environment_config_digest
    ):
        provenance.append("the facts are not of the approved environment and configuration")
    if facts.get("collection_id") != spec.evidence["collection_id"]:
        provenance.append("the facts are not of the approved evidence collection")
    if facts.get("run_id") != spec.run_id:
        provenance.append("the facts are not of this run")
    verdicts["provenance"] = Verdict(FAIL, tuple(provenance)) if provenance else Verdict(PASS)
    sources = _dict(facts.get("sources"))
    wrong = sorted(k for k in q.sources if sources.get(k) != q.sources[k])
    verdicts["sources"] = (
        Verdict(FAIL, tuple(f"{k} is not from its approved source" for k in wrong))
        if wrong
        else Verdict(PASS)
    )
    timing = _dict(facts.get("timing"))
    load = timing.get("load")
    timing_problems: list[str] = []
    if isinstance(load, bool) or not isinstance(load, (int, float)):
        timing_problems.append("the load is not measured")
    elif not q.load_min <= load <= q.load_max:
        timing_problems.append("the load is outside the approved range")
    items = _dict(facts.get("items"))
    pf13 = {**_dict(items.get("PF-13")), "approved_min_trials": q.min_timing_trials}
    if _dict(items.get("PF-13")).get("approved_min_trials") not in (None, q.min_timing_trials):
        timing_problems.append("the facts name another trial minimum than the approved one")
    verdicts["timing"] = Verdict(FAIL, tuple(timing_problems)) if timing_problems else Verdict(PASS)
    u = _dict(facts.get("uncertainty"))
    measured, samples = _count(u.get("measured_ns"), minimum=0), _count(u.get("samples"), minimum=1)
    if measured is None or samples is None:
        verdicts["uncertainty"] = Verdict(UNCONFIRMED, ("no measured uncertainty",))
    elif measured > q.uncertainty_max_ns:
        verdicts["uncertainty"] = Verdict(FAIL, ("the measured uncertainty exceeds its bound",))
    else:
        verdicts["uncertainty"] = Verdict(PASS, (), {"uncertainty_ns": q.uncertainty_max_ns})
    judged = judge_preflight({**items, "PF-13": pf13}, q.preflight_expected, ledger=ledger)
    for item in q.preflight_required:
        verdicts[item] = judged[item]
    return verdicts


def approved_uncertainty_ns(spec: RunSpec, qualification: Mapping[str, Verdict]) -> int:
    """The uncertainty J1 uses: the APPROVED bound, and only once a measured
    uncertainty within it is shown -- never a smaller value supplied later."""
    if qualification.get("uncertainty", Verdict(UNCONFIRMED)).result != PASS:
        raise BoundsError("the uncertainty is not qualified")
    return spec.qualification.uncertainty_max_ns


class RunAdapter(Protocol):
    """What a real environment provides (not implemented: it needs the E-6
    VM). D64-04, the CONTRACT every implementation must enforce itself --
    the caller cannot interrupt a blocking call, so checking time or size
    after a call returns is detection, not enforcement:

    - ``arm_emergency_stop(until)``: an EXTERNAL stop (outside the VM) that
      ends everything at the absolute monotonic time ``until`` unless
      disarmed; returns its token, "" when it is surely NOT armed, and
      raises when its state is unknown (it may be armed);
    - ``apply_limits(bounds, deadline)``: the process and memory limits,
      enforced by the environment (cgroup), returning what was applied;
    - ``execute(operation, payload, deadline, max_output_bytes)``: returns by
      the absolute ``deadline`` (it stops the work itself) with at most
      ``max_output_bytes`` (it truncates or fails itself);
    - ``cleanup(deadline)``: returns True only when the clean-up is VERIFIED,
      by ``deadline``;
    - ``disarm_emergency_stop(token)``: True only when surely disarmed.

    The fake adapters of the tests verify the CALLER's side of this
    contract; the environment's enforcement is unverified until a real
    adapter exists and is qualified."""

    def arm_emergency_stop(self, until: float) -> str: ...
    def apply_limits(self, bounds: RunBounds, deadline: float) -> Mapping[str, int] | None: ...
    def execute(
        self, operation: str, payload: bytes, deadline: float, max_output_bytes: int
    ) -> bytes: ...
    def cleanup(self, deadline: float) -> bool: ...
    def disarm_emergency_stop(self, token: str) -> bool: ...


class BoundExceededError(Exception):
    pass


class ContractViolationError(BoundExceededError):
    """The adapter returned late or too much: its own enforcement failed."""


class CleanupIncompleteError(Exception):
    """Clean-up was not verified: the external protection stays armed."""


class ProtectionStateUnknownError(Exception):
    """The protection may still be armed (a failed arm or disarm)."""


@dataclass
class BoundedRun:
    """D64-04: one absolute budget. ``end`` is when the external protection
    fires; work may use time only up to ``work_end`` = ``end`` minus the
    approved clean-up reserve. The time left is computed BEFORE every
    adapter call, a call that cannot fit is never started, and the call
    gets the absolute deadline (never a fresh, full duration)."""

    bounds: RunBounds
    adapter: RunAdapter
    clock: Callable[[], float]
    end: float
    operations: int = 0
    output_bytes: int = 0

    @property
    def work_end(self) -> float:
        return self.end - self.bounds.cleanup_reserve_s

    def left(self) -> float:
        return self.work_end - self.clock()

    def call(self, operation: str, payload: bytes = b"") -> bytes:
        if self.operations + 1 > self.bounds.max_operations:
            raise BoundExceededError("operations")
        if len(payload) > self.bounds.max_input_bytes:
            raise BoundExceededError("input")
        if self.left() <= 0:
            raise BoundExceededError("duration: no time left before the clean-up reserve")
        allowed = self.bounds.max_output_bytes - self.output_bytes
        self.operations += 1
        out = self.adapter.execute(operation, payload, self.work_end, allowed)
        if self.clock() > self.work_end:
            raise ContractViolationError("the adapter returned after its deadline")
        if len(out) > allowed:
            raise ContractViolationError("the adapter returned more than its output bound")
        self.output_bytes += len(out)
        return out


@contextmanager
def bounded_run(
    bounds: RunBounds, adapter: RunAdapter, clock: Callable[[], float]
) -> Iterator[BoundedRun]:
    """Protection first, armed until ``end`` = start + ``max_duration_s``:
    preparation, work and clean-up all fall inside it (D64-04). Limits and
    work get only the time left before the clean-up reserve; the clean-up
    gets the time left before ``end``. Clean-up is ALWAYS attempted, and
    the protection is disarmed only after it is verified in time. A failed
    clean-up keeps the protection; an arm or disarm of unknown outcome is
    reported as such; the original failure is re-raised after them."""
    end = clock() + bounds.max_duration_s
    token = ""
    arm_unknown = False
    failure: BaseException | None = None
    try:
        try:
            token = adapter.arm_emergency_stop(end)
        except Exception as exc:
            arm_unknown = True  # it may be armed: never reported as unarmed
            raise ProtectionStateUnknownError("the protection may be armed") from exc
        if not token:
            raise BoundsError("no external emergency stop")
        run = BoundedRun(bounds, adapter, clock, end)
        if run.left() <= 0:
            raise BoundExceededError("duration: no time left to prepare")
        applied = adapter.apply_limits(bounds, run.work_end)
        if clock() > run.work_end:
            raise ContractViolationError("the limits were applied after their deadline")
        if (
            not applied
            or applied.get("max_processes") != bounds.max_processes
            or applied.get("max_memory_bytes") != bounds.max_memory_bytes
        ):
            raise BoundsError("the environment did not apply the limits")
        yield run
    except BaseException as exc:  # noqa: BLE001 -- kept and re-raised after clean-up
        failure = exc
    try:
        verified = adapter.cleanup(end) is True
    except Exception:  # noqa: BLE001 -- a failed clean-up is reported below
        verified = False
    if clock() > end:
        verified = False  # past the protected time: not a verified clean-up
    if not verified:
        raise CleanupIncompleteError("clean-up not verified: protection retained") from failure
    if arm_unknown:
        raise ProtectionStateUnknownError("the arm failed: the protection may be armed") from (
            failure
        )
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
