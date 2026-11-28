"""S-R04 (D21): the input and output channels into and out of a container.

Without Docker (this file's first part): P1 writes the checked bundle to the
inbox, named by its reference; P2's prepare checks it again (regular file,
size, digests, the approved workspace_ref) and stages it; a damaged bundle
refuses the prepare, so the run aborts before dispatch. The output channel's
parser takes only declared, limited, well-formed files.

With Docker (``sandbox``, fixed diagnostics only): the staged input is mounted
read-only at /in, and a declared output comes back through the log channel.
"""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from agent_core.adapters.sandbox_inbox import write_bundle
from agent_core.types.ids import AttemptId, ReceiptId, RequestId
from agent_core.types.records import AttemptState as A
from agent_core.types.sandbox import PrepareRequest
from agent_core.types.sandbox_io import BundleFile, InputBundle, IoLimits
from agent_core_broker.bundle import outputs_from_log
from support import broker_world as bw
from support import builders as b
from support import ledger_world as lw
from support import sandbox_world as sw

BUNDLE = InputBundle(files=(BundleFile.of("a.txt", b"synthetic input\n"),))


def _prepare(broker: object, workspace_ref: str) -> bool:
    client = bw.make_client(broker)  # type: ignore[arg-type]
    return client.prepare(
        PrepareRequest(
            request_id=b.new_id(RequestId),
            attempt_id=b.new_id(AttemptId),
            sandbox_profile_hash=bw.PROFILE,
            image_digest=b.digest("image"),
            workspace_ref=workspace_ref,
        )
    ).prepared


def test_p2_stages_a_checked_bundle_from_the_inbox(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    write_bundle(inbox, BUNDLE)
    broker = bw.make_broker(tmp_path / "p2", inbox=inbox)
    assert _prepare(broker, BUNDLE.bundle_ref())
    assert list(broker.sandbox.staged.values()) == [BUNDLE]
    broker.close()


def test_a_damaged_bundle_refuses_the_prepare(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    path = write_bundle(inbox, BUNDLE)
    other = BundleFile.of("a.txt", b"other content\n")
    path.write_text(path.read_text().replace(BUNDLE.files[0].content_b64, other.content_b64))
    broker = bw.make_broker(tmp_path / "p2", inbox=inbox)
    assert not _prepare(broker, BUNDLE.bundle_ref())
    assert broker.sandbox.staged == {}
    broker.close()


def test_the_bundle_is_written_once(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    path = write_bundle(inbox, BUNDLE)
    assert path.stat().st_mode & 0o777 == 0o640
    with pytest.raises(FileExistsError):
        write_bundle(inbox, BUNDLE)


def test_the_whole_path_with_input_goes_through_the_receipt(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    write_bundle(inbox, BUNDLE)
    st, _ = sw.setup(tmp_path)
    broker = bw.make_broker(tmp_path / "p2b", inbox=inbox)
    attempt = sw.consumed(st, workspace_ref=BUNDLE.bundle_ref())  # the approved program names it
    done = sw.run_with(st, broker, attempt, input_bundle=BUNDLE)
    assert done.attempt.state is A.COMPLETED
    assert attempt.receipt_id in broker.sandbox.inputs  # staged and given to the container
    view = st.journal.reservation(lw.rsv(done.attempt))
    assert view is not None
    assert view.hold_micro == 0  # settled through the normal path
    broker.close()


def _line(path: str, data: bytes) -> bytes:
    """D22 format: path, the content's sha256 and the content (base64)."""
    import hashlib

    digest = hashlib.sha256(data).hexdigest().encode()
    return b"AGENTCORE-OUT " + path.encode() + b" " + digest + b" " + base64.b64encode(data)


def _end(count: int) -> bytes:
    return b"AGENTCORE-OUT-END " + str(count).encode()


def test_the_output_channel_takes_only_declared_well_formed_files() -> None:
    log = b"\n".join([b"ordinary output", _line("out/a.txt", b"x"), b"more", _end(1)])
    found = outputs_from_log(log)
    assert [(f.path, f.data) for f in found] == [("out/a.txt", b"x")]
    for bad in (
        b"AGENTCORE-OUT only-one-part",
        _line("../x", b"x") + b"\n" + _end(1),
        b"AGENTCORE-OUT a.txt " + b"0" * 64 + b" not-base64!",
        b"\n".join([_line("a", b"1"), _line("a", b"2"), _end(2)]),
    ):
        with pytest.raises(ValueError):  # noqa: PT011
            outputs_from_log(bad)
    with pytest.raises(ValueError, match="FILE_TOO_LARGE"):
        outputs_from_log(
            _line("a", b"x" * 100) + b"\n" + _end(1), limits=IoLimits(max_file_bytes=10)
        )


# ---------------------------------------------------------------- with Docker


@pytest.mark.sandbox
def test_docker_input_is_read_only_and_output_comes_back(tmp_path: Path) -> None:
    from agent_core_broker.docker_backend import program_ref
    from support import docker_world as dw

    dw.remove_managed_containers()
    backend = dw.sandbox(tmp_path)
    staged = backend.stage_bundle("t1", BUNDLE)
    reader = b.new_id(ReceiptId)
    cid = backend.create(reader, program_ref("diag.read_input"), 5_000, input_dir=staged)
    mounts = backend.api.call("GET", f"/containers/{cid}/json")["Mounts"]
    assert [(m["Destination"], m["RW"]) for m in mounts] == [("/in", False)]
    backend.start_created(reader)
    import time

    for _ in range(100):
        seen = backend.observe(reader)
        if seen is not None and seen.state.value == "FINISHED":
            break
        time.sleep(0.05)
    assert backend._output(cid).strip() == b"synthetic input"
    writer = b.new_id(ReceiptId)
    backend.start(writer, program_ref("diag.write_output"), 5_000)
    for _ in range(100):
        seen = backend.observe(writer)
        if seen is not None and seen.state.value == "FINISHED":
            break
        time.sleep(0.05)
    assert [(f.path, f.data) for f in backend.outputs_of(writer)] == [("out/hello.txt", b"hello")]
    dw.remove_managed_containers()
