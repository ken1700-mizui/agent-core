"""W24 PROTOTYPE of WP2-09 tool selection: a demonstration.

Prints, as JSON, two synthetic scenarios: the task input, the candidate tool
descriptions, the grant and availability report, and the structured
selection result with its reasons. Nothing is executed: the output is a
PROPOSAL only. Run from the repository root:

    PYTHONPATH=src:tests python -B -m prototypes.wp2_09.demo
"""

from __future__ import annotations

import json
from typing import Any

from agent_core.types.tools import ToolEffectClass, ToolPermission
from prototypes.wp2_09.catalog import MockGrant, mock_catalog, mock_grant
from prototypes.wp2_09.model import Availability, TaskInput, TaskStep
from prototypes.wp2_09.selector import select_tools

NOTICE = (
    "W24 provisional prototype (mock demonstration). Not WP2-09, not accepted, not connected "
    "to the execution path. A selection is a proposal and never authorizes an execution."
)


def _scenario(
    name: str, task: TaskInput, grant: MockGrant, availability: dict[str, Availability]
) -> dict[str, Any]:
    tools = mock_catalog()
    result = select_tools(task, tools, grant, availability)
    return {
        "name": name,
        "task": task.as_dict(),
        "candidate_tools": [t.as_dict() for t in tools],
        "grant": sorted(f"{p.tool_id}@{p.version}" for p in grant.tools),
        "availability": {k: str(v) for k, v in sorted(availability.items())},
        "result": result.as_dict(),
    }


def build() -> dict[str, Any]:
    available = {t.key: Availability.AVAILABLE for t in mock_catalog()}
    investigation = TaskInput(
        task_id="demo-investigate-retry-limit",
        goal="find where the retry limit is defined, read it, and run the unit tests",
        steps=(TaskStep("s1", "search"), TaskStep("s2", "read_range"), TaskStep("s3", "run_tests")),
        permitted_permissions=frozenset({ToolPermission.FILE_READ}),
        permitted_effects=frozenset({ToolEffectClass.READ_ONLY}),
    )
    degraded = {**available, "read_range@1.1.0": Availability.SELF_DIAGNOSTIC_FAILED}
    edit = TaskInput(
        task_id="demo-raise-retry-limit",
        goal="find the retry limit and change it, guarded by the file's expected state",
        steps=(TaskStep("s1", "search"), TaskStep("s2", "edit")),
        permitted_permissions=frozenset({ToolPermission.FILE_READ, ToolPermission.FILE_WRITE}),
        permitted_effects=frozenset({ToolEffectClass.READ_ONLY, ToolEffectClass.IDEMPOTENT}),
    )
    return {
        "notice": NOTICE,
        "scenarios": [
            _scenario(
                "read_only_investigation", investigation, mock_grant(exclude=("edit",)), degraded
            ),
            _scenario("guarded_edit", edit, mock_grant(), available),
        ],
    }


def main() -> None:
    print(json.dumps(build(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
