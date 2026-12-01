"""Weekend W4 (provisional): capability discovery -- the preflight facts
(``e6_evidence.PREFLIGHT``) that can be read from files, parsed from text.

Every function reads under an explicit ``root`` (a fake tree in the tests;
the E-6 VM's ``/`` only once its qualification is approved) or parses text
an adapter returned (``systemctl show``, ``docker info``). Nothing here runs
a command. A discovery is NOT a qualification: the facts go to
``judge_qualification`` with their provenance, under an approved spec.

Not discoverable from files (they need adapters or measurements):
PF-06 .. PF-15 -- left out, so ``judge_preflight`` says UNCONFIRMED.

D67 (D66-09): a fact is read only from a regular file CONTAINED in ``root``:
every component under ``root`` is opened without following links (an
ancestor link such as ``root/etc`` -> elsewhere is refused), the file is
opened non-blocking and read only when regular, the read is bounded and
strictly UTF-8. The delegated cgroup path must be a plain relative path.
Adapter text with a key given twice is contradictory: no fact.
"""

from __future__ import annotations

import errno
import json
import os
import re
import stat
from pathlib import Path, PurePosixPath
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
MAX_FACT_BYTES = 1 << 20
MAX_TEXT_BYTES = 1 << 20
_PART = re.compile(r"[A-Za-z0-9@][A-Za-z0-9@._:+-]{0,254}")
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def contained(relative: str) -> PurePosixPath | None:
    """A plain relative path (no absolute, empty, ``.`` or ``..`` part)."""
    path = PurePosixPath(relative)
    if path.is_absolute() or str(path) != relative or not path.parts:
        return None
    if not all(_PART.fullmatch(part) for part in path.parts):
        return None
    return path


def _open_beneath(root: Path, relative: str, *, directory: bool) -> int | None:
    """An fd of ``root/relative`` reached without following any link below
    ``root``; None when it is not there, not contained or not plain."""
    path = contained(relative)
    if path is None:
        return None
    try:
        fd = os.open(root, _DIR)
    except OSError:
        return None
    try:
        for part in path.parts[:-1]:
            nxt = os.open(part, _DIR, dir_fd=fd)
            os.close(fd)
            fd = nxt
        last = os.open(
            path.parts[-1],
            (_DIR if directory else os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC),
            dir_fd=fd,
        )
    except OSError as exc:
        if exc.errno not in (errno.ENOENT, errno.ELOOP, errno.ENOTDIR, errno.EACCES):
            raise
        return None
    finally:
        os.close(fd)
    return last


def _read(root: Path, relative: str) -> str | None:
    """A fact from a regular file contained in ``root`` (None otherwise)."""
    fd = _open_beneath(root, relative, directory=False)
    if fd is None:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None  # a special file is never read
        data = os.read(fd, MAX_FACT_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > MAX_FACT_BYTES:
        return None
    try:
        return data.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None


def _is_regular(root: Path, relative: str) -> bool:
    fd = _open_beneath(root, relative, directory=False)
    if fd is None:
        return False
    try:
        return stat.S_ISREG(os.fstat(fd).st_mode)
    finally:
        os.close(fd)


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
    if contained(delegated) is None:
        return None  # D66-09: the delegated path itself must be contained
    found = mounts(root)
    if not found:
        return None
    at_cgroup = [fs for point, fs in found if point == "/sys/fs/cgroup"]
    return {
        "cgroup_fs": at_cgroup[0] if len(at_cgroup) == 1 else "unknown",
        "cgroup_kill": _is_regular(root, f"sys/fs/cgroup/{delegated}/cgroup.kill"),
        "v1_mounts": sorted(point for point, fs in found if fs == "cgroup"),
    }


def pf03(unit_show: str) -> dict[str, Any] | None:
    """From ``systemctl show <unit>`` text (``Key=Value`` lines)."""
    if len(unit_show.encode("utf-8", "surrogatepass")) > MAX_TEXT_BYTES:
        return None
    pairs = [line.split("=", 1) for line in unit_show.splitlines() if "=" in line]
    shown = dict(pairs)
    if not shown or len(shown) != len(pairs):
        return None  # empty, or a key given twice: contradictory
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
    if len(docker_info_json.encode("utf-8", "surrogatepass")) > MAX_TEXT_BYTES:
        return None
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
