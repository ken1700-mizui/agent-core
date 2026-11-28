"""E5-R02 (D24): the Deadline Supervisor's cgroup membership check.

Run 46166454491 refused a real container with NOT_A_MEMBER. The suspected
cause (not confirmed): the supervisor's unit has ``ReadWritePaths`` on its
cgroup root, which makes that path a bind mount whose mountinfo ``root``
field is not ``/``; the old code used only the mount point. These tests fix
the behaviour from known mountinfo inputs:

- the hierarchy path of the delegated root is the cgroup2 mount's ``root``
  field plus the path below its mount point (plain mount, bind mount, several
  mounts, escaped characters);
- a process is a member only when its kernel cgroup is the target or below it;
- anything that cannot be established (no cgroup2 mount, the longest mount is
  not cgroup2, a path outside the reader's cgroup namespace, a malformed
  mountinfo) is NOT a member (False): never a wrong "yes";
- a process that is gone is None (watched, never attached), and a pid reused
  between the pin and the read is gone, not a member.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from agent_core_supervisor.cgroups import (
    CgroupV2,
    cgroup2_location,
    parse_mountinfo,
    read_pinned,
)

TARGET = "docker-" + "a" * 64 + ".scope"
CID = "b" * 64

PLAIN = (
    "22 1 0:21 / /sys rw,nosuid - sysfs sysfs rw\n"
    "30 22 0:26 / /sys/fs/cgroup rw,nosuid,nodev,noexec - cgroup2 cgroup2 rw,nsdelegate\n"
)
# systemd's ReadWritePaths= in the supervisor's unit: the same cgroup2 tree,
# bind-mounted at its own path (root field = the subtree).
BIND = PLAIN + (
    "88 30 0:26 /agentcore-sandboxes /sys/fs/cgroup/agentcore-sandboxes rw,nosuid shared:9"
    " - cgroup2 cgroup2 rw,nsdelegate\n"
)


def test_mountinfo_is_parsed_with_optional_fields_and_escapes() -> None:
    entries = parse_mountinfo(
        BIND + "90 22 0:30 /x /mnt/with\\040space rw master:1 shared:2 - tmpfs tmpfs rw\n"
    )
    assert [(e.mount_point, e.root, e.fstype) for e in entries] == [
        ("/sys", "/", "sysfs"),
        ("/sys/fs/cgroup", "/", "cgroup2"),
        ("/sys/fs/cgroup/agentcore-sandboxes", "/agentcore-sandboxes", "cgroup2"),
        ("/mnt/with space", "/x", "tmpfs"),
    ]
    with pytest.raises(ValueError, match="malformed"):
        parse_mountinfo("not a mountinfo line\n")


@pytest.mark.parametrize(
    ("mountinfo", "path", "expected"),
    [
        (PLAIN, "/sys/fs/cgroup/agentcore-sandboxes", "/agentcore-sandboxes"),
        (BIND, "/sys/fs/cgroup/agentcore-sandboxes", "/agentcore-sandboxes"),  # the fix
        (BIND, "/sys/fs/cgroup/agentcore-sandboxes/r-1", "/agentcore-sandboxes/r-1"),
        (PLAIN, "/sys/fs/cgroup", "/"),
        (PLAIN, "/sys/kernel", None),  # the longest mount is sysfs, not cgroup2
        ("", "/sys/fs/cgroup/x", None),  # no mount at all
    ],
)
def test_the_hierarchy_path_uses_the_mounts_root_field(
    mountinfo: str, path: str, expected: str | None
) -> None:
    assert cgroup2_location(Path(path), parse_mountinfo(mountinfo)) == expected


def test_a_bind_mount_elsewhere_maps_to_its_subtree() -> None:
    other = PLAIN + "91 22 0:26 /agentcore-sandboxes /srv/ds-cgroups rw - cgroup2 cgroup2 rw\n"
    assert (
        cgroup2_location(Path("/srv/ds-cgroups/r-1"), parse_mountinfo(other))
        == "/agentcore-sandboxes/r-1"
    )


def _port(root: Path, mountinfo: str, membership: dict[int, str | None]) -> CgroupV2:
    return CgroupV2(
        root,
        is_cgroup2=lambda _: True,
        mountinfo=lambda: mountinfo,
        cgroup_of=membership.get,
    )


@pytest.mark.parametrize("mountinfo", [PLAIN, BIND])
def test_a_member_of_the_target_or_below_it_is_a_member(mountinfo: str) -> None:
    root = Path("/sys/fs/cgroup/agentcore-sandboxes")
    port = _port(
        root,
        mountinfo,
        {
            1: f"/agentcore-sandboxes/{TARGET}",
            2: f"/agentcore-sandboxes/{TARGET}/{CID}",  # a child (A1: Docker under the parent)
            3: f"/agentcore-sandboxes/{TARGET}-x",  # a sibling sharing the prefix
            4: "/agentcore-sandboxes",  # the root itself
            5: "/system.slice/docker.service",  # unrelated
            6: f"/../agentcore-sandboxes/{TARGET}",  # outside the reader's namespace
            7: None,  # gone
        },
    )
    assert port.contains(TARGET, 1) is True
    assert port.contains(TARGET, 2) is True
    assert port.contains(TARGET, 3) is False
    assert port.contains(TARGET, 4) is False
    assert port.contains(TARGET, 5) is False
    assert port.contains(TARGET, 6) is False
    assert port.contains(TARGET, 7) is None
    assert port.contains(TARGET, 8) is None  # unknown pid: gone


@pytest.mark.parametrize(
    "mountinfo",
    [
        "",  # no mountinfo
        "22 1 0:21 / /sys rw - sysfs sysfs rw\n",  # no cgroup2 mount
        "garbage\n",  # malformed
    ],
)
def test_when_the_location_cannot_be_established_it_is_not_a_member(mountinfo: str) -> None:
    port = _port(Path("/sys/fs/cgroup/agentcore-sandboxes"), mountinfo, {1: f"/x/{TARGET}"})
    assert port.contains(TARGET, 1) is False


def test_the_old_mount_point_only_computation_would_have_refused_the_bind_mount() -> None:
    """Documents the suspected cause: mount point + kernel path doubles the subtree."""
    found = f"/agentcore-sandboxes/{TARGET}"
    old = "/sys/fs/cgroup/agentcore-sandboxes" + found
    assert old != f"/sys/fs/cgroup/agentcore-sandboxes/{TARGET}"
    port = _port(Path("/sys/fs/cgroup/agentcore-sandboxes"), BIND, {1: found})
    assert port.contains(TARGET, 1) is True


# ---------------------------------------------------------------- real processes (pid pinning)


def test_a_live_process_is_read_and_a_finished_one_is_gone() -> None:
    proc = subprocess.Popen(["sleep", "30"])
    try:
        text = read_pinned(proc.pid, lambda: Path(f"/proc/{proc.pid}/cgroup").read_text())
        assert text is not None
        assert text.strip()
    finally:
        proc.kill()
        proc.wait(timeout=10)
    assert read_pinned(proc.pid, lambda: "stale") is None


def test_a_pid_that_dies_between_the_pin_and_the_read_is_gone_not_a_member() -> None:
    proc = subprocess.Popen(["sleep", "30"])

    def read_after_the_process_died() -> str:
        proc.kill()
        proc.wait(timeout=10)  # the pid may now be reused by anything
        return f"0::/agentcore-sandboxes/{TARGET}\n"  # what a reused pid could show

    assert read_pinned(proc.pid, read_after_the_process_died) is None
