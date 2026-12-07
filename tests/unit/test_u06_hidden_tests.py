"""U06: a frozen task catalog binds the hidden tests (C02 T12-F1).

A HIDDEN_TESTS task is fixed only with ``hidden_tests_ref``, the digest of its
hidden tests' content; the reference is inside the task reference and the
definition hash, so inside the manifest the owner MACs. ``freeze`` and
``verify`` check the content given against it: a missing reference, a missing
content or another content is refused, so the hidden tests cannot be swapped
after the freeze. The hidden tests here are synthetic (the real store is the
owner's decision). Nothing runs a task.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from agent_core import catalog as cat
from agent_core.adapters.task_catalog_files import TaskCatalog, dump_definitions
from agent_core.types.catalog import CatalogStatus, DevTask, FrozenCatalog, GradingMethod
from agent_core.types.evaluation import TaskSource
from support.catalog_world import with_hidden_tests

ROOT = Path(__file__).resolve().parents[2] / "evaluation"
KEY = b"u06 synthetic owner key, test only"
HIDDEN = GradingMethod.HIDDEN_TESTS


@pytest.fixture(scope="module")
def loaded() -> cat.LoadedCatalog:
    return TaskCatalog.load(ROOT, TaskSource.DEV, "0.1.0")


def _manifest(loaded: cat.LoadedCatalog, tasks: tuple[DevTask, ...]) -> Any:
    return cat.build_manifest(loaded.repos, tasks, version="0.1.0")


def test_the_candidate_set_has_hidden_test_tasks_without_hidden_tests(
    loaded: cat.LoadedCatalog,
) -> None:
    hidden = [t for t in loaded.tasks if t.grading.method is HIDDEN]
    assert len(hidden) == 22
    assert all(t.grading.hidden_tests_ref is None for t in hidden)


def test_a_set_whose_hidden_tests_are_unnamed_is_not_frozen(loaded: cat.LoadedCatalog) -> None:
    with pytest.raises(cat.CatalogError, match="does not name"):
        cat.freeze(_manifest(loaded, loaded.tasks), KEY, tasks=loaded.tasks, hidden_tests={})


def test_freeze_needs_the_manifests_definitions(loaded: cat.LoadedCatalog) -> None:
    tasks, contents = with_hidden_tests(loaded.tasks)
    manifest = _manifest(loaded, tasks)
    with pytest.raises(cat.CatalogError, match="needs the task definitions"):
        cat.freeze(manifest, KEY)
    for other in (loaded.tasks, tasks[1:], tasks[:-1], ()):  # other ones, fewer, none
        with pytest.raises(cat.CatalogError, match="names the manifest's task definitions"):
            cat.freeze(manifest, KEY, tasks=other, hidden_tests=contents)
    frozen = cat.freeze(manifest, KEY, tasks=tasks, hidden_tests=contents)
    assert frozen.manifest.status is CatalogStatus.FROZEN


def test_freeze_checks_the_hidden_tests_content(loaded: cat.LoadedCatalog) -> None:
    tasks, contents = with_hidden_tests(loaded.tasks)
    manifest = _manifest(loaded, tasks)
    first = next(t.task_key for t in tasks if t.grading.method is HIDDEN)
    missing = {k: v for k, v in contents.items() if k != first}
    with pytest.raises(cat.CatalogError, match="not given"):
        cat.freeze(manifest, KEY, tasks=tasks, hidden_tests=missing)
    with pytest.raises(cat.CatalogTamperedError, match="not the named"):
        cat.freeze(manifest, KEY, tasks=tasks, hidden_tests={**contents, first: b"other tests"})


def _frozen(
    loaded: cat.LoadedCatalog,
) -> tuple[FrozenCatalog, tuple[DevTask, ...], dict[str, bytes]]:
    tasks, contents = with_hidden_tests(loaded.tasks)
    frozen = cat.freeze(_manifest(loaded, tasks), KEY, tasks=tasks, hidden_tests=contents)
    return frozen, tasks, contents


def test_verify_checks_the_hidden_tests_after_the_freeze(loaded: cat.LoadedCatalog) -> None:
    frozen, tasks, contents = _frozen(loaded)
    assert cat.verify(frozen, KEY, loaded.repos, tasks, hidden_tests=contents) == frozen.manifest
    first = next(iter(contents))
    with pytest.raises(cat.CatalogTamperedError, match="not the named"):
        cat.verify(frozen, KEY, loaded.repos, tasks, hidden_tests={**contents, first: b"swapped"})
    with pytest.raises(cat.CatalogTamperedError, match="not given"):
        cat.verify(frozen, KEY, loaded.repos, tasks, hidden_tests={})
    with pytest.raises(cat.CatalogTamperedError, match="not given"):
        cat.verify(frozen, KEY, loaded.repos, tasks)


def test_the_hidden_tests_reference_is_under_the_owners_mac(loaded: cat.LoadedCatalog) -> None:
    frozen, tasks, contents = _frozen(loaded)
    first = next(t for t in tasks if t.grading.method is HIDDEN)
    other = b"other tests, named by a rewritten reference"
    rewritten = tuple(
        t.model_copy(
            update={
                "grading": t.grading.model_copy(
                    update={"hidden_tests_ref": cat.hidden_tests_digest(other)}
                )
            }
        )
        if t is first
        else t
        for t in tasks
    )
    with pytest.raises(cat.CatalogTamperedError, match="differ"):
        cat.verify(
            frozen, KEY, loaded.repos, rewritten, hidden_tests={**contents, first.task_key: other}
        )


def test_a_frozen_set_without_named_hidden_tests_is_refused_by_verify(
    loaded: cat.LoadedCatalog,
) -> None:
    """A set MAC'd by an older version (or by hand) with unnamed hidden tests."""
    fixed = _manifest(loaded, loaded.tasks).model_copy(update={"status": CatalogStatus.FROZEN})
    old = FrozenCatalog(manifest=fixed, owner_mac=cat._mac(KEY, fixed))
    with pytest.raises(cat.CatalogTamperedError, match="does not name"):
        cat.verify(old, KEY, loaded.repos, loaded.tasks, hidden_tests={})
    with pytest.raises(cat.CatalogTamperedError):
        cat.experiment_task_refs(
            cat.LoadedCatalog(CatalogStatus.FROZEN, loaded.repos, loaded.tasks, old), key=KEY
        )


def test_experiment_task_refs_need_the_hidden_tests(loaded: cat.LoadedCatalog) -> None:
    frozen, tasks, contents = _frozen(loaded)
    loaded_frozen = cat.LoadedCatalog(CatalogStatus.FROZEN, loaded.repos, tasks, frozen)
    with pytest.raises(cat.CatalogTamperedError):
        cat.experiment_task_refs(loaded_frozen, key=KEY)
    refs = cat.experiment_task_refs(loaded_frozen, key=KEY, hidden_tests=contents)
    assert refs == tuple(sorted(t.to_spec().task_ref() for t in tasks))
    assert set(refs).isdisjoint(
        t.to_spec().task_ref() for t in loaded.tasks if t.grading.method is HIDDEN
    )


def test_tasks_graded_otherwise_need_no_hidden_tests(loaded: cat.LoadedCatalog) -> None:
    others = tuple(t for t in loaded.tasks if t.grading.method is not HIDDEN)
    assert len(others) == 8
    manifest = cat.build_manifest(loaded.repos, others, version="0.1.0")
    frozen = cat.freeze(manifest, KEY, tasks=others)
    cat.verify(frozen, KEY, loaded.repos, others)


def test_the_loader_verifies_the_hidden_tests(tmp_path: Path, loaded: cat.LoadedCatalog) -> None:
    shutil.copytree(ROOT, tmp_path / "evaluation")
    root = tmp_path / "evaluation"
    frozen, tasks, contents = _frozen(loaded)
    folder = root / "dev" / "0.1.0"
    _repos_json, tasks_json = dump_definitions(loaded.repos, tasks)
    (folder / "tasks.json").write_text(tasks_json)
    TaskCatalog.write_frozen(root, frozen)
    ok = TaskCatalog.load(root, TaskSource.DEV, "0.1.0", owner_key=KEY, hidden_tests=contents)
    assert ok.status is CatalogStatus.FROZEN
    with pytest.raises(cat.CatalogTamperedError):
        TaskCatalog.load(root, TaskSource.DEV, "0.1.0", owner_key=KEY)
    first = next(iter(contents))
    with pytest.raises(cat.CatalogTamperedError):
        TaskCatalog.load(
            root,
            TaskSource.DEV,
            "0.1.0",
            owner_key=KEY,
            hidden_tests={**contents, first: b"swapped after the freeze"},
        )


def test_the_hidden_tests_digest_takes_bytes() -> None:
    import hashlib

    domain = b"agent-core/task-catalog-hidden-tests/v1\x00"  # fixed: the refs in the data
    assert cat.hidden_tests_digest(b"x") == "sha256:" + hashlib.sha256(domain + b"x").hexdigest()
    assert cat.hidden_tests_digest(b"x") != cat.hidden_tests_digest(b"y")
    with pytest.raises(cat.CatalogError, match="bytes"):
        cat.hidden_tests_digest("x")  # type: ignore[arg-type]


def test_a_task_graded_otherwise_names_no_hidden_tests(loaded: cat.LoadedCatalog) -> None:
    """C3 (adjacent to T12-F1): a reference on a task not graded by hidden tests
    binds nothing, so it is refused at the freeze and at verify."""
    tasks, contents = with_hidden_tests(loaded.tasks)
    other = next(t for t in tasks if t.grading.method is not HIDDEN)
    ref = cat.hidden_tests_digest(b"tests no grader runs")
    named = tuple(
        t.model_copy(update={"grading": t.grading.model_copy(update={"hidden_tests_ref": ref})})
        if t is other
        else t
        for t in tasks
    )
    manifest = _manifest(loaded, named)
    with pytest.raises(cat.CatalogError, match="not graded by"):
        cat.freeze(manifest, KEY, tasks=named, hidden_tests=contents)
    fixed = manifest.model_copy(update={"status": CatalogStatus.FROZEN})
    old = FrozenCatalog(manifest=fixed, owner_mac=cat._mac(KEY, fixed))
    with pytest.raises(cat.CatalogTamperedError, match="not graded by"):
        cat.verify(old, KEY, loaded.repos, named, hidden_tests=contents)
