"""D30-02 (MEDIUM, D31): the Results Store enforces the trial slots the frozen
ExperimentSpec defines.

A slot is (experiment, task, config, repeat index) with the repeat index below
``spec.repeats``. Each slot has ONE original trial (``retry_of`` None); a retry
(``retry_of``) is allowed only for an INVALID_ENV trial of the same experiment
and the same slot, once per trial and within ``max_retries``. The same rules
are applied when the store is opened (a stored contradiction is refused, never
repaired or deleted); a refused record leaves nothing behind. The Results Store
is not the cost ledger (unchanged).

Found by the independent review (D30): repeat indexes 0, 0 and 99 were all
accepted for a spec with ``repeats`` 2.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters import sqlite_results as sr
from agent_core.adapters.sqlite_results import (
    ResultsStoreIntegrityError,
    ResultsStoreRefusedError,
    SqliteResultsStore,
)
from agent_core.types import evaluation as e
from agent_core.types.ids import ExperimentId
from agent_core.types.serialization import dump_json
from support import builders as b
from support.evaluation_world import spec, trial


def _task(key: str) -> e.TaskSpec:
    return e.TaskSpec(
        task_key=key,
        version="1.0.0",
        source=e.TaskSource.DEV,
        goal_ref=b.digest(f"goal-{key}"),
        done_criteria=(b.digest(f"criterion-{key}"),),
        grader_ref=b.digest("grader"),
        repo_cluster="cluster_a",
        stratum="small",
    )


def _frozen(store: SqliteResultsStore, **overrides: Any) -> e.ExperimentSpec:
    tasks = [_task(f"dev_task_{i}") for i in range(3)]
    for t in tasks:
        store.register_task(t)
    s = spec(task_refs=tuple(sorted(t.task_ref() for t in tasks)), **overrides)
    store.freeze(s)
    return s


def _trial_for(s: e.ExperimentSpec, **overrides: Any) -> e.TrialRecord:
    values: dict[str, Any] = {
        "experiment_id": s.experiment_id,
        "task_ref": s.task_refs[0],
        "config_hash": s.config_hashes[0],
        "classification_rules_hash": s.classification.rules_hash(),
    }
    values.update(overrides)
    return trial(**values)


INVALID: dict[str, Any] = {
    "task_outcome": e.TaskOutcome.INVALID_ENV,
    "invalid_reason": e.InvalidReason.SANDBOX_HOST_FAILURE,
    "failure_attribution": e.FailureAttribution.ENV,
    "run_completed": False,
}


def _store(tmp_path: Path) -> SqliteResultsStore:
    return SqliteResultsStore.open(tmp_path / "results.db")


def _unchanged(store: SqliteResultsStore, s: e.ExperimentSpec, call: Any, match: str) -> None:
    head, count = store.head(), len(store.trials(s.experiment_id))
    with pytest.raises(ResultsStoreRefusedError, match=match):
        call()
    assert store.head() == head  # nothing partial is left
    assert len(store.trials(s.experiment_id)) == count


def test_the_reviewers_case_repeat_indexes_0_0_and_99_are_refused(tmp_path: Path) -> None:
    store = _store(tmp_path)
    s = _frozen(store)
    assert s.repeats == 2
    store.append_trial(_trial_for(s, repeat_index=0))
    _unchanged(store, s, lambda: store.append_trial(_trial_for(s, repeat_index=0)), "slot")
    _unchanged(store, s, lambda: store.append_trial(_trial_for(s, repeat_index=99)), "repeat")
    store.append_trial(_trial_for(s, repeat_index=1))  # the one other slot of this pair
    assert len(store.trials(s.experiment_id)) == 2


def test_the_repeat_index_is_below_the_frozen_repeats(tmp_path: Path) -> None:
    store = _store(tmp_path)
    s = _frozen(store)
    _unchanged(
        store, s, lambda: store.append_trial(_trial_for(s, repeat_index=s.repeats)), "repeat"
    )


def test_every_slot_of_the_spec_takes_exactly_one_original(tmp_path: Path) -> None:
    store = _store(tmp_path)
    s = _frozen(store)
    for task in s.task_refs:
        for config in s.config_hashes:
            for repeat in range(s.repeats):
                store.append_trial(
                    _trial_for(s, task_ref=task, config_hash=config, repeat_index=repeat)
                )
    for task in s.task_refs:
        _unchanged(
            store,
            s,
            lambda task=task: store.append_trial(_trial_for(s, task_ref=task, repeat_index=1)),
            "slot",
        )


def test_a_retry_takes_the_slot_of_an_invalid_env_original_only(tmp_path: Path) -> None:
    store = _store(tmp_path)
    s = _frozen(store)
    bad = _trial_for(s, repeat_index=1, **INVALID)
    store.append_trial(bad)
    store.append_trial(_trial_for(s, repeat_index=1, retry_of=bad.trial_id))
    # a second ORIGINAL for that slot is still refused (retries do not open it)
    _unchanged(store, s, lambda: store.append_trial(_trial_for(s, repeat_index=1)), "slot")


@pytest.mark.parametrize(
    "change",
    [
        {"task_ref": "other task"},
        {"config_hash": "other config"},
        {"repeat_index": 0},
        {"experiment": "other"},
    ],
)
def test_a_retry_into_another_task_config_repeat_or_experiment_is_refused(
    tmp_path: Path, change: dict[str, Any]
) -> None:
    store = _store(tmp_path)
    s = _frozen(store, budget=spec().budget.model_copy(update={"max_retries": 4}))
    bad = _trial_for(s, repeat_index=1, **INVALID)
    store.append_trial(bad)
    if "experiment" in change:
        other = spec(
            experiment_id=b.new_id(ExperimentId),
            task_refs=s.task_refs,
        )
        store.freeze(other)
        retry = _trial_for(other, repeat_index=1, retry_of=bad.trial_id)
    else:
        updates: dict[str, Any] = {"repeat_index": 1, "retry_of": bad.trial_id}
        if "task_ref" in change:
            updates["task_ref"] = s.task_refs[1]
        if "config_hash" in change:
            assert len(s.config_hashes) == 2
            updates["config_hash"] = s.config_hashes[-1]
        if "repeat_index" in change:
            updates["repeat_index"] = 0
        retry = _trial_for(s, **updates)
    _unchanged(store, s, lambda: store.append_trial(retry), "retry")


def test_the_invalid_env_retry_rules_are_kept(tmp_path: Path) -> None:
    store = _store(tmp_path)
    s = _frozen(store, budget=spec().budget.model_copy(update={"max_retries": 1}))
    valid = _trial_for(s, repeat_index=0)
    store.append_trial(valid)
    _unchanged(
        store, s, lambda: store.append_trial(_trial_for(s, retry_of=valid.trial_id)), "retry"
    )
    bad = _trial_for(s, repeat_index=1, **INVALID)
    store.append_trial(bad)
    again = _trial_for(s, repeat_index=1, retry_of=bad.trial_id, **INVALID)
    store.append_trial(again)
    _unchanged(
        store,
        s,
        lambda: store.append_trial(_trial_for(s, repeat_index=1, retry_of=again.trial_id)),
        "max_retries",
    )


# ---------------------------------------------------------------- the stored record


def _raw_append(path: Path, kind: str, record: Any) -> None:
    """Write a row the store itself would refuse, with a valid chain (as a
    damaged or old writer might have): opening must refuse it, not fix it."""
    conn = sqlite3.connect(path, isolation_level=None)
    seq, prev = conn.execute("SELECT seq, hash FROM entries ORDER BY seq DESC LIMIT 1").fetchone()
    body = dump_json(record).decode()
    digest = sr._entry_hash(kind, body, prev)
    conn.execute(
        "INSERT INTO entries (seq, kind, body, prev_hash, hash) VALUES (?, ?, ?, ?, ?)",
        (seq + 1, kind, body, prev, digest),
    )
    conn.execute("UPDATE meta SET value = ? WHERE key = 'head_seq'", (str(seq + 1),))
    conn.execute("UPDATE meta SET value = ? WHERE key = 'head_hash'", (digest,))
    conn.close()


@pytest.mark.parametrize("repeat", [0, 99])
def test_a_stored_contradiction_is_refused_when_opened_and_left_as_it_is(
    tmp_path: Path, repeat: int
) -> None:
    store = _store(tmp_path)
    s = _frozen(store)
    store.append_trial(_trial_for(s, repeat_index=0))
    store.close()
    path = tmp_path / "results.db"
    _raw_append(path, "trial", _trial_for(s, repeat_index=repeat))
    before = path.read_bytes()
    with pytest.raises(ResultsStoreIntegrityError):
        SqliteResultsStore.open(path)
    assert path.read_bytes() == before  # nothing deleted or repaired


def test_a_valid_store_with_retries_reopens_with_the_same_slots(tmp_path: Path) -> None:
    store = _store(tmp_path)
    s = _frozen(store)
    bad = _trial_for(s, repeat_index=1, **INVALID)
    store.append_trial(_trial_for(s, repeat_index=0))
    store.append_trial(bad)
    store.append_trial(_trial_for(s, repeat_index=1, retry_of=bad.trial_id))
    store.close()
    again = _store(tmp_path)
    assert len(again.trials(s.experiment_id)) == 3
    _unchanged(again, s, lambda: again.append_trial(_trial_for(s, repeat_index=0)), "slot")
