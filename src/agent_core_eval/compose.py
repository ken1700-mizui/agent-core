"""U15a: open the experiment's chain and the Results Store and build the
Controller. The open chain holds the experiment's lock for the Runner's life
(U07 3 item 3): ``close`` it when the Runner ends."""

from __future__ import annotations

from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path

from agent_core.adapters.experiment_home import JournalExperimentHome
from agent_core.adapters.sqlite_home_chain import HomeChainStore
from agent_core.adapters.sqlite_results import SqliteResultsStore
from agent_core.adapters.task_catalog_files import TaskCatalog
from agent_core.catalog import experiment_task_refs
from agent_core.evaluation.controller import Controller
from agent_core.evaluation.ports import ArtifactStorePort, TrialExecutorPort
from agent_core.ports.evaluation import GraderPort
from agent_core.ports.experiment import ExperimentHomePort
from agent_core.types.evaluation import TaskSource
from agent_core.types.ids import HomeId, TenantId, TrialId, UserId


@dataclass
class Runner:
    controller: Controller
    chain: HomeChainStore
    store: SqliteResultsStore

    def close(self) -> None:
        self.chain.close()


class HomeWithoutCapacityError(ValueError):
    """U18 (Q11 remark 3): a home without its P-2 admission would answer
    ``NORMAL`` always and never refuse new work: not composed."""


def _require_capacity(home: ExperimentHomePort) -> None:
    if not isinstance(home, JournalExperimentHome) or home.capacity is None:
        raise HomeWithoutCapacityError(f"home {home.home_id} has no capacity admission")


def compose(
    *,
    chain_path: Path,
    chain_key: bytes,
    results_path: Path,
    executor: TrialExecutorPort,
    grader: GraderPort,
    homes: MutableMapping[HomeId, ExperimentHomePort],
    tenant_id: TenantId,
    user_id: UserId,
    period: Callable[[], str],
    new_trial_id: Callable[[], TrialId],
    artifacts: ArtifactStorePort | None = None,
) -> Runner:
    for home in homes.values():
        _require_capacity(home)
    chain = HomeChainStore.open(chain_path, key=chain_key)
    try:
        store = SqliteResultsStore.open(results_path)
    except BaseException:
        chain.close()
        raise
    controller = Controller(
        chain=chain,
        store=store,
        executor=executor,
        grader=grader,
        homes=homes,
        tenant_id=tenant_id,
        user_id=user_id,
        period=period,
        new_trial_id=new_trial_id,
        artifacts=artifacts,
    )
    return Runner(controller, chain, store)


def catalog_task_refs(
    root: Path, version: str, *, owner_key: bytes, hidden_tests: Mapping[str, bytes]
) -> tuple[str, ...]:
    """S2 (U15b): the task references an ``ExperimentSpec`` may use: only from a
    frozen, verified dev set whose hidden tests are the named ones (U06). The
    candidate set (0.1.0) is refused until the owner freezes it (U07 6)."""
    loaded = TaskCatalog.load(
        root, TaskSource.DEV, version, owner_key=owner_key, hidden_tests=hidden_tests
    )
    return experiment_task_refs(loaded, key=owner_key, hidden_tests=hidden_tests)
