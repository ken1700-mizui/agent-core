"""E-5 (D25): stage only checked diagnostics for upload.

The E-5 job writes its results and evidence to a RAW directory, which is never
uploaded. This script copies into a separate PUBLISH directory only files that:

- are regular files (no links, no special files) of an allowed kind and size;
- are UTF-8 text without NUL (anything unscannable is refused);
- pass the repository's secret scan rules (``tools/secret_scan.py``);
- do not contain the content of any key file given with ``--secret-file``
  (read here, never printed).

Any finding, and any failure of the staging itself, publishes NOTHING: the
PUBLISH directory is removed and the exit code is non-zero (the workflow's
upload runs only after a successful staging). Findings are named by file and
rule, never shown. ``manifest.json`` lists the published files (with SHA-256),
the files left out (not an allowed kind) and the required items that are
missing; ``--check-complete`` fails while anything required is missing, so
missing evidence never counts as success.

Standard library only; run with ``python -I``.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/ (secret_scan)

import secret_scan

ALLOWED = ("*.txt", "*.json", "*.jsonl", "*.tsv", "*.xml", "*.log", "*.service", "pytest-exit-code")
MAX_FILE_BYTES = 5 * 1024 * 1024


class StagingRefusedError(Exception):
    pass


def _secrets(paths: list[Path]) -> list[bytes]:
    found = []
    for path in paths:
        data = path.read_bytes().strip()
        if len(data) >= 16:
            found.append(data)
    return found


def _walk(raw: Path) -> list[Path]:
    if not raw.is_dir() or raw.is_symlink():
        raise StagingRefusedError(f"the raw directory is not a directory: {raw}")
    return sorted(p for p in raw.rglob("*") if not p.is_dir() or p.is_symlink())


def stage(
    raw: Path, publish: Path, secret_files: list[Path], required: list[str]
) -> dict[str, object]:
    if publish.exists():
        raise StagingRefusedError("the publish directory exists already")
    secrets = _secrets(secret_files)
    findings: list[str] = []
    accepted: list[tuple[str, bytes]] = []
    left_out: list[str] = []
    for path in _walk(raw):
        relative = path.relative_to(raw).as_posix()
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode):
            findings.append(f"{relative}: not-a-regular-file")
            continue
        if not any(fnmatch.fnmatchcase(path.name, pattern) for pattern in ALLOWED):
            left_out.append(relative)
            continue
        if info.st_size > MAX_FILE_BYTES:
            findings.append(f"{relative}: too-large")
            continue
        data = path.read_bytes()
        for finding in secret_scan.scan_content(relative, data):
            findings.append(f"{relative}:{finding.line}: {finding.rule}")
        if any(secret in data for secret in secrets):
            findings.append(f"{relative}: key-file-content")
        accepted.append((relative, data))
    if findings:
        raise StagingRefusedError("not published: " + "; ".join(findings))
    present = {name for name, _ in accepted}
    manifest: dict[str, object] = {
        "status": "checked",
        "files": [{"path": n, "sha256": hashlib.sha256(d).hexdigest()} for n, d in accepted],
        "left_out": left_out,
        "missing": [item for item in required if item not in present],
        "rules": [rule for rule, _ in secret_scan.RULES] + ["key-file-content"],
    }
    try:
        publish.mkdir(parents=True)
        for name, data in accepted:
            target = publish / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        (publish / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
    except OSError:
        shutil.rmtree(publish, ignore_errors=True)
        raise
    return manifest


def check_complete(publish: Path) -> list[str]:
    """What prevents success: no checked manifest, or missing required items."""
    try:
        manifest = json.loads((publish / "manifest.json").read_text())
    except (OSError, ValueError):
        return ["no checked manifest (nothing was staged)"]
    if manifest.get("status") != "checked":
        return ["the manifest is not checked"]
    return [f"missing evidence: {item}" for item in manifest.get("missing", [])]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="stage_artifacts")
    parser.add_argument("--raw", type=Path)
    parser.add_argument("--publish", type=Path)
    parser.add_argument("--secret-file", type=Path, action="append", default=[])
    parser.add_argument("--required", action="append", default=[])
    parser.add_argument("--check-complete", type=Path)
    args = parser.parse_args(argv)
    if args.check_complete is not None:
        problems = check_complete(args.check_complete)
        for problem in problems:
            print(f"E-5 not successful: {problem}")
        return 1 if problems else 0
    if args.raw is None or args.publish is None:
        parser.error("--raw and --publish are required")
    try:
        manifest = stage(args.raw, args.publish, args.secret_file, args.required)
    except (StagingRefusedError, OSError, secret_scan.ScanError) as exc:
        shutil.rmtree(args.publish, ignore_errors=True)
        print(f"staging refused, nothing is published: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"published": len(manifest["files"]), "missing": manifest["missing"]}))  # type: ignore[arg-type]
    return 0


if __name__ == "__main__":
    sys.exit(main())
