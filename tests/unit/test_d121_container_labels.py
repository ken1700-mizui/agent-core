"""D121 (D120 decision 9): the refusal names which ``Mounts`` differs.

``_verify`` compares the container's ``Mounts`` (what Docker mounted) and
its ``HostConfig.Mounts`` (what was asked for). Before D121 (A ``51b5fa9``)
both were named ``Mounts``, so a container that differed in both was
refused with "Mounts,Mounts". Since D121 the second is
``HostConfig.Mounts``. The checks themselves are not changed.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest

from agent_core_broker.docker_api import DockerError

m120 = importlib.import_module("test_d120_container_check")  # its fixtures and cases
CASES: dict[str, dict[str, Any]] = m120.CASES


def _problems(tmp_path: Path, patch: dict[str, Any]) -> list[str]:
    sandbox, api = m120._sandbox(tmp_path)
    api.inspect_patch = patch
    with pytest.raises(DockerError, match="differs from the profile") as raised:
        m120._create(sandbox)
    assert api.containers == {}  # removed, never started
    return str(raised.value).split("the container differs from the profile: ", 1)[1].split(",")


def test_both_mounts_differ_and_each_is_named(tmp_path: Path) -> None:
    problems = _problems(tmp_path, CASES["read-only bind of host / via HostConfig.Mounts"])
    assert problems == ["Mounts", "HostConfig.Mounts"]


def test_only_the_asked_mounts_differ(tmp_path: Path) -> None:
    problems = _problems(tmp_path, CASES["HostConfig.Mounts alone"])
    assert problems == ["HostConfig.Mounts"]


def test_only_the_mounted_mounts_differ(tmp_path: Path) -> None:
    problems = _problems(tmp_path, {"Mounts": [m120.HOST_ROOT_RO]})
    assert problems == ["Mounts"]


@pytest.mark.parametrize("name", list(CASES))
def test_no_reason_is_named_twice(tmp_path: Path, name: str) -> None:
    problems = _problems(tmp_path, CASES[name])
    assert len(problems) == len(set(problems)), problems
