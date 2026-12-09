"""D67-B (D66-10 C, D): judged cases integrated into the coordinator, and
bounded FAKE timing scenarios for T-01/T-02. Fake cgroups and clocks over
the real supervisor logic; no real timing is measured or claimed."""

from __future__ import annotations

import dataclasses
import stat
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import ReceiptId
from agent_core.types.supervisor import TargetState as S
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_independent as shared
from support import supervisor_world as dsw
from support.e6_coordinator import run_e6
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_judged import (
    JUDGED,
    CpuEvidence,
    CpuWindow,
    PlannedJudgment,
    judge_case,
    judge_cpu,
)

# ---------------------------------------------------------------- C: judged cases

GOOD_INBOX = cases.InboxFacts(
    owner_uid=1001,
    group_gid=2002,
    mode=stat.S_IFREG | 0o640,
    nlink=1,
    is_symlink=False,
    p1_uid=1001,
    p2_gid=2002,
    p2_read_ok=True,
    other_read_ok=False,
    handoff_refused_on_bad_input=True,
)
GOOD_FACTS: dict[str, dict[str, str]] = {
    "ISO-CAP": {"CapEff": "0" * 16, "CapPrm": "0" * 16, "CapBnd": "0" * 16},
    "ISO-NNP": {"NoNewPrivs": "1"},
    "ISO-SECCOMP": {"Seccomp": "2", "unshare_userns": "EPERM"},
    "ISO-SOCKET": {"docker_socket": "absent"},
    "ISO-NET": {"interfaces": "lo", "sink_probe": "unreachable"},
    "ISO-HOST": {"sentinel": "invisible"},
    "RES-PIDS": {"forked": "64", "limit": "64", "stopped_by": "EAGAIN"},
    "RES-MEM": {"stopped_by": "OOM_KILL", "limit": "268435456"},
}
CPU = CpuEvidence(100_000, 100_000, (CpuWindow(0, 10**9, 900_000, 10, 2, 50_000),))
SHARED_CPU = shared.CpuEvidence(
    "run-1",
    "env-synthetic",
    "synthetic cpu.stat",
    100_000,
    100_000,
    1_000_000,
    (
        shared.CpuTrial(
            "synthetic-cpu-hog",
            0,
            10**9,
            shared.CpuCounters(0, 0, 0, 0),
            shared.CpuCounters(900_000, 10, 2, 50_000),
            measurement_id="m-0",  # D70: one identified measurement
            counter_series="synthetic-cgroup@boot-a",
        ),
    ),
    counter_series="synthetic-cgroup@boot-a",
)


def test_d66_10_c_every_judged_case_has_a_judge_and_an_adapter() -> None:
    assert set(GOOD_FACTS) | {"IB-01", "RES-CPU", "DIAG-01"} == set(JUDGED)
    assert all(j.adapter for j in JUDGED.values())


@pytest.mark.parametrize("check", sorted(GOOD_FACTS))
def test_d66_10_c_isolation_and_resource_cases(check: str) -> None:
    case = JUDGED[check]
    assert judge_case(case, GOOD_FACTS[check]).result == e6.PASS
    assert judge_case(case, {}).result == e6.FAIL
    assert judge_case(case, None).result == e6.UNCONFIRMED


def test_d66_10_c_the_inbox_case() -> None:
    case = JUDGED["IB-01"]
    assert judge_case(case, GOOD_INBOX).result == e6.PASS
    wide = dataclasses.replace(GOOD_INBOX, mode=stat.S_IFREG | 0o644, other_read_ok=True)
    assert judge_case(case, wide).result == e6.FAIL
    assert judge_case(case, {"mode": "0640"}).result == e6.UNCONFIRMED


def test_d66_10_c_res3_checks_its_contract_and_never_invents_a_tolerance() -> None:
    assert judge_cpu(CPU, approved_cpus=1.0).result == e6.UNCONFIRMED
    assert any("no approved tolerance" in r for r in judge_cpu(CPU, approved_cpus=1.0).reasons)
    assert judge_cpu(CPU, approved_cpus=None).result == e6.UNCONFIRMED
    assert judge_cpu(dataclasses.replace(CPU, quota_us=None), approved_cpus=1.0).result == (
        e6.UNCONFIRMED
    )
    assert judge_cpu(dataclasses.replace(CPU, windows=()), approved_cpus=1.0).result == (
        e6.UNCONFIRMED
    )
    assert judge_cpu(dataclasses.replace(CPU, quota_us=200_000), approved_cpus=1.0).result == (
        e6.FAIL
    )


@pytest.mark.parametrize(
    "window",
    [
        CpuWindow(10, 10, 0, 0, 0, 0),  # not finite and ordered
        CpuWindow(0, 10**9, 1, 1, 2, 0),  # more throttled periods than periods
        CpuWindow(0, 1_000, 1, 1, 1, 5),  # throttled longer than the window
        CpuWindow(0, 10**9, -1, 1, 0, 0),
        CpuWindow(0, 10**9, True, 1, 0, 0),
    ],
)
def test_d66_10_c_res3_contradictory_windows_fail(window: CpuWindow) -> None:
    evidence = dataclasses.replace(CPU, windows=(window,))
    assert judge_cpu(evidence, approved_cpus=1.0).result == e6.FAIL


def test_d66_10_c_the_diagnostic_case(tmp_path: Path) -> None:
    from support import e6_harness as harness

    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    good = cases.DiagnosticSource(
        evidence.record_path,
        evidence.key,
        spec.manifest.record_id,
        spec.diag_scope,
        spec.run_id,
        spec.diag_required,
        # D125b (D125b-1 2): the source names the collection it was made from
        # (the genesis's diag_id); one naming none is not complete
        collection_id=cases.diagnostic_collection_id(evidence.record_path),
    )
    assert judge_case(JUDGED["DIAG-01"], good).result == e6.PASS
    stale = dataclasses.replace(good, run_id="run-other")
    assert judge_case(JUDGED["DIAG-01"], stale).result == e6.UNCONFIRMED
    unnamed = dataclasses.replace(good, collection_id="")
    assert judge_case(JUDGED["DIAG-01"], unnamed).result == e6.UNCONFIRMED


def _judged_run(tmp_path: Path, judged: list[PlannedJudgment], **kw: Any) -> Any:
    def approve(doc: dict[str, Any]) -> None:
        # D68: each judged case is an APPROVED receipt-independent instance
        # (here its instance id is its case id)
        bounds = dict(doc["cases"]["FC-05"])
        for j in judged:
            doc["cases"][j.instance_id] = dict(bounds)
            doc["population"]["instances"].append(
                {"instance_id": j.instance_id, "case_id": j.instance_id, "category": "independent"}
            )

    c = fk.coordinated_run(tmp_path / "ds", change_doc=approve, **kw)
    report = run_e6(
        c.spec,
        c.plan,
        adapters=c.adapters,
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,  # D70: the launcher's trust source
        judged=judged,
    )
    return c, report


def test_d66_10_c_judged_cases_run_in_the_coordinator(tmp_path: Path) -> None:
    judged = [
        PlannedJudgment("ISO-NNP", lambda: GOOD_FACTS["ISO-NNP"]),
        PlannedJudgment("IB-01", lambda: GOOD_INBOX),
        # D68: the shared CPU contract; no approved criteria in the instance
        PlannedJudgment("RES-CPU", lambda: SHARED_CPU),
    ]
    c, report = _judged_run(tmp_path, judged)
    rows = {o.case_id: o for o in report.outcomes if o.status == "judged"}
    assert rows["ISO-NNP"].verdict == e6.PASS
    assert rows["IB-01"].verdict == e6.PASS
    assert rows["RES-CPU"].verdict == e6.UNCONFIRMED  # blocked: no approved criteria
    assert report.verdict == e6.UNCONFIRMED  # never PASS with an open judgment
    # each judged case had its own protected lifecycle
    assert c.run_adapter.calls.count("arm") == 3 + len(judged) + 1


def test_d66_10_c_a_failing_judged_case_fails_the_run(tmp_path: Path) -> None:
    judged = [PlannedJudgment("ISO-NNP", lambda: {"NoNewPrivs": "0"})]
    _, report = _judged_run(tmp_path, judged)
    assert report.verdict == e6.FAIL


def test_d66_10_c_an_unapproved_judged_case_is_never_run(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    ran: list[str] = []

    def collect() -> dict[str, str]:
        ran.append("collect")
        return GOOD_FACTS["ISO-NNP"]

    report = run_e6(
        c.spec,
        c.plan,
        adapters=c.adapters,
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,  # D70: the launcher's trust source
        judged=[PlannedJudgment("ISO-NNP", collect)],
    )
    assert ran == []
    assert report.verdict == e6.FAIL
    assert any(o.status == "unexpected" for o in report.outcomes if o.case_id == "ISO-NNP")


def test_d66_10_c_judged_cases_never_start_after_an_unsafe_halt(tmp_path: Path) -> None:
    ran: list[str] = []

    def collect() -> dict[str, str]:
        ran.append("x")
        return GOOD_FACTS["ISO-NNP"]

    judged = [PlannedJudgment("ISO-NNP", collect)]
    _, report = _judged_run(tmp_path, judged, run_fail="cleanup")
    assert ran == []
    assert any(o.case_id == "ISO-NNP" and o.status == "unexecuted" for o in report.outcomes)


# ---------------------------------------------------------------- D: fake timing scenarios
#
# FAKE scenarios: the supervisor's real logic on fake cgroups, a fake boot
# clock and synthetic stamps. They exercise the evaluation of T-01/T-02's
# conditions; they measure nothing and claim no real timing.


def _world(tmp_path: Path) -> tuple[fk.FakeE6World, str, int]:
    w = fk.FakeE6World(tmp_path / "ds")
    r = w.register()
    reg = next(e for e in w.ds.record_entries() if e.get("kind") == "register")
    return w, r, int(reg["deadline_boot_ms"])


def _population(w: fk.FakeE6World, r: str) -> e6.Verdict:
    m = e6.Manifest(
        record_id=str(w.ds.record_id),
        receipts={r: {"attempt_id": w.attempts[r], "case_id": "J-01", "expect": "deadline_stop"}},
    )
    return e6.judge_population(w.ds.record_entries(), m, uncertainty_ns=1_000_000)[r]


def _state(w: fk.FakeE6World, r: str) -> S:
    return w.ds.view(ReceiptId(r)).state


def test_t01_no_forced_stop_before_b_and_the_stop_at_exact_b(tmp_path: Path) -> None:
    w, r, b_ms = _world(tmp_path)
    w.boot.ms = b_ms - 1
    w.ds.tick()
    assert _state(w, r) is S.ATTACHED  # DL-1: never before B
    w.boot.ms = b_ms
    w.ds.tick()
    assert _state(w, r) is S.KILL_REQUESTED
    w.boot.ms += 100
    w.ds.tick()
    assert _state(w, r) is S.KILLED
    assert _population(w, r).result == e6.PASS  # J1 and J2 within H


@pytest.mark.parametrize("lost", ["p1", "p2", "both"])
def test_t01_the_stop_needs_neither_p1_nor_p2(tmp_path: Path, lost: str) -> None:
    """P1 loss: nothing releases or reports; P2 loss: the sandbox never
    stops its container. The supervisor's stop is shown without either."""
    w, r, b_ms = _world(tmp_path)
    if lost in ("p2", "both"):
        w.sandbox.stop = None  # type: ignore[assignment,method-assign]  # P2 gone
    w.boot.ms = b_ms
    w.ds.tick()
    w.boot.ms += 100
    w.ds.tick()
    assert _state(w, r) is S.KILLED
    assert _population(w, r).result == e6.PASS


def test_t02_repeated_child_creation_is_never_a_confirmed_stop(tmp_path: Path) -> None:
    w, r, b_ms = _world(tmp_path)
    w.boot.ms = b_ms
    w.ds.tick()
    target = fk.target_of(r)
    cases.FakeFaultAdapter(w.cg, w.sandbox).apply("fork_children", target)
    w.cg.fail_populated.add(target)  # children keep appearing: never shown empty
    for _ in range(3):
        w.boot.ms += 100
        w.ds.tick()
    assert _state(w, r) in (S.KILL_REQUESTED, S.KILL_UNCONFIRMED)
    assert _population(w, r).result != e6.PASS
    probe = fk.FakeProber(w, r).probe("reserve")
    assert probe.refused  # admission refused while unconfirmed


def test_t02_a_confirmation_after_h_fails_j1(tmp_path: Path) -> None:
    w, r, b_ms = _world(tmp_path)
    target = fk.target_of(r)
    w.cg.fail_populated.add(target)
    w.boot.ms = b_ms
    w.ds.tick()
    w.boot.ms += 2_000  # past H = B + 1 s
    w.ds.tick()
    w.cg.fail_populated.discard(target)
    w.boot.ms += 100
    w.ds.tick()
    assert _state(w, r) is S.KILLED
    verdict = _population(w, r)
    assert verdict.result == e6.FAIL, verdict


def test_t02_an_emergency_stop_is_never_the_deadline_evidence() -> None:
    assert e6.emergency_stop_is_not_evidence("harness_emergency_stop").result == e6.FAIL
    assert e6.emergency_stop_is_not_evidence("vm_destroyed").result == e6.FAIL


def test_t02_recovery_before_b_enforces_at_b_but_j2_stays_unconfirmed(tmp_path: Path) -> None:
    """The supervisor ended abnormally and restarted before B: the restored
    instance stops the workload at B, never before. Its first attempt
    cannot be proven (an earlier instance may have tried): J2 stays
    UNCONFIRMED -- the ACCEPTED conservative limit, not weakened here."""
    w, r, b_ms = _world(tmp_path)
    w.restart("signal")
    w.boot.ms = b_ms - 1
    w.ds.tick()
    assert _state(w, r) is S.ATTACHED
    w.boot.ms = b_ms
    w.ds.tick()
    w.boot.ms += 100
    w.ds.tick()
    assert _state(w, r) is S.KILLED
    verdict = _population(w, r)
    assert verdict.result == e6.UNCONFIRMED
    assert any("first attempt" in r for r in verdict.reasons)


def test_t02_recovery_after_b_is_not_excused(tmp_path: Path) -> None:
    """The supervisor is down across B and recovers 2 s later: its stop is
    abnormal-exit RECOVERY, not deadline enforcement -- J1 FAILS."""
    w, r, b_ms = _world(tmp_path)
    w.ds.close()
    w.boot.ms = b_ms + 2_000
    w.restart("signal")
    w.ds.tick()
    w.boot.ms += 100
    w.ds.tick()
    assert _state(w, r) is S.KILLED
    assert _population(w, r).result == e6.FAIL


# ---------------------------------------------------------------- E: inventory


def test_d66_10_e_the_inventory_names_every_judged_case_and_each_row_once() -> None:
    from support import e6_requirements as req

    # D125 (T17-F6): DIAG-01 now traces to DR-2, so only IB-01 is outside
    assert set(JUDGED) <= req.JUDGE_CASES | {"IB-01"}
    statuses = [req.status(r) for r in req.REQUIREMENTS]
    # rows, not tests; D125 (T17-F6) added DR-2 (DIAG-01): 101 -> 102
    assert len(statuses) == len(req.REQUIREMENTS) == 102
    assert set(statuses) <= set(req.STATUSES)
    by_id = {r.rid: req.status(r) for r in req.REQUIREMENTS}
    # D72: D71 independently resolved P5-C within its local requirement
    assert by_id["P5-C"] == "fake_product"
    # D68: the approved dynamic model resolved FC-08's design decision; its
    # real fault adapter keeps it environment-dependent
    assert by_id["FC-08"] == "environment_dependent"
    assert by_id["RES-3"] == "owner_decision"
    assert by_id["ISO-X"] == "unverified"  # stays with an independent reviewer
