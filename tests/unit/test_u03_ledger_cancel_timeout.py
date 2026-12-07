"""U03: the cost ledger's transitions on a cancel and a timeout (D 10.2; Q04
chapter 3): no cost counted twice and none lost, before the permit, after its
consumption, and after the dispatch. No implementation was needed (these pass
on the frozen tree too); they name the cases D 16.1 asks for.

Synthetic only (XTU, the synthetic gate, the test price table).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.runtime import recovery as rc
from agent_core.runtime.execution_gate import SyntheticResult
from agent_core.types.cost import BudgetScopeType, ReservationState
from agent_core.types.errors import AgentCoreError, CounterCapExceededError
from agent_core.types.ledger import SetRunWindow
from agent_core.types.model import CostStatus, Usage
from agent_core.types.records import AttemptState, RunStatus
from agent_core.types.values import Budget, Currency
from support import ledger_world as lw

RS = ReservationState
A = AttemptState


def _caps(st: lw.Setup, step: Any) -> Any:
    scopes = lw.scopes_of(st.sm, step)
    lw.caps(st, scopes, micro=100_000)
    return scopes


def _totals(st: lw.Setup, scopes: Any) -> tuple[int, int]:
    usage = st.journal.scope_usage(BudgetScopeType.RUN, str(scopes.run_id))
    return usage.hold_micro, usage.spent_micro


def _states(st: lw.Setup, attempt: Any) -> list[RS | None]:
    return [e.state for e in st.journal.ledger_entries(lw.rsv(attempt)) if e.kind == "STATE"]


def _cancel(st: lw.Setup, attempt: Any) -> None:
    run = st.sm.state.runs[st.sm.state.steps[attempt.step_id].run_id]
    st.sm.set_run_status(run, RunStatus.CANCELLING)


def test_a_cancel_before_the_permit_releases_once(tmp_path: Path) -> None:
    st = lw.setup(tmp_path)
    try:
        step = lw.step_in(st)
        scopes = _caps(st, step)
        attempt = lw.reserve(st, lw.fixed_attempt(st, step, scopes), 1_000)
        assert _totals(st, scopes) == (1_000, 0)
        _cancel(st, attempt)
        lw.abort(st, st.sm.state.attempts[attempt.attempt_id], release=True)
        assert _totals(st, scopes) == (0, 0)  # nothing lost, nothing kept
        assert _states(st, attempt).count(RS.RELEASED) == 1
        with pytest.raises(AgentCoreError):
            lw.abort(st, st.sm.state.attempts[attempt.attempt_id], release=True)
        assert _states(st, attempt).count(RS.RELEASED) == 1
    finally:
        st.close()


def test_a_cancel_after_the_permit_is_consumed_releases_once_with_the_gates_report(
    tmp_path: Path,
) -> None:
    st = lw.setup(tmp_path)
    try:
        step = lw.step_in(st)
        scopes = _caps(st, step)
        attempt = lw.consume(
            st,
            lw.issue(st, lw.intent(st, lw.reserve(st, lw.fixed_attempt(st, step, scopes), 1_000))),
        )
        _cancel(st, attempt)
        gate = lw.gate(st)
        gate.abort_not_dispatched(st.sm.state.attempts[attempt.attempt_id])
        assert _totals(st, scopes) == (0, 0)
        assert st.journal.reservation(lw.rsv(attempt)).state is RS.RELEASED  # type: ignore[union-attr]
        with pytest.raises(AgentCoreError):
            gate.abort_not_dispatched(st.sm.state.attempts[attempt.attempt_id])
        assert _states(st, attempt).count(RS.RELEASED) == 1
    finally:
        st.close()


def _final_tool_usage() -> Usage:
    usage: Usage = lw.zero_usage().model_copy(
        update={
            "cost": Budget(currency=Currency.XTU, micro_units=300),
            "cost_status": CostStatus.FINAL,
        }
    )
    return usage


def _started(st: lw.Setup) -> tuple[Any, Any]:
    step = lw.step_in(st)
    scopes = _caps(st, step)
    attempt = lw.fixed_attempt(st, step, scopes, costly=True)
    attempt = lw.consume(st, lw.issue(st, lw.intent(st, lw.reserve(st, attempt, 1_000))))
    gate = lw.gate(st)
    return gate.start(gate.claim(attempt, **lw.actual(st, attempt)))[0], scopes


def test_a_cancel_after_the_dispatch_holds_until_reconciled_and_counts_once(
    tmp_path: Path,
) -> None:
    st = lw.setup(tmp_path)
    attempt, scopes = _started(st)
    report = lw.gate(st).execution_report(
        st.sm.state.attempts[attempt.attempt_id],
        SyntheticResult(outcome="COMPLETED", usage=_final_tool_usage(), final=True),
    )
    _cancel(st, attempt)  # cancelled while the operation runs; its report is lost
    st2 = st.reopen()
    try:
        deps = rc.RecoveryDeps(
            sm=st2.sm,
            ledger=st2.journal,
            owner=st2.owner,
            clock=st2.clock,
            report_key=st2.keys.permit,
            journal=st2.journal,
        )
        deadlines = rc.RecoveryDeadlines(recovering_ms=60_000, cancelling_ms=60_000)
        rc.recover(
            deps, deadlines=deadlines, run_ids=[r.run_id for r in st2.sm.state.runs.values()]
        )
        assert st2.sm.state.attempts[attempt.attempt_id].state is A.OUTCOME_UNKNOWN
        assert _totals(st2, scopes) == (1_000, 0)  # the whole hold kept: nothing lost
        rc.reconcile(deps, attempt.attempt_id, rc.ExecutionEvidence(report=report))
        assert _totals(st2, scopes) == (0, 300)
        again = rc.reconcile(deps, attempt.attempt_id, rc.ExecutionEvidence(report=report))
        assert again.outcome is rc.Reconciled.ALREADY_SETTLED
        assert _totals(st2, scopes) == (0, 300)  # counted once
        kinds = [e.kind for e in st2.journal.ledger_entries(lw.rsv(attempt))]
        assert kinds.count("RECONCILIATION") == 1
    finally:
        st2.close()


def test_a_timeout_before_the_dispatch_refuses_the_start_and_releases_once(
    tmp_path: Path,
) -> None:
    st = lw.setup(tmp_path)
    try:
        step = lw.step_in(st)
        scopes = _caps(st, step)
        attempt = lw.reserve(st, lw.fixed_attempt(st, step, scopes), 1_000)
        st.owner(SetRunWindow(op="set_run_window", run_id=scopes.run_id, max_elapsed_ms=1))
        st.clock.now += 2  # the Run's time is over
        with pytest.raises(AgentCoreError):
            lw.consume(st, lw.issue(st, lw.intent(st, attempt)))
        current = st.sm.state.attempts[attempt.attempt_id]
        lw.abort(st, current, release=True)
        assert _totals(st, scopes) == (0, 0)
        assert _states(st, attempt).count(RS.RELEASED) == 1
        nxt = lw.next_attempt(st, step, current, micro=100_000)  # (its caps reset the window)
        st.owner(SetRunWindow(op="set_run_window", run_id=scopes.run_id, max_elapsed_ms=1))
        with pytest.raises(CounterCapExceededError, match="ELAPSED"):
            lw.reserve(st, nxt, 1_000)  # and no new reservation in the timed-out Run
    finally:
        st.close()


def test_a_timeout_after_the_dispatch_counts_the_late_report_once(tmp_path: Path) -> None:
    st = lw.setup(tmp_path)
    try:
        attempt, scopes = _started(st)
        st.owner(SetRunWindow(op="set_run_window", run_id=scopes.run_id, max_elapsed_ms=1))
        st.clock.now += 2  # timed out while the operation ran
        result = SyntheticResult(outcome="COMPLETED", usage=_final_tool_usage(), final=True)
        report = lw.gate(st).execution_report(st.sm.state.attempts[attempt.attempt_id], result)
        lw.report_with(st, attempt, report)  # the late report is still the cost
        assert _totals(st, scopes) == (0, 300)
        with pytest.raises(AgentCoreError):
            lw.report_with(st, attempt, report)  # the same report again
        assert _totals(st, scopes) == (0, 300)
        assert [e.kind for e in st.journal.ledger_entries(lw.rsv(attempt))].count("USAGE") == 1
    finally:
        st.close()
