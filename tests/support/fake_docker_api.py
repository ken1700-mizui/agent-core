"""D120 (T11-F3): an in-memory stand-in for the Docker Engine API, for the
container comparison before a start (``DockerSandbox._verify``).

After C02's T11 helper (``evidence/T11/fake_docker.py``). It never opens a
socket. ``create`` stores the body; ``inspect`` answers what a daemon reports
for it, with the defaults a daemon fills in (``Runtime``, ``MaskedPaths``,
``ReadonlyPaths``, the ``Mounts`` of the binds; since D122 also ``ShmSize``,
``LogConfig``, ``AppArmorProfile`` and the unset ``Config`` fields); ``inspect_patch`` is merged
into that answer (a dict merges into a dict) to model a daemon-side change.
Only the endpoints ``DockerSandbox.create`` and its clean-up call exist.
"""

from __future__ import annotations

import copy
import hashlib
from typing import Any

from agent_core_broker.docker_api import DockerAPI, DockerError

# What a daemon reports for a container created without these settings (the
# masked and read-only /proc and /sys paths of moby's default spec; the
# default runtime). Synthetic: the real daemon's lists are not read here.
DAEMON_MASKED = [
    "/proc/asound", "/proc/acpi", "/proc/interrupts", "/proc/kcore", "/proc/keys",
    "/proc/latency_stats", "/proc/timer_list", "/proc/timer_stats", "/proc/sched_debug",
    "/proc/scsi", "/sys/firmware", "/sys/devices/virtual/powercap",
]  # fmt: skip
DAEMON_READONLY = ["/proc/bus", "/proc/fs", "/proc/irq", "/proc/sys", "/proc/sysrq-trigger"]
DAEMON_SHM_BYTES = 64 << 20


class FakeDockerAPI:
    def __init__(self, image_id: str) -> None:
        self.image_id = image_id
        self.containers: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, str]] = []
        self.inspect_patch: dict[str, Any] | None = None

    q = staticmethod(DockerAPI.q)

    def call(
        self,
        method: str,
        endpoint: str,
        payload: Any = None,
        *,
        ok: tuple[int, ...] = (200, 201, 204, 304),
        timeout_s: float | None = None,
        versioned: bool = True,
    ) -> Any:
        del timeout_s, versioned
        self.calls.append((method, endpoint))
        path = endpoint.split("?")[0]
        if method == "POST" and path == "/containers/create":
            name = endpoint.split("name=")[1]
            cid = hashlib.sha256(name.encode()).hexdigest()
            self.containers[cid] = {"Id": cid, "body": copy.deepcopy(payload)}
            return {"Id": cid}
        parts = path.split("/")
        if parts[1] == "containers" and len(parts) >= 3:
            found = self.containers.get(parts[2])
            if found is None:
                if 404 in ok:
                    return None
                raise DockerError("Docker GET /containers answered 404", 404)
            if method == "GET" and parts[3:] == ["json"]:
                return self._inspect(found)
            if method == "DELETE":
                del self.containers[found["Id"]]
                return None
        raise DockerError(f"unexpected endpoint {method} {endpoint}", 500)

    def _inspect(self, found: dict[str, Any]) -> dict[str, Any]:
        body = found["body"]
        host = copy.deepcopy(body["HostConfig"])
        host.setdefault("Runtime", "runc")
        host.setdefault("MaskedPaths", list(DAEMON_MASKED))
        host.setdefault("ReadonlyPaths", list(DAEMON_READONLY))
        # D122 (P119 #7): more of what a daemon fills in (synthetic values:
        # the real daemon's are an E-6 VM check item)
        host.setdefault("ShmSize", DAEMON_SHM_BYTES)
        host.setdefault("LogConfig", {"Type": "json-file", "Config": {}})
        host.setdefault("OomScoreAdj", 0)
        host.setdefault("OomKillDisable", None)
        host.setdefault("PublishAllPorts", False)
        inspected: dict[str, Any] = {
            "Id": found["Id"],
            "Image": body["Image"],
            "AppArmorProfile": "docker-default",
            "HostConfig": host,
            "Config": {
                "User": body["User"],
                "NetworkDisabled": body["NetworkDisabled"],
                "Env": body["Env"],
                "Labels": body["Labels"],
                "Cmd": body["Cmd"],
                "Entrypoint": None,
                "WorkingDir": body.get("WorkingDir", ""),
                "Tty": False,
                "OpenStdin": False,
            },
            "Mounts": [
                {
                    "Type": "bind",
                    "Source": bind.split(":")[0],
                    "Destination": bind.split(":")[1],
                    "Mode": "ro",
                    "RW": False,
                    "Propagation": "rprivate",
                }
                for bind in host.get("Binds") or []
            ],
        }
        for key, value in (self.inspect_patch or {}).items():
            if isinstance(value, dict) and isinstance(inspected.get(key), dict):
                inspected[key].update(value)
            else:
                inspected[key] = value
        return inspected

    def deleted(self, cid: str) -> bool:
        return ("DELETE", f"/containers/{cid}?force=true&v=true") in self.calls
