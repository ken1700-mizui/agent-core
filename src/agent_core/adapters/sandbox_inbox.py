"""P1's side of the input hand-over to P2 (S-R04, D21): the checked bundle is
written once, named by its reference, in the inbox P2 reads (P1 writes, the
agentcore-ipc group reads). P2 checks it again before staging it read-only."""

from __future__ import annotations

import os
from pathlib import Path

from agent_core.types.sandbox_io import InputBundle


def write_bundle(inbox: Path, bundle: InputBundle) -> Path:
    path = inbox / (bundle.bundle_ref().split(":", 1)[1] + ".json")
    data = bundle.model_dump_json().encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o640)
    try:
        if os.write(fd, data) != len(data):
            raise OSError("a partial bundle write")
        os.fsync(fd)
    finally:
        os.close(fd)
    dfd = os.open(inbox, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
    return path
