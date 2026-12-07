"""W55 (W-C6, second round): P112 F1-F3 and I1-I6, and the designer's
decisions for PF-05, PF-07 and PF-11, red first on the frozen judge.

The file is self-contained (no new fixture), so that it runs unchanged
against the frozen judge (ffdd391), where the weakness tests fail, and
against the corrected judge, where every one passes. Each of P112's eight
surviving mutants (K10, K15, K18, K20, K23, K24, K25, K31) has a test here
that kills it.

Every value here is synthetic. Nothing runs a VM, Docker or a real model.
"""

from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import types
from collections.abc import Iterator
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
DOCKER_GID = 999
PROCEDURES = {"destruction": "3" * 64, "stop_test": "4" * 64, "vm_lifetime": "5" * 64}
EXPECTED_DOC: dict[str, Any] = {
    "users": dict(USERS),
    "docker_version": "27.3.1",
    "storage_approval_ref": "owner-storage-approval-1",
    "environment_doc_sha256": "1" * 64,
    "preparation_doc_sha256": "2" * 64,
    "procedure_sha256": dict(PROCEDURES),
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
IPC_GID = 990
# W57 (PL4): each role's supplementary groups (docker, agentcore-ipc,
# agentcore-ds = the DS's primary group)
MEMBERS: dict[str, list[int]] = {
    "p1": [IPC_GID],
    "p2": [DOCKER_GID, UIDS["ds"], IPC_GID],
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
MANIFEST = [
    {"path": "preflight.json", "bytes": 1234, "sha256": "6" * 64},
    {"path": "ds/preflight-record.log", "bytes": 99, "sha256": "7" * 64},
]
OPTIONS = ["name=apparmor", "name=seccomp,profile=builtin", "name=userns"]


def _canonical(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


LEDGER: dict[str, Any] = {
    "PF-10": {"manifest_sha256": _canonical(MANIFEST)},
    "PF-11": {"procedure_sha256": dict(PROCEDURES)},
}


def _judge(facts: dict[str, Any], *, expected: Any = True, ledger: Any = None) -> Any:
    approved = e6.preflight_expected(copy.deepcopy(EXPECTED_DOC)) if expected is True else expected
    return e6.judge_preflight(facts, approved, ledger=LEDGER if ledger is None else ledger)


def _one(item: str, facts: dict[str, Any], **kw: Any) -> Any:
    return _judge({item: facts, **_with_pf07(item)}, **kw)[item]


def _with_pf07(item: str) -> dict[str, Any]:
    return {"PF-07": _pf07()} if item == "PF-06" else {}


def _store(path: str, *, is_dir: bool, mode: str, **change: Any) -> dict[str, Any]:
    entry = {
        "path": path,
        "is_dir": is_dir,
        "uid": UIDS["authority"],
        "gid": UIDS["authority"],
        "mode": mode,
        "extended_acl": False,  # W56
    }
    entry.update(change)
    return entry


def _pf07(**change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "users": {r: {"name": USERS[r], "uid": UIDS[r]} for r in USERS},
        "ds_cap_eff": CAP0,
        "docker_socket": {"uid": 0, "gid": DOCKER_GID, "mode": "0660", "extended_acl": False},
        "docker_group_gid": DOCKER_GID,
        # W57 (PL4): the agentcore-ipc and agentcore-ds groups
        "ipc_group_gid": IPC_GID,
        "ds_group_gid": UIDS["ds"],
        # W56: P2 alone in the docker group (the approved socket role)
        "groups": {r: {"primary": UIDS[r], "gids": [UIDS[r], *MEMBERS[r]]} for r in USERS},
        "protected_stores": {
            "authority_store": _store("/var/lib/agentcore-e6-authority", is_dir=True, mode="0700"),
            "anchor_key": _store(
                "/var/lib/agentcore-e6-authority/anchor.key", is_dir=False, mode="0400"
            ),
        },
    }
    facts.update(change)
    sock = facts.get("docker_socket")
    if isinstance(sock, dict) and "uid" in sock and "extended_acl" not in sock:
        # W57 (P114 J1): a socket written before the ACL fact shows "no ACL"
        facts["docker_socket"] = {**sock, "extended_acl": False}
    return facts


def _groups(role: str, *extra: int, primary: int | None = None) -> dict[str, Any]:
    """The PF-07 groups with ``role`` also in ``extra`` (and its primary;
    W57: its agentcore-ipc and agentcore-ds groups kept)."""
    groups: dict[str, Any] = _pf07()["groups"]
    first = UIDS[role] if primary is None else primary
    groups[role] = {"primary": first, "gids": [first, *MEMBERS[role], *extra]}
    return groups


def _stores(what: str, **change: Any) -> dict[str, Any]:
    stores: dict[str, Any] = _pf07()["protected_stores"]
    stores[what].update(change)
    return stores


def _pf05(**change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "docker_version": "27.3.1",
        "security_options": list(OPTIONS),
        "docker_default_profile": "docker-default (enforce)",
        "cgroup_driver": "cgroupfs",
        "daemon_json": copy.deepcopy(DAEMON),
    }
    facts.update(change)
    return facts


def _pf10(manifest: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "manifest": manifest,
        "manifest_sha256": _canonical(manifest),
        "storage_approval_ref": EXPECTED_DOC["storage_approval_ref"],
        "storage_approval_ref_source_sha256": EXPECTED_DOC["environment_doc_sha256"],
    }


def _pf11(**change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "approved_procedure_sha256": dict(PROCEDURES),
        "source": EXPECTED_DOC["preparation_doc_sha256"],
    }
    facts.update(change)
    return facts


def _pf12(var_mode: str = "0755", var_sticky: bool = False, **change: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "area": "/var/ac/area",
        "euid": UIDS["p1"],
        "ancestors": [
            {"path": "/", "is_dir": True, "uid": 0, "mode": "0755", "sticky": False},
            {"path": "/var", "is_dir": True, "uid": 0, "mode": var_mode, "sticky": var_sticky},
            {"path": "/var/ac", "is_dir": True, "uid": UIDS["p1"], "mode": "0755", "sticky": False},
        ],
        "area_entry": {
            "path": "/var/ac/area",
            "is_dir": True,
            "uid": UIDS["p1"],
            "mode": "0700",
            "dev": 2049,
        },
    }
    facts.update(change)
    return facts


def _all_items() -> dict[str, Any]:
    return {
        "PF-01": {
            "release": "6.8.0",
            "tracepoints": [
                "cgroup:cgroup_rmdir",
                "cgroup:cgroup_attach_task",
                "sched:sched_process_exit",
                "signal:signal_generate",
                "sched:sched_process_fork",
            ],
        },
        "PF-03": {"unit_settings": dict(UNIT), "invocation_id": "inv"},
        "PF-05": _pf05(),
        "PF-06": {
            "container_cgroup_under_parent": True,
            "parent_owner_uid": UIDS["ds"],
            "image_id": "sha256:" + "9" * 64,
        },
        "PF-07": _pf07(),
        "PF-10": _pf10(copy.deepcopy(MANIFEST)),
        "PF-11": _pf11(),
        "PF-12": _pf12(),
    }


# ---------------------------------------------------------------- the decided layout


def test_the_decided_layout_passes_every_judged_item() -> None:
    """The positive case: the decided layout (W50 1.1, W51 items 5, 6, 11
    and 12 with the designer's decisions) PASSES each judged item."""
    verdicts = _judge(_all_items())
    judged = ("PF-01", "PF-03", "PF-05", "PF-06", "PF-07", "PF-10", "PF-11", "PF-12")
    assert {k: verdicts[k].result for k in judged} == dict.fromkeys(judged, e6.PASS)


# ---------------------------------------------------------------- F1 / K15: PF-12 sticky


@pytest.mark.parametrize(
    ("mode", "sticky", "result", "reason"),
    [
        # P112 F1: the flag says sticky, the mode has no sticky bit
        ("0777", True, e6.FAIL, "an ancestor's mode and sticky flag disagree"),
        # the other direction (W53 M30)
        ("1777", False, e6.FAIL, "an ancestor's mode and sticky flag disagree"),
        ("1755", False, e6.FAIL, "an ancestor's mode and sticky flag disagree"),
        ("0755", True, e6.FAIL, "an ancestor's mode and sticky flag disagree"),
        # P112 F1: a 3-digit mode is not shown (the sticky bit cannot be read)
        ("777", True, e6.FAIL, "an ancestor is malformed or out of order"),
        ("755", False, e6.FAIL, "an ancestor is malformed or out of order"),
        ("01777", True, e6.FAIL, "an ancestor is malformed or out of order"),
        # the genuine cases
        ("1777", True, e6.PASS, None),
        ("0755", False, e6.PASS, None),
        ("0777", False, e6.FAIL, "an ancestor or the area is not safe (D57 8.4)"),
    ],
)
def test_f1_pf12_sticky_is_the_mode_bit_and_the_flag_must_agree(
    mode: str, sticky: bool, result: str, reason: str | None
) -> None:
    verdict = _one("PF-12", _pf12(mode, sticky))
    assert verdict.result == result, (mode, sticky, verdict)
    if reason is not None:
        assert verdict.reasons == (reason,), (mode, sticky)


def test_f1_pf12_a_sticky_ancestor_owned_by_another_user_is_unsafe() -> None:
    facts = _pf12("1777", True)
    facts["ancestors"][1]["uid"] = 4444
    assert _one("PF-12", facts).result == e6.FAIL


# ---------------------------------------------------------------- F2: P112's surviving mutants


@pytest.mark.parametrize(
    "options",
    [
        ["name=apparmor,name=userns", "name=seccomp,profile=builtin"],
        ["name=userns,name=apparmor", "name=seccomp,profile=builtin"],
        ["name=apparmor", "name=seccomp,profile=builtin,profile=unconfined", "name=userns"],
    ],
)
def test_f2_k10_a_key_twice_in_one_option_is_malformed(options: list[str]) -> None:
    verdict = _one("PF-05", _pf05(security_options=options))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the security options are not a list of name=... options",)


def test_f2_k18_the_area_must_be_a_directory() -> None:
    facts = _pf12()
    facts["area_entry"]["is_dir"] = False
    verdict = _one("PF-12", facts)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("an ancestor or the area is not safe (D57 8.4)",)


def test_f2_k20_an_empty_manifest_is_no_manifest() -> None:
    ledger = {**LEDGER, "PF-10": {"manifest_sha256": _canonical([])}}
    verdict = _one("PF-10", _pf10([]), ledger=ledger)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("no manifest",)


def test_f2_k23_an_extra_procedure_is_not_the_three_procedures() -> None:
    shown = {**PROCEDURES, "extra": "8" * 64}
    verdict = _one("PF-11", _pf11(approved_procedure_sha256=shown))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the three procedures are not shown",)


@pytest.mark.parametrize(
    "change",
    [{"KillSignal": 9}, {"Delegate": True}, {"KillSignal": "9 "}],
)
def test_f2_k24_unit_settings_are_compared_with_their_types(change: dict[str, Any]) -> None:
    facts = {"unit_settings": {**UNIT, **change}, "invocation_id": "inv"}
    verdict = _one("PF-03", facts)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("unit settings differ or no invocation id",)


class _Text(str):
    """A str that is not a JSON string type (K24: plain ``==`` takes it)."""


def test_f2_k24_a_value_of_another_type_equal_as_text_is_not_the_setting() -> None:
    """K24 differs from the judge only here: ``9`` is never ``"9"`` even for
    plain ``==``, but a str subclass is; the judge wants the same JSON type."""
    facts = {"unit_settings": {**UNIT, "KillSignal": _Text("9")}, "invocation_id": "inv"}
    assert _one("PF-03", facts).result == e6.FAIL


@pytest.mark.parametrize("limit", ["064", "+64", "64 ", " 64", "64.0"])
def test_f2_k25_res_pids_limit_is_exactly_the_text_64(limit: str) -> None:
    facts = {"forked": "63", "limit": limit, "stopped_by": "EAGAIN"}
    assert cases.judge_isolation("RES-PIDS", facts).result == e6.FAIL, limit
    x = ind.IndependentExecution("run-1", "i-pids", "RES-PIDS", facts)
    verdict = ind.judge_independent(x, {}, run_id="run-1", environment_id="env")
    assert verdict.result == e6.FAIL, limit


class _Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-w55", 1_000_000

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
    with tempfile.TemporaryDirectory(prefix="w55-") as tmp:
        yield Path(tmp)


def test_f2_k31_j1_identity_is_never_taken_from_the_killed_event_itself(where: Path) -> None:
    """The KILLED event claims an identity of its own and an empty read of
    exactly that cgroup: the identity recorded BEFORE it still decides."""
    events, manifest, receipt = _record(where, "systemd")
    recorded = next(e["cg_ino"] for e in events if e.get("cg_ino") is not None)
    forged = copy.deepcopy(events)
    k = max(i for i, e in enumerate(forged) if e.get("state") == "KILLED")
    basis = forged[k]["basis"]
    obs = dict(basis["obs"])
    obs.update(state="empty", ino=recorded + 777)
    obs.pop("owned", None)
    basis.update(
        confirmation_basis="same_cgroup_empty",
        expected_ino=recorded + 777,
        obs=obs,
        u_term_ns=obs["end_ns"],
    )
    forged[k]["cg_ino"] = recorded + 777
    verdict = e6.judge_population(forged, manifest, uncertainty_ns=MS)[receipt]
    assert verdict.result == e6.UNCONFIRMED
    assert "the observation is not of the recorded cgroup" in verdict.reasons


# ---------------------------------------------------------------- F3: PF-07 groups


@pytest.mark.parametrize(
    ("label", "groups", "reason"),
    [
        (
            "P112 F3: P1's list omits its primary group",
            {**_pf07()["groups"], "p1": {"primary": UIDS["p1"], "gids": [5000]}},
            "the groups of p1 are not shown with its primary group",
        ),
        (
            "an empty list is not shown",
            {**_pf07()["groups"], "p1": {"primary": UIDS["p1"], "gids": []}},
            "the groups of p1 are not shown with its primary group",
        ),
        (
            "no primary group",
            {**_pf07()["groups"], "p1": {"gids": [UIDS["p1"]]}},
            "the groups of p1 are not shown",
        ),
        (
            "a role's groups missing",
            {k: v for k, v in _pf07()["groups"].items() if k != "harness"},
            "the groups of every approved role are not shown",
        ),
        (
            "a bool as a group",
            {**_pf07()["groups"], "p2": {"primary": UIDS["p2"], "gids": [UIDS["p2"], True]}},
            "the groups of p2 are not shown with its primary group",
        ),
    ],
)
def test_f3_pf07_every_role_shows_its_groups_with_its_primary(
    label: str, groups: dict[str, Any], reason: str
) -> None:
    verdict = _one("PF-07", _pf07(groups=groups))
    assert verdict.result == e6.FAIL, label
    assert verdict.reasons == (reason,), label


def test_f3_pf07_the_socket_in_p1s_primary_group_is_reached() -> None:
    """P112 F3: the socket's group is P1's primary group (not the docker
    group): P1 reaches it, whatever else the list says."""
    sock = {"uid": 0, "gid": UIDS["p1"], "mode": "0660"}
    verdict = _one("PF-07", _pf07(docker_socket=sock))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("P1 can reach the Docker socket",)


def test_f3_pf07_the_old_p1_gids_form_is_refused() -> None:
    facts = _pf07(p1_gids=[UIDS["p1"]])
    verdict = _one("PF-07", facts)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == (
        "the facts use the old p1_gids form; the groups of every role are needed",
    )


# ---------------------------------------------------------------- PF-07: designer's decisions


# W56: W55 had the roles reversed (P2 barred, the DS not judged). The
# approved socket role is P2 alone (E5_E6_EXECUTION_PLAN 230); every other
# role, the DS included, must be outside the docker group and the socket.
_P2_OWNS_SOCKET = {"uid": UIDS["p2"], "gid": DOCKER_GID, "mode": "0600"}


@pytest.mark.parametrize("role", ["p1", "ds", "collector", "authority", "harness"])
def test_pf07_no_role_but_p2_is_in_the_docker_group(role: str) -> None:
    label = {"p1": "P1", "ds": "DS"}.get(role, role)
    # the group cannot write the socket (P2 reaches it as its owner): the
    # membership itself is judged
    facts = _pf07(groups=_groups(role, DOCKER_GID), docker_socket=_P2_OWNS_SOCKET)
    verdict = _one("PF-07", facts)
    assert verdict.result == e6.FAIL, role
    assert verdict.reasons == (f"{label} is in the docker group",), role


@pytest.mark.parametrize("role", ["ds", "collector", "authority", "harness"])
def test_pf07_no_role_but_p2_reaches_the_docker_socket(role: str) -> None:
    label = {"ds": "DS"}.get(role, role)
    owned = _pf07(docker_socket={"uid": UIDS[role], "gid": DOCKER_GID, "mode": "0660"})
    by_group = _pf07(
        groups=_groups(role, 4321),
        docker_socket={"uid": UIDS["p2"], "gid": 4321, "mode": "0660"},
    )
    for facts in (owned, by_group):
        verdict = _one("PF-07", facts)
        assert verdict.result == e6.FAIL, role
        assert verdict.reasons == (f"{label} can reach the Docker socket",), role


@pytest.mark.parametrize(
    ("label", "stores", "reason"),
    [
        (
            "the store is world-listable",
            _stores("authority_store", mode="0705"),
            "the harness can read the authority_store",
        ),
        (
            "the store is world-searchable",
            _stores("authority_store", mode="0701"),
            "the harness can read the authority_store",
        ),
        (
            "the harness is in the store's group",
            _stores("authority_store", mode="0750", gid=UIDS["harness"]),
            "the harness can read the authority_store",
        ),
        (
            "the harness owns the store",
            _stores("authority_store", uid=UIDS["harness"]),
            "the harness can read the authority_store",
        ),
        (
            "the key is world-readable",
            _stores("anchor_key", mode="0404"),
            "the harness can read the anchor_key",
        ),
        (
            "the harness is in the key's group",
            _stores("anchor_key", mode="0440", gid=UIDS["harness"]),
            "the harness can read the anchor_key",
        ),
    ],
)
def test_pf07_the_harness_cannot_read_the_authority_store_nor_the_key(
    label: str, stores: dict[str, Any], reason: str
) -> None:
    verdict = _one("PF-07", _pf07(protected_stores=stores))
    assert verdict.result == e6.FAIL, label
    assert verdict.reasons == (reason,), label


def test_pf07_a_key_others_may_only_execute_is_not_read() -> None:
    """A file is read by its r bit; a directory also by listing or search.
    W59 (designer decision K1): the other bit itself is now a FAIL (BC-10:
    no group or other permission), though no role reads the key."""
    verdict = _one("PF-07", _pf07(protected_stores=_stores("anchor_key", mode="0401")))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the anchor_key gives its group or others a permission",)


@pytest.mark.parametrize(
    ("label", "stores", "reason"),
    [
        ("no stores", None, "the authority's store and the anchor key are not shown"),
        (
            "the key missing",
            {"authority_store": _pf07()["protected_stores"]["authority_store"]},
            "the authority's store and the anchor key are not shown",
        ),
        ("a 3-digit mode", _stores("anchor_key", mode="400"), "the anchor_key is malformed"),
        (
            "a relative path",
            _stores("authority_store", path="var/lib/x"),
            "the authority_store is malformed",
        ),
        ("is_dir not a bool", _stores("anchor_key", is_dir=0), "the anchor_key is malformed"),
        ("a bool owner", _stores("anchor_key", uid=True), "the anchor_key is malformed"),
    ],
)
def test_pf07_unshown_stores_are_never_safe(label: str, stores: Any, reason: str) -> None:
    verdict = _one("PF-07", _pf07(protected_stores=stores))
    assert verdict.result == e6.FAIL, label
    assert verdict.reasons == (reason,), label


def test_pf07_the_docker_group_must_be_shown() -> None:
    verdict = _one("PF-07", _pf07(docker_group_gid=None))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the Docker socket and the docker group are not shown",)


# ---------------------------------------------------------------- I1 / PF-05: AppArmor, seccomp


@pytest.mark.parametrize(
    ("label", "change", "reason"),
    [
        (
            "P112 I1 (N-D7-e6): userns only",
            {"security_options": ["name=userns"]},
            "AppArmor is not among the security options",
        ),
        (
            "no seccomp",
            {"security_options": ["name=apparmor", "name=userns"]},
            "seccomp is not among the security options",
        ),
        (
            "seccomp switched off",
            {
                "security_options": [
                    "name=apparmor",
                    "name=seccomp,profile=unconfined",
                    "name=userns",
                ]
            },
            "seccomp is unconfined",
        ),
        (
            "docker-default not shown",
            {"docker_default_profile": None},
            "the docker-default AppArmor profile is not shown",
        ),
        (
            "docker-default in complain mode",
            {"docker_default_profile": "docker-default (complain)"},
            "the docker-default AppArmor profile is not enforcing",
        ),
        (
            "docker-default unconfined",
            {"docker_default_profile": "docker-default (unconfined)"},
            "the docker-default AppArmor profile is not enforcing",
        ),
        (
            "a structural fault outranks an unknown form",
            {"security_options": ["name=apparmor", "name=seccomp,profile=custom"]},
            "userns-remap is not among the security options",
        ),
        (
            "a fault after an unknown form still outranks it",
            {
                "security_options": ["name=apparmor", "name=seccomp,profile=custom", "name=userns"],
                "cgroup_driver": "systemd",
            },
            "the cgroup driver is not cgroupfs",
        ),
    ],
)
def test_i1_pf05_apparmor_and_seccomp_are_required(
    label: str, change: dict[str, Any], reason: str
) -> None:
    verdict = _one("PF-05", _pf05(**change))
    assert verdict.result == e6.FAIL, label
    assert verdict.reasons == (reason,), label


@pytest.mark.parametrize(
    ("label", "change", "reason"),
    [
        (
            "an AppArmor option of an unknown form",
            {
                "security_options": [
                    "name=apparmor,mode=x",
                    "name=seccomp,profile=builtin",
                    "name=userns",
                ]
            },
            "the AppArmor security option's form is not known",
        ),
        (
            "a seccomp option without its profile",
            {"security_options": ["name=apparmor", "name=seccomp", "name=userns"]},
            "the seccomp security option's form is not known",
        ),
        (
            "a seccomp option with a key not known",
            {
                "security_options": [
                    "name=apparmor",
                    "name=seccomp,profile=builtin,mode=x",
                    "name=userns",
                ]
            },
            "the seccomp security option's form is not known",
        ),
        (
            "a seccomp profile not known",
            {"security_options": ["name=apparmor", "name=seccomp,profile=custom", "name=userns"]},
            "the seccomp profile is not a known default profile",
        ),
        (
            "a profile line of an unknown form",
            {"docker_default_profile": "docker-default enforce"},
            "the docker-default profile line's form is not known",
        ),
        (
            "a profile mode not known",
            {"docker_default_profile": "docker-default (audit)"},
            "the docker-default profile mode is not known",
        ),
    ],
)
def test_i1_pf05_an_unknown_form_is_unconfirmed_not_pass(
    label: str, change: dict[str, Any], reason: str
) -> None:
    verdict = _one("PF-05", _pf05(**change))
    assert verdict.result == e6.UNCONFIRMED, label
    assert verdict.reasons == (reason,), label


@pytest.mark.parametrize("profile", ["builtin", "default"])
def test_i1_pf05_docker_default_seccomp_profiles_pass(profile: str) -> None:
    options = ["name=apparmor", f"name=seccomp,profile={profile}", "name=userns"]
    assert _one("PF-05", _pf05(security_options=options)).result == e6.PASS


# ---------------------------------------------------------------- I2: users entries stay fixed


def test_i2_pf07_the_users_entries_stay_name_and_uid() -> None:
    users = _pf07()["users"]
    users["p1"]["gids"] = [UIDS["p1"]]
    verdict = _one("PF-07", _pf07(users=users))
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the user p1 is malformed",)


# ---------------------------------------------------------------- I3 / PF-11: the out-of-VM record


def test_i3_pf11_without_the_out_of_vm_record_is_unconfirmed() -> None:
    ledger = {"PF-10": LEDGER["PF-10"]}
    verdict = _one("PF-11", _pf11(), ledger=ledger)
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == ("no out-of-VM record of the procedure digests",)


@pytest.mark.parametrize(
    "record",
    [
        {"destruction": "3" * 64, "stop_test": "4" * 64},
        {**PROCEDURES, "vm_lifetime": "x"},
        {**PROCEDURES, "extra": "8" * 64},
        "3" * 64,
    ],
)
def test_i3_pf11_a_malformed_record_is_no_record(record: Any) -> None:
    ledger = {**LEDGER, "PF-11": {"procedure_sha256": record}}
    assert _one("PF-11", _pf11(), ledger=ledger).result == e6.UNCONFIRMED


def test_i3_pf11_a_procedure_differing_from_the_record_fails() -> None:
    ledger = {**LEDGER, "PF-11": {"procedure_sha256": {**PROCEDURES, "stop_test": "9" * 64}}}
    verdict = _one("PF-11", _pf11(), ledger=ledger)
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("a procedure differs from the out-of-VM record",)


def test_i3_pf11_a_spec_mismatch_fails_even_without_a_record() -> None:
    shown = {**PROCEDURES, "destruction": "9" * 64}
    verdict = _one("PF-11", _pf11(approved_procedure_sha256=shown), ledger={})
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("a procedure is not the approved one",)


# ---------------------------------------------------------------- I4: X1's reason


def test_i4_x1_without_pf07_says_pf07_is_not_shown() -> None:
    facts = {
        "PF-06": {
            "container_cgroup_under_parent": True,
            "parent_owner_uid": 1001,
            "image_id": "sha256:" + "9" * 64,
        }
    }
    verdict = _judge(facts)["PF-06"]
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == ("the DS UID is not shown (PF-07 is not shown)",)


# ---------------------------------------------------------------- I5: a raw dict is no approval


@pytest.mark.parametrize(
    "approval",
    [
        pytest.param(lambda: copy.deepcopy(EXPECTED_DOC), id="raw-dict"),
        pytest.param(lambda: types.SimpleNamespace(**copy.deepcopy(EXPECTED_DOC)), id="look-alike"),
    ],
)
def test_i5_only_an_approved_expectation_is_an_approval(approval: Any) -> None:
    verdicts = _judge(_all_items(), expected=approval())
    for item in ("PF-05", "PF-06", "PF-07", "PF-10", "PF-11"):
        assert verdicts[item].result == e6.UNCONFIRMED, item


# ---------------------------------------------------------------- I6: blank names


@pytest.mark.parametrize(
    "change",
    [
        {"docker_version": " "},
        {"docker_version": " 27.3.1"},
        {"docker_version": "27.3.1\n"},
        {"storage_approval_ref": "\t"},
        {"storage_approval_ref": "owner-storage-approval-1 "},
        {"users": {**USERS, "p1": " agentcore-p1"}},
        {"users": {**USERS, "harness": "  "}},
    ],
)
def test_i6_a_blank_or_padded_name_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(e6.BoundsError):
        e6.preflight_expected({**copy.deepcopy(EXPECTED_DOC), **change})
