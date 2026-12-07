"""U08: WP2-05 compaction and handoff keep what the builder protects.

- C02 T14-F1: selection kept the current tool-call pair and a call still waiting
  for its result only as ordinary data, dropped them greedily and recorded
  nothing. Now they are protected (WP14-R05, B1 4.2 item 2), never cleared by
  ST1, and every selection drop is recorded (strategy ``SELECT``).
- C02 T14-F2: ``make_handoff`` carried only the summary's cited items, so user
  messages (I3), approved project rules (I2) and half a pair could be lost after
  ``reconstruct`` (B1 5.2). Now instructions, rules, user messages and MUST items
  are carried in full, and pairs whole.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.context import compaction as cp
from agent_core.context.estimator import estimate_text
from agent_core.types.context import Channel, InputKind, Priority, ProvenanceClass
from agent_core.types.errors import ContextInputError
from support import context_world as cw

POLICY = cp.CompactionPolicy(
    policy_id="default",
    version="1.0.0",
    st1_at_ppm=700_000,
    st2_at_ppm=850_000,
    keep_recent_results=2,
    truncate_over_chars=5_000_000,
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


def _tokens(items: Any) -> int:
    return sum(estimate_text(i.text) for i in items)


def _current_pair_items() -> tuple[Any, ...]:
    """C02 T14 repro_compaction c1: small old pairs, a big current pair."""
    base = list(cw.standard_items())
    for n in range(3):
        base += [_call(n, 10 + 2 * n), _result(n, 11 + 2 * n, f"small {n}")]
    base += [_call(9, 50), _result(9, 51, "file body line\n" + "y" * 3000)]
    return tuple(base)


def test_t14_f1_selection_keeps_the_current_pair() -> None:
    items = _current_pair_items()
    out = cp.compact(items, budget_tokens=_tokens(items) - 600, policy=POLICY)
    kept = {i.item_id for i in out.items}
    assert {"call9", "result9"} <= kept
    built = cw.build(cw.inputs(*out.items), cw.profile(context_window=100_000))
    assert {"call9", "result9"} <= {e.item_id for e in built.ir.entries}


def test_t14_f1_selection_keeps_a_call_waiting_for_its_result() -> None:
    pend = (
        *cw.standard_items(),
        _call(1, 10),
        _result(1, 11, "ok"),
        _call(2, 12, "write_file x " + "z" * 3000),
        _call(3, 8, "an older call still waiting " + "w" * 2000),
    )
    out = cp.compact(pend, budget_tokens=_tokens(pend) - 500, policy=POLICY)
    kept = {i.item_id for i in out.items}
    assert {"call2", "call3"} <= kept  # the latest call, and an older one without result


def test_t14_f1_a_selection_drop_is_recorded() -> None:
    items = _current_pair_items()
    out = cp.compact(items, budget_tokens=_tokens(items) - 600, policy=POLICY)
    dropped = tuple(i.item_id for i in items if i.item_id not in {x.item_id for x in out.items})
    assert dropped
    select = [r for r in out.records if r.strategy == "SELECT"]
    assert len(select) == 1
    assert select[0].item_ids == dropped
    assert select[0].policy == "default@1.0.0"
    assert select[0].handles == ()


def test_no_select_record_when_nothing_is_dropped() -> None:
    items = _current_pair_items()
    out = cp.compact(items, budget_tokens=_tokens(items) + 10_000, policy=POLICY)
    assert [r for r in out.records if r.strategy == "SELECT"] == []
    assert out.items == items


def test_t14_f1_st1_never_clears_the_current_pairs_result() -> None:
    items = (
        *cw.standard_items(),
        _call(0, 10),
        _result(0, 11, "old result " + "a" * 400),
        _call(1, 12),
        _result(1, 13, "current result " + "b" * 400),
    )
    out = cp.compact(
        items,
        budget_tokens=_tokens(items) * 2,
        policy=POLICY.model_copy(update={"keep_recent_results": 0, "st1_at_ppm": 0}),
    )
    st1 = [r for r in out.records if r.strategy == "B1.ST1"]
    assert st1
    assert st1[0].item_ids == ("result0",)
    assert next(i for i in out.items if i.item_id == "result1").text.startswith("current result")


def test_t14_f1_a_protected_pair_that_does_not_fit_fails_in_the_builder() -> None:
    items = _current_pair_items()
    out = cp.compact(items, budget_tokens=100, policy=POLICY)
    assert {"call9", "result9"} <= {i.item_id for i in out.items}
    with pytest.raises(Exception, match="CONTEXT_BUDGET_EXCEEDED"):
        cw.build(cw.inputs(*out.items), cw.profile(context_window=1_200, max_output=200))


def _handoff_items() -> tuple[Any, ...]:
    """C02 T14 repro_isolation h9."""
    return (
        *cw.standard_items()[:-1],
        _call(0, 10, "read report"),
        _result(0, 11, "report body"),
    )


def _summary(cited: tuple[str, ...]) -> cp.StructuredSummary:
    return cp.StructuredSummary(
        summary_id="summary.1",
        goal=cp.Claim(text="Summarise report A.", sources=cited),
        decisions=(),
        changed_files=(),
        open_issues=(),
        next_steps=(),
    )


@pytest.mark.parametrize("cited", [("call0", "result0"), ("result0",), ("tool.out",)])
def test_t14_f2_a_handoff_carries_instructions_user_messages_and_whole_pairs(
    cited: tuple[str, ...],
) -> None:
    items = _handoff_items()
    handoff = cp.make_handoff(facts=cw.journal_facts().facts, summary=_summary(cited), items=items)
    nxt = cp.reconstruct(handoff, latest=cw.latest(seq=200), seq=150)
    after = {i.item_id for i in nxt}
    kept_whole = {
        i.item_id
        for i in items
        if i.provenance.channel in (Channel.USER_MESSAGE, Channel.PROJECT_RULES, Channel.TASK_SPEC)
        or i.priority is Priority.MUST
    }
    assert kept_whole <= after
    assert {"call0", "result0"} <= after  # whole (and p0 is the current pair)
    built = cw.build(cw.inputs(*nxt))
    assert {"rule.style", "task.note", "hist.user", "call0", "result0"} <= {
        e.item_id for e in built.ir.entries
    }
    carried = {i.item_id: i for i in handoff.sources}
    for item in items:
        if item.item_id in carried:
            assert carried[item.item_id] == item  # in full, unchanged


def test_t14_f2_uncited_data_stays_behind() -> None:
    items = (*_handoff_items(), _call(1, 4), _result(1, 5, "older data"))
    handoff = cp.make_handoff(
        facts=cw.journal_facts().facts, summary=_summary(("call0", "result0")), items=items
    )
    carried = {i.item_id for i in handoff.sources}
    assert "call1" not in carried
    assert "result1" not in carried
    assert "tool.out" not in carried


def test_t14_f2_the_latest_input_is_not_carried() -> None:
    items = cw.standard_items()
    handoff = cp.make_handoff(
        facts=cw.journal_facts().facts, summary=_summary(("tool.out",)), items=items
    )
    assert all(i.kind is not InputKind.LATEST for i in handoff.sources)
    nxt = cp.reconstruct(handoff, latest=cw.latest(seq=200), seq=150)
    cw.build(cw.inputs(*nxt))


# ---------------------------------------------------------------- T14-F5


@pytest.mark.parametrize(("over", "keep"), [(64, 1_000), (240, 120), (64, 32)])
def test_t14_f5_a_policy_whose_truncation_would_not_shorten_is_refused(
    over: int, keep: int
) -> None:
    with pytest.raises(ValueError, match="twice"):
        cp.CompactionPolicy(
            **{**POLICY.model_dump(), "truncate_over_chars": over, "truncate_keep_chars": keep}
        )


def test_t14_f5_the_smallest_shortening_policy_is_accepted() -> None:
    cp.CompactionPolicy(
        **{**POLICY.model_dump(), "truncate_over_chars": 241, "truncate_keep_chars": 120}
    )


def _st2_only(items: tuple[Any, ...], policy: cp.CompactionPolicy) -> cp.CompactionResult:
    return cp.compact(
        items,
        budget_tokens=_tokens(items) * 2,
        policy=policy.model_copy(update={"st1_at_ppm": 1_000_000, "st2_at_ppm": 0}),
    )


def test_t14_f5_st2_never_makes_a_text_longer() -> None:
    body = "x" * 100
    items = (
        *cw.standard_items(),
        _call(0, 10),
        _result(0, 11, body),
        _call(1, 12),
        _result(1, 13, "ok"),
    )
    # model_copy skips the validator: ST2 itself must not grow the text either
    out = _st2_only(
        items, POLICY.model_copy(update={"truncate_over_chars": 64, "truncate_keep_chars": 1_000})
    )
    assert next(i for i in out.items if i.item_id == "result0").text == body
    assert [r for r in out.records if r.strategy == "B1.ST2"] == []


def test_t14_f5_st2_cuts_long_error_lines_and_shortens() -> None:
    body = "head\n" + "error: " + "e" * 5_000 + "\n" + "y" * 6_000
    items = (
        *cw.standard_items(),
        _call(0, 10),
        _result(0, 11, body),
        _call(1, 12),
        _result(1, 13, "ok"),
    )
    policy = POLICY.model_copy(update={"truncate_over_chars": 1_000})
    out = _st2_only(items, policy)
    text = next(i for i in out.items if i.item_id == "result0").text
    assert len(text) < len(body)
    assert "[error line] error: " in text
    assert (
        max(len(line) for line in text.splitlines())
        <= len("[error line] ") + policy.truncate_keep_chars
    )
    assert [r.item_ids for r in out.records if r.strategy == "B1.ST2"] == [("result0",)]


def test_t14_f5_st1_clears_a_result_that_starts_with_a_bracket() -> None:
    items = (
        *cw.standard_items(),
        _call(0, 10),
        _result(0, 11, '["a", "json", "array"]' + " " * 300),
        _call(1, 12),
        _result(1, 13, "[not a stub] " + "z" * 300),
        _call(2, 14),
        _result(2, 15, "current"),
    )
    out = cp.compact(
        items,
        budget_tokens=_tokens(items) * 2,
        policy=POLICY.model_copy(update={"keep_recent_results": 0, "st1_at_ppm": 0}),
    )
    st1 = next(r for r in out.records if r.strategy == "B1.ST1")
    assert st1.item_ids == ("result0", "result1")


def test_t14_f5_a_stub_is_not_cleared_or_truncated_again() -> None:
    items = (
        *cw.standard_items(),
        _call(0, 10),
        _result(0, 11, "old " + "q" * 500),
        _call(1, 12),
        _result(1, 13, "x"),
    )
    policy = POLICY.model_copy(update={"keep_recent_results": 0, "st1_at_ppm": 0})
    first = cp.compact(items, budget_tokens=_tokens(items) * 2, policy=policy)
    stub = next(i for i in first.items if i.item_id == "result0").text
    assert stub.startswith("[tool result cleared")
    again = cp.compact(
        first.items,
        budget_tokens=_tokens(first.items) * 2,
        policy=policy.model_copy(
            update={"st2_at_ppm": 0, "truncate_over_chars": 64, "truncate_keep_chars": 16}
        ),
    )
    assert next(i for i in again.items if i.item_id == "result0").text == stub
    assert all("result0" not in r.item_ids for r in again.records)


# ---------------------------------------------------------------- T14-F4


def _assemble(tmp_path: Path, paths: tuple[str, ...]) -> Any:
    from agent_core.runtime.context_assembly import (
        RuleCatalog,
        TrustedRule,
        Turn,
        TurnKind,
        assemble_context_inputs,
    )
    from agent_core.types.context import SyntheticTexts
    from support import builders as b
    from support import ledger_world as lw
    from support import safety_world as s

    st = lw.setup(tmp_path)
    try:
        step = lw.step_in(st)
        lw.caps(st, lw.scopes_of(st.sm, step))
        run = st.sm.state.runs[step.run_id]
        rules = RuleCatalog(rules=tuple(TrustedRule(path=p, text="Rule.") for p in sorted(paths)))
        return assemble_context_inputs(
            view=st.sm.state,
            ledger=st.journal,
            tenant_id=b.TENANT,
            task_id=run.task_id,
            run_id=run.run_id,
            tools=(s.READ_TOOL, s.WRITE_TOOL),
            rules=rules,
            texts=SyntheticTexts.of("goal", "criterion-0"),
            turns=(
                Turn(kind=TurnKind.USER_INPUT, text="Go.", seq=1, ref="journal:1", latest=True),
            ),
        )
    finally:
        st.journal.close()


@pytest.mark.parametrize(
    ("paths", "reason"),
    [
        (("rules/*.md",), "CONTEXT_INPUT_INVALID"),
        (("rules/" + "a" * 130 + ".md",), "CONTEXT_INPUT_INVALID"),
        (("Rules/A.md", "rules/a.md"), "ITEM_ID_DUPLICATE"),
    ],
)
def test_t14_f4_a_rule_path_the_context_cannot_hold_is_a_typed_refusal(
    tmp_path: Path, paths: tuple[str, ...], reason: str
) -> None:
    with pytest.raises(ContextInputError) as info:
        _assemble(tmp_path, paths)
    assert str(info.value) == reason


def test_t14_f4_ordinary_rule_paths_are_assembled(tmp_path: Path) -> None:
    inputs = _assemble(tmp_path, ("rules/a.md", "rules/b.md"))
    assert {"rule.rules:a.md", "rule.rules:b.md"} <= {i.item_id for i in inputs.items}
