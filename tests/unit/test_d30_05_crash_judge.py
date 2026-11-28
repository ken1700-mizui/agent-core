"""D30-05 (MEDIUM, D31): the cause of a container's stop at the supervisor's
crash is decided from evidence only (``e5_judge.judge_crash``), never from the
closeness of times alone; two signatures or none is ``unknown``.

The two cases are kept apart: A, the supervisor's MAIN process alone exits
abnormally (``systemctl kill --kill-whom=main``) with a container running;
B, an explicit request to the whole unit (``--kill-whom=all``, what D29's test
did: journal "Sending signal SIGKILL to process <pid> ... on client request"
for the container's processes). D29's unit-wide case is used as data here
(the journal lines of run 46190511330's checked artifact).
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
REGISTER = {"_seq": 10, "kind": "register", "at_boot_ms": 150_000, "deadline_boot_ms": 164_000}


def _facts(**override: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "mode": "main",
        "journal": MAIN_ONLY,
        "old_main_pid": OLD_MAIN,
        "container_pid": CONTAINER,
        "events": [REGISTER, {"_seq": 11, "kind": "state", "state": "ATTACHED"}],
        "seq_before_kill": 11,
        "deadline_boot_ms": 164_000,
        "new_instance_start_boot_ms": 167_500,
        "docker": {"Running": False, "ExitCode": 137},
        "finished_boot_ms": 164_300,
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
        {"_seq": 11, "kind": "state", "state": "ATTACHED"},
        {"_seq": 14, "kind": "state", "state": "KILL_REQUESTED", "kill_at_ms": kill_at},
        {"_seq": 15, "kind": "state", "state": "KILLED", "closed_at_ms": closed},
    ]


def test_d29s_case_is_an_explicit_unit_wide_kill_not_a_main_process_crash() -> None:
    unit = j.judge_crash(_facts(mode="unit", journal=D29_UNIT_WIDE))
    assert unit["cause"] == "explicit unit-wide kill request"
    assert unit["kill_was_unit_wide"] is True
    assert unit["kill_was_main_only"] is False
    assert unit["passed"] is True
    # never evidence for case A
    as_main = j.judge_crash(_facts(mode="main", journal=D29_UNIT_WIDE))
    assert as_main["kill_was_main_only"] is False
    assert as_main["passed"] is False


def test_a_systemd_clean_up_of_the_control_group_after_a_main_crash() -> None:
    verdict = j.judge_crash(_facts(journal=[*MAIN_ONLY[:2], CGROUP_KILL, *MAIN_ONLY[2:]]))
    assert verdict["kill_was_main_only"] is True
    assert verdict["cause"] == "systemd control-group kill"
    assert verdict["passed"] is True


def test_the_restarted_supervisor_stops_a_container_that_survived() -> None:
    verdict = j.judge_crash(_facts(events=_ds_stop(168_000, 169_000), finished_boot_ms=168_900))
    assert verdict["cause"] == "restarted supervisor"
    assert verdict["stop_request_after_crash"] == 168_000
    assert verdict["container_within_its_deadline"] is True  # 164 000 + 3 ticks + confirm
    assert verdict["passed"] is True


def test_a_stop_request_written_by_the_old_instance_is_not_the_new_ones() -> None:
    verdict = j.judge_crash(_facts(events=_ds_stop(165_000, 166_000), finished_boot_ms=165_900))
    assert verdict["cause"] == "unknown"  # before the new instance started
    assert verdict["passed"] is False


def test_closeness_of_times_alone_is_unknown() -> None:
    """Stopped 0.06 s after the crash, but no signature in the journal or record."""
    verdict = j.judge_crash(_facts(finished_boot_ms=164_060))
    assert verdict["signatures"] == []
    assert verdict["cause"] == "unknown"
    assert verdict["passed"] is False


def test_two_signatures_are_unknown() -> None:
    verdict = j.judge_crash(
        _facts(
            journal=[*MAIN_ONLY[:2], CGROUP_KILL, *MAIN_ONLY[2:]],
            events=_ds_stop(168_000, 169_000),
            finished_boot_ms=168_900,
        )
    )
    assert len(verdict["signatures"]) == 2
    assert verdict["cause"] == "unknown"


@pytest.mark.parametrize(
    ("override", "failing"),
    [
        ({"finished_boot_ms": 164_000 + 3_000 + 2_000 + 1}, "container_within_its_deadline"),
        ({"docker": {"Running": True}, "finished_boot_ms": None}, "container_stopped"),
        ({"down_status": {"instance_id": "ds-a", "health": "OK"}}, "status_unavailable_while_down"),
        ({"down_new_work": {"reserved": "r-x"}}, "new_work_refused_while_down"),
        (
            {"shown_after": {"MainPID": "3283", "InvocationID": "a", "NRestarts": "1"}},
            "new_instance",
        ),
        (
            {"events": [REGISTER, {**REGISTER, "_seq": 12}], "journal": MAIN_ONLY},
            "deadline_kept",
        ),
    ],
)
def test_each_condition_fails_on_its_own_evidence(override: dict[str, Any], failing: str) -> None:
    facts = _facts(journal=[*MAIN_ONLY[:2], CGROUP_KILL, *MAIN_ONLY[2:]], **{})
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
    verdict = j.judge_crash(_facts(journal=lines, events=_ds_stop(168_000, 169_000)))
    assert verdict["left_over_at_restart"] == [CONTAINER]
