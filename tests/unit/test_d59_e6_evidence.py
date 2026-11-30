"""D59 I-2 (G5): the E-6 evidence validators, the bounded-run guard and the
NV-1 matcher, on synthetic evidence only. Nothing here runs a real E-6 case."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pytest

from agent_core_broker.docker_backend import DIAGNOSTIC_PROGRAMS
from support import e6_evidence as e6
from support import nv1_match as nv1

MS = 1_000_000
B_MS = 2_000_000


def _register(**kw: Any) -> dict[str, Any]:
    return {
        "kind": "register",
        "receipt_id": "r1",
        "boot_id": "boot-a",
        "deadline_boot_ms": B_MS,
        "final_bound_boot_ms": B_MS + 1_000,
        "timing": 2,
        **kw,
    }


def _request(dispatch_ms: float, start_ms: float, **kw: Any) -> dict[str, Any]:
    return {
        "kind": "state",
        "state": "KILL_REQUESTED",
        "receipt_id": "r1",
        "basis": {
            "boot_id": "boot-a",
            "kill": {
                "dispatch_ns": int((B_MS + dispatch_ms) * MS),
                "start_ns": int((B_MS + start_ms) * MS),
                "written": True,
            },
            **kw,
        },
    }


def _killed(u_term_ms: float | None, *, request_seq: int = 0, **kw: Any) -> dict[str, Any]:
    end = None if u_term_ms is None else int((B_MS + u_term_ms) * MS)
    return {
        "kind": "state",
        "state": "KILLED",
        "receipt_id": "r1",
        "basis": {
            "boot_id": "boot-a",
            "confirmation_basis": "same_cgroup_empty",
            "expected_ino": 7,
            "obs": {"state": "empty", "ino": 7, "end_ns": end},
            "u_term_ns": end,
            "request_seq": request_seq,
            **kw,
        },
    }


# ---------------------------------------------------------------- J1


def test_j1_passes_within_the_budget_and_counts_e_once() -> None:
    verdict = e6.judge_j1(_register(), _request(100, 150), _killed(600), uncertainty_ns=50 * MS)
    assert verdict.result == e6.PASS
    assert verdict.values["Q_ns"] == 100 * MS
    assert verdict.values["J_ns"] == 50 * MS
    assert verdict.values["L_ns"] == 450 * MS
    assert verdict.values["E_ns"] == 51 * MS  # the declared E + 1 ms truncation, once
    assert verdict.values["total_ns"] == 651 * MS


def test_j1_fails_over_the_budget_even_when_killed() -> None:
    verdict = e6.judge_j1(_register(), _request(400, 450), _killed(990), uncertainty_ns=20 * MS)
    assert verdict.result == e6.FAIL


def test_j1_a_stop_before_b_is_a_failure_not_a_credit() -> None:
    verdict = e6.judge_j1(_register(), _request(-5, 0), _killed(10), uncertainty_ns=0)
    assert verdict.result == e6.FAIL
    assert "before B" in verdict.reasons[0]


def test_j1_termination_during_the_kill_write_is_not_negative() -> None:
    verdict = e6.judge_j1(_register(), _request(10, 20), _killed(15), uncertainty_ns=0)
    assert verdict.result == e6.PASS
    assert verdict.values["L_ns"] == 0  # max(0, ...): never a credit to the others


@pytest.mark.parametrize(
    ("register", "killed"),
    [
        (_register(timing=None), _killed(100)),  # historical: B not apart
        (_register(), _killed(None)),  # no U_term
        (_register(), _killed(100, confirmation_basis="ended_unit_stop")),
        (_register(), _killed(100, boot_id="boot-b")),
        (_register(), _killed(100, expected_ino=8)),
    ],
)
def test_j1_missing_or_ambiguous_evidence_stays_unconfirmed(
    register: dict[str, Any], killed: dict[str, Any]
) -> None:
    assert e6.judge_j1(register, _request(10, 20), killed, uncertainty_ns=0).result == (
        e6.UNCONFIRMED
    )


def test_j1_a_wrong_final_bound_fails() -> None:
    register = _register(final_bound_boot_ms=B_MS + 3_000)
    assert e6.judge_j1(register, _request(1, 2), _killed(3), uncertainty_ns=0).result == e6.FAIL


# ---------------------------------------------------------------- J2


def test_j2_runs_from_the_first_attempt_and_a_late_kill_fails() -> None:
    events = [_request(0, 10), _killed(1_500)]
    assert e6.judge_j2(events, 1).result == e6.PASS
    events = [_request(0, 10), _killed(2_500)]
    late = e6.judge_j2(events, 1)
    assert late.result == e6.FAIL  # KILLED in L1, failing J2 in L3
    assert late.values["latency_ns"] == 2_490 * MS


def test_j2_is_not_applicable_without_a_stop_request() -> None:
    killed = _killed(100)
    killed["basis"].pop("request_seq")
    killed["basis"]["request"] = {"not_applicable": "no_stop_request"}
    assert e6.judge_j2([killed], 0).result == e6.NOT_APPLICABLE


def test_j2_never_invents_a_reference() -> None:
    assert e6.judge_j2([_request(0, 10), _killed(100, request_seq=5)], 1).result == (e6.UNCONFIRMED)
    other_boot = _killed(100, boot_id="boot-b")
    assert e6.judge_j2([_request(0, 10), other_boot], 1).result == e6.UNCONFIRMED


def test_j3_is_for_historical_records_only() -> None:
    assert e6.judge_j3_historical(_register()).result == e6.NOT_APPLICABLE
    assert e6.judge_j3_historical(_register(timing=None)).result == e6.PASS


# ---------------------------------------------------------------- whole workload


def test_trace_termination_needs_every_member_including_new_ones() -> None:
    complete = e6.termination_from_trace(
        window_complete=True, members_at_start={1, 2}, created={3}, exits={1: 10, 2: 20, 3: 30}
    )
    assert complete.result == e6.PASS
    assert complete.values["u_term_ns"] == 30
    missing_child = e6.termination_from_trace(
        window_complete=True, members_at_start={1, 2}, created={3}, exits={1: 10, 2: 20}
    )
    assert missing_child.result == e6.UNCONFIRMED
    incomplete = e6.termination_from_trace(
        window_complete=False, members_at_start={1}, created=set(), exits={1: 10}
    )
    assert incomplete.result == e6.UNCONFIRMED


@pytest.mark.parametrize("source", ["init_exit", "docker_finished_at"])
def test_init_or_docker_alone_never_ends_the_workload(source: str) -> None:
    assert e6.init_or_docker_alone_is_not_enough(source).result == e6.UNCONFIRMED


# ---------------------------------------------------------------- attribution


def _attribute(**kw: Any) -> str:
    args: dict[str, Any] = {
        "tid": 501,
        "tgid_of": {501: 500},
        "known_at_start": {"ds": e6.Identity(500, 77)},
        "known_at_end": {"ds": e6.Identity(500, 77)},
        "event_cgroup_id": 9,
        "expected_ino": 9,
        "window_complete": True,
    }
    args.update(kw)
    return e6.attribute(**args)


def test_a_thread_of_a_known_process_is_attributed_to_that_process() -> None:
    assert _attribute() == "ds"


@pytest.mark.parametrize(
    "change",
    [
        {"tgid_of": {}},  # no TID -> TGID mapping
        {"known_at_end": {"ds": e6.Identity(500, 99)}},  # the TGID was reused
        {"known_at_end": {}},  # the actor ended inside the window
        {"event_cgroup_id": 10},  # another cgroup
        {"event_cgroup_id": None},
        {"window_complete": False},
    ],
)
def test_anything_unproven_is_actor_unknown(change: dict[str, Any]) -> None:
    assert _attribute(**change) == "actor_unknown"


# ---------------------------------------------------------------- DQ-8


def test_the_strengthened_dq8_programs_exist_beside_the_old_ones() -> None:
    assert "diag.tmpfs_limit" in DIAGNOSTIC_PROGRAMS  # E-5's, unchanged
    limit = DIAGNOSTIC_PROGRAMS["diag.tmpfs_limit_v2"]
    noexec = DIAGNOSTIC_PROGRAMS["diag.tmpfs_noexec_v2"]
    assert "PREP_WRITE_FAILED" in limit
    assert "No space left" in limit
    assert "PREP_COPY_FAILED" in noexec
    assert "cmp -s" in noexec
    assert "Permission denied" in noexec


@pytest.mark.parametrize(
    ("output", "result"),
    [
        ("tmpfs-full-enospc written_mib=16\n", e6.PASS),
        ("tmpfs-full-enospc written_mib=40\n", e6.FAIL),  # over the limit
        ("OTHER_WRITE_FAILURE written_mib=0\n", e6.FAIL),  # an unrelated failure
        ("PREP_WRITE_FAILED\n", e6.FAIL),
        ("TMP_NOT_TMPFS\n", e6.FAIL),
        ("limited=16\n", e6.FAIL),  # the old program's output is not enough
        ("", e6.UNCONFIRMED),
    ],
)
def test_tmpfs_limit_passes_only_on_the_expected_cause(output: str, result: str) -> None:
    assert e6.judge_tmpfs_limit(output, limit_mib=16).result == result


@pytest.mark.parametrize(
    ("output", "result"),
    [
        ("noexec-eacces rc=126\n", e6.PASS),
        ("PREP_COPY_FAILED\n", e6.FAIL),  # a failed copy is not noexec
        ("PREP_COPY_MISMATCH\n", e6.FAIL),
        ("OTHER_EXEC_FAILURE rc=127\n", e6.FAIL),
        ("TMP_EXECUTABLE\n", e6.FAIL),
        ("noexec\n", e6.FAIL),  # the old program's output is not enough
    ],
)
def test_noexec_passes_only_on_eacces_after_a_checked_copy(output: str, result: str) -> None:
    assert e6.judge_noexec(output).result == result


# ---------------------------------------------------------------- preflight


def _facts() -> dict[str, Any]:
    facts: dict[str, Any] = {n: {"ok": True} for names in e6.PREFLIGHT.values() for n in names}
    facts["unit_settings"] = {"ok": True, "values": dict(e6.REQUIRED_UNIT_SETTINGS)}
    return facts


def test_preflight_passes_only_with_every_fact() -> None:
    assert all(v.result == e6.PASS for v in e6.judge_preflight(_facts()).values())
    facts = _facts()
    del facts["timing_qualification"]
    facts["egress_blocked"] = {"ok": False}
    verdicts = e6.judge_preflight(facts)
    assert verdicts["PF-13"].result == e6.UNCONFIRMED
    assert verdicts["PF-08"].result == e6.FAIL


def test_preflight_wants_the_primary_restart_setting() -> None:
    facts = _facts()
    facts["unit_settings"]["values"]["RestartUSec"] = "3s"  # the E-5 compatibility case
    assert e6.judge_preflight(facts)["PF-03"].result == e6.FAIL


# ---------------------------------------------------------------- bounded runs


def _bounds(**kw: Any) -> dict[str, Any]:
    return {
        "category": "non_destructive",
        "max_operations": 10,
        "max_processes": 64,
        "max_memory_bytes": 256 << 20,
        "max_input_bytes": 1 << 20,
        "max_duration_s": 30.0,
        "emergency_stop": "cgroup.kill, then destroy the VM",
        "cleanup": "remove containers, cgroups and staging",
        "approval_ref": "owner approval (to be issued)",
        **kw,
    }


def test_bounds_are_accepted_only_when_complete_and_finite() -> None:
    assert e6.require_bounds(_bounds()).max_processes == 64
    for bad in (
        {"max_operations": 0},
        {"max_duration_s": float("inf")},
        {"max_memory_bytes": True},
        {"emergency_stop": " "},
    ):
        with pytest.raises(e6.BoundsError):
            e6.require_bounds(_bounds(**bad))
    partial = _bounds()
    del partial["cleanup"]
    with pytest.raises(e6.BoundsError):
        e6.require_bounds(partial)


def test_a_destructive_category_needs_its_own_authorization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(e6.AUTHORIZATION_ENV, raising=False)
    with pytest.raises(e6.BoundsError):
        e6.require_bounds(_bounds(category="fault_injection"))
    monkeypatch.setenv(e6.AUTHORIZATION_ENV, "resource_exhaustion")
    with pytest.raises(e6.BoundsError):
        e6.require_bounds(_bounds(category="fault_injection"))


@pytest.mark.parametrize("by", ["harness_emergency_stop", "vm_destroyed"])
def test_an_emergency_stop_is_never_the_supervisor_meeting_its_deadline(by: str) -> None:
    assert e6.emergency_stop_is_not_evidence(by).result == e6.FAIL


# ---------------------------------------------------------------- NV-1


def _inventory(path: Path) -> Path:
    rows = []
    kinds = [("FAILED", 137), ("ERROR", 251)]
    classes = ["AREA_UNSAFE"] * 259 + ["HOME_UNSAFE"] * 46 + ["INIT_ASSERT_1_EQ_0"] * 83
    outcomes = [o for o, n in kinds for _ in range(n)]
    for i in range(388):
        param = f"[p{i}]" if i < 127 else ""
        rows.append(
            {
                "nodeid": f"tests/unit/test_synthetic_{i % 5}.py::test_case_{i}{param}",
                "outcome": outcomes[i],
                "classification": classes[i],
                "attribution": "see report; not counted as pass",
            }
        )
    out = path / "inventory.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return out


def test_the_inventory_must_be_exactly_the_historical_one(tmp_path: Path) -> None:
    cases = nv1.load_inventory(_inventory(tmp_path))
    assert len(cases) == 388
    path = _inventory(tmp_path)
    path.write_text(path.read_text().replace(",FAILED,", ",PASSED,", 1))
    with pytest.raises(nv1.InventoryError):
        nv1.load_inventory(path)


def test_without_per_id_evidence_all_388_are_targeted(tmp_path: Path) -> None:
    cases = nv1.load_inventory(_inventory(tmp_path))
    decisions = nv1.decide(cases, None, current_commit="c" * 40, changed_paths=set())
    assert len(decisions) == 388
    assert all(d.status == nv1.TARGETED for d in decisions)


def test_reuse_needs_the_exact_id_a_pass_and_no_change(tmp_path: Path) -> None:
    cases = nv1.load_inventory(_inventory(tmp_path))[:4]
    results = {
        cases[0].nodeid: "passed",
        cases[1].nodeid: "skipped",  # a skip is not a pass
        cases[2].nodeid.split("[")[0]: "passed",  # the function, not the parameterized ID
    }
    evidence = nv1.Evidence("a" * 40, "-m 'not privileged' as runner", results, authentic=True)
    same = nv1.decide(cases, evidence, current_commit="a" * 40, changed_paths=set())
    assert [d.status for d in same] == [nv1.REUSABLE, nv1.TARGETED, nv1.TARGETED, nv1.TARGETED]
    later = nv1.decide(
        cases, evidence, current_commit="b" * 40, changed_paths={"src/agent_core/x.py"}
    )
    assert later[0].status == nv1.TARGETED  # product code changed since
    unknown = nv1.decide(cases, evidence, current_commit="b" * 40, changed_paths=None)
    assert unknown[0].status == nv1.TARGETED
    fake = nv1.Evidence("a" * 40, "x", results, authentic=False)
    assert nv1.decide(cases, fake, current_commit="a" * 40, changed_paths=set())[0].status == (
        nv1.TARGETED
    )


def test_junit_ids_keep_their_parameters_and_outcomes(tmp_path: Path) -> None:
    xml = tmp_path / "r.xml"
    xml.write_text(
        '<testsuites><testsuite name="pytest">'
        '<testcase classname="tests.unit.test_a" name="test_x[p1]"/>'
        '<testcase classname="tests.unit.test_a" name="test_y"><skipped/></testcase>'
        '<testcase classname="tests.unit.test_a" name="test_z"><failure/></testcase>'
        "</testsuite></testsuites>"
    )
    assert nv1.junit_results(xml) == {
        "tests/unit/test_a.py::test_x[p1]": "passed",
        "tests/unit/test_a.py::test_y": "skipped",
        "tests/unit/test_a.py::test_z": "failed",
    }
