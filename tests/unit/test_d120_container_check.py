"""D120 (C02 T11-F3): the comparison before a start refuses every container
that is not the profile's.

C02 found (A ``099006f``; the same code up to D119): ``DockerSandbox._verify``
(the basis of CONTAINED) let all of these through -- a read-only bind of the
host's ``/`` (``HostConfig.Mounts``), a read-only bind of
``/var/run/docker.sock``, ``DeviceCgroupRules``, ``DeviceRequests``, emptied
``MaskedPaths``/``ReadonlyPaths``, ``Sysctls``, another ``Runtime``,
``VolumesFrom``. Privileged and a read-write volume were refused.

Since D120 the inspected container must have exactly the approved staged
input as its only mount (``/in``, read-only, from the staging area; none
without an input), none of ``HostConfig.Mounts``, ``DeviceCgroupRules``,
``DeviceRequests``, ``Sysctls`` or ``VolumesFrom``, the default runtime
(``runc``), and ``MaskedPaths``/``ReadonlyPaths`` that keep every path of the
daemon's default spec (a list that is missing counts as loosened). The
container is removed and the start refused otherwise.

An in-memory Docker API only (``support.fake_docker_api``); no daemon.
"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import ReceiptId, SiteId
from agent_core_broker.docker_api import DockerError
from agent_core_broker.docker_backend import (
    _CHECKS,
    Diagnosis,
    DockerProfile,
    DockerSandbox,
    program_ref,
)
from support.fake_docker_api import DAEMON_MASKED, DAEMON_READONLY, FakeDockerAPI

PROFILE = DockerProfile(image_digest="busybox@sha256:" + "a" * 64, image_id="sha256:" + "b" * 64)
_SEQ = itertools.count(1)


def _sandbox(tmp_path: Path) -> tuple[DockerSandbox, FakeDockerAPI]:
    staging = tmp_path / "staging"
    staging.mkdir(exist_ok=True)
    api = FakeDockerAPI(PROFILE.image_id)
    sandbox = DockerSandbox(api, PROFILE, staging)  # type: ignore[arg-type]
    sandbox.diagnosis = Diagnosis(dict.fromkeys(_CHECKS, True), {})
    return sandbox, api


def _create(sandbox: DockerSandbox, *, input_dir: Path | None = None) -> str:
    n = next(_SEQ)
    receipt = ReceiptId.compose(SiteId("devd120"), 1_700_000_000_000 + n, n)
    extra: dict[str, Any] = {} if input_dir is None else {"input_dir": input_dir}
    return sandbox.create(receipt, program_ref("diag.sleep"), 1_000, **extra)


HOST_ROOT_RO = {"Type": "bind", "Source": "/", "Destination": "/host", "RW": False}
SOCKET_RO = {
    "Type": "bind",
    "Source": "/var/run/docker.sock",
    "Destination": "/d.sock",
    "RW": False,
}

# C02's cases (T11-F3), then the ones the same rules close.
CASES: dict[str, dict[str, Any]] = {
    "read-only bind of host / via HostConfig.Mounts": {
        "HostConfig": {
            "Mounts": [{"Type": "bind", "Source": "/", "Target": "/host", "ReadOnly": True}]
        },
        "Mounts": [HOST_ROOT_RO],
    },
    "HostConfig.Mounts alone": {
        "HostConfig": {
            "Mounts": [{"Type": "bind", "Source": "/", "Target": "/host", "ReadOnly": True}]
        }
    },
    "read-only bind of /var/run/docker.sock": {"Mounts": [SOCKET_RO]},
    "read-only bind of host /": {"Mounts": [HOST_ROOT_RO]},
    "DeviceCgroupRules allow all": {"HostConfig": {"DeviceCgroupRules": ["a *:* rwm"]}},
    "DeviceRequests (gpu)": {"HostConfig": {"DeviceRequests": [{"Driver": "nvidia", "Count": -1}]}},
    "MaskedPaths emptied": {"HostConfig": {"MaskedPaths": [], "ReadonlyPaths": []}},
    "MaskedPaths emptied alone": {"HostConfig": {"MaskedPaths": []}},
    "ReadonlyPaths emptied alone": {"HostConfig": {"ReadonlyPaths": []}},
    "MaskedPaths without /proc/kcore": {
        "HostConfig": {"MaskedPaths": [p for p in DAEMON_MASKED if p != "/proc/kcore"]}
    },
    "ReadonlyPaths without /proc/sys": {
        "HostConfig": {"ReadonlyPaths": [p for p in DAEMON_READONLY if p != "/proc/sys"]}
    },
    "MaskedPaths not reported": {"HostConfig": {"MaskedPaths": None}},
    "Sysctls set": {"HostConfig": {"Sysctls": {"kernel.shm_rmid_forced": "0"}}},
    "Runtime other": {"HostConfig": {"Runtime": "some-other-runtime"}},
    "Runtime not reported": {"HostConfig": {"Runtime": None}},
    "VolumesFrom": {"HostConfig": {"VolumesFrom": ["other:ro"]}},
    # a Mounts answer that cannot be read is never taken for "no mount"
    "Mounts not a list": {"Mounts": "/:/host:ro"},
    "Mounts of strings": {"Mounts": ["/:/host:ro"]},
    # C02's two that were already refused
    "Privileged true": {"HostConfig": {"Privileged": True}},
    "rw volume mount": {
        "Mounts": [{"Type": "volume", "Source": "v", "Destination": "/v", "RW": True}]
    },
}


@pytest.mark.parametrize("name", list(CASES))
def test_t11_f3_a_container_that_differs_is_refused_and_removed(tmp_path: Path, name: str) -> None:
    sandbox, api = _sandbox(tmp_path)
    api.inspect_patch = CASES[name]
    with pytest.raises(DockerError, match="differs from the profile"):
        _create(sandbox)
    assert api.containers == {}  # removed, never started
    assert sandbox._ids == {}


def test_t11_f3_the_profiles_container_passes(tmp_path: Path) -> None:
    sandbox, api = _sandbox(tmp_path)
    cid = _create(sandbox)
    assert cid in api.containers


def test_t11_f3_more_masked_paths_than_the_default_pass(tmp_path: Path) -> None:
    """Tighter than the default (an extra masked path) is not loosened."""
    sandbox, api = _sandbox(tmp_path)
    api.inspect_patch = {"HostConfig": {"MaskedPaths": [*DAEMON_MASKED, "/proc/extra"]}}
    assert _create(sandbox) in api.containers


def _staged(sandbox: DockerSandbox) -> Path:
    staged = sandbox.staging / "in-0123"
    staged.mkdir()
    return staged


def test_t11_f3_the_approved_staged_input_is_the_only_mount(tmp_path: Path) -> None:
    sandbox, api = _sandbox(tmp_path)
    staged = _staged(sandbox)
    assert _create(sandbox, input_dir=staged) in api.containers


@pytest.mark.parametrize(
    "mounts",
    [
        # another source (not the staged input) at /in
        [{"Type": "bind", "Source": "/etc", "Destination": "/in", "RW": False}],
        # the staged input writable
        "rw",
        # the staged input at another place
        "elsewhere",
        # the staged input and one more read-only bind
        "plus-socket",
        # no mount at all though the input was approved
        [],
    ],
    ids=["other-source", "rw", "elsewhere", "plus-socket", "missing"],
)
def test_t11_f3_a_mount_other_than_the_staged_input_is_refused(tmp_path: Path, mounts: Any) -> None:
    sandbox, api = _sandbox(tmp_path)
    staged = _staged(sandbox)
    mine = {"Type": "bind", "Source": str(staged), "Destination": "/in", "RW": False}
    if mounts == "rw":
        mounts = [{**mine, "RW": True}]
    elif mounts == "elsewhere":
        mounts = [{**mine, "Destination": "/data"}]
    elif mounts == "plus-socket":
        mounts = [mine, SOCKET_RO]
    api.inspect_patch = {"Mounts": mounts}
    with pytest.raises(DockerError, match="differs from the profile"):
        _create(sandbox, input_dir=staged)
    assert api.containers == {}


def test_t11_f3_a_mount_without_an_approved_input_is_refused(tmp_path: Path) -> None:
    """No input was approved: even a read-only bind of a staged directory is
    refused."""
    sandbox, api = _sandbox(tmp_path)
    staged = _staged(sandbox)
    api.inspect_patch = {
        "Mounts": [{"Type": "bind", "Source": str(staged), "Destination": "/in", "RW": False}]
    }
    with pytest.raises(DockerError, match="differs from the profile"):
        _create(sandbox)
