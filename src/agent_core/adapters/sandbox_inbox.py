"""P1's side of the input hand-over to P2 (S-R04, D21): the checked bundle is
written once, named by its reference, in the inbox P2 reads (P1 writes, the
agentcore-ipc group reads). P2 checks it again before staging it read-only.

D30-04 (D31): the bundle's mode is 0640 whatever the process umask is. The
inbox is opened without following a link and must be a directory owned by the
writer that nobody else can write (no group or other write bit), and of the
approved group when one is named. The bundle is created by the inbox's
descriptor (O_EXCL, O_NOFOLLOW: nothing already there -- a link, a hard link,
a special file, an earlier bundle -- is ever written through), given the
inbox's group and mode 0640 on its own descriptor, and checked (a regular
file, one link, the writer's, 0640, that group) before any byte is written.
File and directory are synced. The umask is never changed. A refusal or a
failure after the creation removes the bundle it created.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from agent_core.types.errors import AgentCoreError
from agent_core.types.sandbox_io import InputBundle

BUNDLE_MODE = 0o640


class InboxRefusedError(AgentCoreError):
    code = "INBOX_REFUSED"


def _check_inbox(dfd: int, group: int | None) -> os.stat_result:
    info = os.fstat(dfd)
    if not stat.S_ISDIR(info.st_mode):
        raise InboxRefusedError("the inbox is not a directory")
    if info.st_uid != os.geteuid():
        raise InboxRefusedError("the inbox is not owned by the writer")
    if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise InboxRefusedError("the inbox is writable by others than its owner")
    if group is not None and info.st_gid != group:
        raise InboxRefusedError("the inbox is not of the approved group")
    return info


def write_bundle(inbox: Path, bundle: InputBundle, *, group: int | None = None) -> Path:
    name = bundle.bundle_ref().split(":", 1)[1] + ".json"
    data = bundle.model_dump_json().encode()
    try:
        dfd = os.open(inbox, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise InboxRefusedError(f"the inbox cannot be opened: {type(exc).__name__}") from exc
    try:
        directory = _check_inbox(dfd, group)
        fd = os.open(
            name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
            BUNDLE_MODE,
            dir_fd=dfd,
        )
        try:
            try:
                if os.fstat(fd).st_gid != directory.st_gid:
                    os.fchown(fd, -1, directory.st_gid)
                os.fchmod(fd, BUNDLE_MODE)  # explicit: the umask may have masked it
                info = os.fstat(fd)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1
                    or info.st_uid != os.geteuid()
                    or info.st_gid != directory.st_gid
                    or stat.S_IMODE(info.st_mode) != BUNDLE_MODE
                ):
                    raise InboxRefusedError("the bundle file is not as created")
                if os.write(fd, data) != len(data):
                    raise OSError("a partial bundle write")
                os.fsync(fd)
            finally:
                os.close(fd)
        except BaseException:
            os.unlink(name, dir_fd=dfd)  # the file this call created: nothing partial is left
            raise
        os.fsync(dfd)
    finally:
        os.close(dfd)
    return inbox / name
