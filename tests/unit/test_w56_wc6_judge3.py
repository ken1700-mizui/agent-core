"""W56 (W-C6, third round): PF-07's docker group, red first on the frozen
judge (e58ba24).

W55 had the roles reversed: P2 was barred from the docker group and the DS
was not judged. Only P2 talks to Docker (``src/agent_core_broker/__main__.py``
``--docker-socket``, ``docker_api.py`` ``DEFAULT_SOCKET``); E-5 put only
``agentcore-p2`` in the docker group and kept the DS out of it
(``docs/design/phase-2/E5_E6_EXECUTION_PLAN.md`` 80, 230;
``DEADLINE_SUPERVISOR_DESIGN.md`` 26, 172). The roles allowed in the docker
group are now an approved value (``docker_socket_roles``, today ``["p2"]``).

Also here: the harness's read with the ACL fact (W55 decision 3) and the
Docker socket's mode in four digits.

The file is self-contained, so that it runs unchanged against the frozen
judge: there the approval cannot carry ``docker_socket_roles`` and is built
without it. Every value is synthetic.

W57 (P114 J2, J1, J3, PL4): the approval now needs ``docker_socket_roles``
and it is exactly ``["p2"]``, so the W56 tests of an approval without it, or
with the DS added, now expect the refusal; the facts carry the socket's ACL
fact and the agentcore-ipc and agentcore-ds groups, the approval the store
paths.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from support import e6_evidence as e6

CAP0 = "0000000000000000"
DOCKER_GID = 999
USERS = {
    "p1": "agentcore-p1",
    "p2": "agentcore-p2",
    "ds": "agentcore-ds",
    "collector": "agentcore-e6-collector",
    "authority": "agentcore-e6-authority",
    "harness": "agentcore-e6-harness",
}
UIDS = {"p1": 3001, "p2": 3002, "ds": 3003, "collector": 3004, "authority": 3005, "harness": 3006}
PROCEDURES = {"destruction": "3" * 64, "stop_test": "4" * 64, "vm_lifetime": "5" * 64}
BASE_DOC: dict[str, Any] = {
    "users": dict(USERS),
    "docker_version": "27.3.1",
    "storage_approval_ref": "owner-storage-approval-1",
    "environment_doc_sha256": "1" * 64,
    "preparation_doc_sha256": "2" * 64,
    "procedure_sha256": dict(PROCEDURES),
}
LABEL = {"p1": "P1", "p2": "P2", "ds": "DS"}
IPC_GID = 990
# W57 (PL4): each role's supplementary groups in the E-5 layout
MEMBERS: dict[str, list[int]] = {
    "p1": [IPC_GID],
    "p2": [DOCKER_GID, UIDS["ds"], IPC_GID],
    "ds": [],
    "collector": [],
    "authority": [],
    "harness": [],
}


def _judge_takes_socket_roles() -> bool:
    return "docker_socket_roles" in getattr(e6.PreflightExpected, "__dataclass_fields__", {})


def _approval() -> Any:
    """The approved expectation with ``docker_socket_roles: ["p2"]``. The
    frozen judge cannot take that value, so there it is left out."""
    doc = copy.deepcopy(BASE_DOC)
    if _judge_takes_socket_roles():
        doc["docker_socket_roles"] = ["p2"]
    if "authority_store_path" in getattr(e6.PreflightExpected, "__dataclass_fields__", {}):
        # W57 (P114 J3): the approved paths of the authority's store and key
        doc["authority_store_path"] = "/var/lib/agentcore-e6-authority"
        doc["anchor_key_path"] = "/var/lib/agentcore-e6-authority/anchor.key"
    if "ipc_group_roles" in getattr(e6.PreflightExpected, "__dataclass_fields__", {}):
        # W58 (designer decision 2): the two groups' roles, approved values
        doc["ipc_group_roles"] = ["p1", "p2"]
        doc["ds_group_roles"] = ["ds", "p2"]
    if "work_image_id" in getattr(e6.PreflightExpected, "__dataclass_fields__", {}):
        # W59 (W58 judgment 2; W51 item 14): the work image's approved ID
        doc["work_image_id"] = "sha256:" + "9" * 64
    return e6.preflight_expected(doc)


def _no_roles_doc() -> dict[str, Any]:
    doc = {**copy.deepcopy(BASE_DOC), "docker_socket_roles": ["p2"]}
    doc["authority_store_path"] = "/var/lib/agentcore-e6-authority"
    doc["anchor_key_path"] = "/var/lib/agentcore-e6-authority/anchor.key"
    doc["ipc_group_roles"] = ["p1", "p2"]
    doc["ds_group_roles"] = ["ds", "p2"]
    doc["work_image_id"] = "sha256:" + "9" * 64
    del doc["docker_socket_roles"]
    return doc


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
        "authority_store": _store("/var/lib/agentcore-e6-authority", is_dir=True, mode="0700"),
        "anchor_key": _store(
            "/var/lib/agentcore-e6-authority/anchor.key", is_dir=False, mode="0400"
        ),
    }
    for what, fields in change.items():
        stores[what].update(fields)
    return stores


def _groups(**extra: list[int]) -> dict[str, Any]:
    """Every role's groups: P2 alone in the docker group, unless ``extra``
    gives a role's supplementary groups."""
    out: dict[str, Any] = {}
    for role in USERS:
        more = extra.get(role, MEMBERS[role])
        out[role] = {"primary": UIDS[role], "gids": [UIDS[role], *more]}
    return out


def _pf07(**change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "users": {r: {"name": USERS[r], "uid": UIDS[r]} for r in USERS},
        "ds_cap_eff": CAP0,
        "docker_socket": {"uid": 0, "gid": DOCKER_GID, "mode": "0660", "extended_acl": False},
        "docker_group_gid": DOCKER_GID,
        "ipc_group_gid": IPC_GID,
        "ds_group_gid": UIDS["ds"],
        "groups": _groups(),
        "protected_stores": _stores(),
    }
    facts.update(change)
    sock = facts.get("docker_socket")
    if isinstance(sock, dict) and "uid" in sock and "extended_acl" not in sock:
        # W57 (P114 J1): a socket written before the ACL fact shows "no ACL"
        facts["docker_socket"] = {**sock, "extended_acl": False}
    return facts


def _verdict(facts: dict[str, Any], approval: Any = None) -> Any:
    expected = _approval() if approval is None else approval
    return e6.judge_preflight({"PF-07": facts}, expected, ledger={})["PF-07"]


# ---------------------------------------------------------------- the docker group


def test_the_approved_layout_p2_alone_in_the_docker_group_passes() -> None:
    """The E-5 layout: P2 alone in the docker group, reaching the socket."""
    assert _verdict(_pf07()).result == e6.PASS


@pytest.mark.parametrize("role", ["ds", "p1", "collector", "authority", "harness"])
def test_a_role_outside_the_approval_in_the_docker_group_fails(role: str) -> None:
    facts = _pf07(groups=_groups(**{role: [DOCKER_GID]}))
    verdict = _verdict(facts)
    assert verdict.result == e6.FAIL, role
    assert verdict.reasons == (f"{LABEL.get(role, role)} is in the docker group",), role


@pytest.mark.parametrize("role", ["ds", "collector", "authority", "harness"])
def test_a_role_outside_the_approval_reaching_the_socket_fails(role: str) -> None:
    owned = _pf07(docker_socket={"uid": UIDS[role], "gid": DOCKER_GID, "mode": "0660"})
    by_group = _pf07(
        groups=_groups(**{role: [4321]}),
        docker_socket={"uid": UIDS["p2"], "gid": 4321, "mode": "0660"},
    )
    for facts in (owned, by_group):
        verdict = _verdict(facts)
        assert verdict.result == e6.FAIL, role
        assert verdict.reasons == (f"{LABEL.get(role, role)} can reach the Docker socket",)


def test_p2_outside_the_docker_group_fails() -> None:
    """The E-6 run would not work: P2 is the only Docker client."""
    verdict = _verdict(_pf07(groups=_groups(p2=[])))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("P2 is not in the docker group",)


def test_p2_in_the_group_but_unable_to_reach_the_socket_fails() -> None:
    verdict = _verdict(_pf07(docker_socket={"uid": 0, "gid": DOCKER_GID, "mode": "0600"}))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("P2 cannot reach the Docker socket",)


def test_the_roles_come_from_the_approval_not_the_judge() -> None:
    """W57 (P114 J2, W56 decision 2): an approval that also lists the DS is
    refused when it is read (W56 let the DS in)."""
    if not _judge_takes_socket_roles():
        pytest.fail("the judge takes no approved Docker socket roles")
    with pytest.raises(e6.BoundsError):
        e6.preflight_expected({**_no_roles_doc(), "docker_socket_roles": ["p2", "ds"]})


def test_without_approved_socket_roles_the_approval_is_refused() -> None:
    """W57 (P114 J2): required (W56 left PF-07 UNCONFIRMED without it)."""
    with pytest.raises(e6.BoundsError):
        e6.preflight_expected(_no_roles_doc())


def test_a_fail_still_outranks_an_unconfirmed_acl() -> None:
    facts = _pf07(
        protected_stores=_stores(anchor_key={"mode": "0444"}),
        docker_socket={"uid": 0, "gid": DOCKER_GID, "mode": "0660", "extended_acl": True},
    )
    verdict = _verdict(facts)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the harness can read the anchor_key",)


@pytest.mark.parametrize("roles", [[], ["root"], ["p2", "p2"], "p2", [2]])
def test_malformed_socket_roles_are_refused(roles: Any) -> None:
    with pytest.raises(e6.BoundsError):
        e6.preflight_expected({**_no_roles_doc(), "docker_socket_roles": roles})


@pytest.mark.parametrize("claim", [0, "", None, "no", 1])
def test_a_malformed_p1_reach_claim_fails(claim: Any) -> None:
    """``p1_reaches_docker_socket`` is a bool or absent. Anything else is not
    a "no" (W57: an approval always has its roles)."""
    verdict = _verdict(_pf07(p1_reaches_docker_socket=claim))
    assert verdict.result == e6.FAIL, claim
    assert verdict.reasons == ("P1 can reach the Docker socket",), claim


def test_an_explicit_false_p1_reach_claim_is_the_control() -> None:
    assert _verdict(_pf07(p1_reaches_docker_socket=False)).result == e6.PASS


# ---------------------------------------------------------------- the harness and the ACL


def test_the_acl_fact_missing_is_unconfirmed() -> None:
    stores = _stores()
    del stores["authority_store"]["extended_acl"]
    verdict = _verdict(_pf07(protected_stores=stores))
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == ("the ACL of the authority_store is not shown",)


def test_an_extended_acl_is_unconfirmed() -> None:
    verdict = _verdict(_pf07(protected_stores=_stores(anchor_key={"extended_acl": True})))
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == ("the anchor_key has an extended ACL",)


def test_a_mode_that_already_lets_the_harness_read_fails_whatever_the_acl() -> None:
    stores = _stores(anchor_key={"mode": "0404", "extended_acl": True})
    verdict = _verdict(_pf07(protected_stores=stores))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the harness can read the anchor_key",)


@pytest.mark.parametrize("acl", ["no", 0, None])
def test_a_malformed_acl_fact_fails(acl: Any) -> None:
    verdict = _verdict(_pf07(protected_stores=_stores(anchor_key={"extended_acl": acl})))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the anchor_key is malformed",)


def test_the_r_or_x_rule_for_a_directory_stays() -> None:
    """W55 decision 3 kept: search (x) alone on the store is a read."""
    verdict = _verdict(_pf07(protected_stores=_stores(authority_store={"mode": "0701"})))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the harness can read the authority_store",)


# ---------------------------------------------------------------- the socket's mode


@pytest.mark.parametrize("mode", ["660", "06600", "0o660", ""])
def test_the_socket_mode_is_four_octal_digits(mode: str) -> None:
    verdict = _verdict(_pf07(docker_socket={"uid": 0, "gid": DOCKER_GID, "mode": mode}))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the Docker socket's owner, group or mode is malformed",)
