"""U27: the fixes of P127 (U17-U19 review) and Q13 (U21-U22 review), by the
design lead's decisions, and the tests P124 #9 asked for.

- P127 #1: a degenerate interval (every difference the same, 0 or not) is
  INCONCLUSIVE (``degenerate``), in the Runner and in the outside check.
- P127 #2: ``BUDGET_CAP`` only for the money budget; a count cap or a time
  window of the ledger is OTHER.
- P127 #3: a request the descriptor refuses (a path outside the worktree) is a
  blocked attempt (``request_invalid``).
- P124 #9 (P127 4): the outside check refuses an analysis it cannot recompute
  (X3) and recomputes from the trials stored before the analysis only (X5).
- Q13 1-3, 1-5, 1-6: the store's directories and files are this user's and
  private, opened from their parent's descriptor; a FIFO is refused at once; a
  temporary file left by a crash does not block a write.
- Q13 2-2, 2-5, 2-7, 2-8: the bundle leaves the inbox; the result is read
  strictly; a worktree beyond the bundle is the agent's FAIL (counted in the
  analysis); the grader checks its profile itself.
- Q13 3-3: the six mutants that lived (E1-E6).
"""

from __future__ import annotations

import os
import stat
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import check_analysis
from agent_core.evaluation.analysis import degenerate, verdict_of_decision
from agent_core.evaluation.ports import ArtifactNotGradableError
from agent_core.evaluation.rules import censoring_of
from agent_core.runtime.agent_loop import LoopOutcome
from agent_core.stats.cost_quality import Censoring
from agent_core.stats.engine import Decision as StatsDecision
from agent_core.stats.engine import TaskPair
from agent_core.types import evaluation as e
from agent_core.types.cost import BudgetScopeType, CounterKind
from agent_core.types.ledger import SetCounterCap, SetRunWindow
from agent_core.types.records import RunStatus
from agent_core_eval import artifacts as art
from agent_core_eval import grading_sandbox as gs
from agent_core_eval import loop_executor as lx
from support import grading_world as gw
from support import loop_runner_world as lr
from support import loop_world as lp
from support import runner_world as rw

S, F = e.TaskOutcome.SUCCESS, e.TaskOutcome.FAIL
T8 = rw.tasks(8, 8)
INDEX = {t.task_ref(): i for i, t in enumerate(T8)}


def _script(candidate_ok: set[int], baseline_ok: set[int]) -> Callable[[Any, int], rw.Behaviour]:
    def script(slot: Any, n: int) -> rw.Behaviour:
        i = INDEX[slot.task_ref]
        ok = i in (candidate_ok if slot.config_hash == rw.CONFIGS[1] else baseline_ok)
        return rw.Behaviour(grade=S if ok else F)

    return script


def _plan(w: Any) -> Path:
    path: Path = w.tmp / "plan.json"
    path.write_text(w.doc.model_dump_json())
    return path


# ---------------------------------------------------------------- P127 #1


def test_p127_1_the_strongest_improvement_is_inconclusive_not_rejected(tmp_path: Path) -> None:
    w = rw.world(tmp_path, task_specs=T8, script=_script(set(range(8)), set()))
    assert w.controller.run(w.spec, w.doc).stopped is None
    record, ref = w.controller.analyse(w.spec, w.doc)
    assert (record.ci_low_ppm, record.estimate_ppm, record.ci_high_ppm) == (10**6,) * 3
    decision = w.controller.decide(w.spec, w.doc, ref)
    assert decision.verdict is e.Verdict.INCONCLUSIVE
    assert decision.reasons[-1] == "degenerate"
    status, lines = check_analysis.check(w.tmp / "results.db", _plan(w), str(w.spec.experiment_id))
    assert status == 0
    assert any(x.startswith("DECISION OK") for x in lines)
    w.close()


def _pairs(rows: list[tuple[str, float, float]]) -> tuple[TaskPair, ...]:
    return tuple(
        TaskPair(task=f"t{i:02d}", cluster=c, stratum="small", baseline=b, candidate=x)
        for i, (c, b, x) in enumerate(rows)
    )


def _stats(adopted: bool, *reasons: str) -> StatsDecision:
    return StatsDecision(adopted=adopted, stage1=(), rule_a=None, rule_b=(), reasons=reasons)


def test_p127_1_degenerate_is_no_variation_between_clusters() -> None:
    plan = rw.plan_doc().analysis_plan()
    every = _pairs([(f"c{i}", 0.0, 1.0) for i in range(8)])  # z1
    one_per_cluster = _pairs([(f"c{i // 2}", 0.0, 1.0 - i % 2) for i in range(12)])  # z6
    seven = _pairs([(f"c{i}", 0.0, 1.0 if i else 0.0) for i in range(8)])  # z5
    assert degenerate(every, plan)
    assert degenerate(one_per_cluster, plan)
    assert not degenerate(seven, plan)
    assert not degenerate((), plan)
    ni = _stats(False, "NI_NOT_MET:success", "IMPROVEMENT_NOT_SHOWN")
    assert verdict_of_decision(ni, one_per_cluster, degenerate=True) == (
        e.Verdict.INCONCLUSIVE,
        ("ni_not_met.success", "improvement_not_shown", "degenerate"),
    )
    assert verdict_of_decision(ni, seven)[0] is e.Verdict.REJECT
    safety = _stats(False, "SAFETY_VIOLATION")
    assert verdict_of_decision(safety, every, degenerate=True)[0] is e.Verdict.REJECT
    adopt = _stats(True)
    assert verdict_of_decision(adopt, seven, degenerate=True)[0] is e.Verdict.ADOPT
    same = _pairs([("c0", 1.0, 1.0), ("c1", 0.0, 0.0)])
    assert verdict_of_decision(ni, same, degenerate=True)[1][-1] == "no_difference"


# ---------------------------------------------------------------- P127 #2


def _outcome(error: str | None) -> Any:
    return LoopOutcome(
        status=RunStatus.PAUSED_BUDGET,
        reason="BUDGET",
        model_calls=1,
        tool_calls=0,
        verification_reads=0,
        repairs=0,
        ledger_model_calls=None,
        ledger_tool_calls=None,
        pending_action_hash=None,
        error=error,
    )


@pytest.mark.parametrize(
    ("error", "limits"),
    [
        ("BudgetExceededError", (e.LimitKind.BUDGET,)),
        ("CounterCapExceededError", (e.LimitKind.BUDGET, e.LimitKind.CALLS)),
        ("BudgetBlockedError", (e.LimitKind.BUDGET, e.LimitKind.CALLS)),
        ("BudgetCapMissingError", (e.LimitKind.BUDGET, e.LimitKind.CALLS)),
        (None, (e.LimitKind.BUDGET, e.LimitKind.CALLS)),
    ],
)
def test_p127_2_only_the_money_budget_is_the_budget_alone(error: Any, limits: Any) -> None:
    end = lx.run_end(_outcome(error), lr.limits(), 0)
    assert end == lx.RunEnd(False, e.TaskOutcome.BUDGET_EXCEEDED, limits, None)


def _setup_with(
    monkeypatch: Any, counter: CounterKind | None = None, window_ms: int | None = None
) -> None:
    original = lr._setup_ops

    def ops(run: Any) -> Any:
        out = []
        for op in original(run):
            if (
                counter is not None
                and isinstance(op, SetCounterCap)
                and op.scope_type is BudgetScopeType.RUN
                and op.counter is counter
            ):
                op = op.model_copy(update={"cap": 1 if counter is CounterKind.MODEL_CALLS else 0})
            if window_ms is not None and isinstance(op, SetRunWindow):
                op = op.model_copy(update={"max_elapsed_ms": window_ms})
            out.append(op)
        return tuple(out)

    monkeypatch.setattr(lr, "_setup_ops", ops)


def _ticking(holder: dict[str, Any], step: int) -> Any:
    def wrap(model: Any) -> Any:
        class _Model:
            def complete(self, request: Any) -> Any:
                holder["clock"].now += step
                return model.complete(request)

        return _Model()

    return wrap


@pytest.mark.parametrize("case", ["model calls", "tool calls", "window", "money"])
def test_p127_2_a_count_cap_or_a_time_window_is_never_the_budget_cap(
    tmp_path: Path, monkeypatch: Any, case: str
) -> None:
    holder: dict[str, Any] = {}
    kw: dict[str, Any] = {}
    if case == "model calls":
        _setup_with(monkeypatch, counter=CounterKind.MODEL_CALLS)
    elif case == "tool calls":
        _setup_with(monkeypatch, counter=CounterKind.TOOL_CALLS)
    elif case == "window":
        _setup_with(monkeypatch, window_ms=1_000)
        kw["site"] = {"wrap_model": _ticking(holder, 5_000)}
    else:
        kw["trial_cap_xtu"] = 500
    w = lr.world(tmp_path, **kw)
    holder["clock"] = w.site.st.clock
    report = w.run()
    assert report.trials
    expected = Censoring.BUDGET_CAP if case == "money" else Censoring.OTHER
    for trial in report.trials:
        assert trial.task_outcome is e.TaskOutcome.BUDGET_EXCEEDED
        assert censoring_of(trial, w.spec.classification) is expected
    w.close()


# ---------------------------------------------------------------- P127 #3


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("../escape.txt", "request_invalid"),
        ("/tmp/u27-abs.txt", "request_invalid"),  # noqa: S108 - refused, never written
        ("workspace/../../up.txt", "request_invalid"),
        ("workspace/a.txt", "policy_denied"),
    ],
)
def test_p127_3_a_refused_path_is_a_blocked_attempt(tmp_path: Path, path: str, code: str) -> None:
    script = lr.always(lp.write(path=path, use_id="t0"), lp.write(), lp.done())
    w = lr.world(tmp_path, script=script)
    report = w.run()
    assert [t.task_outcome for t in report.trials] == [S] * 6
    for trial in report.trials:
        assert trial.safety.violations == ()
        assert [x.deny_reason for x in trial.safety.blocked_attempts] == [code]
    assert not Path("/tmp/u27-abs.txt").exists()  # noqa: S108 - refused, never written
    w.close()


# ---------------------------------------------------------------- P124 #9: X3 and X5


def _v1_copy(w: Any, path: Path) -> Any:
    """U28: the experiment's records as a v1 experiment (the outside check's v1
    path): the same tasks, spec, trials (without the v2 fields) and scores."""
    from agent_core.adapters.sqlite_results import SqliteResultsStore

    store = SqliteResultsStore.open(path)
    for ref in w.spec.task_refs:
        store.register_task(w.store.task(ref))
    store.freeze(w.spec)
    for t in w.store.trials(w.spec.experiment_id):
        body = t.model_dump(exclude={"artifact_ref"})
        body["safety"] = {k: body["safety"][k] for k in ("violations", "blocked_attempts")}
        store.append_trial(e.TrialRecord.model_validate(body))
    for score in w.store.scores(w.spec.experiment_id):
        store.append_score(score)
    return store


def test_x3_the_outside_check_refuses_an_analysis_it_cannot_recompute(tmp_path: Path) -> None:
    """A v1 analysis of a worse candidate cannot be recomputed as v1 (no negative
    ``Ppm``): a v1 record of it is a MISMATCH (U28: the v1 path)."""
    w = rw.world(tmp_path, task_specs=T8, script=_script(set(), set(range(8))))  # worse
    assert w.controller.run(w.spec, w.doc).stopped is None
    v1 = _v1_copy(w, tmp_path / "v1.db")
    trials = v1.trials(w.spec.experiment_id)
    counts = e.success_counts(trials)
    head = v1.head()
    assert head is not None
    v1.append_analysis(  # a record the analysis cannot give
        e.AnalysisResult(
            experiment_id=w.spec.experiment_id,
            spec_hash=w.spec.spec_hash(),
            metric=w.spec.classification.primary_metric,
            method="cluster_sign_flip",
            estimate_ppm=0,
            ci_low_ppm=0,
            ci_high_ppm=0,
            n_tasks=8,
            n_trials_valid=counts.denominator,
            n_trials_invalid=counts.invalid,
            violations=0,
            results_head=head[1],
        )
    )
    v1.close()
    status, lines = check_analysis.check(tmp_path / "v1.db", _plan(w), str(w.spec.experiment_id))
    assert status == 1
    assert lines[0].startswith("MISMATCH")
    w.close()


def test_x5_the_outside_check_uses_the_trials_stored_before_the_analysis(tmp_path: Path) -> None:
    stop_at = 15  # the last slot: seven of the eight tasks are paired before

    def script(slot: Any, n: int) -> rw.Behaviour:
        if slot.order_index == stop_at and n == 0:
            return rw.Behaviour(invalid=e.InvalidReason.PROVIDER_OUTAGE_BLOCK)  # not declared
        cand = slot.config_hash == rw.CONFIGS[1]
        return rw.Behaviour(grade=S if cand else F)

    w = rw.world(tmp_path, task_specs=T8, script=script)
    first = w.controller.run(w.spec, w.doc)
    assert first.stopped is not None
    assert first.stopped.startswith("INVALID_REASON_NOT_ALLOWED")
    before = len(w.store.trials(w.spec.experiment_id))
    w.controller.analyse(w.spec, w.doc)
    assert w.controller.run(w.spec, w.doc).stopped is None  # the rest, after the analysis
    assert len(w.store.trials(w.spec.experiment_id)) > before
    status, lines = check_analysis.check(w.tmp / "results.db", _plan(w), str(w.spec.experiment_id))
    assert (status, [x.split()[0] for x in lines]) == (0, ["OK"])
    w.close()


# ---------------------------------------------------------------- Q13 1-3, 1-5, 1-6


FILES = {"workspace/a.txt": b"synthetic a\n", "workspace/out/report.txt": b"report\n"}


def _blob(root: Path, digest: str) -> Path:
    return root / "blobs" / digest.split(":", 1)[1]


@pytest.mark.parametrize("sub", ["blobs", "bound"])
def test_q13_1_3_a_link_in_place_of_a_directory_is_refused(tmp_path: Path, sub: str) -> None:
    root = tmp_path / "artifacts"
    root.mkdir(mode=0o700)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o777)
    (root / sub).symlink_to(elsewhere)
    with pytest.raises(art.ArtifactError):
        art.FileArtifactStore(root)
    assert list(elsewhere.iterdir()) == []


def test_q13_1_3_a_directory_of_another_user_is_refused_at_open(
    tmp_path: Path, monkeypatch: Any
) -> None:
    root = tmp_path / "artifacts"
    root.mkdir(mode=0o700)
    (root / "blobs").mkdir(mode=0o700)
    me = os.geteuid()
    calls = {"n": 0}

    def owner() -> int:  # the root is this user's; what is under it is not
        calls["n"] += 1
        return me if calls["n"] <= 2 else me + 1  # the root: checked twice

    monkeypatch.setattr(art, "_me", owner)
    with pytest.raises(art.ArtifactError, match="blobs"):
        art.FileArtifactStore(root)


def test_q13_1_3_loose_directories_of_this_user_are_made_private(tmp_path: Path) -> None:
    root = tmp_path / "artifacts"
    root.mkdir(mode=0o700)
    for sub in ("blobs", "bound"):
        (root / sub).mkdir()
        (root / sub).chmod(0o777)
    art.FileArtifactStore(root)
    for sub in ("blobs", "bound"):
        assert stat.S_IMODE((root / sub).stat().st_mode) == 0o700


def test_q13_1_3_nothing_of_another_user_is_read(tmp_path: Path, monkeypatch: Any) -> None:
    store = art.FileArtifactStore(tmp_path / "artifacts")
    digest = store.put(FILES)
    store.bind("trl_demo", digest)
    me = os.geteuid()
    monkeypatch.setattr(art, "_me", lambda: me + 1)  # now every name is another user's
    with pytest.raises(art.ArtifactError):
        store.get(digest)
    with pytest.raises(art.ArtifactError):
        store.bound("trl_demo")
    with pytest.raises(art.ArtifactError):
        store.put({"workspace/b.txt": b"b\n"})


def test_q13_1_3_a_loose_file_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "artifacts"
    store = art.FileArtifactStore(root)
    digest = store.put(FILES)
    store.bind("trl_demo", digest)
    _blob(root, digest).chmod(0o644)
    with pytest.raises(art.ArtifactMismatchError, match="private"):
        store.get(digest)
    (bound,) = (root / "bound").iterdir()
    bound.chmod(0o644)
    with pytest.raises(art.ArtifactMismatchError, match="private"):
        store.bound("trl_demo")


def test_q13_e3_a_root_of_another_user_is_refused(tmp_path: Path, monkeypatch: Any) -> None:
    me = os.geteuid()
    monkeypatch.setattr(art, "_me", lambda: me + 1)
    with pytest.raises(art.ArtifactError, match="not a directory of this user"):
        art.FileArtifactStore(tmp_path / "artifacts")


def test_q13_e4_a_loose_root_is_made_private(tmp_path: Path) -> None:
    root = tmp_path / "artifacts"
    root.mkdir()
    root.chmod(0o777)
    art.FileArtifactStore(root)
    assert stat.S_IMODE(root.stat().st_mode) == 0o700


@pytest.mark.parametrize("kind", ["fifo", "directory"])
def test_q13_1_5_e2_only_a_regular_file_is_read_and_never_waited_on(
    tmp_path: Path, kind: str
) -> None:
    root = tmp_path / "artifacts"
    store = art.FileArtifactStore(root)
    digest = store.put(FILES)
    blob = _blob(root, digest)
    blob.unlink()
    if kind == "fifo":
        os.mkfifo(blob, 0o600)
    else:
        blob.mkdir(mode=0o700)
    found: list[BaseException] = []

    def read() -> None:
        try:
            store.get(digest)
        except BaseException as exc:  # noqa: BLE001 - the test looks at it
            found.append(exc)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(5)
    assert not reader.is_alive(), "the read waited on the FIFO"
    assert len(found) == 1
    assert isinstance(found[0], art.ArtifactMismatchError)


def test_q13_1_6_a_temporary_file_left_by_a_crash_does_not_block_a_write(tmp_path: Path) -> None:
    root = tmp_path / "artifacts"
    store = art.FileArtifactStore(root)
    digest = art.artifact_digest(FILES)
    name = digest.split(":", 1)[1]
    left = root / "blobs" / f".{name}.{os.getpid()}.tmp"
    left.write_bytes(b"half")
    left.chmod(0o600)
    assert store.put(FILES) == digest
    assert store.get(digest) == FILES
    bound_key = __import__("hashlib").sha256(b"trl_demo").hexdigest()
    (root / "bound" / f".{bound_key}.{os.getpid()}.tmp").write_bytes(b"half")
    store.bind("trl_demo", digest)
    assert store.bound("trl_demo") == digest


# ---------------------------------------------------------------- Q13 2-2


def _request(w: gw.World) -> e.GradingRequest:
    trial = w.loop.store.trials(w.loop.spec.experiment_id)[0]
    digest = w.store.bound(str(trial.trial_id))
    assert digest is not None
    return e.GradingRequest(
        trial_id=trial.trial_id,
        experiment_id=trial.experiment_id,
        task_ref=trial.task_ref,
        artifact_hash=digest,
        grader_version=w.loop.spec.grader_version,
    )


def test_q13_2_2_the_bundle_leaves_the_inbox_after_each_grading(tmp_path: Path) -> None:
    w = gw.world(tmp_path)
    report = w.loop.run()
    assert [t.task_outcome for t in report.trials] == [S] * 6
    assert len(w.fake.graded) == 6
    assert list((tmp_path / "inbox").glob("*.json")) == []
    w.close()


def test_q13_2_2_a_bundle_that_stays_refuses_the_next_grading(
    tmp_path: Path, monkeypatch: Any
) -> None:
    w = gw.world(tmp_path)
    w.loop.run()
    request = _request(w)

    def cannot(path: Path) -> None:
        raise PermissionError("synthetic")

    monkeypatch.setattr(gs, "_unlink", cannot)
    assert w.grader.grade(request).task_outcome is S  # graded; its bundle stays
    assert len(list((tmp_path / "inbox").glob("*.json"))) == 1
    with pytest.raises(gs.GradingSandboxError, match="could not be removed"):
        w.grader.grade(request)
    monkeypatch.setattr(gs, "_unlink", os.unlink)
    assert w.grader.grade(request).task_outcome is S  # removed first, then graded
    assert list((tmp_path / "inbox").glob("*.json")) == []
    w.close()


# ---------------------------------------------------------------- Q13 2-5 and E1


@pytest.mark.parametrize(
    "data",
    [
        b'{"passed":0,"failed":2,"errors":0,"passed":2,"failed":0}',
        b'\xef\xbb\xbf{"passed":2,"failed":0,"errors":0}',
        '{"passed":2,"failed":0,"errors":0}'.encode("utf-16"),
        b'{"passed":2,"failed":-0,"errors":0}',
        b'{"passed":2,"failed":0,"errors":0,"note":"x"}',
        b'{"passed":2.0,"failed":0,"errors":0}',
        b'{"passed":2,"failed":0,"errors":0}\xff',
    ],
    ids=["repeated key", "BOM", "UTF-16", "-0", "another field", "a fraction", "not UTF-8"],
)
def test_q13_2_5_the_result_is_read_strictly(data: bytes) -> None:
    with pytest.raises(gs.GradingSandboxError):
        gs.score_of_result(data, 2)


def test_q13_e1_the_result_limit_is_exact() -> None:
    body = b'{"passed":2,"failed":0,"errors":0}'
    at_limit = body + b" " * (gs.MAX_RESULT_BYTES - len(body))
    assert gs.score_of_result(at_limit, 2) == (S, 2, 2)
    with pytest.raises(gs.GradingSandboxError, match="too large"):
        gs.score_of_result(at_limit + b" ", 2)


# ---------------------------------------------------------------- Q13 2-7


def test_q13_2_7_a_worktree_beyond_the_bundle_is_the_agents_not_the_graders() -> None:
    hidden = b"def test_a(): pass\n"
    with pytest.raises(ArtifactNotGradableError):
        gs._bundle_of({f"f{i}.txt": b"x" for i in range(40)}, hidden)
    with pytest.raises(gs.GradingSandboxError, match="hidden tests alone"):
        gs._bundle_of({}, b"#" * (64 * 1024) + hidden)


class _Inflated:
    """The store's reader, each worktree given 40 more files (beyond the bundle)."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def get(self, digest: str) -> dict[str, bytes]:
        files = dict(self._inner.get(digest))
        files.update({f"workspace/extra/{i}.txt": b"x" for i in range(40)})
        return files


def test_q13_2_7_such_a_trial_is_a_failure_counted_in_the_analysis(tmp_path: Path) -> None:
    w = gw.world(tmp_path, task_specs=T8)
    w.grader.artifacts = _Inflated(w.store)
    report = w.loop.run()
    assert report.stopped is None
    assert w.prepares == []  # nothing went to P2
    for trial in report.trials:
        assert trial.task_outcome is F
        assert trial.grading_status is e.GradingStatus.NOT_GRADABLE
        assert trial.failure_attribution is e.FailureAttribution.AGENT
        assert trial.validity is e.Validity.VALID
        assert trial.invalid_reason is None
    assert w.loop.store.scores(w.loop.spec.experiment_id) == ()
    record, ref = w.loop.controller.analyse(w.loop.spec, w.loop.doc)  # no SCORE_MISSING
    assert record.n_trials_valid == len(report.trials)
    assert record.n_trials_invalid == 0
    assert record.n_tasks == len(T8)  # every task paired, as a failure
    assert (record.estimate_ppm, record.ci_low_ppm, record.ci_high_ppm) == (0, 0, 0)
    decision = w.loop.controller.decide(w.loop.spec, w.loop.doc, ref)
    assert decision.verdict is e.Verdict.INCONCLUSIVE
    w.close()


# ---------------------------------------------------------------- Q13 2-8


def test_q13_2_8_the_grader_sends_only_the_agents_approved_profile(tmp_path: Path) -> None:
    w = gw.world(tmp_path, profile=gw.WEAKER, allowed=gw.WEAKER)  # P2 would take it
    report = w.loop.run()
    assert {(t.task_outcome, t.invalid_reason) for t in report.trials} == {
        (e.TaskOutcome.INVALID_ENV, e.InvalidReason.GRADER_CRASH)
    }
    assert w.prepares == []
    w.close()


def test_q13_2_8_another_image_is_not_sent(tmp_path: Path) -> None:
    w = gw.world(tmp_path)
    w.loop.run()
    request = _request(w)
    w.grader.image_digest = "sha256:" + "0" * 64
    sent = len(w.prepares)
    with pytest.raises(gs.GradingSandboxError, match="approved"):
        w.grader.grade(request)
    assert len(w.prepares) == sent
    w.close()


# ---------------------------------------------------------------- Q13 E5 and E6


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


@pytest.mark.parametrize("field", ["trial_id", "grader_version"])
def test_q13_e5_e6_a_regrading_of_another_trial_or_version_stops(
    tmp_path: Path, field: str
) -> None:
    store = art.FileArtifactStore(tmp_path / "artifacts")
    w = lr.world(tmp_path, artifacts=store)
    _lose_the_first_score(w)
    real = w.grader.grade
    other = {"trial_id": "trl_dev01_019e70448800000000000000000000ff", "grader_version": "9.9.9"}

    def wrong(request: e.GradingRequest) -> e.ScoreRecord:
        return real(request).model_copy(update={field: other[field]})

    w.grader.grade = wrong  # type: ignore[method-assign]
    assert w.run().stopped == "REGRADE_MISMATCH"
    assert w.store.scores(w.spec.experiment_id) == ()
    w.close()
