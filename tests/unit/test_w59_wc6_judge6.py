"""W59 (W-C6, sixth round): the designer's decisions on P116, red first on
the frozen judge (fa93376).

- K1 (W50 BC-10): the judge judges the layout of the authority's store and
  the anchor key itself: no group and no other bit. None of p1, p2, ds,
  collector and harness reads or writes them; the role the mode lets in is
  named (the harness first, as in W55-W58), or else the bit itself. The
  ACL rule stays.
- I2: the owner's bits let the authority use them: ``r`` on the key,
  ``rwx`` on the store.
- K2: the key is directly in the store (``dirname(key) == store``), when
  the approval is read and again when the judge takes it.
- I1: ``judge_preflight`` checks the approved values again (the roles
  against the approved constants, the paths and the image ID by their
  forms); an instance made otherwise than by ``preflight_expected`` (for
  example ``dataclasses.replace``) with other values is a ``BoundsError``.
- Item 14 (W58 judgment 2; W51 item 14; PF-06): ``work_image_id`` is an
  approved value, and a temporary container whose image ID differs from it
  is a FAIL, named before the placement.

The file is self-contained, so that it runs unchanged against the frozen
judge: there the approval cannot carry ``work_image_id`` and is built
without it where a test is about the PF-07 facts. Every value is synthetic.
"""

from __future__ import annotations

import copy
import dataclasses
from typing import Any

import pytest

from support import e6_evidence as e6

CAP0 = "0000000000000000"
DOCKER_GID = 999
IPC_GID = 990
OTHER_GID = 777
USERS = {
    "p1": "agentcore-p1",
    "p2": "agentcore-p2",
    "ds": "agentcore-ds",
    "collector": "agentcore-e6-collector",
    "authority": "agentcore-e6-authority",
    "harness": "agentcore-e6-harness",
}
UIDS = {"p1": 3201, "p2": 3202, "ds": 3203, "collector": 3204, "authority": 3205, "harness": 3206}
DS_GID = UIDS["ds"]
STORE = "/var/lib/agentcore-e6-authority"
KEY = STORE + "/anchor.key"
IMAGE = "sha256:" + "6" * 64
OTHER_IMAGE = "sha256:" + "7" * 64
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
    # W59: the work image's approved ID
    "work_image_id": IMAGE,
}
LABEL = {
    "harness": "the harness",
    "p1": "P1",
    "p2": "P2",
    "ds": "the DS",
    "collector": "the collector",
}
MEMBERS: dict[str, list[int]] = {
    "p1": [IPC_GID],
    "p2": [DOCKER_GID, DS_GID, IPC_GID],
    "ds": [],
    "collector": [],
    "authority": [],
    "harness": [],
}
_DROP = object()


def _fields() -> set[str]:
    return set(getattr(e6.PreflightExpected, "__dataclass_fields__", {}))


def _doc(**change: Any) -> dict[str, Any]:
    """The W59 approval document."""
    doc = copy.deepcopy(DOC)
    doc.update(change)
    return {k: v for k, v in doc.items() if v is not _DROP}


def _approval(**change: Any) -> Any:
    """The approval the judge takes (on the frozen judge, without
    ``work_image_id``, which it refuses as an unknown key)."""
    doc = _doc(**change)
    if "work_image_id" not in _fields():
        doc.pop("work_image_id", None)
    return e6.preflight_expected(doc)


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


def _stores(**change: dict[str, Any]) -> dict[str, Any]:
    stores = {
        "authority_store": _entry(STORE, is_dir=True, mode="0700"),
        "anchor_key": _entry(KEY, is_dir=False, mode="0400"),
    }
    for what, fields in change.items():
        stores[what].update(fields)
    return stores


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


def _stores_verdict(groups: dict[str, Any] | None = None, **change: dict[str, Any]) -> Any:
    facts = _pf07(protected_stores=_stores(**change))
    if groups is not None:
        facts["groups"] = groups
    return _verdict(facts)


def _fail(verdict: Any, reason: str) -> None:
    assert verdict.result == e6.FAIL, verdict
    assert verdict.reasons == (reason,), verdict


def test_the_decided_layout_passes() -> None:
    """The control: E-5's layout, the store 0700 and the key 0400."""
    verdict = _verdict(_pf07())
    assert verdict.result == e6.PASS, verdict.reasons


# ---------------------------------------------------------------- K1


DENIED = ("p1", "p2", "ds", "collector")


def _named(role: str) -> str:
    """The role named for a role's primary group: the DS's primary group is
    agentcore-ds, which P2 is in too, and P2 comes before the DS."""
    return LABEL["p2" if role == "ds" else role]


@pytest.mark.parametrize("role", DENIED)
def test_k1_a_role_reading_the_key_through_its_group_fails(role: str) -> None:
    """P116 K1 (F-p1/p2/ds/collector-reads-key): the key 0440 in a role's
    primary group was a PASS; BC-10 lists every one of these roles."""
    verdict = _stores_verdict(anchor_key={"gid": UIDS[role], "mode": "0440"})
    _fail(verdict, f"{_named(role)} can read the anchor_key")


@pytest.mark.parametrize("role", DENIED)
def test_k1_a_role_writing_the_key_through_its_group_fails(role: str) -> None:
    verdict = _stores_verdict(anchor_key={"gid": UIDS[role], "mode": "0420"})
    _fail(verdict, f"{_named(role)} can write the anchor_key")


@pytest.mark.parametrize("role", DENIED)
@pytest.mark.parametrize(("mode", "how"), [("0750", "read"), ("0710", "read"), ("0720", "write")])
def test_k1_a_role_using_the_store_through_its_group_fails(role: str, mode: str, how: str) -> None:
    """A directory is read by listing or searching it (r or x), written by w;
    P116 F-p1-writes-store (0730, P1's group) was a PASS."""
    verdict = _stores_verdict(authority_store={"gid": UIDS[role], "mode": mode})
    _fail(verdict, f"{_named(role)} can {how} the authority_store")


@pytest.mark.parametrize("role", DENIED)
def test_k1_a_role_in_a_supplementary_group_of_the_key_fails(role: str) -> None:
    groups = _groups(**{role: [*MEMBERS[role], OTHER_GID]})
    verdict = _stores_verdict(groups, anchor_key={"gid": OTHER_GID, "mode": "0440"})
    _fail(verdict, f"{LABEL[role]} can read the anchor_key")


def test_k1_the_store_open_to_agentcore_ipc_fails() -> None:
    """P116 F-store-group-ipc: 0770 for agentcore-ipc (P1 and P2) was a PASS;
    the first role it lets in is named."""
    _fail(
        _stores_verdict(authority_store={"gid": IPC_GID, "mode": "0770"}),
        "P1 can read the authority_store",
    )


@pytest.mark.parametrize("role", DENIED)
def test_k1_a_store_or_key_owned_by_another_role_fails(role: str) -> None:
    """The owner is judged right after the harness (W57's reason kept)."""
    for what in ("anchor_key", "authority_store"):
        verdict = _stores_verdict(**{what: {"uid": UIDS[role]}})
        _fail(verdict, f"the {what} is not owned by the authority")


@pytest.mark.parametrize(
    ("what", "mode"),
    [
        ("anchor_key", "0440"),
        ("anchor_key", "0410"),
        ("anchor_key", "0401"),
        ("anchor_key", "0470"),
        ("authority_store", "0740"),
        ("authority_store", "0770"),
    ],
)
def test_k1_a_group_or_other_bit_fails_even_when_no_role_uses_it(what: str, mode: str) -> None:
    """The group is the authority's own and no role is in it, or the bit is
    one no role uses (x on a file): BC-10 asks for no group and no other
    permission at all."""
    _fail(
        _stores_verdict(**{what: {"mode": mode}}),
        f"the {what} gives its group or others a permission",
    )


def test_k1_the_harness_is_named_first() -> None:
    """Every role reads a world-readable key: the harness is named, as in
    W55-W58."""
    _fail(_stores_verdict(anchor_key={"mode": "0404"}), "the harness can read the anchor_key")


def test_k1_a_root_owned_key_is_not_the_authority_s() -> None:
    _fail(
        _stores_verdict(anchor_key={"uid": 0, "gid": 0}),
        "the anchor_key is not owned by the authority",
    )


@pytest.mark.parametrize(
    ("what", "mode"),
    [
        ("anchor_key", "0600"),
        ("anchor_key", "0700"),
    ],
)
def test_k1_owner_bits_alone_pass(what: str, mode: str) -> None:
    """The owner's own bits give no role anything. (W59 also passed the
    store 1700 and 2700; W60 designer decision 1 makes a set-ID or sticky
    bit a FAIL: ``test_w60_wc6_judge7.py``.)"""
    verdict = _stores_verdict(**{what: {"mode": mode}})
    assert verdict.result == e6.PASS, (mode, verdict.reasons)


def test_k1_the_acl_rule_stays() -> None:
    """A closed mode still needs the ACL fact without an extended ACL."""
    verdict = _stores_verdict(anchor_key={"extended_acl": True})
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == ("the anchor_key has an extended ACL",)
    verdict = _stores_verdict(anchor_key={"extended_acl": True}, authority_store={"mode": "0740"})
    _fail(verdict, "the authority_store gives its group or others a permission")


# ---------------------------------------------------------------- I2


@pytest.mark.parametrize("mode", ["0000", "0200", "0100", "0300"])
def test_i2_a_key_the_authority_cannot_read_fails(mode: str) -> None:
    """P116 I2 (F-key-0000) was a PASS."""
    _fail(_stores_verdict(anchor_key={"mode": mode}), "the authority cannot read the anchor_key")


@pytest.mark.parametrize("mode", ["0000", "0600", "0500", "0300", "0400", "0100"])
def test_i2_a_store_the_authority_cannot_fully_use_fails(mode: str) -> None:
    """P116 I2 (F-store-0000) was a PASS; the store needs rwx for its owner."""
    _fail(
        _stores_verdict(authority_store={"mode": mode}),
        "the authority cannot read, write and search the authority_store",
    )


def test_i2_outranks_an_unknown_acl() -> None:
    verdict = _stores_verdict(anchor_key={"mode": "0000"}, authority_store={"extended_acl": True})
    _fail(verdict, "the authority cannot read the anchor_key")


# ---------------------------------------------------------------- K2


@pytest.mark.parametrize("key", [STORE + "/sub/anchor.key", STORE + "/a/b/anchor.key"])
def test_k2_an_approved_key_below_a_subdirectory_is_refused(key: str) -> None:
    """P116 K2 (A-key-nested, F-nested-approved) was accepted and PASSed."""
    with pytest.raises(e6.BoundsError, match="not directly in the authority's store"):
        e6.preflight_expected(_doc(anchor_key_path=key))


@pytest.mark.parametrize(
    "change",
    [
        {
            "authority_store_path": "/var/lib/./agentcore-e6-authority",
            "anchor_key_path": "/var/lib/./agentcore-e6-authority/anchor.key",
        },
        {
            "authority_store_path": "/var/lib/../agentcore-e6-authority",
            "anchor_key_path": "/var/lib/../agentcore-e6-authority/anchor.key",
        },
        {
            "authority_store_path": "/var//lib/agentcore-e6-authority",
            "anchor_key_path": "/var//lib/agentcore-e6-authority/anchor.key",
        },
        {
            "authority_store_path": "var/lib/agentcore-e6-authority",
            "anchor_key_path": "var/lib/agentcore-e6-authority/anchor.key",
        },
        {"authority_store_path": "/", "anchor_key_path": "/anchor.key"},
        {"anchor_key_path": STORE},
        {"anchor_key_path": STORE + "2/anchor.key"},
        {"anchor_key_path": "/etc/anchor.key"},
    ],
)
def test_k2_the_path_rules_before_it_keep_their_reason(change: dict[str, str]) -> None:
    """K2 adds a rule after the path rules of W57; a path those rules refuse
    (``.``, ``..``, ``//``, relative, ``/``, the key the store itself or
    outside it) is still refused by them, and named so, even where the key
    is directly in the store."""
    with pytest.raises(
        e6.BoundsError, match="the authority's store and the anchor key below it need their paths"
    ):
        e6.preflight_expected(_doc(**change))


def test_k2_a_key_directly_in_another_approved_store_is_accepted() -> None:
    approval = e6.preflight_expected(
        _doc(authority_store_path="/srv/auth", anchor_key_path="/srv/auth/k")
    )
    assert approval.anchor_key_path == "/srv/auth/k"


def test_k2_a_nested_key_in_the_facts_is_not_at_its_path() -> None:
    nested = _stores(anchor_key={"path": STORE + "/sub/anchor.key"})
    _fail(_verdict(_pf07(protected_stores=nested)), "the anchor_key is not at its approved path")


def test_k2_a_nested_key_made_by_replace_is_refused_by_the_judge() -> None:
    approval = dataclasses.replace(
        e6.preflight_expected(_doc()), anchor_key_path=STORE + "/sub/anchor.key"
    )
    nested = _stores(anchor_key={"path": STORE + "/sub/anchor.key"})
    with pytest.raises(e6.BoundsError, match="not directly in the authority's store"):
        _verdict(_pf07(protected_stores=nested), approval)


# ---------------------------------------------------------------- I1


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        (
            "docker_socket_roles",
            frozenset({"p1", "p2"}),
            "docker_socket_roles is not the approved roles",
        ),
        (
            "docker_socket_roles",
            frozenset({"p2", "ds"}),
            "docker_socket_roles is not the approved roles",
        ),
        ("docker_socket_roles", frozenset(), "docker_socket_roles is not the approved roles"),
        ("docker_socket_roles", {"p2"}, "docker_socket_roles is not the approved roles"),
        ("docker_socket_roles", ("p2",), "docker_socket_roles is not the approved roles"),
        (
            "ipc_group_roles",
            frozenset({"p1", "p2", "ds"}),
            "ipc_group_roles is not the approved roles",
        ),
        ("ipc_group_roles", frozenset({"p2"}), "ipc_group_roles is not the approved roles"),
        ("ipc_group_roles", ["p1", "p2"], "ipc_group_roles is not the approved roles"),
        (
            "ds_group_roles",
            frozenset({"ds", "p2", "collector"}),
            "ds_group_roles is not the approved roles",
        ),
        ("ds_group_roles", frozenset({"ds"}), "ds_group_roles is not the approved roles"),
        (
            "authority_store_path",
            "/var//lib/agentcore-e6-authority",
            "the store or key path is not an approved path",
        ),
        ("authority_store_path", STORE + "/", "the store or key path is not an approved path"),
        ("authority_store_path", "var/lib/x", "the store or key path is not an approved path"),
        ("authority_store_path", 5, "the store or key path is not an approved path"),
        (
            "anchor_key_path",
            STORE + "/../anchor.key",
            "the store or key path is not an approved path",
        ),
        (
            "anchor_key_path",
            "/etc/anchor.key",
            "the anchor key is not directly in the authority's store",
        ),
        ("anchor_key_path", STORE, "the anchor key is not directly in the authority's store"),
        ("work_image_id", "busybox", "the work image ID is not an image ID"),
        ("work_image_id", None, "the work image ID is not an image ID"),
    ],
)
def test_i1_the_judge_checks_the_approved_values_again(field: str, value: Any, reason: str) -> None:
    """P116 I1 (D2-approval-widened-replace): an instance widened by
    ``dataclasses.replace`` was taken as it is."""
    approval = dataclasses.replace(e6.preflight_expected(_doc()), **{field: value})
    with pytest.raises(
        e6.BoundsError, match="the preflight expectation is not an approved one"
    ) as err:
        e6.judge_preflight({"PF-07": _pf07()}, approval, ledger={})
    assert str(err.value).endswith(reason)


def test_i1_a_widened_ipc_role_no_longer_passes() -> None:
    """P116's exact case: the DS in agentcore-ipc with ``ipc_group_roles``
    widened by ``dataclasses.replace``."""
    approval = dataclasses.replace(
        e6.preflight_expected(_doc()), ipc_group_roles=frozenset({"p1", "p2", "ds"})
    )
    facts = _pf07(groups=_groups(ds=[IPC_GID]))
    with pytest.raises(e6.BoundsError, match="ipc_group_roles is not the approved roles"):
        _verdict(facts, approval)


def test_i1_a_copy_with_the_same_values_and_a_raw_dict_stay_as_before() -> None:
    approval = e6.preflight_expected(_doc())
    assert _verdict(_pf07(), dataclasses.replace(approval)).result == e6.PASS
    assert (
        _verdict(_pf07(), dataclasses.replace(approval, docker_version="27.3.2")).result == e6.PASS
    )
    raw_doc: Any = _doc()
    raw = e6.judge_preflight({"PF-07": _pf07()}, raw_doc, ledger={})["PF-07"]
    assert raw.result == e6.UNCONFIRMED


# ---------------------------------------------------------------- item 14


def _pf06(**change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "container_cgroup_under_parent": True,
        "parent_owner_uid": UIDS["ds"],
        "image_id": IMAGE,
    }
    facts.update(change)
    return {k: v for k, v in facts.items() if v is not _DROP}


def _pf06_verdict(facts: dict[str, Any], approval: Any = _DROP) -> Any:
    expected = e6.preflight_expected(_doc()) if approval is _DROP else approval
    return e6.judge_preflight({"PF-06": facts, "PF-07": _pf07()}, expected, ledger={})["PF-06"]


def test_item14_the_approved_image_passes() -> None:
    verdict = _pf06_verdict(_pf06())
    assert verdict.result == e6.PASS, verdict.reasons


def test_item14_another_image_fails() -> None:
    """W58 judgment 2 (W51 item 14: a different image ID is a FAIL)."""
    _fail(
        _pf06_verdict(_pf06(image_id=OTHER_IMAGE)),
        "the temporary container's image is not the approved work image",
    )


def test_item14_the_image_is_named_before_the_placement() -> None:
    """Item 14 does not run another image, so its placement is not shown."""
    facts = _pf06(image_id=OTHER_IMAGE, container_cgroup_under_parent=_DROP, parent_owner_uid=_DROP)
    _fail(_pf06_verdict(facts), "the temporary container's image is not the approved work image")


def test_item14_no_image_id_fails() -> None:
    _fail(_pf06_verdict(_pf06(image_id=_DROP)), "the image of the temporary container is not shown")


@pytest.mark.parametrize(
    "image",
    [
        "",
        "busybox",
        "busybox@sha256:" + "6" * 64,
        "6" * 64,
        "sha256:" + "6" * 63,
        "sha256:" + "A" * 64,
        "sha256:" + "6" * 64 + "\n",
        " sha256:" + "6" * 64,
        5,
        ["sha256:" + "6" * 64],
    ],
)
def test_item14_a_malformed_image_id_fails(image: Any) -> None:
    """W60 (designer decision 2): a malformed ID has its own reason; an
    ``image_id: null`` (no image) is UNCONFIRMED (``test_w60_wc6_judge7.py``)."""
    _fail(
        _pf06_verdict(_pf06(image_id=image)), "the image ID of the temporary container is malformed"
    )


def test_item14_without_an_approval_it_is_unconfirmed() -> None:
    verdict = _pf06_verdict(_pf06(), approval=None)
    assert verdict.result == e6.UNCONFIRMED
    _fail(
        _pf06_verdict(_pf06(image_id="busybox"), approval=None),
        "the image ID of the temporary container is malformed",
    )


def test_item14_the_approval_needs_the_image_id() -> None:
    with pytest.raises(e6.BoundsError, match="the preflight expectation is malformed"):
        e6.preflight_expected(_doc(work_image_id=_DROP))


@pytest.mark.parametrize(
    "image",
    [
        None,
        "",
        "busybox",
        "busybox@sha256:" + "6" * 64,
        "6" * 64,
        "sha256:" + "6" * 63,
        "sha256:" + "6" * 65,
        "sha256:" + "A" * 64,
        "SHA256:" + "6" * 64,
        "sha256:" + "6" * 64 + "\n",
        "sha512:" + "6" * 64,
        5,
        ["sha256:" + "6" * 64],
    ],
)
def test_item14_a_malformed_approved_image_id_is_refused(image: Any) -> None:
    with pytest.raises(e6.BoundsError, match="the work image needs its approved image ID"):
        e6.preflight_expected(_doc(work_image_id=image))


def test_item14_the_approval_keeps_the_image_id() -> None:
    assert e6.preflight_expected(_doc()).work_image_id == IMAGE
