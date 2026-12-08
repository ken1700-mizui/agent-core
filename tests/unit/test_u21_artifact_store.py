"""U21: the trial artifact store (the evaluation side) and the re-grading of a
lost score (U18 2.3).

The executor keeps a completed Run's worktree in a content-addressed store;
the Controller binds the trial to it once before it is graded; a score lost
across processes is graded again from the bound artifact after its bytes are
checked against the bound digest. The store is the evaluation side's only.

Synthetic only (the scripted Fake provider, synthetic worktrees and hidden tests).
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from agent_core.evaluation import controller as ctl
from agent_core.types import evaluation as e
from agent_core_eval.artifacts import (
    ArtifactError,
    ArtifactMismatchError,
    ArtifactMissingError,
    FileArtifactStore,
    artifact_digest,
)
from support import loop_runner_world as lr
from support import runner_world as rw

ROOT = Path(__file__).resolve().parents[2]
FILES = {"workspace/a.txt": b"synthetic a\n", "workspace/out/report.txt": b"report\n"}


def _store(tmp_path: Path) -> FileArtifactStore:
    return FileArtifactStore(tmp_path / "artifacts")


def _blob(store_root: Path, digest: str) -> Path:
    return store_root / "blobs" / digest.split(":", 1)[1]


# ---------------------------------------------------------------- the store


def test_the_same_files_give_the_same_artifact(tmp_path: Path) -> None:
    store = _store(tmp_path)
    digest = store.put(FILES)
    assert digest == artifact_digest(dict(reversed(list(FILES.items()))))
    assert store.put(dict(FILES)) == digest  # stored once
    assert store.get(digest) == FILES
    assert store.put({**FILES, "workspace/a.txt": b"other\n"}) != digest


@pytest.mark.parametrize(
    "path", ["/abs.txt", "../up.txt", "a/../b.txt", "a//b.txt", "a\\b.txt", "a/./b", "", "a\x00b"]
)
def test_only_plain_relative_paths_are_kept(tmp_path: Path, path: str) -> None:
    with pytest.raises(ArtifactError):
        _store(tmp_path).put({path: b"x"})


def test_the_store_is_private(tmp_path: Path) -> None:
    store = _store(tmp_path)
    digest = store.put(FILES)
    root = tmp_path / "artifacts"
    assert stat.S_IMODE(os.lstat(root).st_mode) == 0o700
    assert stat.S_IMODE(os.lstat(_blob(root, digest)).st_mode) == 0o600
    store.bind("trl_1", digest)
    (bound,) = (root / "bound").iterdir()
    assert stat.S_IMODE(os.lstat(bound).st_mode) == 0o600


def test_bytes_that_are_not_the_named_artifact_are_refused(tmp_path: Path) -> None:
    store = _store(tmp_path)
    digest = store.put(FILES)
    blob = _blob(tmp_path / "artifacts", digest)
    blob.chmod(0o600)
    blob.write_bytes(blob.read_bytes().replace(b"report", b"REPORT"))
    with pytest.raises(ArtifactMismatchError):
        store.get(digest)
    with pytest.raises(ArtifactMismatchError):
        store.has(digest)


def test_a_link_in_place_of_an_artifact_is_refused(tmp_path: Path) -> None:
    store = _store(tmp_path)
    digest = store.put(FILES)
    blob = _blob(tmp_path / "artifacts", digest)
    real = tmp_path / "elsewhere"
    shutil.copy(blob, real)
    blob.unlink()
    blob.symlink_to(real)
    with pytest.raises(ArtifactMismatchError):
        store.get(digest)


def test_an_unknown_artifact_is_missing(tmp_path: Path) -> None:
    store = _store(tmp_path)
    with pytest.raises(ArtifactMissingError):
        store.get("sha256:" + "0" * 64)
    assert not store.has("sha256:" + "0" * 64)
    with pytest.raises(ArtifactMissingError):
        store.get("sha256:../../etc")


def test_a_binding_is_written_once_and_never_changed(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first, second = store.put(FILES), store.put({"workspace/x.txt": b"x"})
    store.bind("trl_1", first)
    store.bind("trl_1", first)  # the same binding again: no change
    with pytest.raises(ArtifactMismatchError, match="another artifact"):
        store.bind("trl_1", second)
    assert store.bound("trl_1") == first
    assert store.bound("trl_2") is None
    with pytest.raises(ArtifactMissingError):
        store.bind("trl_3", "sha256:" + "1" * 64)  # only a stored artifact
    (entry,) = (tmp_path / "artifacts" / "bound").iterdir()
    entry.chmod(0o600)
    entry.write_text(f'{{"artifact": "{second}", "trial_id": "trl_other"}}')
    with pytest.raises(ArtifactMismatchError, match="another trial"):
        store.bound("trl_1")


# ---------------------------------------------------------------- the Runner with the store


def _world(tmp_path: Path, **kw: Any) -> tuple[lr.World, FileArtifactStore]:
    store = _store(tmp_path)
    return lr.world(tmp_path, artifacts=store, **kw), store


def test_every_completed_trial_is_kept_bound_and_graded_from_the_store(tmp_path: Path) -> None:
    w, store = _world(tmp_path)
    report = w.run()
    assert [t.task_outcome for t in report.trials] == [e.TaskOutcome.SUCCESS] * 6
    for trial in report.trials:
        digest = store.bound(str(trial.trial_id))
        assert digest is not None
        assert digest in w.grader.graded
        assert store.get(digest)[lr.TARGET] == lr.GOOD.encode()
    w.close()


def _lose_the_first_score(w: lr.World) -> None:
    real = w.store.append_score
    calls = {"n": 0}

    def fail_once(record: e.ScoreRecord) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("synthetic store failure")
        real(record)

    w.store.append_score = fail_once  # type: ignore[method-assign]
    with pytest.raises(OSError, match="store failure"):
        w.run()
    w.controller._unscored.clear()  # another process: the graded score is gone


def test_a_lost_score_is_graded_again_from_the_bound_artifact(tmp_path: Path) -> None:
    w, store = _world(tmp_path)
    _lose_the_first_score(w)
    (trial,) = w.store.trials(w.spec.experiment_id)
    assert w.store.scores(w.spec.experiment_id) == ()
    graded_before = len(w.grader.graded)
    assert w.run().stopped is None  # U18 stopped here with SCORE_MISSING
    scores = {str(s.trial_id): s for s in w.store.scores(w.spec.experiment_id)}
    assert scores[str(trial.trial_id)].task_outcome is trial.task_outcome
    assert w.grader.graded[graded_before] == store.bound(str(trial.trial_id))
    assert w.run().stopped is None  # idempotent
    assert len(w.store.scores(w.spec.experiment_id)) == 6
    w.close()


def test_a_changed_artifact_is_not_graded_again(tmp_path: Path) -> None:
    w, store = _world(tmp_path)
    _lose_the_first_score(w)
    (trial,) = w.store.trials(w.spec.experiment_id)
    digest = store.bound(str(trial.trial_id))
    assert digest is not None
    blob = _blob(tmp_path / "artifacts", digest)
    blob.chmod(0o600)
    blob.write_bytes(blob.read_bytes() + b"x")
    assert w.run().stopped == "ARTIFACT_MISMATCH"
    assert w.store.scores(w.spec.experiment_id) == ()
    w.close()


def test_a_missing_artifact_stops_the_regrading(tmp_path: Path) -> None:
    w, store = _world(tmp_path)
    _lose_the_first_score(w)
    (trial,) = w.store.trials(w.spec.experiment_id)
    digest = store.bound(str(trial.trial_id))
    assert digest is not None
    _blob(tmp_path / "artifacts", digest).unlink()
    assert w.run().stopped == "ARTIFACT_MISSING"
    w.close()


def test_a_regrading_that_gives_another_outcome_stops(tmp_path: Path) -> None:
    w, _ = _world(tmp_path)
    _lose_the_first_score(w)
    real = w.grader.grade

    def other(request: e.GradingRequest) -> e.ScoreRecord:
        return real(request).model_copy(update={"task_outcome": e.TaskOutcome.FAIL, "points": 0})

    w.grader.grade = other  # type: ignore[method-assign]
    assert w.run().stopped == "REGRADE_MISMATCH"
    w.close()


def test_an_artifact_that_is_not_in_the_store_is_refused_before_grading(tmp_path: Path) -> None:
    w, _ = _world(tmp_path)

    class _Elsewhere:
        def put(self, files: Any) -> str:
            return artifact_digest(files)  # named, never stored

    w.executor.store = _Elsewhere()
    with pytest.raises(ctl.RunnerError, match="not in the store"):
        w.run()
    (trial,) = w.store.trials(w.spec.experiment_id)
    assert trial.invalid_reason is e.InvalidReason.RUNNER_FAILURE  # recorded as stopped
    assert w.grader.graded == []
    w.close()


def test_without_a_store_a_lost_score_still_stops(tmp_path: Path) -> None:
    w = rw.world(tmp_path)
    real = w.store.append_score
    calls = {"n": 0}

    def fail_once(record: e.ScoreRecord) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("synthetic store failure")
        real(record)

    w.store.append_score = fail_once  # type: ignore[method-assign]
    with pytest.raises(OSError, match="store failure"):
        w.controller.run(w.spec, w.doc)
    w.controller._unscored.clear()
    assert w.controller.run(w.spec, w.doc).stopped == "SCORE_MISSING"
    w.close()


# ---------------------------------------------------------------- the import contracts


@pytest.mark.parametrize(
    ("statement", "edge"),
    [
        (
            "import agent_core_eval.artifacts",
            "agent_core.runtime.planted -> agent_core_eval.artifacts",
        ),
        (
            "from agent_core.evaluation.ports import ArtifactStorePort",
            "agent_core.runtime.planted -> agent_core.evaluation.ports",
        ),
    ],
)
def test_the_agent_side_cannot_import_the_store(tmp_path: Path, statement: str, edge: str) -> None:
    src = tmp_path / "src"
    for name in (
        "agent_core",
        "agent_core_cli",
        "agent_core_broker",
        "agent_core_supervisor",
        "agent_core_eval",
    ):
        shutil.copytree(
            ROOT / "src" / name, src / name, ignore=shutil.ignore_patterns("__pycache__")
        )
    (src / "agent_core" / "runtime" / "planted.py").write_text(f"{statement}\n")
    result = subprocess.run(
        [
            str(Path(sys.executable).parent / "lint-imports"),
            str(ROOT / "pyproject.toml"),
            "--no-cache",
        ],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(src), "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 1
    assert edge in result.stdout


def test_the_bytes_are_checked_even_when_the_store_only_says_it_has_them(tmp_path: Path) -> None:
    """The port's ``has`` may only look for the name; the Controller still reads
    the bytes (``get``, which checks the digest) before it grades again."""
    w, store = _world(tmp_path)
    _lose_the_first_score(w)
    (trial,) = w.store.trials(w.spec.experiment_id)
    digest = store.bound(str(trial.trial_id))
    assert digest is not None
    blob = _blob(tmp_path / "artifacts", digest)
    blob.chmod(0o600)
    blob.write_bytes(blob.read_bytes() + b"x")

    class _NameOnly:
        def has(self, d: str) -> bool:
            return _blob(tmp_path / "artifacts", d).exists()

        def __getattr__(self, name: str) -> Any:
            return getattr(store, name)

    w.controller._artifacts = _NameOnly()
    assert w.run().stopped == "ARTIFACT_MISMATCH"
    w.close()
