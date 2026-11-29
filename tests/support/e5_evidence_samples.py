"""D33: minimal, well-formed samples of the required E-5 evidence (the types
``tools/e5/stage_artifacts.py`` requires). Well-formed is not "meets the
safety conditions": the verdicts here are failures on purpose, so tests can
show that completeness and passing are judged apart."""

from __future__ import annotations

from typing import Any

VERDICT_JSON: dict[str, Any] = {
    "success": True,
    "problem_codes": [],
    "expected": 41,
    "ran": 41,
    "passed": 41,
    "failed": [],
    "skipped": [],
    "not_run": [],
    "pytest_exit": 0,
    "a1": "FEASIBLE",
    "supervised_docker": "ACHIEVED",
    "independent_stop": "ACHIEVED",
}
INDEPENDENT_STOP: dict[str, Any] = {
    "deadline_check": {
        "passed": False,
        "wait_outcome": "not-confirmed-within-wait",
        "request_after_registration_ms": None,
        "confirmation_after_request_ms": None,
    },
    "events": [],
    "state": {},
}
NATURAL_EXIT: dict[str, Any] = {"verdict": {"outcome": "unknown"}, "state": {}, "events": []}
DS_RESTART: dict[str, Any] = {
    "verdict": {"deadline_restored": False, "abnormal_exit": False, "stop_kind": "unconfirmed"},
    "events": [],
    "seq_before_kill": 0,
}
CRASH_CASE: dict[str, Any] = {
    "verdict": {
        "passed": False,
        "failed_checks": ["cause_known"],
        "cause": "unknown",
        "stop_sender": {
            "status": "unavailable",
            "kind": None,
            "reason": "no observation",
            "problems": [],
        },
    },
    "signal_trace": {
        "available": False,
        "read": False,
        "parsed": False,
        "lost": None,
        "cleaned_up": True,
        "events": [],
    },
    "trace_completeness": {
        "facts_recorded": False,
        "complete": False,
        "lost": None,
        "problems": ["no completeness facts were recorded"],
        "cpus": None,
        "header": None,
        "per_cpu": [],
        "events_parsed": None,
        "events_by_cpu": [],
    },
    "trace_ids": {
        "receipt": "rcp_1",
        "container_id": "c" * 64,
        "container_pid": 7,
        "container_init_threads": [{"tid": 7, "comm": "docker-init"}],
        "systemd_tids": [1],
        "old_ds_main": 8,
        "old_ds_tids": [8],
        "new_ds_threads": [{"tid": 9, "start_ticks": 100}],
    },
    "events": [],
    "journal_unit_lines": [],
    "clocks_at_kill": {"monotonic_ns": 1, "boottime_ns": 2, "realtime_ns": 3},
    "cgroup_before": {},
    "cgroup_after": None,
}
JUDGED: dict[str, dict[str, Any]] = {
    "evidence/ds_restart.json": DS_RESTART,
    "evidence/natural_exit.json": NATURAL_EXIT,
    "evidence/supervisor_crash_main.json": CRASH_CASE,
    "evidence/supervisor_crash_unit.json": CRASH_CASE,
}
