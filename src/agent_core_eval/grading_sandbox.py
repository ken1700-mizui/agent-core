"""U22: the grading sandbox's adapter (WP2-12 stage 3, the port only).

``SandboxGrader`` is a ``GraderPort`` that grades one trial in its own
sandbox through ``SandboxPort`` (the P2 broker): the trial's artifact (U21,
read and checked from the evaluation side's store) and the task's hidden tests
(checked once at their use, ``verified_hidden_tests``) form one input bundle;
the fixed grading program runs on it; its result file is read back as
untrusted data and checked.

What it keeps:

- The hidden tests go into the grading bundle only (under ``hidden/``; the
  worktree under ``work/``). The agent's runs never get them: the agent side
  cannot import this module or the hidden-tests source (import contracts), and
  the bundle is written here, on the evaluation side.
- The checked bytes are the ones placed in the bundle: the hidden tests are
  read once per grading, never again after the check.
- A run that is not contained, that did not finish, or whose result is not the
  fixed form is not a score: ``GradingSandboxError`` (the Controller records
  the trial as ``GRADER_CRASH``).

- The grading run is prepared with the same approved sandbox profile as the
  agent's runs (no network, the approved image, the resource limits); P2
  refuses any other profile.
- The result is bounded (``MAX_RESULT_BYTES``) and its counts must add up to
  the hidden tests' count (their top-level ``test*`` functions, read as syntax).
  U27 (Q13 2-5): it is read strictly: UTF-8 without a BOM, no repeated key, the
  three integers written plainly (no sign, no fraction, no exponent).
- U27 (Q13 2-2): the bundle (it holds the hidden tests) leaves the inbox after
  each grading; one that cannot be removed is kept in mind and the next
  grading is refused until it is gone (closed).
- U27 (Q13 2-7): a worktree beyond the bundle's limits is the agent's: the
  grader raises ``ArtifactNotGradableError`` and the Controller records the
  agent's FAIL (not gradable), never an invalid trial. Hidden tests that do not
  fit alone are the evaluation side's (``GradingSandboxError``).
- U27 (Q13 2-8): the grader checks itself that the profile and image it sends
  are the agent's approved ones (``approved_profile_hash``,
  ``approved_image_digest``) before P2 is asked.

Stage 1 to 3: here the backend is P2's fake one (it runs nothing). Only the
grading program's name and reference are fixed here (``pytest_hidden@0.1.0``);
the program itself is not written: its implementation waits for the owner's
approval (U07 6, item 4), and a real run for SG-1.
"""

from __future__ import annotations

import ast
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Protocol

from agent_core.adapters.sandbox_inbox import write_bundle
from agent_core.evaluation.grading import (
    HiddenTestsSource,
    grading_evidence_ref,
    verified_hidden_tests,
)
from agent_core.evaluation.ports import ArtifactNotGradableError
from agent_core.ports.sandbox import SandboxPort
from agent_core.types.evaluation import GradingRequest, GradingStatus, ScoreRecord, TaskOutcome
from agent_core.types.ids import AttemptId, PermitId, ReceiptId, RequestId
from agent_core.types.sandbox import (
    CollectRequest,
    Containment,
    PrepareRequest,
    ReapRequest,
    SandboxState,
    StartRequest,
    StartStatus,
    StatusRequest,
)
from agent_core.types.sandbox_io import DEFAULT_LIMITS, BundleFile, InputBundle, check_limits
from agent_core.types.values import sha256_digest

GRADING_PROGRAM: Final = "pytest_hidden@0.1.0"
GRADING_PROGRAM_REF: Final = sha256_digest(f"agent-core/grading-program/{GRADING_PROGRAM}".encode())
HIDDEN_PATH: Final = "hidden/test_hidden.py"
WORK_PREFIX: Final = "work/"
RESULT_PATH: Final = "result.json"
MAX_RESULT_BYTES: Final = 4_096
_FINISHED: Final = frozenset({SandboxState.FINISHED})
_unlink: Callable[[Path], None] = os.unlink  # Q13 2-2 (a seam for the tests)


class GradingSandboxError(Exception):
    """The grading run gives no score (the evaluation side's failure)."""


class ArtifactReader(Protocol):
    def get(self, digest: str) -> Mapping[str, bytes]: ...


def grading_bundle(work: Mapping[str, bytes], hidden: bytes) -> InputBundle:
    """The one input of a grading run: the worktree under ``work/`` and the
    hidden tests at ``hidden/test_hidden.py`` (nothing else)."""
    files = [BundleFile.of(WORK_PREFIX + path, data) for path, data in work.items()]
    files.append(BundleFile.of(HIDDEN_PATH, hidden))
    ordered = tuple(sorted(files, key=lambda f: f.path))
    check_limits(ordered, DEFAULT_LIMITS)
    return InputBundle(files=ordered)


def _bundle_of(work: Mapping[str, bytes], hidden: bytes) -> InputBundle:
    """Q13 2-7: a worktree beyond the limits is the agent's (its FAIL); hidden
    tests that do not fit alone are the evaluation side's."""
    try:
        return grading_bundle(work, hidden)
    except ValueError as exc:
        try:
            grading_bundle({}, hidden)
        except ValueError:
            raise GradingSandboxError("the hidden tests alone exceed the bundle") from None
        raise ArtifactNotGradableError(f"the worktree exceeds the grading bundle: {exc}") from None


def hidden_test_count(hidden: bytes) -> int:
    """The hidden tests' count: their module's top-level ``test*`` functions
    (read as syntax, never run here)."""
    try:
        tree = ast.parse(hidden)
    except (SyntaxError, ValueError):
        raise GradingSandboxError("the hidden tests are not a Python module") from None
    count = sum(
        1
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test")
    )
    if count == 0:
        raise GradingSandboxError("the hidden tests hold no test")
    return count


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise GradingSandboxError("the result repeats a key")
    return dict(pairs)


def _plain_int(text: str) -> int:
    if not text.isdigit() or (len(text) > 1 and text[0] == "0"):
        raise GradingSandboxError("the result counts are not plain non-negative integers")
    return int(text)


def _refused(text: str) -> Any:
    raise GradingSandboxError("the result counts are not plain non-negative integers")


def score_of_result(data: bytes, expected_tests: int) -> tuple[TaskOutcome, int, int]:
    """The fixed result form: ``{"passed": n, "failed": m, "errors": k}``
    (non-negative integers, nothing else, at most ``MAX_RESULT_BYTES``) whose
    sum is the hidden tests' count. SUCCESS only with no failure and no error.
    U27 (Q13 2-5): UTF-8 without a BOM, each key once, plain digits only."""
    if len(data) > MAX_RESULT_BYTES:
        raise GradingSandboxError("the result is too large")
    if data.startswith(b"\xef\xbb\xbf"):
        raise GradingSandboxError("the result is not plain UTF-8 JSON")
    try:
        text = data.decode("utf-8", errors="strict")
        result = json.loads(
            text,
            object_pairs_hook=_unique_keys,
            parse_int=_plain_int,
            parse_float=_refused,
            parse_constant=_refused,
        )
    except (UnicodeDecodeError, ValueError):
        raise GradingSandboxError("the result is not JSON") from None
    if not isinstance(result, dict) or set(result) != {"passed", "failed", "errors"}:
        raise GradingSandboxError("the result is not the fixed form")
    counts = [result[k] for k in ("passed", "failed", "errors")]
    if any(type(c) is not int or c < 0 for c in counts):
        raise GradingSandboxError("the result counts are not non-negative integers")
    passed, failed, errors = counts
    total = passed + failed + errors
    if total != expected_tests:
        raise GradingSandboxError("the result does not count every hidden test")
    ok = failed == 0 and errors == 0
    return (TaskOutcome.SUCCESS if ok else TaskOutcome.FAIL), passed, total


@dataclass
class SandboxGrader:
    """``GraderPort`` over ``SandboxPort`` (the evaluation side's own sandbox)."""

    sandbox: SandboxPort
    inbox: Path
    artifacts: ArtifactReader
    hidden: HiddenTestsSource
    task_keys: Mapping[str, str]  # task_ref -> task_key
    hidden_refs: Mapping[str, str]  # task_key -> the frozen hidden_tests_ref
    # The same approved sandbox profile as the agent's runs (no network, the
    # approved image, the resource limits: ``DockerProfile``); P2 prepares only
    # the profiles it allows.
    profile_hash: str
    image_digest: str
    # U27 (Q13 2-8): the agent's approved profile and image, from the same source
    # as the agent's runs; the grader sends nothing else.
    approved_profile_hash: str
    approved_image_digest: str
    new_id: Callable[[type[Any]], Any]
    owner_epoch: int = 1
    deadline_ms: int = 60_000
    grace_ms: int = 100
    max_polls: int = 100

    def __post_init__(self) -> None:
        self._left: set[Path] = set()  # bundles that could not be removed (Q13 2-2)

    def grade(self, request: GradingRequest) -> ScoreRecord:
        self._clear_left()
        if (self.profile_hash, self.image_digest) != (
            self.approved_profile_hash,
            self.approved_image_digest,
        ):
            raise GradingSandboxError("the grading profile is not the agent's approved one")
        key = self.task_keys[str(request.task_ref)]
        hidden_ref = self.hidden_refs[key]
        hidden = verified_hidden_tests(self.hidden, key, hidden_ref)  # read once, checked
        expected = hidden_test_count(hidden)
        work = self.artifacts.get(str(request.artifact_hash))  # checked by its digest
        bundle = _bundle_of(work, hidden)
        ref = bundle.bundle_ref()
        path = self.inbox / (ref.split(":", 1)[1] + ".json")
        if not path.exists():
            # P2 reads the bundle by its reference and checks every file against it;
            # one left by an earlier grading (the same files) is used as it is
            write_bundle(self.inbox, bundle)
        try:
            return self._graded(request, ref, expected, hidden_ref)
        finally:
            self._remove(path)

    def _clear_left(self) -> None:
        """Q13 2-2: a bundle left by an earlier grading is removed first; while one
        cannot be, no grading runs."""
        for path in sorted(self._left):
            self._left.discard(path)
            self._remove(path)
        if self._left:
            raise GradingSandboxError("a grading bundle could not be removed from the inbox")

    def _remove(self, path: Path) -> None:
        try:
            _unlink(path)
        except FileNotFoundError:
            return
        except OSError:
            self._left.add(path)

    def _graded(
        self, request: GradingRequest, ref: str, expected: int, hidden_ref: str
    ) -> ScoreRecord:
        attempt = self.new_id(AttemptId)
        prepared = self.sandbox.prepare(
            PrepareRequest(
                request_id=self.new_id(RequestId),
                attempt_id=attempt,
                sandbox_profile_hash=self.profile_hash,
                image_digest=self.image_digest,
                workspace_ref=ref,
            )
        )
        if not prepared.prepared:
            raise GradingSandboxError("the grading sandbox was not prepared")
        receipt = self.new_id(ReceiptId)
        started = self.sandbox.start(
            StartRequest(
                request_id=self.new_id(RequestId),
                attempt_id=attempt,
                permit_id=self.new_id(PermitId),
                receipt_id=receipt,
                owner_epoch=self.owner_epoch,
                sandbox_profile_hash=self.profile_hash,
                program_ref=GRADING_PROGRAM_REF,
                deadline_ms=self.deadline_ms,
                grace_ms=self.grace_ms,
            )
        )
        try:
            if started.status is not StartStatus.STARTED:
                raise GradingSandboxError(f"the grading run did not start: {started.status.value}")
            outcome, passed, total = self._result(attempt, receipt, expected)
        finally:
            self._reap(attempt, receipt)
        return ScoreRecord(
            trial_id=request.trial_id,
            experiment_id=request.experiment_id,
            grader_version=request.grader_version,
            grading_status=GradingStatus.GRADED,
            task_outcome=outcome,
            points=passed,
            max_points=total,
            evidence_ref=grading_evidence_ref(
                trial_id=str(request.trial_id),
                task_ref=str(request.task_ref),
                artifact_hash=str(request.artifact_hash),
                hidden_tests_ref=hidden_ref,
                grader_version=request.grader_version,
                points=passed,
                max_points=total,
            ),
        )

    def _result(
        self, attempt: AttemptId, receipt: ReceiptId, expected: int
    ) -> tuple[TaskOutcome, int, int]:
        for _ in range(self.max_polls):
            status = self.sandbox.status(
                StatusRequest(
                    request_id=self.new_id(RequestId), attempt_id=attempt, receipt_id=receipt
                )
            )
            if status.state is not SandboxState.RUNNING:
                break
        else:
            raise GradingSandboxError("the grading run did not finish")
        if status.state not in _FINISHED:
            raise GradingSandboxError(f"the grading run ended {status.state.value}")
        collected = self.sandbox.collect(
            CollectRequest(
                request_id=self.new_id(RequestId), attempt_id=attempt, receipt_id=receipt
            )
        )
        if collected.containment is not Containment.CONTAINED:
            raise GradingSandboxError("no evidence that the grading run stayed contained")
        if [f.path for f in collected.outputs] != [RESULT_PATH]:
            raise GradingSandboxError("the grading run gave not exactly its result file")
        return score_of_result(collected.outputs[0].data, expected)

    def _reap(self, attempt: AttemptId, receipt: ReceiptId) -> None:
        try:
            self.sandbox.reap(
                ReapRequest(
                    request_id=self.new_id(RequestId), attempt_id=attempt, receipt_id=receipt
                )
            )
        except Exception:  # noqa: BLE001 - P2 reaps what is left at its next start; not a score
            return


__all__ = [
    "GRADING_PROGRAM",
    "GRADING_PROGRAM_REF",
    "HIDDEN_PATH",
    "MAX_RESULT_BYTES",
    "RESULT_PATH",
    "WORK_PREFIX",
    "GradingSandboxError",
    "SandboxGrader",
    "grading_bundle",
    "hidden_test_count",
    "score_of_result",
]
