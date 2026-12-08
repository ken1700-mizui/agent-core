"""U14: the Q08 check of U08 (agent-core-evidence claude/q08-evidence 4223e53,
reviews/q08/Q08_REPORT.md), as the design lead decided.

- Q08 #1: ``admit_trial`` takes the next trial's tenant, user and period
  (``TrialScopes``) and looks at their blocks, not at the latest grant's: after
  the period changes, an old period's block no longer stops the next trial.
- Q08 #2: ``admit_trial`` also needs room for a whole trial (and a cap) in the
  shared scopes (tenant, user, the next period), so it never passes what the
  ledger refuses for the next trial.
- Q08 #3: the experiment's resume lifts only the experiment's blocks (its flag,
  and the blocks of its reservations' overruns); an owner's flag on a tenant, a
  user or a period stays until the owner resumes that scope.
- Q08 #4: ST2 does not truncate the protected pairs either.
- Q08 #5: ``make_handoff`` never carries the latest input; a summary citing it
  is refused.
- Q08 #6: tests that kill Q08's surviving mutants X2, Y7, Y8 (X6 and X8 named
  the latest-grant lookup that #1 removed; their intent is tested by #1 here).
- Q08 #8: the policy check says what is required.

Synthetic only (XTU, the synthetic gate, the test price table).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.context import compaction as cp
from agent_core.context.estimator import estimate_text
from agent_core.runtime import experiment_budget as eb
from agent_core.runtime.execution_gate import SyntheticResult
from agent_core.types.context import Channel, InputKind, ProvenanceClass
from agent_core.types.cost import BudgetScopeType
from agent_core.types.errors import BudgetBlockedError, BudgetExceededError
from agent_core.types.ids import TenantId, UserId
from agent_core.types.ledger import SetBudgetCap, SetBudgetStop
from support import builders as b
from support import context_world as cw
from support import experiment_world as ew
from support import ledger_world as lw
from support import safety_world as s

EXP = BudgetScopeType.EXPERIMENT
PERIOD = BudgetScopeType.PERIOD
TENANT = BudgetScopeType.TENANT
USER = BudgetScopeType.USER
EV = b.digest("q08-owner-investigation")
NEW_P = "synthetic-2026-12"
OTHER_P = "synthetic-2025-01"


def _cap(h: ew.Home, kind: BudgetScopeType, scope_id: str, micro: int) -> None:
    h.st.owner(
        SetBudgetCap(op="set_budget_cap", scope_type=kind, scope_id=scope_id, cap=lw.xtu(micro))
    )


def _stop(h: ew.Home, kind: BudgetScopeType, scope_id: str, *, stopped: bool = True) -> None:
    h.st.owner(
        SetBudgetStop(
            op="set_budget_stop",
            scope_type=kind,
            scope_id=scope_id,
            stopped=stopped,
            evidence_ref=EV,
        )
    )


def _admit(
    chain: Any, h: ew.Home, sp: Any, *, period: str | None = None
) -> tuple[str, tuple[tuple[str, str], ...]] | None:
    """None when admitted; (reason, scopes) when refused."""
    try:
        ew.admit(chain, h, sp, period=period)
    except eb.ExperimentBudgetError as exc:
        return str(exc), exc.scopes
    return None


def _ledger(
    h: ew.Home,
    sp: Any,
    *,
    period: str | None = None,
    reserve: int = 1_000,
    levels: dict[str, int] | None = None,
) -> str | None:
    """None when the ledger reserves the next trial; the refusal otherwise."""
    try:
        if period is None:
            ew.trial(h, sp, reserve=reserve, cost=None, levels=levels)
        else:
            with ew.in_period(period):
                ew.trial(h, sp, reserve=reserve, cost=None, levels=levels)
    except BudgetBlockedError as exc:
        return f"BLOCKED {tuple(exc.reasons)}"
    except BudgetExceededError as exc:
        return f"EXCEEDED {tuple(exc.reasons)}"
    return None


def _blocks(h: ew.Home) -> list[tuple[str, str, str]]:
    conn = h.st.journal._conn
    assert conn is not None
    rows = conn.execute("SELECT scope_type, scope_id, reason FROM budget_blocks").fetchall()
    return sorted((t, i, r) for t, i, r in rows if t not in ("RUN", "TASK", "STEP"))


def _open_tip(tmp_path: Path) -> tuple[Any, ew.Home, Any]:
    sp = ew.spec()
    chain = ew.chain(tmp_path)
    h1 = ew.home(tmp_path, "h1")
    eb.start(chain, h1.home, sp)
    return chain, h1, sp


def _resume(chain: Any, h: ew.Home, sp: Any) -> None:
    eb.resume(chain, {h.home_id: h.home}, sp, evidence_ref=EV)


# ---------------------------------------------------------------- Q08 #1


def test_q08_1_an_old_periods_flag_does_not_stop_a_trial_of_the_new_period(
    tmp_path: Path,
) -> None:
    chain, h1, sp = _open_tip(tmp_path)
    ew.trial(h1, sp, reserve=1_000, cost=300)  # the latest grant is in the old period
    _stop(h1, PERIOD, lw.PERIOD)
    ew.shared_caps(h1, period=NEW_P)
    assert _admit(chain, h1, sp) == ("LEDGER_BLOCKED", ((PERIOD.value, lw.PERIOD),))
    assert _admit(chain, h1, sp, period=NEW_P) is None
    assert _ledger(h1, sp, period=NEW_P) is None  # the ledger agrees
    chain.close()


def test_q08_1_s4a_after_the_period_changes_the_next_trial_is_admitted(tmp_path: Path) -> None:
    chain, h1, sp = _open_tip(tmp_path)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
    ew.reconcile(h1, held, 1_500)
    _cap(h1, PERIOD, lw.PERIOD, 1_000)  # the old period stays above its cap
    _resume(chain, h1, sp)
    assert (PERIOD.value, lw.PERIOD, "OVERRUN") in _blocks(h1)  # decision A: it stays
    ew.shared_caps(h1, period=NEW_P)
    assert _admit(chain, h1, sp) == ("LEDGER_BLOCKED", ((PERIOD.value, lw.PERIOD),))
    assert _admit(chain, h1, sp, period=NEW_P) is None  # waiting for the period is enough
    assert _ledger(h1, sp, period=NEW_P) is None
    chain.close()


def test_q08_1_a_flag_on_the_new_period_stops_its_first_trial(tmp_path: Path) -> None:
    """Q08 #2 (a): no grant of the new period exists yet; its flag still counts."""
    chain, h1, sp = _open_tip(tmp_path)
    ew.trial(h1, sp, reserve=1_000, cost=300)
    ew.shared_caps(h1, period=NEW_P)
    _stop(h1, PERIOD, NEW_P)
    assert _admit(chain, h1, sp, period=NEW_P) == ("LEDGER_BLOCKED", ((PERIOD.value, NEW_P),))
    assert _ledger(h1, sp, period=NEW_P) == "BLOCKED ('PERIOD',)"
    chain.close()


def test_q08_1_other_tenants_users_and_periods_do_not_stop_the_trial(tmp_path: Path) -> None:
    """The intent of Q08's X6 and X8: only the next trial's own scopes count, with
    or without a grant, whatever grant is the newest."""
    chain, h1, sp = _open_tip(tmp_path)  # no grant names the experiment yet
    _stop(h1, TENANT, str(TenantId.compose(b.SITE, b.TS, 7)))
    _stop(h1, USER, str(b.new_id(UserId)))
    _stop(h1, PERIOD, OTHER_P)
    assert _admit(chain, h1, sp) is None
    assert _ledger(h1, sp) is None
    ew.trial(h1, sp, reserve=1_000, cost=300)
    with ew.in_period(OTHER_P):  # a newer grant, in another period
        ew.shared_caps(h1, period=OTHER_P)
        _stop(h1, PERIOD, OTHER_P, stopped=False)
        ew.trial(h1, sp, reserve=1_000, cost=300)
    _stop(h1, PERIOD, OTHER_P)
    assert _admit(chain, h1, sp) is None  # the next trial is in its own period
    assert _admit(chain, h1, sp, period=OTHER_P) == ("LEDGER_BLOCKED", ((PERIOD.value, OTHER_P),))
    chain.close()


# ---------------------------------------------------------------- Q08 #2


@pytest.mark.parametrize("kind", [TENANT, USER, PERIOD])
@pytest.mark.parametrize("room", [0, 1_999])
def test_q08_2_a_shared_scope_without_room_for_a_trial_refuses_as_the_ledger_does(
    tmp_path: Path, kind: BudgetScopeType, room: int
) -> None:
    """Q08 S2 and S7: no block, but the tenant, user or period has less room than a
    trial's cap (2,000): the ledger refuses a trial's reservation; so does admit."""
    chain, h1, sp = _open_tip(tmp_path)
    ew.trial(h1, sp, reserve=1_000, cost=300)
    sid = {TENANT: str(b.TENANT), USER: str(s.OWNER), PERIOD: lw.PERIOD}[kind]
    cap = 300 + room
    _cap(h1, kind, sid, cap)
    assert _admit(chain, h1, sp) == ("SHARED_REMAINING_BELOW_TRIAL_CAP", ((kind.value, sid),))
    assert _ledger(h1, sp, reserve=2_000, levels={kind.value.lower(): cap}) == (
        f"EXCEEDED ('{kind.value}',)"
    )
    _cap(h1, kind, sid, 300 + 2_000)  # room for exactly one whole trial
    assert _admit(chain, h1, sp) is None
    assert _ledger(h1, sp, reserve=2_000, levels={kind.value.lower(): 2_300}) is None
    chain.close()


def test_q08_2_a_shared_scope_without_a_cap_refuses(tmp_path: Path) -> None:
    """The ledger refuses a reservation in a scope without the owner's cap
    (``BudgetCapMissingError``): so does admit."""
    chain, h1, sp = _open_tip(tmp_path)
    assert _admit(chain, h1, sp, period=NEW_P) == (
        "SHARED_CAP_MISSING",
        ((PERIOD.value, NEW_P),),
    )
    ew.shared_caps(h1, period=NEW_P)
    assert _admit(chain, h1, sp, period=NEW_P) is None
    chain.close()


# ---------------------------------------------------------------- Q08 #3


def test_q08_3_the_resume_keeps_the_owners_tenant_user_and_period_flags(tmp_path: Path) -> None:
    chain, h1, sp = _open_tip(tmp_path)
    ew.trial(h1, sp, reserve=1_000, cost=300)
    ids = {TENANT: str(b.TENANT), USER: str(s.OWNER), PERIOD: lw.PERIOD}
    for kind, sid in ids.items():
        _stop(h1, kind, sid)
    _stop(h1, EXP, str(sp.experiment_id))
    _resume(chain, h1, sp)
    assert _blocks(h1) == sorted((k.value, i, "OWNER_STOP") for k, i in ids.items())
    refused = _admit(chain, h1, sp)
    assert refused is not None
    assert refused[0] == "LEDGER_BLOCKED"
    assert set(refused[1]) == {(k.value, i) for k, i in ids.items()}
    for kind, sid in ids.items():  # the owner resumes each scope
        _stop(h1, kind, sid, stopped=False)
    assert _admit(chain, h1, sp) is None
    assert _ledger(h1, sp) is None
    chain.close()


def test_q08_3_without_a_grant_the_resume_leaves_other_scopes_flags(tmp_path: Path) -> None:
    """Q08 S3."""
    chain, h1, sp = _open_tip(tmp_path)
    others = [
        (TENANT.value, str(TenantId.compose(b.SITE, b.TS, 7))),
        (USER.value, str(b.new_id(UserId))),
        (PERIOD.value, OTHER_P),
        (EXP.value, str(ew.spec().experiment_id)),  # another experiment's flag
    ]
    for kind, sid in others:
        _stop(h1, BudgetScopeType(kind), sid)
    _stop(h1, EXP, str(sp.experiment_id))
    _resume(chain, h1, sp)
    assert _blocks(h1) == sorted((k, i, "OWNER_STOP") for k, i in others)
    chain.close()


def test_q08_3_the_resume_lifts_the_overrun_blocks_of_the_experiments_reservation(
    tmp_path: Path,
) -> None:
    chain, h1, sp = _open_tip(tmp_path)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
    ew.reconcile(h1, held, 1_500)
    assert {(t, r) for t, _, r in _blocks(h1)} == {("EXPERIMENT", "OVERRUN"), ("PERIOD", "OVERRUN")}
    _resume(chain, h1, sp)
    assert _blocks(h1) == []
    assert _admit(chain, h1, sp) is None
    assert _ledger(h1, sp) is None
    chain.close()


def test_q08_3_a_period_with_the_owners_flag_keeps_its_blocks_until_the_owner_resumes_it(
    tmp_path: Path,
) -> None:
    chain, h1, sp = _open_tip(tmp_path)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
    ew.reconcile(h1, held, 1_500)
    _stop(h1, PERIOD, lw.PERIOD)
    _resume(chain, h1, sp)
    assert [(t, r) for t, _, r in _blocks(h1)] == [("PERIOD", "OVERRUN"), ("PERIOD", "OWNER_STOP")]
    assert _admit(chain, h1, sp) == ("LEDGER_BLOCKED", ((PERIOD.value, lw.PERIOD),))
    _stop(h1, PERIOD, lw.PERIOD, stopped=False)  # the owner's own resume of the period
    assert _blocks(h1) == []
    assert _admit(chain, h1, sp) is None
    assert _ledger(h1, sp) is None
    chain.close()


def _ordinary_overrun(h: ew.Home) -> None:
    """A Run outside any experiment, in the same period, settles 1,500 on a 1,000
    reservation: its overrun blocks the period (and its own Run and Task)."""
    st = h.st
    run = lw.run_for_task(st)
    step = lw.step_in(st, run)
    scopes = lw.scopes_of(st.sm, step)
    lw.caps(st, scopes, micro=100_000)
    attempt = lw.reserve(st, lw.fixed_attempt(st, step, scopes, costly=True), 1_000)
    attempt = lw.consume(st, lw.issue(st, lw.intent(st, attempt)))
    gate = lw.gate(st)
    started, _ = gate.start(gate.claim(attempt, **lw.actual(st, attempt)))
    gate.finish(started, SyntheticResult(outcome="COMPLETED", usage=ew._usage(300), final=False))
    ew.reconcile(h, started, 1_500)


def test_q08_3_another_works_overrun_in_the_period_is_not_the_experiments_to_lift(
    tmp_path: Path,
) -> None:
    chain, h1, sp = _open_tip(tmp_path)
    ew.trial(h1, sp, reserve=1_000, cost=300)
    _ordinary_overrun(h1)
    assert [(t, r) for t, _, r in _blocks(h1)] == [("PERIOD", "OVERRUN")]
    assert _admit(chain, h1, sp) == ("LEDGER_BLOCKED", ((PERIOD.value, lw.PERIOD),))
    _resume(chain, h1, sp)  # nothing of the experiment's is blocked: nothing lifted
    assert [(t, r) for t, _, r in _blocks(h1)] == [("PERIOD", "OVERRUN")]
    _stop(h1, PERIOD, lw.PERIOD, stopped=False)  # the owner's resume of the period
    assert _admit(chain, h1, sp) is None
    chain.close()


def test_q08_6_x2_a_total_equal_to_the_cap_is_not_above_it(tmp_path: Path) -> None:
    """Q08 X2 (``>= cap``): the period's total equals its cap; the resume lifts its
    overrun block (decision A keeps blocks only above the cap)."""
    chain, h1, sp = _open_tip(tmp_path)
    held = ew.trial(h1, sp, reserve=1_000, cost=300, final=False)
    ew.reconcile(h1, held, 1_500)
    _cap(h1, PERIOD, lw.PERIOD, 1_500)
    _resume(chain, h1, sp)
    assert _blocks(h1) == []
    chain.close()


# ---------------------------------------------------------------- Q08 #4, #5, #6 (context)

POLICY = cp.CompactionPolicy(
    policy_id="default",
    version="1.0.0",
    st1_at_ppm=700_000,
    st2_at_ppm=850_000,
    keep_recent_results=2,
    truncate_over_chars=1_000,
    truncate_keep_chars=120,
)


def _call(n: int, seq: int, text: str = "read_file report") -> Any:
    return cw.item(
        f"call{n}",
        text,
        Channel.MODEL_OUTPUT,
        ProvenanceClass.MODEL_PLAN,
        kind=InputKind.HISTORY,
        seq=seq,
        pair_id=f"p{n}",
        pair_role="CALL",
    )


def _result(n: int, seq: int, text: str) -> Any:
    return cw.item(
        f"result{n}",
        text,
        Channel.TOOL_OUTPUT,
        ProvenanceClass.TOOL_RESULT,
        kind=InputKind.HISTORY,
        seq=seq,
        pair_id=f"p{n}",
        pair_role="RESULT",
    )


def _st2_only(items: tuple[Any, ...], policy: cp.CompactionPolicy) -> cp.CompactionResult:
    tokens = sum(estimate_text(i.text) for i in items)
    return cp.compact(
        items,
        budget_tokens=tokens * 2,
        policy=policy.model_copy(update={"st1_at_ppm": 1_000_000, "st2_at_ppm": 0}),
    )


def _text(out: cp.CompactionResult, item_id: str) -> str:
    return next(i for i in out.items if i.item_id == item_id).text


def test_q08_4_st2_skips_the_current_pair_and_a_call_waiting_for_its_result() -> None:
    """Q08 P1: the current pair's result (3,015 chars) and an older call still
    waiting (2,028 chars) stay whole; an old answered result is still cut."""
    waiting = "an older call still waiting " + "w" * 2_000
    current = "file body line\n" + "y" * 3_000
    old = "old body line\n" + "o" * 3_000
    items = (
        *cw.standard_items(),
        _call(3, 8, waiting),
        _call(1, 10),
        _result(1, 11, old),
        _call(9, 50),
        _result(9, 51, current),
    )
    out = _st2_only(items, POLICY)
    assert _text(out, "call3") == waiting
    assert _text(out, "result9") == current
    assert len(_text(out, "result1")) < len(old)
    assert [r.item_ids for r in out.records if r.strategy == "B1.ST2"] == [("result1",)]


def _summary(cited: tuple[str, ...]) -> cp.StructuredSummary:
    return cp.StructuredSummary(
        summary_id="summary.1",
        goal=cp.Claim(text="Summarise report A.", sources=cited),
        decisions=(),
        changed_files=(),
        open_issues=(),
        next_steps=(),
    )


def test_q08_5_a_summary_citing_the_latest_input_is_refused() -> None:
    """Q08 P3: the latest input is the next context's, never carried; a summary
    that cites it would name a source the next context does not have."""
    items = cw.standard_items()
    assert any(i.item_id == "latest" and i.kind is InputKind.LATEST for i in items)
    with pytest.raises(cp.SummaryRejectedError, match="latest input"):
        cp.make_handoff(facts=cw.journal_facts().facts, summary=_summary(("latest",)), items=items)


def test_q08_5_the_previous_latest_passed_as_history_is_carried_and_builds() -> None:
    """The caller's rule (WP2-05): the previous latest input that the next context
    needs is passed as a user message of the history (a new id), then cited."""
    old = cw.latest(text="Please read report A.", seq=60)
    turn = cw.item(
        "turn.60",
        old.text,
        Channel.USER_MESSAGE,
        ProvenanceClass.USER_INPUT,
        kind=InputKind.HISTORY,
        seq=old.seq,
    )
    items = (*cw.standard_items()[:-1], turn)
    handoff = cp.make_handoff(
        facts=cw.journal_facts().facts, summary=_summary(("turn.60",)), items=items
    )
    assert "turn.60" in {i.item_id for i in handoff.sources}
    assert all(i.kind is not InputKind.LATEST for i in handoff.sources)
    nxt = cp.reconstruct(handoff, latest=cw.latest(seq=200), seq=150)
    built = cw.build(cw.inputs(*nxt))
    assert "turn.60" in {e.item_id for e in built.ir.entries}


def test_q08_6_y7_st2_leaves_a_text_whose_cut_form_is_as_long() -> None:
    """Q08 Y7 (``>``): 95 chars, keep 16: head 16, the marker ``[63 chars
    omitted, handle h:...]`` (61), tail 16 and two newlines are 95 too."""
    body = "x" * 95
    items = (*cw.standard_items(), _call(0, 10), _result(0, 11, body), _call(1, 12))
    policy = cp.CompactionPolicy(
        **{**POLICY.model_dump(), "truncate_over_chars": 64, "truncate_keep_chars": 16}
    )
    out = _st2_only(items, policy)
    assert _text(out, "result0") == body
    assert [r for r in out.records if r.strategy == "B1.ST2"] == []


def test_q08_6_y8_a_cited_half_of_an_old_pair_carries_the_whole_pair() -> None:
    """Q08 Y8: p1 is neither current nor waiting; citing its result carries its call."""
    items = (
        *cw.standard_items()[:-1],
        _call(1, 4, "read old report"),
        _result(1, 5, "old report body"),
        _call(0, 10, "read report"),
        _result(0, 11, "report body"),
    )
    handoff = cp.make_handoff(
        facts=cw.journal_facts().facts, summary=_summary(("result1",)), items=items
    )
    assert {"call1", "result1"} <= {i.item_id for i in handoff.sources}


# ---------------------------------------------------------------- Q08 #8


def test_q08_8_the_policy_check_says_what_is_required() -> None:
    with pytest.raises(ValueError, match="must be above twice truncate_keep_chars"):
        cp.CompactionPolicy(
            **{**POLICY.model_dump(), "truncate_over_chars": 240, "truncate_keep_chars": 120}
        )
