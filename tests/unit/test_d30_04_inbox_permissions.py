"""D30-04 (MEDIUM, D31): P1's input bundle in the S-R04 inbox is 0640 whatever
the process umask is, so P2 (the approved group) can read it.

Found by the independent review (D30): ``os.open(..., 0o640)`` is masked by
the umask; under umask 0077 the bundle was 0600 and P2 could not read it.

Rules (``adapters/sandbox_inbox.py``): the inbox is a real directory (not a
link), owned by the writing user and writable by nobody else; the bundle is
created next to it by its directory descriptor (O_EXCL, O_NOFOLLOW), gets the
inbox's group and mode 0640 on its descriptor (``fchown``/``fchmod``), and is
checked (a regular file, one link, the writer's, 0640) before any byte is
written; file and directory are synced. The process umask is never changed.
Any refusal leaves no bundle behind. Never world-readable or world-writable.

The real hand-over between two OS users (P1 writes, P2 reads) needs separate
users: that is checked on a conforming host only (not here).
"""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from agent_core.adapters.sandbox_inbox import InboxRefusedError, write_bundle
from agent_core.types.sandbox_io import BundleFile, InputBundle

BUNDLE = InputBundle(files=(BundleFile.of("a.txt", b"input for the sandbox\n"),))


@contextmanager
def _umask(mask: int) -> Iterator[None]:
    old = os.umask(mask)
    try:
        yield
    finally:
        os.umask(old)


def _inbox(tmp_path: Path, mode: int = 0o750) -> Path:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    inbox.chmod(mode)
    return inbox


@pytest.mark.parametrize("mask", [0o077, 0o022, 0o000])
def test_the_bundle_is_0640_whatever_the_umask(tmp_path: Path, mask: int) -> None:
    inbox = _inbox(tmp_path)
    with _umask(mask):
        path = write_bundle(inbox, BUNDLE)
        assert os.umask(mask) == mask  # the process umask was left as it was
    info = path.lstat()
    assert stat.S_IMODE(info.st_mode) == 0o640
    assert info.st_mode & (stat.S_IROTH | stat.S_IWOTH | stat.S_IWGRP) == 0
    assert info.st_gid == inbox.stat().st_gid  # the inbox's (approved) group
    assert info.st_uid == os.geteuid()
    assert info.st_nlink == 1
    assert path.read_bytes() == BUNDLE.model_dump_json().encode()


@pytest.mark.parametrize("mode", [0o777, 0o770, 0o757, 0o1777])
def test_an_inbox_others_can_write_is_refused(tmp_path: Path, mode: int) -> None:
    inbox = _inbox(tmp_path, mode)
    with pytest.raises(InboxRefusedError, match="writable"):
        write_bundle(inbox, BUNDLE)
    assert list(inbox.iterdir()) == []


def test_an_inbox_behind_a_link_is_refused(tmp_path: Path) -> None:
    real = _inbox(tmp_path)
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(InboxRefusedError):
        write_bundle(link, BUNDLE)
    assert list(real.iterdir()) == []


@pytest.mark.privileged(reason="only root can give the inbox another owner")
def test_an_inbox_owned_by_another_user_is_refused(tmp_path: Path) -> None:
    inbox = _inbox(tmp_path)
    os.chown(inbox, 65534, -1)  # nobody
    with pytest.raises(InboxRefusedError, match="owned"):
        write_bundle(inbox, BUNDLE)


def test_an_inbox_of_another_group_than_the_approved_one_is_refused(tmp_path: Path) -> None:
    inbox = _inbox(tmp_path)
    with pytest.raises(InboxRefusedError, match="group"):
        write_bundle(inbox, BUNDLE, group=inbox.stat().st_gid + 1)
    path = write_bundle(inbox, BUNDLE, group=inbox.stat().st_gid)
    assert path.lstat().st_gid == inbox.stat().st_gid


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo", "file"])
def test_anything_already_at_the_bundle_name_is_never_written_through(
    tmp_path: Path, kind: str
) -> None:
    inbox = _inbox(tmp_path)
    name = inbox / (BUNDLE.bundle_ref().split(":", 1)[1] + ".json")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_bytes(b"not the bundle")
    if kind == "symlink":
        name.symlink_to(elsewhere)
    elif kind == "hardlink":
        os.link(elsewhere, name)
    elif kind == "fifo":
        os.mkfifo(name)
    else:
        name.write_bytes(b"an earlier bundle")
    with pytest.raises(FileExistsError):
        write_bundle(inbox, BUNDLE)
    assert elsewhere.read_bytes() == b"not the bundle"
