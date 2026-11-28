"""E-5 helpers for the ``e5`` tests (D22): run a probe as another OS user,
read systemd's view of a unit, and the paths the E-5 job provides.

Only used on a conforming host inside the disposable E-5 runner
(``tools/e5/setup_host.sh``); the ``e5`` tests are deselected elsewhere.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

P1, P2, DS = "agentcore-p1", "agentcore-p2", "agentcore-ds"


def env(name: str) -> str:
    return os.environ[f"AGENTCORE_E5_{name}"]


def repo() -> Path:
    return Path(env("REPO"))


def python() -> str:
    return env("PYTHON")


def workdir(name: str) -> Path:
    path = Path(env("WORKDIR")) / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def _probe_env() -> dict[str, str]:
    keep = {k: v for k, v in os.environ.items() if k.startswith("AGENTCORE_E5_")}
    return {
        "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
        "PYTHONPATH": f"{repo() / 'src'}:{repo() / 'tests'}",
        **keep,
    }


def as_user(user: str, *args: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    """Run ``e5_probe.py <args>`` as ``user`` (its own groups only)."""
    return subprocess.run(
        [
            "setpriv",
            f"--reuid={user}",
            f"--regid={user}",
            "--init-groups",
            "--inh-caps=-all",
            "--bounding-set=-all",
            "env",
            "-i",
            *(f"{k}={v}" for k, v in _probe_env().items()),
            python(),
            str(repo() / "tests" / "support" / "e5_probe.py"),
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def probe_json(user: str, *args: str) -> dict[str, Any]:
    done = as_user(user, *args)
    if done.returncode != 0:
        raise AssertionError(f"probe {args[0]} as {user} failed: {done.stderr[-2_000:]}")
    found: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return found


def as_user_code(user: str, code: str) -> subprocess.CompletedProcess[str]:
    """Run a short Python snippet as ``user`` (stdlib only)."""
    return subprocess.run(
        [
            "setpriv",
            f"--reuid={user}",
            f"--regid={user}",
            "--init-groups",
            "--inh-caps=-all",
            "--bounding-set=-all",
            python(),
            "-I",
            "-c",
            code,
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def systemctl_show(unit: str, *props: str) -> dict[str, str]:
    done = subprocess.run(
        ["systemctl", "show", unit, *(f"--property={p}" for p in props)],
        capture_output=True,
        text=True,
        check=True,
    )
    return dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)


def proc_status(pid: int) -> dict[str, str]:
    lines = Path(f"/proc/{pid}/status").read_text().splitlines()
    return {k: v.strip() for k, _, v in (line.partition(":") for line in lines)}
