"""D120 (C02 T11-F4): without an inbox, an input that was not delivered is
never taken as prepared.

C02 found (A ``099006f``; the same code up to D119): a broker opened without
an inbox (the only way ``python -m agent_core_broker serve`` opens one: the
CLI has no inbox option) answered ``prepared=True`` for any
``workspace_ref``, so a START ran without the approved input. With an inbox
the same request is refused.

Since D120 a broker without an inbox prepares only a program without input
(``EMPTY_INPUT_REF``); any other ``workspace_ref`` is refused (the closed
side: the input is not available).

The fake sandbox only.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_core.types import broker_ipc as ipc
from agent_core.types.ids import AttemptId, RequestId
from agent_core.types.sandbox import PrepareRequest
from agent_core.types.sandbox_io import BundleFile, InputBundle
from agent_core_broker.server import EMPTY_INPUT_REF
from support import broker_world as bw
from support import builders as b

APPROVED = InputBundle(files=(BundleFile.of("a.txt", b"approved input"),)).bundle_ref()


def _prepare(broker: object, workspace_ref: str) -> bool:
    """The PREPARE answer (``prepared``) as P2 gives it on the wire (C02's
    reproduction)."""
    request = PrepareRequest(
        request_id=b.new_id(RequestId),
        attempt_id=b.new_id(AttemptId),
        sandbox_profile_hash=bw.PROFILE,
        image_digest=b.digest("img"),
        workspace_ref=workspace_ref,
    )
    data = ipc.sign_request(
        ipc.unsigned_request(
            kind=ipc.RequestKind.PREPARE,
            request_id=request.request_id,
            attempt_id=request.attempt_id,
            owner_epoch=1,
            body=json.loads(request.model_dump_json()),
        ),
        bw.KEY,
    )
    answer = json.loads(broker.handle(ipc.frame(ipc.encode_request(data)), peer_uid=bw.UID)[4:])  # type: ignore[attr-defined]
    return bool(answer["body"]["prepared"])


@pytest.mark.parametrize("ref", [APPROVED, b.digest("workspace")], ids=["bundle", "digest"])
def test_t11_f4_without_an_inbox_an_undelivered_input_is_not_prepared(
    tmp_path: Path, ref: str
) -> None:
    broker = bw.make_broker(tmp_path / "no-inbox", inbox=None)
    assert _prepare(broker, ref) is False  # before D120: True
    broker.close()


def test_t11_f4_with_an_inbox_an_undelivered_input_is_not_prepared(tmp_path: Path) -> None:
    """The control (unchanged): with an inbox, the same request is refused."""
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    broker = bw.make_broker(tmp_path / "with-inbox", inbox=inbox)
    assert _prepare(broker, APPROVED) is False
    broker.close()


@pytest.mark.parametrize("inbox", [False, True])
def test_t11_f4_a_program_without_input_is_prepared(tmp_path: Path, inbox: bool) -> None:
    where = tmp_path / "inbox"
    if inbox:
        where.mkdir()
    broker = bw.make_broker(tmp_path / "b", inbox=where if inbox else None)
    assert _prepare(broker, EMPTY_INPUT_REF) is True
    broker.close()


def test_t11_f4_a_start_after_the_refused_prepare_does_not_run_the_input_less_program(
    tmp_path: Path,
) -> None:
    """The refused PREPARE is P1's ABORTED_BEFORE_DISPATCH: nothing reaches
    the sandbox (the client sees ``prepared=False``)."""
    broker = bw.make_broker(tmp_path / "b", inbox=None)
    client = bw.make_client(broker)
    start = bw.start_request()
    result = client.prepare(
        PrepareRequest(
            request_id=b.new_id(RequestId),
            attempt_id=start.attempt_id,
            sandbox_profile_hash=bw.PROFILE,
            image_digest=b.digest("image"),
            workspace_ref=APPROVED,
        )
    )
    assert not result.prepared
    assert broker.sandbox.runs == {}
    broker.close()
