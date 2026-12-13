"""G22 (P138 low 1): the permit step asks the stop once more.

A call that waits at the PEP's EgressCheck has passed the entrance's door before a
revocation failed part way (the witness floor, the ledger write, the book) and stopped
the entrance. The permit step now asks the entrance's (the ledger handle's, the folder's)
stop again: the waiting call is refused and nothing of it is sent. The same holds when
the failed revocation was of another scope (P138 R6), and when another handle on the same
P1 folder stops the folder while the call waits.

Fakes and synthetic values only (pre3a_support).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.p1_folder import P1Folder, WitnessFolder
from agent_core.ports.witness import WitnessUnreachableError
from agent_core.runtime.send_entrance import WitnessWriteError
from agent_core.safety.revocation import RevocationCause
from pre3a_support.chain import DEC, DEST, LEDGER_ID, OTHER_DEST, Chain, body_of

SCOPE = f"egress:{DEST}"
OTHER_SCOPE = f"egress:{OTHER_DEST}"


def _running(chain: Chain | None = None) -> Chain:
    chain = Chain() if chain is None else chain
    chain.boot()
    chain.owner_spend_approval(("plan-1", 100), ("plan-2", 100), ("plan-3", 100))
    chain.owner_opens_envelope("envl-1", amount=300, monthly_cap=300)
    chain.start_run("plan-1", "run-1")
    return chain


def _on_folders(base: Path) -> Chain:
    def path(name: str) -> Path:
        p = base / name
        p.mkdir(parents=True)
        p.chmod(0o700)
        return p

    witness = WitnessFolder(path("w"), ledger_id=LEDGER_ID)
    folder = P1Folder(path("p1"), ledger_id=LEDGER_ID, witness=witness)
    return _running(Chain(folder=folder, witness_folder=witness))


def _sends(chain: Chain) -> int:
    return sum(len(c.received) for c in chain.p3.transport.connections)


class _DuringCheck:
    """A PEP port that runs ``action`` once while the call is at its EgressCheck (as
    another thread of P1 would): the call is held and has not reached the permit step."""

    def __init__(self, chain: Chain, action: Callable[[], object]) -> None:
        self.p3 = chain.p3
        self.action: Callable[[], object] | None = action
        self.sends = 0
        self.raised: BaseException | None = None

    @property
    def pep_instance_id(self) -> Any:
        return self.p3.pep_instance_id

    def check(self, sealed: object, **kw: Any) -> Any:
        answer = self.p3.check(sealed, **kw)
        act, self.action = self.action, None
        if act is not None:
            try:
                act()
            except Exception as exc:  # noqa: BLE001 - the failure is what is looked at
                self.raised = exc
        return answer

    def grant_lease(self, ttl: float) -> None:
        self.p3.entrance.grant_lease(ttl)

    def send(self, *args: Any, **kw: Any) -> Any:
        self.sends += 1
        return self.p3.entrance.send(*args, **kw)

    def revoke(self, new_gen: int) -> Any:
        return self.p3.revoke(new_gen)


def _call(chain: Chain, cost: int) -> Any:
    body = body_of(f"g22 call {chain._bump()}")
    return chain.call("run-1", chain.owner_approves(body, max_cost=cost), body=body)


def _witness_down(chain: Chain) -> None:
    chain.witness.append_faults.append("unreachable")


def _ledger_fails(chain: Chain) -> None:
    chain.raw_store.append_faults.append("fail")


def _book_fails(chain: Chain) -> None:
    def broken(*_a: Any, **_k: Any) -> Any:
        raise OSError("the revocation book could not write")

    chain.revocations.record = broken  # type: ignore[method-assign]


def _checkpoint_fails(chain: Chain) -> None:
    witness = chain.witness
    real = witness.append
    count = {"n": 0}

    def second_fails(record: Any) -> bool:
        count["n"] += 1
        if count["n"] == 2:  # the floor is the first append, the checkpoint the second
            raise WitnessUnreachableError("down")
        return real(record)

    witness.append = second_fails  # type: ignore[method-assign]


def _scene(chain: Chain, action: Callable[[], object]) -> tuple[Any, _DuringCheck, int, int]:
    assert chain.entrance is not None
    port = _DuringCheck(chain, action)
    chain.entrance.use_pep(port)
    usage = chain.state().month_usage(DEC)
    before = _sends(chain)
    outcome = _call(chain, cost=25)
    return outcome, port, _sends(chain) - before, usage


def _revoking(chain: Chain, fault: Callable[[Chain], None], scope: str) -> Callable[[], object]:
    def act() -> object:
        fault(chain)
        assert chain.entrance is not None
        return chain.entrance.record_revocation(RevocationCause.PERMISSION_REVOKED, (scope,))

    return act


def _scene_or_raise(chain: Chain, action: Callable[[], object]) -> tuple[Any, _DuringCheck, int]:
    assert chain.entrance is not None
    port = _DuringCheck(chain, action)
    chain.entrance.use_pep(port)
    before = _sends(chain)
    try:
        outcome: Any = _call(chain, cost=25)
    except WitnessWriteError as exc:
        outcome = exc
    return outcome, port, _sends(chain) - before


@pytest.mark.parametrize(
    ("fault", "scope", "stop"),
    [
        (_ledger_fails, SCOPE, "WRITE_FAILED"),  # P138 R3
        (_book_fails, SCOPE, "REVOCATION_NOT_RECORDED"),  # P138 R4
        (_ledger_fails, OTHER_SCOPE, "WRITE_FAILED"),  # P138 R6
        (_book_fails, OTHER_SCOPE, "REVOCATION_NOT_RECORDED"),
    ],
)
def test_a_call_waiting_at_the_check_is_not_sent_after_a_failed_revocation(
    fault: Callable[[Chain], None], scope: str, stop: str
) -> None:
    chain = _running()
    usage = chain.state().month_usage(DEC)
    outcome, port, sent = _scene_or_raise(chain, _revoking(chain, fault, scope))
    assert port.raised is not None  # the revocation failed part way
    assert chain.entrance is not None
    assert chain.entrance.stopped == stop
    assert (port.sends, sent) == (0, 0)
    assert (outcome.stage, outcome.reason) == ("STOPPED", stop)
    # its hold went back; the count did not go below what it was
    assert chain.state().month_usage(DEC) >= usage
    assert chain.state().allocation("alloc-run-1").pending_unknown == 0  # type: ignore[union-attr]
    # and a new call is refused at the door, as before
    before = _sends(chain)
    after = _call(chain, cost=5)
    assert (after.stage, _sends(chain) - before) == ("STOPPED", 0)


@pytest.mark.parametrize("scope", [SCOPE, OTHER_SCOPE])  # P138 R2 and its R6 form
def test_a_waiting_call_is_not_sent_when_the_revocations_witness_floor_failed(scope: str) -> None:
    """The witness writer stopped the entrance (``WITNESS_NOT_WRITTEN``): the call is
    refused at the permit step and its hold is given back in the ledger. G23 (P139 指1):
    the floor P1 could not append waits with P1's mark, and the checkpoint after the
    give-back adds it again first (the witness was down once), so the call ends
    ``STOPPED`` instead of raising (G22 had ``WitnessWriteError``: the witness was no
    longer at P1's mark). Nothing of it is sent, and the stop stays (G18)."""
    chain = _running()
    usage = chain.state().month_usage(DEC)
    outcome, port, sent = _scene_or_raise(chain, _revoking(chain, _witness_down, scope))
    assert port.raised is not None
    assert chain.entrance is not None
    assert chain.entrance.stopped == "WITNESS_NOT_WRITTEN"
    assert (port.sends, sent) == (0, 0)
    assert (outcome.stage, outcome.reason) == ("STOPPED", "WITNESS_NOT_WRITTEN")
    mark = chain.seen_head()
    assert mark is not None  # the floor was added again; the checkpoint followed it
    assert chain.witness.head_seq == mark.seq
    assert chain.witness.records[-2].body.kind == "GENERATION_FLOOR"
    assert chain.state().month_usage(DEC) >= usage
    assert chain.state().allocation("alloc-run-1").pending_unknown == 0  # type: ignore[union-attr]
    before = _sends(chain)
    after = _call(chain, cost=5)
    assert (after.stage, _sends(chain) - before) == ("STOPPED", 0)


def test_a_failed_checkpoint_after_the_revocation_sends_nothing() -> None:
    """P138 R5: the floor, the ledger and the book took the revocation, the checkpoint
    failed. G23 (P139 指1): the checkpoint waits with P1's mark and the give-back's
    checkpoint adds it again first (G22: the call raised ``WITNESS_NOT_AT_MARK``). The
    call ends ``STOPPED``, nothing of it is sent, and the stop stays (G18)."""
    chain = _running()
    assert chain.entrance is not None
    port = _DuringCheck(chain, _revoking(chain, _checkpoint_fails, SCOPE))
    chain.entrance.use_pep(port)
    before = _sends(chain)
    outcome = _call(chain, cost=25)
    assert outcome.stage == "STOPPED"
    assert port.raised is not None
    assert chain.entrance.stopped is not None
    assert (port.sends, _sends(chain) - before) == (0, 0)
    mark = chain.seen_head()
    assert mark is not None
    assert chain.witness.head_seq == mark.seq  # nothing is left waiting


def _witness_stays_down(chain: Chain) -> None:
    witness = chain.witness

    def down(_record: Any) -> bool:
        raise WitnessUnreachableError("down")

    witness.append = down  # type: ignore[method-assign,assignment]


@pytest.mark.parametrize("scope", [SCOPE, OTHER_SCOPE])
def test_a_waiting_call_is_not_sent_when_the_witness_stays_down(scope: str) -> None:
    """G23: the witness does not come back. The give-back's checkpoint cannot add the
    waiting floor again: the call raises the witness's error, P1's mark stays one above
    the witness head (so a restart stops as before), and nothing of it is sent."""
    chain = _running()
    assert chain.entrance is not None
    port = _DuringCheck(chain, _revoking(chain, _witness_stays_down, scope))
    chain.entrance.use_pep(port)
    before = _sends(chain)
    with pytest.raises(WitnessUnreachableError):
        _call(chain, cost=25)
    assert port.raised is not None
    assert chain.entrance.stopped == "WITNESS_NOT_WRITTEN"
    assert (port.sends, _sends(chain) - before) == (0, 0)
    mark = chain.seen_head()
    assert mark is not None
    assert mark.seq == chain.witness.head_seq + 1


def test_control_a_revocation_that_succeeds_refuses_the_waiting_call_by_its_scope() -> None:
    chain = _running()
    outcome, port, sent, _usage = _scene(chain, _revoking(chain, lambda _c: None, SCOPE))
    assert port.raised is None
    assert chain.entrance is not None
    assert chain.entrance.stopped is None
    assert (port.sends, sent) == (0, 0)
    assert (outcome.stage, outcome.reason) == ("PERMIT", "REVOCATION_NOT_ENFORCED")


def test_control_a_revocation_of_another_scope_that_succeeds_passes_the_permit_step() -> None:
    """Nothing stopped: the permit step lets the call go to the PEP (which refuses it by
    the generation it was not told yet; that is the PEP's own check)."""
    chain = _running()
    outcome, port, _sent, _usage = _scene(chain, _revoking(chain, lambda _c: None, OTHER_SCOPE))
    assert port.raised is None
    assert chain.entrance is not None
    assert chain.entrance.stopped is None
    assert port.sends == 1
    assert (outcome.stage, outcome.reason) == ("GATE", "REVOKED_GEN")


def test_a_stop_of_the_ledger_handle_while_the_call_waits_refuses_it() -> None:
    chain = _running()
    outcome, port, sent, _usage = _scene(chain, lambda: chain.ledger.stop_spending("G22_STOP"))
    assert (port.sends, sent) == (0, 0)
    assert (outcome.stage, outcome.reason) == ("STOPPED", "G22_STOP")


def test_a_stop_of_the_folder_while_the_call_waits_refuses_it(tmp_path: Path) -> None:
    chain = _on_folders(tmp_path)
    assert chain.folder is not None
    folder = chain.folder
    outcome, port, sent, _usage = _scene(chain, lambda: folder.stop_spending("G22_FOLDER"))
    assert (port.sends, sent) == (0, 0)
    assert (outcome.stage, outcome.reason) == ("STOPPED", "G22_FOLDER")
    chain.let_folders_go()


def test_a_call_refused_by_the_stop_counts_no_use_of_its_approval() -> None:
    """The stop is asked before the approval's use is counted: a stopped entrance writes
    no use for the call it refuses."""
    chain = _running()
    uses = chain.exact_uses
    outcome, port, sent, _usage = _scene(chain, lambda: chain.ledger.stop_spending("G22_STOP"))
    assert (outcome.stage, port.sends, sent) == ("STOPPED", 0, 0)
    assert chain.exact_uses == uses


def test_the_stop_is_said_before_the_scopes_revocation_as_at_the_door() -> None:
    """A revocation of the call's scope succeeded and the entrance stopped as well: the
    permit step says the stop first (the door asks it first too)."""
    chain = _running()

    def both() -> None:
        assert chain.entrance is not None
        chain.entrance.record_revocation(RevocationCause.PERMISSION_REVOKED, (SCOPE,))
        chain.ledger.stop_spending("G22_STOP")

    outcome, port, sent, _usage = _scene(chain, both)
    assert port.raised is None
    assert (port.sends, sent) == (0, 0)
    assert (outcome.stage, outcome.reason) == ("STOPPED", "G22_STOP")
