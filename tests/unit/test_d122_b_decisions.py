"""D122 (D122-1 decisions 1, 5 and 6) on B's preflight parts, FAKE roots only.

- Decision 5: the DS group is found by its explicit name in the approved
  layout (``cap.DS_GROUP``, ``agentcore-ds``), never guessed from the DS
  account's name; the preflight compares it with the DS account's own
  (primary) group and, if they differ, leaves the fact out (the judge FAILS
  PF-07). Before D122 (B ``e42d5cd``) the group was looked up under
  ``expected.users["ds"]`` and any group of that name counted.
- Decision 6: the Docker socket stays ``/run/docker.sock`` and is examined
  with ``lstat`` from its directory's descriptor: a link at the socket's
  path or at ``/run`` is never followed (unknown: PF-07 left out).
- Decision 1: a coordinated run whose PF-01 saved no formats reads no window
  (SV-03 cannot pass); before D122 it read with ``DEFAULT_FORMATS``.
"""

from __future__ import annotations

import dataclasses
import importlib
import os
from pathlib import Path
from typing import Any

import pytest

from support import e6_capabilities as cap
from support import e6_evidence as e6
from support.e6_spec_fixture import USERS

mc = importlib.import_module("test_d121_b_capabilities")
mj = importlib.import_module("test_d121_b_judge_parts")
EXPECTED = mc.EXPECTED
DS_PRIMARY = 53003  # mc._world: the DS account's own group

GROUPS_NOT_SHOWN = "the agentcore-ipc and agentcore-ds groups are not shown"


def _edit(root: Path, relative: str, old: str, new: str) -> None:
    path = root / relative
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


# ---------------------------------------------------------------- decision 5


def test_d122_5_the_ds_group_is_named_explicitly() -> None:
    assert cap.DS_GROUP == "agentcore-ds"
    assert USERS["ds"] == cap.DS_GROUP  # the approved layout: the same name today


def test_d122_5_the_ds_group_is_the_ds_accounts_own(tmp_path: Path) -> None:
    w = mc._world(tmp_path)
    facts = mc._facts(w)
    assert facts["PF-07"]["ds_group_gid"] == DS_PRIMARY
    assert facts["PF-07"]["groups"]["ds"]["primary"] == DS_PRIMARY
    assert mc._judged(facts, "PF-07").result == e6.PASS


def test_d122_5_a_group_named_after_another_ds_account_does_not_count(tmp_path: Path) -> None:
    """The approved DS account is renamed (and its own group with it): no
    ``agentcore-ds`` group exists, so the DS group is not shown, even though
    a group carries the DS account's name (before D122 that group counted)."""
    w = mc._world(tmp_path)
    for relative in ("etc/passwd", "etc/group"):
        _edit(w["root"], relative, "agentcore-ds:x:", "ds-renamed:x:")
    expected = dataclasses.replace(EXPECTED, users={**EXPECTED.users, "ds": "ds-renamed"})
    facts = mc._facts(w, expected=expected)
    assert "ds_group_gid" not in facts["PF-07"]
    verdict = e6.judge_preflight(facts, expected)["PF-07"]
    assert verdict.result == e6.FAIL
    assert any(GROUPS_NOT_SHOWN in r for r in verdict.reasons), verdict.reasons


def test_d122_5_an_agentcore_ds_group_that_is_not_the_ds_primary_is_refused(
    tmp_path: Path,
) -> None:
    """``agentcore-ds`` exists and the DS account is a member, but the DS
    account's primary group is another one: the preflight leaves the fact out
    and the judge FAILS (before D122 the membership passed)."""
    w = mc._world(tmp_path)
    root = w["root"]
    _edit(root, "etc/passwd", f"{w['uids']['ds']}:{DS_PRIMARY}:", f"{w['uids']['ds']}:54999:")
    _edit(root, "etc/group", f"agentcore-ds:x:{DS_PRIMARY}:agentcore-p2\n",
          f"agentcore-ds:x:{DS_PRIMARY}:agentcore-p2,agentcore-ds\nds-own:x:54999:\n")  # fmt: skip
    facts = mc._facts(w)
    assert facts["PF-07"]["groups"]["ds"] == {"primary": 54999, "gids": [54999, DS_PRIMARY]}
    assert "ds_group_gid" not in facts["PF-07"]
    verdict = mc._judged(facts, "PF-07")
    assert verdict.result == e6.FAIL
    assert any(GROUPS_NOT_SHOWN in r for r in verdict.reasons), verdict.reasons


# ---------------------------------------------------------------- decision 6


def _socket_link(root: Path) -> None:
    sock = root / "run/docker.sock"
    sock.rename(root / "run/real.sock")
    sock.symlink_to("real.sock")  # a link to a socket that would pass


def _run_link(root: Path) -> None:
    (root / "run").rename(root / "real-run")
    (root / "run").symlink_to("real-run")  # /run a link to a directory that would pass


@pytest.mark.parametrize("edit", [_socket_link, _run_link])
def test_d122_6_a_link_on_the_socket_path_is_not_followed(tmp_path: Path, edit: Any) -> None:
    w = mc._world(tmp_path)
    edit(w["root"])
    facts = mc._facts(w)
    assert "PF-07" not in facts
    assert mc._judged(facts, "PF-07").result == e6.UNCONFIRMED


def test_d122_6_the_socket_is_read_at_run_docker_sock(tmp_path: Path) -> None:
    assert cap.DOCKER_SOCKET == "/run/docker.sock"
    w = mc._world(tmp_path)
    assert os.path.islink(w["root"] / "run/docker.sock") is False
    assert mc._facts(w)["PF-07"]["docker_socket"]["mode"] == "0060"


# ---------------------------------------------------------------- decision 1


def test_d122_1_a_new_run_saves_the_formats(tmp_path: Path) -> None:
    c = mj.fk.coordinated_run(tmp_path / "ds", sv03=True)
    assert c.facts["items"]["PF-01"]["formats"] == dict(mj.tf.DEFAULT_FORMATS)
    assert mj._run(c).verdict == e6.PASS


def test_d122_1_a_run_without_saved_formats_reads_no_window(tmp_path: Path) -> None:
    """Before D122 this run read SV-03's window with ``DEFAULT_FORMATS`` and
    PASSED; now no format is given, the window is unusable and SV-03 cannot
    pass (the judge is unchanged: the same outcome as saved but empty)."""
    c = mj.fk.coordinated_run(tmp_path / "ds", sv03=True)
    del c.facts["items"]["PF-01"]["formats"]
    report = mj._run(c)
    assert report.verdict != e6.PASS
    (sv,) = [o for o in report.outcomes if o.case_id == "SV-03"]
    assert sv.status != "collected", sv.status
    assert any("no usable print format (no print format)" in r for r in sv.reasons), sv.reasons
