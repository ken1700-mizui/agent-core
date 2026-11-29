"""D26: nothing unchecked reaches the public log or the Job Summary, and
evidence counts as collected only when it really was.

Public paths of the sandbox-e5 job (setup, tests, evidence collection,
decision, staging, completeness): only fixed messages, step names, exit codes,
counts and fixed codes are printed. Raw logs, exceptions' text, file names
from the raw directory and evidence stay in e5-raw, which is never uploaded;
what is published passes the D25 checks. The scan is a safeguard: it cannot
prove that no secret is present, and nothing here claims it.

Evidence: an item is collected only when its command exited 0 and wrote
something; its format and content are validated; a failed, missing or
unparsable item is never counted; the collection status and the manifest
agree; the published files match their recorded hashes. "Publishable" (the
staging passed) and "evidence complete" (and E-5 passing, decided elsewhere)
are separate outcomes.

No real secret is used: secret-like strings are assembled at run time.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from support import e5_evidence_samples as samples

ROOT = Path(__file__).resolve().parents[2]
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
JOB = CI[CI.index("\n  sandbox-e5:\n") :]
STAGE = ROOT / "tools" / "e5" / "stage_artifacts.py"
CHECK = ROOT / "tools" / "e5" / "check_results.py"
LIB = ROOT / "tools" / "e5" / "evidence_lib.sh"
FAKE_KEY = "-----BEGIN " + "PRIVATE KEY-----"  # assembled: never a literal in this file
FAKE_TOKEN = "gh" + "p_" + "A" * 36


# ---------------------------------------------------------------- the public log (workflow)


def test_the_workflow_prints_no_raw_log_or_evidence() -> None:
    assert "tail " not in JOB
    assert 'pytest.log"\n' not in JOB.replace('--log "$AGENTCORE_E5_OUT/pytest.log"', "")
    printed = re.findall(r"cat \"([^\"]+)\"", JOB)
    assert printed, "the decision's public summary is shown"
    assert set(printed) == {"$AGENTCORE_E5_OUT/verdict-public.txt"}
    for line in JOB.splitlines():
        if "GITHUB_STEP_SUMMARY" in line and "GITHUB_ENV" not in line:
            assert "verdict-public.txt" in line or "approved target" in line, line


def test_the_checkers_error_output_stays_in_the_raw_directory() -> None:
    decide = JOB[JOB.index("- name: Decide from the counts") :]
    decide = decide[: decide.index("\n      - name:")]
    assert '2> "$AGENTCORE_E5_OUT/checker-errors.log"' in decide
    assert "2>&1" not in decide


def test_setup_sends_everything_after_its_first_checks_to_the_raw_log() -> None:
    script = (ROOT / "tools" / "e5" / "setup_host.sh").read_text()
    assert "| tee" not in script
    redirect = script.index('exec >>"$OUT/setup.log" 2>&1')
    assert script.index('STEP="host-facts"') > redirect
    after = script[redirect:]
    for line in after.splitlines():
        if 'fail "' in line:
            message = line.split('fail "', 1)[1].split('"', 1)[0]
            assert "$" not in message, line  # a fixed message, never command output
    assert "FAILED at step %s (exit %s)" in script


def test_collect_evidence_prints_counts_only() -> None:
    script = (ROOT / "tools" / "e5" / "collect_evidence.sh").read_text()
    assert 'exec 3>&1 1>>"$EV_ERRORS" 2>&1' in script
    printed = [line for line in script.splitlines() if ">&3" in line]
    assert printed == ["printf '[collect_evidence] %s\\n' \"$(ev_summary)\" >&3"]
    assert "2>&1 >" not in script
    assert '> "$EV/' not in script  # items only via ev_collect


# ---------------------------------------------------------------- evidence_lib.sh


def _lib(tmp_path: Path, body: str) -> list[list[str]]:
    script = f'set -u\nsource "{LIB}"\nev_init "{tmp_path}/ev"\n{body}\n'
    subprocess.run(["bash", "-c", script], check=True, capture_output=True, timeout=30)
    rows = (tmp_path / "ev" / "collection-status.tsv").read_text().splitlines()
    return [row.split("\t") for row in rows]


def test_an_item_is_collected_only_when_its_command_succeeded_and_wrote_something(
    tmp_path: Path,
) -> None:
    rows = _lib(
        tmp_path,
        "\n".join(
            [
                "ok() { echo fine; }",
                "broken() { echo partial; echo oops >&2; return 4; }",
                "silent() { :; }",
                "ev_collect good.txt ok",
                "ev_collect bad.txt broken",
                "ev_collect empty.txt silent",
                f'ev_copy gone.json "{tmp_path}/nowhere.json"',
                'ev_summary > "$EV/summary.txt"',
            ]
        ),
    )
    assert rows == [
        ["good.txt", "collected", "-"],
        ["bad.txt", "failed", "exit-4"],  # partial output: still a failure
        ["empty.txt", "failed", "empty"],
        ["gone.json", "failed", "absent"],
    ]
    ev = tmp_path / "ev"
    assert "oops" not in (ev / "bad.txt").read_text()  # errors never go into an item
    assert "oops" in (ev / "collect-errors.log").read_text()
    assert (ev / "summary.txt").read_text() == "collected=1 failed=3\n"


# ---------------------------------------------------------------- the checker's public summary


def _checker(tmp_path: Path, log: str, junit: str | None) -> subprocess.CompletedProcess[str]:
    expected = tmp_path / "expected.txt"
    expected.write_text("tests/unit/test_e5_a1_feasibility.py::test_a1_x\n")
    (tmp_path / "pytest.log").write_text(log)
    (tmp_path / "exit").write_text("1\n")
    if junit is not None:
        (tmp_path / "e5.xml").write_text(junit)
    return subprocess.run(
        [
            sys.executable,
            "-I",
            str(CHECK),
            "--junit",
            str(tmp_path / "e5.xml"),
            "--log",
            str(tmp_path / "pytest.log"),
            "--expected",
            str(expected),
            "--out",
            str(tmp_path / "verdict.json"),
            "--pytest-exit",
            str(tmp_path / "exit"),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_the_checker_prints_fixed_fields_only_whatever_the_log_holds(tmp_path: Path) -> None:
    log = f"E5_NOT_RUN: 1 e5 tests were not run ({FAKE_KEY} {FAKE_TOKEN} /secret/path)\n"
    junit = (
        '<testsuites><testsuite><testcase classname="tests.unit.test_e5_a1_feasibility"'
        f' name="test_a1_x"><failure message="{FAKE_TOKEN}"/></testcase></testsuite></testsuites>'
    )
    done = _checker(tmp_path, log, junit)
    assert done.returncode == 1
    shown = done.stdout + done.stderr
    for leaked in (FAKE_KEY, FAKE_TOKEN, "/secret/path", "test_a1_x"):
        assert leaked not in shown
    public = json.loads(done.stdout)
    assert public["success"] is False
    assert set(public["problem_codes"]) <= {
        "expected-list-empty",
        "not-run",
        "failed",
        "error",
        "skipped",
        "e5-not-run-reported",
        "pytest-exit-missing",
        "pytest-exit-abnormal",
        "pytest-exit-contradicts-junit",
    }
    assert "e5-not-run-reported" in public["problem_codes"]


def test_a_failing_checker_shows_only_a_fixed_message(tmp_path: Path) -> None:
    done = _checker(tmp_path, "", None)
    assert done.returncode == 1  # no JUnit: nothing ran, never success
    assert json.loads(done.stdout)["not_run"] == 1
    broken = subprocess.run(
        [
            sys.executable,
            "-I",
            str(CHECK),
            "--junit",
            "x",
            "--log",
            "x",
            "--expected",
            str(tmp_path / f"no-{FAKE_TOKEN}"),
            "--out",
            "x",
            "--pytest-exit",
            "x",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert broken.returncode == 2
    assert json.loads(broken.stdout) == {"checker": "failed", "error": "FileNotFoundError"}
    assert FAKE_TOKEN not in broken.stdout + broken.stderr
    assert "Traceback" not in broken.stderr


# ---------------------------------------------------------------- staging


REQUIRED = [
    "e5.xml",
    "pytest-exit-code",
    "verdict.json",
    "evidence/collection-status.tsv",
    "evidence/runner.txt",
    "evidence/independent_stop.json",
]


def _raw(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    ev = raw / "evidence"
    ev.mkdir(parents=True)
    (raw / "e5.xml").write_text('<testsuites><testcase classname="a" name="b"/></testsuites>')
    (raw / "pytest-exit-code").write_text("0\n")
    (raw / "verdict.json").write_text(json.dumps(samples.VERDICT_JSON))  # D33: typed
    (ev / "runner.txt").write_text("kernel: L\ncgroup fs: cgroup2fs\npid 1: systemd\ndocker: 28\n")
    (ev / "independent_stop.json").write_text(json.dumps(samples.INDEPENDENT_STOP))
    (ev / "collection-status.tsv").write_text(
        "runner.txt\tcollected\t-\nindependent_stop.json\tcollected\t-\n"
    )
    return raw


def _stage(tmp_path: Path, raw: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-I",
            str(STAGE),
            "--raw",
            str(raw),
            "--publish",
            str(tmp_path / "publish"),
            *(a for r in REQUIRED for a in ("--required", r)),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _complete(tmp_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(STAGE), "--check-complete", str(tmp_path / "publish")],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def _manifest(tmp_path: Path) -> dict[str, object]:
    doc: dict[str, object] = json.loads((tmp_path / "publish" / "manifest.json").read_text())
    return doc


def test_complete_and_valid_evidence_is_publishable_and_complete(tmp_path: Path) -> None:
    done = _stage(tmp_path, _raw(tmp_path))
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["evidence_complete"] is True
    manifest = _manifest(tmp_path)
    assert (manifest["publishable"], manifest["evidence_complete"]) == (True, True)
    assert _complete(tmp_path).returncode == 0


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (
            (
                "evidence/collection-status.tsv",
                "runner.txt\tfailed\texit-1\nindependent_stop.json\tcollected\t-\n",
            ),
            "collection-failed:exit-1",
        ),  # the file exists, but its command failed
        (("evidence/independent_stop.json", "{not json"), "invalid-format-or-content"),
        (("evidence/runner.txt", "kernel: L\n"), "invalid-format-or-content"),  # keys missing
        (("pytest-exit-code", "abc\n"), "invalid-format-or-content"),
        (
            ("evidence/collection-status.tsv", "independent_stop.json\tcollected\t-\n"),
            "no-collection-status",
        ),  # runner.txt has no recorded outcome
    ],
)
def test_failed_unparsable_or_unrecorded_evidence_is_publishable_but_not_complete(
    tmp_path: Path, change: tuple[str, str], reason: str
) -> None:
    raw = _raw(tmp_path)
    (raw / change[0]).write_text(change[1])
    done = _stage(tmp_path, raw)
    assert done.returncode == 0, done.stderr  # safe to publish as diagnostics
    manifest = _manifest(tmp_path)
    assert manifest["publishable"] is True
    assert manifest["evidence_complete"] is False
    invalid = manifest["invalid"]
    assert isinstance(invalid, list)
    assert reason in [e["reason"] for e in invalid]
    complete = _complete(tmp_path)
    assert complete.returncode != 0
    assert "invalid evidence" in complete.stdout


def test_a_published_file_changed_after_the_check_fails_completeness(tmp_path: Path) -> None:
    assert _stage(tmp_path, _raw(tmp_path)).returncode == 0
    (tmp_path / "publish" / "evidence" / "runner.txt").write_text("changed\n")
    (tmp_path / "publish" / "evidence" / "extra.txt").write_text("unlisted\n")
    complete = _complete(tmp_path)
    assert complete.returncode != 0
    assert "published-file-changed" in complete.stdout
    assert "unlisted-file-published" in complete.stdout


@pytest.mark.parametrize("name", [f"evidence/{FAKE_TOKEN}.txt", "evidence/bad name.txt"])
def test_a_secret_like_or_unsafe_file_name_publishes_nothing_and_is_not_shown(
    tmp_path: Path, name: str
) -> None:
    raw = _raw(tmp_path)
    (raw / name).write_text("harmless\n")
    done = _stage(tmp_path, raw)
    assert done.returncode != 0
    assert not (tmp_path / "publish").exists()
    assert FAKE_TOKEN not in done.stdout + done.stderr
    assert "bad name" not in done.stdout + done.stderr
    assert re.fullmatch(
        r"staging refused, nothing is published: \d+ findings \([a-z0-9, -]+\)\n", done.stderr
    ), done.stderr


def test_a_staging_failure_shows_only_the_exception_class(tmp_path: Path) -> None:
    raw = _raw(tmp_path)
    secret_file = tmp_path / f"missing-{FAKE_TOKEN}.key"
    done = subprocess.run(
        [
            sys.executable,
            "-I",
            str(STAGE),
            "--raw",
            str(raw),
            "--publish",
            str(tmp_path / "publish"),
            "--secret-file",
            str(secret_file),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 2
    assert done.stderr == "staging refused, nothing is published: FileNotFoundError\n"
    assert not (tmp_path / "publish").exists()
