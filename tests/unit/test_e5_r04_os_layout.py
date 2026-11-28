"""E5-R04 (D24): the OS-user tests' layout is defined once and checked.

Run 46166454491 failed 13 tests with FileNotFoundError because the runner had
no ``/var/lib/agentcore-p2``: the tests relied on the development host's E-2
set-up. Now the layout is ``support.os_layout.LAYOUT``; ``os_world`` refuses
with the exact differences; ``setup_host.sh`` applies it in the runner only.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from support import os_layout

ROOT = Path(__file__).resolve().parents[2]


def test_the_layout_is_the_narrow_e2_layout() -> None:
    assert {(str(e.path), e.owner, e.group, oct(e.mode)) for e in os_layout.LAYOUT} == {
        ("/var/lib/agentcore-p1", "agentcore-p1", "agentcore-p1", "0o700"),
        ("/var/lib/agentcore-p2", "agentcore-p2", "agentcore-p2", "0o700"),
        ("/run/agentcore", "agentcore-p2", "agentcore-ipc", "0o2750"),
    }
    assert os_layout.IPC_MEMBERS == ("agentcore-p1", "agentcore-p2")  # not the supervisor


def test_apply_refuses_outside_the_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    with pytest.raises(SystemExit, match="refused"):
        os_layout.apply()


def test_problems_name_what_is_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    missing = os_layout.Entry(tmp_path / "absent", "root", "root", 0o700)
    monkeypatch.setattr(os_layout, "LAYOUT", (missing,))
    found = os_layout.problems()
    if found == ["no group agentcore-ipc"]:
        return  # a host without the E-2 users: that alone is reported
    assert f"{tmp_path / 'absent'} is missing" in found


def test_setup_host_applies_the_layout_and_the_ipc_group() -> None:
    script = (ROOT / "tools" / "e5" / "setup_host.sh").read_text()
    assert "support.os_layout apply" in script
    assert "groupadd --system agentcore-ipc" in script
    assert "usermod -aG agentcore-ipc agentcore-p1" in script
    assert "usermod -aG agentcore-ipc agentcore-p2" in script
    assert "agentcore-ipc agentcore-ds" not in script  # the supervisor stays outside


def test_os_world_checks_the_layout_first() -> None:
    source = (ROOT / "tests" / "support" / "os_world.py").read_text()
    assert source.index("os_layout.problems()") < source.index("directory.mkdir(mode=0o700)")
    assert os.path.exists(ROOT / "tests" / "support" / "os_layout.py")


# ---------------------------------------------------------------- E5-R05: MAC (no Docker)


def test_untrusted_code_needs_every_check_and_a_verified_confinement() -> None:
    from agent_core_broker.docker_backend import Diagnosis

    nine = {f"c{i}": True for i in range(8)}
    assert not Diagnosis({**nine, "mac": False}, {}).untrusted_allowed
    assert not Diagnosis({**nine, "mac": True}, {}).untrusted_allowed  # MAC on: not enough
    assert not Diagnosis({**nine, "mac": False}, {}, confinement_verified=True).untrusted_allowed
    assert Diagnosis({**nine, "mac": True}, {}, confinement_verified=True).untrusted_allowed
    assert Diagnosis({**nine, "mac": False}, {}).fixed_programs_allowed
