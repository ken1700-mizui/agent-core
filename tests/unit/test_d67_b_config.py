"""D67-B (D66-09 environment and capability validation): permanent
regressions. Synthetic file trees and documents only; the setup script is
never executed."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

import pytest

from support import e6_capabilities as cap
from support import e6_environment as env

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = json.loads((ROOT / "deploy" / "e6" / "environment.example.json").read_text())


def _real() -> dict[str, Any]:
    doc: dict[str, Any] = copy.deepcopy(TEMPLATE)
    doc["environment_id"] = "env-synthetic-1"
    doc["users"] = {"p1": "agentcore-p1", "p2": "agentcore-p2", "ds": "agentcore-ds"}
    doc["cgroup"]["delegated"] = "system.slice/agentcore-ds.service"
    doc["apparmor"]["profile"] = "agentcore-sandbox"
    doc["docker"].update(userns_remap="agentcore-remap", version="synthetic-version")
    doc["limits"].update(vm_cpus=2, vm_memory_bytes=4 << 30, max_pids=4096, disk_bytes=20 << 30)
    doc["trace"]["instance"] = "agentcore-e6"
    doc["emergency_stop"].update(mechanism="synthetic external stop", max_run_s=600)
    doc["vm_lifetime"]["procedure_sha256"] = "ab" * 32
    doc["evidence"].update(storage="synthetic storage", approval_ref="synthetic approval")
    return doc


# ---------------------------------------------------------------- capabilities


def test_d66_09_an_ancestor_link_never_reads_outside_the_root(tmp_path: Path) -> None:
    """The D66 counterexample: ``root/etc`` linked elsewhere read the
    outside ``os-release``."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "os-release").write_text('ID=evil\nVERSION_ID="9"\n')
    root = tmp_path / "root"
    root.mkdir()
    (root / "etc").symlink_to(outside)
    assert cap.os_release(root) == {}
    assert cap.environment_facts(root)["os_id"] is None


def test_d66_09_a_deeper_ancestor_link_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "proc" / "sys" / "kernel").mkdir(parents=True)
    (root / "proc" / "sys" / "kernel" / "osrelease").write_text("6.8.0\n")
    outside = tmp_path / "tracing"
    outside.mkdir()
    (outside / "available_events").write_text("signal:signal_generate\n")
    (root / "sys" / "kernel").mkdir(parents=True)
    (root / "sys" / "kernel" / "tracing").symlink_to(outside)
    assert cap.pf01(root) is None


def test_d66_09_contained_plain_files_are_still_read(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "os-release").write_text('ID=ubuntu\nVERSION_ID="24.04"\n')
    assert cap.os_release(root) == {"ID": "ubuntu", "VERSION_ID": "24.04"}


def test_d66_09_a_special_file_is_never_read(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "proc" / "1").mkdir(parents=True)
    os.mkfifo(root / "proc" / "1" / "comm")  # would block if read
    assert cap.environment_facts(root)["pid1"] is None


@pytest.mark.parametrize("content", [b"\xff\xfe not utf-8", b"x" * ((1 << 20) + 1)])
def test_d66_09_reads_are_bounded_and_strict(tmp_path: Path, content: bytes) -> None:
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "os-release").write_bytes(content)
    assert cap.os_release(root) == {}


PID = 4242  # D117 (T18-F5): the discovering process in the fake root


def _mount_root(tmp_path: Path) -> Path:
    """A fake root with ``proc/<PID>/mountinfo`` and the ``ns/mnt`` links of
    ``<PID>`` and PID 1 in one namespace (D117: never ``proc/self``)."""
    root = tmp_path / "root"
    (root / "proc" / str(PID)).mkdir(parents=True)
    (root / "proc" / str(PID) / "mountinfo").write_text(
        "30 1 0:26 / /sys/fs/cgroup rw - cgroup2 cgroup2 rw\n"
    )
    for pid in (PID, 1):
        (root / "proc" / str(pid) / "ns").mkdir(parents=True)
        (root / "proc" / str(pid) / "ns" / "mnt").symlink_to("mnt:[4026531841]")
    return root


@pytest.mark.parametrize("delegated", ["../escape", "/abs/path", "a//b", "a/./b", "", "a/../b"])
def test_d66_09_the_delegated_path_must_be_contained(tmp_path: Path, delegated: str) -> None:
    root = _mount_root(tmp_path)
    assert cap.pf02(root, delegated, pid=PID) is None


def test_d66_09_a_linked_delegated_cgroup_is_not_its_kill_file(tmp_path: Path) -> None:
    root = _mount_root(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "cgroup.kill").write_text("")
    (root / "sys" / "fs" / "cgroup").mkdir(parents=True)
    (root / "sys" / "fs" / "cgroup" / "ds").symlink_to(elsewhere)
    found = cap.pf02(root, "ds", pid=PID)
    assert found is not None
    assert found["cgroup_kill"] is False
    assert found["delegated_owner"] is None  # D117: a link is not the directory
    (root / "sys" / "fs" / "cgroup" / "ds").unlink()
    (root / "sys" / "fs" / "cgroup" / "ds").mkdir()
    (root / "sys" / "fs" / "cgroup" / "ds" / "cgroup.kill").write_text("")
    assert cap.pf02(root, "ds", pid=PID) == {
        **found,
        "cgroup_kill": True,
        "delegated_owner": os.getuid(),
    }


def test_d66_09_contradictory_or_oversized_adapter_text_is_no_fact() -> None:
    assert cap.pf03("InvocationID=a\nInvocationID=b\n") is None
    assert cap.pf03("Restart=always\n" + "x=" + "y" * (1 << 20)) is None
    assert cap.pf05("{" + " " * (1 << 20) + "}") is None


# ---------------------------------------------------------------- environment


def test_d66_09_the_template_loads_and_is_never_real() -> None:
    assert env.load_environment(TEMPLATE)["limits"]["vm_cpus"] == 0
    with pytest.raises(env.EnvironmentConfigError, match="placeholder"):
        env.require_real(TEMPLATE)


def test_d66_09_a_real_configuration_is_accepted() -> None:
    assert len(env.config_digest(_real())) == 64


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("limits", "vm_cpus", True),  # the D66 counterexample: bool as a number
        ("limits", "vm_memory_bytes", -1.5),  # negative and fractional
        ("emergency_stop", "max_run_s", float("inf")),  # infinite
        ("emergency_stop", "max_run_s", float("nan")),
        ("emergency_stop", "max_run_s", -1),
        ("emergency_stop", "max_run_s", "600"),  # text, not a number
        ("limits", "max_pids", 2.5),  # a count is whole
        ("limits", "disk_bytes", 2**64),  # cannot be represented
        ("limits", "vm_cpus", None),
        ("users", "p1", ""),  # empty
        ("users", "p1", "Bad User"),
        ("docker", "version", "1.0\n"),  # a control character
        ("cgroup", "delegated", "../escape"),
        ("trace", "tracefs", "sys/kernel/tracing"),  # not absolute
        ("trace", "instance", "a/b"),
        ("vm_lifetime", "procedure_sha256", "not-a-digest"),
        ("trace", "record_tgid", 1),  # a fixed bool given as an int
    ],
)
def test_d66_09_each_field_is_typed(section: str, key: str, value: Any) -> None:
    doc = _real()
    doc[section][key] = value
    with pytest.raises(env.EnvironmentConfigError):
        env.require_real(doc)


def test_d66_09_a_missing_or_extra_field_is_refused() -> None:
    doc = _real()
    del doc["limits"]["max_pids"]
    with pytest.raises(env.EnvironmentConfigError):
        env.load_environment(doc)
    doc = _real()
    doc["limits"]["extra"] = 1
    with pytest.raises(env.EnvironmentConfigError):
        env.load_environment(doc)


def test_d66_09_a_placeholder_left_in_a_real_configuration_is_refused() -> None:
    doc = _real()
    doc["evidence"]["approval_ref"] = "<owner approval reference>"
    with pytest.raises(env.EnvironmentConfigError, match="placeholder"):
        env.require_real(doc)


def test_d66_09_discovery_stays_apart_and_nothing_is_executed() -> None:
    """Discovery returns facts only; neither module can run a command; the
    setup script is a file that is never executed here."""
    for module in (cap, env):
        source = Path(str(module.__file__)).read_text()
        assert "subprocess" not in source
        assert "os.system" not in source
    script = ROOT / "tools" / "e6" / "prepare_vm.sh"
    assert script.is_file()
