"""U22: the grading sandbox's synthetic world.

A new file only (tests/support): the real P2 ``Broker`` with a fake backend and
the real ``BrokerClient`` joined by a socketpair (``broker_world``), the trial
artifact store (U21), and ``GradingFakeSandbox``: P2's fake backend (it runs
nothing) taught the fixed grading program's reference. For that program it
reads the staged bundle and "writes" the result file a hidden-tests run would
give: every hidden test passes when the report file has the digest the hidden
tests name, else every one fails. It never executes the bundle's content.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_core.catalog import hidden_tests_digest
from agent_core.safety.workspace import file_digest
from agent_core.types import evaluation as e
from agent_core.types.ids import ReceiptId
from agent_core.types.sandbox import Containment, SandboxState
from agent_core.types.sandbox_io import InputBundle, OutputFile
from agent_core.types.values import sha256_digest
from agent_core_broker.docker_backend import DockerProfile
from agent_core_broker.fake import FakeContainer, FakeProgram, FakeSandbox
from agent_core_eval.artifacts import FileArtifactStore
from agent_core_eval.grading_sandbox import (
    GRADING_PROGRAM_REF,
    HIDDEN_PATH,
    RESULT_PATH,
    WORK_PREFIX,
    SandboxGrader,
)
from support import broker_world as bw
from support import builders as b
from support import loop_runner_world as lr
from support import runner_world as rw

HIDDEN_MARKER = "synthetic-hidden-test-body-u22"
# The approved sandbox profile of the agent's runs (no network, the approved
# image, the resource limits). The grading sandbox is prepared with it too.
APPROVED = DockerProfile(
    image_digest="busybox@" + b.digest("approved-image"), image_id=b.digest("image-id")
)
WEAKER = DockerProfile(
    image_digest=APPROVED.image_digest, image_id=APPROVED.image_id, memory_bytes=2 * 1024**3
)


def hidden_of(task_specs: tuple[e.TaskSpec, ...], tests: int = 2) -> dict[str, bytes]:
    """Hidden tests with ``tests`` test functions, naming the report's digest."""
    want = file_digest(lr.GOOD.encode())
    body = "".join(f"def test_report_{i}():\n    assert True\n\n\n" for i in range(tests))
    return {
        t.task_key: f"# {HIDDEN_MARKER}\nEXPECTED = '{want}'\n\n\n{body}".encode()
        for t in task_specs
    }


@dataclass
class CountingHidden:
    """The owner's hidden tests; counts every read."""

    contents: dict[str, bytes]
    reads: list[str] = field(default_factory=list)

    def hidden_tests(self, task_key: str) -> bytes:
        self.reads.append(task_key)
        return self.contents[task_key]


@dataclass
class GradingFakeSandbox(FakeSandbox):
    """P2's fake backend with the grading program (see the module's doc)."""

    graded: list[InputBundle] = field(default_factory=list)
    contained: bool = True
    hangs: bool = False
    result: bytes | None = None  # a fixed result file instead of the computed one
    results: int = 1  # how many result files the run "writes"

    def knows_program(self, ref: str) -> bool:
        return ref == GRADING_PROGRAM_REF or super().knows_program(ref)

    def containment(self, ref: str) -> Containment:
        if ref == GRADING_PROGRAM_REF:
            return Containment.CONTAINED if self.contained else Containment.UNKNOWN
        return super().containment(ref)

    def start(self, receipt_id: ReceiptId, ref: str, deadline_ms: int) -> Containment:
        if ref != GRADING_PROGRAM_REF:
            return super().start(receipt_id, ref, deadline_ms)
        program = FakeProgram(
            "grade_hidden", None if self.hangs else 0, 9, contained=self.contained
        )
        self.runs[receipt_id] = self.runs.get(receipt_id, 0) + 1
        state = SandboxState.RUNNING if self.hangs else SandboxState.FINISHED
        output = sha256_digest(f"fake-output/grade_hidden/{receipt_id}".encode())
        self.containers[receipt_id] = FakeContainer(program, state, output)
        staged = self.inputs.get(receipt_id)
        bundle = self.staged[Path(staged).name.removeprefix("in-")] if staged else None
        if bundle is not None:
            self.graded.append(bundle)
            data = self.result if self.result is not None else _result_of(bundle)
            self.outputs[receipt_id] = tuple(
                OutputFile.of(RESULT_PATH if i == 0 else f"extra{i}.json", data)
                for i in range(self.results)
            )
        return self.containment(ref)


def _result_of(bundle: InputBundle) -> bytes:
    files = {f.path: f.data for f in bundle.files}
    hidden = files[HIDDEN_PATH].decode()
    found = re.search(r"EXPECTED = '([^']+)'", hidden)
    tests = len(re.findall(r"^def test", hidden, flags=re.MULTILINE))
    report = files.get(WORK_PREFIX + lr.TARGET)
    ok = found is not None and report is not None and file_digest(report) == found.group(1)
    passed, failed = (tests, 0) if ok else (0, tests)
    return json.dumps({"passed": passed, "failed": failed, "errors": 0}).encode()


@dataclass
class World:
    loop: lr.World
    fake: GradingFakeSandbox
    broker: Any
    client: Any
    store: FileArtifactStore
    hidden: CountingHidden
    grader: SandboxGrader
    prepares: list[Any]

    def close(self) -> None:
        self.loop.close()
        self.broker.close() if hasattr(self.broker, "close") else None


class _Recording:
    """The SandboxPort client, with each prepare request kept (what P2 gets)."""

    def __init__(self, inner: Any, prepares: list[Any]) -> None:
        self._inner = inner
        self._prepares = prepares

    def prepare(self, request: Any) -> Any:
        self._prepares.append(request)
        return self._inner.prepare(request)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def world(
    tmp_path: Path,
    *,
    profile: DockerProfile = APPROVED,
    allowed: DockerProfile = APPROVED,
    approved: DockerProfile = APPROVED,  # U27 (Q13 2-8): the agent's approved profile
    tests: int = 2,
    hidden: dict[str, bytes] | None = None,
    task_specs: tuple[e.TaskSpec, ...] = rw.TASKS,
    **kw: Any,
) -> World:
    inbox = tmp_path / "inbox"
    inbox.mkdir(mode=0o700)
    fake = GradingFakeSandbox()
    broker = bw.make_broker(tmp_path / "p2", sandbox=fake, inbox=inbox)
    broker._profiles = frozenset({allowed.profile_hash()})  # P2's approved profile
    client = bw.make_client(broker)
    prepares: list[Any] = []
    store = FileArtifactStore(tmp_path / "artifacts")
    contents = hidden_of(task_specs, tests)
    source = CountingHidden(dict(contents if hidden is None else hidden))
    grader = SandboxGrader(
        sandbox=_Recording(client, prepares),
        inbox=inbox,
        artifacts=store,
        hidden=source,
        task_keys={t.task_ref(): t.task_key for t in task_specs},
        hidden_refs={k: hidden_tests_digest(v) for k, v in contents.items()},
        profile_hash=profile.profile_hash(),
        image_digest=profile.image_id,  # the approved image (sha256)
        approved_profile_hash=approved.profile_hash(),
        approved_image_digest=approved.image_id,
        new_id=b.new_id,
    )
    loop = lr.world(tmp_path / "loop", artifacts=store, grader=grader, task_specs=task_specs, **kw)
    return World(loop, fake, broker, client, store, source, grader, prepares)


__all__ = [
    "APPROVED",
    "HIDDEN_MARKER",
    "WEAKER",
    "CountingHidden",
    "GradingFakeSandbox",
    "World",
    "b",
    "hidden_of",
    "rw",
    "world",
]
