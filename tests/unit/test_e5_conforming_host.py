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
- the supervised Docker tests (the real supervisor with real containers, the
  product's A1 layout): ``test_e5_supervised_docker.py`` (D24). A failure there
  is reported as not achieved, never hidden.
- ``test_existing_*``: the existing suites again on this host. The Docker ones
  run in the dev mode without a supervisor (``diagnostics_without_supervisor``):
  they are **not** supervised tests.

The A1 feasibility checks as the supervisor's own OS user are in
``test_e5_a1_feasibility.py``.
"""

from __future__ import annotations

import json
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
from support import e5_judge as j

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


def test_container_confinement_is_verified_and_only_then_untrusted_could_be_allowed() -> None:
    """E5-R05 (D24): the host's MAC is on AND a real container of the profile is
    seen confined; only both together would allow untrusted code (still unused)."""
    dw.remove_managed_containers()
    backend = dw.sandbox(h.workdir("confinement"))
    assert backend.diagnosis is not None
    before = backend.diagnosis.untrusted_allowed  # not before the verification
    verified, label = backend.verify_confinement()
    after = backend.diagnosis.untrusted_allowed
    assert verified, label
    assert (before, after) == (False, True)
    dw.remove_managed_containers()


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
UNSEEN_DEADLINE_MS = 8_000  # its deadline (+ margin 1 s) comes before its start window (10 s)


def _record_lines() -> list[str]:
    return Path(h.env("DS_RECORD")).read_text().splitlines()


def _last_seq() -> int:
    lines = _record_lines()
    return int(json.loads(lines[-1])["seq"]) if lines else -1


def _journal_since(unit: str, since: float) -> list[str]:
    done = subprocess.run(
        [
            "journalctl",
            "-u",
            unit,
            "--no-hostname",
            "--no-pager",
            "-o",
            "cat",
            f"--since=@{since:.0f}",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return done.stdout.splitlines()


def _restart_supervisor() -> dict[str, Any]:
    """SIGKILL the supervisor's MAIN process once (D28) and collect the facts
    of its restart; ``e5_judge.judge_restart`` judges each from its own
    evidence and the four tests below assert them (shared: one kill only).

    The unseen registration goes through the product's A1 path (reserve,
    register, confirm). Its restored deadline is shown by the record: the NEW
    instance closes it (EXPIRED_UNSEEN, seq after the kill) at its registered
    deadline -- a DUPLICATE refusal alone is not that evidence."""
    if "error" in _RESTART:
        pytest.fail(f"the restart facts could not be collected: {_RESTART['error']}")
    if _RESTART:
        return _RESTART
    try:
        _RESTART.update(_collect_restart())
    except Exception as exc:
        _RESTART["error"] = f"{type(exc).__name__}: {exc}"
        raise
    return _RESTART


def _collect_restart() -> dict[str, Any]:
    unit = h.env("DS_UNIT")
    shown = ("MainPID", "NRestarts", "InvocationID")
    before = h.probe_json(h.P2, "ds-status")
    unseen = h.probe_json(h.P2, "ds-register-unseen", str(UNSEEN_DEADLINE_MS))
    shown_before = h.systemctl_show(unit, *shown)
    seq_before_kill = _last_seq()
    since = time.time() - 1
    killed_at = time.monotonic()
    # the main process only: systemd's own reaction (restart) is what is observed
    subprocess.run(["systemctl", "kill", "--kill-whom=main", "--signal=KILL", unit], check=True)
    down_status = h.probe_json(h.P2, "ds-status")  # within RestartSec (E-5: 3 s)
    down_status_s = time.monotonic() - killed_at
    down_new_work = h.probe_json(h.P2, "ds-reserve-new")
    down_new_work_s = time.monotonic() - killed_at
    after: dict[str, Any] = {}
    for _ in range(100):
        after = h.probe_json(h.P2, "ds-status")
        if "instance_id" in after:
            break
        time.sleep(0.2)
    shown_after = h.systemctl_show(unit, *shown, "ExecMainCode", "Result")
    again = h.probe_json(
        h.P2, "ds-register-again", unseen["receipt"], unseen["attempt"], unseen["container"]
    )
    # a bounded wait for the record (NOT the deadline condition, judged from
    # the record's own times): the deadline + margin + 3 ticks + 5 s
    wait_s = (UNSEEN_DEADLINE_MS + j.DS_MARGIN_MS + 3 * j.DS_TICK_MS) / 1000 + 5
    record_lines: list[str] = []
    end = time.monotonic() + wait_s
    while True:
        record_lines = _record_lines()
        later = [
            e
            for e in j.receipt_events(record_lines, unseen["receipt"])
            if e["_seq"] > seq_before_kill and e.get("state") == "EXPIRED_UNSEEN"
        ]
        if later or time.monotonic() >= end:
            break
        time.sleep(0.5)
    journal: list[str] = []
    for _ in range(25):  # the journal may lag behind systemd
        journal = _journal_since(unit, since)
        if any(j.MAIN_KILLED in line for line in journal):
            break
        time.sleep(0.2)
    facts = {
        "before": before,
        "unseen": unseen,
        "seq_before_kill": seq_before_kill,
        "shown_before": shown_before,
        "shown_after": shown_after,
        "down_status": down_status,
        "down_status_after_kill_s": down_status_s,
        "down_new_work": down_new_work,
        "down_new_work_after_kill_s": down_new_work_s,
        "after": after,
        "again": again,
        "journal": journal,
        "record_lines": record_lines,
    }
    verdict = j.judge_restart(facts)
    events = j.receipt_events(record_lines, unseen["receipt"])
    (h.workdir("evidence") / "ds_restart.json").write_text(
        json.dumps(
            {
                **{k: v for k, v in facts.items() if k not in ("record_lines", "journal")},
                "events": events,
                "journal_unit_lines": [line for line in journal if unit.split(".")[0] in line],
                "verdict": verdict,
            },
            indent=2,
            default=str,
        )
    )
    return {**facts, "verdict": verdict}


def test_ds_service_abnormal_exit_is_observed() -> None:
    verdict = _restart_supervisor()["verdict"]
    assert verdict["stop_kind"] == "main process killed (SIGKILL)", verdict
    assert verdict["abnormal_exit"], verdict  # + NRestarts + 1, a new MainPID and invocation


def test_ds_service_refuses_new_work_while_down() -> None:
    verdict = _restart_supervisor()["verdict"]
    assert verdict["status_unavailable_while_down"], verdict  # the status call fails
    assert verdict["new_work_refused_while_down"], verdict  # and a reservation is refused


def test_ds_service_starts_a_new_instance() -> None:
    verdict = _restart_supervisor()["verdict"]
    assert verdict["new_instance"], verdict


def test_ds_service_restores_the_existing_deadlines() -> None:
    verdict = _restart_supervisor()["verdict"]
    assert verdict["reservation_exists"], verdict
    assert verdict["receipt_and_attempt"], verdict
    assert verdict["registered_and_confirmed"], verdict
    assert verdict["deadline_restored"], verdict  # closed by the new instance at its deadline
    assert verdict["duplicate_refused"], verdict  # and still held (not the proof by itself)


# ---------------------------------------------------------------- the real supervisor and Docker
# D24: the supervised Docker tests (the product's A1 path) are in
# test_e5_supervised_docker.py. The D22 test of the old layout
# (test_supervised_docker_the_supervisor_stops_a_container_after_p2_is_gone)
# was replaced by them (E5_E6_EXECUTION_PLAN.md 6.2).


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
        "tests/unit/test_e5_r03_a1_parent.py",  # A1's contract (Fake cgroups)
        "tests/unit/test_e5_r03_docker_parent.py",  # CgroupParent read back (no supervisor)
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
