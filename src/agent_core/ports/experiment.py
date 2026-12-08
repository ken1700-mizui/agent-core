"""Ports of the experiment budget across homes (WP2-08)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from agent_core.types.capacity import CapacityLevel
from agent_core.types.cost import (
    BudgetScopeType,
    CounterKind,
    CounterView,
    LedgerEntryView,
    ReservationView,
    ScopeUsage,
)
from agent_core.types.experiment_budget import (
    CarriedHoldResolved,
    ClosingStatement,
    OpeningStatement,
    RunFacts,
    TrialScopes,
)
from agent_core.types.ids import ExperimentId, HomeId, RunId
from agent_core.types.ledger import LedgerOp


@runtime_checkable
class ExperimentHomePort(Protocol):
    """One home's ledger as the experiment budget sees it. ``apply_owner``
    applies owner-signed ledger operations (the owner's authority)."""

    @property
    def home_id(self) -> HomeId: ...

    def scope_usage(self, scope_type: BudgetScopeType, scope_id: str) -> ScopeUsage: ...

    def counter(
        self, scope_type: BudgetScopeType, scope_id: str, counter: CounterKind
    ) -> CounterView | None: ...

    def held(self, scope_type: BudgetScopeType, scope_id: str) -> tuple[tuple[str, int], ...]: ...

    def shared_blocks(
        self, experiment_id: ExperimentId, scopes: TrialScopes
    ) -> tuple[tuple[BudgetScopeType, str], ...]:
        """U14 (Q08 #1): the blocked scopes among the next trial's tenant, user and
        period (``scopes``) and the experiment."""
        ...

    def experiment_blocks(
        self, experiment_id: ExperimentId
    ) -> tuple[tuple[BudgetScopeType, str], ...]:
        """U14 (Q08 #3): the blocked scopes the experiment's resume may lift."""
        ...

    def reservation(self, reservation_id: str) -> ReservationView | None: ...

    def ledger_entries(self, reservation_id: str) -> tuple[LedgerEntryView, ...]: ...

    def experiment_runs(self, experiment_id: ExperimentId) -> tuple[RunId, ...]:
        """U18 (Q11 #1.2): the Runs whose installed grant names the experiment,
        in the order the grants were installed (read only)."""
        ...

    def run_facts(self, run_id: RunId) -> RunFacts | None:
        """U18 (Q11 #1.2, #1.4): the Run's Task, Steps, times and unknown
        Attempts as the home's runtime tables hold them (read only)."""
        ...

    def journal_head(self) -> tuple[int, str | None]: ...

    def apply_owner(self, *ops: LedgerOp) -> None: ...

    def new_work_level(self, extra_events: int) -> CapacityLevel:
        """U15a (U13 decision 1): the P-2 level a new trial would reach."""
        ...


@runtime_checkable
class HomeChainPort(Protocol):
    def record_opening(self, statement: OpeningStatement) -> None: ...

    def record_closing(self, statement: ClosingStatement) -> None: ...

    def record_resolution(self, record: CarriedHoldResolved) -> None: ...

    def openings(self, experiment_id: ExperimentId) -> tuple[OpeningStatement, ...]: ...

    def closings(self, experiment_id: ExperimentId) -> tuple[ClosingStatement, ...]: ...

    def resolutions(self, experiment_id: ExperimentId) -> tuple[CarriedHoldResolved, ...]: ...
