"""G09 (pre-3a): the two-step revocation on P1's side.

docs/reviews/G09_REVOCATION_WITNESS_RESTORE.md 2.2. E 3.3 (RECORDED -> ENFORCED, no new
Permit or Receipt in the scope until ENFORCED), E 30.1 and E.Z29 (ENFORCED only on an
ack, a confirmed process stop or a confirmed egress block; a Lease expiry alone is not
enough), E 3.2 (attempts started before the ack go to reconciliation). The PEP's side
is G06's ``SendGate``; its ``Ack`` is fed in here as it is.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from agent_core.safety.revocation import (
    ALL,
    Evidence,
    EvidenceKind,
    RevocationBook,
    RevocationCause,
    RevocationRefusedError,
    RevocationState,
)
from agent_core.types.values import MAX_INT64
from agent_core_egress.gate import Receipt, SendGate
from pre3a_support.egress_fakes import FakeClock, FakePepInstances, FakeTransport
from pre3a_support.gate_requests import KEY, SEALED, registry

C = RevocationCause
K = EvidenceKind
RECORDED = RevocationState.RECORDED
ENFORCED = RevocationState.ENFORCED


def _ack(pep: str, gen: int, **kw: Any) -> Evidence:
    return Evidence(kind=K.ACK, pep_instance_id=pep, revocation_gen=gen, **kw)


def _ev(kind: EvidenceKind, pep: str, gen: int) -> Evidence:
    return Evidence(kind=kind, pep_instance_id=pep, revocation_gen=gen)


def _refused(reason: str) -> Any:
    return pytest.raises(RevocationRefusedError, match=rf"^{reason}$")


def _book(gen: int = 0) -> RevocationBook:
    book = RevocationBook(revocation_gen=gen)
    assert book.register_pep("egress", "pep-e1") == gen
    assert book.register_pep("broker", "pep-b1") == gen
    return book


# ------------------------------------------------------------------ the two steps


def test_recorded_until_every_pep_confirms_then_enforced() -> None:
    book = _book(4)
    rec = book.record(C.PERMISSION_REVOKED, {"tool:fs_write"})
    assert rec.revocation_gen == 5
    assert book.revocation_gen == 5
    assert rec.waits_for == frozenset({"pep-e1", "pep-b1"})
    assert book.state(5) is RECORDED
    with _refused("REVOCATION_NOT_ENFORCED"):
        book.check_issue("tool:fs_write")
    first = book.confirm(_ack("pep-e1", 5))
    assert (first.counted, first.reason, first.enforced) == (True, None, ())
    assert book.state(5) is RECORDED
    assert book.pending(5) == frozenset({"pep-b1"})
    with _refused("REVOCATION_NOT_ENFORCED"):
        book.check_issue("tool:fs_write")
    second = book.confirm(_ack("pep-b1", 5))
    assert (second.counted, second.enforced) == (True, (5,))
    assert book.state(5) is ENFORCED
    assert book.pending(5) == frozenset()
    assert book.check_issue("tool:fs_write") == 5


def test_a_lease_expiry_is_not_evidence() -> None:
    """E.Z29: there is no evidence kind for a Lease expiry, and nothing but evidence
    moves a revocation to ENFORCED (the book reads no clock)."""
    assert {k.value for k in EvidenceKind} == {"ACK", "PROCESS_STOPPED", "EGRESS_BLOCKED"}
    with pytest.raises(ValidationError):
        Evidence(kind="LEASE_EXPIRED", pep_instance_id="pep-e1", revocation_gen=1)  # type: ignore[arg-type]
    book = _book()
    book.record(C.STOPPED, {ALL})
    gate_clock = FakeClock()
    gate = SendGate(
        pep_instance_id="pep-e1",
        revocation_gen=0,
        clock=gate_clock,
        transport=FakeTransport(),
        margin=0.5,
        instances=FakePepInstances(),
        registry=registry(),
        key=KEY,
    )
    gate.grant_lease(3.0)
    gate_clock.advance(3600.0)  # the PEP's Lease ran out long ago; no ack came
    assert book.state(1) is RECORDED
    with _refused("REVOCATION_NOT_ENFORCED"):
        book.check_issue("anything")


@pytest.mark.parametrize("kind", [K.ACK, K.PROCESS_STOPPED, K.EGRESS_BLOCKED])
def test_each_evidence_kind_counts(kind: EvidenceKind) -> None:
    book = _book()
    book.record(C.DELETION_REQUESTED, {"memory:m1"})
    book.confirm(_ack("pep-b1", 1))
    result = book.confirm(_ev(kind, "pep-e1", 1))
    assert (result.counted, result.enforced) == (True, (1,))
    assert book.state(1) is ENFORCED


def test_an_old_ack_does_not_enforce_a_newer_revocation() -> None:
    book = _book()
    book.record(C.APPROVAL_WITHDRAWN, {ALL})
    book.record(C.SPEND_APPROVAL_WITHDRAWN, {ALL})
    book.confirm(_ack("pep-e1", 2))
    book.confirm(_ack("pep-b1", 1))
    assert (book.state(1), book.state(2)) == (ENFORCED, RECORDED)
    assert book.pending(2) == frozenset({"pep-b1"})
    # an older ack after a newer one does not lower what pep-e1 confirmed
    book.confirm(_ack("pep-e1", 1))
    result = book.confirm(_ack("pep-b1", 2))
    assert result.enforced == (2,)
    assert book.state(2) is ENFORCED


def test_one_newer_ack_enforces_every_older_revocation_it_covers() -> None:
    book = _book()
    for cause in (C.PERMISSION_REVOKED, C.BUDGET_CAP_LOWERED, C.STOPPED):
        book.record(cause, {ALL})
    book.confirm(_ack("pep-b1", 3))
    result = book.confirm(_ack("pep-e1", 3))
    assert result.enforced == (1, 2, 3)
    assert book.check_issue("x") == 3


def test_the_ack_generation_must_reach_the_record() -> None:
    book = _book(9)
    book.record(C.PERMISSION_REVOKED, {ALL})
    book.confirm(_ack("pep-e1", 9))
    book.confirm(_ack("pep-b1", 9))
    assert book.state(10) is RECORDED
    book.confirm(_ack("pep-e1", 10))
    assert book.state(10) is RECORDED
    assert book.confirm(_ack("pep-b1", 10)).enforced == (10,)


def test_evidence_from_the_future_or_from_unknown_peps_is_refused() -> None:
    book = _book()
    book.record(C.PERMISSION_REVOKED, {ALL})
    with _refused("FUTURE_GENERATION"):
        book.confirm(_ack("pep-e1", 2))
    with _refused("UNKNOWN_PEP"):
        book.confirm(_ack("pep-zz", 1))
    assert book.pending(1) == frozenset({"pep-e1", "pep-b1"})


def test_an_ack_with_a_connection_left_open_does_not_count() -> None:
    book = _book()
    book.record(C.STOPPED, {ALL})
    book.confirm(_ack("pep-b1", 1))
    result = book.confirm(
        _ack("pep-e1", 1, started_before=("att-1", "att-2"), close_failed=("att-2",))
    )
    assert (result.counted, result.reason, result.enforced) == (False, "ACK_CLOSE_FAILED", ())
    assert book.state(1) is RECORDED
    assert book.to_reconcile == ("att-1", "att-2")
    result = book.confirm(_ev(K.EGRESS_BLOCKED, "pep-e1", 1))
    assert result.enforced == (1,)


def test_started_and_unclosed_attempts_go_to_reconciliation_once_in_order() -> None:
    book = _book()
    book.record(C.PERMISSION_REVOKED, {ALL})
    book.confirm(_ack("pep-e1", 1, started_before=("att-3", "att-1")))
    book.confirm(_ack("pep-b1", 1, close_failed=("att-9",)))
    book.confirm(_ack("pep-e1", 1, started_before=("att-1", "att-4")))
    assert book.to_reconcile == ("att-3", "att-1", "att-9", "att-4")


def test_only_an_ack_lists_attempts() -> None:
    for kind in (K.PROCESS_STOPPED, K.EGRESS_BLOCKED):
        with pytest.raises(ValidationError):
            Evidence(kind=kind, pep_instance_id="p", revocation_gen=1, started_before=("a",))
        with pytest.raises(ValidationError):
            Evidence(kind=kind, pep_instance_id="p", revocation_gen=1, close_failed=("a",))


# ------------------------------------------------------------------ PEP instances


def test_a_stopped_process_is_never_waited_for_again() -> None:
    book = _book()
    book.record(C.PERMISSION_REVOKED, {ALL})
    result = book.confirm(_ev(K.PROCESS_STOPPED, "pep-e1", 0))  # any generation: it is gone
    assert result.counted
    assert book.pending(1) == frozenset({"pep-b1"})
    rec = book.record(C.PERMISSION_REVOKED, {ALL})
    assert rec.waits_for == frozenset({"pep-b1"})
    with _refused("UNKNOWN_PEP"):
        book.confirm(_ack("pep-e1", 2))
    assert book.confirm(_ack("pep-b1", 2)).enforced == (1, 2)


def test_an_instance_id_is_registered_once() -> None:
    book = _book()
    book.confirm(_ev(K.PROCESS_STOPPED, "pep-e1", 0))
    with _refused("PEP_INSTANCE_REUSED"):
        book.register_pep("egress", "pep-e1")
    with _refused("PEP_INSTANCE_REUSED"):
        book.register_pep("other", "pep-b1")


def test_a_role_takes_a_new_instance_only_after_the_old_one_stopped() -> None:
    book = _book()
    with _refused("OLD_PEP_NOT_STOPPED"):
        book.register_pep("egress", "pep-e2")
    book.confirm(_ack("pep-e1", 0))  # an ack is not a stop
    with _refused("OLD_PEP_NOT_STOPPED"):
        book.register_pep("egress", "pep-e2")
    book.confirm(_ev(K.EGRESS_BLOCKED, "pep-e1", 0))  # nor is a block
    with _refused("OLD_PEP_NOT_STOPPED"):
        book.register_pep("egress", "pep-e2")
    book.confirm(_ev(K.PROCESS_STOPPED, "pep-e1", 0))
    assert book.register_pep("egress", "pep-e2") == 0


def test_a_pep_registered_after_a_record_is_not_waited_for_by_it() -> None:
    book = RevocationBook(revocation_gen=3)
    book.register_pep("egress", "pep-e1")
    book.record(C.PERMISSION_REVOKED, {ALL})
    assert book.register_pep("broker", "pep-b1") == 4
    assert book.pending(4) == frozenset({"pep-e1"})
    assert book.confirm(_ack("pep-e1", 4)).enforced == (4,)
    assert book.record(C.PERMISSION_REVOKED, {ALL}).waits_for == frozenset({"pep-e1", "pep-b1"})


def test_with_no_pep_a_record_is_enforced_at_once() -> None:
    book = RevocationBook()
    rec = book.record(C.STOPPED, {ALL})
    assert rec.waits_for == frozenset()
    assert book.state(1) is ENFORCED
    assert book.check_issue("x") == 1


# ------------------------------------------------------------------ scopes


def test_all_blocks_every_scope_and_a_named_scope_only_itself() -> None:
    book = _book()
    book.record(C.DELETION_REQUESTED, {"memory:m1", "memory:m2"})
    for scope in ("memory:m1", "memory:m2"):
        with _refused("REVOCATION_NOT_ENFORCED"):
            book.check_issue(scope)
    assert book.check_issue("memory:m3") == 1
    book.record(C.BUDGET_CAP_LOWERED, {ALL})
    with _refused("REVOCATION_NOT_ENFORCED"):
        book.check_issue("memory:m3")
    book.confirm(_ack("pep-e1", 2))
    book.confirm(_ack("pep-b1", 2))
    assert book.check_issue("memory:m1") == 2


def test_only_the_unenforced_record_blocks() -> None:
    book = RevocationBook()
    book.register_pep("egress", "pep-e1")
    book.record(C.PERMISSION_REVOKED, {"tool:a"})
    book.confirm(_ack("pep-e1", 1))
    book.record(C.PERMISSION_REVOKED, {"tool:b"})
    assert book.check_issue("tool:a") == 2
    with _refused("REVOCATION_NOT_ENFORCED"):
        book.check_issue("tool:b")


def test_scope_rules() -> None:
    book = _book()
    with _refused("BAD_SCOPE"):
        book.record(C.STOPPED, {"tool:a"})
    with _refused("BAD_SCOPE"):
        book.record(C.STOPPED, {ALL, "tool:a"})
    with _refused("BAD_SCOPE"):
        book.record(C.PERMISSION_REVOKED, set())
    with _refused("BAD_SCOPE"):
        book.record(C.PERMISSION_REVOKED, "tool:a")  # not split into letters
    with _refused("BAD_SCOPE"):
        book.record(C.PERMISSION_REVOKED, {""})
    with _refused("BAD_SCOPE"):
        book.record(C.PERMISSION_REVOKED, {"x" * 129})
    with _refused("BAD_SCOPE"):
        book.check_issue(ALL)
    with _refused("BAD_SCOPE"):
        book.check_issue("")
    assert book.revocation_gen == 0  # nothing was recorded


def test_the_generation_has_a_ceiling() -> None:
    book = RevocationBook(revocation_gen=MAX_INT64 - 1)
    assert book.record(C.STOPPED, {ALL}).revocation_gen == MAX_INT64
    with _refused("GENERATION_EXHAUSTED"):
        book.record(C.STOPPED, {ALL})
    assert book.revocation_gen == MAX_INT64
    with pytest.raises(ValueError, match=r"^BAD_GENERATION$"):
        RevocationBook(revocation_gen=-1)
    with pytest.raises(ValueError, match=r"^BAD_GENERATION$"):
        RevocationBook(revocation_gen=True)


def test_ids_and_unknown_generations() -> None:
    book = _book()
    for role, pep in (("", "p"), ("r", ""), ("r", "p" * 129)):
        with _refused("BAD_ID"):
            book.register_pep(role, pep)
    with _refused("UNKNOWN_REVOCATION"):
        book.state(1)
    with _refused("UNKNOWN_REVOCATION"):
        book.pending(0)
    for bad in ({"revocation_gen": -1}, {"pep_instance_id": ""}, {"revocation_gen": True}):
        args: dict[str, Any] = {"kind": K.ACK, "pep_instance_id": "p", "revocation_gen": 1}
        args.update(bad)
        with pytest.raises(ValidationError):
            Evidence(**args)


def test_refusals_carry_no_input() -> None:
    book = _book()
    with pytest.raises(RevocationRefusedError) as exc:
        book.confirm(_ack("pep-SECRET-ish", 0))
    assert exc.value.reason == "UNKNOWN_PEP"
    assert "SECRET" not in str(exc.value)


# ------------------------------------------------------------------ with G06's gate


def _receipt(n: int, gen: int) -> Receipt:
    return Receipt(
        request_hash=SEALED.request_hash,  # G12: the Receipt names its request
        destination_id=SEALED.request.destination_id,
        receipt_id=f"rcpt-{n}",
        permit_id=f"permit-{n}",
        attempt_id=f"att-{n}",
        pep_instance_id="pep-e1",
        revocation_gen=gen,
        expires_mono=1100.0,
        approval_expires_mono=1200.0,
    )


def test_g06_acks_drive_the_two_steps() -> None:
    book = RevocationBook(revocation_gen=7)
    gen = book.register_pep("egress", "pep-e1")
    transport = FakeTransport()
    gate = SendGate(
        pep_instance_id="pep-e1",
        revocation_gen=gen,
        clock=FakeClock(),
        transport=transport,
        margin=0.5,
        instances=FakePepInstances(),
        registry=registry(),
        key=KEY,
    )
    gate.grant_lease(3.0)
    gate.accept_receipt(_receipt(1, book.check_issue("tool:a")))
    assert gate.send("rcpt-1", SEALED).written
    gate.accept_receipt(_receipt(2, book.check_issue("tool:a")))

    rec = book.record(C.PERMISSION_REVOKED, {"tool:a"})
    ack = gate.revoke(rec.revocation_gen)
    result = book.confirm(
        Evidence(
            kind=K.ACK,
            pep_instance_id="pep-e1",
            revocation_gen=ack.revocation_gen,
            started_before=ack.started_before,
            close_failed=ack.close_failed,
        )
    )
    assert result.enforced == (8,)
    assert book.to_reconcile == ("att-1",)
    # the receipt issued before the revocation is dead at the PEP
    assert gate.send("rcpt-2", SEALED).reason == "RECEIPT_NOT_ISSUED"
    gate.accept_receipt(_receipt(3, book.check_issue("tool:a")))
    assert gate.send("rcpt-3", SEALED).written
