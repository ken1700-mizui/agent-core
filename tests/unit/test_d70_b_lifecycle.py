"""D70-B (D69-04, D69-07): the coordinator's ONE safety-disposition path and
its time and capacity limits.

- D69-04: whatever fails -- before the token, at the arm, in the
  collection, in the clean-up, at the disarm, in the recovery or in the
  finalization -- the lifecycle's own emergency state is established FIRST;
  an emergency, an unknown emergency state or an unverified recovery stops
  all further workload (the rest is reported unexecuted).
- D69-07: one immutable absolute run deadline; the finalization is reserved
  and never started when it cannot end by it; structured output is
  accounted with a bound (cyclic, too deep or unsupported refused); every
  adapter call inside a case is a metered step.

Synthetic only: the real supervisor over fake cgroups, a fake clock and a
fake run adapter. No real protection, Docker or systemd."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from support import e6_coordinator as co
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import supervisor_world as dsw
from support.e6_coordinator import (
    CLEAN,
    EMERGENCY,
    HALTING,
    INCOMPLETE_RECOVERY,
    ORDINARY,
    UNSAFE,
    RunReport,
    output_size,
    run_e6,
)
from support.e6_harness import SYNTHETIC_TRUST
from support.e6_judged import PlannedJudgment


def _coord(c: fk.CoordinatedRun, plan: Any = None, **kw: Any) -> RunReport:
    return run_e6(
        c.spec,
        c.plan if plan is None else plan,
        adapters=kw.pop("adapters", c.adapters),
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        preflight_ledger=c.ledger,
        clock=c.clock,
        finish=kw.pop("finish", c.finish),
        trust=SYNTHETIC_TRUST,
        **kw,
    )


def _judged(*case_ids: str) -> Any:
    def change(doc: dict[str, Any]) -> None:
        for case_id in case_ids:
            doc["cases"][case_id] = dict(doc["cases"]["J-01"])
            doc["population"]["instances"].append(
                {"instance_id": f"i-{case_id}", "case_id": case_id, "category": "independent"}
            )

    return change


def _row(report: RunReport, case_id: str) -> Any:
    return next(o for o in report.outcomes if o.case_id == case_id)


# ---------------------------------------------------------------- D69-04


def test_d69_04_a_type_c_exception_during_an_emergency_is_an_emergency(tmp_path: Path) -> None:
    """Before: the collection's exception returned ordinary_failure before
    the token was checked, and the next Type C callback still ran."""
    c = fk.coordinated_run(tmp_path / "ds", change_doc=_judged("ISO-NNP", "ISO-CAP"))
    ran: list[str] = []

    def fails_while_stopped() -> Any:
        c.run_adapter.fired_tokens.add(c.run_adapter.armed[-1])  # the stop intervenes
        raise RuntimeError("synthetic: the collection broke during the stop")

    def later() -> Any:
        ran.append("ISO-CAP")
        return {"CapEff": "0000000000000000"}

    report = _coord(
        c,
        judged=[
            PlannedJudgment("i-ISO-NNP", fails_while_stopped),
            PlannedJudgment("i-ISO-CAP", later),
        ],
    )
    assert _row(report, "ISO-NNP").disposition == EMERGENCY
    assert report.disposition == EMERGENCY
    assert ran == []  # nothing after an emergency
    assert any(o.status == "unexecuted" for o in report.outcomes)
    assert report.verdict == e6.FAIL


@pytest.mark.parametrize(
    ("fail", "disposition"),
    [
        ("arm", UNSAFE),  # an exception before any token: the arm's outcome is unknown
        ("disarm", UNSAFE),  # the protection may still be armed
        ("cleanup", UNSAFE),  # clean-up unverified: protection retained
        ("emergency", EMERGENCY),  # the stop fired during the clean-up
        ("limits", ORDINARY),  # armed, limits refused, cleaned up and released
    ],
)
def test_d69_04_every_lifecycle_failure_has_one_disposition(
    tmp_path: Path, fail: str, disposition: str
) -> None:
    c = fk.coordinated_run(tmp_path / "ds", run_fail=fail)
    report = _coord(c)
    first = report.outcomes[0]
    assert first.disposition == disposition, first
    assert report.verdict != e6.PASS
    if disposition in HALTING:
        assert all(o.status == "unexecuted" for o in report.outcomes[1:3])


def test_d69_04_a_collection_exception_with_the_stop_fired_is_an_emergency(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    first, *rest = c.plan

    def broken(probe: Any) -> None:
        c.run_adapter.fired_tokens.add(c.run_adapter.armed[-1])
        raise RuntimeError("synthetic: the drive broke")

    report = _coord(c, plan=[dataclasses.replace(first, drive=broken), *rest])
    assert report.outcomes[0].disposition == EMERGENCY
    assert [o.status for o in report.outcomes[1:3]] == ["unexecuted", "unexecuted"]


def test_d69_04_an_unknown_emergency_state_stops_the_workload(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")

    class Silent:
        """A run adapter that cannot say whether its stop fired."""

        def __init__(self, inner: Any) -> None:
            self.inner = inner

        def __getattr__(self, name: str) -> Any:
            if name == "emergency_fired":
                raise AttributeError(name)
            return getattr(self.inner, name)

    adapters = dataclasses.replace(c.adapters, run_adapter=Silent(c.run_adapter))
    report = _coord(c, adapters=adapters)
    assert report.outcomes[0].disposition == UNSAFE
    assert report.disposition == UNSAFE
    assert report.verdict == e6.FAIL


def test_d69_04_an_unverified_recovery_stops_the_workload(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")

    class Stuck:
        def __init__(self, inner: Any) -> None:
            self.inner = inner

        def apply(self, fault: str, target: str) -> None:
            self.inner.apply(fault, target)
            raise RuntimeError("synthetic: the fault call broke after its effect")

        def restore(self, fault: str, target: str) -> None:
            raise RuntimeError("synthetic: cannot restore")

        def is_active(self, fault: str, target: str) -> bool:
            return True

    adapters = dataclasses.replace(c.adapters, fault_adapter=Stuck(c.adapters.fault_adapter))
    report = _coord(c, adapters=adapters)
    assert report.outcomes[0].disposition == INCOMPLETE_RECOVERY
    assert all(o.status == "unexecuted" for o in report.outcomes[1:3])


@pytest.mark.parametrize("emergency", [False, True])
def test_d69_04_an_interrupted_finalization_is_never_pass(tmp_path: Path, emergency: bool) -> None:
    c = fk.coordinated_run(tmp_path / "ds")

    def finish() -> None:
        if emergency:
            c.run_adapter.fired_tokens.add(c.run_adapter.armed[-1])
        raise RuntimeError("synthetic: the sealing broke")

    report = _coord(c, finish=finish)
    assert report.verdict == (e6.FAIL if emergency else e6.UNCONFIRMED)
    assert report.disposition == (EMERGENCY if emergency else ORDINARY)
    assert report.acceptance is not None
    assert report.acceptance.result != e6.PASS


def test_d69_04_a_clean_run_stays_clean(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    report = _coord(c)
    assert report.verdict == e6.PASS, report.as_dict()
    assert report.disposition == CLEAN


# ---------------------------------------------------------------- D69-07


def _tight(doc: dict[str, Any]) -> None:
    doc["run_bounds"]["total_s"] = 50.0  # 10 + 3 x 10 + 10: exactly its parts


def test_d69_07_the_finalization_never_starts_after_the_deadline(tmp_path: Path) -> None:
    """Before: the finalization armed a new protection at any time, up to
    past the approved total. Each release here takes 14 synthetic seconds
    after its check: the third case ends at t=42 and a 10 s finalization
    cannot end by t=50.

    D121 (the owner's decision D121-1, D119 decision 2): the run started (its
    collector, its three cases), so the run's ``finish`` (seal, release) is
    called exactly once after the finalization that never started, at t=42,
    and the report says so. Before D121 it was never called. The
    finalization itself still never starts (no protection is armed for it)."""
    c = fk.coordinated_run(tmp_path / "ds", change_doc=_tight)
    c.run_adapter.disarm_takes = 14.0
    finished: list[float] = []
    report = _coord(c, finish=lambda: finished.append(c.clock()))
    assert finished == [42.0]  # once, late, by run_e6 (before D121: never)
    assert co.LATE_FINISH in report.reasons
    assert c.run_adapter.arms == 3  # no protection armed for the finalization
    assert report.verdict == e6.FAIL
    assert report.disposition == UNSAFE
    assert report.acceptance is not None
    assert any("cannot end by the run's deadline" in r for r in report.acceptance.reasons)


def test_d69_07_a_case_that_cannot_fit_never_starts(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds", change_doc=_tight)
    c.run_adapter.disarm_takes = 16.0  # c1 ends at 16, c2 at 32; c3 would end past 40
    report = _coord(c)
    assert [o.status for o in report.outcomes[:2]] == ["collected", "collected"]
    assert report.outcomes[2].status == "unexecuted"
    assert c.run_adapter.arms == 3  # two cases and a finalization that fits (32 + 10 <= 50)


@pytest.mark.parametrize(
    ("facts", "why"),
    [
        ({"NoNewPrivs": "1", "pad": "x" * 2_000_000}, "larger than its bound"),
        (object(), "unsupported output type"),
    ],
)
def test_d69_07_structured_output_is_accounted(tmp_path: Path, facts: Any, why: str) -> None:
    """Before: a mapping counted 0 bytes against the output bound."""
    c = fk.coordinated_run(tmp_path / "ds", change_doc=_judged("ISO-NNP"))
    report = _coord(c, judged=[PlannedJudgment("i-ISO-NNP", lambda: facts)])
    row = _row(report, "ISO-NNP")
    assert row.status == "failed"
    assert any(why in r for r in row.reasons), row.reasons
    assert report.verdict != e6.PASS


def test_d69_07_output_accounting_is_bounded_and_exact() -> None:
    value = {"a": [1, "xy", b"z"], "b": None}
    n = output_size(value, 1_000)
    assert output_size(value, n) == n  # at the bound
    with pytest.raises(e6.ContractViolationError):
        output_size(value, n - 1)  # one byte over
    cyclic: list[Any] = []
    cyclic.append(cyclic)
    with pytest.raises(e6.ContractViolationError, match="too deep"):
        output_size(cyclic, 10**9)
    with pytest.raises(e6.ContractViolationError, match="too many items"):
        output_size(list(range(20_000)), 10**9)
    with pytest.raises(e6.ContractViolationError, match="larger"):
        output_size("x" * 10**7, 100)  # stops at once, never encodes the whole


def test_d69_07_every_adapter_call_inside_a_case_is_metered(tmp_path: Path) -> None:
    def few(doc: dict[str, Any]) -> None:
        doc["cases"]["FC-05"]["max_operations"] = 4  # less than its adapter calls

    c = fk.coordinated_run(tmp_path / "ds", change_doc=few)
    report = _coord(c)
    fc05 = report.outcomes[0]
    assert fc05.status == "failed"
    assert any("operations" in r for r in fc05.reasons), fc05.reasons
    assert report.verdict != e6.PASS
