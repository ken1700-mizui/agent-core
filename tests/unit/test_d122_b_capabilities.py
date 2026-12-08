"""D122 (P119 #5): cgroup.kill one step further up (B).

P119 found (B ``433b323``; its probe ``p119_f4_probe.py``): D119 F4 made a
``stat`` of ``cgroup.kill`` that fails "unknown" (PF-02 None, UNCONFIRMED),
but a delegated directory that cannot be opened -- itself or a directory on
the way, ``EACCES``, ``EPERM``, ``EIO`` -- was still read as "no cgroup.kill"
(``EACCES``: ``cgroup_kill`` False) or raised out of ``pf02`` (``EPERM``,
``EIO``). Since D122 only a missing delegated directory is "absent"; one
that cannot be reached is unknown: PF-02 is not discovered. The other
readers of ``_open_beneath`` get no fact (None), never an exception.

FAKE roots only.
"""

from __future__ import annotations

import errno
import importlib
import os
from pathlib import Path
from typing import Any

import pytest

from support import e6_capabilities as cap

m19 = importlib.import_module("test_d119_capabilities")
PID, DELEGATED = m19.PID, m19.DELEGATED


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    m19._proc(root)
    m19._cgroup(root)
    return root


def _refusing(monkeypatch: pytest.MonkeyPatch, name: str, code: int) -> None:
    real_open = os.open

    def refusing(path: Any, *args: Any, **kwargs: Any) -> Any:
        if str(path) == name:
            raise OSError(code, os.strerror(code))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", refusing)


@pytest.mark.parametrize("name", [DELEGATED, "cgroup"])
@pytest.mark.parametrize("code", [errno.EACCES, errno.EPERM, errno.EIO])
def test_p119_5_a_delegated_directory_that_cannot_be_reached_is_unconfirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int, name: str
) -> None:
    """The delegated directory itself, or its parent ``cgroup``, cannot be
    opened: PF-02 is None (before D122: ``cgroup_kill`` False for EACCES,
    an ``OSError`` out of ``pf02`` for EPERM and EIO)."""
    root = _root(tmp_path)
    _refusing(monkeypatch, name, code)
    assert cap.pf02(root, DELEGATED, pid=PID) is None
    assert "PF-02" not in cap.discover(
        root, delegated=DELEGATED, unit_show="", docker_info_json="{}", profile="p", pid=PID
    )


def test_p119_5_a_parent_without_any_permission(tmp_path: Path) -> None:
    """The real mode-000 parent of the delegated directory: unknown for UID
    1000 (refused); UID 0 is never refused, so it sees the file."""
    root = _root(tmp_path)
    parent = root / "sys" / "fs" / "cgroup"
    parent.chmod(0o000)
    try:
        found = cap.pf02(root, DELEGATED, pid=PID)
    finally:
        parent.chmod(0o755)
    if os.geteuid() == 0:
        assert found is not None
        assert found["cgroup_kill"] is True
    else:
        assert found is None


def test_p119_5_a_missing_delegated_directory_is_still_absent(tmp_path: Path) -> None:
    root = tmp_path / "root"
    m19._proc(root)
    (root / "sys" / "fs" / "cgroup").mkdir(parents=True)
    found = cap.pf02(root, DELEGATED, pid=PID)
    assert found is not None
    assert found["cgroup_kill"] is False
    assert found["delegated_owner"] is None


@pytest.mark.parametrize("code", [errno.EPERM, errno.EIO])
def test_p119_5_another_reader_gets_no_fact_never_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    """``EPERM`` and ``EIO`` on the way to a fact are no fact (None) for
    every reader of ``_open_beneath`` (before D122: the ``OSError`` was
    raised)."""
    root = _root(tmp_path)
    (root / "proc" / "sys" / "kernel").mkdir(parents=True)
    (root / "proc" / "sys" / "kernel" / "osrelease").write_text("6.8.0\n")
    _refusing(monkeypatch, "kernel", code)
    assert cap._open_beneath(root, "proc/sys/kernel/osrelease", directory=False) is None
    assert cap.pf01(root) is None


@pytest.mark.parametrize("code", [errno.EACCES, errno.EPERM, errno.EIO])
def test_p119_5_a_root_that_cannot_be_opened_is_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    """The fake root itself cannot be opened: unknown, never absent
    (``cgroup.kill`` None, not False)."""
    root = _root(tmp_path)
    _refusing(monkeypatch, str(root), code)
    assert cap._reach(root, f"sys/fs/cgroup/{DELEGATED}", directory=True) == (None, False)
    assert cap._kill_file(root, DELEGATED) == (None, None)
