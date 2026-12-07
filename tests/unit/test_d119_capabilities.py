"""D119 (P117 F4; F5: the survivors W01, W04 of the capability discovery).

- F4: with the delegated directory readable but not searchable (``r--``, UID
  1000), ``stat(cgroup.kill)`` raises ``PermissionError``, which escaped
  ``pf02``. Since D119 a ``cgroup.kill`` that cannot be examined is unknown:
  PF-02 is not discovered (UNCONFIRMED, the closed side), never taken for
  present or absent. The same holds for ``etc/os-release`` in an ``etc``
  that cannot be searched (no OS facts).
- W01: the one link followed is ``etc/os-release`` -> ``usr/lib/os-release``
  exactly; another ``.../os-release`` inside the root is not followed.
- W04: ``cgroup.kill`` needs the OWNER-write bit; a group- or other-write bit
  alone is not it.

FAKE roots only.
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
DELEGATED = "agentcore.slice"


def _proc(root: Path) -> None:
    d = root / "proc" / str(PID)
    (d / "ns").mkdir(parents=True)
    (d / "mountinfo").write_text(MOUNTINFO)
    (root / "proc" / "1" / "ns").mkdir(parents=True)
    (d / "ns" / "mnt").symlink_to(NS)
    (root / "proc" / "1" / "ns" / "mnt").symlink_to(NS)


def _cgroup(root: Path, *, mode: int = 0o200) -> Path:
    d = root / "sys" / "fs" / "cgroup" / DELEGATED
    d.mkdir(parents=True)
    kill = d / "cgroup.kill"
    kill.write_text("")
    kill.chmod(mode)
    return d


# --------------------------------------------------------------- F4


@pytest.mark.parametrize("code", [errno.EACCES, errno.EPERM, errno.EIO])
def test_f4_a_kill_file_that_cannot_be_examined_is_unconfirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    root = tmp_path / "root"
    _proc(root)
    _cgroup(root)
    real_stat = os.stat

    def refusing(path: Any, *args: Any, **kwargs: Any) -> Any:
        if str(path) == "cgroup.kill":
            raise OSError(code, os.strerror(code))  # PermissionError for EACCES/EPERM
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", refusing)
    assert cap.pf02(root, DELEGATED, pid=PID) is None  # before D119: PermissionError
    assert "PF-02" not in cap.discover(
        root, delegated=DELEGATED, unit_show="", docker_info_json="{}", profile="p", pid=PID
    )


def test_f4_a_delegated_directory_without_search_permission(tmp_path: Path) -> None:
    """The real ``r--`` directory: unknown for UID 1000 (refused); UID 0 is
    never refused, so it sees the file."""
    root = tmp_path / "root"
    _proc(root)
    d = _cgroup(root)
    d.chmod(0o444)
    try:
        found = cap.pf02(root, DELEGATED, pid=PID)
    finally:
        d.chmod(0o755)
    if os.geteuid() == 0:
        assert found is not None
        assert found["cgroup_kill"] is True
    else:
        assert found is None


def test_f4_a_missing_kill_file_is_still_absent(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _proc(root)
    d = _cgroup(root)
    (d / "cgroup.kill").unlink()
    found = cap.pf02(root, DELEGATED, pid=PID)
    assert found is not None
    assert found["cgroup_kill"] is False


@pytest.mark.parametrize("code", [errno.EACCES, errno.EIO])
def test_f4_an_os_release_that_cannot_be_examined_is_no_fact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "os-release").write_text(RELEASE)
    real_stat = os.stat

    def refusing(path: Any, *args: Any, **kwargs: Any) -> Any:
        if str(path) == "os-release":
            raise OSError(code, os.strerror(code))
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", refusing)
    assert cap.os_release(root) == {}
    assert cap.os_release_source(root) is None


# --------------------------------------------------------------- W01


@pytest.mark.parametrize(
    "target", ["../usr/share/os-release", "../usr/lib/x/os-release", "../os-release", "os-release"]
)
def test_w01_only_usr_lib_os_release_is_followed(tmp_path: Path, target: str) -> None:
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    for where in ("usr/share", "usr/lib/x", "."):
        (root / where).mkdir(parents=True, exist_ok=True)
        (root / where / "os-release").write_text('ID=evil\nVERSION_ID="9"\n')
    (root / "usr" / "lib" / "os-release").write_text(RELEASE)
    (root / "etc" / "os-release").symlink_to(target)
    assert cap.os_release(root) == {}
    assert cap.os_release_source(root) is None


# --------------------------------------------------------------- W04


@pytest.mark.parametrize(
    ("mode", "found"), [(0o020, False), (0o002, False), (0o022, False), (0o200, True)]
)
def test_w04_only_the_owner_write_bit_makes_the_kill_file(
    tmp_path: Path, mode: int, found: bool
) -> None:
    root = tmp_path / "root"
    _proc(root)
    _cgroup(root, mode=mode)
    facts = cap.pf02(root, DELEGATED, pid=PID)
    assert facts is not None
    assert facts["cgroup_kill"] is found
