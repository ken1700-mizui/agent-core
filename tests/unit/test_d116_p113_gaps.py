"""D116 (P113-F2, P113-F5): tests for what D112's tests did not hold.

P113 applied 30 partial mutants to the D112 fixes; these survived the whole
default set. Each test below names the mutant it kills (``p113_mutate.py``;
D116 re-runs the script on the new tree):

- F2 (DS-03, mutants X23, X24): a target that left the cycle in a closed state
  (KILLED, RELEASED, EXPIRED_UNSEEN) is enforced again as soon as the delegated
  root lists it again -- for each closed state, in both layouts.
- F5: X01 (every pattern of a deny tuple is checked), X09 (a broker MAC with
  64 hex digits and more is refused by form), X13 (a failed observe in a tick
  refuses new starts), X14 (STOP's liveness observe is retried), X18 (the reply
  size limit at the frame boundary), X19 (the watchdog refuses starts after an
  unexpected error), X26 (an A1 KILLED target leaves the cycle only after its
  ``absent_before`` report), X29 (``confirm_start`` wakes the thread in the
  systemd layout), X30 (a listing failure is recorded).

Fake cgroups and the fake sandbox only; nothing touches ``/sys/fs/cgroup``,
Docker or a process.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from agent_core.types import broker_ipc as ipc
from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId, RequestId
from agent_core.types.ledger import DenyResource
from agent_core.types.safety import require_supported_deny_patterns
from agent_core.types.sandbox import SandboxState, StopRequest
from agent_core.types.supervisor import Registration
from agent_core.types.supervisor import TargetState as S
from agent_core_broker.docker_api import DockerError
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor.cgroups import CgroupError
from agent_core_supervisor.supervisor import Supervisor
from support import broker_world as bw
from support import builders as b
from support import safety_world as sw
from support import supervisor_world as dsw

TIMEOUT = DockerError("the Docker daemon is not reachable: TimeoutError")


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


def _reg(receipt: ReceiptId, *, deadline_ms: int = 2_000) -> Registration:
    return Registration(
        receipt_id=receipt,
        attempt_id=b.new_id(AttemptId),
        container_id=container_id_of(receipt),
        deadline_ms=deadline_ms,
        grace_ms=0,
        p2_instance=b.new_id(BrokerInstanceId),
    )


def _world(tmp_path: Path, layout: str) -> tuple[Supervisor, Any, FakeSandbox, Boot]:
    sandbox, boot = FakeSandbox(), Boot()
    if layout == "a1":
        cg: Any = dsw.ParentCgroups(sandbox)
        ds = dsw.supervisor(tmp_path / "ds", cg, layout="a1-parent", boot=boot)
    else:
        cg = dsw.SandboxCgroups(sandbox)
        ds = dsw.supervisor(tmp_path / "ds", cg, boot=boot)
    return ds, cg, sandbox, boot


def _confirmed(ds: Supervisor, sandbox: FakeSandbox, layout: str) -> ReceiptId:
    receipt = b.new_id(ReceiptId)
    extra: dict[str, Any] = {}
    if layout == "a1":
        extra["cgroup_parent"] = ds.reserve(receipt).cgroup_parent
    sandbox.create(receipt, program_ref("hang"), 60_000, **extra)
    ds.register(_reg(receipt))
    ds.confirm_start(receipt)
    return receipt


def _closed(
    ds: Supervisor, cg: Any, sandbox: FakeSandbox, boot: Boot, layout: str, closed: S
) -> ReceiptId:
    """A target in the closed state ``closed`` that has left the cycle."""
    receipt = _confirmed(ds, sandbox, layout)
    if closed is not S.EXPIRED_UNSEEN:
        sandbox.start_created(receipt)
        ds.started(receipt, fake_pid(receipt))
    if closed is S.RELEASED:
        sandbox.stop(receipt, 0)
        ds.release(receipt)
    else:
        boot.ms += 10_000  # past the deadline (and the start window)
    for _ in range(5):  # A1: removed, then reported absent, then retired
        ds.tick()
    if layout == "a1" and closed is S.EXPIRED_UNSEEN:
        # A1 does not remove the parent of a target that never started: here
        # someone else removes it, so the target leaves the cycle
        cg.vanish(ds.view(receipt).target, alive=False)
        ds.tick()
    assert ds.view(receipt).state is closed
    assert receipt not in ds._live  # it has left the cycle
    return receipt


def _reappear(
    ds: Supervisor, cg: Any, sandbox: FakeSandbox, layout: str, receipt: Any, closed: S
) -> None:
    """The target's name is listed again with a process in it: a late Docker
    start, a container that runs again, a parent recreated by root (DS-03)."""
    if layout == "a1":
        target = ds.view(receipt).target
        cg.recreate(target)
        cg.foreign.add(target)
    if closed is S.EXPIRED_UNSEEN:  # never started: a late Docker start
        sandbox.start_created(receipt)
    else:
        sandbox.containers[receipt].state = SandboxState.RUNNING


# ------------------------------------------------------------------ F2: DS-03 x closed states


CLOSED = (S.KILLED, S.RELEASED, S.EXPIRED_UNSEEN)


@pytest.mark.parametrize("closed", CLOSED, ids=lambda s: s.value)
def test_f2_systemd_a_retired_closed_target_listed_again_is_killed(
    tmp_path: Path, closed: S
) -> None:
    """X23 (EXPIRED_UNSEEN), X24 (KILLED): a late start or a container that
    runs again is killed in the cycles after it is listed."""
    ds, cg, sandbox, boot = _world(tmp_path, "systemd")
    receipt = _closed(ds, cg, sandbox, boot, "systemd", closed)
    _reappear(ds, cg, sandbox, "systemd", receipt, closed)
    ds.tick()
    assert receipt in ds._live  # back in the cycle at once
    ds.tick()
    assert ds.view(receipt).state is S.KILLED
    assert sandbox.containers[receipt].state is not SandboxState.RUNNING
    ds.close()


@pytest.mark.parametrize("closed", CLOSED, ids=lambda s: s.value)
def test_f2_a1_a_retired_closed_target_whose_parent_root_recreated_is_seen_again(
    tmp_path: Path, closed: S
) -> None:
    """X23, X24 in the A1 layout: a parent recreated by root (not the
    supervisor's) with a process in it is watched again; the supervisor cannot
    confirm a kill there, so the target is KILL_UNCONFIRMED (closed side)."""
    ds, cg, sandbox, boot = _world(tmp_path, "a1")
    receipt = _closed(ds, cg, sandbox, boot, "a1", closed)
    _reappear(ds, cg, sandbox, "a1", receipt, closed)
    ds.tick()
    assert receipt in ds._live
    ds.tick()
    assert ds.view(receipt).state is S.KILL_UNCONFIRMED
    ds.close()


# ------------------------------------------------------------------ F5: the DS


def test_x26_an_a1_killed_target_leaves_the_cycle_only_after_its_absent_report(
    tmp_path: Path,
) -> None:
    ds, _cg, sandbox, boot = _world(tmp_path, "a1")
    reports: list[tuple[str, str]] = []
    original = ds._diagnose

    def diagnose(kind: str, **fields: Any) -> None:
        if kind == "removal":
            reports.append((fields["site"], fields["result"]))
        original(kind, **fields)

    ds._diagnose = diagnose  # type: ignore[method-assign]
    receipt = _confirmed(ds, sandbox, "a1")
    sandbox.start_created(receipt)
    ds.started(receipt, fake_pid(receipt))
    boot.ms += 10_000
    for _ in range(5):
        ds.tick()
    assert ds.view(receipt).state is S.KILLED
    assert reports == [("closed_target", "removed_by_ds"), ("closed_target", "absent_before")]
    assert receipt not in ds._live
    ds.close()


@pytest.mark.parametrize("layout", ["systemd", "a1"])
def test_x29_confirm_start_wakes_the_thread_in_both_layouts(tmp_path: Path, layout: str) -> None:
    ds, _cg, sandbox, _boot = _world(tmp_path, layout)
    receipt = b.new_id(ReceiptId)
    extra: dict[str, Any] = {}
    if layout == "a1":
        extra["cgroup_parent"] = ds.reserve(receipt).cgroup_parent
    sandbox.create(receipt, program_ref("hang"), 60_000, **extra)
    ds.register(_reg(receipt, deadline_ms=50))
    ds._wake.clear()  # the thread woken by the registration has cleared it
    ds.confirm_start(receipt)
    assert ds._wake.is_set()
    assert ds.next_wait_s(1.0) <= 0.06
    ds.close()


def _listing_error(ds: Any) -> str | None:
    """Read afresh (not narrowed by an earlier assertion)."""
    value: str | None = ds.listing_error
    return value


@pytest.mark.parametrize("layout", ["systemd", "a1"])
def test_x30_a_listing_failure_is_recorded_and_cleared_by_the_next_listing(
    tmp_path: Path, layout: str
) -> None:
    ds, cg, sandbox, _boot = _world(tmp_path, layout)
    _confirmed(ds, sandbox, layout)
    ds.tick()
    assert ds.listing_error is None
    listing = cg.targets

    def unreadable() -> tuple[str, ...]:
        raise CgroupError("the delegated root cannot be listed")

    cg.targets = unreadable
    ds.tick()
    assert _listing_error(ds) == "CgroupError: the delegated root cannot be listed"
    cg.targets = listing
    ds.tick()
    assert _listing_error(ds) is None
    ds.close()


# ------------------------------------------------------------------ F5: policies


@pytest.mark.parametrize(
    "patterns",
    [
        ("workspace/secret/**", "workspace/*"),
        ("workspace/a.txt", "workspace/sub/**", "**"),
        ("a", "b", "c", "workspace/*.key"),
    ],
)
def test_x01_every_pattern_of_a_deny_tuple_is_checked(patterns: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="deny"):
        require_supported_deny_patterns(patterns)
    with pytest.raises(ValidationError):
        sw.policy(deny_resources=patterns)


def test_x01_a_tuple_of_supported_patterns_is_accepted() -> None:
    patterns = ("workspace/secret/**", "workspace/a.txt", "a")
    require_supported_deny_patterns(patterns)
    assert sw.policy(deny_resources=patterns).deny_resources == patterns
    for pattern in patterns:
        DenyResource(op="deny_resource", tenant_id=b.TENANT, path=pattern)


# ------------------------------------------------------------------ F5: the broker


MORE_THAN_HEX = ["0" * 64 + "é", "é" + "0" * 64, "0" * 64 + "Ā", "f" * 64 + "٣"]


@pytest.mark.parametrize("mac", MORE_THAN_HEX)
def test_x09_a_mac_of_64_hex_digits_and_more_is_refused_by_form(mac: str) -> None:
    for decode, sign in (
        (ipc.decode_request, ipc.sign_request),
        (ipc.decode_response, ipc.sign_response),
    ):
        data = sign({"version": 1, "kind": "STATUS"}, bw.KEY)
        data["mac"] = mac
        with pytest.raises(ipc.IpcAuthenticationError):
            decode(json.dumps(data, ensure_ascii=False).encode(), bw.KEY)


@pytest.mark.parametrize("mac", MORE_THAN_HEX)
def test_x09_the_broker_answers_such_a_mac_with_an_authentication_refusal(
    tmp_path: Path, mac: str
) -> None:
    broker = bw.make_broker(tmp_path)
    data = ipc.sign_request(
        ipc.unsigned_request(
            kind=ipc.RequestKind.SELF_DIAGNOSE,
            request_id=b.new_id(RequestId),
            attempt_id=None,
            owner_epoch=1,
            body={},
        ),
        bw.KEY,
    )
    data["mac"] = mac
    reply = broker.handle(ipc.frame(json.dumps(data, ensure_ascii=False).encode()), peer_uid=bw.UID)
    assert ipc.decode_response(ipc.unframe(reply), bw.KEY).refusal is ipc.RefusalCode.AUTHENTICATION
    broker.close()


class FailingCalls(FakeSandbox):
    """``fail[method] = {n, ...}``: the n-th call (1-based) of ``method``
    raises a Docker error."""

    def __init__(self) -> None:
        super().__init__()
        self.fail: dict[str, set[int]] = {}
        self.count: dict[str, int] = {}

    def _maybe(self, method: str) -> None:
        self.count[method] = self.count.get(method, 0) + 1
        if self.count[method] in self.fail.get(method, set()):
            raise TIMEOUT

    def observe(self, receipt_id: Any) -> Any:
        self._maybe("observe")
        return super().observe(receipt_id)


def test_x13_a_failed_observe_in_a_tick_refuses_new_starts(tmp_path: Path) -> None:
    sandbox = FailingCalls()
    broker = bw.make_broker(tmp_path, sandbox=sandbox)
    client = bw.make_client(broker)
    client.start(bw.start_request(program="hang", deadline_ms=3_000_000))
    sandbox.count["observe"] = 0
    sandbox.fail["observe"] = set(range(1, 1000))  # the receipt cannot be observed
    broker.tick()
    assert broker.backend_unhealthy is not None
    with pytest.raises(SandboxUnavailableError) as caught:
        client.start(bw.start_request(program="exit0"))
    assert caught.value.refusal == "DEADLINE_UNAVAILABLE"
    broker.close()


def test_x14_the_liveness_observe_of_a_stop_request_is_retried(tmp_path: Path) -> None:
    sandbox = FailingCalls()
    broker = bw.make_broker(tmp_path, sandbox=sandbox)
    client = bw.make_client(broker)
    hang = bw.start_request(program="hang", deadline_ms=3_000_000)
    client.start(hang)
    sandbox.count["observe"] = 0
    # the STOP request's tick observes the receipt (call 1), the request reads
    # its state (call 2), then its liveness observe (call 3): one transient
    # error there is retried
    sandbox.fail["observe"] = {3}
    result = client.stop(
        StopRequest(
            request_id=b.new_id(RequestId),
            attempt_id=hang.attempt_id,
            receipt_id=hang.receipt_id,
            grace_ms=0,
        )
    )
    assert sandbox.count["observe"] >= 4  # the failed try and its retry
    assert result.stop_confirmed is True
    assert broker.connection_errors == []
    broker.close()


@pytest.mark.parametrize("over", [1, 2, 3, 4])
def test_x18_a_reply_just_over_the_frame_limit_is_refused(tmp_path: Path, over: int) -> None:
    broker = bw.make_broker(tmp_path)
    base = len(json.loads(ipc.unframe(broker._response(None, body={"x": ""})))["body"]["x"])
    assert base == 0
    small = broker._response(None, body={"x": "a" * 1000})
    size_1000 = len(ipc.unframe(small))
    n = ipc.MAX_MESSAGE_BYTES - (size_1000 - 1000)
    exact = broker._response(None, body={"x": "a" * n})
    assert len(ipc.unframe(exact)) == ipc.MAX_MESSAGE_BYTES  # at the limit: sent
    assert ipc.decode_response(ipc.unframe(exact), bw.KEY).ok is True
    reply = broker._response(None, body={"x": "a" * (n + over)})
    response = ipc.decode_response(ipc.unframe(reply), bw.KEY)
    assert response.ok is False
    assert response.refusal is ipc.RefusalCode.SANDBOX_FAILURE
    assert any("too large" in line for line in broker.response_errors)
    broker.close()


def test_x19_the_watchdog_refuses_new_starts_after_an_unexpected_error(tmp_path: Path) -> None:
    broker = bw.make_broker(tmp_path)

    def failing() -> None:
        raise RuntimeError("an unexpected error in the tick")

    broker.tick = failing  # type: ignore[method-assign]
    watchdog = broker.start_watchdog(0.01)
    try:
        deadline = time.monotonic() + 5
        while not watchdog.errors and time.monotonic() < deadline:
            time.sleep(0.01)
        assert watchdog.errors
    finally:
        watchdog.stop()
    # new starts stay refused until a tick succeeds (the next request's own tick)
    assert broker.backend_unhealthy == "tick: RuntimeError"
    broker.close()
