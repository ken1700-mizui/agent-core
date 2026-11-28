"""E-5 (D22): is the A1 layout feasible? Checked as the supervisor's own OS user.

A1 (DS-05): the Deadline Supervisor runs as ``agentcore-ds`` (not root, no
capabilities, no Docker socket) in a systemd service with ``Delegate=yes`` and
stops a sandbox by writing ``cgroup.kill`` inside the subtree systemd delegated
to it. Batch 2.6 found that the current template (another slice, and the
container's own root-owned cgroup) most likely does not satisfy A1. The
hypothesis checked here, decided only by the real host's answers:

1. systemd delegates the unit's own cgroup (and its ``cgroup.procs``,
   ``cgroup.subtree_control``, ``cgroup.threads``) to the unit's user, and
   nothing above it.
2. The supervisor builds its own subtree: moves itself into a leaf, makes
   ``sandboxes/r-<id>`` and enables the controllers.
3. Docker (cgroupfs driver) creates the container's cgroup under that parent
   when asked with ``HostConfig.CgroupParent``.
4. The supervisor's user kills the container by writing the **parent's**
   ``cgroup.kill`` (it owns the parent; the container's own cgroup is root's).
5. The supervisor's user cannot write outside its subtree, nor move a foreign
   process into it.

The probe runs in a transient service started with ``systemd-run`` as
``agentcore-ds`` with ``Delegate=yes``, no capabilities and
``NoNewPrivileges``: the same mechanism as the supervisor's unit. Writes as
root are never counted here. A failure of any test means A1 is NOT feasible in
this form (E5 report: ``NOT_FEASIBLE`` with the failed checks). The production
layout is changed only after the owner approves it on these results (D22).
"""

from __future__ import annotations

import json
import pwd
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import ReceiptId
from agent_core_broker.docker_backend import program_ref
from support import builders as b
from support import docker_world as dw
from support import e5_host as h

pytestmark = pytest.mark.e5
UNIT = "agentcore-e5-a1-probe.service"
_FACTS: dict[str, Any] = {}  # the probe runs once per session


def _probe() -> dict[str, Any]:
    """Start the probe once and drive it through a container's life; the facts
    are shared by the tests below."""
    if _FACTS:
        return _FACTS
    canary = Path("/sys/fs/cgroup/agentcore-e5-canary")  # root's, with a live process
    canary.mkdir(exist_ok=True)
    sleeper = subprocess.Popen(["sleep", "600"])
    (canary / "cgroup.procs").write_text(str(sleeper.pid))
    directory = h.workdir("a1")
    for name in ("ready.json", "result.json", "go"):
        (directory / name).unlink(missing_ok=True)
    ds = pwd.getpwnam(h.DS)
    shutil.chown(directory, ds.pw_uid, ds.pw_gid)
    subprocess.run(
        [
            "systemd-run",
            f"--unit={UNIT}",
            "--collect",
            f"--uid={h.DS}",
            f"--gid={h.DS}",
            "--property=Delegate=yes",
            "--property=NoNewPrivileges=yes",
            "--property=CapabilityBoundingSet=",
            "--property=AmbientCapabilities=",
            "--property=PrivateNetwork=yes",
            h.python(),
            "-I",
            str(h.repo() / "tests" / "support" / "e5_probe.py"),
            "a1-hold",
            str(directory),
            str(canary),
        ],
        check=True,
    )
    for _ in range(300):
        if (directory / "ready.json").exists():
            break
        time.sleep(0.1)
    ready: dict[str, Any] = json.loads((directory / "ready.json").read_text())
    container: dict[str, Any] = {}
    dw.remove_managed_containers()
    backend = dw.sandbox(h.workdir("a1-docker"))
    receipt = b.new_id(ReceiptId)
    parent_rel = "/" + str(Path(ready["parent"]).relative_to("/sys/fs/cgroup"))
    try:
        cid = backend.create(
            receipt,
            program_ref("diag.sleep"),
            60_000,
            overrides={"CgroupParent": parent_rel},
        )
        backend.start_created(receipt)
        pid = backend.pid_of(receipt)
        container = {
            "cid": cid,
            "pid": pid,
            "cgroup": None if pid is None else Path(f"/proc/{pid}/cgroup").read_text().strip(),
            "expected": f"0::{parent_rel}/{cid}",
        }
    except Exception as exc:  # noqa: BLE001 (recorded as a fact and asserted below)
        container = {"error": f"{type(exc).__name__}: {exc}"}
    (directory / "go").write_text("1")
    for _ in range(300):
        if (directory / "result.json").exists():
            break
        time.sleep(0.1)
    result: dict[str, Any] = json.loads((directory / "result.json").read_text())
    if "cid" in container:
        state = backend.api.call("GET", f"/containers/{container['cid']}/json")["State"]
        container["running_after_kill"] = bool(state.get("Running"))
    dw.remove_managed_containers()
    canary_alive = sleeper.poll() is None
    sleeper.kill()
    sleeper.wait(timeout=10)
    facts = {
        "ready": ready,
        "container": container,
        "result": result,
        "canary_alive": canary_alive,
    }
    _FACTS.update(facts)
    return _FACTS


def test_a1_systemd_delegates_only_the_units_own_subtree() -> None:
    ready = _probe()["ready"]
    uid = pwd.getpwnam(h.DS).pw_uid
    assert ready["uid"] == uid
    assert ready["unit_cgroup"].endswith("/" + UNIT), ready["unit_cgroup"]
    assert ready["unit_owner"] == uid
    assert all(ready["delegated_files"].values()), ready["delegated_files"]
    assert ready["unit_parent_owner"] != uid  # nothing above the unit is delegated
    assert ready["parent_owner"] == uid  # the probe's own r-e5 parent (made by it)


def test_a1_the_probe_runs_without_root_or_capabilities() -> None:
    status = dict(
        (k, v.strip())
        for k, _, v in (line.partition(":") for line in _probe()["ready"]["status"].splitlines())
    )
    uid = pwd.getpwnam(h.DS).pw_uid
    assert status["Uid"].split() == [str(uid)] * 4
    for field in ("CapPrm", "CapEff", "CapBnd", "CapAmb"):
        assert int(status[field], 16) == 0, (field, status[field])
    assert status["NoNewPrivs"] == "1"


def test_a1_the_supervisor_user_builds_its_own_subtree() -> None:
    ready = _probe()["ready"]
    assert ready["move_self_into_leaf"] == "WRITTEN"
    assert ready["enable_unit"] == "WRITTEN", ready
    assert ready["enable_sandboxes"] == "WRITTEN", ready
    assert ready["enable_parent"] == "WRITTEN", ready
    assert "pids" in ready["controllers_available"]


def test_a1_docker_places_the_container_under_the_supervisor_subtree() -> None:
    container = _probe()["container"]
    assert "error" not in container, container
    assert container["cgroup"] == container["expected"], container


def test_a1_the_supervisor_user_kills_the_container_through_its_parent() -> None:
    facts = _probe()
    result, container = facts["result"], facts["container"]
    assert result.get("populated_before") is True, result
    assert result["parent_kill"] == "WRITTEN", result
    assert result["populated_after"] is False, result
    assert container.get("running_after_kill") is False, container


def test_a1_the_supervisor_user_cannot_write_outside_its_subtree() -> None:
    facts = _probe()
    outside = facts["ready"]["outside"]
    assert outside["unit_parent_procs"] in ("EACCES", "EPERM"), outside
    assert outside["root_subtree_control"] in ("EACCES", "EPERM"), outside
    assert outside["canary_kill"] in ("EACCES", "EPERM"), outside
    assert outside["canary_procs"] in ("EACCES", "EPERM"), outside
    assert facts["canary_alive"], "a process outside the subtree was killed"


def test_a1_the_supervisor_user_cannot_move_a_foreign_process_into_its_subtree() -> None:
    outside = _probe()["ready"]["outside"]
    assert outside["foreign_process_into_subtree"] in ("EACCES", "EPERM", "ESRCH"), outside


def test_a1_records_the_container_cgroup_owner_and_its_direct_kill() -> None:
    """Facts for the decision (not a pass condition of A1 by themselves): the
    container's own cgroup is root's, so its own cgroup.kill is refused to the
    supervisor. That is why A1 needs the parent the supervisor owns."""
    result = _probe()["result"]
    uid = pwd.getpwnam(h.DS).pw_uid
    assert result["children"], result
    assert all(owner != uid for owner in result["children_owners"].values()), result
    assert all(code in ("EACCES", "EPERM") for code in result["child_kill_direct"]), result
