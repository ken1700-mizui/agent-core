"""RunPlanBinding: one approved Run plan makes at most one Run (E 30.2, E.Z30).

``BindingBook`` keeps the bindings in memory; storing them (in the Journal) comes
when this is wired in. Every check is closed: anything not shown to be allowed is
refused with ``SpendRefusedError``.

- A new Run binds an ``AVAILABLE`` plan (``BOUND``). A plan makes one Run; a Run
  takes one plan.
- A resume is the same ``run_id`` with its ``BOUND`` binding, coming back from
  ``RECOVERING``; it reuses the binding.
- A retry is an Attempt inside the Run: it needs the Run's ``BOUND`` binding and
  adds no plan.
- Revoking an approval, or a restore that advances the approval epoch (E.Z23),
  voids its ``AVAILABLE`` and ``BOUND`` bindings. ``CONSUMED`` stays as it is.
- A Run whose ``ALLOCATE`` the Spend Ledger refused ends ``VOID``
  (``allocation_refused``, G12): the binding is not used again and the Run's id is
  spent. Only such a plan may come again in a new approval (``register`` replaces the
  ``VOID`` binding with an ``AVAILABLE`` one of the new approval); a plan voided by a
  withdrawn approval or a restore, and every other plan, stays taken
  (``RUN_PLAN_EXISTS``). A binding is started only by its own approval
  (``BINDING_OF_ANOTHER_APPROVAL``).
- The book's epoch floor (the last advanced epoch) refuses an older approval at
  ``register`` and a ``current_epoch`` below it at ``start`` and ``retry`` (G06b).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from agent_core.spend.approval import RunPlan, RunRequest, SpendApproval
from agent_core.spend.errors import SpendRefusedError
from agent_core.spend.types import Allocate


class BindingState(StrEnum):
    AVAILABLE = "AVAILABLE"
    BOUND = "BOUND"
    CONSUMED = "CONSUMED"
    VOID = "VOID"


class StartKind(StrEnum):
    NEW_RUN = "NEW_RUN"
    RESUME = "RESUME"


@dataclass(frozen=True)
class RunPlanBinding:
    run_plan_id: str
    run_id: str | None
    approval_id: str
    approval_epoch: int
    environment_id: str
    site_id: str
    bound_at: datetime | None
    state: BindingState


@dataclass(frozen=True)
class StartDecision:
    kind: StartKind
    binding: RunPlanBinding


_LIVE = (BindingState.AVAILABLE, BindingState.BOUND)


def _require_aware(now: datetime) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("NAIVE_TIME")


def _check_window(approval: SpendApproval, now: datetime) -> None:
    _require_aware(now)
    if now < approval.valid_from:
        raise SpendRefusedError("NOT_YET_VALID")
    if now >= approval.expires_at:
        raise SpendRefusedError("EXPIRED")


def _check_epoch(approval: SpendApproval, current_epoch: int) -> None:
    if approval.approval_epoch != current_epoch:
        raise SpendRefusedError("EPOCH_STALE")


def _refuse_dead(binding: RunPlanBinding) -> None:
    if binding.state is BindingState.VOID:
        raise SpendRefusedError("BINDING_VOID")
    if binding.state is BindingState.CONSUMED:
        raise SpendRefusedError("BINDING_CONSUMED")


class BindingBook:
    def __init__(self) -> None:
        self._approvals: dict[str, SpendApproval] = {}
        self._by_plan: dict[str, RunPlanBinding] = {}
        self._run_to_plan: dict[str, str] = {}
        self._epoch_floor = 0
        self._refused_plans: set[str] = set()  # G12: VOID by a refused ALLOCATE
        self._spent_runs: set[str] = set()  # G12: Runs of replaced bindings

    # ---------------------------------------------------------------- reads

    def approval(self, approval_id: str) -> SpendApproval | None:
        return self._approvals.get(approval_id)

    def binding_for_plan(self, run_plan_id: str) -> RunPlanBinding | None:
        return self._by_plan.get(run_plan_id)

    def binding_for_run(self, run_id: str) -> RunPlanBinding | None:
        plan = self._run_to_plan.get(run_id)
        return None if plan is None else self._by_plan[plan]

    def bindings(self) -> tuple[RunPlanBinding, ...]:
        return tuple(self._by_plan[k] for k in sorted(self._by_plan))

    # ---------------------------------------------------------------- changes

    def register(self, approval: SpendApproval) -> tuple[RunPlanBinding, ...]:
        if approval.approval_id in self._approvals:
            raise SpendRefusedError("APPROVAL_EXISTS")
        if approval.approval_epoch < self._epoch_floor:
            raise SpendRefusedError("EPOCH_STALE")
        for plan in approval.run_plans:
            if plan.run_plan_id in self._by_plan and plan.run_plan_id not in self._refused_plans:
                raise SpendRefusedError("RUN_PLAN_EXISTS")
        self._approvals[approval.approval_id] = approval
        made = []
        for plan in approval.run_plans:
            old = self._by_plan.get(plan.run_plan_id)
            if old is not None:  # G12: the plan of a refused ALLOCATE, approved again
                self._refused_plans.discard(plan.run_plan_id)
                if old.run_id is not None:
                    del self._run_to_plan[old.run_id]
                    self._spent_runs.add(old.run_id)
            b = RunPlanBinding(
                run_plan_id=plan.run_plan_id,
                run_id=None,
                approval_id=approval.approval_id,
                approval_epoch=approval.approval_epoch,
                environment_id=approval.environment_id,
                site_id=approval.site_id,
                bound_at=None,
                state=BindingState.AVAILABLE,
            )
            self._by_plan[plan.run_plan_id] = b
            made.append(b)
        return tuple(made)

    def start(
        self, request: RunRequest, *, now: datetime, current_epoch: int, run_recovering: bool
    ) -> StartDecision:
        self._check_floor(current_epoch)
        approval = self._approvals.get(request.approval_id)
        if approval is None:
            raise SpendRefusedError("UNKNOWN_APPROVAL")
        _check_window(approval, now)
        _check_epoch(approval, current_epoch)
        if request.approval_epoch != approval.approval_epoch:
            raise SpendRefusedError("EPOCH_STALE")
        if request.environment_id != approval.environment_id:
            raise SpendRefusedError("ENVIRONMENT_MISMATCH")
        if request.site_id != approval.site_id:
            raise SpendRefusedError("SITE_MISMATCH")
        plan = approval.plan(request.run_plan_id)
        if plan is None:
            raise SpendRefusedError("NOT_IN_PLAN")
        _check_plan(plan, request)
        if request.max_cost > plan.max_cost:
            raise SpendRefusedError("COST_ABOVE_PLAN")
        binding = self._by_plan[plan.run_plan_id]
        _refuse_dead(binding)
        if binding.approval_id != approval.approval_id:
            raise SpendRefusedError("BINDING_OF_ANOTHER_APPROVAL")  # G12: approved again
        if binding.state is BindingState.AVAILABLE:
            if request.run_id in self._run_to_plan or request.run_id in self._spent_runs:
                raise SpendRefusedError("RUN_ALREADY_BOUND")
            bound = replace(binding, run_id=request.run_id, bound_at=now, state=BindingState.BOUND)
            self._by_plan[plan.run_plan_id] = bound
            self._run_to_plan[request.run_id] = plan.run_plan_id
            return StartDecision(StartKind.NEW_RUN, bound)
        if binding.run_id != request.run_id:
            raise SpendRefusedError("PLAN_ALREADY_BOUND")
        if not run_recovering:
            raise SpendRefusedError("RESUME_NOT_RECOVERING")
        return StartDecision(StartKind.RESUME, binding)

    def retry(self, run_id: str, *, now: datetime, current_epoch: int) -> RunPlanBinding:
        self._check_floor(current_epoch)
        binding = self.binding_for_run(run_id)
        if binding is None:
            raise SpendRefusedError("NOT_BOUND")
        _refuse_dead(binding)
        approval = self._approvals[binding.approval_id]
        _check_window(approval, now)
        _check_epoch(approval, current_epoch)
        return binding

    def check_call(self, run_id: str, *, current_epoch: int, now: datetime) -> RunPlanBinding:
        """G13: before each call of the Run ``run_id``. The Run holds a live binding
        (``NOT_BOUND``; ``BINDING_VOID`` after its approval was voided, as a restore does,
        or its epoch passed; ``BINDING_CONSUMED`` after the Run ended) under an approval
        of the current epoch (``EPOCH_BELOW_FLOOR``, ``EPOCH_STALE``). Changes nothing. A
        Run that fails here makes no call: it goes on only under a new approval with a
        new plan and a new allocation. G23 (G13-9): the approval's period holds at
        ``now`` too (``EXPIRED``, ``NOT_YET_VALID``): a Run begun before it ran out makes
        no new call after. What already happened (CHARGE, RELEASE, OUTCOME_UNKNOWN) is
        not a call and is still recorded."""
        self._check_floor(current_epoch)
        binding = self.binding_for_run(run_id)
        if binding is None:
            raise SpendRefusedError("NOT_BOUND")
        _refuse_dead(binding)
        approval = self._approvals[binding.approval_id]
        _check_epoch(approval, current_epoch)
        _check_window(approval, now)
        return binding

    def consume(self, run_id: str) -> RunPlanBinding:
        binding = self.binding_for_run(run_id)
        if binding is None:
            raise SpendRefusedError("NOT_BOUND")
        _refuse_dead(binding)
        done = replace(binding, state=BindingState.CONSUMED)
        self._by_plan[binding.run_plan_id] = done
        return done

    def allocation_refused(self, run_id: str) -> RunPlanBinding:
        """G12: the Spend Ledger refused the ``ALLOCATE`` of the bound Run ``run_id``
        (a ``SpendRefusedError``; not a store error, whose outcome is not known). The
        binding ends ``VOID``: no start, retry or consume takes it, and its plan may come
        again only in a new approval."""
        binding = self.binding_for_run(run_id)
        if binding is None:
            raise SpendRefusedError("NOT_BOUND")
        _refuse_dead(binding)
        dead = replace(binding, state=BindingState.VOID)
        self._by_plan[binding.run_plan_id] = dead
        self._refused_plans.add(binding.run_plan_id)
        return dead

    def void_approval(self, approval_id: str) -> tuple[RunPlanBinding, ...]:
        if approval_id not in self._approvals:
            raise SpendRefusedError("UNKNOWN_APPROVAL")
        return self._void(lambda b: b.approval_id == approval_id)

    def advance_epoch(self, new_epoch: int) -> tuple[RunPlanBinding, ...]:
        if new_epoch < self._epoch_floor:
            raise SpendRefusedError("EPOCH_BACKWARDS")
        self._epoch_floor = new_epoch
        return self._void(lambda b: b.approval_epoch < new_epoch)

    def _check_floor(self, current_epoch: int) -> None:
        """The caller's epoch is never below the book's (E.Z23; G06b)."""
        if current_epoch < self._epoch_floor:
            raise SpendRefusedError("EPOCH_BELOW_FLOOR")

    def _void(self, which: Callable[[RunPlanBinding], bool]) -> tuple[RunPlanBinding, ...]:
        voided = []
        for key in sorted(self._by_plan):
            b = self._by_plan[key]
            if b.state in _LIVE and which(b):
                self._by_plan[key] = replace(b, state=BindingState.VOID)
                voided.append(self._by_plan[key])
        return tuple(voided)


def _check_plan(plan: RunPlan, request: RunRequest) -> None:
    for field in ("task_id", "config_id", "config_hash", "model_id"):
        if getattr(request, field) != getattr(plan, field):
            raise SpendRefusedError(f"PLAN_MISMATCH:{field}")


def allocation_for(
    book: BindingBook, binding: RunPlanBinding, *, alloc_id: str, month: str
) -> Allocate:
    """The G02 ``ALLOCATE`` body for a bound Run: the plan's ``max_cost`` under the
    approval's environment. The Spend Ledger keeps it to one per plan and Run."""
    current = book.binding_for_plan(binding.run_plan_id)
    if current is None or current.state is not BindingState.BOUND or current != binding:
        raise SpendRefusedError("NOT_BOUND")
    approval = book.approval(binding.approval_id)
    plan = None if approval is None else approval.plan(binding.run_plan_id)
    if approval is None or plan is None or binding.run_id is None:
        raise SpendRefusedError("NOT_BOUND")
    return Allocate(
        alloc_id=alloc_id,
        run_plan_id=binding.run_plan_id,
        run_id=binding.run_id,
        env_id=approval.environment_id,
        month=month,
        amount_max=plan.max_cost,
    )
