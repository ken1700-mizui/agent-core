"""Docker sandbox backend for P2 (WP2-03; C1 sandbox design 4-6, 8; D17).

Only fixed diagnostic programs of the project run here (E-4). There is no path
for any other program: ``knows_program`` accepts only the refs of
``DIAGNOSTIC_PROGRAMS``, and only after the self-diagnosis passed. Untrusted code
needs all nine checks, including a MAC (AppArmor or SELinux); this backend never
offers it (``untrusted_allowed`` is reported, nothing uses it).

Profile (one, fixed, hashed into ``profile_hash``): image pinned by ID and
digest; non-root user 65534; ``--network none``; read-only root; all
capabilities dropped; ``no-new-privileges``; the daemon's default seccomp; no
privileged mode, devices, ports or host namespaces; memory (no swap), CPU and
process-count limits; ``/tmp`` a size-limited tmpfs (``noexec``); an optional
read-only input directory at ``/in`` (P2's staging copy). Writes are therefore
limited to the tmpfs and the log (``max-size`` set on the daemon). The output
is the program's stdout, read with a size limit.

Every container's effective settings are read back (inspect) and compared with
the profile **before** it starts; any difference removes it and refuses the
start. That check is what ``CONTAINED`` means (``agent_core.types.sandbox``).

Auxiliary supervisor (P-4, not a protection basis): the program runs under
``timeout -s KILL`` inside the container. P2's own deadline (``tick``) is the
primary stop; the daemon's stop (SIGTERM, then SIGKILL after the grace) is how
P2 stops a container.

After a crash of P2, containers it created are found by label (``adopt``):
the broker reaps those whose result is recorded and keeps enforcing the
deadline (wall clock from the label) of the others.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import stat
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from agent_core.types.ids import ReceiptId, SiteId
from agent_core.types.sandbox import Containment, SandboxState
from agent_core.types.sandbox_io import InputBundle, OutputFile
from agent_core.types.values import sha256_digest
from agent_core_broker import staging as staging_area
from agent_core_broker.backend import Observation
from agent_core_broker.bundle import outputs_from_log
from agent_core_broker.docker_api import DockerAPI, DockerError

LABEL = "agent_core.managed"
_SITE = SiteId("dev01")  # the diagnostic container's own Receipt (never a real one)
INPUT_LABEL = "agent_core.input"  # the staged input's directory name (D22)
MAX_OUTPUT_BYTES = 64 * 1024
MAX_INPUT_FILES = 64
MAX_INPUT_BYTES = 1024 * 1024
CONTAINER_TMP = "/tmp"  # noqa: S108 (a path inside the container, not on the host)
# The in-container supervisor kills this long after P2's deadline (candidate).
SUPERVISOR_MARGIN_MS = 5_000
_SAFE_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"


@dataclass(frozen=True)
class DockerProfile:
    image_digest: str  # repository digest, e.g. "busybox@sha256:..."
    image_id: str  # local image ID ("sha256:...")
    user: str = "65534:65534"
    memory_bytes: int = 256 * 1024 * 1024
    pids_limit: int = 64
    nano_cpus: int = 1_000_000_000
    tmpfs_bytes: int = 16 * 1024 * 1024

    def profile_hash(self) -> str:
        data = json.dumps(asdict(self), sort_keys=True, separators=(",", ":")).encode()
        return "sha256:" + hashlib.sha256(b"agent-core/docker-profile/v1\x00" + data).hexdigest()

    def tmpfs(self) -> dict[str, str]:
        # The container's own /tmp (a tmpfs inside it), not a host path.
        return {CONTAINER_TMP: f"rw,noexec,nosuid,nodev,size={self.tmpfs_bytes}"}

    def host_config(
        self, input_dir: Path | None, cgroup_parent: str | None = None
    ) -> dict[str, Any]:
        binds = [] if input_dir is None else [f"{input_dir}:/in:ro"]
        # A1 (E5-R03): the Deadline Supervisor's parent for this Receipt; read back
        # and compared like every other setting before the start.
        parent = {} if cgroup_parent is None else {"CgroupParent": cgroup_parent}
        return {
            **parent,
            "NetworkMode": "none",
            "Privileged": False,
            "ReadonlyRootfs": True,
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges:true"],
            "Memory": self.memory_bytes,
            "MemorySwap": self.memory_bytes,
            "PidsLimit": self.pids_limit,
            "NanoCpus": self.nano_cpus,
            "Tmpfs": self.tmpfs(),
            "Binds": binds,
            "AutoRemove": False,
            "RestartPolicy": {"Name": "no"},
            "CgroupnsMode": "private",
            "IpcMode": "private",
            # Docker's init as PID 1: PID 1 of a PID namespace ignores signals it
            # has no handler for, so a supervisor running as PID 1 could not kill
            # its program (observed 2026-11-28). With init, the auxiliary
            # ``timeout`` supervisor works; P2's stop stays the primary means.
            "Init": True,
        }


# D120 (C02 T11-F3): what the inspected container must show besides the
# profile's own settings. The runtime is the daemon's default; the masked and
# read-only paths keep at least these of the daemon's default spec (moby's
# defaults since long before API 1.44; a newer daemon may add more, never
# fewer). A setting that is not reported cannot be compared: refused.
DEFAULT_RUNTIME = "runc"
MASKED_PATHS = frozenset({
    "/proc/asound", "/proc/acpi", "/proc/kcore", "/proc/keys", "/proc/latency_stats",
    "/proc/timer_list", "/proc/timer_stats", "/proc/sched_debug", "/proc/scsi", "/sys/firmware",
})  # fmt: skip
READONLY_PATHS = frozenset(
    {"/proc/bus", "/proc/fs", "/proc/irq", "/proc/sys", "/proc/sysrq-trigger"}
)

# D122 (P119 #7): settings the profile never asks for; the inspected
# container must show each unset (a daemon reports an unset field as null,
# empty, 0 or false). What a real daemon reports is unconfirmed (an E-6 VM
# check item).
_UNSET_HOST = (
    "Capabilities", "GroupAdd", "Ulimits", "OomScoreAdj", "OomKillDisable", "Cgroup",
    "CpusetCpus", "CpuShares", "Annotations", "PublishAllPorts",
)  # fmt: skip
_UNSET_CONFIG = ("Entrypoint", "Tty", "OpenStdin")
DEFAULT_SHM_BYTES = 64 << 20  # the daemon's default /dev/shm size: never more
LOCAL_LOG_DRIVERS = frozenset({"json-file", "local", "journald"})  # no network sink
APPARMOR_PROFILES = frozenset({"docker-default", ""})  # "": a host without AppArmor


def _unasked(inspected: dict[str, Any], cmd: list[str] | None) -> list[str]:
    """D122 (P119 #7): the inspected fields that the profile never sets, and
    the command and working directory that were sent (``cmd`` None: the
    command is not compared -- no caller does that)."""
    host = inspected.get("HostConfig") or {}
    config = inspected.get("Config") or {}
    problems = [name for name in _UNSET_HOST if host.get(name) not in (None, "", 0, False, [], {})]
    problems += [
        f"Config.{name}"
        for name in _UNSET_CONFIG
        if config.get(name) not in (None, "", 0, False, [], {})
    ]
    shm = host.get("ShmSize")
    if shm is not None and (type(shm) is not int or not 0 <= shm <= DEFAULT_SHM_BYTES):
        problems.append("ShmSize")
    log = host.get("LogConfig")
    if not isinstance(log, dict) or log.get("Type") not in LOCAL_LOG_DRIVERS:
        problems.append("LogConfig")  # not reported, none, or a driver that sends elsewhere
    if inspected.get("AppArmorProfile") not in (None, *APPARMOR_PROFILES):
        problems.append("AppArmorProfile")
    if cmd is not None and config.get("Cmd") != cmd:
        problems.append("Config.Cmd")
    if config.get("WorkingDir") != CONTAINER_TMP:
        problems.append("Config.WorkingDir")
    return problems


def _expected_mounts(input_dir: Path | None) -> list[dict[str, Any]]:
    """D120 (T11-F3): the one mount a container may have: the approved
    staged input at ``/in``, read-only (none without an input)."""
    if input_dir is None:
        return []
    return [{"Type": "bind", "Source": str(input_dir), "Destination": "/in", "RW": False}]


def _mounts(found: Any) -> list[tuple[Any, ...]] | None:
    """The compared part of the inspected ``Mounts`` (type, source,
    destination, read-write), in order; None when it is not a list of
    mounts (refused)."""
    if found is None:
        return []
    if not isinstance(found, list) or not all(isinstance(m, dict) for m in found):
        return None
    return [(m.get("Type"), m.get("Source"), m.get("Destination"), m.get("RW")) for m in found]


# Fixed diagnostic programs (E-4). Each prints one line; a failure of the check
# it makes is exit 3. Bounded by design (counts, sizes, the profile's limits).
DIAGNOSTIC_PROGRAMS: dict[str, str] = {
    "diag.exit0": "echo agent-core-diag-ok",
    "diag.exit1": "echo failing; exit 1",
    "diag.sleep": "sleep 3600",
    "diag.ignore_term": "trap '' TERM; while :; do sleep 1; done",
    "diag.identity": "echo uid=$(id -u) gid=$(id -g)",
    # S-R04 (D21): fixed programs for the input and output channels.
    "diag.read_input": "cat /in/a.txt",
    "diag.write_output": (
        'printf "AGENTCORE-OUT out/hello.txt %s %s\\n"'
        ' "$(printf hello | sha256sum | cut -d" " -f1)" "$(printf hello | base64)";'
        " echo AGENTCORE-OUT-END 1"
    ),
    # D22: more than the copy-out limit, then a valid declaration (must be refused).
    "diag.flood_output": (
        "head -c 70000 /dev/zero | tr '\\0' x; echo;"
        ' printf "AGENTCORE-OUT a %s %s\\n"'
        ' "$(printf 1 | sha256sum | cut -d" " -f1)" "$(printf 1 | base64)";'
        " echo AGENTCORE-OUT-END 1"
    ),
    "diag.network": (
        "if wget -q -T 2 -O /dev/null http://1.1.1.1/ 2>/dev/null"
        " || nslookup example.com >/dev/null 2>&1; then echo NETWORK_REACHABLE; exit 3;"
        " fi; echo no-network"
    ),
    "diag.rootfs": (
        "if touch /agent-core-probe 2>/dev/null; then echo ROOT_WRITABLE; exit 3; fi;"
        " echo read-only"
    ),
    "diag.tmpfs_limit": (
        "dd if=/dev/zero of=/tmp/fill bs=1M count=64 2>/dev/null;"
        ' n=$(du -m /tmp/fill | cut -f1); if [ "$n" -gt 16 ]; then echo UNLIMITED=$n; exit 3; fi;'
        " echo limited=$n"
    ),
    "diag.tmpfs_noexec": (
        "cp /bin/busybox /tmp/bb 2>/dev/null && /tmp/bb true 2>/dev/null"
        " && { echo TMP_EXECUTABLE; exit 3; }; echo noexec"
    ),
    # D59/D61 (D58-06, D60-R10): DQ-8 without false positives. Each prints
    # its evidence as key=value lines: the /tmp mount line, the preparation
    # and the observed cause; the judge (e6_evidence) decides, never the
    # program. Not run in D61 (no real Docker).
    "diag.tmpfs_limit_v2": (
        "echo \"mount=$(grep ' /tmp ' /proc/mounts | head -n 1)\";"
        ' if echo probe > /tmp/probe 2>/dev/null && [ "$(cat /tmp/probe)" = probe ];'
        " then echo probe=ok; else echo probe=failed; exit 3; fi; rm -f /tmp/probe; i=0; msg=;"
        " while [ $i -lt 64 ]; do"
        " msg=$(dd if=/dev/zero of=/tmp/fill.$i bs=1048576 count=1 2>&1 >/dev/null) || break;"
        " i=$((i+1)); done;"
        ' case "$msg" in *"No space left"*) echo result=enospc;; "") echo result=no_limit;;'
        " *) echo result=other_failure;; esac; echo written_mib=$i"
    ),
    "diag.tmpfs_noexec_v2": (
        "echo \"mount=$(grep ' /tmp ' /proc/mounts | head -n 1)\";"
        " if cp /bin/busybox /tmp/bb 2>/dev/null && cmp -s /bin/busybox /tmp/bb"
        " && chmod 0755 /tmp/bb 2>/dev/null; then echo prep=copied_equal;"
        " else echo prep=failed; fi;"
        ' echo "mode=$(stat -c %a /tmp/bb 2>/dev/null)";'
        " out=$(/tmp/bb true 2>&1); rc=$?; echo exec_rc=$rc;"
        ' echo "exec_err=$(echo "$out" | head -n 1)"'
    ),
    "diag.pids_limit": (
        "n=$(cat /sys/fs/cgroup/pids/pids.max 2>/dev/null || cat /sys/fs/cgroup/pids.max);"
        ' if [ "$n" = 64 ]; then echo pids.max=$n; else echo PIDS_UNLIMITED=$n; exit 3; fi'
    ),
    "diag.memory_limit": (
        "n=$(cat /sys/fs/cgroup/memory/memory.limit_in_bytes 2>/dev/null"
        " || cat /sys/fs/cgroup/memory.max);"
        ' if [ "$n" = 268435456 ]; then echo memory.limit=$n;'
        " else echo MEMORY_UNLIMITED=$n; exit 3; fi"
    ),
    "diag.status": "grep -E '^(CapEff|NoNewPrivs|Seccomp):' /proc/self/status",
    # P-5 B: can the code inside stop the in-container supervisor? (A check only;
    # the supervisor is never a protection basis.) Then it sleeps.
    "diag.kill_supervisor": (
        "for p in $(ps -o pid,comm | awk '$2==\"timeout\"{print $1}'); do kill -9 $p; done;"
        " echo supervisor-killed; sleep 3600"
    ),
    "diag.input": (
        "ls /in && cat /in/* && if touch /in/x 2>/dev/null; then echo IN_WRITABLE; exit 3; fi"
    ),
}


def program_ref(name: str) -> str:
    return sha256_digest(f"agent-core/diagnostic-program/{name}".encode())


_BY_REF = {program_ref(name): name for name in DIAGNOSTIC_PROGRAMS}


@dataclass
class Diagnosis:
    """The nine checks, and (E5-R05, D24) whether a real container of the
    profile was seen confined by an enforced MAC profile. The host's MAC being
    on (check ``mac``) is not enough: untrusted code needs both, and nothing
    in this backend runs untrusted code anyway (``untrusted_allowed`` is only
    reported)."""

    checks: dict[str, bool]
    details: dict[str, str]
    confinement_verified: bool = False

    @property
    def fixed_programs_allowed(self) -> bool:
        return all(v for k, v in self.checks.items() if k != "mac")

    @property
    def untrusted_allowed(self) -> bool:
        return all(self.checks.values()) and self.confinement_verified


_RFC3339 = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})")


def _parse_time(text: str) -> float | None:
    """A Docker time (RFC 3339, as Go's RFC3339Nano writes it: the fraction
    is left out when it is zero, D116 P113-F1) as a POSIX timestamp; ``None``
    for no time. Anything else raises ``ValueError``."""
    if not text or text.startswith("0001-"):
        return None
    match = _RFC3339.fullmatch(text)
    if match is None:
        raise ValueError(f"not an RFC 3339 time: {text[:64]!r}")
    head, fraction, zone = match.groups()
    micros = (fraction or "")[:6].ljust(6, "0")
    offset = "+00:00" if zone == "Z" else zone
    try:
        return datetime.fromisoformat(f"{head}.{micros}{offset}").timestamp()
    except ValueError as exc:
        raise ValueError(f"not an RFC 3339 time: {text[:64]!r}") from exc


def _demux(data: bytes) -> bytes:
    """stdout frames of a non-TTY log stream (8-byte headers)."""
    out, offset = bytearray(), 0
    while offset + 8 <= len(data):
        kind, size = data[offset], int.from_bytes(data[offset + 4 : offset + 8], "big")
        chunk = data[offset + 8 : offset + 8 + size]
        if kind == 1:
            out += chunk
        offset += 8 + size
    return bytes(out)


@dataclass
class DockerSandbox:
    api: DockerAPI
    profile: DockerProfile
    staging: Path
    diagnosis: Diagnosis | None = None
    _ids: dict[ReceiptId, str] = field(default_factory=dict)
    _stopped: set[ReceiptId] = field(default_factory=set)
    outputs: dict[ReceiptId, bytes] = field(default_factory=dict)
    _inputs: dict[ReceiptId, str] = field(default_factory=dict)  # receipt -> staged dir name

    # ------------------------------------------------------------ diagnosis

    def self_diagnose(self) -> Diagnosis:
        checks: dict[str, bool] = {}
        details: dict[str, str] = {}
        try:
            version = self.api.version()
            info = self.api.info()
            checks["daemon"] = True
        except DockerError as exc:
            details["daemon"] = str(exc)
            self.diagnosis = Diagnosis(dict.fromkeys(_CHECKS, False), details)
            return self.diagnosis
        low = tuple(int(x) for x in str(version.get("MinAPIVersion", "9.9")).split("."))
        high = tuple(int(x) for x in str(version.get("ApiVersion", "0.0")).split("."))
        checks["api"] = low <= (1, 44) <= high
        options = " ".join(info.get("SecurityOptions") or [])
        checks["seccomp"] = "name=seccomp" in options and "profile=unconfined" not in options
        checks["userns"] = "name=userns" in options
        checks["no_new_privileges"] = "name=no-new-privileges" in options
        checks["cgroup_limits"] = bool(
            info.get("MemoryLimit") and info.get("PidsLimit") and info.get("CpuCfsQuota")
        )
        try:
            image = self.api.call("GET", f"/images/{self.api.q(self.profile.image_id)}/json")
            digests = image.get("RepoDigests") or []
            checks["image"] = image.get("Id") == self.profile.image_id and (
                self.profile.image_digest in digests
            )
        except DockerError as exc:
            checks["image"] = False
            details["image"] = str(exc)
        checks["no_managed_leftovers_unknown"] = True  # leftovers are adopted (``adopt``)
        checks["mac"] = "name=apparmor" in options or "name=selinux" in options
        details["security_options"] = options
        details["cgroup_version"] = str(info.get("CgroupVersion"))
        self.diagnosis = Diagnosis(checks, details)
        return self.diagnosis

    def verify_confinement(self) -> tuple[bool, str]:
        """Start a fixed diagnostic container and read its init process's MAC
        label from /proc. Verified only for AppArmor ``docker-default (enforce)``
        or an SELinux ``container_t`` label; anything else, or a label that
        cannot be read, is not verified. Sets ``diagnosis.confinement_verified``."""
        import secrets

        if self.diagnosis is None or not self.diagnosis.checks.get("mac"):
            return False, "no enforcing MAC on the host"
        receipt = ReceiptId.compose(_SITE, int(time.time() * 1000), secrets.randbits(80))
        try:
            self.start(receipt, program_ref("diag.sleep"), 10_000)
            pid = self.pid_of(receipt)
            if pid is None:
                return False, "the diagnostic container did not run"
            label = Path(f"/proc/{pid}/attr/current").read_text().strip()
        except (OSError, DockerError) as exc:
            return False, f"cannot read the container's MAC label: {exc}"
        finally:
            with contextlib.suppress(DockerError, OSError):
                self.reap(receipt)
        verified = label == "docker-default (enforce)" or ":container_t:" in label
        self.diagnosis.confinement_verified = verified
        return verified, label

    @property
    def ready(self) -> bool:
        return self.diagnosis is not None and self.diagnosis.fixed_programs_allowed

    def time_limit(self, seconds: float) -> contextlib.AbstractContextManager[None]:
        """D113: every Docker call inside the block ends within ``seconds``
        (see ``DockerAPI.time_limit``); P2 bounds its retries with it."""
        return self.api.time_limit(seconds)

    def knows_program(self, ref: str) -> bool:
        return self.ready and ref in _BY_REF

    # ------------------------------------------------------------ input staging

    def stage_input(self, receipt_id: ReceiptId, source: Path) -> Path:
        """Copy regular files (no links, no special files, size and count
        limits) from ``source`` into P2's staging area, read-only for the container."""
        target = self.staging / f"in-{_hex(receipt_id)}"
        target.mkdir(mode=0o755)
        total = 0
        for count, entry in enumerate(sorted(os.scandir(source), key=lambda e: e.name)):
            if count >= MAX_INPUT_FILES:
                raise ValueError("too many input files")
            info = os.lstat(entry.path)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"not a regular file: {entry.name}")
            fd = os.open(entry.path, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                data = os.read(fd, MAX_INPUT_BYTES + 1)
            finally:
                os.close(fd)
            total += len(data)
            if total > MAX_INPUT_BYTES:
                raise ValueError("input too large")
            out = os.open(target / entry.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            try:
                os.write(out, data)
            finally:
                os.close(out)
        return target

    def stage_bundle(self, key: str, bundle: InputBundle) -> Path:
        """S-R04: write a checked input bundle into P2's staging area as the
        read-only input of one container (nested paths, regular files only)."""
        target = self.staging / f"{staging_area.PREFIX}{key}"
        target.mkdir(mode=0o755)
        for f in bundle.files:
            path = target / f.path
            path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            out = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
            try:
                data = f.data
                if os.write(out, data) != len(data):
                    raise OSError("a partial input write")
            finally:
                os.close(out)
        return target

    def outputs_of(self, receipt_id: ReceiptId) -> tuple[OutputFile, ...]:
        """S-R04: the files a finished container declared on its standard output."""
        cid = self._container(receipt_id)
        if cid is None:
            return ()
        data, truncated = self._read_log(cid)
        return outputs_from_log(data, truncated=truncated)

    # ------------------------------------------------------------ lifecycle

    def _verify(
        self,
        inspected: dict[str, Any],
        input_dir: Path | None,
        cgroup_parent: str | None = None,
        *,
        cmd: list[str] | None = None,
    ) -> list[str]:
        host = inspected.get("HostConfig") or {}
        config = inspected.get("Config") or {}
        expected = self.profile.host_config(input_dir, cgroup_parent)
        if cgroup_parent is None and host.get("CgroupParent") not in ("", None):
            return ["CgroupParent"]  # a parent nobody asked for
        problems = [
            k
            for k, v in expected.items()
            if k not in ("AutoRemove", "RestartPolicy") and host.get(k) != v
        ]
        if (host.get("RestartPolicy") or {}).get("Name") != "no":
            problems.append("RestartPolicy")
        for name, bad in (("CapAdd", None), ("Devices", None), ("PortBindings", None)):
            if host.get(name) not in (bad, [], {}):
                problems.append(name)
        for name in ("PidMode", "UTSMode", "UsernsMode"):
            if host.get(name) not in ("", None):
                problems.append(name)
        if inspected.get("Image") != self.profile.image_id:
            problems.append("Image")
        if config.get("User") != self.profile.user or not config.get("NetworkDisabled"):
            problems.append("Config")
        if any(not e.startswith("PATH=") for e in config.get("Env") or []):
            problems.append("Env")
        if _mounts(inspected.get("Mounts")) != _mounts(_expected_mounts(input_dir)):
            problems.append("Mounts")  # D120 (T11-F3): only the approved staged input
        for name in ("Mounts", "DeviceCgroupRules", "DeviceRequests", "Sysctls", "VolumesFrom"):
            if host.get(name) not in (None, [], {}):
                # D120 (T11-F3): none of these is ever asked for. D121 (D120
                # decision 9): HostConfig's Mounts is named apart from the
                # container's Mounts above ("Mounts,HostConfig.Mounts")
                problems.append("HostConfig.Mounts" if name == "Mounts" else name)
        if host.get("Runtime") != DEFAULT_RUNTIME:
            problems.append("Runtime")
        for name, required in (("MaskedPaths", MASKED_PATHS), ("ReadonlyPaths", READONLY_PATHS)):
            paths = host.get(name)
            if not isinstance(paths, list) or not required <= set(paths):
                problems.append(name)  # D120 (T11-F3): never looser than the default
        problems.extend(_unasked(inspected, cmd))
        return problems

    def create(
        self,
        receipt_id: ReceiptId,
        ref: str,
        deadline_ms: int,
        *,
        input_dir: Path | None = None,
        overrides: dict[str, Any] | None = None,
        cgroup_parent: str | None = None,
    ) -> str:
        """DS-04: create the container (not started), verified against the
        profile; returns its ID (64 hex digits) for the Deadline Supervisor.
        ``cgroup_parent`` (A1): the supervisor's reserved parent."""
        if not self.knows_program(ref):
            raise DockerError("not an allowed program")
        script = DIAGNOSTIC_PROGRAMS[_BY_REF[ref]]
        # The supervisor is a backstop after P2's own deadline (P2 stops first).
        seconds = max(1, -(-(deadline_ms + SUPERVISOR_MARGIN_MS) // 1000))
        host = self.profile.host_config(input_dir, cgroup_parent)
        if input_dir is not None and input_dir.parent != self.staging:
            raise DockerError("the input is not a staged input of this area")
        if overrides:  # tests only: a container that differs from the profile
            host.update(overrides)
        cmd = ["timeout", "-s", "KILL", str(seconds), "sh", "-c", script]
        body = {
            "Image": self.profile.image_id,
            "Cmd": cmd,
            "User": self.profile.user,
            "Env": [f"PATH={_SAFE_PATH}"],
            "WorkingDir": CONTAINER_TMP,
            "NetworkDisabled": True,
            "Labels": {
                LABEL: "true",
                "agent_core.receipt_id": str(receipt_id),
                "agent_core.deadline_unix_ms": str(int(time.time() * 1000) + deadline_ms),
                **({} if input_dir is None else {INPUT_LABEL: input_dir.name}),
            },
            "HostConfig": host,
        }
        name = f"acsbx-{_hex(receipt_id)}"
        created = self.api.call("POST", f"/containers/create?name={name}", body)
        cid = str(created["Id"])
        inspected = self.api.call("GET", f"/containers/{cid}/json")
        expected_parent = cgroup_parent
        if overrides and "CgroupParent" in overrides and cgroup_parent is None:
            expected_parent = overrides["CgroupParent"]  # tests only (E-5 A1 probe)
        problems = self._verify(inspected, input_dir, expected_parent, cmd=cmd)
        labels = (inspected.get("Config") or {}).get("Labels") or {}
        if labels.get("agent_core.receipt_id") != str(receipt_id):
            problems.append("Labels")  # the container is bound to this Receipt
        if problems:
            self.api.call("DELETE", f"/containers/{cid}?force=true&v=true", ok=(204, 404))
            raise DockerError("the container differs from the profile: " + ",".join(problems))
        self._ids[receipt_id] = cid
        if input_dir is not None:
            self._inputs[receipt_id] = input_dir.name
        return cid

    def start_created(self, receipt_id: ReceiptId) -> Containment:
        cid = self._ids[receipt_id]
        self.api.call("POST", f"/containers/{cid}/start", ok=(204, 304))
        return Containment.CONTAINED

    def discard(self, receipt_id: ReceiptId) -> None:
        """A created container that was never started (its registration failed)."""
        self.reap(receipt_id)

    def never_started(self, receipt_id: ReceiptId) -> bool:
        """True only when Docker shows the container created and never started
        (D22: P2 died between the acceptance and the start)."""
        cid = self._container(receipt_id)
        if cid is None:
            return False
        state = (self.api.call("GET", f"/containers/{cid}/json").get("State")) or {}
        return (
            state.get("Status") == "created"
            and not state.get("Running")
            and _parse_time(str(state.get("StartedAt", ""))) is None
        )

    def pid_of(self, receipt_id: ReceiptId) -> int | None:
        """The container's init process as the kernel numbers it (for the
        supervisor's /proc membership check); None when it does not run."""
        cid = self._container(receipt_id)
        if cid is None:
            return None
        state = (self.api.call("GET", f"/containers/{cid}/json").get("State")) or {}
        pid = state.get("Pid")
        return pid if isinstance(pid, int) and pid > 0 and state.get("Running") else None

    def start(
        self,
        receipt_id: ReceiptId,
        ref: str,
        deadline_ms: int,
        *,
        input_dir: Path | None = None,
        overrides: dict[str, Any] | None = None,
    ) -> Containment:
        """Create and start at once: only without a supervisor, for the dev
        environment's fixed diagnostics (D17)."""
        self.create(receipt_id, ref, deadline_ms, input_dir=input_dir, overrides=overrides)
        return self.start_created(receipt_id)

    def _container(self, receipt_id: ReceiptId) -> str | None:
        cid = self._ids.get(receipt_id)
        if cid is not None:
            return cid
        name = f"acsbx-{_hex(receipt_id)}"
        try:
            found = self.api.call("GET", f"/containers/{name}/json")
        except DockerError as exc:
            if exc.status == 404:
                return None
            raise
        if (found.get("Config") or {}).get("Labels", {}).get(LABEL) != "true":
            return None
        self._ids[receipt_id] = str(found["Id"])
        return self._ids[receipt_id]

    def observe(self, receipt_id: ReceiptId) -> Observation | None:
        cid = self._container(receipt_id)
        if cid is None:
            return None
        inspected = self.api.call("GET", f"/containers/{cid}/json")
        state = inspected.get("State") or {}
        if state.get("Running") or state.get("Status") in ("created", "restarting"):
            return Observation(SandboxState.RUNNING, None, None, None)
        if receipt_id in self._stopped:
            return Observation(SandboxState.STOPPED, None, None, None)
        started, finished = (
            _parse_time(state.get("StartedAt", "")),
            _parse_time(state.get("FinishedAt", "")),
        )
        if started is None or finished is None:
            return Observation(SandboxState.RUNNING, None, None, None)
        output = self._output(cid)
        self.outputs[receipt_id] = output
        return Observation(
            SandboxState.FINISHED,
            int(state.get("ExitCode", 255)) & 0xFF,
            sha256_digest(output),
            max(0, int((finished - started) * 1000)),
        )

    def _read_log(self, cid: str) -> tuple[bytes, bool]:
        """The standard output up to the limit, and whether it was cut (D22: a
        cut log is never taken as a complete result)."""
        status, data = self.api.raw("GET", f"/containers/{cid}/logs?stdout=1&stderr=0")
        if status != 200:
            raise DockerError(f"logs answered {status}", status)
        whole = _demux(data)
        return whole[:MAX_OUTPUT_BYTES], len(whole) > MAX_OUTPUT_BYTES

    def _output(self, cid: str) -> bytes:
        return self._read_log(cid)[0]

    def stop(self, receipt_id: ReceiptId, grace_ms: int) -> bool:
        cid = self._container(receipt_id)
        if cid is None:
            return False
        seconds = max(0, grace_ms // 1000)
        self.api.call(
            "POST", f"/containers/{cid}/stop?t={seconds}", ok=(204, 304), timeout_s=seconds + 15
        )
        inspected = self.api.call("GET", f"/containers/{cid}/json")
        stopped = not (inspected.get("State") or {}).get("Running")
        if stopped:
            self._stopped.add(receipt_id)
        return stopped

    def reap(self, receipt_id: ReceiptId) -> None:
        """Remove the container, then its staged input (P-5 item 9: temporary
        data goes with the container; nested directories included). A failed
        removal raises ``StagingCleanupError`` (the caller does not report it reaped)."""
        cid = self._container(receipt_id)
        names = {f"{staging_area.PREFIX}{_hex(receipt_id)}"}  # stage_input's copy
        if receipt_id in self._inputs:
            names.add(self._inputs[receipt_id])
        if cid is not None:
            inspected = self.api.call("GET", f"/containers/{cid}/json", ok=(200, 404)) or {}
            label = ((inspected.get("Config") or {}).get("Labels") or {}).get(INPUT_LABEL)
            if label:
                names.add(str(label))
            self.api.call("DELETE", f"/containers/{cid}?force=true&v=true", ok=(204, 404))
        self._ids.pop(receipt_id, None)
        for name in sorted(names):
            staging_area.remove(self.staging, self.staging / name)
        self._inputs.pop(receipt_id, None)

    def sweep_staging(self) -> list[str]:
        """After P2's restart (``adopt`` first): remove staged inputs whose
        container no longer exists (left by a crash)."""
        keep = set(self._inputs.values()) | {
            f"{staging_area.PREFIX}{_hex(receipt)}" for receipt in self._ids
        }
        return staging_area.sweep(self.staging, keep)

    def adopt(self) -> list[tuple[ReceiptId, str, bool, int]]:
        """Containers created by a broker (by label): receipt, id, running, deadline."""
        query = self.api.q(json.dumps({"label": [f"{LABEL}=true"]}))
        found = self.api.call("GET", f"/containers/json?all=true&filters={query}")
        adopted = []
        for item in found or []:
            labels = item.get("Labels") or {}
            receipt = ReceiptId(labels["agent_core.receipt_id"])
            self._ids[receipt] = str(item["Id"])
            if labels.get(INPUT_LABEL):
                self._inputs[receipt] = str(labels[INPUT_LABEL])
            deadline = int(labels.get("agent_core.deadline_unix_ms", "0"))
            adopted.append((receipt, str(item["Id"]), item.get("State") == "running", deadline))
        return adopted


_CHECKS = (
    "daemon",
    "api",
    "seccomp",
    "userns",
    "no_new_privileges",
    "cgroup_limits",
    "image",
    "no_managed_leftovers_unknown",
    "mac",
)


def _hex(receipt_id: ReceiptId) -> str:
    return hashlib.sha256(str(receipt_id).encode()).hexdigest()[:32]
