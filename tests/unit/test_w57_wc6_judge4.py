"""W57 (W-C6, fourth round): P114 J1-J4 and PL4, red first on the frozen
judge (8effd42).

- J1: the Docker socket gets the protected stores' ACL rule (W56): the
  ``extended_acl`` fact missing, or an extended ACL, is UNCONFIRMED; a mode
  that already lets a role in or out still decides; the socket's keys are
  fixed (an extra key is malformed).
- J2: ``docker_socket_roles`` is required in the approval and is exactly
  ``["p2"]`` (W56 decision 2). Anything else (P1 listed, every role, the DS
  alone, empty, repeated, ``"P2"``) is a ``BoundsError`` when the approval is
  read.
- J3: the approval names the authority's store and the anchor key
  (``authority_store_path``, ``anchor_key_path``; W50 BC-10). The facts must
  show those paths, the store a directory, the key a file below it, both
  owned by the authority.
- PL4: the PF-07 facts show the ``agentcore-ipc`` and ``agentcore-ds``
  groups (their GIDs); ``agentcore-ipc`` holds P1 and P2 only and
  ``agentcore-ds`` holds the DS and P2 only (A ``tools/e5/setup_host.sh``
  80-86: ``--user-group`` for the DS, P2 added to ``agentcore-ds``, P1 and
  P2 to ``agentcore-ipc``).
- J4: tests that kill the P114 survivors Y02, Y17, Y22, Y29 and, where the
  break means something, Y05, Y06, Y21, Y23, Y32, Y33.

The file is self-contained, so that it runs unchanged against the frozen
judge: there the approval cannot carry the new values and is built without
them. Every value is synthetic.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from support import e6_evidence as e6

CAP0 = "0000000000000000"
DOCKER_GID = 999
IPC_GID = 990
USERS = {
    "p1": "agentcore-p1",
    "p2": "agentcore-p2",
    "ds": "agentcore-ds",
    "collector": "agentcore-e6-collector",
    "authority": "agentcore-e6-authority",
    "harness": "agentcore-e6-harness",
}
UIDS = {"p1": 3001, "p2": 3002, "ds": 3003, "collector": 3004, "authority": 3005, "harness": 3006}
# useradd --user-group: the DS's primary group is agentcore-ds
DS_GID = UIDS["ds"]
STORE = "/var/lib/agentcore-e6-authority"
KEY = STORE + "/anchor.key"
PROCEDURES = {"destruction": "3" * 64, "stop_test": "4" * 64, "vm_lifetime": "5" * 64}
BASE_DOC: dict[str, Any] = {
    "users": dict(USERS),
    "docker_version": "27.3.1",
    "storage_approval_ref": "owner-storage-approval-1",
    "environment_doc_sha256": "1" * 64,
    "preparation_doc_sha256": "2" * 64,
    "procedure_sha256": dict(PROCEDURES),
}
NEW_DOC: dict[str, Any] = {
    "docker_socket_roles": ["p2"],
    "authority_store_path": STORE,
    "anchor_key_path": KEY,
}
LABEL = {"p1": "P1", "p2": "P2", "ds": "DS"}
DAEMON = {
    "userns-remap": "default",
    "no-new-privileges": True,
    "icc": False,
    "live-restore": False,
    "log-driver": "json-file",
    "log-opts": {"max-size": "1m", "max-file": "1"},
    "exec-opts": ["native.cgroupdriver=cgroupfs"],
}


def _fields() -> set[str]:
    return set(getattr(e6.PreflightExpected, "__dataclass_fields__", {}))


def _doc(**change: Any) -> dict[str, Any]:
    """The approval document with the W57 values the judge takes (the frozen
    judge takes ``docker_socket_roles`` only, and only optionally)."""
    doc = {**copy.deepcopy(BASE_DOC), **copy.deepcopy(NEW_DOC)}
    if "authority_store_path" not in _fields():
        del doc["authority_store_path"], doc["anchor_key_path"]
    if "ipc_group_roles" in _fields():
        # W58 (designer decision 2): the two groups' roles, approved values
        doc["ipc_group_roles"], doc["ds_group_roles"] = ["p1", "p2"], ["ds", "p2"]
    if "work_image_id" in _fields():
        # W59 (W58 judgment 2; W51 item 14): the work image's approved ID
        doc["work_image_id"] = "sha256:" + "9" * 64
    doc.update(change)
    return {k: v for k, v in doc.items() if v is not _DROP}


_DROP = object()


def _approval(**change: Any) -> Any:
    return e6.preflight_expected(_doc(**change))


def _store(path: str, *, is_dir: bool, mode: str, **change: Any) -> dict[str, Any]:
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


def _stores(**change: dict[str, Any]) -> dict[str, Any]:
    stores = {
        "authority_store": _store(STORE, is_dir=True, mode="0700"),
        "anchor_key": _store(KEY, is_dir=False, mode="0400"),
    }
    for what, fields in change.items():
        stores[what].update(fields)
    return stores


# The E-5 layout: P2 in docker, agentcore-ds and agentcore-ipc; P1 in
# agentcore-ipc; the DS in its own (primary) agentcore-ds group
MEMBERS: dict[str, list[int]] = {
    "p1": [IPC_GID],
    "p2": [DOCKER_GID, DS_GID, IPC_GID],
    "ds": [],
    "collector": [],
    "authority": [],
    "harness": [],
}


def _groups(**gids: list[int]) -> dict[str, Any]:
    """Every role's groups (primary first), ``gids`` replacing a role's
    supplementary groups."""
    out: dict[str, Any] = {}
    for role in USERS:
        more = gids.get(role, MEMBERS[role])
        out[role] = {"primary": UIDS[role], "gids": [UIDS[role], *more]}
    return out


def _without(role: str, gid: int) -> dict[str, Any]:
    return _groups(**{role: [g for g in MEMBERS[role] if g != gid]})


def _with(role: str, gid: int) -> dict[str, Any]:
    return _groups(**{role: [*MEMBERS[role], gid]})


def _pf07(**change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "users": {r: {"name": USERS[r], "uid": UIDS[r]} for r in USERS},
        "ds_cap_eff": CAP0,
        "docker_socket": {"uid": 0, "gid": DOCKER_GID, "mode": "0660", "extended_acl": False},
        "docker_group_gid": DOCKER_GID,
        "ipc_group_gid": IPC_GID,
        "ds_group_gid": DS_GID,
        "groups": _groups(),
        "protected_stores": _stores(),
    }
    facts.update(change)
    return {k: v for k, v in facts.items() if v is not _DROP}


def _verdict(facts: dict[str, Any], approval: Any = None, item: str = "PF-07") -> Any:
    expected = _approval() if approval is None else approval
    return e6.judge_preflight({"PF-07": facts}, expected, ledger={})[item]


def _socket(**change: Any) -> dict[str, Any]:
    sock: dict[str, Any] = {"uid": 0, "gid": DOCKER_GID, "mode": "0660", "extended_acl": False}
    sock.update(change)
    return {k: v for k, v in sock.items() if v is not _DROP}


def test_the_decided_layout_passes() -> None:
    """The control: E-5's layout with the W57 facts and approval."""
    verdict = _verdict(_pf07())
    assert verdict.result == e6.PASS, verdict.reasons


# ---------------------------------------------------------------- J1: the socket's ACL


def test_j1_the_socket_acl_fact_missing_is_unconfirmed() -> None:
    verdict = _verdict(_pf07(docker_socket=_socket(extended_acl=_DROP)))
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == ("the ACL of the Docker socket is not shown",)


def test_j1_an_extended_acl_on_the_socket_is_unconfirmed() -> None:
    """A named ACL entry may let the DS or P1 reach the socket whatever the
    mode says (P114 ADV07-socket-acl-true)."""
    verdict = _verdict(_pf07(docker_socket=_socket(extended_acl=True)))
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == ("the Docker socket has an extended ACL",)


def test_j1_a_mode_that_already_lets_a_role_in_fails_whatever_the_acl() -> None:
    verdict = _verdict(_pf07(docker_socket=_socket(mode="0666", extended_acl=True)))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("P1 can reach the Docker socket",)


@pytest.mark.parametrize("acl", ["no", 0, None, 1])
def test_j1_a_malformed_socket_acl_fact_fails(acl: Any) -> None:
    verdict = _verdict(_pf07(docker_socket=_socket(extended_acl=acl)))
    assert verdict.result == e6.FAIL, acl
    assert verdict.reasons == ("the Docker socket's owner, group or mode is malformed",)


@pytest.mark.parametrize(
    "extra", [{"acl": []}, {"owner_name": "root"}, {"path": "/run/docker.sock"}]
)
def test_j1_an_extra_socket_key_is_malformed(extra: dict[str, Any]) -> None:
    verdict = _verdict(_pf07(docker_socket=_socket(**extra)))
    assert verdict.result == e6.FAIL, extra
    assert verdict.reasons == ("the Docker socket's owner, group or mode is malformed",)


# ---------------------------------------------------------------- J2: exactly ["p2"]


def test_j2_the_socket_roles_are_required() -> None:
    with pytest.raises(e6.BoundsError):
        e6.preflight_expected(_doc(docker_socket_roles=_DROP))


@pytest.mark.parametrize(
    "roles",
    [
        ["p1", "p2"],
        ["p2", "p1"],
        ["p1"],
        sorted(USERS),
        ["ds"],
        ["p2", "ds"],
        ["p2", "harness"],
        [],
        ["p2", "p2"],
        ["P2"],
        [" p2"],
        "p2",
        ("p2",),
        [2],
        None,
    ],
)
def test_j2_any_socket_roles_but_exactly_p2_are_refused(roles: Any) -> None:
    with pytest.raises(e6.BoundsError):
        e6.preflight_expected(_doc(docker_socket_roles=roles))


def test_j2_exactly_p2_is_the_control() -> None:
    assert _approval().docker_socket_roles == frozenset({"p2"})


# ---------------------------------------------------------------- J3: the stores' paths


@pytest.mark.parametrize("key", ["authority_store_path", "anchor_key_path"])
def test_j3_the_store_paths_are_required(key: str) -> None:
    if "authority_store_path" not in _fields():
        pytest.fail("the approval names no store paths")
    with pytest.raises(e6.BoundsError):
        e6.preflight_expected(_doc(**{key: _DROP}))


@pytest.mark.parametrize(
    "change",
    [
        {"authority_store_path": "var/lib/agentcore-e6-authority"},
        {"authority_store_path": "/"},
        {"authority_store_path": STORE + "/"},
        {"authority_store_path": "/var/lib/../agentcore-e6-authority"},
        {"authority_store_path": ""},
        {"authority_store_path": 7},
        {"anchor_key_path": "/etc/anchor.key"},
        {"anchor_key_path": STORE},
        {"anchor_key_path": STORE + "2/anchor.key"},
        {"anchor_key_path": STORE + "/./anchor.key"},
        {"anchor_key_path": "anchor.key"},
    ],
)
def test_j3_malformed_store_paths_are_refused(change: dict[str, Any]) -> None:
    if "authority_store_path" not in _fields():
        pytest.fail("the approval names no store paths")
    with pytest.raises(e6.BoundsError):
        e6.preflight_expected(_doc(**change))


def test_j3_a_key_deeper_below_the_store_is_refused() -> None:
    """W59 (designer decision K2): the key directly in the store only; W57
    accepted a key deeper below it (P116 K2)."""
    if "authority_store_path" not in _fields():
        pytest.fail("the approval names no store paths")
    with pytest.raises(e6.BoundsError, match="not directly in the authority's store"):
        _approval(anchor_key_path=STORE + "/keys/anchor.key")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (
            {"authority_store": {"path": "/srv/decoy"}},
            "the authority_store is not at its approved path",
        ),
        (
            {"anchor_key": {"path": "/srv/decoy/anchor.key"}},
            "the anchor_key is not at its approved path",
        ),
        ({"anchor_key": {"path": "/etc/anchor.key"}}, "the anchor_key is not at its approved path"),
        ({"authority_store": {"is_dir": False}}, "the authority_store is not a directory"),
        ({"anchor_key": {"is_dir": True, "mode": "0700"}}, "the anchor_key is not a file"),
        ({"authority_store": {"uid": 0}}, "the authority_store is not owned by the authority"),
        ({"anchor_key": {"uid": 0}}, "the anchor_key is not owned by the authority"),
        ({"anchor_key": {"uid": UIDS["harness"]}}, "the harness can read the anchor_key"),
        ({"anchor_key": {"uid": UIDS["p2"]}}, "the anchor_key is not owned by the authority"),
    ],
)
def test_j3_the_stores_must_be_the_approved_ones(change: dict[str, Any], reason: str) -> None:
    """P114 J3: a decoy path, swapped kinds, a key outside the store and a
    root-owned store all passed."""
    verdict = _verdict(_pf07(protected_stores=_stores(**change)))
    assert verdict.result == e6.FAIL, change
    assert verdict.reasons == (reason,), change


@pytest.mark.parametrize("what", ["authority_store", "anchor_key"])
@pytest.mark.parametrize("field", ["uid", "gid"])
@pytest.mark.parametrize("bad", [True, False, -1, "3005", None, 1.0])
def test_j3_a_malformed_owner_or_group_of_a_store_fails(what: str, field: str, bad: Any) -> None:
    """W57 mutant Z12: a bool or negative group of a store was accepted
    once the owner was judged; both fields stay non-negative integers."""
    verdict = _verdict(_pf07(protected_stores=_stores(**{what: {field: bad}})))
    assert verdict.result == e6.FAIL, (what, field, bad)
    assert verdict.reasons == (f"the {what} is malformed",), (what, field, bad)


# ---------------------------------------------------------------- PL4: the two groups


@pytest.mark.parametrize("missing", ["ipc_group_gid", "ds_group_gid"])
def test_pl4_the_two_groups_must_be_shown(missing: str) -> None:
    verdict = _verdict(_pf07(**{missing: _DROP}))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the agentcore-ipc and agentcore-ds groups are not shown",)


@pytest.mark.parametrize("gid", [True, -1, "990", None])
def test_pl4_a_malformed_group_gid_is_not_shown(gid: Any) -> None:
    verdict = _verdict(_pf07(ipc_group_gid=gid))
    assert verdict.result == e6.FAIL, gid
    assert verdict.reasons == ("the agentcore-ipc and agentcore-ds groups are not shown",)


@pytest.mark.parametrize(
    "change",
    [
        {"ipc_group_gid": DOCKER_GID},
        {"ds_group_gid": DOCKER_GID},
        {"ipc_group_gid": DS_GID},
    ],
)
def test_pl4_the_three_groups_are_distinct(change: dict[str, Any]) -> None:
    verdict = _verdict(_pf07(**change))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == (
        "two of the docker, agentcore-ipc and agentcore-ds groups share a GID",
    )


@pytest.mark.parametrize("role", ["p1", "p2"])
def test_pl4_p1_and_p2_must_be_in_agentcore_ipc(role: str) -> None:
    verdict = _verdict(_pf07(groups=_without(role, IPC_GID)))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == (f"{LABEL[role]} is not in the agentcore-ipc group",)


@pytest.mark.parametrize("role", ["ds", "collector", "authority", "harness"])
def test_pl4_no_other_role_is_in_agentcore_ipc(role: str) -> None:
    verdict = _verdict(_pf07(groups=_with(role, IPC_GID)))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == (f"{LABEL.get(role, role)} is in the agentcore-ipc group",)


def test_pl4_p2_must_be_in_agentcore_ds() -> None:
    """P2 registers its containers at the supervisor socket (setup_host.sh 84)."""
    verdict = _verdict(_pf07(groups=_without("p2", DS_GID)))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("P2 is not in the agentcore-ds group",)


def test_pl4_the_ds_must_be_in_agentcore_ds() -> None:
    verdict = _verdict(_pf07(ds_group_gid=4444, groups=_groups(p2=[DOCKER_GID, 4444, IPC_GID])))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("DS is not in the agentcore-ds group",)


@pytest.mark.parametrize("role", ["p1", "collector", "authority", "harness"])
def test_pl4_no_other_role_is_in_agentcore_ds(role: str) -> None:
    verdict = _verdict(_pf07(groups=_with(role, DS_GID)))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == (f"{LABEL.get(role, role)} is in the agentcore-ds group",)


# ---------------------------------------------------------------- J4: the P114 survivors


@pytest.mark.parametrize("owner", ["p2", "p1", "collector", "authority", "harness"])
def test_j4_y29_pf06_the_parent_owned_by_another_role_fails(owner: str) -> None:
    """Y29: PF-06 is the DS's (DEADLINE_SUPERVISOR_DESIGN 200: the DS makes
    and owns the parent); P2 holding it is W55's kind of role mix-up."""
    pf06 = {
        "container_cgroup_under_parent": True,
        "parent_owner_uid": UIDS[owner],
        "image_id": "sha256:" + "9" * 64,
    }
    verdict = e6.judge_preflight({"PF-06": pf06, "PF-07": _pf07()}, _approval(), ledger={})
    assert verdict["PF-06"].result == e6.FAIL, owner
    assert verdict["PF-06"].reasons == ("the parent cgroup is not owned by the DS UID",)


def test_j4_y29_pf06_the_ds_owning_the_parent_is_the_control() -> None:
    pf06 = {
        "container_cgroup_under_parent": True,
        "parent_owner_uid": UIDS["ds"],
        "image_id": "sha256:" + "9" * 64,
    }
    verdict = e6.judge_preflight({"PF-06": pf06, "PF-07": _pf07()}, _approval(), ledger={})
    assert verdict["PF-06"].result == e6.PASS


@pytest.mark.parametrize("mode", ["0704", "0740", "0770"])
def test_j4_y17_a_store_the_harness_may_list_is_read(mode: str) -> None:
    """Y17: listing (r) a directory reads it, search (x) alone too (W55
    decision 3); 0740 and 0770 reach the harness through its group."""
    groups = _groups(harness=[UIDS["authority"]]) if mode != "0704" else _groups()
    stores = _stores(authority_store={"mode": mode})
    verdict = _verdict(_pf07(groups=groups, protected_stores=stores))
    assert verdict.result == e6.FAIL, mode
    assert verdict.reasons == ("the harness can read the authority_store",)


def test_j4_y02_the_owner_class_alone_applies_to_the_owner() -> None:
    """Y02 (POSIX): P2 owning the socket with no owner bits cannot reach it,
    though its group (docker) could."""
    verdict = _verdict(_pf07(docker_socket=_socket(uid=UIDS["p2"], mode="0060")))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("P2 cannot reach the Docker socket",)


def _pf05(line: Any) -> dict[str, Any]:
    return {
        "docker_version": "27.3.1",
        "security_options": ["name=apparmor", "name=seccomp,profile=builtin", "name=userns"],
        "docker_default_profile": line,
        "cgroup_driver": "cgroupfs",
        "daemon_json": copy.deepcopy(DAEMON),
    }


def _pf05_verdict(line: Any) -> Any:
    return e6.judge_preflight({"PF-05": _pf05(line)}, _approval(), ledger={})["PF-05"]


def test_j4_pf05_the_control_line_passes() -> None:
    assert _pf05_verdict("docker-default (enforce)").result == e6.PASS


@pytest.mark.parametrize(
    "line",
    ["docker-default (enforce) extra", "docker-default (enforce)\n", "docker-default (enforce)x"],
)
def test_j4_y22_a_line_that_only_starts_like_enforce_is_unconfirmed(line: str) -> None:
    verdict = _pf05_verdict(line)
    assert verdict.result == e6.UNCONFIRMED, line
    assert verdict.reasons == ("the docker-default profile line's form is not known",)


def test_j4_y21_prompt_is_not_enforcing() -> None:
    verdict = _pf05_verdict("docker-default (prompt)")
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the docker-default AppArmor profile is not enforcing",)


def test_j4_y23_an_empty_profile_line_is_not_shown() -> None:
    verdict = _pf05_verdict("")
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the docker-default AppArmor profile is not shown",)


def test_j4_y05_a_role_outside_the_approved_roles_in_the_groups_fails() -> None:
    groups = _groups()
    groups["admin"] = {"primary": 4000, "gids": [4000, DOCKER_GID]}
    verdict = _verdict(_pf07(groups=groups))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the groups of every approved role are not shown",)


def test_j4_y06_an_extra_key_in_a_roles_groups_fails() -> None:
    groups = _groups()
    groups["p1"]["supplementary"] = [DOCKER_GID]
    verdict = _verdict(_pf07(groups=groups))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the groups of p1 are not shown",)


@pytest.mark.parametrize("gid", [True, False, -1])
def test_j4_y32_the_docker_group_gid_is_a_count(gid: Any) -> None:
    verdict = _verdict(_pf07(docker_group_gid=gid))
    assert verdict.result == e6.FAIL, gid
    assert verdict.reasons == ("the Docker socket and the docker group are not shown",)
