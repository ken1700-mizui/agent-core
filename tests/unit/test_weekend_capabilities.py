"""Weekend W4 (provisional): capability discovery on FAKE roots only.
Never reads this machine's own files; a discovery is not a qualification.

D117 (T18-F5): the mount table is read from ``proc/<pid>`` (never the
``proc/self`` link) and PF-02 needs the ``ns/mnt`` links of ``<pid>`` and of
PID 1 to agree, so the fake root carries them and ``pid`` is passed.

D121 (W-C6 judge): the judge needs the APPROVED expectation and, for PF-05,
the ``docker-default`` profile line, ``daemon.json`` and seccomp; the fake
root carries them, the Docker text names the approved version and the
judge is given the approved expectation (the expectations are unchanged).
PF-01 also saves the tracepoints' print formats (``format`` files)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from support import e6_capabilities as cap
from support import e6_evidence as e6
from support.e6_spec_fixture import expected_doc
from support.e6_tracefs import DEFAULT_FORMATS

PROFILE = "agentcore-synthetic"
PID = 4242  # the discovering process in the fake root
MOUNTINFO = f"proc/{PID}/mountinfo"
EXPECTED = e6.preflight_expected(expected_doc())  # D121: the approved values (synthetic)


def _format_file(event: str) -> str:
    return f'name: {event.partition(":")[2]}\nformat:\n\nprint fmt: "{DEFAULT_FORMATS[event]}"\n'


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
        "sys/kernel/security/apparmor/profiles": (
            f"{PROFILE} (enforce)\ndocker-default (enforce)\nother (complain)\n"
        ),
        "etc/docker/daemon.json": json.dumps(dict(e6.REQUIRED_DAEMON_JSON)),
        **{
            f"sys/kernel/tracing/events/{e.replace(':', '/')}/format": _format_file(e)
            for e in cap.TRACEPOINTS
        },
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
        "ServerVersion": EXPECTED.docker_version,
        "SecurityOptions": ["name=apparmor", "name=seccomp,profile=builtin", "name=userns"],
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
    verdicts = e6.judge_preflight(facts, EXPECTED)
    assert {k: verdicts[k].result for k in facts} == dict.fromkeys(facts, e6.PASS)
    assert set(facts) == {"PF-01", "PF-02", "PF-03", "PF-04", "PF-05"}
    for item in cap.NOT_DISCOVERABLE:  # measurements and adapters, never files
        assert verdicts[item].result == e6.UNCONFIRMED
    for item in cap.NEEDS_ADAPTERS:  # D121: not given their adapter inputs here
        assert verdicts[item].result == e6.UNCONFIRMED
    assert facts["PF-01"]["formats"] == DEFAULT_FORMATS  # D121: saved from the format files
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
    assert e6.judge_preflight(facts, EXPECTED)[item].result == e6.FAIL


def test_text_from_adapters_is_checked_too(tmp_path: Path) -> None:
    root = _root(tmp_path)
    # D121: the approved version, AppArmor and seccomp: userns-remap alone is missing
    no_userns = json.dumps(
        {
            "ServerVersion": EXPECTED.docker_version,
            "SecurityOptions": ["name=apparmor", "name=seccomp,profile=builtin"],
            "CgroupDriver": "cgroupfs",
        }
    )
    verdict = e6.judge_preflight(_discover(root, docker_info_json=no_userns), EXPECTED)["PF-05"]
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("userns-remap is not among the security options",)
    restart3 = UNIT.replace("RestartUSec=1s", "RestartUSec=3s")
    assert (
        e6.judge_preflight(_discover(root, unit_show=restart3), EXPECTED)["PF-03"].result == e6.FAIL
    )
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
    assert e6.judge_preflight(facts, EXPECTED)["PF-04"].result == e6.UNCONFIRMED
