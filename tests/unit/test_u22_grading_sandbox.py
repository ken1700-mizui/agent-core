"""U22: the grading sandbox's adapter (WP2-12 stage 3, the port only).

``SandboxGrader`` grades through ``SandboxPort``: the real P2 ``Broker`` with
its fake backend (it runs nothing) and the real ``BrokerClient``. The hidden
tests go into the grading bundle only, checked once and never read again; the
run is prepared with the agent's approved sandbox profile; its result is
bounded and must count every hidden test. The grading program itself
(``pytest_hidden``) is not written (the owner's approval, U07 6 item 4).

Synthetic only.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from agent_core.catalog import CatalogTamperedError, hidden_tests_digest
from agent_core.types import evaluation as e
from agent_core.types.ids import TrialId
from agent_core.types.sandbox import SandboxState, StartStatus
from agent_core_eval import grading_sandbox as gs
from support import grading_world as gw
from support import loop_runner_world as lr
from support import loop_world as lp

ROOT = Path(__file__).resolve().parents[2]
S, F = e.TaskOutcome.SUCCESS, e.TaskOutcome.FAIL


def _run(tmp_path: Path, **kw: Any) -> tuple[gw.World, Any]:
    w = gw.world(tmp_path, **kw)
    return w, w.loop.run()


# ---------------------------------------------------------------- the path


def test_every_trial_is_graded_in_the_grading_sandbox(tmp_path: Path) -> None:
    w, report = _run(tmp_path)
    assert report.stopped is None
    assert [t.task_outcome for t in report.trials] == [S] * 6
    scores = w.loop.store.scores(w.loop.spec.experiment_id)
    assert {(s.points, s.max_points) for s in scores} == {(2, 2)}
    assert len(w.fake.graded) == 6  # one grading run per trial
    assert w.fake.containers == {}  # every grading run was reaped
    w.close()


def test_a_wrong_report_is_a_graded_failure(tmp_path: Path) -> None:
    script = lr.always(lp.write("wrong\n"), lp.done())
    w = gw.world(tmp_path, script=script, loop_limits=lr.limits(max_repairs=0))
    report = w.loop.run()
    # the agent's own check refuses the wrong report: the Run fails, nothing is graded
    assert {t.task_outcome for t in report.trials} == {F}
    assert w.fake.graded == []
    w.close()


def test_hidden_tests_that_name_another_report_fail_every_test(tmp_path: Path) -> None:
    from agent_core.safety.workspace import file_digest

    hidden = {
        k: v.replace(file_digest(lp.GOOD.encode()).encode(), file_digest(b"other\n").encode())
        for k, v in gw.hidden_of(gw.rw.TASKS).items()
    }
    w = gw.world(tmp_path, hidden=hidden)
    w.grader.hidden_refs = {k: hidden_tests_digest(v) for k, v in hidden.items()}
    report = w.loop.run()
    assert {t.task_outcome for t in report.trials} == {F}
    scores = w.loop.store.scores(w.loop.spec.experiment_id)
    assert {(s.points, s.max_points) for s in scores} == {(0, 2)}
    w.close()


# ---------------------------------------------------------------- the hidden tests


def test_the_hidden_tests_are_in_the_grading_bundle_only(tmp_path: Path) -> None:
    w, _ = _run(tmp_path)
    marker = gw.HIDDEN_MARKER.encode()
    for bundle in w.fake.graded:
        paths = [f.path for f in bundle.files]
        assert gs.HIDDEN_PATH in paths
        assert all(p == gs.HIDDEN_PATH or p.startswith(gs.WORK_PREFIX) for p in paths)
        assert [f.path for f in bundle.files if marker in f.data] == [gs.HIDDEN_PATH]
    # the agent's runs: no request and no worktree file holds them
    for model in w.loop.site.models:
        assert all(gw.HIDDEN_MARKER not in r.model_dump_json() for r in model.requests)
    for tree in w.loop.site.used:
        assert all(marker not in p.read_bytes() for p in tree.root.rglob("*") if p.is_file())
    w.close()


def test_the_checked_bytes_are_the_ones_graded_and_never_read_again(tmp_path: Path) -> None:
    """Each grading reads the hidden tests once (then checks them); the bundle
    holds exactly those bytes. A second read in the same grading would show as
    more reads than gradings."""
    w, _ = _run(tmp_path)
    assert len(w.hidden.reads) == len(w.fake.graded) == 6
    for key, bundle in zip(w.hidden.reads, w.fake.graded, strict=True):
        hidden = next(f.data for f in bundle.files if f.path == gs.HIDDEN_PATH)
        assert hidden == w.hidden.contents[key]
    w.close()


def test_changed_hidden_tests_stop_the_experiment(tmp_path: Path) -> None:
    w = gw.world(tmp_path)
    key = gw.rw.TASKS[0].task_key
    w.hidden.contents[key] = w.hidden.contents[key] + b"\n# changed\n"
    report = w.loop.run()
    assert report.stopped == "HIDDEN_TESTS_MISMATCH"
    last = max(w.loop.store.trials(w.loop.spec.experiment_id), key=lambda t: t.order_index)
    assert last.invalid_reason is e.InvalidReason.GRADING_IMPOSSIBLE
    w.close()


def test_hidden_tests_are_checked_before_the_sandbox_is_asked(tmp_path: Path) -> None:
    w = gw.world(tmp_path)
    w.hidden.contents = {k: v + b"#" for k, v in w.hidden.contents.items()}
    request = e.GradingRequest(
        trial_id=gw.b.new_id(TrialId),
        experiment_id=w.loop.spec.experiment_id,
        task_ref=gw.rw.TASKS[0].task_ref(),
        artifact_hash=w.store.put({"workspace/out/report.txt": lp.GOOD.encode()}),
        grader_version="1.0.0",
    )
    with pytest.raises(CatalogTamperedError):
        w.grader.grade(request)
    assert w.prepares == []
    w.close()


# ---------------------------------------------------------------- confinement


def test_the_grading_run_is_prepared_with_the_agents_approved_profile(tmp_path: Path) -> None:
    w, _ = _run(tmp_path)
    assert w.prepares
    for request in w.prepares:
        assert request.sandbox_profile_hash == gw.APPROVED.profile_hash()
        assert request.image_digest == gw.APPROVED.image_id
    assert all(
        r.workspace_ref == b.bundle_ref() for r, b in zip(w.prepares, w.fake.graded, strict=True)
    )
    w.close()


def test_a_weaker_profile_is_not_prepared_and_no_score_is_given(tmp_path: Path) -> None:
    w, report = _run(tmp_path, profile=gw.WEAKER)
    assert {(t.task_outcome, t.invalid_reason) for t in report.trials} == {
        (e.TaskOutcome.INVALID_ENV, e.InvalidReason.GRADER_CRASH)
    }
    assert w.fake.graded == []
    assert w.loop.store.scores(w.loop.spec.experiment_id) == ()
    w.close()


@pytest.mark.parametrize(
    ("setting", "value"),
    [("contained", False), ("hangs", True), ("results", 0), ("results", 2)],
)
def test_a_run_without_a_checked_result_is_a_grader_crash(
    tmp_path: Path, setting: str, value: Any
) -> None:
    w = gw.world(tmp_path)
    setattr(w.fake, setting, value)
    w.grader.max_polls = 3
    report = w.loop.run()
    assert {(t.task_outcome, t.invalid_reason) for t in report.trials} == {
        (e.TaskOutcome.INVALID_ENV, e.InvalidReason.GRADER_CRASH)
    }
    w.close()


class _Port:
    """The SandboxPort client with one answer changed (a test of the adapter's checks)."""

    def __init__(self, inner: Any, **change: Any) -> None:
        self._inner, self._change = inner, change

    def start(self, request: Any) -> Any:
        result = self._inner.start(request)
        status = self._change.get("start_status")
        return result if status is None else result.model_copy(update={"status": status})

    def status(self, request: Any) -> Any:
        result = self._inner.status(request)
        state = self._change.get("state")
        if state is None:
            return result
        return result.model_copy(update={"state": state, "exit_code": None})

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


@pytest.mark.parametrize(
    "change",
    [{"start_status": StartStatus.DUPLICATE}, {"state": SandboxState.STOPPED}],
    ids=["a start that is not a new run", "a run that was stopped"],
)
def test_only_a_new_finished_run_gives_a_score(tmp_path: Path, change: dict[str, Any]) -> None:
    w = gw.world(tmp_path)
    w.grader.sandbox = _Port(w.grader.sandbox, **change)
    report = w.loop.run()
    assert {(t.task_outcome, t.invalid_reason) for t in report.trials} == {
        (e.TaskOutcome.INVALID_ENV, e.InvalidReason.GRADER_CRASH)
    }
    w.close()


# ---------------------------------------------------------------- the result


@pytest.mark.parametrize(
    "result",
    [
        b"not json",
        b"[]",
        json.dumps({"passed": 2, "failed": 0}).encode(),
        json.dumps({"passed": 2, "failed": 0, "errors": 0, "extra": 1}).encode(),
        json.dumps({"passed": -1, "failed": 3, "errors": 0}).encode(),
        json.dumps({"passed": 2.0, "failed": 0, "errors": 0}).encode(),
        json.dumps({"passed": True, "failed": 1, "errors": 0}).encode(),
        json.dumps({"passed": 1, "failed": 0, "errors": 0}).encode(),  # 1 of 2 tests
        json.dumps({"passed": 3, "failed": 0, "errors": 0}).encode(),  # 3 of 2 tests
        # valid JSON, only too large (trailing white space)
        json.dumps({"passed": 2, "failed": 0, "errors": 0}).encode() + b" " * gs.MAX_RESULT_BYTES,
    ],
)
def test_a_result_that_is_not_the_fixed_form_is_refused(result: bytes) -> None:
    with pytest.raises(gs.GradingSandboxError):
        gs.score_of_result(result, 2)


@pytest.mark.parametrize(
    ("result", "outcome", "passed"),
    [
        ({"passed": 2, "failed": 0, "errors": 0}, S, 2),
        ({"passed": 1, "failed": 1, "errors": 0}, F, 1),
        ({"passed": 1, "failed": 0, "errors": 1}, F, 1),
    ],
)
def test_only_every_test_passing_is_a_success(
    result: dict[str, int], outcome: e.TaskOutcome, passed: int
) -> None:
    assert gs.score_of_result(json.dumps(result).encode(), 2) == (outcome, passed, 2)


def test_the_hidden_tests_are_counted_as_syntax() -> None:
    assert gs.hidden_test_count(b"def test_a():\n    pass\n\nasync def test_b():\n    pass\n") == 2
    # only top-level functions count (a method of a class is not counted)
    assert (
        gs.hidden_test_count(b"def test_a(): pass\n\nclass TestX:\n    def test_m(self): pass\n")
        == 1
    )
    with pytest.raises(gs.GradingSandboxError):
        gs.hidden_test_count(b"def helper():\n    pass\n")
    with pytest.raises(gs.GradingSandboxError):
        gs.hidden_test_count(b"def (:\n")


def test_the_grading_bundle_holds_the_worktree_and_the_hidden_tests_only() -> None:
    bundle = gs.grading_bundle({"b.txt": b"b", "a/x.txt": b"x"}, b"def test_a(): pass\n")
    assert [f.path for f in bundle.files] == ["hidden/test_hidden.py", "work/a/x.txt", "work/b.txt"]
    with pytest.raises(ValueError, match="TOO_MANY_FILES"):
        gs.grading_bundle({f"f{i}.txt": b"x" for i in range(40)}, b"def test_a(): pass\n")


# ---------------------------------------------------------------- the import contracts


def test_the_agent_side_cannot_import_the_grading_adapter(tmp_path: Path) -> None:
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
    (src / "agent_core" / "runtime" / "planted.py").write_text(
        "import agent_core_eval.grading_sandbox\n"
    )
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
    assert "agent_core.runtime.planted -> agent_core_eval.grading_sandbox" in result.stdout
