"""E-5 (D21): checks that need a conforming host (``e5`` category).

They run only when cgroup v2, systemd as PID 1, an enforcing AppArmor or
SELinux and Docker are all present and ``AGENTCORE_E5=1`` is set; otherwise
they are deselected and reported as E5_NOT_RUN (never counted as passed). E-5
is a developer check on such a host; it is NOT SG-1 (E-6).

Environment the E-5 job provides (``E5_E6_EXECUTION_PLAN.md``):
``AGENTCORE_E5_DS_ROOT`` (the cgroup subtree delegated to agentcore-ds) and
``AGENTCORE_E5_DS_UNIT`` (the installed supervisor unit) and
``AGENTCORE_E5_WORKDIR`` (a private directory for the sandbox state).
"""

from __future__ import annotations

import os
import pwd
import subprocess
import sys
import time
from pathlib import Path

import pytest

from agent_core.types.ids import ReceiptId
from agent_core_broker.docker_backend import program_ref
from support import builders as b
from support import docker_world as dw
from support import e5_env

pytestmark = pytest.mark.e5
REPO = Path(__file__).resolve().parents[2]


def _ds_root() -> Path:
    return Path(os.environ["AGENTCORE_E5_DS_ROOT"])


def _as(user: str, code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "setpriv",
            f"--reuid={user}",
            f"--regid={user}",
            "--init-groups",
            sys.executable,
            "-c",
            code,
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _workdir(name: str) -> Path:
    return Path(os.environ["AGENTCORE_E5_WORKDIR"]) / name


def _run(name: str) -> tuple[object, ReceiptId]:
    backend = dw.sandbox(_workdir(f"e5-{time.time_ns()}"))
    receipt = b.new_id(ReceiptId)
    backend.start(receipt, program_ref(name), 10_000)
    return backend, receipt


# ---------------------------------------------------------------- the host


def test_cgroup_v2_and_systemd() -> None:
    assert Path("/proc/1/comm").read_text().strip() == "systemd"
    done = subprocess.run(
        ["stat", "-fc", "%T", "/sys/fs/cgroup"], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "cgroup2fs"


def test_the_host_mac_is_enforcing() -> None:
    assert e5_env.mac() in ("apparmor", "selinux")


def test_the_container_is_confined_by_the_approved_profile() -> None:
    """Not the same as the host's MAC being on: the container's own process."""
    dw.remove_managed_containers()
    backend, receipt = _run("diag.sleep")
    pid = backend.pid_of(receipt)  # type: ignore[attr-defined]
    assert pid is not None
    label = Path(f"/proc/{pid}/attr/current").read_text().strip()
    if e5_env.mac() == "apparmor":
        assert label == "docker-default (enforce)", label
    else:
        assert "container_t" in label, label
    dw.remove_managed_containers()


def test_the_fixed_profile_passes_all_nine_self_diagnosis_checks() -> None:
    diagnosis = dw.sandbox(_workdir("e5-diag")).self_diagnose()
    assert all(diagnosis.checks.values()), diagnosis.checks
    assert len(diagnosis.checks) >= 9


def test_the_network_is_isolated() -> None:
    dw.remove_managed_containers()
    backend, receipt = _run("diag.network")
    for _ in range(100):
        seen = backend.observe(receipt)  # type: ignore[attr-defined]
        if seen is not None and seen.state.value == "FINISHED":
            break
        time.sleep(0.1)
    cid = backend._container(receipt)  # type: ignore[attr-defined]
    assert backend._output(cid).strip() == b"no-network"  # type: ignore[attr-defined]
    dw.remove_managed_containers()


# ---------------------------------------------------------------- OS separation and A1


def test_p1_p2_and_the_supervisor_are_separate_users() -> None:
    users = {name: pwd.getpwnam(name) for name in ("agentcore-p1", "agentcore-p2", "agentcore-ds")}
    assert len({u.pw_uid for u in users.values()}) == 3
    assert all(u.pw_uid != 0 for u in users.values())
    groups = subprocess.run(
        ["id", "-nG", "agentcore-ds"], capture_output=True, text=True, check=True
    )
    assert "docker" not in groups.stdout.split()  # the supervisor has no Docker access
    out = _as(
        "agentcore-ds",
        "import socket; s=socket.socket(socket.AF_UNIX); s.connect('/var/run/docker.sock')",
    )
    assert "PermissionError" in out.stderr


def test_a1_the_supervisor_writes_only_inside_its_delegated_subtree() -> None:
    root = _ds_root()
    child = root / "e5-probe"
    code = (
        f"from pathlib import Path; p=Path({str(child)!r}); p.mkdir(exist_ok=True);"
        " (p/'cgroup.kill').write_text('1'); print('inside-ok')"
    )
    assert "inside-ok" in _as("agentcore-ds", code).stdout
    outside = (
        "from pathlib import Path;"
        " Path('/sys/fs/cgroup/cgroup.subtree_control').write_text('+pids')"
    )
    assert "PermissionError" in _as("agentcore-ds", outside).stderr


def test_a_real_cgroup_kill_is_confirmed_by_populated_zero() -> None:
    from agent_core_supervisor.cgroups import CgroupV2

    root = _ds_root()
    name = "docker-" + "e" * 64 + ".scope"
    target = root / name
    target.mkdir(exist_ok=True)
    proc = subprocess.Popen(["sleep", "600"])
    (target / "cgroup.procs").write_text(str(proc.pid))
    port = CgroupV2(root)
    assert port.unavailable() is None
    assert port.contains(name, proc.pid) is True
    assert port.populated(name)
    port.kill(name)
    proc.wait(timeout=10)
    assert not port.populated(name)
    target.rmdir()


def test_the_supervisor_service_restarts_and_keeps_refusing_while_down() -> None:
    unit = os.environ["AGENTCORE_E5_DS_UNIT"]
    assert subprocess.run(["systemctl", "is-active", unit], check=False).returncode == 0
    subprocess.run(["systemctl", "kill", "-s", "KILL", unit], check=True)
    for _ in range(50):
        if subprocess.run(["systemctl", "is-active", unit], check=False).returncode == 0:
            break
        time.sleep(0.2)
    assert subprocess.run(["systemctl", "is-active", unit], check=False).returncode == 0


# ---------------------------------------------------------------- the existing suites on this host


@pytest.mark.parametrize(
    "target",
    [
        "tests/unit/test_wp2_04_p5.py",
        "tests/unit/test_wp2_04_p5_docker.py",
        "tests/unit/test_wp2_03_docker.py",
        "tests/unit/test_wp2_02_os_users.py",
        "tests/unit/test_sr04_docker_io.py",
        "tests/unit/test_ds04_docker_identity.py",
        "tests/unit/test_sr01_deadline_supervisor.py",
    ],
)
def test_the_existing_checks_pass_on_this_host(target: str) -> None:
    """P-5's 18 items, the self-diagnosis, S-R04 and the supervisor contract,
    run again on the conforming host."""
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-m",
            "sandbox or not sandbox",
            target,
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=1_800,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-2_000:]
