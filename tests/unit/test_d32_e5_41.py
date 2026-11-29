"""D32: E-5 is 41 fixed tests (the 39 kept, plus the two crash cases), the
supervised Docker verdict counts the new two, and 19 evidence items are
required (the 15 kept, plus ds_restart, natural_exit and the two crash
cases). Nothing here runs GitHub Actions or the e5 tests themselves.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from e5 import check_results as cr
from support import e5_judge as j

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = ROOT / "tools" / "e5" / "expected_e5_tests.txt"
CI = ROOT / ".github" / "workflows" / "ci.yml"
STAGE = ROOT / "tools" / "e5" / "stage_artifacts.py"
# Before D32 (commit 7fdc7b8), recorded here so no git history is needed (the
# CI checkout is shallow): the SHA-256 of the 39 sorted test IDs, and the 15
# required evidence items.
BEFORE_D32_39_SHA256 = "501b09d9da0142325a61fde7be2fbb0f97f098126e4a9e138016c3211eebd69b"
BEFORE_D32_REQUIRED = [
    "e5.xml",
    "pytest.log",
    "pytest-exit-code",
    "verdict.json",
    "evidence/runner.txt",
    "evidence/supervisor-unit.txt",
    "evidence/supervisor-process.txt",
    "evidence/supervisor-cgroup-tree.tsv",
    "evidence/supervisor-record-events.jsonl",
    "evidence/a1-ready.json",
    "evidence/a1-result.json",
    "evidence/placement.json",
    "evidence/independent_stop.json",
    "evidence/supervisor_crash.json",
    "evidence/collection-status.tsv",
]
NEW_TESTS = [
    "tests/unit/test_e5_supervisor_crash_cases.py::"
    "test_supervised_docker_an_explicit_kill_of_the_whole_unit_with_a_running_container",
    "tests/unit/test_e5_supervisor_crash_cases.py::"
    "test_supervised_docker_the_main_process_alone_crashes_with_a_running_container",
]
NEW_EVIDENCE = [
    "evidence/ds_restart.json",
    "evidence/natural_exit.json",
    "evidence/supervisor_crash_main.json",
    "evidence/supervisor_crash_unit.json",
]


def _required(ci: str) -> list[str]:
    return re.findall(r"--required (\S+)", ci)


def test_the_fixed_list_is_the_39_kept_plus_the_two_crash_cases() -> None:
    now = cr.expected_ids(EXPECTED)
    assert len(now) == 41
    kept = sorted(set(now) - set(NEW_TESTS))
    assert len(kept) == 39
    # the 39 are exactly those before D32 (none removed or renamed)
    assert hashlib.sha256("\n".join(kept).encode()).hexdigest() == BEFORE_D32_39_SHA256


def test_the_new_two_are_counted_in_the_supervised_docker_verdict() -> None:
    expected = cr.expected_ids(EXPECTED)
    supervised = [t for t in expected if f"::{cr.SUPERVISED}" in t]
    assert set(NEW_TESTS) <= set(supervised)
    assert len(supervised) == 8


@pytest.mark.parametrize("status", ["failed", "skipped", "error", None])
@pytest.mark.parametrize("which", [0, 1])
def test_a_new_test_that_fails_is_skipped_or_did_not_run_fails_everything(
    status: str | None, which: int
) -> None:
    expected = cr.expected_ids(EXPECTED)
    results = dict.fromkeys(expected, "passed")
    if status is None:
        del results[NEW_TESTS[which]]  # did not run
    else:
        results[NEW_TESTS[which]] = status
    verdict = cr.decide(expected, results, "", 1)
    assert not verdict["success"]
    assert verdict["supervised_docker"] == "NOT_ACHIEVED"
    assert cr.decide(expected, dict.fromkeys(expected, "passed"), "", 0)["success"]


def test_19_evidence_items_are_required_the_15_kept() -> None:
    before = BEFORE_D32_REQUIRED
    now = _required(CI.read_text())
    assert len(before) == 15
    assert len(now) == 19
    assert set(before) <= set(now)
    assert sorted(set(now) - set(before)) == sorted(NEW_EVIDENCE)


def test_every_required_evidence_item_is_collected_and_checked() -> None:
    from e5 import stage_artifacts as sa

    collect = (ROOT / "tools" / "e5" / "collect_evidence.sh").read_text()
    for item in NEW_EVIDENCE:
        name = item.removeprefix("evidence/").removesuffix(".json")
        assert re.search(rf"\b{name}\b", collect), name
        assert item in sa.VALIDATORS, item


def _stage(tmp_path: Path, contents: dict[str, object]) -> dict[str, object]:
    raw = tmp_path / "raw"
    (raw / "evidence").mkdir(parents=True)
    for name, data in contents.items():
        (raw / name).write_text(json.dumps(data))
    rows = "".join(f"{n.removeprefix('evidence/')}\tcollected\tok\n" for n in contents)
    (raw / "evidence" / "collection-status.tsv").write_text(rows)
    key = tmp_path / "dummy.key"
    key.write_text("ab" * 32 + "\n")  # a dummy key file, never a real one
    done = subprocess.run(
        [
            sys.executable,
            "-I",
            str(STAGE),
            "--raw",
            str(raw),
            "--publish",
            str(tmp_path / "pub"),
            "--secret-file",
            str(key),
            *(a for n in NEW_EVIDENCE for a in ("--required", n)),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    manifest: dict[str, object] = json.loads((tmp_path / "pub" / "manifest.json").read_text())
    return manifest


GOOD: dict[str, object] = {
    "verdict": {"passed": False},  # a failing verdict: complete, but not a pass
    "events": [],
    "state": {},
    "journal_unit_lines": [],
    "clocks_at_kill": {},
}


def test_complete_evidence_is_told_apart_from_a_met_safety_condition(tmp_path: Path) -> None:
    manifest = _stage(tmp_path, dict.fromkeys(NEW_EVIDENCE, GOOD))
    assert manifest["evidence_complete"] is True
    assert manifest["invalid"] == []


@pytest.mark.parametrize("item", NEW_EVIDENCE)
def test_a_missing_or_malformed_required_item_makes_the_evidence_incomplete(
    tmp_path: Path, item: str
) -> None:
    contents: dict[str, object] = dict.fromkeys(NEW_EVIDENCE, GOOD)
    contents[item] = {"events": []}  # no verdict
    manifest = _stage(tmp_path, contents)
    assert manifest["evidence_complete"] is False
    assert manifest["invalid"] == [{"item": item, "reason": "invalid-format-or-content"}]
    missing: dict[str, object] = dict.fromkeys(NEW_EVIDENCE, GOOD)
    del missing[item]
    second = tmp_path / "second"
    second.mkdir()
    assert _stage(second, missing)["missing"] == [item]


D29 = [
    "[  164.241191] systemd[1]: x.service: Sent signal SIGKILL to main process 3283 (python) "
    "on client request.",
    "[  164.241403] systemd[1]: x.service: Sending signal SIGKILL to process 6916 (docker-init) "
    "on client request.",
    "[  164.243672] systemd[1]: x.service: Main process exited, code=killed, status=9/KILL",
]


def test_the_d29_crash_tests_cause_comes_from_evidence_not_from_times() -> None:
    assert j.crash_stop_cause(D29, 6916, []) == "explicit unit-wide kill request"
    # no signal for the container and no stop in the record: never guessed
    assert j.crash_stop_cause(D29[:1] + D29[2:], 6916, []) == "unconfirmed"
    stop = [
        {"_seq": 20, "state": "KILL_REQUESTED", "kill_at_ms": 1},
        {"_seq": 21, "state": "KILLED", "closed_at_ms": 2},
    ]
    assert j.crash_stop_cause(D29[:1] + D29[2:], 6916, stop) == "restarted supervisor"
    assert j.crash_stop_cause(D29, 6916, stop) == "unconfirmed"  # two signatures
