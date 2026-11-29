"""D33: each of the 19 required E-5 evidence items is checked for the values
and the types it must have, not only for its keys
(``tools/e5/stage_artifacts.py``, ``VALIDATORS``). Completeness and the tests'
verdicts stay separate: a well-formed item whose verdict is a failure is
complete. The D25/D26 scan, publication limits and hash checks are not
changed (their own tests)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from e5 import stage_artifacts as sa
from support import e5_evidence_samples as samples

ROOT = Path(__file__).resolve().parents[2]
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text()

TEXT_GOOD: dict[str, str] = {
    "e5.xml": '<testsuites><testsuite><testcase classname="a" name="b"/></testsuite></testsuites>',
    "pytest.log": "x\n==== 41 passed, 3000 deselected in 94.59s (0:01:34) ====\n",
    "pytest-exit-code": "0\n",
    "evidence/collection-status.tsv": "runner.txt\tcollected\t-\n",
    "evidence/runner.txt": "kernel: L\ncgroup fs: cgroup2fs\npid 1: systemd\ndocker: 28\n",
    "evidence/supervisor-unit.txt": (
        "MainPID=6964\nUser=agentcore-ds\nKillMode=control-group\nKillSignal=9\n"
        "TimeoutStopUSec=2s\nSendSIGKILL=yes\nFinalKillSignal=9\nRestartUSec=3s\n"
        "WatchdogUSec=5s\n"
    ),
    "evidence/supervisor-process.txt": "Uid:\t995\t995\t995\t995\nCapEff:\t0000000000000000\n",
    "evidence/supervisor-cgroup-tree.tsv": "\t995:984\t755\nsandboxes\t995:984\t755\n",
    "evidence/supervisor-record-events.jsonl": '{"seq": 1, "event": {"kind": "reserve"}}\n',
}
JSON_GOOD: dict[str, dict[str, Any]] = {
    "verdict.json": samples.VERDICT_JSON,
    "evidence/a1-ready.json": {"uid": 995, "unit_cgroup": "/u", "parent": "r-e5", "outside": {}},
    "evidence/a1-result.json": {
        "parent_kill": "WRITTEN",
        "populated_before": True,
        "populated_after": False,
    },
    "evidence/placement.json": {
        "receipt": "rcp_1",
        "container": "c" * 64,
        "pid": 7,
        "cgroup_parent": "/u/sandboxes/r-a",
        "proc_cgroup": "0::/u/sandboxes/r-a/" + "c" * 64,
    },
    "evidence/independent_stop.json": samples.INDEPENDENT_STOP,
    "evidence/supervisor_crash.json": {
        "stopped_by": "unconfirmed",
        "final_state": {},
        "states": [],
    },
    **samples.JUDGED,
}


def _required() -> list[str]:
    return re.findall(r"--required (\S+)", CI)


def test_every_one_of_the_19_required_items_has_its_own_typed_check() -> None:
    required = _required()
    assert len(required) == 19
    assert set(required) == set(sa.VALIDATORS)  # none falls back to "non-empty"
    assert set(required) == set(TEXT_GOOD) | set(JSON_GOOD)


@pytest.mark.parametrize("name", sorted(TEXT_GOOD) + sorted(JSON_GOOD))
def test_a_well_formed_item_is_valid(name: str) -> None:
    data = TEXT_GOOD[name] if name in TEXT_GOOD else json.dumps(JSON_GOOD[name])
    assert sa.VALIDATORS[name](data.encode())


def _with(doc: dict[str, Any], path: list[str], value: Any) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(json.dumps(doc))
    node = out
    for key in path[:-1]:
        node = node[key]
    if value is DELETE:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return out


DELETE = object()
JSON_BAD: list[tuple[str, list[str], Any]] = [
    ("verdict.json", ["success"], 1),  # a number for a boolean
    ("verdict.json", ["expected"], True),  # a boolean for a number
    ("verdict.json", ["problem_codes"], [1]),  # list items of the wrong type
    ("verdict.json", ["ran"], DELETE),
    ("evidence/a1-ready.json", ["uid"], "995"),
    ("evidence/a1-result.json", ["populated_after"], "false"),
    ("evidence/placement.json", ["pid"], None),
    ("evidence/placement.json", ["proc_cgroup"], None),
    ("evidence/independent_stop.json", ["deadline_check", "passed"], DELETE),
    ("evidence/independent_stop.json", ["deadline_check", "request_after_registration_ms"], "5"),
    ("evidence/supervisor_crash.json", ["states"], "CONFIRMED"),
    ("evidence/natural_exit.json", ["verdict", "outcome"], None),
    ("evidence/ds_restart.json", ["verdict", "deadline_restored"], DELETE),
    ("evidence/ds_restart.json", ["seq_before_kill"], 1.5),
    ("evidence/supervisor_crash_main.json", ["verdict", "failed_checks"], "cause_known"),
    ("evidence/supervisor_crash_main.json", ["clocks_at_kill", "boottime_ns"], None),
    ("evidence/supervisor_crash_unit.json", ["journal_unit_lines"], [1]),
    ("evidence/supervisor_crash_unit.json", ["verdict", "passed"], "no"),
]


@pytest.mark.parametrize(("name", "path", "value"), JSON_BAD)
def test_a_wrong_value_or_type_is_invalid(name: str, path: list[str], value: Any) -> None:
    bad = _with(JSON_GOOD[name], path, value)
    assert not sa.VALIDATORS[name](json.dumps(bad).encode())


TEXT_BAD: list[tuple[str, str]] = [
    ("e5.xml", "<testsuites><testsuite><testcase/></testsuite></testsuites>"),  # no names
    ("pytest.log", "2 passed\n"),  # no summary line
    ("pytest-exit-code", "zero\n"),
    ("evidence/collection-status.tsv", "runner.txt\tmaybe\t-\n"),
    ("evidence/runner.txt", "kernel: \ncgroup fs: x\npid 1: x\ndocker: x\n"),  # an empty value
    ("evidence/supervisor-unit.txt", "MainPID=abc\nUser=agentcore-ds\n"),
    ("evidence/supervisor-unit.txt", "MainPID=1\n"),  # no User
    ("evidence/supervisor-process.txt", "Uid:\t995\t995\nCapEff:\t0000000000000000\n"),
    ("evidence/supervisor-process.txt", "Uid:\t995\t995\t995\t995\nCapEff:\tzz\n"),
    ("evidence/supervisor-cgroup-tree.tsv", "\troot\t755\n"),
    ("evidence/supervisor-record-events.jsonl", '{"seq": true, "event": {}}\n'),
    ("evidence/supervisor-record-events.jsonl", '{"seq": 1, "event": "reserve"}\n'),
]


@pytest.mark.parametrize(("name", "text"), TEXT_BAD)
def test_a_malformed_text_item_is_invalid(name: str, text: str) -> None:
    assert not sa.VALIDATORS[name](text.encode())


def test_a_well_formed_failing_verdict_is_still_complete_evidence() -> None:
    """Complete evidence is not a pass: the samples' verdicts are failures."""
    for name in samples.JUDGED:
        assert sa.VALIDATORS[name](json.dumps(samples.JUDGED[name]).encode())
    assert samples.CRASH_CASE["verdict"]["passed"] is False
    assert samples.INDEPENDENT_STOP["deadline_check"]["passed"] is False
