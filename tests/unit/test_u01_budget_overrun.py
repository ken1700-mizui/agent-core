"""U01: the budget overruns of C02 (T03-F1, T04-F1, T04-F2, T08-F2), closed.

- T03-F1: a known cost lower bound above the reservation (an incomplete
  billing scheme, a partial report, or a stated bill with unknown tokens) is
  counted in every scope (the hold covers it) and stops new reservations, as
  an OVERRUN on the complete path does (E 4.1, WP-09 4.2, 4.6).
- T04-F2: the experiment counts that lower bound too (its holds, its admission
  and what a closing would carry).
- T04-F1: an experiment's stop (OVERRUN, UNEXPLAINED) survives a home switch:
  a blocked home is not closed, no successor is opened after a block in the
  closed home, and ``resolve`` stops the tip when the origin is blocked or its
  hold settled above the carried amount (U02: the owner's ``SetBudgetStop`` in
  the tip's ledger; three tests changed in U02, see U02_LEDGER_STOP_RESUME.md).
- T08-F2: the home chain's stored key columns must equal the MAC'd body, and
  ``state`` refuses two records for one key.

Synthetic only (XTU, the synthetic gate, the test price table).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.experiment_home import JournalExperimentHome
from agent_core.adapters.sqlite_home_chain import ChainIntegrityError, HomeChainStore
from agent_core.runtime import experiment_budget as eb
from agent_core.runtime.execution_gate import SyntheticResult
from agent_core.types.cost import BudgetScopeType, ReservationState
from agent_core.types.errors import BudgetBlockedError
from agent_core.types.ids import HomeId
from agent_core.types.ledger import Reconcile, Unexplained
from agent_core.types.model import CostStatus, Usage, UsageStatus
from support import builders as b
from support import experiment_world as ew
from support import ledger_world as lw

RUN, TASK, STEP = BudgetScopeType.RUN, BudgetScopeType.TASK, BudgetScopeType.STEP
USER, TENANT, PERIOD = BudgetScopeType.USER, BudgetScopeType.TENANT, BudgetScopeType.PERIOD
EXPERIMENT = BudgetScopeType.EXPERIMENT

# ---------------------------------------------------------------- reports


def _tokens(output_tokens: int, status: UsageStatus) -> Usage:
    """Known tokens, no stated cost: 4 micro XTU per output token (test table)."""
    return Usage(
        status=status,
        input_tokens=0,
        output_tokens=output_tokens,
        total_tokens=output_tokens if status is UsageStatus.FINAL else None,
        cost=None,
        cost_status=CostStatus.UNKNOWN,
        synthetic=True,
    )


def _stated(micro: int) -> Usage:
    """Unknown tokens, a final bill stated apart (a valid Usage, WP05-R01)."""
    return Usage(
        status=UsageStatus.UNKNOWN,
        input_tokens=None,
        output_tokens=None,
        total_tokens=None,
        cost=lw.xtu(micro),
        cost_status=CostStatus.FINAL,
        synthetic=True,
    )


# The three ways to the "not final / not complete" branch (C02 T03-F1 B, C, D).
VARIANTS = {
    "incomplete_billing": {"complete": False, "final": True, "stated": False},
    "partial_report": {"complete": True, "final": False, "stated": False},
    "stated_bill": {"complete": True, "final": True, "stated": True},
}


def _report(micro: int, *, final: bool, stated: bool) -> SyntheticResult:
    assert micro % 4 == 0
    if stated:
        used = _stated(micro)
    else:
        used = _tokens(micro // 4, UsageStatus.FINAL if final else UsageStatus.PARTIAL)
    return SyntheticResult(outcome="COMPLETED", usage=used, final=final)


def _model_call(
    st: lw.Setup, step: Any, scopes: Any, *, reserve: int, cost: int, final: bool, stated: bool
) -> Any:
    a = lw.fixed_attempt(st, step, scopes, model=True)
    a = lw.consume(st, lw.issue(st, lw.intent(st, lw.reserve(st, a, reserve))))
    g = lw.gate(st)
    a, _ = g.start(g.claim(a, **lw.actual(st, a)))
    return g.finish(a, _report(cost, final=final, stated=stated))


def _ledger_case(
    tmp_path: Path, variant: str, *, cost: int, reserve: int = 5_000, **levels: int
) -> tuple[lw.Setup, Any, Any, Any]:
    v = VARIANTS[variant]
    st = lw.setup(tmp_path, final_usage_is_complete=v["complete"])
    step = lw.step_in(st)
    scopes = lw.scopes_of(st.sm, step)
    lw.caps(st, scopes, micro=10_000, **levels)
    a = _model_call(
        st, step, scopes, reserve=reserve, cost=cost, final=v["final"], stated=v["stated"]
    )
    return st, step, scopes, a


def _ids(scopes: Any) -> dict[BudgetScopeType, str]:
    return {
        STEP: str(scopes.step_id),
        RUN: str(scopes.run_id),
        TASK: str(scopes.task_id),
        USER: str(scopes.user_id),
        TENANT: str(scopes.tenant_id),
        PERIOD: scopes.period_id,
    }


def _kinds(st: lw.Setup, a: Any) -> list[str]:
    return [e.kind for e in st.journal.ledger_entries(lw.rsv(a))]


def _overruns(st: lw.Setup, a: Any) -> list[int]:
    return [e.delta_micro for e in st.journal.ledger_entries(lw.rsv(a)) if e.kind == "OVERRUN"]


# ---------------------------------------------------------------- T03-F1 (ledger)


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_a_lower_bound_above_the_reservation_is_held_in_every_scope(
    tmp_path: Path, variant: str
) -> None:
    st, _, scopes, a = _ledger_case(tmp_path, variant, cost=8_000)
    try:
        view = st.journal.reservation(lw.rsv(a))
        assert view is not None
        assert view.state is ReservationState.UNKNOWN
        assert (view.reserved_micro, view.hold_micro, view.spent_lower_micro) == (
            5_000,
            8_000,
            8_000,
        )
        assert not view.spent_known
        for kind, scope_id in _ids(scopes).items():
            usage = st.journal.scope_usage(kind, scope_id)
            assert (usage.hold_micro, usage.spent_micro) == (8_000, 0), kind
        assert st.journal.held_reservations(RUN, str(scopes.run_id)) == ((str(lw.rsv(a)), 8_000),)
        assert _overruns(st, a) == [3_000]  # the reservation's own overrun, in full
        assert _kinds(st, a)[-2:] == ["OVERRUN", "USAGE"]
    finally:
        st.close()


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_a_lower_bound_above_the_reservation_stops_new_reservations(
    tmp_path: Path, variant: str
) -> None:
    st, step, scopes, a = _ledger_case(tmp_path, variant, cost=8_000)
    try:
        ids = _ids(scopes)
        for kind in (RUN, TASK, PERIOD):  # E 4.1: as on the complete path
            assert st.journal.scope_usage(kind, ids[kind]).blocked, kind
        for kind in (STEP, USER, TENANT):  # under their caps: not stopped
            assert not st.journal.scope_usage(kind, ids[kind]).blocked, kind
        nxt = lw.next_attempt(st, step, a, micro=10_000)
        with pytest.raises(BudgetBlockedError):
            lw.reserve(st, nxt, 5_000)
        st.owner(
            Reconcile(
                op="reconcile",
                reservation_id=lw.rsv(a),
                actual=lw.xtu(8_000),
                evidence_ref=b.digest("bill"),
            )
        )
        run = st.journal.scope_usage(RUN, ids[RUN])
        assert (run.hold_micro, run.spent_micro) == (0, 8_000)  # never 13,000
        view = st.journal.reservation(lw.rsv(a))
        assert view is not None
        assert (view.hold_micro, view.spent_micro) == (0, 8_000)
    finally:
        st.close()


@pytest.mark.parametrize("variant", sorted(VARIANTS))
@pytest.mark.parametrize("cost", [4_000, 5_000])
def test_a_lower_bound_up_to_the_reservation_keeps_the_hold_and_no_stop(
    tmp_path: Path, variant: str, cost: int
) -> None:
    st, step, scopes, a = _ledger_case(tmp_path, variant, cost=cost)
    try:
        view = st.journal.reservation(lw.rsv(a))
        assert view is not None
        assert (view.hold_micro, view.spent_lower_micro) == (5_000, cost)
        assert _overruns(st, a) == []
        assert not st.journal.scope_usage(RUN, str(scopes.run_id)).blocked
        nxt = lw.next_attempt(st, step, a, micro=10_000)
        lw.reserve(st, nxt, 5_000)  # 5,000 held + 5,000 fits the 10,000 caps
    finally:
        st.close()


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_a_lower_bound_just_above_the_reservation_is_an_overrun(
    tmp_path: Path, variant: str
) -> None:
    st, _, scopes, a = _ledger_case(tmp_path, variant, cost=5_004)
    try:
        view = st.journal.reservation(lw.rsv(a))
        assert view is not None
        assert view.hold_micro == 5_004
        assert _overruns(st, a) == [4]
        assert st.journal.scope_usage(RUN, str(scopes.run_id)).blocked
    finally:
        st.close()


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_a_lower_bound_above_a_scope_cap_stops_that_scope(tmp_path: Path, variant: str) -> None:
    # The tenant's cap (6,000) admits the 5,000 reservation; the known 8,000 is above it.
    st, _, scopes, a = _ledger_case(tmp_path, variant, cost=8_000, tenant=6_000, user=7_000)
    try:
        ids = _ids(scopes)
        assert st.journal.scope_usage(TENANT, ids[TENANT]).blocked
        assert st.journal.scope_usage(USER, ids[USER]).blocked
        assert not st.journal.scope_usage(STEP, ids[STEP]).blocked
        assert sorted(_overruns(st, a)) == [1_000, 2_000, 3_000]  # user, tenant, reservation
    finally:
        st.close()


# ---------------------------------------------------------------- experiment homes


def _home(tmp: Path, name: str, *, complete: bool = True, home_id: HomeId | None = None) -> ew.Home:
    (tmp / name).mkdir(mode=0o700, parents=True, exist_ok=True)
    st = lw.setup(tmp / name, final_usage_is_complete=complete)
    hid = home_id if home_id is not None else b.new_id(HomeId)
    return ew.Home(st, JournalExperimentHome(st.journal, hid, b.TENANT, st.owner))


def _model_trial(h: ew.Home, sp: Any, *, reserve: int, cost: int) -> Any:
    st = h.st
    run = lw.run_for_task(st)
    step = lw.step_in(st, run)
    scopes = lw.scopes_of(st.sm, step, experiment=sp.experiment_id)
    lw.caps(st, scopes, micro=100_000, skip_experiment=True)
    st.owner(*eb.trial_ops(sp, run.run_id))
    return _model_call(st, step, scopes, reserve=reserve, cost=cost, final=True, stated=False)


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


# ---------------------------------------------------------------- T04-F2


def test_an_experiment_counts_a_lower_bound_above_the_reservation(tmp_path: Path) -> None:
    sp = ew.spec(cap=10_000, trial=5_000)
    chain = ew.chain(tmp_path)
    h1 = _home(tmp_path, "h1", complete=False)
    eb.start(chain, h1.home, sp)
    a = _model_trial(h1, sp, reserve=5_000, cost=8_000)
    usage = ew.usage(h1, sp)
    assert (usage.hold_micro, usage.spent_micro, usage.blocked) == (8_000, 0, True)
    # What a closing would carry is the known 8,000, never the 5,000 reserved.
    assert h1.home.held(EXPERIMENT, str(sp.experiment_id)) == ((str(lw.rsv(a)), 8_000),)
    with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
        eb.admit_trial(chain, h1.home, sp, scopes=ew.next_scopes())
    with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
        eb.close(chain, h1.home, sp)
    assert len(eb.state(chain, sp.experiment_id).openings) == 1  # no successor
    ew.reconcile(h1, a, 8_000)
    check = eb.check_chain(chain, _homes(h1), sp)
    assert check.settled_xtu == 8_000 <= sp.budget.experiment_cap_xtu
    chain.close()


def test_a_lower_bound_up_to_the_reservation_is_carried_as_the_hold(tmp_path: Path) -> None:
    sp = ew.spec(cap=10_000, trial=5_000)
    chain = ew.chain(tmp_path)
    h1 = _home(tmp_path, "h1", complete=False)
    eb.start(chain, h1.home, sp)
    _model_trial(h1, sp, reserve=5_000, cost=5_000)
    closing = eb.close(chain, h1.home, sp)
    assert [h.xtu for h in closing.held] == [5_000]
    h2 = _home(tmp_path, "h2", home_id=closing.successor_home_id)
    assert eb.open_successor(chain, h2.home, sp, previous=h1.home).cap_xtu == 5_000
    chain.close()


# ---------------------------------------------------------------- T04-F1


def _stop_in_tip(h1: ew.Home, sp: Any, how: str) -> None:
    if how == "overrun":
        held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
        ew.reconcile(h1, held, 1_500)  # above the reservation: OVERRUN
    else:
        done = ew.trial(h1, sp, reserve=1_000, cost=300)
        _unexplained(h1, done, 50)
    assert ew.usage(h1, sp).blocked


@pytest.mark.parametrize("how", ["overrun", "unexplained"])
def test_a_blocked_home_is_not_closed(tmp_path: Path, how: str) -> None:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    _stop_in_tip(h1, sp, how)
    with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
        eb.close(chain, h1.home, sp)
    assert eb.state(chain, sp.experiment_id).tip_closing is None
    with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
        eb.admit_trial(chain, h1.home, sp, scopes=ew.next_scopes())
    chain.close()


@pytest.mark.parametrize("how", ["overrun", "unexplained"])
def test_no_successor_after_a_block_in_the_closed_home(tmp_path: Path, how: str) -> None:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)  # carried, UNKNOWN
    closing = eb.close(chain, h1.home, sp)
    if how == "overrun":
        ew.reconcile(h1, held, 1_500)
    else:
        ew.reconcile(h1, held, 300)
        _unexplained(h1, held, 50)
    assert ew.usage(h1, sp).blocked
    h2 = ew.home(tmp_path, "h2", home_id=closing.successor_home_id)
    with pytest.raises(eb.ExperimentBudgetError, match="PREVIOUS_BLOCKED"):
        eb.open_successor(chain, h2.home, sp, previous=h1.home)
    assert len(eb.state(chain, sp.experiment_id).openings) == 1
    assert ew.usage(h2, sp).cap_micro is None  # nothing granted
    chain.close()


def _carried(tmp_path: Path, sp: Any) -> tuple[HomeChainStore, ew.Home, ew.Home, Any]:
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)  # UNKNOWN, hold 1,000
    closing = eb.close(chain, h1.home, sp)
    h2 = ew.home(tmp_path, "h2", home_id=closing.successor_home_id)
    eb.open_successor(chain, h2.home, sp, previous=h1.home)
    return chain, h1, h2, held


def test_an_overrun_settled_in_the_origin_stops_the_tip(tmp_path: Path) -> None:
    sp = ew.spec()
    chain, h1, h2, held = _carried(tmp_path, sp)
    ew.trial(h2, sp, reserve=1_000, cost=None)  # in flight in the tip: 1,000 held
    ew.reconcile(h1, held, 1_500)  # in the origin home (contract 7.4, 7.8): OVERRUN there
    hold = eb.state(chain, sp.experiment_id).unresolved[0]
    record = eb.resolve(chain, h2.home, h1.home, hold, sp)
    assert (record.carried_xtu, record.settled_xtu) == (1_000, 1_500)
    # U02: the stop is the owner's op in the tip's ledger (a block), not a chain value.
    with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
        eb.admit_trial(chain, h2.home, sp, scopes=ew.next_scopes())
    usage, work = ew.usage(h2, sp), ew.work(h2, sp)
    assert usage.blocked
    assert (usage.cap_micro, usage.hold_micro, usage.spent_micro) == (1_000, 1_000, 0)
    assert work.cap == work.used  # no new work, even at zero XTU
    with pytest.raises(BudgetBlockedError):
        ew.trial(h2, sp, reserve=1_000, cost=300)  # the tip's ledger refuses
    with pytest.raises(BudgetBlockedError):
        ew.trial(h2, sp, reserve=0, cost=None)
    eb.repair(chain, h2.home, sp)  # never raises the caps of a stopped experiment
    assert (ew.usage(h2, sp).cap_micro, ew.work(h2, sp).cap) == (1_000, work.used)
    with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
        eb.close(chain, h2.home, sp)
    chain.close()


def test_the_stop_reaches_a_later_successor(tmp_path: Path) -> None:
    """A stop applied by a resolution stays in the tip's ledger: refused in every later step."""
    sp = ew.spec()
    chain, h1, h2, held = _carried(tmp_path, sp)
    ew.reconcile(h1, held, 1_001)
    eb.resolve(chain, h2.home, h1.home, eb.state(chain, sp.experiment_id).unresolved[0], sp)
    with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
        eb.admit_trial(chain, h2.home, sp, scopes=ew.next_scopes())
    with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
        eb.close(chain, h2.home, sp)
    chain.close()


def test_a_carried_hold_settled_in_full_does_not_stop(tmp_path: Path) -> None:
    sp = ew.spec()
    chain, h1, h2, held = _carried(tmp_path, sp)
    ew.reconcile(h1, held, 1_000)  # settled at exactly the carried hold
    eb.resolve(chain, h2.home, h1.home, eb.state(chain, sp.experiment_id).unresolved[0], sp)
    assert eb.admit_trial(chain, h2.home, sp, scopes=ew.next_scopes()).remaining_xtu == 9_000
    eb.repair(chain, h2.home, sp)
    assert ew.usage(h2, sp).cap_micro == 9_000
    h3 = ew.home(tmp_path, "h3", home_id=eb.close(chain, h2.home, sp).successor_home_id)
    assert eb.open_successor(chain, h3.home, sp, previous=h2.home).cap_xtu == 9_000
    chain.close()


def test_a_blocked_origin_without_an_overrun_stops_the_tip(tmp_path: Path) -> None:
    """U02 (was ``..._is_not_resolved`` in U01): resolved, and the tip is stopped."""
    sp = ew.spec()
    chain, h1, h2, held = _carried(tmp_path, sp)
    ew.reconcile(h1, held, 300)
    _unexplained(h1, held, 50)  # 350 settled, below the 1,000 carried; h1 blocked
    hold = eb.state(chain, sp.experiment_id).unresolved[0]
    record = eb.resolve(chain, h2.home, h1.home, hold, sp)
    assert record.delta_xtu == 650
    st = eb.state(chain, sp.experiment_id)
    assert st.unresolved == ()
    assert ew.usage(h2, sp).blocked
    assert ew.usage(h2, sp).cap_micro == 0  # its use: the stopped tip's caps
    with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
        eb.admit_trial(chain, h2.home, sp, scopes=ew.next_scopes())
    check = eb.check_chain(chain, _homes(h1, h2), sp)
    assert not check.completable
    assert "EXPERIMENT_STOPPED" in check.mismatches
    chain.close()


# ---------------------------------------------------------------- T08-F2


def _tamper(tmp_path: Path, *statements: str) -> None:
    db = sqlite3.connect(tmp_path / "chain" / "experiment.db", isolation_level=None)
    for statement in statements:
        db.execute(statement)
    db.close()


def _resolved(tmp_path: Path, sp: Any) -> tuple[HomeChainStore, ew.Home, ew.Home]:
    chain, h1, h2, held = _carried(tmp_path, sp)
    ew.reconcile(h1, held, 400)
    eb.resolve(chain, h2.home, h1.home, eb.state(chain, sp.experiment_id).unresolved[0], sp)
    assert ew.usage(h2, sp).cap_micro == 9_600
    return chain, h1, h2


def test_a_copied_resolution_under_another_key_is_refused(tmp_path: Path) -> None:
    sp = ew.spec()
    chain, _, h2 = _resolved(tmp_path, sp)
    _tamper(
        tmp_path,
        "INSERT INTO resolutions SELECT experiment_id, origin_home_id, "
        "reservation_id || '_dup', seq + 1, body, mac FROM resolutions",
    )
    with pytest.raises(ChainIntegrityError):
        eb.state(chain, sp.experiment_id)
    with pytest.raises(ChainIntegrityError):
        eb.repair(chain, h2.home, sp)
    with pytest.raises(ChainIntegrityError):
        eb.admit_trial(chain, h2.home, sp, scopes=ew.next_scopes())
    assert ew.usage(h2, sp).cap_micro == 9_600  # never raised
    chain.close()


_COLUMN_TAMPERS = {
    "resolution.origin_home_id": "UPDATE resolutions SET origin_home_id = origin_home_id || 'x'",
    "resolution.reservation_id": "UPDATE resolutions SET reservation_id = reservation_id || 'x'",
    "opening.home_id": "UPDATE openings SET home_id = home_id || 'x' WHERE idx = 1",
    "opening.idx": "UPDATE openings SET idx = 7 WHERE idx = 1",
    "opening.prev_closing_hash": (
        "UPDATE openings SET prev_closing_hash = substr(prev_closing_hash, 1, 70) || "
        "CASE substr(prev_closing_hash, 71, 1) WHEN '0' THEN '1' ELSE '0' END WHERE idx = 1"
    ),
    "opening.prev_closing_hash.genesis": (
        "UPDATE openings SET prev_closing_hash = 'sha256:' || substr(mac, 1, 64) WHERE idx = 0"
    ),
    "closing.home_id": "UPDATE closings SET home_id = home_id || 'x'",
    "closing.closing_hash": "UPDATE closings SET closing_hash = closing_hash || 'x'",
    "closing.successor_home_id": "UPDATE closings SET successor_home_id = successor_home_id || 'x'",
}


@pytest.mark.parametrize("tamper", sorted(_COLUMN_TAMPERS))
def test_a_key_column_that_differs_from_the_body_is_refused(tmp_path: Path, tamper: str) -> None:
    sp = ew.spec()
    chain, _, h2 = _resolved(tmp_path, sp)
    _tamper(tmp_path, _COLUMN_TAMPERS[tamper])
    with pytest.raises(ChainIntegrityError):
        eb.state(chain, sp.experiment_id)
    assert ew.usage(h2, sp).cap_micro == 9_600
    chain.close()


@pytest.mark.parametrize("table", ["openings", "closings", "resolutions"])
def test_a_record_relabelled_from_another_experiment_is_refused(tmp_path: Path, table: str) -> None:
    sp = ew.spec()
    chain, _, h2 = _resolved(tmp_path, sp)
    other = ew.spec()
    columns = {
        "openings": "home_id || 'o', ?, idx + 10, prev_closing_hash || 'o', body, mac",
        "closings": "home_id || 'o', ?, closing_hash || 'o', successor_home_id || 'o', body, mac",
        "resolutions": "?, origin_home_id, reservation_id, seq + 10, body, mac",
    }[table]
    db = sqlite3.connect(tmp_path / "chain" / "experiment.db", isolation_level=None)
    db.execute(
        f"INSERT INTO {table} SELECT {columns} FROM {table}",  # noqa: S608 (test constants)
        (str(other.experiment_id),),
    )
    db.close()
    with pytest.raises(ChainIntegrityError):
        eb.state(chain, other.experiment_id)
    eb.admit_trial(
        chain, h2.home, sp, scopes=ew.next_scopes()
    )  # the genuine experiment's records are untouched
    chain.close()


class _Doubled:
    """A chain port that returns one record twice (any store, not only SQLite)."""

    def __init__(self, inner: HomeChainStore, which: str) -> None:
        self._inner = inner
        self._which = which

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def _twice(self, name: str, experiment_id: Any) -> Any:
        records = getattr(self._inner, name)(experiment_id)
        return (*records, records[-1]) if name == self._which and records else records

    def openings(self, experiment_id: Any) -> Any:
        return self._twice("openings", experiment_id)

    def closings(self, experiment_id: Any) -> Any:
        return self._twice("closings", experiment_id)

    def resolutions(self, experiment_id: Any) -> Any:
        return self._twice("resolutions", experiment_id)


@pytest.mark.parametrize("which", ["openings", "closings", "resolutions"])
def test_the_chain_state_refuses_a_record_twice(tmp_path: Path, which: str) -> None:
    sp = ew.spec()
    chain, _, h2 = _resolved(tmp_path, sp)
    doubled: Any = _Doubled(chain, which)
    with pytest.raises(eb.ExperimentBudgetError, match="CHAIN_INCONSISTENT"):
        eb.state(doubled, sp.experiment_id)
    with pytest.raises(eb.ExperimentBudgetError, match="CHAIN_INCONSISTENT"):
        eb.repair(doubled, h2.home, sp)
    assert ew.usage(h2, sp).cap_micro == 9_600
    eb.state(_Doubled(chain, "none"), sp.experiment_id)  # the port itself is fine
    chain.close()
