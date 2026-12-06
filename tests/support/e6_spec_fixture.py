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
        # W56: only P2 is approved for the Docker socket (E5_E6_EXECUTION_PLAN 230)
        "docker_socket_roles": ["p2"],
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
        "PF-06": {"container_cgroup_under_parent": True, "parent_owner_uid": UIDS["ds"]},
        "PF-07": {
            "users": {role: {"name": USERS[role], "uid": UIDS[role]} for role in USERS},
            "ds_cap_eff": "0000000000000000",
            "docker_socket": {"uid": 0, "gid": 999, "mode": "0660"},
            "docker_group_gid": 999,
            # W55: every role's groups (primary among them); W56: P2 alone in
            # the docker group (999)
            "groups": {
                role: {
                    "primary": UIDS[role],
                    "gids": [UIDS[role], *([999] if role == "p2" else [])],
                }
                for role in USERS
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
