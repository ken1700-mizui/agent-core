"""D119 (P117 F3, F6; F5: the survivors V01, V02, V07, V08, V09 and V10).

- F3: ``systemd-detect-virt`` without ``--vm`` names the CONTAINER inside one
  (``docker`` in the build container), and that name passed as a virtual
  machine. Since D119 the script asks ``systemd-detect-virt --vm`` and
  ``prepare_check`` refuses every container name of systemd-detect-virt(1).
- F6: ``/etc/machine-id`` as a FIFO blocked the check in ``open``. Since D119
  the identity files are opened non-blocking and read only when regular.
- V01: the virtualization name is lower case only. V02: an identity file of
  exactly ``MAX_IDENTITY_BYTES`` is read (the bound is inclusive). V07: no
  link is followed in the DIRECTORIES of an identity file either.
- V08, V09, V10: the script is RUN (``--apply`` stays unimplemented): a failed
  config check stops even the dry run before its plan; a failed host check
  stops ``--apply`` at once; the virtualization comes from
  ``systemd-detect-virt --vm``. ``id`` and ``systemd-detect-virt`` are fakes
  on ``PATH`` (``id -u`` prints 0, so the host check is reached as any UID);
  the host check reads this host's real files and always refuses here (no
  approval reference is given): nothing is prepared.

Fake roots and fake commands only.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from e6 import prepare_check as pc

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "deploy" / "e6" / "environment.example.json"
SCRIPT = ROOT / "tools" / "e6" / "prepare_vm.sh"
MACHINE_ID = b"0123456789abcdef0123456789abcdef\n"
PRODUCT_UUID = b"4c4c4544-0000-1000-8000-000000000000\n"
APPROVAL = "OWNER-E6-PREP-0001"
CONTAINER_NAMES = [
    "openvz", "lxc", "lxc-libvirt", "systemd-nspawn", "docker", "podman", "rkt", "wsl",
    "proot", "pouch", "container-other",
]  # fmt: skip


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


def _host_reasons(tmp_path: Path, virtualization: str) -> list[str]:
    loaded, record = pc.check_config(_filled(), _record())
    observed = pc.observe_host(_host(tmp_path), virtualization)
    return pc.check_host(loaded, record, observed, approval=APPROVAL)


# ------------------------------------------------------------------ F3, V01


@pytest.mark.parametrize("name", CONTAINER_NAMES)
def test_f3_a_container_is_never_a_virtual_machine(tmp_path: Path, name: str) -> None:
    reasons = _host_reasons(tmp_path, name)
    assert reasons == [f"not a virtual machine (systemd-detect-virt --vm: {name!r})"]
    config, host = _files(tmp_path, _filled(), _record())
    rc, message = pc.main(
        ["host", config, host, name + "\n"], root=_host(tmp_path / "b"),
        environ={pc.APPROVAL_VAR: APPROVAL},
    )  # fmt: skip
    assert rc == 1
    assert "not a virtual machine" in message


@pytest.mark.parametrize(
    "name", ["kvm", "qemu", "vmware", "microsoft", "amazon", "google", "kvm\n"]
)
def test_f3_a_virtual_machine_passes(tmp_path: Path, name: str) -> None:
    assert _host_reasons(tmp_path, name) == []


@pytest.mark.parametrize("name", ["KVM", "Kvm", "QEMU", "kvm-X"])
def test_v01_a_virtualization_name_is_lower_case(tmp_path: Path, name: str) -> None:
    assert _host_reasons(tmp_path, name) == [
        f"not a virtual machine (systemd-detect-virt --vm: {name!r})"
    ]


# ------------------------------------------------------------------ F6, V02, V07


def test_f6_a_fifo_identity_file_never_blocks_the_check(tmp_path: Path) -> None:
    """Run in a child with a deadline (before D119 its ``open`` blocked)."""
    root = _host(tmp_path)
    (root / "etc" / "machine-id").unlink()
    os.mkfifo(root / "etc" / "machine-id")
    config, host = _files(tmp_path, _filled(), _record())
    code = (
        "import sys; from pathlib import Path; "
        f"sys.path[:0] = [{str(ROOT / 'tools' / 'e6')!r}, {str(ROOT / 'tests')!r}]; "
        "import prepare_check as pc; "
        f"print(pc.main(['host', {config!r}, {host!r}, 'kvm'], root=Path({str(root)!r}), "
        f"environ={{pc.APPROVAL_VAR: {APPROVAL!r}}}))"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=20, check=False
    )
    assert done.returncode == 0, done.stderr
    assert "(1, 'E6_PREPARE_REFUSED: /etc/machine-id is not a regular file')" in done.stdout


def test_v02_an_identity_file_of_exactly_the_bound_is_read(tmp_path: Path) -> None:
    exact = b"0" * pc.MAX_IDENTITY_BYTES
    root = _host(tmp_path, machine=exact)
    loaded, record = pc.check_config(_filled(), _record(machine_id=_sha(exact)))
    assert pc.check_host(loaded, record, pc.observe_host(root, "kvm"), approval=APPROVAL) == []
    (root / "etc" / "machine-id").write_bytes(exact + b"0")
    with pytest.raises(pc.PrepareRefusedError, match="larger than"):
        pc.observe_host(root, "kvm")


@pytest.mark.parametrize("linked", ["etc", "sys/class/dmi/id", "sys/class/dmi", "sys"])
def test_v07_no_directory_of_an_identity_file_is_followed(tmp_path: Path, linked: str) -> None:
    root = _host(tmp_path)
    real = root / linked
    moved = real.with_name(real.name + "-real")
    real.rename(moved)
    real.symlink_to(moved.name)  # the same files, one directory through a link
    with pytest.raises(pc.PrepareRefusedError, match="cannot be read"):
        pc.observe_host(root, "kvm")


# ------------------------------------------------------------------ the script run


def _fake_bin(tmp_path: Path) -> tuple[Path, Path]:
    """``id`` (``-u`` prints 0) and ``systemd-detect-virt`` (logs its
    arguments; ``--vm`` prints ``none`` -- not a VM --, alone ``docker``)."""
    bin_dir, log = tmp_path / "bin", tmp_path / "virt.log"
    bin_dir.mkdir()
    (bin_dir / "id").write_text(
        '#!/bin/sh\nif [ "$1" = "-u" ]; then echo 0; else exec /usr/bin/id "$@"; fi\n'
    )
    (bin_dir / "systemd-detect-virt").write_text(
        f'#!/bin/sh\necho "args:$*" >> {log}\n'
        'if [ "$1" = "--vm" ]; then echo none; exit 1; fi\necho docker\n'
    )
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    return bin_dir, log


def _run(tmp_path: Path, doc: Any, record: Any, *extra: str) -> subprocess.CompletedProcess[str]:
    bin_dir, _ = _fake_bin(tmp_path)
    config, host = _files(tmp_path, doc, record)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "PYTHON": sys.executable, "HOME": str(tmp_path)}
    return subprocess.run(
        ["bash", str(SCRIPT), config, host, *extra],
        capture_output=True, text=True, timeout=60, env=env, check=False,
    )  # fmt: skip


def test_the_script_dry_run_prints_its_plan_and_changes_nothing(tmp_path: Path) -> None:
    done = _run(tmp_path, _filled(), _record())
    assert done.returncode == 0, done.stderr
    assert "E-6 preparation plan (dry run):" in done.stdout
    assert done.stdout.rstrip().endswith("dry run only: nothing was changed")
    assert not (tmp_path / "virt.log").exists()  # nothing is probed in a dry run


@pytest.mark.parametrize(
    ("doc", "record", "why"),
    [
        (
            {**_filled(), "users": {"p1": "<p1>", "p2": "agentcore-p2", "ds": "agentcore-ds"}},
            _record(),
            "placeholder",
        ),
        (_filled(), _record(environment_id="vm-e6-2"), "not 'vm-e6-1'"),
        (_filled(), [_record()], "not exactly"),
    ],
)
def test_v09_a_failed_config_check_stops_even_the_dry_run(
    tmp_path: Path, doc: Any, record: Any, why: str
) -> None:
    done = _run(tmp_path, doc, record)
    assert done.returncode == 1
    assert "plan" not in done.stdout  # stopped before the plan
    assert done.stderr.startswith("E6_PREPARE_REFUSED:")
    assert why in done.stderr


def test_v08_v10_a_failed_host_check_stops_apply_at_once(tmp_path: Path) -> None:
    done = _run(tmp_path, _filled(), _record(), "--apply")
    assert done.returncode == 1
    refusals = [line for line in done.stderr.splitlines() if line.startswith("E6_PREPARE_REFUSED:")]
    assert len(refusals) == 1, done.stderr  # the host check's; no later guard ran
    for later in ("not Ubuntu", "no owner approval", "systemd is not PID 1", "not implemented"):
        assert later not in done.stderr
    # the virtualization comes from ``systemd-detect-virt --vm`` (F3, V10)
    assert (tmp_path / "virt.log").read_text() == "args:--vm\n"


def test_the_script_refuses_apply_for_a_non_root_user(tmp_path: Path) -> None:
    bin_dir, log = _fake_bin(tmp_path)
    (bin_dir / "id").write_text("#!/bin/sh\necho 1000\n")
    config, host = _files(tmp_path, _filled(), _record())
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "PYTHON": sys.executable, "HOME": str(tmp_path)}
    done = subprocess.run(
        ["bash", str(SCRIPT), config, host, "--apply"],
        capture_output=True, text=True, timeout=60, env=env, check=False,
    )  # fmt: skip
    assert done.returncode == 1
    assert done.stderr.strip() == "E6_PREPARE_REFUSED: not root"
    assert not log.exists()
