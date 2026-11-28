"""P2's side of S-R04: the input bundle's check before it reaches a sandbox,
and the output files read back from a finished sandbox.

Output channel (D21): a sandbox declares a file by a line on its standard
output, ``AGENTCORE-OUT <relative path> <base64 content>``. The container's
log is capped by the log driver (1 MiB, the approved daemon settings), so no
writable mount is needed; every other line is ignored. The files are checked
(path, size, count, digest) and treated as untrusted (D4).
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from pydantic import ValidationError

from agent_core.types.sandbox_io import (
    DEFAULT_LIMITS,
    InputBundle,
    IoLimits,
    OutputFile,
    check_limits,
)


class BundleRefusedError(ValueError):
    pass


def read_bundle(
    path: Path, workspace_ref: str, *, limits: IoLimits = DEFAULT_LIMITS
) -> InputBundle:
    """A regular file (no link), within the size limit, whose bundle reference is
    the approved ``workspace_ref`` and whose every file matches its digest."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as exc:
        raise BundleRefusedError("UNREADABLE") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise BundleRefusedError("NOT_A_REGULAR_FILE")
        if info.st_size > 2 * limits.max_total_bytes + 4_096 * limits.max_files:
            raise BundleRefusedError("TOO_LARGE")
        data = os.read(fd, info.st_size + 1)
    finally:
        os.close(fd)
    try:
        bundle = InputBundle.model_validate_json(data)
        check_limits(bundle.files, limits)
    except (ValidationError, ValueError) as exc:
        raise BundleRefusedError("INVALID") from exc
    if bundle.bundle_ref() != workspace_ref:
        raise BundleRefusedError("INPUT_MISMATCH")
    return bundle


OUTPUT_PREFIX = b"AGENTCORE-OUT "


def outputs_from_log(data: bytes, *, limits: IoLimits = DEFAULT_LIMITS) -> tuple[OutputFile, ...]:
    """The declared output files, or ValueError for any malformed or
    over-limit declaration (nothing is taken from a log that fails)."""
    import base64
    import binascii
    import hashlib

    files = []
    for line in data.splitlines():
        if not line.startswith(OUTPUT_PREFIX):
            continue
        parts = line[len(OUTPUT_PREFIX) :].split(b" ")
        if len(parts) != 2:
            raise ValueError("MALFORMED_OUTPUT_LINE")
        try:
            path = parts[0].decode("utf-8")
            content = base64.b64decode(parts[1], validate=True)
        except (UnicodeDecodeError, binascii.Error) as exc:
            raise ValueError("MALFORMED_OUTPUT_LINE") from exc
        files.append(
            OutputFile(
                path=path,
                content_b64=base64.b64encode(content).decode(),
                digest="sha256:" + hashlib.sha256(content).hexdigest(),
            )
        )
    found = tuple(sorted(files, key=lambda f: f.path))
    check_limits(found, limits)
    return found
