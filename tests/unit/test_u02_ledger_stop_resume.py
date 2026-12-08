"""U02: the owner's budget stop and resume (``SetBudgetStop``), and the
experiment's stop across homes (C02 T04-F1, the rest U01 left: a, b, c) and
its end check (C02 T04-F3).

- The op is an owner op: accepted only with the owner channel's MAC, the live
  owner key and a new owner sequence number (no forged, foreign or replayed
  batch); never on the standalone path.
- A stop is a block (new reservations refused) and revokes the scope's
  outstanding permits; a resume lifts every block of the scope and is refused
  when there is none. Nothing but the owner's resume lifts a stop.
- The experiment: a stop in any home reaches the open tip (``resolve``,
  ``sync_stops``) and its successors; ``resume`` (the owner's op in every
  blocked home) restores the chain's caps; ``check_chain`` reports a stop and a
  total above the experiment cap.

Synthetic only (XTU, the synthetic gate, the test price table).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from agent_core.adapters import sqlite_ledger
from agent_core.runtime import experiment_budget as eb
from agent_core.safety.approval import OwnerApprovalChannel
from agent_core.types.cost import BudgetScopeType
from agent_core.types.errors import (
    BudgetBlockedError,
    LedgerPairingError,
    OwnerAuthorizationError,
    ReservationStateError,
)
from agent_core.types.ids import HomeId
from agent_core.types.ledger import LedgerBatch, SetBudgetCap, SetBudgetStop, Unexplained
from agent_core.types.safety import PermitState
from support import builders as b
from support import experiment_world as ew
from support import ledger_world as lw

RUN = BudgetScopeType.RUN
EXPERIMENT = BudgetScopeType.EXPERIMENT
EVIDENCE = b.digest("synthetic-investigation")


def _op(scope_id: str, *, stopped: bool, kind: BudgetScopeType = RUN) -> SetBudgetStop:
    return SetBudgetStop(
        op="set_budget_stop",
        scope_type=kind,
        scope_id=scope_id,
        stopped=stopped,
        evidence_ref=EVIDENCE,
    )


def _run_case(tmp_path: Path) -> tuple[lw.Setup, Any, Any]:
    st = lw.setup(tmp_path)
    step = lw.step_in(st)
    scopes = lw.scopes_of(st.sm, step)
    lw.caps(st, scopes, micro=10_000)
    return st, step, scopes


def _blocked(st: lw.Setup, scope_id: str, kind: BudgetScopeType = RUN) -> bool:
    return st.journal.scope_usage(kind, scope_id).blocked


def _actions(st: lw.Setup) -> list[str]:
    return [a.action for a in st.journal.audit_records()]


# ---------------------------------------------------------------- the ledger op


def test_an_owner_stop_refuses_new_reservations_and_is_audited(tmp_path: Path) -> None:
    st, step, scopes = _run_case(tmp_path)
    try:
        run = str(scopes.run_id)
        st.owner(_op(run, stopped=True))
        assert _blocked(st, run)
        assert _actions(st)[-1] == "BUDGET_STOP"
        with pytest.raises(BudgetBlockedError, match="RUN"):
            lw.reserve(st, lw.fixed_attempt(st, step, scopes), 1_000)
        st.owner(_op(run, stopped=True))  # a second stop changes nothing else
        assert _blocked(st, run)
    finally:
        st.close()


def test_an_owner_stop_revokes_the_scopes_outstanding_permits(tmp_path: Path) -> None:
    st = lw.setup(tmp_path)
    try:
        step = lw.step_in(st)
        attempt = lw.issued(st, step)
        assert attempt.permit_id is not None
        assert st.journal.permit_state(attempt.permit_id) is PermitState.ISSUED
        st.owner(_op(str(step.run_id), stopped=True))
        assert st.journal.permit_state(attempt.permit_id) is PermitState.REVOKED
    finally:
        st.close()


def test_an_owner_resume_lifts_every_block_of_the_scope(tmp_path: Path) -> None:
    st, step, scopes = _run_case(tmp_path)
    try:
        run = str(scopes.run_id)
        done = lw.reserve(st, lw.fixed_attempt(st, step, scopes), 1_000)
        st.owner(
            Unexplained(
                op="unexplained", reservation_id=lw.rsv(done), delta_micro=5, evidence_ref=EVIDENCE
            )
        )  # a reservation's block
        st.owner(_op(run, stopped=True))  # and the owner's
        st.owner(_op(run, stopped=False))
        assert not _blocked(st, run)
        assert _actions(st)[-1] == "BUDGET_RESUME"
        task = str(scopes.task_id)
        assert _blocked(st, task, BudgetScopeType.TASK)  # one scope at a time
        nxt = lw.next_attempt(st, step, done, micro=10_000)
        with pytest.raises(BudgetBlockedError, match="TASK"):
            lw.reserve(st, nxt, 1_000)
        st.owner(_op(task, stopped=False, kind=BudgetScopeType.TASK))
        lw.reserve(st, st.sm.state.attempts[nxt.attempt_id], 1_000)  # admitted again
    finally:
        st.close()


def test_a_resume_without_a_stop_is_refused(tmp_path: Path) -> None:
    st, _, scopes = _run_case(tmp_path)
    try:
        before = _actions(st)
        with pytest.raises(ReservationStateError, match="SCOPE_NOT_STOPPED"):
            st.owner(_op(str(scopes.run_id), stopped=False))
        assert _actions(st) == before
    finally:
        st.close()


def test_only_the_resume_lifts_a_stop(tmp_path: Path) -> None:
    st, step, scopes = _run_case(tmp_path)
    try:
        run = str(scopes.run_id)
        st.owner(_op(run, stopped=True))
        st.owner(SetBudgetCap(op="set_budget_cap", scope_type=RUN, scope_id=run, cap=lw.xtu(10**6)))
        st = st.reopen()  # and a restart, with the consistency check
        assert _blocked(st, run)
        with pytest.raises(BudgetBlockedError):
            lw.reserve(st, lw.fixed_attempt(st, step, scopes), 1_000)
    finally:
        st.close()


def test_a_forged_foreign_or_replayed_stop_or_resume_is_refused(tmp_path: Path) -> None:
    st, _, scopes = _run_case(tmp_path)
    try:
        run = str(scopes.run_id)
        stop = LedgerBatch(owner_seq=st.owner_seq[0] + 1, ops=(_op(run, stopped=True),))
        with pytest.raises(OwnerAuthorizationError, match="OWNER_MAC"):
            st.journal.apply_owner_ledger(stop, owner_mac="0" * 64)
        foreign = OwnerApprovalChannel(lw.new_keys().owner).sign_ledger(stop)
        with pytest.raises(OwnerAuthorizationError, match="OWNER_MAC"):
            st.journal.apply_owner_ledger(stop, owner_mac=foreign)
        assert not _blocked(st, run)
        batch, mac = st.signed(_op(run, stopped=True))
        st.journal.apply_owner_ledger(batch, owner_mac=mac)
        assert _blocked(st, run)
        resume, resume_mac = st.signed(_op(run, stopped=False))
        st.journal.apply_owner_ledger(resume, owner_mac=resume_mac)
        with pytest.raises(OwnerAuthorizationError, match="REPLAYED"):
            st.journal.apply_owner_ledger(batch, owner_mac=mac)  # the old stop, again
        assert not _blocked(st, run)
        st.owner(_op(run, stopped=True))
        with pytest.raises(OwnerAuthorizationError, match="REPLAYED"):
            st.journal.apply_owner_ledger(resume, owner_mac=resume_mac)  # the old resume
        assert _blocked(st, run)
        changed = resume.model_copy(update={"owner_seq": st.owner_seq[0] + 1})
        with pytest.raises(OwnerAuthorizationError, match="OWNER_MAC"):
            st.journal.apply_owner_ledger(changed, owner_mac=resume_mac)  # MAC of another batch
        assert _blocked(st, run)
    finally:
        st.close()


def test_the_op_is_not_accepted_on_another_path(tmp_path: Path) -> None:
    st, _, scopes = _run_case(tmp_path)
    try:
        op = _op(str(scopes.run_id), stopped=True)
        with pytest.raises(LedgerPairingError, match="NOT_STANDALONE_SET_BUDGET_STOP"):
            st.journal.apply_ledger((op,))
        with pytest.raises(LedgerPairingError):
            sqlite_ledger.check_standalone((op,))
        sqlite_ledger.check_owner_ops((op,))  # an owner op
        assert not _blocked(st, str(scopes.run_id))
    finally:
        st.close()


@pytest.mark.parametrize("value", [1, 0, "true", None])
def test_stopped_is_a_strict_bool(value: object) -> None:
    with pytest.raises(ValidationError):
        SetBudgetStop.model_validate(
            {
                "op": "set_budget_stop",
                "scope_type": "RUN",
                "scope_id": "x",
                "stopped": value,
                "evidence_ref": EVIDENCE,
            }
        )


# ---------------------------------------------------------------- the experiment


def _unexplained(h: ew.Home, attempt: Any, micro: int) -> None:
    h.st.owner(
        Unexplained(
            op="unexplained",
            reservation_id=attempt.reservation_id,
            delta_micro=micro,
            evidence_ref=b.digest("synthetic-unexplained"),
        )
    )


def _homes(*hs: ew.Home) -> dict[HomeId, Any]:
    return {h.home_id: h.home for h in hs}


def _switch(tmp_path: Path, chain: Any, h: ew.Home, sp: Any, name: str) -> ew.Home:
    nxt = ew.home(tmp_path, name, home_id=eb.close(chain, h.home, sp).successor_home_id)
    eb.open_successor(chain, nxt.home, sp, previous=h.home)
    return nxt


def _settled_then_switch(tmp_path: Path, sp: Any) -> tuple[Any, ew.Home, ew.Home, Any]:
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    done = ew.trial(h1, sp, reserve=1_000, cost=300)  # settled, nothing carried
    return chain, h1, _switch(tmp_path, chain, h1, sp, "h2"), done


def _carried(tmp_path: Path, sp: Any) -> tuple[Any, ew.Home, ew.Home, Any]:
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)  # UNKNOWN, hold 1,000
    return chain, h1, _switch(tmp_path, chain, h1, sp, "h2"), held


def _assert_stopped(chain: Any, h: ew.Home, sp: Any) -> None:
    assert ew.usage(h, sp).blocked
    with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
        eb.admit_trial(chain, h.home, sp, scopes=ew.next_scopes())
    with pytest.raises(BudgetBlockedError, match="EXPERIMENT"):
        ew.trial(h, sp, reserve=1_000, cost=None)


def test_a_closed_home_stopped_later_stops_the_tip(tmp_path: Path) -> None:  # (a)
    sp = ew.spec()
    chain, h1, h2, done = _settled_then_switch(tmp_path, sp)
    _unexplained(h1, done, 50)  # the closed home is stopped; nothing is carried from it
    assert (
        eb.admit_trial(chain, h2.home, sp, scopes=ew.next_scopes()).remaining_xtu == 9_700
    )  # not yet seen
    assert eb.sync_stops(chain, _homes(h1, h2), sp) is True
    _assert_stopped(chain, h2, sp)
    assert ew.usage(h2, sp).cap_micro == 0  # the stopped tip's caps: its use
    assert "EXPERIMENT_STOPPED" in eb.check_chain(chain, _homes(h1, h2), sp).mismatches
    chain.close()


def test_an_origin_overrun_before_resolve_stops_the_tip(tmp_path: Path) -> None:  # (c)
    sp = ew.spec()
    chain, h1, h2, held = _carried(tmp_path, sp)
    ew.reconcile(h1, held, 1_500)  # OVERRUN in the origin, not yet resolved
    assert eb.sync_stops(chain, _homes(h1, h2), sp) is True
    _assert_stopped(chain, h2, sp)
    record = eb.resolve(
        chain, h2.home, h1.home, eb.state(chain, sp.experiment_id).unresolved[0], sp
    )
    assert record.delta_xtu == -500
    assert ew.usage(h2, sp).blocked
    chain.close()


def test_a_stopped_origin_settled_below_the_hold_stops_the_tip(tmp_path: Path) -> None:  # (b)
    sp = ew.spec()
    chain, h1, h2, held = _carried(tmp_path, sp)
    ew.reconcile(h1, held, 300)
    _unexplained(h1, held, 50)
    record = eb.resolve(
        chain, h2.home, h1.home, eb.state(chain, sp.experiment_id).unresolved[0], sp
    )
    assert record.delta_xtu == 650
    _assert_stopped(chain, h2, sp)
    chain.close()


def test_a_hold_settled_above_its_amount_stops_the_tip_even_after_the_origin_resumed(
    tmp_path: Path,
) -> None:
    sp = ew.spec()
    chain, h1, h2, held = _carried(tmp_path, sp)
    ew.reconcile(h1, held, 1_500)
    # U08 (Q06-1, decision A): the closed origin's cap is its use (1,000), so 1,500
    # is above its cap and a resume alone keeps the block. The owner raises the
    # origin's cap first, then resumes (WP2-08 3.1, step 4).
    h1.home.apply_owner(
        SetBudgetCap(
            op="set_budget_cap",
            scope_type=EXPERIMENT,
            scope_id=str(sp.experiment_id),
            cap=lw.xtu(2_000),
        )
    )
    h1.home.apply_owner(_op(str(sp.experiment_id), stopped=False, kind=EXPERIMENT))
    assert not ew.usage(h1, sp).blocked  # the owner resumed the origin only
    eb.resolve(chain, h2.home, h1.home, eb.state(chain, sp.experiment_id).unresolved[0], sp)
    _assert_stopped(chain, h2, sp)  # the tip's own budget was overrun by the carried hold
    chain.close()


def test_the_tip_stops_before_the_resolution_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sp = ew.spec()
    chain, h1, h2, held = _carried(tmp_path, sp)
    ew.reconcile(h1, held, 1_500)
    hold = eb.state(chain, sp.experiment_id).unresolved[0]

    def crash(*_: Any, **__: Any) -> None:
        raise RuntimeError("crash before the record")

    with monkeypatch.context() as m:
        m.setattr(chain, "record_resolution", crash)
        with pytest.raises(RuntimeError):
            eb.resolve(chain, h2.home, h1.home, hold, sp)
    assert eb.state(chain, sp.experiment_id).resolutions == ()
    assert ew.usage(h2, sp).blocked  # already stopped
    eb.resolve(chain, h2.home, h1.home, hold, sp)  # the re-run records it
    assert len(eb.state(chain, sp.experiment_id).resolutions) == 1
    chain.close()


def test_no_stop_without_a_block(tmp_path: Path) -> None:
    sp = ew.spec()
    chain, h1, h2, held = _carried(tmp_path, sp)
    assert eb.sync_stops(chain, _homes(h1, h2), sp) is False
    ew.reconcile(h1, held, 1_000)  # in full, no overrun
    assert eb.sync_stops(chain, _homes(h1, h2), sp) is False
    eb.resolve(chain, h2.home, h1.home, eb.state(chain, sp.experiment_id).unresolved[0], sp)
    assert not ew.usage(h2, sp).blocked
    assert eb.admit_trial(chain, h2.home, sp, scopes=ew.next_scopes()).remaining_xtu == 9_000
    chain.close()


def test_sync_stops_needs_every_home(tmp_path: Path) -> None:
    sp = ew.spec()
    chain, _, h2, _ = _settled_then_switch(tmp_path, sp)
    with pytest.raises(eb.ExperimentBudgetError, match="HOME_MISSING"):
        eb.sync_stops(chain, _homes(h2), sp)
    chain.close()


def test_a_stop_reaches_every_later_home(tmp_path: Path) -> None:
    """A stop in h1 after h3 is the tip (h1 is not h3's previous home)."""
    sp = ew.spec()
    chain, h1, h2, done = _settled_then_switch(tmp_path, sp)
    h3 = _switch(tmp_path, chain, h2, sp, "h3")
    _unexplained(h1, done, 50)
    assert eb.sync_stops(chain, _homes(h1, h2, h3), sp) is True
    _assert_stopped(chain, h3, sp)
    chain.close()


def test_a_stopped_tip_has_no_successor_until_the_owner_resumes(tmp_path: Path) -> None:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    ew.trial(h1, sp, reserve=1_000, cost=300)
    h1.home.apply_owner(_op(str(sp.experiment_id), stopped=True, kind=EXPERIMENT))
    with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
        eb.close(chain, h1.home, sp)
    eb.resume(chain, _homes(h1), sp, evidence_ref=EVIDENCE)
    h2 = _switch(tmp_path, chain, h1, sp, "h2")
    assert not ew.usage(h2, sp).blocked
    assert eb.admit_trial(chain, h2.home, sp, scopes=ew.next_scopes()).remaining_xtu == 9_700
    chain.close()


def test_nothing_but_the_owners_resume_lifts_the_stop(tmp_path: Path) -> None:
    sp = ew.spec()
    chain, h1, h2, held = _carried(tmp_path, sp)
    ew.reconcile(h1, held, 1_500)
    hold = eb.state(chain, sp.experiment_id).unresolved[0]
    eb.resolve(chain, h2.home, h1.home, hold, sp)
    homes = _homes(h1, h2)
    eb.repair(chain, h2.home, sp)
    eb.resolve(chain, h2.home, h1.home, hold, sp)  # the re-run
    assert eb.sync_stops(chain, homes, sp) is True
    _assert_stopped(chain, h2, sp)
    # U08 (Q06-1, decision A): h1's cap is its use after the closing (1,000) and
    # 1,500 is above it, so the owner raises h1's cap before the resume.
    h1.home.apply_owner(
        SetBudgetCap(
            op="set_budget_cap",
            scope_type=EXPERIMENT,
            scope_id=str(sp.experiment_id),
            cap=lw.xtu(2_000),
        )
    )
    eb.resume(chain, homes, sp, evidence_ref=EVIDENCE)
    assert not ew.usage(h1, sp).blocked
    assert not ew.usage(h2, sp).blocked
    assert ew.usage(h2, sp).cap_micro == 8_500  # the chain's absolute value again
    assert eb.admit_trial(chain, h2.home, sp, scopes=ew.next_scopes()).remaining_xtu == 8_500
    assert eb.sync_stops(chain, homes, sp) is False
    eb.resolve(chain, h2.home, h1.home, hold, sp)  # a later re-run does not stop again
    assert not ew.usage(h2, sp).blocked
    check = eb.check_chain(chain, homes, sp)
    assert check.completable
    chain.close()


def test_a_resume_in_the_tip_only_is_undone_by_the_origins_stop(tmp_path: Path) -> None:
    sp = ew.spec()
    chain, h1, h2, done = _settled_then_switch(tmp_path, sp)
    _unexplained(h1, done, 50)
    homes = _homes(h1, h2)
    eb.sync_stops(chain, homes, sp)
    h2.home.apply_owner(_op(str(sp.experiment_id), stopped=False, kind=EXPERIMENT))
    assert eb.sync_stops(chain, homes, sp) is True  # h1 is still stopped
    assert ew.usage(h2, sp).blocked
    chain.close()


# ---------------------------------------------------------------- T04-F3


def test_check_chain_reports_a_stop_and_a_total_above_the_cap(tmp_path: Path) -> None:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
    ew.reconcile(h1, held, 12_000)  # recorded in full (E 4.1), above the 10,000 cap
    check = eb.check_chain(chain, _homes(h1), sp)
    assert check.consistent
    assert not check.completable
    assert {"EXPERIMENT_STOPPED", "OVER_EXPERIMENT_CAP"} <= set(check.mismatches)
    chain.close()


def test_check_chain_reports_a_stop_alone(tmp_path: Path) -> None:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    ew.trial(h1, sp, reserve=1_000, cost=300)
    h1.home.apply_owner(_op(str(sp.experiment_id), stopped=True, kind=EXPERIMENT))
    check = eb.check_chain(chain, _homes(h1), sp)
    assert check.mismatches == ("EXPERIMENT_STOPPED",)
    eb.resume(chain, _homes(h1), sp, evidence_ref=EVIDENCE)
    assert eb.check_chain(chain, _homes(h1), sp).completable
    chain.close()


def _model_trial(h: ew.Home, sp: Any, *, micro: int) -> None:
    from agent_core.runtime.execution_gate import SyntheticResult
    from agent_core.types.model import CostStatus, Usage, UsageStatus

    st = h.st
    run = lw.run_for_task(st)
    step = lw.step_in(st, run)
    scopes = lw.scopes_of(st.sm, step, experiment=sp.experiment_id)
    lw.caps(st, scopes, micro=100_000, skip_experiment=True)
    st.owner(*eb.trial_ops(sp, run.run_id))
    a = lw.fixed_attempt(st, step, scopes, model=True)
    a = lw.consume(st, lw.issue(st, lw.intent(st, lw.reserve(st, a, micro))))
    g = lw.gate(st)
    a, _ = g.start(g.claim(a, **lw.actual(st, a)))
    used = Usage(
        status=UsageStatus.FINAL,
        input_tokens=0,
        output_tokens=micro // 4,
        total_tokens=micro // 4,
        cost=None,
        cost_status=CostStatus.UNKNOWN,
        synthetic=True,
    )
    g.finish(a, SyntheticResult(outcome="COMPLETED", usage=used, final=True))


def test_a_total_at_the_cap_is_complete(tmp_path: Path) -> None:
    sp = ew.spec(cap=10_000, trial=5_000)
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    _model_trial(h1, sp, micro=5_000)
    _model_trial(h1, sp, micro=5_000)  # exactly the experiment cap
    check = eb.check_chain(chain, _homes(h1), sp)
    assert (check.settled_xtu, check.mismatches, check.completable) == (10_000, (), True)
    chain.close()
