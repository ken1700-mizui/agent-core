"""D67-A (D66-02 population completeness, D66-03 kill attribution): permanent
regressions of the D66 finding(s) on the shared evidence layer. Each test
that reproduces a D66 counterexample keeps its adversarial condition and
asserts the corrected rejection. Synthetic data only: no real run, no real
approval.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness

# ---------------------------------------------------------------- D66-02 population completeness


def test_d66_02_a_duplicated_execution_is_rejected(tmp_path: Path) -> None:
    """The D66 gap (``executed = {x.case_id ...}``): a receipt executed twice
    collapsed into one case. Rejected before any conversion."""
    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    doubled = dataclasses.replace(
        evidence, executions=(*evidence.executions, evidence.executions[0])
    )
    verdict = cases.accept_e6(spec, doubled)
    assert verdict.result == e6.FAIL
    assert any("executed more than once" in r for r in verdict.reasons)


def test_d66_02_a_duplicated_trace_window_id_is_rejected(tmp_path: Path) -> None:
    """The D66 gap (``windows = {w.window_id: w ...}``): a second window of the
    same id silently replaced the first."""
    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    (w,) = evidence.traces
    substitute = dataclasses.replace(w, boot_id="boot-z")
    for traces in ((w, w), (w, substitute), (substitute, w)):
        verdict = cases.accept_e6(spec, dataclasses.replace(evidence, traces=traces))
        assert verdict.result == e6.FAIL
        assert any("trace window id" in r for r in verdict.reasons)


def test_d66_02_an_execution_of_an_unknown_receipt_is_rejected(tmp_path: Path) -> None:
    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    extra = dataclasses.replace(evidence.executions[0], receipt="r-unlisted")
    verdict = cases.accept_e6(
        spec, dataclasses.replace(evidence, executions=(*evidence.executions, extra))
    )
    assert verdict.result == e6.FAIL


def test_d66_02_a_substituted_execution_is_rejected(tmp_path: Path) -> None:
    """An execution of the closure's receipt presented as the deadline case."""
    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    stop, closure = evidence.executions
    swapped = dataclasses.replace(closure, case_id="J-01")
    verdict = cases.accept_e6(spec, dataclasses.replace(evidence, executions=(stop, swapped)))
    assert verdict.result == e6.FAIL


RECEIPTS = {
    "r1": {"case_id": "FC-02", "expect": "fault_case"},
    "r2": {"case_id": "FC-02", "expect": "fault_case"},
    "r3": {"case_id": "FC-03", "expect": "fault_case"},
}


def _x(case_id: str, receipt: str, **kw: object) -> cases.CaseExecution:
    return cases.CaseExecution("run-1", case_id, receipt, "ATTACHED", **kw)  # type: ignore[arg-type]


def _reconcile(*executions: cases.CaseExecution) -> tuple[list[str], list[str], list[str]]:
    reasons, missing, accepted = cases.reconcile_population(
        frozenset({"FC-02", "FC-03"}), RECEIPTS, "run-1", executions, ()
    )
    return reasons, missing, [x.receipt for x in accepted]


def test_d66_02_a_missing_receipt_of_a_repeated_case_is_unconfirmed() -> None:
    """Legitimate multiplicity: FC-02 is approved twice. One execution of it
    no longer stands for both."""
    reasons, missing, accepted = _reconcile(_x("FC-02", "r1"), _x("FC-03", "r3"))
    assert not reasons
    assert any("r2" in m and "not executed" in m for m in missing)
    assert accepted == ["r1", "r3"]


def test_d66_02_legitimate_multiplicity_is_preserved() -> None:
    reasons, missing, accepted = _reconcile(_x("FC-02", "r1"), _x("FC-02", "r2"), _x("FC-03", "r3"))
    assert (reasons, missing, accepted) == ([], [], ["r1", "r2", "r3"])


def test_d66_02_every_execution_of_a_duplicated_receipt_is_excluded() -> None:
    reasons, _, accepted = _reconcile(
        _x("FC-02", "r1"), _x("FC-02", "r1"), _x("FC-02", "r2"), _x("FC-03", "r3")
    )
    assert any("executed more than once" in r for r in reasons)
    assert accepted == ["r2", "r3"]


def test_d66_02_an_approved_case_without_any_receipt_is_unconfirmed() -> None:
    reasons, missing, _ = cases.reconcile_population(
        frozenset({"FC-02", "FC-03", "FC-04"}), RECEIPTS, "run-1", (), ()
    )
    assert not reasons
    assert any("FC-04" in m for m in missing)


def test_d66_02_duplicate_windows_inside_one_execution_are_rejected() -> None:
    w = harness.complete_window("run-1", "r3", 7)
    reasons, _, _ = cases.reconcile_population(
        frozenset({"FC-03"}),
        {"r3": RECEIPTS["r3"]},
        "run-1",
        (_x("FC-03", "r3", traces=(w, w)),),
        (w,),
    )
    assert any("trace window id" in r for r in reasons)


# ---------------------------------------------------------------- D66-03 kill attribution

KILL_EVENTS: list[dict[str, Any]] = [
    {"kind": "register", "receipt_id": "r", "target": "t-r", "cg_ino": 11, "invocation": "i"},
    {"kind": "register", "receipt_id": "q", "target": "t-q", "cg_ino": 12, "invocation": "i"},
    {"kind": "state", "receipt_id": "q", "state": "KILL_REQUESTED", "basis": {}},
    {"kind": "state", "receipt_id": "r", "state": "KILL_REQUESTED", "basis": {}},
    {
        "kind": "state",
        "receipt_id": "q",
        "state": "KILLED",
        "basis": {"confirmation_basis": "same_cgroup_empty"},
    },
    {"kind": "state", "receipt_id": "r", "state": "KILL_UNCONFIRMED", "basis": {}},
]
APPROVED = {"r": {"case_id": "FC-03"}, "q": {"case_id": "J-01"}}


def _kill(**kw: object) -> cases.KillObservation:
    base: dict[str, object] = {
        "run_id": "run-1",
        "target": "t-q",
        "ino": 12,
        "receipt": "q",
        "episode": 2,
        "actor": "deadline_supervisor",
        "operation": "cgroup.kill",
        "record_seq": 3,
    }
    return cases.KillObservation(**{**base, **kw})  # type: ignore[arg-type]


def _fc03(kills: tuple[object, ...], approved: object = APPROVED) -> e6.Verdict:
    probe = cases.Probe("reserve", 6, "i", refused=True)
    x = cases.CaseExecution("run-1", "FC-03", "r", "ATTACHED", probes=(probe,), kills=kills)  # type: ignore[arg-type]
    return cases.evaluate_case(
        next(c for c in cases.CASES if c.case_id == "FC-03"),
        x,
        KILL_EVENTS,
        approved=approved,  # type: ignore[arg-type]
    )


def test_d66_03_no_kill_and_the_own_kill_pass() -> None:
    assert _fc03(()).result == e6.PASS
    assert _fc03(("t-r",)).result == e6.PASS
    own = _kill(target="t-r", ino=11, receipt="r", episode=3, record_seq=4)
    assert _fc03((own,)).result == e6.PASS


def test_d66_03_an_attributed_approved_overlapping_shutdown_passes() -> None:
    """Another approved receipt's stop by the supervisor, inside its own
    recorded stop episode: legitimate overlap, accepted -- not ignored."""
    assert _fc03((_kill(),)).result == e6.PASS
    assert _fc03((_kill(), _kill(record_seq=4))).result == e6.PASS  # a retry: multiplicity


@pytest.mark.parametrize(
    "change",
    [
        {"target": "t-z"},  # an unapproved target
        {"operation": "rmdir"},  # an unapproved operation
        {"actor": "harness"},  # not the supervisor
        {"ino": 99},  # identity mismatch
        {"receipt": "r"},  # the target is not that receipt's
        {"record_seq": 6},  # after the episode ended
        {"record_seq": 2},  # not after the episode opened
        {"episode": 3},  # not a stop episode of that receipt
        {"run_id": "run-other"},
    ],
)
def test_d66_03_unauthorized_or_mismatched_kills_fail(change: dict[str, object]) -> None:
    assert _fc03((_kill(**change),)).result == e6.FAIL


def test_d66_03_a_kill_of_a_receipt_outside_the_approved_run_fails() -> None:
    assert _fc03((_kill(),), approved={"r": APPROVED["r"]}).result == e6.FAIL
    assert _fc03(("t-q",), approved={"r": APPROVED["r"]}).result == e6.FAIL


@pytest.mark.parametrize(
    "kill",
    [
        "t-q",  # a bare target of another approved receipt: who killed it is unknown
        _kill(receipt=None),
        _kill(episode=None),
        _kill(actor=None),
    ],
)
def test_d66_03_an_ambiguous_attribution_is_unconfirmed(kill: object) -> None:
    verdict = _fc03((kill,))
    assert verdict.result == e6.UNCONFIRMED, verdict


def test_d66_03_an_unidentifiable_target_is_unconfirmed() -> None:
    events = [dict(e) for e in KILL_EVENTS]
    del events[1]["cg_ino"]
    probe = cases.Probe("reserve", 6, "i", refused=True)
    x = cases.CaseExecution("run-1", "FC-03", "r", "ATTACHED", probes=(probe,), kills=(_kill(),))
    case = next(c for c in cases.CASES if c.case_id == "FC-03")
    assert cases.evaluate_case(case, x, events, approved=APPROVED).result == e6.UNCONFIRMED


def test_d66_03_a_bare_foreign_kill_without_an_approved_run_fails() -> None:
    assert _fc03(("t-q",), approved=None).result == e6.FAIL
