"""DS-04 (D21): the Docker container's identity, as the Deadline Supervisor
will see it (``sandbox`` category: real Docker, fixed diagnostics only).

The container is created, not started, and bound to its Receipt (a label
checked after creation); its ID is what P2 registers; once running, its init
process's cgroup (from /proc, the kernel's view) contains that ID. This
environment is cgroup v1 with the cgroupfs driver, so the cgroup v2 path the
supervisor uses (``docker-<id>.scope`` under the delegated slice) is checked
only on a conforming host (E-5, ``e5`` category).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from agent_core.types.ids import ReceiptId
from agent_core_broker.docker_backend import program_ref
from support import builders as b
from support import docker_world as dw

pytestmark = pytest.mark.sandbox


def test_create_then_start_with_the_container_bound_to_its_receipt(tmp_path: Path) -> None:
    dw.remove_managed_containers()
    backend = dw.sandbox(tmp_path)
    receipt = b.new_id(ReceiptId)
    cid = backend.create(receipt, program_ref("diag.sleep"), 5_000)
    assert re.fullmatch(r"[0-9a-f]{64}", cid)
    assert backend.pid_of(receipt) is None  # created, not started
    labels = backend.api.call("GET", f"/containers/{cid}/json")["Config"]["Labels"]
    assert labels["agent_core.receipt_id"] == str(receipt)
    backend.start_created(receipt)
    pid = backend.pid_of(receipt)
    assert pid is not None
    cgroups = Path(f"/proc/{pid}/cgroup").read_text()
    assert cid in cgroups  # the kernel puts the process in the container's own cgroup
    backend.stop(receipt, 0)
    backend.reap(receipt)
    dw.remove_managed_containers()


def test_a_created_container_that_is_discarded_never_runs(tmp_path: Path) -> None:
    dw.remove_managed_containers()
    backend = dw.sandbox(tmp_path)
    receipt = b.new_id(ReceiptId)
    cid = backend.create(receipt, program_ref("diag.sleep"), 5_000)
    backend.discard(receipt)
    with pytest.raises(Exception):  # noqa: B017,PT011 (gone: 404)
        backend.api.call("GET", f"/containers/{cid}/json")
    dw.remove_managed_containers()
