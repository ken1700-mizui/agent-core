"""E5-R03 (D24): the container is created under the supervisor's reserved
parent (``HostConfig.CgroupParent``), and the setting is read back and
compared before the start like the rest of the fixed profile.

``sandbox`` (Docker on this host: cgroup v1, cgroupfs driver). This shows
Docker's settings and the comparison only; the A1 behaviour on cgroup v2
with systemd's delegation is an E-5 check (``test_e5_*``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_core.types.ids import ReceiptId
from agent_core_broker.docker_api import DockerError
from agent_core_broker.docker_backend import program_ref
from support import builders as b
from support import docker_world as dw

pytestmark = pytest.mark.sandbox


def test_the_reserved_parent_is_set_and_read_back(tmp_path: Path) -> None:
    dw.remove_managed_containers()
    backend = dw.sandbox(tmp_path)
    receipt = b.new_id(ReceiptId)
    cid = backend.create(
        receipt, program_ref("diag.sleep"), 5_000, cgroup_parent="/agentcore-e5r03-test"
    )
    host = backend.api.call("GET", f"/containers/{cid}/json")["HostConfig"]
    assert host["CgroupParent"] == "/agentcore-e5r03-test"
    dw.remove_managed_containers()


def test_a_container_whose_parent_differs_is_removed_before_the_start(tmp_path: Path) -> None:
    dw.remove_managed_containers()
    backend = dw.sandbox(tmp_path)
    receipt = b.new_id(ReceiptId)
    with pytest.raises(DockerError, match="CgroupParent"):
        backend.create(  # asked for one parent, the daemon is made to use another
            receipt,
            program_ref("diag.sleep"),
            5_000,
            cgroup_parent="/agentcore-e5r03-a",
            overrides={"CgroupParent": "/agentcore-e5r03-b"},
        )
    assert dw.remove_managed_containers() == 0  # nothing left


def test_the_profile_includes_the_parent_only_when_reserved() -> None:
    assert "CgroupParent" not in dw.PROFILE.host_config(None)
    assert dw.PROFILE.host_config(None, "/x")["CgroupParent"] == "/x"
