"""D117 (C02 T18-F6; W51 3.2 item 1): the checks ``prepare_vm.sh`` runs before
it prepares anything -- PROVISIONAL, NOT VERIFIED on a real VM.

usage:
  prepare_check.py config CONFIG.json HOST_RECORD.json
  prepare_check.py host CONFIG.json HOST_RECORD.json VIRTUALIZATION

``config`` (before the plan, a dry run too): the configuration passes
``e6_environment.require_real`` (no ``<...>`` text, no zero bound, every
field in its shape), and the host record is exactly in shape and names the
configuration's ``environment_id``. The host record is the operator's build
record, written OUTSIDE the VM (W50 BC-1): the SHA-256 of the VM's
``/etc/machine-id`` and ``/sys/class/dmi/id/product_uuid`` as ``sha256sum``
prints them (of the files' exact bytes), and where it was recorded.

``host`` (``--apply`` only, the first guard after root): the SHA-256 of the
two files on this host equal the record's, ``VIRTUALIZATION`` (the output of
``systemd-detect-virt --vm``) names a virtual machine, and
``AGENTCORE_E6_PREPARE_APPROVAL`` equals the configuration's
``evidence.approval_ref``. Every mismatch is reported; any refuses the whole
preparation. A file that is missing, a link, not regular or oversized is
refused (never guessed).

D119 (P117 F3, F6): the script asks ``systemd-detect-virt --vm`` (without
``--vm``, inside a container it names the container, e.g. ``docker``), and a
container's name is refused here as well (``CONTAINERS``, systemd-detect-virt(1)):
never taken for a virtual machine. An identity file is opened non-blocking
(a FIFO never blocks the check) and read only when it is regular.

The values themselves never leave the host: only their SHA-256 are compared.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

if __package__ in (None, ""):  # run as a script: the support package beside the tests
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))

from support import e6_environment as env

APPROVAL_VAR = "AGENTCORE_E6_PREPARE_APPROVAL"
IDENTITY_FILES = {
    "machine_id": "etc/machine-id",
    "product_uuid": "sys/class/dmi/id/product_uuid",
}
LABELS = {"machine_id": "machine-id", "product_uuid": "product_uuid"}
MAX_IDENTITY_BYTES = 4096
HOST_RECORD_KEYS = frozenset({"environment_id", "machine_id", "product_uuid", "source"})
_HEX64 = re.compile(r"[0-9a-f]{64}")
_VIRT = re.compile(r"[a-z][a-z0-9_-]{0,63}")
# D119 (P117 F3): the container names systemd-detect-virt(1) prints; never a VM
CONTAINERS = frozenset(
    {
        "openvz", "lxc", "lxc-libvirt", "systemd-nspawn", "docker", "podman", "rkt",
        "wsl", "proot", "pouch", "container-other",
    }
)  # fmt: skip


class PrepareRefusedError(Exception):
    pass


def load_host_record(record: Any, environment_id: str) -> dict[str, str]:
    """The operator's host record, exactly in shape, for ``environment_id``."""
    if not isinstance(record, Mapping) or set(record) != HOST_RECORD_KEYS:
        raise PrepareRefusedError(f"the host record is not exactly {sorted(HOST_RECORD_KEYS)}")
    for key in ("machine_id", "product_uuid"):
        value = record[key]
        if not (isinstance(value, str) and _HEX64.fullmatch(value)):
            raise PrepareRefusedError(f"the host record's {key} is not a lower-case SHA-256")
    source = record["source"]
    if env.check_field("source", "text", source, real=True) is not None:
        raise PrepareRefusedError("the host record's source is not a plain text")
    if record["environment_id"] != environment_id:
        raise PrepareRefusedError(
            f"the host record is for {record['environment_id']!r}, not {environment_id!r}"
        )
    return {key: str(record[key]) for key in sorted(HOST_RECORD_KEYS)}


def check_config(doc: Any, record: Any) -> tuple[dict[str, Any], dict[str, str]]:
    """``require_real`` on the configuration, then the host record bound to
    its ``environment_id`` (``EnvironmentConfigError`` / ``PrepareRefusedError``)."""
    if not isinstance(doc, Mapping):
        raise PrepareRefusedError("the configuration is not a JSON object")
    loaded = env.require_real(doc)
    return loaded, load_host_record(record, loaded["environment_id"])


def _digest(root: Path, relative: str) -> str:
    """The SHA-256 of a regular file's exact bytes, reached without
    following any link (O_NOFOLLOW on every component), bounded."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        parts = relative.split("/")
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            # D119 (P117 F6): the file non-blocking (a FIFO never blocks the
            # open); it is read only once ``fstat`` shows it regular (below)
            kind = os.O_NONBLOCK if last else os.O_DIRECTORY
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | kind
            try:
                nxt = os.open(part, flags, dir_fd=fd)
            except OSError as exc:
                raise PrepareRefusedError(f"/{relative} cannot be read ({exc.strerror})") from exc
            os.close(fd)
            fd = nxt
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise PrepareRefusedError(f"/{relative} is not a regular file")
        data = b""
        while len(data) <= MAX_IDENTITY_BYTES:
            chunk = os.read(fd, MAX_IDENTITY_BYTES + 1 - len(data))
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    if len(data) > MAX_IDENTITY_BYTES:
        raise PrepareRefusedError(f"/{relative} is larger than {MAX_IDENTITY_BYTES} bytes")
    return hashlib.sha256(data).hexdigest()


def observe_host(root: Path, virtualization: str) -> dict[str, str]:
    """This host's identity facts: the two digests and the virtualization."""
    found = {key: _digest(root, relative) for key, relative in IDENTITY_FILES.items()}
    found["virtualization"] = virtualization.strip()
    return found


def check_host(
    loaded: Mapping[str, Any],
    record: Mapping[str, str],
    observed: Mapping[str, str],
    *,
    approval: str | None,
) -> list[str]:
    """Every reason this host is not the approved environment (empty: it is)."""
    env_id = loaded["environment_id"]
    reasons = [
        f"the {LABELS[key]} is not the one recorded for {env_id}"
        for key in ("machine_id", "product_uuid")
        if observed.get(key) != record[key]
    ]
    virt = observed.get("virtualization", "")
    if not _VIRT.fullmatch(virt) or virt == "none" or virt in CONTAINERS:
        reasons.append(f"not a virtual machine (systemd-detect-virt --vm: {virt!r})")
    if approval != loaded["evidence"]["approval_ref"]:
        reasons.append("the approval reference is not the configuration's evidence.approval_ref")
    return reasons


def _load_json(path: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PrepareRefusedError(
            f"{path} is not a readable JSON file ({type(exc).__name__})"
        ) from exc


def main(
    argv: Sequence[str],
    *,
    root: Path = Path("/"),
    environ: Mapping[str, str] | None = None,
) -> tuple[int, str]:
    """(exit status, message): 0 and "" when every check holds, 1 and the
    refusal otherwise, 2 for a wrong usage."""
    mode = argv[0] if argv else ""
    if not ((mode == "config" and len(argv) == 3) or (mode == "host" and len(argv) == 4)):
        return 2, "usage: prepare_check.py config|host CONFIG.json HOST_RECORD.json [VIRT]"
    environ = os.environ if environ is None else environ
    try:
        loaded, record = check_config(_load_json(argv[1]), _load_json(argv[2]))
        if mode == "host":
            reasons = check_host(
                loaded, record, observe_host(root, argv[3]), approval=environ.get(APPROVAL_VAR)
            )
            if reasons:
                raise PrepareRefusedError("; ".join(reasons))
    except (PrepareRefusedError, env.EnvironmentConfigError) as exc:
        return 1, f"E6_PREPARE_REFUSED: {exc}"
    return 0, ""


if __name__ == "__main__":
    status, message = main(sys.argv[1:])
    if message:
        print(message, file=sys.stderr)
    sys.exit(status)
