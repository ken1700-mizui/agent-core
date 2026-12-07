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

D117 (C02 T18-F5; W51 4.2): on a real system ``/etc/os-release`` and
``/proc/self`` are links, so nothing could be discovered from the real ``/``,
and ``cgroup.kill`` (mode 0200) was opened read-only (kernfs refuses). The
no-link rule is kept; the links that may be followed are named:
``etc/os-release`` -> ``usr/lib/os-release`` once (relative, lexically inside
``root``; recorded by ``os_release_source``; a missing ``etc/os-release``
reads ``usr/lib/os-release``); ``proc/<pid>`` (default ``os.getpid()``)
replaces ``proc/self``, and PF-02 needs the ``ns/mnt`` link of ``<pid>`` to
equal that of ``1``; ``cgroup.kill`` is examined with
``stat(follow_symlinks=False)`` from its directory, never opened, and must be
a regular file with the owner-write bit (the delegated directory's owner is
recorded). Reads go to EOF, bounded.
"""

from __future__ import annotations

import errno
import json
import os
import posixpath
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
        # D117 (W51 4.2 item 4): to EOF, bounded (a read may return a part)
        parts: list[bytes] = []
        size = 0
        while size <= MAX_FACT_BYTES:
            chunk = os.read(fd, MAX_FACT_BYTES + 1 - size)
            if not chunk:
                break
            parts.append(chunk)
            size += len(chunk)
        data = b"".join(parts)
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


OS_RELEASE = "etc/os-release"
OS_RELEASE_FALLBACK = "usr/lib/os-release"  # os-release(5); the one link followed


def _os_release(root: Path) -> tuple[str | None, dict[str, str | None] | None]:
    """D117 (T18-F5; W51 4.2 item 1): the os-release text and where it was
    read: ``etc/os-release`` when regular; its link followed ONCE when the
    link is relative, lexically inside ``root`` and resolves to
    ``usr/lib/os-release`` (opened again without following any link);
    ``usr/lib/os-release`` when ``etc/os-release`` is missing. Anything else
    (``etc`` itself a link, another link, a special file): (None, None)."""
    etc = _open_beneath(root, "etc", directory=True)
    if etc is None:
        return None, None
    try:
        try:
            st = os.stat("os-release", dir_fd=etc, follow_symlinks=False)
        except FileNotFoundError:
            st = None
        link = None
        if st is not None and stat.S_ISLNK(st.st_mode):
            link = os.readlink("os-release", dir_fd=etc)
    except OSError:
        return None, None  # D119 (P117 F4): refused (EACCES), unknown: no fact
    finally:
        os.close(etc)
    if st is None:
        text, resolved, path = _read(root, OS_RELEASE_FALLBACK), OS_RELEASE_FALLBACK, None
    elif stat.S_ISREG(st.st_mode):
        text, resolved, path = _read(root, OS_RELEASE), OS_RELEASE, OS_RELEASE
    elif link is not None:
        target = posixpath.normpath(posixpath.join("etc", link))
        if target != OS_RELEASE_FALLBACK:  # an absolute link never normalizes to it
            return None, None  # absolute, outside, another name or a second link
        text, resolved, path = _read(root, target), target, OS_RELEASE
    else:
        return None, None
    if text is None:
        return None, None
    return text, {"path": path or resolved, "link": link, "resolved": resolved}


def os_release_source(root: Path) -> dict[str, str | None] | None:
    """D117: where ``os_release`` read its facts (the path, the link's
    content, the resolved path), or None when nothing was read."""
    return _os_release(root)[1]


def os_release(root: Path) -> dict[str, str]:
    text = _os_release(root)[0] or ""
    found = {}
    for line in text.splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            found[key.strip()] = value.strip().strip('"')
    return found


def _pid(pid: int | None) -> int | None:
    """D117 (W51 4.2 item 2): the process whose ``proc/<pid>`` is read
    (default: this one); a positive int, never a bool."""
    value = os.getpid() if pid is None else pid
    return value if type(value) is int and value > 0 else None


def _ns_link(root: Path, pid: int) -> str | None:
    """The ``proc/<pid>/ns/mnt`` link's value (None unless it is a link)."""
    fd = _open_beneath(root, f"proc/{pid}/ns", directory=True)
    if fd is None:
        return None
    try:
        if not stat.S_ISLNK(os.stat("mnt", dir_fd=fd, follow_symlinks=False).st_mode):
            return None
        return os.readlink("mnt", dir_fd=fd)
    except (FileNotFoundError, PermissionError):
        return None  # missing, or refused by the kernel (ptrace mode): no fact
    finally:
        os.close(fd)


def mount_namespace_matches(root: Path, *, pid: int | None = None) -> bool:
    """D117 (W51 4.2 item 2): the discovery is in PID 1's mount namespace
    (both ``ns/mnt`` link values read and equal); False otherwise."""
    who = _pid(pid)
    if who is None:
        return False
    mine, init = _ns_link(root, who), _ns_link(root, 1)
    return mine is not None and mine == init


def mounts(root: Path, *, pid: int | None = None) -> list[tuple[str, str]]:
    """(mount point, filesystem type) of ``proc/<pid>/mountinfo`` (D117:
    never ``proc/self``, a link on a real system)."""
    who = _pid(pid)
    if who is None:
        return []
    found = []
    for line in (_read(root, f"proc/{who}/mountinfo") or "").splitlines():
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


def _kill_file(root: Path, delegated: str) -> tuple[bool | None, int | None]:
    """D117 (T18-F5; W51 4.2 item 3): (``cgroup.kill`` is a regular file with
    the owner-write bit, the delegated directory's owner). The file is never
    opened (kernfs refuses a read-only open of the write-only file): it is
    examined with ``stat(follow_symlinks=False)`` from the directory's
    descriptor, reached without following any link. D119 (P117 F4): a
    missing file is False; a file that cannot be examined (``EACCES`` -- a
    directory without search permission --, any other ``OSError``) is None:
    unknown, never taken for present or absent."""
    fd = _open_beneath(root, f"sys/fs/cgroup/{delegated}", directory=True)
    if fd is None:
        return False, None
    try:
        owner = os.fstat(fd).st_uid
        try:
            st = os.stat("cgroup.kill", dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return False, owner
        except OSError:
            return None, owner
    finally:
        os.close(fd)
    return stat.S_ISREG(st.st_mode) and bool(st.st_mode & stat.S_IWUSR), owner


def pf02(root: Path, delegated: str, *, pid: int | None = None) -> dict[str, Any] | None:
    if contained(delegated) is None:
        return None  # D66-09: the delegated path itself must be contained
    if not mount_namespace_matches(root, pid=pid):
        return None  # D117: another (or an unknown) mount namespace: UNCONFIRMED
    found = mounts(root, pid=pid)
    if not found:
        return None
    at_cgroup = [fs for point, fs in found if point == "/sys/fs/cgroup"]
    kill, owner = _kill_file(root, delegated)
    if kill is None:
        return None  # D119 (P117 F4): cgroup.kill cannot be examined: UNCONFIRMED
    return {
        "cgroup_fs": at_cgroup[0] if len(at_cgroup) == 1 else "unknown",
        "cgroup_kill": kill,
        "v1_mounts": sorted(point for point, fs in found if fs == "cgroup"),
        "delegated_owner": owner,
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
    root: Path,
    *,
    delegated: str,
    unit_show: str,
    docker_info_json: str,
    profile: str,
    pid: int | None = None,
) -> dict[str, Any]:
    """The PF facts that files and adapter text can show; an item whose
    facts cannot be read is left out (UNCONFIRMED, never guessed)."""
    found = {
        "PF-01": pf01(root),
        "PF-02": pf02(root, delegated, pid=pid),
        "PF-03": pf03(unit_show),
        "PF-04": pf04(root, profile),
        "PF-05": pf05(docker_info_json),
    }
    return {k: v for k, v in found.items() if v is not None}
