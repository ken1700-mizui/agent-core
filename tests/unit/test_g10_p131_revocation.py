"""G10 C-1 (pre-3a): P131 #1, the two-step revocation.

docs/reviews/G10_P131_FIXES.md. A PEP whose ack listed a connection it could not
close (``close_failed``) may still send on it. That ack is not counted (G09 6.3,
9.1); before G10 the PEP's next ack (of a later revocation, or a plain one of the
same generation) was, and made the earlier revocation ENFORCED: a new Permit was
issued with no PROCESS_STOPPED and no EGRESS_BLOCKED. The book now remembers such
a PEP instance: none of its acks counts again. Only a confirmed stop of its
process, or a confirmed egress block of the generation, makes a revocation it is
waited for ENFORCED.
"""

from __future__ import annotations

from typing import Any

import pytest

from agent_core.safety.revocation import (
    ALL,
    Evidence,
    EvidenceKind,
    RevocationBook,
    RevocationCause,
    RevocationRefusedError,
    RevocationState,
)
from agent_core_egress.gate import Receipt, SendGate
from agent_core_egress.transport import TransportFailedError
from pre3a_support.egress_fakes import FakeClock, FakePepInstances, FakeTransport
from pre3a_support.gate_requests import KEY, SEALED, registry

C = RevocationCause
K = EvidenceKind
RECORDED = RevocationState.RECORDED
ENFORCED = RevocationState.ENFORCED
PEP = "pep-e1"


def _ack(pep: str, gen: int, **kw: Any) -> Evidence:
    return Evidence(kind=K.ACK, pep_instance_id=pep, revocation_gen=gen, **kw)


def _ev(kind: EvidenceKind, pep: str, gen: int) -> Evidence:
    return Evidence(kind=kind, pep_instance_id=pep, revocation_gen=gen)


def _refused(book: RevocationBook, scope: str) -> bool:
    with pytest.raises(RevocationRefusedError) as refusal:
        book.check_issue(scope)
    return refusal.value.reason == "REVOCATION_NOT_ENFORCED"


def _book() -> RevocationBook:
    book = RevocationBook(revocation_gen=7)
    assert book.register_pep("egress", PEP) == 7
    return book


def _unclosed(book: RevocationBook, scope: str = "tool:a") -> int:
    """A revocation whose ack listed a connection the PEP could not close."""
    gen = book.record(C.PERMISSION_REVOKED, {scope}).revocation_gen
    result = book.confirm(_ack(PEP, gen, started_before=("att-1",), close_failed=("att-1",)))
    assert (result.counted, result.reason, result.enforced) == (False, "ACK_CLOSE_FAILED", ())
    assert book.state(gen) is RECORDED
    return gen


# ---------------------------------------------------------------- P131's scene, G06's real gate


def test_p131_the_next_revocations_ack_does_not_enforce_the_unclosed_one() -> None:
    """P131 #1 (its probe A5): G06's ``SendGate`` is the PEP; the transport cannot
    close a connection in flight. The ack of the next revocation lists nothing."""
    book = _book()
    transport = FakeTransport()
    gate = SendGate(
        pep_instance_id=PEP,
        revocation_gen=7,
        clock=FakeClock(),
        transport=transport,
        margin=0.5,
        instances=FakePepInstances(),
        registry=registry(),
        key=KEY,
    )
    gate.grant_lease(3.0)
    transport.write_scripts.append([2])
    gate.accept_receipt(
        Receipt(
            request_hash=SEALED.request_hash,  # G12: the Receipt names its request
            destination_id=SEALED.request.destination_id,
            receipt_id="rcpt-1",
            permit_id="permit-1",
            attempt_id="att-1",
            pep_instance_id=PEP,
            revocation_gen=book.check_issue("tool:a"),
            expires_mono=1100.0,
            approval_expires_mono=1200.0,
        )
    )
    gate.begin("rcpt-1", SEALED).step()

    def broken_close(_conn: Any) -> None:
        raise TransportFailedError("FAKE_CLOSE_FAILURE")

    transport.on_close = broken_close

    def confirm(ack: Any) -> Any:
        return book.confirm(
            _ack(
                PEP,
                ack.revocation_gen,
                started_before=ack.started_before,
                close_failed=ack.close_failed,
            )
        )

    first = book.record(C.PERMISSION_REVOKED, {"tool:a"})
    ack1 = gate.revoke(first.revocation_gen)
    assert len(ack1.close_failed) == 1
    assert confirm(ack1).counted is False
    assert transport.connections[0].closed is False  # the connection may still send
    second = book.record(C.APPROVAL_WITHDRAWN, {"tool:b"})
    ack2 = gate.revoke(second.revocation_gen)
    assert ack2.close_failed == ()  # the gate no longer lists the connection
    result = confirm(ack2)
    assert (result.counted, result.reason, result.enforced) == (False, "ACK_CLOSE_FAILED", ())
    assert book.state(first.revocation_gen) is RECORDED
    assert book.state(second.revocation_gen) is RECORDED
    assert _refused(book, "tool:a")  # no new Permit: nothing stopped, nothing blocked
    assert _refused(book, "tool:b")
    assert book.to_reconcile == ("att-1",)
    done = book.confirm(_ev(K.EGRESS_BLOCKED, PEP, second.revocation_gen))
    assert done.enforced == (first.revocation_gen, second.revocation_gen)
    assert book.check_issue("tool:a") == second.revocation_gen


# ---------------------------------------------------------------- the book alone


def test_a_later_generations_plain_ack_does_not_count_after_a_close_failure() -> None:
    book = _book()
    first = _unclosed(book)
    second = book.record(C.APPROVAL_WITHDRAWN, {"tool:b"}).revocation_gen
    result = book.confirm(_ack(PEP, second))
    assert (result.counted, result.reason, result.enforced) == (False, "ACK_CLOSE_FAILED", ())
    assert (book.state(first), book.state(second)) == (RECORDED, RECORDED)
    assert book.pending(first) == book.pending(second) == frozenset({PEP})
    assert _refused(book, "tool:a")
    assert _refused(book, "tool:b")


def test_the_same_generations_second_plain_ack_does_not_count() -> None:
    """P131's A4: the first ack not counted, the second one of the same generation was."""
    book = _book()
    gen = _unclosed(book)
    for _ in range(3):
        result = book.confirm(_ack(PEP, gen))
        assert (result.counted, result.reason, result.enforced) == (False, "ACK_CLOSE_FAILED", ())
    assert book.state(gen) is RECORDED
    assert _refused(book, "tool:a")


def test_an_uncounted_acks_attempts_still_go_to_reconciliation() -> None:
    book = _book()
    _unclosed(book)
    second = book.record(C.STOPPED, {ALL}).revocation_gen
    book.confirm(_ack(PEP, second, started_before=("att-2", "att-3")))
    assert book.to_reconcile == ("att-1", "att-2", "att-3")
    assert _refused(book, "tool:z")


def test_an_egress_block_enforces_up_to_its_generation_only() -> None:
    """(c): the firewall rule is in effect for that generation. A later revocation
    waits again: the PEP's own acks stay uncounted while its process runs."""
    book = _book()
    first = _unclosed(book)
    assert book.confirm(_ev(K.EGRESS_BLOCKED, PEP, first)).enforced == (first,)
    assert book.check_issue("tool:a") == first
    second = book.record(C.APPROVAL_WITHDRAWN, {"tool:b"}).revocation_gen
    result = book.confirm(_ack(PEP, second))
    assert (result.counted, result.reason, result.enforced) == (False, "ACK_CLOSE_FAILED", ())
    assert book.state(second) is RECORDED
    assert _refused(book, "tool:b")
    assert book.confirm(_ev(K.EGRESS_BLOCKED, PEP, first)).enforced == ()  # an older block
    assert book.state(second) is RECORDED
    assert book.confirm(_ev(K.EGRESS_BLOCKED, PEP, second)).enforced == (second,)
    assert book.check_issue("tool:b") == second


def test_a_process_stop_enforces_and_the_next_instance_starts_clean() -> None:
    """(b): the PEP is gone. The mark is the instance's, not the role's."""
    book = _book()
    first = _unclosed(book)
    second = book.record(C.APPROVAL_WITHDRAWN, {"tool:b"}).revocation_gen
    assert book.confirm(_ack(PEP, second)).counted is False
    stopped = book.confirm(_ev(K.PROCESS_STOPPED, PEP, 0))
    assert (stopped.counted, stopped.enforced) == (True, (first, second))
    book.register_pep("egress", "pep-e2")
    third = book.record(C.DELETION_REQUESTED, {"tool:a"}).revocation_gen
    result = book.confirm(_ack("pep-e2", third))
    assert (result.counted, result.enforced) == (True, (third,))


def test_another_peps_acks_are_counted_as_before() -> None:
    book = _book()
    book.register_pep("shell", "pep-s1")
    gen = book.record(C.PERMISSION_REVOKED, {"tool:a"}).revocation_gen
    assert book.confirm(_ack(PEP, gen, close_failed=("att-1",))).counted is False
    other = book.confirm(_ack("pep-s1", gen))
    assert (other.counted, other.enforced) == (True, ())  # counted; the record waits for pep-e1
    assert book.pending(gen) == frozenset({PEP})
    assert book.confirm(_ack(PEP, gen)).counted is False
    assert book.state(gen) is RECORDED
    assert book.confirm(_ev(K.EGRESS_BLOCKED, PEP, gen)).enforced == (gen,)


def test_what_was_enforced_before_the_close_failure_stays_enforced() -> None:
    book = _book()
    first = book.record(C.PERMISSION_REVOKED, {"tool:a"}).revocation_gen
    assert book.confirm(_ack(PEP, first)).enforced == (first,)
    second = _unclosed(book, "tool:b")
    assert (book.state(first), book.state(second)) == (ENFORCED, RECORDED)
    assert book.check_issue("tool:a") == second
    assert _refused(book, "tool:b")


def test_a_pep_that_closed_everything_is_counted_as_before() -> None:
    """The control: with no close failure a newer ack still covers older revocations."""
    book = _book()
    first = book.record(C.PERMISSION_REVOKED, {"tool:a"}).revocation_gen
    second = book.record(C.APPROVAL_WITHDRAWN, {"tool:b"}).revocation_gen
    result = book.confirm(_ack(PEP, second, started_before=("att-1",)))
    assert (result.counted, result.reason, result.enforced) == (True, None, (first, second))


def test_evidence_made_without_validation_is_not_counted_for_such_a_pep() -> None:
    """P131 #6 (INFO), only where it meets #1: evidence built around the model's
    validation with a kind that does not exist is no stop and no block."""
    book = _book()
    gen = _unclosed(book)
    forged = Evidence.model_construct(
        kind="LEASE_EXPIRED",  # type: ignore[arg-type]
        pep_instance_id=PEP,
        revocation_gen=gen,
        started_before=(),
        close_failed=(),
    )
    assert book.confirm(forged).counted is False
    assert book.state(gen) is RECORDED


@pytest.mark.parametrize("extra", [0, 1, 5])
def test_no_permit_until_a_stop_or_a_block_whatever_the_acks(extra: int) -> None:
    """Every order of plain acks after one close failure: nothing is ENFORCED."""
    book = _book()
    gens = [_unclosed(book)]
    for i in range(extra):
        gens.append(book.record(C.PERMISSION_REVOKED, {f"tool:{i}"}).revocation_gen)
        for gen in gens:
            assert book.confirm(_ack(PEP, gen)).counted is False
    assert all(book.state(gen) is RECORDED for gen in gens)
    assert _refused(book, "tool:a")
    assert book.confirm(_ev(K.PROCESS_STOPPED, PEP, 0)).enforced == tuple(gens)
