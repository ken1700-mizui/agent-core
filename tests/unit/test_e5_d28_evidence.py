"""D28: the evidence the fixed E-5 tests write is collected and checked for its
format; "collected" is told apart from "meets the safety conditions" (the
verdict inside it). The D25/D26 limits (allow-list, scan, manifest) are kept:
these run ``tools/e5/stage_artifacts.py`` as the workflow does."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
STAGE = ROOT / "tools" / "e5" / "stage_artifacts.py"
COLLECT = ROOT / "tools" / "e5" / "collect_evidence.sh"
NAMES = ["evidence/ds_restart.json", "evidence/natural_exit.json"]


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
        [sys.executable, "-I", str(STAGE), "--raw", str(raw), "--publish", str(tmp_path / "pub")]
        + ["--secret-file", str(key)]
        + [a for n in NAMES for a in ("--required", n)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    manifest: dict[str, object] = json.loads((tmp_path / "pub" / "manifest.json").read_text())
    return manifest


def test_the_restart_and_natural_exit_evidence_is_collected() -> None:
    text = COLLECT.read_text()
    assert "ds_restart" in text
    assert "natural_exit" in text


def test_judged_evidence_is_complete_even_when_its_verdict_is_a_failure(tmp_path: Path) -> None:
    failing = {"verdict": {"deadline_restored": False}, "events": [], "state": {}}
    manifest = _stage(
        tmp_path,
        {"evidence/ds_restart.json": failing, "evidence/natural_exit.json": failing},
    )
    # collected and well formed: complete; that it FAILS is the test's verdict
    assert manifest["evidence_complete"] is True
    assert manifest["invalid"] == []


@pytest.mark.parametrize("name", NAMES)
def test_evidence_without_its_verdict_is_invalid(tmp_path: Path, name: str) -> None:
    good: dict[str, object] = {"verdict": {}, "events": [], "state": {}}
    contents: dict[str, object] = {n: good for n in NAMES}
    contents[name] = {"events": []}  # no verdict: not the judged evidence
    manifest = _stage(tmp_path, contents)
    assert manifest["invalid"] == [{"item": name, "reason": "invalid-format-or-content"}]
    assert manifest["evidence_complete"] is False
