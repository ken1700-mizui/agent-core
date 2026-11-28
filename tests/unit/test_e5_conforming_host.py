"""E-5 (D21, D22): checks that need a conforming host (``e5`` category).

They run only when cgroup v2, systemd as PID 1, an enforcing AppArmor or
SELinux and Docker are all present and ``AGENTCORE_E5=1`` is set; otherwise
they are deselected and reported as E5_NOT_RUN (never counted as passed). E-5
is a developer check inside a disposable GitHub Actions runner prepared by
``tools/e5/setup_host.sh``; it is NOT SG-1 (E-6).

Each test name says which kind of evidence it is (D22):

- ``test_host_*``: facts about the host, read from the kernel and systemd.
- ``test_container_*``: a real container of the fixed profile, started by the
  test as root (P2's Docker access), without the Deadline Supervisor.
- ``test_os_*``: the separation of the P1, P2 and supervisor OS users.
- ``test_root_cgroup_*``: cgroup operations **as root**. They show the kernel
  interface works; they are **not** evidence for A1 (the supervisor is not root).
- ``test_ds_service_*``: the installed supervisor service (``agentcore-ds``).
  Its restart is four separate checks: the abnormal exit, the refusal while
  down, a new instance, the restored deadlines.
- ``test_supervised_docker_*``: the real supervisor with a real container, in the
  current product layout. If A1's layout does not hold there, this test fails:
  it is reported as not achieved, never hidden.
- ``test_existing_*``: the existing suites again on this host. The Docker ones
  run in the dev mode without a supervisor (``diagnostics_without_supervisor``):
  they are **not** supervised tests.

The A1 feasibility checks as the supervisor's own OS user are in
``test_e5_a1_feasibility.py``.
"""

from __future__ import annotations

import os
import pwd
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import ReceiptId
from agent_core_broker.docker_backend import program_ref
from support import builders as b
from support import docker_world as dw
from support import e5_env
from support import e5_host as h

pytestmark = pytest.mark.e5
REPO = Path(__file__).resolve().parents[2]


def _wait_finished(backend: object, receipt: ReceiptId) -> None:
    for _ in range(100):
        seen = backend.observe(receipt)  # type: ignore[attr-defined]
        if seen is not None and seen.state.value == "FINISHED":
            return
        time.sleep(0.1)
    raise AssertionError("the container did not finish")


# ---------------------------------------------------------------- host facts


def test_host_cgroup_v2_and_systemd_as_pid_1() -> None:
    assert Path("/proc/1/comm").read_text().strip() == "systemd"
    done = subprocess.run(
        ["stat", "-fc", "%T", "/sys/fs/cgroup"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == "cgroup2fs"


def test_host_mac_is_loaded_and_enforcing() -> None:
    """The host's MAC only; the container's own confinement is a separate test."""
    assert e5_env.mac() in ("apparmor", "selinux")


def test_host_docker_uses_cgroup_v2_and_the_configured_driver() -> None:
    info = dw.sandbox(h.workdir("diag-info")).api.info()
    assert str(info.get("CgroupVersion")) == "2"
    # E-5's hypothesis for A1 (DS-05) needs the cgroupfs driver: with the systemd
    # driver a CgroupParent must be a slice, never a service's delegated subtree.
    assert info.get("CgroupDriver") == "cgroupfs", info.get("CgroupDriver")


# ---------------------------------------------------------------- a real container (no supervisor)


def test_container_runs_confined_by_the_approved_mac_profile() -> None:
    """The container's own process, not the host setting."""
    dw.remove_managed_containers()
    backend = dw.sandbox(h.workdir("mac"))
    receipt = b.new_id(ReceiptId)
    backend.start(receipt, program_ref("diag.sleep"), 10_000)
    pid = backend.pid_of(receipt)
    assert pid is not None
    label = Path(f"/proc/{pid}/attr/current").read_text().strip()
    if e5_env.mac() == "apparmor":
        assert label == "docker-default (enforce)", label
    else:
        assert "container_t" in label, label
    dw.remove_managed_containers()


def test_container_profile_passes_all_nine_self_diagnosis_checks() -> None:
    diagnosis = dw.sandbox(h.workdir("diag")).self_diagnose()
    assert len(diagnosis.checks) == 9, diagnosis.checks
    assert all(diagnosis.checks.values()), diagnosis.checks


def test_container_has_no_network() -> None:
    dw.remove_managed_containers()
    backend = dw.sandbox(h.workdir("net"))
    receipt = b.new_id(ReceiptId)
    backend.start(receipt, program_ref("diag.network"), 10_000)
    _wait_finished(backend, receipt)
    cid = backend._container(receipt)
    assert cid is not None
    assert backend._output(cid).strip() == b"no-network"
    dw.remove_managed_containers()


# ---------------------------------------------------------------- OS separation


def test_os_users_p1_p2_and_the_supervisor_are_distinct_and_not_root() -> None:
    users = {name: pwd.getpwnam(name) for name in (h.P1, h.P2, h.DS)}
    assert len({u.pw_uid for u in users.values()}) == 3
    assert all(u.pw_uid != 0 for u in users.values())
    groups = {
        name: subprocess.run(
            ["id", "-nG", name],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        for name in users
    }
    assert "docker" not in groups[h.P1]
    assert "docker" not in groups[h.DS]
    assert "docker" in groups[h.P2]  # P2 alone drives Docker


def test_os_the_supervisor_service_has_no_root_no_capabilities_no_docker() -> None:
    shown = h.systemctl_show(h.env("DS_UNIT"), "MainPID", "User")
    pid = int(shown["MainPID"])
    assert pid > 0, "the supervisor service is not running"
    status = h.proc_status(pid)
    uid = pwd.getpwnam(h.DS).pw_uid
    assert status["Uid"].split() == [str(uid)] * 4
    for field in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"):
        assert int(status[field], 16) == 0, (field, status[field])  # no CAP_KILL either
    assert status["NoNewPrivs"] == "1"
    code = "import socket; s=socket.socket(socket.AF_UNIX); s.connect('/var/run/docker.sock')"
    refused = h.as_user_code(h.DS, code)
    assert refused.returncode != 0
    assert "PermissionError" in refused.stderr


def test_os_p1_reaches_neither_docker_nor_the_supervisor() -> None:
    for path in ("/var/run/docker.sock", h.env("DS_SOCKET")):
        code = f"import socket; s=socket.socket(socket.AF_UNIX); s.connect({path!r})"
        refused = h.as_user_code(h.P1, code)
        assert refused.returncode != 0, path
        assert "PermissionError" in refused.stderr, (path, refused.stderr[-500:])


# ---------------------------------------------------------------- root cgroup operations (NOT A1)


def test_root_cgroup_kill_and_populated_work_on_this_kernel_not_a1_evidence() -> None:
    """As root: the kernel interface works. A1 is decided by the supervisor's
    own user (test_e5_a1_feasibility.py), never by this test."""
    from agent_core_supervisor.cgroups import CgroupV2

    assert os.geteuid() == 0
    root = Path("/sys/fs/cgroup/agentcore-e5-root-probe")
    root.mkdir(exist_ok=True)
    name = "e" * 64
    (root / name).mkdir(exist_ok=True)
    proc = subprocess.Popen(["sleep", "600"])
    (root / name / "cgroup.procs").write_text(str(proc.pid))
    port = CgroupV2(root)
    assert port.unavailable() is None
    assert port.contains(name, proc.pid) is True
    assert port.populated(name)
    port.kill(name)
    proc.wait(timeout=10)
    assert not port.populated(name)
    (root / name).rmdir()
    root.rmdir()


# ---------------------------------------------------------------- the installed supervisor service


_RESTART: dict[str, Any] = {}  # the service is killed once per session


def _restart_supervisor() -> dict[str, Any]:
    """SIGKILL the supervisor once; the facts of its restart, checked by the
    four tests below (shared so the service is killed only once)."""
    if _RESTART:
        return _RESTART
    unit = h.env("DS_UNIT")
    before = h.probe_json(h.P2, "ds-status")
    unseen = h.probe_json(h.P2, "ds-register-unseen")
    shown = h.systemctl_show(unit, "MainPID", "NRestarts")
    subprocess.run(["systemctl", "kill", "--signal=KILL", unit], check=True)
    down = h.probe_json(h.P2, "ds-status")  # within RestartSec (E-5: 3 s)
    after: dict[str, Any] = {}
    for _ in range(100):
        after = h.probe_json(h.P2, "ds-status")
        if "instance_id" in after:
            break
        time.sleep(0.2)
    again = h.probe_json(
        h.P2, "ds-register-again", unseen["receipt"], unseen["attempt"], unseen["container"]
    )
    facts = {
        "before": before,
        "unseen": unseen,
        "shown_before": shown,
        "shown_after": h.systemctl_show(unit, "MainPID", "NRestarts", "ExecMainCode", "Result"),
        "down": down,
        "after": after,
        "again": again,
    }
    _RESTART.update(facts)
    return _RESTART


def test_ds_service_abnormal_exit_is_observed() -> None:
    facts = _restart_supervisor()
    before, after = facts["shown_before"], facts["shown_after"]
    assert int(after["NRestarts"]) == int(before["NRestarts"]) + 1
    assert after["MainPID"] != before["MainPID"]


def test_ds_service_refuses_new_work_while_down() -> None:
    down = _restart_supervisor()["down"]
    assert "unavailable" in down, down  # P2 cannot register: nothing starts


def test_ds_service_starts_a_new_instance() -> None:
    facts = _restart_supervisor()
    before, after = facts["before"], facts["after"]
    assert after.get("health") == "OK", after
    assert after["instance_id"] != before["instance_id"]


def test_ds_service_restores_the_existing_deadlines() -> None:
    facts = _restart_supervisor()
    after, unseen, again = facts["after"], facts["unseen"], facts["again"]
    assert unseen["state"] == "CONFIRMED"
    assert again["refused"] == "DUPLICATE"  # the restored record still holds it
    assert int(after["active"]) >= 1


# ---------------------------------------------------------------- the real supervisor and Docker


def test_supervised_docker_the_supervisor_stops_a_container_after_p2_is_gone() -> None:
    """Current product layout (DS-05 open): the supervisor kills the container's
    own cgroup. If A1 does not hold there, this fails and is reported as not
    achieved."""
    dw.remove_managed_containers()
    deadline_ms = 3_000
    directory = h.workdir("supervised")
    p2 = pwd.getpwnam(h.P2)
    os.chown(directory, p2.pw_uid, p2.pw_gid)  # P2 writes its staging there
    started = h.probe_json(h.P2, "p2-supervised", str(directory), str(deadline_ms))
    assert started["pid"] is not None
    assert started["state_after_start"] == "ATTACHED", started
    time.sleep((deadline_ms + 5_000) / 1000)  # P2 is gone; only the supervisor acts
    api = dw.sandbox(h.workdir("supervised-check"), diagnose=False).api
    state = api.call("GET", f"/containers/{started['container']}/json")["State"]
    assert not state["Running"], "the supervisor did not stop the container (A1 not achieved)"
    status = h.probe_json(h.P2, "ds-status")
    assert status.get("health") == "OK", status  # a kill it could not confirm is FAIL_SAFE
    dw.remove_managed_containers()


# ---------------------------------------------------------------- the existing suites on this host


@pytest.mark.parametrize(
    "target",
    [
        "tests/unit/test_wp2_04_p5.py",  # P-5's 18 items (Fake and dev-mode Docker)
        "tests/unit/test_wp2_04_p5_docker.py",  # dev mode: no supervisor
        "tests/unit/test_wp2_03_docker.py",  # dev mode: no supervisor
        "tests/unit/test_wp2_02_os_users.py",
        "tests/unit/test_sr04_docker_io.py",  # dev mode: no supervisor
        "tests/unit/test_sr04_docker_io_residual.py",  # dev mode: no supervisor
        "tests/unit/test_ds04_docker_identity.py",  # create and start split, no supervisor
        "tests/unit/test_sr01_deadline_supervisor.py",  # the supervisor's contract (Fake cgroups)
    ],
)
def test_existing_dev_mode_and_contract_suites_pass_on_this_host(target: str) -> None:
    """Not supervised Docker tests: the Docker ones run without the supervisor."""
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-m",
            "sandbox or privileged or not privileged",
            target,
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=1_800,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-2_000:]
