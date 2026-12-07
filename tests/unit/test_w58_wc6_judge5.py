"""W58 (W-C6, fifth round): the designer's decisions on W57's open points,
red first on the frozen judge (48eb24f).

- Decision 1 (W50 BC-10: the harness can neither read nor write the
  authority's store and the anchor key): a store or key the harness can
  write, though not read, is a FAIL (``the harness can write the ...``).
  W57's surviving mutant Y16 (a file counts as read on write too) now
  changes a verdict's reason and is killed here.
- Decision 2: the roles of the ``agentcore-ipc`` and ``agentcore-ds`` groups
  are approved values (``ipc_group_roles``, ``ds_group_roles``), required
  like ``docker_socket_roles``, and exactly ``["p1", "p2"]`` and
  ``["ds", "p2"]``. Anything else is a ``BoundsError`` when the approval is
  read; the judge takes the roles from the approval.

The file is self-contained, so that it runs unchanged against the frozen
judge: there the approval cannot carry the group roles and is built
without them where a test is about the facts. Every value is synthetic.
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
# W58 (designer decision 2): the roles of the two groups are approved values
GROUP_ROLES_DOC: dict[str, Any] = {
    "ipc_group_roles": ["p1", "p2"],
    "ds_group_roles": ["ds", "p2"],
}
# W59 (W58 judgment 2; W51 item 14): the work image's approved ID
IMAGE_DOC: dict[str, Any] = {"work_image_id": "sha256:" + "9" * 64}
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
    """The approval document the judge takes: the W58 group roles only when
    the judge has them (the frozen judge refuses them as unknown keys)."""
    doc = {**copy.deepcopy(BASE_DOC), **copy.deepcopy(NEW_DOC)}
    if "ipc_group_roles" in _fields():
        doc.update(copy.deepcopy(GROUP_ROLES_DOC))
    if "work_image_id" in _fields():
        doc.update(IMAGE_DOC)
    doc.update(change)
    return {k: v for k, v in doc.items() if v is not _DROP}


def _full_doc(**change: Any) -> dict[str, Any]:
    """The W58 approval document, the group roles always in it."""
    doc = {**copy.deepcopy(BASE_DOC), **copy.deepcopy(NEW_DOC), **copy.deepcopy(GROUP_ROLES_DOC)}
    if "work_image_id" in _fields():
        doc.update(IMAGE_DOC)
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


HARNESS_GID = UIDS["harness"]


def test_the_decided_layout_passes() -> None:
    """The control: E-5's layout with the W58 approval (or, on the frozen
    judge, the approval it takes)."""
    verdict = _verdict(_pf07())
    assert verdict.result == e6.PASS, verdict.reasons


# ---------------------------------------------------------------- decision 1


@pytest.mark.parametrize(
    ("what", "change"),
    [
        ("anchor_key", {"gid": HARNESS_GID, "mode": "0420"}),
        ("anchor_key", {"mode": "0402"}),
        ("anchor_key", {"gid": HARNESS_GID, "mode": "0620"}),
        ("authority_store", {"gid": HARNESS_GID, "mode": "0720"}),
        ("authority_store", {"mode": "0702"}),
    ],
)
def test_d1_a_store_the_harness_can_write_fails(what: str, change: dict[str, Any]) -> None:
    """Decision 1: write without read (as the harness's group or as other)
    was a PASS; W50 BC-10 says the harness cannot write either."""
    verdict = _verdict(_pf07(protected_stores=_stores(**{what: change})))
    assert verdict.result == e6.FAIL, change
    assert verdict.reasons == (f"the harness can write the {what}",), change


@pytest.mark.parametrize(
    ("what", "change"),
    [
        ("anchor_key", {"gid": HARNESS_GID, "mode": "0460"}),
        ("anchor_key", {"mode": "0406"}),
        ("authority_store", {"gid": HARNESS_GID, "mode": "0770"}),
        ("authority_store", {"gid": HARNESS_GID, "mode": "0730"}),
    ],
)
def test_d1_read_is_named_before_write(what: str, change: dict[str, Any]) -> None:
    """A store the harness can read and write is named as read (W55's
    reason), so the earlier verdicts keep their reasons."""
    verdict = _verdict(_pf07(protected_stores=_stores(**{what: change})))
    assert verdict.result == e6.FAIL, change
    assert verdict.reasons == (f"the harness can read the {what}",), change


@pytest.mark.parametrize(
    ("what", "change", "reason"),
    [
        ("anchor_key", {"mode": "0600"}, None),
        ("anchor_key", {"mode": "0640"}, "the anchor_key gives its group or others a permission"),
        (
            "authority_store",
            {"mode": "0750"},
            "the authority_store gives its group or others a permission",
        ),
        ("anchor_key", {"gid": UIDS["p2"], "mode": "0420"}, "P2 can write the anchor_key"),
    ],
)
def test_d1_writes_by_the_owner_or_another_group_are_not_the_harness(
    what: str, change: dict[str, Any], reason: str | None
) -> None:
    """The authority's own write bit, and a write bit for a group the harness
    is not in, are not the harness's write. W59 (designer decision K1): the
    owner's write still passes; a group bit is now a FAIL, naming the role
    it lets in (P2 here) or else the bit itself."""
    verdict = _verdict(_pf07(protected_stores=_stores(**{what: change})))
    if reason is None:
        assert verdict.result == e6.PASS, (change, verdict.reasons)
    else:
        assert verdict.result == e6.FAIL, change
        assert verdict.reasons == (reason,), change


def test_d1_y16_a_write_only_key_is_write_not_read() -> None:
    """W57 mutant Y16 (a file counts as read on write too): the reason for a
    write-only key is the write, not the read."""
    stores = _stores(anchor_key={"gid": HARNESS_GID, "mode": "0420"})
    assert _verdict(_pf07(protected_stores=stores)).reasons == (
        "the harness can write the anchor_key",
    )


def test_d1_the_acl_rule_still_applies_when_the_mode_forbids_both() -> None:
    """The mode forbids read and write; a missing ACL fact still leaves it
    unconfirmed (W56), since an ACL may grant either."""
    stores = _stores(anchor_key={"extended_acl": _DROP})
    stores["anchor_key"] = {k: v for k, v in stores["anchor_key"].items() if v is not _DROP}
    verdict = _verdict(_pf07(protected_stores=stores))
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == ("the ACL of the anchor_key is not shown",)


def test_d1_a_write_fail_outranks_an_unconfirmed_acl() -> None:
    stores = _stores(
        anchor_key={"gid": HARNESS_GID, "mode": "0420"},
        authority_store={"extended_acl": True},
    )
    verdict = _verdict(_pf07(protected_stores=stores))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the harness can write the anchor_key",)


# ---------------------------------------------------------------- decision 2


IPC_REASON = 'the agentcore-ipc group roles are not exactly ["p1", "p2"]'
DS_REASON = 'the agentcore-ds group roles are not exactly ["ds", "p2"]'


def test_d2_the_exact_roles_are_the_control() -> None:
    expected = e6.preflight_expected(_full_doc())
    assert expected.ipc_group_roles == frozenset({"p1", "p2"})
    assert expected.ds_group_roles == frozenset({"ds", "p2"})
    assert _verdict(_pf07(), expected).result == e6.PASS


@pytest.mark.parametrize("key", ["ipc_group_roles", "ds_group_roles"])
def test_d2_the_group_roles_are_required(key: str) -> None:
    with pytest.raises(e6.BoundsError, match="the preflight expectation is malformed"):
        e6.preflight_expected(_full_doc(**{key: _DROP}))


BAD_IPC: list[Any] = [
    ["p1"],
    ["p2"],
    ["p2", "p1"],
    ["p1", "p2", "ds"],
    ["p1", "p2", "harness"],
    ["p1", "p2", "p2"],
    ["P1", "p2"],
    ["p1", "p2", "ds", "collector", "authority", "harness"],
    [],
    ("p1", "p2"),
    "p1,p2",
    None,
    {"p1": True, "p2": True},
]
BAD_DS: list[Any] = [
    ["ds"],
    ["p2"],
    ["p2", "ds"],
    ["ds", "p2", "p1"],
    ["ds", "p2", "collector"],
    ["ds", "ds", "p2"],
    ["DS", "p2"],
    ["p1", "p2"],
    [],
    ("ds", "p2"),
    "ds,p2",
    None,
]


@pytest.mark.parametrize("roles", BAD_IPC)
def test_d2_any_ipc_roles_but_exactly_p1_p2_are_refused(roles: Any) -> None:
    with pytest.raises(e6.BoundsError) as caught:
        e6.preflight_expected(_full_doc(ipc_group_roles=roles))
    assert str(caught.value) == IPC_REASON, roles


@pytest.mark.parametrize("roles", BAD_DS)
def test_d2_any_ds_roles_but_exactly_ds_p2_are_refused(roles: Any) -> None:
    with pytest.raises(e6.BoundsError) as caught:
        e6.preflight_expected(_full_doc(ds_group_roles=roles))
    assert str(caught.value) == DS_REASON, roles


def _with_roles(**roles: Any) -> Any:
    """An approval whose group roles differ from the only approvable ones.
    It cannot be read from a document. W58 used it to show that the judge
    takes the roles from the approval; W59 (designer decision I1): the judge
    checks them again, so such an instance is refused (P116 I1)."""
    import dataclasses

    return dataclasses.replace(e6.preflight_expected(_full_doc()), **roles)


def test_d2_the_judge_takes_the_ipc_roles_from_the_approval() -> None:
    facts = _pf07(groups=_with("ds", IPC_GID))
    assert _verdict(facts, e6.preflight_expected(_full_doc())).reasons == (
        "DS is in the agentcore-ipc group",
    )
    for roles in (frozenset({"p1", "p2", "ds"}), frozenset({"p2"})):
        with pytest.raises(e6.BoundsError, match="ipc_group_roles is not the approved roles"):
            _verdict(facts, _with_roles(ipc_group_roles=roles))


def test_d2_the_judge_takes_the_ds_roles_from_the_approval() -> None:
    facts = _pf07(groups=_with("collector", DS_GID))
    assert _verdict(facts, e6.preflight_expected(_full_doc())).reasons == (
        "collector is in the agentcore-ds group",
    )
    for roles in (frozenset({"ds", "p2", "collector"}), frozenset({"ds"})):
        with pytest.raises(e6.BoundsError, match="ds_group_roles is not the approved roles"):
            _verdict(facts, _with_roles(ds_group_roles=roles))
