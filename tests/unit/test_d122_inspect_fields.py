"""D122 (P119 #7): the comparison before a start also reads the 17 fields
P119 found unchecked.

P119 found (A ``51b5fa9``; the same before D120): ``DockerSandbox._verify``
refused C02's eight cases and 31 more, but let these through when the
inspected container showed them: ``HostConfig.Capabilities``, ``GroupAdd``
(``0``, ``docker``), ``Ulimits``, ``OomScoreAdj -1000``, ``OomKillDisable``,
``ShmSize``, ``Cgroup``, ``CpusetCpus``/``CpuShares``, ``Annotations``,
``LogConfig none``, ``PublishAllPorts``, the top-level ``AppArmorProfile
unconfined``, ``Config.Cmd`` (another command, the ``timeout -s KILL``
wrapper gone), ``Config.Entrypoint``, ``Config.WorkingDir``,
``Config.Tty``/``OpenStdin``.

Since D122 each is compared: what the profile never asks for must be unset
(None, empty, 0 or False, as a daemon reports an unset field); the command
and the working directory must be the ones sent; the log driver must be a
local one (``json-file``, ``local``, ``journald``: no network sink); the
AppArmor profile must be the daemon's default (``docker-default``, or empty
on a host without AppArmor); ``ShmSize`` at most the daemon's default
(64 MiB). What a real daemon reports for these is unconfirmed (a check item
of the E-6 VM, D122 document). A field that is not reported is unset,
except ``Config.Cmd``, ``Config.WorkingDir`` and ``LogConfig``, which must be
reported.

An in-memory Docker API only (``support.fake_docker_api``); no daemon.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest

from agent_core_broker.docker_api import DockerError

m20 = importlib.import_module("test_d120_container_check")

MiB = 1 << 20

CASES: dict[str, dict[str, Any]] = {
    "Capabilities added": {"HostConfig": {"Capabilities": ["CAP_SYS_ADMIN"]}},
    "GroupAdd 0": {"HostConfig": {"GroupAdd": ["0"]}},
    "GroupAdd docker": {"HostConfig": {"GroupAdd": ["docker"]}},
    "Ulimits raised": {
        "HostConfig": {"Ulimits": [{"Name": "nofile", "Soft": 1 << 20, "Hard": 1 << 20}]}
    },
    "OomScoreAdj -1000": {"HostConfig": {"OomScoreAdj": -1000}},
    "OomKillDisable": {"HostConfig": {"OomKillDisable": True}},
    "ShmSize 8 GiB": {"HostConfig": {"ShmSize": 8 << 30}},
    "ShmSize not an int": {"HostConfig": {"ShmSize": "8g"}},
    "Cgroup of another container": {"HostConfig": {"Cgroup": "container:other"}},
    "CpusetCpus": {"HostConfig": {"CpusetCpus": "0-63"}},
    "CpuShares": {"HostConfig": {"CpuShares": 262144}},
    "Annotations": {"HostConfig": {"Annotations": {"io.kubernetes.cri.x": "y"}}},
    "LogConfig none": {"HostConfig": {"LogConfig": {"Type": "none", "Config": {}}}},
    "LogConfig to the network": {
        "HostConfig": {
            "LogConfig": {"Type": "syslog", "Config": {"syslog-address": "udp://203.0.113.1:514"}}
        }
    },
    "LogConfig not reported": {"HostConfig": {"LogConfig": None}},
    "PublishAllPorts": {"HostConfig": {"PublishAllPorts": True}},
    "AppArmorProfile unconfined": {"AppArmorProfile": "unconfined"},
    "AppArmorProfile another": {"AppArmorProfile": "my-profile"},
    "Config.Cmd another command": {"Config": {"Cmd": ["sh", "-c", "cat /in/*"]}},
    "Config.Cmd without the timeout": {"Config": {"Cmd": ["sh", "-c", "sleep 1"]}},
    "Config.Cmd not reported": {"Config": {"Cmd": None}},
    "Config.Entrypoint": {"Config": {"Entrypoint": ["/bin/sh"]}},
    "Config.WorkingDir another": {"Config": {"WorkingDir": "/"}},
    "Config.WorkingDir not reported": {"Config": {"WorkingDir": None}},
    "Config.Tty": {"Config": {"Tty": True}},
    "Config.OpenStdin": {"Config": {"OpenStdin": True}},
}


@pytest.mark.parametrize("name", list(CASES))
def test_p119_7_a_container_that_differs_is_refused_and_removed(
    tmp_path: Path, name: str
) -> None:
    sandbox, api = m20._sandbox(tmp_path)
    api.inspect_patch = CASES[name]
    with pytest.raises(DockerError, match="differs from the profile"):
        m20._create(sandbox)
    assert api.containers == {}  # removed, never started
    assert sandbox._ids == {}


# What a daemon reports for a field the profile leaves unset, or its own
# default: these pass.
PASSES: dict[str, dict[str, Any]] = {
    "unset fields reported as null": {
        "HostConfig": {
            "Capabilities": None, "GroupAdd": None, "Ulimits": None, "OomScoreAdj": None,
            "OomKillDisable": None, "Cgroup": None, "CpusetCpus": None, "CpuShares": None,
            "Annotations": None, "PublishAllPorts": None, "ShmSize": None,
        },
        "Config": {"Entrypoint": None, "Tty": None, "OpenStdin": None},
    },
    "unset fields reported empty": {
        "HostConfig": {
            "Capabilities": [], "GroupAdd": [], "Ulimits": [], "OomScoreAdj": 0,
            "OomKillDisable": False, "Cgroup": "", "CpusetCpus": "", "CpuShares": 0,
            "Annotations": {}, "PublishAllPorts": False, "ShmSize": 0,
        },
        "Config": {"Entrypoint": [], "Tty": False, "OpenStdin": False},
    },
    "the default shm size": {"HostConfig": {"ShmSize": 64 * MiB}},
    "a smaller shm size": {"HostConfig": {"ShmSize": 16 * MiB}},
    "AppArmor's default profile": {"AppArmorProfile": "docker-default"},
    "a host without AppArmor": {"AppArmorProfile": ""},
    "AppArmor not reported": {"AppArmorProfile": None},
    "the local log driver": {"HostConfig": {"LogConfig": {"Type": "local", "Config": {}}}},
    "the journald log driver": {"HostConfig": {"LogConfig": {"Type": "journald", "Config": {}}}},
    "json-file with a size cap": {
        "HostConfig": {"LogConfig": {"Type": "json-file", "Config": {"max-size": "10m"}}}
    },
}  # fmt: skip


@pytest.mark.parametrize("name", list(PASSES))
def test_p119_7_what_a_daemon_reports_for_an_unset_field_passes(
    tmp_path: Path, name: str
) -> None:
    sandbox, api = m20._sandbox(tmp_path)
    api.inspect_patch = PASSES[name]
    assert m20._create(sandbox) in api.containers


def test_p119_7_the_reported_command_is_the_one_sent(tmp_path: Path) -> None:
    """The fake reports the body it was given; ``Config.Cmd`` is the
    ``timeout -s KILL`` wrapper of the program (the comparison's reference
    is the body, not a constant)."""
    sandbox, api = m20._sandbox(tmp_path)
    cid = m20._create(sandbox)
    cmd = api.containers[cid]["body"]["Cmd"]
    assert cmd[:3] == ["timeout", "-s", "KILL"]
    assert api._inspect(api.containers[cid])["Config"]["Cmd"] == cmd
