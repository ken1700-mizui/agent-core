"""W24: bounded synthetic tests of the WP2-09 tool-selection PROTOTYPE.

Provisional forward development only (a mock demonstration and interface
design under the gate fallback): not WP2-09, not accepted, not connected to
the execution path. Nothing here executes a tool, a command, a model call or
a network operation. Where a test mirrors an acceptance test of the WP2-09
spec (T09-xx), it covers only the selection-side, mock part of it.
"""

from __future__ import annotations

import ast
import dataclasses
import io
import json
import random
from collections.abc import Callable
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from agent_core.types.safety import ToolPin
from agent_core.types.tools import ToolEffectClass, ToolKind, ToolPermission
from prototypes.wp2_09 import catalog as cat
from prototypes.wp2_09 import demo
from prototypes.wp2_09.model import (
    Availability,
    ReasonCode,
    Rejection,
    SelectionResult,
    SelectionStatus,
    StepDecision,
    TaskInput,
    TaskStep,
    ToolCandidate,
)
from prototypes.wp2_09.selector import select_tools

READ = frozenset({ToolPermission.FILE_READ})
READ_WRITE = frozenset({ToolPermission.FILE_READ, ToolPermission.FILE_WRITE})
READ_ONLY = frozenset({ToolEffectClass.READ_ONLY})
READ_AND_IDEMPOTENT = frozenset({ToolEffectClass.READ_ONLY, ToolEffectClass.IDEMPOTENT})


def _task(
    *capabilities: str,
    permissions: frozenset[ToolPermission] = READ,
    effects: frozenset[ToolEffectClass] = READ_ONLY,
) -> TaskInput:
    return TaskInput(
        task_id="task-1",
        goal="synthetic goal",
        steps=tuple(TaskStep(f"s{i}", c) for i, c in enumerate(capabilities, 1)),
        permitted_permissions=permissions,
        permitted_effects=effects,
    )


def _all_available() -> dict[str, Availability]:
    return {d.key: Availability.AVAILABLE for d in cat.mock_catalog()}


def _decision(result: SelectionResult, step_id: str) -> StepDecision:
    return next(d for d in result.decisions if d.step_id == step_id)


def _rejection(decision: StepDecision, key: str) -> Rejection:
    return next(r for r in decision.rejected if r.tool == key)


# ---------------------------------------------------------------- input


@pytest.mark.parametrize(
    "build",
    [
        lambda: TaskInput("", "g", (TaskStep("s1", "search"),), READ, READ_ONLY),
        lambda: TaskInput("t", "g", (), READ, READ_ONLY),
        lambda: TaskInput(
            "t", "g", (TaskStep("s1", "search"), TaskStep("s1", "edit")), READ, READ_ONLY
        ),
        lambda: TaskInput("t", "g", (TaskStep("s1", "Search Files"),), READ, READ_ONLY),
        lambda: TaskInput(
            "t",
            "g",
            (TaskStep("s1", "search"),),
            frozenset({"FILE_READ"}),  # type: ignore[arg-type]
            READ_ONLY,
        ),
    ],
)
def test_malformed_task_input_is_refused(build: Callable[[], object]) -> None:
    with pytest.raises(ValueError, match=r"task"):
        build()


def test_a_duplicate_tool_in_the_catalog_is_refused() -> None:
    tools = cat.mock_catalog()
    with pytest.raises(ValueError, match="duplicate"):
        select_tools(_task("search"), (*tools, tools[0]), cat.mock_grant(), _all_available())


# ---------------------------------------------------------------- selection


def test_capability_matching_selects_least_privileged_eligible_tools() -> None:
    result = select_tools(
        _task("search", "read_range"), cat.mock_catalog(), cat.mock_grant(), _all_available()
    )
    assert result.status is SelectionStatus.ALL_SELECTED
    assert [d.selected.pin.tool_id for d in result.decisions if d.selected] == [
        "search",
        "read_range",
    ]
    assert result.unmet == ()
    search = _decision(result, "s1")
    assert search.selected is not None
    assert search.selected.reason_code is ReasonCode.SELECTED
    assert "search" in search.selected.reason


def test_an_outranked_eligible_provider_is_rejected_with_its_rank() -> None:
    result = select_tools(
        _task("search", permissions=READ_WRITE, effects=READ_AND_IDEMPOTENT),
        cat.mock_catalog(),
        cat.mock_grant(),
        _all_available(),
    )
    decision = _decision(result, "s1")
    assert decision.selected is not None
    assert decision.selected.pin.tool_id == "search"
    outranked = _rejection(decision, "search_plus@1.0.0")
    assert outranked.reason_codes == (ReasonCode.OUTRANKED,)
    assert "search@1.0.0" in outranked.reason


def test_selection_is_deterministic_regardless_of_input_order() -> None:
    """T09-11 (mock part): the same input gives the same candidates, in order."""
    task = _task(
        "search", "read_range", "edit", permissions=READ_WRITE, effects=READ_AND_IDEMPOTENT
    )
    tools = list(cat.mock_catalog())
    pins = list(cat.mock_grant().tools)
    first = select_tools(task, tools, cat.mock_grant(), _all_available())
    rng = random.Random(24)  # noqa: S311 -- a fixed shuffle of synthetic inputs, no secret
    for _ in range(5):
        rng.shuffle(tools)
        rng.shuffle(pins)
        again = select_tools(task, tools, cat.MockGrant(tuple(pins)), _all_available())
        assert again == first
        assert again.decision_digest == first.decision_digest


# ---------------------------------------------------------------- constraints


def test_a_tool_outside_the_grant_is_never_selected() -> None:
    """T09-01 (mock part): a pin outside the grant is not in the output."""
    task = _task("edit", permissions=READ_WRITE, effects=READ_AND_IDEMPOTENT)
    grant = cat.MockGrant(tuple(p for p in cat.mock_grant().tools if p.tool_id != "edit"))
    result = select_tools(task, cat.mock_catalog(), grant, _all_available())
    decision = _decision(result, "s1")
    assert decision.selected is None
    assert ReasonCode.NOT_IN_GRANT in _rejection(decision, "edit@1.0.0").reason_codes
    assert result.status is SelectionStatus.UNSATISFIED
    assert result.unmet == ("s1",)


def test_a_grant_pin_with_another_manifest_or_artifact_is_a_mismatch() -> None:
    real = next(p for p in cat.mock_grant().tools if p.tool_id == "search")
    others = tuple(p for p in cat.mock_grant().tools if p.tool_id != "search")
    for changed in (
        real.model_copy(update={"manifest_hash": "sha256:" + "0" * 64}),
        real.model_copy(update={"artifact_hash": "sha256:" + "1" * 64}),
    ):
        result = select_tools(
            _task("search"), cat.mock_catalog(), cat.MockGrant((*others, changed)), _all_available()
        )
        decision = _decision(result, "s1")
        assert decision.selected is None
        assert ReasonCode.PIN_MISMATCH in _rejection(decision, "search@1.0.0").reason_codes


def test_a_manifest_that_no_longer_recomputes_its_hash_is_a_mismatch() -> None:
    tools = list(cat.mock_catalog())
    i = next(i for i, d in enumerate(tools) if d.key == "search@1.0.0")
    tampered = tools[i].manifest.model_copy(update={"timeout_ms": 1})  # no re-validation
    tools[i] = dataclasses.replace(tools[i], manifest=tampered)
    result = select_tools(_task("search"), tools, cat.mock_grant(), _all_available())
    decision = _decision(result, "s1")
    assert decision.selected is None
    assert ReasonCode.PIN_MISMATCH in _rejection(decision, "search@1.0.0").reason_codes


def test_permissions_and_effects_outside_the_task_are_rejected() -> None:
    result = select_tools(_task("edit"), cat.mock_catalog(), cat.mock_grant(), _all_available())
    rejection = _rejection(_decision(result, "s1"), "edit@1.0.0")
    assert ReasonCode.PERMISSION_NOT_PERMITTED in rejection.reason_codes
    assert ReasonCode.EFFECT_NOT_PERMITTED in rejection.reason_codes
    assert "FILE_WRITE" in rejection.reason
    assert result.status is SelectionStatus.UNSATISFIED


@pytest.mark.parametrize(
    ("availability", "fragment"),
    [
        (Availability.UNAVAILABLE, "unavailable"),
        (Availability.SELF_DIAGNOSTIC_FAILED, "self-diagnostic"),
        (None, "no availability report"),
    ],
)
def test_an_unavailable_tool_is_rejected_and_never_replaced_by_an_ineligible_one(
    availability: Availability | None, fragment: str
) -> None:
    """T09-08 (mock part): a failed self-diagnostic rejects the tool; a missing
    report is treated as unavailable (fail-closed)."""
    status = _all_available()
    for key in ("read_range@1.0.0", "read_range@1.1.0"):
        if availability is None:
            del status[key]
        else:
            status[key] = availability
    result = select_tools(_task("read_range"), cat.mock_catalog(), cat.mock_grant(), status)
    decision = _decision(result, "s1")
    assert decision.selected is None
    for key in ("read_range@1.0.0", "read_range@1.1.0"):
        rejection = _rejection(decision, key)
        assert ReasonCode.TOOL_UNAVAILABLE in rejection.reason_codes
        assert fragment in rejection.reason
    assert result.status is SelectionStatus.UNSATISFIED
    assert result.unmet == ("s1",)


def test_an_unavailable_newer_version_falls_back_to_an_available_eligible_one() -> None:
    status = _all_available()
    status["read_range@1.1.0"] = Availability.SELF_DIAGNOSTIC_FAILED
    result = select_tools(_task("read_range"), cat.mock_catalog(), cat.mock_grant(), status)
    decision = _decision(result, "s1")
    assert decision.selected is not None
    assert decision.selected.pin.version == "1.0.0"


def test_a_network_destination_is_rejected() -> None:
    """T09-12 (mock part): a tool with a network destination is never selected."""
    result = select_tools(_task("search"), cat.mock_catalog(), cat.mock_grant(), _all_available())
    rejection = _rejection(_decision(result, "s1"), "web_lookup@1.0.0")
    assert ReasonCode.NETWORK_DESTINATION in rejection.reason_codes


def test_out_of_scope_kinds_and_pending_decisions_are_rejected() -> None:
    result = select_tools(
        _task("run_tests", "summarize"), cat.mock_catalog(), cat.mock_grant(), _all_available()
    )
    pending = _rejection(_decision(result, "s1"), "sandboxed_command@1.0.0")
    assert pending.reason_codes == (ReasonCode.PENDING_OWNER_DECISION,)
    assert "C-1" in pending.reason
    assert "C-3" in pending.reason
    out_of_scope = _rejection(_decision(result, "s2"), "model_summarizer@1.0.0")
    assert ReasonCode.KIND_OUT_OF_SCOPE in out_of_scope.reason_codes
    assert result.status is SelectionStatus.UNSATISFIED
    assert result.unmet == ("s1", "s2")


def test_a_capability_no_tool_declares_is_unmet() -> None:
    result = select_tools(_task("deploy"), cat.mock_catalog(), cat.mock_grant(), _all_available())
    decision = _decision(result, "s1")
    assert decision.selected is None
    assert decision.rejected == ()
    assert "no tool declares" in decision.note
    assert result.unmet == ("s1",)


# ---------------------------------------------------------------- output


def test_a_candidate_carries_no_authority() -> None:
    """T09-07 (mock part): a candidate is a proposal; it has no Permit,
    reservation, receipt or token, and cannot be changed."""
    names = {f.name for f in dataclasses.fields(ToolCandidate)}
    assert names == {"step_id", "capability", "pin", "reason_code", "reason"}
    for word in ("permit", "reservation", "receipt", "token", "authority", "grant"):
        assert not any(word in n for n in names)
    result = select_tools(_task("search"), cat.mock_catalog(), cat.mock_grant(), _all_available())
    candidate = result.decisions[0].selected
    assert candidate is not None
    assert isinstance(candidate.pin, ToolPin)
    with pytest.raises(dataclasses.FrozenInstanceError):
        candidate.reason = "changed"  # type: ignore[misc]


def test_the_result_is_structured_and_its_digest_recomputes() -> None:
    result = select_tools(
        _task("search", "run_tests"), cat.mock_catalog(), cat.mock_grant(), _all_available()
    )
    data = result.as_dict()
    assert json.loads(json.dumps(data)) == data
    assert data["proposal_only"] is True
    assert set(data) == {
        "task_id",
        "status",
        "proposal_only",
        "decisions",
        "unmet",
        "screening",
        "decision_digest",
    }
    assert result.recompute_digest() == result.decision_digest
    assert {s["tool"] for s in data["screening"]} == {d.key for d in cat.mock_catalog()}


# ---------------------------------------------------------------- isolation

PROTOTYPE = Path(__file__).resolve().parent
ALLOWED_IMPORTS = {
    "__future__",
    "collections.abc",
    "dataclasses",
    "enum",
    "hashlib",
    "json",
    "re",
    "typing",
    "agent_core.types.safety",
    "agent_core.types.tools",
    "agent_core.types.values",
    "prototypes.wp2_09.catalog",
    "prototypes.wp2_09.model",
    "prototypes.wp2_09.selector",
}


def test_the_prototype_imports_nothing_that_executes_or_reaches_the_network() -> None:
    modules = sorted(p for p in PROTOTYPE.glob("*.py") if not p.name.startswith("test_"))
    assert {p.name for p in modules} == {"catalog.py", "demo.py", "model.py", "selector.py"}
    for path in modules:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                found = [node.module or ""]
            elif isinstance(node, ast.Call) and getattr(node.func, "id", "") in (
                "eval",
                "exec",
                "compile",
                "__import__",
                "open",
            ):
                pytest.fail(f"{path.name}: {node.func.id}() is not allowed")  # type: ignore[attr-defined]
            else:
                continue
            for name in found:
                assert name in ALLOWED_IMPORTS, f"{path.name} imports {name}"


def test_no_production_module_imports_the_prototype() -> None:
    src = PROTOTYPE.parents[2] / "src"
    assert src.is_dir()
    for path in src.rglob("*.py"):
        assert "prototypes" not in path.read_text(encoding="utf-8"), path


def test_the_demonstration_prints_both_structured_scenarios() -> None:
    out = io.StringIO()
    with redirect_stdout(out):
        demo.main()
    data = json.loads(out.getvalue())
    assert [s["name"] for s in data["scenarios"]] == ["read_only_investigation", "guarded_edit"]
    first, second = (s["result"] for s in data["scenarios"])
    assert first["status"] == "UNSATISFIED"
    assert first["unmet"] == ["s3"]
    assert second["status"] == "ALL_SELECTED"
    for scenario in data["scenarios"]:
        assert scenario["task"]["steps"]
        assert scenario["candidate_tools"]


def test_mock_catalog_kinds_are_as_described() -> None:
    kinds = {d.key: d.manifest.kind for d in cat.mock_catalog()}
    assert kinds["sandboxed_command@1.0.0"] is ToolKind.SANDBOXED_COMMAND
    assert kinds["model_summarizer@1.0.0"] is ToolKind.MODEL_CALL
