"""A synthetic, never-approved E-6 run specification for tests (D64-03).

Every value is a placeholder: no environment, digest or collection named
here exists. ``e6_approved_runs`` stays empty."""

from __future__ import annotations

import json
from typing import Any

from support.e6_evidence import PREFLIGHT, canonical_sha256

# W53: the synthetic approved preflight expectation (placeholders)
USERS = {
    "p1": "agentcore-p1",
    "p2": "agentcore-p2",
    "ds": "agentcore-ds",
    "collector": "agentcore-e6-collector",
    "authority": "agentcore-e6-authority",
    "harness": "agentcore-e6-harness",
}
UIDS = {"p1": 2001, "p2": 2002, "ds": 2003, "collector": 2004, "authority": 2005, "harness": 2006}
# W57: each role's supplementary groups in the E-5 layout (docker 999,
# agentcore-ipc 990, agentcore-ds = the DS's primary group)
GROUPS: dict[str, list[int]] = {
    "p1": [990],
    "p2": [999, UIDS["ds"], 990],
    "ds": [],
    "collector": [],
    "authority": [],
    "harness": [],
}


# W59: a synthetic image ID (no such image exists)
WORK_IMAGE_ID = "sha256:" + "9" * 64


def expected_doc() -> dict[str, Any]:
    return {
        "users": dict(USERS),
        "docker_version": "synthetic-27.3.1",
        "storage_approval_ref": "storage-approval-synthetic",
        "environment_doc_sha256": "e" * 64,
        "preparation_doc_sha256": "f" * 64,
        "procedure_sha256": {
            "destruction": "a" * 64,
            "stop_test": "b" * 64,
            "vm_lifetime": "c" * 64,
        },
        # W56: only P2 is approved for the Docker socket (E5_E6_EXECUTION_PLAN 230);
        # W57: required and exactly ["p2"]
        "docker_socket_roles": ["p2"],
        # W57 (P114 J3; W50 BC-10): where the authority's store and the key are
        "authority_store_path": "/var/lib/agentcore-e6-authority",
        "anchor_key_path": "/var/lib/agentcore-e6-authority/anchor.key",
        # W58 (designer decision 2): the two groups' roles, approved values
        "ipc_group_roles": ["p1", "p2"],
        "ds_group_roles": ["ds", "p2"],
        # W59 (W58 judgment 2; W51 item 14): the work image's approved ID
        "work_image_id": WORK_IMAGE_ID,
    }


def spec_doc(**kw: Any) -> dict[str, Any]:
    return {
        "run_id": "run-1",
        "execution_sha": "a" * 40,
        "cases": {
            "FC-01": {
                "category": "fault_injection",
                "max_operations": 5,
                "max_processes": 64,
                "max_memory_bytes": 256 << 20,
                "max_input_bytes": 1 << 20,
                "max_output_bytes": 4096,
                "max_duration_s": 10.0,
                "cleanup_reserve_s": 2.0,
            }
        },
        "manifest": {
            "record_id": "rec-1",
            "receipts": {"r1": {"attempt_id": "a1", "case_id": "FC-01", "expect": "closure"}},
        },
        "diag_scope": "s1",
        "diag_required": [{"kind": "removal", "target": "t", "episode": "r1", "site": "release"}],
        "traces_required": ["w1"],
        "qualification": {
            "environment": {"id": "env-synthetic", "config_digest": "cfg-synthetic"},
            "sources": {
                "timing": "src-timing",
                "uncertainty": "src-uncertainty",
                "trace": "src-trace",
                "preflight": "src-preflight",
            },
            "min_timing_trials": 30,
            "load_range": {"min": 0.0, "max": 0.5},
            "uncertainty_max_ns": 2_000_000,
            "preflight_required": sorted(PREFLIGHT),
            "preflight_expected": expected_doc(),
        },
        "evidence": {"collection_id": "col-1", "scope": "e6-synthetic"},
        **kw,
    }


def good_items() -> dict[str, Any]:
    """Synthetic preflight facts that satisfy every item (placeholders)."""
    from support.e6_evidence import REQUIRED_DAEMON_JSON, REQUIRED_UNIT_SETTINGS

    ms = 1_000_000
    expected = expected_doc()
    manifest = [{"path": "preflight.json", "bytes": 10, "sha256": "d" * 64}]
    return {
        "PF-01": {
            "release": "6.8.0-synthetic",
            "tracepoints": [
                "cgroup:cgroup_rmdir",
                "cgroup:cgroup_attach_task",
                "sched:sched_process_exit",
                "sched:sched_process_fork",
                "signal:signal_generate",
            ],
        },
        "PF-02": {"cgroup_fs": "cgroup2", "cgroup_kill": True, "v1_mounts": []},
        "PF-03": {"unit_settings": dict(REQUIRED_UNIT_SETTINGS), "invocation_id": "inv"},
        "PF-04": {"apparmor_mode": "enforce", "profile": "agentcore-synthetic"},
        "PF-05": {
            "docker_version": expected["docker_version"],
            "security_options": ["name=apparmor", "name=seccomp,profile=builtin", "name=userns"],
            "docker_default_profile": "docker-default (enforce)",
            "cgroup_driver": "cgroupfs",
            "daemon_json": json.loads(json.dumps(dict(REQUIRED_DAEMON_JSON))),
        },
        # W59: item 14's temporary container runs the approved work image
        "PF-06": {
            "container_cgroup_under_parent": True,
            "parent_owner_uid": UIDS["ds"],
            "image_id": expected["work_image_id"],
        },
        "PF-07": {
            "users": {role: {"name": USERS[role], "uid": UIDS[role]} for role in USERS},
            "ds_cap_eff": "0000000000000000",
            # W57 (P114 J1): the socket's ACL fact
            "docker_socket": {"uid": 0, "gid": 999, "mode": "0660", "extended_acl": False},
            "docker_group_gid": 999,
            # W57 (PL4): agentcore-ipc (990) and agentcore-ds (the DS's primary)
            "ipc_group_gid": 990,
            "ds_group_gid": UIDS["ds"],
            # W55: every role's groups (primary among them); W56: P2 alone in
            # the docker group (999); W57: P1 and P2 in agentcore-ipc, P2 in
            # agentcore-ds (A tools/e5/setup_host.sh 79-86)
            "groups": {
                role: {"primary": UIDS[role], "gids": [UIDS[role], *GROUPS[role]]} for role in USERS
            },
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
        },
        "PF-08": {"egress_probe_results": ["blocked"]},
        "PF-09": {"vm_cpus": 2, "vm_memory_bytes": 1 << 30, "max_run_s": 600},
        "PF-10": {
            "manifest": manifest,
            "manifest_sha256": canonical_sha256(manifest),
            "storage_approval_ref": expected["storage_approval_ref"],
            "storage_approval_ref_source_sha256": expected["environment_doc_sha256"],
        },
        "PF-11": {
            "approved_procedure_sha256": dict(expected["procedure_sha256"]),
            "source": expected["preparation_doc_sha256"],
        },
        "PF-12": {
            "area": "/srv/agentcore/area",
            "euid": 2001,
            "ancestors": [
                {"path": "/", "is_dir": True, "uid": 0, "mode": "0755", "sticky": False},
                {"path": "/srv", "is_dir": True, "uid": 0, "mode": "0755", "sticky": False},
                {
                    "path": "/srv/agentcore",
                    "is_dir": True,
                    "uid": 2001,
                    "mode": "0755",
                    "sticky": False,
                },
            ],
            "area_entry": {
                "path": "/srv/agentcore/area",
                "is_dir": True,
                "uid": 2001,
                "mode": "0700",
                "dev": 64769,
            },
        },
        "PF-13": {
            "timing_trials": 30,
            "max_q_ns": 300 * ms,
            "max_j_ns": 100 * ms,
            "max_l_ns": 200 * ms,
            "e_ns": 300 * ms,
        },
        "PF-14": {"clock_conversion_bound_ns": 0},
        "PF-15": {"fsync_p100_ns": 5 * ms, "fsync_samples": 100},
    }


def good_ledger() -> dict[str, Any]:
    """W53: the out-of-VM operator's record matching ``good_items`` (W55:
    with the procedure digests for PF-11)."""
    items = good_items()
    return {
        "PF-10": {"manifest_sha256": items["PF-10"]["manifest_sha256"]},
        "PF-11": {"procedure_sha256": dict(items["PF-11"]["approved_procedure_sha256"])},
    }


def good_facts(doc: dict[str, Any]) -> dict[str, Any]:
    """Facts of exactly the approved environment, collection and sources."""
    q = doc["qualification"]
    return {
        "run_id": doc["run_id"],
        "collection_id": doc["evidence"]["collection_id"],
        "environment": dict(q["environment"]),
        "sources": dict(q["sources"]),
        "timing": {"load": q["load_range"]["max"]},
        "uncertainty": {"measured_ns": q["uncertainty_max_ns"] // 2, "samples": 30},
        "items": good_items(),
    }
