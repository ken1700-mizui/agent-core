"""A synthetic, never-approved E-6 run specification for tests (D64-03).

Every value is a placeholder: no environment, digest or collection named
here exists. ``e6_approved_runs`` stays empty."""

from __future__ import annotations

from typing import Any

from support.e6_evidence import PREFLIGHT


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
        },
        "evidence": {"collection_id": "col-1", "scope": "e6-synthetic"},
        **kw,
    }


def good_items() -> dict[str, Any]:
    """Synthetic preflight facts that satisfy every item (placeholders)."""
    from support.e6_evidence import REQUIRED_UNIT_SETTINGS

    ms = 1_000_000
    return {
        "PF-01": {
            "release": "6.8.0-synthetic",
            "tracepoints": [
                "cgroup:cgroup_rmdir",
                "cgroup:cgroup_attach_task",
                "sched:sched_process_exit",
                "signal:signal_generate",
            ],
        },
        "PF-02": {"cgroup_fs": "cgroup2", "cgroup_kill": True, "v1_mounts": []},
        "PF-03": {"unit_settings": dict(REQUIRED_UNIT_SETTINGS), "invocation_id": "inv"},
        "PF-04": {"apparmor_mode": "enforce", "profile": "agentcore-synthetic"},
        "PF-05": {
            "docker_version": "synthetic",
            "security_options": ["name=userns"],
            "cgroup_driver": "cgroupfs",
        },
        "PF-06": {"container_cgroup_under_parent": True, "parent_owner_uid": 2001},
        "PF-07": {"uids": [2001, 2002, 2003], "ds_cap_eff": "0000000000000000"},
        "PF-08": {"egress_probe_results": ["blocked"]},
        "PF-09": {"vm_cpus": 2, "vm_memory_bytes": 1 << 30, "max_run_s": 600},
        "PF-10": {"export_manifest_sha256": "0" * 64, "storage_approval_ref": "ref"},
        "PF-11": {"cleanup_procedure_sha256": "1" * 64},
        "PF-12": {"ancestors_safe": True},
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
