"""U04 (added): the Q05 check of U01 (agent-core-evidence claude/q05-evidence
626367b, reviews/q05/Q05_REPORT.md R1-R6).

- R1: a stopped origin whose carried hold settles at exactly the carried amount
  stops the tip too (Q05 mutant Q9, re-applied to the U02 code).
- R2: two origins, the earlier hold settled above its amount, the later below:
  the tip stays stopped and its caps stay at its use (Q10, re-applied).
- R3: on the stated-bill path, a lower bound 1 micro above the reservation is
  an overrun (Q1).
- R4: one excess is recorded once: the settlement records only what exceeds
  max(reservation, the lower bound already recorded).
- R5: a closed origin stopped by an UNEXPLAINED on another reservation, its
  carried hold settled below the carried amount: the tip is stopped.
- R6 (T04-F3): in the S3 scenario the stopped experiment is not completable.

Synthetic only (XTU, the synthetic gate, the test price table).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.runtime import experiment_budget as eb
from agent_core.runtime.execution_gate import SyntheticResult
from agent_core.types.cost import BudgetScopeType
from agent_core.types.errors import BudgetBlockedError
from agent_core.types.ids import HomeId
from agent_core.types.ledger import Reconcile, Unexplained
from agent_core.types.model import CostStatus, Usage, UsageStatus
from support import builders as b
from support import experiment_world as ew
from support import ledger_world as lw

RUN = BudgetScopeType.RUN


def _stated(micro: int) -> Usage:
    return Usage(
        status=UsageStatus.UNKNOWN,
        input_tokens=None,
        output_tokens=None,
        total_tokens=None,
        cost=lw.xtu(micro),
        cost_status=CostStatus.FINAL,
        synthetic=True,
    )


def _stated_call(tmp_path: Path, *, lower: int, reserve: int = 5_000) -> tuple[lw.Setup, Any, Any]:
    st = lw.setup(tmp_path)
    step = lw.step_in(st)
    scopes = lw.scopes_of(st.sm, step)
    lw.caps(st, scopes, micro=10_000)
    a = lw.fixed_attempt(st, step, scopes, model=True)
    a = lw.consume(st, lw.issue(st, lw.intent(st, lw.reserve(st, a, reserve))))
    g = lw.gate(st)
    a, _ = g.start(g.claim(a, **lw.actual(st, a)))
    a = g.finish(a, SyntheticResult(outcome="COMPLETED", usage=_stated(lower), final=True))
    return st, scopes, a


def _overruns(st: lw.Setup, a: Any) -> list[int]:
    return [e.delta_micro for e in st.journal.ledger_entries(lw.rsv(a)) if e.kind == "OVERRUN"]


def _reconcile(st: lw.Setup, a: Any, micro: int) -> None:
    st.owner(
        Reconcile(
            op="reconcile",
            reservation_id=lw.rsv(a),
            actual=lw.xtu(micro),
            evidence_ref=b.digest("bill"),
        )
    )


# ---------------------------------------------------------------- R3


def test_r3_a_stated_bill_one_micro_above_the_reservation_is_an_overrun(tmp_path: Path) -> None:
    st, scopes, a = _stated_call(tmp_path, lower=5_001)
    try:
        view = st.journal.reservation(lw.rsv(a))
        assert view is not None
        assert view.hold_micro == 5_001
        assert _overruns(st, a) == [1]
        assert st.journal.scope_usage(RUN, str(scopes.run_id)).blocked
    finally:
        st.close()


# ---------------------------------------------------------------- R4


@pytest.mark.parametrize(
    ("actual", "overruns"),
    [(8_000, [3_000]), (8_001, [3_000, 1]), (9_000, [3_000, 1_000])],
)
def test_r4_one_excess_is_recorded_once(tmp_path: Path, actual: int, overruns: list[int]) -> None:
    st, scopes, a = _stated_call(tmp_path, lower=8_000)
    try:
        assert _overruns(st, a) == [3_000]  # at the report: lower - reservation
        _reconcile(st, a, actual)
        assert _overruns(st, a) == overruns  # at the settlement: only what is new
        usage = st.journal.scope_usage(RUN, str(scopes.run_id))
        assert (usage.hold_micro, usage.spent_micro, usage.blocked) == (0, actual, True)
    finally:
        st.close()


def test_r4_a_settlement_above_the_reservation_without_a_lower_bound_is_one_overrun(
    tmp_path: Path,
) -> None:
    st, _, a = _stated_call(tmp_path, lower=4_000)  # lower bound within the reservation
    try:
        assert _overruns(st, a) == []
        _reconcile(st, a, 6_000)
        assert _overruns(st, a) == [1_000]  # actual - reservation, as before U01
    finally:
        st.close()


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


def _assert_stopped(chain: Any, h: ew.Home, sp: Any) -> None:
    assert ew.usage(h, sp).blocked
    with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
        eb.admit_trial(chain, h.home, sp, scopes=ew.next_scopes())
    with pytest.raises(BudgetBlockedError, match="EXPERIMENT"):
        ew.trial(h, sp, reserve=1_000, cost=None)


def test_r1_a_stopped_origin_settled_exactly_at_the_carried_amount_stops_the_tip(
    tmp_path: Path,
) -> None:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)  # carried 1,000
    h2 = _switch(tmp_path, chain, h1, sp, "h2")
    ew.reconcile(h1, held, 950)
    _unexplained(h1, held, 50)  # settled 1,000: exactly the carried amount; h1 stopped
    record = eb.resolve(
        chain, h2.home, h1.home, eb.state(chain, sp.experiment_id).unresolved[0], sp
    )
    assert (record.carried_xtu, record.settled_xtu, record.delta_xtu) == (1_000, 1_000, 0)
    _assert_stopped(chain, h2, sp)
    assert "EXPERIMENT_STOPPED" in eb.check_chain(chain, _homes(h1, h2), sp).mismatches
    chain.close()


def test_r2_a_later_resolution_below_does_not_lift_an_earlier_stop(tmp_path: Path) -> None:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h0 = ew.home(tmp_path, "h0")
    eb.start(chain, h0.home, sp)
    held0 = ew.trial(h0, sp, reserve=1_000, cost=300, final=False)
    h1 = _switch(tmp_path, chain, h0, sp, "h1")
    held1 = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
    h2 = _switch(tmp_path, chain, h1, sp, "h2")  # carries h0's and h1's holds
    assert len(eb.state(chain, sp.experiment_id).unresolved) == 2
    ew.reconcile(h0, held0, 1_500)  # above the carried 1,000: the experiment stops
    ew.reconcile(h1, held1, 400)  # below
    by_origin = {str(h.origin_home_id): h for h in eb.state(chain, sp.experiment_id).unresolved}
    eb.resolve(chain, h2.home, h0.home, by_origin[str(h0.home_id)], sp)
    _assert_stopped(chain, h2, sp)
    eb.resolve(chain, h2.home, h1.home, by_origin[str(h1.home_id)], sp)  # the later one
    eb.repair(chain, h2.home, sp)
    _assert_stopped(chain, h2, sp)
    usage, work = ew.usage(h2, sp), ew.work(h2, sp)
    assert (usage.cap_micro, work.cap) == (usage.hold_micro + usage.spent_micro, work.used)
    chain.close()


def test_r5_an_unexplained_elsewhere_in_the_origin_stops_the_tip(tmp_path: Path) -> None:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    done = ew.trial(h1, sp, reserve=1_000, cost=300)  # settled, not carried
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)  # carried
    h2 = _switch(tmp_path, chain, h1, sp, "h2")
    _unexplained(h1, done, 50)  # the closed origin is stopped by another reservation
    ew.reconcile(h1, held, 400)  # the carried hold settles below its amount
    homes = _homes(h1, h2)
    # Before the resolution: sync_stops (WP2-12 condition 10) stops the tip.
    assert eb.sync_stops(chain, homes, sp) is True
    _assert_stopped(chain, h2, sp)
    eb.resolve(chain, h2.home, h1.home, eb.state(chain, sp.experiment_id).unresolved[0], sp)
    _assert_stopped(chain, h2, sp)
    chain.close()


def test_r5_without_sync_stops_the_resolution_stops_the_tip(tmp_path: Path) -> None:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    done = ew.trial(h1, sp, reserve=1_000, cost=300)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
    h2 = _switch(tmp_path, chain, h1, sp, "h2")
    _unexplained(h1, done, 50)
    ew.reconcile(h1, held, 400)
    eb.resolve(chain, h2.home, h1.home, eb.state(chain, sp.experiment_id).unresolved[0], sp)
    _assert_stopped(chain, h2, sp)
    chain.close()


def test_r6_the_s3_experiment_is_not_completable(tmp_path: Path) -> None:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
    h2 = _switch(tmp_path, chain, h1, sp, "h2")
    ew.reconcile(h1, held, 1_500)  # C02 T04 S3
    eb.resolve(chain, h2.home, h1.home, eb.state(chain, sp.experiment_id).unresolved[0], sp)
    check = eb.check_chain(chain, _homes(h1, h2), sp)
    assert check.consistent
    assert not check.completable
    assert "EXPERIMENT_STOPPED" in check.mismatches
    chain.close()
