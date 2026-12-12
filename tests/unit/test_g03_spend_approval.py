"""pre-3a G03: SpendApproval and RunPlanBinding (E 4.5, 30.2; E.Z10, E.Z23, E.Z30).

Types and checks only: nothing here is wired into the Cost Engine's reservation or
the Run start yet. The clock and the current approval epoch are passed in.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from agent_core.spend.approval import RunPlan, RunRequest, SpendApproval
from agent_core.spend.binding import BindingBook, BindingState, StartKind, allocation_for
from agent_core.spend.errors import SpendRefusedError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.types import Allocate
from pre3a_support.spend_fakes import FakeSpendStore

T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
FROM = T0 - timedelta(hours=1)
UNTIL = T0 + timedelta(hours=1)
H1 = "sha256:" + "1" * 64
H2 = "sha256:" + "2" * 64


def _plan(
    n: int = 1, *, estimate: int = 80, max_cost: int = 100, model: str = "model-a"
) -> RunPlan:
    return RunPlan(
        run_plan_id=f"plan-{n}",
        task_id=f"task-{n}",
        config_id="cfg-1",
        config_hash=H1,
        model_id=model,
        estimate=estimate,
        max_cost=max_cost,
    )


def _approval(
    *plans: RunPlan,
    approval_id: str = "appr-1",
    epoch: int = 7,
    valid_from: datetime = FROM,
    expires_at: datetime = UNTIL,
    monthly_cap: int = 1000,
    model_ids: tuple[str, ...] = ("model-a", "model-b"),
) -> SpendApproval:
    return SpendApproval(
        approval_id=approval_id,
        experiment_id="exp-1",
        approver="owner",
        approval_epoch=epoch,
        valid_from=valid_from,
        expires_at=expires_at,
        monthly_cap=monthly_cap,
        model_ids=model_ids,
        environment_id="env-a",
        site_id="site-1",
        run_plans=plans or (_plan(1), _plan(2)),
    )


def _request(n: int = 1, *, run: str | None = None, **over: object) -> RunRequest:
    data: dict[str, object] = {
        "run_id": run if run is not None else f"run-{n}",
        "run_plan_id": f"plan-{n}",
        "approval_id": "appr-1",
        "approval_epoch": 7,
        "task_id": f"task-{n}",
        "config_id": "cfg-1",
        "config_hash": H1,
        "model_id": "model-a",
        "environment_id": "env-a",
        "site_id": "site-1",
        "max_cost": 100,
    }
    data.update(over)
    return RunRequest.model_validate(data)


def _book(approval: SpendApproval | None = None) -> BindingBook:
    book = BindingBook()
    book.register(approval if approval is not None else _approval())
    return book


def _start(book: BindingBook, req: RunRequest, **kw: object) -> object:
    args: dict[str, object] = {"now": T0, "current_epoch": 7, "run_recovering": False}
    args.update(kw)
    return book.start(req, **args)  # type: ignore[arg-type]


def _refused(book: BindingBook, req: RunRequest, **kw: object) -> str:
    with pytest.raises(SpendRefusedError) as exc:
        _start(book, req, **kw)
    return exc.value.reason


# ------------------------------------------------------------------ the types (E 4.5)


def test_a_plan_estimate_cannot_exceed_its_max_cost() -> None:
    _plan(estimate=100, max_cost=100)
    with pytest.raises(ValidationError, match="ESTIMATE_ABOVE_MAX"):
        _plan(estimate=101, max_cost=100)


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"valid_from": UNTIL, "expires_at": UNTIL}, "WINDOW_EMPTY"),
        ({"valid_from": UNTIL, "expires_at": FROM}, "WINDOW_EMPTY"),
        ({"model_ids": ("model-b",)}, "MODEL_NOT_APPROVED"),
        ({"model_ids": ("model-a", "model-a")}, "DUPLICATE_MODEL"),
        ({"monthly_cap": 99}, "MAX_COST_ABOVE_MONTHLY_CAP"),
    ],
)
def test_an_approval_is_checked_when_it_is_made(kwargs: dict[str, object], code: str) -> None:
    with pytest.raises(ValidationError, match=code):
        _approval(_plan(1), **kwargs)  # type: ignore[arg-type]


def test_an_approval_lists_each_run_plan_once() -> None:
    with pytest.raises(ValidationError, match="DUPLICATE_RUN_PLAN"):
        _approval(_plan(1), _plan(1, estimate=10))


def test_an_approval_needs_aware_times_and_at_least_one_plan_and_model() -> None:
    naive = datetime(2026, 12, 10, 11, 0)
    with pytest.raises(ValidationError):
        _approval(_plan(1), valid_from=naive)
    with pytest.raises(ValidationError):
        _approval(_plan(1), model_ids=())
    with pytest.raises(ValidationError):
        SpendApproval.model_validate({**_approval(_plan(1)).model_dump(), "run_plans": ()})


def test_a_max_cost_equal_to_the_monthly_cap_is_allowed() -> None:
    assert _approval(_plan(1, max_cost=100), monthly_cap=100).monthly_cap == 100


def test_the_types_are_strict_and_frozen() -> None:
    with pytest.raises(ValidationError):
        RunPlan.model_validate({**_plan(1).model_dump(), "max_cost": True})
    with pytest.raises(ValidationError):
        RunPlan.model_validate({**_plan(1).model_dump(), "extra": 1})
    with pytest.raises(ValidationError):
        _request(1, max_cost=-1)
    approval = _approval()
    with pytest.raises(ValidationError):
        approval.monthly_cap = 5  # type: ignore[misc]


# ------------------------------------------------------------------ register


def test_register_makes_one_available_binding_per_plan() -> None:
    book = _book()
    for n in (1, 2):
        b = book.binding_for_plan(f"plan-{n}")
        assert b is not None
        assert b.state is BindingState.AVAILABLE
        assert b.run_id is None
        assert b.bound_at is None
        assert (b.approval_id, b.approval_epoch, b.environment_id, b.site_id) == (
            "appr-1",
            7,
            "env-a",
            "site-1",
        )


def test_a_run_plan_id_is_unique_across_approvals() -> None:
    book = _book()
    with pytest.raises(SpendRefusedError) as exc:
        book.register(_approval(_plan(1), approval_id="appr-2"))
    assert exc.value.reason == "RUN_PLAN_EXISTS"
    assert book.binding_for_plan("plan-1").approval_id == "appr-1"  # type: ignore[union-attr]
    with pytest.raises(SpendRefusedError) as exc:
        book.register(_approval(_plan(9)))
    assert exc.value.reason == "APPROVAL_EXISTS"
    assert book.binding_for_plan("plan-9") is None


# ------------------------------------------------------------------ start: a new Run (E 30.2)


def test_a_listed_plan_starts_a_new_run_and_binds_it() -> None:
    book = _book()
    decision = _start(book, _request(1))
    assert decision.kind is StartKind.NEW_RUN  # type: ignore[attr-defined]
    b = book.binding_for_plan("plan-1")
    assert b is not None
    assert b.state is BindingState.BOUND
    assert b.run_id == "run-1"
    assert b.bound_at == T0
    assert book.binding_for_run("run-1") == b
    assert decision.binding == b  # type: ignore[attr-defined]


def test_a_plan_not_in_the_approval_is_refused() -> None:
    book = _book()
    assert _refused(book, _request(3)) == "NOT_IN_PLAN"
    assert book.binding_for_run("run-3") is None


def test_an_unknown_approval_is_refused() -> None:
    assert _refused(_book(), _request(1, approval_id="appr-x")) == "UNKNOWN_APPROVAL"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("task_id", "task-2"),
        ("config_id", "cfg-2"),
        ("config_hash", H2),
        ("model_id", "model-b"),
    ],
)
def test_the_run_must_match_its_plan(field: str, value: str) -> None:
    book = _book()
    assert _refused(book, _request(1, **{field: value})) == f"PLAN_MISMATCH:{field}"
    assert book.binding_for_plan("plan-1").state is BindingState.AVAILABLE  # type: ignore[union-attr]


def test_the_run_cannot_ask_for_more_than_its_plan() -> None:
    book = _book()
    assert _refused(book, _request(1, max_cost=101)) == "COST_ABOVE_PLAN"
    assert _start(book, _request(1, max_cost=100)).kind is StartKind.NEW_RUN  # type: ignore[attr-defined]


def test_less_than_the_plan_is_allowed() -> None:
    assert _start(_book(), _request(1, max_cost=0)).kind is StartKind.NEW_RUN  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [("environment_id", "env-b", "ENVIRONMENT_MISMATCH"), ("site_id", "site-2", "SITE_MISMATCH")],
)
def test_another_environment_or_site_is_refused(field: str, value: str, code: str) -> None:
    assert _refused(_book(), _request(1, **{field: value})) == code


# ------------------------------------------------------------------ time window


def test_the_window_is_valid_from_inclusive_to_expires_at_exclusive() -> None:
    book = _book()
    assert _refused(book, _request(1), now=FROM - timedelta(microseconds=1)) == "NOT_YET_VALID"
    assert _start(book, _request(1), now=FROM).kind is StartKind.NEW_RUN  # type: ignore[attr-defined]
    assert _start(book, _request(2), now=UNTIL - timedelta(microseconds=1)) is not None
    book2 = _book()
    assert _refused(book2, _request(1), now=UNTIL) == "EXPIRED"
    assert _refused(book2, _request(1), now=UNTIL + timedelta(days=1)) == "EXPIRED"


def test_the_window_compares_instants_not_wall_clocks() -> None:
    book = _book()
    minus5 = timezone(timedelta(hours=-5))
    assert _refused(book, _request(1), now=UNTIL.astimezone(minus5)) == "EXPIRED"
    assert _start(book, _request(1), now=FROM.astimezone(minus5)) is not None


def test_a_naive_now_is_refused() -> None:
    book = _book()
    with pytest.raises(ValueError, match="NAIVE_TIME"):
        _start(book, _request(1), now=datetime(2026, 12, 10, 12, 0))
    assert book.binding_for_plan("plan-1").state is BindingState.AVAILABLE  # type: ignore[union-attr]


# ------------------------------------------------------------------ epoch (E.Z23)


def test_an_approval_of_an_older_epoch_is_refused() -> None:
    book = _book()
    assert _refused(book, _request(1), current_epoch=8) == "EPOCH_STALE"


def test_a_request_naming_another_epoch_is_refused() -> None:
    book = _book()
    assert _refused(book, _request(1, approval_epoch=6)) == "EPOCH_STALE"
    assert _refused(book, _request(1, approval_epoch=8)) == "EPOCH_STALE"


def test_advancing_the_epoch_voids_available_and_bound_bindings() -> None:
    book = _book()
    book.register(_approval(_plan(5), approval_id="appr-new", epoch=8))
    _start(book, _request(1))
    voided = book.advance_epoch(8)
    assert {b.run_plan_id for b in voided} == {"plan-1", "plan-2"}
    assert book.binding_for_plan("plan-1").state is BindingState.VOID  # type: ignore[union-attr]
    assert book.binding_for_plan("plan-2").state is BindingState.VOID  # type: ignore[union-attr]
    assert book.binding_for_plan("plan-5").state is BindingState.AVAILABLE  # type: ignore[union-attr]
    assert _refused(book, _request(1), current_epoch=8, run_recovering=True) == "EPOCH_STALE"


def test_advancing_the_epoch_keeps_consumed_bindings_and_cannot_go_back() -> None:
    book = _book()
    _start(book, _request(1))
    book.consume("run-1")
    book.advance_epoch(8)
    assert book.binding_for_plan("plan-1").state is BindingState.CONSUMED  # type: ignore[union-attr]
    with pytest.raises(SpendRefusedError) as exc:
        book.advance_epoch(7)
    assert exc.value.reason == "EPOCH_BACKWARDS"


# ------------------------------------------------------------------ one plan, one Run (E.Z30)


def test_a_bound_plan_cannot_start_another_run() -> None:
    book = _book()
    _start(book, _request(1))
    assert _refused(book, _request(1, run="run-9")) == "PLAN_ALREADY_BOUND"
    assert _refused(book, _request(1, run="run-9"), run_recovering=True) == "PLAN_ALREADY_BOUND"
    assert book.binding_for_run("run-9") is None


def test_a_bound_run_cannot_take_another_plan() -> None:
    book = _book()
    _start(book, _request(1))
    assert _refused(book, _request(2, run="run-1")) == "RUN_ALREADY_BOUND"
    assert book.binding_for_plan("plan-2").state is BindingState.AVAILABLE  # type: ignore[union-attr]


def test_a_resume_is_the_same_run_coming_back_from_recovering() -> None:
    book = _book()
    first = _start(book, _request(1)).binding  # type: ignore[attr-defined]
    later = T0 + timedelta(minutes=5)
    decision = _start(book, _request(1), now=later, run_recovering=True)
    assert decision.kind is StartKind.RESUME  # type: ignore[attr-defined]
    assert decision.binding == first  # type: ignore[attr-defined]
    assert decision.binding.bound_at == T0  # type: ignore[attr-defined]


def test_the_same_run_again_without_recovering_is_refused() -> None:
    book = _book()
    _start(book, _request(1))
    assert _refused(book, _request(1)) == "RESUME_NOT_RECOVERING"


def test_a_consumed_binding_cannot_start_or_resume() -> None:
    book = _book()
    _start(book, _request(1))
    done = book.consume("run-1")
    assert done.state is BindingState.CONSUMED
    assert _refused(book, _request(1), run_recovering=True) == "BINDING_CONSUMED"
    assert _refused(book, _request(1, run="run-9")) == "BINDING_CONSUMED"
    with pytest.raises(SpendRefusedError) as exc:
        book.consume("run-1")
    assert exc.value.reason == "BINDING_CONSUMED"


def test_a_resume_after_expiry_is_refused() -> None:
    book = _book()
    _start(book, _request(1))
    assert _refused(book, _request(1), now=UNTIL, run_recovering=True) == "EXPIRED"


# ------------------------------------------------------------------ revocation


def test_revoking_an_approval_voids_its_bindings() -> None:
    book = _book()
    book.register(_approval(_plan(5), approval_id="appr-2"))
    _start(book, _request(1))
    voided = book.void_approval("appr-1")
    assert {b.run_plan_id for b in voided} == {"plan-1", "plan-2"}
    assert _refused(book, _request(1), run_recovering=True) == "BINDING_VOID"
    assert _refused(book, _request(2)) == "BINDING_VOID"
    assert book.binding_for_plan("plan-5").state is BindingState.AVAILABLE  # type: ignore[union-attr]
    with pytest.raises(SpendRefusedError) as exc:
        book.void_approval("appr-x")
    assert exc.value.reason == "UNKNOWN_APPROVAL"


# ------------------------------------------------------------------ retry (an Attempt in the Run)


def test_a_retry_uses_the_bound_run_and_adds_no_plan() -> None:
    book = _book()
    bound = _start(book, _request(1)).binding  # type: ignore[attr-defined]
    before = book.bindings()
    assert book.retry("run-1", now=T0 + timedelta(minutes=1), current_epoch=7) == bound
    assert book.bindings() == before


def test_a_retry_needs_a_bound_current_run() -> None:
    book = _book()
    with pytest.raises(SpendRefusedError) as exc:
        book.retry("run-1", now=T0, current_epoch=7)
    assert exc.value.reason == "NOT_BOUND"
    _start(book, _request(1))
    with pytest.raises(SpendRefusedError) as exc:
        book.retry("run-1", now=UNTIL, current_epoch=7)
    assert exc.value.reason == "EXPIRED"
    with pytest.raises(SpendRefusedError) as exc:
        book.retry("run-1", now=T0, current_epoch=8)
    assert exc.value.reason == "EPOCH_STALE"
    book.consume("run-1")
    with pytest.raises(SpendRefusedError) as exc:
        book.retry("run-1", now=T0, current_epoch=7)
    assert exc.value.reason == "BINDING_CONSUMED"


def test_a_retry_of_a_voided_run_is_refused() -> None:
    book = _book()
    _start(book, _request(1))
    book.void_approval("appr-1")
    with pytest.raises(SpendRefusedError) as exc:
        book.retry("run-1", now=T0, current_epoch=7)
    assert exc.value.reason == "BINDING_VOID"


# ------------------------------------------------------------------ the G02 allocation, one to one


def test_the_allocation_uses_the_plan_max_cost_and_the_bound_run() -> None:
    book = _book(_approval(_plan(1, estimate=40, max_cost=90)))
    bound = _start(book, _request(1, max_cost=90)).binding  # type: ignore[attr-defined]
    body = allocation_for(book, bound, alloc_id="alloc-1", month="2026-12")
    assert body == Allocate(
        alloc_id="alloc-1",
        run_plan_id="plan-1",
        run_id="run-1",
        env_id="env-a",
        month="2026-12",
        amount_max=90,
    )


def test_no_allocation_for_a_binding_that_is_not_bound() -> None:
    book = _book()
    available = book.binding_for_plan("plan-1")
    assert available is not None
    with pytest.raises(SpendRefusedError) as exc:
        allocation_for(book, available, alloc_id="alloc-1", month="2026-12")
    assert exc.value.reason == "NOT_BOUND"
    _start(book, _request(1))
    book.consume("run-1")
    done = book.binding_for_plan("plan-1")
    assert done is not None
    with pytest.raises(SpendRefusedError) as exc:
        allocation_for(book, done, alloc_id="alloc-1", month="2026-12")
    assert exc.value.reason == "NOT_BOUND"


def test_one_binding_gets_one_allocation_in_the_g02_ledger() -> None:
    book = _book()
    store = FakeSpendStore()
    ledger = SpendLedger(
        store=store, signer=HmacSha256Signer(key=b"k" * 32, key_id="t-1"), start=LedgerStart.first()
    )
    ledger.open_envelope(
        envelope_id="env-a-2026-12", env_id="env-a", month="2026-12", amount=1000, monthly_cap=1000
    )
    bound = _start(book, _request(1)).binding  # type: ignore[attr-defined]
    first = allocation_for(book, bound, alloc_id="alloc-1", month="2026-12")
    ledger.allocate(**first.model_dump(exclude={"kind"}))
    again = allocation_for(book, bound, alloc_id="alloc-2", month="2026-12")
    with pytest.raises(SpendRefusedError) as exc:
        ledger.allocate(**again.model_dump(exclude={"kind"}))
    assert exc.value.reason == "RUN_PLAN_USED"


# ------------------------------------------------------------------ random sequences


@pytest.mark.parametrize("seed", range(30))
def test_random_requests_keep_one_plan_one_run(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - a reproducible test sequence, not a secret
    plans = tuple(_plan(n) for n in range(1, 6))
    book = _book(_approval(*plans))
    epoch = 7
    for _ in range(80):
        n = rng.randrange(1, 7)
        run = f"run-{rng.randrange(1, 8)}"
        op = rng.choice(("start", "start", "start", "consume", "epoch", "void"))
        try:
            if op == "start":
                req = _request(n, run=run, max_cost=rng.choice((50, 100, 101)))
                before = book.binding_for_plan(f"plan-{n}")
                d = _start(book, req, current_epoch=epoch, run_recovering=rng.random() < 0.5)
                assert before is not None
                assert before.state in (BindingState.AVAILABLE, BindingState.BOUND)
                assert req.max_cost <= 100
                assert epoch == 7
                if before.state is BindingState.BOUND:
                    assert d.kind is StartKind.RESUME  # type: ignore[attr-defined]
                    assert before.run_id == run
            elif op == "consume":
                book.consume(run)
            elif op == "epoch" and rng.random() < 0.1:
                epoch += 1
                book.advance_epoch(epoch)
            elif op == "void" and rng.random() < 0.05:
                book.void_approval("appr-1")
        except SpendRefusedError:
            pass
        runs = [b.run_id for b in book.bindings() if b.run_id is not None]
        assert len(runs) == len(set(runs))
        for b in book.bindings():
            assert (b.run_id is None) == (b.state is BindingState.AVAILABLE) or (
                b.state is BindingState.VOID
            )
