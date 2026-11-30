"""D59 I-2 (G5): E-6 evidence validators and the bounded-run guard.

L3 only: these read evidence (the supervisor's record events, diagnostic rows,
fixed diagnostic outputs, preflight facts, trace summaries) and say PASS, FAIL
or UNCONFIRMED. Anything missing, ambiguous or not provable is UNCONFIRMED
(never PASS). They execute nothing.

Clocks: the supervisor's ``*_boot_ms`` and its ``*_ns`` stamps are both
CLOCK_BOOTTIME (``system_boot_clock`` truncates the same clock to ms), so they
compare directly within one boot; across boots nothing is compared.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_core_supervisor.diagnostic import verify_diagnostic

PASS, FAIL, UNCONFIRMED, NOT_APPLICABLE = "PASS", "FAIL", "UNCONFIRMED", "NOT_APPLICABLE"
TIMING_VERSION = 2
FINAL_BOUND_MS = 1_000
CONFIRM_MS = 2_000
NS_PER_MS = 1_000_000


@dataclass(frozen=True)
class Verdict:
    result: str
    reasons: tuple[str, ...] = ()
    values: dict[str, Any] = field(default_factory=dict)


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# ---------------------------------------------------------------- J1 (D57 6.5, D58-01)


def judge_j1(
    register: dict[str, Any],
    request: dict[str, Any],
    killed: dict[str, Any],
    *,
    uncertainty_ns: int,
) -> Verdict:
    """The original termination deadline on the normal enforcement path:
    Q = t_dispatch - B, J = t_kill_start - t_dispatch,
    L = max(0, U_term - t_kill_start), E = ``uncertainty_ns`` (declared clock,
    conversion and observation uncertainty) + 1 ms for the ms truncation of
    the registration time. PASS only when every value is present and
    Q + J + L + E <= 1 000 ms; a negative Q (a stop before B) is a FAIL; a
    negative J is broken evidence (UNCONFIRMED); E is counted once."""
    if register.get("timing") != TIMING_VERSION:
        return Verdict(UNCONFIRMED, ("historical timing: B is not recorded apart",))
    if uncertainty_ns < 0:
        return Verdict(UNCONFIRMED, ("a negative uncertainty is not an uncertainty",))
    basis = request.get("basis") or {}
    kill = basis.get("kill") or {}
    confirm = killed.get("basis") or {}
    b_ms = _int(register.get("deadline_boot_ms"))
    h_ms = _int(register.get("final_bound_boot_ms"))
    dispatch, start = _int(kill.get("dispatch_ns")), _int(kill.get("start_ns"))
    u_term = _int(confirm.get("u_term_ns"))
    missing = [
        name
        for name, value in (
            ("B", b_ms),
            ("H", h_ms),
            ("t_dispatch", dispatch),
            ("t_kill_start", start),
            ("U_term", u_term),
        )
        if value is None
    ]
    if missing:
        return Verdict(UNCONFIRMED, (f"missing: {', '.join(missing)}",))
    if b_ms is None or h_ms is None or dispatch is None or start is None or u_term is None:
        return Verdict(UNCONFIRMED, ("missing timing evidence",))  # unreachable; for typing
    if h_ms != b_ms + FINAL_BOUND_MS:
        return Verdict(FAIL, ("the recorded final bound is not B + 1 000 ms",))
    boots = {register.get("boot_id"), basis.get("boot_id"), confirm.get("boot_id")}
    if len(boots) != 1:
        return Verdict(UNCONFIRMED, ("the times are not of one boot",))
    if confirm.get("confirmation_basis") != "same_cgroup_empty":
        return Verdict(UNCONFIRMED, ("U_term needs a same-identity EMPTY observation",))
    if confirm.get("expected_ino") != (confirm.get("obs") or {}).get("ino"):
        return Verdict(UNCONFIRMED, ("the EMPTY observation is not of the recorded cgroup",))
    b_ns = b_ms * NS_PER_MS
    q, j = dispatch - b_ns, start - dispatch
    if j < 0:
        return Verdict(UNCONFIRMED, ("t_kill_start before t_dispatch: broken evidence",))
    big_l = max(0, u_term - start)
    e = uncertainty_ns + NS_PER_MS
    values = {"Q_ns": q, "J_ns": j, "L_ns": big_l, "E_ns": e}
    if q < 0:
        return Verdict(FAIL, ("forced termination began before B",), values)
    total = q + j + big_l + e
    values["total_ns"] = total
    if total > FINAL_BOUND_MS * NS_PER_MS:
        return Verdict(FAIL, ("Q + J + L + E > 1 000 ms",), values)
    return Verdict(PASS, (), values)


# ---------------------------------------------------------------- J2 (D58-02)


def judge_j2(
    events: list[dict[str, Any]], killed_index: int, *, confirm_ms: int = CONFIRM_MS
) -> Verdict:
    """Confirmation latency, from the FIRST attempt of the shutdown episode
    (the KILL_REQUESTED its KILLED names) to the confirming observation. A
    KILLED without a stop request is NOT_APPLICABLE; a reference that cannot
    be established (missing, other boot) is UNCONFIRMED -- never a shorter
    interval. A late valid KILLED still FAILS J2."""
    killed = events[killed_index]
    basis = killed.get("basis") or {}
    if "request" in basis and "request_seq" not in basis:
        return Verdict(NOT_APPLICABLE, ("no stop request in this episode",))
    seq = _int(basis.get("request_seq"))
    if seq is None or not 0 <= seq < killed_index:
        return Verdict(UNCONFIRMED, ("the episode's stop request cannot be found",))
    request = events[seq]
    if request.get("state") != "KILL_REQUESTED" or request.get("receipt_id") != killed.get(
        "receipt_id"
    ):
        return Verdict(UNCONFIRMED, ("the referenced event is not this target's request",))
    reference = _int(((request.get("basis") or {}).get("kill") or {}).get("start_ns"))
    observed = _int((basis.get("obs") or {}).get("end_ns"))
    if reference is None or observed is None:
        return Verdict(UNCONFIRMED, ("the first attempt or the observation time is missing",))
    if (request.get("basis") or {}).get("boot_id") != basis.get("boot_id"):
        return Verdict(UNCONFIRMED, ("the request and the confirmation are not of one boot",))
    latency = observed - reference
    values = {"latency_ns": latency}
    if latency < 0:
        return Verdict(UNCONFIRMED, ("the confirmation precedes its request",), values)
    if latency > confirm_ms * NS_PER_MS:
        return Verdict(FAIL, ("confirmed later than confirm_ms",), values)
    return Verdict(PASS, (), values)


def judge_j3_historical(register: dict[str, Any]) -> Verdict:
    """J3 is for historical E-5 artifacts only (D57 6.5)."""
    if register.get("timing") == TIMING_VERSION:
        return Verdict(NOT_APPLICABLE, ("the new timing is judged by J1 and J2",))
    return Verdict(PASS, ("historical: use the E-5 judge (e5_judge)",))


# ---------------------------------------------------------------- whole workload


def termination_from_trace(
    *,
    window_complete: bool,
    members_at_start: set[int],
    created: set[int],
    exits: dict[int, int],
) -> Verdict:
    """The alternative to a same-identity EMPTY observation (D59 9): process
    exit tracing establishes U_term only when the trace window is complete
    and EVERY member -- those present at the start and every process or
    thread created during the window -- has an exit event."""
    if not window_complete:
        return Verdict(UNCONFIRMED, ("the trace window is not complete",))
    everyone = members_at_start | created
    missing = sorted(everyone - set(exits))
    if not everyone:
        return Verdict(UNCONFIRMED, ("no member is known",))
    if missing:
        return Verdict(UNCONFIRMED, (f"no exit for {len(missing)} member(s)",))
    return Verdict(PASS, (), {"u_term_ns": max(exits[p] for p in everyone)})


def init_or_docker_alone_is_not_enough(source: str) -> Verdict:
    if source in ("init_exit", "docker_finished_at"):
        return Verdict(UNCONFIRMED, (f"{source} alone does not end the whole workload",))
    return Verdict(UNCONFIRMED, (f"unknown source {source!r}",))


# ---------------------------------------------------------------- attribution (D56-03)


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
    """The actor of a removal or move event, or ``actor_unknown``: the TID
    must map to a TGID (``record-tgid``), that TGID must be a known actor
    with the same start time at both ends of the window (no reuse), the
    event's cgroup must be the recorded one, and the window complete."""
    if not window_complete or event_cgroup_id is None or event_cgroup_id != expected_ino:
        return "actor_unknown"
    tgid = tgid_of.get(tid)
    if tgid is None:
        return "actor_unknown"
    for name, start in known_at_start.items():
        end = known_at_end.get(name)
        if start.tgid == tgid and end == start:
            return name
    return "actor_unknown"


# ---------------------------------------------------------------- DQ-8 (D58-06)


_TMPFS = re.compile(r"^tmpfs-full-enospc written_mib=(\d+)$")


def judge_tmpfs_limit(output: str, *, limit_mib: int) -> Verdict:
    """``diag.tmpfs_limit_v2``: PASS only when /tmp was a tmpfs, the probe
    write worked, and the writes stopped with ENOSPC at or below the limit."""
    lines = [line.strip() for line in output.strip().splitlines() if line.strip()]
    if len(lines) != 1:
        return Verdict(UNCONFIRMED, ("expected exactly one result line",))
    found = _TMPFS.match(lines[0])
    if found is None:
        return Verdict(FAIL, (f"not the expected refusal: {lines[0][:80]}",))
    written = int(found.group(1))
    if written > limit_mib:
        return Verdict(FAIL, (f"{written} MiB written over a {limit_mib} MiB limit",))
    return Verdict(PASS, (), {"written_mib": written})


def judge_noexec(output: str) -> Verdict:
    """``diag.tmpfs_noexec_v2``: PASS only when the copy was made and checked
    and the exec was refused with EACCES ("Permission denied")."""
    lines = [line.strip() for line in output.strip().splitlines() if line.strip()]
    if len(lines) != 1:
        return Verdict(UNCONFIRMED, ("expected exactly one result line",))
    if re.fullmatch(r"noexec-eacces rc=\d+", lines[0]):
        return Verdict(PASS)
    return Verdict(FAIL, (f"not a noexec refusal: {lines[0][:80]}",))


# ---------------------------------------------------------------- preflight (D57 11.1, 9)

PREFLIGHT = {
    "PF-01": ("kernel", "tracepoints"),
    "PF-02": ("cgroup2_only", "cgroup_kill", "delegated_subtree"),
    "PF-03": ("systemd_version", "unit_settings", "invocation_id"),
    "PF-04": ("apparmor_enforcing",),
    "PF-05": ("docker_version", "daemon_json", "security_options"),
    "PF-06": ("a1_userns_placement",),
    "PF-07": ("uids", "ds_capabilities", "p1_docker_socket"),
    "PF-08": ("egress_blocked",),
    "PF-09": ("resource_limits", "time_limits"),
    "PF-10": ("evidence_export", "evidence_storage_approval"),
    "PF-11": ("cleanup_procedure",),
    "PF-12": ("non_vm_regression_environment",),
    "PF-13": ("timing_qualification",),
    "PF-14": ("clock_conversion_bound",),
    "PF-15": ("record_fsync_distribution",),
}
REQUIRED_UNIT_SETTINGS = {
    "KillMode": "control-group",
    "KillSignal": "9",
    "TimeoutStopUSec": "2s",
    "Restart": "always",
    "RestartUSec": "1s",  # D57: RestartSec=1 is the primary E-6 configuration
    "WatchdogUSec": "5s",
    "Delegate": "yes",
}


def judge_preflight(facts: dict[str, Any]) -> dict[str, Verdict]:
    """Each PF item PASSES only when every fact it needs is present and
    marked ``ok`` by its collector; a missing fact is UNCONFIRMED. The unit
    settings are compared with the primary configuration (RestartSec=1); the
    historical RestartSec=3 is a separate compatibility case."""
    verdicts: dict[str, Verdict] = {}
    for item, names in PREFLIGHT.items():
        missing = [n for n in names if n not in facts]
        if missing:
            verdicts[item] = Verdict(UNCONFIRMED, (f"missing: {', '.join(missing)}",))
            continue
        bad = [n for n in names if (facts[n] or {}).get("ok") is not True]
        verdicts[item] = Verdict(FAIL, (f"not ok: {', '.join(bad)}",)) if bad else Verdict(PASS)
    settings = (facts.get("unit_settings") or {}).get("values")
    if isinstance(settings, dict):
        wrong = [k for k, v in REQUIRED_UNIT_SETTINGS.items() if settings.get(k) != v]
        if wrong:
            verdicts["PF-03"] = Verdict(FAIL, (f"unit settings differ: {', '.join(wrong)}",))
    return verdicts


# ---------------------------------------------------------------- diagnostic record


def judge_diagnostic(record_path: Path, key: bytes, record_id: str, scope: str) -> Verdict:
    verdict = verify_diagnostic(record_path, key, record_id, scope)
    if verdict.complete:
        return Verdict(PASS, (), {"rows": len(verdict.rows)})
    return Verdict(UNCONFIRMED, verdict.problems)


# ---------------------------------------------------------------- bounded runs


class BoundsError(Exception):
    pass


AUTHORIZATION_ENV = "AGENTCORE_E6_AUTHORIZATION"
DESTRUCTIVE = frozenset({"fault_injection", "resource_exhaustion", "clock_change", "mac_removal"})


@dataclass(frozen=True)
class RunBounds:
    """Every bound a real-environment E-6 case must have before it may run
    (D59 9). Values are fixed by the owner before execution, never here."""

    category: str
    max_operations: int
    max_processes: int
    max_memory_bytes: int
    max_input_bytes: int
    max_duration_s: float
    emergency_stop: str
    cleanup: str
    approval_ref: str


def require_bounds(config: dict[str, Any]) -> RunBounds:
    """Fail closed: every bound present, finite and positive, an emergency
    stop and a clean-up named, and an approval reference; a destructive
    category also needs ``AGENTCORE_E6_AUTHORIZATION`` to name it."""
    names = (
        "category",
        "max_operations",
        "max_processes",
        "max_memory_bytes",
        "max_input_bytes",
        "max_duration_s",
        "emergency_stop",
        "cleanup",
        "approval_ref",
    )
    missing = [n for n in names if n not in config]
    if missing:
        raise BoundsError(f"missing bounds: {', '.join(missing)}")
    for n in ("max_operations", "max_processes", "max_memory_bytes", "max_input_bytes"):
        value = config[n]
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise BoundsError(f"{n} must be a positive integer")
    duration = config["max_duration_s"]
    if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
        raise BoundsError("max_duration_s must be finite and positive")
    for n in ("emergency_stop", "cleanup", "approval_ref", "category"):
        if not isinstance(config[n], str) or not config[n].strip():
            raise BoundsError(f"{n} must be named")
    if config["category"] in DESTRUCTIVE:
        allowed = {c.strip() for c in os.environ.get(AUTHORIZATION_ENV, "").split(",")}
        if config["category"] not in allowed:
            raise BoundsError(f"{config['category']} is not authorized for this run")
    return RunBounds(**{n: config[n] for n in names})


def emergency_stop_is_not_evidence(stopped_by: str) -> Verdict:
    """An emergency intervention or a destroyed VM is never evidence that
    the supervisor met its deadline."""
    if stopped_by in ("harness_emergency_stop", "vm_destroyed"):
        return Verdict(FAIL, (f"stopped by {stopped_by}, not by the supervisor",))
    return Verdict(UNCONFIRMED, ("judge the supervisor's own evidence (J1, J2)",))
