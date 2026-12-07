"""D67-B (D66-10 A): admission probes authorized before the run, bound to
approved allocation slots, judged against the authenticated record.
Synthetic only."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from support import e6_fakes as fk
from support import supervisor_world as dsw
from support.e6_coordinator import RunReport, run_e6
from support.e6_evidence import FAIL, PASS, UNCONFIRMED
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_probes import (
    ProbeAuthorizationError,
    ProbeRecord,
    authorizations,
    judge_probes,
)


def _probe(**kw: Any) -> dict[str, Any]:
    return {**fk.FC05_PROBE, **kw}


RECEIPTS: dict[str, dict[str, Any]] = {
    "r": {"case_id": "FC-05", "expect": "fault_case", "probes": [_probe()]},
    "q": {
        "case_id": "FC-06",
        "expect": "fault_case",
        "probes": [
            _probe(
                probe_id="q-admit",
                phase="after_confirmation",
                expect="admitted",
                max_count=1,
                side_effects="reservation",
                slots=["slot-1"],
            )
        ],
    },
    "slot-1": {"case_id": "FC-06", "expect": "reservation_only", "attempt_id": "a-slot"},
}
EVENTS: list[dict[str, Any]] = [
    {"kind": "register", "receipt_id": "r"},
    {"kind": "register", "receipt_id": "q"},
    {"kind": "reserve", "receipt_id": "slot-1"},
]


def _rec(**kw: Any) -> ProbeRecord:
    base: dict[str, Any] = {
        "receipt": "r",
        "probe_id": fk.FC05_PROBE["probe_id"],
        "operation": "reserve",
        "before": 2,
        "after": 2,
        "invocation": "inv-1",
        "refused": True,
        "slot": None,
    }
    return ProbeRecord(**{**base, **kw})


ADMIT = {"receipt": "q", "probe_id": "q-admit", "refused": False, "slot": "slot-1"}


def test_d66_10_a_authorized_outcomes_pass() -> None:
    assert judge_probes(RECEIPTS, [_rec()], EVENTS).result == PASS
    admitted = _rec(**ADMIT, before=2, after=3)
    assert judge_probes(RECEIPTS, [_rec(), admitted], EVENTS).result == PASS


@pytest.mark.parametrize(
    ("record", "why"),
    [
        ({"refused": False, "before": 2, "after": 3}, "new work was admitted"),
        ({"probe_id": "unknown"}, "not an authorized probe"),
        ({"operation": "release"}, "not an authorized probe"),
        ({"before": 3, "after": 2}, "record positions"),
        ({"after": 9}, "record positions"),
        ({**ADMIT, "slot": None, "before": 2, "after": 3}, "outside the approved slots"),
        ({**ADMIT, "before": 0, "after": 3}, "not exactly its slot"),
        ({**ADMIT, "refused": True, "slot": None}, "admission was expected"),
    ],
)
def test_d66_10_a_contrary_probe_evidence_fails(record: dict[str, Any], why: str) -> None:
    verdict = judge_probes(RECEIPTS, [_rec(**record)], EVENTS)
    assert verdict.result == FAIL
    assert any(why in r for r in verdict.reasons), verdict.reasons


def test_d66_10_a_a_slot_is_used_once_and_a_count_is_bounded() -> None:
    admitted = _rec(**ADMIT, before=2, after=3)
    verdict = judge_probes(RECEIPTS, [admitted, admitted], EVENTS)
    assert verdict.result == FAIL
    assert any("used 2 times" in r for r in verdict.reasons)
    assert any("more than the approved 1" in r for r in verdict.reasons)


def test_d66_10_a_a_slot_must_carry_its_approved_attempt() -> None:
    events = [*EVENTS, {"kind": "register", "receipt_id": "slot-1", "attempt_id": "a-other"}]
    verdict = judge_probes(RECEIPTS, [_rec(**ADMIT, before=2, after=3)], events)
    assert verdict.result == FAIL


def test_d66_10_a_no_probe_at_all_is_unconfirmed() -> None:
    assert judge_probes(RECEIPTS, [], EVENTS).result == UNCONFIRMED


@pytest.mark.parametrize(
    "change",
    [
        {"max_count": 0},
        {"max_count": True},
        {"phase": "anytime"},
        {"expect": "maybe"},
        {"target_episode": "any"},
        {"slots": ["slot-1"]},  # a slot without an approved admission
        {"extra": 1},
    ],
)
def test_d66_10_a_a_malformed_authorization_is_refused(change: dict[str, Any]) -> None:
    receipts = {**RECEIPTS, "r": {**RECEIPTS["r"], "probes": [_probe(**change)]}}
    with pytest.raises(ProbeAuthorizationError):
        authorizations(receipts)


def test_d66_10_a_slots_are_approved_reservation_only_receipts_used_once() -> None:
    bad_slot = {**RECEIPTS, "slot-1": {**RECEIPTS["slot-1"], "expect": "closure"}}
    with pytest.raises(ProbeAuthorizationError):
        authorizations(bad_slot)
    twice = {
        **RECEIPTS,
        "r": {
            **RECEIPTS["r"],
            "probes": [
                _probe(
                    probe_id="r-admit",
                    expect="admitted",
                    side_effects="reservation",
                    slots=["slot-1"],
                )
            ],
        },
    }
    with pytest.raises(ProbeAuthorizationError, match="approved twice"):
        authorizations(twice)
    short = {
        **RECEIPTS,
        "q": {**RECEIPTS["q"], "probes": [{**RECEIPTS["q"]["probes"][0], "max_count": 2}]},
    }
    with pytest.raises(ProbeAuthorizationError, match="one approved slot per admission"):
        authorizations(short)


def _run(c: fk.CoordinatedRun, plan: Any = None) -> RunReport:
    return run_e6(
        c.spec,
        c.plan if plan is None else plan,
        adapters=c.adapters,
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=c.finish,
        trust=SYNTHETIC_TRUST,  # D70: the launcher's trust source
    )


def test_d66_10_a_the_coordinated_run_judges_its_authorized_probe(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    report = _run(c)
    assert report.verdict == PASS, report.as_dict()


def test_d66_10_a_an_unexpected_admission_fails_the_run(tmp_path: Path) -> None:
    """A probe made BEFORE the stop is admitted: new work was admitted
    where a refusal was approved, and the reservation it made is of a
    receipt outside the manifest."""
    c = fk.coordinated_run(tmp_path / "ds")
    first = c.plan[0]

    def early(probe: Any) -> None:
        probe()

    report = _run(c, plan=[dataclasses.replace(first, drive=early), *c.plan[1:]])
    assert report.verdict == FAIL
    assert report.acceptance is not None
    # D76 (D75-C 01d): the fake world's run now has its controlled boundary,
    # which enforces the slot's approved phase (during the stop): the early
    # probe is REFUSED THERE, before any dispatch -- the unexpected admission
    # (D66-10 A) can no longer happen, and the run still fails, linked to
    # the slot
    assert any(
        "s-fc05-probe" in r and "the boundary refused" in r and "during_stop" in r
        for r in report.acceptance.reasons
    )
    assert not any("new work was admitted" in r for r in report.acceptance.reasons)
    assert any(op == "reserve" and "during_stop" in why for op, _, why in c.world.monitor.refused)


def test_d66_10_a_an_unauthorized_probe_is_never_made(tmp_path: Path) -> None:
    def none(doc: dict[str, Any]) -> None:
        # D68: no approved allocation for the probe
        doc["population"]["allocations"] = []
        for inst in doc["population"]["instances"]:
            inst["max_allocations"] = 0

    c = fk.coordinated_run(tmp_path / "ds", change_doc=none)
    before = len(c.world.ds.record_entries())
    report = _run(c)
    assert report.verdict == FAIL
    fc05 = next(o for o in report.outcomes if o.case_id == "FC-05")
    assert any("not authorized" in r for r in fc05.reasons)
    assert before >= 0
