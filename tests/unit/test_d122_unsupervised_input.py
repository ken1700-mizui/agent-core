"""D122 (P119 #8): the approved input reaches an unsupervised START.

P119's mutant W5 (``server.py`` ``_start``: the unsupervised ``start`` gets no
``input_dir``) survived every input test (A ``51b5fa9``; ``0585942`` and
``c15d399`` too): the only unsupervised path with an input is the dev mode
without a supervisor (``diagnostics_without_supervisor``), whose tests need a
Docker daemon. Its counterpart W4 (the supervised ``create`` gets none) was
killed.

Here P2 runs in that mode over a FakeSandbox whose ``start`` takes the input
directory (as ``DockerSandbox.start`` does): after a PREPARE that stages the
approved bundle, the START hands exactly the staged directory to ``start``;
a program without input gets none. In-process broker, socketpair client.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from agent_core.types.ids import BrokerInstanceId, ReceiptId, RequestId
from agent_core.types.sandbox import Containment, PrepareRequest
from agent_core.types.sandbox_io import BundleFile, InputBundle
from agent_core_broker.fake import FakeSandbox
from agent_core_broker.record import ExecutionRecord
from agent_core_broker.server import EMPTY_INPUT_REF, Broker
from support import broker_world as bw
from support import builders as b

BUNDLE = InputBundle(files=(BundleFile.of("a.txt", b"approved synthetic input"),))
APPROVED = BUNDLE.bundle_ref()


@dataclass
class _Sandbox(FakeSandbox):
    """``start`` takes ``input_dir`` like ``DockerSandbox.start``."""

    started_with: dict[ReceiptId, Path | None] = field(default_factory=dict)

    def start(
        self, receipt_id: ReceiptId, ref: str, deadline_ms: int, *, input_dir: Path | None = None
    ) -> Containment:
        self.started_with[receipt_id] = input_dir
        return super().start(receipt_id, ref, deadline_ms)


def _broker(tmp_path: Path, sandbox: _Sandbox) -> Broker:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / (APPROVED.split(":", 1)[1] + ".json")).write_text(BUNDLE.model_dump_json())
    path = bw.record_path(tmp_path)
    ExecutionRecord.create(path, bw.KEY).close()
    return Broker.open(
        record_path=path,
        sandbox=sandbox,
        key=bw.KEY,
        p1_uid=bw.UID,
        instance_id=b.new_id(BrokerInstanceId),
        clock=bw.ManualMonotonic(),
        allowed_profiles=frozenset({bw.PROFILE}),
        supervisor=None,
        diagnostics_without_supervisor=True,
        inbox=inbox,
    )


def _prepare_and_start(tmp_path: Path, workspace_ref: str) -> tuple[_Sandbox, ReceiptId]:
    sandbox = _Sandbox()
    broker = _broker(tmp_path, sandbox)
    try:
        client = bw.make_client(broker)
        start = bw.start_request()
        prepared = client.prepare(
            PrepareRequest(
                request_id=b.new_id(RequestId),
                attempt_id=start.attempt_id,
                sandbox_profile_hash=bw.PROFILE,
                image_digest=b.digest("image"),
                workspace_ref=workspace_ref,
            )
        )
        assert prepared.prepared
        client.start(start)
        return sandbox, start.receipt_id
    finally:
        broker.close()


def test_p119_8_the_staged_input_reaches_an_unsupervised_start(tmp_path: Path) -> None:
    sandbox, receipt = _prepare_and_start(tmp_path, APPROVED)
    assert list(sandbox.staged.values()) == [BUNDLE]
    (key,) = sandbox.staged
    assert sandbox.started_with == {receipt: Path(f"/fake-staging/in-{key}")}
    assert sandbox.created == {}  # unsupervised: no create, no registration


def test_p119_8_a_program_without_input_gets_none(tmp_path: Path) -> None:
    sandbox, receipt = _prepare_and_start(tmp_path, EMPTY_INPUT_REF)
    assert sandbox.staged == {}
    assert sandbox.started_with == {receipt: None}
