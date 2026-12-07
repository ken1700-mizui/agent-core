"""SpendApproval and its run plans (E 4.5, 30.2; proposed owner decision D5).

The owner approves individual Run plans, each with an estimate and a maximum cost,
under a monthly cap. A Run that is not listed (outside the scope, rebuilt, or added
by a retry) needs a new approval: approving an experiment as a whole approves no
unlisted Run.

Times are timezone-aware. The checks here are those an approval must pass when it
is made; the checks at a Run's start are in ``agent_core.spend.binding``.
"""

from __future__ import annotations

from typing import Annotated, Self

from pydantic import AwareDatetime, Field, model_validator

from agent_core.spend.types import Amount, Hash, Ident, _Frozen

Epoch = Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]


class RunPlan(_Frozen):
    """One approved Run plan. ``model_id`` and ``config_hash`` come from E 30.2's
    table of what an approval covers."""

    run_plan_id: Ident
    task_id: Ident
    config_id: Ident
    config_hash: Hash
    model_id: Ident
    estimate: Amount
    max_cost: Amount

    @model_validator(mode="after")
    def _estimate_within_max(self) -> Self:
        if self.estimate > self.max_cost:
            raise ValueError("ESTIMATE_ABOVE_MAX")
        return self


class SpendApproval(_Frozen):
    approval_id: Ident
    experiment_id: Ident | None = None
    approver: Ident
    approval_epoch: Epoch
    valid_from: AwareDatetime
    expires_at: AwareDatetime
    monthly_cap: Amount
    model_ids: tuple[Ident, ...] = Field(min_length=1)
    environment_id: Ident
    site_id: Ident
    run_plans: tuple[RunPlan, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.valid_from >= self.expires_at:
            raise ValueError("WINDOW_EMPTY")
        if len(set(self.model_ids)) != len(self.model_ids):
            raise ValueError("DUPLICATE_MODEL")
        ids = [p.run_plan_id for p in self.run_plans]
        if len(set(ids)) != len(ids):
            raise ValueError("DUPLICATE_RUN_PLAN")
        for plan in self.run_plans:
            if plan.model_id not in self.model_ids:
                raise ValueError("MODEL_NOT_APPROVED")
            if plan.max_cost > self.monthly_cap:
                raise ValueError("MAX_COST_ABOVE_MONTHLY_CAP")
        return self

    def plan(self, run_plan_id: str) -> RunPlan | None:
        for plan in self.run_plans:
            if plan.run_plan_id == run_plan_id:
                return plan
        return None


class RunRequest(_Frozen):
    """What a Run start (or resume) presents to be checked against its approval."""

    run_id: Ident
    run_plan_id: Ident
    approval_id: Ident
    approval_epoch: Epoch
    task_id: Ident
    config_id: Ident
    config_hash: Hash
    model_id: Ident
    environment_id: Ident
    site_id: Ident
    max_cost: Amount
