"""D34 (D33-R01): the supervisor unit stops what is left in its cgroup with
SIGKILL at once (``KillSignal=SIGKILL``) and bounds the wait for an unkillable
remainder (``TimeoutStopSec=2s``, the supervisor's own kill confirmation time,
``confirm_ms`` 2 000 ms), with ``KillMode=control-group`` kept.

These are STATIC checks of the template, of how E-5's setup installs it, and
of what survives a SIGKILL of a process writing the record. What systemd does
with the settings on a real host is checked only on a conforming host (the e5
crash cases assert the unit's effective KillMode, KillSignal, TimeoutStopUSec
and SendSIGKILL); that is not run here.
"""

from __future__ import annotations

import inspect
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from agent_core_supervisor.record import SupervisorRecord, SupervisorRecordError
from agent_core_supervisor.supervisor import Supervisor

ROOT = Path(__file__).resolve().parents[2]
UNIT = ROOT / "deploy" / "deadline-supervisor" / "agentcore-deadline-supervisor.service"
SETUP = ROOT / "tools" / "e5" / "setup_host.sh"
COLLECT = ROOT / "tools" / "e5" / "collect_evidence.sh"
KEY = b"synthetic deadline supervisor key, test only"


def _service(text: str) -> dict[str, list[str]]:
    """The [Service] section's settings (every value of a repeated key)."""
    found: dict[str, list[str]] = {}
    section = None
    joined = re.sub(r"\\\n\s*", " ", text)  # continuation lines
    for raw in joined.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            section = line
            continue
        if section == "[Service]" and "=" in line:
            key, value = line.split("=", 1)
            found.setdefault(key, []).append(value)
    return found


def _installed() -> str:
    """The template as E-5's setup writes it (its own sed expressions)."""
    script = SETUP.read_text()
    block = script[script.index("sed \\\n") : script.index('> "/etc/systemd/system/$UNIT"')]
    text = UNIT.read_text()
    for expr in re.findall(r'-e "(s#[^"]*)"', block):
        _, pattern, replacement, _ = expr.split("#")
        replacement = replacement.replace("$OPT", "/opt/agent-core").replace("$P2_UID", "1001")
        text = re.sub(pattern, replacement, text, flags=re.MULTILINE)
    return text


def test_the_approved_stop_settings_are_in_the_template() -> None:
    service = _service(UNIT.read_text())
    assert service["KillMode"] == ["control-group"]
    assert service["KillSignal"] == ["SIGKILL"]
    assert service["TimeoutStopSec"] == ["2s"]


def test_kill_mode_and_the_stop_signal_agree() -> None:
    service = _service(UNIT.read_text())
    assert service["KillMode"] == ["control-group"]  # every process of the cgroup
    assert service.get("SendSIGKILL", ["yes"]) == ["yes"]  # the final kill is not turned off
    assert service.get("FinalKillSignal", ["SIGKILL"]) == ["SIGKILL"]
    for key in ("ExecStop", "ExecStopPost", "RestartKillSignal"):
        assert key not in service  # nothing else decides how it is stopped


def test_the_stop_timeout_is_the_supervisors_own_confirmation_time() -> None:
    confirm_ms = inspect.signature(Supervisor.__init__).parameters["confirm_ms"].default
    assert confirm_ms == 2_000
    timeout = _service(UNIT.read_text())["TimeoutStopSec"][0]
    assert timeout == f"{confirm_ms // 1000}s"


def test_e5_setup_installs_the_stop_settings_unchanged_and_checks_them() -> None:
    template, installed = _service(UNIT.read_text()), _service(_installed())
    for key in ("KillMode", "KillSignal", "TimeoutStopSec", "SendSIGKILL", "FinalKillSignal"):
        assert installed.get(key) == template.get(key), key
    assert installed["RestartSec"] == ["3"]  # the one intended change (E-5's restart checks)
    script = SETUP.read_text()
    for line in ("KillMode=control-group", "KillSignal=SIGKILL", "TimeoutStopSec=2s"):
        assert line in script  # setup_host refuses a unit without them


def test_the_privilege_separation_is_kept() -> None:
    service = _service(_installed())
    assert service["User"] == ["agentcore-ds"]
    assert service["Group"] == ["agentcore-ds"]
    assert service["CapabilityBoundingSet"] == [""]
    assert service["AmbientCapabilities"] == [""]
    assert service["NoNewPrivileges"] == ["yes"]
    assert service["Delegate"] == ["yes"]
    assert service["PrivateNetwork"] == ["yes"]
    assert service["RestrictAddressFamilies"] == ["AF_UNIX"]
    assert "--cgroup-layout a1-parent" in service["ExecStart"][0]  # A1, not A2
    assert "root" not in service["User"]


def test_the_evidence_records_the_effective_stop_settings() -> None:
    collect = COLLECT.read_text()
    unit_show = collect[
        collect.index("unit_show() {") : collect.index("}", collect.index("unit_show() {"))
    ]
    for prop in ("KillMode", "KillSignal", "TimeoutStopUSec", "SendSIGKILL"):
        assert f"-p {prop}" in unit_show


WRITER = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[3])
from agent_core_supervisor.record import SupervisorRecord
record = SupervisorRecord.open(Path(sys.argv[1]), sys.argv[2].encode())
i = 0
while True:
    record.append({"kind": "reserve", "receipt_id": f"rcp_{i}", "target": f"r-{i}",
                   "boot_id": "b", "at_boot_ms": i, "start_by_boot_ms": i + 10_000})
    print(i, flush=True)  # acknowledged: the line and its head are synced
    i += 1
"""


def test_a_sigkill_while_writing_the_record_loses_no_acknowledged_line(tmp_path: Path) -> None:
    """What KillSignal=SIGKILL now does at every stop: the writer is killed at
    an arbitrary point. Every acknowledged line is there on open; a partial
    line is cut, never trusted; nothing else is accepted."""
    path = tmp_path / "deadline-supervisor.log"
    SupervisorRecord.create(path, KEY).close()
    script = tmp_path / "writer.py"
    script.write_text(WRITER)
    for attempt in range(3):
        child = subprocess.Popen(
            [sys.executable, str(script), str(path), KEY.decode(), str(ROOT / "src")],
            stdout=subprocess.PIPE,
            text=True,
        )
        assert child.stdout is not None
        acknowledged = -1
        deadline = time.monotonic() + 30
        while acknowledged < 20 * (attempt + 1) and time.monotonic() < deadline:
            line = child.stdout.readline()
            if line:
                acknowledged = int(line)
        os.kill(child.pid, signal.SIGKILL)
        child.wait(timeout=10)
        child.stdout.close()
        try:
            record = SupervisorRecord.open(path, KEY)
        except SupervisorRecordError as exc:  # pragma: no cover - would be a regression
            raise AssertionError(f"the record is not usable after a SIGKILL: {exc}") from exc
        receipts = {e["receipt_id"] for e in record.entries if e.get("kind") == "reserve"}
        record.close()
        assert {f"rcp_{i}" for i in range(acknowledged + 1)} <= receipts
