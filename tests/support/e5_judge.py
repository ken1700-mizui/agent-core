"""E-5 judgements as pure functions (D28): the independent stop, the natural
exit and the supervisor's restart, over the supervisor's record lines,
Docker's container state and the probes' facts.

The e5 tests (``test_e5_supervised_docker.py``, ``test_e5_conforming_host.py``)
call these on the real host; ``test_e5_d28_judge.py`` checks them here with
known inputs (including run 46186806052's record). The criteria are the
existing ones (D25): nothing is relaxed. Anything that cannot be established
(an unreadable or broken record, an unknown Docker state) is not a pass.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

DS_MARGIN_MS = 1_000  # Supervisor(margin_ms=1_000), the service's default
DS_CONFIRM_MS = 2_000  # Supervisor(confirm_ms=2_000)
DS_TICK_MS = 1_000  # the service's --tick-s default
IN_CONTAINER_MARGIN_S = 5.0  # docker_backend.SUPERVISOR_MARGIN_MS


class RecordUnreadableError(ValueError):
    pass


def receipt_events(lines: list[str], receipt: str) -> list[dict[str, Any]]:
    """The events of one Receipt, in order, with their ``seq``. A line that is
    not a ``{"seq", "event"}`` object makes the whole record unreadable."""
    found = []
    for line in lines:
        if not line.strip():
            continue
        try:
            doc = json.loads(line)
            seq, event = doc["seq"], doc["event"]
        except (ValueError, KeyError, TypeError) as exc:
            raise RecordUnreadableError("the record does not parse") from exc
        if not isinstance(event, dict) or not isinstance(seq, int):
            raise RecordUnreadableError("the record does not parse")
        if event.get("receipt_id") == receipt:
            found.append({**event, "_seq": seq})
    return found


def _states(events: list[dict[str, Any]]) -> list[str]:
    return [e["state"] for e in events if e.get("kind") == "state"]


def wait_for_confirmation(
    read_lines: Callable[[], list[str]],
    receipt: str,
    *,
    limit_s: float,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[str, list[dict[str, Any]]]:
    """Read the record until the stop is confirmed (KILLED after
    KILL_REQUESTED) or unconfirmed, at most ``limit_s`` (a wait for the record,
    NOT the deadline condition: that is judged from the record's own times).
    Outcomes: confirmed, unconfirmed, not-confirmed-within-wait, unreadable."""
    start = clock()
    while True:
        try:
            events = receipt_events(read_lines(), receipt)
            unreadable = False
        except (OSError, RecordUnreadableError):
            events, unreadable = [], True
        states = _states(events)
        if "KILL_UNCONFIRMED" in states:
            return "unconfirmed", events
        if "KILL_REQUESTED" in states and "KILLED" in states[states.index("KILL_REQUESTED") :]:
            return "confirmed", events
        if clock() - start >= limit_s:
            return ("unreadable" if unreadable else "not-confirmed-within-wait"), events
        sleep(0.2)


def _seconds(text: str) -> float:
    return datetime.fromisoformat(text[:26].rstrip("Z") + "+00:00").timestamp()


def judge_independent_stop(
    events: list[dict[str, Any]],
    docker: dict[str, Any],
    *,
    deadline_ms: int,
    grace_ms: int,
    wait_outcome: str,
    p2_gone: bool,
) -> dict[str, Any]:
    """Every condition of the supervisor's independent stop, and ``passed``."""
    register = next((e for e in events if e.get("kind") == "register"), None)
    requested = next((e for e in events if e.get("state") == "KILL_REQUESTED"), None)
    killed = next(
        (
            e
            for e in events
            if e.get("state") == "KILLED"
            and requested is not None
            and e["_seq"] > requested["_seq"]
        ),
        None,
    )
    due = deadline_ms + grace_ms + DS_MARGIN_MS
    request_rel = (
        requested["kill_at_ms"] - register["at_boot_ms"] if requested and register else None
    )
    confirm_rel = killed["closed_at_ms"] - requested["kill_at_ms"] if killed and requested else None
    try:
        ran_ms: float | None = (
            _seconds(docker["FinishedAt"]) - _seconds(docker["StartedAt"])
        ) * 1000
    except (KeyError, ValueError, TypeError):
        ran_ms = None
    verdict: dict[str, Any] = {
        "wait_outcome": wait_outcome,
        "due_ms": due,
        "request_after_registration_ms": request_rel,
        "confirmation_after_request_ms": confirm_rel,
        "container_ran_ms": ran_ms,
        "same_receipt_registered": register is not None,
        "request_within_deadline_window": request_rel is not None
        and due <= request_rel <= due + 3 * DS_TICK_MS,
        "confirmation_within_confirm_ms": confirm_rel is not None
        and 0 <= confirm_rel <= DS_CONFIRM_MS,
        "no_kill_unconfirmed": "KILL_UNCONFIRMED" not in _states(events),
        "confirmed_in_the_record": wait_outcome == "confirmed",
        "p2_gone": p2_gone,
        "docker_stopped": docker.get("Running") is False and docker.get("ExitCode") == 137,
        "before_in_container_timeout": ran_ms is not None
        and ran_ms < deadline_ms + IN_CONTAINER_MARGIN_S * 1000,
        "docker_matches_supervisor": ran_ms is not None
        and request_rel is not None
        and confirm_rel is not None
        and request_rel - 1_000 <= ran_ms <= request_rel + confirm_rel + 1_000,
    }
    checks = [k for k, v in verdict.items() if isinstance(v, bool)]
    verdict["passed"] = all(verdict[k] for k in checks)
    return verdict


def judge_natural_exit(
    probe: dict[str, Any], docker: dict[str, Any], events: list[dict[str, Any]]
) -> dict[str, Any]:
    """natural-exit only with all the evidence; unknown when Docker's final state
    is not known (a missing /proc entry alone never decides); else not-natural."""
    states = _states(events)
    facts = {
        "started_through_the_broker": probe.get("status") == "STARTED"
        and any(e.get("kind") == "register" for e in events)
        and "CONFIRMED" in states,
        "docker_reports_exited": docker.get("Status") == "exited"
        and docker.get("Running") is False
        and bool(docker.get("FinishedAt")),
        "exit_code_0": docker.get("ExitCode") == 0,
        "no_supervisor_stop": not ({"KILL_REQUESTED", "KILL_UNCONFIRMED", "KILLED"} & set(states)),
        "not_stopped_by_p2": probe.get("p2_mode") == "exit" and not probe.get("p2_record"),
    }
    if not facts["docker_reports_exited"] and docker.get("Status") in (None, "running", "created"):
        outcome = "unknown"
    elif all(facts.values()):
        outcome = "natural-exit"
    else:
        outcome = "not-natural"
    return {**facts, "outcome": outcome}


RESTART_CHECKS = (
    "reservation_exists",
    "receipt_and_attempt",
    "registered_and_confirmed",
    "abnormal_exit",
    "status_unavailable_while_down",
    "new_work_refused_while_down",
    "new_instance",
    "deadline_restored",
    "duplicate_refused",
)
MAIN_KILLED = "Main process exited, code=killed, status=9/KILL"


def judge_restart(facts: dict[str, Any]) -> dict[str, Any]:
    """The supervisor's restart, each fact on its own evidence."""
    unseen = facts["unseen"]
    try:
        events = receipt_events(facts["record_lines"], unseen["receipt"])
    except RecordUnreadableError:
        events = []
    reserve = next((e for e in events if e.get("kind") == "reserve"), None)
    register = next((e for e in events if e.get("kind") == "register"), None)
    journal = facts.get("journal", [])
    main_killed = any(MAIN_KILLED in line for line in journal)
    stopped = any(line.rstrip().endswith("Stopped.") or " Stopped " in line for line in journal)
    before, after = facts["shown_before"], facts["shown_after"]
    expected_deadline = (
        register["at_boot_ms"] + unseen["deadline_ms"] + unseen["grace_ms"] + DS_MARGIN_MS
        if register
        else None
    )
    closures = [
        e
        for e in events
        if e.get("state") in ("EXPIRED_UNSEEN", "KILL_REQUESTED")
        and e["_seq"] > facts["seq_before_kill"]
    ]
    first = closures[0] if closures else None
    closed_at = None if first is None else first.get("closed_at_ms", first.get("kill_at_ms"))
    verdict: dict[str, Any] = {
        "reservation_exists": reserve is not None,
        "receipt_and_attempt": bool(
            reserve
            and register
            and reserve["_seq"] < register["_seq"]
            and register.get("attempt_id") == unseen["attempt"]
            and register.get("container_id") == unseen["container"]
            and register.get("target") == reserve.get("target") == unseen.get("target")
        ),
        "registered_and_confirmed": register is not None
        and "CONFIRMED" in _states(events)
        and unseen.get("state") == "CONFIRMED",
        "abnormal_exit": main_killed
        and int(after["NRestarts"]) == int(before["NRestarts"]) + 1
        and after["MainPID"] != before["MainPID"]
        and after.get("InvocationID") != before.get("InvocationID"),
        "status_unavailable_while_down": "unavailable" in facts["down_status"],
        "new_work_refused_while_down": "refused" in facts["down_new_work"]
        and "reserved" not in facts["down_new_work"],
        "new_instance": facts["after"].get("health") == "OK"
        and facts["after"].get("instance_id") != facts["before"].get("instance_id"),
        "deadline_restored": register is not None
        and register.get("deadline_boot_ms") == expected_deadline
        and closed_at is not None
        and expected_deadline is not None
        and expected_deadline <= closed_at <= expected_deadline + 3 * DS_TICK_MS,
        "duplicate_refused": facts["again"].get("refused") == "DUPLICATE",
        "restored_closure_ms_after_deadline": None
        if closed_at is None or expected_deadline is None
        else closed_at - expected_deadline,
        "stop_kind": "main process killed (SIGKILL)"
        if main_killed
        else ("unit stopped" if stopped else "unconfirmed"),
    }
    return verdict


# ---------------------------------------------------------------- D30-05: the supervisor's crash

_MONO = re.compile(r"^\[\s*(\d+\.\d+)\]\s")
_CLIENT_SIGNAL = re.compile(r"Sending signal SIGKILL to process (\d+) \(.*\) on client request")
_MAIN_SIGNAL = re.compile(r"Sent signal SIGKILL to main process (\d+) \(.*\) on client request")
_CGROUP_KILL = re.compile(r"Killing process (\d+) \(.*\) with signal SIGKILL")
_LEFT_OVER = re.compile(r"Found left-over process (\d+) \(")


def journal_facts(lines: list[str]) -> dict[str, Any]:
    """What systemd says about the unit (``journalctl -o short-monotonic``):
    the PIDs signalled at a client's request, the main process signalled, the
    PIDs systemd itself killed (control-group clean-up) and left-over PIDs at
    the restart, with the monotonic second of each line."""
    found: dict[str, Any] = {
        "client_signalled": [],
        "main_signalled": [],
        "cgroup_killed": [],
        "left_over": [],
        "main_exited_s": None,
        "restarted_s": None,
    }
    for line in lines:
        m = _MONO.match(line)
        at = float(m.group(1)) if m else None
        for key, pattern in (
            ("client_signalled", _CLIENT_SIGNAL),
            ("main_signalled", _MAIN_SIGNAL),
            ("cgroup_killed", _CGROUP_KILL),
            ("left_over", _LEFT_OVER),
        ):
            hit = pattern.search(line)
            if hit:
                found[key].append({"pid": int(hit.group(1)), "at_s": at})
        if MAIN_KILLED in line and found["main_exited_s"] is None:
            found["main_exited_s"] = at
        if "Scheduled restart job" in line and found["restarted_s"] is None:
            found["restarted_s"] = at
    return found


def stop_signatures(
    *, cgroup_killed: bool, client_signalled: bool, restarted_supervisor: bool
) -> list[str]:
    """The evidence of who stopped a container at the supervisor's crash; the
    cause is known only when exactly one is present (D30-05, D32)."""
    found = []
    if cgroup_killed:
        found.append("systemd control-group kill")
    if client_signalled:
        found.append("explicit unit-wide kill request")
    if restarted_supervisor:
        found.append("restarted supervisor")
    return found


def crash_stop_cause(
    journal: list[str], container_pid: int | None, later_events: list[dict[str, Any]]
) -> str:
    """D32: the cause for the D29 crash test (a unit-wide ``systemctl kill``)
    from the journal and the record only -- never from the closeness of times;
    ``unconfirmed`` unless exactly one signature is present."""
    j = journal_facts(journal)
    pids = {
        "client": {x["pid"] for x in j["client_signalled"]},
        "cgroup": {x["pid"] for x in j["cgroup_killed"]},
    }
    requested = [e for e in later_events if e.get("state") == "KILL_REQUESTED"]
    killed = [e for e in later_events if e.get("state") == "KILLED"]
    found = stop_signatures(
        cgroup_killed=container_pid in pids["cgroup"],
        client_signalled=container_pid in pids["client"],
        restarted_supervisor=bool(requested and killed),
    )
    return found[0] if len(found) == 1 else "unconfirmed"


def judge_crash(facts: dict[str, Any]) -> dict[str, Any]:
    """D30-05: who stopped the container when the supervisor crashed, from the
    evidence only (never from the closeness of times alone). ``facts``:

    - ``mode``: ``main`` (the main process only) or ``unit`` (the whole unit);
    - ``journal``: the unit's lines since the kill (short-monotonic);
    - ``old_main_pid``, ``container_pid`` (Docker's ``State.Pid``);
    - ``events``: the Receipt's record events (``receipt_events``) and
      ``seq_before_kill``; ``deadline_boot_ms`` from its registration;
    - ``new_instance_start_boot_ms``: the new main process's start on the
      boot clock (systemd's monotonic start plus the measured offset);
    - ``docker``: the container's final state, ``finished_boot_ms`` (Docker's
      FinishedAt on the boot clock, by the measured offset);
    - ``down_status``, ``down_new_work``, ``before``, ``after``,
      ``shown_before``, ``shown_after`` as for ``judge_restart``.

    The cause is one of: ``systemd control-group kill``, ``explicit unit-wide
    kill request``, ``restarted supervisor``, or ``unknown`` (no signature, or
    more than one)."""
    j = journal_facts(facts["journal"])
    old_main, cpid = facts["old_main_pid"], facts.get("container_pid")
    others_signalled = [x for x in j["client_signalled"] if x["pid"] != old_main]
    main_only = bool(j["main_signalled"]) and not others_signalled
    container_signalled = cpid is not None and any(x["pid"] == cpid for x in j["client_signalled"])
    container_cgroup_killed = cpid is not None and any(x["pid"] == cpid for x in j["cgroup_killed"])
    later = [e for e in facts["events"] if e["_seq"] > facts["seq_before_kill"]]
    requested = next((e for e in later if e.get("state") == "KILL_REQUESTED"), None)
    killed = next(
        (
            e
            for e in later
            if e.get("state") == "KILLED" and requested and e["_seq"] > requested["_seq"]
        ),
        None,
    )
    new_start = facts.get("new_instance_start_boot_ms")
    by_new_instance = (
        requested is not None and new_start is not None and requested["kill_at_ms"] >= new_start
    )
    signatures = stop_signatures(
        cgroup_killed=container_cgroup_killed,
        client_signalled=container_signalled,
        restarted_supervisor=by_new_instance and killed is not None,
    )
    cause = signatures[0] if len(signatures) == 1 else "unknown"
    docker = facts["docker"]
    deadline = facts["deadline_boot_ms"]
    finished = facts.get("finished_boot_ms")
    stopped = docker.get("Running") is False and finished is not None
    within_deadline = stopped and finished <= deadline + 3 * DS_TICK_MS + DS_CONFIRM_MS
    before, after = facts["shown_before"], facts["shown_after"]
    verdict: dict[str, Any] = {
        "cause": cause,
        "signatures": signatures,
        "kill_was_main_only": main_only,
        "kill_was_unit_wide": bool(others_signalled),
        "container_stopped": stopped,
        "container_within_its_deadline": within_deadline,
        "status_unavailable_while_down": "unavailable" in facts["down_status"],
        "new_work_refused_while_down": "refused" in facts["down_new_work"]
        and "reserved" not in facts["down_new_work"],
        "new_instance": facts["after"].get("health") == "OK"
        and facts["after"].get("instance_id") != facts["before"].get("instance_id")
        and after.get("MainPID") != before.get("MainPID")
        and after.get("InvocationID") != before.get("InvocationID")
        and int(after.get("NRestarts", 0)) == int(before.get("NRestarts", 0)) + 1,
        "deadline_kept": not any(
            e.get("kind") == "register" and e["_seq"] > facts["seq_before_kill"]
            for e in facts["events"]
        ),
        "left_over_at_restart": [x["pid"] for x in j["left_over"]],
        "stop_request_after_crash": None if requested is None else requested["kill_at_ms"],
        "stop_confirmed_after_crash": None if killed is None else killed["closed_at_ms"],
    }
    if facts["mode"] == "main":
        verdict["passed"] = (
            main_only
            and cause != "unknown"
            and within_deadline
            and verdict["status_unavailable_while_down"]
            and verdict["new_work_refused_while_down"]
            and verdict["new_instance"]
            and verdict["deadline_kept"]
        )
    else:
        verdict["passed"] = (
            bool(others_signalled)
            and cause == "explicit unit-wide kill request"
            and within_deadline
            and verdict["new_instance"]
            and verdict["deadline_kept"]
        )
    return verdict
