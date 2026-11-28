"""S-R04 residual checks (D22): Docker input and output after Batch 2.6.

Without Docker: the output framing (a digest per file and a closing count, so a
truncated or partly lost log is never taken as a complete result), a failed
copy-out is a refusal (never a crash, never partial outputs), a failed clean-up
of the staged input is a refusal that leaves the run unreaped (retried, never
reported as done), a non-empty ``workspace_ref`` with no bundle in the inbox
refuses the prepare, and P2's restart removes a container that was created but
never started (the run is recorded as stopped; nothing is started).

With Docker (``sandbox``): a nested staged input is removed with its
container, temporary data left by a crashed P2 is swept at the restart, and a
created but never started container is removed at the restart.
"""

from __future__ import annotations

import base64
import hashlib
import time
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.sandbox_inbox import write_bundle
from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import AttemptId, ReceiptId, RequestId
from agent_core.types.sandbox import (
    CollectRequest,
    PrepareRequest,
    ReapRequest,
    SandboxState,
)
from agent_core.types.sandbox_io import BundleFile, InputBundle
from agent_core_broker.bundle import OUTPUT_END, outputs_from_log
from agent_core_broker.fake import FakeSandbox
from agent_core_broker.staging import StagingCleanupError
from support import broker_world as bw
from support import builders as b

NESTED = InputBundle(
    files=(
        BundleFile.of("a.txt", b"synthetic input\n"),
        BundleFile.of("deep/er/b.txt", b"nested\n"),
    )
)


def _line(path: str, data: bytes, *, digest: str | None = None) -> bytes:
    found = digest if digest is not None else hashlib.sha256(data).hexdigest()
    return b"AGENTCORE-OUT %s %s %s" % (path.encode(), found.encode(), base64.b64encode(data))


def _end(count: int) -> bytes:
    return OUTPUT_END + b" " + str(count).encode()


# ---------------------------------------------------------------- the output framing


def test_a_complete_declaration_is_taken() -> None:
    log = b"\n".join([b"noise", _line("out/a.txt", b"x"), _line("out/b.txt", b"yy"), _end(2)])
    assert [(f.path, f.data) for f in outputs_from_log(log)] == [
        ("out/a.txt", b"x"),
        ("out/b.txt", b"yy"),
    ]
    assert outputs_from_log(b"ordinary output only\n") == ()


@pytest.mark.parametrize(
    ("log", "reason"),
    [
        (_line("a", b"1"), "OUTPUT_INCOMPLETE"),  # the closing count is missing (cut off)
        (b"\n".join([_line("a", b"1"), _end(2)]), "OUTPUT_INCOMPLETE"),  # a file is missing
        (b"\n".join([_line("a", b"1"), _line("a", b"1"), _end(2)]), "DUPLICATE_PATH"),
        (b"\n".join([_line("a", b"12", digest="0" * 64), _end(1)]), "OUTPUT_CORRUPT"),
        (b"\n".join([_line("a", b"1"), _end(1), _line("b", b"2")]), "MALFORMED_OUTPUT_LINE"),
        (b"\n".join([_end(0), _end(0)]), "MALFORMED_OUTPUT_LINE"),
        (b"AGENTCORE-OUT a " + base64.b64encode(b"x"), "MALFORMED_OUTPUT_LINE"),
    ],
)
def test_an_incomplete_or_damaged_declaration_takes_nothing(log: bytes, reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        outputs_from_log(log)


def test_a_truncated_log_is_never_a_complete_result() -> None:
    log = b"\n".join([_line("a", b"1"), _end(1)])
    with pytest.raises(ValueError, match="OUTPUT_TRUNCATED"):
        outputs_from_log(log, truncated=True)


def test_a_file_cut_inside_its_content_fails_its_digest() -> None:
    whole = b"x" * 300
    line = _line("a", whole)
    cut = line[: len(line) - 8]  # cut at a base64 boundary: still decodes
    with pytest.raises(ValueError, match="OUTPUT_CORRUPT"):
        outputs_from_log(cut + b"\n" + _end(1))


# ---------------------------------------------------------------- the broker


class _Sandbox(FakeSandbox):
    """A fake whose copy-out, clean-up or restart can be made to fail."""

    fail_outputs: str | None = None
    fail_cleanup: int = 0
    adopted: list[tuple[ReceiptId, str, bool, int]] | None = None
    never: set[ReceiptId] | None = None

    def outputs_of(self, receipt_id: ReceiptId) -> Any:
        if self.fail_outputs is not None:
            raise ValueError(self.fail_outputs)
        return super().outputs_of(receipt_id)

    def reap(self, receipt_id: ReceiptId) -> None:
        if self.fail_cleanup:
            self.fail_cleanup -= 1
            raise StagingCleanupError("the staged input could not be removed")
        super().reap(receipt_id)
        self.discard(receipt_id)

    def adopt(self) -> list[tuple[ReceiptId, str, bool, int]]:
        return list(self.adopted or [])

    def never_started(self, receipt_id: ReceiptId) -> bool:
        return receipt_id in (self.never or set())


def _finished(tmp_path: Path, sandbox: _Sandbox) -> tuple[Any, Any]:
    broker = bw.make_broker(tmp_path, sandbox=sandbox)
    start = bw.start_request(program="exit0")
    bw.make_client(broker).start(start)
    return broker, start


def test_a_failed_copy_out_is_a_refusal_and_returns_no_outputs(tmp_path: Path) -> None:
    sandbox = _Sandbox()
    broker, start = _finished(tmp_path, sandbox)
    sandbox.fail_outputs = "OUTPUT_TRUNCATED"
    with pytest.raises(SandboxUnavailableError) as refused:
        bw.make_client(broker).collect(
            CollectRequest(
                request_id=b.new_id(RequestId),
                attempt_id=start.attempt_id,
                receipt_id=start.receipt_id,
            )
        )
    assert refused.value.refusal == "SANDBOX_FAILURE"
    broker.close()


def test_a_failed_clean_up_leaves_the_run_unreaped_and_a_retry_completes(tmp_path: Path) -> None:
    sandbox = _Sandbox()
    broker, start = _finished(tmp_path, sandbox)
    sandbox.fail_cleanup = 1
    request = {"attempt_id": start.attempt_id, "receipt_id": start.receipt_id}
    with pytest.raises(SandboxUnavailableError) as refused:
        bw.make_client(broker).reap(ReapRequest(request_id=b.new_id(RequestId), **request))
    assert refused.value.refusal == "SANDBOX_FAILURE"
    assert broker.record_state(start.receipt_id) is not SandboxState.REAPED
    latest = broker.record_latest(start.receipt_id)
    assert latest is not None
    assert latest["cleanup_error"] == "StagingCleanupError"
    done = bw.make_client(broker).reap(ReapRequest(request_id=b.new_id(RequestId), **request))
    assert done.state is SandboxState.REAPED
    broker.close()


def test_a_named_input_missing_from_the_inbox_refuses_the_prepare(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    broker = bw.make_broker(tmp_path / "p2", inbox=inbox)
    client = bw.make_client(broker)

    def prepare(ref: str) -> bool:
        return client.prepare(
            PrepareRequest(
                request_id=b.new_id(RequestId),
                attempt_id=b.new_id(AttemptId),
                sandbox_profile_hash=bw.PROFILE,
                image_digest=b.digest("image"),
                workspace_ref=ref,
            )
        ).prepared

    assert not prepare(NESTED.bundle_ref())  # named but not delivered: never run without it
    assert prepare(InputBundle(files=()).bundle_ref())  # the empty input needs no bundle
    write_bundle(inbox, NESTED)
    assert prepare(NESTED.bundle_ref())
    assert list(broker.sandbox.staged.values()) == [NESTED]
    broker.close()


def test_a_created_never_started_container_is_removed_at_the_restart(tmp_path: Path) -> None:
    sandbox = _Sandbox()
    broker = bw.make_broker(tmp_path, sandbox=sandbox)
    start = bw.start_request(program="hang")

    def crash(receipt_id: ReceiptId) -> Any:  # P2 dies between the acceptance and the start
        raise RuntimeError("P2 crashed before the start request")

    sandbox.start_created = crash  # type: ignore[method-assign]
    with pytest.raises(SandboxUnavailableError):
        bw.make_client(broker).start(start)
    assert start.receipt_id in sandbox.created  # created, accepted, never started
    broker.close()
    del sandbox.start_created
    sandbox.adopted = [(start.receipt_id, "c" * 64, False, 0)]
    sandbox.never = {start.receipt_id}
    again = bw.make_broker(tmp_path, sandbox=sandbox, create=False)
    done = again.recover_backend()
    assert any("never started" in line for line in done), done
    assert start.receipt_id not in sandbox.created
    assert sandbox.runs.get(start.receipt_id, 0) == 0  # nothing was ever started
    assert again.record_state(start.receipt_id) is SandboxState.REAPED
    latest = again.record_latest(start.receipt_id)
    assert latest is not None
    assert latest["reap_reason"] == "never-started-before-restart"
    again.close()


# ---------------------------------------------------------------- with Docker


def _wait_finished(backend: Any, receipt: ReceiptId) -> None:
    for _ in range(100):
        seen = backend.observe(receipt)
        if seen is not None and seen.state.value == "FINISHED":
            return
        time.sleep(0.05)
    raise AssertionError("the container did not finish")


@pytest.mark.sandbox
def test_docker_a_nested_staged_input_goes_with_its_container(tmp_path: Path) -> None:
    from agent_core_broker.docker_backend import program_ref
    from support import docker_world as dw

    dw.remove_managed_containers()
    backend = dw.sandbox(tmp_path)
    staged = backend.stage_bundle("t1", NESTED)
    assert (staged / "deep" / "er" / "b.txt").read_bytes() == b"nested\n"
    receipt = b.new_id(ReceiptId)
    backend.create(receipt, program_ref("diag.read_input"), 5_000, input_dir=staged)
    backend.start_created(receipt)
    _wait_finished(backend, receipt)
    backend.reap(receipt)
    assert not staged.exists()
    assert list((tmp_path / "staging").iterdir()) == []
    dw.remove_managed_containers()


@pytest.mark.sandbox
def test_docker_the_restart_sweeps_left_staging_and_never_started_containers(
    tmp_path: Path,
) -> None:
    from agent_core_broker.docker_backend import program_ref
    from support import docker_world as dw

    dw.remove_managed_containers()
    backend = dw.sandbox(tmp_path)
    orphan_input = backend.stage_bundle("lost", NESTED)  # staged, then P2 died
    created = b.new_id(ReceiptId)
    staged = backend.stage_bundle("created", NESTED)
    cid = backend.create(created, program_ref("diag.sleep"), 5_000, input_dir=staged)
    assert backend.never_started(created)
    fresh = dw.sandbox(tmp_path)  # P2's restart: a new backend, no memory
    broker = dw.broker(tmp_path, backend=fresh)
    done = broker.recover_backend()
    assert any("never started" in line or "reaped" in line for line in done), done
    assert not orphan_input.exists()
    assert not staged.exists()
    status = fresh.api.raw("GET", f"/containers/{cid}/json")[0]
    assert status == 404  # removed, never started
    broker.close()
    dw.remove_managed_containers()


@pytest.mark.sandbox
def test_docker_the_output_channel_declares_a_count_and_digests(tmp_path: Path) -> None:
    from agent_core_broker.docker_backend import program_ref
    from support import docker_world as dw

    dw.remove_managed_containers()
    backend = dw.sandbox(tmp_path)
    writer = b.new_id(ReceiptId)
    backend.start(writer, program_ref("diag.write_output"), 5_000)
    _wait_finished(backend, writer)
    assert [(f.path, f.data) for f in backend.outputs_of(writer)] == [("out/hello.txt", b"hello")]
    flood = b.new_id(ReceiptId)
    backend.start(flood, program_ref("diag.flood_output"), 5_000)
    _wait_finished(backend, flood)
    with pytest.raises(ValueError, match="OUTPUT_TRUNCATED"):
        backend.outputs_of(flood)
    dw.remove_managed_containers()
