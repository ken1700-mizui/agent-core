"""Weekend W4 (provisional): capability discovery -- the preflight facts
(``e6_evidence.PREFLIGHT``) that can be read from files, parsed from text.

Every function reads under an explicit ``root`` (a fake tree in the tests;
the E-6 VM's ``/`` only once its qualification is approved) or parses text
an adapter returned (``systemctl show``, ``docker info``). Nothing here runs
a command. A discovery is NOT a qualification: the facts go to
``judge_qualification`` with their provenance, under an approved spec.

Not discoverable from files (they need adapters or measurements):
PF-08 .. PF-15 -- left out, so ``judge_preflight`` says UNCONFIRMED.

D121 (W-C6 judge, W61 2.7 and 5; W53-W60): the facts the judge reads now.
PF-01 also saves each required tracepoint's print format (``formats``, from
``events/<system>/<event>/format``; D117 9 judgment 2: the collection and
the replay read the windows with them, ``e6_tracefs.formats_of``). PF-05
also shows the ``docker-default`` AppArmor profile line and
``/etc/docker/daemon.json`` (W53, W55). PF-06 (item 14's temporary
container: its image ID from ``docker image inspect --format '{{.Id}}'``
text, W59-W60, and its cgroup under the delegated parent) and PF-07 (the
approved accounts, their groups, the docker, agentcore-ipc and DS groups,
the Docker socket, the authority's store and key with their extended-ACL
fact, the DS's effective capabilities; W53-W60) are read when the caller
gives the adapter inputs and the APPROVED expectation
(``e6_evidence.PreflightExpected``); never guessed from defaults. A fact
that cannot be read leaves its item out (UNCONFIRMED); a fact shown absent
(no ``daemon.json``, no ``docker-default`` line, a missing account or group)
is left out of the item, which the judge then FAILS.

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

from support.e6_evidence import REQUIRED_UNIT_SETTINGS, PreflightExpected
from support.e6_tracefs import print_fmt

TRACEPOINTS = (
    "cgroup:cgroup_rmdir",
    "cgroup:cgroup_attach_task",
    "sched:sched_process_fork",
    "sched:sched_process_exit",
    "signal:signal_generate",
)
NOT_DISCOVERABLE = tuple(f"PF-{n:02d}" for n in range(8, 16))
# D121: given their adapter inputs (and, for PF-07, the approved expectation)
NEEDS_ADAPTERS = ("PF-06", "PF-07")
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


_ABSENT = (errno.ENOENT, errno.ELOOP, errno.ENOTDIR)


def _reach(root: Path, relative: str, *, directory: bool) -> tuple[int | None, bool]:
    """(an fd of ``root/relative`` reached without following any link below
    ``root``, whether the answer is known). ``(None, True)``: it is not there
    (missing, a link on the way, not contained or not plain). D122 (P119
    #5): ``(None, False)``: it could not be reached -- the root or a
    directory on the way cannot be opened (``EACCES``, ``EPERM``, ``EIO``,
    any other ``OSError``): unknown, never taken for absent."""
    path = contained(relative)
    if path is None:
        return None, True
    try:
        fd = os.open(root, _DIR)
    except OSError:
        return None, False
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
        return None, exc.errno in _ABSENT
    finally:
        os.close(fd)
    return last, True


def _open_beneath(root: Path, relative: str, *, directory: bool) -> int | None:
    """An fd of ``root/relative`` reached without following any link below
    ``root``; None when it is not there, not contained or not plain, or (D122,
    P119 #5: any ``OSError``, ``EPERM`` and ``EIO`` too, never raised) when it
    cannot be reached -- every reader then has no fact (UNCONFIRMED)."""
    return _reach(root, relative, directory=directory)[0]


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
    return {
        "release": release,
        "tracepoints": sorted(t for t in TRACEPOINTS if t in have),
        "formats": formats(root),
    }


def formats(root: Path) -> dict[str, str]:
    """D121 (D117 9 judgment 2): the print format of each required
    tracepoint, from its ``format`` file; an event whose format cannot be
    read or used is left out (its windows are then unusable: UNCONFIRMED)."""
    found: dict[str, str] = {}
    for event in TRACEPOINTS:
        system, _, name = event.partition(":")
        text = _read(root, f"sys/kernel/tracing/events/{system}/{name}/format")
        fmt = None if text is None else print_fmt(text)
        if fmt is not None:
            found[event] = fmt
    return found


def _kill_file(root: Path, delegated: str) -> tuple[bool | None, int | None]:
    """D117 (T18-F5; W51 4.2 item 3): (``cgroup.kill`` is a regular file with
    the owner-write bit, the delegated directory's owner). The file is never
    opened (kernfs refuses a read-only open of the write-only file): it is
    examined with ``stat(follow_symlinks=False)`` from the directory's
    descriptor, reached without following any link. D119 (P117 F4): a
    missing file is False; a file that cannot be examined (``EACCES`` -- a
    directory without search permission --, any other ``OSError``) is None:
    unknown, never taken for present or absent. D122 (P119 #5): the same
    one step up: a delegated directory that cannot be reached (not missing:
    ``EACCES``, ``EPERM``, ``EIO`` on the way) is None too; only a missing
    one is False."""
    fd, known = _reach(root, f"sys/fs/cgroup/{delegated}", directory=True)
    if fd is None:
        return (False if known else None), None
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


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError("a key is given twice")
    return dict(pairs)


ABSENT = "absent"  # an entry shown absent (lstat: no such entry)


def _examine(root: Path, relative: str) -> tuple[os.stat_result, bool | None] | str | None:
    """D121: ``root/relative`` examined with ``lstat`` from its directory
    (reached without following any link), never opened: (its status, its
    extended-ACL fact), ``ABSENT``, or None when it cannot be examined. The
    ACL fact (W56) is whether a POSIX ACL beyond the mode is stored
    (``system.posix_acl_access``, or ``system.posix_acl_default`` on a
    directory); None when the extended attributes cannot be listed."""
    path = contained(relative)
    if path is None:
        return None
    parent = "/".join(path.parts[:-1])
    fd = _open_beneath(root, parent, directory=True) if parent else _open_root(root)
    if fd is None:
        return None
    try:
        try:
            st = os.stat(path.parts[-1], dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return ABSENT
        except OSError:
            return None
        try:
            names = _xattr_names(f"/proc/self/fd/{fd}/{path.parts[-1]}")
        except OSError:
            return st, None
    finally:
        os.close(fd)
    return st, "system.posix_acl_access" in names or "system.posix_acl_default" in names


def _open_root(root: Path) -> int | None:
    try:
        return os.open(root, _DIR)
    except OSError:
        return None


def _xattr_names(path: str) -> list[str]:
    """The extended attribute names of ``path``'s last component (not
    followed). A seam for the tests (a fake root cannot carry an ACL)."""
    return os.listxattr(path, follow_symlinks=False)


def _entry(
    root: Path, path: str, *, with_path: bool, socket: bool = False
) -> dict[str, Any] | None:
    """An entry's owner, group and four-digit mode (W55), with its ACL fact
    when it is known (W56: a missing fact is UNCONFIRMED in the judge). A
    link is never a fact; ``socket``: it must be a socket."""
    if not path.startswith("/"):
        return None
    seen = _examine(root, path[1:])
    if seen is None or isinstance(seen, str):
        return None
    st, acl = seen
    if stat.S_ISLNK(st.st_mode) or (socket and not stat.S_ISSOCK(st.st_mode)):
        return None
    entry: dict[str, Any] = {"uid": st.st_uid, "gid": st.st_gid,
                             "mode": f"{stat.S_IMODE(st.st_mode):04o}"}  # fmt: skip
    if with_path:
        entry = {"path": path, "is_dir": stat.S_ISDIR(st.st_mode), **entry}
    if acl is not None:
        entry["extended_acl"] = acl
    return entry


def pf05(docker_info_json: str, root: Path | None = None) -> dict[str, Any] | None:
    """From ``docker info --format '{{json .}}'``; with ``root`` (D121, W53
    and W55) also the ``docker-default`` line of the AppArmor profiles and
    ``/etc/docker/daemon.json``. Unreadable: the item is left out; shown
    absent or not JSON: the fact is left out (the judge FAILS it)."""
    if len(docker_info_json.encode("utf-8", "surrogatepass")) > MAX_TEXT_BYTES:
        return None
    try:
        info = json.loads(docker_info_json)
    except ValueError:
        return None
    if not isinstance(info, dict):
        return None
    options = info.get("SecurityOptions")
    found: dict[str, Any] = {
        "docker_version": str(info.get("ServerVersion") or ""),
        "security_options": [str(o) for o in options] if isinstance(options, list) else [],
        "cgroup_driver": str(info.get("CgroupDriver") or ""),
    }
    if root is None:
        return found
    profiles = _read(root, "sys/kernel/security/apparmor/profiles")
    if profiles is None:
        return None
    lines = [ln for ln in profiles.splitlines() if ln.rpartition(" (")[0] == "docker-default"]
    if len(lines) > 1:
        return None  # contradictory
    if lines:
        found["docker_default_profile"] = lines[0]
    text = _read(root, DAEMON_JSON)
    if text is None:
        if _examine(root, DAEMON_JSON) != ABSENT:
            return None  # there, but not readable as a regular file: unknown
        return found
    try:
        daemon = json.loads(text, object_pairs_hook=_no_duplicates)
    except ValueError:
        return found  # not JSON (or a key twice): not the approved file
    found["daemon_json"] = daemon
    return found


DAEMON_JSON = "etc/docker/daemon.json"
# D122 (D122-1 decision 6): the socket's path stays ``/run/docker.sock``;
# it is examined with ``lstat`` from its directory's descriptor, never through
# a link (``/var/run`` is usually a link to ``/run``: never followed).
DOCKER_SOCKET = "/run/docker.sock"
DOCKER_GROUP = "docker"
IPC_GROUP = "agentcore-ipc"  # A tools/e5/setup_host.sh 79-86
# D122 (D122-1 decision 5): the DS group by its explicit name in the approved
# layout (E5_E6_EXECUTION_PLAN 269, A tools/e5/setup_host.sh 79-84, W53 PL4),
# never guessed from the DS account's name (D121 took
# ``expected.users["ds"]``). Compared in the preflight: absent, or not the
# DS account's own group, the fact is left out and the judge FAILS PF-07.
DS_GROUP = "agentcore-ds"


def pf06(
    root: Path, delegated: str, *, image_inspect: str, container_pid: int | None
) -> dict[str, Any] | None:
    """D121 (W59-W60, W51 item 14): ``image_inspect`` is the text of
    ``docker image inspect --format '{{.Id}}'`` on the approved digest (no
    line: the work image is absent, ``image_id`` None -- the judge's
    UNCONFIRMED). With the image shown, the temporary container's cgroup
    (``proc/<container_pid>/cgroup``) under the delegated parent and the
    parent's owner; not readable: the item is left out."""
    if len(image_inspect.encode("utf-8", "surrogatepass")) > MAX_TEXT_BYTES:
        return None
    lines = image_inspect.splitlines()
    if not lines:
        return {"image_id": None}
    if len(lines) != 1 or contained(delegated) is None:
        return None
    pid = _pid(container_pid) if container_pid is not None else None
    if pid is None:
        return None
    text = _read(root, f"proc/{pid}/cgroup")
    unified = [ln[3:] for ln in (text or "").splitlines() if ln.startswith("0::")]
    if len(unified) != 1:
        return None
    fd = _open_beneath(root, f"sys/fs/cgroup/{delegated}", directory=True)
    if fd is None:
        return None
    try:
        owner = os.fstat(fd).st_uid
    finally:
        os.close(fd)
    return {
        "image_id": lines[0],
        "container_cgroup_under_parent": unified[0].startswith(f"/{delegated}/"),
        "parent_owner_uid": owner,
    }


def _table(root: Path, relative: str, width: int) -> dict[str, list[str]] | None:
    """``etc/passwd`` or ``etc/group``: name -> its fields; None when it
    cannot be read, a line has another width or a name is given twice."""
    text = _read(root, relative)
    if text is None:
        return None
    rows = [ln.split(":") for ln in text.splitlines() if ln and not ln.startswith("#")]
    if any(len(r) != width for r in rows):
        return None
    table = {r[0]: r for r in rows}
    return table if len(table) == len(rows) else None


def _number(value: str) -> int | None:
    return int(value) if re.fullmatch(r"[0-9]{1,10}", value, re.ASCII) else None


def _cap_eff(root: Path, pid: int | None) -> str | None:
    found = _pid(pid) if pid is not None else None
    text = None if found is None else _read(root, f"proc/{found}/status")
    values = [ln.split(":", 1)[1].strip() for ln in (text or "").splitlines()
              if ln.startswith("CapEff:")]  # fmt: skip
    return values[0] if len(values) == 1 else None


def pf07(root: Path, expected: PreflightExpected, *, ds_pid: int | None) -> dict[str, Any] | None:
    """D121 (W53-W60): the APPROVED accounts (``expected.users``) with their
    UIDs and every group they are in (primary first), the docker,
    agentcore-ipc and DS (``DS_GROUP``, D122: by its explicit name, and only
    when it is the DS account's own group) group IDs, the Docker
    socket and the authority's store and key (owner, group, mode, ACL fact)
    at the APPROVED paths, and the DS's effective capabilities. An approved
    account or group that does not exist is left out of the facts (the
    judge FAILS); anything that cannot be read leaves the item out."""
    passwd, group = _table(root, "etc/passwd", 7), _table(root, "etc/group", 4)
    cap_eff = _cap_eff(root, ds_pid)
    socket = _entry(root, DOCKER_SOCKET, with_path=False, socket=True)
    if passwd is None or group is None or cap_eff is None or socket is None:
        return None
    users: dict[str, Any] = {}
    groups: dict[str, Any] = {}
    for role, name in sorted(expected.users.items()):
        row = passwd.get(name)
        if row is None:
            continue
        uid, gid = _number(row[2]), _number(row[3])
        members = [(_number(g[2]), g[3].split(",")) for g in group.values()]
        if uid is None or gid is None or any(n is None for n, _ in members):
            return None
        extra = sorted({n for n, names in members if n is not None and name in names} - {gid})
        users[role] = {"name": name, "uid": uid}
        groups[role] = {"primary": gid, "gids": [gid, *extra]}
    found: dict[str, Any] = {
        "users": users,
        "groups": groups,
        "ds_cap_eff": cap_eff,
        "docker_socket": socket,
    }
    for key, gname in (
        ("docker_group_gid", DOCKER_GROUP),
        ("ipc_group_gid", IPC_GROUP),
        ("ds_group_gid", DS_GROUP),
    ):
        row = group.get(gname)
        if row is not None:
            number = _number(row[2])
            if number is None:
                return None
            found[key] = number
    if "ds_group_gid" in found and found["ds_group_gid"] != groups.get("ds", {}).get("primary"):
        del found["ds_group_gid"]  # D122 (decision 5): not the DS account's own group
    stores: dict[str, Any] = {}
    for what, path in (
        ("authority_store", expected.authority_store_path),
        ("anchor_key", expected.anchor_key_path),
    ):
        entry = _entry(root, path, with_path=True)
        if entry is None:
            return None
        stores[what] = entry
    found["protected_stores"] = stores
    return found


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
    expected: PreflightExpected | None = None,
    image_inspect: str | None = None,
    container_pid: int | None = None,
    ds_pid: int | None = None,
) -> dict[str, Any]:
    """The PF facts that files and adapter text can show; an item whose
    facts cannot be read is left out (UNCONFIRMED, never guessed). D121:
    PF-06 only with ``image_inspect`` (item 14's adapter text), PF-07 only
    with the APPROVED ``expected``."""
    found = {
        "PF-01": pf01(root),
        "PF-02": pf02(root, delegated, pid=pid),
        "PF-03": pf03(unit_show),
        "PF-04": pf04(root, profile),
        "PF-05": pf05(docker_info_json, root),
        "PF-06": None
        if image_inspect is None
        else pf06(root, delegated, image_inspect=image_inspect, container_pid=container_pid),
        "PF-07": None if expected is None else pf07(root, expected, ds_pid=ds_pid),
    }
    return {k: v for k, v in found.items() if v is not None}
