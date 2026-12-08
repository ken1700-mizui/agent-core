"""U08 (added): the Q06 check of U02 and U03 (agent-core-evidence
claude/q06-evidence 2007099, reviews/q06/Q06_REPORT.md).

- Q06-2: ``resolve`` stops the tip as soon as the settled amount is above the
  carried hold, by one micro too (Q06 mutant M2: ``> hold.xtu + 1``). The
  origin is resumed first, so only the amount decides.
- Q06-3: the reconciliation (D 12.4) fails on a negative unexplained difference
  alone (Q06 M4: ``d > 0``), and the tolerance is a share of the reconciled
  amount, not of the bill (Q06 M6).

Synthetic only (XTU, the synthetic gate, the test price table).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.cost import reconciliation as rc
from agent_core.runtime import experiment_budget as eb
from agent_core.types.cost import BudgetScopeType
from agent_core.types.errors import BudgetBlockedError
from agent_core.types.ledger import SetBudgetCap, SetBudgetStop
from support import builders as b
from support import experiment_world as ew
from support import ledger_world as lw
from support import safety_world as s


def _resume_origin(h: ew.Home, sp: Any) -> None:
    """The owner raises the closed origin's cap above its total (its cap is its
    use after the closing), then resumes it (U08, Q06-1 decision A)."""
    h.st.owner(
        SetBudgetCap(
            op="set_budget_cap",
            scope_type=BudgetScopeType.EXPERIMENT,
            scope_id=str(sp.experiment_id),
            cap=lw.xtu(5_000),
        )
    )
    h.st.owner(
        SetBudgetStop(
            op="set_budget_stop",
            scope_type=BudgetScopeType.EXPERIMENT,
            scope_id=str(sp.experiment_id),
            stopped=False,
            evidence_ref=b.digest("q06-owner-investigation"),
        )
    )


@pytest.mark.parametrize(("settled", "stops"), [(1_000, False), (1_001, True)])
def test_q06_2_resolve_stops_the_tip_one_micro_above_the_carried_hold(
    tmp_path: Path, settled: int, stops: bool
) -> None:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)  # carried 1,000
    h2 = ew.home(tmp_path, "h2", home_id=eb.close(chain, h1.home, sp).successor_home_id)
    eb.open_successor(chain, h2.home, sp, previous=h1.home)
    ew.reconcile(h1, held, settled)
    if ew.usage(h1, sp).blocked:
        _resume_origin(h1, sp)  # the origin's own stop is lifted: only the amount decides
    assert not ew.usage(h1, sp).blocked
    hold = eb.state(chain, sp.experiment_id).unresolved[0]
    record = eb.resolve(chain, h2.home, h1.home, hold, sp)
    assert (record.carried_xtu, record.settled_xtu) == (1_000, settled)
    assert ew.usage(h2, sp).blocked is stops
    if stops:
        with pytest.raises(eb.ExperimentBudgetError, match="LEDGER_BLOCKED"):
            eb.admit_trial(chain, h2.home, sp, scopes=ew.next_scopes())
    else:
        eb.admit_trial(chain, h2.home, sp, scopes=ew.next_scopes())
    chain.close()


def _period(**kw: Any) -> rc.PeriodFigures:
    values: dict[str, Any] = {
        "reconciled_micro": 100_000_000,
        "explained_micro": (),
        "unexplained_micro": (),
        "billed_micro": 100_000_000,
        "approved_cap_micro": 100_000_000,
    }
    values.update(kw)
    return rc.PeriodFigures(**values)


@pytest.mark.parametrize("unexplained", [(-1,), (-5_000_000,), (0, -1)])
def test_q06_3_a_negative_unexplained_difference_alone_fails(
    unexplained: tuple[int, ...],
) -> None:
    result = rc.check_period(_period(unexplained_micro=unexplained))
    assert not result.passed
    assert result.reasons == ("UNEXPLAINED_DIFFERENCE",)
    assert result.unexplained_count == 1


def test_q06_3_the_tolerance_is_a_share_of_the_reconciled_amount_not_of_the_bill() -> None:
    # Reconciled 100M, bill 200M: 2 % of the reconciled amount is 2M (of the bill: 4M).
    figures = _period(
        explained_micro=(2_500_000,), billed_micro=200_000_000, approved_cap_micro=300_000_000
    )
    result = rc.check_period(figures)
    assert result.tolerance_micro == 2_000_000
    assert not result.passed
    assert result.reasons == ("EXPLAINED_ABOVE_TOLERANCE",)
    inside = rc.check_period(
        _period(
            explained_micro=(2_000_000,), billed_micro=200_000_000, approved_cap_micro=300_000_000
        )
    )
    assert inside.passed
    # And with a bill below the reconciled amount the share is still of the reconciled one.
    low_bill = rc.check_period(_period(explained_micro=(1_500_000,), billed_micro=50_000_000))
    assert low_bill.tolerance_micro == 2_000_000
    assert low_bill.passed


# ---------------------------------------------------------------- Q06-1

EXP = BudgetScopeType.EXPERIMENT
PERIOD = BudgetScopeType.PERIOD
EV = b.digest("q06-owner-investigation")


def _cap(h: ew.Home, kind: BudgetScopeType, scope_id: str, micro: int) -> None:
    h.st.owner(
        SetBudgetCap(op="set_budget_cap", scope_type=kind, scope_id=scope_id, cap=lw.xtu(micro))
    )


def _stop(h: ew.Home, kind: BudgetScopeType, scope_id: str, *, stopped: bool) -> None:
    h.st.owner(
        SetBudgetStop(
            op="set_budget_stop",
            scope_type=kind,
            scope_id=scope_id,
            stopped=stopped,
            evidence_ref=EV,
        )
    )


def _admit(chain: Any, h: ew.Home, sp: Any) -> tuple[tuple[str, str], ...] | None:
    """None when admitted; the blocked scopes when refused as LEDGER_BLOCKED."""
    try:
        eb.admit_trial(chain, h.home, sp, scopes=ew.next_scopes())
    except eb.ExperimentBudgetError as exc:
        reason, scopes = str(exc), exc.scopes
    else:
        return None
    assert reason == "LEDGER_BLOCKED"
    return scopes


def _ledger(h: ew.Home, sp: Any) -> tuple[str, ...] | None:
    """None when the ledger reserves the next trial; the blocked kinds otherwise."""
    try:
        ew.trial(h, sp, reserve=1_000, cost=None)
    except BudgetBlockedError as exc:
        return exc.reasons
    return None


def _conn(h: ew.Home) -> Any:
    conn = h.st.journal._conn
    assert conn is not None
    return conn


def _open_tip(tmp_path: Path) -> tuple[Any, ew.Home, Any]:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    return chain, h1, sp


def test_q06_1_an_overrun_of_a_reservation_then_resume_lets_the_next_trial_in(
    tmp_path: Path,
) -> None:
    chain, h1, sp = _open_tip(tmp_path)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
    ew.reconcile(h1, held, 1_500)  # 1,500 above the reservation, no cap exceeded
    scopes = _admit(chain, h1, sp)
    assert scopes == ((PERIOD.value, lw.PERIOD), (EXP.value, str(sp.experiment_id)))
    eb.resume(chain, {h1.home_id: h1.home}, sp, evidence_ref=EV)
    assert _admit(chain, h1, sp) is None
    assert _ledger(h1, sp) is None  # the ledger agrees: the next trial is reserved
    chain.close()


def test_q06_1_a_scope_above_its_cap_stays_blocked_until_the_cap_is_raised(
    tmp_path: Path,
) -> None:
    chain, h1, sp = _open_tip(tmp_path)
    homes = {h1.home_id: h1.home}
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
    ew.reconcile(h1, held, 1_500)
    _cap(h1, PERIOD, lw.PERIOD, 1_000)  # the period's total 1,500 is now above its cap
    eb.resume(chain, homes, sp, evidence_ref=EV)
    assert _admit(chain, h1, sp) == ((PERIOD.value, lw.PERIOD),)  # the experiment is resumed
    assert _ledger(h1, sp) == (PERIOD.value,)
    _cap(h1, PERIOD, lw.PERIOD, 100_000)  # the owner raises the cap, then resumes
    assert _admit(chain, h1, sp) == ((PERIOD.value, lw.PERIOD),)  # a cap alone lifts nothing
    eb.resume(chain, homes, sp, evidence_ref=EV)
    assert _admit(chain, h1, sp) is None
    assert _ledger(h1, sp) is None
    chain.close()


def test_q06_1_a_resume_above_the_cap_lifts_only_the_owners_flag(tmp_path: Path) -> None:
    chain, h1, sp = _open_tip(tmp_path)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
    ew.reconcile(h1, held, 1_500)
    _cap(h1, PERIOD, lw.PERIOD, 1_000)
    _stop(h1, PERIOD, lw.PERIOD, stopped=True)  # the owner's flag on top
    _stop(h1, PERIOD, lw.PERIOD, stopped=False)
    reasons = {
        r[0]
        for r in _conn(h1).execute("SELECT reason FROM budget_blocks WHERE scope_type = 'PERIOD'")
    }
    assert reasons == {"OVERRUN"}  # the flag went, the fact stayed
    chain.close()


def test_q06_1_old_run_and_task_blocks_do_not_refuse_the_next_trial(tmp_path: Path) -> None:
    chain, h1, sp = _open_tip(tmp_path)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
    ew.reconcile(h1, held, 1_500)
    eb.resume(chain, {h1.home_id: h1.home}, sp, evidence_ref=EV)
    kinds = {r[0] for r in _conn(h1).execute("SELECT scope_type FROM budget_blocks")}
    assert kinds == {"RUN", "TASK"}  # left as they are (the old Run and Task)
    assert _admit(chain, h1, sp) is None
    assert _ledger(h1, sp) is None
    chain.close()


SHARED = ("TENANT", "USER", "PERIOD", "EXPERIMENT")


@pytest.mark.parametrize(
    "stopped",
    [
        (),
        *(((k,)) for k in SHARED),
        ("TENANT", "PERIOD"),
        ("USER", "EXPERIMENT"),
        ("PERIOD", "EXPERIMENT"),
        SHARED,
    ],
)
def test_q06_1_admit_trial_and_the_ledger_agree_for_every_shared_scope(
    tmp_path: Path, stopped: tuple[str, ...]
) -> None:
    chain, h1, sp = _open_tip(tmp_path)
    ew.trial(h1, sp, reserve=1_000, cost=300)  # a grant: its tenant, user and period
    ids = {
        "TENANT": str(b.TENANT),
        "USER": str(s.OWNER),
        "PERIOD": lw.PERIOD,
        "EXPERIMENT": str(sp.experiment_id),
    }
    for kind in stopped:
        _stop(h1, BudgetScopeType(kind), ids[kind], stopped=True)
    admitted = _admit(chain, h1, sp)
    ledger = _ledger(h1, sp)
    if not stopped:
        assert admitted is None
        assert ledger is None
    else:
        assert admitted == tuple((k, ids[k]) for k in SHARED if k in stopped)
        assert ledger is not None
        assert set(ledger) == set(stopped)
    chain.close()


def test_q06_1_another_period_or_experiment_does_not_refuse(tmp_path: Path) -> None:
    chain, h1, sp = _open_tip(tmp_path)
    ew.trial(h1, sp, reserve=1_000, cost=300)
    _stop(h1, PERIOD, "synthetic-2026-10", stopped=True)  # an earlier period
    _stop(h1, EXP, str(ew.spec().experiment_id), stopped=True)  # another experiment
    assert _admit(chain, h1, sp) is None
    assert _ledger(h1, sp) is None
    chain.close()


def test_q06_1_without_a_grant_the_next_trials_period_decides(tmp_path: Path) -> None:
    """U14 (Q08 #1, the design lead's decision): ``admit_trial`` takes the next
    trial's period; with no grant yet, another period's block does not refuse
    (U08 counted every blocked period then), the next trial's own period does."""
    chain, h1, sp = _open_tip(tmp_path)  # no trial yet: no grant names the experiment
    assert _admit(chain, h1, sp) is None
    _stop(h1, PERIOD, "synthetic-2026-10", stopped=True)
    assert _admit(chain, h1, sp) is None
    _stop(h1, PERIOD, lw.PERIOD, stopped=True)
    assert _admit(chain, h1, sp) == ((PERIOD.value, lw.PERIOD),)
    chain.close()
