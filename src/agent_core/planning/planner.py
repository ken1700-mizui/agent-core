"""Planning Engine v1 (WP2-06; E 7.3, B1 1.1). Pure: proposes and checks, runs nothing.

A plan is data: steps with dependencies (a DAG) ending in a verification, a
version and a hash (``plan_ref``, recorded as Step provenance). The runtime
decides whether to create a Step for a ready plan step; every Step still goes
through the Policy, the RunGrant, the Permit, the budget and the completion
check. This module imports no runtime, adapter or ledger code.

Replanning is bounded: ``max_revisions``, ``max_steps``; a revision may not
change or drop a done step, change the completion criteria or the task, go
back in version, or need more than the remaining budget (``step_cost_xtu``
per step not yet done, a conservative estimate). A failed step with no
revision left stops the plan.

D30-03 (D31): the final verification is enforced by the dependencies. Every
other step is a transitive prerequisite of the plan's last step (a
verification), so no work path is left unverified and it cannot finish first.
``Progress`` keeps the completion order: a step that finished before all its
prerequisites had is refused (``check_against``, run by ``status`` before any
DONE). A step finished again after its dependents makes them stale (an artifact
changed after it was verified): they must be done again. After a revision the
new final verification depends on the new steps, so an earlier verification
never stands for new work; done steps and the order are kept, never rewritten.
A failure of a step a revision dropped stays in the history only.

D39-R03 (D40): an unresolved failure is judged before completion. A step that
failed after it had been done is no longer current (its artifact may have
changed), so neither is anything that depends on it, and the plan is never
DONE on an earlier verification: it needs the step done again and its
dependents -- the final verification above all -- done again after it. The
failures are kept in order (``failures``) and never rewritten. A revision's
budget counts every step that is not current: new ones, failed ones and stale
ones that must be done again.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from agent_core.types.base import FrozenModel
from agent_core.types.errors import AgentCoreError
from agent_core.types.records import StepKind
from agent_core.types.values import Count, Digest, require_sorted_unique

StepKey = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z][a-z0-9_]{0,31}$")]


class PlanRejectedError(AgentCoreError):
    code = "PLAN_REJECTED"


class PlanLimitError(AgentCoreError):
    code = "PLAN_LIMIT"


class Difficulty(StrEnum):
    SIMPLE = "SIMPLE"
    COMPLEX = "COMPLEX"


class PlanStatus(StrEnum):
    RUNNING = "RUNNING"
    DONE = "DONE"
    NEEDS_REVISION = "NEEDS_REVISION"
    STOPPED = "STOPPED"


class TaskShape(FrozenModel):
    criteria: Annotated[int, Field(strict=True, ge=1, le=1_000)]
    target_files: Count
    declared_parts: Annotated[int, Field(strict=True, ge=1, le=1_000)]


def difficulty(shape: TaskShape) -> Difficulty:
    """Fixed rules (v1): more than one criterion, more than two target files or
    more than one declared part makes a task complex."""
    complex_ = shape.criteria > 1 or shape.target_files > 2 or shape.declared_parts > 1
    return Difficulty.COMPLEX if complex_ else Difficulty.SIMPLE


class PlanStep(FrozenModel):
    key: StepKey
    kind: StepKind
    depends_on: tuple[StepKey, ...]
    purpose_ref: Digest  # a digest of the step's purpose text (no body here)

    @model_validator(mode="after")
    def _sorted(self) -> Self:
        require_sorted_unique(self.depends_on, "depends_on")
        if self.key in self.depends_on:
            raise ValueError("a step does not depend on itself")
        return self


class Plan(FrozenModel):
    task_ref: Digest
    criteria: Annotated[tuple[Digest, ...], Field(min_length=1)]
    version: Annotated[int, Field(strict=True, ge=1, le=1_000)]
    steps: Annotated[tuple[PlanStep, ...], Field(min_length=1)]

    def plan_ref(self) -> Digest:
        data = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(b"agent-core/plan/v1\x00" + data.encode()).hexdigest()

    def keys(self) -> tuple[str, ...]:
        return tuple(s.key for s in self.steps)


class PlanLimits(FrozenModel):
    max_steps: Annotated[int, Field(strict=True, ge=1, le=1_000)]
    max_revisions: Annotated[int, Field(strict=True, ge=0, le=100)]
    step_cost_xtu: Count


def validate(plan: Plan, limits: PlanLimits) -> Plan:
    if len(plan.steps) > limits.max_steps:
        raise PlanRejectedError("the plan has more steps than allowed")
    keys = plan.keys()
    if len(set(keys)) != len(keys):
        raise PlanRejectedError("step keys repeat")
    known = set(keys)
    for step in plan.steps:
        if any(d not in known for d in step.depends_on):
            raise PlanRejectedError("a step depends on an unknown step")
    _no_cycle(plan)
    if plan.steps[-1].kind is not StepKind.VERIFICATION:
        raise PlanRejectedError("a plan ends with a verification step")
    final = plan.steps[-1].key
    if _ancestors(plan, final) != set(keys) - {final}:
        raise PlanRejectedError("every step is a prerequisite of the final verification")
    return plan


def _ancestors(plan: Plan, key: str) -> set[str]:
    deps = {s.key: set(s.depends_on) for s in plan.steps}
    found: set[str] = set()
    todo = list(deps[key])
    while todo:
        k = todo.pop()
        if k not in found:
            found.add(k)
            todo.extend(deps[k])
    return found


def _no_cycle(plan: Plan) -> None:
    deps = {s.key: set(s.depends_on) for s in plan.steps}
    done: set[str] = set()
    while len(done) < len(deps):
        free = [k for k, d in deps.items() if k not in done and d <= done]
        if not free:
            raise PlanRejectedError("the plan has a cycle")
        done.update(free)


def simple_plan(*, task_ref: Digest, criteria: tuple[Digest, ...]) -> Plan:
    """The Phase 1 loop as a plan: propose (model), execute (tool), verify."""

    def step(key: str, kind: StepKind, *deps: str) -> PlanStep:
        purpose = "sha256:" + hashlib.sha256(f"simple/{key}".encode()).hexdigest()
        return PlanStep(key=key, kind=kind, depends_on=tuple(sorted(deps)), purpose_ref=purpose)

    return Plan(
        task_ref=task_ref,
        criteria=criteria,
        version=1,
        steps=(
            step("propose", StepKind.MODEL_CALL),
            step("execute", StepKind.TOOL_CALL, "propose"),
            step("verify", StepKind.VERIFICATION, "execute"),
        ),
    )


@dataclass(frozen=True)
class Progress:
    """What happened to the plan's steps (recorded by the runtime's Steps).
    ``order`` is every completion in the order it happened (a step may repeat);
    ``failures`` every failure, as (step, number of completions before it).
    ``failed_keys`` are the unresolved ones: failed, not done again since."""

    done_keys: frozenset[str] = frozenset()
    failed_keys: frozenset[str] = frozenset()
    order: tuple[str, ...] = ()
    failures: tuple[tuple[str, int], ...] = ()

    def done(self, key: str) -> Progress:
        return Progress(
            self.done_keys | {key}, self.failed_keys - {key}, (*self.order, key), self.failures
        )

    def failed(self, key: str) -> Progress:
        return Progress(
            self.done_keys,
            self.failed_keys | {key},
            self.order,
            (*self.failures, (key, len(self.order))),
        )

    def check_against(self, plan: Plan) -> None:
        deps = {s.key: set(s.depends_on) for s in plan.steps}
        if set(self.order) != self.done_keys:
            raise PlanRejectedError("the progress has no completion order for its done steps")
        if not self.failed_keys <= {key for key, _ in self.failures}:
            raise PlanRejectedError("the progress has no record of a failure")
        for key, at in self.failures:
            if not 0 <= at <= len(self.order):
                raise PlanRejectedError("a failure is out of the completion order")
            if key in deps and not deps[key] <= set(self.order[:at]):
                raise PlanRejectedError("a step failed that was not ready")
        for key in self.failed_keys:  # unresolved: no completion after its last failure
            last_failure = max(at for k, at in self.failures if k == key)
            if key in self.order[last_failure:]:
                raise PlanRejectedError("a failure resolved by a later completion is still open")
        # D42-IR01: check both directions, including failures omitted from
        # failed_keys. A completion at index `at` follows a failure recorded
        # after `at` completions; repeated failures at that position remain
        # separate history entries and are resolved by that same completion.
        unresolved = {key for key, at in self.failures if key not in self.order[at:]}
        if unresolved != self.failed_keys:
            raise PlanRejectedError("unresolved failures disagree with failed_keys")
        for key in self.done_keys:
            if key not in deps:
                raise PlanRejectedError("progress names a step outside the plan")
        for key in self.failed_keys & deps.keys():
            if not deps[key] <= self.done_keys:
                raise PlanRejectedError("a step finished that was not ready")
        finished: set[str] = set()
        for key in self.order:
            if not deps[key] <= finished:
                raise PlanRejectedError("a step finished that was not ready")
            finished.add(key)


def _current(plan: Plan, progress: Progress) -> set[str]:
    """Done steps whose last completion came after the last completion of each
    prerequisite, and whose prerequisites are current too (D30-03)."""
    last = {key: i for i, key in enumerate(progress.order)}
    deps = {s.key: set(s.depends_on) for s in plan.steps}
    current: set[str] = set()
    pending = [s.key for s in plan.steps]
    while pending:  # in dependency order
        free = [k for k in pending if not deps[k] & set(pending)]
        if not free:  # pragma: no cover - validated plans have no cycle
            raise PlanRejectedError("the plan has a cycle")
        for key in free:
            pending.remove(key)
            if key in progress.failed_keys:
                continue  # D39-R03: failed since its last completion: not current
            if key in last and all(d in current and last[d] < last[key] for d in deps[key]):
                current.add(key)
    return current


def ready(plan: Plan, progress: Progress) -> tuple[str, ...]:
    keys = set(plan.keys())
    if progress.failed_keys & keys:
        return ()
    current = _current(plan, progress)
    return tuple(s.key for s in plan.steps if s.key not in current and set(s.depends_on) <= current)


def status(plan: Plan, progress: Progress, *, revisions_left: int) -> PlanStatus:
    progress.check_against(plan)  # D30-03: never judged on inconsistent progress
    if progress.failed_keys & set(plan.keys()):  # D39-R03: before any DONE
        return PlanStatus.NEEDS_REVISION if revisions_left > 0 else PlanStatus.STOPPED
    if _current(plan, progress) == set(plan.keys()):
        return PlanStatus.DONE
    return PlanStatus.RUNNING


def revise(
    plan: Plan,
    proposal: Plan,
    progress: Progress,
    *,
    limits: PlanLimits,
    revisions_used: int,
    remaining_budget_xtu: int,
) -> Plan:
    """A bounded revision. Raises; never returns a plan that breaks a rule."""
    if revisions_used >= limits.max_revisions:
        raise PlanLimitError("no revisions left")
    if proposal.version <= plan.version:
        raise PlanRejectedError("a revision has a later version")
    if proposal.task_ref != plan.task_ref or proposal.criteria != plan.criteria:
        raise PlanRejectedError("a revision cannot change the task or its criteria")
    validate(proposal, limits)
    old = {s.key: s for s in plan.steps}
    new = {s.key: s for s in proposal.steps}
    for key in progress.done_keys:
        if new.get(key) != old.get(key):
            raise PlanRejectedError("a revision cannot change or drop a done step")
    # D39-R03: every step to be done (again): new, failed, or stale after a
    # prerequisite done again -- never only the steps that were never done
    current = _current(proposal, progress)
    pending = [k for k in new if k not in current]
    if len(pending) * limits.step_cost_xtu > remaining_budget_xtu:
        raise PlanLimitError("the revision needs more than the remaining budget")
    return proposal
