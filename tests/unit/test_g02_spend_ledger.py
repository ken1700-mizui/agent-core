"""G02: the Spend Ledger core (E 34; E 4.1, 4.3; E.Z27, E.Z28, E.Z37).

The independent ledger is a separate ledger from the Journal's budget ledger. It
is written by P1 only, through a conditional append on the head ``seq``; every
record is chained (``seq``, ``prev_hash``) and signed through the ``Signer``
interface (HMAC-SHA-256 for now). The tests drive it with the in-process fake
store of ``pre3a_support.spend_fakes``.
"""

from __future__ import annotations

import ast
import random
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent_core.spend.chain import GENESIS_HASH, entry_hash, seal
from agent_core.spend.errors import (
    SpendConflictError,
    SpendIntegrityError,
    SpendRefusedError,
    SpendStoreError,
)
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer, Signature
from agent_core.spend.state import RestoreDecision, RunPresence, assess_restore, fold
from agent_core.spend.store import StoreOutcomeUnknownError
from agent_core.spend.types import (
    MAX_AMOUNT,
    Allocate,
    Charge,
    EnvelopeClose,
    EnvelopeOpen,
    Release,
    SignedEntry,
)
from pre3a_support.spend_fakes import FakeSpendStore, applied_restart

KEY = b"k" * 32
M = "2026-12"


def _signer(key: bytes = KEY, key_id: str = "spend-test-1") -> HmacSha256Signer:
    return HmacSha256Signer(key=key, key_id=key_id)


def _ledger(store: FakeSpendStore | None = None) -> tuple[SpendLedger, FakeSpendStore]:
    # G16: a handle on a store the test hands in (it may hold records) is opened as a
    # restart whose restore is applied; one on a new store as a first start
    start = LedgerStart.first() if store is None else applied_restart()
    store = store if store is not None else FakeSpendStore()
    return SpendLedger(store=store, signer=_signer(), start=start), store


def _open(
    ledger: SpendLedger,
    *,
    envelope_id: str = "env-a-2026-12",
    env_id: str = "env-a",
    month: str = M,
    amount: int = 1000,
    monthly_cap: int = 1000,
) -> SignedEntry:
    return ledger.open_envelope(
        envelope_id=envelope_id, env_id=env_id, month=month, amount=amount, monthly_cap=monthly_cap
    )


def _alloc(
    ledger: SpendLedger, n: int, amount_max: int, *, env_id: str = "env-a", month: str = M
) -> SignedEntry:
    return ledger.allocate(
        alloc_id=f"alloc-{n}",
        run_plan_id=f"plan-{n}",
        run_id=f"run-{n}",
        env_id=env_id,
        month=month,
        amount_max=amount_max,
    )


def _reason(exc: pytest.ExceptionInfo[SpendRefusedError]) -> str:
    return exc.value.reason


# ------------------------------------------------------------------ types


@pytest.mark.parametrize(
    "build",
    [
        lambda: Allocate(
            alloc_id="a", run_plan_id="p", run_id="r", env_id="e", month=M, amount_max=True
        ),
        lambda: Allocate(
            alloc_id="a", run_plan_id="p", run_id="r", env_id="e", month=M, amount_max=-1
        ),
        lambda: Allocate(
            alloc_id="a",
            run_plan_id="p",
            run_id="r",
            env_id="e",
            month=M,
            amount_max=MAX_AMOUNT + 1,
        ),
        lambda: Allocate(
            alloc_id="a", run_plan_id="p", run_id="r", env_id="e", month="2026-13", amount_max=1
        ),
        lambda: Allocate(
            alloc_id="a",
            run_plan_id="p",
            run_id="r",
            env_id="e",
            month=M,
            amount_max=1.0,  # type: ignore[arg-type]
        ),
        lambda: Charge(alloc_id="a", charge_id="c", actual_confirmed=1, pending_unknown=0, extra=1),  # type: ignore[call-arg]
        lambda: Release(alloc_id="a b", release_id="r", release_amount=1),
    ],
)
def test_the_records_are_strict(build: Callable[[], object]) -> None:
    with pytest.raises(ValidationError):
        build()


def test_the_idempotency_key_comes_from_the_body() -> None:
    signer = _signer()
    body = Allocate(alloc_id="a1", run_plan_id="p", run_id="r", env_id="e", month=M, amount_max=1)
    entry = seal(seq=1, prev_hash=GENESIS_HASH, body=body, signer=signer)
    assert entry.idempotency_key == "alloc:a1"
    data = entry.model_dump()
    data["idempotency_key"] = "alloc:other"
    with pytest.raises(ValidationError):
        SignedEntry.model_validate(data)
    keys = {
        seal(seq=1, prev_hash=GENESIS_HASH, body=b, signer=signer).idempotency_key
        for b in (
            EnvelopeOpen(envelope_id="x", env_id="e", month=M, amount=1, monthly_cap=1),
            EnvelopeClose(envelope_id="x"),
            Charge(alloc_id="x", charge_id="x", actual_confirmed=0, pending_unknown=0),
            Release(alloc_id="x", release_id="x", release_amount=0),
            Allocate(alloc_id="x", run_plan_id="x", run_id="x", env_id="e", month=M, amount_max=0),
        )
    }
    assert len(keys) == 5


def test_an_hmac_key_shorter_than_32_bytes_is_refused() -> None:
    with pytest.raises(ValueError, match="KEY_TOO_SHORT"):
        HmacSha256Signer(key=b"x" * 31, key_id="k")


# ------------------------------------------------------------------ caps (34.2, 34.3)


def test_an_allocation_fits_the_monthly_cap_exactly_and_no_more() -> None:
    ledger, _ = _ledger()
    _open(ledger)
    _alloc(ledger, 1, 600)
    _alloc(ledger, 2, 400)
    assert ledger.state().month_usage(M) == 1000
    with pytest.raises(SpendRefusedError) as exc:
        _alloc(ledger, 3, 1)
    assert _reason(exc) == "OVER_MONTH_CAP"


def test_an_allocation_fits_the_envelope() -> None:
    ledger, _ = _ledger()
    _open(ledger, amount=500, monthly_cap=1000)
    _alloc(ledger, 1, 400)
    with pytest.raises(SpendRefusedError) as exc:
        _alloc(ledger, 2, 200)
    assert _reason(exc) == "OVER_ENVELOPE"
    assert ledger.state().envelope_remaining("env-a-2026-12") == 100


def test_the_monthly_cap_is_the_lowest_recorded_for_the_month() -> None:
    ledger, _ = _ledger()
    _open(ledger, amount=300, monthly_cap=1000)
    _open(ledger, envelope_id="env-b-2026-12", env_id="env-b", amount=100, monthly_cap=500)
    _open(ledger, envelope_id="env-c-2026-12", env_id="env-c", amount=100, monthly_cap=5000)
    state = ledger.state()
    assert state.month_cap(M) == 500
    _alloc(ledger, 1, 300)
    _alloc(ledger, 2, 100, env_id="env-b")
    _alloc(ledger, 3, 100, env_id="env-c")
    assert ledger.state().month_usage(M) == 500
    with pytest.raises(SpendRefusedError):
        _open(ledger, envelope_id="env-d-2026-12", env_id="env-d", amount=1, monthly_cap=5000)


def test_opening_an_envelope_counts_the_other_envelopes_of_the_month() -> None:
    ledger, _ = _ledger()
    _open(ledger, amount=700, monthly_cap=1000)
    with pytest.raises(SpendRefusedError) as exc:
        _open(ledger, envelope_id="env-b-2026-12", env_id="env-b", amount=400, monthly_cap=1000)
    assert _reason(exc) == "OVER_MONTH_CAP"
    _alloc(ledger, 1, 200)
    ledger.close_envelope(envelope_id="env-a-2026-12")
    # E 34.4: the new envelope gets the cap minus the month's usage (200), not the full month.
    _open(ledger, envelope_id="env-b-2026-12", env_id="env-b", amount=800, monthly_cap=1000)
    with pytest.raises(SpendRefusedError):
        _open(ledger, envelope_id="env-c-2026-12", env_id="env-c", amount=1, monthly_cap=1000)


def test_a_closed_envelope_takes_no_allocation_but_its_allocations_still_count() -> None:
    ledger, _ = _ledger()
    _open(ledger, amount=500, monthly_cap=1000)
    _alloc(ledger, 1, 300)
    ledger.close_envelope(envelope_id="env-a-2026-12")
    with pytest.raises(SpendRefusedError) as exc:
        _alloc(ledger, 2, 1)
    assert _reason(exc) == "NO_OPEN_ENVELOPE"
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=100, pending_unknown=50)
    state = ledger.state()
    assert state.envelope_state("env-a-2026-12") == "CLOSED"
    assert state.month_usage(M) == 300
    assert state.allocation("alloc-1") is not None


def test_an_allocation_needs_the_open_envelope_of_its_own_month() -> None:
    ledger, _ = _ledger()
    _open(ledger, monthly_cap=5000)
    with pytest.raises(SpendRefusedError) as exc:
        _alloc(ledger, 1, 10, month="2027-01")
    assert _reason(exc) == "NO_OPEN_ENVELOPE"
    with pytest.raises(SpendRefusedError) as exc:
        _alloc(ledger, 2, 10, env_id="env-b")
    assert _reason(exc) == "NO_OPEN_ENVELOPE"


def test_an_environment_has_one_open_envelope_per_month() -> None:
    ledger, _ = _ledger()
    _open(ledger, amount=100, monthly_cap=5000)
    with pytest.raises(SpendRefusedError) as exc:
        _open(ledger, envelope_id="env-a-2026-12-b", amount=100, monthly_cap=5000)
    assert _reason(exc) == "ENVELOPE_ALREADY_OPEN"
    with pytest.raises(SpendRefusedError) as exc:
        ledger.close_envelope(envelope_id="nope")
    assert _reason(exc) == "UNKNOWN_ENVELOPE"
    first = ledger.close_envelope(envelope_id="env-a-2026-12")
    assert ledger.close_envelope(envelope_id="env-a-2026-12") == first


def test_moving_an_environment_inside_a_month() -> None:
    ledger, _ = _ledger()
    _open(ledger, amount=600, monthly_cap=1000)
    _alloc(ledger, 1, 250)
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=100, pending_unknown=100)
    closed, opened = ledger.move_envelope(
        old_envelope_id="env-a-2026-12",
        new_envelope_id="env-b-2026-12",
        new_env_id="env-b",
        month=M,
        amount=750,
        monthly_cap=1000,
    )
    assert isinstance(closed.body, EnvelopeClose)
    assert isinstance(opened.body, EnvelopeOpen)
    state = ledger.state()
    assert state.envelope_state("env-a-2026-12") == "CLOSED"
    assert state.month_usage(M) == 250
    with pytest.raises(SpendRefusedError):
        ledger.move_envelope(
            old_envelope_id="env-b-2026-12",
            new_envelope_id="env-c-2026-12",
            new_env_id="env-c",
            month=M,
            amount=751,
            monthly_cap=1000,
        )


# ------------------------------------------------------------------ charges and releases (34.2)


def test_a_release_cannot_free_used_or_pending_cost() -> None:
    ledger, _ = _ledger()
    _open(ledger)
    _alloc(ledger, 1, 1000)
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=300, pending_unknown=200)
    with pytest.raises(SpendRefusedError) as exc:
        ledger.release(alloc_id="alloc-1", release_id="r1", release_amount=501)
    assert _reason(exc) == "RELEASE_TOO_LARGE"
    ledger.release(alloc_id="alloc-1", release_id="r1", release_amount=500)
    state = ledger.state()
    view = state.allocation("alloc-1")
    assert view is not None
    assert view.usage == 500
    assert state.month_usage(M) == 500
    with pytest.raises(SpendRefusedError) as exc:
        ledger.release(alloc_id="alloc-1", release_id="r2", release_amount=0)
    assert _reason(exc) == "RELEASE_DONE"


@pytest.mark.parametrize(("actual", "pending"), [(0, 300), (300, 0)])
def test_each_of_actual_and_pending_bounds_the_release(actual: int, pending: int) -> None:
    ledger, _ = _ledger()
    _open(ledger)
    _alloc(ledger, 1, 1000)
    ledger.charge(
        alloc_id="alloc-1", charge_id="c1", actual_confirmed=actual, pending_unknown=pending
    )
    with pytest.raises(SpendRefusedError):
        ledger.release(alloc_id="alloc-1", release_id="r1", release_amount=701)
    ledger.release(alloc_id="alloc-1", release_id="r1", release_amount=700)
    assert ledger.state().month_usage(M) == 300


def test_pending_cost_counts_until_a_later_charge_settles_it() -> None:
    ledger, _ = _ledger()
    _open(ledger)
    _alloc(ledger, 1, 500)
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=0, pending_unknown=500)
    ledger.release(alloc_id="alloc-1", release_id="r1", release_amount=0)
    assert ledger.state().month_usage(M) == 500
    ledger.charge(alloc_id="alloc-1", charge_id="c2", actual_confirmed=120, pending_unknown=0)
    assert ledger.state().month_usage(M) == 500  # the release was final: the rest stays held
    view = ledger.state().allocation("alloc-1")
    assert view is not None
    assert (view.actual_confirmed, view.pending_unknown, view.released) == (120, 0, 0)


def test_pending_cost_alone_above_the_allocation_is_counted() -> None:
    ledger, _ = _ledger()
    _open(ledger, monthly_cap=5000, amount=5000)
    _alloc(ledger, 1, 500)
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=0, pending_unknown=600)
    assert ledger.state().month_usage(M) == 600


def test_confirmed_cost_never_goes_down() -> None:
    ledger, _ = _ledger()
    _open(ledger)
    _alloc(ledger, 1, 500)
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=200, pending_unknown=0)
    with pytest.raises(SpendRefusedError) as exc:
        ledger.charge(alloc_id="alloc-1", charge_id="c2", actual_confirmed=199, pending_unknown=0)
    assert _reason(exc) == "ACTUAL_DECREASED"


def test_a_charge_needs_its_allocation() -> None:
    ledger, _ = _ledger()
    _open(ledger)
    with pytest.raises(SpendRefusedError) as exc:
        ledger.charge(alloc_id="alloc-9", charge_id="c1", actual_confirmed=1, pending_unknown=0)
    assert _reason(exc) == "UNKNOWN_ALLOCATION"
    with pytest.raises(SpendRefusedError) as exc:
        ledger.release(alloc_id="alloc-9", release_id="r1", release_amount=0)
    assert _reason(exc) == "UNKNOWN_ALLOCATION"


# ------------------------------------------------------------------ overrun (E 4.1; U01 boundary)


@pytest.mark.parametrize(("actual", "pending"), [(500, 0), (400, 100), (0, 500)])
def test_cost_equal_to_the_allocation_is_not_an_overrun(actual: int, pending: int) -> None:
    ledger, _ = _ledger()
    _open(ledger, monthly_cap=10_000, amount=10_000)
    _alloc(ledger, 1, 500)
    ledger.charge(
        alloc_id="alloc-1", charge_id="c1", actual_confirmed=actual, pending_unknown=pending
    )
    state = ledger.state()
    view = state.allocation("alloc-1")
    assert view is not None
    assert not view.overrun
    assert not state.month_stopped(M)
    _alloc(ledger, 2, 100)


@pytest.mark.parametrize(("actual", "pending"), [(501, 0), (400, 101), (0, 501), (700, 0)])
def test_cost_above_the_allocation_is_counted_in_full_and_stops_the_month(
    actual: int, pending: int
) -> None:
    ledger, _ = _ledger()
    _open(ledger, monthly_cap=10_000, amount=10_000)
    _alloc(ledger, 1, 500)
    ledger.charge(
        alloc_id="alloc-1", charge_id="c1", actual_confirmed=actual, pending_unknown=pending
    )
    state = ledger.state()
    view = state.allocation("alloc-1")
    assert view is not None
    assert view.overrun
    assert view.usage == actual + pending
    assert state.month_usage(M) == actual + pending
    assert state.month_stopped(M)
    with pytest.raises(SpendRefusedError) as exc:
        _alloc(ledger, 2, 1)
    assert _reason(exc) == "MONTH_STOPPED"
    with pytest.raises(SpendRefusedError) as exc:
        _open(ledger, envelope_id="env-b-2026-12", env_id="env-b", amount=1, monthly_cap=10_000)
    assert _reason(exc) == "MONTH_STOPPED"
    # another month is not stopped
    _open(ledger, envelope_id="env-a-2027-01", month="2027-01", amount=10, monthly_cap=10)
    _alloc(ledger, 3, 10, month="2027-01")


# ------------------------------------------------------------------ uniqueness and idempotency


def test_a_run_plan_and_a_run_get_one_allocation_each() -> None:
    ledger, _ = _ledger()
    _open(ledger, monthly_cap=5000, amount=5000)
    _alloc(ledger, 1, 10)
    with pytest.raises(SpendRefusedError) as exc:
        ledger.allocate(
            alloc_id="alloc-2",
            run_plan_id="plan-1",
            run_id="run-2",
            env_id="env-a",
            month=M,
            amount_max=1,
        )
    assert _reason(exc) == "RUN_PLAN_USED"
    with pytest.raises(SpendRefusedError) as exc:
        ledger.allocate(
            alloc_id="alloc-3",
            run_plan_id="plan-3",
            run_id="run-1",
            env_id="env-a",
            month=M,
            amount_max=1,
        )
    assert _reason(exc) == "RUN_USED"


def test_the_same_record_twice_is_one_record_and_a_different_one_conflicts() -> None:
    ledger, store = _ledger()
    _open(ledger)
    first = _alloc(ledger, 1, 100)
    assert _alloc(ledger, 1, 100) == first
    assert store.head_seq == 2
    with pytest.raises(SpendConflictError):
        _alloc(ledger, 1, 101)
    ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=1, pending_unknown=0)
    with pytest.raises(SpendConflictError):
        ledger.charge(alloc_id="alloc-1", charge_id="c1", actual_confirmed=2, pending_unknown=0)
    assert store.head_seq == 3


# ------------------------------------------------------------------ conditional append (34.3)


def test_two_writers_cannot_both_take_the_last_room() -> None:
    store = FakeSpendStore()
    a, _ = _ledger(store)
    b, _ = _ledger(store)
    _open(a)
    _alloc(a, 1, 400)

    def other_writer_first(_: FakeSpendStore) -> None:
        _alloc(b, 2, 600)

    store.append_faults.append(other_writer_first)
    with pytest.raises(SpendRefusedError) as exc:
        _alloc(a, 3, 600)
    assert _reason(exc) == "OVER_MONTH_CAP"
    state = a.state()
    assert state.allocation("alloc-2") is not None
    assert state.allocation("alloc-3") is None
    assert state.month_usage(M) == 1000


def test_a_head_that_keeps_moving_is_not_confirmed() -> None:
    store = FakeSpendStore()
    a, _ = _ledger(store)
    b, _ = _ledger(store)
    _open(a, monthly_cap=10_000, amount=100)

    def interleave(n: int) -> Callable[[FakeSpendStore], None]:
        def run(_: FakeSpendStore) -> None:
            _open(b, envelope_id=f"other-{n}", env_id=f"other-{n}", amount=1, monthly_cap=10_000)

        return run

    for n in range(3):
        store.append_faults.append(interleave(n))
    with pytest.raises(SpendStoreError) as exc:
        _alloc(a, 1, 10)
    assert exc.value.reason == "NOT_CONFIRMED"
    assert a.state().allocation("alloc-1") is None


# ------------------------------------------------------------------ write failures (34.5)


def test_a_failed_write_refuses_and_stores_nothing() -> None:
    ledger, store = _ledger()
    _open(ledger)
    store.append_faults.append("fail")
    with pytest.raises(SpendStoreError) as exc:
        _alloc(ledger, 1, 10)
    assert exc.value.reason == "WRITE_FAILED"
    assert ledger.state().allocation("alloc-1") is None


def test_an_unknown_write_that_did_not_happen_is_written_again_once() -> None:
    ledger, store = _ledger()
    _open(ledger)
    store.append_faults.append("unknown_before")
    entry = _alloc(ledger, 1, 10)
    assert [e.idempotency_key for e in store.entries].count("alloc:alloc-1") == 1
    assert store.entries[-1] == entry
    assert [c for c in store.calls if c[0] == "append"][-2:] == [("append", 1), ("append", 1)]


def test_an_unknown_write_that_happened_is_found_by_reading_again() -> None:
    ledger, store = _ledger()
    _open(ledger)
    store.append_faults.append("unknown_after")
    entry = _alloc(ledger, 1, 10)
    assert [e.idempotency_key for e in store.entries].count("alloc:alloc-1") == 1
    assert store.entries[-1] == entry
    assert [c[0] for c in store.calls].count("append") == 2  # the envelope and one allocation


def test_an_unknown_write_that_cannot_be_read_again_refuses() -> None:
    ledger, store = _ledger()
    _open(ledger)

    def unknown_then_unreadable(s: FakeSpendStore) -> None:
        s.read_faults.append("fail")
        raise StoreOutcomeUnknownError("injected")

    store.append_faults.append(unknown_then_unreadable)
    with pytest.raises(SpendStoreError) as exc:
        _alloc(ledger, 1, 10)
    assert exc.value.reason == "UNAVAILABLE"
    assert ledger.state().allocation("alloc-1") is None


def test_an_unreadable_ledger_refuses() -> None:
    ledger, store = _ledger()
    store.read_faults.append("fail")
    with pytest.raises(SpendStoreError) as exc:
        _open(ledger)
    assert exc.value.reason == "UNAVAILABLE"
    assert store.entries == []


# ------------------------------------------------------------------ chain integrity (E.Z28)


def _chain_of_two() -> tuple[SpendLedger, FakeSpendStore]:
    ledger, store = _ledger()
    _open(ledger)
    _alloc(ledger, 1, 100)
    return ledger, store


def test_a_changed_body_is_refused() -> None:
    ledger, store = _chain_of_two()
    last = store.entries[-1]
    data = last.model_dump()
    data["body"]["amount_max"] = 1
    store.entries[-1] = SignedEntry.model_validate(data)
    with pytest.raises(SpendIntegrityError) as exc:
        ledger.state()
    assert exc.value.reason == "SIGNATURE"


def test_a_record_signed_with_another_key_is_refused() -> None:
    ledger, store = _chain_of_two()
    last = store.entries[-1]
    forged = seal(
        seq=last.seq,
        prev_hash=last.prev_hash,
        body=last.body,
        signer=_signer(key=b"z" * 32, key_id="spend-test-1"),
    )
    store.entries[-1] = forged
    with pytest.raises(SpendIntegrityError) as exc:
        ledger.state()
    assert exc.value.reason == "SIGNATURE"


def test_a_broken_link_is_refused() -> None:
    ledger, store = _chain_of_two()
    last = store.entries[-1]
    store.entries[-1] = seal(seq=last.seq, prev_hash=GENESIS_HASH, body=last.body, signer=_signer())
    with pytest.raises(SpendIntegrityError) as exc:
        ledger.state()
    assert exc.value.reason == "PREV_HASH"


def test_a_gap_in_seq_is_refused() -> None:
    ledger, store = _chain_of_two()
    last = store.entries[-1]
    store.entries[-1] = seal(seq=3, prev_hash=last.prev_hash, body=last.body, signer=_signer())
    with pytest.raises(SpendIntegrityError) as exc:
        ledger.state()
    assert exc.value.reason == "SEQ"


def test_a_signed_record_that_breaks_the_rules_is_refused() -> None:
    ledger, store = _chain_of_two()
    head = store.entries[-1]
    over = Allocate(
        alloc_id="alloc-x",
        run_plan_id="plan-x",
        run_id="run-x",
        env_id="env-a",
        month=M,
        amount_max=901,
    )
    store.raw_append(seal(seq=3, prev_hash=entry_hash(head), body=over, signer=_signer()))
    with pytest.raises(SpendIntegrityError) as exc:
        ledger.state()
    assert exc.value.reason == "RULE:OVER_MONTH_CAP"


def test_the_signer_is_replaceable() -> None:
    class OtherSigner:
        key_id = "other-1"

        def sign(self, message: bytes) -> Signature:
            return Signature(key_id=self.key_id, value=_signer(b"o" * 32, "x").sign(message).value)

        def verify(self, message: bytes, signature: Signature) -> bool:
            return signature.key_id == self.key_id and _signer(b"o" * 32, "x").verify(
                message, Signature(key_id="x", value=signature.value)
            )

    store = FakeSpendStore()
    ledger = SpendLedger(store=store, signer=OtherSigner(), start=LedgerStart.first())
    _open(ledger)
    assert ledger.state().head_seq == 1
    with pytest.raises(SpendIntegrityError):
        fold(store.entries, _signer())


# ------------------------------------------------------------------ integer bounds (E 4.3)


def test_sums_beyond_the_integer_bound_are_refused() -> None:
    ledger, _ = _ledger()
    _open(ledger, amount=MAX_AMOUNT, monthly_cap=MAX_AMOUNT)
    _alloc(ledger, 1, MAX_AMOUNT - 10)
    with pytest.raises(SpendRefusedError) as exc:
        ledger.charge(
            alloc_id="alloc-1", charge_id="c1", actual_confirmed=MAX_AMOUNT, pending_unknown=1
        )
    assert _reason(exc) == "AMOUNT_OVERFLOW"


# ------------------------------------------------------------------ restore (34.6)


def test_a_partly_restored_run_holds_its_whole_allocation() -> None:
    ledger, _ = _ledger()
    _open(ledger, monthly_cap=5000, amount=5000)
    for n in range(1, 5):
        _alloc(ledger, n, 100 * n)
    ledger.charge(alloc_id="alloc-4", charge_id="c4", actual_confirmed=50, pending_unknown=0)
    ledger.release(alloc_id="alloc-4", release_id="r4", release_amount=350)
    state = ledger.state()
    presence = {"run-1": RunPresence.COMPLETE, "run-2": RunPresence.PARTIAL}
    out = {r.alloc_id: r for r in assess_restore(state, presence)}
    assert out["alloc-1"].decision is RestoreDecision.RECONCILE
    assert out["alloc-2"].decision is RestoreDecision.HOLD_FULL_AND_QUARANTINE
    assert out["alloc-3"].decision is RestoreDecision.HOLD_FULL_AND_QUARANTINE  # absent
    assert out["alloc-4"].decision is RestoreDecision.RELEASED
    assert out["alloc-2"].held == 200
    assert out["alloc-3"].held == 300
    assert state.month_usage(M) == 100 + 200 + 300 + 50
    with pytest.raises(SpendRefusedError) as exc:
        ledger.allocate(
            alloc_id="alloc-9",
            run_plan_id="plan-2",
            run_id="run-9",
            env_id="env-a",
            month=M,
            amount_max=1,
        )
    assert _reason(exc) == "RUN_PLAN_USED"


# ------------------------------------------------------------------ a randomized model check


def _reference_usage(entries: list[SignedEntry]) -> dict[str, int]:
    """An independent recomputation of the month usage from the records (E 34.2)."""
    allocs: dict[str, dict[str, int | str]] = {}
    for e in entries:
        b = e.body
        if isinstance(b, Allocate):
            allocs[b.alloc_id] = {"month": b.month, "max": b.amount_max, "a": 0, "p": 0, "r": 0}
        elif isinstance(b, Charge):
            allocs[b.alloc_id]["a"] = b.actual_confirmed
            allocs[b.alloc_id]["p"] = b.pending_unknown
        elif isinstance(b, Release):
            allocs[b.alloc_id]["r"] = b.release_amount
    out: dict[str, int] = {}
    for a in allocs.values():
        used = int(a["a"]) + int(a["p"])
        left = max(0, int(a["max"]) - used - int(a["r"]))
        out[str(a["month"])] = out.get(str(a["month"]), 0) + used + left
    return out


@pytest.mark.parametrize("seed", range(40))
def test_random_operations_keep_the_ledger_rules(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - a reproducible test sequence, not a secret
    ledger, store = _ledger()
    cap = rng.randrange(200, 2000)
    _open(ledger, amount=rng.randrange(100, cap + 1), monthly_cap=cap)
    n = 0
    for step in range(60):
        op = rng.choice(("alloc", "alloc", "charge", "charge", "release"))
        before = ledger.state()
        try:
            if op == "alloc":
                n += 1
                amount = rng.randrange(0, 400)
                _alloc(ledger, n, amount)
                assert before.month_usage(M) + amount <= cap
                assert not before.month_stopped(M)
            elif n:
                target = f"alloc-{rng.randrange(1, n + 1)}"
                view = before.allocation(target)
                if op == "charge":
                    base = view.actual_confirmed if view is not None else 0
                    actual = base + rng.randrange(0, 200)
                    ledger.charge(
                        alloc_id=target,
                        charge_id=f"c{step}",
                        actual_confirmed=actual,
                        pending_unknown=rng.randrange(0, 200),
                    )
                else:
                    amount = rng.randrange(0, 400)
                    ledger.release(alloc_id=target, release_id=f"r{step}", release_amount=amount)
                    assert view is not None
                    assert amount <= view.amount_max - view.actual_confirmed - view.pending_unknown
        except SpendRefusedError:
            pass
        after = ledger.state()
        assert after.month_usage(M) == _reference_usage(store.entries).get(M, 0)
        for v in after.allocations():
            assert v.usage >= v.actual_confirmed + v.pending_unknown
        if not after.month_stopped(M):
            assert after.month_usage(M) <= cap
        assert fold(store.entries, _signer()).head_hash == after.head_hash


# ------------------------------------------------------------------ package boundary


def test_the_spend_package_imports_only_itself_the_stdlib_and_pydantic() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "agent_core" / "spend"
    files = sorted(root.glob("*.py"))
    assert files
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            for name in names:
                top = name.split(".")[0]
                if top == "agent_core":
                    assert name.startswith("agent_core.spend"), (path.name, name)
                else:
                    assert top in {
                        "__future__",
                        "collections",
                        "dataclasses",
                        "datetime",
                        "enum",
                        "hashlib",
                        "hmac",
                        "json",
                        "typing",
                        "zoneinfo",
                        "pydantic",
                        "re",
                        "secrets",  # G16: a start's id (``LedgerStart``); the stdlib
                    }, (path.name, name)
