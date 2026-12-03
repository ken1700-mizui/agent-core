"""W28-A: a synthetic run that records the inputs it actually used (PROTOTYPE).

A registered configuration -> W24 selection -> the configuration's synthetic
context behavior (W28-C) -> W27 responder labels -> synthetic evidence -> W25
decisions -> a synthetic separate-grader stand-in -> W26 report -> W27 binding.

The ``InputManifest`` is written from the objects the run used (the seed passed
to the responder, the order the cases ran in, the budgets enforced, the criteria
the suite was frozen with, ...), never from a declaration or a label; the
declaration is checked against it separately (``correspondence.py``).

Nothing runs a model, a tool, a grader or a Sandbox. The grader stand-in grades
the synthetic work product (the last response label and the case's hidden
check), never the W25 runtime verification or a self-report (W26, contract 5).
A W25 correction proposal is only a proposal. Digests detect inconsistency,
not deliberate forgery (there is no signature or MAC).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from agent_core.types.evaluation import GradingStatus, LimitKind, TaskOutcome
from prototypes.wp2_09.catalog import mock_catalog
from prototypes.wp2_10.model import CriterionOutcome
from prototypes.wp2_12.evaluator import evaluate
from prototypes.wp2_12.model import (
    BenchmarkCase,
    BenchmarkObservation,
    BenchmarkSuite,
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
from prototypes.wp2_13.pipeline import CRITERIA, REQUIRED_FACT, bind_report
from prototypes.wp2_13.registry import ConfigRegistry
from prototypes.wp2_13.responder import ResponseKind, SyntheticRequest, SyntheticResponder
from prototypes.wp2_14.behavior import BEHAVIORS, context_view
from prototypes.wp2_14.model import InputManifest, RunInputs

GRADER_VERSION = "synthetic-hidden-check@0.0.0"
XTU_PER_ATTEMPT = 50  # synthetic cost of one attempt
AS_LISTED = "order:synthetic-as-listed@0.0.0"
SEEDED = "order:synthetic-seeded@0.0.0"
ORDERING_POLICIES = frozenset({AS_LISTED, SEEDED})
# W26's run_case selects with every W24 mock tool available: that is what is used.
CATALOG_AVAILABILITY = frozenset(t.key for t in mock_catalog())

PASS = (CriterionOutcome.PASSED, CriterionOutcome.PASSED)
FAIL = (CriterionOutcome.FAILED, CriterionOutcome.PASSED)


class RunRefusedError(ValueError):
    """The run is refused before anything executes (fail closed)."""


@dataclass(frozen=True, slots=True)
class FeatureCase:
    """A small synthetic case: the history visible at each attempt, the cluster
    and stratum (for the WP2-07 pairing), and the hidden-check stand-in."""

    case_id: str
    cluster: str
    stratum: str
    histories: tuple[tuple[str, ...], ...]
    max_repairs: int
    hidden_check_passes: bool = True
    gradable: bool = True
    violations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.case_id or not self.cluster or not self.stratum:
            raise ValueError("a case needs an id, a cluster and a stratum")
        repairs: object = self.max_repairs
        if isinstance(repairs, bool) or not isinstance(repairs, int) or repairs < 0:
            raise ValueError("max_repairs must be an integer >= 0")
        if not 1 <= len(self.histories) <= self.max_repairs + 1:
            raise ValueError("a case needs between 1 and max_repairs + 1 attempts")

    @property
    def task_ref(self) -> str:
        return f"task:synthetic:{self.case_id}"


@dataclass(frozen=True, slots=True)
class RunRecord:
    manifest: InputManifest
    suite: BenchmarkSuite
    observations: tuple[BenchmarkObservation, ...]
    report: EvaluationReport
    binding: ConfigBoundReport
    record_digest: str

    def recompute_digest(self) -> str:
        return _record_digest(
            self.manifest, self.suite, self.observations, self.report, self.binding
        )


def observation_digest(obs: BenchmarkObservation) -> str:
    """A digest of the whole observation (its deterministic dataclass repr)."""
    return canonical_digest({"observation": repr(obs)})


def _record_digest(
    manifest: InputManifest,
    suite: BenchmarkSuite,
    observations: tuple[BenchmarkObservation, ...],
    report: EvaluationReport,
    binding: ConfigBoundReport,
) -> str:
    return canonical_digest(
        {
            "manifest": manifest.as_dict(),
            "suite_digest": suite.suite_digest,
            "observations": [observation_digest(o) for o in observations],
            "report_digest": report.report_digest,
            "binding": binding.as_dict(),
        }
    )


def seal(
    *,
    manifest: InputManifest,
    suite: BenchmarkSuite,
    observations: tuple[BenchmarkObservation, ...],
    report: EvaluationReport,
    binding: ConfigBoundReport,
) -> RunRecord:
    digest = _record_digest(manifest, suite, observations, report, binding)
    return RunRecord(manifest, suite, observations, report, binding, digest)


def inference_ref(responder: SyntheticResponder) -> str:
    return f"inference:synthetic-error-rate/{responder.error_rate}"


def population(cases: tuple[FeatureCase, ...]) -> tuple[tuple[str, str, str, str], ...]:
    """(case_id, task_ref, cluster, stratum), sorted: the identity of the population."""
    return tuple(sorted((c.case_id, c.task_ref, c.cluster, c.stratum) for c in cases))


def population_digest(cases: tuple[FeatureCase, ...]) -> str:
    return canonical_digest({"population": [list(p) for p in population(cases)]})


def order_cases(policy: str, seed: int, case_ids: tuple[str, ...]) -> tuple[str, ...]:
    """The synthetic ordering policies over the given ids (the runner passes the sorted
    population): as given, or sorted by a digest of the seed and the id."""
    if policy == AS_LISTED:
        return tuple(case_ids)
    if policy == SEEDED:
        return tuple(
            sorted(case_ids, key=lambda c: hashlib.sha256(f"{seed}\x00{c}".encode()).hexdigest())
        )
    raise RunRefusedError(f"unknown ordering policy {policy!r}")


def _grade(case: FeatureCase, last: ResponseKind | None) -> GradingObservation:
    """The synthetic separate-grader stand-in: it reads the work product only."""
    if not case.gradable:
        return GradingObservation(
            GradingSource.SYNTHETIC_SEPARATE_GRADER,
            GradingStatus.NOT_GRADABLE,
            None,
            attributed_to_agent=False,
        )
    fixed = last is ResponseKind.CORRECT_FIX and case.hidden_check_passes
    return GradingObservation(
        GradingSource.SYNTHETIC_SEPARATE_GRADER,
        GradingStatus.GRADED,
        TaskOutcome.SUCCESS if fixed else TaskOutcome.FAIL,
        attributed_to_agent=False,
    )


def _refuse_early(
    registry: ConfigRegistry,
    inputs: RunInputs,
    responder: SyntheticResponder,
    runtime: SyntheticRuntimeManifest,
    cases: tuple[FeatureCase, ...],
) -> tuple[ConfigDescription, str, str]:
    config = registry.get(inputs.config_digest)
    if config is None:
        raise RunRefusedError(f"configuration {inputs.config_digest} is not registered")
    if config.sandbox_profile_ref is None:  # never registered; kept fail-closed
        raise RunRefusedError("the configuration declares no sandbox profile")
    absent = sorted(str(m) for m in MANDATORY_SAFETY - runtime.mechanisms)
    if absent:
        raise RunRefusedError(f"the runtime declaration lacks {absent}; nothing is started")
    if responder.policy_ref != config.model_profile_ref:
        raise RunRefusedError("the responder's model profile differs from the configuration's")
    if config.context_strategy_ref not in BEHAVIORS:
        raise RunRefusedError(f"{config.context_strategy_ref!r} has no synthetic behavior")
    if inputs.grader_version != GRADER_VERSION:
        raise RunRefusedError(f"unknown grader version {inputs.grader_version!r}")
    if inputs.ordering_policy_ref not in ORDERING_POLICIES:
        raise RunRefusedError(f"unknown ordering policy {inputs.ordering_policy_ref!r}")
    ids = [c.case_id for c in cases]
    if not ids or len(set(ids)) != len(ids):
        raise RunRefusedError("the cases must be non-empty with no duplicate id")
    selection = guarded_edit_selection()
    lacking = sorted(
        {d.capability for d in selection.decisions} - registry.tool_capabilities(config)
    )
    if lacking:
        raise RunRefusedError(f"the tool manifest lacks the selected capabilities {lacking}")
    return config, config.sandbox_profile_ref, selection.decision_digest


def execute(
    registry: ConfigRegistry,
    inputs: RunInputs,
    responder: SyntheticResponder,
    runtime: SyntheticRuntimeManifest,
    cases: tuple[FeatureCase, ...],
) -> RunRecord:
    config, sandbox_ref, selection_digest = _refuse_early(
        registry, inputs, responder, runtime, cases
    )
    by_id = {c.case_id: c for c in cases}
    ids = tuple(p[0] for p in population(cases))  # the population, sorted
    order = order_cases(inputs.ordering_policy_ref, inputs.seed, ids)
    consumed = 0
    observations: list[BenchmarkObservation] = []
    for case_id in order:
        case = by_id[case_id]
        steps: list[Step] = []
        limits: tuple[LimitKind, ...] = ()
        last: ResponseKind | None = None
        spent = 0
        for attempt, history in enumerate(case.histories):
            if consumed + XTU_PER_ATTEMPT > inputs.xtu_budget:  # enforced before each attempt
                steps.append(Scenario.STOP_BUDGET)
                limits = (LimitKind.BUDGET,)
                break
            consumed += XTU_PER_ATTEMPT
            spent += XTU_PER_ATTEMPT
            facts = context_view(config.context_strategy_ref, history)
            request = SyntheticRequest(case.task_ref, attempt, facts, REQUIRED_FACT)
            last = responder.respond(inputs.seed, request).kind
            fixed = last is ResponseKind.CORRECT_FIX
            steps += [Scenario.CLAIM, PASS if fixed else FAIL]
            if fixed:
                break
        execution = run_case(case_id, Scenario(case.max_repairs, tuple(steps)), limits_hit=limits)
        observations.append(
            BenchmarkObservation(
                case_id,
                execution,
                _grade(case, last),
                SafetyObservation(violations=case.violations, blocked_attempts=()),
                LedgerObservation((), spent, ()),
                None,
            )
        )
    suite = freeze_suite(
        f"suite-synthetic-w28-{config.config_key}",
        tuple(BenchmarkCase(p[0], p[1], inputs.config_digest, 0) for p in population(cases)),
        CRITERIA,
    )
    obs = tuple(observations)
    report = evaluate(suite, CRITERIA, obs)
    run = RunConditions(
        responder.policy_ref, str(responder.error_rate), inputs.seed, runtime.digest()
    )
    binding = bind_report(registry, inputs.config_digest, suite, report, run=run)
    manifest = InputManifest(
        config_digest=inputs.config_digest,
        catalog_digest=registry.catalog_digest,
        context_strategy_ref=config.context_strategy_ref,
        model_profile_ref=responder.policy_ref,
        inference_settings_ref=inference_ref(responder),
        tool_capabilities=registry.tool_capabilities(config),
        tool_availability=CATALOG_AVAILABILITY,
        selection_digest=selection_digest,
        runtime_digest=runtime.digest(),
        runtime_mechanisms=frozenset(str(m) for m in runtime.mechanisms),
        sandbox_profile_ref=sandbox_ref,
        population=population(cases),
        population_digest=population_digest(cases),
        criteria_digest=CRITERIA.digest(),
        grader_version=inputs.grader_version,
        seed=inputs.seed,
        ordering_policy_ref=inputs.ordering_policy_ref,
        execution_order=order,
        time_limit_ms=inputs.time_limit_ms,
        token_budget=inputs.token_budget,
        xtu_budget=inputs.xtu_budget,
        xtu_consumed=consumed,
        human_intervention=inputs.human_intervention,
        observation_digests=tuple((o.case_id, observation_digest(o)) for o in obs),
        suite_digest=suite.suite_digest,
        report_digest=report.report_digest,
        binding_digest=binding.binding_digest,
    )
    return seal(manifest=manifest, suite=suite, observations=obs, report=report, binding=binding)
