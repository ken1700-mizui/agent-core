"""One home's Journal and ledger as an ``ExperimentHomePort`` (WP2-08)."""

from __future__ import annotations

from collections.abc import Callable

from agent_core.adapters.sqlite_journal import SqliteJournal
from agent_core.ports.capacity import CapacityAdmission
from agent_core.types.capacity import STOP_ALONE, CapacityLevel, NewWork, is_new_work, is_stop
from agent_core.types.cost import (
    BudgetScopeType,
    CounterKind,
    CounterView,
    LedgerEntryView,
    ReservationView,
    ScopeUsage,
)
from agent_core.types.errors import CapacityLimitedError
from agent_core.types.experiment_budget import RunFacts, TrialScopes
from agent_core.types.ids import ExperimentId, HomeId, RunId, TenantId
from agent_core.types.ledger import LedgerOp


class JournalExperimentHome:
    """``owner`` signs and applies owner ledger operations with the owner's key
    (the Benchmark Runner acts for the owner); it is never the agent's path.
    U15a (U13 decision 1): with ``capacity`` (the home's P-2 admission), owner
    operations that set up new work are refused at ``LIMITED`` as the CLI refuses
    them (``CapacityLimitedError``; a batch holding a stop names ``STOP_ALONE``);
    a stop-only batch passes at any level."""

    def __init__(
        self,
        journal: SqliteJournal,
        home_id: HomeId,
        tenant_id: TenantId,
        owner: Callable[..., None],
        *,
        capacity: CapacityAdmission | None = None,
    ) -> None:
        self._journal = journal
        self._home_id = home_id
        self._tenant_id = tenant_id
        self._owner = owner
        self._capacity = capacity

    @property
    def home_id(self) -> HomeId:
        return self._home_id

    @property
    def capacity(self) -> CapacityAdmission | None:
        """U18 (Q11 remark 3): the home's P-2 admission (the composition root
        refuses a home without one)."""
        return self._capacity

    def scope_usage(self, scope_type: BudgetScopeType, scope_id: str) -> ScopeUsage:
        return self._journal.scope_usage(scope_type, scope_id)

    def counter(
        self, scope_type: BudgetScopeType, scope_id: str, counter: CounterKind
    ) -> CounterView | None:
        return self._journal.counter(scope_type, scope_id, counter)

    def held(self, scope_type: BudgetScopeType, scope_id: str) -> tuple[tuple[str, int], ...]:
        return self._journal.held_reservations(scope_type, scope_id)

    def shared_blocks(
        self, experiment_id: ExperimentId, scopes: TrialScopes
    ) -> tuple[tuple[BudgetScopeType, str], ...]:
        return self._journal.shared_blocks(
            str(experiment_id), str(scopes.tenant_id), str(scopes.user_id), scopes.period_id
        )

    def experiment_blocks(
        self, experiment_id: ExperimentId
    ) -> tuple[tuple[BudgetScopeType, str], ...]:
        return self._journal.experiment_blocks(str(experiment_id))

    def reservation(self, reservation_id: str) -> ReservationView | None:
        return self._journal.reservation(reservation_id)

    def ledger_entries(self, reservation_id: str) -> tuple[LedgerEntryView, ...]:
        return self._journal.ledger_entries(reservation_id)

    def experiment_runs(self, experiment_id: ExperimentId) -> tuple[RunId, ...]:
        return tuple(RunId(r) for r in self._journal.experiment_runs(str(experiment_id)))

    def run_facts(self, run_id: RunId) -> RunFacts | None:
        return self._journal.run_facts(str(run_id))

    def journal_head(self) -> tuple[int, str | None]:
        head = self._journal.head(self._tenant_id)
        return (0, None) if head is None else (int(head.tenant_seq), str(head.head_hash))

    def apply_owner(self, *ops: LedgerOp) -> None:
        if (
            self._capacity is not None
            and any(is_new_work(op) for op in ops)
            and self._capacity.level() is CapacityLevel.LIMITED
        ):
            if any(is_stop(op) for op in ops):
                raise CapacityLimitedError(f"{NewWork.RUN.value}: {STOP_ALONE}")
            raise CapacityLimitedError(NewWork.RUN.value)
        self._owner(*ops)

    def new_work_level(self, extra_events: int) -> CapacityLevel:
        """U15a: the level a new trial (``extra_events`` more events) would reach;
        ``NORMAL`` without a capacity admission (nothing to measure)."""
        if self._capacity is None:
            return CapacityLevel.NORMAL
        try:
            return self._capacity.admit(NewWork.RUN, extra_events=extra_events)
        except CapacityLimitedError:
            return CapacityLevel.LIMITED
