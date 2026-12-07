"""Weekend W4 (provisional): capability discovery on FAKE roots only.
Never reads this machine's own files; a discovery is not a qualification.

D117 (T18-F5): the mount table is read from ``proc/<pid>`` (never the
``proc/self`` link) and PF-02 needs the ``ns/mnt`` links of ``<pid>`` and of
PID 1 to agree, so the fake root carries them and ``pid`` is passed."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from support import e6_capabilities as cap
from support import e6_evidence as e6

PROFILE = "agentcore-synthetic"
PID = 4242  # the discovering process in the fake root
MOUNTINFO = f"proc/{PID}/mountinfo"


def _root(tmp_path: Path, **change: str) -> Path:
    root = tmp_path / "root"
    files = {
        "etc/os-release": 'ID=ubuntu\nVERSION_ID="24.04"\n',
        "proc/1/comm": "systemd\n",
        "proc/sys/kernel/osrelease": "6.8.0-synthetic\n",
        "sys/kernel/tracing/available_events": "\n".join(cap.TRACEPOINTS)
        + "\nsched:sched_switch\n",
        MOUNTINFO: (
            "25 1 0:22 / /sys/fs/cgroup rw,nosuid - cgroup2 cgroup2 rw\n"
            "26 1 0:23 / /proc rw - proc proc rw\n"
        ),
        "sys/fs/cgroup/agentcore.slice/cgroup.kill": "",
        "sys/module/apparmor/parameters/enabled": "Y\n",
        "sys/kernel/security/apparmor/profiles": f"{PROFILE} (enforce)\nother (complain)\n",
        **change,
    }
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    for pid in (PID, 1):  # the same mount namespace
        (root / f"proc/{pid}/ns").mkdir(parents=True, exist_ok=True)
        link = root / f"proc/{pid}/ns/mnt"
        if not link.is_symlink():  # the root may be built twice
            link.symlink_to("mnt:[4026531841]")
    return root


UNIT = "\n".join(
    [*(f"{k}={v}" for k, v in e6.REQUIRED_UNIT_SETTINGS.items()), "InvocationID=abc123"]
)
DOCKER = json.dumps(
    {
        "ServerVersion": "synthetic",
        "SecurityOptions": ["name=apparmor", "name=userns"],
        "CgroupDriver": "cgroupfs",
    }
)


def _discover(root: Path, **kw: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "delegated": "agentcore.slice",
        "unit_show": UNIT,
        "docker_info_json": DOCKER,
        "profile": PROFILE,
        "pid": PID,
        **kw,
    }
    return cap.discover(root, **args)


def test_discovered_facts_satisfy_the_first_five_items(tmp_path: Path) -> None:
    facts = _discover(_root(tmp_path))
    verdicts = e6.judge_preflight(facts)
    assert {k: verdicts[k].result for k in facts} == dict.fromkeys(facts, e6.PASS)
    assert set(facts) == {"PF-01", "PF-02", "PF-03", "PF-04", "PF-05"}
    for item in cap.NOT_DISCOVERABLE:  # measurements and adapters, never files
        assert verdicts[item].result == e6.UNCONFIRMED
    assert cap.environment_facts(_root(tmp_path)) == {
        "os_id": "ubuntu",
        "os_version": "24.04",
        "pid1": "systemd",
    }


@pytest.mark.parametrize(
    ("change", "item"),
    [
        (
            {
                MOUNTINFO: "25 1 0:22 / /sys/fs/cgroup rw - cgroup2 cgroup2 rw\n"
                "27 1 0:24 / /sys/fs/cgroup/cpu rw - cgroup cgroup rw,cpu\n"
            },
            "PF-02",
        ),
        ({"sys/module/apparmor/parameters/enabled": "N\n"}, "PF-04"),
        ({"sys/kernel/security/apparmor/profiles": f"{PROFILE} (complain)\n"}, "PF-04"),
        ({"sys/kernel/tracing/available_events": "sched:sched_switch\n"}, "PF-01"),
    ],
)
def test_a_wrong_fact_fails_its_item(tmp_path: Path, change: dict[str, str], item: str) -> None:
    facts = _discover(_root(tmp_path, **change))
    assert e6.judge_preflight(facts)[item].result == e6.FAIL


def test_text_from_adapters_is_checked_too(tmp_path: Path) -> None:
    root = _root(tmp_path)
    no_userns = json.dumps(
        {"ServerVersion": "x", "SecurityOptions": [], "CgroupDriver": "cgroupfs"}
    )
    assert (
        e6.judge_preflight(_discover(root, docker_info_json=no_userns))["PF-05"].result == e6.FAIL
    )
    restart3 = UNIT.replace("RestartUSec=1s", "RestartUSec=3s")
    assert e6.judge_preflight(_discover(root, unit_show=restart3))["PF-03"].result == e6.FAIL
    assert "PF-05" not in _discover(root, docker_info_json="not json")


def test_missing_or_linked_files_are_never_guessed(tmp_path: Path) -> None:
    root = _root(tmp_path)
    (root / "sys/module/apparmor/parameters/enabled").unlink()
    events = root / "sys/kernel/tracing/available_events"
    events.unlink()
    events.symlink_to(root / "proc/1/comm")  # a link is not a fact
    facts = _discover(root)
    assert "PF-04" not in facts
    assert "PF-01" not in facts
    assert e6.judge_preflight(facts)["PF-04"].result == e6.UNCONFIRMED
