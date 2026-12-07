"""Weekend W6 (provisional): the environment template and the setup script.
The script is NEVER run: only parsed (``bash -n``) and read."""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from support import e6_environment as env

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "deploy" / "e6" / "environment.example.json"
SCRIPT = ROOT / "tools" / "e6" / "prepare_vm.sh"


def _template() -> dict[str, Any]:
    return dict(json.loads(TEMPLATE.read_text()))


def _filled() -> dict[str, Any]:
    doc = _template()
    doc["environment_id"] = "env-synthetic"
    doc["users"] = {"p1": "agentcore-p1", "p2": "agentcore-p2", "ds": "agentcore-ds"}
    doc["cgroup"]["delegated"] = "agentcore.slice"
    doc["apparmor"]["profile"] = "agentcore-synthetic"
    doc["docker"].update(userns_remap="agentcore-remap", version="synthetic")
    doc["limits"].update(vm_cpus=2, vm_memory_bytes=1 << 30, max_pids=256, disk_bytes=1 << 30)
    doc["trace"]["instance"] = "agentcore"
    doc["emergency_stop"].update(mechanism="synthetic", max_run_s=600)
    doc["vm_lifetime"]["procedure_sha256"] = "0" * 64
    doc["evidence"].update(storage="synthetic", approval_ref="synthetic")
    return doc


def test_the_template_loads_but_is_never_a_real_environment() -> None:
    doc = env.load_environment(_template())
    assert "environment_id" in env.placeholders(doc)
    with pytest.raises(env.EnvironmentConfigError, match="placeholder"):
        env.require_real(doc)
    with pytest.raises(env.EnvironmentConfigError):
        env.config_digest(doc)


def test_a_filled_configuration_has_a_stable_digest() -> None:
    digest = env.config_digest(_filled())
    assert len(digest) == 64
    assert env.config_digest(copy.deepcopy(_filled())) == digest
    changed = _filled()
    changed["limits"]["max_pids"] = 512
    assert env.config_digest(changed) != digest


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["os"].update(version_id="22.04"),
        lambda d: d["cgroup"].update(v1_mounts_allowed=True),
        lambda d: d["apparmor"].update(mode="complain"),
        lambda d: d["docker"].update(cgroup_driver="systemd"),
        lambda d: d["limits"].update(egress="allow"),
        lambda d: d["trace"].update(record_tgid=False),
        lambda d: d["users"].update(ds="agentcore-p1"),
        lambda d: d.pop("evidence"),
        lambda d: d["limits"].update(extra=1),
    ],
)
def test_the_fixed_requirements_hold(change: Any) -> None:
    doc = _filled()
    change(doc)
    with pytest.raises(env.EnvironmentConfigError):
        env.load_environment(doc)


def test_the_setup_script_parses_and_is_guarded() -> None:
    parsed = subprocess.run(  # bash -n parses only; nothing is executed
        ["bash", "-n", str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert parsed.returncode == 0, parsed.stderr
    text = SCRIPT.read_text()
    assert "set -euo pipefail" in text
    assert 'if [ "$APPLY" != "--apply" ]' in text  # a dry run by default
    # D117 (T18-F6): the ``grep '<'`` placeholder guard became prepare_check.py
    # (require_real and the host record; test_d117_prepare_vm checks it)
    for guard in (
        "not root",
        "not Ubuntu 24.04",
        "no owner approval reference",
        "no host record",
        'prepare_check.py" config',
        'prepare_check.py" host',
    ):
        assert guard in text
    assert text.rstrip().endswith(
        'fail "applying is not implemented: every step needs the approved environment\'s facts"'
    )
