"""D117 (C02 T18-F6; W51 3.2 item 1): ``prepare_vm.sh`` binds the host to the
approved environment before anything else.

Before D117 the script's only configuration check was ``grep -q '<'`` (a
filled template whose bounds were still zero passed it), and its host
guards (root, Ubuntu 24.04, a non-empty approval reference, systemd as PID 1)
passed on any Ubuntu 24.04 machine, the owner's PC included.

Since D117 the checks are in ``tools/e6/prepare_check.py``:

- ``config``: the configuration must pass ``e6_environment.require_real``,
  and the operator's host record (written OUTSIDE the VM at build time,
  W50 BC-1: the SHA-256 of the VM's ``/etc/machine-id`` and
  ``/sys/class/dmi/id/product_uuid``) must be exactly in shape and name the
  configuration's ``environment_id``. Run before the plan, in a dry run too.
- ``host`` (``--apply`` only, before any other host guard): the SHA-256 of
  the two files must equal the record's, ``systemd-detect-virt`` must name a
  virtual machine (not ``none``, not empty), and the approval reference must
  equal the configuration's ``evidence.approval_ref``. Any mismatch refuses
  the whole preparation.

``--apply`` stays unimplemented. The script itself is never executed here;
the checker runs on FAKE roots only.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from e6 import prepare_check as pc
from support import e6_environment as env

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "deploy" / "e6" / "environment.example.json"
SCRIPT = ROOT / "tools" / "e6" / "prepare_vm.sh"
MACHINE_ID = b"0123456789abcdef0123456789abcdef\n"
PRODUCT_UUID = b"4c4c4544-0000-1000-8000-000000000000\n"
APPROVAL = "OWNER-E6-PREP-0001"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _filled() -> dict[str, Any]:
    doc: dict[str, Any] = json.loads(TEMPLATE.read_text())
    doc["environment_id"] = "vm-e6-1"
    doc["users"] = {"p1": "agentcore-p1", "p2": "agentcore-p2", "ds": "agentcore-ds"}
    doc["cgroup"]["delegated"] = "agentcore.slice"
    doc["apparmor"]["profile"] = "agentcore-synthetic"
    doc["docker"].update(userns_remap="agentcore-remap", version="synthetic")
    doc["limits"].update(vm_cpus=2, vm_memory_bytes=1 << 30, max_pids=256, disk_bytes=1 << 30)
    doc["trace"]["instance"] = "agentcore"
    doc["emergency_stop"].update(mechanism="synthetic", max_run_s=600)
    doc["vm_lifetime"]["procedure_sha256"] = "0" * 64
    doc["evidence"].update(storage="synthetic", approval_ref=APPROVAL)
    return doc


def _record(**change: Any) -> dict[str, Any]:
    return {
        "environment_id": "vm-e6-1",
        "machine_id": _sha(MACHINE_ID),
        "product_uuid": _sha(PRODUCT_UUID),
        "source": "build record BC-1 (synthetic)",
        **change,
    }


def _host(tmp_path: Path, *, machine: bytes = MACHINE_ID, uuid: bytes = PRODUCT_UUID) -> Path:
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "machine-id").write_bytes(machine)
    (root / "sys" / "class" / "dmi" / "id").mkdir(parents=True)
    (root / "sys" / "class" / "dmi" / "id" / "product_uuid").write_bytes(uuid)
    return root


def _files(tmp_path: Path, doc: Any, record: Any) -> tuple[str, str]:
    config, host = tmp_path / "environment.json", tmp_path / "host.json"
    config.write_text(json.dumps(doc))
    host.write_text(json.dumps(record))
    return str(config), str(host)


# ------------------------------------------------------------ the config check


def test_c02_a_filled_template_with_zero_bounds_is_refused(tmp_path: Path) -> None:
    """The C02 reproduction: no ``<`` left, the bounds still zero. Before
    D117 ``grep -q '<'`` accepted it; ``require_real`` refuses it."""
    doc = _filled()
    doc["limits"].update(vm_cpus=0, vm_memory_bytes=0, max_pids=0, disk_bytes=0)
    doc["emergency_stop"]["max_run_s"] = 0
    assert "<" not in json.dumps(doc)
    with pytest.raises(env.EnvironmentConfigError, match="placeholder"):
        pc.check_config(doc, _record())
    rc, message = pc.main(["config", *_files(tmp_path, doc, _record())])
    assert rc == 1
    assert message.startswith("E6_PREPARE_REFUSED:")
    assert "placeholder" in message


def test_a_real_configuration_and_its_host_record_pass_the_config_check(tmp_path: Path) -> None:
    loaded, record = pc.check_config(_filled(), _record())
    assert loaded["environment_id"] == record["environment_id"] == "vm-e6-1"
    assert pc.main(["config", *_files(tmp_path, _filled(), _record())]) == (0, "")


@pytest.mark.parametrize(
    "record",
    [
        _record(environment_id="vm-e6-2"),  # another environment's record
        _record(machine_id="0" * 63),
        _record(product_uuid="A" * 64),  # not lower-case hex
        _record(machine_id="AB" + _sha(MACHINE_ID)[2:]),  # upper-case hex
        _record(source=""),
        _record(source="a\nb"),
        _record(extra="x"),
        {k: v for k, v in _record().items() if k != "product_uuid"},
        _record(machine_id=None),
        [],
    ],
)
def test_a_host_record_not_exactly_for_this_environment_is_refused(record: Any) -> None:
    with pytest.raises(pc.PrepareRefusedError):
        pc.check_config(_filled(), record)


def test_unreadable_or_non_json_files_are_refused(tmp_path: Path) -> None:
    config, host = _files(tmp_path, _filled(), _record())
    Path(host).write_text("{not json")
    rc, message = pc.main(["config", config, host])
    assert rc == 1
    assert message.startswith("E6_PREPARE_REFUSED:")
    rc, message = pc.main(["config", config, str(tmp_path / "missing.json")])
    assert rc == 1
    assert message.startswith("E6_PREPARE_REFUSED:")
    assert pc.main(["config", config])[0] == 2  # usage


# ------------------------------------------------------------- the host check


def test_the_approved_host_passes(tmp_path: Path) -> None:
    root = _host(tmp_path)
    observed = pc.observe_host(root, "kvm\n")
    assert observed == {
        "machine_id": _sha(MACHINE_ID),
        "product_uuid": _sha(PRODUCT_UUID),
        "virtualization": "kvm",
    }
    loaded, record = pc.check_config(_filled(), _record())
    assert pc.check_host(loaded, record, observed, approval=APPROVAL) == []
    config, host = _files(tmp_path, _filled(), _record())
    assert pc.main(
        ["host", config, host, "kvm"], root=root, environ={pc.APPROVAL_VAR: APPROVAL}
    ) == (0, "")


@pytest.mark.parametrize(
    ("machine", "uuid", "reason"),
    [
        (b"ffffffffffffffffffffffffffffffff\n", PRODUCT_UUID, "machine-id"),  # another machine
        (MACHINE_ID, b"4c4c4544-ffff-1000-8000-000000000000\n", "product_uuid"),
        (MACHINE_ID.rstrip(b"\n"), PRODUCT_UUID, "machine-id"),  # the exact bytes are hashed
    ],
)
def test_another_host_is_refused(tmp_path: Path, machine: bytes, uuid: bytes, reason: str) -> None:
    """The owner's PC (or any other Ubuntu 24.04) is not the recorded VM."""
    root = _host(tmp_path, machine=machine, uuid=uuid)
    loaded, record = pc.check_config(_filled(), _record())
    reasons = pc.check_host(loaded, record, pc.observe_host(root, "kvm"), approval=APPROVAL)
    assert any(reason in r and "vm-e6-1" in r for r in reasons)
    config, host = _files(tmp_path, _filled(), _record())
    rc, message = pc.main(
        ["host", config, host, "kvm"], root=root, environ={pc.APPROVAL_VAR: APPROVAL}
    )
    assert rc == 1
    assert reason in message


@pytest.mark.parametrize("virtualization", ["none", "none\n", "", " ", "kvm\nnone"])
def test_a_host_that_is_not_a_virtual_machine_is_refused(
    tmp_path: Path, virtualization: str
) -> None:
    loaded, record = pc.check_config(_filled(), _record())
    observed = pc.observe_host(_host(tmp_path), virtualization)
    reasons = pc.check_host(loaded, record, observed, approval=APPROVAL)
    assert any("virtual machine" in r for r in reasons)


@pytest.mark.parametrize("approval", ["", "OWNER-E6-PREP-0002", APPROVAL + " ", None])
def test_the_approval_reference_must_be_the_configurations(
    tmp_path: Path, approval: str | None
) -> None:
    loaded, record = pc.check_config(_filled(), _record())
    observed = pc.observe_host(_host(tmp_path), "kvm")
    reasons = pc.check_host(loaded, record, observed, approval=approval)
    assert any("approval" in r for r in reasons)
    config, host = _files(tmp_path, _filled(), _record())
    environ = {} if approval is None else {pc.APPROVAL_VAR: approval}
    rc, _ = pc.main(["host", config, host, "kvm"], root=_host(tmp_path / "b"), environ=environ)
    assert rc == 1


@pytest.mark.parametrize("which", ["etc/machine-id", "sys/class/dmi/id/product_uuid"])
@pytest.mark.parametrize("kind", ["missing", "link", "directory", "oversized"])
def test_an_identity_file_that_cannot_be_read_as_a_file_is_refused(
    tmp_path: Path, which: str, kind: str
) -> None:
    root = _host(tmp_path)
    path = root / which
    path.unlink()
    if kind == "link":
        other = tmp_path / "elsewhere"
        other.write_bytes(MACHINE_ID if "machine" in which else PRODUCT_UUID)
        path.symlink_to(other)  # the same bytes behind a link: still refused
    elif kind == "directory":
        path.mkdir()
    elif kind == "oversized":
        path.write_bytes(b"0" * (pc.MAX_IDENTITY_BYTES + 1))
    with pytest.raises(pc.PrepareRefusedError):
        pc.observe_host(root, "kvm")
    config, host = _files(tmp_path, _filled(), _record())
    rc, message = pc.main(
        ["host", config, host, "kvm"], root=root, environ={pc.APPROVAL_VAR: APPROVAL}
    )
    assert rc == 1
    assert message.startswith("E6_PREPARE_REFUSED:")


def test_the_host_check_reports_every_mismatch(tmp_path: Path) -> None:
    root = _host(tmp_path, machine=b"x\n", uuid=b"y\n")
    loaded, record = pc.check_config(_filled(), _record())
    reasons = pc.check_host(loaded, record, pc.observe_host(root, "none"), approval="other")
    assert len(reasons) == 4


# ------------------------------------------------------------------ the script


def test_the_script_checks_before_its_plan_and_binds_the_host_first() -> None:
    """Static: the script is never executed. The config check precedes the
    plan (a dry run too); on ``--apply`` the host check is the first guard
    after root, and applying stays unimplemented."""
    text = SCRIPT.read_text()
    assert "grep -q '<'" not in text
    config_check = text.index('prepare_check.py" config "$CONFIG" "$HOST_RECORD"')
    plan_call = text.index("\nplan\n")
    apply_gate = text.index('if [ "$APPLY" != "--apply" ]')
    root_guard = text.index('fail "not root"')
    host_check = text.index('prepare_check.py" host "$CONFIG" "$HOST_RECORD" "$VIRT"')
    ubuntu = text.index('fail "not Ubuntu 24.04"')
    assert config_check < plan_call < apply_gate < root_guard < host_check < ubuntu
    assert "systemd-detect-virt" in text
    assert text.rstrip().endswith(
        'fail "applying is not implemented: every step needs the approved environment\'s facts"'
    )
