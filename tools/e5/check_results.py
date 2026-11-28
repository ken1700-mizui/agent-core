"""E-5 (D22): decide the E-5 job's outcome from the test results, not from
pytest's exit code alone.

Inputs: the JUnit XML of ``pytest -m e5``, pytest's terminal output, and the
fixed list of expected e5 tests (``tools/e5/expected_e5_tests.txt``). The job
succeeds only when every expected test ran and passed: a missing test (not run,
deselected, ``E5_NOT_RUN``), a failure, an error or a skip fails the job.
Also reported, separately:

- ``a1``: ``FEASIBLE`` only when every ``test_e5_a1_feasibility.py`` test passed;
  ``NOT_FEASIBLE`` when one failed; ``NOT_DETERMINED`` when one did not run.
- ``supervised_docker``: ``ACHIEVED`` only when every ``test_supervised_docker_*``
  test (the product's A1 path with the real supervisor and real containers)
  passed; otherwise ``NOT_ACHIEVED`` (never hidden).
- ``independent_stop``: ``ACHIEVED`` only when the supervisor's independent stop
  test passed (P-5 items 3, 8, H, A).

E5-R01 (D24): pytest's own exit code is required (``--pytest-exit``): missing,
unreadable, or anything but 0 (all passed) or 1 (some failed) is an abnormal end
and fails the job; so does an exit code that contradicts the JUnit results.
The workflow keeps this script's exit code (it is never piped into ``tee``).

Usage: ``python -I tools/e5/check_results.py --junit F --log F --expected F
--out verdict.json``; exit 0 only when the job may report success.
Standard library only (it runs before and without the project environment).
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

A1_FILE = "tests/unit/test_e5_a1_feasibility.py"
SUPERVISED = "test_supervised_docker_"
INDEPENDENT = "test_supervised_docker_the_supervisor_stops_it_alone_p1_and_p2_gone"


def expected_ids(path: Path) -> list[str]:
    lines = path.read_text().splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")]


def junit_results(path: Path) -> dict[str, str]:
    """nodeid -> passed | failed | error | skipped."""
    root = ET.parse(path).getroot()  # noqa: S314
    found: dict[str, str] = {}
    for case in root.iter("testcase"):
        classname = case.get("classname", "")
        name = case.get("name", "")
        nodeid = classname.replace(".", "/") + ".py::" + name
        status = "passed"
        for child in case:
            if child.tag in ("failure", "error", "skipped"):
                status = {"failure": "failed", "error": "error", "skipped": "skipped"}[child.tag]
        found[nodeid] = status
    return found


def pytest_exit_code(path: Path | None) -> int | None:
    if path is None:
        return None
    try:
        text = path.read_text().strip()
    except OSError:
        return None
    return int(text) if text.lstrip("-").isdigit() else None


def decide(
    expected: list[str],
    results: dict[str, str],
    log: str,
    pytest_exit: int | None = 0,
) -> dict[str, Any]:
    missing = [t for t in expected if t not in results]
    by_status: dict[str, list[str]] = {}
    for nodeid, status in sorted(results.items()):
        by_status.setdefault(status, []).append(nodeid)
    not_run_line = [line for line in log.splitlines() if "E5_NOT_RUN" in line]
    passed = [t for t in expected if results.get(t) == "passed"]
    problems = []
    codes = []  # D26: fixed problem codes, the only problem output that is printed
    if not expected:
        problems.append("the expected list is empty")
        codes.append("expected-list-empty")
    if missing:
        problems.append(f"{len(missing)} expected tests did not run")
        codes.append("not-run")
    for status in ("failed", "error", "skipped"):
        if by_status.get(status):
            problems.append(f"{len(by_status[status])} {status}")
            codes.append(status)
    if not_run_line:
        problems.append("E5_NOT_RUN reported")  # D26: the log's line itself is not copied
        codes.append("e5-not-run-reported")
    failed_any = bool(by_status.get("failed") or by_status.get("error"))
    if pytest_exit is None:
        problems.append("pytest's exit code is missing (abnormal end)")
        codes.append("pytest-exit-missing")
    elif pytest_exit not in (0, 1):
        problems.append(f"pytest ended abnormally (exit code {pytest_exit})")
        codes.append("pytest-exit-abnormal")
    elif (pytest_exit == 1) != failed_any:
        problems.append(f"pytest's exit code {pytest_exit} contradicts the JUnit results")
        codes.append("pytest-exit-contradicts-junit")
    a1 = [t for t in expected if t.startswith(A1_FILE + "::")]
    if any(results.get(t) in ("failed", "error") for t in a1):
        a1_verdict = "NOT_FEASIBLE"
    elif a1 and all(results.get(t) == "passed" for t in a1):
        a1_verdict = "FEASIBLE"
    else:
        a1_verdict = "NOT_DETERMINED"
    supervised = [t for t in expected if f"::{SUPERVISED}" in t]
    supervised_ok = bool(supervised) and all(results.get(t) == "passed" for t in supervised)
    return {
        "success": not problems,
        "problems": problems,
        "problem_codes": codes,
        "expected": len(expected),
        "ran": len([t for t in expected if t in results]),
        "passed": len(passed),
        "failed": by_status.get("failed", []) + by_status.get("error", []),
        "skipped": by_status.get("skipped", []),
        "not_run": missing,
        "a1": a1_verdict,
        "a1_failed": [t for t in a1 if results.get(t) in ("failed", "error")],
        "supervised_docker": "ACHIEVED" if supervised_ok else "NOT_ACHIEVED",
        "independent_stop": (
            "ACHIEVED"
            if any(t.endswith("::" + INDEPENDENT) and results.get(t) == "passed" for t in expected)
            else "NOT_ACHIEVED"
        ),
        "pytest_exit": pytest_exit,
    }


PUBLIC_KEYS = (
    "success",
    "a1",
    "supervised_docker",
    "independent_stop",
    "pytest_exit",
    "expected",
    "ran",
    "passed",
    "problem_codes",
)


def public_summary(verdict: dict[str, Any]) -> dict[str, Any]:
    """D26: what may be printed (public log, Job Summary): fixed keys, fixed
    values, counts. No test name, path, log line or exception text."""
    summary = {k: verdict[k] for k in PUBLIC_KEYS}
    summary["failed"] = len(verdict["failed"])
    summary["skipped"] = len(verdict["skipped"])
    summary["not_run"] = len(verdict["not_run"])
    return summary


def main(argv: list[str] | None = None) -> int:
    """Prints only ``public_summary``; the full verdict goes to ``--out`` (RAW,
    scanned before it is published). A failure of this script prints only a
    fixed message and the exception's class name."""
    try:
        return _main(argv)
    except Exception as exc:  # noqa: BLE001 (fails closed, with a fixed message)
        print(json.dumps({"checker": "failed", "error": type(exc).__name__}))
        return 2


def _main(argv: list[str] | None) -> int:
    parser = argparse.ArgumentParser(prog="check_results")
    parser.add_argument("--junit", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--expected", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pytest-exit", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        results = junit_results(args.junit)
    except (OSError, ET.ParseError):
        results = {}  # nothing ran, as far as can be told: every expected test is "not run"
    log = args.log.read_text(errors="replace") if args.log.exists() else ""
    verdict = decide(expected_ids(args.expected), results, log, pytest_exit_code(args.pytest_exit))
    args.out.write_text(json.dumps(verdict, indent=2, sort_keys=True))
    print(json.dumps(public_summary(verdict), sort_keys=True))
    return 0 if verdict["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
