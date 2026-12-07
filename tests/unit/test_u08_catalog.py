"""U08: the task catalog's small fixes and the T12-F2 condition.

- T12-F2 (design lead: ``task_ref`` keeps its meaning; the frozen manifest's MAC
  is enough on condition that the start state is under it): a frozen set whose
  start state alone changed (a task's start patch, or its repository's files or
  version) is refused by ``verify``.
- T12-F3: ``TaskCatalog.load``'s version is a semantic version, never a path.
- T12-F4: duplicate task or repository keys are refused at load; errors are
  typed (``CatalogError``/``CatalogTamperedError``) and never echo file content.
- T12-F5: a frozen manifest of another version is refused.
- T25-F9: the owner key's length (C04), duplicate repository keys (C07), the
  similarity threshold's boundary (C11), and what the definition hash covers
  (C13).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from agent_core import catalog as cat
from agent_core.adapters.task_catalog_files import TaskCatalog, dump_definitions
from agent_core.catalog import Fingerprint
from agent_core.types.catalog import CatalogStatus
from agent_core.types.evaluation import TaskSource
from support.catalog_world import with_hidden_tests

ROOT = Path(__file__).resolve().parents[2] / "evaluation"
KEY = b"u08 synthetic owner key, test only"


@pytest.fixture(scope="module")
def loaded() -> cat.LoadedCatalog:
    return TaskCatalog.load(ROOT, TaskSource.DEV, "0.1.0")


def _frozen(loaded: cat.LoadedCatalog) -> tuple[Any, tuple[Any, ...], dict[str, bytes]]:
    tasks, hidden = with_hidden_tests(loaded.tasks)
    manifest = cat.build_manifest(loaded.repos, tasks, version="0.1.0")
    return cat.freeze(manifest, KEY, tasks=tasks, hidden_tests=hidden), tasks, hidden


# ---------------------------------------------------------------- T12-F2 (condition)


def test_t12_f2_a_changed_start_patch_alone_is_refused(loaded: cat.LoadedCatalog) -> None:
    frozen, tasks, hidden = _frozen(loaded)
    t = next(x for x in tasks if x.start_patch)
    patched = t.model_copy(
        update={
            "start_patch": tuple(
                f.model_copy(update={"content": f.content + "\n# changed start\n"})
                for f in t.start_patch
            )
        }
    )
    assert patched.to_spec().task_ref() == t.to_spec().task_ref()  # the meaning kept
    changed = tuple(patched if x is t else x for x in tasks)
    with pytest.raises(cat.CatalogTamperedError, match="differ"):
        cat.verify(frozen, KEY, loaded.repos, changed, hidden_tests=hidden)


@pytest.mark.parametrize("change", ["files", "version"])
def test_t12_f2_a_changed_repository_alone_is_refused(
    loaded: cat.LoadedCatalog, change: str
) -> None:
    frozen, tasks, hidden = _frozen(loaded)
    repo = loaded.repos[0]
    if change == "files":
        update: dict[str, Any] = {
            "files": tuple(f.model_copy(update={"content": f.content + "#"}) for f in repo.files)
        }
    else:
        update = {"version": "9.9.9"}
    repos = (repo.model_copy(update=update), *loaded.repos[1:])
    used = [t for t in tasks if t.repo_key == repo.repo_key]
    assert used
    with pytest.raises(cat.CatalogTamperedError, match="differ"):
        cat.verify(frozen, KEY, repos, tasks, hidden_tests=hidden)


def test_t12_f2_the_start_state_is_in_the_manifest_under_the_mac(
    loaded: cat.LoadedCatalog,
) -> None:
    frozen, tasks, _hidden = _frozen(loaded)
    by_key = {r.repo_key: r for r in loaded.repos}
    for entry, task in zip(
        frozen.manifest.tasks, sorted(tasks, key=lambda t: t.task_key), strict=True
    ):
        assert entry.worktree_hash == cat.worktree_hash(
            cat.start_worktree(task, by_key[task.repo_key])
        )
        assert entry.definition_hash == task.definition_hash()
    assert frozen.manifest.repos == tuple(sorted((r.repo_key, r.repo_hash()) for r in loaded.repos))


# ---------------------------------------------------------------- T12-F3, F4, F5


def _copy(tmp_path: Path) -> Path:
    shutil.copytree(ROOT, tmp_path / "evaluation")
    return tmp_path / "evaluation"


@pytest.mark.parametrize(
    "version", ["../../elsewhere", "/abs/path", "0.1", "0.1.0/..", "01.0.0", "0.1.0 ", ""]
)
def test_t12_f3_the_version_is_a_semantic_version_not_a_path(tmp_path: Path, version: str) -> None:
    root = _copy(tmp_path)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    for name in ("repos.json", "tasks.json"):
        shutil.copy(root / "dev" / "0.1.0" / name, outside / name)
    with pytest.raises(cat.CatalogError, match="semantic version"):
        TaskCatalog.load(root, TaskSource.DEV, version)


def _write(root: Path, version: str, repos: Any, tasks: Any) -> None:
    folder = root / "dev" / version
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "repos.json").write_text(json.dumps(repos))
    (folder / "tasks.json").write_text(json.dumps(tasks))


def test_t12_f4_a_task_key_twice_is_refused(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    repos = json.loads((root / "dev" / "0.1.0" / "repos.json").read_text())
    tasks = json.loads((root / "dev" / "0.1.0" / "tasks.json").read_text())
    second = dict(tasks[0], goal=tasks[0]["goal"] + " (another definition, same key)")
    _write(root, "0.9.0", repos, [*tasks, second])
    with pytest.raises(cat.CatalogError, match="task twice"):
        TaskCatalog.load(root, TaskSource.DEV, "0.9.0")


def test_t25_f9_c07_a_repository_key_twice_is_refused(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    repos = json.loads((root / "dev" / "0.1.0" / "repos.json").read_text())
    tasks = json.loads((root / "dev" / "0.1.0" / "tasks.json").read_text())
    _write(root, "0.9.0", [*repos, repos[0]], tasks)
    with pytest.raises(cat.CatalogError, match="repository twice"):
        TaskCatalog.load(root, TaskSource.DEV, "0.9.0")
    loaded = TaskCatalog.load(ROOT, TaskSource.DEV, "0.1.0")
    with pytest.raises(cat.CatalogError, match="unique"):
        cat.build_manifest((*loaded.repos, loaded.repos[0]), loaded.tasks, version="0.1.0")


@pytest.mark.parametrize(
    "body",
    [
        '{"SECRET_MARKER_1": "x"}',
        '["SECRET_MARKER_2"]',
        '[{"task_key": "SECRET_MARKER_3"}]',
    ],
)
def test_t12_f4_a_parse_error_does_not_echo_the_file(tmp_path: Path, body: str) -> None:
    root = _copy(tmp_path)
    (root / "dev" / "0.1.0" / "tasks.json").write_text(body)
    with pytest.raises(cat.CatalogError) as info:
        TaskCatalog.load(root, TaskSource.DEV, "0.1.0")
    chain: list[BaseException] = []
    exc: BaseException | None = info.value
    while exc is not None:
        chain.append(exc)
        exc = exc.__cause__ or exc.__context__
    assert all("SECRET_MARKER" not in str(e) for e in chain)


def _frozen_on_disk(tmp_path: Path, loaded: cat.LoadedCatalog) -> tuple[Path, dict[str, bytes]]:
    root = _copy(tmp_path)
    frozen, tasks, hidden = _frozen(loaded)
    (root / "dev" / "0.1.0" / "tasks.json").write_text(dump_definitions(loaded.repos, tasks)[1])
    TaskCatalog.write_frozen(root, frozen)
    return root, hidden


def test_t25_f9_c04_a_short_owner_key_is_a_typed_refusal(
    tmp_path: Path, loaded: cat.LoadedCatalog
) -> None:
    root, hidden = _frozen_on_disk(tmp_path, loaded)
    with pytest.raises(cat.CatalogError, match="owner key"):
        TaskCatalog.load(root, TaskSource.DEV, "0.1.0", owner_key=b"12345678", hidden_tests=hidden)
    ok = TaskCatalog.load(root, TaskSource.DEV, "0.1.0", owner_key=KEY, hidden_tests=hidden)
    assert ok.status is CatalogStatus.FROZEN


def test_t12_f5_a_frozen_manifest_of_another_version_is_refused(
    tmp_path: Path, loaded: cat.LoadedCatalog
) -> None:
    root, hidden = _frozen_on_disk(tmp_path, loaded)
    shutil.copytree(root / "dev" / "0.1.0", root / "dev" / "0.2.0")
    with pytest.raises(cat.CatalogTamperedError, match="another version"):
        TaskCatalog.load(root, TaskSource.DEV, "0.2.0", owner_key=KEY, hidden_tests=hidden)
    assert (
        TaskCatalog.load(root, TaskSource.DEV, "0.1.0", owner_key=KEY, hidden_tests=hidden).status
        is CatalogStatus.FROZEN
    )


# ---------------------------------------------------------------- T25-F9 C11, C13


def _print(key: str, grams: set[str]) -> Fingerprint:
    return Fingerprint(
        task_key=key,
        task_ref=f"sha256:{key:0>64}"[:71],
        goal_ref=f"goal-{key}",
        repo_cluster=f"repo-{key}",
        shingles=frozenset(grams),
    )


def test_t25_f9_c11_the_similarity_threshold_is_inclusive() -> None:
    a = _print("a", {"1", "2", "3", "4"})
    at = _print("b", {"1", "2", "3", "5"})  # 3 / 5 = 0.6: similar
    below = _print("c", {"1", "2", "6", "7"})  # 2 / 6 < 0.6: not similar
    assert cat.duplicates([a, at]) == (("a", "b"),)
    assert cat.duplicates([a, below]) == ()
    reasons = {o.reason for o in cat.check_overlap({"dev": [a], "validation": [at]})}
    assert reasons == {"SIMILAR"}
    assert cat.check_overlap({"dev": [a], "validation": [below]}) == ()


@pytest.mark.parametrize(
    "update",
    [
        {"capabilities": ("zzz_other",)},
        {"contamination_notes": "changed notes"},
        {"provenance_author": "someone else"},
    ],
)
def test_t25_f9_c13_the_definition_hash_covers_the_whole_definition(
    loaded: cat.LoadedCatalog, update: dict[str, Any]
) -> None:
    t = loaded.tasks[0]
    if "provenance_author" in update:
        changed = t.model_copy(
            update={"provenance": t.provenance.model_copy(update={"author": "someone else"})}
        )
    else:
        changed = t.model_copy(update=update)
    assert changed.definition_hash() != t.definition_hash()
