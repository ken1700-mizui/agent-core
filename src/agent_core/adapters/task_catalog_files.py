"""``TaskCatalog.load(split, version)`` over the repository's data files (WP2-11).

Layout: ``evaluation/dev/<version>/repos.json`` and ``tasks.json`` (the
definitions), and, once the owner fixes the set, ``frozen.json`` (the manifest
with the owner's MAC). Only DEV is in this repository: VALIDATION and HOLDOUT
come through the evaluation side's own source (contract 8), never from here.
A frozen set is always verified with the owner's key; without the key it is
refused rather than read as a candidate.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from pydantic import ConfigDict, TypeAdapter, ValidationError

from agent_core.catalog import CatalogError, CatalogTamperedError, LoadedCatalog, verify
from agent_core.types.catalog import CatalogStatus, DevTask, FrozenCatalog, SyntheticRepo
from agent_core.types.evaluation import TaskSource
from agent_core.types.serialization import dump_json
from agent_core.types.values import SemVer

# U08 (C02 T12-F4): a parse error never echoes the file's content.
_HIDDEN = ConfigDict(hide_input_in_errors=True)
_REPOS = TypeAdapter(tuple[SyntheticRepo, ...], config=_HIDDEN)
_TASKS = TypeAdapter(tuple[DevTask, ...], config=_HIDDEN)
_VERSION = TypeAdapter(SemVer, config=_HIDDEN)


class CatalogSplitError(CatalogError):
    """Only DEV tasks are in this repository."""

    code = "TASK_CATALOG_SPLIT"


class TaskCatalog:
    @staticmethod
    def _dir(root: Path, split: TaskSource, version: str) -> Path:
        if split is not TaskSource.DEV:
            raise CatalogSplitError("validation and holdout tasks are not in this repository")
        try:  # U08 (C02 T12-F3): a version, never a path (no "..", "/" or absolute path)
            _VERSION.validate_python(version)
        except ValidationError:
            raise CatalogError("the catalog version is a semantic version") from None
        return root / "dev" / version

    @classmethod
    def load(
        cls,
        root: Path,
        split: TaskSource,
        version: str,
        *,
        owner_key: bytes | None = None,
        hidden_tests: Mapping[str, bytes] | None = None,
    ) -> LoadedCatalog:
        """U06: a frozen set's HIDDEN_TESTS tasks are verified against
        ``hidden_tests`` (by task key; the owner's store, not this repository)."""
        folder = cls._dir(root, split, version)
        try:
            repos = _REPOS.validate_json((folder / "repos.json").read_bytes())
            tasks = _TASKS.validate_json((folder / "tasks.json").read_bytes())
        except OSError as exc:
            raise CatalogError(f"the catalog {version} cannot be read") from exc
        except ValidationError:
            raise CatalogError(f"the catalog {version} cannot be read") from None
        # U08 (C02 T12-F4): the definitions are sets keyed by repository and task.
        if len({r.repo_key for r in repos}) != len(repos):
            raise CatalogError(f"the catalog {version} names a repository twice")
        if len({t.task_key for t in tasks}) != len(tasks):
            raise CatalogError(f"the catalog {version} names a task twice")
        frozen_path = folder / "frozen.json"
        if not frozen_path.exists():
            return LoadedCatalog(CatalogStatus.CANDIDATE, repos, tasks)
        if owner_key is None:
            raise CatalogTamperedError("a frozen set is read only with the owner's key")
        try:
            frozen = FrozenCatalog.model_validate_json(frozen_path.read_bytes())
        except ValidationError:
            raise CatalogTamperedError("the frozen manifest does not parse") from None
        # U08 (C02 T12-F5): the set frozen is the version asked for.
        if frozen.manifest.version != version:
            raise CatalogTamperedError(f"the frozen manifest is of another version than {version}")
        try:
            verify(frozen, owner_key, repos, tasks, hidden_tests=hidden_tests)
        except CatalogTamperedError:
            raise
        except CatalogError as exc:
            raise CatalogTamperedError(str(exc)) from exc
        except ValidationError:  # U08 (T12-F4): typed, without the input values
            raise CatalogTamperedError("the definitions do not make a manifest") from None
        except ValueError as exc:  # U08 (T12-F4): an owner key shorter than 16 bytes
            raise CatalogError("the owner key is refused") from exc
        return LoadedCatalog(CatalogStatus.FROZEN, repos, tasks, frozen)

    @classmethod
    def write_frozen(cls, root: Path, frozen: FrozenCatalog) -> None:
        """Write the owner's frozen manifest beside the definitions."""
        folder = cls._dir(root, frozen.manifest.split, frozen.manifest.version)
        (folder / "frozen.json").write_bytes(dump_json(frozen))


def dump_definitions(
    repos: tuple[SyntheticRepo, ...], tasks: tuple[DevTask, ...]
) -> tuple[str, str]:
    """Canonical, readable JSON for the data files."""
    return (
        json.dumps(json.loads(_REPOS.dump_json(repos)), indent=1, ensure_ascii=False) + "\n",
        json.dumps(json.loads(_TASKS.dump_json(tasks)), indent=1, ensure_ascii=False) + "\n",
    )
