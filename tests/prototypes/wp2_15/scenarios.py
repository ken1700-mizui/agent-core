"""W29: the hand-written SYNTHETIC fixtures of the integrated demonstration.

Bounded, deterministic inputs only. The structured task is the W24 ``guarded_edit``
task input (the same input W26 and W28 run), so the W28 comparison stage runs the
same structured task as the lifecycle stage. Nothing here is real data.
"""

from __future__ import annotations

import dataclasses
from fractions import Fraction

from agent_core.types.evaluation import GradingStatus, TaskOutcome
from agent_core.types.tools import ToolEffectClass, ToolPermission
from prototypes.wp2_09.catalog import mock_catalog
from prototypes.wp2_09.model import Availability, TaskInput, TaskStep
from prototypes.wp2_10.model import CriterionOutcome
from prototypes.wp2_12.model import ScoringPolicy
from prototypes.wp2_12.pipeline import CRITERIA as RUNTIME_CRITERIA
from prototypes.wp2_13.model import (
    MANDATORY_SAFETY,
    ConfigDescription,
    ConfigRole,
    SyntheticRuntimeManifest,
)
from prototypes.wp2_14.model import FeatureChange, FeatureSlot
from prototypes.wp2_14.runner import GRADER_VERSION, FeatureCase
from prototypes.wp2_15.model import (
    Attempt,
    ComparisonSpec,
    ExecutionCase,
    ExecutionFixture,
    GradingCase,
    GradingFixture,
    IntegrationRequest,
    StructuredTask,
)

P, F, U = CriterionOutcome.PASSED, CriterionOutcome.FAILED, CriterionOutcome.UNKNOWN
PASS, FAIL, UNKNOWN = Attempt((P, P)), Attempt((F, P)), Attempt((U, P))

POLICY_REF = "model:synthetic-rule-policy@0.0.0"
V1, TRUNCATE = "context:v1-synthetic@0.0.0", "context:truncate-oldest@0.0.0"
RUNTIME = SyntheticRuntimeManifest("SYNTHETIC runtime declaration", frozenset(MANDATORY_SAFETY))
BASE_CONFIG = ConfigDescription(
    config_key="agent_core_synthetic",
    role=ConfigRole.AGENT_CORE,
    label="SYNTHETIC agent core description",
    model_profile_ref=POLICY_REF,
    context_strategy_ref=V1,
    planning_strategy_ref="planning:v1-synthetic@0.0.0",
    verification_strategy_ref="verification:w25-loop-synthetic@0.0.0",
    prompt_template_ref="prompt:synthetic@0.0.0",
    tool_manifest_ref="tools:w24-mock@0.0.0",
    sandbox_profile_ref="sandbox:synthetic-profile@0.0.0",
    safety_declarations=tuple(sorted(MANDATORY_SAFETY)),
)
TASK = StructuredTask(
    task=TaskInput(
        task_id="demo-raise-retry-limit",
        goal="find the retry limit and change it, guarded by the file's expected state",
        steps=(TaskStep("s1", "search"), TaskStep("s2", "edit")),
        permitted_permissions=frozenset({ToolPermission.FILE_READ, ToolPermission.FILE_WRITE}),
        permitted_effects=frozenset({ToolEffectClass.READ_ONLY, ToolEffectClass.IDEMPOTENT}),
    ),
    criteria=RUNTIME_CRITERIA,
    max_repairs=2,
    description="SYNTHETIC: raise the synthetic retry limit to 5 and record it in the changelog",
)
POLICY = ScoringPolicy(
    policy_id="synthetic-w29-example-policy",
    label="SYNTHETIC example policy (illustration only; not a production policy)",
    outcome_points={
        TaskOutcome.SUCCESS: Fraction(1),
        TaskOutcome.PARTIAL: Fraction(1, 2),
        TaskOutcome.FAIL: Fraction(0),
        TaskOutcome.TIMEOUT: Fraction(0),
        TaskOutcome.BUDGET_EXCEEDED: Fraction(0),
    },
    violation_points=Fraction(0),
)
OLD = ("fact:retry-limit", "noise:a", "noise:b")
RECENT = ("noise:a", "fact:retry-limit")


def _feature_case(case_id: str, cluster: str, history: tuple[str, ...]) -> FeatureCase:
    return FeatureCase(case_id, cluster, "s1", (history, history), 1)


POPULATION = (
    _feature_case("old_1", "c1", OLD),
    _feature_case("old_2", "c1", OLD),
    _feature_case("recent_1", "c2", RECENT),
    _feature_case("recent_2", "c2", RECENT),
)
EXECUTION_SOURCE = "synthetic-execution-fixture@0.0.0"
GRADING_SOURCE = "synthetic-independent-grader-fixture@0.0.0"


def base_request() -> IntegrationRequest:
    """The complete successful scenario: two cases. The second case's first attempt
    fails verification and gives one correction proposal; the fixture supplies a
    later synthetic observation, which is re-verified. Nothing executes a correction."""
    return IntegrationRequest(
        scenario_id="complete_successful_run",
        task=TASK,
        config=BASE_CONFIG,
        runtime=RUNTIME,
        availability={t.key: Availability.AVAILABLE for t in mock_catalog()},
        case_ids=("case_success", "case_reverified"),
        execution=ExecutionFixture(
            source_id=EXECUTION_SOURCE,
            ran_under_config_key=BASE_CONFIG.config_key,
            ran_under_model_profile_ref=POLICY_REF,
            cases=(
                ExecutionCase("case_success", (PASS,), settled_xtu=100),
                ExecutionCase("case_reverified", (FAIL, PASS), settled_xtu=200),
            ),
        ),
        grading=GradingFixture(
            source_id=GRADING_SOURCE,
            grader_version=GRADER_VERSION,
            cases=(
                GradingCase("case_success", GradingStatus.GRADED, TaskOutcome.SUCCESS),
                GradingCase("case_reverified", GradingStatus.GRADED, TaskOutcome.SUCCESS),
            ),
        ),
        scoring_policy=POLICY,
        comparison=ComparisonSpec(
            FeatureChange(FeatureSlot.CONTEXT_STRATEGY, TRUNCATE), POPULATION
        ),
    )


def with_cases(
    request: IntegrationRequest,
    *,
    max_repairs: int | None = None,
    attempts: dict[str, tuple[Attempt, ...]] | None = None,
    unresolved: dict[str, tuple[str, ...]] | None = None,
) -> IntegrationRequest:
    """A variant of a request with other attempts, unresolved attempts or budget."""
    attempts, unresolved = attempts or {}, unresolved or {}
    cases = tuple(
        dataclasses.replace(
            c,
            attempts=attempts.get(c.case_id, c.attempts),
            unresolved_attempts=unresolved.get(c.case_id, c.unresolved_attempts),
        )
        for c in request.execution.cases
    )
    task = request.task
    if max_repairs is not None:
        task = dataclasses.replace(task, max_repairs=max_repairs)
    return dataclasses.replace(
        request, task=task, execution=dataclasses.replace(request.execution, cases=cases)
    )
