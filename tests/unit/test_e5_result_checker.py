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
