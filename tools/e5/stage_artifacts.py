"""E-5 (D25, D26): stage only checked diagnostics for upload.

The E-5 job writes its results and evidence to a RAW directory, which is never
uploaded. This script copies into a separate PUBLISH directory only files that:

- have a safe name (letters, digits, ``._-``, ``/`` between parts; D26: a name
  could carry a secret too, so a bad name is refused without being shown);
- are regular files (no links, no special files) of an allowed kind and size;
- are UTF-8 text without NUL (anything unscannable is refused);
- pass the repository's secret scan rules (``tools/secret_scan.py``);
- do not contain the content of any key file given with ``--secret-file``
  (read here, never printed).

Any finding, and any failure of the staging itself, publishes NOTHING: the
PUBLISH directory is removed and the exit code is non-zero (the workflow's
upload runs only after a successful staging). The scan is a safeguard, not a
proof: it cannot detect every possible secret.

Two separate outcomes (D26):

- **publishable**: the staging passed (``manifest.json`` ``status: checked``).
  It says the files were checked, nothing about E-5 passing.
- **evidence_complete**: every required item is present, its collection
  succeeded (``evidence/collection-status.tsv``: ``collected``, not
  ``failed``) and its format and content are valid (``VALIDATORS``). Missing,
  failed or unparsable items are listed with fixed reason codes and are never
  counted as collected. ``--check-complete`` fails while evidence is not
  complete or a published file does not match its recorded SHA-256.

E-5 passing is a third, separate outcome (``tools/e5/check_results.py``).

Output: counts and fixed rule or reason codes only; never a file's content, a
file name from the raw directory, or an exception's text (only its class).
Standard library only; run with ``python -I``.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/ (secret_scan)

import secret_scan

ALLOWED = ("*.txt", "*.json", "*.jsonl", "*.tsv", "*.xml", "*.log", "*.service", "pytest-exit-code")
MAX_FILE_BYTES = 5 * 1024 * 1024
SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")
STATUS_FILE = "evidence/collection-status.tsv"


class StagingRefusedError(Exception):
    def __init__(self, rules: list[str]) -> None:
        super().__init__(f"{len(rules)} findings")
        self.rules = rules


# ---------------------------------------------------------------- validators (format and content)


def _non_empty(data: bytes) -> bool:
    return bool(data.strip())


def _int(data: bytes) -> bool:
    return data.decode().strip().lstrip("-").isdigit()


def _status(data: bytes) -> bool:
    rows = [r.split("\t") for r in data.decode().splitlines() if r]
    return bool(rows) and all(len(r) == 3 and r[1] in ("collected", "failed") for r in rows)


# ---------------------------------------------------------------- D33: typed content

# A type spec: a Python type, a tuple of them (``NONE`` for null), a nested
# dict spec (an object with those keys and types), or ``[spec]`` (a list whose
# items all match). ``bool`` is never accepted where ``int`` is asked.
NONE = type(None)
Spec = Any


def _matches(value: Any, spec: Spec) -> bool:
    if isinstance(spec, dict):
        return isinstance(value, dict) and all(
            k in value and _matches(value[k], v) for k, v in spec.items()
        )
    if isinstance(spec, list):
        return isinstance(value, list) and all(_matches(item, spec[0]) for item in value)
    kinds = spec if isinstance(spec, tuple) else (spec,)
    if isinstance(value, bool):
        return bool in kinds
    return isinstance(value, kinds)


def _json_typed(spec: dict[str, Spec]) -> Callable[[bytes], bool]:
    def check(data: bytes) -> bool:
        return _matches(json.loads(data), spec)

    return check


def _jsonl_typed(spec: dict[str, Spec]) -> Callable[[bytes], bool]:
    def check(data: bytes) -> bool:
        rows = [json.loads(r) for r in data.decode().splitlines() if r.strip()]
        return bool(rows) and all(_matches(r, spec) for r in rows)

    return check


def _lines_valued(*prefixes: str) -> Callable[[bytes], bool]:
    """Each prefix starts a line with a value after it."""

    def check(data: bytes) -> bool:
        lines = data.decode().splitlines()
        return all(
            any(line.startswith(p) and line[len(p) :].strip() for line in lines) for p in prefixes
        )

    return check


UNIT_STOP_RESTART = (  # D34, D36: the stop and restart settings systemd uses
    "KillMode",
    "KillSignal",
    "TimeoutStopUSec",
    "SendSIGKILL",
    "FinalKillSignal",
    "RestartUSec",
    "WatchdogUSec",
)


def _unit_show(data: bytes) -> bool:
    shown = dict(line.split("=", 1) for line in data.decode().splitlines() if "=" in line)
    return (
        shown.get("MainPID", "").isdigit()
        and bool(shown.get("User", "").strip())
        and all(shown.get(key, "").strip() for key in UNIT_STOP_RESTART)
    )


def _process_status(data: bytes) -> bool:
    fields = {
        k: v.split() for k, _, v in (line.partition(":") for line in data.decode().splitlines())
    }
    uids, cap = fields.get("Uid", []), fields.get("CapEff", [])
    return (
        len(uids) == 4
        and all(u.isdigit() for u in uids)
        and len(cap) == 1
        and re.fullmatch(r"[0-9a-f]{16}", cap[0]) is not None
    )


def _cgroup_tree(data: bytes) -> bool:
    rows = [r.split("\t") for r in data.decode().splitlines() if r]
    return bool(rows) and all(
        len(r) == 3
        and re.fullmatch(r"\d+:\d+", r[1]) is not None
        and re.fullmatch(r"[0-7]{3,4}", r[2]) is not None
        for r in rows
    )


def _junit_typed(data: bytes) -> bool:
    root = ET.fromstring(data)  # noqa: S314
    cases = list(root.iter("testcase"))
    return bool(cases) and all(c.get("classname") and c.get("name") for c in cases)


def _pytest_log(data: bytes) -> bool:
    """A pytest summary line ("== N passed ... in 1.23s ==") is present."""
    return re.search(r"^=+ .* in [0-9.]+s.* =+$", data.decode(), re.MULTILINE) is not None


CRASH_CASE: dict[str, Spec] = {
    "verdict": {
        "passed": bool,
        "failed_checks": [str],
        "cause": str,
        "stop_sender": {  # D36; D37: the problems that made it unusable
            "status": str,
            "kind": (str, NONE),
            "reason": (str, NONE),
            "problems": [str],
        },
    },
    # D36: the kernel signal observation (parsed events of the traced PIDs only)
    "signal_trace": {
        "available": bool,
        "read": bool,
        "parsed": bool,
        "lost": (int, NONE),
        "cleaned_up": bool,
        "events": [dict],
    },
    # D39-R01: the facts the record's completeness is judged on (recomputable)
    "trace_completeness": {
        "facts_recorded": bool,
        "complete": bool,
        "lost": (int, NONE),
        "problems": [str],
        "cpus": (dict, NONE),
        "header": (dict, NONE),
        "per_cpu": [dict],
        "events_parsed": (int, NONE),
        "events_by_cpu": [dict],
    },
    "trace_ids": {  # D37: bound to the Receipt, container and PID judged
        "receipt": str,
        "container_id": str,
        "container_pid": int,
        "container_init_threads": [dict],
        "systemd_tids": [int],
        "old_ds_main": int,
        "old_ds_tids": [int],
        "new_ds_threads": [dict],
    },
    "events": [dict],
    "journal_unit_lines": [str],
    "clocks_at_kill": {"monotonic_ns": int, "boottime_ns": int, "realtime_ns": int},
    "cgroup_before": dict,
    "cgroup_after": (dict, NONE),
}

VALIDATORS: dict[str, Callable[[bytes], bool]] = {
    "e5.xml": _junit_typed,
    "pytest.log": _pytest_log,
    "pytest-exit-code": _int,
    "verdict.json": _json_typed(
        {
            "success": bool,
            "problem_codes": [str],
            "expected": int,
            "ran": int,
            "passed": int,
            "failed": [str],
            "skipped": [str],
            "not_run": [str],
            "pytest_exit": (int, NONE),
            "a1": str,
            "supervised_docker": str,
            "independent_stop": str,
        }
    ),
    STATUS_FILE: _status,
    "evidence/runner.txt": _lines_valued("kernel: ", "cgroup fs: ", "pid 1: ", "docker: "),
    "evidence/supervisor-unit.txt": _unit_show,
    "evidence/supervisor-process.txt": _process_status,
    "evidence/supervisor-cgroup-tree.tsv": _cgroup_tree,
    "evidence/supervisor-record-events.jsonl": _jsonl_typed({"seq": int, "event": dict}),
    "evidence/a1-ready.json": _json_typed(
        {"uid": int, "unit_cgroup": str, "parent": str, "outside": dict}
    ),
    "evidence/a1-result.json": _json_typed(
        {"parent_kill": str, "populated_before": bool, "populated_after": bool}
    ),
    "evidence/placement.json": _json_typed(
        {"receipt": str, "container": str, "pid": int, "cgroup_parent": str, "proc_cgroup": str}
    ),
    "evidence/independent_stop.json": _json_typed(
        {
            "deadline_check": {
                "passed": bool,
                "wait_outcome": str,
                "request_after_registration_ms": (int, NONE),
                "confirmation_after_request_ms": (int, NONE),
            },
            "events": [dict],
            "state": dict,
        }
    ),
    "evidence/supervisor_crash.json": _json_typed(
        {"stopped_by": str, "final_state": dict, "states": [str]}
    ),
    # D28, D32, D33: the judged evidence of the fixed tests. These check the
    # format and the types only: whether the evidence meets the safety
    # conditions is the verdict inside it, judged by the tests.
    "evidence/natural_exit.json": _json_typed(
        {"verdict": {"outcome": str}, "state": dict, "events": [dict]}
    ),
    "evidence/ds_restart.json": _json_typed(
        {
            "verdict": {"deadline_restored": bool, "abnormal_exit": bool, "stop_kind": str},
            "events": [dict],
            "seq_before_kill": int,
        }
    ),
    "evidence/supervisor_crash_main.json": _json_typed(CRASH_CASE),
    "evidence/supervisor_crash_unit.json": _json_typed(CRASH_CASE),
}


def _valid(name: str, data: bytes) -> bool:
    check = VALIDATORS.get(name, _non_empty)
    try:
        return bool(check(data))
    except (ValueError, ET.ParseError, UnicodeDecodeError):
        return False  # unparsable: never counted as collected


# ---------------------------------------------------------------- staging


def _secrets(paths: list[Path]) -> list[bytes]:
    found = []
    for path in paths:
        data = path.read_bytes().strip()
        if len(data) >= 16:
            found.append(data)
    return found


def _walk(raw: Path) -> list[Path]:
    if not raw.is_dir() or raw.is_symlink():
        raise StagingRefusedError(["raw-directory-unusable"])
    return sorted(p for p in raw.rglob("*") if not p.is_dir() or p.is_symlink())


def _collection_status(accepted: dict[str, bytes]) -> dict[str, tuple[str, str]]:
    data = accepted.get(STATUS_FILE)
    if data is None or not _valid(STATUS_FILE, data):
        return {}
    status = {}
    for row in data.decode().splitlines():
        name, state, reason = row.split("\t")
        status["evidence/" + name] = (state, reason)
    return status


def _judge_required(
    accepted: dict[str, bytes], required: list[str]
) -> tuple[list[str], list[dict[str, str]]]:
    status = _collection_status(accepted)
    missing: list[str] = []
    invalid: list[dict[str, str]] = []
    for item in required:
        state = status.get(item)
        if item not in accepted:
            missing.append(item)
        elif state is not None and state[0] != "collected":
            invalid.append({"item": item, "reason": f"collection-{state[0]}:{state[1]}"})
        elif item.startswith("evidence/") and item != STATUS_FILE and state is None:
            invalid.append({"item": item, "reason": "no-collection-status"})
        elif not _valid(item, accepted[item]):
            invalid.append({"item": item, "reason": "invalid-format-or-content"})
    return missing, invalid


def stage(
    raw: Path, publish: Path, secret_files: list[Path], required: list[str]
) -> dict[str, object]:
    if publish.exists():
        raise StagingRefusedError(["publish-directory-exists"])
    secrets = _secrets(secret_files)
    findings: list[str] = []
    accepted: dict[str, bytes] = {}
    left_out: list[str] = []
    for path in _walk(raw):
        relative = path.relative_to(raw).as_posix()
        if not SAFE_NAME.fullmatch(relative) or ".." in relative.split("/"):
            findings.append("unsafe-file-name")  # the name itself is never shown
            continue
        if secret_scan.scan_text(relative):
            findings.append("secret-like-file-name")
            continue
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode):
            findings.append("not-a-regular-file")
            continue
        if not any(fnmatch.fnmatchcase(path.name, pattern) for pattern in ALLOWED):
            left_out.append(relative)  # a safe name of our own: listed, not copied
            continue
        if info.st_size > MAX_FILE_BYTES:
            findings.append("too-large")
            continue
        data = path.read_bytes()
        findings.extend(f.rule for f in secret_scan.scan_content(relative, data))
        if any(secret in data for secret in secrets):
            findings.append("key-file-content")
        accepted[relative] = data
    if findings:
        raise StagingRefusedError(findings)
    missing, invalid = _judge_required(accepted, required)
    manifest: dict[str, object] = {
        "status": "checked",
        "publishable": True,
        "evidence_complete": not missing and not invalid,
        "files": [
            {"path": n, "sha256": hashlib.sha256(d).hexdigest()}
            for n, d in sorted(accepted.items())
        ],
        "left_out": left_out,
        "missing": missing,
        "invalid": invalid,
        "rules": [rule for rule, _ in secret_scan.RULES] + ["key-file-content"],
        "note": "checked against the scan rules; this cannot prove that no secret is present",
    }
    try:
        publish.mkdir(parents=True)
        for name, data in accepted.items():
            target = publish / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        (publish / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
        if verify_published(publish):  # D26: what is published is what was checked
            raise StagingRefusedError(["published-content-mismatch"])
    except BaseException:
        shutil.rmtree(publish, ignore_errors=True)
        raise
    return manifest


def verify_published(publish: Path) -> list[str]:
    """Every listed file exists with its recorded SHA-256, and nothing else is there."""
    manifest = json.loads((publish / "manifest.json").read_text())
    problems = []
    listed = {f["path"]: f["sha256"] for f in manifest["files"]}
    for name, digest in listed.items():
        path = publish / name
        if not path.is_file() or path.is_symlink():
            problems.append("published-file-missing")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            problems.append("published-file-changed")
    present = {p.relative_to(publish).as_posix() for p in publish.rglob("*") if not p.is_dir()} - {
        "manifest.json"
    }
    if present - set(listed):
        problems.append("unlisted-file-published")
    return problems


def check_complete(publish: Path) -> list[str]:
    """What prevents success, as fixed messages (D26)."""
    try:
        manifest = json.loads((publish / "manifest.json").read_text())
    except (OSError, ValueError):
        return ["no checked manifest (nothing was staged)"]
    if manifest.get("status") != "checked":
        return ["the manifest is not checked"]
    problems = verify_published(publish)
    problems += [f"missing evidence: {item}" for item in manifest.get("missing", [])]
    problems += [
        f"invalid evidence: {e['item']} ({e['reason']})" for e in manifest.get("invalid", [])
    ]
    if not manifest.get("evidence_complete") and not problems:
        problems.append("evidence not complete")
    return problems


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except Exception as exc:  # noqa: BLE001 (fails closed with a fixed message)
        print(f"staging failed: {type(exc).__name__}", file=sys.stderr)
        return 2


def _main(argv: list[str] | None) -> int:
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
    except StagingRefusedError as exc:
        shutil.rmtree(args.publish, ignore_errors=True)
        rules = ", ".join(sorted(set(exc.rules)))
        print(
            f"staging refused, nothing is published: {len(exc.rules)} findings ({rules})",
            file=sys.stderr,
        )
        return 2
    except (OSError, secret_scan.ScanError) as exc:
        shutil.rmtree(args.publish, ignore_errors=True)
        print(f"staging refused, nothing is published: {type(exc).__name__}", file=sys.stderr)
        return 2
    summary = {
        "publishable": True,
        "published": len(manifest["files"]),  # type: ignore[arg-type]
        "missing": len(manifest["missing"]),  # type: ignore[arg-type]
        "invalid": len(manifest["invalid"]),  # type: ignore[arg-type]
        "evidence_complete": manifest["evidence_complete"],
    }
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
