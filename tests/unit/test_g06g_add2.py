"""G06g-add2: the designer's decisions on G09's and G08c's open points.

1. G09 (R6): a rolled-back Spend Ledger is corrected by taking, month by month, the
   larger of the restored count and the witness's (never lower), and the correction is
   kept as a record and reported (``ledger_corrections``, ``correction_record``,
   ``report``).
2. G08c (#5): the RECORD shape check of ``live_smoke`` is approved on the condition that
   the tests always go through the ``live_smoke`` path: every target, through ``admit``,
   and the shape check decides.

Synthetic data only. The doc is ``docs/reviews/G06G_Q15_FIXES.md`` (chapter 10).
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from agent_core.ports.witness import (
    CostCheckpointBody,
    GenerationFloorBody,
    MonthTotal,
    PolicyVersionBody,
    SpendAllocationBody,
    SpendReleaseBody,
    WitnessBody,
)
from agent_core.runtime import restore_gate
from agent_core.runtime.restore_gate import (
    Generations,
    PolicyHead,
    RestoreDecision,
    RestoredState,
    WitnessHeadMark,
    decide_restore,
)
from agent_core.safety import sag_checks as sag
from agent_core.safety.sag_checks import (
    CredentialScanner,
    Form,
    Label,
    Profile,
    SagAuditFacts,
    SagLimits,
    SagRefusedError,
    StoreRequest,
    Target,
    admit,
)
from pre3a_support.witness_fakes import FakeWitness

DEC = "2026-12"
NOV = "2026-11"
JAN = "2027-01"


# ================================================================== 1. G09: the ledger's correction


def h(n: int) -> str:
    return "sha256:" + format(n, "064x")


def _bodies(*extra: WitnessBody) -> list[WitnessBody]:
    return [
        PolicyVersionBody(kind="POLICY_VERSION", version_seq=1, policy_version="p-1",
                          policy_hash=h(1001)),
        GenerationFloorBody(kind="GENERATION_FLOOR", owner_epoch=5, access_epoch=6,
                            revocation_gen=9, worker_gen=2),
        SpendAllocationBody(kind="SPEND_ALLOCATION", allocation_id="a1", run_id="r1",
                            month=DEC, amount_max=100),
        SpendReleaseBody(kind="SPEND_RELEASE", allocation_id="a1", amount_used=40),
        SpendAllocationBody(kind="SPEND_ALLOCATION", allocation_id="a2", run_id="r2",
                            month=DEC, amount_max=50),
        CostCheckpointBody(kind="COST_CHECKPOINT", ledger_seq=20, ledger_hash=h(20),
                           months=(MonthTotal(month=DEC, confirmed=60, held=30),
                                   MonthTotal(month=NOV, confirmed=500, held=0))),
        *extra,
    ]  # fmt: skip


class Ledger:
    def __init__(self, head: int) -> None:
        self.head_seq = head

    def hash_at(self, seq: int) -> str:
        if not 1 <= seq <= self.head_seq:
            raise IndexError(seq)
        return h(seq)


def _decide(*extra: WitnessBody, **kw: Any) -> RestoreDecision:
    witness = FakeWitness()
    witness.add(*_bodies(*extra))
    base: dict[str, Any] = {
        "witness_seq_at_backup": witness.head_seq,
        "witness_hash_at_backup": witness.head_hash,
        "policy_store": PolicyHead(version_seq=1, policy_version="p-1", policy_hash=h(1001)),
        "ledger": Ledger(25),
        "months": (
            MonthTotal(month=DEC, confirmed=70, held=30),
            MonthTotal(month=NOV, confirmed=500, held=0),
        ),
        "journal_run_ids": frozenset({"r1", "r2", "r3"}),
        "approval_ids": frozenset(),
        "envelope_ids": frozenset(),
        "generations": Generations(owner_epoch=5, access_epoch=6, revocation_gen=9, worker_gen=2),
    }
    base.update(kw)
    # G10 (P131 #4): P1's own mark of the witness head, here the witness's own head.
    mark = WitnessHeadMark(seq=witness.head_seq, record_hash=witness.head_hash)
    return decide_restore(
        RestoredState(**base), witness=witness, verifier=witness.signer, seen_head=mark
    )


def _correction(month: str, restored: int, corrected: int, source: str) -> object:
    return restore_gate.LedgerCorrection(
        month=month, restored=restored, corrected=corrected, source=source
    )


def test_a_restore_that_matches_the_witness_has_nothing_to_correct() -> None:
    d = _decide()
    assert d.open
    assert d.ledger_rolled_back is False
    assert d.ledger_corrections == ()
    assert d.report() == ()
    assert d.correction_record() == {
        "ledger_rolled_back": False,
        "ledger_seq_restored": 25,
        "ledger_seq_witnessed": 20,
        "corrections": [],
    }


def test_a_rolled_back_ledger_is_raised_to_the_witness_and_the_fact_is_recorded() -> None:
    d = _decide(ledger=Ledger(10), months=(MonthTotal(month=DEC, confirmed=20, held=0),))
    assert d.open
    assert d.ledger_rolled_back is True
    assert d.ledger_corrections == (
        _correction(NOV, 0, 500, "WITNESS_CHECKPOINT"),
        _correction(DEC, 20, 90, "WITNESS_CHECKPOINT"),
    )
    assert dict(d.usage_floor) == {NOV: 500, DEC: 90}
    assert d.correction_record() == {
        "ledger_rolled_back": True,
        "ledger_seq_restored": 10,
        "ledger_seq_witnessed": 20,
        "corrections": [
            {"month": NOV, "restored": 0, "corrected": 500, "source": "WITNESS_CHECKPOINT"},
            {"month": DEC, "restored": 20, "corrected": 90, "source": "WITNESS_CHECKPOINT"},
        ],
    }
    json.dumps(d.correction_record())  # a record of plain values
    assert d.report() == (
        "LEDGER_ROLLED_BACK restored_seq=10 witnessed_seq=20",
        "USAGE_RAISED month=2026-11 restored=0 corrected=500 source=WITNESS_CHECKPOINT",
        "USAGE_RAISED month=2026-12 restored=20 corrected=90 source=WITNESS_CHECKPOINT",
    )


def test_a_restored_count_larger_than_the_witness_is_never_lowered() -> None:
    d = _decide(ledger=Ledger(10), months=(MonthTotal(month=DEC, confirmed=150, held=5),))
    assert d.ledger_rolled_back is True
    assert d.usage_floor[DEC] == 155
    assert [c.month for c in d.ledger_corrections] == [NOV]  # DEC is not a correction
    assert all(c.corrected > c.restored for c in d.ledger_corrections)


def test_a_raise_by_the_witnessed_allocations_is_recorded_without_a_rollback() -> None:
    lost = SpendAllocationBody(
        kind="SPEND_ALLOCATION", allocation_id="a3", run_id="r3", month=JAN, amount_max=70
    )
    d = _decide(lost)
    assert d.ledger_rolled_back is False
    assert d.ledger_corrections == (_correction(JAN, 0, 70, "WITNESS_ALLOCATIONS"),)
    assert d.report() == (
        "USAGE_RAISED month=2027-01 restored=0 corrected=70 source=WITNESS_ALLOCATIONS",
    )


def test_the_allocations_are_named_when_they_are_larger_than_the_checkpoint() -> None:
    more = SpendAllocationBody(
        kind="SPEND_ALLOCATION", allocation_id="a3", run_id="r3", month=DEC, amount_max=25
    )
    d = _decide(more, months=(MonthTotal(month=DEC, confirmed=10, held=0),))
    # checkpoint 60 + 30 = 90; allocations 40 used + 50 + 25 unreleased = 115
    assert d.ledger_corrections[-1] == _correction(DEC, 10, 115, "WITNESS_ALLOCATIONS")


def test_a_tie_between_the_checkpoint_and_the_allocations_names_the_checkpoint() -> None:
    d = _decide(months=(MonthTotal(month=DEC, confirmed=10, held=0),))
    # checkpoint 90 and allocations 90 (40 used + 50 unreleased)
    assert _correction(DEC, 10, 90, "WITNESS_CHECKPOINT") in d.ledger_corrections


def test_each_correction_is_the_floor_handed_out() -> None:
    d = _decide(ledger=Ledger(3), months=())
    for c in d.ledger_corrections:
        assert d.usage_floor[c.month] == c.corrected
        assert c.restored == 0


def test_a_blocked_restore_hands_out_no_correction() -> None:
    d = _decide(
        ledger=Ledger(10),
        months=(),
        policy_store=PolicyHead(version_seq=1, policy_version="p-1", policy_hash=h(7)),
    )
    assert d.blocked == ("POLICY_FORKED",)
    assert d.ledger_corrections == ()
    assert d.report() == ()
    assert d.correction_record()["corrections"] == []
    assert d.correction_record()["ledger_rolled_back"] is False


# ================================================================== 2. G08c: the live_smoke path


SCAN_KEY = b"s" * 32
AUDIT_KEY = b"a" * 32
RECORD_KEYS = frozenset({"run_id", "event", "count"})
IN_SHAPE = json.dumps({"run_id": "run-1", "event": "done", "count": 3}).encode()
OUT_OF_SHAPE = b"The weather today is sunny with light wind and a high of 18 degrees."


def _limits() -> SagLimits:
    return SagLimits(
        max_bytes={t: 1 << 20 for t in Target},
        max_retention_days={t: 30 for t in Target},
        record_keys=RECORD_KEYS,
        max_record_bytes=512,
    )


def _scanner() -> CredentialScanner:
    return CredentialScanner(scan_key=SCAN_KEY, fingerprints=frozenset(), canaries=())


class _Audit:
    def __init__(self) -> None:
        self.facts: list[SagAuditFacts] = []

    def record(self, facts: SagAuditFacts) -> None:
        self.facts.append(facts)


def _record(target: Target, data: bytes, profile: Profile = Profile.LIVE_SMOKE) -> StoreRequest:
    return StoreRequest(
        target=target,
        form=Form.RECORD,
        data=data,
        labels=frozenset({Label.PUBLIC}),
        encryption_key_id="kms-1",
        lineage_ref="lineage-1",
        retention_days=1,
        profile=profile,
        # G13: a request record carries its head in every form; a clean one goes with it
        head=b"POST /v1/messages\n" if target is Target.REQUEST_RECORD else b"",
    )


def _admit(req: StoreRequest, audit: _Audit) -> SagAuditFacts:
    return admit(req, scanner=_scanner(), limits=_limits(), audit_key=AUDIT_KEY, audit=audit)


@pytest.mark.parametrize("target", list(Target), ids=[t.value for t in Target])
def test_live_smoke_refuses_a_record_out_of_the_shape_for_every_target(target: Target) -> None:
    audit = _Audit()
    with pytest.raises(SagRefusedError) as exc:
        _admit(_record(target, OUT_OF_SHAPE), audit)
    assert exc.value.facts is not None
    assert exc.value.facts.reasons[-1] == "LIVE_SMOKE_BODY"
    assert [f.reasons[-1] for f in audit.facts] == ["LIVE_SMOKE_BODY"]


@pytest.mark.parametrize("target", list(Target), ids=[t.value for t in Target])
def test_live_smoke_admits_a_record_in_the_shape_for_every_target(target: Target) -> None:
    audit = _Audit()
    facts = _admit(_record(target, IN_SHAPE), audit)
    assert facts.allowed
    assert audit.facts == [facts]


def test_outside_live_smoke_the_same_text_as_a_record_is_admitted() -> None:
    for target in Target:
        assert _admit(_record(target, OUT_OF_SHAPE, Profile.STANDARD), _Audit()).allowed


@pytest.mark.parametrize("shape", [True, False])
def test_the_shape_check_is_asked_once_per_live_smoke_record_and_decides(
    monkeypatch: pytest.MonkeyPatch, shape: bool
) -> None:
    asked: list[bytes] = []

    def in_record_shape(data: bytes, limits: SagLimits) -> bool:
        asked.append(data)
        return shape

    monkeypatch.setattr(sag, "_in_record_shape", in_record_shape)
    for target in Target:
        for data in (IN_SHAPE, OUT_OF_SHAPE):
            audit = _Audit()
            if shape:
                assert _admit(_record(target, data), audit).allowed
            else:
                with pytest.raises(SagRefusedError):
                    _admit(_record(target, data), audit)
                assert audit.facts[0].reasons[-1] == "LIVE_SMOKE_BODY"
    assert len(asked) == 2 * len(Target)
