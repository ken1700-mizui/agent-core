"""E-5 (D22): the job's outcome is decided from the counts, not pytest's exit
code alone (``tools/e5/check_results.py``). Ordinary tests: they run here."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path

import pytest

from e5 import check_results as cr

REPO = Path(__file__).resolve().parents[2]
EXPECTED = REPO / "tools" / "e5" / "expected_e5_tests.txt"
A1 = "tests/unit/test_e5_a1_feasibility.py::test_a1_x"
SUP = "tests/unit/test_e5_conforming_host.py::test_supervised_docker_y"
HOST = "tests/unit/test_e5_conforming_host.py::test_host_z"


def _all(status: str = "passed") -> dict[str, str]:
    return {A1: status, SUP: status, HOST: status}


def test_success_only_when_every_expected_test_passed() -> None:
    verdict = cr.decide([A1, SUP, HOST], _all(), "3 passed")
    assert verdict["success"]
    assert verdict["a1"] == "FEASIBLE"
    assert verdict["supervised_docker"] == "ACHIEVED"


@pytest.mark.parametrize(
    ("results", "log", "problem"),
    [
        ({A1: "passed", SUP: "passed"}, "", "did not run"),  # one missing
        ({**_all(), HOST: "failed"}, "", "failed"),
        ({**_all(), HOST: "error"}, "", "error"),
        ({**_all(), HOST: "skipped"}, "", "skipped"),
        (_all(), "E5_NOT_RUN: 3 e5 tests were not run", "E5_NOT_RUN"),
        ({}, "", "did not run"),  # nothing ran (a non-conforming host)
    ],
)
def test_a_missing_failed_skipped_or_not_run_test_fails_the_job(
    results: dict[str, str], log: str, problem: str
) -> None:
    verdict = cr.decide([A1, SUP, HOST], results, log)
    assert not verdict["success"]
    assert any(problem in p for p in verdict["problems"]), verdict["problems"]


def test_a1_and_the_supervised_docker_test_are_reported_separately() -> None:
    verdict = cr.decide([A1, SUP, HOST], {**_all(), A1: "failed", SUP: "failed"}, "")
    assert verdict["a1"] == "NOT_FEASIBLE"
    assert verdict["a1_failed"] == [A1]
    assert verdict["supervised_docker"] == "NOT_ACHIEVED"
    assert cr.decide([A1, SUP, HOST], {SUP: "passed", HOST: "passed"}, "")["a1"] == (
        "NOT_DETERMINED"
    )


def test_junit_names_map_to_node_ids(tmp_path: Path) -> None:
    xml = tmp_path / "e5.xml"
    xml.write_text(
        "<testsuites><testsuite>"
        '<testcase classname="tests.unit.test_e5_a1_feasibility" name="test_a1_x"/>'
        '<testcase classname="tests.unit.test_e5_conforming_host" name="test_host_z">'
        "<failure/></testcase>"
        "</testsuite></testsuites>"
    )
    assert cr.junit_results(xml) == {A1: "passed", HOST: "failed"}


def test_the_expected_list_is_exactly_the_e5_tests_of_this_commit() -> None:
    from support import e5_env

    class Collect:
        def __init__(self) -> None:
            self.ids: list[str] = []

        def pytest_collection_finish(self, session: pytest.Session) -> None:
            self.ids = [item.nodeid for item in session.items]

    collect = Collect()

    original = e5_env.problems
    e5_env.problems = lambda: []  # as on a conforming host: nothing is run here
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            pytest.main(
                ["--collect-only", "-q", "-p", "no:cacheprovider", "-m", "e5", str(REPO / "tests")],
                plugins=[collect],
            )
    finally:
        e5_env.problems = original
    assert sorted(collect.ids) == cr.expected_ids(EXPECTED)
    assert len(collect.ids) >= 16  # D21's sixteen, renamed and split, are all kept


# ---------------------------------------------------------------- E5-R01 (D24)


@pytest.mark.parametrize(
    ("code", "results", "problem"),
    [
        (None, _all(), "missing"),  # no exit code recorded
        (2, _all(), "abnormally"),  # interrupted
        (3, _all(), "abnormally"),  # internal error
        (4, _all(), "abnormally"),  # usage error
        (5, _all(), "abnormally"),  # no tests collected
        (0, {**_all(), HOST: "failed"}, "contradicts"),
        (1, _all(), "contradicts"),
    ],
)
def test_an_abnormal_or_contradicting_pytest_exit_fails_the_job(
    code: int | None, results: dict[str, str], problem: str
) -> None:
    verdict = cr.decide([A1, SUP, HOST], results, "", code)
    assert not verdict["success"]
    assert any(problem in p for p in verdict["problems"]), verdict["problems"]


def test_the_script_fails_on_missing_results_and_files(tmp_path: Path) -> None:
    expected = tmp_path / "expected.txt"
    expected.write_text(f"{A1}\n")
    code = tmp_path / "exit"
    code.write_text("0\n")
    args = ["--log", str(tmp_path / "none.log"), "--expected", str(expected)]
    out = ["--out", str(tmp_path / "v.json")]
    # no JUnit file at all
    assert cr.main(["--junit", str(tmp_path / "none.xml"), *args, *out, "--pytest-exit", str(code)])
    # no pytest exit code file
    xml = tmp_path / "e5.xml"
    xml.write_text(
        '<testsuites><testsuite><testcase classname="tests.unit.test_e5_a1_feasibility"'
        ' name="test_a1_x"/></testsuite></testsuites>'
    )
    assert cr.main(["--junit", str(xml), *args, *out, "--pytest-exit", str(tmp_path / "x")])
    assert cr.main(["--junit", str(xml), *args, *out, "--pytest-exit", str(code)]) == 0


def test_a_crashing_checker_exits_non_zero(tmp_path: Path) -> None:
    import subprocess
    import sys

    done = subprocess.run(
        [
            sys.executable,
            "-I",
            str(REPO / "tools" / "e5" / "check_results.py"),
            "--junit",
            str(tmp_path / "e5.xml"),
            "--log",
            str(tmp_path / "log"),
            "--expected",
            str(tmp_path / "missing-expected-list"),  # unreadable: the script crashes
            "--out",
            str(tmp_path / "v.json"),
            "--pytest-exit",
            str(tmp_path / "exit"),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode != 0
    # D26: a crash prints a fixed message with the exception's class only
    assert '"checker": "failed"' in done.stdout
    assert "Traceback" not in done.stderr


def _decide_step() -> str:
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text()
    start = ci.index("      - name: Decide from the counts")
    run = ci.index("        run: |\n", start) + len("        run: |\n")
    end = ci.index("\n      - name:", run)
    return "\n".join(line[10:] for line in ci[run:end].splitlines())


@pytest.mark.parametrize("checker_exit", [0, 1, 2])
def test_the_workflow_step_keeps_the_checkers_exit_code(tmp_path: Path, checker_exit: int) -> None:
    """Run the decide step's own script under GitHub's default shell for an
    unspecified ``shell`` (``bash -e``, no pipefail: the D23 failure) with a
    stand-in for python that exits with ``checker_exit``."""
    import os
    import subprocess

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    python = fake_bin / "python"
    python.write_text(f"#!/bin/sh\necho checker-ran\nexit {checker_exit}\n")
    python.chmod(0o755)
    summary = tmp_path / "summary"
    env = {
        "PATH": f"{fake_bin}:/usr/bin:/bin",
        "AGENTCORE_E5_OUT": str(tmp_path),
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    done = subprocess.run(
        ["bash", "-e", "-c", _decide_step()],
        env={**env, "HOME": os.environ.get("HOME", "/tmp")},  # noqa: S108
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == checker_exit, done.stderr
    assert "checker-ran" in summary.read_text()  # still shown in the summary


def test_the_independent_stop_is_reported_on_its_own() -> None:
    alone = "tests/unit/test_e5_supervised_docker.py::" + cr.INDEPENDENT
    passed = cr.decide([A1, SUP, HOST, alone], {**_all(), alone: "passed"}, "", 0)
    assert passed["independent_stop"] == "ACHIEVED"
    failed = cr.decide([A1, SUP, HOST, alone], {**_all(), alone: "failed"}, "", 1)
    assert failed["independent_stop"] == "NOT_ACHIEVED"
    assert not failed["success"]
