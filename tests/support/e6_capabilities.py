"""Weekend W4 (provisional): capability discovery -- the preflight facts
(``e6_evidence.PREFLIGHT``) that can be read from files, parsed from text.

Every function reads under an explicit ``root`` (a fake tree in the tests;
the E-6 VM's ``/`` only once its qualification is approved) or parses text
an adapter returned (``systemctl show``, ``docker info``). Nothing here runs
a command. A discovery is NOT a qualification: the facts go to
``judge_qualification`` with their provenance, under an approved spec.

Not discoverable from files (they need adapters or measurements):
PF-06 .. PF-15 -- left out, so ``judge_preflight`` says UNCONFIRMED.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from support.e6_evidence import REQUIRED_UNIT_SETTINGS

TRACEPOINTS = (
    "cgroup:cgroup_rmdir",
    "cgroup:cgroup_attach_task",
    "sched:sched_process_fork",
    "sched:sched_process_exit",
    "signal:signal_generate",
)
NOT_DISCOVERABLE = tuple(f"PF-{n:02d}" for n in range(6, 16))


def _read(root: Path, relative: str) -> str | None:
    path = root / relative
    if path.is_symlink() or not path.is_file():
        return None  # a fact is read from a plain file only
    try:
        return path.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeDecodeError):
        return None


def os_release(root: Path) -> dict[str, str]:
    text = _read(root, "etc/os-release") or ""
    found = {}
    for line in text.splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            found[key.strip()] = value.strip().strip('"')
    return found


def mounts(root: Path) -> list[tuple[str, str]]:
    """(mount point, filesystem type) of ``proc/self/mountinfo``."""
    found = []
    for line in (_read(root, "proc/self/mountinfo") or "").splitlines():
        left, sep, right = line.partition(" - ")
        parts, rest = left.split(), right.split()
        if sep and len(parts) >= 5 and rest:
            found.append((parts[4], rest[0]))
    return found


def pf01(root: Path) -> dict[str, Any] | None:
    release = (_read(root, "proc/sys/kernel/osrelease") or "").strip()
    events = _read(root, "sys/kernel/tracing/available_events")
    if not release or events is None:
        return None
    have = {e.strip() for e in events.splitlines() if e.strip()}
    return {"release": release, "tracepoints": sorted(t for t in TRACEPOINTS if t in have)}


def pf02(root: Path, delegated: str) -> dict[str, Any] | None:
    found = mounts(root)
    if not found:
        return None
    at_cgroup = [fs for point, fs in found if point == "/sys/fs/cgroup"]
    return {
        "cgroup_fs": at_cgroup[0] if len(at_cgroup) == 1 else "unknown",
        "cgroup_kill": (root / "sys/fs/cgroup" / delegated / "cgroup.kill").is_file(),
        "v1_mounts": sorted(point for point, fs in found if fs == "cgroup"),
    }


def pf03(unit_show: str) -> dict[str, Any] | None:
    """From ``systemctl show <unit>`` text (``Key=Value`` lines)."""
    shown = dict(line.split("=", 1) for line in unit_show.splitlines() if "=" in line)
    if not shown:
        return None
    return {
        "unit_settings": {k: shown.get(k) for k in REQUIRED_UNIT_SETTINGS},
        "invocation_id": shown.get("InvocationID", ""),
    }


def pf04(root: Path, profile: str) -> dict[str, Any] | None:
    enabled = _read(root, "sys/module/apparmor/parameters/enabled")
    profiles = _read(root, "sys/kernel/security/apparmor/profiles")
    if enabled is None or profiles is None:
        return None
    mode = None
    for line in profiles.splitlines():
        name, _, rest = line.rpartition(" (")
        if name == profile:
            mode = rest.rstrip(")")
    return {
        "apparmor_mode": mode if enabled.strip() == "Y" else "disabled",
        "profile": profile if mode is not None else "",
    }


def pf05(docker_info_json: str) -> dict[str, Any] | None:
    """From ``docker info --format '{{json .}}'``."""
    try:
        info = json.loads(docker_info_json)
    except ValueError:
        return None
    if not isinstance(info, dict):
        return None
    options = info.get("SecurityOptions")
    return {
        "docker_version": str(info.get("ServerVersion") or ""),
        "security_options": [str(o) for o in options] if isinstance(options, list) else [],
        "cgroup_driver": str(info.get("CgroupDriver") or ""),
    }


def environment_facts(root: Path) -> dict[str, Any]:
    """The facts D65's environment requirements name beside the PF items."""
    release = os_release(root)
    return {
        "os_id": release.get("ID"),
        "os_version": release.get("VERSION_ID"),
        "pid1": (_read(root, "proc/1/comm") or "").strip() or None,
    }


def discover(
    root: Path, *, delegated: str, unit_show: str, docker_info_json: str, profile: str
) -> dict[str, Any]:
    """The PF facts that files and adapter text can show; an item whose
    facts cannot be read is left out (UNCONFIRMED, never guessed)."""
    found = {
        "PF-01": pf01(root),
        "PF-02": pf02(root, delegated),
        "PF-03": pf03(unit_show),
        "PF-04": pf04(root, profile),
        "PF-05": pf05(docker_info_json),
    }
    return {k: v for k, v in found.items() if v is not None}
