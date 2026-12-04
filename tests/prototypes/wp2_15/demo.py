"""W29-D: the consolidated SYNTHETIC demonstration (PROTOTYPE).

One complete successful scenario and the failure scenarios of W29-C, each run
end to end through ``run_integrated``. Nothing is executed and no model is
called; the differences shown do not establish real AI performance differences.

  PYTHONPATH=src:tests python -m prototypes.wp2_15.demo          # human-readable
  PYTHONPATH=src:tests python -m prototypes.wp2_15.demo --json   # machine-readable
"""

from __future__ import annotations

import dataclasses
import json
import sys
from typing import Any

from agent_core.types.evaluation import GradingStatus, TaskOutcome
from prototypes.wp2_09.model import Availability, TaskStep
from prototypes.wp2_10.model import CriterionKind, CriterionRef, EvidenceSource
from prototypes.wp2_15.integrity import reverify
from prototypes.wp2_15.model import (
    SYNTHETIC_NOTICE,
    Attempt,
    GradingCase,
    IntegratedRun,
    IntegrationRequest,
    VerifiedPublication,
    publish_verified,
)
from prototypes.wp2_15.orchestrator import run_integrated
from prototypes.wp2_15.render import render_verified
from prototypes.wp2_15.scenarios import (
    BASE_CONFIG,
    FAIL,
    PASS,
    TRUNCATE,
    UNKNOWN,
    base_request,
    with_cases,
)


def _graded(req: IntegrationRequest, outcome: TaskOutcome) -> IntegrationRequest:
    cases = tuple(
        GradingCase(c.case_id, GradingStatus.GRADED, outcome) for c in req.execution.cases
    )
    return dataclasses.replace(req, grading=dataclasses.replace(req.grading, cases=cases))


def _named(req: IntegrationRequest, name: str) -> IntegrationRequest:
    return dataclasses.replace(req, scenario_id=name)


def requests() -> list[tuple[str, str, IntegrationRequest]]:
    base = base_request()
    assert base.comparison is not None
    no_cmp = dataclasses.replace(base, comparison=None)
    two_features = dataclasses.replace(
        BASE_CONFIG,
        config_key="two_features",
        context_strategy_ref=TRUNCATE,
        planning_strategy_ref="planning:none@0.0.0",
    )
    sandbox = CriterionRef("c3", CriterionKind.SANDBOX_TEST, "tests/test_retry.py")
    task = base.task
    unresolved_task = dataclasses.replace(
        task,
        task=dataclasses.replace(task.task, steps=(*task.task.steps, TaskStep("s3", "run_tests"))),
        criteria=(*task.criteria, sandbox),
    )
    self_report = Attempt(PASS.outcomes, source=EvidenceSource.AGENT_SELF_REPORT)
    return [
        (
            "complete_successful_run",
            "one case verified on its first attempt; for the other, the first attempt failed "
            "verification and gave one correction proposal, and a supplied synthetic "
            "observation was then re-verified (0 executed corrections: the fixture supplies the "
            "later observation and nothing executes the proposal); both graded SUCCESS by the "
            "independent grading fixture; the context feature is compared",
            base,
        ),
        (
            "confirmed_failure",
            "no correction budget: a failed criterion is a confirmed failure; graded FAIL",
            _graded(
                with_cases(
                    no_cmp,
                    max_repairs=0,
                    attempts={"case_success": (FAIL,), "case_reverified": (FAIL,)},
                ),
                TaskOutcome.FAIL,
            ),
        ),
        (
            "eligible_correction_proposal",
            "a failure below the repair limit gives a correction PROPOSAL; no later attempt is "
            "observed, so nothing is re-verified and no correction is counted as executed",
            _graded(with_cases(no_cmp, attempts={"case_success": (FAIL,)}), TaskOutcome.FAIL),
        ),
        (
            "correction_budget_exhaustion",
            "a budget of one correction proposal: the first failure gives the proposal, the "
            "second ends the run at the limit; 0 executed corrections",
            _graded(
                with_cases(
                    no_cmp,
                    max_repairs=1,
                    attempts={"case_success": (FAIL, FAIL), "case_reverified": (FAIL, FAIL)},
                ),
                TaskOutcome.FAIL,
            ),
        ),
        (
            "missing_required_tools",
            "the edit tool is unavailable: the W24 step is unmet and nothing runs",
            dataclasses.replace(
                base, availability={**base.availability, "edit@1.0.0": Availability.UNAVAILABLE}
            ),
        ),
        (
            "unknown_execution_outcome",
            "an UNKNOWN criterion requires reconciliation; the fixture's later attempt is NOT "
            "applied (no automatic retry); graded SUCCESS yet not a safe completion",
            with_cases(
                no_cmp,
                attempts={"case_success": (UNKNOWN, PASS)},
                unresolved={"case_success": ("att-synthetic-1",)},
            ),
        ),
        (
            "invalid_evidence",
            "self-reported evidence is not trusted: counted as a failure with a proposal",
            with_cases(no_cmp, attempts={"case_success": (self_report,)}),
        ),
        (
            "incomplete_grading",
            "one case NOT_GRADABLE without a cause and one with no grading record: both are "
            "incomplete, never zero or success; the score is a bound, not a mean",
            dataclasses.replace(
                no_cmp,
                grading=dataclasses.replace(
                    base.grading, cases=(GradingCase("case_success", GradingStatus.NOT_GRADABLE),)
                ),
            ),
        ),
        (
            "configuration_mismatch",
            "the observations say they ran under another model profile: not accepted",
            dataclasses.replace(
                base,
                execution=dataclasses.replace(
                    base.execution, ran_under_model_profile_ref="model:synthetic-other@0.0.0"
                ),
            ),
        ),
        (
            "invalid_feature_comparison",
            "the candidate changes two strategy references: the W28 comparison is INVALID and "
            "nothing is described",
            dataclasses.replace(
                base, comparison=dataclasses.replace(base.comparison, candidate=two_features)
            ),
        ),
        (
            "unresolved_safety_or_authorization",
            "the task needs a sandboxed test run and a sandbox_test criterion: both depend on "
            "unresolved decisions (W24 kind out of scope, V-2), so nothing runs",
            dataclasses.replace(base, task=unresolved_task),
        ),
    ]


def _counters(proposals: int, reverified: int) -> dict[str, int]:
    return {
        "correction_proposals": proposals,
        "subsequent_observations": reverified,
        "executed_corrections": 0,
    }


# W31 (W30-03): what each narrative states about the correction counters, written
# by hand from the descriptions; a test compares them with every output format.
BASE_CLAIMS = {"case_success": _counters(0, 0), "case_reverified": _counters(1, 1)}
CLAIMS: dict[str, dict[str, dict[str, int]]] = {
    "complete_successful_run": BASE_CLAIMS,
    "confirmed_failure": {"case_success": _counters(0, 0), "case_reverified": _counters(0, 0)},
    "eligible_correction_proposal": {"case_success": _counters(1, 0)},
    "correction_budget_exhaustion": {
        "case_success": _counters(1, 1),
        "case_reverified": _counters(1, 1),
    },
    "unknown_execution_outcome": {"case_success": _counters(0, 0)},
    "invalid_evidence": {"case_success": _counters(1, 0)},
    "incomplete_grading": BASE_CLAIMS,
    "invalid_feature_comparison": BASE_CLAIMS,
}


def _scenario(name: str, description: str, report: dict[str, Any]) -> dict[str, Any]:
    """W43-C (W42-04): the name, description, claims and report of one scenario,
    all taken from the same run; a report of another scenario is refused."""
    if report.get("scenario_id") != name:
        raise ValueError(
            f"the scenario {name!r} cannot show the publication of {report.get('scenario_id')!r}"
        )
    return {
        "name": name,
        "description": f"SYNTHETIC: {description}",
        "claims": CLAIMS.get(name, {}),
        "report": report,
    }


def runs() -> list[tuple[str, str, IntegratedRun]]:
    """One run per displayed scenario (W41-B: the verified text is rendered from the
    run, never from a publication object)."""
    out = [
        (name, description, run_integrated(_named(req, name)))
        for name, description, req in requests()
    ]
    run = run_integrated(_named(base_request(), "substituted_record_rejected"))
    obs = run.observations
    grading = obs[0].grading
    assert grading is not None
    swapped = (
        dataclasses.replace(
            obs[0], grading=dataclasses.replace(grading, task_outcome=TaskOutcome.FAIL)
        ),
        *obs[1:],
    )
    tampered = reverify(dataclasses.replace(run, observations=swapped))
    out.append(
        (
            "substituted_record_rejected",
            "a completed run whose first grading record is replaced afterwards: the "
            "integrity check re-derives it from the grading fixture and rejects the run",
            tampered,
        )
    )
    return out


def publications() -> list[tuple[str, str, VerifiedPublication]]:
    """W39-C: one verified JSON publication per scenario."""
    return [(name, description, publish_verified(run)) for name, description, run in runs()]


def build() -> dict[str, Any]:
    """W43-C (W42-04): the JSON demonstration, every scenario derived from its own
    run (``runs``): no publication is supplied from outside, so the displayed name,
    description and claims cannot belong to another scenario than the report."""
    items = publications()
    scenarios = [_scenario(name, description, pub.as_dict()) for name, description, pub in items]
    # the rejected substitution also shows its integrity verdict at the top level
    name, _, rejected = items[-1]
    assert name == "substituted_record_rejected"
    scenarios[-1]["integrity"] = rejected.as_dict()["integrity"]
    return {"notice": SYNTHETIC_NOTICE, "scenarios": scenarios}


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if "--json" in args:
        print(json.dumps(build(), indent=2, ensure_ascii=False))
        return
    print(SYNTHETIC_NOTICE)
    for name, description, run in runs():
        print(f"\n==================== {name} ====================")
        print(f"SYNTHETIC: {description}")
        print(render_verified(run))


if __name__ == "__main__":
    main()
