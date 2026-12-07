"""W59 (designer decision K3): tests that kill the four meaningful
survivors of P116's own mutants of the W57/W58 judge (P116 section 4):

- V06: the harness's write judged through its primary group only (a
  supplementary group that lets it write was not seen);
- V05: the paths of the store and the key compared without case;
- V13: a negative agentcore-ds GID taken as shown;
- V01: empty path parts allowed (``//``, a trailing ``/``).

The judge already decided each of these right (P116 section 3); no test
pinned the reason. Each test asserts the exact verdict and reason, so the
weakened judge, which still FAILs for another reason or PASSes, is told
apart. The file is self-contained and passes on the frozen judge (fa93376)
too, where it kills the mutants exactly as P116 wrote them. Every value is
synthetic.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from support import e6_evidence as e6

DOCKER_GID = 999
IPC_GID = 990
HARNESS_EXTRA_GID = 4242
USERS = {
    "p1": "agentcore-p1",
    "p2": "agentcore-p2",
    "ds": "agentcore-ds",
    "collector": "agentcore-e6-collector",
    "authority": "agentcore-e6-authority",
    "harness": "agentcore-e6-harness",
}
UIDS = {"p1": 3301, "p2": 3302, "ds": 3303, "collector": 3304, "authority": 3305, "harness": 3306}
DS_GID = UIDS["ds"]
STORE = "/var/lib/agentcore-e6-authority"
KEY = STORE + "/anchor.key"
DOC: dict[str, Any] = {
    "users": dict(USERS),
    "docker_version": "27.3.1",
    "storage_approval_ref": "owner-storage-approval-1",
    "environment_doc_sha256": "1" * 64,
    "preparation_doc_sha256": "2" * 64,
    "procedure_sha256": {"destruction": "3" * 64, "stop_test": "4" * 64, "vm_lifetime": "5" * 64},
    "docker_socket_roles": ["p2"],
    "authority_store_path": STORE,
    "anchor_key_path": KEY,
    "ipc_group_roles": ["p1", "p2"],
    "ds_group_roles": ["ds", "p2"],
    "work_image_id": "sha256:" + "8" * 64,
}
MEMBERS: dict[str, list[int]] = {
    "p1": [IPC_GID],
    "p2": [DOCKER_GID, DS_GID, IPC_GID],
    "ds": [],
    "collector": [],
    "authority": [],
    "harness": [],
}


def _doc(**change: Any) -> dict[str, Any]:
    """The approval document with the keys this judge takes (the frozen
    judge has no ``work_image_id``)."""
    doc = copy.deepcopy(DOC)
    doc.update(change)
    return {k: v for k, v in doc.items() if k in e6._EXPECTED_KEYS}


def _groups(**gids: list[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for role in USERS:
        more = gids.get(role, MEMBERS[role])
        out[role] = {"primary": UIDS[role], "gids": [UIDS[role], *more]}
    return out


def _entry(path: str, *, is_dir: bool, mode: str, **change: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "path": path,
        "is_dir": is_dir,
        "uid": UIDS["authority"],
        "gid": UIDS["authority"],
        "mode": mode,
        "extended_acl": False,
    }
    entry.update(change)
    return entry


def _pf07(store: Any = None, key: Any = None, **change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "users": {r: {"name": USERS[r], "uid": UIDS[r]} for r in USERS},
        "ds_cap_eff": "0000000000000000",
        "docker_socket": {"uid": 0, "gid": DOCKER_GID, "mode": "0660", "extended_acl": False},
        "docker_group_gid": DOCKER_GID,
        "ipc_group_gid": IPC_GID,
        "ds_group_gid": DS_GID,
        "groups": _groups(),
        "protected_stores": {
            "authority_store": store or _entry(STORE, is_dir=True, mode="0700"),
            "anchor_key": key or _entry(KEY, is_dir=False, mode="0400"),
        },
    }
    facts.update(change)
    return facts


def _verdict(facts: dict[str, Any]) -> Any:
    return e6.judge_preflight({"PF-07": facts}, e6.preflight_expected(_doc()), ledger={})["PF-07"]


def _fail(facts: dict[str, Any], reason: str) -> None:
    verdict = _verdict(facts)
    assert verdict.result == e6.FAIL, verdict
    assert verdict.reasons == (reason,), verdict


def test_the_layout_passes() -> None:
    verdict = _verdict(_pf07())
    assert verdict.result == e6.PASS, verdict.reasons


# ---------------------------------------------------------------- V06


@pytest.mark.parametrize(
    ("what", "mode"),
    [("anchor_key", "0420"), ("anchor_key", "0620"), ("authority_store", "0720")],
)
def test_v06_the_harness_writing_through_a_supplementary_group_is_named(
    what: str, mode: str
) -> None:
    """The harness is in a supplementary group (not its primary) that may
    write the entry, though not read it."""
    groups = _groups(harness=[HARNESS_EXTRA_GID])
    entry: dict[str, Any] = {"gid": HARNESS_EXTRA_GID, "mode": mode}
    if what == "anchor_key":
        facts = _pf07(key=_entry(KEY, is_dir=False, **entry), groups=groups)
    else:
        facts = _pf07(store=_entry(STORE, is_dir=True, **entry), groups=groups)
    _fail(facts, f"the harness can write the {what}")


# ---------------------------------------------------------------- V05


@pytest.mark.parametrize(
    ("what", "path"),
    [
        ("anchor_key", KEY.upper()),
        ("anchor_key", STORE + "/Anchor.key"),
        ("authority_store", STORE.upper()),
        ("authority_store", "/VAR/lib/agentcore-e6-authority"),
    ],
)
def test_v05_a_path_differing_only_in_case_is_not_the_approved_path(what: str, path: str) -> None:
    """Paths are case-sensitive: ``/VAR/...`` is another place (a decoy)."""
    if what == "anchor_key":
        facts = _pf07(key=_entry(path, is_dir=False, mode="0400"))
    else:
        facts = _pf07(store=_entry(path, is_dir=True, mode="0700"))
    _fail(facts, f"the {what} is not at its approved path")


# ---------------------------------------------------------------- V13


@pytest.mark.parametrize(
    ("name", "value"), [("ds_group_gid", -1), ("ipc_group_gid", -1), ("ds_group_gid", -2)]
)
def test_v13_a_negative_group_gid_is_not_shown(name: str, value: int) -> None:
    _fail(_pf07(**{name: value}), "the agentcore-ipc and agentcore-ds groups are not shown")


# ---------------------------------------------------------------- V01


@pytest.mark.parametrize(
    "change",
    [
        {
            "authority_store_path": "/var//lib/agentcore-e6-authority",
            "anchor_key_path": "/var//lib/agentcore-e6-authority/anchor.key",
        },
        {"authority_store_path": STORE + "/", "anchor_key_path": STORE + "//anchor.key"},
        {"anchor_key_path": STORE + "//anchor.key"},
        {"anchor_key_path": KEY + "/"},
    ],
)
def test_v01_an_approved_path_with_an_empty_part_is_refused(change: dict[str, str]) -> None:
    with pytest.raises(
        e6.BoundsError, match="the authority's store and the anchor key below it need their paths"
    ):
        e6.preflight_expected(_doc(**change))


@pytest.mark.parametrize(
    ("what", "path"),
    [
        ("authority_store", STORE + "/"),
        ("authority_store", "/var//lib/agentcore-e6-authority"),
        ("anchor_key", STORE + "//anchor.key"),
        ("anchor_key", KEY + "/"),
    ],
)
def test_v01_a_fact_path_with_an_empty_part_is_malformed(what: str, path: str) -> None:
    if what == "anchor_key":
        facts = _pf07(key=_entry(path, is_dir=False, mode="0400"))
    else:
        facts = _pf07(store=_entry(path, is_dir=True, mode="0700"))
    _fail(facts, f"the {what} is malformed")
