"""D28: the E-5 judgements of the independent stop, the natural exit and the
supervisor's restart, as pure functions over the record, Docker's state and
the probes' facts (``support.e5_judge``). Ordinary tests: nothing here needs a
conforming host; the e5 tests call the same functions on the real host.

The run 46186806052 failure is reproduced: the record read right after Docker
showed the stop had KILL_REQUESTED but not yet KILLED. Waiting (bounded) for
the confirmation fixes that; a confirmation later than ``confirm_ms`` after the
request, a KILL_UNCONFIRMED, an unreadable or broken record, or another
Receipt's events still fail. The wait limit is not the deadline condition.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from support import e5_judge as j

R = "rcp_dev01_01a223dc0ffcfa9fc56c25f3e1846ba8"
OTHER = "rcp_dev01_01a223dc0ffcfa9fc56c25f3e1846bb9"


def _line(seq: int, **event: Any) -> str:
    return json.dumps({"seq": seq, "event": {"receipt_id": R, **event}})


BEFORE_CONFIRM = [  # what the test read in run 46186806052
    _line(5, kind="reserve", at_boot_ms=137_870, target="r-1"),
    _line(6, kind="register", at_boot_ms=137_877, deadline_boot_ms=142_877, target="r-1"),
    _line(7, kind="state", state="CONFIRMED", confirmed_at_ms=137_879),
    _line(8, kind="state", state="ATTACHED"),
    _line(9, kind="state", state="KILL_REQUESTED", kill_at_ms=143_516, written=True),
]
CONFIRMED = [*BEFORE_CONFIRM, _line(17, kind="state", state="KILLED", closed_at_ms=144_518)]
DOCKER = {  # run 46186806052
    "Running": False,
    "Status": "exited",
    "ExitCode": 137,
    "StartedAt": "2026-11-28T20:32:34.317446553Z",
    "FinishedAt": "2026-11-28T20:32:39.951793096Z",
}


class Reads:
    """The record as seen by successive reads (the confirmation comes later)."""

    def __init__(self, *views: list[str] | Exception) -> None:
        self.views = list(views)

    def __call__(self) -> list[str]:
        view = self.views.pop(0) if len(self.views) > 1 else self.views[0]
        if isinstance(view, Exception):
            raise view
        return view


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def _wait(reads: Reads, limit_s: float = 5.0) -> tuple[str, list[dict[str, Any]]]:
    clock = Clock()
    return j.wait_for_confirmation(reads, R, limit_s=limit_s, clock=clock.now, sleep=clock.sleep)


def _judge(outcome: str, events: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    return j.judge_independent_stop(
        events,
        kw.pop("docker", DOCKER),
        deadline_ms=3_000,
        grace_ms=1_000,
        wait_outcome=outcome,
        p2_gone=kw.pop("p2_gone", True),
    )


# ---------------------------------------------------------------- the independent stop


def test_an_early_read_then_the_confirmation_passes_after_a_bounded_wait() -> None:
    outcome, events = _wait(Reads(BEFORE_CONFIRM, BEFORE_CONFIRM, CONFIRMED))
    assert outcome == "confirmed"
    verdict = _judge(outcome, events)
    assert verdict["passed"], verdict
    assert verdict["request_after_registration_ms"] == 5_639
    assert verdict["confirmation_after_request_ms"] == 1_002


def test_without_waiting_the_same_record_is_not_a_pass() -> None:
    events = j.receipt_events(BEFORE_CONFIRM, R)
    verdict = _judge("not-confirmed-within-wait", events)
    assert not verdict["passed"]
    assert verdict["confirmation_within_confirm_ms"] is False


def test_a_confirmation_later_than_confirm_ms_fails_even_when_it_is_seen() -> None:
    late = [*BEFORE_CONFIRM, _line(17, kind="state", state="KILLED", closed_at_ms=145_517)]
    outcome, events = _wait(Reads(late))
    assert outcome == "confirmed"  # it was seen...
    verdict = _judge(outcome, events)
    assert verdict["confirmation_after_request_ms"] == 2_001
    assert not verdict["confirmation_within_confirm_ms"]  # ...but too late: not a pass
    assert not verdict["passed"]


def test_no_confirmation_within_the_wait_is_not_a_pass() -> None:
    outcome, events = _wait(Reads(BEFORE_CONFIRM), limit_s=2.0)
    assert outcome == "not-confirmed-within-wait"
    assert not _judge(outcome, events)["passed"]


def test_an_unconfirmed_kill_fails_at_once() -> None:
    unconfirmed = [*BEFORE_CONFIRM, _line(10, kind="state", state="KILL_UNCONFIRMED")]
    outcome, events = _wait(Reads(unconfirmed))
    assert outcome == "unconfirmed"
    verdict = _judge(outcome, events)
    assert not verdict["no_kill_unconfirmed"]
    assert not verdict["passed"]


@pytest.mark.parametrize(
    "broken",
    [
        OSError("cannot read"),
        ["not json"],
        [json.dumps({"seq": 1})],  # no event
    ],
)
def test_an_unreadable_or_broken_record_is_not_a_pass(broken: list[str] | Exception) -> None:
    outcome, events = _wait(Reads(broken), limit_s=1.0)
    assert outcome == "unreadable"
    assert events == []
    assert not _judge(outcome, events)["passed"]


def test_another_receipts_events_never_count() -> None:
    others = [line.replace(R, OTHER) for line in CONFIRMED]
    outcome, events = _wait(Reads(others), limit_s=1.0)
    assert outcome == "not-confirmed-within-wait"
    assert events == []
    assert not _judge(outcome, events)["passed"]


@pytest.mark.parametrize(
    ("docker", "p2_gone", "failing"),
    [
        ({**DOCKER, "Running": True}, True, "docker_stopped"),
        ({**DOCKER, "ExitCode": 0}, True, "docker_stopped"),
        (
            {**DOCKER, "FinishedAt": "2026-11-28T20:32:42.400000000Z"},
            True,
            "before_in_container_timeout",
        ),
        (
            {**DOCKER, "FinishedAt": "2026-11-28T20:32:36.000000000Z"},
            True,
            "docker_matches_supervisor",
        ),
        (DOCKER, False, "p2_gone"),
    ],
)
def test_docker_and_p2_must_agree_with_the_supervisors_stop(
    docker: dict[str, Any], p2_gone: bool, failing: str
) -> None:
    verdict = _judge("confirmed", j.receipt_events(CONFIRMED, R), docker=docker, p2_gone=p2_gone)
    assert verdict[failing] is False, verdict
    assert not verdict["passed"]


def test_a_request_outside_the_deadline_window_fails() -> None:
    early = [line.replace('"kill_at_ms": 143516', '"kill_at_ms": 142000') for line in CONFIRMED]
    verdict = _judge("confirmed", j.receipt_events(early, R))
    assert not verdict["request_within_deadline_window"]
    assert not verdict["passed"]


# ---------------------------------------------------------------- the natural exit


PROBE = {"status": "STARTED", "p2_mode": "exit", "process_gone_before_read": True}
EXIT0 = {"Running": False, "Status": "exited", "ExitCode": 0, "FinishedAt": "2026-11-28T20:32:40Z"}
STARTED = [
    _line(1, kind="reserve", at_boot_ms=1, target="r-1"),
    _line(2, kind="register", at_boot_ms=1, deadline_boot_ms=99, target="r-1"),
    _line(3, kind="state", state="CONFIRMED"),
]


def test_a_natural_exit_needs_the_broker_path_docker_exit_0_and_no_stop() -> None:
    verdict = j.judge_natural_exit(PROBE, EXIT0, j.receipt_events(STARTED, R))
    assert verdict["outcome"] == "natural-exit", verdict


@pytest.mark.parametrize(
    ("probe", "docker", "lines", "outcome"),
    [
        (PROBE, {**EXIT0, "Status": "running", "Running": True}, STARTED, "unknown"),
        (PROBE, {}, STARTED, "unknown"),  # Docker's state not known
        (PROBE, {**EXIT0, "ExitCode": 137}, STARTED, "not-natural"),
        (
            PROBE,
            EXIT0,
            [*STARTED, _line(4, kind="state", state="KILL_REQUESTED", kill_at_ms=5)],
            "not-natural",
        ),
        ({**PROBE, "status": "DUPLICATE"}, EXIT0, STARTED, "not-natural"),
        (
            {**PROBE, "p2_mode": "tick", "p2_record": {"state": "STOPPED"}},
            EXIT0,
            STARTED,
            "not-natural",
        ),
        (PROBE, EXIT0, STARTED[:1], "not-natural"),  # not registered through the broker
    ],
)
def test_anything_else_is_not_a_natural_exit_or_is_unknown(
    probe: dict[str, Any], docker: dict[str, Any], lines: list[str], outcome: str
) -> None:
    verdict = j.judge_natural_exit(probe, docker, j.receipt_events(lines, R))
    assert verdict["outcome"] == outcome, verdict


def test_a_missing_proc_entry_alone_is_never_a_natural_exit() -> None:
    verdict = j.judge_natural_exit(PROBE, {}, j.receipt_events(STARTED, R))
    assert verdict["outcome"] == "unknown"


# ---------------------------------------------------------------- the supervisor's restart


UNSEEN = "rcp_dev01_01a223dc0ffcfa9fc56c25f3e1846bc0"


def _restart_facts(**override: Any) -> dict[str, Any]:
    lines = [
        json.dumps(
            {
                "seq": 20,
                "event": {
                    "receipt_id": UNSEEN,
                    "kind": "reserve",
                    "target": "r-9",
                    "at_boot_ms": 10_000,
                },
            }
        ),
        json.dumps(
            {
                "seq": 21,
                "event": {
                    "receipt_id": UNSEEN,
                    "kind": "register",
                    "target": "r-9",
                    "attempt_id": "att_1",
                    "container_id": "c" * 64,
                    "at_boot_ms": 10_001,
                    "deadline_boot_ms": 19_001,
                },
            }
        ),
        json.dumps(
            {
                "seq": 22,
                "event": {
                    "receipt_id": UNSEEN,
                    "kind": "state",
                    "state": "CONFIRMED",
                    "confirmed_at_ms": 10_002,
                },
            }
        ),
        json.dumps(
            {
                "seq": 30,
                "event": {
                    "receipt_id": UNSEEN,
                    "kind": "state",
                    "state": "EXPIRED_UNSEEN",
                    "closed_at_ms": 19_500,
                },
            }
        ),
    ]
    facts: dict[str, Any] = {
        "unseen": {
            "receipt": UNSEEN,
            "attempt": "att_1",
            "container": "c" * 64,
            "target": "r-9",
            "deadline_ms": 8_000,
            "grace_ms": 0,
            "state": "CONFIRMED",
        },
        "record_lines": lines,
        "seq_before_kill": 25,
        "journal": [
            "agentcore-deadline-supervisor.service: Main process exited, code=killed,"
            " status=9/KILL",
            "agentcore-deadline-supervisor.service: Scheduled restart job",
        ],
        "shown_before": {"NRestarts": "0", "MainPID": "100", "InvocationID": "a"},
        "shown_after": {"NRestarts": "1", "MainPID": "200", "InvocationID": "b"},
        "down_status": {"unavailable": "ConnectionRefusedError"},
        "down_new_work": {"refused": "unavailable"},
        "before": {"instance_id": "ds-1", "health": "OK"},
        "after": {"instance_id": "ds-2", "health": "OK", "active": 1},
        "again": {"refused": "DUPLICATE"},
    }
    facts.update(override)
    return facts


def test_a_restart_with_every_fact_present_passes_each_check() -> None:
    verdict = j.judge_restart(_restart_facts())
    assert all(verdict[k] for k in j.RESTART_CHECKS), verdict
    assert verdict["stop_kind"] == "main process killed (SIGKILL)"


@pytest.mark.parametrize(
    ("override", "failing"),
    [
        ({"journal": ["agentcore-deadline-supervisor.service: Stopped."]}, "abnormal_exit"),
        (
            {"shown_after": {"NRestarts": "0", "MainPID": "200", "InvocationID": "b"}},
            "abnormal_exit",
        ),
        ({"down_status": {"instance_id": "ds-1", "health": "OK"}}, "status_unavailable_while_down"),
        ({"down_new_work": {"reserved": "r-x"}}, "new_work_refused_while_down"),
        ({"after": {"instance_id": "ds-1", "health": "OK"}}, "new_instance"),
        ({"seq_before_kill": 40}, "deadline_restored"),  # closed by the old instance
        ({"unseen": {**_restart_facts()["unseen"], "attempt": "att_2"}}, "receipt_and_attempt"),
    ],
)
def test_each_restart_check_fails_on_its_own_evidence(
    override: dict[str, Any], failing: str
) -> None:
    verdict = j.judge_restart(_restart_facts(**override))
    assert verdict[failing] is False, verdict


def test_duplicate_alone_never_proves_the_deadline_was_restored() -> None:
    no_closure = _restart_facts()["record_lines"][:3]
    verdict = j.judge_restart(_restart_facts(record_lines=no_closure))
    assert verdict["duplicate_refused"] is True
    assert verdict["deadline_restored"] is False


def test_a_closure_before_the_deadline_or_long_after_it_is_not_a_restored_deadline() -> None:
    lines = _restart_facts()["record_lines"]
    early = [*lines[:3], lines[3].replace("19500", "18000")]
    late = [*lines[:3], lines[3].replace("19500", "30000")]
    assert j.judge_restart(_restart_facts(record_lines=early))["deadline_restored"] is False
    assert j.judge_restart(_restart_facts(record_lines=late))["deadline_restored"] is False
