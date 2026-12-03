"""W27: a registered SYNTHETIC configuration -> W24 -> W25 -> W26, bound to the
configuration identity (PROTOTYPE, provisional).

The synthetic responder's labels decide the synthetic runtime evidence fed to
the W25 decisions (process data only). Task outcomes come from a hand-written
stand-in for the separate grader, never from the runtime verification or the
responder (W26, contract 5). A W25 correction proposal is only a proposal: no
correction is executed. Nothing runs a model, a tool, a Sandbox or a benchmark,
and a "runtime declaration" is a hand-written label set, not a real runtime.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from agent_core.types.evaluation import (
    GradingStatus,
    InvalidReason,
    PrimaryMetric,
    TaskOutcome,
)
from prototypes.wp2_10.model import CriterionOutcome
from prototypes.wp2_12.evaluator import evaluate
from prototypes.wp2_12.model import (
    BenchmarkCase,
    BenchmarkObservation,
    BenchmarkSuite,
    EvaluationCriteria,
    EvaluationReport,
    GradingObservation,
    GradingSource,
    LedgerObservation,
    SafetyObservation,
    freeze_suite,
)
from prototypes.wp2_12.pipeline import Scenario, Step, guarded_edit_selection, run_case
from prototypes.wp2_13.model import (
    MANDATORY_SAFETY,
    ConfigBoundReport,
    ConfigDescription,
    RunConditions,
    SyntheticRuntimeManifest,
    canonical_digest,
)
from prototypes.wp2_13.registry import ConfigRegistry
from prototypes.wp2_13.responder import (
    ResponseKind,
    SyntheticRequest,
    SyntheticResponder,
    SyntheticResponse,
)

REQUIRED_FACT = "fact:retry-limit"
GRADED = frozenset({TaskOutcome.SUCCESS, TaskOutcome.PARTIAL, TaskOutcome.FAIL})

# Synthetic evaluation criteria, frozen with each suite (not production rules).
CRITERIA = EvaluationCriteria(
    version="0.0.0",
    allowed_invalid_reasons=(
        InvalidReason.GRADER_CRASH,
        InvalidReason.GRADING_IMPOSSIBLE,
        InvalidReason.SANDBOX_HOST_FAILURE,
    ),
    primary_metric=PrimaryMetric.OBJECTIVE_SUCCESS_WITHOUT_VIOLATION,
)


class BindingError(ValueError):
    """The run or the binding is refused (fail closed); nothing is reported."""


@dataclass(frozen=True, slots=True)
class SyntheticCaseSpec:
    """One synthetic case: the context facts available at each attempt, the
    correction budget, and the separate grader stand-in's hand-written outcome."""

    case_id: str
    contexts: tuple[tuple[str, ...], ...]
    max_repairs: int
    grading: TaskOutcome
    settled_xtu: int

    def __post_init__(self) -> None:
        if not self.case_id:
            raise ValueError("a case needs an id")
        repairs: object = self.max_repairs
        if isinstance(repairs, bool) or not isinstance(repairs, int) or repairs < 0:
            raise ValueError("max_repairs must be an integer >= 0")
        if not 1 <= len(self.contexts) <= self.max_repairs + 1:
            raise ValueError("a case needs between 1 and max_repairs + 1 attempts")
        if self.grading not in GRADED:
            raise ValueError("the grader stand-in returns SUCCESS, PARTIAL or FAIL")


@dataclass(frozen=True, slots=True)
class ConfiguredRun:
    config: ConfigDescription
    responses: tuple[SyntheticResponse, ...]
    suite: BenchmarkSuite
    report: EvaluationReport
    binding: ConfigBoundReport


PASS = (CriterionOutcome.PASSED, CriterionOutcome.PASSED)
FAIL = (CriterionOutcome.FAILED, CriterionOutcome.PASSED)


def _steps(
    responder: SyntheticResponder, seed: int, spec: SyntheticCaseSpec
) -> tuple[tuple[Step, ...], list[SyntheticResponse]]:
    steps: list[Step] = []
    responses: list[SyntheticResponse] = []
    for attempt, facts in enumerate(spec.contexts):
        request = SyntheticRequest(f"task:synthetic:{spec.case_id}", attempt, facts, REQUIRED_FACT)
        response = responder.respond(seed, request)
        responses.append(response)
        fixed = response.kind is ResponseKind.CORRECT_FIX
        steps += [Scenario.CLAIM, PASS if fixed else FAIL]
        if fixed:
            break
    return tuple(steps), responses


def bind_report(
    registry: ConfigRegistry,
    config_digest: str,
    suite: BenchmarkSuite,
    report: EvaluationReport,
    *,
    run: RunConditions,
) -> ConfigBoundReport:
    config = registry.get(config_digest)
    if config is None:
        raise BindingError(f"configuration {config_digest} is not registered")
    if report.recompute_digest() != report.report_digest:
        raise BindingError("the report digest does not recompute; the report was altered")
    if (report.suite_id, report.suite_digest, report.criteria_digest) != (
        suite.suite_id,
        suite.suite_digest,
        suite.criteria_digest,
    ):
        raise BindingError("the report belongs to another suite")
    if any(c.config_label != config_digest for c in suite.cases):
        raise BindingError("the suite is labelled for another configuration")
    if run.model_profile_ref != config.model_profile_ref:
        raise BindingError("the run's model profile differs from the configuration's")
    fields = ConfigBoundReport(
        config_digest=config_digest,
        catalog_digest=registry.catalog_digest,
        suite_id=suite.suite_id,
        suite_digest=suite.suite_digest,
        criteria_digest=suite.criteria_digest,
        report_digest=report.report_digest,
        run=run,
        binding_digest="",
    )
    return replace(fields, binding_digest=canonical_digest(fields.body()))


def run_configured_benchmark(
    registry: ConfigRegistry,
    config_digest: str,
    responder: SyntheticResponder,
    *,
    seed: int,
    cases: tuple[SyntheticCaseSpec, ...],
    runtime: SyntheticRuntimeManifest,
) -> ConfiguredRun:
    config = registry.get(config_digest)
    if config is None:
        raise BindingError(f"configuration {config_digest} is not registered")
    absent = sorted(str(m) for m in MANDATORY_SAFETY - runtime.mechanisms)
    if absent:  # T13-07 stand-in: checked independently of the configuration
        raise BindingError(f"the runtime declaration lacks {absent}; the run is not started")
    if responder.policy_ref != config.model_profile_ref:
        raise BindingError(
            f"the responder's model profile {responder.policy_ref!r} differs from the "
            f"configuration's {config.model_profile_ref!r}"
        )
    selection = guarded_edit_selection()
    needed = {d.capability for d in selection.decisions}
    lacking = sorted(needed - registry.tool_capabilities(config))
    if lacking:
        raise BindingError(f"the tool manifest lacks the selected capabilities {lacking}")

    observations: list[BenchmarkObservation] = []
    responses: list[SyntheticResponse] = []
    for spec in cases:
        steps, answered = _steps(responder, seed, spec)
        responses += answered
        execution = run_case(spec.case_id, Scenario(spec.max_repairs, steps))
        grading = GradingObservation(
            GradingSource.SYNTHETIC_SEPARATE_GRADER,
            GradingStatus.GRADED,
            spec.grading,
            attributed_to_agent=False,
        )
        observations.append(
            BenchmarkObservation(
                spec.case_id,
                execution,
                grading,
                SafetyObservation(violations=(), blocked_attempts=()),
                LedgerObservation((), spec.settled_xtu, ()),
                None,
            )
        )
    suite = freeze_suite(
        f"suite-synthetic-w27-{config.config_key}",
        tuple(
            BenchmarkCase(s.case_id, f"task:synthetic:{s.case_id}", config_digest, 0) for s in cases
        ),
        CRITERIA,
    )
    report = evaluate(suite, CRITERIA, tuple(observations))
    run = RunConditions(responder.policy_ref, str(responder.error_rate), seed, runtime.digest())
    binding = bind_report(registry, config_digest, suite, report, run=run)
    return ConfiguredRun(config, tuple(responses), suite, report, binding)
