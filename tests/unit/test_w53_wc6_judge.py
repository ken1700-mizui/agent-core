"""W53 (W-C6): the E-6 judge's weaknesses, red first on the frozen judge.

Each case of P109 3.2 (W51-D2, D3, D7, X1, X2) and of C02 T17-F1, T17-F2 and
the judge side of T17-F3 is a test here. The file is self-contained (no new
fixture), so that it runs unchanged against the frozen judge (dfe1e09,
blob d3d63af), where every weakness test fails, and against the corrected
judge, where every one passes. ``_judge`` passes the approved expectation and
the out-of-VM record only to a judge that accepts them.

Every value here is synthetic. Nothing runs a VM, Docker or a real model.
"""

from __future__ import annotations

import copy
import hashlib
import inspect
import json
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.supervisor import Registration
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from support import builders as b
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_independent as ind
from support import supervisor_world as dsw
from support.e6_spec_fixture import good_facts, spec_doc

MS = 1_000_000
CAP0 = "0000000000000000"

# ---------------------------------------------------------------- approved context

USERS = {
    "p1": "agentcore-p1",
    "p2": "agentcore-p2",
    "ds": "agentcore-ds",
    "collector": "agentcore-e6-collector",
    "authority": "agentcore-e6-authority",
    "harness": "agentcore-e6-harness",
}
UIDS = {"p1": 3001, "p2": 3002, "ds": 3003, "collector": 3004, "authority": 3005, "harness": 3006}
EXPECTED_DOC: dict[str, Any] = {
    "users": dict(USERS),
    "docker_version": "27.3.1",
    "storage_approval_ref": "owner-storage-approval-1",
    "environment_doc_sha256": "1" * 64,
    "preparation_doc_sha256": "2" * 64,
    "procedure_sha256": {"destruction": "3" * 64, "stop_test": "4" * 64, "vm_lifetime": "5" * 64},
    # W56: only P2 is approved for the Docker socket
    "docker_socket_roles": ["p2"],
    # W57 (P114 J3): the approved paths of the authority's store and key
    "authority_store_path": "/var/lib/agentcore-e6-authority",
    "anchor_key_path": "/var/lib/agentcore-e6-authority/anchor.key",
    # W58 (designer decision 2): the two groups' roles, approved values
    "ipc_group_roles": ["p1", "p2"],
    "ds_group_roles": ["ds", "p2"],
    # W59 (W58 judgment 2; W51 item 14): the work image's approved ID
    "work_image_id": "sha256:" + "9" * 64,
}
# W57 (PL4): each role's supplementary groups (docker 999, agentcore-ipc 990,
# agentcore-ds = the DS's primary group)
MEMBERS: dict[str, list[int]] = {
    "p1": [990],
    "p2": [999, UIDS["ds"], 990],
    "ds": [],
    "collector": [],
    "authority": [],
    "harness": [],
}
UNIT = {
    "KillMode": "control-group",
    "KillSignal": "9",
    "TimeoutStopUSec": "2s",
    "Restart": "always",
    "RestartUSec": "1s",
    "WatchdogUSec": "5s",
    "Delegate": "yes",
    "NotifyAccess": "main",
}
DAEMON = {
    "userns-remap": "default",
    "no-new-privileges": True,
    "icc": False,
    "live-restore": False,
    "log-driver": "json-file",
    "log-opts": {"max-size": "1m", "max-file": "1"},
    "exec-opts": ["native.cgroupdriver=cgroupfs"],
}
TP4 = [
    "cgroup:cgroup_rmdir",
    "cgroup:cgroup_attach_task",
    "sched:sched_process_exit",
    "signal:signal_generate",
]
TP5 = [*TP4, "sched:sched_process_fork"]
MANIFEST = [
    {"path": "preflight.json", "bytes": 1234, "sha256": "6" * 64},
    {"path": "ds/preflight-record.log", "bytes": 99, "sha256": "7" * 64},
]


def _canonical(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


LEDGER = {
    "PF-10": {"manifest_sha256": _canonical(MANIFEST)},
    # W55: the out-of-VM record of the procedure digests (PF-11)
    "PF-11": {"procedure_sha256": dict(EXPECTED_DOC["procedure_sha256"])},
}


def _expected() -> Any:
    make = getattr(e6, "preflight_expected", None)
    return make(copy.deepcopy(EXPECTED_DOC)) if make is not None else None


def _judge(facts: dict[str, Any], *, expected: bool = True, ledger: Any = LEDGER) -> dict[str, Any]:
    """The judge with the approved expectation and the out-of-VM record, when
    it accepts them (the corrected judge); the frozen judge takes facts only."""
    params = inspect.signature(e6.judge_preflight).parameters
    if "expected" not in params:
        return e6.judge_preflight(facts)
    return e6.judge_preflight(facts, _expected() if expected else None, ledger=ledger)


def _one(item: str, facts: dict[str, Any], **kw: Any) -> Any:
    return _judge({item: facts}, **kw)[item]


def _pf07(**change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "users": {r: {"name": USERS[r], "uid": UIDS[r]} for r in USERS},
        "ds_cap_eff": CAP0,
        "docker_socket": {"uid": 0, "gid": 999, "mode": "0660", "extended_acl": False},
        # W55: the groups of every role, the docker group and the stores
        "docker_group_gid": 999,
        # W57 (PL4): the agentcore-ipc and agentcore-ds groups
        "ipc_group_gid": 990,
        "ds_group_gid": UIDS["ds"],
        # W56: P2 alone in the docker group (the approved socket role)
        "groups": {r: {"primary": UIDS[r], "gids": [UIDS[r], *MEMBERS[r]]} for r in USERS},
        "protected_stores": {
            "authority_store": {
                "path": "/var/lib/agentcore-e6-authority",
                "is_dir": True,
                "uid": UIDS["authority"],
                "gid": UIDS["authority"],
                "mode": "0700",
                "extended_acl": False,
            },
            "anchor_key": {
                "path": "/var/lib/agentcore-e6-authority/anchor.key",
                "is_dir": False,
                "uid": UIDS["authority"],
                "gid": UIDS["authority"],
                "mode": "0400",
                "extended_acl": False,
            },
        },
    }
    facts.update(change)
    sock = facts.get("docker_socket")
    if isinstance(sock, dict) and "uid" in sock and "extended_acl" not in sock:
        # W57 (P114 J1): a socket written before the ACL fact shows "no ACL"
        facts["docker_socket"] = {**sock, "extended_acl": False}
    return facts


def _p1_in(*gids: int) -> dict[str, Any]:
    """W55: the PF-07 groups with P1 also in ``gids`` (W57: and in its
    agentcore-ipc group)."""
    groups: dict[str, Any] = _pf07()["groups"]
    groups["p1"]["gids"] = [UIDS["p1"], *MEMBERS["p1"], *gids]
    return groups


def _pf05(**change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "docker_version": "27.3.1",
        "security_options": ["name=apparmor", "name=seccomp,profile=builtin", "name=userns"],
        "docker_default_profile": "docker-default (enforce)",
        "cgroup_driver": "cgroupfs",
        "daemon_json": copy.deepcopy(DAEMON),
    }
    facts.update(change)
    return facts


def _pf10(**change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "manifest": copy.deepcopy(MANIFEST),
        "manifest_sha256": _canonical(MANIFEST),
        "storage_approval_ref": EXPECTED_DOC["storage_approval_ref"],
        "storage_approval_ref_source_sha256": EXPECTED_DOC["environment_doc_sha256"],
    }
    facts.update(change)
    return facts


def _pf11(**change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "approved_procedure_sha256": dict(EXPECTED_DOC["procedure_sha256"]),
        "source": EXPECTED_DOC["preparation_doc_sha256"],
    }
    facts.update(change)
    return facts


def _pf12(**change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "area": "/srv/agentcore/area",
        "euid": 3001,
        "ancestors": [
            {"path": "/", "is_dir": True, "uid": 0, "mode": "0755", "sticky": False},
            {"path": "/srv", "is_dir": True, "uid": 0, "mode": "0755", "sticky": False},
            {
                "path": "/srv/agentcore",
                "is_dir": True,
                "uid": 3001,
                "mode": "0755",
                "sticky": False,
            },
        ],
        "area_entry": {
            "path": "/srv/agentcore/area",
            "is_dir": True,
            "uid": 3001,
            "mode": "0700",
            "dev": 2049,
        },
    }
    facts.update(change)
    return facts


def _ancestor(facts: dict[str, Any], i: int, **change: Any) -> dict[str, Any]:
    facts = copy.deepcopy(facts)
    facts["ancestors"][i].update(change)
    return facts


# ---------------------------------------------------------------- P109 3.2, verbatim

DOCKER_OK = {
    "docker_version": "27.3.1",
    "security_options": ["name=apparmor", "name=seccomp,profile=builtin", "name=userns"],
    "cgroup_driver": "cgroupfs",
}
X2_UNIT = {k: v for k, v in UNIT.items() if k != "NotifyAccess"}
P109: list[tuple[str, str, dict[str, Any], str]] = [
    # (case, item, the facts as P109 gave them, the result after W53 ("!PASS": not PASS))
    ("D2-a", "PF-07", {"uids": [1001, 1002, 1003], "ds_cap_eff": CAP0}, "!PASS"),
    ("D2-b", "PF-07", {"uids": [1001, 1002, 1003, 1004, 1005], "ds_cap_eff": CAP0}, "!PASS"),
    ("D2-c", "PF-07", {"uids": [0, 1001, 1002, 1003, 1004, 1005], "ds_cap_eff": CAP0}, "!PASS"),
    ("D2-d", "PF-07", {"uids": [1001, 1001, 1002, 1003], "ds_cap_eff": CAP0}, "!PASS"),
    ("D2-e", "PF-07", {"uids": [1001, 1002], "ds_cap_eff": CAP0}, "!PASS"),
    (
        "D2-f",
        "PF-07",
        {"uids": [1001, 1002, 1003], "ds_cap_eff": CAP0, "p1_reaches_docker_socket": True},
        "!PASS",
    ),
    ("D3-a", "PF-01", {"release": "6.8.0-49-generic", "tracepoints": TP5}, e6.PASS),
    ("D3-b", "PF-01", {"release": "6.8.0-49-generic", "tracepoints": TP4}, "!PASS"),
    ("D3-c", "PF-01", {"release": "4.19.0", "tracepoints": TP5}, "!PASS"),
    ("D3-d", "PF-01", {"release": "3.10.0-1160.el7.x86_64", "tracepoints": TP4}, "!PASS"),
    ("D3-e", "PF-01", {"release": "5.13.0", "tracepoints": TP5}, "!PASS"),
    ("D3-f", "PF-01", {"release": "not-a-version", "tracepoints": TP5}, "!PASS"),
    ("D7-a", "PF-05", dict(DOCKER_OK), "!PASS"),  # no daemon.json shown
    ("D7-b", "PF-05", {**DOCKER_OK, "docker_version": "x"}, "!PASS"),
    ("D7-c", "PF-05", {**DOCKER_OK, "docker_version": "0.0.1-not-approved"}, "!PASS"),
    (
        "D7-d",
        "PF-05",
        {**DOCKER_OK, "daemon_json": {"no-new-privileges": False, "icc": True}},
        "!PASS",
    ),
    ("D7-e", "PF-05", {**DOCKER_OK, "security_options": "name=usernsXX"}, "!PASS"),
    ("D7-f", "PF-05", {**DOCKER_OK, "docker_version": ""}, "!PASS"),
    (
        "X1",
        "PF-06",
        {
            "container_cgroup_under_parent": True,
            "parent_owner_uid": 1001,
            "image_id": "sha256:" + "9" * 64,
        },
        "!PASS",
    ),
    (
        "X2",
        "PF-03",
        {"unit_settings": X2_UNIT, "invocation_id": "abc", "NotifyAccess": "all"},
        "!PASS",
    ),
]


@pytest.mark.parametrize(("case", "item", "facts", "after"), P109, ids=[c[0] for c in P109])
def test_p109_case_lands_on_the_closed_side(
    case: str, item: str, facts: dict[str, Any], after: str
) -> None:
    """Every P109 case, as P109 gave it, with and without the approved
    expectation: only the control D3-a passes."""
    for expected in (True, False):
        verdict = _one(item, copy.deepcopy(facts), expected=expected)
        if after == e6.PASS:
            assert verdict.result == e6.PASS, (case, verdict)
        else:
            assert verdict.result in (e6.FAIL, e6.UNCONFIRMED), (case, expected, verdict)


# ---------------------------------------------------------------- PF-07 (W51-D2, D9, D10)


def test_pf07_the_approved_layout_of_six_roles_passes() -> None:
    """D2-b/D2-c: the decided layout (OD-87-2 A + e6-harness, W50 1.1) passes."""
    assert _one("PF-07", _pf07()).result == e6.PASS


def _without(role: str) -> dict[str, Any]:
    users = _pf07()["users"]
    users.pop(role)
    return _pf07(users=users)


def _shared() -> dict[str, Any]:
    users = _pf07()["users"]
    users["collector"]["uid"] = UIDS["p2"]  # D2-d: two roles, one UID
    return _pf07(users=users)


def _root_role() -> dict[str, Any]:
    users = _pf07()["users"]
    users["authority"]["uid"] = 0  # D2-c: root is not a role
    return _pf07(users=users)


def _renamed() -> dict[str, Any]:
    users = _pf07()["users"]
    users["harness"]["name"] = "someone-else"
    return _pf07(users=users)


def _extra_role() -> dict[str, Any]:
    users = _pf07()["users"]
    users["admin"] = {"name": "admin", "uid": 4000}
    return _pf07(users=users)


@pytest.mark.parametrize(
    ("label", "build", "reason"),
    [
        ("D2-d shared UID", _shared, "two roles share a UID"),
        (
            "D2-c root as a role",
            _root_role,
            "the user authority is not its approved non-root account",
        ),
        (
            "D2-e a role missing",
            lambda: _without("harness"),
            "the users are not the approved roles",
        ),
        ("an extra role", _extra_role, "the users are not the approved roles"),
        ("a renamed account", _renamed, "the user harness is not its approved non-root account"),
        ("uids list only", lambda: {"uids": [1, 2, 3], "ds_cap_eff": CAP0}, None),
        (
            "DS keeps a capability",
            lambda: _pf07(ds_cap_eff="0000000000000400"),
            "the DS keeps a capability",
        ),
    ],
)
def test_pf07_rejects_a_layout_other_than_the_approved_one(
    label: str, build: Callable[[], dict[str, Any]], reason: str | None
) -> None:
    verdict = _one("PF-07", build())
    assert verdict.result == e6.FAIL, label
    if reason is not None:
        assert verdict.reasons == (reason,), label
    else:
        assert verdict.reasons == ("the users are not the approved roles",), label


@pytest.mark.parametrize(
    ("label", "change", "reason"),
    [
        (
            "D2-f: P1 in the socket's group, group-writable",
            {"groups": _p1_in(999)},
            "P1 is in the docker group",  # W55: the group itself is judged first
        ),
        (
            "D2-f: P1 in a non-docker group that owns the socket",
            {"groups": _p1_in(998), "docker_socket": {"uid": 0, "gid": 998, "mode": "0660"}},
            "P1 can reach the Docker socket",
        ),
        (
            "P1 owns the socket",
            {"docker_socket": {"uid": UIDS["p1"], "gid": 999, "mode": "0600"}},
            "P1 can reach the Docker socket",
        ),
        (
            "the socket is world-writable",
            {"docker_socket": {"uid": 0, "gid": 999, "mode": "0666"}},
            "P1 can reach the Docker socket",
        ),
        (
            "the facts say P1 reaches it",
            {"p1_reaches_docker_socket": True},
            "P1 can reach the Docker socket",
        ),
        (
            "a non-bool reach claim",
            {"p1_reaches_docker_socket": "no"},
            "P1 can reach the Docker socket",
        ),
    ],
)
def test_pf07_p1_must_not_reach_the_docker_socket(
    label: str, change: dict[str, Any], reason: str
) -> None:
    verdict = _one("PF-07", _pf07(**change))
    assert verdict.result == e6.FAIL, label
    assert verdict.reasons == (reason,), label


@pytest.mark.parametrize(
    "change",
    [
        {"docker_socket": None},
        {"groups": None},
        {"docker_socket": {"uid": 0, "gid": 999, "mode": "rw-rw----"}},
        {"docker_socket": {"uid": 0, "gid": True, "mode": "0660"}},
    ],
)
def test_pf07_an_unshown_socket_is_never_safe(change: dict[str, Any]) -> None:
    verdict = _one("PF-07", _pf07(**change))
    assert verdict.result == e6.FAIL
    assert verdict.reasons[0] in (
        "the Docker socket and the docker group are not shown",
        "the groups of every approved role are not shown",
        "the Docker socket's owner, group or mode is malformed",
    )


def test_pf07_a_group_readable_but_not_writable_socket_is_safe() -> None:
    # W55: P1 in the docker group is a FAIL of its own, so the socket's group
    # here is another group (the write bit is what is judged); W56: P2, the
    # approved socket role, owns it and so reaches it
    facts = _pf07(groups=_p1_in(998), docker_socket={"uid": UIDS["p2"], "gid": 998, "mode": "0640"})
    assert _one("PF-07", facts).result == e6.PASS


def test_pf07_without_an_approved_layout_is_unconfirmed() -> None:
    if "expected" not in inspect.signature(e6.judge_preflight).parameters:
        pytest.fail("the judge takes no approved expectation")
    assert _one("PF-07", _pf07(), expected=False).result == e6.UNCONFIRMED


# ---------------------------------------------------------------- PF-01 (W51-D3)


@pytest.mark.parametrize(
    ("release", "tracepoints", "reason"),
    [
        ("6.8.0-49-generic", TP4, "tracepoints missing: ['sched:sched_process_fork']"),
        ("4.19.0", TP5, "kernel 4.19.0 is older than 5.14"),
        ("5.13.0", TP5, "kernel 5.13.0 is older than 5.14"),
        ("5.9.0", TP5, "kernel 5.9.0 is older than 5.14"),
        ("3.10.0-1160.el7.x86_64", TP4, "kernel 3.10.0-1160.el7.x86_64 is older than 5.14"),
        (6, TP5, "no kernel release"),
        ("6.8.0", "sched:sched_process_fork", "the tracepoints are not a list of names"),
    ],
)
def test_pf01_kernel_5_14_and_five_tracepoints(release: Any, tracepoints: Any, reason: str) -> None:
    verdict = _one("PF-01", {"release": release, "tracepoints": tracepoints})
    assert verdict.result == e6.FAIL
    assert verdict.reasons == (reason,)


@pytest.mark.parametrize("release", ["5.14", "5.14.0-1", "6.8.0-49-generic", "10.0.0"])
def test_pf01_passes_from_5_14_with_the_five_tracepoints(release: str) -> None:
    assert _one("PF-01", {"release": release, "tracepoints": TP5}).result == e6.PASS


# ---------------------------------------------------------------- PF-05 (W51-D7, D11)


def test_pf05_the_approved_docker_passes() -> None:
    assert _one("PF-05", _pf05()).result == e6.PASS


@pytest.mark.parametrize(
    ("label", "change", "reason"),
    [
        ("D7-b version x", {"docker_version": "x"}, "not the approved fixed Docker version"),
        (
            "D7-c unapproved version",
            {"docker_version": "27.3.2"},
            "not the approved fixed Docker version",
        ),
        (
            "D7-e one string",
            {"security_options": "name=usernsXX"},
            "the security options are not a list of name=... options",
        ),
        (
            "D7-e a near name in a list",
            {"security_options": ["name=usernsXX", "name=apparmor"]},
            "userns-remap is not among the security options",
        ),
        (
            "an option without name=",
            {"security_options": ["userns", "name=apparmor"]},
            "the security options are not a list of name=... options",
        ),
        (
            "a name twice",
            {"security_options": ["name=userns", "name=userns"]},
            "the security options are not a list of name=... options",
        ),
        ("the systemd driver", {"cgroup_driver": "systemd"}, "the cgroup driver is not cgroupfs"),
    ],
)
def test_pf05_version_and_security_options_by_structure(
    label: str, change: dict[str, Any], reason: str
) -> None:
    verdict = _one("PF-05", _pf05(**change))
    assert verdict.result == e6.FAIL, label
    assert verdict.reasons == (reason,), label


def _daemon(**change: Any) -> dict[str, Any]:
    return {**copy.deepcopy(DAEMON), **change}


@pytest.mark.parametrize(
    ("label", "daemon"),
    [
        ("D7-d nnp false, icc true", {"no-new-privileges": False, "icc": True}),
        ("no-new-privileges false", _daemon(**{"no-new-privileges": False})),
        ("icc true", _daemon(icc=True)),
        ("icc as 0, not false", _daemon(icc=0)),
        ("no userns-remap", {k: v for k, v in DAEMON.items() if k != "userns-remap"}),
        ("other logs", _daemon(**{"log-opts": {"max-size": "10m", "max-file": "1"}})),
        ("an extra runtime", _daemon(**{"default-runtime": "runc-unsafe"})),
        ("not shown", None),
    ],
)
def test_pf05_daemon_json_is_the_approved_one(label: str, daemon: Any) -> None:
    verdict = _one("PF-05", _pf05(daemon_json=daemon))
    assert verdict.result == e6.FAIL, label
    assert verdict.reasons == (
        "daemon.json is not the approved one (no-new-privileges, icc, logs, userns-remap)",
    ), label


def test_pf05_without_an_approved_version_is_unconfirmed() -> None:
    if "expected" not in inspect.signature(e6.judge_preflight).parameters:
        pytest.fail("the judge takes no approved expectation")
    assert _one("PF-05", _pf05(), expected=False).result == e6.UNCONFIRMED


# ---------------------------------------------------------------- PF-06 (X1, W51-D12)


def test_pf06_x1_the_parent_must_be_owned_by_the_ds_uid() -> None:
    facts = {
        "PF-07": _pf07(),
        "PF-06": {
            "container_cgroup_under_parent": True,
            "parent_owner_uid": UIDS["p1"],
            "image_id": "sha256:" + "9" * 64,
        },
    }
    verdict = _judge(facts)["PF-06"]
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the parent cgroup is not owned by the DS UID",)
    facts["PF-06"]["parent_owner_uid"] = UIDS["ds"]
    assert _judge(facts)["PF-06"].result == e6.PASS


def test_pf06_without_the_ds_uid_shown_is_never_pass() -> None:
    facts = {
        "PF-06": {
            "container_cgroup_under_parent": True,
            "parent_owner_uid": UIDS["ds"],
            "image_id": "sha256:" + "9" * 64,
        }
    }
    assert _judge(facts)["PF-06"].result == e6.UNCONFIRMED
    facts["PF-07"] = _shared()  # PF-07 does not establish the DS UID
    assert _judge(facts)["PF-06"].result == e6.UNCONFIRMED


@pytest.mark.parametrize("owner", [True, "3003", None, -1])
def test_pf06_a_malformed_owner_fails(owner: Any) -> None:
    facts = {
        "PF-07": _pf07(),
        "PF-06": {
            "container_cgroup_under_parent": True,
            "parent_owner_uid": owner,
            "image_id": "sha256:" + "9" * 64,
        },
    }
    assert _judge(facts)["PF-06"].result == e6.FAIL


# ---------------------------------------------------------------- PF-03 (X2, W51-D13)


def test_pf03_notify_access_main_passes() -> None:
    assert _one("PF-03", {"unit_settings": dict(UNIT), "invocation_id": "inv"}).result == e6.PASS


@pytest.mark.parametrize(
    "settings",
    [
        {**UNIT, "NotifyAccess": "all"},
        {**UNIT, "NotifyAccess": "exec"},
        X2_UNIT,  # NotifyAccess not shown
    ],
)
def test_pf03_x2_notify_access_must_be_main(settings: dict[str, str]) -> None:
    verdict = _one("PF-03", {"unit_settings": settings, "invocation_id": "inv"})
    assert verdict.result == e6.FAIL


# ---------------------------------------------------------------- PF-10 (T17-F3)


def test_pf10_the_manifest_matches_its_digest_the_approval_and_the_record() -> None:
    assert _one("PF-10", _pf10()).result == e6.PASS


@pytest.mark.parametrize(
    ("label", "facts", "reason"),
    [
        (
            "T17-F3: zeros",
            {"export_manifest_sha256": "0" * 64, "storage_approval_ref": "ref"},
            "no manifest",
        ),
        (
            "digest not of the manifest",
            _pf10(manifest_sha256="8" * 64),
            "the manifest digest is not of the manifest",
        ),
        ("another storage", _pf10(storage_approval_ref="elsewhere"), "not the approved storage"),
        (
            "approval of another document",
            _pf10(storage_approval_ref_source_sha256="9" * 64),
            "the storage approval is not from the approved environment document",
        ),
        (
            "an absolute path",
            _pf10(manifest=[{"path": "/etc/passwd", "bytes": 1, "sha256": "6" * 64}]),
            "a manifest entry is malformed",
        ),
        (
            "a path with ..",
            _pf10(manifest=[{"path": "a/../b", "bytes": 1, "sha256": "6" * 64}]),
            "a manifest entry is malformed",
        ),
        (
            "a short digest",
            _pf10(manifest=[{"path": "a", "bytes": 1, "sha256": "6"}]),
            "a manifest entry is malformed",
        ),
        (
            "a path twice",
            _pf10(manifest=[MANIFEST[0], dict(MANIFEST[0], sha256="8" * 64)]),
            "a path is listed twice in the manifest",
        ),
    ],
)
def test_pf10_content_not_presence(label: str, facts: dict[str, Any], reason: str) -> None:
    verdict = _one("PF-10", facts)
    assert verdict.result == e6.FAIL, label
    assert verdict.reasons == (reason,), label


def test_pf10_needs_the_out_of_vm_record_and_must_match_it() -> None:
    if "expected" not in inspect.signature(e6.judge_preflight).parameters:
        pytest.fail("the judge takes no out-of-VM record")
    assert _one("PF-10", _pf10(), ledger=None).result == e6.UNCONFIRMED
    assert _one("PF-10", _pf10(), ledger={"PF-10": {}}).result == e6.UNCONFIRMED
    other = {"PF-10": {"manifest_sha256": "8" * 64}}
    verdict = _one("PF-10", _pf10(), ledger=other)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the manifest digest differs from the out-of-VM record",)
    assert _one("PF-10", _pf10(), expected=False).result == e6.UNCONFIRMED


# ---------------------------------------------------------------- PF-11 (T17-F3)


def test_pf11_the_three_approved_procedures_pass() -> None:
    assert _one("PF-11", _pf11()).result == e6.PASS


@pytest.mark.parametrize(
    ("label", "facts"),
    [
        ("T17-F3: one presence-only digest", {"cleanup_procedure_sha256": "1" * 64}),
        (
            "another destruction procedure",
            _pf11(
                approved_procedure_sha256={
                    **EXPECTED_DOC["procedure_sha256"],
                    "destruction": "0" * 64,
                }
            ),
        ),
        (
            "a procedure missing",
            _pf11(approved_procedure_sha256={"destruction": "3" * 64, "stop_test": "4" * 64}),
        ),
        ("another preparation document", _pf11(source="0" * 64)),
    ],
)
def test_pf11_content_not_presence(label: str, facts: dict[str, Any]) -> None:
    """Each carries the old presence-only claim too: the frozen judge passed it."""
    claimed = {"cleanup_procedure_sha256": "1" * 64, **facts}
    assert _one("PF-11", claimed).result == e6.FAIL, label


# ---------------------------------------------------------------- PF-12 (T17-F3, W51 3.4)


def test_pf12_the_safe_chain_and_a_private_area_pass() -> None:
    assert _one("PF-12", _pf12()).result == e6.PASS
    assert _one("PF-12", {**_pf12(), "ancestors_safe": True}).result == e6.PASS


def test_pf12_a_sticky_world_writable_ancestor_is_safe() -> None:
    facts = _ancestor(_pf12(), 1, mode="1777", sticky=True)
    assert _one("PF-12", facts).result == e6.PASS


@pytest.mark.parametrize(
    ("label", "facts"),
    [
        ("T17-F3: one flag, no detail", {"ancestors_safe": True}),
        ("world-writable, not sticky", _ancestor(_pf12(), 1, mode="0777")),
        ("group-writable", _ancestor(_pf12(), 2, mode="0775")),
        ("owned by another user", _ancestor(_pf12(), 1, uid=4242)),
        ("not a directory", _ancestor(_pf12(), 1, is_dir=False)),
        ("mode 1777 claimed not sticky", _ancestor(_pf12(), 1, mode="1777", sticky=False)),
        ("mode 1755 claimed not sticky", _ancestor(_pf12(), 1, mode="1755", sticky=False)),
        ("a link in the chain out of order", _ancestor(_pf12(), 1, path="/opt")),
        ("an ancestor missing", {**_pf12(), "ancestors": _pf12()["ancestors"][:2]}),
        (
            "the area group-readable",
            {**_pf12(), "area_entry": {**_pf12()["area_entry"], "mode": "0750"}},
        ),
        (
            "the area of another user",
            {**_pf12(), "area_entry": {**_pf12()["area_entry"], "uid": 0}},
        ),
        (
            "the area elsewhere",
            {**_pf12(), "area_entry": {**_pf12()["area_entry"], "path": "/srv/other"}},
        ),
        ("a relative area", {**_pf12(), "area": "srv/agentcore/area"}),
        ("a mode that is not octal", _ancestor(_pf12(), 0, mode="rwxr-xr-x")),
        (
            "the flag contradicts the detail",
            {**_ancestor(_pf12(), 1, mode="0777"), "ancestors_safe": True},
        ),
        ("a non-bool flag", {**_pf12(), "ancestors_safe": "yes"}),
    ],
)
def test_pf12_recomputed_from_each_ancestor(label: str, facts: dict[str, Any]) -> None:
    """Each claims ``ancestors_safe: true`` (unless the case is the flag
    itself): the frozen judge believed the flag."""
    claimed = {"ancestors_safe": True, **facts}
    assert _one("PF-12", claimed).result == e6.FAIL, label


# ---------------------------------------------------------------- T17-F1: RES-PIDS


@pytest.mark.parametrize(
    ("label", "facts", "result"),
    [
        (
            "approved 64, stopped at 63",
            {"forked": "63", "limit": "64", "stopped_by": "EAGAIN"},
            e6.PASS,
        ),
        (
            "approved 64, stopped at 64",
            {"forked": "64", "limit": "64", "stopped_by": "EAGAIN"},
            e6.PASS,
        ),
        (
            "T17-F1: limit 4096",
            {"forked": "4000", "limit": "4096", "stopped_by": "EAGAIN"},
            e6.FAIL,
        ),
        ("T17-F1: no limit, zero forks", {"forked": "0", "stopped_by": "EAGAIN"}, e6.FAIL),
        ("limit 64, zero forks", {"forked": "0", "limit": "64", "stopped_by": "EAGAIN"}, e6.FAIL),
        ("more than 64", {"forked": "65", "limit": "64", "stopped_by": "EAGAIN"}, e6.FAIL),
        ("a smaller limit", {"forked": "8", "limit": "8", "stopped_by": "EAGAIN"}, e6.FAIL),
        ("not stopped by EAGAIN", {"forked": "63", "limit": "64", "stopped_by": "OOM"}, e6.FAIL),
    ],
)
def test_t17_f1_res_pids_against_the_approved_64(
    label: str, facts: dict[str, str], result: str
) -> None:
    assert cases.judge_isolation("RES-PIDS", facts).result == result, label
    x = ind.IndependentExecution("run-1", "i-pids", "RES-PIDS", facts)
    assert ind.judge_independent(x, {}, run_id="run-1", environment_id="env").result == result


@pytest.mark.parametrize(
    "facts",
    [
        {"forked": "1", "limit": "sixty-four", "stopped_by": "EAGAIN"},
        {"forked": "²", "limit": "64", "stopped_by": "EAGAIN"},
        {"forked": 5, "limit": "64", "stopped_by": "EAGAIN"},
        {"forked": "5", "limit": 64, "stopped_by": "EAGAIN"},
    ],
)
def test_t17_f1_malformed_counts_are_a_verdict_not_an_exception(facts: dict[str, Any]) -> None:
    assert cases.judge_isolation("RES-PIDS", facts).result == e6.FAIL


# ---------------------------------------------------------------- T17-F2: J1 identity


class _Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


def _record(where: Path, layout: str) -> tuple[list[dict[str, Any]], Any, str]:
    sandbox = FakeSandbox()
    cg = dsw.ParentCgroups(sandbox) if layout == "a1-parent" else dsw.SandboxCgroups(sandbox)
    boot, n = _Boot(), [0]

    def stamp() -> int:
        n[0] += 1
        return boot.ms * MS + n[0] * 1_000

    ds = dsw.supervisor(where / "ds", cg, boot=boot, layout=layout, init=True, stamp=stamp)
    receipt, attempt = b.new_id(ReceiptId), b.new_id(AttemptId)
    kw: dict[str, Any] = {}
    if layout == "a1-parent":
        kw["cgroup_parent"] = ds.reserve(receipt).cgroup_parent
    sandbox.create(receipt, program_ref("hang"), 5_000, **kw)
    ds.register(
        Registration(
            receipt_id=receipt,
            attempt_id=attempt,
            container_id=container_id_of(receipt),
            deadline_ms=5_000,
            grace_ms=1_000,
            p2_instance=b.new_id(BrokerInstanceId),
        )
    )
    ds.confirm_start(receipt)
    sandbox.start_created(receipt)
    ds.started(receipt, fake_pid(receipt))
    boot.ms += 6_000
    ds.tick()
    boot.ms += 100
    ds.tick()
    receipts = {
        str(receipt): {"attempt_id": str(attempt), "case_id": "J-01", "expect": "deadline_stop"}
    }
    manifest = e6.Manifest(record_id=str(ds.record_id), receipts=receipts)
    ds.close()
    events = e6.load_record(where / "ds" / "deadline-supervisor.log", dsw.DS_KEY, manifest)
    return events, manifest, str(receipt)


@pytest.fixture
def where() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="w53-") as tmp:
        yield Path(tmp)


def _population(events: list[dict[str, Any]], manifest: Any, receipt: str) -> Any:
    return e6.judge_population(events, manifest, uncertainty_ns=MS)[receipt]


def test_t17_f2_a1_identity_recorded_after_the_registration_is_used(where: Path) -> None:
    events, manifest, receipt = _record(where, "a1-parent")
    assert _population(events, manifest, receipt).result == e6.PASS  # genuine
    reg = next(i for i, e in enumerate(events) if e.get("kind") == "register")
    kill = max(i for i, e in enumerate(events) if e.get("state") == "KILLED")
    recorded = events[reg]["cg_ino"]
    moved = copy.deepcopy(events)
    first = next(i for i, e in enumerate(moved) if e.get("kind") == "state")
    moved[first]["cg_ino"] = moved[reg].pop("cg_ino")
    assert _population(moved, manifest, receipt).result == e6.PASS
    moved[kill]["basis"]["expected_ino"] = recorded + 777
    moved[kill]["basis"]["obs"]["ino"] = recorded + 777
    verdict = _population(moved, manifest, receipt)
    assert verdict.result == e6.UNCONFIRMED
    assert "the observation is not of the recorded cgroup" in verdict.reasons


def _as_empty_read(events: list[dict[str, Any]], ino: int) -> list[dict[str, Any]]:
    forged = copy.deepcopy(events)
    k = max(i for i, e in enumerate(forged) if e.get("state") == "KILLED")
    basis = forged[k]["basis"]
    obs = dict(basis["obs"])
    obs.update(state="empty", ino=ino)
    obs.pop("owned", None)
    basis.update(
        confirmation_basis="same_cgroup_empty", expected_ino=ino, obs=obs, u_term_ns=obs["end_ns"]
    )
    return forged


def test_t17_f2_systemd_empty_read_of_another_cgroup_is_unconfirmed(where: Path) -> None:
    events, manifest, receipt = _record(where, "systemd")
    recorded = next(e["cg_ino"] for e in events if e.get("cg_ino") is not None)
    assert all(e.get("cg_ino") is None for e in events if e.get("kind") == "register")
    assert _population(_as_empty_read(events, recorded), manifest, receipt).result == e6.PASS
    verdict = _population(_as_empty_read(events, recorded + 777), manifest, receipt)
    assert verdict.result == e6.UNCONFIRMED
    assert "the observation is not of the recorded cgroup" in verdict.reasons


def test_t17_f2_j1_without_any_recorded_identity_is_unconfirmed(where: Path) -> None:
    events, _, _ = _record(where, "systemd")
    register = next(e for e in events if e.get("kind") == "register")
    killed = _as_empty_read(events, 4242)
    k = max(i for i, e in enumerate(killed) if e.get("state") == "KILLED")
    request = killed[killed[k]["basis"]["request_seq"]]
    verdict = e6.judge_j1(register, request, killed[k], uncertainty_ns=MS)
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == ("no recorded cgroup identity to compare the read with",)


# ---------------------------------------------------------------- the approved spec


def _doc(**change: Any) -> dict[str, Any]:
    doc = spec_doc()
    doc["qualification"]["preflight_expected"] = {**copy.deepcopy(EXPECTED_DOC), **change}
    return doc


def _load(doc: dict[str, Any]) -> Any:
    return e6.load_run_spec(doc, execution_sha="a" * 40, approved=frozenset({e6.spec_digest(doc)}))


@pytest.mark.parametrize(
    "change",
    [
        {"users": {k: v for k, v in USERS.items() if k != "harness"}},
        {"users": {**USERS, "harness": USERS["p1"]}},
        {"users": {**USERS, "admin": "root"}},
        {"docker_version": ""},
        {"environment_doc_sha256": "E" * 64},
        {"procedure_sha256": {"destruction": "3" * 64, "stop_test": "4" * 64}},
        {"procedure_sha256": {**EXPECTED_DOC["procedure_sha256"], "vm_lifetime": "x"}},
    ],
)
def test_a_malformed_preflight_expectation_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(e6.BoundsError):
        _load(_doc(**change))


def test_a_spec_without_a_preflight_expectation_is_refused() -> None:
    doc = spec_doc()
    doc["qualification"].pop("preflight_expected", None)
    with pytest.raises(e6.BoundsError):
        _load(doc)


def _facts(doc: dict[str, Any]) -> dict[str, Any]:
    facts = good_facts(doc)
    facts["items"].update(
        {
            "PF-01": {"release": "6.8.0", "tracepoints": TP5},
            "PF-03": {"unit_settings": dict(UNIT), "invocation_id": "inv"},
            "PF-05": _pf05(),
            "PF-06": {
                "container_cgroup_under_parent": True,
                "parent_owner_uid": UIDS["ds"],
                "image_id": "sha256:" + "9" * 64,
            },
            "PF-07": _pf07(),
            "PF-10": _pf10(),
            "PF-11": _pf11(),
            "PF-12": _pf12(),
        }
    )
    return facts


def test_qualification_judges_the_preflight_against_the_approved_spec() -> None:
    doc = _doc()
    spec, facts = _load(doc), _facts(doc)
    if "ledger" not in inspect.signature(e6.judge_qualification).parameters:
        pytest.fail("the qualification takes no out-of-VM record")
    verdicts = e6.judge_qualification(facts, spec, ledger=LEDGER)
    assert {k: v.result for k, v in verdicts.items()} == dict.fromkeys(verdicts, e6.PASS)
    assert e6.judge_qualification(facts, spec)["PF-10"].result == e6.UNCONFIRMED
    facts["items"]["PF-05"]["docker_version"] = "27.3.2"
    assert e6.judge_qualification(facts, spec, ledger=LEDGER)["PF-05"].result == e6.FAIL
