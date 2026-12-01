"""Weekend W2 (provisional): the E-6 adapter interfaces are explicit
blockers until real adapters exist. Synthetic only."""

from __future__ import annotations

from typing import Any

import pytest

from support import e6_adapters as ad
from support.e6_cases import P1Outcome, Probe


def test_every_adapter_is_a_named_blocker_today() -> None:
    adapters = ad.AdapterSet()
    assert adapters.missing() == sorted(ad.blockers())
    with pytest.raises(ad.AdapterMissingError, match="E6_ADAPTER_MISSING"):
        adapters.require()


@pytest.mark.parametrize(
    ("adapter", "call"),
    [
        (ad.UnavailableTraceSource(), lambda a: a.stop("w1")),
        (ad.UnavailableUnitInspector(), lambda a: a.invocation_id()),
        (ad.UnavailableAdmissionProber(), lambda a: a.probe("reserve")),
        (ad.UnavailableP1JournalReader(), lambda a: a.outcomes(["att"])),
        (ad.UnavailableKillObserver(), lambda a: a.kills(0, 1)),
        (ad.UnavailableRunAdapter(), lambda a: a.arm_emergency_stop(1.0)),
        (ad.UnavailableFaultAdapter(), lambda a: a.apply("remove_parent", "t")),
    ],
)
def test_an_unavailable_adapter_never_answers(adapter: Any, call: Any) -> None:
    with pytest.raises(ad.AdapterMissingError) as raised:
        call(adapter)
    assert raised.value.name == adapter.name
    assert "needs" in str(raised.value)


class FakeProber:
    """D67 (D66-10 A): the protocol now names the approved slot and the
    record's head read before and after a probe."""

    def probe(self, operation: str, slot: str | None = None) -> Probe:
        return Probe(operation, 3, "inv-1", refused=True)

    def head(self) -> int:
        return 3


class FakeP1:
    def outcomes(self, attempt_ids: Any) -> dict[str, P1Outcome]:
        return {a: P1Outcome(a, "OUTCOME_UNKNOWN", "UNKNOWN") for a in attempt_ids}


def test_a_set_with_some_fakes_still_names_the_rest() -> None:
    adapters = ad.AdapterSet(admission_prober=FakeProber(), p1_journal_reader=FakeP1())
    assert "admission_prober" not in adapters.missing()
    assert "trace_source" in adapters.missing()
    with pytest.raises(ad.AdapterMissingError, match="trace_source"):
        adapters.require()


def test_fakes_satisfy_the_protocols() -> None:
    prober: ad.AdmissionProber = FakeProber()
    reader: ad.P1JournalReader = FakeP1()
    assert prober.probe("reserve").refused
    assert reader.outcomes(["a"])["a"].reservation_state == "UNKNOWN"
