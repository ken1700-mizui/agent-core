"""E-5 (D22): the sandbox-e5 job's definition. Nothing here runs GitHub Actions.

- the checks job is byte-identical to the one before D22;
- sandbox-e5 runs only on a manual dispatch with an ``e5_sha``; it checks the
  running workflow's SHA and the checkout against the approved ones first;
- its only permission is ``contents: read``; no secret is used;
- upload-artifact is pinned to the commit read from the official repository;
- the outcome is decided by ``tools/e5/check_results.py`` (not pytest's exit);
- ``tools/e5/setup_host.sh`` refuses to run outside a GitHub-hosted runner.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CI = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
CHECKS_BEFORE_D22 = "4eaf330fc9708c3899564444b4b48ea00675f267c5bdadf86fa4cb5b69e77a6c"
UPLOAD_ARTIFACT = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"


def _job(name: str) -> str:
    start = CI.index(f"\n  {name}:\n") + 1
    rest = CI[start:]
    nxt = re.search(r"\n(?:  #[^\n]*\n)*  [\w-]+:\n", rest[len(name) + 4 :])
    end = len(rest) if nxt is None else nxt.start() + len(name) + 4 + 1
    return rest[:end]


def test_the_checks_job_is_unchanged() -> None:
    block = _job("checks").rstrip("\n") + "\n"
    assert hashlib.sha256(block.encode()).hexdigest() == CHECKS_BEFORE_D22


def test_sandbox_e5_runs_only_on_a_manual_dispatch_with_an_approved_sha() -> None:
    job = _job("sandbox-e5")
    assert "if: ${{ github.event_name == 'workflow_dispatch' && inputs.e5_sha != '' }}" in job
    assert 'default: ""' in CI  # an ordinary dispatch does not start E-5
    assert "github.workflow_sha" in job
    assert "ref: ${{ inputs.e5_sha }}" in job
    assert '[[ "$(git rev-parse HEAD)" == "$AGENTCORE_E5_SHA" ]]' in job


def test_sandbox_e5_has_read_only_permissions_and_no_secrets() -> None:
    job = _job("sandbox-e5")
    permissions = re.search(r"    permissions:\n((?:      .*\n)+)", job)
    assert permissions is not None
    assert permissions.group(1).strip() == "contents: read"
    assert "secrets." not in job
    assert "persist-credentials: false" in job


def test_upload_artifact_is_pinned_to_the_official_commit() -> None:
    assert UPLOAD_ARTIFACT in _job("sandbox-e5")


def test_the_outcome_is_decided_from_the_counts() -> None:
    job = _job("sandbox-e5")
    assert "tools/e5/setup_host.sh" in job
    assert "tools/e5/check_results.py" in job
    assert "--expected tools/e5/expected_e5_tests.txt" in job
    assert "continue-on-error" not in job
    decide = job.index("check_results.py")
    upload = job.index(UPLOAD_ARTIFACT)
    assert decide < upload  # the results are kept even when the decision fails
    assert "if: always()" in job[decide:]


def test_setup_host_refuses_outside_a_github_hosted_runner() -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "RUNNER_"))}
    done = subprocess.run(
        ["bash", str(ROOT / "tools/e5/setup_host.sh")],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 1
    assert "REFUSED: not inside GitHub Actions" in done.stderr
    fake = {**env, "GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "self-hosted"}
    done = subprocess.run(
        ["bash", str(ROOT / "tools/e5/setup_host.sh")],
        env=fake,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 1
    assert "not a GitHub-hosted (disposable) runner" in done.stderr


def test_e5_r01_and_r06_the_evidence_is_kept_and_the_exit_codes_are_not_lost() -> None:
    job = _job("sandbox-e5")
    tests = job.index("- name: E-5 tests")
    collect = job.index("- name: Collect the evidence")
    decide = job.index("- name: Decide from the counts")
    upload = job.index(UPLOAD_ARTIFACT)
    assert tests < collect < decide < upload
    assert "if: always()" in job[collect:decide]
    assert "pytest-exit-code" in job[tests:collect]
    assert "--pytest-exit" in job[decide:upload]
    assert "| tee" not in job[decide:upload]  # D23: tee lost the checker's exit code
    assert 'exit "$rc"' in job[decide:upload]
    assert "tools/e5/collect_evidence.sh" in job


def test_collect_evidence_refuses_outside_the_runner_and_never_reads_keys() -> None:
    script = (ROOT / "tools/e5/collect_evidence.sh").read_text()
    assert "/etc/agentcore" not in script  # the key directories are never read
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "RUNNER_"))}
    done = subprocess.run(
        ["bash", str(ROOT / "tools/e5/collect_evidence.sh"), "/nonexistent"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 1
    assert "REFUSED" in done.stderr
