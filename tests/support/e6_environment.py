"""Weekend W6 (provisional): the E-6 environment configuration.

``deploy/e6/environment.example.json`` is a TEMPLATE: every value in angle
brackets and every zero bound is a placeholder. ``load_environment``
validates the shape; ``require_real`` refuses any placeholder, so a
template can never stand for an approved environment. ``config_digest`` is
the value a RunSpec's ``qualification.environment.config_digest`` binds
(D64-03).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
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
        if doc[section][key] != fixed:
            raise EnvironmentConfigError(f"{section}.{key} must be {fixed!r}")
    users = list(doc["users"].values())
    if len(set(users)) != len(users):
        raise EnvironmentConfigError("P1, P2 and DS must be separate users")
    copied: dict[str, Any] = json.loads(json.dumps(dict(doc)))  # a private copy
    return copied


def placeholders(doc: Mapping[str, Any]) -> list[str]:
    """Every value still a placeholder: ``<...>`` text or a zero bound."""
    found = []
    if str(doc.get("environment_id", "")).startswith("<"):
        found.append("environment_id")
    for section in SHAPE:
        for key, value in doc[section].items():
            if (isinstance(value, str) and value.startswith("<")) or (
                isinstance(value, int) and not isinstance(value, bool) and value <= 0
            ):
                found.append(f"{section}.{key}")
    return sorted(found)


def require_real(doc: Mapping[str, Any]) -> dict[str, Any]:
    loaded = load_environment(doc)
    left = placeholders(loaded)
    if left:
        raise EnvironmentConfigError(f"{len(left)} placeholder(s) left: {', '.join(left[:5])}")
    return loaded


def config_digest(doc: Mapping[str, Any]) -> str:
    """The canonical digest of a REAL configuration (no placeholder)."""
    real = require_real(doc)
    return hashlib.sha256(
        json.dumps(real, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
