"""Weekend W6 (provisional): the E-6 environment configuration.

``deploy/e6/environment.example.json`` is a TEMPLATE: every value in angle
brackets and every zero bound is a placeholder. ``load_environment``
validates the shape; ``require_real`` refuses any placeholder, so a
template can never stand for an approved environment. ``config_digest`` is
the value a RunSpec's ``qualification.environment.config_digest`` binds
(D64-03).

D67 (D66-09): every field has its own type. A boolean is never a number;
a number is finite and never negative; a text is never empty and holds no
control character; names and paths have their own shapes. The template may
hold placeholders (``<...>`` text, a zero bound); a REAL configuration may
not, and its bounds are positive. The upper limits here are what can be
represented (int64, a finite number of seconds), NOT approved values: the
approved ones come with the environment's approval. Discovery
(``e6_capabilities``) stays separate from qualification; the setup script
is never executed here.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Mapping
from pathlib import PurePosixPath
from typing import Any

SHAPE: dict[str, tuple[str, ...]] = {
    "os": ("id", "version_id"),
    "users": ("p1", "p2", "ds"),
    "cgroup": ("delegated", "v1_mounts_allowed"),
    "apparmor": ("profile", "mode"),
    "docker": ("userns_remap", "cgroup_driver", "version"),
    "limits": ("vm_cpus", "vm_memory_bytes", "max_pids", "disk_bytes", "egress"),
    "trace": ("tracefs", "instance", "record_tgid"),
    "emergency_stop": ("mechanism", "max_run_s"),
    "vm_lifetime": ("destroy_after_run", "procedure_sha256"),
    "evidence": ("storage", "approval_ref"),
}
FIXED = {
    ("os", "id"): "ubuntu",
    ("os", "version_id"): "24.04",
    ("cgroup", "v1_mounts_allowed"): False,
    ("apparmor", "mode"): "enforce",
    ("docker", "cgroup_driver"): "cgroupfs",
    ("limits", "egress"): "deny",
    ("trace", "record_tgid"): True,
    ("vm_lifetime", "destroy_after_run"): True,
}


class EnvironmentConfigError(Exception):
    pass


INT64_MAX = 2**63 - 1
_NAME = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_PART = re.compile(r"[A-Za-z0-9@][A-Za-z0-9@._:+-]{0,254}")
# (section, key) -> kind; FIXED fields are checked by value
KINDS: dict[tuple[str, str], str] = {
    ("users", "p1"): "user",
    ("users", "p2"): "user",
    ("users", "ds"): "user",
    ("cgroup", "delegated"): "relative_path",
    ("apparmor", "profile"): "text",
    ("docker", "userns_remap"): "user",
    ("docker", "version"): "text",
    ("limits", "vm_cpus"): "count",
    ("limits", "vm_memory_bytes"): "count",
    ("limits", "max_pids"): "count",
    ("limits", "disk_bytes"): "count",
    ("trace", "tracefs"): "absolute_path",
    ("trace", "instance"): "id",
    ("emergency_stop", "mechanism"): "text",
    ("emergency_stop", "max_run_s"): "seconds",
    ("vm_lifetime", "procedure_sha256"): "hex64",
    ("evidence", "storage"): "text",
    ("evidence", "approval_ref"): "text",
}


def _is_placeholder(value: Any) -> bool:
    if isinstance(value, str):
        return value.startswith("<") and value.endswith(">") and len(value) > 2
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == 0


def _plain_text(value: Any) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= 256
        and value == value.strip()
        and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
    )


def _path_ok(value: str, *, absolute: bool) -> bool:
    path = PurePosixPath(value)
    if path.is_absolute() != absolute or str(path) != value:
        return False
    parts = path.parts[1:] if absolute else path.parts
    return bool(parts) and all(_PART.fullmatch(p) for p in parts)


def check_field(name: str, kind: str, value: Any, *, real: bool) -> str | None:
    """D66-09: the problem of one field (None: valid). ``real``: no
    placeholder allowed and bounds positive."""
    if _is_placeholder(value):
        return f"{name} is a placeholder" if real else None
    if kind in ("count", "seconds"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"{name} must be a number, not {type(value).__name__}"
        if kind == "count" and not isinstance(value, int):
            return f"{name} must be a whole number"
        if not math.isfinite(value) or value < 0:
            return f"{name} must be finite and not negative"
        if value > (INT64_MAX if kind == "count" else 2**31):
            return f"{name} cannot be represented"
        return None
    if not _plain_text(value):
        return f"{name} must be a non-empty plain text"
    shapes: dict[str, Callable[[str], bool]] = {
        "user": lambda v: bool(_NAME.fullmatch(v)),
        "id": lambda v: bool(_ID.fullmatch(v)),
        "hex64": lambda v: bool(_HEX64.fullmatch(v)),
        "relative_path": lambda v: _path_ok(v, absolute=False),
        "absolute_path": lambda v: _path_ok(v, absolute=True),
        "text": lambda v: True,
    }
    if not shapes[kind](value):
        return f"{name} is not a valid {kind.replace('_', ' ')}"
    return None


def load_environment(doc: Mapping[str, Any]) -> dict[str, Any]:
    """The configuration, exactly in shape and with every fixed requirement
    (D65 16) held; placeholders are allowed here (a template loads)."""
    if set(doc) != {"environment_id", *SHAPE}:
        raise EnvironmentConfigError("the configuration is not exactly the expected sections")
    for section, keys in SHAPE.items():
        value = doc[section]
        if not isinstance(value, Mapping) or set(value) != set(keys):
            raise EnvironmentConfigError(f"section {section} is not exactly {sorted(keys)}")
    for (section, key), fixed in FIXED.items():
        value = doc[section][key]
        if type(value) is not type(fixed) or value != fixed:
            raise EnvironmentConfigError(f"{section}.{key} must be {fixed!r}")
    problems = [
        problem
        for (section, key), kind in KINDS.items()
        if (problem := check_field(f"{section}.{key}", kind, doc[section][key], real=False))
    ]
    env_id = doc["environment_id"]
    if not _is_placeholder(env_id) and not (isinstance(env_id, str) and _ID.fullmatch(env_id)):
        problems.append("environment_id is not a valid id")
    if problems:
        raise EnvironmentConfigError("; ".join(problems[:5]))
    users = list(doc["users"].values())
    if len(set(users)) != len(users):
        raise EnvironmentConfigError("P1, P2 and DS must be separate users")
    copied: dict[str, Any] = json.loads(json.dumps(dict(doc)))  # a private copy
    return copied


def placeholders(doc: Mapping[str, Any]) -> list[str]:
    """Every value still a placeholder: ``<...>`` text or a zero bound."""
    found = []
    if _is_placeholder(doc.get("environment_id")):
        found.append("environment_id")
    for section in SHAPE:
        for key, value in doc[section].items():
            if _is_placeholder(value):
                found.append(f"{section}.{key}")
    return sorted(found)


def require_real(doc: Mapping[str, Any]) -> dict[str, Any]:
    loaded = load_environment(doc)
    left = placeholders(loaded)
    if left:
        raise EnvironmentConfigError(f"{len(left)} placeholder(s) left: {', '.join(left[:5])}")
    problems = [
        problem
        for (section, key), kind in KINDS.items()
        if (problem := check_field(f"{section}.{key}", kind, loaded[section][key], real=True))
    ]
    if problems:
        raise EnvironmentConfigError("; ".join(problems[:5]))
    return loaded


def config_digest(doc: Mapping[str, Any]) -> str:
    """The canonical digest of a REAL configuration (no placeholder)."""
    real = require_real(doc)
    return hashlib.sha256(
        json.dumps(real, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
