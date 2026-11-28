"""P2's staging area for sandbox inputs (S-R04; D22): removal and sweep.

Every staged input is a directory ``in-<key>`` directly inside the staging
area. Removal never follows a link (``shutil.rmtree`` uses the fd-based walk on
Linux and refuses a link at the top). A removal that fails raises
``StagingCleanupError``: the caller does not report the run as reaped and may
retry; nothing is swallowed.
"""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

PREFIX = "in-"


class StagingCleanupError(OSError):
    pass


def _owned_entry(staging: Path, path: Path) -> bool:
    return path.parent == staging and path.name.startswith(PREFIX) and "/" not in path.name


def remove(staging: Path, path: Path) -> None:
    """Remove one staged input (absent is fine)."""
    if not _owned_entry(staging, path):
        raise StagingCleanupError(f"not a staged input of this area: {path.name}")
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise StagingCleanupError(f"cannot inspect {path.name}: {exc}") from exc
    try:
        if stat.S_ISDIR(info.st_mode):
            if not shutil.rmtree.avoids_symlink_attacks:
                raise StagingCleanupError("no safe recursive removal on this platform")
            shutil.rmtree(path)
        else:
            path.unlink()  # a link or a file where a directory was expected
    except StagingCleanupError:
        raise
    except OSError as exc:
        raise StagingCleanupError(f"cannot remove {path.name}: {exc}") from exc


def sweep(staging: Path, keep: set[str]) -> list[str]:
    """After P2's restart: remove every staged input not named in ``keep``
    (left by a run whose container is gone). Returns the names removed."""
    removed = []
    for entry in sorted(os.scandir(staging), key=lambda e: e.name):
        if entry.name.startswith(PREFIX) and entry.name not in keep:
            remove(staging, staging / entry.name)
            removed.append(entry.name)
    return removed
