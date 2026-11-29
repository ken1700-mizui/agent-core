"""D30-05 (MEDIUM, D31): the cause of a container's stop at the supervisor's
crash is decided from evidence only (``e5_judge.judge_crash``), never from the
closeness of times alone; two signatures or none is ``unknown``.

The two cases are kept apart: A, the supervisor's MAIN process alone exits
abnormally (``systemctl kill --kill-whom=main``) with a container running;
B, an explicit request to the whole unit (``--kill-whom=all``, what D29's test
did: journal "Sending signal SIGKILL to process <pid> ... on client request"
for the container's processes). D29's unit-wide case is used as data here
(the journal lines of run 46190511330's checked artifact).

D33: every condition is required for a pass (``e5_judge.CRASH_CHECKS``) --
the container ran before the crash; Receipt, container, PID and cgroup
correspond; the exit code matches the cause; the cgroup's state after the stop
is known; the main-process crash and the unit-wide request are told apart;
the original deadline is kept AND enforced by the new instance (its own
closure within the window, not only "no new registration"); a stop by the
supervisor meets the request and confirmation conditions; an unknown cause or
a missing fact fails. Each has a passing and a failing case here.
"""

from __future__ import annotations

from typing import Any

import pytest

from support import e5_judge as j

OLD_MAIN, CONTAINER = 3283, 6916
D29_UNIT_WIDE = [
    "[  164.241191] systemd[1]: agentcore-deadline-supervisor.service: Sent signal SIGKILL to "
    "main process 3283 (python) on client request.",
    "[  164.241403] systemd[1]: agentcore-deadline-supervisor.service: Sending signal SIGKILL to "
    "process 6916 (docker-init) on client request.",
    "[  164.241447] systemd[1]: agentcore-deadline-supervisor.service: Sending signal SIGKILL to "
    "process 6929 (sh) on client request.",
    "[  164.243672] systemd[1]: agentcore-deadline-supervisor.service: Main process exited, "
    "code=killed, status=9/KILL",
    "[  164.244415] systemd[1]: agentcore-deadline-supervisor.service: Failed with result "
    "'signal'.",
    "[  167.326740] systemd[1]: agentcore-deadline-supervisor.service: Scheduled restart job, "
    "restart counter is at 2.",
    "[  167.492557] systemd[1]: Started agentcore-deadline-supervisor.service - Agent Core "
    "Deadline Supervisor (S-R01).",
]
MAIN_ONLY = [D29_UNIT_WIDE[0], *D29_UNIT_WIDE[3:]]
CGROUP_KILL = (
    "[  164.250000] systemd[1]: agentcore-deadline-supervisor.service: Killing process 6916 "
    "(docker-init) with signal SIGKILL."
)
RECEIPT, CID, DS_UID = "rcp_dev01_1", "c" * 64, 995
PARENT = "/system.slice/agentcore-deadline-supervisor.service/sandboxes/r-aa"
REGISTER = {
    "_seq": 10,
    "kind": "register",
    "receipt_id": RECEIPT,
    "container_id": CID,
    "target": "r-aa",
    "at_boot_ms": 150_000,
    "deadline_boot_ms": 164_000,
}
ATTACHED = {"_seq": 11, "kind": "state", "state": "ATTACHED"}
CLOSED = {"_seq": 13, "kind": "state", "state": "EXPIRED_UNSEEN", "closed_at_ms": 164_300}


def _facts(**override: Any) -> dict[str, Any]:
    """A main-process crash at boot 151 000 ms: systemd cleans the cgroup up at
    once (``CGROUP_KILL``), the new instance starts at 154 500 and closes the
    registration at its deadline (164 000) by its own EXPIRED_UNSEEN."""
    facts: dict[str, Any] = {
        "mode": "main",
        "journal": [*MAIN_ONLY[:2], CGROUP_KILL, *MAIN_ONLY[2:]],
        "old_main_pid": OLD_MAIN,
        "container_pid": CONTAINER,
        "probe": {"receipt": RECEIPT, "container": CID, "pid": CONTAINER, "cgroup_parent": PARENT},
        "running_before": True,
        "docker_before": {"Running": True, "Pid": CONTAINER},
        "cgroup_before": {
            "exists": True,
            "owner_uid": DS_UID,
            "populated": True,
            "container_process_cgroup": f"0::{PARENT}/{CID}",
        },
        "cgroup_after": {"exists": False, "owner_uid": None, "populated": None},
        "ds_uid": DS_UID,
        "events": [REGISTER, ATTACHED, CLOSED],
        "seq_before_kill": 11,
        "deadline_before_ms": 164_000,
        "new_instance_start_boot_ms": 154_500,
        "docker": {"Running": False, "ExitCode": 137, "OOMKilled": False},
        "finished_boot_ms": 151_100,
        "down_status": {"unavailable": "FileNotFoundError"},
        "down_new_work": {"refused": "unavailable"},
        "before": {"instance_id": "ds-a", "health": "OK"},
        "after": {"instance_id": "ds-b", "health": "OK"},
        "shown_before": {"MainPID": "3283", "InvocationID": "a", "NRestarts": "1"},
        "shown_after": {"MainPID": "7000", "InvocationID": "b", "NRestarts": "2"},
    }
    facts.update(override)
    return facts


def _ds_stop(kill_at: int, closed: int) -> list[dict[str, Any]]:
    return [
        REGISTER,
        ATTACHED,
        {"_seq": 14, "kind": "state", "state": "KILL_REQUESTED", "kill_at_ms": kill_at},
        {"_seq": 15, "kind": "state", "state": "KILLED", "closed_at_ms": closed},
    ]


def _survived(kill_at: int = 164_400, closed: int = 165_400, **override: Any) -> dict[str, Any]:
    """The container survived the crash; the restarted supervisor stops it."""
    return _facts(
        journal=MAIN_ONLY,
        events=_ds_stop(kill_at, closed),
        finished_boot_ms=closed - 100,
        **override,
    )


def test_d29s_case_is_an_explicit_unit_wide_kill_not_a_main_process_crash() -> None:
    unit = j.judge_crash(_facts(mode="unit", journal=D29_UNIT_WIDE))
    assert unit["failed_checks"] == [], unit
    assert unit["cause"] == "explicit unit-wide kill request"
    assert unit["kill_was_unit_wide"] is True
    assert unit["kill_was_main_only"] is False
    assert unit["passed"] is True
    # never evidence for case A
    as_main = j.judge_crash(_facts(mode="main", journal=D29_UNIT_WIDE))
    assert as_main["kill_was_main_only"] is False
    assert as_main["passed"] is False


def test_a_systemd_clean_up_of_the_control_group_after_a_main_crash() -> None:
    verdict = j.judge_crash(_facts())
    assert verdict["kill_was_main_only"] is True
    assert verdict["cause"] == "systemd control-group kill"
    assert verdict["passed"] is True


def test_the_restarted_supervisor_stops_a_container_that_survived() -> None:
    verdict = j.judge_crash(_survived())
    assert verdict["cause"] == "restarted supervisor"
    assert verdict["stop_request_after_crash"] == 164_400
    assert verdict["container_within_its_deadline"] is True  # 164 000 + 3 ticks + confirm
    assert verdict["failed_checks"] == [], verdict
    assert verdict["passed"] is True


def test_a_stop_request_written_by_the_old_instance_is_not_the_new_ones() -> None:
    verdict = j.judge_crash(_survived(kill_at=152_000, closed=153_000))
    assert verdict["cause"] == "unknown"  # before the new instance started (154 500)
    assert verdict["passed"] is False


def test_closeness_of_times_alone_is_unknown() -> None:
    """Stopped 0.06 s after the crash, but no signature in the journal or record."""
    verdict = j.judge_crash(_facts(journal=MAIN_ONLY, finished_boot_ms=151_060))
    assert verdict["signatures"] == []
    assert verdict["cause"] == "unknown"
    assert verdict["passed"] is False


def test_two_signatures_are_unknown() -> None:
    verdict = j.judge_crash(_facts(events=_ds_stop(164_400, 165_400), finished_boot_ms=165_300))
    assert len(verdict["signatures"]) == 2
    assert verdict["cause"] == "unknown"


@pytest.mark.parametrize(
    ("override", "failing"),
    [
        ({"finished_boot_ms": 164_000 + 3_000 + 2_000 + 1}, "container_within_its_deadline"),
        ({"finished_boot_ms": 164_000 + 90_000}, "container_within_its_deadline"),
        ({"docker": {"Running": True}, "finished_boot_ms": None}, "container_stopped"),
        ({"down_status": {"instance_id": "ds-a", "health": "OK"}}, "status_unavailable_while_down"),
        ({"down_new_work": {"reserved": "r-x"}}, "new_work_refused_while_down"),
        (
            {"shown_after": {"MainPID": "3283", "InvocationID": "a", "NRestarts": "1"}},
            "new_instance",
        ),
        (
            {"events": [REGISTER, ATTACHED, {**REGISTER, "_seq": 12}, CLOSED]},
            "deadline_kept",
        ),
    ],
)
def test_each_condition_fails_on_its_own_evidence(override: dict[str, Any], failing: str) -> None:
    facts = _facts()
    assert j.judge_crash(facts)["passed"] is True  # the base case passes
    facts.update(override)
    verdict = j.judge_crash(facts)
    assert verdict[failing] is False, verdict
    assert verdict["passed"] is False


def test_left_over_processes_at_the_restart_are_reported() -> None:
    lines = [
        *MAIN_ONLY,
        "[  167.400000] systemd[1]: agentcore-deadline-supervisor.service: Found left-over "
        "process 6916 (docker-init) in control group while starting unit. Ignoring.",
    ]
    verdict = j.judge_crash(_facts(journal=lines, events=_ds_stop(164_400, 165_400)))
    assert verdict["left_over_at_restart"] == [CONTAINER]


# ---------------------------------------------------------------- D33: each condition is required


@pytest.mark.parametrize(
    "override",
    [
        {"running_before": False},
        {"docker_before": {"Running": False, "Pid": CONTAINER}},
        {"cgroup_before": {"exists": True, "owner_uid": DS_UID, "populated": False}},
        {"cgroup_before": {}},  # not collected
    ],
)
def test_the_container_must_have_run_before_the_crash(override: dict[str, Any]) -> None:
    assert j.judge_crash(_facts())["ran_before_the_crash"] is True
    verdict = j.judge_crash(_facts(**override))
    assert verdict["ran_before_the_crash"] is False
    assert verdict["passed"] is False


@pytest.mark.parametrize(
    "change",
    [
        "register container",
        "register receipt",
        "probe pid",
        "docker pid",
        "process cgroup",
        "parent owner",
        "target",
    ],
)
def test_receipt_container_pid_and_cgroup_must_correspond(change: str) -> None:
    facts = _facts()
    assert j.judge_crash(facts)["receipt_container_pid_cgroup_correspond"] is True
    if change == "register container":
        facts["events"] = [{**REGISTER, "container_id": "d" * 64}, ATTACHED, CLOSED]
    elif change == "register receipt":
        facts["probe"] = {**facts["probe"], "receipt": "rcp_dev01_other"}
    elif change == "probe pid":
        facts["probe"] = {**facts["probe"], "pid": 1}
    elif change == "docker pid":
        facts["docker_before"] = {"Running": True, "Pid": 1}
    elif change == "process cgroup":
        facts["cgroup_before"] = {
            **facts["cgroup_before"],
            "container_process_cgroup": f"0::/elsewhere/{CID}",
        }
    elif change == "parent owner":
        facts["cgroup_before"] = {**facts["cgroup_before"], "owner_uid": 0}
    else:
        facts["events"] = [{**REGISTER, "target": "r-bb"}, ATTACHED, CLOSED]
    verdict = j.judge_crash(facts)
    assert verdict["receipt_container_pid_cgroup_correspond"] is False
    assert verdict["passed"] is False


@pytest.mark.parametrize(
    "docker",
    [
        {"Running": False, "ExitCode": 0, "OOMKilled": False},
        {"Running": False, "ExitCode": 143, "OOMKilled": False},  # SIGTERM: not a known cause
        {"Running": False, "ExitCode": 137, "OOMKilled": True},
        {"Running": False},  # no exit code
    ],
)
def test_the_exit_code_must_match_the_cause(docker: dict[str, Any]) -> None:
    assert j.judge_crash(_facts())["exit_code_matches_the_cause"] is True
    verdict = j.judge_crash(_facts(docker=docker))
    assert verdict["exit_code_matches_the_cause"] is False
    assert verdict["passed"] is False


@pytest.mark.parametrize(
    ("after", "known"),
    [
        ({"exists": False}, True),
        ({"exists": True, "populated": False}, True),
        ({"exists": True, "populated": True}, False),  # a process is still there
        ({"exists": True, "populated": None}, False),  # not read
        (None, False),  # not collected
    ],
)
def test_the_cgroup_after_the_stop_must_be_known(after: Any, known: bool) -> None:
    verdict = j.judge_crash(_facts(cgroup_after=after))
    assert verdict["cgroup_known_after_the_stop"] is known
    assert verdict["passed"] is known


def test_a_unit_wide_case_needs_the_signals_to_other_processes() -> None:
    assert j.judge_crash(_facts(mode="unit", journal=D29_UNIT_WIDE))["passed"] is True
    main_only = j.judge_crash(_facts(mode="unit"))  # only the main process was signalled
    assert main_only["kill_was_unit_wide"] is False
    assert main_only["passed"] is False


@pytest.mark.parametrize(
    ("events", "failing"),
    [
        ([REGISTER, ATTACHED], "deadline_enforced_after_the_restart"),  # no closure at all
        (
            [REGISTER, ATTACHED, {**CLOSED, "closed_at_ms": 153_000}],  # before the new instance
            "deadline_enforced_after_the_restart",
        ),
        (
            [REGISTER, ATTACHED, {**CLOSED, "closed_at_ms": 163_999}],  # before the deadline
            "deadline_enforced_after_the_restart",
        ),
        (
            [REGISTER, ATTACHED, {**CLOSED, "closed_at_ms": 164_000 + 3_001}],  # too late
            "deadline_enforced_after_the_restart",
        ),
        ([{**REGISTER, "deadline_boot_ms": 200_000}, ATTACHED, CLOSED], "deadline_kept"),
    ],
)
def test_the_original_deadline_must_be_kept_and_enforced_by_the_new_instance(
    events: list[dict[str, Any]], failing: str
) -> None:
    verdict = j.judge_crash(_facts(events=events))
    assert verdict[failing] is False, verdict
    assert verdict["passed"] is False


@pytest.mark.parametrize(
    ("kill_at", "closed", "extra"),
    [
        (164_400, 164_400 + 2_001, None),  # confirmed later than confirm_ms
        (164_000 + 3_001, 164_000 + 3_500, None),  # requested outside the deadline window
        (164_400, 165_400, {"_seq": 16, "kind": "state", "state": "KILL_UNCONFIRMED"}),
    ],
)
def test_a_stop_by_the_supervisor_must_meet_its_conditions(
    kill_at: int, closed: int, extra: dict[str, Any] | None
) -> None:
    facts = _survived(kill_at=kill_at, closed=closed)
    if extra is not None:
        facts["events"] = [*facts["events"], extra]
    verdict = j.judge_crash(facts)
    assert verdict["supervisor_stop_within_its_conditions"] is False, verdict
    assert verdict["passed"] is False


def test_the_predicted_main_crash_gap_fails() -> None:
    """D33 (found locally, not yet on a conforming host): systemd's unlogged
    SIGTERM at the main process's exit ends the in-container ``timeout`` but
    not a program that ignores it, and the restart waits for the cgroup (up to
    TimeoutStopSec, 90 s). No signature; stopped long after the deadline."""
    late = 151_000 + 90_000
    verdict = j.judge_crash(
        _facts(
            journal=[
                *MAIN_ONLY[:2],
                CGROUP_KILL.replace("164.250000", "241.000000"),
                *MAIN_ONLY[2:],
            ],
            new_instance_start_boot_ms=late + 3_200,
            events=[REGISTER, ATTACHED, {**CLOSED, "closed_at_ms": late + 4_000}],
            finished_boot_ms=late,
        )
    )
    assert verdict["container_within_its_deadline"] is False
    assert verdict["deadline_enforced_after_the_restart"] is False
    assert verdict["passed"] is False
