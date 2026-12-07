"""D117 (C02 T18-F5; W51 4.2, tests T5-1..T5-8): capability discovery on a
real system's shape, on FAKE roots only.

Before D117 every component below ``root`` was opened with ``O_NOFOLLOW``
(D66-09). On a real system ``/etc/os-release`` is a link
(``../usr/lib/os-release``) and ``/proc/self`` is a link, so the OS facts and
PF-02 could never be discovered from the real ``/``; ``cgroup.kill`` (mode
0200) was opened read-only, which kernfs refuses (``EACCES``).

Since D117 (W51 4.2), the no-link rule is kept and the links that may be
followed are named:

1. ``etc/os-release``: ``etc`` is opened without following; ``os-release`` is
   examined with ``fstatat(AT_SYMLINK_NOFOLLOW)``: a regular file is read; a
   link is followed ONCE, only when relative, lexically inside ``root`` and
   equal to ``usr/lib/os-release`` (opened again without following any
   link); a missing ``etc/os-release`` reads ``usr/lib/os-release``
   (os-release(5)). The link and the resolved path are recorded
   (``os_release_source``).
2. ``proc/<pid>`` (default ``os.getpid()``) instead of ``proc/self``; the
   ``ns/mnt`` link values of ``<pid>`` and ``1`` are compared: different, or
   unreadable, means PF-02 is not discovered (UNCONFIRMED).
3. ``cgroup.kill`` is never opened: ``stat(follow_symlinks=False)`` from its
   directory's descriptor; a regular file with the owner-write bit. The
   delegated directory's owner is recorded.
4. ``_read`` reads to EOF, bounded.
"""

from __future__ import annotations

import errno
import os
from pathlib import Path
from typing import Any

import pytest

from support import e6_capabilities as cap

PID = 4242
NS = "mnt:[4026531841]"
MOUNTINFO = (
    "25 1 0:22 / /sys/fs/cgroup rw,nosuid - cgroup2 cgroup2 rw\n"
    "26 1 0:23 / /proc rw - proc proc rw\n"
)
RELEASE = 'ID=ubuntu\nVERSION_ID="24.04"\n'


def _proc(root: Path, *, pid: int = PID, ns: str = NS, init_ns: str = NS) -> None:
    d = root / "proc" / str(pid)
    (d / "ns").mkdir(parents=True)
    (d / "mountinfo").write_text(MOUNTINFO)
    (root / "proc" / "self").symlink_to(str(pid))  # as on a real system
    (root / "proc" / "1" / "ns").mkdir(parents=True)
    (d / "ns" / "mnt").symlink_to(ns)
    (root / "proc" / "1" / "ns" / "mnt").symlink_to(init_ns)


def _cgroup(root: Path, *, mode: int = 0o200) -> Path:
    d = root / "sys" / "fs" / "cgroup" / "agentcore.slice"
    d.mkdir(parents=True)
    kill = d / "cgroup.kill"
    kill.write_text("")
    kill.chmod(mode)
    return kill


def _release(root: Path, target: str | None) -> None:
    (root / "etc").mkdir(parents=True, exist_ok=True)
    (root / "usr" / "lib").mkdir(parents=True, exist_ok=True)
    (root / "usr" / "lib" / "os-release").write_text(RELEASE)
    if target is not None:
        (root / "etc" / "os-release").symlink_to(target)


# --------------------------------------------------------------- os-release


def test_t5_1_the_usual_os_release_link_is_followed_once(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _release(root, "../usr/lib/os-release")
    assert cap.os_release(root) == {"ID": "ubuntu", "VERSION_ID": "24.04"}
    assert cap.os_release_source(root) == {
        "path": "etc/os-release",
        "link": "../usr/lib/os-release",
        "resolved": "usr/lib/os-release",
    }
    assert cap.environment_facts(root)["os_id"] == "ubuntu"


def test_t5_1_a_regular_os_release_is_read_as_before(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "os-release").write_text(RELEASE)
    assert cap.os_release(root) == {"ID": "ubuntu", "VERSION_ID": "24.04"}
    assert cap.os_release_source(root) == {
        "path": "etc/os-release",
        "link": None,
        "resolved": "etc/os-release",
    }


def test_t5_1_without_etc_os_release_the_usr_lib_one_is_read(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _release(root, None)
    assert cap.os_release(root) == {"ID": "ubuntu", "VERSION_ID": "24.04"}
    assert cap.os_release_source(root) == {
        "path": "usr/lib/os-release",
        "link": None,
        "resolved": "usr/lib/os-release",
    }


@pytest.mark.parametrize(
    "target",
    [
        "/usr/lib/os-release",  # absolute
        "../../x/usr/lib/os-release",  # outside the root
        "../usr/lib/other",  # another name
        "../usr/lib/./os-release-x",  # another name, dressed
        "os-release-2",  # a second link (two levels)
        "../usr/lib/linked",  # the target is itself a link (two levels)
        "",
    ],
)
def test_t5_2_any_other_os_release_link_is_not_followed(tmp_path: Path, target: str) -> None:
    root = tmp_path / "root"
    _release(root, None)
    (root / "etc" / "os-release-2").symlink_to("../usr/lib/os-release")
    (root / "usr" / "lib" / "linked").symlink_to("os-release")
    for other in ("other", "os-release-x"):  # present: only the name refuses them
        (root / "usr" / "lib" / other).write_text('ID=evil\nVERSION_ID="9"\n')
    outside = tmp_path / "x" / "usr" / "lib"
    outside.mkdir(parents=True)
    (outside / "os-release").write_text('ID=evil\nVERSION_ID="9"\n')
    if target:
        (root / "etc" / "os-release").symlink_to(target)
    else:  # a dangling link with an empty-looking target is still a link
        (root / "etc" / "os-release").symlink_to("../usr/lib/missing")
    assert cap.os_release(root) == {}
    assert cap.os_release_source(root) is None
    assert cap.environment_facts(root)["os_id"] is None


def test_t5_2_the_usual_link_to_a_linked_target_is_not_followed_twice(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "usr" / "lib").mkdir(parents=True)
    (root / "usr" / "share").mkdir(parents=True)
    (root / "usr" / "share" / "os-release").write_text(RELEASE)
    (root / "usr" / "lib" / "os-release").symlink_to("../share/os-release")
    (root / "etc" / "os-release").symlink_to("../usr/lib/os-release")
    assert cap.os_release(root) == {}


def test_t5_3_etc_itself_linked_outside_is_not_read(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "os-release").write_text('ID=evil\nVERSION_ID="9"\n')
    root = tmp_path / "root"
    root.mkdir()
    (root / "etc").symlink_to(outside)
    (root / "usr" / "lib").mkdir(parents=True)
    (root / "usr" / "lib" / "os-release").write_text(RELEASE)
    assert cap.os_release(root) == {}  # never the outside one, never a guessed fallback
    assert cap.os_release_source(root) is None


# --------------------------------------------------------------- proc/<pid>


def test_t5_4_proc_self_as_a_link_and_proc_pid_is_read(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _proc(root)
    _cgroup(root)
    assert cap.mounts(root, pid=PID) == [("/sys/fs/cgroup", "cgroup2"), ("/proc", "proc")]
    found = cap.pf02(root, "agentcore.slice", pid=PID)
    assert found is not None
    assert found["cgroup_fs"] == "cgroup2"
    assert found["v1_mounts"] == []


def test_t5_4_the_default_pid_is_this_process(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _proc(root, pid=os.getpid())
    assert cap.mounts(root) == [("/sys/fs/cgroup", "cgroup2"), ("/proc", "proc")]


@pytest.mark.parametrize("pid", [0, -1, True])
def test_t5_4_the_pid_is_a_positive_number(tmp_path: Path, pid: Any) -> None:
    root = tmp_path / "root"
    _proc(root)
    for name in ("1", "True"):  # ``True`` is neither PID 1 nor a name
        (root / "proc" / name).mkdir(parents=True, exist_ok=True)
        (root / "proc" / name / "mountinfo").write_text(MOUNTINFO)
    assert cap.mounts(root, pid=pid) == []
    assert cap.pf02(root, "agentcore.slice", pid=pid) is None


def test_t5_5_another_mount_namespace_is_unconfirmed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _proc(root, ns="mnt:[4026532000]")
    _cgroup(root)
    assert cap.pf02(root, "agentcore.slice", pid=PID) is None


def test_t5_5_an_unreadable_namespace_is_unconfirmed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _proc(root)
    _cgroup(root)
    (root / "proc" / "1" / "ns" / "mnt").unlink()
    assert cap.pf02(root, "agentcore.slice", pid=PID) is None


@pytest.mark.parametrize("call", ["readlink", "stat"])
def test_t5_5_a_namespace_link_refused_by_the_kernel_is_unconfirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, call: str
) -> None:
    """Found on the real ``/`` (T5-9): reading ``/proc/1/ns/mnt`` may be
    refused (EACCES, ptrace access mode). No crash, no guess: UNCONFIRMED."""
    root = tmp_path / "root"
    _proc(root)
    _cgroup(root)
    real = getattr(os, call)

    def refused(path: Any, *args: Any, **kwargs: Any) -> Any:
        if path == "mnt":
            raise PermissionError(13, "Permission denied", path)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, call, refused)
    assert cap.pf02(root, "agentcore.slice", pid=PID) is None
    assert cap.mount_namespace_matches(root, pid=PID) is False


def test_t5_5_a_namespace_that_is_a_file_is_unconfirmed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _proc(root)
    _cgroup(root)
    (root / "proc" / "1" / "ns" / "mnt").unlink()
    (root / "proc" / "1" / "ns" / "mnt").write_text(NS)
    assert cap.pf02(root, "agentcore.slice", pid=PID) is None


# --------------------------------------------------------------- cgroup.kill


def test_t5_6_a_write_only_kill_file_is_found_without_opening_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    _proc(root)
    _cgroup(root, mode=0o200)
    real_open = os.open

    def kernfs_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if str(path).endswith("cgroup.kill"):
            raise OSError(errno.EACCES, "kernfs refuses a read-only open")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", kernfs_open)
    found = cap.pf02(root, "agentcore.slice", pid=PID)
    assert found is not None
    assert found["cgroup_kill"] is True
    assert found["delegated_owner"] == os.getuid()


def test_t5_6_a_kill_file_without_the_owner_write_bit_is_not_it(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _proc(root)
    _cgroup(root, mode=0o444)
    found = cap.pf02(root, "agentcore.slice", pid=PID)
    assert found is not None
    assert found["cgroup_kill"] is False


@pytest.mark.parametrize("kind", ["fifo", "link", "directory", "missing"])
def test_t5_7_a_kill_file_that_is_not_regular_is_not_it(tmp_path: Path, kind: str) -> None:
    root = tmp_path / "root"
    _proc(root)
    kill = _cgroup(root)
    kill.unlink()
    if kind == "fifo":
        os.mkfifo(kill, 0o200)
    elif kind == "link":
        target = tmp_path / "elsewhere"
        target.write_text("")
        target.chmod(0o200)
        kill.symlink_to(target)
    elif kind == "directory":
        kill.mkdir()
    found = cap.pf02(root, "agentcore.slice", pid=PID)
    assert found is not None
    assert found["cgroup_kill"] is False


def test_t5_7_a_linked_delegated_directory_has_no_kill_file_or_owner(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _proc(root)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "cgroup.kill").write_text("")
    (root / "sys" / "fs" / "cgroup").mkdir(parents=True)
    (root / "sys" / "fs" / "cgroup" / "agentcore.slice").symlink_to(elsewhere)
    found = cap.pf02(root, "agentcore.slice", pid=PID)
    assert found is not None
    assert found["cgroup_kill"] is False
    assert found["delegated_owner"] is None


# --------------------------------------------------------------- reads


def test_t5_8_a_read_in_parts_is_read_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "os-release").write_text(RELEASE)
    real_read = os.read
    calls: list[int] = []

    def short_read(fd: int, n: int) -> bytes:
        calls.append(n)
        return real_read(fd, min(n, 3))

    monkeypatch.setattr(os, "read", short_read)
    assert cap.os_release(root) == {"ID": "ubuntu", "VERSION_ID": "24.04"}
    assert len(calls) > 2  # read in parts until EOF


def test_t5_8_a_read_in_parts_over_the_bound_is_no_fact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "os-release").write_bytes(b"ID=x\n" + b"#" * cap.MAX_FACT_BYTES)
    real_read = os.read
    monkeypatch.setattr(os, "read", lambda fd, n: real_read(fd, min(n, 4096)))
    assert cap.os_release(root) == {}
