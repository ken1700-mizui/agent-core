"""Messages and states of the Deadline Supervisor (S-R01; D20).

The Deadline Supervisor (DS) is a process separate from P1 and P2 whose only
job is the time limit: it holds each sandbox's registered deadline and, when it
passes, kills that sandbox's cgroup. It has no approval, Permit, cost or retry
path. P2 talks to it before and after a start; P1 never talks to it.

A target is one cgroup directly under the DS's delegated root. P2 names it by
the Docker container ID (64 hex digits; DS-04, D21); the supervisor derives
the cgroup's name from the ID and its configured layout (systemd:
``docker-<id>.scope``; cgroupfs: ``<id>``), a single path component, so it
cannot name anything outside the root. After the start the supervisor checks
that the container's init process is a member of that cgroup (/proc), so the
name alone is never trusted.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import StringConstraints

from agent_core.types.base import FrozenModel
from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.sandbox import DeadlineMs, GraceMs

CONTAINER_ID_PATTERN = r"^[0-9a-f]{64}$"
TARGET_PATTERN = r"^(docker-[0-9a-f]{64}\.scope|[0-9a-f]{64})$"
ContainerId = Annotated[str, StringConstraints(strict=True, pattern=CONTAINER_ID_PATTERN)]
Target = Annotated[str, StringConstraints(strict=True, pattern=TARGET_PATTERN)]


def target_name(container_id: str, layout: str) -> str:
    """The cgroup directory of a container under the delegated root."""
    if layout == "systemd":
        return f"docker-{container_id}.scope"
    if layout == "cgroupfs":
        return container_id
    raise ValueError(f"unknown cgroup layout {layout!r}")


class DsHealth(StrEnum):
    OK = "OK"
    FAIL_SAFE = "FAIL_SAFE"  # the record cannot be trusted: everything refused
    UNCONFIRMED_STOP = "UNCONFIRMED_STOP"  # a kill was not confirmed: new work refused
    UNAVAILABLE = "UNAVAILABLE"  # no cgroup v2 root, no boot clock


class TargetState(StrEnum):
    REGISTERED = "REGISTERED"  # registered, the start not yet confirmed
    CONFIRMED = "CONFIRMED"  # P2 may start it now (within the start window)
    ATTACHED = "ATTACHED"  # started; its init process is in the cgroup
    KILL_REQUESTED = "KILL_REQUESTED"  # cgroup.kill written, not yet confirmed
    KILLED = "KILLED"  # confirmed: the cgroup has no process (still watched)
    KILL_UNCONFIRMED = "KILL_UNCONFIRMED"  # the kill could not be confirmed in time
    # DS-03: past its deadline (or its start window) with no process seen. A
    # start can still arrive late, so it stays watched: any process that appears
    # is killed at once. Never "not running" as a proven fact.
    EXPIRED_UNSEEN = "EXPIRED_UNSEEN"
    RELEASED = "RELEASED"  # P2 removed the container; watched for reappearance

    @property
    def active(self) -> bool:
        return self in _ACTIVE


_ACTIVE = frozenset(
    {
        TargetState.REGISTERED,
        TargetState.CONFIRMED,
        TargetState.ATTACHED,
        TargetState.KILL_REQUESTED,
        TargetState.KILL_UNCONFIRMED,
        TargetState.EXPIRED_UNSEEN,
        TargetState.KILLED,
    }
)


class DsRefusal(StrEnum):
    FAIL_SAFE = "FAIL_SAFE"
    UNCONFIRMED_STOP = "UNCONFIRMED_STOP"
    UNAVAILABLE = "UNAVAILABLE"
    DUPLICATE = "DUPLICATE"
    UNKNOWN_TARGET = "UNKNOWN_TARGET"
    EXPIRED_BEFORE_START = "EXPIRED_BEFORE_START"
    STATE_MISMATCH = "STATE_MISMATCH"
    STILL_RUNNING = "STILL_RUNNING"
    NOT_A_MEMBER = "NOT_A_MEMBER"  # the reported process is not in the registered cgroup
    RECORD_UNAVAILABLE = "RECORD_UNAVAILABLE"
    MALFORMED = "MALFORMED"
    AUTHENTICATION = "AUTHENTICATION"
    PEER = "PEER"


class Registration(FrozenModel):
    receipt_id: ReceiptId
    attempt_id: AttemptId
    container_id: ContainerId
    deadline_ms: DeadlineMs
    grace_ms: GraceMs
    p2_instance: BrokerInstanceId


class TargetView(FrozenModel):
    receipt_id: ReceiptId
    container_id: ContainerId
    target: Target
    state: TargetState
    stop_requested: bool
    stop_confirmed: bool


class DsStatus(FrozenModel):
    instance_id: str
    health: DsHealth
    reason: str | None
    active: int
    unconfirmed: int
