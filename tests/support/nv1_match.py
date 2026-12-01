"""D59 (D57 8): NV-1 -- matching existing evidence to the 388 historical cases.

It executes nothing. For each historical node ID it decides whether a
result can be REUSED or the case must be verified again (TARGETED), from:
the execution commit, the exact collected node ID (parameters included),
the selection conditions, the per-ID result, and the changes since.

- A source function that exists is not a result; a total pass count is not a
  per-ID result; a skip is not a pass.
- Without per-ID evidence every case is TARGETED: no fewer than all 388.
- The historical outcomes (FAILED, ERROR) and classifications are never
  changed; reuse is a new, separate result for the current code.
"""

from __future__ import annotations

import csv
import hashlib
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

HISTORICAL = {
    "rows": 388,
    "outcome": {"FAILED": 137, "ERROR": 251},
    "classification": {"AREA_UNSAFE": 259, "HOME_UNSAFE": 46, "INIT_ASSERT_1_EQ_0": 83},
    "parameterized": 127,
}
MAX_JUNIT_BYTES = 32 * 1024 * 1024
REUSABLE, TARGETED = "REUSABLE", "TARGETED"


class InventoryError(Exception):
    pass


@dataclass(frozen=True)
class Case:
    nodeid: str
    outcome: str
    classification: str


def load_inventory(path: Path) -> list[Case]:
    """The historical inventory, refused unless it is exactly the recorded one."""
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    cases = [Case(r["nodeid"], r["outcome"], r["classification"]) for r in rows]
    if len(cases) != HISTORICAL["rows"] or len({c.nodeid for c in cases}) != len(cases):
        raise InventoryError("not the 388 distinct historical cases")
    if dict(Counter(c.outcome for c in cases)) != HISTORICAL["outcome"]:
        raise InventoryError("the outcomes differ from the historical record")
    if dict(Counter(c.classification for c in cases)) != HISTORICAL["classification"]:
        raise InventoryError("the classifications differ from the historical record")
    if sum("[" in c.nodeid for c in cases) != HISTORICAL["parameterized"]:
        raise InventoryError("the parameterized count differs from the historical record")
    return cases


def junit_results(path: Path) -> dict[str, str]:
    """``nodeid -> passed | failed | error | skipped`` from a pytest JUnit file."""
    if path.stat().st_size > MAX_JUNIT_BYTES:
        raise InventoryError("the JUnit file is too large")
    root = ET.parse(path).getroot()  # noqa: S314 -- see the import
    found: dict[str, str] = {}
    for case in root.iter("testcase"):
        classname, name = case.get("classname", ""), case.get("name", "")
        nodeid = classname.replace(".", "/") + ".py::" + name
        if case.find("failure") is not None:
            outcome = "failed"
        elif case.find("error") is not None:
            outcome = "error"
        elif case.find("skipped") is not None:
            outcome = "skipped"
        else:
            outcome = "passed"
        if nodeid in found:  # a duplicated ID cannot be told apart: never a pass
            outcome = "ambiguous"
        found[nodeid] = outcome
    return found


@dataclass(frozen=True)
class Evidence:
    """One run's per-ID results, made only by ``authenticate`` (D60-R11: a
    flag saying "authentic" is not authentication)."""

    commit: str
    selection: str  # the -m expression and the user it ran as
    environment_id: str  # the environment it ran in
    config_digest: str  # the pytest/dependency configuration it ran with
    results: dict[str, str]  # per collected node ID
    junit_sha256: str


ApprovedTuple = tuple[str, str, str, str, str]
"""(artifact sha256, commit, selection, environment id, config digest)."""


def authenticate(
    junit: Path,
    *,
    commit: str,
    selection: str,
    environment_id: str,
    config_digest: str,
    approved: set[ApprovedTuple],
) -> Evidence | None:
    """D62-09: the run's JUnit file, accepted only when the WHOLE tuple --
    the artifact digest bound to the commit, selection, environment and
    configuration it is claimed to come from -- is one the owner approved.
    An approved digest under another commit, selection, environment or
    configuration is not evidence (no substitution of metadata)."""
    data = junit.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if len(commit) != 40 or not (selection and environment_id and config_digest):
        return None
    if (digest, commit, selection, environment_id, config_digest) not in approved:
        return None
    return Evidence(commit, selection, environment_id, config_digest, junit_results(junit), digest)


@dataclass(frozen=True)
class Decision:
    nodeid: str
    status: str
    reason: str


def affects(path: str, test_file: str) -> bool:
    """D60-R11: anything a test's collection or run can depend on --
    product code, shared support and builders, any conftest, the pytest and
    dependency configuration, workflows, tools -- affects it. Only another
    test module or documentation does not."""
    if path == test_file:
        return True
    if path.startswith("docs/") or path.endswith(".md"):
        return False
    name = path.rsplit("/", 1)[-1]
    return not (path.startswith("tests/unit/test_") and name != "conftest.py")


def decide(
    cases: list[Case],
    evidence: Evidence | None,
    *,
    current_commit: str,
    changed_paths: set[str] | None,
    environment_id: str | None,
    config_digest: str | None,
) -> list[Decision]:
    """``changed_paths``: every file changed from the evidence's commit to
    ``current_commit`` (None: unknown -> every case TARGETED). D62-09: the
    current environment and configuration must be the evidence's (None:
    unknown -> every case TARGETED)."""
    out: list[Decision] = []
    for case in cases:
        test_file = case.nodeid.split("::", 1)[0]
        result = None if evidence is None else evidence.results.get(case.nodeid)
        if evidence is None:
            out.append(Decision(case.nodeid, TARGETED, "no authenticated per-ID evidence"))
        elif environment_id is None or environment_id != evidence.environment_id:
            out.append(Decision(case.nodeid, TARGETED, "another or an unknown environment"))
        elif config_digest is None or config_digest != evidence.config_digest:
            out.append(Decision(case.nodeid, TARGETED, "another or an unknown configuration"))
        elif result is None:
            out.append(Decision(case.nodeid, TARGETED, "not among the collected node IDs"))
        elif result != "passed":
            out.append(Decision(case.nodeid, TARGETED, f"result {result}"))
        elif evidence.commit != current_commit and changed_paths is None:
            out.append(Decision(case.nodeid, TARGETED, "changes since are unknown"))
        elif evidence.commit != current_commit and any(
            affects(p, test_file) for p in changed_paths or set()
        ):
            out.append(Decision(case.nodeid, TARGETED, "changed since the evidence"))
        else:
            out.append(Decision(case.nodeid, REUSABLE, f"passed at {evidence.commit[:12]}"))
    return out
