"""E-5 (D21): whether this host is a conforming environment for the ``e5``
tests. Every condition is checked from the kernel and the system, never
assumed; the ``e5`` tests run only when all hold AND ``AGENTCORE_E5=1`` is set
(an explicit opt-in, so they never run by accident). Otherwise they are
deselected and reported as E5_NOT_RUN with the reasons: never counted as passed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


def _cgroup2() -> bool:
    try:
        done = subprocess.run(
            ["stat", "-fc", "%T", "/sys/fs/cgroup"], capture_output=True, text=True, check=False
        )
    except OSError:
        return False
    return done.stdout.strip() == "cgroup2fs"


def _systemd_pid1() -> bool:
    try:
        return Path("/proc/1/comm").read_text().strip() == "systemd"
    except OSError:
        return False


def _mac_enforcing() -> str | None:
    """'apparmor' or 'selinux' when a MAC is loaded and enforcing, else None."""
    if Path("/sys/kernel/security/apparmor/profiles").exists():
        try:
            enabled = Path("/sys/module/apparmor/parameters/enabled").read_text().strip()
        except OSError:
            enabled = ""
        if enabled == "Y":
            return "apparmor"
    try:
        if Path("/sys/fs/selinux/enforce").read_text().strip() == "1":
            return "selinux"
    except OSError:
        pass
    return None


def problems() -> list[str]:
    found = []
    if os.environ.get("AGENTCORE_E5") != "1":
        found.append("AGENTCORE_E5=1 is not set (E-5 runs only when approved)")
    if not _cgroup2():
        found.append("not cgroup v2")
    if not _systemd_pid1():
        found.append("systemd is not PID 1")
    if _mac_enforcing() is None:
        found.append("no enforcing AppArmor or SELinux")
    if shutil.which("docker") is None:
        found.append("no docker")
    return found


def mac() -> str | None:
    return _mac_enforcing()
