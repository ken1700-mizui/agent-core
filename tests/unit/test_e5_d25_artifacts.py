"""D25: only checked diagnostics are published from an E-5 run.

The tests and the evidence collection write to a RAW directory, which is
never uploaded. ``tools/e5/stage_artifacts.py`` copies into a separate
PUBLISH directory only allowed, scanned files; the upload runs only when
staging succeeded. A secret-like finding, the content of a key file, an
unscannable file, or a failure of the staging itself publishes nothing.
Missing evidence is listed in the manifest and fails the job (never success).

No real secret is used: secret-like strings are assembled at run time so this
file itself never contains one, and the "key files" are dummy temporary files.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
STAGE = ROOT / "tools" / "e5" / "stage_artifacts.py"
REQUIRED = ["e5.xml", "pytest.log", "evidence/runner.txt"]


def _raw(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    (raw / "evidence").mkdir(parents=True)
    (raw / "e5.xml").write_text("<testsuites/>\n")
    (raw / "pytest.log").write_text("2 passed\n")
    (raw / "pytest-exit-code").write_text("0\n")
    (raw / "evidence" / "runner.txt").write_text("kernel: Linux\n")
    (raw / "evidence" / "independent_stop.json").write_text(json.dumps({"ok": True}))
    return raw


def _stage(tmp_path: Path, raw: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    key = tmp_path / "dummy.key"
    if not key.exists():
        key.write_text("ab" * 32 + "\n")  # a dummy key file, never a real one
    return subprocess.run(
        [
            sys.executable,
            "-I",
            str(STAGE),
            "--raw",
            str(raw),
            "--publish",
            str(tmp_path / "publish"),
            "--secret-file",
            str(key),
            *(a for r in REQUIRED for a in ("--required", r)),
            *extra,
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_checked_files_are_published_with_a_manifest(tmp_path: Path) -> None:
    done = _stage(tmp_path, _raw(tmp_path))
    assert done.returncode == 0, done.stderr
    publish = tmp_path / "publish"
    manifest = json.loads((publish / "manifest.json").read_text())
    assert manifest["status"] == "checked"
    assert manifest["missing"] == []
    assert sorted(f["path"] for f in manifest["files"]) == [
        "e5.xml",
        "evidence/independent_stop.json",
        "evidence/runner.txt",
        "pytest-exit-code",
        "pytest.log",
    ]
    assert (publish / "evidence" / "runner.txt").read_text() == "kernel: Linux\n"


def test_a_secret_like_finding_publishes_nothing(tmp_path: Path) -> None:
    raw = _raw(tmp_path)
    fake = "-----BEGIN " + "PRIVATE KEY-----"  # assembled: not in this file as such
    (raw / "evidence" / "supervisor-journal.txt").write_text(f"line\n{fake}\n")
    done = _stage(tmp_path, raw)
    assert done.returncode != 0
    assert not (tmp_path / "publish").exists()
    assert "private-key" in done.stderr
    assert fake not in done.stderr + done.stdout  # the finding is named, never shown


def test_the_content_of_a_key_file_publishes_nothing(tmp_path: Path) -> None:
    raw = _raw(tmp_path)
    (raw / "pytest.log").write_text("leaked " + "ab" * 32 + " here\n")  # the dummy key
    done = _stage(tmp_path, raw)
    assert done.returncode != 0
    assert not (tmp_path / "publish").exists()
    assert "key-file-content" in done.stderr


@pytest.mark.parametrize("kind", ["binary", "link"])
def test_an_unscannable_or_linked_file_publishes_nothing(tmp_path: Path, kind: str) -> None:
    raw = _raw(tmp_path)
    if kind == "binary":
        (raw / "evidence" / "blob.txt").write_bytes(b"\x00\x01\x02")
    else:
        os.symlink("/etc/hostname", raw / "evidence" / "linked.txt")
    done = _stage(tmp_path, raw)
    assert done.returncode != 0
    assert not (tmp_path / "publish").exists()


def test_files_outside_the_allow_list_are_left_out_and_listed(tmp_path: Path) -> None:
    raw = _raw(tmp_path)
    (raw / "evidence" / "core.dump").write_text("not an allowed kind\n")
    done = _stage(tmp_path, raw)
    assert done.returncode == 0, done.stderr
    manifest = json.loads((tmp_path / "publish" / "manifest.json").read_text())
    assert manifest["left_out"] == ["evidence/core.dump"]
    assert not (tmp_path / "publish" / "evidence" / "core.dump").exists()


def test_missing_evidence_is_named_and_fails_the_completeness_check(tmp_path: Path) -> None:
    raw = _raw(tmp_path)
    (raw / "evidence" / "runner.txt").unlink()
    done = _stage(tmp_path, raw)
    assert done.returncode == 0, done.stderr  # what was collected is still published
    manifest = json.loads((tmp_path / "publish" / "manifest.json").read_text())
    assert manifest["missing"] == ["evidence/runner.txt"]
    complete = subprocess.run(
        [sys.executable, "-I", str(STAGE), "--check-complete", str(tmp_path / "publish")],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert complete.returncode != 0
    assert "evidence/runner.txt" in complete.stdout


def test_a_failure_of_the_staging_itself_publishes_nothing(tmp_path: Path) -> None:
    done = _stage(tmp_path, tmp_path / "no-such-raw")
    assert done.returncode != 0
    assert not (tmp_path / "publish").exists()
    complete = subprocess.run(
        [sys.executable, "-I", str(STAGE), "--check-complete", str(tmp_path / "publish")],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert complete.returncode != 0  # no manifest: never complete


def test_the_workflow_uploads_only_the_staged_directory_after_a_good_staging() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    job = ci[ci.index("\n  sandbox-e5:\n") :]
    stage = job.index("- name: Stage the checked diagnostics")
    upload = job.index("actions/upload-artifact@")
    complete = job.index("- name: Fail when evidence is missing")
    assert stage < upload < complete
    assert "id: stage" in job[stage:upload]
    assert "if: always() && steps.stage.outcome == 'success'" in job[stage:upload]
    assert "path: ${{ runner.temp }}/e5-publish" in job[upload:]
    assert "e5-raw" not in job[upload : upload + 400]  # the raw directory is never uploaded
