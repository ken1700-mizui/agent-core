"""G09 (pre-3a): the freshness witness port, its records and its Fake.

docs/reviews/G09_REVOCATION_WITNESS_RESTORE.md 2.3. E 21.4 and 29.1 (the record kinds),
29.3 (append only at ``seq = previous + 1`` with P1's signature; a conflict reads again;
an unknown outcome is not taken as done), E.Z28 (freshness by ``seq`` and the chain).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from pydantic import ValidationError

from agent_core.ports.witness import (
    GENESIS_HASH,
    CostCheckpointBody,
    GenerationFloorBody,
    MonthTotal,
    PolicyVersionBody,
    SpendAllocationBody,
    SpendReleaseBody,
    WitnessKind,
    WitnessPort,
    WitnessRecord,
    WitnessSignature,
    WitnessUnreachableError,
    WitnessVerifier,
    witness_hash,
    witness_message,
)
from pre3a_support.witness_fakes import FakeWitness, HmacWitnessSigner

H1 = "sha256:" + "1" * 64
POLICY = PolicyVersionBody(
    kind="POLICY_VERSION", version_seq=1, policy_version="p-1", policy_hash=H1
)


def _floor(n: int = 1) -> GenerationFloorBody:
    return GenerationFloorBody(
        kind="GENERATION_FLOOR", owner_epoch=n, access_epoch=n, revocation_gen=n, worker_gen=n
    )


def test_the_fake_is_a_witness_port() -> None:
    witness: WitnessPort = FakeWitness()
    verifier: WitnessVerifier = HmacWitnessSigner()
    assert witness.read(1) == ()
    assert verifier.verify(b"m", HmacWitnessSigner().sign(b"m"))


def test_the_record_kinds() -> None:
    assert {k.value for k in WitnessKind} == {
        "POLICY_VERSION",
        "COST_CHECKPOINT",
        "SPEND_ALLOCATION",
        "SPEND_RELEASE",
        "GENERATION_FLOOR",
    }


def test_the_signed_message_and_the_hash_are_fixed() -> None:
    message = witness_message(seq=3, prev_hash=H1, body=POLICY)
    document = {
        "v": 1,
        "seq": 3,
        "prev_hash": H1,
        "body": {
            "kind": "POLICY_VERSION",
            "version_seq": 1,
            "policy_version": "p-1",
            "policy_hash": H1,
        },
    }
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    assert message == b"agent-core/v1/witness/record\x00" + text.encode("ascii")
    signature = WitnessSignature(key_id="k1", value="a" * 64)
    record = WitnessRecord(seq=3, prev_hash=H1, body=POLICY, signature=signature)
    expected = hashlib.sha256(message + b"\x00k1\x00" + b"a" * 64).hexdigest()
    assert witness_hash(record) == "sha256:" + expected
    assert GENESIS_HASH == "sha256:" + "0" * 64


def test_seq_prev_hash_body_and_signature_each_change_the_hash() -> None:
    base = witness_message(seq=3, prev_hash=H1, body=POLICY)
    assert witness_message(seq=4, prev_hash=H1, body=POLICY) != base
    assert witness_message(seq=3, prev_hash=GENESIS_HASH, body=POLICY) != base
    assert witness_message(seq=3, prev_hash=H1, body=_floor()) != base
    sig_a = WitnessSignature(key_id="k1", value="a" * 64)
    sig_b = WitnessSignature(key_id="k1", value="b" * 64)
    sig_c = WitnessSignature(key_id="k2", value="a" * 64)
    hashes = {
        witness_hash(WitnessRecord(seq=3, prev_hash=H1, body=POLICY, signature=s))
        for s in (sig_a, sig_b, sig_c)
    }
    assert len(hashes) == 3


def _record(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "seq": 1,
        "prev_hash": GENESIS_HASH,
        "body": {
            "kind": "POLICY_VERSION",
            "version_seq": 1,
            "policy_version": "p",
            "policy_hash": H1,
        },
        "signature": {"key_id": "k", "value": "0" * 64},
    }
    base.update(kw)
    return base


@pytest.mark.parametrize(
    "bad",
    [
        {"seq": 0},
        {"seq": True},
        {"prev_hash": "sha256:" + "0" * 63},
        {"prev_hash": "md5:" + "0" * 64},
        {"extra": 1},
        {"signature": {"key_id": "k", "value": "0" * 63}},
        {"signature": {"key_id": "", "value": "0" * 64}},
        {"body": {"kind": "LEASE", "version_seq": 1}},
        {
            "body": {
                "kind": "POLICY_VERSION",
                "version_seq": 0,
                "policy_version": "p",
                "policy_hash": H1,
            }
        },
        {
            "body": {
                "kind": "POLICY_VERSION",
                "version_seq": 1,
                "policy_version": "p",
                "policy_hash": H1,
                "x": 1,
            }
        },
        {
            "body": {
                "kind": "SPEND_ALLOCATION",
                "allocation_id": "a",
                "run_id": "r",
                "month": "2026-13",
                "amount_max": 1,
            }
        },
        {
            "body": {
                "kind": "SPEND_ALLOCATION",
                "allocation_id": "a",
                "run_id": "r",
                "month": "2026-12",
                "amount_max": 0,
            }
        },
        {"body": {"kind": "SPEND_RELEASE", "allocation_id": "a", "amount_used": -1}},
        {"body": {"kind": "COST_CHECKPOINT", "ledger_seq": 0, "ledger_hash": H1, "months": []}},
        {
            "body": {
                "kind": "COST_CHECKPOINT",
                "ledger_seq": 1,
                "ledger_hash": H1,
                "months": [
                    {"month": "2026-12", "confirmed": 1, "held": 0},
                    {"month": "2026-12", "confirmed": 2, "held": 0},
                ],
            }
        },
        {
            "body": {
                "kind": "GENERATION_FLOOR",
                "owner_epoch": -1,
                "access_epoch": 0,
                "revocation_gen": 0,
                "worker_gen": 0,
            }
        },
    ],
)
def test_records_are_well_formed(bad: dict[str, Any]) -> None:
    WitnessRecord.model_validate(_record())
    with pytest.raises(ValidationError):
        WitnessRecord.model_validate(_record(**bad))


def test_the_good_bodies() -> None:
    CostCheckpointBody(
        kind="COST_CHECKPOINT",
        ledger_seq=5,
        ledger_hash=H1,
        months=(MonthTotal(month="2026-12", confirmed=10, held=3),),
    )
    SpendAllocationBody(
        kind="SPEND_ALLOCATION", allocation_id="a1", run_id="r1", month="2026-12", amount_max=7
    )
    SpendReleaseBody(kind="SPEND_RELEASE", allocation_id="a1", amount_used=0)
    _floor(0)


# ------------------------------------------------------------------ the Fake's contract (E 29.3)


def test_append_only_at_the_next_seq() -> None:
    witness = FakeWitness()
    witness.add(POLICY)
    assert witness.head_seq == 1
    taken = witness.seal(_floor(), seq=1, prev_hash=GENESIS_HASH)
    assert witness.append(taken) is False  # a conflict: read again
    with pytest.raises(ValueError, match=r"^WITNESS_SEQ_GAP$"):
        witness.append(witness.seal(_floor(), seq=3))
    with pytest.raises(ValueError, match=r"^WITNESS_BAD_PREV$"):
        witness.append(witness.seal(_floor(), prev_hash=H1))
    with pytest.raises(ValueError, match=r"^WITNESS_BAD_SIGNATURE$"):
        witness.append(witness.seal(_floor(), signer=HmacWitnessSigner(key=b"z" * 32)))
    assert witness.head_seq == 1
    witness.add(_floor())
    assert [r.seq for r in witness.read(1)] == [1, 2]
    assert [r.seq for r in witness.read(2)] == [2]
    assert witness.read(1)[1].prev_hash == witness_hash(witness.read(1)[0])


def test_unreachable_and_a_lost_reply() -> None:
    witness = FakeWitness()
    witness.append_faults.append("unreachable")
    with pytest.raises(WitnessUnreachableError):
        witness.append(witness.seal(POLICY))
    assert witness.head_seq == 0
    witness.append_faults.append("lost_reply")
    with pytest.raises(WitnessUnreachableError):
        witness.append(witness.seal(POLICY))
    assert witness.head_seq == 1  # stored: a read shows what the lost reply hid
    witness.reachable = False
    with pytest.raises(WitnessUnreachableError):
        witness.read(1)
    with pytest.raises(WitnessUnreachableError):
        witness.append(witness.seal(_floor()))


def test_the_unreachable_error_says_nothing_of_the_record() -> None:
    assert issubclass(WitnessUnreachableError, Exception)
    assert not issubclass(WitnessUnreachableError, ValueError)
